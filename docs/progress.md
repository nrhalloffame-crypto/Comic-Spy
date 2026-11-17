# Progress against the Implementation Guide

Each numbered step from `docs/plan/implementation_guide.md`. ✅ done · 🟡 partly done · ⏸ deferred by decision · ⬜ not started

## 1 · Pilot architecture ✅
- ✅ **1.1 Confirm pilot dependencies.** Decided in [decision 0001](decisions/0001-pilot-dependencies.md): local hosting on the owner's Apple Silicon Mac, Claude + Firecrawl, an illustration bake-off, Qwen3-TTS through Voice Studio. Opening the provider accounts and installing Voice Studio is the owner's task before Milestone 3.
- ✅ **1.2 Connect the services.** The Compose stack runs one private host with these separate processes:
  - a scheduler with a heartbeat
  - a production worker
  - a render worker with its own CPU, memory and scratch-disk limits
  - an isolated publisher, the only one given YouTube credentials

  Every person and service uses its own database login with scoped privileges (migration 0004). The database records the connected login on approvals and audit entries, and only editors can approve.
- ✅ **1.3 Trace an episode.** `scripts/trace_fixture.sh` runs the synthetic CS-001 through the real stack (Postgres + MinIO). CI covers it twice: `tests/integration/test_trace.py`, with a separate login per role, and the `compose-trace` job, which also checks the render limits and that only the publisher gets credentials.
- ✅ **Completion check:** a fixture can be traced across the database, worker attempt logs and private media artifacts, with every stored object's checksum re-verified.

## 2 · Repository and environments 🟡
- ✅ 2.1 Repository structure, pinned dependencies, README commands
- 🟡 2.2 Local stack, migrations, fixtures and fixture render. Mock provider responses exist in fixture mode; test narration waits on the Voice Studio setup.
- ⏸ 2.3 Separate cloud environments (deferred: local first)
- 🟡 2.4 CI validates contracts, tests against PostgreSQL, renders and probes, builds images. Deploying to staging is deferred.
- 🟡 2.5 Readiness check (`comic-spy health`). Recording deployments is deferred.

## 3 · Data and job contracts 🟡
- ✅ 3.1 Tables and idempotent slate import with holds preserved
- ✅ 3.2 Atomic claims with expiring, renewable leases and claim-token checks
- 🟡 3.3 Outputs and the next stage are committed in one transaction. Cleanup of unreferenced objects is still to do.
- ✅ 3.4 Capped exponential backoff, blockers routed to owners, operator retry by job ID
- ⬜ 3.5 Approval invalidation when claims, cuts, assets or copy change (the schema supports it)

## 4 · Agents and media ⬜ (Milestone 3)
## 5 · Publishing and memory 🟡
- 🟡 5.1–5.3 Checks are enforced before upload, the session reference is saved before sending, scheduling starts disabled and can be paused. Real uploads are Milestone 4.
- 🟡 5.4 Vault episode summaries. GBrain is Milestone 4.
- 🟡 5.5 Reporting windows are stored (fixture). YouTube Analytics is Milestone 4.

## 6 · Operations 🟡
- 🟡 Health and audit log in place. Alerts, backup and restore, and rollback are not started.

## 7 · Sequence and validate
- Milestone 1 ✅ locally (staging deferred) · Milestone 2 🟡 (the queue and lease recovery are proven in SQL; a two-worker Python drill is next)
