# Progress against the Implementation Guide

Each numbered step from `docs/plan/implementation_guide.md` (the local-pilot version of 2026-11-18). ✅ done · 🟡 partly done · ⬜ not started

## 1 · Pilot architecture ✅
- ✅ **1.1 Run the pilot locally.** Docker Compose on one computer: local PostgreSQL and an S3-compatible storage emulator on persistent volumes, plus a scheduler, workers, FFmpeg in the render worker, and the CLI. Previews open via localhost or local files. See [decision 0001](decisions/0001-pilot-dependencies.md).
- ✅ **1.2 Connect the local services.** The CLI talks to the scheduler and PostgreSQL. Fixture responses are used for the first run, and provider credentials are only needed for live integrations. YouTube scheduling is disabled, and the smoke test produces a simulated release record.
- ✅ **1.3 Trace an episode.** `scripts/trace_fixture.sh`, and the `compose-trace` CI job.
- ✅ **Completion check:** a fixture can be traced across the database, worker logs and local media, with checksums re-verified.
- Beyond the guide: separate per-person and per-service database logins (migration 0004), and render CPU, memory and scratch-disk limits.

## 2 · Local repository and setup ✅
- ✅ **2.1 Repository structure.** The guide's layout, with `requirements.lock` pinning every runtime dependency (images install exactly these) and startup, migration and fixture commands in the README.
- ✅ **2.2 Start the local services.** `docker compose up -d` starts PostgreSQL and storage on named volumes, migrations, the scheduler and the workers. Publishing is disabled because the publisher only runs with `--profile publish`. The CLI reaches the services on localhost.
- ✅ **2.3 Initialize the pilot data.** `comic-spy seed` loads:
  - the slate (fixture episodes)
  - Kristen references with rights (clearance) records
  - the synthetic test narration
  - five mock provider responses

  `comic-spy trace start CS-001` queues one fixture episode.
- ✅ **2.4 Verify the build locally.** `scripts/verify_local.sh` runs the contract and PostgreSQL tests on the local stack, then renders the fixture preview into `build/fixture/` and opens it on macOS.
- ✅ **2.5 Record the local build.** The README documents startup, shutdown, local configuration and the migration version (now 0014).
- ✅ **Completion check:** a fresh checkout starts the stack, applies migrations and renders the fixture preview (CI `verify-local` and `compose-trace` jobs).

## 3 · Data and job contracts ✅
- ✅ 3.1 Tables and idempotent slate import with holds preserved
- ✅ 3.2 Atomic claims with expiring, renewable leases and claim-token checks
- ✅ 3.3 Outputs and the next stage are committed in one transaction. `comic-spy storage gc` lists, and with `--apply` deletes, episode objects no record refers to after the retention period (default 7 days).
- ✅ 3.4 Capped exponential backoff, blockers routed to owners, operator retry by job ID
- ✅ 3.5 Approvals are invalidated automatically (migration 0005) when:
  - the research brief, storyboard or current cut changes
  - an asset in the approved cut loses clearance
  - release copy changes without a new approval

  Re-approval reuses the release record. `comic-spy approvals` shows why an approval was invalidated.
- ✅ **Completion check:** lease recovery and single-output acceptance are tested in SQL (`tests/sql/test_queue.sql`) and with real workers (`tests/integration/test_queue_recovery.py`).

## 4 · Agents and media 🟡 (Milestone 3)
Fixture versions of every stage exist. Provider keys are in place on the owner's Mac: Claude and Gemini (AI Studio, now the fallback). Images and voice go through the Google Cloud project on its credit: $70/month enforced Vertex AI spend cap, service account and key are in place (2026-11-20). Voice moved from local Voice Studio to Gemini-TTS (2026-11-21).
- 🟡 **4.1 Worker contracts, Agent 1 · Research (live):** approved sites only (Grand Comics Database, Wikipedia, Wikidata, Open Library, TVmaze, through their APIs) and Claude draft a research_brief/1 with quoted findings, candidate locators, failed searches and clearance needs; the editor confirms each claim first-hand (`comic-spy research confirm`), then the brief is verified and Script and Merchandising are queued. Episodes carry their own live flag (migration 0006). The comic side may be verified from two approved sources (migration 0007). CS-001 brief revision 4 is verified.
- 🟡 **Reference study:** Gemini on Vertex AI studies the five inspiration Shorts; editor-approved moments and style guides feed Agent 2 (`scripts/reference_study.sh`, migration 0008).
- 🟡 **Agent 2 · Script (live):** storyboard/1 from verified claims + Playbook + approved references, checked in code with one repair pass (`comic-spy storyboard show`); the editor can send it back with notes (`storyboard revise`, migration 0009). CS-001 storyboard revision 3 (exact editor edits, migration 0012) is ready for production.
- 🟡 **Agent 3 · Panel illustrations:** Gemini 3.1 Flash Image on Vertex AI draws the five panels with Kristen's references, a spend guard and per-panel attempt cap; the editor approves or rejects each image (`scripts/panel_images.sh`, migration 0010).
- 🟡 **Kristen's voice:** Gemini-TTS on Vertex AI, voice samples to pick from, spend guard (`scripts/voice_samples.sh`, migration 0011).
- 🟡 **Agent 3 · Live animatic:** narration per beat in Kristen's voice, timing, Gemini-placed arrows and circles, labels and captions, FFmpeg render (`scripts/animatic.sh`).
- 🟡 **Final cut and Agent 4:** animatic approval clears narration, final render with captions file and manifest, Gemini watches the cut against storyboard, claims and rubric (`scripts/final_cut.sh`, migration 0013).
- 🟡 **Private YouTube upload:** one-time sign-in (`scripts/youtube_connect.sh`), approval by checksum, resumable private upload that reconciles instead of re-uploading (`scripts/release_private.sh`).

