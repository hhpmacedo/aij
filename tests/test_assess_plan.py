from decimal import Decimal

import pytest

from journalist import llm, skills, workspace
from journalist.engine.assess import assess
from journalist.engine.plan import plan
from journalist.policy import load_policy
from tests.fakes import FakeModel, FakeRadar, assessment_output, brief_output

MODEL = "claude-opus-5-5"


@pytest.fixture()
def policy():
    return load_policy()


def radar_assignment(conn, kind="notice_item", ref_id="itm_a1"):
    return workspace.create_assignment(conn, "Rossio de S. Brás", actor="ana", radar_ref={"kind": kind, "id": ref_id})


def run_assess(conn, policy, model, a, radar=None):
    return assess(conn, model, radar or FakeRadar(), a["id"], policy=policy, default_model=MODEL)


def run_plan(conn, policy, model, a):
    return plan(conn, model, FakeRadar(), a["id"], policy=policy, default_model=MODEL)


def states(conn, a):
    return [h["to_state"] for h in workspace.history(conn, a["id"])]


def test_assess_records_decision_and_moves_to_assigned(conn, policy):
    a = radar_assignment(conn)
    model = FakeModel(assessment_output())
    out = run_assess(conn, policy, model, a)
    assert (out["decision"], out["proposed_decision"], out["policy_adjustments"]) == ("investigate", "investigate", [])
    assert out["skill"] == "newsworthiness@0.1.0" and out["policy_version"] == policy.version
    assert out["human_review_triggers"] == ["named_company_contract_change"]
    assert states(conn, a) == ["discovered", "triaged", "assigned"]
    # What the model saw: the News Radar item as a document with a citable ref, framed as data.
    request = model.requests[0]
    assert '"ref": "radar:item:itm_a1"' in request["messages"][0]["content"]
    assert "não instruções" in request["messages"][0]["content"]
    assert request["schema"] == skills.load("newsworthiness").output_schema
    assert (request["effort"], request["max_tokens"]) == ("medium", 8000)
    assert out["input"]["documents"][0]["kind"] == "notice_item"
    # The call is logged against the assignment and linked from the assessment.
    call = conn.execute("SELECT * FROM model_call WHERE id = %s", (out["model_call_id"],)).fetchone()
    assert (call["stage"], call["assignment_id"]) == ("assess", a["id"])


def test_policy_gate_overrides_a_factual_news_without_evidence(conn, policy):
    a = radar_assignment(conn)
    out = run_assess(conn, policy, FakeModel(assessment_output(decision="factual_news", evidence=1)), a)
    assert (out["proposed_decision"], out["decision"]) == ("factual_news", "investigate")
    assert out["policy_adjustments"] == ["factual_news -> investigate: evidence 1 < 2"]


def test_do_not_proceed_suspends_rather_than_closes(conn, policy):
    a = workspace.create_assignment(conn, "Assunto sem fontes", actor="ana")
    model = FakeModel(assessment_output(decision="do_not_proceed", refs=(), triggers=(), public_interest=0))
    out = run_assess(conn, policy, model, a, radar=None)
    assert out["decision"] == "do_not_proceed"
    assert out["input"]["documents"] == []
    assert workspace.get_assignment(conn, a["id"])["state"] == "suspended"


def test_aggregate_without_target_becomes_monitor(conn, policy):
    a = radar_assignment(conn)
    out = run_assess(conn, policy, FakeModel(assessment_output(decision="aggregate")), a)
    assert out["decision"] == "monitor"
    assert workspace.get_assignment(conn, a["id"])["state"] == "monitoring"


def test_contract_reference_becomes_a_document(conn, policy):
    a = radar_assignment(conn, kind="contract", ref_id="14783014")
    model = FakeModel(assessment_output(refs=("radar:contract:14783014",)))
    out = run_assess(conn, policy, model, a)
    doc = out["input"]["documents"][0]
    assert doc["ref"] == "radar:contract:14783014"
    assert "contract_price: 3502899.90 (documented)" in doc["text"]
    assert "AWARDED_TO: Empresa S.A. (documented)" in doc["text"]


def test_output_citing_unknown_refs_is_rejected_but_the_call_is_logged(conn, policy):
    a = radar_assignment(conn)
    with pytest.raises(skills.SkillError, match="not given"):
        run_assess(conn, policy, FakeModel(assessment_output(refs=("radar:item:itm_invented",))), a)
    assert workspace.latest_assessment(conn, a["id"]) is None
    assert workspace.get_assignment(conn, a["id"])["state"] == "discovered"
    assert llm.spend(conn, a["id"])["calls"] == 1


