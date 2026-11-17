-- Access tests: scoped privileges and database-proven identity. Needs the slate imported.
-- Roles created here are rolled back with everything else.

\set QUIET on
\o /dev/null
BEGIN;

CREATE FUNCTION pg_temp.check(cond boolean, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF cond IS NOT TRUE THEN RAISE EXCEPTION 'FAIL %', label; END IF;
    RAISE NOTICE 'ok   %', label;
END $$;

CREATE FUNCTION pg_temp.denied(stmt text, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE stmt;
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'ok   %', label;
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL % (statement was allowed)', label;
END $$;

CREATE ROLE t_editor LOGIN IN ROLE cs_editor;
CREATE ROLE t_worker LOGIN IN ROLE cs_worker;
CREATE ROLE t_publisher LOGIN IN ROLE cs_publisher;
CREATE ROLE t_operator LOGIN IN ROLE cs_operator;

-- A final render to approve (built by the owner).
INSERT INTO documents (episode_id, kind) SELECT id, 'storyboard' FROM episodes WHERE slate_number = 1;
INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content, content_sha256, created_by)
SELECT id, 1, 'storyboard/1', 'ready_for_production', '{}', repeat('0', 64), 'agent2' FROM documents;
INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
SELECT 'T-MP4', id, 'render', 't/r.mp4', repeat('1', 64), 'video/mp4', 1, '{}', 'agent3' FROM episodes WHERE slate_number = 1;
INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
SELECT 'T-VTT', id, 'captions', 't/r.vtt', repeat('2', 64), 'text/vtt', 1, '{}', 'agent3' FROM episodes WHERE slate_number = 1;
INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id, renderer_image, ffmpeg_build,
                     settings, media_asset_id, captions_asset_id, sha256, checks)
SELECT e.id, 'final', r.id, r.id, 'img', 'ff', '{}', (SELECT id FROM assets WHERE asset_key = 'T-MP4'),
       (SELECT id FROM assets WHERE asset_key = 'T-VTT'), repeat('1', 64), '{}'
FROM episodes e, document_revisions r WHERE e.slate_number = 1;

-- Editor approval: identity comes from the login, not from the statement.
SET SESSION AUTHORIZATION t_editor;
INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
SELECT episode_id, id, sha256, 'final_release', 'someone-else' FROM renders;
RESET SESSION AUTHORIZATION;
SELECT pg_temp.check((SELECT approver_identity FROM approvals) = 't_editor',
                     'approver identity is the connected editor login');

-- Non-editors cannot approve.
SET SESSION AUTHORIZATION t_worker;
SELECT pg_temp.denied($$INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
                        SELECT episode_id, id, sha256, 'animatic', 'x' FROM renders$$, 'worker cannot approve');
SELECT pg_temp.denied($$UPDATE scheduler_state SET scheduling_enabled = true$$, 'worker cannot change scheduling');
SELECT pg_temp.denied($$UPDATE releases SET status = 'published'$$, 'worker cannot touch releases');
INSERT INTO audit_log (actor, action, entity) VALUES ('pretend-editor', 'test', 'x');
RESET SESSION AUTHORIZATION;
SELECT pg_temp.check((SELECT db_user FROM audit_log WHERE action = 'test') = 't_worker',
                     'audit entries record the connected login');

SET SESSION AUTHORIZATION t_publisher;
SELECT pg_temp.denied($$INSERT INTO renders (episode_id, kind, storyboard_revision_id, renderer_image, ffmpeg_build,
                        settings, media_asset_id, sha256, checks)
                        SELECT episode_id, 'animatic', storyboard_revision_id, 'i', 'f', '{}', media_asset_id,
                               repeat('3', 64), '{}' FROM renders$$, 'publisher cannot register renders');
SELECT pg_temp.denied($$INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
                        SELECT episode_id, id, sha256, 'animatic', 'x' FROM renders$$, 'publisher cannot approve');
RESET SESSION AUTHORIZATION;

SET SESSION AUTHORIZATION t_operator;
SELECT pg_temp.denied($$INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
                        SELECT episode_id, id, sha256, 'animatic', 'x' FROM renders$$, 'operator alone cannot approve');
SELECT pg_temp.denied($$INSERT INTO renders (episode_id, kind, storyboard_revision_id, renderer_image, ffmpeg_build,
                        settings, media_asset_id, sha256, checks)
                        SELECT episode_id, 'animatic', storyboard_revision_id, 'i', 'f', '{}', media_asset_id,
                               repeat('3', 64), '{}' FROM renders$$, 'operator cannot register renders');
RESET SESSION AUTHORIZATION;

ROLLBACK;
\o
\echo 'access tests passed'
