import json
from decimal import Decimal

import pytest

from journalist import checks, skills, workspace
from journalist.engine import analyse as engine
from journalist.engine import research
from journalist.policy import load_policy
from journalist.tools import archive
from tests.fakes import FakeModel, ResearchRadar, action, evidence, step_output
from tests.test_research import ITEM_QUOTE, MODEL, planned, transport

ATA_URL = "https://cm-evora.example/ata.html"
NEWS_URL = "https://jornal.example/rossio"
ATA = """<html><head><title>Ata n.º 18/2026</title></head><body>
<p>O contrato foi celebrado por 3.502.899,90 euros, sendo o preço base de 4.100.000,00 euros, com prazo de execução de 100 dias.</p>
<p>Foi aprovada a prorrogação do prazo de execução por 45 dias, com fundamento em atrasos no fornecimento de materiais.</p>
</body></html>"""
NEWS = """<html><head><title>Obra do Rossio atrasada</title></head><body>
<p>A câmara aprovou a prorrogação do prazo da obra por 45 dias, segundo a ata da reunião.</p>
<p>A oposição contesta e diz que o atraso se deve a erros do projeto.</p></body></html>"""
Q_PRICE = "O contrato foi celebrado por 3.502.899,90 euros"
Q_BASE = "sendo o preço base de 4.100.000,00 euros"
Q_DAYS = "com prazo de execução de 100 dias"
Q_EXT = "prorrogação do prazo de execução por 45 dias"
Q_CAUSE = "com fundamento em atrasos no fornecimento de materiais"
Q_NEWS = "A câmara aprovou a prorrogação do prazo da obra por 45 dias"
Q_OPP = "o atraso se deve a erros do projeto"


@pytest.fixture()
def policy():
    return load_policy()


@pytest.fixture()
def case(conn, policy, tmp_path):
    """A researched assignment in `analysing`, with evidence from News Radar, a council page and a newspaper.
    Returns (assignment, {name: evidence id})."""
    pages = {ATA_URL: ("text/html; charset=utf-8", ATA.encode()), NEWS_URL: ("text/html; charset=utf-8", NEWS.encode())}
    tools = research.Tools(radar=ResearchRadar(), searcher=None, fetcher=archive.Fetcher(transport=transport(pages)), data_dir=tmp_path)
    a = planned(conn, policy)

    def step(output):
        research.research(conn, FakeModel(output), tools, a["id"], policy=policy, default_model=MODEL, max_steps=1)

    def doc_ref(url):
        row = conn.execute("SELECT d.id FROM source_document d JOIN source s ON s.id = d.source_id WHERE s.url = %s", (url,)).fetchone()
        return f"doc:{row['id']}"

    step(step_output(action("fetch", question=1, url=ATA_URL), evidence=[evidence("radar:item:itm_a1", ITEM_QUOTE, stance="context")]))
    ata = doc_ref(ATA_URL)
    step(step_output(
        action("fetch", question=1, url=NEWS_URL),
        evidence=[evidence(ata, q) for q in (Q_PRICE, Q_BASE, Q_DAYS, Q_EXT, Q_CAUSE)],
        sources=[{"ref": ata, "publisher": "Câmara Municipal de Évora", "kind": "council_minutes", "published_on": "2026-09-03",
                  "relation": "Dono da obra", "limitations": ""}],
    ))
    news = doc_ref(NEWS_URL)
    final = step_output(
        action("stop", stop_reason="questions_resolved"),
        evidence=[evidence(news, Q_NEWS), evidence(news, Q_OPP, stance="contradicts")],
        question_updates=[{"question": i, "status": "answered", "answer": "r"} for i in (1,)]
        + [{"question": i, "status": "dropped", "answer": ""} for i in (2, 3)],
        sources=[{"ref": news, "publisher": "Jornal de Évora", "kind": "press", "published_on": "2026-09-05", "relation": "Imprensa", "limitations": ""}],
    )
    research.research(conn, FakeModel(final), tools, a["id"], policy=policy, default_model=MODEL)
    assert workspace.get_assignment(conn, a["id"])["state"] == "analysing"
    ids = {e["quote"]: e["id"] for e in workspace.evidence(conn, a["id"])}
    names = {"item": ITEM_QUOTE, "price": Q_PRICE, "base": Q_BASE, "days": Q_DAYS, "ext": Q_EXT, "cause": Q_CAUSE, "news": Q_NEWS, "opp": Q_OPP}
    return a, {name: ids[quote] for name, quote in names.items()}


