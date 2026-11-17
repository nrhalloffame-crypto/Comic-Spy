-- Comic Spy core schema (Implementation Guide §3).
-- Applied by app/db.py inside one transaction together with its schema_migrations row.
-- Conventions:
--   * Status columns use CHECK constraints instead of enum types so they can evolve in later migrations.
--   * Revisions, renders, assets, reviews and the audit log are immutable once written.
--   * Approvals point at an exact render checksum and are invalidated, never edited.


-- ---------------------------------------------------------------------------
-- Shared helpers
-- ---------------------------------------------------------------------------

CREATE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows are immutable (table %)', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'integrity_constraint_violation';
END $$;

CREATE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

-- ---------------------------------------------------------------------------
-- Slate: publishers, source clips, episodes, holds
-- ---------------------------------------------------------------------------

CREATE TABLE publishers (
    name        text PRIMARY KEY,
    sort_order  smallint NOT NULL UNIQUE CHECK (sort_order > 0)
);

INSERT INTO publishers (name, sort_order) VALUES
    ('Marvel', 1), ('DC Comics', 2), ('Image Comics', 3), ('IDW Publishing', 4), ('Dark Horse Comics', 5);

CREATE TABLE source_clips (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clip_key    text NOT NULL UNIQUE,
    film        text NOT NULL,
    title       text NOT NULL,
    channel     text NOT NULL CHECK (channel IN ('Movieclips', 'Prime Video', 'Other')),
    url         text NOT NULL UNIQUE,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE episodes (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_code        text NOT NULL UNIQUE CHECK (episode_code ~ '^CS-[0-9]{3,}$'),
    slate_number        integer NOT NULL UNIQUE CHECK (slate_number > 0),
    round               smallint NOT NULL DEFAULT 1 CHECK (round > 0),
    publisher           text NOT NULL REFERENCES publishers (name),
    character           text NOT NULL,
    playlist_position   smallint NOT NULL CHECK (playlist_position > 0),
    source_clip_id      bigint NOT NULL REFERENCES source_clips (id),
    topic               text NOT NULL,
    moment_to_verify    text NOT NULL,
    comic_lead          text NOT NULL,
    format_id           text CHECK (format_id IN ('F01', 'F02', 'F03', 'F04', 'F05')),
    status              text NOT NULL DEFAULT 'slated' CHECK (status IN (
                            'slated', 'in_production', 'blocked', 'approved',
                            'scheduled', 'published', 'retired')),
    owner               text,
    -- current revision pointers; foreign keys are added once the target tables exist
    current_brief_revision_id       bigint,
    current_storyboard_revision_id  bigint,
    current_render_id               bigint,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (round, publisher, character, playlist_position)
);
CREATE TRIGGER episodes_touch BEFORE UPDATE ON episodes FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- A hold blocks assignment. Import creates holds but never resolves or recreates them,
-- so an operator decision (e.g. approving Prime Video) survives re-imports.
CREATE TABLE source_holds (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id   bigint NOT NULL REFERENCES episodes (id),
    reason       text NOT NULL,
    origin       text NOT NULL CHECK (origin IN ('slate_import', 'operator', 'research', 'editorial')),
    created_by   text NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    resolved_at  timestamptz,
    resolved_by  text,
    resolution   text,
    CHECK ((resolved_at IS NULL) = (resolved_by IS NULL)),
    CHECK (resolved_at IS NULL OR resolution IS NOT NULL)
);
CREATE UNIQUE INDEX source_holds_one_active ON source_holds (episode_id) WHERE resolved_at IS NULL;

CREATE TABLE slate_imports (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slate          text NOT NULL,
    file_sha256    char(64) NOT NULL,
    imported_by    text NOT NULL,
    imported_at    timestamptz NOT NULL DEFAULT now(),
    clips_inserted integer NOT NULL,
    episodes_inserted integer NOT NULL,
    episodes_updated  integer NOT NULL,
    episodes_unchanged integer NOT NULL,
    holds_created  integer NOT NULL,
    conflicts      jsonb NOT NULL DEFAULT '[]'
);

-- ---------------------------------------------------------------------------
-- Documents and immutable revisions (briefs, storyboards, shot lists, manifests)
-- ---------------------------------------------------------------------------

CREATE TABLE documents (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id  bigint NOT NULL REFERENCES episodes (id),
    kind        text NOT NULL CHECK (kind IN (
                    'research_brief', 'storyboard', 'asset_manifest',
                    'affiliate_package', 'episode_summary')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (episode_id, kind)
);

CREATE TABLE document_revisions (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id        bigint NOT NULL REFERENCES documents (id),
    revision           integer NOT NULL CHECK (revision > 0),
    schema_version     text NOT NULL,
    input_revision_id  bigint REFERENCES document_revisions (id),
    handoff_status     text NOT NULL CHECK (handoff_status IN (
                           'draft', 'verified', 'needs_research', 'needs_assets',
                           'ready_for_production', 'no_product_match', 'approved', 'rejected')),
    playbook_version   text,
    format_id          text CHECK (format_id IN ('F01', 'F02', 'F03', 'F04', 'F05')),
    content            jsonb NOT NULL,
    content_sha256     char(64) NOT NULL,
    created_by         text NOT NULL,
    job_attempt_id     bigint,
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, revision)
);
CREATE TRIGGER document_revisions_immutable BEFORE UPDATE OR DELETE ON document_revisions
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- Claims belong to the research-brief revision that verified them.
CREATE TABLE claims (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id           bigint NOT NULL REFERENCES episodes (id),
    brief_revision_id    bigint NOT NULL REFERENCES document_revisions (id),
    claim_key            text NOT NULL,
    statement            text NOT NULL,
    claim_kind           text NOT NULL CHECK (claim_kind IN ('observation', 'interpretation', 'thematic_parallel')),
    verification_status  text NOT NULL CHECK (verification_status IN (
                             'unverified', 'verified', 'needs_research', 'unsupported')),
    screen_title         text,
    screen_release       text,
    screen_locator       text,
    comic_title          text,
    comic_issue          text,
    comic_continuity     text,
    comic_locator        text,
    evidence             jsonb NOT NULL DEFAULT '[]',
    gap                  text,
    created_at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (brief_revision_id, claim_key),
    CHECK (verification_status <> 'verified' OR (screen_locator IS NOT NULL AND comic_locator IS NOT NULL)),
    CHECK (verification_status <> 'needs_research' OR gap IS NOT NULL)
);
CREATE TRIGGER claims_immutable BEFORE UPDATE OR DELETE ON claims
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- ---------------------------------------------------------------------------
-- Assets and clearance
-- ---------------------------------------------------------------------------

CREATE TABLE assets (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asset_key     text NOT NULL UNIQUE,
    episode_id    bigint REFERENCES episodes (id),          -- NULL for shared assets such as Kristen references
    kind          text NOT NULL CHECK (kind IN (
                      'kristen_reference', 'illustration', 'thumbnail_art', 'narration', 'temp_narration',
                      'music', 'captions', 'preview', 'render', 'evidence_frame', 'graphic', 'other')),
    object_key    text NOT NULL UNIQUE,
    sha256        char(64) NOT NULL,
    content_type  text NOT NULL,
    byte_size     bigint NOT NULL CHECK (byte_size >= 0),
    provenance    jsonb NOT NULL,
    created_by    text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER assets_immutable BEFORE UPDATE OR DELETE ON assets
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- Clearance decisions are appended; the latest row per asset and use is current.
CREATE TABLE asset_clearances (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asset_id      bigint NOT NULL REFERENCES assets (id),
    intended_use  text NOT NULL CHECK (intended_use IN ('research', 'production', 'release')),
    status        text NOT NULL CHECK (status IN ('pending', 'cleared', 'rejected', 'research_only')),
    reference     text,
    decided_by    text NOT NULL,
    decided_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'cleared' OR reference IS NOT NULL)
);
CREATE INDEX asset_clearances_current ON asset_clearances (asset_id, intended_use, decided_at DESC);

-- ---------------------------------------------------------------------------
-- Jobs, leases and attempts
-- ---------------------------------------------------------------------------

CREATE TABLE jobs (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    stage              text NOT NULL CHECK (stage IN (
                           'research', 'script', 'animatic', 'editorial_animatic', 'render',
                           'editorial_final', 'publish', 'merchandising', 'reporting', 'memory')),
    episode_id         bigint NOT NULL REFERENCES episodes (id),
    input_revision_id  bigint REFERENCES document_revisions (id),
    status             text NOT NULL DEFAULT 'queued' CHECK (status IN (
                           'queued', 'claimed', 'retry_wait', 'succeeded',
                           'blocked', 'exhausted', 'cancelled')),
    attempt_count      integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts       integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    lease_token        uuid,
    lease_owner        text,
    lease_expires_at   timestamptz,
    retry_at           timestamptz,
    failure_reason     text,
    blocked_owner      text CHECK (blocked_owner IN (
                           'lead', 'research', 'script', 'production', 'editorial',
                           'publishing', 'merchandising', 'editor', 'channel_owner', 'operator')),
    blocked_detail     text,
    worker_version     text,
    output_revision_id bigint REFERENCES document_revisions (id),
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    finished_at        timestamptz,
    -- one job per stage, episode and exact input revision
    CONSTRAINT jobs_unique_input UNIQUE NULLS NOT DISTINCT (stage, episode_id, input_revision_id),
    CHECK (status <> 'claimed' OR (lease_token IS NOT NULL AND lease_expires_at IS NOT NULL AND lease_owner IS NOT NULL)),
    CHECK (status = 'claimed' OR lease_token IS NULL),
    CHECK (status <> 'blocked' OR (blocked_owner IS NOT NULL AND blocked_detail IS NOT NULL)),
    CHECK (status <> 'retry_wait' OR retry_at IS NOT NULL),
    CHECK (attempt_count <= max_attempts)
);
CREATE TRIGGER jobs_touch BEFORE UPDATE ON jobs FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
CREATE INDEX jobs_claimable ON jobs (stage, created_at) WHERE status IN ('queued', 'retry_wait');
CREATE INDEX jobs_leases ON jobs (lease_expires_at) WHERE status = 'claimed';

CREATE TABLE job_attempts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id          bigint NOT NULL REFERENCES jobs (id),
    attempt_no      integer NOT NULL CHECK (attempt_no > 0),
    claim_token     uuid NOT NULL UNIQUE,
    worker_id       text NOT NULL,
    worker_version  text NOT NULL,
    input_revision_id bigint REFERENCES document_revisions (id),
    started_at      timestamptz NOT NULL DEFAULT now(),
    heartbeat_at    timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    outcome         text NOT NULL DEFAULT 'running' CHECK (outcome IN (
                        'running', 'succeeded', 'failed', 'blocked', 'lease_lost')),
    error           text,
    log             jsonb NOT NULL DEFAULT '[]',
    output_keys     jsonb NOT NULL DEFAULT '[]',
    duration_ms     integer,
    provider_calls  integer NOT NULL DEFAULT 0,
    est_cost_usd    numeric(10, 4) NOT NULL DEFAULT 0,
    UNIQUE (job_id, attempt_no)
);

