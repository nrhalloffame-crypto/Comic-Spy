-- 0008 · Reference Library (Format Playbook: "Find and study reference moments")
--
-- The reference study (Gemini on Vertex AI watching each inspiration Short) records a style guide
-- per video and proposed moments. Only moments an editor approves enter Agent 2's lookup, and
-- each records how it was reviewed (here: an AI timestamped breakdown).

CREATE TABLE reference_guides (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id     text NOT NULL CHECK (source_id ~ '^CS-REF-[0-9]{2}$'),
    source_url    text NOT NULL,
    model         text NOT NULL,
    input_tokens  int NOT NULL DEFAULT 0,
    output_tokens int NOT NULL DEFAULT 0,
    est_cost_usd  numeric(10, 6) NOT NULL DEFAULT 0,
    guide         jsonb NOT NULL,
    created_by    text NOT NULL DEFAULT session_user,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER reference_guides_immutable BEFORE UPDATE OR DELETE ON reference_guides
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE reference_moments (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ref_id        text NOT NULL UNIQUE CHECK (ref_id ~ '^CS-REF-[0-9]{2}-M[0-9]{2,3}$'),
    source_id     text NOT NULL,
    source_url    text NOT NULL,
    guide_id      bigint NOT NULL REFERENCES reference_guides (id),
    start_ts      text NOT NULL,
    end_ts        text NOT NULL,
    format_ids    text[] NOT NULL CHECK (format_ids <@ ARRAY['F01','F02','F03','F04','F05'] AND cardinality(format_ids) > 0),
    evidence_type text NOT NULL,
    setup         text NOT NULL,
    reveal        text NOT NULL,
    cue           text NOT NULL,
    hold_timing   text NOT NULL,
    technique     text NOT NULL,
    when_it_helps text NOT NULL,
    review_method text NOT NULL DEFAULT 'ai_timestamped_breakdown'
                  CHECK (review_method IN ('ai_timestamped_breakdown', 'inspected_directly')),
    status        text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'rejected')),
    decided_by    text,
    decided_at    timestamptz,
    decision_note text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'rejected' OR decision_note IS NOT NULL)
);
CREATE INDEX reference_moments_lookup ON reference_moments USING gin (format_ids) WHERE status = 'approved';

-- Moments are written once; the only change allowed afterwards is an editor's single decision.
CREATE FUNCTION reference_moments_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'reference moments are permanent records' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor', session_user USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.status <> 'proposed' THEN
        RAISE EXCEPTION '% was already %', OLD.ref_id, OLD.status USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NEW.status NOT IN ('approved', 'rejected')
       OR (to_jsonb(NEW) - ARRAY['status','decided_by','decided_at','decision_note'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','decided_by','decided_at','decision_note']) THEN
        RAISE EXCEPTION 'only the review decision can change on %', OLD.ref_id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    NEW.decided_by := session_user;
    NEW.decided_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER reference_moments_review BEFORE UPDATE OR DELETE ON reference_moments
    FOR EACH ROW EXECUTE FUNCTION reference_moments_review();

GRANT INSERT ON reference_guides, reference_moments TO cs_worker;
GRANT UPDATE (status, decision_note, decided_by, decided_at) ON reference_moments TO cs_editor;
GRANT SELECT ON reference_guides, reference_moments TO cs_reader;
