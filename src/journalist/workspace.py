"""Read and write layer for assignments and their state. CLI today; REST and MCP later call the same functions."""

import psycopg
from psycopg.types.json import Jsonb

from journalist.ids import new_id

# PRD §22. The flow is not linear: any state may follow any other, except that `closed` is final.
STATES = (
    "discovered", "triaged", "assigned", "planning", "researching", "analysing", "verifying", "drafting",
    "reviewing", "awaiting_human_review", "approved", "published", "monitoring", "corrected", "closed", "suspended",
)


def create_assignment(conn: psycopg.Connection, subject: str, actor: str, radar_ref: dict | None = None) -> dict:
    assignment_id = new_id("asg")
    with conn.transaction():
        conn.execute(
            "INSERT INTO assignment (id, subject, origin, radar_ref, state) VALUES (%s, %s, %s, %s, 'discovered')",
            (assignment_id, subject, "radar" if radar_ref else "manual", Jsonb(radar_ref) if radar_ref else None),
        )
        conn.execute(
            "INSERT INTO state_transition (assignment_id, from_state, to_state, reason, actor) VALUES (%s, NULL, 'discovered', %s, %s)",
            (assignment_id, "created", actor),
        )
    return get_assignment(conn, assignment_id)


def get_assignment(conn: psycopg.Connection, assignment_id: str) -> dict | None:
    return conn.execute("SELECT * FROM assignment WHERE id = %s", (assignment_id,)).fetchone()


def list_assignments(conn: psycopg.Connection) -> list[dict]:
    return conn.execute("SELECT * FROM assignment ORDER BY created_at DESC, id").fetchall()


def transition(conn: psycopg.Connection, assignment_id: str, to_state: str, reason: str, actor: str) -> dict:
    """Move an assignment to `to_state` and record why and by whom."""
    if to_state not in STATES:
        raise ValueError(f"unknown state: {to_state}")
    with conn.transaction():
        row = conn.execute("SELECT state FROM assignment WHERE id = %s FOR UPDATE", (assignment_id,)).fetchone()
        if row is None:
            raise LookupError(f"no assignment {assignment_id}")
        if row["state"] == "closed":
            raise ValueError(f"assignment {assignment_id} is closed")
        conn.execute("UPDATE assignment SET state = %s, updated_at = now() WHERE id = %s", (to_state, assignment_id))
        conn.execute(
            "INSERT INTO state_transition (assignment_id, from_state, to_state, reason, actor) VALUES (%s, %s, %s, %s, %s)",
            (assignment_id, row["state"], to_state, reason, actor),
        )
    return get_assignment(conn, assignment_id)


def history(conn: psycopg.Connection, assignment_id: str) -> list[dict]:
    return conn.execute(
        "SELECT from_state, to_state, reason, actor, at FROM state_transition WHERE assignment_id = %s ORDER BY id",
        (assignment_id,),
    ).fetchall()
