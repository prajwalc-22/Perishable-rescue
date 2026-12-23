import os
import sys
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db.setup import reseed, reset_database  # noqa: E402

TEST_DSN = os.environ.get("TEST_DATABASE_URL",
                          "postgresql://postgres:postgres@localhost:5432/perishable_rescue_test")


@pytest.fixture(scope="session")
def dsn():
    """A throw-away database; DB tests are skipped when PostgreSQL is not reachable."""
    try:
        reset_database(TEST_DSN)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL not available: {exc}")
    return TEST_DSN


@pytest.fixture
def db(dsn):
    """Fresh seed data for every test."""
    reseed(dsn)
    from engine import store
    conn = store.connect(dsn, autocommit=True)
    yield conn
    conn.close()
