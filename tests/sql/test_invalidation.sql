-- Approval invalidation tests (Implementation Guide §3.5). Needs the slate imported.
-- Everything, including the roles created here, is rolled back.

\set QUIET on
\o /dev/null
BEGIN;

CREATE FUNCTION pg_temp.check(cond boolean, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF cond IS NOT TRUE THEN RAISE EXCEPTION 'FAIL %', label; END IF;
    RAISE NOTICE 'ok   %', label;
END $$;

CREATE ROLE t_worker2 LOGIN IN ROLE cs_worker;
CREATE ROLE t_editor2 LOGIN IN ROLE cs_editor;
CREATE TEMP TABLE ep AS SELECT id FROM episodes WHERE slate_number = 1;
GRANT SELECT ON ep TO PUBLIC;

-- Fixture: brief, storyboard, a cleared asset, a manifest listing it, two final renders.
INSERT INTO documents (episode_id, kind) SELECT id, k FROM ep, unnest(ARRAY['research_brief', 'storyboard', 'asset_manifest']) k;
INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content, content_sha256, created_by)
SELECT d.id, 1, d.kind || '/1', 'approved',
       CASE WHEN d.kind = 'asset_manifest'
            THEN jsonb_build_object('entries', jsonb_build_array(
                     jsonb_build_object('asset_key', 'T-POSE', 'sha256', repeat('5', 64))))
            ELSE '{}'::jsonb END,
       repeat('0', 64), 'agent'
FROM documents d;
CREATE TEMP TABLE rev AS
SELECT d.kind, r.id FROM document_revisions r JOIN documents d ON d.id = r.document_id;
GRANT SELECT ON rev TO PUBLIC;

INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance, created_by) VALUES
    ('T-POSE', 'kristen_reference', 't/pose.png', repeat('5', 64), 'image/png', 1, '{}', 'seed'),
    ('T-MP4-A', 'render', 't/a.mp4', repeat('1', 64), 'video/mp4', 1, '{}', 'agent3'),
    ('T-MP4-B', 'render', 't/b.mp4', repeat('2', 64), 'video/mp4', 1, '{}', 'agent3'),
    ('T-VTT', 'captions', 't/a.vtt', repeat('3', 64), 'text/vtt', 1, '{}', 'agent3');
INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
SELECT id, 'production', 'cleared', 'content-guide', 'seed' FROM assets WHERE asset_key = 'T-POSE';

INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id, renderer_image, ffmpeg_build,
                     settings, media_asset_id, captions_asset_id, sha256, checks)
SELECT ep.id, 'final', (SELECT id FROM rev WHERE kind = 'storyboard'), (SELECT id FROM rev WHERE kind = 'asset_manifest'),
       'img', 'ff', '{}', a.id, (SELECT id FROM assets WHERE asset_key = 'T-VTT'), a.sha256, '{}'
FROM ep, assets a WHERE a.asset_key IN ('T-MP4-A', 'T-MP4-B') ORDER BY a.asset_key;
CREATE TEMP TABLE rnd AS SELECT id, sha256, row_number() OVER (ORDER BY id) AS n FROM renders;
GRANT SELECT ON rnd TO PUBLIC;

UPDATE episodes SET current_brief_revision_id = (SELECT id FROM rev WHERE kind = 'research_brief'),
                    current_storyboard_revision_id = (SELECT id FROM rev WHERE kind = 'storyboard'),
                    current_render_id = (SELECT id FROM rnd WHERE n = 1),
                    status = 'approved'
WHERE id = (SELECT id FROM ep);

CREATE FUNCTION pg_temp.approve(p_n int) RETURNS bigint LANGUAGE sql AS $$
    INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
    SELECT (SELECT id FROM ep), id, sha256, 'final_release', 'x' FROM rnd WHERE n = p_n RETURNING id
$$;
CREATE FUNCTION pg_temp.active() RETURNS bigint LANGUAGE sql AS $$
    SELECT count(*) FROM approvals WHERE invalidated_at IS NULL
$$;
CREATE FUNCTION pg_temp.last_reason() RETURNS text LANGUAGE sql AS $$
    SELECT invalidated_reason FROM approvals WHERE invalidated_at IS NOT NULL ORDER BY id DESC LIMIT 1
$$;

SELECT pg_temp.approve(1);
INSERT INTO releases (episode_id, channel_id, approval_id, render_sha256, metadata_snapshot)
SELECT episode_id, 'UC_test', id, render_sha256, '{"title": "A"}' FROM approvals;

