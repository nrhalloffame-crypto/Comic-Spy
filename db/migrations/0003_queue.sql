-- Job queue (Implementation Guide §1.2, §3.2-3.4).
--
-- Jobs are keyed by stage, episode and the exact input they consume: a document revision,
-- a render or a release. Workers call these functions; every state change checks the
-- claim token so a worker whose lease was recovered by another worker cannot commit.
--
--   enqueue_job      idempotent; returns the existing job for the same input
--   claim_job        oldest runnable job (FOR UPDATE SKIP LOCKED); recovers expired leases
--   heartbeat_job    renews a long-running lease
--   complete_job     accepts output + enqueues next stages in the caller's transaction
--   fail_job         transient -> capped exponential backoff; otherwise exhausted
--   block_job        routes to the owner who can resolve it
--   retry_job        operator retry of a blocked or exhausted job by ID

-- ---------------------------------------------------------------------------
-- Inputs can be a revision, a render or a release
-- ---------------------------------------------------------------------------

ALTER TABLE jobs
    ADD COLUMN input_render_id bigint REFERENCES renders (id),
    ADD COLUMN input_release_id bigint REFERENCES releases (id),
    ADD COLUMN output_render_id bigint REFERENCES renders (id),
    ADD COLUMN output_release_id bigint REFERENCES releases (id),
    ADD CONSTRAINT jobs_one_input CHECK (num_nonnulls(input_revision_id, input_render_id, input_release_id) <= 1);

ALTER TABLE jobs ADD COLUMN input_key text GENERATED ALWAYS AS (
    coalesce('rev:' || input_revision_id::text,
             'render:' || input_render_id::text,
             'release:' || input_release_id::text,
             'slate')) STORED;

ALTER TABLE jobs DROP CONSTRAINT jobs_unique_input;
ALTER TABLE jobs ADD CONSTRAINT jobs_unique_input UNIQUE (stage, episode_id, input_key);

ALTER TABLE job_attempts
    ADD COLUMN input_key text;

