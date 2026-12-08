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


# --- Analysis: claims, calculations, checks (increment 4) ------------------------------------------------


def get_analysis(conn: psycopg.Connection, assignment_id: str, version: int | None = None) -> dict | None:
    """An analysis row; the latest version unless one is given. Its claims are the assignment's current claims."""
    return conn.execute(
        """
        SELECT * FROM analysis WHERE assignment_id = %(a)s AND (%(v)s::int IS NULL OR version = %(v)s)
        ORDER BY version DESC LIMIT 1
        """,
        {"a": assignment_id, "v": version},
    ).fetchone()


def claims(conn: psycopg.Connection, assignment_id: str, version: int | None = None) -> list[dict]:
    """The claims of an analysis (latest unless given), each with its evidence, dependencies and calculation."""
    analysis = get_analysis(conn, assignment_id, version)
    if analysis is None:
        return []
    rows = conn.execute(
        """
        SELECT c.id, c.key, c.text, c.epistemic_class, c.attributed_to, c.limitation, c.check_status, q.ordinal AS question,
               k.key AS calculation
        FROM claim c LEFT JOIN question q ON q.id = c.question_id LEFT JOIN calculation k ON k.id = c.calculation_id
        WHERE c.analysis_id = %s ORDER BY c.created_at, c.key
        """,
        (analysis["id"],),
    ).fetchall()
    for r in rows:
        r["evidence"] = conn.execute(
            """
            SELECT e.id, ce.stance, e.quote, coalesce(e.radar_ref, 'doc:' || e.source_document_id) AS ref, s.url, e.locator
            FROM claim_evidence ce JOIN evidence e ON e.id = ce.evidence_id
            LEFT JOIN source_document d ON d.id = e.source_document_id LEFT JOIN source s ON s.id = d.source_id
            WHERE ce.claim_id = %s ORDER BY e.created_at, e.id
            """,
            (r["id"],),
        ).fetchall()
        r["depends_on"] = [d["key"] for d in conn.execute(
            "SELECT c.key FROM claim_dependency cd JOIN claim c ON c.id = cd.depends_on_id WHERE cd.claim_id = %s ORDER BY c.key", (r["id"],)
        ).fetchall()]
    return rows


def calculations(conn: psycopg.Connection, assignment_id: str, version: int | None = None) -> list[dict]:
    analysis = get_analysis(conn, assignment_id, version)
    if analysis is None:
        return []
    return conn.execute(
        "SELECT id, key, description, expression, inputs, result, decimals, unit FROM calculation WHERE analysis_id = %s ORDER BY key",
        (analysis["id"],),
    ).fetchall()


def get_check_run(conn: psycopg.Connection, assignment_id: str, run_id: str | None = None) -> dict | None:
    """A check run with its results; the latest unless one is given. Each result names its subject by claim or
    calculation key where it has one."""
    run = conn.execute(
        """
        SELECT * FROM check_run WHERE assignment_id = %(a)s AND (%(r)s::text IS NULL OR id = %(r)s)
        ORDER BY created_at DESC, id DESC LIMIT 1
        """,
        {"a": assignment_id, "r": run_id},
    ).fetchone()
    if run is None:
        return None
    run["results"] = conn.execute(
        """
        SELECT r.check_name, r.subject_kind, r.subject_id, coalesce(c.key, k.key, r.subject_id) AS subject, r.status, r.detail
        FROM check_result r LEFT JOIN claim c ON c.id = r.subject_id LEFT JOIN calculation k ON k.id = r.subject_id
        WHERE r.check_run_id = %s ORDER BY r.id
        """,
        (run["id"],),
    ).fetchall()
    return run


def affected_by_evidence(conn: psycopg.Connection, evidence_id: str) -> list[dict]:
    """Current claims that rest on a piece of evidence, directly or through the claims they depend on (PRD §14.3).
    `distance` is 0 for claims citing it and grows by one per dependency step."""
    return conn.execute(
        """
        WITH RECURSIVE current AS (
            SELECT DISTINCT ON (assignment_id) id FROM analysis
            WHERE assignment_id = (SELECT assignment_id FROM evidence WHERE id = %(e)s) ORDER BY assignment_id, version DESC
        ), hit (claim_id, distance) AS (
            SELECT ce.claim_id, 0 FROM claim_evidence ce JOIN claim c ON c.id = ce.claim_id
            WHERE ce.evidence_id = %(e)s AND c.analysis_id IN (SELECT id FROM current)
            UNION
            SELECT cd.claim_id, hit.distance + 1 FROM claim_dependency cd JOIN hit ON hit.claim_id = cd.depends_on_id
            WHERE hit.distance < 50
        )
        SELECT c.id, c.key, c.text, c.epistemic_class, min(hit.distance) AS distance
        FROM hit JOIN claim c ON c.id = hit.claim_id GROUP BY c.id, c.key, c.text, c.epistemic_class
        ORDER BY distance, c.key
        """,
        {"e": evidence_id},
    ).fetchall()