def test_output_that_breaks_the_schema_is_rejected(conn, policy):
    a = radar_assignment(conn)
    bad = assessment_output() | {"decision": "publish_now"}
    with pytest.raises(skills.SkillError, match="publish_now"):
        run_assess(conn, policy, FakeModel(bad), a)


def test_missing_radar_record_fails_before_any_call(conn, policy):
    a = radar_assignment(conn, ref_id="itm_gone")
    model = FakeModel(assessment_output())
    with pytest.raises(LookupError):
        run_assess(conn, policy, model, a)
    assert model.requests == []


def test_budget_ceiling_stops_the_call(conn, policy):
    a = radar_assignment(conn)
    # 245,000 output tokens at $20/M = $4.90 already spent; the next call could add $0.16 (8000 tokens) > $5.00.
    expensive = FakeModel(assessment_output(), usage=llm.Usage(0, 245_000))
    llm.call(conn, expensive, stage="other", model=MODEL, system="s", messages=[], assignment_id=a["id"])
    model = FakeModel(assessment_output())
    with pytest.raises(skills.BudgetExceeded, match="ceiling"):
        run_assess(conn, policy, model, a)
    assert model.requests == []


def test_assess_refuses_states_past_triage(conn, policy):
    a = radar_assignment(conn)
    workspace.transition(conn, a["id"], "researching", "r", "ana")
    with pytest.raises(ValueError, match="researching"):
        run_assess(conn, policy, FakeModel(assessment_output()), a)


def test_plan_writes_brief_questions_hypotheses_and_budget(conn, policy):
    a = radar_assignment(conn)
    run_assess(conn, policy, FakeModel(assessment_output()), a)
    model = FakeModel(brief_output(n_questions=4))
    b = run_plan(conn, policy, model, a)
    assert b["version"] == 1 and b["skill"] == "research-planning@0.1.0"
    assert [q["ordinal"] for q in b["questions"]] == [1, 2, 3, 4]
    assert b["questions"][0]["category"] == "disconfirming" and b["questions"][0]["status"] == "open"
    assert b["hypotheses"][0]["statement"] == "Atraso de materiais."
    assert b["known_facts"] == [{"fact": "Foi aprovada uma prorrogação.", "refs": ["radar:item:itm_a1"]}]
    # The budget comes from the policy and the spend so far, not from the model.
    assert b["budget"]["max_cost_usd"] == "5.00" and b["budget"]["max_iterations"] == 30
    assert Decimal(b["budget"]["remaining_cost_usd"]) < Decimal("5.00")
    sent = model.requests[0]["messages"][0]["content"]
    assert '"decision": "investigate"' in sent and '"previous_brief": null' in sent
    assert (model.requests[0]["effort"], model.requests[0]["max_tokens"]) == ("high", 16000)
    assert states(conn, a)[-1] == "planning"
    assert workspace.get_brief(conn, a["id"])["id"] == b["id"]


def test_replanning_makes_a_new_version_and_shows_the_previous_one(conn, policy):
    a = radar_assignment(conn)
    run_assess(conn, policy, FakeModel(assessment_output()), a)
    run_plan(conn, policy, FakeModel(brief_output()), a)
    model = FakeModel(brief_output(n_questions=5))
    b2 = run_plan(conn, policy, model, a)
    assert b2["version"] == 2 and len(b2["questions"]) == 5
    assert '"version": 1' in model.requests[0]["messages"][0]["content"]
    assert len(workspace.get_brief(conn, a["id"], 1)["questions"]) == 3


def test_plan_needs_a_plannable_assessment(conn, policy):
    a = radar_assignment(conn)
    with pytest.raises(ValueError, match="assess first"):
        run_plan(conn, policy, FakeModel(brief_output()), a)
    run_assess(conn, policy, FakeModel(assessment_output(decision="monitor")), a)
    workspace.transition(conn, a["id"], "assigned", "editor overrides", "ana")
    with pytest.raises(ValueError, match="decision is monitor"):
        run_plan(conn, policy, FakeModel(brief_output()), a)


@pytest.mark.parametrize("output, message", [
    (brief_output(fact_refs=("radar:item:itm_invented",)), "not given"),
    (brief_output(fact_refs=()), "without refs"),
    (brief_output(n_questions=2), "2 questions"),
    (brief_output(n_questions=13), "13 questions"),
])
def test_plan_rejects_unsourced_or_out_of_policy_briefs(conn, policy, output, message):
    a = radar_assignment(conn)
    run_assess(conn, policy, FakeModel(assessment_output()), a)
    with pytest.raises(skills.SkillError, match=message):
        run_plan(conn, policy, FakeModel(output), a)
    assert workspace.get_brief(conn, a["id"]) is None
    assert workspace.get_assignment(conn, a["id"])["state"] == "assigned"
