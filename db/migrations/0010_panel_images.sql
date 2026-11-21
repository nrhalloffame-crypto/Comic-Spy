-- 0010 · Panel illustrations (Agent 3: "prepare original screen and comic illustrations")
--
-- Gemini on Vertex AI draws each storyboard panel as an original 9:16 illustration. Every request is
-- recorded here with its estimated cost, whether or not it produced an image, so Comic Spy's own spend
-- guard (IMAGE_SPEND_LIMIT_USD) and the per-panel attempt cap (MAX_IMAGE_ATTEMPTS_PER_PANEL) count
-- real requests. A generated image is stored write-once as an 'illustration' asset with a pending
-- production clearance. An editor approves or rejects it; the decision is mirrored into
-- asset_clearances (as the schema owner), so approved cuts lose their approval if an image is later
-- rejected (0005).

CREATE TABLE panel_images (
    id                     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id             bigint NOT NULL REFERENCES episodes (id),
    storyboard_revision_id bigint NOT NULL REFERENCES document_revisions (id),
    panel_id               text NOT NULL CHECK (panel_id IN ('P1', 'P2', 'P3', 'P4', 'P5')),
    attempt                int NOT NULL CHECK (attempt >= 1),
    model                  text NOT NULL,
    image_size             text NOT NULL,
    prompt                 text NOT NULL,
    input_tokens           int NOT NULL DEFAULT 0,
    output_tokens          int NOT NULL DEFAULT 0,
    est_cost_usd           numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    outcome                text NOT NULL CHECK (outcome IN ('generated', 'failed')),
    error                  text,
    asset_id               bigint REFERENCES assets (id),
    status                 text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'rejected')),
    decided_by             text,
    decided_at             timestamptz,
    decision_note          text,
    created_by             text NOT NULL DEFAULT session_user,
    created_at             timestamptz NOT NULL DEFAULT now(),
    UNIQUE (storyboard_revision_id, panel_id, attempt),
    CHECK ((outcome = 'generated') = (asset_id IS NOT NULL)),
    CHECK (outcome = 'generated' OR status = 'proposed'),
    CHECK (status <> 'rejected' OR decision_note IS NOT NULL)
);
CREATE UNIQUE INDEX panel_images_one_approved ON panel_images (storyboard_revision_id, panel_id)
    WHERE status = 'approved';

-- Requests are permanent; the only change is the editor's decision: proposed -> approved/rejected,
-- or approved -> rejected (changing your mind, with a note).
CREATE FUNCTION panel_images_review() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'panel image records are permanent' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor', session_user USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.outcome <> 'generated' THEN
        RAISE EXCEPTION 'attempt % of % produced no image', OLD.attempt, OLD.panel_id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NOT ((OLD.status = 'proposed' AND NEW.status IN ('approved', 'rejected'))
            OR (OLD.status = 'approved' AND NEW.status = 'rejected'))
       OR (to_jsonb(NEW) - ARRAY['status','decided_by','decided_at','decision_note'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','decided_by','decided_at','decision_note']) THEN
        RAISE EXCEPTION 'only the review decision can change on % attempt % (it is %)', OLD.panel_id, OLD.attempt,
            OLD.status USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    NEW.decided_by := session_user;
    NEW.decided_at := now();
    INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
    VALUES (OLD.asset_id, 'production', CASE NEW.status WHEN 'approved' THEN 'cleared' ELSE 'rejected' END,
            format('panel-image:%s', OLD.id), session_user);
    RETURN NEW;
END $$;
CREATE TRIGGER panel_images_review BEFORE UPDATE OR DELETE ON panel_images
    FOR EACH ROW EXECUTE FUNCTION panel_images_review();

GRANT INSERT ON panel_images TO cs_worker;
GRANT UPDATE (status, decision_note, decided_by, decided_at) ON panel_images TO cs_editor;
GRANT SELECT ON panel_images TO cs_reader;
