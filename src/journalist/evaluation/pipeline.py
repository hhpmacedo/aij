"""Baseline 3 of PRD §28.1: the AI Journalist, run stage by stage on one subject until a person must act.

It calls the same engine functions as the CLI, in the order a person would, and never approves: approval stays a
person's (`autonomy.auto_publish: false`). Each stage still decides where the assignment goes; this only keeps calling
the stage the assignment is waiting for, up to the policy's round limits.
"""

from dataclasses import dataclass, field

import psycopg

from journalist import llm, workspace
from journalist.engine import analyse, draft, plan, research, review
from journalist.engine.assess import assess
from journalist.policy import Policy
from journalist.radar.port import RadarClient

ACTOR = "evaluate"


@dataclass
class Result:
    assignment_id: str
    final_state: str
    outcome: str                       # article | no_article
    stages: list[str] = field(default_factory=list)
    detail: str = ""


def advance(conn: psycopg.Connection, client: llm.ModelClient, radar: RadarClient | None, tools: research.Tools, assignment_id: str,
            *, policy: Policy, default_model: str) -> Result:
    limits = policy.evaluation["pipeline"]
    rounds = {"assess": 1, "plan": 1, "research": 1, "analyse": int(limits["max_analysis_rounds"]),
              "draft": int(limits["max_draft_rounds"]), "review": int(limits["max_review_rounds"])}
    done: list[str] = []
    kw = {"policy": policy, "default_model": default_model}
    while True:
        state = workspace.get_assignment(conn, assignment_id)["state"]
        stage = _stage_for(state)
        if stage is None or done.count(stage) >= rounds[stage]:
            break
        if stage == "assess":
            assess(conn, client, radar, assignment_id, **kw)
        elif stage == "plan":
            plan.plan(conn, client, radar, assignment_id, **kw)
        elif stage == "research":
            out = research.research(conn, client, tools, assignment_id, **kw)
            if out.run["status"] != "completed":
                raise RuntimeError(f"research run {out.run['id']} ended {out.run['status']}: {out.run.get('detail')}")
        elif stage == "analyse":
            analyse.analyse(conn, client, radar, assignment_id, **kw)
        elif stage == "draft":
            draft.draft(conn, client, radar, assignment_id, **kw)
        elif stage == "review":
            review.review(conn, client, radar, assignment_id, **kw)
        done.append(stage)
    final = workspace.get_assignment(conn, assignment_id)["state"]
    outcome, detail = outcome_of(conn, assignment_id, final)
    return Result(assignment_id, final, outcome, done, detail)


def _stage_for(state: str) -> str | None:
    return {
        "discovered": "assess", "assigned": "plan", "planning": "research", "researching": "research",
        "analysing": "analyse", "verifying": "analyse", "drafting": "draft", "reviewing": "review", "corrected": "review",
    }.get(state)


def outcome_of(conn: psycopg.Connection, assignment_id: str, final_state: str) -> tuple[str, str]:
    """An article is a story version that passed its article checks and waits for a person. Anything else is no article:
    the subject was not worth it, the evidence did not hold, or the stages ran out of rounds."""
    version = workspace.get_story_version(conn, assignment_id)
    if version is None:
        return "no_article", f"stopped at {final_state} with no story"
    run = workspace.latest_story_check_run(conn, version["id"])
    if final_state != "awaiting_human_review":
        return "no_article", f"stopped at {final_state} with story v{version['version']}"
    if run is None or not run["passed"]:
        return "no_article", f"story v{version['version']} waits for a person with failed article checks"
    return "article", f"story v{version['version']} waits for a person"
