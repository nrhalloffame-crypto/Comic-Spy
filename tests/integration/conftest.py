"""Shared database fixture: one clean, migrated database with the slate imported."""
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(scope="session")
def db_url():
    psycopg = pytest.importorskip("psycopg")
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set")
    assert "test" in URL.rsplit("/", 1)[-1], "TEST_DATABASE_URL must name a disposable *test* database"
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    return URL


@pytest.fixture(scope="session")
def migrated(db_url):
    from app.db import migrate

    applied = migrate(db_url, "ci")
    assert applied == ["0001_core.sql", "0002_slate_import.sql", "0003_queue.sql"]
    assert migrate(db_url, "ci") == []  # second run is a no-op
    return db_url


@pytest.fixture(scope="session")
def first_import(migrated):
    import psycopg

    from app.control.slate_import import import_slate

    with psycopg.connect(migrated) as conn:
        return import_slate(conn, ROOT / "data" / "slate" / "round1.yaml", "ci")
