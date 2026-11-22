-- 0019 · Animation course, Phase 4: practice runs (docs/plan/animation_course.md)
--
-- One row per step of a practice run on an episode, for one module: Agent 2's motion plan (with its card
-- report), Agent 3's preview render, Agent 4's grade. Permanent, with cost. Practice never touches the
-- episode's real renders, reviews or approvals.
CREATE TABLE course_practice (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id    bigint NOT NULL REFERENCES episodes (id),
    module        text NOT NULL CHECK (module IN ('M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'exam')),
    step          text NOT NULL CHECK (step IN ('plan', 'render', 'grade')),
    attempt       int NOT NULL CHECK (attempt >= 1),
    content       jsonb NOT NULL,
    model         text,
    est_cost_usd  numeric(10, 6) NOT NULL DEFAULT 0 CHECK (est_cost_usd >= 0),
    created_by    text NOT NULL DEFAULT session_user,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX course_practice_episode ON course_practice (episode_id, module, id DESC);
CREATE TRIGGER course_practice_immutable BEFORE UPDATE OR DELETE ON course_practice
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

GRANT INSERT ON course_practice TO cs_worker;
GRANT SELECT ON course_practice TO cs_reader;
