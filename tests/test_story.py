"""Increment 5: drafting with a sentence-to-claim map, article-level checks, review, human actions and corrections."""

import json
from decimal import Decimal

import pytest

from journalist import skills, workspace
from journalist.engine import approval, correct, draft, review, story
from journalist.engine import analyse as analyse_engine
from journalist.tools import numbers
from tests.fakes import FakeModel, ResearchRadar
from journalist.policy import load_policy
from tests.test_analyse import calculation, case, good_claims, output  # noqa: F401  (fixtures)
from tests.test_analyse import run as run_analysis
from tests.test_research import MODEL

FRAMEWORK = ("headline_supported", "material_relevance", "verifiable_claims", "quotes_support_claims", "numeric_errors",
             "unstated_assumptions", "alternative_explanations", "important_omissions", "contraditorio", "overreach",
             "proportionate_language", "fact_inference_separation", "reputational_risk", "adds_knowledge")


@pytest.fixture()
def policy():
    """These tests cover journalist mode; tests/test_no_journalist.py covers the policy's default, no_journalist."""
    return load_policy(mode="journalist")


def S(text, claims=(), kind="fact"):
    return {"text": text, "kind": kind, "claims": list(claims)}


def article(headline=None, lead=None, body=None, limitations=None, targets=("Câmara Municipal de Évora", "Empresa S.A."), content_type="factual_news"):
    return {
        "story_brief": {"news": "Prazo prorrogado.", "relevance": "Obra pública.", "audience": "Residentes de Évora.", "new_information": "Preço e prazo.",
                        "essential_claims": ["C4", "C1", "C9"], "context": "Contrato de 100 dias.", "limitations": "Consignação.", "content_type": content_type},
        "headline": headline or S("Obra do Rossio prolongada por 45 dias", ["C4"]),
        "subheadline": [],
        "lead": lead if lead is not None else [S("A câmara aprovou a prorrogação do prazo de execução da empreitada do Rossio por 45 dias.", ["C4"])],
        "body": body if body is not None else [
            {"sentences": [S("O contrato foi celebrado por 3.502.899,90 euros, 85,4% do preço base de 4,1 milhões de euros.", ["C1", "C2", "C3"])]},
            {"sentences": [S("Segundo a ata, a prorrogação deve-se a atrasos no fornecimento de materiais.", ["C5"]),
                           S("A prorrogação sugere que a obra não ficará concluída no prazo inicial de 100 dias.", ["C6"])]},
        ],
        "limitations": limitations if limitations is not None else [S("A data de consignação da obra não é pública.", ["C6"], "limitation")],
        "information_request": {"targets": list(targets), "questions": ["Qual a data de consignação?"] if targets else [], "draft": "Pedido." if targets else ""},
        "notes_for_reviewer": "",
    }


def verdict(outcome="ready_for_approval", findings=(), followups=({"what": "Próxima reunião de câmara", "why": "Nova prorrogação?"},),
            gain=({"claim": "C1", "useful": True, "why": "Não está no edital."},), triggers=()):
    return {"summary": "Revisto.", "outcome": outcome, "framework": {k: {"assessment": "ok", "note": ""} for k in FRAMEWORK},
            "findings": list(findings), "information_gain": list(gain), "followups": list(followups), "human_review_triggers": list(triggers)}


def finding(severity="major", sentences=(1,), claims=("C4",), question="headline_supported"):
    return {"question": question, "severity": severity, "sentences": list(sentences), "claims": list(claims), "detail": "Problema.", "suggestion": "Mudar."}


def sent(model, i=0):
    content = model.requests[i]["messages"][0]["content"]
    return json.loads(content.split("<input>\n", 1)[1].rsplit("\n</input>", 1)[0])


def results(run, check=None, status=None):
    return [r for r in run["results"] if (check is None or r["check_name"] == check) and (status is None or r["status"] == status)]


