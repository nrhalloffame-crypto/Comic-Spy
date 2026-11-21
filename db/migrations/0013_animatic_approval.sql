-- 0013 · The editor's approval of a live animatic
--
-- The editor watches the animatic and approves that exact render (by checksum). Approving clears the
-- narration it used for production (Kristen's voice reading the approved script), and the final cut then
-- reuses that narration and the animatic's cue positions, so what was approved is what ships.

CREATE TABLE animatic_approvals (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    render_id      bigint NOT NULL REFERENCES renders (id),
    render_sha256  char(64) NOT NULL,
    approved_by    text NOT NULL DEFAULT session_user,
    approved_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER animatic_approvals_immutable BEFORE UPDATE OR DELETE ON animatic_approvals
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION approve_animatic(p_render_id bigint, p_sha256 text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r renders;
    v_approval bigint;
    v_cleared int := 0;
    v_input jsonb;
    v_asset bigint;
BEGIN
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor', session_user USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT * INTO r FROM renders WHERE id = p_render_id;
    IF NOT FOUND OR r.kind <> 'animatic' THEN
        RAISE EXCEPTION 'render % is not an animatic', p_render_id USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF r.sha256 <> p_sha256 THEN
        RAISE EXCEPTION 'checksum mismatch: render % is %', p_render_id, r.sha256
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF r.storyboard_revision_id IS DISTINCT FROM
       (SELECT current_storyboard_revision_id FROM episodes WHERE id = r.episode_id) THEN
        RAISE EXCEPTION 'render % was built from an older storyboard revision', p_render_id
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    INSERT INTO animatic_approvals (render_id, render_sha256) VALUES (r.id, r.sha256) RETURNING id INTO v_approval;
    FOR v_input IN SELECT * FROM jsonb_array_elements(coalesce(r.settings->'inputs', '[]'::jsonb)) LOOP
        CONTINUE WHEN v_input->>'kind' <> 'narration';
        SELECT a.id INTO v_asset FROM assets a
        WHERE a.asset_key = v_input->>'asset_key' AND a.sha256 = v_input->>'sha256' AND a.kind = 'narration';
        CONTINUE WHEN v_asset IS NULL OR EXISTS (
            SELECT 1 FROM current_asset_clearances c WHERE c.asset_id = v_asset AND c.intended_use = 'production'
              AND c.status = 'cleared');
        INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
        VALUES (v_asset, 'production', 'cleared', format('animatic-approval:%s', v_approval), session_user);
        v_cleared := v_cleared + 1;
    END LOOP;
    INSERT INTO audit_log (actor, action, entity, entity_id, detail)
    VALUES (session_user, 'animatic.approve', 'render', r.id::text,
            jsonb_build_object('sha256', r.sha256, 'narration_cleared', v_cleared));
    RETURN v_cleared;
END $$;
REVOKE ALL ON FUNCTION approve_animatic(bigint, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION approve_animatic(bigint, text) TO cs_editor;
GRANT SELECT ON animatic_approvals TO cs_reader;
