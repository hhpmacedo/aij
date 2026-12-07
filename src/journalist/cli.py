import dataclasses
import getpass
import json
from datetime import date, datetime
from decimal import Decimal

import typer

from journalist import db, llm, skills, workspace
from journalist.config import load_settings
from journalist.engine.assess import assess as run_assess
from journalist.engine.plan import plan as run_plan
from journalist.policy import load_policy

app = typer.Typer(no_args_is_help=True, help="AI Journalist")
db_app = typer.Typer(no_args_is_help=True, help="Database")
radar_app = typer.Typer(no_args_is_help=True, help="Read News Radar")
llm_app = typer.Typer(no_args_is_help=True, help="Model access and spend")
app.add_typer(db_app, name="db")
app.add_typer(radar_app, name="radar")
app.add_typer(llm_app, name="llm")


def _conn():
    return db.connect(load_settings().database_url)


def _radar():
    # Imported here so commands that do not read News Radar work without it installed (as in CI).
    from journalist.radar.db_adapter import DbRadarClient

    return DbRadarClient(load_settings().radar_database_url)


def _radar_for(conn, assignment_id: str):
    """A News Radar client if the assignment refers to News Radar, else None."""
    a = _found(workspace.get_assignment(conn, assignment_id), assignment_id)
    return _radar() if a["radar_ref"] else None


def _stage(fn, assignment_id: str):
    settings = load_settings()
    with _conn() as conn:
        try:
            return fn(conn, llm.AnthropicClient(), _radar_for(conn, assignment_id), assignment_id,
                      policy=load_policy(), default_model=settings.model)
        except (LookupError, ValueError, skills.BudgetExceeded, llm.ModelRefused) as exc:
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


@app.command("skills")
def skills_list():
    """Skills available, with versions."""
    _print([{"name": s.name, "version": s.version, "stage": s.stage, "purpose": s.purpose.strip()} for s in map(skills.load, skills.available())])


def _brief_view(b: dict) -> dict:
    keep = ("id", "version", "subject", "relevance", "main_question", "known_facts", "unknowns", "potential_sources", "methods",
            "limitations", "editorial_risks", "budget", "completion_criteria", "skill", "policy_version")
    return {k: b[k] for k in keep} | {
        "questions": [{k: q[k] for k in ("ordinal", "priority", "category", "text", "rationale", "suggested_sources", "status")} for q in b["questions"]],
        "hypotheses": [{k: h[k] for k in ("ordinal", "statement", "would_support", "would_refute", "status")} for h in b["hypotheses"]],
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