-- Stage -> default owner when a job exhausts its retries.
CREATE FUNCTION stage_owner(p_stage text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_stage
        WHEN 'research' THEN 'research'
        WHEN 'script' THEN 'script'
        WHEN 'animatic' THEN 'production'
        WHEN 'render' THEN 'production'
        WHEN 'editorial_animatic' THEN 'editorial'
        WHEN 'editorial_final' THEN 'editorial'
        WHEN 'publish' THEN 'publishing'
        WHEN 'reporting' THEN 'publishing'
        WHEN 'merchandising' THEN 'merchandising'
        ELSE 'lead' END
$$;

-- ---------------------------------------------------------------------------
-- Enqueue
-- ---------------------------------------------------------------------------

CREATE FUNCTION enqueue_job(p_stage text, p_episode_id bigint, p_input_revision_id bigint DEFAULT NULL,
                            p_input_render_id bigint DEFAULT NULL, p_input_release_id bigint DEFAULT NULL,
                            p_max_attempts int DEFAULT 3) RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE v_id bigint;
BEGIN
    INSERT INTO jobs (stage, episode_id, input_revision_id, input_render_id, input_release_id, max_attempts)
    VALUES (p_stage, p_episode_id, p_input_revision_id, p_input_render_id, p_input_release_id, p_max_attempts)
    ON CONFLICT ON CONSTRAINT jobs_unique_input DO NOTHING
    RETURNING id INTO v_id;
    IF v_id IS NULL THEN
        SELECT id INTO v_id FROM jobs
        WHERE stage = p_stage AND episode_id = p_episode_id
          AND input_key = coalesce('rev:' || p_input_revision_id::text, 'render:' || p_input_render_id::text,
                                   'release:' || p_input_release_id::text, 'slate');
    END IF;
    RETURN v_id;
END $$;

-- ---------------------------------------------------------------------------
-- Claim and heartbeat
-- ---------------------------------------------------------------------------

CREATE FUNCTION claim_job(p_stages text[], p_worker text, p_worker_version text, p_lease_seconds int)
RETURNS TABLE (job_id bigint, stage text, episode_id bigint, episode_code text, input_revision_id bigint,
               input_render_id bigint, input_release_id bigint, attempt_no int, claim_token uuid,
               lease_expires_at timestamptz)
LANGUAGE plpgsql AS $$
#variable_conflict use_column
DECLARE
    j jobs%ROWTYPE;
    v_token uuid;
BEGIN
    LOOP
        SELECT * INTO j FROM jobs
        WHERE jobs.stage = ANY (p_stages)
          AND (jobs.status = 'queued'
               OR (jobs.status = 'retry_wait' AND jobs.retry_at <= now())
               OR (jobs.status = 'claimed' AND jobs.lease_expires_at < now()))
        ORDER BY jobs.created_at, jobs.id
        LIMIT 1
        FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;

        IF j.status = 'claimed' THEN  -- lease expired: the previous worker lost it
            UPDATE job_attempts SET outcome = 'lease_lost', finished_at = now(), error = 'lease expired'
            WHERE job_attempts.job_id = j.id AND job_attempts.claim_token = j.lease_token
              AND job_attempts.outcome = 'running';
            IF j.attempt_count >= j.max_attempts THEN
                UPDATE jobs SET status = 'exhausted', lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL,
                                failure_reason = 'lease expired on the final attempt', finished_at = now(),
                                blocked_owner = stage_owner(j.stage)
                WHERE jobs.id = j.id;
                CONTINUE;
            END IF;
        END IF;

        v_token := gen_random_uuid();
        UPDATE jobs SET status = 'claimed', attempt_count = jobs.attempt_count + 1, lease_token = v_token,
                        lease_owner = p_worker, lease_expires_at = now() + make_interval(secs => p_lease_seconds),
                        retry_at = NULL, worker_version = p_worker_version
        WHERE jobs.id = j.id
        RETURNING * INTO j;

        INSERT INTO job_attempts (job_id, attempt_no, claim_token, worker_id, worker_version, input_revision_id, input_key)
        VALUES (j.id, j.attempt_count, v_token, p_worker, p_worker_version, j.input_revision_id, j.input_key);

        UPDATE episodes SET status = 'in_production' WHERE episodes.id = j.episode_id AND episodes.status = 'slated';

        RETURN QUERY
            SELECT j.id, j.stage, j.episode_id, e.episode_code, j.input_revision_id, j.input_render_id,
                   j.input_release_id, j.attempt_count, v_token, j.lease_expires_at
            FROM episodes e WHERE e.id = j.episode_id;
        RETURN;
    END LOOP;
END $$;

CREATE FUNCTION heartbeat_job(p_job_id bigint, p_token uuid, p_lease_seconds int) RETURNS boolean
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE jobs SET lease_expires_at = now() + make_interval(secs => p_lease_seconds)
    WHERE id = p_job_id AND lease_token = p_token AND status = 'claimed';
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    UPDATE job_attempts SET heartbeat_at = now() WHERE claim_token = p_token;
    RETURN true;
END $$;

-- Lock the job and confirm the caller still holds its lease. Raises SQLSTATE CS409 otherwise,
-- which aborts the caller's transaction so no output from a stale attempt is registered.
CREATE FUNCTION _held_job(p_job_id bigint, p_token uuid) RETURNS jobs
LANGUAGE plpgsql AS $$
DECLARE j jobs%ROWTYPE;
BEGIN
    SELECT * INTO j FROM jobs WHERE id = p_job_id FOR UPDATE;
    IF NOT FOUND OR j.status <> 'claimed' OR j.lease_token IS DISTINCT FROM p_token THEN
        RAISE EXCEPTION 'stale claim for job %: lease no longer held by this attempt', p_job_id
            USING ERRCODE = 'CS409';
    END IF;
    RETURN j;
END $$;

-- ---------------------------------------------------------------------------
-- Finish an attempt
-- ---------------------------------------------------------------------------

CREATE FUNCTION complete_job(p_job_id bigint, p_token uuid,
                             p_output_revision_id bigint DEFAULT NULL, p_output_render_id bigint DEFAULT NULL,
                             p_output_release_id bigint DEFAULT NULL, p_next_stages text[] DEFAULT '{}',
                             p_output_keys jsonb DEFAULT '[]', p_log jsonb DEFAULT '[]',
                             p_provider_calls int DEFAULT 0, p_cost numeric DEFAULT 0)
RETURNS bigint[]
LANGUAGE plpgsql AS $$
DECLARE
    j jobs%ROWTYPE;
    v_next text;
    v_ids bigint[] := '{}';
BEGIN
    IF num_nonnulls(p_output_revision_id, p_output_render_id, p_output_release_id) > 1 THEN
        RAISE EXCEPTION 'a job has at most one primary output';
    END IF;
    j := _held_job(p_job_id, p_token);

    UPDATE jobs SET status = 'succeeded', lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL,
                    output_revision_id = p_output_revision_id, output_render_id = p_output_render_id,
                    output_release_id = p_output_release_id, failure_reason = NULL, finished_at = now()
    WHERE id = j.id;

    UPDATE job_attempts SET outcome = 'succeeded', finished_at = now(), output_keys = p_output_keys,
                            log = log || p_log, provider_calls = p_provider_calls, est_cost_usd = p_cost,
                            duration_ms = (extract(epoch FROM now() - started_at) * 1000)::int
    WHERE claim_token = p_token;

    FOREACH v_next IN ARRAY p_next_stages LOOP
        v_ids := v_ids || enqueue_job(v_next, j.episode_id, p_output_revision_id, p_output_render_id,
                                      p_output_release_id);
    END LOOP;
    RETURN v_ids;
END $$;

CREATE FUNCTION fail_job(p_job_id bigint, p_token uuid, p_error text, p_transient boolean,
                         p_log jsonb DEFAULT '[]') RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    j jobs%ROWTYPE;
    v_status text;
BEGIN
    j := _held_job(p_job_id, p_token);
    v_status := CASE WHEN p_transient AND j.attempt_count < j.max_attempts THEN 'retry_wait' ELSE 'exhausted' END;

    UPDATE jobs SET status = v_status, lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL,
                    failure_reason = left(p_error, 2000),
                    -- capped exponential backoff: 30s, 60s, 120s ... at most 15 minutes
                    retry_at = CASE WHEN v_status = 'retry_wait'
                                    THEN now() + make_interval(secs => least(30 * 2 ^ (j.attempt_count - 1), 900))
                               END,
                    blocked_owner = CASE WHEN v_status = 'exhausted' THEN stage_owner(j.stage) END,
                    finished_at = CASE WHEN v_status = 'exhausted' THEN now() END
    WHERE id = j.id;

    UPDATE job_attempts SET outcome = 'failed', finished_at = now(), error = left(p_error, 2000), log = log || p_log,
                            duration_ms = (extract(epoch FROM now() - started_at) * 1000)::int
    WHERE claim_token = p_token;
    RETURN v_status;
END $$;

CREATE FUNCTION block_job(p_job_id bigint, p_token uuid, p_owner text, p_detail text,
                          p_log jsonb DEFAULT '[]') RETURNS void
LANGUAGE plpgsql AS $$
DECLARE j jobs%ROWTYPE;
BEGIN
    j := _held_job(p_job_id, p_token);
    UPDATE jobs SET status = 'blocked', lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL,
                    blocked_owner = p_owner, blocked_detail = p_detail, finished_at = now()
    WHERE id = j.id;
    UPDATE job_attempts SET outcome = 'blocked', finished_at = now(), error = p_detail, log = log || p_log,
                            duration_ms = (extract(epoch FROM now() - started_at) * 1000)::int
    WHERE claim_token = p_token;
    UPDATE episodes SET status = 'blocked' WHERE id = j.episode_id;
END $$;

CREATE FUNCTION retry_job(p_job_id bigint, p_actor text, p_extra_attempts int DEFAULT 1) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE j jobs%ROWTYPE;
BEGIN
    SELECT * INTO j FROM jobs WHERE id = p_job_id FOR UPDATE;
    IF NOT FOUND OR j.status NOT IN ('blocked', 'exhausted', 'cancelled') THEN
        RAISE EXCEPTION 'job % is not blocked, exhausted or cancelled', p_job_id USING ERRCODE = 'CS409';
    END IF;
    UPDATE jobs SET status = 'queued', max_attempts = greatest(max_attempts, attempt_count + p_extra_attempts),
                    blocked_owner = NULL, blocked_detail = NULL, failure_reason = NULL, finished_at = NULL
    WHERE id = j.id;
    UPDATE episodes SET status = 'in_production' WHERE id = j.episode_id AND status = 'blocked';
    INSERT INTO audit_log (actor, action, entity, entity_id, detail)
    VALUES (p_actor, 'job.retry', 'job', p_job_id::text,
            jsonb_build_object('previous_status', j.status, 'attempts_so_far', j.attempt_count));
END $$;

-- Operator view of the queue.
CREATE VIEW job_status AS
SELECT j.id AS job_id, e.episode_code, j.stage, j.status, j.input_key, j.attempt_count, j.max_attempts,
       j.lease_owner, j.lease_expires_at, j.retry_at, j.blocked_owner, j.blocked_detail, j.failure_reason,
       j.created_at, j.updated_at, now() - j.created_at AS age
FROM jobs j JOIN episodes e ON e.id = j.episode_id;

-- Fixture reporting windows are labeled as such rather than attributed to a real source.
ALTER TABLE metric_windows DROP CONSTRAINT metric_windows_source_check;
ALTER TABLE metric_windows ADD CONSTRAINT metric_windows_source_check
    CHECK (source IN ('youtube_analytics_api', 'youtube_studio', 'associates_report', 'fixture'));
