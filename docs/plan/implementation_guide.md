Build a private production system that queues episodes, runs agent jobs,
stores versioned media and handoffs, and releases only approved Shorts.
The Fullstack Agent owns the implementation. Short 001 is the end-to-end
acceptance test for the system.

## 1. Pilot architecture

| **Component**      | **Pilot implementation**                                                                                                                                                                           |
|--------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Operator interface | A local command-line interface imports the slate, checks jobs, retries failures and records reviews. Preview output through local files or localhost.                                              |
| Control plane      | A Python scheduler and PostgreSQL manage episode state, job leases, versions, approvals and release records.                                                                                       |
| Execution          | Containerized Python workers run agent stages. A separate rendering process runs pinned FFmpeg and ffprobe with its own CPU and storage limits. A dedicated publisher holds YouTube authorization. |
| Persistence        | Local PostgreSQL and a local S3-compatible storage emulator use persistent volumes. The project Obsidian vault holds Markdown lessons for GBrain indexing.                                         |
| Integrations       | Workers call model, research, illustration and voice providers through adapters. Publishing connects to YouTube. Merchandising starts with approved Associates tools.                              |

## Implementation steps

**1.1 Run the pilot locally** Run Comic Spy on one development computer
with Docker Compose. Use local PostgreSQL and a local S3-compatible
storage emulator with persistent volumes. Start the scheduler and
workers locally, run FFmpeg in the render worker, and operate the
pipeline from the command line. Use local files or localhost for
previews. Defer cloud hosting and a standalone app until after the local
pilot.

**1.2 Connect the local services** Wire the local CLI to the scheduler
and PostgreSQL. Use fixture responses for the first run and add provider
credentials only when testing an integration. Keep YouTube scheduling
disabled and use a simulated release record for the local smoke test.

**1.3 Trace an episode** Import one fixture, enqueue an eligible job,
and follow its exact revision through artifact registration, review and
the release record. Trigger reporting and memory jobs from their
respective inputs.

**Completion check** One fixture can be traced across the database,
worker logs and private media artifacts.

# 2. Build the local repository and setup

## Implementation steps

**2.1 Create the repository structure** Use the layout below for the
pilot. Pin Python dependencies and put the local startup, migration and
fixture commands in README.md.

comic-spy/  
├── README.md, pyproject.toml, .env.example  
├── app/  
│ ├── config.py \# validated environment settings  
│ ├── control/ \# CLI, scheduler and queue  
│ │ ├── cli.py, scheduler.py, queue.py  
│ │ └── slate_import.py, approvals.py  
│ ├── workers/ \# independently runnable stages  
│ │ ├── research.py, script.py, render.py, editorial.py  
│ │ └── publish.py, merchandising.py, reporting.py, memory.py  
│ ├── contracts/ \# versioned Pydantic payloads  
│ │ ├── jobs.py, handoffs.py  
│ │ └── assets.py, releases.py  
│ └── adapters/ \# integrations behind interfaces  
│ ├── storage.py, models.py, deep_research.py  
│ └── illustration.py, voice.py, youtube.py, gbrain.py  
├── db/migrations/ \# versioned PostgreSQL schema  
├── infra/  
│ ├── compose.yaml \# local database, storage and workers  
│ └── Dockerfile, Dockerfile.render \# app and pinned FFmpeg images  
└── tests/  
├── fixtures/ \# synthetic slate, media and responses  
├── unit/, integration/  
└── acceptance/short_001.md

Comma-separated names are separate files or directories. Add Python
package markers, keep secrets in the environment, and give the
publishing worker its own runtime credentials.

**2.2 Start the local services** Start PostgreSQL and the storage
emulator with Docker Compose and persist their data in named volumes.
Give the operator CLI localhost access. Start the scheduler and workers
with publishing disabled.

**2.3 Initialize the pilot data** Apply migrations, seed fixture
episodes and rights records, and load test narration and mock provider
responses. Use the CLI to queue one fixture episode.

**2.4 Verify the build locally** Run contract and PostgreSQL tests.
Render a fixture preview with FFmpeg and confirm that it opens locally.

**2.5 Record the local build** Document startup and shutdown, the local
configuration and migration version in the README. Add CI or shared
staging after the local pilot when the team needs it.

**Completion check** A fresh checkout starts the local stack, applies
migrations and renders the fixture preview.

# 3. Implement the data and job contracts