ALTER TABLE document_revisions
    ADD CONSTRAINT document_revisions_attempt_fk FOREIGN KEY (job_attempt_id) REFERENCES job_attempts (id);

-- ---------------------------------------------------------------------------
-- Renders, reviews, approvals
-- ---------------------------------------------------------------------------

CREATE TABLE renders (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id              bigint NOT NULL REFERENCES episodes (id),
    kind                    text NOT NULL CHECK (kind IN ('animatic', 'final')),
    storyboard_revision_id  bigint NOT NULL REFERENCES document_revisions (id),
    manifest_revision_id    bigint REFERENCES document_revisions (id),
    renderer_image          text NOT NULL,
    ffmpeg_build            text NOT NULL,
    settings                jsonb NOT NULL,
    media_asset_id          bigint NOT NULL REFERENCES assets (id),
    captions_asset_id       bigint REFERENCES assets (id),
    sha256                  char(64) NOT NULL,
    checks                  jsonb NOT NULL,
    job_attempt_id          bigint REFERENCES job_attempts (id),
    created_at              timestamptz NOT NULL DEFAULT now(),
    CHECK (kind <> 'final' OR (captions_asset_id IS NOT NULL AND manifest_revision_id IS NOT NULL))
);
CREATE TRIGGER renders_immutable BEFORE UPDATE OR DELETE ON renders
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE reviews (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    render_id        bigint NOT NULL REFERENCES renders (id),
    stage            text NOT NULL CHECK (stage IN ('animatic', 'final')),
    decision         text NOT NULL CHECK (decision IN ('pass', 'revise', 'hold')),
    reviewer         text NOT NULL,
    reviewer_kind    text NOT NULL CHECK (reviewer_kind IN ('agent', 'human')),
    format_id        text CHECK (format_id IN ('F01', 'F02', 'F03', 'F04', 'F05')),
    beat_id          text,
    start_ms         integer CHECK (start_ms >= 0),
    end_ms           integer,
    defect           text,
    evidence         text,
    next_owner       text CHECK (next_owner IN (
                         'lead', 'research', 'script', 'production', 'editorial',
                         'publishing', 'merchandising', 'editor')),
    required_change  text,
    release_checks   jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    CHECK (end_ms IS NULL OR start_ms IS NULL OR end_ms >= start_ms),
    CHECK (decision = 'pass' OR (next_owner IS NOT NULL AND defect IS NOT NULL AND required_change IS NOT NULL)),
    CHECK (decision = 'pass' OR beat_id IS NOT NULL OR start_ms IS NOT NULL)
);
CREATE TRIGGER reviews_immutable BEFORE UPDATE OR DELETE ON reviews
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE approvals (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id          bigint NOT NULL REFERENCES episodes (id),
    render_id           bigint NOT NULL REFERENCES renders (id),
    render_sha256       char(64) NOT NULL,
    kind                text NOT NULL CHECK (kind IN ('animatic', 'final_release')),
    approver_identity   text NOT NULL,
    approved_at         timestamptz NOT NULL DEFAULT now(),
    invalidated_at      timestamptz,
    invalidated_reason  text,
    CHECK ((invalidated_at IS NULL) = (invalidated_reason IS NULL))
);
CREATE UNIQUE INDEX approvals_one_active ON approvals (episode_id, kind) WHERE invalidated_at IS NULL;

