import os
import secrets

import psycopg
import pytest

from journalist import db
from journalist.config import load_settings


@pytest.fixture()
def conn():
    """A connection whose tables live in a throwaway schema, dropped afterwards."""
    url = os.environ.get("AIJ_TEST_DATABASE_URL", load_settings().database_url)
    try:
        connection = db.connect(url)
    except psycopg.OperationalError as exc:
        pytest.skip(f"journalist database not reachable: {exc}")
    schema = f"test_{secrets.token_hex(6)}"
    connection.execute(f"CREATE SCHEMA {schema}")
    connection.execute(f"SET search_path TO {schema}")
    connection.commit()
    db.migrate(connection)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.execute(f"DROP SCHEMA {schema} CASCADE")
        connection.commit()
        connection.close()
