import dataclasses
import getpass
import json
from datetime import date, datetime
from decimal import Decimal

import typer

from journalist import db, llm, skills, workspace
from journalist.config import load_settings
from journalist.engine import analyse as analyse_engine
from journalist.engine.assess import assess as run_assess
from journalist.engine.plan import plan as run_plan
from journalist.engine import research as research_engine
from journalist.engine import approval, story as story_engine
from journalist.engine import correct as correct_engine
from journalist.engine import draft as draft_engine
from journalist.engine import review as review_engine
from journalist.policy import load_policy

app = typer.Typer(no_args_is_help=True, help="AI Journalist")
db_app = typer.Typer(no_args_is_help=True, help="Database")
radar_app = typer.Typer(no_args_is_help=True, help="Read News Radar")
llm_app = typer.Typer(no_args_is_help=True, help="Model access and spend")
evaluate_app = typer.Typer(no_args_is_help=True, help="Evaluation and the go/no-go gate (PRD §27, §28)")
app.add_typer(db_app, name="db")
app.add_typer(radar_app, name="radar")
app.add_typer(llm_app, name="llm")
app.add_typer(evaluate_app, name="evaluate")


def _conn():
    return db.connect(load_settings().database_url)


def _radar():
    # Imported here so commands that do not read News Radar work without it installed (as in CI).
    from journalist.radar.db_adapter import DbRadarClient

    return DbRadarClient(load_settings().radar_database_url)


def _policy():
    """The editorial policy in the mode AIJ_MODE names, or the policy file's own mode."""
    return load_policy(mode=load_settings().mode)


def _radar_for(conn, assignment_id: str):
    """A News Radar client if the assignment refers to News Radar, else None."""
    a = _found(workspace.get_assignment(conn, assignment_id), assignment_id)
    return _radar() if a["radar_ref"] else None


def _stage(fn, assignment_id: str, **kwargs):
    settings = load_settings()
    with _conn() as conn:
        try:
            return fn(conn, llm.AnthropicClient(), _radar_for(conn, assignment_id), assignment_id,
                      policy=_policy(), default_model=settings.model, **kwargs)
        except (LookupError, ValueError, skills.BudgetExceeded, llm.ModelRefused, skills.SkillError) as exc:
            typer.echo(f"{type(exc).__name__}: {exc}", err=True)
            raise typer.Exit(1)
        except TypeError as exc:
            if "authentication" not in str(exc):
                raise
            typer.echo("no model credentials: run `ant auth login` or put ANTHROPIC_API_KEY in .env", err=True)
            raise typer.Exit(1)


def _print(value) -> None:
    def default(o):
        if dataclasses.is_dataclass(o):
            return dataclasses.asdict(o)
        if isinstance(o, (date, datetime)):
            return o.isoformat()
        if isinstance(o, Decimal):
            return str(o)
        raise TypeError(type(o).__name__)

    typer.echo(json.dumps(value, default=default, ensure_ascii=False, indent=2))


def _found(value, what: str):
    if value is None:
        typer.echo(f"not found: {what}", err=True)
        raise typer.Exit(1)
    return value


@db_app.command("migrate")
def db_migrate():
    """Apply pending migrations."""
    with _conn() as conn:
        applied = db.migrate(conn)
    typer.echo("\n".join(applied) if applied else "nothing to apply")


@radar_app.command("search")
def radar_search(text: str):
    """Council notice items containing TEXT."""
    _print(_radar().search_items(text))


@radar_app.command("notice")
def radar_notice(ref: str):
    """A notice and its items, by meeting date (YYYY-MM-DD) or document version id."""
    _print(_found(_radar().get_notice(ref), ref))


@radar_app.command("item")
def radar_item(item_id: str):
    """One notice item by id (itm_...)."""
    _print(_found(_radar().get_item(item_id), item_id))


@radar_app.command("contracts")
def radar_contracts(buyer: str = None, supplier: str = None, search: str = None, year: int = None):
    """Contracts, filtered by buyer or supplier (entity id or NIF), title text and signature year."""
    _print(_radar().contracts(buyer=buyer, supplier=supplier, search=search, year=year))


@radar_app.command("contract")
def radar_contract(base_id: str):
    """One Portal BASE contract with its statements and evidence."""
    _print(_found(_radar().get_contract(base_id), base_id))


@radar_app.command("entity")
def radar_entity(ref: str):
    """An entity by id, NIF, or scheme:value."""
    _print(_found(_radar().get_entity(ref), ref))