def claim(key, text, cls="documented_fact", evidence=(), depends_on=(), calculation=None, attributed_to="", limitation="", question=1):
    return {"key": key, "text": text, "class": cls, "question": question,
            "evidence": [{"id": i, "stance": s} for i, s in evidence], "depends_on": list(depends_on), "calculation": calculation,
            "attributed_to": attributed_to, "limitation": limitation}


def calculation(key="K1", expression="preco / base * 100", result="85.4", decimals=1, inputs=None):
    inputs = inputs if inputs is not None else [("preco", "3502899.90", "C1"), ("base", "4100000.00", "C2")]
    return {"key": key, "description": "Preço contratual em percentagem do preço base.", "expression": expression,
            "inputs": [{"name": n, "value": v, "unit": "EUR", "claim": c} for n, v, c in inputs],
            "result": result, "decimals": decimals, "unit": "%"}


def output(claims, calculations=(), hypotheses=(), source_relations=(), triggers=("named_company_contract_change",), contradictions=()):
    return {"summary": "Resumo.", "frameworks": [{"name": "descriptive", "why": "Estabelecer os factos."}], "claims": list(claims),
            "calculations": list(calculations), "hypotheses": list(hypotheses), "contradictions": list(contradictions),
            "source_relations": list(source_relations), "gaps": ["Data de consignação."], "human_review_triggers": list(triggers)}


def good_claims(ev):
    return [
        claim("C1", "O contrato foi celebrado por 3.502.899,90 euros.", evidence=[(ev["price"], "supports")]),
        claim("C2", "O preço base era de 4.100.000,00 euros.", evidence=[(ev["base"], "supports")]),
        claim("C3", "O preço contratual corresponde a 85,4% do preço base.", depends_on=["C1", "C2"], calculation="K1"),
        claim("C4", "A câmara aprovou a prorrogação do prazo de execução por 45 dias.",
              evidence=[(ev["ext"], "supports"), (ev["news"], "supports"), (ev["item"], "context")]),
        claim("C5", "Segundo a ata, a prorrogação deve-se a atrasos no fornecimento de materiais.", "attributed",
              evidence=[(ev["cause"], "supports")], attributed_to="Câmara Municipal de Évora"),
        claim("C6", "A prorrogação sugere que a obra não ficará concluída no prazo inicial de 100 dias.", "inference",
              depends_on=["C4"], evidence=[(ev["days"], "context")], limitation="A data de consignação não é pública."),
    ]


def run(conn, policy, a, out, radar=ResearchRadar()):
    model = FakeModel(out)
    return engine.analyse(conn, model, radar, a["id"], policy=policy, default_model=MODEL), model


def sent(model):
    content = model.requests[0]["messages"][0]["content"]
    return json.loads(content.split("<input>\n", 1)[1].rsplit("\n</input>", 1)[0])


def results(run, check=None, status=None):
    return [r for r in run["results"] if (check is None or r["check_name"] == check) and (status is None or r["status"] == status)]


def by_subject(run, check):
    return {r["subject"]: r for r in results(run, check)}


