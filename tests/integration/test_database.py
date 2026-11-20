"""Migrations, slate import, queue order and the SQL contract suites against real PostgreSQL."""
import json
import subprocess
from pathlib import Path

import pytest
import yaml

psycopg = pytest.importorskip("psycopg")
ROOT = Path(__file__).resolve().parents[2]


def test_slate_import_is_idempotent(migrated, first_import):
    from app.control.slate_import import import_slate

    assert (first_import["episodes_inserted"], first_import["holds_created"]) == (125, 25)
    with psycopg.connect(migrated) as conn:
        second = import_slate(conn, ROOT / "data" / "slate" / "round1.yaml", "ci")
    assert (second["episodes_unchanged"], second["holds_created"], second["conflicts"]) == (125, 0, [])


def test_queue_skips_held_playlist(migrated, first_import):
    from app.control.scheduler import next_topics, readiness

    with psycopg.connect(migrated) as conn:
        codes = [t.episode_code for t in next_topics(conn, 125)]
        report = readiness(conn)
    assert not any(f"CS-{n:03d}" in codes for n in range(51, 76))
    assert codes[codes.index("CS-050") + 1] == "CS-076"
    assert report["held_episodes"] == 25 and report["scheduling_enabled"] is False


@pytest.mark.parametrize("suite", ["test_schema.sql", "test_queue.sql", "test_access.sql", "test_invalidation.sql"])
def test_sql_suites(migrated, first_import, suite):
    doc = json.dumps(yaml.safe_load((ROOT / "data" / "slate" / "round1.yaml").read_text()))
    result = subprocess.run(["psql", migrated, "-v", "ON_ERROR_STOP=1", "-v", f"doc={doc}",
                             "-f", str(ROOT / "tests" / "sql" / suite)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "tests passed" in result.stdout
