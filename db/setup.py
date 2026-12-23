"""Create / reset the database: python -m db.setup [--no-seed]"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .seed import seed

DEFAULT_DSN = "postgresql://postgres:postgres@localhost:5432/perishable_rescue"
SQL_FILES = ["schema.sql", "triggers.sql", "views.sql"]
HERE = Path(__file__).parent


def get_dsn() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DSN)


def reset_database(dsn: str | None = None, with_seed: bool = True) -> dict:
    dsn = dsn or get_dsn()
    dbname = conninfo_to_dict(dsn)["dbname"]
    with psycopg.connect(make_conninfo(dsn, dbname="postgres"), autocommit=True) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone():
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        for name in SQL_FILES:
            conn.execute((HERE / name).read_text())
    summary = {}
    if with_seed:
        with psycopg.connect(dsn) as conn:
            summary = seed(conn)
    return summary


def reseed(dsn: str | None = None) -> dict:
    """Fast data reset (keeps schema, triggers and views)."""
    with psycopg.connect(dsn or get_dsn()) as conn:
        return seed(conn)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-seed", action="store_true")
    args = ap.parse_args()
    print(reset_database(with_seed=not args.no_seed))