@pytest.fixture()
def drafting(conn, policy, case):
    """An assignment in `drafting` with a passed analysis (C1-C6, K1). Returns (assignment, evidence ids)."""
    a, ev = case
    out, _ = run_analysis(conn, policy, a, output(good_claims(ev), [calculation()]))
    assert out.state == "drafting"
    return a, ev


def do_draft(conn, policy, a, out):
    model = FakeModel(out)
    return draft.draft(conn, model, None, a["id"], policy=policy, default_model=MODEL), model


def do_review(conn, policy, a, out):
    model = FakeModel(out)
    return review.review(conn, model, ResearchRadar(), a["id"], policy=policy, default_model=MODEL), model


def reviewed(conn, policy, a, outcome="ready_for_approval", **kw):
    d, _ = do_draft(conn, policy, a, article())
    assert d.state == "reviewing", d.check_run
    r, _ = do_review(conn, policy, a, verdict(outcome, **kw))
    return r


# --- Drafting and article checks -------------------------------------------------------------------------


def test_draft_stores_sentences_mapped_to_claims_adds_the_response_statement_and_moves_to_reviewing(conn, policy, drafting):
    a, _ = drafting
    out, model = do_draft(conn, policy, a, article())
    v = out.story_version
    assert out.state == "reviewing" and out.check_run["passed"], results(out.check_run, status="fail")
    assert v["version"] == 1 and v["kind"] == "draft" and v["content_type"] == "factual_news"
    assert [(s["part"], s["paragraph"], s["kind"]) for s in v["sentences"]] == [
        ("headline", 1, "fact"), ("lead", 1, "fact"), ("body", 1, "fact"), ("body", 2, "fact"), ("body", 2, "fact"),
        ("body", 3, "response"), ("limitations", 1, "limitation")]
    assert v["sentences"][2]["claims"] == ["C1", "C2", "C3"]
    response = v["sentences"][5]
    assert response["claims"] == [] and "Câmara Municipal de Évora e Empresa S.A." in response["text"] and "não foi obtida resposta" in response["text"]
    assert v["story_brief"]["essential_claims"] == ["C4", "C1"]      # C9 does not exist
    assert results(out.check_run, "contraditorio")[0]["status"] == "pass"
    assert [h["to_state"] for h in workspace.history(conn, a["id"])][-1] == "reviewing"

    data = sent(model)
    assert {c["key"] for c in data["claims"]} == {f"C{i}" for i in range(1, 7)}
    assert data["contraditorio"] == {"required": True, "triggers": ["named_company_contract_change"], "mode": "journalist"}
    assert data["calculations"][0]["result"] == "85.4" and data["previous_version"] is None
    assert data["claims"][0]["evidence"][0]["publisher"] == "Câmara Municipal de Évora"

    md = story.render(conn, a["id"], policy)
    assert md.startswith("# Obra do Rossio prolongada por 45 dias")
    assert "## Limitações" in md and "https://cm-evora.example/ata.html" in md and "Ainda sem aprovação editorial" in md
    assert policy.drafting["no_contact_disclosure"] not in md and v["verification_mode"] == "journalist"


def test_article_checks_catch_unmapped_sentences_wrong_numbers_and_a_missing_contraditorio(conn, policy, drafting):
    a, _ = drafting
    out, _ = do_draft(conn, policy, a, article(
        headline=S("Obra do Rossio parada", kind="transition"),
        body=[{"sentences": [
            S("O contrato foi celebrado por 3.600.000,00 euros.", ["C1"]),
            S("A obra está atrasada.", []),
            S("O prazo era de 120 dias.", [], "transition"),
            S("A prorrogação mostra que a obra não ficará concluída no prazo de 100 dias.", ["C6", "C77"]),
        ]}],
        targets=(),
    ))
    assert out.state == "drafting" and not out.check_run["passed"]
    fails = {(r["check_name"], r["subject"]) for r in results(out.check_run, status="fail")}
    assert ("sentence_claims", "S1") in fails                 # headline must be a fact sentence
    assert ("article_numbers", "S3") in fails                 # 3.600.000,00 is not C1's value
    assert ("sentence_claims", "S4") in fails                 # fact sentence with no claim
    assert ("article_numbers", "S5") in fails                 # a number in a transition maps to nothing
    assert ("contraditorio", "story") in fails
    assert {"sentence": 6, "text": "A prorrogação mostra que a obra não ficará concluída no prazo de 100 dias.", "claim": "C77",
            "reason": "no such checked claim in the analysis"} in out.story_version["rejected"]
    assert [r["status"] for r in results(out.check_run, "class_language")] == ["warn"]   # inference without hedging, S6
    assert results(out.check_run, "unmapped_share")[0]["status"] == "warn"


