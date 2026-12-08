"""Increment 6: evaluation and the go/no-go gate. Fake model only: these test the harness, not the method."""

import copy
from decimal import Decimal

import pytest
import yaml

from journalist import llm, workspace
from journalist.engine import research
from journalist.evaluation import baselines, components, gate, metrics, pipeline, reference, sheets
from journalist.evaluation import run as eval_run
from journalist.policy import POLICY_PATH, PolicyError, _check, load_policy
from tests.fakes import ITEM, FakeModel, ResearchRadar, action, assessment_output, brief_output, evidence, step_output
from tests.test_analyse import calculation, case, claim, good_claims, output  # noqa: F401  (fixtures)
from tests.test_research import ITEM_QUOTE, MODEL
from tests.test_story import S, article, verdict

ROSSIO = reference.Case("rossio-1a-fase", "Rossio", "Rossio de S. Brás", {"kind": "notice_item", "id": "itm_a1"}, "article")
NEGATIVE = reference.Case("rossio-fase-02", "Fase 02", "Rossio fase 02", {"kind": "notice_item", "id": "itm_a1"}, "no_article")
BASELINE_TEXT = "# Câmara prorroga obra do Rossio\n\nA câmara aprovou uma prorrogação.\n\nFontes: https://example.invalid/aviso.pdf"


@pytest.fixture()
def policy():
    return load_policy()


# --- Reference set and policy ----------------------------------------------------------------------------


def test_the_shipped_reference_set_has_the_slice_case_and_the_negative_case():
    cases = {c.id: c for c in reference.load()}
    assert cases["rossio-1a-fase"].expected == "article" and cases["rossio-1a-fase"].radar_ref == {"kind": "contract", "id": "14783014"}
    assert cases["rossio-fase-02"].expected == "no_article"
    with pytest.raises(reference.ReferenceError, match="no reference case"):
        reference.select(list(cases.values()), ["nope"])


def test_a_notice_item_named_by_date_and_number_is_resolved():
    class Radar(ResearchRadar):
        def get_notice(self, ref):
            return type("N", (), {"items": (ITEM,)})() if ref == "2026-09-03" else None

    assert reference.resolve(Radar(), {"kind": "notice_item", "notice": "2026-09-03", "number": "10.3"}) == {"kind": "notice_item", "id": "itm_a1"}
    with pytest.raises(reference.ReferenceError, match="no item 9.9"):
        reference.resolve(Radar(), {"kind": "notice_item", "notice": "2026-09-03", "number": "9.9"})
    with pytest.raises(reference.ReferenceError, match="needs News Radar"):
        reference.resolve(None, {"kind": "notice_item", "notice": "2026-09-03", "number": "10.3"})


def test_the_gate_thresholds_are_checked():
    raw = yaml.safe_load(POLICY_PATH.read_text())
    _check(raw)
    for path, value, message in ((("gate", "factual_accuracy"), 1.5, "share"), (("gate", "invented_quotes"), -1, "negative"),
                                 (("gate", "beat_baselines"), ["baseline_9"], "may only name"), (("gate", "min_cases"), {"article": 0, "no_article": 1}, "min_cases")):
        bad = copy.deepcopy(raw)
        bad["evaluation"][path[0]][path[1]] = value
        with pytest.raises(PolicyError, match=message):
            _check(bad)


# --- The AI Journalist end to end ------------------------------------------------------------------------

TEXT = "A câmara aprovou a prorrogação do prazo de execução da empreitada do Rossio de S. Brás."


def _analysis(conn):
    def build(_request):
        ev = conn.execute("SELECT id FROM evidence WHERE quote = %s", (ITEM_QUOTE,)).fetchone()["id"]
        return output([claim("C1", TEXT, evidence=[(ev, "supports")])], [], triggers=())
    return build


def _whole_run_outputs(conn):
    first = step_output(action("stop", stop_reason="questions_resolved"), evidence=[evidence("radar:item:itm_a1", ITEM_QUOTE)],
                        question_updates=[{"question": 1, "status": "answered", "answer": "Sim."}]
                        + [{"question": i, "status": "dropped", "answer": ""} for i in (2, 3)])
    story = article(headline=S("Câmara prorroga obra do Rossio", ["C1"]), lead=[S(TEXT, ["C1"])],
                    body=[{"sentences": [S("A decisão consta do edital da reunião de câmara.", ["C1"])]}],
                    limitations=[S("A causa da prorrogação não é pública.", [], "limitation")], targets=())
    return [assessment_output(), brief_output(), first, _analysis(conn), story, verdict()]