@app.command("assign")
def assign(
    subject: str,
    notice_item: str = typer.Option(None, help="News Radar notice item id (itm_...) that prompted this"),
    contract: str = typer.Option(None, help="Portal BASE contract id that prompted this"),
):
    """Create an assignment from a subject, optionally tied to a News Radar item or contract."""
    if notice_item and contract:
        raise typer.BadParameter("give --notice-item or --contract, not both")
    ref = {"kind": "notice_item", "id": notice_item} if notice_item else {"kind": "contract", "id": contract} if contract else None
    with _conn() as conn:
        _print(workspace.create_assignment(conn, subject, actor=getpass.getuser(), radar_ref=ref))


@app.command("assignments")
def assignments():
    """List assignments, newest first."""
    with _conn() as conn:
        _print(workspace.list_assignments(conn))


@app.command("history")
def history(assignment_id: str):
    """State history of an assignment."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.history(conn, assignment_id))


@app.command("assess")
def assess(assignment_id: str):
    """Assess an assignment's newsworthiness (PRD §9.2), record the decision and move its state. One model call."""
    a = _stage(run_assess, assignment_id)
    _print({k: a[k] for k in ("id", "decision", "proposed_decision", "policy_adjustments", "reason", "human_review_triggers", "aggregate_with")}
           | {"scores": {d: v["score"] for d, v in a["scores"].items()}})


@app.command("plan")
def plan(assignment_id: str):
    """Write the next research brief for an assessed assignment (PRD §10). One model call."""
    _print(_brief_view(_stage(run_plan, assignment_id)))


@app.command("brief")
def brief(assignment_id: str, version: int = typer.Option(None, help="Brief version; latest if omitted")):
    """Show a stored research brief with its questions and hypotheses."""
    with _conn() as conn:
        _print(_brief_view(_found(workspace.get_brief(conn, assignment_id, version), assignment_id)))


def _research(conn, client, radar, assignment_id, *, policy, default_model, max_steps):
    settings = load_settings()
    if radar is None:
        try:
            radar = _radar()        # research may look things up in News Radar even for a manual subject
        except Exception:
            radar = None
    tools = research_engine.Tools(
        radar=radar,
        searcher=research_engine.default_searcher(conn, client, policy, assignment_id, default_model),
        fetcher=research_engine.default_fetcher(policy),
        data_dir=settings.data_dir,
    )
    try:
        return research_engine.research(conn, client, tools, assignment_id, policy=policy, default_model=default_model, max_steps=max_steps)
    finally:
        tools.fetcher.close()


@app.command("research")
def research(
    assignment_id: str,
    steps: int = typer.Option(None, help="Stop after this many steps (resume later by running research again)"),
):
    """Run or resume the research loop on a planned assignment (PRD §11.3). One model call per step, plus one per web search."""
    out = _stage(_research, assignment_id, max_steps=steps)
    _print({"run": {k: out.run[k] for k in ("id", "status", "stop_reason", "detail")}, "steps_this_time": out.steps} | out.summary)


@app.command("steps")
def steps_log(assignment_id: str):
    """The research log: each step's focus question, action, tool outcome and what code rejected."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.research_log(conn, assignment_id))


@app.command("sources")
def sources(assignment_id: str):
    """Sources consulted, with their archived documents."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.sources(conn, assignment_id))