def test_a_failed_draft_is_redrafted_with_its_failures_and_becomes_a_revision(conn, policy, drafting):
    a, _ = drafting
    first, _ = do_draft(conn, policy, a, article(lead=[S("A câmara aprovou uma prorrogação de 60 dias.", ["C4"])]))
    assert first.state == "drafting"
    second, model = do_draft(conn, policy, a, article())
    assert second.state == "reviewing" and second.story_version["kind"] == "revision" and second.story_version["version"] == 2
    prev = sent(model)["previous_version"]
    assert prev["version"] == 1 and prev["check_failures"][0]["check"] == "article_numbers" and prev["check_failures"][0]["subject"] == "S2"


def test_draft_needs_drafting_state_and_passed_claim_checks(conn, policy, drafting):
    a, _ = drafting
    conn.execute("UPDATE check_run SET passed = false")
    with pytest.raises(ValueError, match="not passed the claim checks"):
        do_draft(conn, policy, a, article())
    workspace.transition(conn, a["id"], "reviewing", "test", "test")
    with pytest.raises(ValueError, match="draft works from drafting"):
        do_draft(conn, policy, a, article())


# --- Review ----------------------------------------------------------------------------------------------


def test_review_ready_goes_to_a_person_and_records_findings_gain_and_followups(conn, policy, drafting):
    a, ev = drafting
    do_draft(conn, policy, a, article())
    out, model = do_review(conn, policy, a, verdict(findings=[finding("minor", sentences=(1, 99), claims=("C4", "C99"))],
                                                    gain=[{"claim": "C1", "useful": True, "why": "x"}, {"claim": "C42", "useful": True, "why": "x"}],
                                                    triggers=["accusation", "made_up"]))
    r = out.review
    assert out.state == "awaiting_human_review" and r["outcome"] == "ready_for_approval" and r["adjustments"] == []
    assert r["findings"][0]["sentences"] == [1] and r["findings"][0]["claims"] == ["C4"]
    assert [g["claim"] for g in r["information_gain"]] == ["C1"]
    assert r["human_review_triggers"] == ["named_company_contract_change", "accusation"]
    assert len(r["rejected"]) == 3
    assert [f["what"] for f in workspace.followups(conn, a["id"])] == ["Próxima reunião de câmara"]

    data = sent(model)
    assert data["story"]["sentences"][0]["claims"] == ["C4"]
    assert any(e["quote"] == "prorrogação do prazo de execução por 45 dias" for c in data["claims"] for e in c["evidence"])
    assert data["trigger_documents"][0]["ref"] == "radar:item:itm_a1"     # from News Radar, for information gain
    assert data["checks"]["article"] == [] and all(c["status"] != "pass" for c in data["checks"]["claims"])