def test_analysis_stores_claims_computes_calculations_passes_checks_and_moves_to_drafting(conn, policy, case):
    a, ev = case
    out, model = run(conn, policy, a, output(
        good_claims(ev), [calculation()],
        hypotheses=[{"hypothesis": 1, "status": "inconclusive", "reason": "Só a câmara o afirma.", "claims": ["C5"]}],
    ))
    assert out.analysis["version"] == 1 and out.analysis["rejected"] == []
    assert out.check_run["passed"] and out.check_run["counts"]["fail"] == 0
    assert out.state == "drafting"
    assert [h["to_state"] for h in workspace.history(conn, a["id"])][-3:] == ["analysing", "verifying", "drafting"]

    data = sent(model)
    assert {e["id"] for e in data["evidence"]} == set(ev.values())
    assert {s["publisher"] for s in data["sources"]} == {"Câmara Municipal de Évora", "Jornal de Évora", "News Radar"}
    assert data["previous_analysis"] is None and data["research"]["stop_reason"] == "questions_resolved"

    claims = {c["key"]: c for c in workspace.claims(conn, a["id"])}
    assert len(claims) == 6 and all(c["check_status"] == "passed" for c in claims.values())
    assert claims["C3"]["calculation"] == "K1" and claims["C3"]["depends_on"] == ["C1", "C2"]
    assert claims["C5"]["epistemic_class"] == "attributed" and claims["C5"]["question"] == 1
    (k,) = workspace.calculations(conn, a["id"])
    assert k["result"].quantize(Decimal("0.0001")) == Decimal("85.4366")        # computed by code, in full
    assert [i["claim"] for i in k["inputs"]] == ["C1", "C2"] and all(i["claim_id"].startswith("clm_") for i in k["inputs"])
    assert conn.execute("SELECT status FROM hypothesis").fetchone()["status"] == "inconclusive"
    assert out.analysis["human_review_triggers"] == ["named_company_contract_change"]

    # The council page and the newspaper are two origins for C4; every quote was re-read from the archive and News Radar.
    assert "from 2 independent origin(s)" in by_subject(out.check_run, "independence")["C4"]["detail"]
    assert len(results(out.check_run, "quote_exists", "pass")) == len(ev) - 1          # ev["opp"] is cited by no claim
    assert results(out.check_run, status="warn") == []


def test_references_that_do_not_resolve_are_dropped_and_recorded(conn, policy, case):
    a, ev = case
    claims = good_claims(ev)
    claims[0]["evidence"].append({"id": "evd_missing", "stance": "supports"})
    claims[0]["depends_on"] = ["C3", "C9", "C1"]            # C3 depends on C1 through K1: a cycle; C9 does not exist; itself
    claims[3]["calculation"] = "K7"
    claims[3]["question"] = 99
    claims.append(dict(claims[1]))                         # duplicate key
    out, _ = run(conn, policy, a, output(
        claims,
        [calculation(result="86.0"), calculation("K2", "__import__('os')"), calculation("K3", "preco * 2", inputs=[("preco", "1", "C9")]),
         calculation("K4", "preco * 2", inputs=[("preco", "3502899.90", "C1"), ("base", "4100000.00", "C2")])],
        hypotheses=[{"hypothesis": 1, "status": "supported", "reason": "x", "claims": []}, {"hypothesis": 5, "status": "open", "reason": "", "claims": []}],
        source_relations=[{"refs": ["doc:nope", "radar:item:itm_a1"], "relation": "cites", "note": ""}],
        triggers=["named_company_contract_change", "made_up"],
    ))
    reasons = " | ".join(r["reason"] for r in out.analysis["rejected"])
    for expected in ("no such evidence", "dependency cycle", "no such claim", "cannot depend on itself", "no such calculation", "no such question",
                     "duplicate or empty key", "stated result '86.0', computed 85.4; computed value kept", "not allowed in a calculation",
                     "cites claim 'C9'", "inputs not used", "supported without a claim", "no such hypothesis", "at least two refs",
                     "not a trigger in the policy"):
        assert expected in reasons, expected
    assert [k["key"] for k in workspace.calculations(conn, a["id"])] == ["K1"]
    claims = {c["key"]: c for c in workspace.claims(conn, a["id"])}
    assert claims["C1"]["depends_on"] == [] and len(claims["C1"]["evidence"]) == 1
    assert conn.execute("SELECT status FROM hypothesis").fetchone()["status"] == "open"
    assert out.check_run["passed"] and out.state == "drafting"       # what was left still stands on its evidence


