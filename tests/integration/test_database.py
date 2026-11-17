"""Runs against a real PostgreSQL (TEST_DATABASE_URL). CI provides one; locally use `make test-db`."""
import os
import subprocess
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def migrated():
    from app.db import migrate

    assert "test" in URL.rsplit("/", 1)[-1], "TEST_DATABASE_URL must name a disposable *test* database"
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
    applied = migrate(URL, "ci")
    assert applied == ["0001_core.sql", "0002_slate_import.sql"]
    assert migrate(URL, "ci") == []  # second run is a no-op
    return URL


def test_slate_import_is_idempotent(migrated):
    from app.control.slate_import import import_slate

    with psycopg.connect(migrated) as conn:
        first = import_slate(conn, ROOT / "data" / "slate" / "round1.yaml", "ci")
        second = import_slate(conn, ROOT / "data" / "slate" / "round1.yaml", "ci")
    assert (first["episodes_inserted"], first["holds_created"]) == (125, 25)
    assert (second["episodes_unchanged"], second["holds_created"], second["conflicts"]) == (125, 0, [])


def test_queue_skips_held_playlist(migrated):
    from app.control.scheduler import next_topics, readiness

    with psycopg.connect(migrated) as conn:
        codes = [t.episode_code for t in next_topics(conn, 100)]
        report = readiness(conn)
    assert codes[49:51] == ["CS-050", "CS-076"]
    assert report["held_episodes"] == 25 and report["scheduling_enabled"] is False


def test_sql_contract_suite(migrated):
    import json

    import yaml

    doc = json.dumps(yaml.safe_load((ROOT / "data" / "slate" / "round1.yaml").read_text()))
    result = subprocess.run(["psql", migrated, "-v", "ON_ERROR_STOP=1", "-v", f"doc={doc}",
                             "-f", str(ROOT / "tests" / "sql" / "test_schema.sql")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "schema tests passed" in result.stdout
