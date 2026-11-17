-- Database contract tests. Run against a migrated database that has the fixture slate imported:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -v doc="$(cat slate.json)" -f tests/sql/test_schema.sql
-- Everything runs inside one transaction and is rolled back.

\set QUIET on
\o /dev/null
BEGIN;

CREATE TEMP TABLE t_slate AS SELECT :'doc'::jsonb AS doc;

CREATE FUNCTION pg_temp.expect_error(stmt text, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE stmt;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'ok   %', label;
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL % (statement succeeded: %)', label, stmt;
END $$;

CREATE FUNCTION pg_temp.check(cond boolean, label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF cond IS NOT TRUE THEN RAISE EXCEPTION 'FAIL %', label; END IF;
    RAISE NOTICE 'ok   %', label;
END $$;

-- Import is idempotent ---------------------------------------------------------
SELECT pg_temp.check(
    (import_slate((SELECT doc FROM t_slate), 'tester', repeat('b', 64)) ->> 'episodes_unchanged')::int
        = jsonb_array_length((SELECT doc FROM t_slate) -> 'episodes'),
    're-import leaves every episode unchanged');

-- Holds: held topics are skipped, and a resolved hold survives re-import --------
SELECT pg_temp.check(
    NOT EXISTS (SELECT 1 FROM eligible_episodes e JOIN source_clips c ON c.id = e.source_clip_id
                WHERE c.channel <> 'Movieclips'),
    'held Prime Video topics are not eligible');

SELECT pg_temp.check(
    (SELECT array_agg(slate_number ORDER BY queue_position) FROM eligible_episodes)
        = (SELECT array_agg(slate_number ORDER BY slate_number) FROM episodes e
           WHERE NOT EXISTS (SELECT 1 FROM source_holds h WHERE h.episode_id = e.id AND h.resolved_at IS NULL)),
    'eligible queue follows publisher and playlist order');

SELECT resolve_hold((SELECT episode_code FROM episodes e JOIN source_holds h ON h.episode_id = e.id
                     ORDER BY e.slate_number LIMIT 1),
                    'lead', 'Prime Video approved as an exception');
SELECT import_slate((SELECT doc FROM t_slate), 'tester', repeat('c', 64));
SELECT pg_temp.check(
    (SELECT count(*) FROM source_holds WHERE resolved_at IS NOT NULL) = 1
    AND (SELECT count(*) FROM source_holds h JOIN episodes e ON e.id = h.episode_id
         WHERE h.resolved_at IS NULL AND e.slate_number = (SELECT min(slate_number) FROM episodes e2
              JOIN source_holds h2 ON h2.episode_id = e2.id)) = 0,
    'resolved hold is not recreated by re-import');

SELECT pg_temp.expect_error(
    $$INSERT INTO source_holds (episode_id, reason, origin, created_by)
      SELECT episode_id, 'dup', 'operator', 'x' FROM source_holds WHERE resolved_at IS NULL LIMIT 1$$,
    'only one active hold per episode');

-- Started episodes are not overwritten by slate edits ------------------------------
INSERT INTO documents (episode_id, kind) SELECT id, 'research_brief' FROM episodes WHERE slate_number = 1;
SELECT pg_temp.check(
    jsonb_array_length(import_slate(
        jsonb_set((SELECT doc FROM t_slate), '{episodes,0,topic}', '"Edited topic"'), 'tester', repeat('d', 64))
        -> 'conflicts') = 1
    AND (SELECT topic FROM episodes WHERE slate_number = 1) <> 'Edited topic',
    'slate edit after production start is reported, not applied');

-- Immutable revisions -------------------------------------------------------------
INSERT INTO document_revisions (document_id, revision, schema_version, handoff_status, content, content_sha256, created_by)
SELECT d.id, 1, 'research_brief/1', 'draft', '{}', repeat('0', 64), 'agent1'
FROM documents d JOIN episodes e ON e.id = d.episode_id WHERE e.slate_number = 1;

SELECT pg_temp.expect_error($$UPDATE document_revisions SET content = '{"x":1}'$$, 'document revisions are immutable');
SELECT pg_temp.expect_error($$DELETE FROM document_revisions$$, 'document revisions cannot be deleted');

-- Claims: verified needs both locators; needs_research needs the gap ------------------
SELECT pg_temp.expect_error(
    $$INSERT INTO claims (episode_id, brief_revision_id, claim_key, statement, claim_kind, verification_status, screen_locator)
      SELECT d.episode_id, r.id, 'C01', 's', 'observation', 'verified', '00:31'
      FROM document_revisions r JOIN documents d ON d.id = r.document_id$$,
    'verified claim requires a comic locator');
SELECT pg_temp.expect_error(
    $$INSERT INTO claims (episode_id, brief_revision_id, claim_key, statement, claim_kind, verification_status)
      SELECT d.episode_id, r.id, 'C02', 's', 'observation', 'needs_research'
      FROM document_revisions r JOIN documents d ON d.id = r.document_id$$,
    'needs_research claim requires the specific gap');

-- Jobs: one per stage, episode and input revision; blocked jobs name an owner ----------
INSERT INTO jobs (stage, episode_id) SELECT 'research', id FROM episodes WHERE slate_number = 1;
SELECT pg_temp.expect_error(
    $$INSERT INTO jobs (stage, episode_id) SELECT 'research', id FROM episodes WHERE slate_number = 1$$,
    'duplicate job for the same input is rejected (NULL input counts as equal)');
SELECT pg_temp.expect_error(
    $$UPDATE jobs SET status = 'blocked'$$, 'blocked job must name its owner and detail');
SELECT pg_temp.expect_error(
    $$UPDATE jobs SET status = 'claimed'$$, 'claimed job must carry a lease');

-- Approvals are bound to the exact render checksum -------------------------------------
INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
SELECT 'A-RENDER-1', id, 'render', 'test/render.mp4', repeat('1', 64), 'video/mp4', 10, '{"origin":"test"}', 'agent3'
FROM episodes WHERE slate_number = 1;
INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
SELECT 'A-CAP-1', id, 'captions', 'test/render.vtt', repeat('2', 64), 'text/vtt', 10, '{"origin":"test"}', 'agent3'
FROM episodes WHERE slate_number = 1;
INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id, renderer_image, ffmpeg_build,
                     settings, media_asset_id, captions_asset_id, sha256, checks)
SELECT e.id, 'final', r.id, r.id, 'render@sha256:test', '6.1.1', '{}',
       (SELECT id FROM assets WHERE asset_key = 'A-RENDER-1'), (SELECT id FROM assets WHERE asset_key = 'A-CAP-1'),
       repeat('1', 64), '{}'
FROM episodes e, document_revisions r WHERE e.slate_number = 1;

SELECT pg_temp.expect_error(
    $$INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
      SELECT episode_id, id, repeat('9', 64), 'final_release', 'editor@example' FROM renders$$,
    'approval with a mismatched checksum is rejected');

INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
SELECT episode_id, id, sha256, 'final_release', 'editor@example' FROM renders;
SELECT pg_temp.expect_error(
    $$UPDATE approvals SET approver_identity = 'someone-else'$$, 'approvals cannot be edited');
UPDATE approvals SET invalidated_at = now(), invalidated_reason = 'claim changed';
SELECT pg_temp.check((SELECT count(*) FROM approvals WHERE invalidated_at IS NULL) = 0, 'approvals can be invalidated');

SELECT pg_temp.expect_error($$UPDATE renders SET sha256 = repeat('3', 64)$$, 'renders are immutable');

-- Reviews that are not a pass must route to an owner -------------------------------------
SELECT pg_temp.expect_error(
    $$INSERT INTO reviews (render_id, stage, decision, reviewer, reviewer_kind, beat_id, defect)
      SELECT id, 'final', 'revise', 'agent4', 'agent', 'B04', 'reveal cropped' FROM renders$$,
    'revise decision requires next owner and required change');

-- Releases: one intended release per episode and channel; scheduling starts disabled -------
SELECT pg_temp.check(
    (SELECT NOT scheduling_enabled AND NOT automatic_publish_enabled FROM scheduler_state),
    'scheduling and automatic publishing start disabled');

INSERT INTO approvals (episode_id, render_id, render_sha256, kind, approver_identity)
SELECT episode_id, id, sha256, 'final_release', 'editor@example' FROM renders;
INSERT INTO releases (episode_id, channel_id, approval_id, render_sha256, metadata_snapshot)
SELECT episode_id, 'UC_test', id, render_sha256, '{}' FROM approvals WHERE invalidated_at IS NULL;
SELECT pg_temp.expect_error(
    $$INSERT INTO releases (episode_id, channel_id, approval_id, render_sha256, metadata_snapshot)
      SELECT episode_id, 'UC_test', id, render_sha256, '{}' FROM approvals WHERE invalidated_at IS NULL$$,
    'second release for the same episode and channel is rejected');
SELECT pg_temp.expect_error(
    $$UPDATE releases SET status = 'uploaded_private'$$, 'uploaded release requires a video id');

ROLLBACK;
\o
\echo 'schema tests passed'
