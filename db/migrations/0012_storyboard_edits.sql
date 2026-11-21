-- 0012 · Exact editor edits on storyboards
--
-- An editor can change wording directly ("replace X with Y") instead of asking Agent 2 to rewrite. The edits
-- ride on the storyboard note; when every note on a revision carries edits, the Script stage applies them
-- word for word (no model call) and the result goes through the same contract and pace checks.
ALTER TABLE storyboard_notes ADD COLUMN edits jsonb
    CHECK (edits IS NULL OR (jsonb_typeof(edits) = 'array' AND jsonb_array_length(edits) > 0));
