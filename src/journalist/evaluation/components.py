"""Component evaluation (PRD §28.4): each skill's cases (skills/<name>/cases/*.yaml) checked on their own, so a failure can
be traced to the stage that caused it.

A case names the reference case it belongs to (`reference:`). Its `expect` block is checked against:
- `stored`: the output that stage produced for that case in the evaluation run (no model call), or
- `rerun`: a new call of the current skill on the same stored input (one model call, nothing stored but the result),
  to compare a skill or model change against the run without running the whole case again.
"""

from dataclasses import dataclass

import psycopg
from psycopg.types.json import Jsonb

from journalist import llm, skills
from journalist.ids import new_id
from journalist.policy import Policy

# Where each skill's stored input and output are, for one assignment. `step` picks which research step a case is about.
STORED = {
    "newsworthiness": "SELECT input, output, model_call_id FROM assessment WHERE assignment_id = %s ORDER BY created_at DESC LIMIT 1",
    "research-planning": "SELECT input, output, model_call_id FROM brief WHERE assignment_id = %s ORDER BY version DESC LIMIT 1",
    "research-step": "SELECT input, output, model_call_id FROM task WHERE assignment_id = %s ORDER BY ordinal {order} LIMIT 1",
    "analysis": ("SELECT input, output, model_call_id FROM analysis WHERE assignment_id = %s AND model_call_id IS NOT NULL "
                 "ORDER BY version DESC LIMIT 1"),
    "editorial-writing": ("SELECT input, output, model_call_id FROM story_version WHERE assignment_id = %s AND kind IN ('draft', 'revision') "
                          "ORDER BY version DESC LIMIT 1"),
    "adversarial-review": "SELECT input, output, model_call_id FROM review WHERE assignment_id = %s ORDER BY created_at DESC, id DESC LIMIT 1",
    "correction": ("SELECT input, output, model_call_id FROM story_version WHERE assignment_id = %s AND kind = 'correction' "
                   "ORDER BY version DESC LIMIT 1"),
}


@dataclass
class CaseResult:
    skill: str
    case_file: str
    case_id: str | None
    source: str
    status: str             # pass | fail | skip | error
    failures: list[str]
    detail: str = ""
    model_call_id: str | None = None


def evaluate(conn: psycopg.Connection, run_id: str, *, policy: Policy, client: llm.ModelClient | None = None,
             default_model: str | None = None, rerun: bool = False) -> list[CaseResult]:
    """Check every skill case against run `run_id` and store the results. With `rerun`, `client` makes one call per case."""
    articles = {r["case_id"]: r["assignment_id"] for r in conn.execute(
        "SELECT case_id, assignment_id FROM eval_article WHERE run_id = %s AND approach = 'aij'", (run_id,))}
    results = []
    for name in skills.available():
        skill = skills.load(name)
        for case in skill.cases:
            results.append(_one(conn, skill, case, articles, policy=policy, client=client, default_model=default_model, rerun=rerun))
    with conn.transaction():
        for r in results:
            conn.execute(
                """INSERT INTO eval_component (id, run_id, skill, case_file, case_id, source, status, failures, detail, model_call_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (new_id("evc"), run_id, r.skill, r.case_file, r.case_id, r.source, r.status, Jsonb(r.failures), r.detail, r.model_call_id),
            )
    return results


def latest(conn: psycopg.Connection, run_id: str) -> list[dict]:
    """The most recent result per skill, case file and source."""
    return conn.execute(
        """SELECT DISTINCT ON (skill, case_file, source) * FROM eval_component WHERE run_id = %s
           ORDER BY skill, case_file, source, created_at DESC""",
        (run_id,),
    ).fetchall()


def _one(conn, skill: skills.Skill, case: dict, articles: dict, *, policy, client, default_model, rerun) -> CaseResult:
    source = "rerun" if rerun else "stored"
    ref = case.get("reference")
    base = {"skill": skill.ref, "case_file": case["_file"], "case_id": ref, "source": source}
    if skill.name not in STORED:
        return CaseResult(**base, status="skip", failures=[], detail=f"no stored output known for {skill.name}")
    if "input" in case and not rerun:
        return CaseResult(**base, status="skip", failures=[], detail="the case carries its own input: run with rerun")
    stored = None
    if "input" not in case:
        assignment_id = articles.get(ref)
        if assignment_id is None:
            return CaseResult(**base, status="skip", failures=[], detail=f"reference case {ref!r} has no AI Journalist run here")
        sql = STORED[skill.name].format(order="DESC" if case.get("step") == "last" else "ASC")
        stored = conn.execute(sql, (assignment_id,)).fetchone()
        if stored is None:
            return CaseResult(**base, status="skip", failures=[], detail=f"the run on {ref} never reached {skill.name}")
    if not rerun:
        failures = skills.check_case(stored["output"], case["expect"])
        return CaseResult(**base, status="fail" if failures else "pass", failures=failures, model_call_id=stored["model_call_id"])
    if client is None or default_model is None:
        raise ValueError("rerun needs a model client and a default model")
    data = case["input"] if "input" in case else stored["input"]
    try:
        result = skills.run(conn, client, skill, policy, data, default_model=default_model)
    except (skills.SkillError, llm.ModelRefused) as exc:
        return CaseResult(**base, status="error", failures=[], detail=f"{type(exc).__name__}: {exc}")
    failures = skills.check_case(result.output, case["expect"])
    return CaseResult(**base, status="fail" if failures else "pass", failures=failures, model_call_id=result.model_call_id)