-- An approval must name the checksum of the render it approves, for the same episode.
CREATE FUNCTION approvals_match_render() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r renders%ROWTYPE;
BEGIN
    SELECT * INTO r FROM renders WHERE id = NEW.render_id;
    IF r.sha256 <> NEW.render_sha256 THEN
        RAISE EXCEPTION 'approval checksum % does not match render % checksum %', NEW.render_sha256, r.id, r.sha256
            USING ERRCODE = 'check_violation';
    END IF;
    IF r.episode_id <> NEW.episode_id THEN
        RAISE EXCEPTION 'render % belongs to a different episode', r.id USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.kind = 'final_release' AND r.kind <> 'final' THEN
        RAISE EXCEPTION 'final_release approval requires a final render' USING ERRCODE = 'check_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.render_id, NEW.render_sha256, NEW.approver_identity, NEW.kind, NEW.approved_at)
                         IS DISTINCT FROM (OLD.render_id, OLD.render_sha256, OLD.approver_identity, OLD.kind, OLD.approved_at) THEN
        RAISE EXCEPTION 'approvals can only be invalidated, not edited' USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER approvals_check BEFORE INSERT OR UPDATE ON approvals
    FOR EACH ROW EXECUTE FUNCTION approvals_match_render();

ALTER TABLE episodes
    ADD CONSTRAINT episodes_brief_fk FOREIGN KEY (current_brief_revision_id) REFERENCES document_revisions (id),
    ADD CONSTRAINT episodes_storyboard_fk FOREIGN KEY (current_storyboard_revision_id) REFERENCES document_revisions (id),
    ADD CONSTRAINT episodes_render_fk FOREIGN KEY (current_render_id) REFERENCES renders (id);