def test_review_cannot_pass_a_blocker_or_failed_checks_and_hands_over_after_max_rounds(conn, policy, drafting):
    a, _ = drafting
    do_draft(conn, policy, a, article())
    out, _ = do_review(conn, policy, a, verdict(findings=[finding("blocker")]))
    assert out.review["outcome"] == "requires_corrections" and out.state == "drafting"
    assert "blocking finding" in out.review["adjustments"][0]

    do_draft(conn, policy, a, article())
    conn.execute("UPDATE check_run SET passed = false WHERE story_version_id IS NOT NULL")
    out, _ = do_review(conn, policy, a, verdict())
    assert out.review["outcome"] == "requires_corrections" and "article checks failed" in out.review["adjustments"][0]

    conn.execute("UPDATE check_run SET passed = true")
    do_draft(conn, policy, a, article())
    out, _ = do_review(conn, policy, a, verdict("requires_corrections"))
    assert out.state == "awaiting_human_review" and "3 reviews asking for corrections" in out.review["adjustments"][0]


def test_review_outcomes_follow_the_policy(conn, policy, drafting):
    a, _ = drafting
    r = reviewed(conn, policy, a, "insufficient_evidence")
    assert r.state == "suspended"


# --- Human actions ---------------------------------------------------------------------------------------


def test_only_a_person_approves_and_only_a_reviewed_checked_version(conn, policy, drafting):
    a, _ = drafting
    do_draft(conn, policy, a, article())
    with pytest.raises(ValueError, match="only a person approves"):
        workspace.transition(conn, a["id"], "approved", "trying", "model")
    workspace.transition(conn, a["id"], "awaiting_human_review", "test", "test")
    with pytest.raises(ValueError, match="has not been reviewed"):
        approval.approve(conn, a["id"], actor="Hugo", policy=policy)
    workspace.transition(conn, a["id"], "reviewing", "test", "test")
    do_review(conn, policy, a, verdict("requires_specialist_review"))
    with pytest.raises(ValueError, match="needs a note"):
        approval.approve(conn, a["id"], actor="Hugo", policy=policy)
    conn.execute("UPDATE check_run SET passed = false WHERE story_version_id IS NOT NULL")
    with pytest.raises(ValueError, match="failed checks"):
        approval.approve(conn, a["id"], actor="Hugo", policy=policy, note="visto")
    conn.execute("UPDATE check_run SET passed = true")

    act = approval.approve(conn, a["id"], actor="Hugo", policy=policy, note="Revisão jurídica feita por fora.")
    assert act["action"] == "approve" and workspace.get_assignment(conn, a["id"])["state"] == "approved"
    assert "Aprovação editorial: Hugo." in story.render(conn, a["id"], policy)
    assert workspace.human_actions(conn, a["id"])[0]["story_version"] == 1


def test_reject_suspends_and_return_sends_the_note_to_the_next_draft(conn, policy, drafting):
    a, _ = drafting
    reviewed(conn, policy, a)
    with pytest.raises(ValueError, match="return goes to"):
        approval.send_back(conn, a["id"], to_state="approved", actor="Hugo", policy=policy, note="x")
    approval.send_back(conn, a["id"], to_state="drafting", actor="Hugo", policy=policy, note="Explicar o que é a consignação.")
    _, model = do_draft(conn, policy, a, article())
    assert sent(model)["previous_version"]["editor_notes"] == ["Explicar o que é a consignação."]
    with pytest.raises(ValueError, match="needs a note"):
        approval.reject(conn, a["id"], actor="Hugo", policy=policy, note=" ")
    approval.reject(conn, a["id"], actor="Hugo", policy=policy, note="Sem interesse.")
    assert workspace.get_assignment(conn, a["id"])["state"] == "suspended"
    assert [h["action"] for h in workspace.human_actions(conn, a["id"])] == ["return", "reject"]


# --- Corrections -----------------------------------------------------------------------------------------


def approved(conn, policy, a):
    reviewed(conn, policy, a)
    approval.approve(conn, a["id"], actor="Hugo", policy=policy)