@app.command("evidence")
def evidence(assignment_id: str, question: int = typer.Option(None, help="Only evidence for this question ordinal (latest brief)")):
    """Evidence recorded by research, with quotes and where they are in the archived text."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.evidence(conn, assignment_id, question))


def _radar_or_none(radar):
    """News Radar for re-reading its records, even for a manual subject; None when it is not installed or configured."""
    if radar is not None:
        return radar
    try:
        return _radar()
    except Exception:
        return None


def _analyse(conn, client, radar, assignment_id, *, policy, default_model):
    return analyse_engine.analyse(conn, client, _radar_or_none(radar), assignment_id, policy=policy, default_model=default_model)


def _check_view(run: dict, all_results: bool = False) -> dict:
    shown = [r for r in run["results"] if all_results or r["status"] != "pass"]
    return {"id": run["id"], "passed": run["passed"], "counts": run["counts"],
            "results": [{k: r[k] for k in ("check_name", "subject", "status", "detail")} for r in shown]}


@app.command("analyse")
def analyse(assignment_id: str):
    """Turn the research record into claims and calculations (PRD §12, §14.3), then run the deterministic checks. One model call."""
    out = _stage(_analyse, assignment_id)
    a = out.analysis
    with _conn() as conn:
        n_claims = len(workspace.claims(conn, assignment_id))
    _print({"analysis": {k: a[k] for k in ("id", "version", "summary", "frameworks", "contradictions", "gaps", "human_review_triggers", "rejected")},
            "claims": n_claims, "checks": _check_view(out.check_run), "state": out.state})


@app.command("claims")
def claims(assignment_id: str, version: int = typer.Option(None, help="Analysis version; latest if omitted")):
    """Claims of an analysis with class, evidence, dependencies and check status, and its calculations."""
    with _conn() as conn:
        _found(workspace.get_analysis(conn, assignment_id, version), f"analysis for {assignment_id}")
        _print({"claims": workspace.claims(conn, assignment_id, version), "calculations": workspace.calculations(conn, assignment_id, version)})


@app.command("check")
def check(assignment_id: str, all_results: bool = typer.Option(False, "--all", help="Show passing results too")):
    """Re-run the deterministic checks on the latest analysis (technical-discovery §4.4). No model call."""
    with _conn() as conn:
        try:
            run = analyse_engine.verify(conn, assignment_id, policy=_policy(), radar=_radar_or_none(_radar_for(conn, assignment_id)))
        except LookupError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1)
        _print(_check_view(run, all_results))
    if not run["passed"]:
        raise typer.Exit(2)


@app.command("affected")
def affected(evidence_id: str):
    """Current claims that rest on a piece of evidence, directly or through other claims (PRD §14.3)."""
    with _conn() as conn:
        _print(workspace.affected_by_evidence(conn, evidence_id))


# --- Draft, review, approval, correction (increment 5) ---------------------------------------------------


def _story_view(conn, assignment_id: str, v: dict, run: dict | None = None) -> dict:
    run = run or workspace.latest_story_check_run(conn, v["id"])
    review = workspace.get_review(conn, assignment_id, v["id"])
    return {
        **{k: v[k] for k in ("id", "version", "kind", "content_type", "story_brief", "information_request", "corrections", "notes_for_reviewer", "rejected")},
        "sentences": [{k: s[k] for k in ("ordinal", "part", "paragraph", "kind", "text", "claims")} for s in v["sentences"]],
        "checks": _check_view(run) if run else None,
        "review": {k: review[k] for k in ("id", "outcome", "proposed_outcome", "adjustments", "summary", "information_gain", "human_review_triggers", "rejected")}
        | {"findings": [{k: f[k] for k in ("ordinal", "question", "severity", "sentences", "claims", "detail", "suggestion")} for f in review["findings"]]}
        if review else None,
    }


def _draft(conn, client, radar, assignment_id, *, policy, default_model):
    return draft_engine.draft(conn, client, radar, assignment_id, policy=policy, default_model=default_model)


@app.command("draft")
def draft(assignment_id: str):
    """Write the article from the checked claims (PRD §16), or revise the latest version, then run the article checks. One model call."""
    out = _stage(_draft, assignment_id)
    with _conn() as conn:
        _print(_story_view(conn, assignment_id, out.story_version, out.check_run) | {"state": out.state})


@app.command("story")
def story(
    assignment_id: str,
    version: int = typer.Option(None, help="Story version; latest if omitted"),
    markdown: bool = typer.Option(False, "--markdown", help="Render for a reader instead of the sentence-to-claim map"),
):
    """A story version: sentences with the claims each maps to, its checks and review; or the article as Markdown."""
    with _conn() as conn:
        v = _found(workspace.get_story_version(conn, assignment_id, version), f"story for {assignment_id}")
        if markdown:
            typer.echo(story_engine.render(conn, assignment_id, _policy(), v["version"]))
        else:
            _print(_story_view(conn, assignment_id, v))


@app.command("versions")
def versions(assignment_id: str):
    """Story versions of an assignment, with kind and headline."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.story_versions(conn, assignment_id))


def _review(conn, client, radar, assignment_id, *, policy, default_model):
    return review_engine.review(conn, client, _radar_or_none(radar), assignment_id, policy=policy, default_model=default_model)