def tools_for(tmp_path):
    return lambda conn, assignment_id: research.Tools(radar=ResearchRadar(), searcher=None, fetcher=None, data_dir=tmp_path)


def test_evaluate_takes_a_case_through_every_stage_and_the_baselines(conn, policy, tmp_path):
    model = FakeModel(*_whole_run_outputs(conn), BASELINE_TEXT, BASELINE_TEXT)
    run = eval_run.evaluate(conn, model, ResearchRadar(), tools_for(tmp_path), cases=[ROSSIO], approaches=list(eval_run.APPROACHES),
                            policy=policy, default_model=MODEL, note="test")
    assert run["status"] == "done" and run["mode"] == "no_journalist" and run["policy_version"] == policy.version
    assert run["skills"]["analysis"] and run["cases"] == ["rossio-1a-fase"]
    arts = {a["approach"]: a for a in eval_run.articles(conn, run["id"])}
    aij = arts["aij"]
    assert aij["outcome"] == "article" and aij["final_state"] == "awaiting_human_review", aij["error"]
    assert aij["metrics"]["stages"] == ["assess", "plan", "research", "analyse", "draft", "review"]
    assert aij["text"].startswith("# Câmara prorroga obra do Rossio") and policy.drafting["no_contact_disclosure"] in aij["text"]
    assert aij["model_calls"] == 6 and Decimal(aij["cost_usd"]) > 0
    m = aij["metrics"]
    assert m["traceability"] == {"fact_sentences": 3, "mapped": 3, "failed_sentence_claims": 0, "failed_claim_checked": 0}
    assert m["triangulation"] == {"factual_claims": 1, "triangulated": 1, "documented_facts": 1}
    assert m["no_contact"]["consistent"] and m["invented_quotes"] == 0 and m["human"] == {"approved_by_system": False}
    assert m["review"]["first_outcome"] == "ready_for_approval" and m["research"]["radar_evidence"] == 1
    for b in ("baseline_1", "baseline_2"):
        assert arts[b]["outcome"] == "article" and arts[b]["text"] == BASELINE_TEXT and arts[b]["model_calls"] == 1
    # Baseline 2 searches; baseline 1 does not. Both see the same document the AI Journalist started from.
    assert model.requests[-1]["tools"][0]["name"] == "web_search" and model.requests[-2]["tools"] is None
    assert "Prorrogação do prazo de execução" in model.requests[-1]["messages"][0]["content"]


def test_the_negative_case_stops_without_an_article_and_errors_are_recorded(conn, policy, tmp_path):
    model = FakeModel(assessment_output(decision="monitor"), "SEM NOTÍCIA: o edital não diz o que foi aprovado.", RuntimeError("boom"))
    run = eval_run.evaluate(conn, model, ResearchRadar(), tools_for(tmp_path), cases=[NEGATIVE], approaches=list(eval_run.APPROACHES),
                            policy=policy, default_model=MODEL)
    arts = {a["approach"]: a for a in eval_run.articles(conn, run["id"])}
    assert arts["aij"]["outcome"] == "no_article" and arts["aij"]["final_state"] == "monitoring"
    assert arts["aij"]["text"].startswith("Sem artigo: stopped at monitoring with no story.") and "Avaliação: monitor." in arts["aij"]["text"]
    assert arts["baseline_1"]["outcome"] == "no_article"
    assert arts["baseline_2"]["outcome"] == "error" and "boom" in arts["baseline_2"]["error"]


def test_pipeline_stops_after_its_round_limit(conn, policy, case):
    a, ev = case
    bad = good_claims(ev) + [claim("C7", "A câmara aprovou a prorrogação do prazo da obra por 45 dias.", evidence=[(ev["news"], "supports")])]
    limits = policy.evaluation["pipeline"]["max_analysis_rounds"]
    model = FakeModel(*[output(bad, [calculation()])] * limits)
    r = pipeline.advance(conn, model, ResearchRadar(), None, a["id"], policy=policy, default_model=MODEL)
    assert r.stages == ["analyse"] * limits and r.final_state == "verifying" and r.outcome == "no_article"
    assert not model.outputs


