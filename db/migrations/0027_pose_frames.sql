-- 0027 · Stop-motion pose frames (docs/STOP_MOTION.md).
--
-- An action beat is a short sequence of key poses, each drawn by the image model from the approved panel and
-- the previous pose. Every request is recorded with its estimated cost so it counts toward IMAGE_SPEND_LIMIT_USD
-- like panel drawings and depth maps (app/control/images.total_spend). Rows are never edited or deleted.

CREATE TABLE pose_frames (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_code   text NOT NULL CHECK (episode_code ~ '^CS-[0-9]{3}$'),
    panel_id       text NOT NULL CHECK (panel_id IN ('P1', 'P2', 'P3', 'P4', 'P5')),
    sequence       text NOT NULL CHECK (sequence ~ '^[a-z0-9_-]{1,40}$'),
    frame_index    integer NOT NULL CHECK (frame_index BETWEEN 0 AND 99),
    model          text NOT NULL,
    image_size     text NOT NULL,
    prompt         text NOT NULL,
    input_tokens   integer,
    output_tokens  integer,
    est_cost_usd   numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    outcome        text NOT NULL CHECK (outcome IN ('generated', 'failed')),
    error          text,
    sha256         text CHECK (sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$'),
    created_by     text NOT NULL DEFAULT session_user,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'generated') = (sha256 IS NOT NULL))
);
CREATE INDEX pose_frames_sequence ON pose_frames (episode_code, panel_id, sequence, frame_index, id DESC);
CREATE TRIGGER pose_frames_immutable BEFORE UPDATE OR DELETE ON pose_frames
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

GRANT INSERT ON pose_frames TO cs_worker;
GRANT SELECT ON pose_frames TO cs_reader;
