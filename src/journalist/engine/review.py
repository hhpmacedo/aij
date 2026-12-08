"""Critical review (PRD §17): one model call (`adversarial-review` skill) in its own context, shown the article sentence by
sentence, the claims with their original evidence quotes, the calculations, and the checks that did not pass. It is not
shown the drafting conversation, so it judges the text against the evidence and not against how it was written.

Code checks every sentence and claim the review cites, then decides the outcome: a review cannot send a version to
approval when its article or claim checks failed or when it has a blocking finding, and after the policy's number of
rounds asking for corrections a person decides instead. The outcome moves the assignment by the policy.
"""

from dataclasses import dataclass

import psycopg
from psycopg.types.json import Jsonb

from journalist import checks, llm, skills, workspace
from journalist.engine import context, story
from journalist.engine.draft import review_for_prompt
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient

SKILL = "adversarial-review"
REVIEWABLE = ("reviewing", "corrected")


@dataclass
class Outcome:
    review: dict
    state: str


def review(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    radar: RadarClient | None,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    skill: skills.Skill | None = None,
) -> Outcome:
    """Review the latest story version, record the review and move the assignment's state."""
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] not in REVIEWABLE:
        raise ValueError(f"assignment {assignment_id} is {assignment['state']}; review works from {', '.join(REVIEWABLE)}")
    version = workspace.get_story_version(conn, assignment_id)
    if version is None:
        raise ValueError(f"assignment {assignment_id} has no story; run draft first")
    article_run = workspace.latest_story_check_run(conn, version["id"]) or checks.run_story(conn, assignment_id, version["id"], policy=policy)
    claim_run = workspace.get_check_run(conn, assignment_id, workspace.latest_claim_check_run(conn, version["analysis_id"])["id"])
    analysis = conn.execute("SELECT * FROM analysis WHERE id = %s", (version["analysis_id"],)).fetchone()
    skill = skill or skills.load(SKILL)
    previous = conn.execute(
        "SELECT id FROM review WHERE assignment_id = %s ORDER BY created_at DESC, id DESC LIMIT 1", (assignment_id,)
    ).fetchone()
    data = {
        "subject": assignment["subject"],
        "main_question": (workspace.get_brief(conn, assignment_id) or {}).get("main_question", assignment["subject"]),
        "story": {
            "version": version["version"], "content_type": version["content_type"], "story_brief": version["story_brief"],
            "sentences": story.sentences_for_prompt(version), "information_request": version["information_request"],
            "notes_for_reviewer": version["notes_for_reviewer"],
        },
        "claims": story.claims_for_prompt(conn, analysis["id"], policy, only_passed=False),
        "calculations": story.calculations_for_prompt(conn, analysis["id"]),
        "analysis": story.analysis_for_prompt(analysis),
        "checks": {"article": _not_passed(article_run), "claims": _not_passed(claim_run)},
        "trigger_documents": _trigger_documents(radar, assignment),
        "previous_review": review_for_prompt(workspace.get_review(conn, assignment_id)) if previous else None,
    }

    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=assignment_id)
    out = result.output
    rejected: list[dict] = []
    ordinals = {s["ordinal"] for s in version["sentences"]}
    keys = {c["key"] for c in data["claims"]}
    findings = []
    for f in out["findings"]:
        bad_s = [n for n in f["sentences"] if n not in ordinals]
        bad_c = [k for k in f["claims"] if k not in keys]
        if bad_s or bad_c:
            rejected.append({"finding": f["detail"][:80], "sentences": bad_s, "claims": bad_c, "reason": "no such sentence or claim; reference dropped"})
        findings.append(f | {"sentences": [n for n in f["sentences"] if n in ordinals], "claims": [k for k in dict.fromkeys(f["claims"]) if k in keys]})
    gain = []
    for g in out["information_gain"]:
        if g["claim"] in keys:
            gain.append(g)
        else:
            rejected.append({"information_gain": g["claim"], "reason": "no such claim"})
    triggers = list(dict.fromkeys([t for t in analysis["human_review_triggers"] if t in policy.triggers]
                                  + [t for t in out["human_review_triggers"] if t in policy.triggers]))
    for t in set(out["human_review_triggers"]) - set(policy.triggers):
        rejected.append({"human_review_trigger": t, "reason": "not a trigger in the policy"})

    outcome, adjustments = out["outcome"], []
    if outcome == "ready_for_approval":
        if not article_run["passed"] or not claim_run["passed"]:
            failed = [n for n, r in (("article", article_run), ("claim", claim_run)) if not r["passed"]]
            outcome = "requires_corrections"
            adjustments.append(f"ready_for_approval -> requires_corrections: {' and '.join(failed)} checks failed")
        elif any(f["severity"] in policy.review["blocking_severities"] for f in findings):
            outcome = "requires_corrections"
            adjustments.append("ready_for_approval -> requires_corrections: the review has a blocking finding")
    target = policy.review["next_state"][outcome]
    if outcome == "requires_corrections" and not claim_run["passed"]:
        # Redrafting cannot fix claims that fail their checks (after a correction, say): analysis has to run again.
        target = policy.data["checks"]["next_state"]["failed"]
        adjustments.append(f"the claims failed their checks: to {target} for analysis, not to drafting")
    elif outcome == "requires_corrections":
        rounds = 1 + _correction_rounds(conn, assignment_id)
        if rounds >= int(policy.review["max_rounds"]):
            target = "awaiting_human_review"
            adjustments.append(f"{rounds} reviews asking for corrections since the last human action (policy {policy.review['max_rounds']}): a person decides")

    review_id = new_id("rvw")
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO review (id, assignment_id, story_version_id, check_run_id, skill, policy_version, model_call_id, input, output,
                                summary, proposed_outcome, outcome, adjustments, framework, information_gain, human_review_triggers, rejected)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (review_id, assignment_id, version["id"], article_run["id"], skill.ref, policy.version, result.model_call_id, Jsonb(data),
             Jsonb(out), out["summary"], out["outcome"], outcome, Jsonb(adjustments), Jsonb(out["framework"]), Jsonb(gain),
             Jsonb(triggers), Jsonb(rejected)),
        )
        for i, f in enumerate(findings, 1):
            conn.execute(
                """
                INSERT INTO review_finding (id, review_id, ordinal, question, severity, sentences, claims, detail, suggestion)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (new_id("fnd"), review_id, i, f["question"], f["severity"], Jsonb(f["sentences"]), Jsonb(f["claims"]), f["detail"], f["suggestion"]),
            )
        for fu in out["followups"]:
            if fu["what"].strip():
                conn.execute(
                    "INSERT INTO followup (id, assignment_id, story_version_id, review_id, what, why) VALUES (%s, %s, %s, %s, %s, %s)",
                    (new_id("fup"), assignment_id, version["id"], review_id, fu["what"].strip(), fu["why"]),
                )
        workspace.transition(conn, assignment_id, target,
                             f"review {review_id} of story v{version['version']}: {outcome}" + (f" ({'; '.join(adjustments)})" if adjustments else ""),
                             skill.ref)
    return Outcome(review=workspace.get_review(conn, assignment_id), state=workspace.get_assignment(conn, assignment_id)["state"])


def _not_passed(run: dict) -> list[dict]:
    return [{"check": r["check_name"], "subject": r["subject"], "status": r["status"], "detail": r["detail"]}
            for r in run["results"] if r["status"] != "pass"]


def _trigger_documents(radar: RadarClient | None, assignment: dict) -> list[dict]:
    """The News Radar records the assignment started from, for judging information gain. Empty if News Radar is not reachable."""
    try:
        docs = context.documents(radar, assignment["radar_ref"])
    except Exception:       # another system; the review goes on without it
        return []
    return [{k: d[k] for k in ("ref", "title", "date", "text")} for d in docs]


def _correction_rounds(conn, assignment_id: str) -> int:
    """Reviews that asked for corrections since the last human action."""
    return conn.execute(
        """
        SELECT count(*) AS n FROM review r
        WHERE r.assignment_id = %(a)s AND r.outcome = 'requires_corrections'
          AND r.created_at > coalesce((SELECT max(created_at) FROM human_action WHERE assignment_id = %(a)s), '-infinity')
        """,
        {"a": assignment_id},
    ).fetchone()["n"]
