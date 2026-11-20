-- 0006 · Live research (Milestone 3, Agent 1)
--
-- 1. Episodes carry their own provider mode. A live episode always uses real providers; a
--    fixture episode uses labeled fixtures (local/test only). Real and fixture work never mix.
-- 2. research_confirmations: the editor's first-hand check of a proposed screen timestamp and
--    comic page. The research agent reads web sources; it cannot watch the scene or open the
--    comic, so a claim becomes verified only after a person confirms both locators.
-- 3. block_job records provider calls and cost, so a blocked (needs_research) brief still
--    accounts for what its research spent.

ALTER TABLE episodes ADD COLUMN live boolean NOT NULL DEFAULT false;

CREATE TABLE research_confirmations (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id        bigint NOT NULL REFERENCES episodes (id),
    brief_revision_id bigint NOT NULL REFERENCES document_revisions (id),
    claim_key         text NOT NULL,
    decision          text NOT NULL CHECK (decision IN ('confirmed', 'rejected')),
    screen_release    text,
    screen_start      text,
    screen_end        text,
    screen_shows      text,
    comic_page        text,
    comic_panel       text,
    comic_shows       text,
    note              text,
    confirmed_by      text NOT NULL DEFAULT session_user,
    confirmed_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (decision <> 'confirmed' OR (screen_release IS NOT NULL AND screen_start IS NOT NULL
                                       AND screen_shows IS NOT NULL AND comic_page IS NOT NULL
                                       AND comic_shows IS NOT NULL)),
    CHECK (decision <> 'rejected' OR note IS NOT NULL)
);
CREATE INDEX research_confirmations_episode ON research_confirmations (episode_id, brief_revision_id);
CREATE TRIGGER research_confirmations_immutable BEFORE UPDATE OR DELETE ON research_confirmations
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION research_confirmations_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor; research confirmations require the cs_editor role', session_user
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    NEW.confirmed_by := session_user;
    NEW.confirmed_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER research_confirmations_identity BEFORE INSERT ON research_confirmations
    FOR EACH ROW EXECUTE FUNCTION research_confirmations_identity();

GRANT INSERT ON research_confirmations TO cs_editor;
GRANT SELECT ON research_confirmations TO cs_reader;

-- Blocked attempts keep their provider calls and estimated cost.
DROP FUNCTION block_job(bigint, uuid, text, text, jsonb);
CREATE FUNCTION block_job(p_job_id bigint, p_token uuid, p_owner text, p_detail text,
                          p_log jsonb DEFAULT '[]', p_provider_calls int DEFAULT 0,
                          p_cost numeric DEFAULT 0) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE j jobs%ROWTYPE;
BEGIN
    j := _held_job(p_job_id, p_token);
    UPDATE jobs SET status = 'blocked', lease_token = NULL, lease_owner = NULL, lease_expires_at = NULL,
                    blocked_owner = p_owner, blocked_detail = p_detail, finished_at = now()
    WHERE id = j.id;
    UPDATE job_attempts SET outcome = 'blocked', finished_at = now(), error = p_detail, log = log || p_log,
                            provider_calls = p_provider_calls, est_cost_usd = p_cost,
                            duration_ms = (extract(epoch FROM now() - started_at) * 1000)::int
    WHERE claim_token = p_token;
    UPDATE episodes SET status = 'blocked' WHERE id = j.episode_id;
END $$;
