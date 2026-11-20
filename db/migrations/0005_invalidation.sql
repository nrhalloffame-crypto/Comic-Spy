-- Approval invalidation (Implementation Guide §3.5).
--
-- An editor's approval covers one exact cut built from one research brief, one storyboard,
-- a set of cleared assets and one set of release copy. If any of those changes, the approval
-- no longer describes what would be published, so it is invalidated automatically:
--   * the episode's current research brief or storyboard changes;
--   * the episode's current render changes to a different cut;
--   * an asset in the approved cut's manifest loses its clearance;
--   * the release copy (metadata) or checksum changes without a new approval.
-- The publisher already refuses invalidated approvals; re-approving the current cut reuses the
-- release record. Invalidation runs as the schema owner (SECURITY DEFINER) so a worker whose
-- change triggers it does not need rights on approvals.

-- The latest clearance decision per asset and use is the one that counts.
CREATE VIEW current_asset_clearances AS
SELECT DISTINCT ON (asset_id, intended_use) *
FROM asset_clearances
ORDER BY asset_id, intended_use, decided_at DESC, id DESC;
GRANT SELECT ON current_asset_clearances TO cs_reader;

CREATE FUNCTION invalidate_approvals(p_episode_id bigint, p_reason text, p_keep_render bigint DEFAULT NULL)
RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n integer;
BEGIN
    UPDATE approvals SET invalidated_at = now(), invalidated_reason = p_reason
    WHERE episode_id = p_episode_id AND invalidated_at IS NULL
      AND (p_keep_render IS NULL OR render_id <> p_keep_render);
    GET DIAGNOSTICS n = ROW_COUNT;
    IF n > 0 THEN
        UPDATE episodes SET status = 'in_production' WHERE id = p_episode_id AND status IN ('approved', 'scheduled');
        INSERT INTO audit_log (actor, action, entity, entity_id, detail)
        SELECT 'system', 'approval.invalidate', 'episode', episode_code,
               jsonb_build_object('reason', p_reason, 'approvals', n)
        FROM episodes WHERE id = p_episode_id;
    END IF;
    RETURN n;
END $$;
REVOKE ALL ON FUNCTION invalidate_approvals(bigint, text, bigint) FROM PUBLIC;

-- 1. Brief, storyboard or cut changed ---------------------------------------------------------
CREATE FUNCTION episodes_invalidate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NEW.current_brief_revision_id IS DISTINCT FROM OLD.current_brief_revision_id THEN
        PERFORM invalidate_approvals(NEW.id, format('research brief changed (now revision %s)', NEW.current_brief_revision_id));
    END IF;
    IF NEW.current_storyboard_revision_id IS DISTINCT FROM OLD.current_storyboard_revision_id THEN
        PERFORM invalidate_approvals(NEW.id, format('storyboard changed (now revision %s)', NEW.current_storyboard_revision_id));
    END IF;
    IF NEW.current_render_id IS DISTINCT FROM OLD.current_render_id THEN
        PERFORM invalidate_approvals(NEW.id, format('cut changed (current render is now %s)', NEW.current_render_id),
                                     NEW.current_render_id);
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER episodes_invalidate
    AFTER UPDATE OF current_brief_revision_id, current_storyboard_revision_id, current_render_id ON episodes
    FOR EACH ROW EXECUTE FUNCTION episodes_invalidate();

-- 2. An asset in an approved cut lost its clearance -------------------------------------------
CREATE FUNCTION clearance_invalidate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r record;
BEGIN
    IF NEW.status = 'cleared' OR NEW.intended_use = 'research' THEN
        RETURN NULL;
    END IF;
    FOR r IN
        SELECT DISTINCT ap.episode_id, a.asset_key
        FROM approvals ap
        JOIN renders rd ON rd.id = ap.render_id
        JOIN document_revisions m ON m.id = rd.manifest_revision_id
        CROSS JOIN LATERAL jsonb_array_elements(m.content -> 'entries') e
        JOIN assets a ON a.id = NEW.asset_id
        WHERE ap.invalidated_at IS NULL
          AND e ->> 'asset_key' = a.asset_key AND e ->> 'sha256' = a.sha256
    LOOP
        PERFORM invalidate_approvals(r.episode_id, format('clearance for %s is now %s', r.asset_key, NEW.status));
    END LOOP;
    RETURN NULL;
END $$;
CREATE TRIGGER clearance_invalidate AFTER INSERT ON asset_clearances
    FOR EACH ROW EXECUTE FUNCTION clearance_invalidate();

-- 3. Release copy or checksum changed without a new approval ----------------------------------
CREATE FUNCTION releases_invalidate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NEW.approval_id = OLD.approval_id
       AND (NEW.metadata_snapshot IS DISTINCT FROM OLD.metadata_snapshot
            OR NEW.render_sha256 IS DISTINCT FROM OLD.render_sha256) THEN
        UPDATE approvals SET invalidated_at = now(), invalidated_reason = 'release copy or checksum changed after approval'
        WHERE id = OLD.approval_id AND invalidated_at IS NULL;
        INSERT INTO audit_log (actor, action, entity, entity_id, detail)
        VALUES ('system', 'approval.invalidate', 'release', OLD.id::text,
                jsonb_build_object('reason', 'release copy or checksum changed', 'approval_id', OLD.approval_id));
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER releases_invalidate BEFORE UPDATE ON releases
    FOR EACH ROW EXECUTE FUNCTION releases_invalidate();

-- Re-approval reuses the release record and re-queues a blocked publish job.
GRANT UPDATE ON releases, jobs TO cs_editor;

-- Shown to the operator: approvals and why they were invalidated.
CREATE VIEW approval_status AS
SELECT e.episode_code, ap.id AS approval_id, ap.render_id, ap.render_sha256, ap.approver_identity, ap.approved_at,
       ap.invalidated_at, ap.invalidated_reason
FROM approvals ap JOIN episodes e ON e.id = ap.episode_id;
GRANT SELECT ON approval_status TO cs_reader;
