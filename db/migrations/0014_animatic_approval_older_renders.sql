-- 0014 · Animatic approval for animatics rendered before 0013
--
-- Those renders don't list their inputs, so approving them cleared no narration. For such a render, clear the
-- narration lines of its storyboard revision in the chosen voice that existed when it was rendered (the newest
-- one per line), which is exactly what the renderer reuses.
CREATE OR REPLACE FUNCTION approve_animatic(p_render_id bigint, p_sha256 text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    r renders;
    v_approval bigint;
    v_cleared int := 0;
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
    FOR v_asset IN
        SELECT a.id FROM jsonb_array_elements(r.settings->'inputs') i
        JOIN assets a ON a.asset_key = i->>'asset_key' AND a.sha256 = i->>'sha256' AND a.kind = 'narration'
        WHERE i->>'kind' = 'narration'
        UNION
        SELECT x.id FROM (
            SELECT DISTINCT ON (t.text) a.id
            FROM tts_requests t JOIN assets a ON a.id = t.asset_id
            JOIN document_revisions d ON d.id = r.storyboard_revision_id
            WHERE r.settings->'inputs' IS NULL AND t.purpose = 'narration' AND t.outcome = 'generated'
              AND t.episode_id = r.episode_id AND t.created_at <= r.created_at
              AND t.text IN (SELECT btrim(b->>'voiceover') FROM jsonb_array_elements(d.content->'beats') b)
            ORDER BY t.text, t.id DESC) x
    LOOP
        CONTINUE WHEN EXISTS (SELECT 1 FROM current_asset_clearances c WHERE c.asset_id = v_asset
                              AND c.intended_use = 'production' AND c.status = 'cleared');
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
