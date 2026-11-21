-- 0011 · Kristen's voice (Gemini-TTS on Vertex AI, decision 0001 as updated 2026-11-21)
--
-- tts_requests records every speech request with its estimated cost (voice samples now, narration later),
-- so Comic Spy's voice spend guard (VOICE_SPEND_LIMIT_USD) counts real requests. Generated audio is a
-- write-once asset. The editor picks Kristen's voice from samples: kristen_voice_decisions is
-- append-only, and the newest approval names the voice every narration uses.

CREATE TABLE tts_requests (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    purpose       text NOT NULL CHECK (purpose IN ('sample', 'narration')),
    episode_id    bigint REFERENCES episodes (id),
    voice_name    text NOT NULL,
    model         text NOT NULL,
    style         text NOT NULL DEFAULT '',
    text          text NOT NULL,
    input_tokens  int NOT NULL DEFAULT 0,
    output_tokens int NOT NULL DEFAULT 0,
    seconds       numeric(8, 3),
    est_cost_usd  numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    outcome       text NOT NULL CHECK (outcome IN ('generated', 'failed')),
    error         text,
    asset_id      bigint REFERENCES assets (id),
    created_by    text NOT NULL DEFAULT session_user,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'generated') = (asset_id IS NOT NULL)),
    CHECK (purpose <> 'narration' OR episode_id IS NOT NULL)
);
CREATE TRIGGER tts_requests_immutable BEFORE UPDATE OR DELETE ON tts_requests
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE kristen_voice_decisions (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tts_request_id  bigint NOT NULL REFERENCES tts_requests (id),
    decision        text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    note            text,
    decided_by      text NOT NULL DEFAULT session_user,
    decided_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (decision <> 'rejected' OR note IS NOT NULL)
);
CREATE TRIGGER kristen_voice_decisions_immutable BEFORE UPDATE OR DELETE ON kristen_voice_decisions
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION kristen_voice_decision_check() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor', session_user USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM tts_requests WHERE id = NEW.tts_request_id AND outcome = 'generated'
                   AND purpose = 'sample') THEN
        RAISE EXCEPTION 'request % is not a voice sample with audio', NEW.tts_request_id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    NEW.decided_by := session_user;
    NEW.decided_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER kristen_voice_decision_check BEFORE INSERT ON kristen_voice_decisions
    FOR EACH ROW EXECUTE FUNCTION kristen_voice_decision_check();

-- Kristen's voice: the sample in the newest approval that hasn't since been rejected.
CREATE VIEW kristen_voice AS
SELECT t.voice_name, t.model, t.style, t.id AS sample_request_id, d.decided_by, d.decided_at
FROM kristen_voice_decisions d JOIN tts_requests t ON t.id = d.tts_request_id
WHERE d.decision = 'approved'
  AND NOT EXISTS (SELECT 1 FROM kristen_voice_decisions later WHERE later.tts_request_id = d.tts_request_id
                  AND later.id > d.id AND later.decision = 'rejected')
ORDER BY d.id DESC LIMIT 1;

GRANT INSERT ON tts_requests TO cs_worker;
GRANT INSERT ON kristen_voice_decisions TO cs_editor;
GRANT SELECT ON tts_requests, kristen_voice_decisions, kristen_voice TO cs_reader;