def test_failed_checks_keep_the_assignment_in_verifying_and_are_shown_to_the_next_analysis(conn, policy, case):
    a, ev = case
    bad = [
        claim("C1", "O contrato foi celebrado por 3.502.899,90 euros."),                                        # no evidence
        claim("C2", "A prorrogação aprovada foi de 60 dias.", evidence=[(ev["ext"], "supports")]),              # wrong number
        claim("C3", "A obra custará cerca de 4 milhões de euros.", "estimate"),                                 # no calculation
        claim("C4", "A câmara atribui o atraso aos materiais.", "attributed", evidence=[(ev["cause"], "supports")]),   # nobody named
        claim("C5", "O atraso deve-se a erros do projeto.", "contested", evidence=[(ev["opp"], "supports")]),   # one side only
        claim("C6", "O prazo parece ter sido ultrapassado.", "inference"),                                      # derived from nothing
        claim("C7", "O atraso pode ter custos para o município.", "hypothesis", depends_on=["C2"]),             # rests on a failing claim
        claim("C8", "O prazo de execução era de 100 dias.", evidence=[(ev["days"], "supports")]),              # sound
    ]
    out, _ = run(conn, policy, a, output(bad))
    assert not out.check_run["passed"] and out.state == "verifying"
    support = by_subject(out.check_run, "support")
    assert {k for k, r in support.items() if r["status"] == "fail"} == {"C1", "C3", "C4", "C5", "C6"}
    numbers = by_subject(out.check_run, "numbers_match")
    assert numbers["C2"]["status"] == "fail" and "60" in numbers["C2"]["detail"]
    assert numbers["C1"]["status"] == "fail" and numbers["C8"]["status"] == "pass"
    status = {c["key"]: c["check_status"] for c in workspace.claims(conn, a["id"])}
    assert status == {"C1": "failed", "C2": "failed", "C3": "failed", "C4": "failed", "C5": "failed", "C6": "failed", "C7": "failed", "C8": "passed"}
    assert "material_contradiction" in out.analysis["human_review_triggers"]      # set by code for a contested claim

    # A second analysis is told what failed, replaces the claims, and moves on when it passes.
    out2, model = run(conn, policy, a, output(good_claims(ev), [calculation()]))
    prev = sent(model)["previous_analysis"]
    assert prev["version"] == 1 and len(prev["claims"]) == 8
    assert {"check": "numbers_match", "subject": "C2", "detail": numbers["C2"]["detail"]} in prev["check_failures"]
    assert out2.analysis["version"] == 2 and out2.check_run["passed"] and out2.state == "drafting"
    assert len(workspace.claims(conn, a["id"])) == 6 and len(workspace.claims(conn, a["id"], version=1)) == 8


def test_numbers_in_an_inference_warn_rather_than_fail(conn, policy, case):
    a, ev = case
    out, _ = run(conn, policy, a, output([
        claim("C1", "A câmara aprovou a prorrogação do prazo de execução por 45 dias.", evidence=[(ev["ext"], "supports")]),
        claim("C2", "A obra terá terminado 30 dias depois do previsto.", "inference", depends_on=["C1"]),
        claim("C3", "A obra atrasou.", "inference", depends_on=["C1"]),
    ]))
    assert out.check_run["passed"] and out.state == "drafting"
    assert by_subject(out.check_run, "numbers_match")["C2"]["status"] == "warn"
    language = by_subject(out.check_run, "class_language")
    assert language["C2"]["status"] == "pass" and language["C3"]["status"] == "warn" and "C1" not in language