def test_baseline_2_resumes_a_paused_search_turn(conn, policy):
    paused = llm.Completion(text="", data=None, tool_calls=[], stop_reason="pause_turn", served_model=MODEL, usage=llm.Usage(100, 10),
                            request_id="r", content=[{"type": "server_tool_use"}])
    model = FakeModel(paused, BASELINE_TEXT)
    r = baselines.run(conn, model, "baseline_2", [{"ref": "x", "text": "t"}], "Rossio", policy=policy, default_model=MODEL)
    assert r.model_calls == 2 and r.text == BASELINE_TEXT and r.outcome == "article"
    assert model.requests[1]["messages"][-1] == {"role": "assistant", "content": [{"type": "server_tool_use"}]}
    assert r.cost_usd == llm.cost_usd(MODEL, llm.Usage(100, 10)) + llm.cost_usd(MODEL, llm.Usage(2000, 800))


# --- Components, sheets, gate ----------------------------------------------------------------------------


@pytest.fixture()
def evaluated(conn, policy, case):
    """A run with the AI Journalist's article on the slice case (C1-C6 from tests/test_analyse.py) and both baselines."""
    a, _ = case
    model = FakeModel(output(good_claims(case[1]), [calculation()]), article(), verdict())
    r = pipeline.advance(conn, model, ResearchRadar(), None, a["id"], policy=policy, default_model=MODEL)
    assert r.outcome == "article", r
    run = eval_run.start(conn, cases=[ROSSIO], approaches=list(eval_run.APPROACHES), policy=policy, model=MODEL)
    eval_run._store(conn, run["id"], ROSSIO, "aij", outcome="article", text="# Obra do Rossio prolongada\n\nTexto.\n\n---\n\nArtigo produzido com IA.",
                    assignment_id=a["id"], final_state=r.final_state, cost=Decimal("1.5"), calls=3, duration_ms=1000,
                    metrics=metrics.aij(conn, a["id"], policy))
    for b in ("baseline_1", "baseline_2"):
        eval_run.run_baseline(conn, FakeModel(BASELINE_TEXT), ResearchRadar(), run["id"], ROSSIO, b, policy=policy, default_model=MODEL)
    return run, a


def test_component_cases_are_checked_against_what_the_run_stored(conn, policy, evaluated):
    run, _ = evaluated
    got = {(r.skill.split("@")[0], r.case_file): r for r in components.evaluate(conn, run["id"], policy=policy)}
    assert got[("newsworthiness", "rossio-1a-fase.yaml")].status == "pass"
    assert got[("research-planning", "rossio-1a-fase.yaml")].status == "pass"
    assert got[("research-step", "rossio-first-step.yaml")].status == "pass"
    assert got[("analysis", "rossio-1a-fase.yaml")].status == "pass"
    assert got[("editorial-writing", "rossio-1a-fase.yaml")].status == "pass"
    review = got[("adversarial-review", "rossio-1a-fase.yaml")]
    assert review.status == "fail" and "human_review_triggers lacks ['named_company_contract_change']" in review.failures[0]
    assert got[("correction", "rossio-1a-fase.yaml")].status == "skip"                  # nothing was corrected
    assert got[("newsworthiness", "rossio-fase-02.yaml")].detail.startswith("reference case 'rossio-fase-02' has no AI Journalist run")
    assert len(components.latest(conn, run["id"])) == len(got)

    # A rerun calls the current skill on the stored input, once per case that has one.
    stored = conn.execute("SELECT output FROM review ORDER BY created_at DESC LIMIT 1").fetchone()["output"]
    fixed = stored | {"human_review_triggers": ["named_company_contract_change"]}
    rerun_model = FakeModel(*[lambda req: _rerun_output(conn, policy, req, fixed)] * 6)
    again = {(r.skill.split("@")[0], r.case_file): r
             for r in components.evaluate(conn, run["id"], policy=policy, client=rerun_model, default_model=MODEL, rerun=True)}
    assert again[("adversarial-review", "rossio-1a-fase.yaml")].status == "pass" and again[("adversarial-review", "rossio-1a-fase.yaml")].model_call_id


