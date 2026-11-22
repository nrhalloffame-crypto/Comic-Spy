"""Section 1.3 completion check: one fixture episode can be traced across the database,
worker logs and private media artifacts (Implementation Guide §1)."""
import shutil

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def env(migrated, first_import, logins, tmp_path):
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

    def as_login(login):
        return lambda: psycopg.connect(logins[login], autocommit=True)

    return settings, store, as_login


def _job_report(connect) -> str:
    with connect() as conn:  # any login can read the control plane
        rows = conn.execute("""SELECT j.id, j.stage, j.status, j.failure_reason, j.blocked_detail,
                                      (SELECT a.log FROM job_attempts a WHERE a.job_id = j.id
                                       ORDER BY a.attempt_no DESC LIMIT 1)
                               FROM jobs j ORDER BY j.id""").fetchall()
    return "\n".join(str(r) for r in rows)


def test_fixture_episode_traces_end_to_end(env):
    from app.control.approvals import ApprovalError, approve, awaiting_approval
    from app.control.trace import render_text, start, trace_report
    from app.workers.base import run_until_idle
    from app.workers.registry import PRODUCTION_HANDLERS, PUBLISHER_HANDLERS, RENDER_HANDLERS

    settings, store, as_login = env
    operator, worker, render = as_login("operator_t"), as_login("worker_t"), as_login("render_t")
    editor, publisher = as_login("editor_t"), as_login("publisher_t")

    from app.control.seed import seed

    with operator() as conn:
        report = seed(conn, store, settings, "operator_t")
        assert report.slate["conflicts"] == [] and len(report.assets) == 8 + 1 + 5
        again = seed(conn, store, settings, "operator_t")  # idempotent
        assert not any(a["registered"] or a["uploaded"] for a in again.assets)
        start(conn, "CS-001")

    # Production and render processes alternate until the human approval gate.
    ran = []
    while True:
        step = (run_until_idle(worker, settings, store, PRODUCTION_HANDLERS)
                + run_until_idle(render, settings, store, RENDER_HANDLERS))
        if not step:
            break
        ran += [c.stage for c in step]
    assert ran == ["research", "script", "merchandising", "animatic", "editorial_animatic", "render",
                   "editorial_final"], _job_report(worker)
    # Nothing is published without approval.
    assert run_until_idle(publisher, settings, store, PUBLISHER_HANDLERS) == []
    # Every finished job left a work summary (fixture stages: written by code from the job log).
    with operator() as conn:
        finished = conn.execute("""SELECT count(*) FROM job_attempts a JOIN jobs j ON j.id = a.job_id
                                   JOIN episodes e ON e.id = j.episode_id
                                   WHERE e.episode_code = 'CS-001' AND a.outcome IN ('succeeded', 'blocked')""").fetchone()[0]
        summaries = conn.execute("""SELECT count(*), bool_and(s.author = 'code'), bool_and(length(s.what_i_did) > 10)
                                    FROM job_summaries s JOIN episodes e ON e.id = s.episode_id
                                    WHERE e.episode_code = 'CS-001'""").fetchone()
    assert finished >= 7 and summaries == (finished, True, True)

    with worker() as conn:
        (code, render_id, sha, _key), = [a for a in awaiting_approval(conn) if a[0] == "CS-001"]
    assert code == "CS-001"
    with worker() as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        approve(conn, "CS-001", render_id, sha, "FIXTURE-CHANNEL")
    with editor() as conn:
        with pytest.raises(ApprovalError, match="checksum mismatch"):
            approve(conn, "CS-001", render_id, "0" * 64, "FIXTURE-CHANNEL")
        result = approve(conn, "CS-001", render_id, sha, "FIXTURE-CHANNEL")
    assert result["approved_by"] == "editor_t"

    assert [c.stage for c in run_until_idle(publisher, settings, store, PUBLISHER_HANDLERS)] == ["publish"], \
        _job_report(worker)
    assert [c.stage for c in run_until_idle(worker, settings, store, PRODUCTION_HANDLERS)] == ["reporting", "memory"], \
        _job_report(worker)

    with operator() as conn:
        rep = trace_report(conn, store, settings.vault_path, "CS-001")
    print(render_text(rep))
    assert rep.ok, rep.problems
    assert rep.release["video_id"].startswith("FIXTURE-") and rep.release["status"] == "uploaded_private"
    assert rep.approval["editor"] == "editor_t"
    assert rep.vault_note["verified"] and rep.vault_note["path"] == "episodes/_fixtures/CS-001.md"
    assert all(o["verified"] for o in rep.objects) and len(rep.objects) >= 9
    assert any(o["asset_key"] == "FIXTURE-TEST-NARRATION" for o in rep.objects)
    with operator() as conn:
        actors = dict(conn.execute("""SELECT action, db_user FROM audit_log
                                      WHERE action IN ('approval.final_release', 'release.upload_private')""").fetchall())
    assert actors == {"approval.final_release": "editor_t", "release.upload_private": "publisher_t"}

    # Once uploaded, the episode cannot be approved again.
    with editor() as conn, pytest.raises(ApprovalError, match="already uploaded"):
        approve(conn, "CS-001", render_id, sha, "FIXTURE-CHANNEL")

    # Storage cleanup (§3.3): an old object nothing refers to is listed, then deleted only with apply.
    import os
    import time

    from app.control.storage_gc import gc

    orphan_src = settings.local_storage_root.parent / "orphan.vtt"
    orphan_src.write_text("WEBVTT\n")
    orphan = "test/episodes/CS-001/render/r9/a9/orphan.vtt"
    store.put_immutable(orphan, orphan_src, "text/vtt")
    old = time.time() - 30 * 86400
    os.utime(settings.local_storage_root / orphan, (old, old))
    with operator() as conn:
        dry = gc(conn, store, "test", 7, apply=False, actor="operator_t")
        assert [k for k, _ in dry.candidates] == [orphan] and store.exists(orphan)
        done = gc(conn, store, "test", 7, apply=True, actor="operator_t")
        assert done.deleted == 1 and not store.exists(orphan)
        assert trace_report(conn, store, settings.vault_path, "CS-001").ok  # referenced objects untouched

    # Tampering with a stored file is caught by the trace.
    final_key = next(o["object_key"] for o in rep.objects if o["kind"] == "render")
    (settings.local_storage_root / final_key).write_bytes(b"tampered")
    with operator() as conn:
        tampered = trace_report(conn, store, settings.vault_path, "CS-001")
    assert any("missing or altered" in p for p in tampered.problems)


def test_scheduler_process(env):
    """Runs after the trace: the scheduler heartbeats, and only queues topics when auto-assign is on."""
    from app.control.scheduler import readiness, run_loop, set_auto_assign

    _settings, _store, as_login = env
    scheduler, operator = as_login("scheduler_t"), as_login("operator_t")

    with operator() as conn:
        before = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
    run_loop(scheduler, once=True)
    with operator() as conn:
        report = readiness(conn)
        assert report["scheduler_alive"] and not report["auto_assign_enabled"]
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == before  # nothing queued
        set_auto_assign(conn, True, 2, "operator_t")
    run_loop(scheduler, once=True)
    with operator() as conn:
        queued = [r[0] for r in conn.execute(
            """SELECT e.episode_code FROM jobs j JOIN episodes e ON e.id = j.episode_id
               WHERE j.stage = 'research' AND j.status = 'queued' ORDER BY e.slate_number""").fetchall()]
        db_user = conn.execute("SELECT db_user FROM audit_log WHERE action = 'schedule.assign'").fetchone()[0]
    assert queued == ["CS-002", "CS-003"] and db_user == "scheduler_t"