| **Table group**      | **Contract and constraints**                                                                                                                                                                     |
|----------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| episodes and claims  | Unique episode number. Store playlist order, topic, exact source locators, claim verification and current revision pointers. Preserve source holds during import.                                |
| documents and assets | Immutable revisions for briefs, storyboards and manifests. Store schema version, input revision, asset ID, object key, checksum, clearance reference and provenance.                             |
| jobs and attempts    | Unique stage, episode and input revision. Store status, attempt count, lease expiry, retry time, failure reason, owner and worker version. Keep individual attempt logs.                         |
| renders and reviews  | Record storyboard revision, renderer image version, media and caption artifacts, checksum, stage, decision, reviewer and defect location.                                                        |
| releases and metrics | One intended release per episode and channel. Store approved metadata snapshot, render checksum, upload session reference, unique YouTube video ID, slot, actual publication and metric windows. |

## Implementation steps

**3.1 Create tables and import the slate** Apply schema constraints from
the table. Import Shorts 001–125 idempotently and preserve publisher
order and the Mark Grayson source hold.

**3.2 Claim jobs atomically** Use a PostgreSQL row lock and expiring
lease. Renew long-running leases and require the claim token before
accepting a completion.

**3.3 Commit outputs and handoffs** Upload to immutable attempt-specific
keys. Validate checksums, then register output references and enqueue
the next stage in one transaction. Retain prior outputs and clean up
unreferenced objects after the retention window.

**3.4 Handle retries and blockers** Retry transient failures with capped
exponential backoff. Route missing evidence, media, clearance or
approval to the owner. Keep attempt history and let operators retry
exhausted jobs by job ID.

**3.5 Revalidate approvals** Invalidate affected approvals when claims,
cuts, assets or release copy change. Verify the current approved
revision again when scheduling.

**Completion check** Stop a worker mid-job and confirm another worker
recovers the lease with one accepted output. A blocked job identifies
its owner.

# 4. Build the agent and media services

| **Worker**               | **Integration and output**                                                                                                                                                                                                                |
|--------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Agent 1 · Research       | Write verified claims with reproducible screen and comic locators. Add the pinned deep-research wrapper behind an adapter for difficult leads. Persist the exact source evidence and route unverified claims for follow-up.               |
| Agent 2 · Script         | Use Instructor and Pydantic for the five-panel storyboard contract. Store format and playbook version, claim IDs, reference techniques and asset directions. Index reviewed inspiration moments separately from memory lessons.           |
| Agent 3 · Render         | Resolve an approved asset manifest and original illustrated panels, generate or import narration, mix approved music, and translate timed instructions into FFmpeg operations. Export the rough preview, final MP4 and separate captions. |
| Agent 4 · Editorial      | Generate review artifacts and store pass, revise or hold with the exact revision and defect. Use Inspect AI for regression evaluations. Authenticate the human approval separately against the render checksum.                           |
| Agents 5 and 6 · Release | Use the Google API Python Client in the isolated publishing worker. Start merchandising with approved links, disclosures and report imports. Add a Creators API adapter after access is available.                                        |

## Implementation steps

**4.1 Register worker contracts** Wire the workers above to versioned
inputs and outputs. Record the exact input revision on each attempt.
Attach rights and provenance to every production asset.

**4.2 Configure private media access** Organize object keys by
environment, episode, stage and revision. Validate file type and size,
issue short-lived preview links and bound temporary render storage. Set
provider timeouts, concurrency and spend limits.

**4.3 Pin the render pipeline** Pin FFmpeg, fonts and presets. Implement
crop, highlight, replay, freeze and comparison effects. Record time
ranges, asset checksums and settings. Align captions and cues to
recorded narration and route unreadable beats back for revision.

**4.4 Validate the output** Use ffprobe to check streams and 1080 × 1920
dimensions. Decode the MP4, validate caption timing and attach the
checks and asset manifest to the render record.

**Completion check** A reviewer can open the preview and trace the final
cut to its storyboard, settings, captions and approved assets.

# 5. Deploy publishing and production memory

## Implementation steps

**5.1 Authorize the publishing worker** Restrict YouTube OAuth
credentials to this worker. Check the channel, release metadata,
approved checksum, editor approval and scheduler state before
scheduling.

**5.2 Test private upload and recovery** Persist the secure upload
session before sending media and save the resulting video ID. After a
lost response, reconcile before retrying. Route ambiguous results to the
operator. Check processing and captions and use YouTube Studio where
required.

**5.3 Add scheduling controls** Start with scheduling disabled. Rehearse
pausing new scheduling and reviewing already scheduled videos. Log
release actions and time zones. Require the proposed 10 consecutive
reviews without material factual, rights or technical corrections and
confirm channel authorization before considering automatic scheduling.

**5.4 Set up Obsidian and GBrain** Create episodes/ and lessons/ folders
in the Markdown vault. Link summaries to exact revisions and mark draft
lessons. Index reviewed lessons through retryable jobs and log the vault
revision and outcome. Record lesson IDs when used. If retrieval fails,
use the current playbook.

