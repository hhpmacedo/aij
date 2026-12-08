"""An evaluation run: the reference set through the AI Journalist and the baselines, with the versions measured.

`evaluate` is what `journalist evaluate run` calls. Each case and approach becomes one `eval_article` row, including
failures, so a run with errors still says what it measured.
"""

import subprocess
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from journalist import llm, skills, workspace
from journalist.engine import context, research
from journalist.engine import story as story_engine
from journalist.evaluation import baselines, metrics, pipeline
from journalist.evaluation.reference import Case, resolve
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient

APPROACHES = ("aij", "baseline_1", "baseline_2")
ToolsFactory = Callable[[psycopg.Connection, str], research.Tools]


def start(conn: psycopg.Connection, *, cases: list[Case], approaches: list[str], policy: Policy, model: str, note: str = "") -> dict:
    bad = set(approaches) - set(APPROACHES)
    if bad or not approaches:
        raise ValueError(f"approaches must be some of {APPROACHES}")
    run_id = new_id("evr")
    conn.execute(
        """INSERT INTO eval_run (id, mode, policy_version, model, skills, code_version, cases, approaches, note)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (run_id, policy.mode, policy.version, model, Jsonb({n: skills.load(n).version for n in skills.available()}), code_version(),
         Jsonb([c.id for c in cases]), Jsonb(list(approaches)), note),
    )
    return get(conn, run_id)


def get(conn: psycopg.Connection, run_id: str) -> dict | None:
    return conn.execute("SELECT * FROM eval_run WHERE id = %s", (run_id,)).fetchone()


def latest_run(conn: psycopg.Connection) -> dict | None:
    return conn.execute("SELECT * FROM eval_run ORDER BY created_at DESC LIMIT 1").fetchone()


def articles(conn: psycopg.Connection, run_id: str) -> list[dict]:
    return conn.execute("SELECT * FROM eval_article WHERE run_id = %s ORDER BY case_id, approach", (run_id,)).fetchall()


def evaluate(conn: psycopg.Connection, client: llm.ModelClient, radar: RadarClient | None, tools_for: ToolsFactory, *,
             cases: list[Case], approaches: list[str], policy: Policy, default_model: str, note: str = "",
             progress: Callable[[str], None] = lambda _: None) -> dict:
    run = start(conn, cases=cases, approaches=approaches, policy=policy, model=default_model, note=note)
    try:
        for case in cases:
            for approach in approaches:
                progress(f"{case.id}: {approach}")
                if approach == "aij":
                    run_aij(conn, client, radar, tools_for, run["id"], case, policy=policy, default_model=default_model)
                else:
                    run_baseline(conn, client, radar, run["id"], case, approach, policy=policy, default_model=default_model)
    except BaseException:
        conn.execute("UPDATE eval_run SET status = 'failed', finished_at = now() WHERE id = %s", (run["id"],))
        raise
    conn.execute("UPDATE eval_run SET status = 'done', finished_at = now() WHERE id = %s", (run["id"],))
    return get(conn, run["id"])


def run_aij(conn, client, radar, tools_for: ToolsFactory, run_id: str, case: Case, *, policy: Policy, default_model: str) -> dict:
    started = time.monotonic()
    assignment_id, outcome, final, text, error, m = None, "error", None, "", None, {}
    try:
        ref = resolve(radar, case.radar_ref)
        assignment_id = workspace.create_assignment(conn, case.subject, actor=pipeline.ACTOR, radar_ref=ref)["id"]
        tools = tools_for(conn, assignment_id)
        try:
            result = pipeline.advance(conn, client, radar, tools, assignment_id, policy=policy, default_model=default_model)
        finally:
            if tools.fetcher is not None:
                tools.fetcher.close()
        outcome, final = result.outcome, result.final_state
        m = {"stages": result.stages, "detail": result.detail}
        text = story_engine.render(conn, assignment_id, policy) if outcome == "article" else _why_none(conn, assignment_id, result.detail)
    except Exception as exc:  # recorded on the row; the run goes on with the next case
        error = f"{type(exc).__name__}: {exc}"
        if assignment_id:
            final = workspace.get_assignment(conn, assignment_id)["state"]
    if assignment_id:
        m |= metrics.aij(conn, assignment_id, policy)
    spend = llm.spend(conn, assignment_id) if assignment_id else {"cost_usd": Decimal(0), "calls": 0}
    return _store(conn, run_id, case, "aij", outcome=outcome, text=text, assignment_id=assignment_id, final_state=final,
                  cost=spend["cost_usd"], calls=spend["calls"], duration_ms=int((time.monotonic() - started) * 1000), metrics=m, error=error)


def run_baseline(conn, client, radar, run_id: str, case: Case, approach: str, *, policy: Policy, default_model: str) -> dict:
    started = time.monotonic()
    try:
        docs = context.documents(radar, resolve(radar, case.radar_ref))
        r = baselines.run(conn, client, approach, docs, case.subject, policy=policy, default_model=default_model)
    except Exception as exc:
        return _store(conn, run_id, case, approach, outcome="error", text="", cost=None, calls=0,
                      duration_ms=int((time.monotonic() - started) * 1000), metrics={}, error=f"{type(exc).__name__}: {exc}")
    return _store(conn, run_id, case, approach, outcome=r.outcome, text=r.text, cost=r.cost_usd, calls=r.model_calls,
                  duration_ms=r.duration_ms, metrics={"model_call_ids": r.call_ids, "words": len(r.text.split())})


def add_article(conn: psycopg.Connection, run_id: str, case: Case, text: str, approach: str = "human") -> dict:
    """An article written outside the system (baseline 4, a journalist's), for the blind review."""
    if approach != "human":
        raise ValueError("only human articles are added by hand")
    if get(conn, run_id) is None:
        raise LookupError(f"no evaluation run {run_id}")
    outcome = "no_article" if text.strip().upper().startswith(baselines.NO_STORY) else "article"
    return _store(conn, run_id, case, approach, outcome=outcome, text=text.strip(), cost=None, calls=0, duration_ms=None,
                  metrics={"words": len(text.split())}, replace=True)


def _store(conn, run_id: str, case: Case, approach: str, *, outcome: str, text: str, cost, calls: int, duration_ms: int | None,
           metrics: dict, assignment_id: str | None = None, final_state: str | None = None, error: str | None = None,
           replace: bool = False) -> dict:
    with conn.transaction():
        if replace:
            old = conn.execute("SELECT id FROM eval_article WHERE run_id = %s AND case_id = %s AND approach = %s",
                               (run_id, case.id, approach)).fetchone()
            if old and conn.execute("SELECT 1 FROM eval_blind_review WHERE article_id = %s", (old["id"],)).fetchone():
                raise ValueError(f"the {approach} article for {case.id} has been blind-reviewed already; start a new run to replace it")
            if old:
                conn.execute("DELETE FROM eval_article WHERE id = %s", (old["id"],))
        row = conn.execute(
            """INSERT INTO eval_article (id, run_id, case_id, expected, approach, assignment_id, outcome, final_state, text, cost_usd,
                                         model_calls, duration_ms, metrics, error)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
            (new_id("eva"), run_id, case.id, case.expected, approach, assignment_id, outcome, final_state, text, cost, calls, duration_ms,
             Jsonb(_jsonable(metrics)), error),
        ).fetchone()
    return row


def _why_none(conn, assignment_id: str, detail: str) -> str:
    a = workspace.latest_assessment(conn, assignment_id)
    parts = [f"Sem artigo: {detail}."]
    if a:
        parts.append(f"Avaliação: {a['decision']}. {a['reason']}")
    analysis = workspace.get_analysis(conn, assignment_id)
    if analysis and analysis["gaps"]:
        parts.append("Lacunas: " + "; ".join(analysis["gaps"]))
    return "\n\n".join(parts)


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    return value


def code_version() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).resolve().parents[3],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None
