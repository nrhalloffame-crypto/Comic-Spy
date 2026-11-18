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

## 3 · Data and job contracts 🟡
- ✅ 3.1 Tables and idempotent slate import with holds preserved
- ✅ 3.2 Atomic claims with expiring, renewable leases and claim-token checks
- 🟡 3.3 Outputs and the next stage are committed in one transaction. Cleanup of unreferenced objects is still to do.
- ✅ 3.4 Capped exponential backoff, blockers routed to owners, operator retry by job ID
- ⬜ 3.5 Approval invalidation when claims, cuts, assets or copy change (the schema supports it)

## 4 · Agents and media ⬜ (Milestone 3)
Fixture versions of every stage exist. The real agents need the provider accounts from decision 0001.

## 5 · Publishing and memory 🟡
- 🟡 5.1–5.3 Checks are enforced before upload, the session reference is saved before sending, scheduling starts disabled and can be paused. Real uploads are Milestone 4.
- 🟡 5.4 Vault episode summaries. GBrain is Milestone 4.
- 🟡 5.5 Reporting windows are stored (fixture). YouTube Analytics is Milestone 4.

## 6 · Operations 🟡
- 🟡 Health checks, scheduler heartbeat and audit log are in place. Local targets (6.1), alerts, backup and restore, and rollback are not started.

## 7 · Sequence and validate
- Milestone 1 · Foundation ✅
- Milestone 2 · Queue and contracts 🟡: lease recovery and one accepted output are proven in the SQL suite, and blockers route to owners. A two-worker stop-and-recover drill in Python is next.
- Milestones 3–5 ⬜
