-- 0022 · A viewing where Gemini never saw the video (2026-11-22, video #190)
--
-- For some YouTube videos Gemini gets the prompt but not the video, and still answers from what it already knows
-- about the tutorial: plausible notes with made-up timestamps. Such a viewing is now recorded as 'unwatched' (no
-- notes kept). The current notes for a video are its latest 'generated' or 'unwatched' viewing, shown only when
-- generated, so an 'unwatched' re-watch retires notes that came from memory; a failed request still leaves the
-- earlier notes in place.
ALTER TABLE course_notes DROP CONSTRAINT course_notes_outcome_check;
ALTER TABLE course_notes ADD CONSTRAINT course_notes_outcome_check
    CHECK (outcome IN ('generated', 'failed', 'unwatched'));

DROP VIEW current_course_notes;
CREATE VIEW current_course_notes AS
SELECT n, video_id, title, topic, section, module, length_s, note_id, notes, model, created_at FROM (
    SELECT DISTINCT ON (n.video_id) v.n, v.video_id, v.title, v.topic, v.section, v.module, v.length_s,
           n.id AS note_id, n.notes, n.model, n.created_at, n.outcome
    FROM course_notes n JOIN course_videos v ON v.video_id = n.video_id
    WHERE n.outcome IN ('generated', 'unwatched')
    ORDER BY n.video_id, n.id DESC) latest
WHERE outcome = 'generated';
GRANT SELECT ON current_course_notes TO cs_reader;