def test_sources_that_share_an_origin_count_once(conn, policy, case):
    a, ev = case
    c4 = claim("C4", "A câmara aprovou a prorrogação do prazo por 45 dias.", evidence=[(ev["ext"], "supports"), (ev["news"], "supports")])
    c5 = claim("C5", "A prorrogação foi de 45 dias e deve-se, segundo a ata, a atrasos no fornecimento de materiais.", "attributed",
               evidence=[(ev["ext"], "supports"), (ev["cause"], "supports")], attributed_to="CME")
    news_ref = sent(run(conn, policy, a, output([c4, c5]))[1])["sources"][1]["ref"]
    first = workspace.get_check_run(conn, a["id"])
    independence = by_subject(first, "independence")
    assert independence["C4"]["status"] == "pass"
    assert independence["C5"]["status"] == "warn" and "same archived file" in independence["C5"]["detail"]

    # The analysis may say what code cannot see: the newspaper cites the minutes.
    ata_ref = f"doc:{conn.execute('SELECT source_document_id AS d FROM evidence WHERE id = %s', (ev['ext'],)).fetchone()['d']}"
    assert news_ref != ata_ref
    workspace.transition(conn, a["id"], "verifying", "again", "test")
    out, _ = run(conn, policy, a, output([c4, c5], source_relations=[{"refs": [ata_ref, news_ref], "relation": "cites", "note": "cita a ata"}]))
    r = by_subject(out.check_run, "independence")["C4"]
    assert r["status"] == "warn" and "1 independent origin(s)" in r["detail"] and "analysis: cites (cita a ata)" in r["detail"]
    assert out.check_run["passed"]                               # a warning is for the reviewer; it does not block


def test_quotes_are_re_read_from_the_archive_and_from_news_radar(conn, policy, case):
    a, ev = case
    out, _ = run(conn, policy, a, output(good_claims(ev), [calculation()]), radar=None)
    skipped = results(out.check_run, "quote_exists", "skip")
    assert [r["subject_id"] for r in skipped] == [ev["item"]] and out.check_run["passed"]

    doc = conn.execute("SELECT d.* FROM source_document d JOIN evidence e ON e.source_document_id = d.id WHERE e.id = %s", (ev["price"],)).fetchone()
    conn.execute("UPDATE source_document SET text = replace(text, '3.502.899,90', '3.602.899,90') WHERE id = %s", (doc["id"],))

    class ChangedRadar(ResearchRadar):
        def get_item(self, item_id):
            item = super().get_item(item_id)
            return item and type(item)(**{**item.__dict__, "text": "Texto alterado depois da investigação, sem relação com o anterior."})

    run2 = checks.run(conn, a["id"], policy=policy, radar=ChangedRadar())
    failed = {r["subject_id"]: r["detail"] for r in results(run2, "quote_exists", "fail")}
    assert set(failed) == {ev["price"], ev["item"]} and "has changed" in failed[ev["item"]]
    status = {c["key"]: c["check_status"] for c in workspace.claims(conn, a["id"])}
    # C1 cites the changed text; C3 is computed from C1; C4 cites the changed record; C6 depends on C4.
    assert status == {"C1": "failed", "C2": "passed", "C3": "failed", "C4": "failed", "C5": "passed", "C6": "failed"}

    conn.execute("UPDATE source_document SET text = %s WHERE id = %s", (doc["text"], doc["id"]))
    open(doc["path"], "wb").write(b"tampered")
    run3 = checks.run(conn, a["id"], policy=policy, radar=ResearchRadar())
    assert all("archived file missing or changed" in r["detail"] for r in results(run3, "quote_exists", "fail"))
    assert len(results(run3, "quote_exists", "fail")) == 5       # every quote from that file


