# Comic Spy production system

A private production system for **Comic Spy**, a faceless YouTube Shorts channel where Kristen, the illustrated narrator, compares a verified screen moment with verified comic evidence. The system queues episodes, runs agent jobs, stores versioned media and handoffs, and releases only approved Shorts. Short 001 (Peter's first dodge against Flash, *Spider-Man* 2002, compared with *Amazing Fantasy* #15) is the end-to-end acceptance test.

The plan documents are in [`docs/plan/`](docs/plan/), and agents read [`FORMAT_PLAYBOOK.md`](FORMAT_PLAYBOOK.md) (v1.11) from the repository root for every script job.

## Status

Progress is tracked step by step against the Implementation Guide in [`docs/progress.md`](docs/progress.md). **Section 1 (Pilot architecture) is complete:** see [decision 0001](docs/decisions/0001-pilot-dependencies.md) for the pilot dependencies (local hosting on a Mac, Claude + Firecrawl, an illustration bake-off, Qwen3-TTS through Voice Studio).

## Quick start (local, on your Mac)

Requirements: Docker Desktop. For running the CLI natively instead of in containers: Python 3.12+ and FFmpeg.

```bash
cp .env.example .env             # set OPERATOR_LOGIN / OPERATOR_PASSWORD (you are operator and editor)
set -a && . ./.env && set +a

scripts/trace_fixture.sh --fresh # Section 1.3: build, migrate, start every service, trace CS-001 end to end
```

That script brings up the whole pilot stack (`infra/compose.yaml`):

| Service | Login | What it does |
| --- | --- | --- |
| `db`, `storage` | — | PostgreSQL 16 and MinIO (private, versioned bucket), bound to localhost |
| `migrate` | owner | Migrations, then creates the service logins |
| `scheduler` | `svc_scheduler` | Heartbeat. Queues eligible topics only when auto-assign is on (off by default). |
| `worker` | `svc_worker` | Research, script, merchandising, Editorial, reporting, memory |
| `render` | `svc_render` | FFmpeg in its own container: `RENDER_CPUS`, `RENDER_MEMORY`, 4 GB `/scratch` tmpfs |
| `publisher` | `svc_publisher` | The only container given YouTube credentials |
| `cli` (tools) | **your login** | Operator and editor commands. The database records your login on approvals and audit entries. |

Day to day:

```bash
alias cs='docker compose -f infra/compose.yaml --profile pipeline --profile tools run --rm -e DATABASE_URL=postgresql://$OPERATOR_LOGIN:$OPERATOR_PASSWORD@db:5432/comicspy cli'
docker compose -f infra/compose.yaml --profile pipeline up -d    # start or keep the services running
cs access whoami
cs slate next --limit 10
cs schedule                              # queue the next eligible topics now
cs scheduling auto-assign on --max-in-progress 3   # or let the scheduler do it
cs jobs list                             # status, attempts, blockers and their owners
cs jobs retry <job-id>
cs pending                               # final cuts waiting for you, with preview links
cs approve CS-001 --render <id> --sha256 <checksum>
cs trace show CS-001
cs health                                # database, scheduler heartbeat, queue, storage
```

With `PROVIDERS=fixture` (the local default), every stage produces synthetic outputs labeled FIXTURE. Live providers arrive in Milestone 3.

Tests: `pytest` runs the contract, config, storage and render tests. With `TEST_DATABASE_URL` set to a disposable database whose name contains `test`, it also runs the migrations, the SQL suites (`tests/sql/`), and the full trace under separate logins. CI also runs `scripts/trace_fixture.sh` against the Compose stack.

## How it fits together

| Component | Implementation |
| --- | --- |
| Operator CLI | `comic-spy` (`app/control/cli.py`). State-changing commands record `OPERATOR_IDENTITY` or `--as`. |
| Control plane | PostgreSQL holds episodes, holds, immutable document revisions, claims, assets and clearance, jobs and attempts, renders, reviews, checksum-bound approvals, releases and metric windows. |
| Execution | Containerized Python workers (`app/workers/`). Rendering runs from `infra/Dockerfile.render` with pinned FFmpeg and fonts. Publishing gets its own process and credentials. |
| Persistence | Private S3-compatible storage with write-once, attempt-specific keys (`{env}/episodes/{code}/{stage}/r{rev}/a{attempt}/…`). The Obsidian vault in `vault/` holds episode summaries and lessons. |
| Contracts | Versioned Pydantic handoffs in `app/contracts/`: `research_brief/1`, `storyboard/1` (five panels plus shot list and render effects), `editorial/1`, `affiliate/1`, `asset_manifest/1`, `release_request/1`. |

### Rules enforced by the database

- One job per stage, episode and input revision.
- Claimed jobs must hold a lease, and a blocked job must name an owner and say what's missing.
- Document revisions, claims, assets, renders, reviews and the audit log can't be updated or deleted.
- Approvals must match the render's SHA-256. They can be invalidated but never edited, and an episode has at most one active approval of each kind.
- An episode has at most one intended release per channel. A release can't be marked uploaded without a video ID or scheduled without a slot and time zone.
- Scheduling and automatic publishing both start **disabled**.

### Slate and holds

`data/slate/round1.yaml` was extracted from the Content Formatting Guide: 125 Shorts across 25 source clips, in publisher order Marvel → DC Comics → Image Comics → IDW Publishing → Dark Horse Comics. Mark Grayson's topics (051–075) import with a source hold because their leads are Prime Video uploads. The `eligible_episodes` view skips held topics, so the queue moves from CS-050 to CS-076 and fills those slots from the backlog, as the Business Plan specifies. `comic-spy slate resolve-hold CS-051 --reason "…"` records the lead's decision. Re-importing never recreates a resolved hold or overwrites an episode that has started production.

## Open decisions

1. Hosting provider and region, managed PostgreSQL and object storage (blocks staging and `infra/iac/`).
2. Model, deep-research (Firecrawl), illustration and voice provider accounts (block Milestone 3).
3. Authorized editor identity and the staging YouTube channel (block Milestone 4).
4. Playback review of the five inspiration Shorts (CS-REF-01…05) for the Reference Library.
