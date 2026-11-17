-- Service and person identities (Implementation Guide §1, §6 "Security and access").
--
-- Group roles (NOLOGIN) carry scoped privileges; each person and service gets its own LOGIN
-- role that is a member of one group (`comic-spy access add`). The database, not the CLI,
-- then knows who acted:
--   * approvals.approver_identity is always the connecting login, and only members of
--     cs_editor may approve;
--   * audit_log.db_user is always the connecting login.
-- Migrations run as the database owner (the migration identity).

DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['cs_reader', 'cs_worker', 'cs_publisher', 'cs_scheduler', 'cs_operator', 'cs_editor']
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END $$;

-- Everyone can read the control plane.
GRANT USAGE ON SCHEMA public TO cs_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO cs_reader;
-- Tables and views created by later migrations (run by this same owner) are readable too.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO cs_reader;
GRANT cs_reader TO cs_worker, cs_publisher, cs_scheduler, cs_operator, cs_editor;

-- Production and render workers: claim/complete jobs and register their outputs.
GRANT INSERT, UPDATE ON jobs, job_attempts TO cs_worker;
GRANT UPDATE ON episodes TO cs_worker;
GRANT INSERT ON documents, document_revisions, claims, assets, asset_clearances, renders, reviews,
                affiliate_packages, metric_windows, audit_log TO cs_worker;

-- Publisher: its jobs and the release record only.
GRANT INSERT, UPDATE ON jobs, job_attempts TO cs_publisher;
GRANT UPDATE ON episodes, releases TO cs_publisher;
GRANT INSERT ON audit_log TO cs_publisher;

-- Scheduler: heartbeat and queueing research for eligible topics.
GRANT UPDATE ON scheduler_state TO cs_scheduler;
GRANT INSERT ON jobs, audit_log TO cs_scheduler;

-- Operator: slate, holds, scheduling controls, queueing and retries, shared references.
GRANT INSERT, UPDATE ON source_clips, episodes, source_holds TO cs_operator;
GRANT INSERT ON slate_imports, audit_log, assets, asset_clearances TO cs_operator;
GRANT INSERT, UPDATE ON jobs TO cs_operator;
GRANT UPDATE ON scheduler_state TO cs_operator;

-- Editor: approve or invalidate exact final cuts and create the release record.
GRANT INSERT, UPDATE ON approvals TO cs_editor;
GRANT INSERT ON releases, jobs, audit_log TO cs_editor;
GRANT UPDATE ON episodes TO cs_editor;

-- The approver is whoever is connected, and must be an editor.
CREATE FUNCTION approvals_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor; approvals require the cs_editor role', session_user
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    NEW.approver_identity := session_user;
    RETURN NEW;
END $$;
CREATE TRIGGER approvals_identity BEFORE INSERT ON approvals
    FOR EACH ROW EXECUTE FUNCTION approvals_identity();

-- Audit entries record the connecting login alongside the stated actor.
ALTER TABLE audit_log ADD COLUMN db_user text;
CREATE FUNCTION audit_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.db_user := session_user;
    RETURN NEW;
END $$;
CREATE TRIGGER audit_identity BEFORE INSERT ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_identity();
ALTER TABLE audit_log DISABLE TRIGGER audit_log_immutable;  -- one-time backfill by the owner
UPDATE audit_log SET db_user = '(before 0004)' WHERE db_user IS NULL;
ALTER TABLE audit_log ENABLE TRIGGER audit_log_immutable;
ALTER TABLE audit_log ALTER COLUMN db_user SET NOT NULL;

-- Scheduler loop settings: automatic topic assignment starts off, like release scheduling.
ALTER TABLE scheduler_state
    ADD COLUMN auto_assign_enabled boolean NOT NULL DEFAULT false,
    ADD COLUMN max_in_progress integer NOT NULL DEFAULT 3 CHECK (max_in_progress > 0),
    ADD COLUMN heartbeat_interval_seconds integer NOT NULL DEFAULT 30 CHECK (heartbeat_interval_seconds > 0);
