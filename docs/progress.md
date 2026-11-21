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
- ✅ **2.5 Record the local build.** The README documents startup, shutdown, local configuration and the migration version (0004).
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
Fixture versions of every stage exist. Provider keys are in place on the owner's Mac: Claude, Firecrawl and Gemini (AI Studio, now the fallback). Images go through Vertex AI on the Google Cloud credit: project, $70/month enforced spend cap, service account and key are in place (2026-11-20). Voice Studio and Kristen's voice are still to do.
- 🟡 **4.1 Worker contracts, Agent 1 · Research (live):** Firecrawl search and Claude draft a research_brief/1 with quoted findings, candidate locators, failed searches and clearance needs; the editor confirms each claim first-hand (`comic-spy research confirm`), then the brief is verified and Script and Merchandising are queued. Episodes carry their own live flag (migration 0006). First real run: `scripts/research_live.sh CS-001 --fresh`.
- 🟡 **Reference study:** Gemini on Vertex AI studies the five inspiration Shorts; editor-approved moments and style guides feed Agent 2 (`scripts/reference_study.sh`, migration 0008).
- 🟡 **Agent 2 · Script (live):** storyboard/1 from verified claims + Playbook + approved references, checked in code with one repair pass (`comic-spy storyboard show`).
- ⬜, image adapter (Vertex AI) with spend guard, voice adapter (Voice Studio), live render, Agent 4 · Editorial.

## 5 · Publishing and memory 🟡
- 🟡 5.1–5.3 Checks are enforced before upload, the session reference is saved before sending, scheduling starts disabled and can be paused. Real uploads are Milestone 4.
- 🟡 5.4 Vault episode summaries. GBrain is Milestone 4.
- 🟡 5.5 Reporting windows are stored (fixture). YouTube Analytics is Milestone 4.

## 6 · Operations 🟡
- 🟡 Health checks, scheduler heartbeat and audit log are in place. Local targets (6.1), alerts, backup and restore, and rollback are not started.

## 7 · Sequence and validate
- Milestone 1 · Foundation ✅
- Milestone 2 · Queue and contracts ✅: two workers, one stopped mid-job, the other recovers it, exactly one output is accepted, and blocked work names its owner.
- Milestones 3–5 ⬜
