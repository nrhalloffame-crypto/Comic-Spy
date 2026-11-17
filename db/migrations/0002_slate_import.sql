-- Idempotent slate import (Implementation Guide §3.1).
--
-- import_slate(doc, actor, file_sha256) takes the validated slate document as JSON:
--   {"slate": "...", "clips": [{clip_key, film, title, channel, url}],
--    "episodes": [{slate_number, publisher, character, clip_key, topic,
--                  moment_to_verify, comic_lead, source_hold}],
--    "holds": {"<channel>": "<reason>"}}
--
-- Rules:
--   * New clips and episodes are inserted; playlist_position is the episode's order within
--     its publisher and character playlist.
--   * An existing episode is only updated while it is still 'slated' with no documents or jobs.
--     Otherwise a differing row is reported as a conflict and left untouched.
--   * A hold is created once per episode. Re-imports never resolve or recreate holds, so an
--     operator's decision to release a hold is preserved.


CREATE FUNCTION import_slate(doc jsonb, actor text, file_sha256 text) RETURNS jsonb
LANGUAGE plpgsql AS $$
DECLARE
    c record;
    e record;
    existing episodes%ROWTYPE;
    clip_id bigint;
    started boolean;
    n_clips int := 0;
    n_ins int := 0;
    n_upd int := 0;
    n_same int := 0;
    n_holds int := 0;
    conflicts jsonb := '[]';
    hold_reason text;
    summary jsonb;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('comic_spy.import_slate'));

    FOR c IN SELECT * FROM jsonb_to_recordset(doc -> 'clips')
                 AS x(clip_key text, film text, title text, channel text, url text)
    LOOP
        INSERT INTO source_clips (clip_key, film, title, channel, url)
        VALUES (c.clip_key, c.film, c.title, c.channel, c.url)
        ON CONFLICT (clip_key) DO NOTHING;
        IF FOUND THEN
            n_clips := n_clips + 1;
        ELSIF NOT EXISTS (SELECT 1 FROM source_clips s WHERE s.clip_key = c.clip_key
                          AND (s.film, s.title, s.channel, s.url) = (c.film, c.title, c.channel, c.url)) THEN
            conflicts := conflicts || jsonb_build_object('clip_key', c.clip_key, 'reason', 'clip differs from stored record');
        END IF;
    END LOOP;

    FOR e IN
        SELECT x.*,
               row_number() OVER (PARTITION BY x.publisher, x.character ORDER BY x.slate_number)::smallint AS position,
               cl.channel
        FROM jsonb_to_recordset(doc -> 'episodes') AS x(
                 slate_number int, publisher text, character text, clip_key text, topic text,
                 moment_to_verify text, comic_lead text, source_hold boolean)
        JOIN source_clips cl ON cl.clip_key = x.clip_key
        ORDER BY x.slate_number
    LOOP
        SELECT id INTO clip_id FROM source_clips WHERE clip_key = e.clip_key;
        SELECT * INTO existing FROM episodes WHERE slate_number = e.slate_number;

        IF NOT FOUND THEN
            INSERT INTO episodes (episode_code, slate_number, publisher, character, playlist_position,
                                  source_clip_id, topic, moment_to_verify, comic_lead)
            VALUES (format('CS-%s', lpad(e.slate_number::text, 3, '0')), e.slate_number, e.publisher,
                    e.character, e.position, clip_id, e.topic, e.moment_to_verify, e.comic_lead)
            RETURNING * INTO existing;
            n_ins := n_ins + 1;
        ELSIF (existing.publisher, existing.character, existing.playlist_position, existing.source_clip_id,
               existing.topic, existing.moment_to_verify, existing.comic_lead)
              = (e.publisher, e.character, e.position, clip_id, e.topic, e.moment_to_verify, e.comic_lead) THEN
            n_same := n_same + 1;
        ELSE
            started := existing.status <> 'slated'
                       OR EXISTS (SELECT 1 FROM jobs j WHERE j.episode_id = existing.id)
                       OR EXISTS (SELECT 1 FROM documents d WHERE d.episode_id = existing.id);
            IF started THEN
                conflicts := conflicts || jsonb_build_object(
                    'episode', existing.episode_code,
                    'reason', 'slate text changed after production started; stored record kept');
            ELSE
                UPDATE episodes SET publisher = e.publisher, character = e.character,
                                    playlist_position = e.position, source_clip_id = clip_id,
                                    topic = e.topic, moment_to_verify = e.moment_to_verify,
                                    comic_lead = e.comic_lead
                WHERE id = existing.id;
                n_upd := n_upd + 1;
            END IF;
        END IF;

        IF e.source_hold AND NOT EXISTS (
               SELECT 1 FROM source_holds h WHERE h.episode_id = existing.id AND h.origin = 'slate_import') THEN
            hold_reason := coalesce(doc -> 'holds' ->> e.channel,
                                    format('Source lead is a %s upload, not Movieclips.', e.channel));
            INSERT INTO source_holds (episode_id, reason, origin, created_by)
            VALUES (existing.id, hold_reason, 'slate_import', actor);
            n_holds := n_holds + 1;
        END IF;
    END LOOP;

    summary := jsonb_build_object(
        'slate', doc ->> 'slate',
        'clips_inserted', n_clips,
        'episodes_inserted', n_ins,
        'episodes_updated', n_upd,
        'episodes_unchanged', n_same,
        'holds_created', n_holds,
        'conflicts', conflicts);

    INSERT INTO slate_imports (slate, file_sha256, imported_by, clips_inserted, episodes_inserted,
                               episodes_updated, episodes_unchanged, holds_created, conflicts)
    VALUES (doc ->> 'slate', file_sha256, actor, n_clips, n_ins, n_upd, n_same, n_holds, conflicts);

    INSERT INTO audit_log (actor, action, entity, entity_id, detail)
    VALUES (actor, 'slate.import', 'slate', doc ->> 'slate', summary);

    RETURN summary;
END $$;

-- Release a hold with an explicit, audited decision (e.g. Prime Video approved as an exception).
CREATE FUNCTION resolve_hold(p_episode_code text, p_actor text, p_resolution text) RETURNS bigint
LANGUAGE plpgsql AS $$
DECLARE hold_id bigint;
BEGIN
    UPDATE source_holds h SET resolved_at = now(), resolved_by = p_actor, resolution = p_resolution
    FROM episodes e
    WHERE e.id = h.episode_id AND e.episode_code = p_episode_code AND h.resolved_at IS NULL
    RETURNING h.id INTO hold_id;
    IF hold_id IS NULL THEN
        RAISE EXCEPTION 'no active hold for %', p_episode_code USING ERRCODE = 'no_data_found';
    END IF;
    INSERT INTO audit_log (actor, action, entity, entity_id, detail)
    VALUES (p_actor, 'hold.resolve', 'episode', p_episode_code, jsonb_build_object('resolution', p_resolution));
    RETURN hold_id;
END $$;

