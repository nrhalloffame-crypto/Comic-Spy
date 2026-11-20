"""Milestone 2 drill (Implementation Guide §7.1): two workers, one stops mid-job, the other
recovers the expired lease, and exactly one output is accepted."""
import pytest

psycopg = pytest.importorskip("psycopg")


class _Quick:
    """A stand-in stage handler: no outputs, just completes."""

    def produce(self, ctx):
        ctx.log("drill work done")
        return None

    def register(self, ctx, produced):
        from app.workers.base import Done

        return Done()


def test_stopped_worker_is_recovered_and_only_one_output_counts(migrated, first_import, logins, tmp_path):
    from app.adapters.storage import LocalStore
    from app.config import load_settings
    from app.control import queue
    from app.control.queue import StaleClaim
    from app.workers.base import run_one

    settings = load_settings({"DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
                              "LOCAL_STORAGE_ROOT": str(tmp_path / "s"), "RENDER_TMP_DIR": str(tmp_path / "r")})
    store = LocalStore(settings.local_storage_root, settings.max_upload_bytes)
    operator = lambda: psycopg.connect(logins["operator_t"], autocommit=True)  # noqa: E731
    worker_b = lambda: psycopg.connect(logins["render_t"], autocommit=True)  # noqa: E731

    with operator() as conn:
        episode_id = conn.execute("SELECT id FROM episodes WHERE slate_number = 10").fetchone()[0]
        job_id = queue.enqueue(conn, "memory", episode_id)

    # Worker A claims the job, then "stops": its lease expires without a heartbeat.
    with psycopg.connect(logins["worker_t"], autocommit=True) as a:
        claim_a = queue.claim(a, ["memory"], "worker-A", "drill", -1)
        assert claim_a.job_id == job_id and claim_a.attempt_no == 1

        # Worker B finds the expired lease, recovers the job and completes it.
        claim_b = run_one(worker_b, settings, store, {"memory": _Quick()}, ["memory"], worker_id="worker-B")
        assert claim_b.job_id == job_id and claim_b.attempt_no == 2

        # Worker A comes back and tries to submit its output: rejected.
        with pytest.raises(StaleClaim):
            queue.complete(a, claim_a)

    with operator() as conn:
        status = conn.execute("SELECT status FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        attempts = conn.execute("SELECT worker_id, outcome FROM job_attempts WHERE job_id = %s ORDER BY attempt_no",
                                (job_id,)).fetchall()
    assert status == "succeeded"
    assert attempts == [("worker-A", "lease_lost"), ("worker-B", "succeeded")]