**5.5 Attach seven-day reporting** Schedule from actual publication and
store the video ID, reporting window, source and metrics. Mark
unavailable values and refresh delayed data for the original window.
Attach results to the episode summary.

**Completion check** An approved private upload reconciles to one video
ID, the pause works, and a reviewed lesson resolves to its source.

# 6. Operate and recover the stack

| **Operational check** | **What to implement and verify**                                                                                                                                                                                                                     |
|-----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Service health        | Check database connectivity, storage access, scheduler heartbeat and worker readiness. Watch queue age, failed and blocked jobs, and lease expirations by stage.                                                                                     |
| Cost and capacity     | Track duration and estimated variable cost by stage, render CPU and disk usage, provider calls, retries and spend per approved Short. Configure budgets and scale rendering independently when queue age warrants it.                                |
| Security and access   | Use separate migration, worker, editor and publisher identities with scoped permissions. Audit approvals, file access and release actions. Redact credentials, signed URLs and raw upload session details from diagnostics.                          |
| Backup and restore    | Enable database backups and object versioning or retention appropriate to the pilot. Restore into staging and verify the recovered approval points to a readable render with the original checksum. Record measured restore time and recovery point. |
| Deployment failure    | Pause new work, finish or safely expire active leases, and roll back to the last compatible image. Use backward-compatible migrations or an explicit forward repair. Reconcile pending uploads before restarting publication.                        |
| Incident response     | Document owners for database, rendering and publishing. Alert on stale jobs, repeated render failures, growing disk usage and failed release checks. Give the operator job IDs, stage and next action.                                               |

## Implementation steps

**6.1 Set operating targets** Confirm the local machine, disk capacity,
test media, budget, retention and recovery targets. Use the Short 001
benchmark to size rendering. Choose a provider, region and staging
channel only if moving to shared hosting.

**6.2 Instrument the stack** Set readiness and scheduler heartbeat
checks. Baseline queue age, render duration, retries and spend. Set
alerts and audit release, approval and file access. Scope each service
identity and redact secrets and signed links.

**6.3 Restore and roll back in staging** Restore the database and media
and compare the approved render checksum. Measure restore time and
recovery point. Pause work, drain or expire leases, roll back to a
compatible image and reconcile pending uploads.

**6.4 Assign incident ownership** The Fullstack Agent maintains runbooks
and names owners for infrastructure incidents. The editor handles
approvals, and the channel owner controls scheduling and post-release
corrections.

**Completion check** Operators demonstrate backup recovery, rollback and
scheduling pause with actionable alerts and recorded owners.

# 7. Sequence the build and validate it

| **Milestone**            | **Acceptance evidence**                                                                                                                                                                                                           |
|--------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1 · Foundation           | From a clean checkout, start Docker Compose locally, apply migrations, import fixture data and verify local storage access.                                                                                                       |
| 2 · Queue and contracts  | Dispatch a fixture through two workers. Stop one during execution and verify lease recovery, bounded retries and one accepted output. Confirm a blocked job routes to the right owner.                                            |
| 3 · Real media pipeline  | Run Short 001 through verified evidence, storyboard, rough animatic, final render and human approval. Confirm all artifact links resolve and the render checksum matches the approved record.                                     |
| 4 · Release and memory   | Privately upload the approved cut. Simulate a lost acknowledgement and verify a single video ID. Exercise the scheduling pause, attach a report fixture to the correct window, and retrieve a reviewed lesson in a fresh session. |
| 5 · Production readiness | Restore a local backup, rehearse rollback, and run a second episode. Record sign-off before considering a shared deployment.                                                                                                      |

## Short 001 acceptance steps

**7.1 Verify the evidence** Open the Peter vs. Flash lead and verify
both the screen moment and proposed Amazing Fantasy \#15 comparison
before scripting.

**7.2 Run the real pipeline** Process Short 001 from the database
through a five-panel preview, final vertical render and human approval.
Verify artifact links and the approved checksum.

**7.3 Test failures and sign off** Exercise a missing claim, corrupt
render input and checksum mismatch. Confirm each produces an actionable
status and blocks that revision from release. Complete the readiness
milestones above.

**Completion check** Short 001 completes the pipeline, a second episode
runs from the queue, and operators and Editorial record pilot readiness.

## Source documents

[Content Formatting Guide · slate, Kristen reference and five-panel
structure](https://chatgpt.com/library?file_id=libfile_79c1f5e1db8c8191b7b775817adeb90c&account_id=personal)

[Format Playbook · F01–F05, shot directions and review
rules](https://chatgpt.com/library?file_id=libfile_190aa52935f08191befd5ecae57ba173&account_id=personal)

[AI Production Workflow · agent ownership, tools and
rollout](https://chatgpt.com/library?file_id=libfile_65b3e730a84881918273be31a7ea2b68&account_id=personal)
