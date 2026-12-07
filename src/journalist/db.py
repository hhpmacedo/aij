from pathlib import Path

import psycopg
from psycopg.rows import dict_row

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def connect(database_url: str) -> psycopg.Connection:
    """Autocommit: writes group themselves with `conn.transaction()`, so a model_call row written before a later
    failure stays committed (technical-discovery D5) instead of being rolled back with the caller's work."""
    return psycopg.connect(database_url, row_factory=dict_row, autocommit=True)


def migrate(conn: psycopg.Connection, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending .sql migrations in filename order. Returns the names applied."""
    with conn.transaction():
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migration (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migration")}
    applied = []
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.name in done:
            continue
        with conn.transaction():
            conn.execute(path.read_text())
            conn.execute("INSERT INTO schema_migration (name) VALUES (%s)", (path.name,))
        applied.append(path.name)
    return applied