-- ---------------------------------------------------------------------------
-- Merchandising, releases and metrics
-- ---------------------------------------------------------------------------

CREATE TABLE affiliate_packages (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id        bigint NOT NULL REFERENCES episodes (id),
    revision          integer NOT NULL CHECK (revision > 0),
    placement         text NOT NULL CHECK (placement IN ('in_short', 'shop_only', 'none')),
    product_name      text,
    variant           text,
    marketplace       text,
    asin              text CHECK (asin ~ '^[A-Z0-9]{10}$'),
    fit_reason        text,
    tracked_link      text,
    destination_url   text,
    click_path        text,
    wording           text,
    disclosure        text,
    beat_id           text,
    no_match_reason   text,
    status            text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'rejected', 'replaced')),
    decided_by        text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (episode_id, revision),
    CHECK (placement <> 'none' OR no_match_reason IS NOT NULL),
    CHECK (placement = 'none' OR (asin IS NOT NULL AND tracked_link IS NOT NULL AND disclosure IS NOT NULL
                                  AND destination_url IS NOT NULL AND fit_reason IS NOT NULL)),
    CHECK (placement <> 'in_short' OR (wording IS NOT NULL AND beat_id IS NOT NULL))
);

CREATE TABLE releases (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    episode_id           bigint NOT NULL REFERENCES episodes (id),
    channel_id           text NOT NULL,
    approval_id          bigint NOT NULL REFERENCES approvals (id),
    render_sha256        char(64) NOT NULL,
    metadata_snapshot    jsonb NOT NULL,
    format_id            text CHECK (format_id IN ('F01', 'F02', 'F03', 'F04', 'F05')),
    tested_change        text NOT NULL DEFAULT 'none',
    upload_session_ref   text,          -- reference to the secret-store entry, never the raw session URL
    youtube_video_id     text UNIQUE,
    slot_at              timestamptz,
    slot_timezone        text,
    actual_published_at  timestamptz,
    live_url             text,
    status               text NOT NULL DEFAULT 'planned' CHECK (status IN (
                             'planned', 'uploading', 'ambiguous', 'uploaded_private',
                             'scheduled', 'published', 'failed', 'withdrawn')),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    -- one intended release per episode and channel
    UNIQUE (episode_id, channel_id),
    CHECK (status NOT IN ('uploaded_private', 'scheduled', 'published') OR youtube_video_id IS NOT NULL),
    CHECK (status <> 'scheduled' OR (slot_at IS NOT NULL AND slot_timezone IS NOT NULL)),
    CHECK (status <> 'published' OR actual_published_at IS NOT NULL)
);
CREATE TRIGGER releases_touch BEFORE UPDATE ON releases FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

