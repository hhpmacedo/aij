"""The research loop (PRD §11.3, §11.4; technical-discovery §4.3).

One step: code picks the focus question, shows the model what the last action returned, and the model records
evidence, updates questions and hypotheses, and names the next action. Code checks every quote against the text it
was shown, enforces the budget, then runs the action and stores its result for the next step. Each step is a
`task` row and each action a `tool_call` row, so a run that stops for any reason resumes where it was.

Stop criteria, all checked by code before each step: steps and tool calls from the brief's budget, the research
share of the cost ceiling, no progress for several steps, no question left to work on. The model may also stop
(questions resolved, diminishing returns, insufficient sources, needs human contact, editorial risk). The hard cost
ceiling is enforced before every model call (skills.check_budget).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
import time

import psycopg
from psycopg.types.json import Jsonb

from journalist import checks, llm, skills, workspace
from journalist.engine import context
from journalist.ids import new_id
from journalist.policy import Policy
from journalist.radar.port import RadarClient
from journalist.tools import archive as archive_mod
from journalist.tools import text as textlib
from journalist.tools.search import AnthropicSearch, SearchError, Searcher

SKILL = "research-step"
STARTABLE = ("planning", "researching")
OPEN = ("open", "partially_answered")
RESOLVED = ("answered", "unanswerable", "dropped")
MAX_LISTING = 50
EVIDENCE_SHOWN = 40
QUOTE_SHOWN = 300


class ToolError(RuntimeError):
    """A tool could not do what was asked. Recorded on the tool call and shown to the model next step."""


@dataclass
class Tools:
    radar: RadarClient | None
    searcher: Searcher | None
    fetcher: archive_mod.Fetcher | None
    data_dir: Path


@dataclass
class Outcome:
    run: dict
    steps: int
    summary: dict = field(default_factory=dict)


def default_searcher(conn, client, policy: Policy, assignment_id: str, default_model: str) -> AnthropicSearch:
    stage = policy.stage("search")
    model = stage.model or default_model
    return AnthropicSearch(
        conn, client, model=model, tool_type=policy.research["search_tool"], effort=stage.effort,
        max_tokens=stage.max_tokens, max_results=int(policy.research["search_results"]), assignment_id=assignment_id,
        before_call=lambda m, t: skills.check_budget(conn, policy, assignment_id, m, t),
    )


def default_fetcher(policy: Policy) -> archive_mod.Fetcher:
    f = policy.research["fetch"]
    return archive_mod.Fetcher(timeout_s=float(f["timeout_s"]), max_bytes=int(f["max_bytes"]), user_agent=f["user_agent"])


def research(
    conn: psycopg.Connection,
    client: llm.ModelClient,
    tools: Tools,
    assignment_id: str,
    *,
    policy: Policy,
    default_model: str,
    max_steps: int | None = None,
    skill: skills.Skill | None = None,
) -> Outcome:
    """Run (or resume) research on a planned assignment until a stop criterion, or `max_steps` steps."""
    assignment = workspace.get_assignment(conn, assignment_id)
    if assignment is None:
        raise LookupError(f"no assignment {assignment_id}")
    if assignment["state"] not in STARTABLE:
        raise ValueError(f"assignment {assignment_id} is {assignment['state']}; research works from {', '.join(STARTABLE)} (run plan first)")
    brief = workspace.get_brief(conn, assignment_id)
    if brief is None:
        raise ValueError(f"assignment {assignment_id} has no brief; run plan first")
    skill = skill or skills.load(SKILL)
    run = _open_run(conn, assignment, brief, policy, skill.ref)
    steps = 0
    try:
        while True:
            last = _last_task(conn, assignment_id)
            if last and last["run_id"] == run["id"]:
                if last["action"]["tool"] == "stop":
                    reason = last["action"]["stop_reason"]
                    return _finish(conn, run, policy, reason, f"model stopped: {last['action']['rationale']}", skill.ref, steps)
                if _tool_call(conn, last["id"]) is None:
                    _execute(conn, tools, policy, assignment, last)
            stop = _limit_reached(conn, policy, brief, assignment_id)
            if stop:
                return _finish(conn, run, policy, *stop, skill.ref, steps)
            focus = _pick_focus(conn, policy, brief["id"], last)
            if focus is None:
                qs = _questions(conn, brief["id"])
                if all(q["status"] in RESOLVED for q in qs):
                    return _finish(conn, run, policy, "questions_resolved", "every question is answered, unanswerable or dropped", skill.ref, steps)
                return _finish(conn, run, policy, "diminishing_returns",
                               f"open questions reached {policy.research['max_steps_per_question']} steps each", skill.ref, steps)
            if max_steps is not None and steps >= max_steps:
                return _pause(conn, run, f"paused after {steps} steps as asked", steps)
            _step(conn, client, tools, policy, assignment, brief, run, focus, last, skill, default_model)
            steps += 1
    except skills.BudgetExceeded as exc:
        return _finish(conn, run, policy, "budget_exceeded", str(exc), skill.ref, steps)
    except Exception as exc:
        _set_run(conn, run["id"], "failed", None, f"{type(exc).__name__}: {exc}")
        raise


# --- Runs ------------------------------------------------------------------------------------------------


def _open_run(conn, assignment: dict, brief: dict, policy: Policy, actor: str) -> dict:
    aid = assignment["id"]
    current = conn.execute(
        "SELECT * FROM research_run WHERE assignment_id = %s AND status <> 'completed' ORDER BY started_at DESC, id DESC LIMIT 1", (aid,)
    ).fetchone()
    if current and current["brief_id"] != brief["id"]:
        _set_run(conn, current["id"], "failed", None, f"superseded by brief v{brief['version']}")
        current = None
    with conn.transaction():
        if current:
            conn.execute("UPDATE research_run SET status = 'running', ended_at = NULL WHERE id = %s", (current["id"],))
            run_id = current["id"]
        else:
            run_id = new_id("run")
            conn.execute(
                "INSERT INTO research_run (id, assignment_id, brief_id, policy_version, verification_mode) VALUES (%s, %s, %s, %s, %s)",
                (run_id, aid, brief["id"], policy.version, policy.mode),
            )
        if assignment["state"] != "researching":
            workspace.transition(conn, aid, "researching", f"research run {run_id} on brief v{brief['version']}", actor)
    return conn.execute("SELECT * FROM research_run WHERE id = %s", (run_id,)).fetchone()


def _set_run(conn, run_id: str, status: str, stop_reason: str | None, detail: str | None) -> None:
    conn.execute(
        "UPDATE research_run SET status = %s, stop_reason = %s, detail = %s, ended_at = now() WHERE id = %s",
        (status, stop_reason, detail, run_id),
    )


def _finish(conn, run, policy: Policy, reason: str, detail: str, actor: str, steps: int) -> Outcome:
    target = policy.research_next_state(reason)
    with conn.transaction():
        _set_run(conn, run["id"], "completed", reason, detail)
        workspace.transition(conn, run["assignment_id"], target, f"research {run['id']} ended: {reason}", actor)
    return _outcome(conn, run["id"], steps)


def _pause(conn, run, detail: str, steps: int) -> Outcome:
    _set_run(conn, run["id"], "paused", None, detail)
    return _outcome(conn, run["id"], steps)


def _outcome(conn, run_id: str, steps: int) -> Outcome:
    run = conn.execute("SELECT * FROM research_run WHERE id = %s", (run_id,)).fetchone()
    return Outcome(run=run, steps=steps, summary=summary(conn, run["assignment_id"]))


def summary(conn, assignment_id: str) -> dict:
    brief = workspace.get_brief(conn, assignment_id)
    qs = _questions(conn, brief["id"]) if brief else []
    count = lambda sql: conn.execute(sql, (assignment_id,)).fetchone()["n"]  # noqa: E731
    return {
        "steps": count("SELECT count(*) AS n FROM task WHERE assignment_id = %s"),
        "tool_calls": count("SELECT count(*) AS n FROM tool_call WHERE assignment_id = %s"),
        "evidence": count("SELECT count(*) AS n FROM evidence WHERE assignment_id = %s"),
        "sources": count("SELECT count(*) AS n FROM source WHERE assignment_id = %s"),
        "questions": {s: sum(1 for q in qs if q["status"] == s) for s in sorted({q["status"] for q in qs})},
        "spend": llm.spend(conn, assignment_id),
    }


# --- Stop criteria and focus -----------------------------------------------------------------------------


def _limit_reached(conn, policy: Policy, brief: dict, assignment_id: str) -> tuple[str, str] | None:
    budget = brief["budget"]
    n_tasks = conn.execute("SELECT count(*) AS n FROM task WHERE assignment_id = %s", (assignment_id,)).fetchone()["n"]
    if n_tasks >= int(budget["max_iterations"]):
        return "limit_reached", f"{n_tasks} steps, the brief allows {budget['max_iterations']}"
    n_tools = conn.execute("SELECT count(*) AS n FROM tool_call WHERE assignment_id = %s", (assignment_id,)).fetchone()["n"]
    if n_tools >= int(budget["max_tool_calls"]):
        return "limit_reached", f"{n_tools} tool calls, the brief allows {budget['max_tool_calls']}"
    spent, share = _research_spend(conn, policy, assignment_id)
    if spent >= share:
        return "cost_share_reached", f"spent ${spent}, research share is ${share}"
    stall = int(policy.research["stall_iterations"])
    recent = conn.execute(
        "SELECT progress FROM task WHERE assignment_id = %s ORDER BY ordinal DESC LIMIT %s", (assignment_id, stall)
    ).fetchall()
    if len(recent) == stall and all(r["progress"] == 0 for r in recent):
        return "diminishing_returns", f"the last {stall} steps added no evidence and resolved no question"
    return None


def _research_spend(conn, policy: Policy, assignment_id: str) -> tuple[Decimal, Decimal]:
    spent = Decimal(llm.spend(conn, assignment_id)["cost_usd"])
    share = (policy.max_cost_usd * Decimal(str(policy.research["max_cost_share"]))).quantize(Decimal("0.01"))
    return spent, share


def _questions(conn, brief_id: str) -> list[dict]:
    return conn.execute(
        """
        SELECT q.*, (SELECT count(*) FROM task t WHERE t.question_id = q.id) AS steps,
               (SELECT count(*) FROM evidence e WHERE e.question_id = q.id) AS evidence
        FROM question q WHERE q.brief_id = %s ORDER BY q.ordinal
        """,
        (brief_id,),
    ).fetchall()


def _pick_focus(conn, policy: Policy, brief_id: str, last: dict | None) -> dict | None:
    """The open question to work on: the one the last action served if it is still open, else the most important
    open question with the fewest steps. Questions past max_steps_per_question are left alone."""
    cap = int(policy.research["max_steps_per_question"])
    selectable = [q for q in _questions(conn, brief_id) if q["status"] in OPEN and q["steps"] < cap]
    if not selectable:
        return None
    wanted = last["action"].get("question") if last else None
    for q in selectable:
        if q["ordinal"] == wanted:
            return q
    return min(selectable, key=lambda q: (q["priority"], q["steps"], q["ordinal"]))


# --- One step --------------------------------------------------------------------------------------------


def _last_task(conn, assignment_id: str) -> dict | None:
    return conn.execute("SELECT * FROM task WHERE assignment_id = %s ORDER BY ordinal DESC LIMIT 1", (assignment_id,)).fetchone()


def _tool_call(conn, task_id: str) -> dict | None:
    return conn.execute("SELECT * FROM tool_call WHERE task_id = %s", (task_id,)).fetchone()


def _shown(conn, tools: Tools, assignment: dict, last: dict | None) -> tuple[list[dict], list[dict], dict | None]:
    """Documents (with full text) and listing the next step sees, and the last action with its outcome."""
    if last is None:
        # The first step reads the records the assignment came from, so their facts can become evidence.
        docs = [d | {"offset": 0} for d in context.documents(tools.radar, assignment["radar_ref"])]
        return docs, [], None
    call = _tool_call(conn, last["id"])
    action = last["action"]
    last_action = {"tool": action["tool"], "args": action["args"], "rationale": action["rationale"],
                   "status": call["status"], "error": call["error"]}
    if call["status"] != "ok":
        return [], [], last_action
    docs = [_with_text(conn, d) for d in call["result"]["documents"]]
    return docs, call["result"]["listing"], last_action


def _with_text(conn, doc: dict) -> dict:
    if "text" in doc:
        return doc
    row = conn.execute("SELECT text FROM source_document WHERE id = %s", (doc["source_document_id"],)).fetchone()
    return doc | {"text": row["text"]}


def _view(doc: dict, chars: int) -> dict:
    """What the model is shown of a document: a window of its text."""
    text, offset = doc["text"], int(doc.get("offset", 0))
    return {
        "ref": doc["ref"], "kind": doc["kind"], "title": doc.get("title") or "", "url": doc.get("url") or "",
        "date": doc.get("date") or "", "text": text[offset: offset + chars], "offset": offset,
        "total_chars": len(text), "truncated": offset + chars < len(text),
    }


def _step(conn, client, tools: Tools, policy: Policy, assignment: dict, brief: dict, run: dict, focus: dict,
          last: dict | None, skill: skills.Skill, default_model: str) -> None:
    aid = assignment["id"]
    docs, listing, last_action = _shown(conn, tools, assignment, last)
    questions = _questions(conn, brief["id"])
    hypotheses = conn.execute("SELECT * FROM hypothesis WHERE brief_id = %s ORDER BY ordinal", (brief["id"],)).fetchall()
    by_ordinal = {q["ordinal"]: q for q in questions}
    hyp_by_ordinal = {h["ordinal"]: h for h in hypotheses}
    q_ordinal = {q["id"]: q["ordinal"] for q in questions}
    spent, share = _research_spend(conn, policy, aid)
    budget = brief["budget"]
    n_tasks = conn.execute("SELECT count(*) AS n FROM task WHERE assignment_id = %s", (aid,)).fetchone()["n"]
    n_tools = conn.execute("SELECT count(*) AS n FROM tool_call WHERE assignment_id = %s", (aid,)).fetchone()["n"]
    max_questions = int(policy.data["planning"]["max_questions"])
    evidence_rows = conn.execute(
        """
        SELECT e.question_id, e.stance, e.quote, coalesce(e.radar_ref, 'doc:' || e.source_document_id) AS ref
        FROM evidence e WHERE e.assignment_id = %s ORDER BY e.created_at DESC, e.id DESC LIMIT %s
        """,
        (aid, EVIDENCE_SHOWN),
    ).fetchall()
    consulted = conn.execute(
        """
        SELECT 'doc:' || d.id AS ref, s.url, coalesce(s.title, '') AS title
        FROM source_document d JOIN source s ON s.id = d.source_id WHERE s.assignment_id = %s ORDER BY d.created_at
        """,
        (aid,),
    ).fetchall()
    chars = int(policy.research["document_chars"])
    origins = question_origins(conn, aid, policy)
    data = {
        "subject": assignment["subject"],
        "main_question": brief["main_question"],
        "brief": {k: brief[k] for k in ("relevance", "known_facts", "unknowns", "limitations", "editorial_risks",
                                         "completion_criteria", "potential_sources")},
        "questions": [
            {"ordinal": q["ordinal"], "text": q["text"], "category": q["category"], "priority": q["priority"],
             "status": q["status"], "answer": q["answer"], "evidence": q["evidence"], "steps": q["steps"],
             "origins": origins.get(q["id"], NO_ORIGINS)}
            for q in questions
        ],
        "hypotheses": [
            {"ordinal": h["ordinal"], "statement": h["statement"], "status": h["status"],
             "would_support": h["would_support"], "would_refute": h["would_refute"]}
            for h in hypotheses
        ],
        "focus_question": focus["ordinal"],
        "evidence_so_far": [
            {"question": q_ordinal.get(e["question_id"]), "ref": e["ref"], "stance": e["stance"], "quote": e["quote"][:QUOTE_SHOWN]}
            for e in reversed(evidence_rows)
        ],
        "consulted": [dict(c) for c in consulted],
        "last_action": last_action,
        "documents": [_view(d, chars) for d in docs],
        "listing": listing,
        "budget": {
            "steps_left": int(budget["max_iterations"]) - n_tasks,
            "tool_calls_left": int(budget["max_tool_calls"]) - n_tools,
            "research_cost_left_usd": str(max(share - spent, Decimal(0))),
            "max_questions": max_questions,
            "questions": len(questions),
        },
    }

    result = skills.run(conn, client, skill, policy, data, default_model=default_model, assignment_id=aid)
    out = result.output
    doc_by_ref = {d["ref"]: d for d in docs}
    rejected: list[dict] = []
    accepted: list[tuple] = []

    for e in out["evidence"]:
        doc = doc_by_ref.get(e["ref"])
        if doc is None:
            rejected.append({"evidence": e, "reason": "ref was not among this step's documents"})
            continue
        if e["question"] not in by_ordinal:
            rejected.append({"evidence": e, "reason": f"no question {e['question']}"})
            continue
        if e["hypothesis"] is not None and e["hypothesis"] not in hyp_by_ordinal:
            rejected.append({"evidence": e, "reason": f"no hypothesis {e['hypothesis']}"})
            continue
        span = textlib.locate(e["quote"], doc["text"])
        if span is None:
            rejected.append({"evidence": e, "reason": "quote not found in the document text"})
            continue
        locator = {"start": span[0], "end": span[1]}
        if doc.get("source_document_id"):
            locator["page"] = textlib.page_of(doc["text"], span[0])
        accepted.append((e, doc, locator, doc["text"][span[0]:span[1]]))

    q_updates = []
    for u in out["question_updates"]:
        q = by_ordinal.get(u["question"])
        if q is None:
            rejected.append({"question_update": u, "reason": f"no question {u['question']}"})
        elif u["status"] == "answered" and q["evidence"] == 0 and not any(a[0]["question"] == u["question"] for a in accepted):
            rejected.append({"question_update": u, "reason": "answered without any evidence recorded for it"})
        else:
            q_updates.append((q, u))
    h_updates = []
    for u in out["hypothesis_updates"]:
        h = hyp_by_ordinal.get(u["hypothesis"])
        if h is None:
            rejected.append({"hypothesis_update": u, "reason": f"no hypothesis {u['hypothesis']}"})
        else:
            h_updates.append((h, u))
    room = max_questions - len(questions)
    new_questions = out["new_questions"][: max(room, 0)]
    for nq in out["new_questions"][max(room, 0):]:
        rejected.append({"new_question": nq, "reason": f"the policy allows {max_questions} questions"})
    source_notes = []
    for s in out["sources"]:
        doc = doc_by_ref.get(s["ref"])
        if doc is None or not doc.get("source_document_id"):
            rejected.append({"source": s, "reason": "not a web document shown in this step"})
        else:
            source_notes.append((doc, s))
    action = dict(out["next_action"])
    if action["tool"] == "stop" and action["stop_reason"] == "none":
        rejected.append({"next_action": dict(action), "reason": "stop without a reason; taken as diminishing_returns"})
        action["stop_reason"] = "diminishing_returns"

    status_changes = sum(1 for q, u in q_updates if u["status"] != q["status"] and u["status"] in RESOLVED)
    task_id = new_id("tsk")
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO task (id, run_id, assignment_id, ordinal, question_id, skill, policy_version, model_call_id,
                              input, output, action, rejected, progress)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (task_id, run["id"], aid, n_tasks + 1, focus["id"], skill.ref, policy.version, result.model_call_id,
             Jsonb(data), Jsonb(out), Jsonb(action), Jsonb(rejected), len(accepted) + status_changes),
        )
        for e, doc, locator, quote in accepted:
            conn.execute(
                """
                INSERT INTO evidence (id, assignment_id, task_id, question_id, hypothesis_id, source_document_id, radar_ref,
                                      locator, quote, stance, note)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (new_id("evd"), aid, task_id, by_ordinal[e["question"]]["id"],
                 hyp_by_ordinal[e["hypothesis"]]["id"] if e["hypothesis"] is not None else None,
                 doc.get("source_document_id"), None if doc.get("source_document_id") else doc["ref"],
                 Jsonb(locator), quote, e["stance"], e["note"]),
            )
        for h, u in h_updates:
            conn.execute("UPDATE hypothesis SET status = %s, status_reason = %s, updated_at = now() WHERE id = %s", (u["status"], u["reason"], h["id"]))
        next_ordinal = max(by_ordinal, default=0) + 1
        for i, nq in enumerate(new_questions):
            conn.execute(
                """
                INSERT INTO question (id, assignment_id, brief_id, ordinal, text, category, priority, rationale, added_by_task_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (new_id("qst"), aid, brief["id"], next_ordinal + i, nq["text"], nq["category"], nq["priority"], nq["rationale"], task_id),
            )
        for doc, s in source_notes:
            conn.execute(
                """
                UPDATE source SET publisher = %s, kind = %s, published_on = %s, relation = %s, limitations = %s, updated_at = now()
                WHERE id = (SELECT source_id FROM source_document WHERE id = %s)
                """,
                (s["publisher"] or None, s["kind"], s["published_on"] or None, s["relation"], s["limitations"], doc["source_document_id"]),
            )
        # In no_journalist mode triangulation is enforced on what is now recorded, this step's evidence and source notes included.
        after = question_origins(conn, aid, policy) if policy.no_journalist else {}
        held = []
        for q, u in q_updates:
            o = after.get(q["id"], NO_ORIGINS)
            if policy.no_journalist and u["status"] == "answered" and not o["triangulated"]:
                held.append({"question_update": u, "reason": "not triangulated: no primary record and "
                             f"{o['independent']} independent origin(s), {policy.triangulation['min_independent_origins']} needed; "
                             "kept as partially_answered"})
                u = u | {"status": "partially_answered"}
            conn.execute("UPDATE question SET status = %s, answer = %s, updated_at = now() WHERE id = %s", (u["status"], u["answer"], q["id"]))
        if held:
            conn.execute("UPDATE task SET rejected = rejected || %s WHERE id = %s", (Jsonb(held), task_id))


# --- Triangulation ---------------------------------------------------------------------------------------

NO_ORIGINS = {"independent": 0, "primary": False, "triangulated": False}


def question_origins(conn, assignment_id: str, policy: Policy) -> dict[str, dict]:
    """For each question with supporting evidence: how many independent origins it has, whether one is a primary
    record, and whether that meets the policy's triangulation rule (checks.triangulation_status)."""
    rows = conn.execute(
        """
        SELECT e.id, e.question_id, e.radar_ref, e.source_document_id, d.sha256, s.url, s.publisher, s.kind
        FROM evidence e
        LEFT JOIN source_document d ON d.id = e.source_document_id
        LEFT JOIN source s ON s.id = d.source_id
        WHERE e.assignment_id = %s AND e.stance = 'supports' AND e.question_id IS NOT NULL
        ORDER BY e.created_at, e.id
        """,
        (assignment_id,),
    ).fetchall()
    by_question: dict[str, list[dict]] = {}
    for r in rows:
        by_question.setdefault(r["question_id"], []).append(r)
    return {qid: checks.triangulation_status(ev, [], policy) for qid, ev in by_question.items()}


# --- Tools -----------------------------------------------------------------------------------------------


def _execute(conn, tools: Tools, policy: Policy, assignment: dict, task: dict) -> dict:
    """Run a task's action and record the tool call. Tool failures are recorded, not raised."""
    action = task["action"]
    tool, args = action["tool"], action["args"]
    started = time.monotonic()
    result, error, model_call_id = None, None, None
    try:
        result, model_call_id = _run_tool(conn, tools, policy, assignment["id"], tool, args)
    except (ToolError, archive_mod.FetchError, SearchError, ValueError, LookupError) as exc:
        error = f"{type(exc).__name__}: {exc}"
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO tool_call (id, task_id, assignment_id, tool, args, status, result, error, model_call_id, duration_ms)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (new_id("tc"), task["id"], assignment["id"], tool, Jsonb(args), "error" if error else "ok",
             Jsonb(result) if result is not None else None, error, model_call_id, archive_mod.elapsed_ms(started)),
        )
    return _tool_call(conn, task["id"])