@app.command("review")
def review(assignment_id: str):
    """Critical review of the latest story version (PRD §17), against the original evidence. One model call."""
    out = _stage(_review, assignment_id)
    r = out.review
    _print({k: r[k] for k in ("id", "outcome", "proposed_outcome", "adjustments", "summary", "information_gain", "human_review_triggers", "rejected")}
           | {"findings": [{k: f[k] for k in ("ordinal", "question", "severity", "sentences", "claims", "detail", "suggestion")} for f in r["findings"]],
              "state": out.state})


def _human(fn, assignment_id: str, **kwargs):
    with _conn() as conn:
        try:
            _print(fn(conn, assignment_id, policy=_policy(), **kwargs))
        except (LookupError, ValueError) as exc:
            typer.echo(f"{type(exc).__name__}: {exc}", err=True)
            raise typer.Exit(1)


@app.command("approve")
def approve(
    assignment_id: str,
    editor: str = typer.Option(None, help="Who approves; defaults to the login name"),
    note: str = typer.Option("", help="Required when the review outcome is not ready_for_approval"),
):
    """Approve the latest story version (PRD §18). Needs a review and passed claim and article checks."""
    _human(approval.approve, assignment_id, actor=editor or getpass.getuser(), note=note)


@app.command("reject")
def reject(assignment_id: str, note: str = typer.Option(..., help="Why"), editor: str = typer.Option(None, help="Defaults to the login name")):
    """Reject the story; the assignment is suspended by the policy (closing is left to a person)."""
    _human(approval.reject, assignment_id, actor=editor or getpass.getuser(), note=note)


@app.command("return")
def send_back(
    assignment_id: str,
    to: str = typer.Option(..., "--to", help="drafting, analysing, researching or planning (policy approval.return_to)"),
    note: str = typer.Option(..., help="What to change; shown to the next draft when returning to drafting"),
    editor: str = typer.Option(None, help="Defaults to the login name"),
):
    """Send an assignment back to an earlier stage, with a note."""
    _human(approval.send_back, assignment_id, to_state=to, actor=editor or getpass.getuser(), note=note)


def _correct(conn, client, radar, assignment_id, *, policy, default_model, **kwargs):
    return correct_engine.correct(conn, client, _radar_or_none(radar), assignment_id, policy=policy, default_model=default_model, **kwargs)


@app.command("correct")
def correct(
    assignment_id: str,
    reason: str = typer.Option(..., help="What was wrong, for the record and the reader-facing notice"),
    claim: str = typer.Option(None, help="Key of the claim to correct (latest analysis)"),
    evidence: str = typer.Option(None, help="Id of evidence that no longer holds (evd_...); it is withdrawn"),
    text: str = typer.Option(None, help="Corrected claim text"),
    cls: str = typer.Option(None, "--class", help="Corrected epistemic class"),
    withdraw: bool = typer.Option(False, help="Withdraw the claim"),
    editor: str = typer.Option(None, help="Defaults to the login name"),
):
    """Correct a claim or withdraw evidence (PRD §25): new analysis and story versions, affected claims and sentences listed. One model call."""
    out = _stage(_correct, assignment_id, actor=editor or getpass.getuser(), reason=reason, claim=claim, evidence=evidence, text=text, cls=cls,
                 withdraw=withdraw)
    c = out.correction
    with _conn() as conn:
        _print({"correction": {k: c[k] for k in ("id", "target_kind", "target", "change", "reason", "affected_claims", "affected_sentences",
                                                 "from_version", "to_version")},
                "claim_checks": _check_view(out.claim_check_run), "story": _story_view(conn, assignment_id, out.story_version, out.check_run),
                "state": out.state})


@app.command("corrections")
def corrections(assignment_id: str):
    """Corrections recorded for an assignment, with the claims and sentences each affected."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.corrections(conn, assignment_id))


@app.command("actions")
def actions(assignment_id: str):
    """What people did: approvals, rejections, returns."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.human_actions(conn, assignment_id))


@app.command("followups")
def followups(assignment_id: str):
    """Things to follow up after a story, proposed by review."""
    with _conn() as conn:
        _found(workspace.get_assignment(conn, assignment_id), assignment_id)
        _print(workspace.followups(conn, assignment_id))


@app.command("skills")
def skills_list():
    """Skills available, with versions."""
    _print([{"name": s.name, "version": s.version, "stage": s.stage, "purpose": s.purpose.strip()} for s in map(skills.load, skills.available())])


