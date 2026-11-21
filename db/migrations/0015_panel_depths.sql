-- 0015 · Depth maps for 2.5D parallax (owner's test, 2026-11-21)
--
-- Gemini makes a grayscale depth map of an approved panel image (white = near, black = far). The renderer splits
-- the panel into depth layers that move at different speeds. Every request is recorded with its cost and counts
-- toward the image spend guard (IMAGE_SPEND_LIMIT_USD) together with panel drawings.
CREATE TABLE panel_depths (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    panel_asset_id   bigint NOT NULL REFERENCES assets (id),
    model            text NOT NULL,
    est_cost_usd     numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    outcome          text NOT NULL CHECK (outcome IN ('generated', 'failed')),
    error            text,
    depth_asset_id   bigint REFERENCES assets (id),
    created_by       text NOT NULL DEFAULT session_user,
    created_at       timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'generated') = (depth_asset_id IS NOT NULL))
);
CREATE UNIQUE INDEX panel_depths_one_per_panel ON panel_depths (panel_asset_id) WHERE outcome = 'generated';
CREATE TRIGGER panel_depths_immutable BEFORE UPDATE OR DELETE ON panel_depths
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
GRANT INSERT ON panel_depths TO cs_worker;
GRANT SELECT ON panel_depths TO cs_reader;
