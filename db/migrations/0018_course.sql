-- 0018 · Animation course, Phase 2: Gemini's study notes on Pixar in a Box (docs/plan/animation_course.md)
--
-- course_videos  the catalogue the editor approved at Gate 1 (data/course/pixar_in_a_box.yaml).
-- course_notes   one row per Gemini viewing, with its cost; the newest generated row per video is current.
--                Permanent. Comic Spy stops course viewings at COURSE_SPEND_LIMIT_USD (all viewings ever).
-- Course notes are indexed as reference context for briefings (never rules); Phase 3 principle cards will be
-- indexed as their own kind.
CREATE TABLE course_videos (
    video_id   text PRIMARY KEY CHECK (video_id ~ '^[A-Za-z0-9_-]{11}$'),
    n          int NOT NULL UNIQUE CHECK (n > 0),
    title      text NOT NULL,
    channel    text NOT NULL CHECK (channel IN ('Pixar', 'Khan Academy', 'Khan Academy Labs')),
    length_s   int NOT NULL CHECK (length_s > 0),
    topic      text NOT NULL,
    section    text NOT NULL,
    module     text NOT NULL CHECK (module IN ('M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'reference')),
    added_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER course_videos_immutable BEFORE UPDATE OR DELETE ON course_videos
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE course_notes (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    video_id       text NOT NULL REFERENCES course_videos (video_id),
    model          text NOT NULL,
    notes          jsonb,
    input_tokens   int NOT NULL DEFAULT 0,
    output_tokens  int NOT NULL DEFAULT 0,
    est_cost_usd   numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    outcome        text NOT NULL CHECK (outcome IN ('generated', 'failed')),
    error          text,
    created_by     text NOT NULL DEFAULT session_user,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'generated') = (notes IS NOT NULL))
);
CREATE INDEX course_notes_video ON course_notes (video_id, id DESC);
CREATE TRIGGER course_notes_immutable BEFORE UPDATE OR DELETE ON course_notes
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE VIEW current_course_notes AS
SELECT DISTINCT ON (n.video_id) v.n, v.video_id, v.title, v.topic, v.section, v.module, v.length_s,
       n.id AS note_id, n.notes, n.model, n.created_at
FROM course_notes n JOIN course_videos v ON v.video_id = n.video_id
WHERE n.outcome = 'generated'
ORDER BY n.video_id, n.id DESC;

ALTER TABLE knowledge_chunks DROP CONSTRAINT knowledge_chunks_source_kind_check;
ALTER TABLE knowledge_chunks ADD CONSTRAINT knowledge_chunks_source_kind_check CHECK (source_kind IN (
    'playbook', 'doc', 'lesson', 'episode', 'editor_note', 'work_summary', 'course_note', 'course_card'));

GRANT INSERT ON course_videos TO cs_worker, cs_operator;
GRANT INSERT ON course_notes TO cs_worker;
GRANT SELECT ON course_videos, course_notes, current_course_notes TO cs_reader;