def _brief_view(b: dict) -> dict:
    keep = ("id", "version", "subject", "relevance", "main_question", "known_facts", "unknowns", "potential_sources", "methods",
            "limitations", "editorial_risks", "budget", "completion_criteria", "skill", "policy_version")
    return {k: b[k] for k in keep} | {
        "questions": [{k: q[k] for k in ("ordinal", "priority", "category", "text", "rationale", "suggested_sources", "status", "answer")} for q in b["questions"]],
        "hypotheses": [{k: h[k] for k in ("ordinal", "statement", "would_support", "would_refute", "status", "status_reason")} for h in b["hypotheses"]],
    }


@llm_app.command("ping")
def llm_ping():
    """Send one minimal request to the configured model and log it. Costs a fraction of a cent."""
    settings = load_settings()
    with _conn() as conn:
        done = llm.call(
            conn, llm.AnthropicClient(), stage="ping", model=settings.model, effort="low", max_tokens=1000,
            system="Responde em português de Portugal.", messages=[{"role": "user", "content": "Responde apenas: pronto."}],
        )
        _print({"text": done.text, "served_model": done.served_model, "usage": done.usage, "cost_usd": llm.cost_usd(done.served_model, done.usage)})


@llm_app.command("spend")
def llm_spend(assignment_id: str = typer.Argument(None)):
    """Calls, tokens and cost so far, overall or for one assignment."""
    with _conn() as conn:
        _print(llm.spend(conn, assignment_id))


# --- Evaluation and the go/no-go gate (increment 6) ------------------------------------------------------


def _eval_dir(run_id: str):
    return load_settings().data_dir / "eval" / run_id


def _run_or_latest(conn, run_id: str | None) -> dict:
    from journalist.evaluation import run as eval_run

    r = eval_run.get(conn, run_id) if run_id else eval_run.latest_run(conn)
    return _found(r, run_id or "any evaluation run")


@evaluate_app.command("run")
def evaluate_run(
    case: list[str] = typer.Option(None, "--case", help="Reference case id (repeat); all of eval/reference/ if omitted"),
    approach: list[str] = typer.Option(None, "--approach", help="aij, baseline_1, baseline_2 (repeat); all three if omitted"),
    note: str = typer.Option("", help="Why this run, for the record"),
):
    """Run the reference set through the AI Journalist (up to where a person must act) and the baselines, check the skills'
    cases on what was produced, and write the labelling and blind-review sheets. Real model calls: up to the policy's cost
    ceiling per case for the AI Journalist, plus a few calls per case for the baselines."""
    from journalist.evaluation import components, reference, sheets
    from journalist.evaluation import run as eval_run

    settings = load_settings()
    policy = _policy()
    try:
        all_cases = reference.load()
        cases = reference.select(all_cases, case)
    except reference.ReferenceError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1)
    radar = _radar_or_none(None)
    if radar is None:
        typer.echo("News Radar is not reachable (needs ../newradar installed and its database running): every reference case starts there", err=True)
        raise typer.Exit(1)
    client = llm.AnthropicClient()

    def tools_for(conn, assignment_id):
        return research_engine.Tools(
            radar=radar,
            searcher=research_engine.default_searcher(conn, client, policy, assignment_id, settings.model),
            fetcher=research_engine.default_fetcher(policy),
            data_dir=settings.data_dir,
        )

    with _conn() as conn:
        try:
            r = eval_run.evaluate(conn, client, radar, tools_for, cases=cases, approaches=approach or list(eval_run.APPROACHES),
                                  policy=policy, default_model=settings.model, note=note, progress=lambda m: typer.echo(m, err=True))
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1)
        components.evaluate(conn, r["id"], policy=policy)
        written = sheets.export(conn, r["id"], _eval_dir(r["id"]), {c.id: c for c in all_cases})
        _print({"run": r["id"], "status": r["status"], "articles": [_article_view(a) for a in eval_run.articles(conn, r["id"])],
                "sheets": str(_eval_dir(r["id"])), "files": len(written),
                "next": f"fill the sheets, then: journalist evaluate import {r['id']} && journalist evaluate gate {r['id']}"})


def _article_view(a: dict) -> dict:
    return {k: a[k] for k in ("case_id", "expected", "approach", "outcome", "final_state", "cost_usd", "model_calls", "duration_ms", "error",
                              "assignment_id")}


