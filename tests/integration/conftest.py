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
    assert applied == ["0001_core.sql", "0002_slate_import.sql", "0003_queue.sql", "0004_access.sql",
                       "0005_invalidation.sql", "0006_live_research.sql", "0007_comic_from_sources.sql", "0008_reference_library.sql", "0009_storyboard_notes.sql",
                       "0010_panel_images.sql", "0011_voice.sql",
                       "0012_storyboard_edits.sql", "0013_animatic_approval.sql",
                       "0014_animatic_approval_older_renders.sql", "0015_panel_depths.sql",
                       "0016_panel_clips.sql", "0017_knowledge.sql", "0018_course.sql", "0019_course_practice.sql",
                       "0020_clip_references.sql", "0021_course_m7.sql", "0022_course_unwatched.sql",
                       "0023_course_practice_m7.sql", "0024_station.sql",
                       "0025_station_practice_cut.sql", "0026_cast3d.sql",
                       "0027_pose_frames.sql", "0028_pose_frames_ranking.sql"]
    assert migrate(db_url, "ci") == []  # second run is a no-op
    return db_url


@pytest.fixture(scope="session")
def first_import(migrated):
    import psycopg

    from app.control.slate_import import import_slate

    with psycopg.connect(migrated) as conn:
        return import_slate(conn, ROOT / "data" / "slate" / "round1.yaml", "ci")


LOGINS = {"operator_t": ["operator"], "worker_t": ["worker"], "render_t": ["worker"],
          "publisher_t": ["publisher"], "editor_t": ["editor"], "scheduler_t": ["scheduler"]}


@pytest.fixture(scope="session")
def logins(migrated):
    """One database login per person/service; returns login -> connection URL."""
    import psycopg
    from urllib.parse import urlsplit, urlunsplit

    from app.control.access import add_login

    parts = urlsplit(migrated)
    urls = {}
    with psycopg.connect(migrated, autocommit=True) as conn:
        for login, roles in LOGINS.items():
            password = add_login(conn, login, roles, f"{login}-pw")
            netloc = f"{login}:{password}@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
            urls[login] = urlunsplit(parts._replace(netloc=netloc))
    return urls
