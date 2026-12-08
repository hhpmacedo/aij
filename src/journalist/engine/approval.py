"""Human actions (PRD §18): approve, reject or return a story. No model is involved; each action is a `human_action` row
with the person's name, and approval is the only way into `approved` (workspace.transition refuses otherwise).

Approval needs the latest story version to have been reviewed and to have passed both the claim checks and the article
checks. A person may approve against a review outcome other than ready_for_approval, with a note saying why.
"""

import psycopg

from journalist import workspace
from journalist.ids import new_id
from journalist.policy import Policy

APPROVABLE = ("awaiting_human_review",)


def approve(conn: psycopg.Connection, assignment_id: str, *, actor: str, policy: Policy, note: str = "") -> dict:
    assignment = _assignment(conn, assignment_id)
    if assignment["state"] not in APPROVABLE:
        raise ValueError(f"assignment {assignment_id} is {assignment['state']}; approve works from {', '.join(APPROVABLE)}")
    version = workspace.get_story_version(conn, assignment_id)
    if version is None:
        raise ValueError(f"assignment {assignment_id} has no story")
    review = workspace.get_review(conn, assignment_id, version["id"])
    if review is None:
        raise ValueError(f"story v{version['version']} has not been reviewed (run review)")
    article = workspace.latest_story_check_run(conn, version["id"])
    claims = workspace.latest_claim_check_run(conn, version["analysis_id"])
    if not (article and article["passed"]) or not (claims and claims["passed"]):
        raise ValueError(f"story v{version['version']} has failed checks; it cannot be approved (journalist check, journalist story)")
    if review["outcome"] != "ready_for_approval" and not note.strip():
        raise ValueError(f"the review outcome is {review['outcome']}; approving anyway needs a note saying why")
    return _act(conn, assignment_id, "approve", "approved", actor=actor, note=note, version=version, review=review,
                reason=f"approved by {actor}: story v{version['version']}")


def reject(conn: psycopg.Connection, assignment_id: str, *, actor: str, policy: Policy, note: str) -> dict:
    _assignment(conn, assignment_id)
    if not note.strip():
        raise ValueError("a rejection needs a note saying why")
    version = workspace.get_story_version(conn, assignment_id)
    review = workspace.get_review(conn, assignment_id, version["id"]) if version else None
    target = policy.data["approval"]["reject_state"]
    return _act(conn, assignment_id, "reject", target, actor=actor, note=note, version=version, review=review, reason=f"rejected by {actor}: {note}")


def send_back(conn: psycopg.Connection, assignment_id: str, *, to_state: str, actor: str, policy: Policy, note: str) -> dict:
    """Return an assignment to an earlier stage. The note is shown to the next draft when the target is drafting."""
    _assignment(conn, assignment_id)
    allowed = policy.data["approval"]["return_to"]
    if to_state not in allowed:
        raise ValueError(f"return goes to one of {', '.join(allowed)}")
    if not note.strip():
        raise ValueError("returning needs a note saying what to change")
    version = workspace.get_story_version(conn, assignment_id)
    review = workspace.get_review(conn, assignment_id, version["id"]) if version else None
    return _act(conn, assignment_id, "return", to_state, actor=actor, note=note, version=version, review=review,
                reason=f"returned to {to_state} by {actor}: {note}")


def _assignment(conn, assignment_id: str) -> dict:
    a = workspace.get_assignment(conn, assignment_id)
    if a is None:
        raise LookupError(f"no assignment {assignment_id}")
    return a


def _act(conn, assignment_id: str, action: str, to_state: str, *, actor: str, note: str, version: dict | None, review: dict | None,
         reason: str) -> dict:
    if not actor.strip():
        raise ValueError("a human action needs the person's name")
    action_id = new_id("hum")
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO human_action (id, assignment_id, story_version_id, review_id, action, to_state, actor, note)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (action_id, assignment_id, version["id"] if version else None, review["id"] if review else None, action, to_state, actor, note),
        )
        workspace.transition(conn, assignment_id, to_state, reason, actor)
    return conn.execute("SELECT * FROM human_action WHERE id = %s", (action_id,)).fetchone()
