"""Test database selection.

By default tests use SQLite. Set OPTIONS_LAB_TEST_DB_URL (e.g. postgresql://postgres@/optlab_test?host=/tmp&port=5433)
to run the same tests against PostgreSQL; each call gets a freshly emptied schema.
"""
import os

from sqlalchemy import text

from app.db import Base, make_engine

PG = os.environ.get("OPTIONS_LAB_TEST_DB_URL")


def fresh_db_url(sqlite_url: str = "sqlite://") -> str:
    if not PG:
        return sqlite_url
    eng = make_engine(PG)
    with eng.begin() as c:  # previous tests' sessions may still hold locks; end them (test database only)
        c.execute(text("select pg_terminate_backend(pid) from pg_stat_activity "
                       "where datname = current_database() and pid <> pg_backend_pid()"))
    Base.metadata.drop_all(eng)
    eng.dispose()
    return PG


def fresh_engine():
    return make_engine(fresh_db_url())