CREATE TABLE metric_windows (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    release_id     bigint NOT NULL REFERENCES releases (id),
    window_start   timestamptz NOT NULL,
    window_end     timestamptz NOT NULL,
    convention     text NOT NULL,       -- e.g. 'first 7 days after public release, America/New_York'
    source         text NOT NULL CHECK (source IN ('youtube_analytics_api', 'youtube_studio', 'associates_report')),
    metrics        jsonb NOT NULL,
    unavailable    text[] NOT NULL DEFAULT '{}',
    fetched_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (window_end > window_start),
    UNIQUE (release_id, window_start, window_end, source)
);

-- ---------------------------------------------------------------------------
-- Scheduler controls and audit
-- ---------------------------------------------------------------------------

CREATE TABLE scheduler_state (
    id                         smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    scheduling_enabled         boolean NOT NULL DEFAULT false,   -- private-upload scheduling of approved Shorts
    automatic_publish_enabled  boolean NOT NULL DEFAULT false,   -- stays off until an explicit decision
    paused                     boolean NOT NULL DEFAULT false,
    changed_by                 text NOT NULL DEFAULT 'migration',
    changed_at                 timestamptz NOT NULL DEFAULT now(),
    heartbeat_at               timestamptz
);
INSERT INTO scheduler_state DEFAULT VALUES;

CREATE TABLE audit_log (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at         timestamptz NOT NULL DEFAULT now(),
    actor      text NOT NULL,
    action     text NOT NULL,
    entity     text NOT NULL,
    entity_id  text,
    detail     jsonb NOT NULL DEFAULT '{}'
);
CREATE TRIGGER audit_log_immutable BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- ---------------------------------------------------------------------------
-- Views
-- ---------------------------------------------------------------------------

-- Next topics the lead can assign: playlist order within publisher order, skipping held
-- topics so slots are filled from the approved backlog (Business Plan §4).
CREATE VIEW eligible_episodes AS
SELECT e.*, p.sort_order AS publisher_order,
       row_number() OVER (ORDER BY e.round, p.sort_order, e.slate_number) AS queue_position
FROM episodes e
JOIN publishers p ON p.name = e.publisher
WHERE e.status = 'slated'
  AND NOT EXISTS (SELECT 1 FROM source_holds h WHERE h.episode_id = e.id AND h.resolved_at IS NULL);

CREATE VIEW blocked_jobs AS
SELECT j.id AS job_id, e.episode_code, j.stage, j.blocked_owner, j.blocked_detail, j.updated_at
FROM jobs j JOIN episodes e ON e.id = j.episode_id
WHERE j.status IN ('blocked', 'exhausted');