def test_a_stored_calculation_is_re_run_and_its_inputs_traced_to_claims(conn, policy, case):
    a, ev = case
    claims = good_claims(ev)
    out, _ = run(conn, policy, a, output(claims, [calculation(inputs=[("preco", "3502899.90", "C1"), ("base", "4000000.00", "C2")], result="87.6")]))
    (r,) = results(out.check_run, "calculation_holds")
    assert r["status"] == "fail" and "input base = 4000000.00 is not a number in claim C2" in r["detail"]
    assert by_subject(out.check_run, "numbers_match")["C3"]["status"] == "fail"      # 85,4 is not what the calculation gives
    assert out.state == "verifying"

    out2, _ = run(conn, policy, a, output(claims, [calculation()]))
    assert out2.check_run["passed"]
    conn.execute("UPDATE calculation SET result = 90 WHERE analysis_id = %s", (out2.analysis["id"],))
    run3 = checks.run(conn, a["id"], policy=policy, radar=ResearchRadar())
    (r,) = results(run3, "calculation_holds")
    assert r["status"] == "fail" and "re-run gives 85.43" in r["detail"] and not run3["passed"]


def test_a_documented_fact_cannot_be_computed_from_an_inference(conn, policy, case):
    a, ev = case
    out, _ = run(conn, policy, a, output([
        claim("C1", "A câmara aprovou a prorrogação do prazo de execução por 45 dias.", evidence=[(ev["ext"], "supports")]),
        claim("C2", "O prazo inicial terá sido de 100 dias.", "inference", evidence=[(ev["days"], "context")]),
        claim("C3", "O prazo total é de 145 dias.", depends_on=["C1", "C2"], calculation="K1"),
    ], [calculation(expression="a + b", inputs=[("a", "45", "C1"), ("b", "100", "C2")], result="145", decimals=0)]))
    r = by_subject(out.check_run, "support")["C3"]
    assert r["status"] == "fail" and "not documented (C2)" in r["detail"]


def test_claims_affected_by_a_piece_of_evidence_are_found_through_dependencies(conn, policy, case):
    a, ev = case
    run(conn, policy, a, output(good_claims(ev), [calculation()]))
    affected = workspace.affected_by_evidence(conn, ev["base"])
    assert [(c["key"], c["distance"]) for c in affected] == [("C2", 0), ("C3", 1)]
    assert [(c["key"], c["distance"]) for c in workspace.affected_by_evidence(conn, ev["ext"])] == [("C4", 0), ("C6", 1)]
    assert workspace.affected_by_evidence(conn, ev["opp"]) == []


def test_analyse_needs_a_researched_assignment_and_checks_need_an_analysis(conn, policy):
    a = planned(conn, policy)
    with pytest.raises(ValueError, match="analyse works from analysing, verifying"):
        engine.analyse(conn, FakeModel(), None, a["id"], policy=policy, default_model=MODEL)
    with pytest.raises(LookupError, match="no analysis"):
        checks.run(conn, a["id"], policy=policy)
    with pytest.raises(LookupError):
        engine.analyse(conn, FakeModel(), None, "asg_missing", policy=policy, default_model=MODEL)


def test_running_the_checks_again_does_not_move_an_assignment_that_has_moved_on(conn, policy, case):
    a, ev = case
    out, _ = run(conn, policy, a, output(good_claims(ev), [calculation()]))
    assert out.state == "drafting"
    conn.execute("UPDATE calculation SET result = 1")
    again = engine.verify(conn, a["id"], policy=policy, radar=ResearchRadar())
    assert not again["passed"] and workspace.get_assignment(conn, a["id"])["state"] == "drafting"
    assert conn.execute("SELECT count(*) AS n FROM check_run").fetchone()["n"] == 2


def test_the_analysis_skill_example_is_consistent_with_the_checks_it_will_face():
    ex = skills.load("analysis").examples[0]["output"]
    keys = {c["key"] for c in ex["claims"]}
    assert all(set(c["depends_on"]) <= keys for c in ex["claims"])
    assert skills.check_case(ex, {"min_items": {"claims": 3, "calculations": 1}, "any_item": {"claims": {"class": "attributed"}}}) == []