def test_withdrawing_a_claim_rewrites_only_the_sentences_resting_on_it(conn, policy, drafting):
    a, _ = drafting
    approved(conn, policy, a)
    before = workspace.get_story_version(conn, a["id"])
    model = FakeModel({
        "replacements": [
            {"sentence": 5, "sentences": []},                                                  # the C6 sentence goes
            {"sentence": 7, "sentences": [S("A data de consignação da obra não é pública.", [], "limitation")]},
            {"sentence": 2, "sentences": [S("Isto não devia mudar.", ["C4"])]},             # not affected: ignored
        ],
        "notice": "Uma versão anterior dizia que a obra não ficaria concluída no prazo; essa inferência foi retirada.",
        "summary": "Retirada a inferência C6.",
    })
    out = correct.correct(conn, model, ResearchRadar(), a["id"], policy=policy, default_model=MODEL, actor="Hugo",
                          reason="A inferência não tem base suficiente.", claim="C6", withdraw=True)
    c = out.correction
    assert [x["key"] for x in c["affected_claims"]] == ["C6"] and c["affected_sentences"] == [5, 7]
    assert c["from_version"] == 1 and c["to_version"] == 2 and out.state == "corrected"
    v = out.story_version
    assert v["kind"] == "correction" and v["correction_id"] == c["id"]
    assert [s["text"] for s in v["sentences"]] == [s["text"] for s in before["sentences"] if s["ordinal"] != 5]
    assert all("C6" not in s["claims"] for s in v["sentences"])
    assert {"sentence": 2, "reason": "not an affected sentence; left unchanged"} in v["rejected"]
    assert v["corrections"][0]["notice"].startswith("Uma versão anterior") and out.check_run["passed"]
    assert workspace.get_analysis(conn, a["id"])["version"] == 2 and out.claim_check_run["passed"]
    assert {x["key"] for x in workspace.claims(conn, a["id"])} == {"C1", "C2", "C3", "C4", "C5"}

    data = sent(model)
    assert data["affected_claims"][0]["after"] is None and "C6" not in {x["key"] for x in data["claims"]}
    assert "## Correções" in story.render(conn, a["id"], policy) and "Ainda sem aprovação editorial" in story.render(conn, a["id"], policy)

    r, _ = do_review(conn, policy, a, verdict())                # a corrected version goes back through review and a person
    assert r.state == "awaiting_human_review"
    approval.approve(conn, a["id"], actor="Hugo", policy=policy)
    assert workspace.get_assignment(conn, a["id"])["state"] == "approved"


def test_withdrawing_evidence_follows_dependencies_and_keeps_it_out_of_later_analyses(conn, policy, drafting):
    a, ev = drafting
    approved(conn, policy, a)
    model = FakeModel({"replacements": [], "notice": "A notícia do Jornal de Évora deixou de ser citada.", "summary": "Sem alterações ao texto."})
    out = correct.correct(conn, model, ResearchRadar(), a["id"], policy=policy, default_model=MODEL, actor="Hugo",
                          reason="A notícia foi retirada pelo jornal.", evidence=ev["news"])
    assert [(x["key"], x["distance"]) for x in out.correction["affected_claims"]] == [("C4", 0), ("C6", 1)]
    assert out.correction["affected_sentences"] == [1, 2, 5, 7]
    c4 = next(x for x in workspace.claims(conn, a["id"]) if x["key"] == "C4")
    assert {e["id"] for e in c4["evidence"]} == {ev["ext"], ev["item"]} and c4["check_status"] == "passed"
    assert conn.execute("SELECT withdrawn_reason FROM evidence WHERE id = %s", (ev["news"],)).fetchone()["withdrawn_reason"].startswith("correction")
    assert ev["news"] not in {e["id"] for e in analyse_engine._input(conn, policy, workspace.get_assignment(conn, a["id"]),
                                                                    workspace.get_brief(conn, a["id"]), None)[0]["evidence"]}
    with pytest.raises(ValueError, match="already withdrawn"):
        correct.correct(conn, FakeModel(), None, a["id"], policy=policy, default_model=MODEL, actor="Hugo", reason="x", evidence=ev["news"])


