-- Queue contract tests (Implementation Guide §3.2-3.4). Needs the slate imported.
-- Within one transaction now() is constant, so an expired lease is simulated with a
-- negative lease length. Everything is rolled back.

\set QUIET on
\o /dev/null
BEGIN;

CREATE FUNCTION pg_temp.check(cond boolean, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF cond IS NOT TRUE THEN RAISE EXCEPTION 'FAIL %', label; END IF;
    RAISE NOTICE 'ok   %', label;
END $$;

CREATE FUNCTION pg_temp.expect_stale(stmt text, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE stmt;
    EXCEPTION WHEN SQLSTATE 'CS409' THEN
        RAISE NOTICE 'ok   %', label;
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL % (no stale-claim error)', label;
END $$;

CREATE TEMP TABLE t (k text PRIMARY KEY, job bigint, token uuid);
CREATE TEMP TABLE ep AS SELECT id FROM episodes WHERE slate_number = 1;

-- A document revision to act as stage output.
INSERT INTO documents (episode_id, kind) SELECT id, 'research_brief' FROM ep;
INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content, content_sha256, created_by)
SELECT d.id, 1, 'research_brief/1', 'verified', '{}', repeat('0', 64), 'agent1' FROM documents d;

-- Enqueue is idempotent ----------------------------------------------------------------
SELECT pg_temp.check(enqueue_job('research', (SELECT id FROM ep)) = enqueue_job('research', (SELECT id FROM ep)),
                     'enqueue returns the same job for the same input');

-- Claim, lease loss and recovery -----------------------------------------------------------
INSERT INTO t SELECT 'w1', job_id, claim_token FROM claim_job('{research}', 'worker-1', 'v1', -1);
SELECT pg_temp.check((SELECT job FROM t WHERE k = 'w1') IS NOT NULL, 'worker 1 claims the job');

INSERT INTO t SELECT 'w2', job_id, claim_token FROM claim_job('{research}', 'worker-2', 'v1', 300);
SELECT pg_temp.check((SELECT job FROM t WHERE k = 'w2') = (SELECT job FROM t WHERE k = 'w1'),
                     'worker 2 recovers the expired lease');
SELECT pg_temp.check(
    (SELECT array_agg(outcome ORDER BY attempt_no) FROM job_attempts WHERE job_id = (SELECT job FROM t WHERE k = 'w1'))
        = '{lease_lost,running}', 'first attempt is recorded as lease_lost');

SELECT pg_temp.check(NOT EXISTS (SELECT 1 FROM claim_job('{research}', 'worker-3', 'v1', 300)),
                     'a live lease is not claimable');

SELECT pg_temp.expect_stale(format(
    $$SELECT complete_job(%s, %L, p_output_revision_id => (SELECT id FROM document_revisions LIMIT 1))$$,
    (SELECT job FROM t WHERE k = 'w1'), (SELECT token FROM t WHERE k = 'w1')),
    'stale worker cannot complete');
SELECT pg_temp.check(heartbeat_job((SELECT job FROM t WHERE k = 'w1'), (SELECT token FROM t WHERE k = 'w1'), 300) = false,
                     'stale worker cannot renew the lease');
SELECT pg_temp.check(heartbeat_job((SELECT job FROM t WHERE k = 'w2'), (SELECT token FROM t WHERE k = 'w2'), 300),
                     'current worker renews the lease');

SELECT complete_job((SELECT job FROM t WHERE k = 'w2'), (SELECT token FROM t WHERE k = 'w2'),
                    p_output_revision_id => (SELECT id FROM document_revisions LIMIT 1),
                    p_next_stages => '{script,merchandising}', p_log => '[{"msg":"brief written"}]');

SELECT pg_temp.check((SELECT status FROM jobs WHERE id = (SELECT job FROM t WHERE k = 'w2')) = 'succeeded',
                     'current worker completes');
SELECT pg_temp.check(
    (SELECT count(*) FROM jobs WHERE stage IN ('script', 'merchandising')
       AND input_revision_id = (SELECT id FROM document_revisions LIMIT 1) AND status = 'queued') = 2,
    'next stages are enqueued with the exact output revision');
SELECT pg_temp.check(
    (SELECT count(*) FROM job_attempts WHERE job_id = (SELECT job FROM t WHERE k = 'w2') AND outcome = 'succeeded') = 1,
    'exactly one accepted output');
SELECT pg_temp.expect_stale(format(
    $$SELECT complete_job(%s, %L)$$, (SELECT job FROM t WHERE k = 'w2'), (SELECT token FROM t WHERE k = 'w2')),
    'a completed job cannot be completed twice');

-- Transient failures back off, then exhaust and route to the stage owner -------------------
INSERT INTO t SELECT 'f1', job_id, claim_token FROM claim_job('{script}', 'worker-1', 'v1', 300);
SELECT pg_temp.check(fail_job((SELECT job FROM t WHERE k = 'f1'), (SELECT token FROM t WHERE k = 'f1'),
                              'provider timeout', true) = 'retry_wait', 'transient failure waits to retry');
SELECT pg_temp.check(
    (SELECT retry_at = now() + interval '30 seconds' FROM jobs WHERE id = (SELECT job FROM t WHERE k = 'f1')),
    'first retry backs off 30 seconds');
SELECT pg_temp.check(NOT EXISTS (SELECT 1 FROM claim_job('{script}', 'worker-1', 'v1', 300)),
                     'job is not claimable before its retry time');

UPDATE jobs SET retry_at = now() - interval '1 second' WHERE id = (SELECT job FROM t WHERE k = 'f1');
INSERT INTO t SELECT 'f2', job_id, claim_token FROM claim_job('{script}', 'worker-1', 'v1', 300);
SELECT fail_job((SELECT job FROM t WHERE k = 'f2'), (SELECT token FROM t WHERE k = 'f2'), 'provider timeout', true);
SELECT pg_temp.check(
    (SELECT retry_at = now() + interval '60 seconds' FROM jobs WHERE id = (SELECT job FROM t WHERE k = 'f1')),
    'second retry backs off 60 seconds');
UPDATE jobs SET retry_at = now() - interval '1 second' WHERE id = (SELECT job FROM t WHERE k = 'f1');
INSERT INTO t SELECT 'f3', job_id, claim_token FROM claim_job('{script}', 'worker-1', 'v1', 300);
SELECT pg_temp.check(fail_job((SELECT job FROM t WHERE k = 'f3'), (SELECT token FROM t WHERE k = 'f3'),
                              'provider timeout', true) = 'exhausted', 'third failure exhausts the job');
SELECT pg_temp.check(
    (SELECT blocked_owner FROM jobs WHERE id = (SELECT job FROM t WHERE k = 'f1')) = 'script'
    AND (SELECT count(*) FROM job_attempts WHERE job_id = (SELECT job FROM t WHERE k = 'f1')) = 3,
    'exhausted job names its owner and keeps all attempts');

SELECT retry_job((SELECT job FROM t WHERE k = 'f1'), 'operator@test');
SELECT pg_temp.check(
    (SELECT status = 'queued' AND max_attempts = 4 FROM jobs WHERE id = (SELECT job FROM t WHERE k = 'f1')),
    'operator retry re-queues with one more attempt');
SELECT pg_temp.check(EXISTS (SELECT 1 FROM audit_log WHERE action = 'job.retry'), 'operator retry is audited');

-- Blockers route to the owner ----------------------------------------------------------------
INSERT INTO t SELECT 'b1', job_id, claim_token FROM claim_job('{merchandising}', 'worker-1', 'v1', 300);
SELECT block_job((SELECT job FROM t WHERE k = 'b1'), (SELECT token FROM t WHERE k = 'b1'), 'research',
                 'CS-001-C02 comic page locator missing');
SELECT pg_temp.check(
    (SELECT status = 'blocked' AND blocked_owner = 'research' FROM jobs WHERE id = (SELECT job FROM t WHERE k = 'b1'))
    AND (SELECT status FROM episodes WHERE id = (SELECT id FROM ep)) = 'blocked'
    AND EXISTS (SELECT 1 FROM blocked_jobs WHERE job_id = (SELECT job FROM t WHERE k = 'b1') AND blocked_owner = 'research'),
    'blocked job identifies its owner');

-- A lease that expires on the final attempt exhausts instead of looping ------------------------
SELECT enqueue_job('memory', (SELECT id FROM ep), p_max_attempts => 1);
SELECT claim_job('{memory}', 'worker-1', 'v1', -1);
SELECT pg_temp.check(NOT EXISTS (SELECT 1 FROM claim_job('{memory}', 'worker-2', 'v1', 300)),
                     'expired final attempt is not re-run');
SELECT pg_temp.check((SELECT status FROM jobs WHERE stage = 'memory') = 'exhausted',
                     'expired final attempt exhausts the job');

ROLLBACK;
\o
\echo 'queue tests passed'