-- Unrelated updates leave the approval alone -------------------------------------------------------
UPDATE episodes SET current_render_id = (SELECT id FROM rnd WHERE n = 1), owner = 'lead' WHERE id = (SELECT id FROM ep);
SELECT pg_temp.check(pg_temp.active() = 1, 'same cut and unrelated edits keep the approval');

-- A different cut becomes current, set by a worker without rights on approvals ----------------------
SET SESSION AUTHORIZATION t_worker2;
UPDATE episodes SET current_render_id = (SELECT id FROM rnd WHERE n = 2) WHERE id = (SELECT id FROM ep);
RESET SESSION AUTHORIZATION;
SELECT pg_temp.check(pg_temp.active() = 0 AND pg_temp.last_reason() LIKE 'cut changed%',
                     'a new current cut invalidates the approval (even when a worker made the change)');
SELECT pg_temp.check((SELECT status FROM episodes WHERE id = (SELECT id FROM ep)) = 'in_production',
                     'the episode returns to production');
SELECT pg_temp.check(EXISTS (SELECT 1 FROM audit_log WHERE action = 'approval.invalidate' AND db_user = 't_worker2'),
                     'invalidation is audited under the login that caused it');

-- Re-approval of the new cut reuses the release record without invalidating itself -----------------
SET SESSION AUTHORIZATION t_editor2;
INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
SELECT (SELECT id FROM ep), id, sha256, 'final_release', 'x' FROM rnd WHERE n = 2;
UPDATE releases SET approval_id = (SELECT max(id) FROM approvals), render_sha256 = (SELECT sha256 FROM rnd WHERE n = 2),
                    metadata_snapshot = '{"title": "B"}';
RESET SESSION AUTHORIZATION;
SELECT pg_temp.check(pg_temp.active() = 1, 're-approval with new copy stands');

-- Release copy edited without a new approval ----------------------------------------------------------
UPDATE releases SET metadata_snapshot = '{"title": "B, but edited"}';
SELECT pg_temp.check(pg_temp.active() = 0 AND pg_temp.last_reason() LIKE 'release copy%',
                     'editing release copy invalidates the approval');

-- Clearance withdrawn for an asset in the approved cut ------------------------------------------------
SELECT pg_temp.approve(2);
UPDATE releases SET approval_id = (SELECT max(id) FROM approvals);
INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
SELECT id, 'production', 'rejected', NULL, 'editor' FROM assets WHERE asset_key = 'T-POSE';
SELECT pg_temp.check(pg_temp.active() = 0 AND pg_temp.last_reason() LIKE 'clearance for T-POSE%',
                     'withdrawing clearance invalidates approvals that use the asset');
SELECT pg_temp.check(
    (SELECT status FROM current_asset_clearances c JOIN assets a ON a.id = c.asset_id WHERE a.asset_key = 'T-POSE') = 'rejected',
    'the latest clearance decision is the current one');

-- Research brief or storyboard replaced -------------------------------------------------------------
INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
SELECT id, 'production', 'cleared', 'content-guide', 'editor' FROM assets WHERE asset_key = 'T-POSE';
SELECT pg_temp.approve(2);
INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content, content_sha256, created_by)
SELECT id, 2, 'research_brief/1', 'verified', '{"v": 2}', repeat('9', 64), 'agent1' FROM documents WHERE kind = 'research_brief';
UPDATE episodes SET current_brief_revision_id = (SELECT max(id) FROM document_revisions) WHERE id = (SELECT id FROM ep);
SELECT pg_temp.check(pg_temp.active() = 0 AND pg_temp.last_reason() LIKE 'research brief changed%',
                     'a new research brief invalidates the approval');

SELECT pg_temp.approve(2);
INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content, content_sha256, created_by)
SELECT id, 2, 'storyboard/1', 'ready_for_production', '{"v": 2}', repeat('8', 64), 'agent2' FROM documents WHERE kind = 'storyboard';
UPDATE episodes SET current_storyboard_revision_id = (SELECT max(id) FROM document_revisions) WHERE id = (SELECT id FROM ep);
SELECT pg_temp.check(pg_temp.active() = 0 AND pg_temp.last_reason() LIKE 'storyboard changed%',
                     'a new storyboard invalidates the approval');

-- Only the owner (via triggers) can call the invalidation function directly -------------------------
SET SESSION AUTHORIZATION t_worker2;
DO $$ BEGIN
    PERFORM invalidate_approvals(1, 'x');
    RAISE EXCEPTION 'FAIL worker called invalidate_approvals directly';
EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE 'ok   workers cannot call invalidate_approvals directly';
END $$;
RESET SESSION AUTHORIZATION;

ROLLBACK;
\o
\echo 'invalidation tests passed'
