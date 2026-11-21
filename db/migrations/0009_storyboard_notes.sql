-- 0009 · Editor revision notes for storyboards (Agent 4's "revise" outcome, pilot version)
--
-- An editor records what to change in a storyboard revision; a new Script job takes that
-- storyboard revision as its input, so Agent 2 knows it is revising and reads the notes.
-- Notes are permanent and record the connected login.

CREATE TABLE storyboard_notes (
    id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id             bigint NOT NULL REFERENCES episodes (id),
    storyboard_revision_id bigint NOT NULL REFERENCES document_revisions (id),
    note                   text NOT NULL CHECK (length(btrim(note)) >= 5),
    requested_by           text NOT NULL DEFAULT session_user,
    created_at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX storyboard_notes_revision ON storyboard_notes (storyboard_revision_id);
CREATE TRIGGER storyboard_notes_immutable BEFORE UPDATE OR DELETE ON storyboard_notes
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION storyboard_notes_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor; storyboard notes require the cs_editor role', session_user
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    NEW.requested_by := session_user;
    NEW.created_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER storyboard_notes_identity BEFORE INSERT ON storyboard_notes
    FOR EACH ROW EXECUTE FUNCTION storyboard_notes_identity();

GRANT INSERT ON storyboard_notes TO cs_editor;
GRANT SELECT ON storyboard_notes TO cs_reader;
