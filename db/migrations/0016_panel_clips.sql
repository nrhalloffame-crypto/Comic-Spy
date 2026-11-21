-- 0016 · Animated panel clips (Veo image-to-video, owner's test of option B, 2026-11-21)
--
-- Veo turns an approved panel image into a short clip. Every request is recorded with its estimated cost; Comic
-- Spy stops video requests at VIDEO_SPEND_LIMIT_USD. One clip per panel image, model and motion prompt, reused.
CREATE TABLE panel_clips (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    panel_asset_id  bigint NOT NULL REFERENCES assets (id),
    model           text NOT NULL,
    prompt          text NOT NULL,
    seconds         int NOT NULL CHECK (seconds IN (4, 6, 8)),
    est_cost_usd    numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    outcome         text NOT NULL CHECK (outcome IN ('generated', 'failed')),
    error           text,
    clip_asset_id   bigint REFERENCES assets (id),
    created_by      text NOT NULL DEFAULT session_user,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'generated') = (clip_asset_id IS NOT NULL))
);
CREATE TRIGGER panel_clips_immutable BEFORE UPDATE OR DELETE ON panel_clips
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
GRANT INSERT ON panel_clips TO cs_worker;
GRANT SELECT ON panel_clips TO cs_reader;
