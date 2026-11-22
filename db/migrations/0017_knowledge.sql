-- 0017 · Production knowledge: briefings, lessons, work summaries (owner's request, 2026-11-22)
--
-- Every agent starts a job with a briefing searched from this store, must report what it did with each
-- rule it was given, and must hand in a work summary when it finishes.
--
--   knowledge_chunks   searchable passages (playbook, plan docs, approved lessons, episode summaries,
--                      editor notes and defects, past work summaries). A rebuildable index: `cs knowledge
--                      sync` replaces a source's passages when its text changes. is_rule marks what agents
--                      must follow (playbook, docs, approved lessons); the rest is context.
--   knowledge_queries  the stored meaning-search vector for each episode and agent stage, made during
--                      sync in the render service (the only holder of the Vertex key), so production
--                      workers can search by meaning without the key.
--   lessons            proposed lessons (from work summaries or typed by an editor). Permanent.
--   lesson_decisions   the editor's approve / reject / retire, with the approved wording. Append-only;
--                      only approved lessons are indexed and briefed.
--   job_summaries      one summary per finished job attempt, written by the agent (or by code for
--                      the non-AI stages), with its rule report. Permanent.
--   knowledge_uses     which passages each job was briefed with. Permanent.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE knowledge_chunks (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_kind   text NOT NULL CHECK (source_kind IN ('playbook', 'doc', 'lesson', 'episode', 'editor_note',
                                                       'work_summary')),
    source_key    text NOT NULL,            -- file path, lesson ref (L-0007) or episode code
    ref           text NOT NULL UNIQUE,     -- stable ID an agent cites, e.g. playbook:choose-the-format
    heading       text NOT NULL DEFAULT '',
    body          text NOT NULL CHECK (length(btrim(body)) > 0),
    stages        text[] NOT NULL DEFAULT '{}',   -- empty = every stage
    episode_id    bigint REFERENCES episodes (id),
    is_rule       boolean NOT NULL,
    source_sha256 text NOT NULL,
    embed_model   text,
    embedding     vector(768),
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || body)) STORED,
    synced_at     timestamptz NOT NULL DEFAULT now(),
    CHECK ((embedding IS NULL) = (embed_model IS NULL))
);
CREATE INDEX knowledge_chunks_source ON knowledge_chunks (source_kind, source_key);
CREATE INDEX knowledge_chunks_tsv ON knowledge_chunks USING gin (tsv);
-- No approximate (HNSW) index: a few thousand passages at most, so exact cosine search is fast and never
-- misses a passage that a filter would have hidden from an approximate index.

CREATE TABLE knowledge_queries (
    episode_id   bigint NOT NULL REFERENCES episodes (id),
    stage        text NOT NULL,
    query_text   text NOT NULL,
    query_sha256 text NOT NULL,
    embed_model  text NOT NULL,
    embedding    vector(768) NOT NULL,
    synced_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (episode_id, stage)
);

CREATE TABLE lessons (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    text              text NOT NULL CHECK (length(btrim(text)) >= 10),
    stages            text[] NOT NULL DEFAULT '{}',
    evidence          text,
    episode_id        bigint REFERENCES episodes (id),
    job_attempt_id    bigint REFERENCES job_attempts (id),
    proposed_by       text NOT NULL DEFAULT session_user,
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX lessons_one_per_attempt ON lessons (job_attempt_id) WHERE job_attempt_id IS NOT NULL;
CREATE TRIGGER lessons_immutable BEFORE UPDATE OR DELETE ON lessons
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE lesson_decisions (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    lesson_id   bigint NOT NULL REFERENCES lessons (id),
    decision    text NOT NULL CHECK (decision IN ('approved', 'rejected', 'retired')),
    final_text  text,
    stages      text[],
    note        text,
    decided_by  text NOT NULL DEFAULT session_user,
    decided_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (decision <> 'approved' OR length(btrim(coalesce(final_text, ''))) >= 10),
    CHECK (decision = 'approved' OR note IS NOT NULL)
);
CREATE TRIGGER lesson_decisions_immutable BEFORE UPDATE OR DELETE ON lesson_decisions
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION lesson_decision_check() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF NOT pg_has_role(session_user, 'cs_editor', 'MEMBER') THEN
        RAISE EXCEPTION 'login % is not an editor; lesson decisions need the cs_editor role', session_user
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    NEW.decided_by := session_user;
    NEW.decided_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER lesson_decision_check BEFORE INSERT ON lesson_decisions
    FOR EACH ROW EXECUTE FUNCTION lesson_decision_check();

-- Each lesson with its newest decision (draft when there is none).
CREATE VIEW current_lessons AS
SELECT l.id, 'L-' || lpad(l.id::text, 4, '0') AS ref,
       coalesce(d.decision, 'draft') AS status,
       CASE WHEN d.decision = 'approved' THEN d.final_text ELSE l.text END AS text,
       coalesce(d.stages, l.stages) AS stages,
       l.text AS proposed_text, l.evidence, l.episode_id, l.job_attempt_id, l.proposed_by, l.created_at,
       d.decided_by, d.decided_at, d.note
FROM lessons l
LEFT JOIN LATERAL (SELECT * FROM lesson_decisions x WHERE x.lesson_id = l.id ORDER BY x.id DESC LIMIT 1) d
       ON true;

CREATE TABLE job_summaries (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_attempt_id   bigint NOT NULL UNIQUE REFERENCES job_attempts (id),
    episode_id       bigint NOT NULL REFERENCES episodes (id),
    stage            text NOT NULL,
    outcome          text NOT NULL CHECK (outcome IN ('succeeded', 'blocked')),
    author           text NOT NULL CHECK (author IN ('agent', 'code')),
    what_i_did       text NOT NULL CHECK (length(btrim(what_i_did)) > 0),
    key_decisions    jsonb NOT NULL DEFAULT '[]',
    problems_fixes   jsonb NOT NULL DEFAULT '[]',
    rules            jsonb NOT NULL DEFAULT '[]',   -- [{"id", "status": applied|not_relevant, "note"}]
    lesson_proposed  text,
    open_issues      jsonb NOT NULL DEFAULT '[]',
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX job_summaries_episode ON job_summaries (episode_id, id);
CREATE TRIGGER job_summaries_immutable BEFORE UPDATE OR DELETE ON job_summaries
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE knowledge_uses (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_attempt_id  bigint NOT NULL REFERENCES job_attempts (id),
    ref             text NOT NULL,
    is_rule         boolean NOT NULL,
    rank            int NOT NULL,
    search          text NOT NULL CHECK (search IN ('hybrid', 'keyword', 'none')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_attempt_id, ref)
);
CREATE TRIGGER knowledge_uses_immutable BEFORE UPDATE OR DELETE ON knowledge_uses
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- Workers record summaries, proposed lessons and what they were briefed with; the index is rebuilt by
-- the operator's sync. Editors add lessons by hand and decide on them.
GRANT INSERT ON job_summaries, knowledge_uses, lessons TO cs_worker, cs_publisher;
GRANT INSERT ON lessons, lesson_decisions TO cs_editor;
GRANT INSERT, UPDATE, DELETE ON knowledge_chunks, knowledge_queries TO cs_operator, cs_editor;
GRANT SELECT ON knowledge_chunks, knowledge_queries, lessons, lesson_decisions, current_lessons, job_summaries,
                knowledge_uses TO cs_reader;
