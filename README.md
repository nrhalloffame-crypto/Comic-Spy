# Comic Spy production system

A private production system for **Comic Spy**, a faceless YouTube Shorts channel where Kristen, the illustrated narrator, compares a verified screen moment with verified comic evidence. The system queues episodes, runs agent jobs, stores versioned media and handoffs, and releases only approved Shorts. Short 001 (Peter's first dodge against Flash, *Spider-Man* 2002, compared with *Amazing Fantasy* #15) is the end-to-end acceptance test.

The plan documents are in [`docs/plan/`](docs/plan/), and agents read [`FORMAT_PLAYBOOK.md`](FORMAT_PLAYBOOK.md) (v1.11) from the repository root for every script job.

## Status

| Milestone (Implementation Guide §7) | State |
| --- | --- |
| 1 · Foundation: local stack, migrations, slate import, private storage, CI | **Built** (staging waits on the hosting decision) |
| 2 · Queue and contracts: leases, retries, blockers | Contracts and schema in place; claim/lease logic next |
| 3 · Real media pipeline: Short 001 research → storyboard → animatic → final → approval | Not started |
| 4 · Release and memory: private upload, scheduling pause, reporting, GBrain | Not started |
| 5 · Production readiness: alerts, restore, rollback, second episode | Not started |

## Quick start (local)

Requirements: Python 3.12+, Docker, FFmpeg/ffprobe, `psql`.

```bash
cp .env.example .env && set -a && . ./.env && set +a
docker compose -f infra/compose.yaml up -d         # PostgreSQL 16 + MinIO with a private bucket
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

comic-spy db migrate                                # apply db/migrations
comic-spy slate import                              # Shorts 001-125, idempotent
comic-spy storage check                             # private bucket reachable and writable
comic-spy storage seed-references                   # Kristen's approved poses -> shared assets
comic-spy render fixture                            # five-panel fixture preview + ffprobe checks
comic-spy slate next --limit 10
comic-spy health
```

Tests: `pytest` runs the contract, config, storage and render tests. Set `TEST_DATABASE_URL` to a disposable database whose name contains `test` to also run the migration, import and SQL contract suite (`tests/sql/test_schema.sql`).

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
