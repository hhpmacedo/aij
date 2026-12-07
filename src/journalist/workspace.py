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


# --- Candidates, assessments, briefs (increment 2) -------------------------------------------------------


def candidate_for(conn: psycopg.Connection, assignment: dict) -> dict:
    """The candidate behind an assignment, created on first use from the assignment's subject and reference."""
    row = conn.execute("SELECT * FROM candidate WHERE assignment_id = %s", (assignment["id"],)).fetchone()
    if row:
        return row
    with conn.transaction():
        conn.execute(
            "INSERT INTO candidate (id, subject, origin, radar_ref, assignment_id) VALUES (%s, %s, %s, %s, %s)",
            (
                new_id("cnd"), assignment["subject"], assignment["origin"],
                Jsonb(assignment["radar_ref"]) if assignment["radar_ref"] else None, assignment["id"],
            ),
        )
    return conn.execute("SELECT * FROM candidate WHERE assignment_id = %s", (assignment["id"],)).fetchone()


def latest_assessment(conn: psycopg.Connection, assignment_id: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM assessment WHERE assignment_id = %s ORDER BY created_at DESC, id DESC LIMIT 1", (assignment_id,)
    ).fetchone()


def assessments(conn: psycopg.Connection, assignment_id: str) -> list[dict]:
    return conn.execute("SELECT * FROM assessment WHERE assignment_id = %s ORDER BY created_at, id", (assignment_id,)).fetchall()


def get_brief(conn: psycopg.Connection, assignment_id: str, version: int | None = None) -> dict | None:
    """A brief with its questions and hypotheses; the latest version unless one is given."""
    brief = conn.execute(
        """
        SELECT * FROM brief WHERE assignment_id = %(a)s AND (%(v)s::int IS NULL OR version = %(v)s)
        ORDER BY version DESC LIMIT 1
        """,
        {"a": assignment_id, "v": version},
    ).fetchone()
    if brief is None:
        return None
    brief["questions"] = conn.execute("SELECT * FROM question WHERE brief_id = %s ORDER BY ordinal", (brief["id"],)).fetchall()
    brief["hypotheses"] = conn.execute("SELECT * FROM hypothesis WHERE brief_id = %s ORDER BY ordinal", (brief["id"],)).fetchall()
    return brief


# --- Research: steps, sources, evidence (increment 3) ----------------------------------------------------


def research_log(conn: psycopg.Connection, assignment_id: str) -> list[dict]:
    return conn.execute(
        """
        SELECT t.ordinal, t.run_id, q.ordinal AS focus_question, t.action->>'tool' AS tool, t.action->'args' AS args,
               t.action->>'rationale' AS rationale, t.action->>'stop_reason' AS stop_reason, t.progress,
               jsonb_array_length(t.rejected) AS rejected, t.rejected AS rejected_detail,
               c.status AS tool_status, c.error AS tool_error, m.cost_usd
        FROM task t
        LEFT JOIN question q ON q.id = t.question_id
        LEFT JOIN tool_call c ON c.task_id = t.id
        LEFT JOIN model_call m ON m.id = t.model_call_id
        WHERE t.assignment_id = %s ORDER BY t.ordinal
        """,
        (assignment_id,),
    ).fetchall()


def sources(conn: psycopg.Connection, assignment_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM source WHERE assignment_id = %s ORDER BY created_at, id", (assignment_id,)).fetchall()
    for r in rows:
        r["documents"] = conn.execute(
            """
            SELECT id, sha256, content_type, bytes, final_url, fetched_at, extractor, length(text) AS text_chars
            FROM source_document WHERE source_id = %s ORDER BY fetched_at
            """,
            (r["id"],),
        ).fetchall()
    return rows


def evidence(conn: psycopg.Connection, assignment_id: str, question: int | None = None) -> list[dict]:
    """Evidence with its question and hypothesis ordinals; `question` filters by ordinal in the latest brief."""
    brief = get_brief(conn, assignment_id)
    return conn.execute(
        """
        SELECT e.id, q.ordinal AS question, h.ordinal AS hypothesis, e.stance, e.quote, e.note,
               coalesce(e.radar_ref, 'doc:' || e.source_document_id) AS ref, s.url, e.locator, e.created_at
        FROM evidence e
        LEFT JOIN question q ON q.id = e.question_id
        LEFT JOIN hypothesis h ON h.id = e.hypothesis_id
        LEFT JOIN source_document d ON d.id = e.source_document_id
        LEFT JOIN source s ON s.id = d.source_id
        WHERE e.assignment_id = %(a)s AND (%(q)s::int IS NULL OR (q.ordinal = %(q)s AND q.brief_id = %(b)s))
        ORDER BY e.created_at, e.id
        """,
        {"a": assignment_id, "q": question, "b": brief["id"] if brief else None},
    ).fetchall()