- 🟡 **Production Station (web app):** `scripts/station.sh` serves nine tabs at http://localhost:8800: one per agent
  (steps, live log, output, jobs and retry, notes for the next run), Claude chat (read and advise), Approvals and
  History; spend meter and cost confirmation on paid actions (migration 0024). First use on the owner's Mac pending.

## Animation course (docs/plan/animation_course.md)
- ✅ Plan approved; ✅ Gate 1 catalogue approved (189 videos)
- ✅ Phase 2 notes: all 189 videos (#120 re-watched 2026-11-22)
- 🟡 Phase 3: M3 Animation cards drafted for Gate 2 review; M1, M2, M4–M6 to come
- 🟡 Phase 4: practice runs built (`scripts/course_practice.sh`), R1/R2 motion behind a plan; first CS-001 run pending
- 🟡 Kristen walks through P2-P4 (Veo reference-to-video, migration 0020) built; first CS-001 run pending.
  Module 7 watched (7 lessons; #190 retired, Gemini never saw it); 10 cards C-M7-01..10 drafted for Gate 2;
  practice with `scripts/course_practice.sh CS-001 M7` (M3 + M7 cards). Kristen walks as a cut-out from the owner's
  20-pose reference set (Veo warped her); Veo off by default.
- ⬜ Phase 5 exam (Gate 3) · ⬜ graduation

## 5 · Publishing and memory 🟡
- 🟡 5.1–5.3 Checks are enforced before upload, the session reference is saved before sending, scheduling starts disabled and can be paused. Real uploads are Milestone 4.
- 🟡 5.4 Vault episode summaries now include every agent's work summary. Knowledge store (in PostgreSQL instead of
  GBrain, migration 0017) built: briefings, rule reports, lessons. First live sync pending.
- 🟡 5.5 Reporting windows are stored (fixture). YouTube Analytics is Milestone 4.

## 6 · Operations 🟡
- 🟡 Health checks, scheduler heartbeat and audit log are in place. Local targets (6.1), alerts, backup and restore, and rollback are not started.

## 7 · Sequence and validate
- ✅ **Milestone 1 · Foundation:** clean checkout, Compose, migrations, fixture import, storage access.
- ✅ **Milestone 2 · Queue and contracts:** two workers, one stopped mid-job, the other recovers it, exactly one output
  is accepted, and blocked work names its owner.
- 🟡 **Milestone 3 · Real media pipeline (Short 001):**
  - ✅ 7.1 evidence verified (brief revision 4)
  - ✅ storyboard, rough animatic (approved), final render, Agent 4 pass
  - ⬜ human release approval of the final checksum (needs the YouTube channel connected)
  - ⬜ 7.3 failure drills on Short 001: missing claim, corrupt render input, checksum mismatch (covered by tests;
    not yet rehearsed on the live stack)
- 🟡 **Milestone 4 · Release and memory:**
  - 🟡 private upload built (resumable, reconciles a lost acknowledgement to one video ID in tests); first real upload pending
  - ✅ scheduling pause exists; ⬜ exercise it on the live stack
  - ⬜ YouTube Analytics reports attached to their windows
  - 🟡 retrieve a reviewed lesson in a fresh session: passes in tests (stacked-panels case); ⬜ first live sync and a
    lesson approved from a real Short
  - ⬜ merchandising (Associates) live
- ⬜ **Milestone 5 · Production readiness:** backup restore, rollback rehearsal, second episode (CS-002), sign-off.
- 🟡 **Bright-kit additions (2026-12-02, from the developer's repo, with permission):** comic effects layer for
  stop-motion (bursts, action/focus lines, impact frame, print finish, 12 fps camera; per-panel `fx:` in pose files),
  final-cut QC (`scripts/qc.sh`: length, loudness -14 LUFS, brightness, caption band, narration re-heard by Gemini),
  bursts kept off the captions, P3 label moved below the badge, and packaging cards PK-08..PK-12 (loop endings,
  title-shape rotation, hype words, first line confirms the title, search terms first in the description) approved
  by the owner (2026-12-02); titles of hand uploads go in `data/packaging/posted.yaml`.
- ✅ Packaging cards PK-01..07 approved (2026-11-24): titles and opening/reveal frames; the editor picks the
  YouTube title at release (`scripts/release_private.sh CODE RENDER SHA "title"`). CS-001 title chosen:
  "Flash has bullied Peter since 1962".