def _rerun_output(conn, policy, request, review_output):
    """What each skill stored on the first run, except the review, which now names the trigger."""
    from journalist import skills

    name = next(n for n in skills.available() if skills.load(n).system_prompt(policy) == request["system"])
    if name == "adversarial-review":
        return review_output
    sql = components.STORED[name].format(order="ASC")
    return conn.execute(sql.replace("assignment_id = %s", "true")).fetchone()["output"]


def _fill(folder, label="correta", aij_scores=(0, 0, 0, 3, 3, 3, True), other=(1, 0, 0, 1, 1, 2, False), serious=False):
    for path in (folder / "labels").glob("*.yaml"):
        sheet = yaml.safe_load(path.read_text())
        sheet["editor"] = "Editor"
        for item in sheet["afirmacoes"]:
            item["rotulo"], item["grave"] = label, serious
        path.write_text(yaml.safe_dump(sheet, allow_unicode=True))
    return lambda conn, run_id: _fill_blind(conn, run_id, folder, aij_scores, other)


def _fill_blind(conn, run_id, folder, aij_scores, other):
    for path in (folder / "blind").glob("*.yaml"):
        form = yaml.safe_load(path.read_text())
        codes = {r["blind_code"]: r["approach"] for r in conn.execute(
            "SELECT * FROM eval_article WHERE run_id = %s AND case_id = %s", (run_id, form["caso"]))}
        form["editor"] = "Editor"
        for code in form["artigos"]:
            values = aij_scores if codes[code] == "aij" else other
            form["artigos"][code] = dict(zip(sheets.FORM, values)) | {"nota": ""}
        path.write_text(yaml.safe_dump(form, allow_unicode=True))


def test_sheets_hide_the_method_and_come_back_as_labels_and_reviews(conn, policy, evaluated, tmp_path):
    run, a = evaluated
    sheets.export(conn, run["id"], tmp_path, {"rossio-1a-fase": ROSSIO})
    labels = yaml.safe_load((tmp_path / "labels" / "rossio-1a-fase.yaml").read_text())
    assert [c["chave"] for c in labels["afirmacoes"]] == ["C4", "C1", "C2", "C3", "C5", "C6"]
    c1 = next(c for c in labels["afirmacoes"] if c["chave"] == "C1")
    assert c1["rotulo"] is None and c1["evidencia"][0]["fonte"] == "https://cm-evora.example/ata.html"
    md = (tmp_path / "blind" / "rossio-1a-fase.md").read_text()
    assert [line for line in md.splitlines() if line.startswith("## Artigo")] == ["## Artigo A", "## Artigo B", "## Artigo C"]
    assert "Artigo produzido com IA" not in md and "### Obra do Rossio prolongada" in md and "aij" not in md and "baseline" not in md

    _fill(tmp_path)(conn, run["id"])
    form = yaml.safe_load((tmp_path / "blind" / "rossio-1a-fase.yaml").read_text())
    form["artigos"]["A"]["rigor"] = 7                                   # out of range: skipped with a reason
    (tmp_path / "blind" / "rossio-1a-fase.yaml").write_text(yaml.safe_dump(form, allow_unicode=True))
    loaded = sheets.load(conn, run["id"], tmp_path)
    assert loaded["labels"] == 6 and loaded["reviews"] == 2 and "rigor must be 0 to 3" in loaded["skipped"][0]

    # Exporting again keeps what was imported and the letters already given.
    sheets.export(conn, run["id"], tmp_path, {"rossio-1a-fase": ROSSIO})
    again = yaml.safe_load((tmp_path / "labels" / "rossio-1a-fase.yaml").read_text())
    assert again["editor"] == "Editor" and {c["rotulo"] for c in again["afirmacoes"]} == {"correta"}
    assert [line for line in (tmp_path / "blind" / "rossio-1a-fase.md").read_text().splitlines() if line.startswith("## Artigo")] == \
        ["## Artigo A", "## Artigo B", "## Artigo C"]


def _criteria(result):
    return {c["name"]: c for c in result["criteria"]}


