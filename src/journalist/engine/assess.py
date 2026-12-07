"""Triage (PRD §9.2, §9.3): assess an assignment's subject, apply the policy's gates, record the decision, move state."""

import psycopg
from psycopg.types.json import Jsonb

from journalist import llm, skills, workspace
from journalist.engine import context
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient

SKILL = "newsworthiness"
ASSESSABLE = ("discovered", "triaged", "monitoring", "suspended")


def assess(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    radar: RadarClient | None,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    skill: skills.Skill | None = None,
) -> dict:
    """Run the newsworthiness skill on an assignment and return the stored assessment."""
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] not in ASSESSABLE:
        raise ValueError(f"assignment {assignment_id} is {assignment['state']}; assess works from {', '.join(ASSESSABLE)}")
    skill = skill or skills.load(SKILL)
    candidate = workspace.candidate_for(conn, assignment)
    docs = context.documents(radar, assignment["radar_ref"])
    data = {"subject": assignment["subject"], "origin": assignment["origin"], "documents": docs}

    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=assignment_id)
    out = result.output
    unknown = set(out["evidence_refs"]) - context.refs(docs)
    if unknown:
        raise skills.SkillError(f"{skill.ref} cited refs it was not given: {sorted(unknown)}")

    scores = {d: v["score"] for d, v in out["scores"].items()}
    triggers = sorted(set(out["human_review_triggers"]))
    decision, adjustments = policy.apply_gates(out["decision"], scores)
    if decision == "aggregate" and not out["aggregate_with"].strip():
        adjustments.append("aggregate -> monitor: no subject to aggregate with")
        decision = "monitor"
    routing = sorted(set(triggers) & set(policy.data["assessment"]["route_to_human_on"]))
    if routing and decision != "route_to_human":
        adjustments.append(f"{decision} -> route_to_human: policy routes {', '.join(routing)}")
        decision = "route_to_human"

    assessment_id = new_id("asm")
    actor = skill.ref
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO assessment (id, candidate_id, assignment_id, skill, policy_version, model_call_id, input, output, scores,
                                    proposed_decision, decision, reason, policy_adjustments, human_review_triggers, aggregate_with)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                assessment_id, candidate["id"], assignment_id, skill.ref, policy.version, result.model_call_id,
                Jsonb(data), Jsonb(out), Jsonb(out["scores"]), out["decision"], decision, out["reason"],
                Jsonb(adjustments), Jsonb(triggers), out["aggregate_with"].strip() or None,
            ),
        )
        if assignment["state"] != "triaged":
            workspace.transition(conn, assignment_id, "triaged", f"assessed {assessment_id}: {decision}", actor)
        target = policy.next_state(decision)
        if target != "triaged":
            workspace.transition(conn, assignment_id, target, f"decision {decision} ({assessment_id})", actor)
    return conn.execute("SELECT * FROM assessment WHERE id = %s", (assessment_id,)).fetchone()
