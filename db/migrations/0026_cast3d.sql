-- 0026 · 3D cast approvals (docs/3D_PIPELINE.md, Phase 2b).
--
-- Each recurring character's 3D model (assets3d/cast/<slug>.glb, built by blender/build_cast.py) is approved by
-- the owner in the station's Approvals tab, by its exact SHA-256. A Short may only use a model whose current
-- file matches an approved fingerprint (app/control/cast3d.py), so a rebuilt or edited model can't slip into a
-- video unapproved. Decisions are never edited or deleted: a new decision supersedes the old one.

CREATE TABLE cast3d_decisions (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug        text NOT NULL CHECK (slug ~ '^[a-z][a-z0-9_]{1,40}$'),
    sha256      text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    decision    text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    note        text CHECK (note IS NULL OR length(btrim(note)) BETWEEN 1 AND 2000),
    decided_by  text NOT NULL DEFAULT session_user,
    decided_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (decision = 'approved' OR note IS NOT NULL)   -- a rejection says what to change
);
CREATE INDEX cast3d_decisions_latest ON cast3d_decisions (slug, id DESC);
CREATE TRIGGER cast3d_decisions_immutable BEFORE UPDATE OR DELETE ON cast3d_decisions
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- The station connects with the owner's own login (operator + editor); everyone who reads can check approvals.
GRANT INSERT ON cast3d_decisions TO cs_operator, cs_editor;
GRANT SELECT ON cast3d_decisions TO cs_reader;