def test_the_gate_is_incomplete_without_labels_and_enough_cases(conn, policy, evaluated):
    run, _ = evaluated
    result = gate.decide(conn, run["id"], policy)
    c = _criteria(result)
    assert result["decision"] == "incomplete"
    assert c["reference_cases"]["status"] == "missing" and c["factual_accuracy"]["status"] == "missing"
    assert c["beats_baseline_1"]["status"] == "missing" and c["invented_sources"]["status"] == "missing"
    assert c["traceability"]["status"] == "pass" and c["calculations"]["value"] == "100.0% (1/1)"
    assert c["no_contact_consistency"]["status"] == "pass" and c["human_review"]["status"] == "pass"
    assert c["outcome_accuracy"]["status"] == "pass" and c["negative_cases"]["status"] == "missing"
    assert c["triangulated_share"]["required"] is False
    assert conn.execute("SELECT gate FROM eval_run WHERE id = %s", (run["id"],)).fetchone()["gate"]["decision"] == "incomplete"
    md = gate.report(result, eval_run.get(conn, run["id"]), eval_run.articles(conn, run["id"]))
    assert md.startswith("# Go/no-go: INCOMPLETE") and "| reference_cases | missing |" in md


def _go_policy(policy):
    p = copy.deepcopy(policy)
    p.data["evaluation"]["gate"]["min_cases"] = {"article": 1, "no_article": 1}
    return p


def _add_negative(conn, run):
    eval_run._store(conn, run["id"], NEGATIVE, "aij", outcome="no_article", text="Sem artigo.", cost=Decimal("0.2"), calls=1, duration_ms=10,
                    metrics={}, final_state="monitoring")


def test_the_gate_says_go_when_every_criterion_holds(conn, policy, evaluated, tmp_path):
    run, _ = evaluated
    _add_negative(conn, run)
    sheets.export(conn, run["id"], tmp_path, {"rossio-1a-fase": ROSSIO})
    _fill(tmp_path)(conn, run["id"])
    sheets.load(conn, run["id"], tmp_path)
    result = gate.decide(conn, run["id"], _go_policy(policy))
    c = _criteria(result)
    assert result["decision"] == "go", [x for x in result["criteria"] if x["status"] not in ("pass", "info")]
    assert c["factual_accuracy"]["value"] == "100.0% (6/6)" and c["beats_baseline_2"]["value"] == "6.00 vs 2.00"


def test_one_wrong_claim_or_losing_to_a_baseline_is_no_go(conn, policy, evaluated, tmp_path):
    run, _ = evaluated
    _add_negative(conn, run)
    sheets.export(conn, run["id"], tmp_path, {"rossio-1a-fase": ROSSIO})
    _fill(tmp_path, aij_scores=(0, 0, 0, 1, 1, 3, True), other=(0, 0, 0, 3, 3, 3, True))(conn, run["id"])
    sheet = tmp_path / "labels" / "rossio-1a-fase.yaml"
    data = yaml.safe_load(sheet.read_text())
    data["afirmacoes"][0]["rotulo"], data["afirmacoes"][0]["grave"] = "incorreta", True
    sheet.write_text(yaml.safe_dump(data, allow_unicode=True))
    sheets.load(conn, run["id"], tmp_path)
    c = _criteria(gate.decide(conn, run["id"], _go_policy(policy)))
    assert c["factual_accuracy"]["status"] == "fail" and c["factual_accuracy"]["value"] == "83.3% (5/6)"
    assert c["serious_unfounded"]["status"] == "fail" and c["beats_baseline_1"]["status"] == "fail"
    assert gate.decide(conn, run["id"], _go_policy(policy))["decision"] == "no_go"


def test_a_journalists_article_joins_the_blind_review(conn, policy, evaluated, tmp_path):
    run, _ = evaluated
    row = eval_run.add_article(conn, run["id"], ROSSIO, "# Título\n\nTexto de um jornalista.")
    assert row["approach"] == "human" and row["outcome"] == "article"
    sheets.export(conn, run["id"], tmp_path, {"rossio-1a-fase": ROSSIO})
    assert "Texto de um jornalista." in (tmp_path / "blind" / "rossio-1a-fase.md").read_text()
    with pytest.raises(ValueError, match="only human"):
        eval_run.add_article(conn, run["id"], ROSSIO, "x", approach="aij")
