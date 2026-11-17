"""Section 1.3 completion check: one fixture episode can be traced across the database,
worker logs and private media artifacts (Implementation Guide §1)."""
import shutil

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def env(migrated, first_import, tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg/ffprobe not installed")
    from app.adapters.storage import LocalStore
    from app.config import load_settings

    settings = load_settings({
        "DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
        "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault"),
        "RENDER_TMP_DIR": str(tmp_path / "render"), "LEASE_SECONDS": "60",
    })
    store = LocalStore(settings.local_storage_root, settings.max_upload_bytes)
    return settings, store, (lambda: psycopg.connect(migrated, autocommit=True))


def _job_report(connect) -> str:
    with connect() as conn:
        rows = conn.execute("""SELECT j.id, j.stage, j.status, j.failure_reason, j.blocked_detail,
                                      (SELECT a.log FROM job_attempts a WHERE a.job_id = j.id
                                       ORDER BY a.attempt_no DESC LIMIT 1)
                               FROM jobs j ORDER BY j.id""").fetchall()
    return "\n".join(str(r) for r in rows)


def test_fixture_episode_traces_end_to_end(env):
    from app.control.approvals import ApprovalError, approve, awaiting_approval
    from app.control.trace import render_text, start, trace_report
    from app.workers.base import run_until_idle
    from app.workers.registry import PRODUCTION_HANDLERS, PUBLISHER_HANDLERS

    settings, store, connect = env
    with connect() as conn:
        start(conn, "CS-001")

    # Production stages run up to the human approval gate.
    ran = run_until_idle(connect, settings, store, PRODUCTION_HANDLERS)
    assert [c.stage for c in ran] == ["research", "script", "merchandising", "animatic", "editorial_animatic",
                                      "render", "editorial_final"], _job_report(connect)
    # The production worker never runs the publisher, and nothing is published without approval.
    assert run_until_idle(connect, settings, store, PUBLISHER_HANDLERS) == []

    with connect() as conn:
        (code, render_id, sha, _key), = awaiting_approval(conn)
        assert code == "CS-001"
        with pytest.raises(ApprovalError, match="checksum mismatch"):
            approve(conn, "CS-001", render_id, "0" * 64, "editor@test", "FIXTURE-CHANNEL")
        approve(conn, "CS-001", render_id, sha, "editor@test", "FIXTURE-CHANNEL")

    assert [c.stage for c in run_until_idle(connect, settings, store, PUBLISHER_HANDLERS)] == ["publish"], _job_report(connect)
    assert [c.stage for c in run_until_idle(connect, settings, store, PRODUCTION_HANDLERS)] == ["reporting", "memory"], _job_report(connect)

    with connect() as conn:
        rep = trace_report(conn, store, settings.vault_path, "CS-001")
    print(render_text(rep))
    assert rep.ok, rep.problems
    assert rep.release["video_id"].startswith("FIXTURE-") and rep.release["status"] == "uploaded_private"
    assert rep.approval["editor"] == "editor@test"
    assert rep.vault_note["verified"] and rep.vault_note["path"] == "episodes/_fixtures/CS-001.md"
    assert all(o["verified"] for o in rep.objects) and len(rep.objects) >= 8

    # Tampering with a stored file is caught by the trace.
    final_key = next(o["object_key"] for o in rep.objects if o["kind"] == "render")
    (settings.local_storage_root / final_key).write_bytes(b"tampered")
    with connect() as conn:
        tampered = trace_report(conn, store, settings.vault_path, "CS-001")
    assert any("missing or altered" in p for p in tampered.problems)

