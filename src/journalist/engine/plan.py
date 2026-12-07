"""Research planning (PRD §10): turn an assessed assignment into a versioned brief with questions and hypotheses."""

from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from journalist import llm, skills, workspace
from journalist.engine import context
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient

SKILL = "research-planning"
PLANNABLE_STATES = ("assigned", "planning")


def plan(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    radar: RadarClient | None,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    skill: skills.Skill | None = None,
) -> dict:
    """Write the next brief version for an assignment and return it with its questions and hypotheses."""
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] not in PLANNABLE_STATES:
        raise ValueError(
            f"assignment {assignment_id} is {assignment['state']}; plan works from {', '.join(PLANNABLE_STATES)} (run assess first)"
        )
    assessment = workspace.latest_assessment(conn, assignment_id)
    if assessment is None or not policy.plannable(assessment["decision"]):
        decision = assessment["decision"] if assessment else "none"
        raise ValueError(f"latest assessment decision is {decision}; plan needs one of {policy.data['assessment']['plannable']}")
    skill = skill or skills.load(SKILL)
    docs = context.documents(radar, assignment["radar_ref"])
    previous = workspace.get_brief(conn, assignment_id)
    planning = policy.data["planning"]
    spent = Decimal(llm.spend(conn, assignment_id)["cost_usd"])
    budget = {
        "max_cost_usd": str(policy.max_cost_usd),
        "remaining_cost_usd": str(max(policy.max_cost_usd - spent, Decimal(0))),
        "max_iterations": int(policy.data["budget"]["max_iterations"]),
        "max_tool_calls": int(policy.data["budget"]["max_tool_calls"]),
        "min_questions": int(planning["min_questions"]),
        "max_questions": int(planning["max_questions"]),
    }
    data = {
        "subject": assignment["subject"],
        "assessment": {
            "decision": assessment["decision"],
            "reason": assessment["reason"],
            "scores": assessment["scores"],
            "open_questions": assessment["output"]["open_questions"],
            "human_review_triggers": assessment["human_review_triggers"],
        },
        "documents": docs,
        "budget": budget,
        "previous_brief": _previous(previous),
    }

    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=assignment_id)
    out = result.output
    cited = {r for f in out["known_facts"] for r in f["refs"]}
    unknown = cited - context.refs(docs)
    if unknown:
        raise skills.SkillError(f"{skill.ref} cited refs it was not given: {sorted(unknown)}")
    unsourced = [f["fact"] for f in out["known_facts"] if not f["refs"]]
    if unsourced:
        raise skills.SkillError(f"{skill.ref} listed known facts without refs: {unsourced[:3]}")
    n = len(out["questions"])
    if not budget["min_questions"] <= n <= budget["max_questions"]:
        raise skills.SkillError(f"{skill.ref} wrote {n} questions; policy allows {budget['min_questions']}-{budget['max_questions']}")

    version = (previous["version"] + 1) if previous else 1
    brief_id = new_id("brf")
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO brief (id, assignment_id, version, assessment_id, skill, policy_version, model_call_id, input, output,
                               subject, relevance, main_question, known_facts, unknowns, potential_sources, methods,
                               limitations, editorial_risks, budget, completion_criteria)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                brief_id, assignment_id, version, assessment["id"], skill.ref, policy.version, result.model_call_id,
                Jsonb(data), Jsonb(out), out["subject"], out["relevance"], out["main_question"], Jsonb(out["known_facts"]),
                Jsonb(out["unknowns"]), Jsonb(out["potential_sources"]), Jsonb(out["methods"]), Jsonb(out["limitations"]),
                Jsonb(out["editorial_risks"]), Jsonb(budget), Jsonb(out["completion_criteria"]),
            ),
        )
        for i, q in enumerate(out["questions"], 1):
            conn.execute(
                """
                INSERT INTO question (id, assignment_id, brief_id, ordinal, text, category, priority, rationale, suggested_sources)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (new_id("qst"), assignment_id, brief_id, i, q["text"], q["category"], q["priority"], q["rationale"], Jsonb(q["suggested_sources"])),
            )
        for i, h in enumerate(out["hypotheses"], 1):
            conn.execute(
                """
                INSERT INTO hypothesis (id, assignment_id, brief_id, ordinal, statement, would_support, would_refute)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (new_id("hyp"), assignment_id, brief_id, i, h["statement"], Jsonb(h["would_support"]), Jsonb(h["would_refute"])),
            )
        workspace.transition(conn, assignment_id, "planning", f"brief v{version} ({brief_id})", skill.ref)
    return workspace.get_brief(conn, assignment_id, version)


def _previous(brief: dict | None) -> dict | None:
    if brief is None:
        return None
    return {
        "version": brief["version"],
        "main_question": brief["main_question"],
        "known_facts": brief["known_facts"],
        "unknowns": brief["unknowns"],
        "questions": [q["text"] for q in brief["questions"]],
    }
