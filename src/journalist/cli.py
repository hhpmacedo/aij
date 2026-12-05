import dataclasses
import getpass
import json
from datetime import date, datetime
from decimal import Decimal

import typer

from journalist import db, llm, workspace
from journalist.config import load_settings
from journalist.radar.db_adapter import DbRadarClient

app = typer.Typer(no_args_is_help=True, help="AI Journalist")
db_app = typer.Typer(no_args_is_help=True, help="Database")
radar_app = typer.Typer(no_args_is_help=True, help="Read News Radar")
llm_app = typer.Typer(no_args_is_help=True, help="Model access and spend")
app.add_typer(db_app, name="db")
app.add_typer(radar_app, name="radar")
app.add_typer(llm_app, name="llm")


def _conn():
    return db.connect(load_settings().database_url)


def _radar() -> DbRadarClient:
    return DbRadarClient(load_settings().radar_database_url)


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
