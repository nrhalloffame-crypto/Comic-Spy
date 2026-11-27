-- 0024 · Production Station (the local web app, `comic-spy station run`).
--
-- station_notes    the editor's instructions to one agent on one Short. The agent follows them the next
--                  time it runs on that Short (they lead its briefing), and the note records which run
--                  used it. Notes are never edited or deleted: a new note supersedes an old one.
-- station_tasks    work the station asks the render service to do, because only the render service holds
--                  the Vertex key (today: drawing panel images). The render worker picks them up when idle.
-- station_chats    the Claude chat tab: conversations and each message's estimated cost.

CREATE TABLE station_notes (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id   bigint NOT NULL REFERENCES episodes (id),
    agent        smallint NOT NULL CHECK (agent BETWEEN 1 AND 6),
    note         text NOT NULL CHECK (length(btrim(note)) BETWEEN 1 AND 4000),
    created_by   text NOT NULL DEFAULT session_user,
    created_at   timestamptz NOT NULL DEFAULT now(),
    used_by      text,            -- e.g. "job attempt 41", "storyboard notes", "panel images task 3"
    used_at      timestamptz,
    CHECK ((used_by IS NULL) = (used_at IS NULL))
);
CREATE INDEX station_notes_open ON station_notes (episode_id, agent) WHERE used_at IS NULL;

-- Only the "used" columns change, once.
CREATE FUNCTION station_notes_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'station notes are kept; add a new note instead' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.used_at IS NOT NULL OR NEW.id <> OLD.id OR NEW.episode_id <> OLD.episode_id OR NEW.agent <> OLD.agent
       OR NEW.note <> OLD.note OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'a station note can only be marked used, once' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER station_notes_guard BEFORE UPDATE OR DELETE ON station_notes
    FOR EACH ROW EXECUTE FUNCTION station_notes_guard();

CREATE TABLE station_tasks (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind          text NOT NULL CHECK (kind IN ('panel_images')),
    episode_id    bigint NOT NULL REFERENCES episodes (id),
    args          jsonb NOT NULL DEFAULT '{}',
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    result        jsonb,
    error         text,
    est_cost_usd  numeric(10, 4) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    requested_by  text NOT NULL DEFAULT session_user,
    created_at    timestamptz NOT NULL DEFAULT now(),
    started_at    timestamptz,
    finished_at   timestamptz
);
CREATE INDEX station_tasks_queued ON station_tasks (created_at) WHERE status = 'queued';
-- One unfinished request of a kind per Short: pressing the button twice doesn't pay twice.
CREATE UNIQUE INDEX station_tasks_one_open ON station_tasks (episode_id, kind) WHERE status IN ('queued', 'running');

CREATE TABLE station_chats (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title       text NOT NULL,
    episode_id  bigint REFERENCES episodes (id),
    created_by  text NOT NULL DEFAULT session_user,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE station_chat_messages (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id       bigint NOT NULL REFERENCES station_chats (id),
    role          text NOT NULL CHECK (role IN ('user', 'assistant')),
    content       text NOT NULL CHECK (length(content) BETWEEN 1 AND 40000),
    model         text,
    est_cost_usd  numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX station_chat_messages_chat ON station_chat_messages (chat_id, id);
CREATE TRIGGER station_chat_messages_immutable BEFORE UPDATE OR DELETE ON station_chat_messages
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- The station connects with the editor's own login (OPERATOR_LOGIN): operators and editors write notes,
-- requests and chats; workers (including the render service) mark notes used and settle tasks.
GRANT INSERT ON station_notes, station_tasks, station_chats, station_chat_messages TO cs_operator, cs_editor;
-- The editor marks notes used when Run sends them as a storyboard rewrite request.
GRANT UPDATE (used_by, used_at) ON station_notes TO cs_worker, cs_operator, cs_editor;
GRANT UPDATE (status, result, error, est_cost_usd, started_at, finished_at) ON station_tasks TO cs_worker;
GRANT SELECT ON station_notes, station_tasks, station_chats, station_chat_messages TO cs_reader;