@evaluate_app.command("components")
def evaluate_components(
    run_id: str = typer.Argument(None, help="Evaluation run; the latest if omitted"),
    rerun: bool = typer.Option(False, help="Call the current skill again on each stored input (one model call per case)"),
):
    """Check every skill's cases (skills/*/cases/) against what the run produced (PRD §28.4)."""
    from journalist.evaluation import components

    settings = load_settings()
    with _conn() as conn:
        r = _run_or_latest(conn, run_id)
        results = components.evaluate(conn, r["id"], policy=_policy(), client=llm.AnthropicClient() if rerun else None,
                                      default_model=settings.model, rerun=rerun)
    _print([dataclasses.asdict(x) for x in results])


@evaluate_app.command("sheets")
def evaluate_sheets(run_id: str = typer.Argument(None), out: str = typer.Option(None, help="Folder; $AIJ_DATA_DIR/eval/<run> if omitted")):
    """Write the claim labels and blind-review sheets for a run (again), keeping what was already imported."""
    from pathlib import Path

    from journalist.evaluation import reference, sheets

    with _conn() as conn:
        r = _run_or_latest(conn, run_id)
        folder = Path(out) if out else _eval_dir(r["id"])
        written = sheets.export(conn, r["id"], folder, {c.id: c for c in reference.load()})
    _print({"folder": str(folder), "files": [str(p) for p in written]})


@evaluate_app.command("import")
def evaluate_import(run_id: str = typer.Argument(None), folder: str = typer.Option(None, help="Folder; $AIJ_DATA_DIR/eval/<run> if omitted")):
    """Read filled claim labels and blind reviews back into the run."""
    from pathlib import Path

    from journalist.evaluation import sheets

    with _conn() as conn:
        r = _run_or_latest(conn, run_id)
        _print(sheets.load(conn, r["id"], Path(folder) if folder else _eval_dir(r["id"])))


@evaluate_app.command("add-article")
def evaluate_add_article(
    run_id: str,
    case: str,
    file: str = typer.Option(..., help="Markdown file with the article (or a line starting SEM NOTÍCIA: and why)"),
):
    """Add a journalist's article for a case (baseline 4, optional) so it joins the blind review. Re-run sheets afterwards."""
    from pathlib import Path

    from journalist.evaluation import reference
    from journalist.evaluation import run as eval_run

    with _conn() as conn:
        try:
            c = reference.select(reference.load(), [case])[0]
            _print(_article_view(eval_run.add_article(conn, run_id, c, Path(file).read_text())))
        except (reference.ReferenceError, LookupError, ValueError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1)


@evaluate_app.command("gate")
def evaluate_gate(run_id: str = typer.Argument(None, help="Evaluation run; the latest if omitted")):
    """Decide go, no-go or incomplete from a run, and write gate.md next to its sheets. Exit 2 unless go."""
    from journalist.evaluation import gate
    from journalist.evaluation import run as eval_run

    with _conn() as conn:
        r = _run_or_latest(conn, run_id)
        result = gate.decide(conn, r["id"], _policy())
        md = gate.report(result, eval_run.get(conn, r["id"]), eval_run.articles(conn, r["id"]))
    path = _eval_dir(r["id"]) / "gate.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(md)
    typer.echo(md)
    typer.echo(f"written to {path}", err=True)
    if result["decision"] != "go":
        raise typer.Exit(2)


@evaluate_app.command("runs")
def evaluate_runs():
    """Evaluation runs, newest first, with their gate decision."""
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM eval_run ORDER BY created_at DESC").fetchall()
    _print([{k: r[k] for k in ("id", "status", "mode", "model", "policy_version", "code_version", "cases", "approaches", "note", "created_at")}
            | {"decision": (r["gate"] or {}).get("decision")} for r in rows])


@evaluate_app.command("show")
def evaluate_show(run_id: str = typer.Argument(None)):
    """One evaluation run: versions measured, each article with its metrics, and the component cases."""
    from journalist.evaluation import components
    from journalist.evaluation import run as eval_run

    with _conn() as conn:
        r = _run_or_latest(conn, run_id)
        _print({"run": {k: r[k] for k in ("id", "status", "mode", "model", "policy_version", "skills", "code_version", "note", "created_at")},
                "articles": [_article_view(a) | {"metrics": a["metrics"]} for a in eval_run.articles(conn, r["id"])],
                "components": [{k: c[k] for k in ("skill", "case_file", "source", "status", "failures", "detail")} for c in components.latest(conn, r["id"])],
                "gate": (r["gate"] or {}).get("decision")})