def _need(args: dict, *names: str) -> list:
    values = [args.get(n) for n in names]
    missing = [n for n, v in zip(names, values) if v in (None, "")]
    if missing:
        raise ToolError(f"missing argument {', '.join(missing)}")
    return values


def _radar(tools: Tools) -> RadarClient:
    if tools.radar is None:
        raise ToolError("News Radar is not available in this run")
    return tools.radar


def _run_tool(conn, tools: Tools, policy: Policy, assignment_id: str, tool: str, args: dict) -> tuple[dict, str | None]:
    """{documents, listing} for the next step, and the model call behind it if any."""
    shown = int(policy.research["max_documents_per_step"])
    if tool == "radar_search":
        (query,) = _need(args, "query")
        items = _radar(tools).search_items(query)
        if len(items) <= shown:
            return {"documents": [context.notice_item_document(i) | {"offset": 0} for i in items], "listing": []}, None
        listing = [
            {"ref": f"radar:item:{i.id}", "title": context.notice_item_document(i)["title"], "url": i.official_url or "",
             "date": i.meeting_date.isoformat() if i.meeting_date else "", "detail": " ".join(i.text.split())[:300]}
            for i in items[:MAX_LISTING]
        ]
        return {"documents": [], "listing": listing}, None
    if tool == "radar_item":
        (item_id,) = _need(args, "id")
        item = _radar(tools).get_item(item_id)
        if item is None:
            raise ToolError(f"News Radar has no notice item {item_id}")
        return {"documents": [context.notice_item_document(item) | {"offset": 0}], "listing": []}, None
    if tool == "radar_contracts":
        if not any(args.get(k) for k in ("query", "buyer", "supplier", "year")):
            raise ToolError("give at least one of query, buyer, supplier, year")
        found = _radar(tools).contracts(buyer=args.get("buyer"), supplier=args.get("supplier"), search=args.get("query"), year=args.get("year"))
        listing = [
            {"ref": f"radar:contract:{c.base_id}", "title": c.title or "", "url": "", "date": c.signed_on or "",
             "detail": f"preço contratual {c.contract_price}; adjudicatário(s) {c.suppliers}"}
            for c in found[:MAX_LISTING]
        ]
        return {"documents": [], "listing": listing}, None
    if tool == "radar_contract":
        (base_id,) = _need(args, "id")
        contract = _radar(tools).get_contract(base_id)
        if contract is None:
            raise ToolError(f"News Radar has no contract {base_id}")
        return {"documents": [context.contract_document(contract) | {"offset": 0}], "listing": []}, None
    if tool == "web_search":
        (query,) = _need(args, "query")
        if tools.searcher is None:
            raise ToolError("web search is not available in this run")
        results, call_id = tools.searcher.search(query)
        listing = [{"ref": r.url, "title": r.title, "url": r.url, "date": r.page_age or "", "detail": ""} for r in results]
        return {"documents": [], "listing": listing}, call_id
    if tool == "fetch":
        (url,) = _need(args, "url")
        if tools.fetcher is None:
            raise ToolError("fetching is not available in this run")
        doc = archive_mod.archive(conn, tools.data_dir, assignment_id, tools.fetcher.fetch(url))
        return {"documents": [_doc_entry(doc, 0)], "listing": []}, None
    if tool == "read":
        (doc_id,) = _need(args, "id")
        doc_id = doc_id.removeprefix("doc:")
        doc = conn.execute(
            """
            SELECT d.*, s.url, s.title FROM source_document d JOIN source s ON s.id = d.source_id
            WHERE d.id = %s AND s.assignment_id = %s
            """,
            (doc_id, assignment_id),
        ).fetchone()
        if doc is None:
            raise ToolError(f"no archived document {doc_id} in this investigation")
        offset = int(args.get("offset") or 0)
        if not 0 <= offset < len(doc["text"]):
            raise ToolError(f"offset {offset} is outside the document ({len(doc['text'])} characters)")
        return {"documents": [_doc_entry(doc, offset)], "listing": []}, None
    raise ToolError(f"unknown tool {tool}")


def _doc_entry(doc: dict, offset: int) -> dict:
    # The text stays in source_document; the next step loads it by id.
    return {"ref": f"doc:{doc['id']}", "kind": "web_document", "title": doc["title"] or "", "url": doc["url"],
            "date": doc["fetched_at"].date().isoformat(), "offset": offset, "source_document_id": doc["id"]}