def test_amending_a_claim_re_checks_it_and_its_dependents(conn, policy, drafting):
    a, _ = drafting
    approved(conn, policy, a)
    model = FakeModel({"replacements": [], "notice": "Valor corrigido.", "summary": "Nenhuma frase reescrita."})
    out = correct.correct(conn, model, ResearchRadar(), a["id"], policy=policy, default_model=MODEL, actor="Hugo",
                          reason="Valor mal transcrito.", claim="C1", text="O contrato foi celebrado por 3.600.000,00 euros.")
    assert [x["key"] for x in out.correction["affected_claims"]] == ["C1", "C3"]
    assert not out.claim_check_run["passed"]                   # the new value is not in the evidence
    assert {x["key"]: x["check_status"] for x in workspace.claims(conn, a["id"])}["C3"] == "failed"
    assert not out.check_run["passed"]                         # the article still maps to claims that now fail
    assert {(r["check_name"], r["subject"]) for r in results(out.check_run, status="fail")} >= {("claim_checked", "S3")}
    r, _ = do_review(conn, policy, a, verdict())
    assert r.review["outcome"] == "requires_corrections" and r.state == "verifying"      # claims fail: analysis again, not a redraft


def test_correction_arguments_are_checked(conn, policy, drafting):
    a, ev = drafting
    kw = dict(policy=policy, default_model=MODEL, actor="Hugo", reason="r")
    with pytest.raises(ValueError, match="no story to correct"):
        correct.correct(conn, FakeModel(), None, a["id"], claim="C1", withdraw=True, **kw)
    approved(conn, policy, a)
    with pytest.raises(ValueError, match="not both"):
        correct.correct(conn, FakeModel(), None, a["id"], claim="C1", evidence=ev["news"], **kw)
    with pytest.raises(ValueError, match="either withdraws"):
        correct.correct(conn, FakeModel(), None, a["id"], claim="C1", withdraw=True, text="x", **kw)
    with pytest.raises(ValueError, match="class must be"):
        correct.correct(conn, FakeModel(), None, a["id"], claim="C1", cls="rumour", **kw)
    with pytest.raises(LookupError, match="no claim C9"):
        correct.correct(conn, FakeModel(), None, a["id"], claim="C9", withdraw=True, **kw)


# --- Skill examples --------------------------------------------------------------------------------------


def test_the_editorial_writing_example_would_pass_the_article_number_check():
    ex = skills.load("editorial-writing").examples[0]
    claims = {c["key"]: c for c in ex["input"]["claims"]}
    calcs = {k["key"]: k for k in ex["input"]["calculations"]}
    out = ex["output"]
    sentences = [out["headline"], *out["subheadline"], *out["lead"], *(s for p in out["body"] for s in p["sentences"]), *out["limitations"]]
    for s in sentences:
        assert s["kind"] != "fact" or s["claims"], s["text"]
        values = []
        for key in s["claims"]:
            c = claims[key]
            values += numbers.values(c["text"])
            if c["calculation"]:
                values += [Decimal(calcs[c["calculation"]]["result"])] + [Decimal(i["value"]) for i in calcs[c["calculation"]]["inputs"]]
        assert numbers.unmatched(s["text"], values) == [], s["text"]


def test_review_and_correction_examples_cite_what_exists():
    rv = skills.load("adversarial-review").examples[0]
    ordinals = {s["ordinal"] for s in rv["input"]["story"]["sentences"]}
    keys = {c["key"] for c in rv["input"]["claims"]}
    assert set(rv["output"]["framework"]) == set(FRAMEWORK)
    assert all(set(f["sentences"]) <= ordinals and set(f["claims"]) <= keys for f in rv["output"]["findings"])
    co = skills.load("correction").examples[0]
    assert {r["sentence"] for r in co["output"]["replacements"]} <= set(co["input"]["affected_sentences"])
