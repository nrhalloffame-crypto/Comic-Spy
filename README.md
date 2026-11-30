# Comic Spy production system

A private production system for **Comic Spy**, a faceless YouTube Shorts channel where Kristen, the illustrated narrator, compares a verified screen moment with verified comic evidence. The system queues episodes, runs agent jobs, stores versioned media and handoffs, and releases only approved Shorts. Short 001 (Peter's first dodge against Flash, *Spider-Man* 2002, compared with *Amazing Fantasy* #15) is the end-to-end acceptance test.

The plan documents are in [`docs/plan/`](docs/plan/), and agents read [`FORMAT_PLAYBOOK.md`](FORMAT_PLAYBOOK.md) (v1.11) from the repository root for every script job.

## Status

Progress is tracked step by step against the Implementation Guide in [`docs/progress.md`](docs/progress.md). **Section 1 (Pilot architecture) is complete:** see [decision 0001](docs/decisions/0001-pilot-dependencies.md) for the pilot dependencies (local hosting on a Mac, Claude reading approved research sites, Gemini images through Vertex AI, Qwen3-TTS through Voice Studio).

## Local setup (Implementation Guide §2)

Comic Spy runs as a **local pilot** on one computer with Docker Compose (decision 0001). Requirements: Docker Desktop (Apple Silicon Mac) and `git`. Nothing else is installed on the host.

### First run

```bash
git clone https://github.com/nrhalloffame-crypto/Comic-Spy.git && cd Comic-Spy
cp .env.example .env          # set OPERATOR_LOGIN and OPERATOR_PASSWORD (you are operator and editor)
set -a && . ./.env && set +a

scripts/verify_local.sh       # §2.4: tests on the local stack, renders the fixture preview and opens it
scripts/trace_fixture.sh --fresh   # §1.3: CS-001 end to end; asks you to approve the cut
```

`trace_fixture.sh` does the §2.3 initialization: migrations, service logins, your login, `seed`, and queueing CS-001.

### Production Station (web app)

```bash
scripts/station.sh            # builds, starts the stack and the station, opens http://localhost:8800
scripts/station.sh --stop
```

Nine tabs: one per agent (1 Research · 2 Script · 3 Video · 4 Editorial · 5 Publishing · 6 Merch), **Claude chat**,
**Approvals** and **History**. Each agent tab shows its steps (including the ones waiting on you), a live work log
(refreshes every 5 seconds), its latest output, its jobs with **Retry**, and **Talk to Agent N**: notes saved for
that agent's next run on the Short (they lead its briefing; Agent 3's go into the next panel drawings; Agent 2's
become a rewrite request with **Rewrite with my notes**). **+ New project** starts the next slate topic.

- **Credits:** the **Spend** button shows what each service has used against its limit, and every paid action
  shows an estimated cost and asks first. Saving notes, approving and browsing are free.
- **Use a practice cut as the final cut:** Agent 3's tab lists the animation course's practice videos with their
  grades (**Watch this video**, **Use as final cut**); in Terminal, `scripts/use_practice_cut.sh CS-001
  practice-M3-a4-20261122-144207.mp4`. The exact file becomes the final cut (the old one stays in history) and goes
  through Agent 4's full final review before it can reach Approvals. It reuses the final cut's captions and rights
  list, so the Short needs a final cut for its current storyboard; cuts with AI video clips are refused.
- **Approvals:** final cuts with the video, Agent 4's checks and the title choice (**Approve & upload private**),
  animatics, panel images (approve or reject with a note) and research claims to check first-hand.
- **Claude chat** reads the station's data and advises; it can't change anything. Each answer uses Anthropic
  credits (`ANTHROPIC_API_KEY`).
- The station signs in to the database as you (`OPERATOR_LOGIN`), listens on this Mac only, and holds no other
  provider key. **Draw panels** is carried out by the render service, which holds the Vertex key (migration 0024).

### Live research (Milestone 3, Agent 1)

```bash
scripts/research_live.sh CS-001 --fresh   # live research from the approved sites; --fresh wipes local data (asks first)
scripts/research_live.sh CS-001 --rerun   # research again from scratch, keeping data
cs research show CS-001                   # the brief, its quoted sources, and what to check first-hand
cs research confirm CS-001 --claim CS-001-C01 --release "…" --start 0:41 --end 0:47 \
   --screen-shows "…" --page 4 --panel 2 --comic-shows "…"
cs research confirm CS-001 --claim CS-001-C01 --release "…" --start 1:11 --end 1:14 \
   --screen-shows "…" --comic-from-sources        # comic side from 2+ approved sites (1+ GCD/Wikidata/Open Library)
cs research reject CS-001 --claim CS-001-C02 --note "…"
```

### Storyboards (Agent 2)

```bash
cs storyboard show CS-001                                  # Kristen's lines, panels, timed beats, evidence
cs storyboard revise CS-001 --note "…" [--note "…"]        # editor: send it back; Agent 2 rewrites (history kept)
```

### Panel illustrations (Agent 3)

```bash
scripts/panel_images.sh CS-001               # Gemini draws the current storyboard's panels, then builds the review page
open build/images/CS-001/index.html          # look at them (newest attempt first)
cs images approve CS-001 P1 P3              # editor: cleared for production (newest image of each panel)
cs images reject CS-001 P2 --note "Peter should be mid-dodge"   # or --all; redrawn on the next run, told why
scripts/panel_images.sh CS-001 --panel P2    # redraw one panel now
cs images list CS-001                        # attempts, decisions and spend
```

About $0.07 per image from the Google Cloud credit. Comic Spy stops at `IMAGE_SPEND_LIMIT_USD` (default $250, all image
requests ever) and `MAX_IMAGE_ATTEMPTS_PER_PANEL` (default 3 per storyboard revision); Google's $70/month cap sits above both.

### Agent briefings, work summaries and lessons

```bash
scripts/knowledge_sync.sh                    # index the playbook, plan docs, approved lessons, notes and summaries
cs knowledge ask "caption covers the face" --stage script --episode CS-001   # what Agent 2 would be told
cs summaries CS-001                          # every agent's work summary and rule report, in order
cs lessons list                              # lessons agents proposed, waiting for you
cs lessons approve L-0003 [--text "better wording"]   # or: cs lessons reject L-0003 --note "why"
cs lessons add "Keep captions off Kristen's face" --stage script --stage render
```

Every job starts with a briefing (rules with IDs, past editor notes and defects, and what earlier agents on the same
Short handed over) and ends with a work summary. AI agents must report each briefed rule as applied or not
relevant, with a reason, or the job is retried; Agent 4 checks the cut against the script agent's report. Lessons
reach briefings only after you approve them; run `scripts/knowledge_sync.sh` afterwards.

### Animation course (Agents 2, 3 and 4)

```bash
scripts/course_watch.sh --limit 5            # Phase 2: Gemini watches the first few Pixar in a Box videos
scripts/course_watch.sh                      # then the rest (189 videos, about $4; stops at COURSE_SPEND_LIMIT_USD)
cs course status                             # notes per module, spend, any video that needs a re-watch
open build/course/M3.md                      # the notes, one file per module
scripts/course_practice.sh CS-001 M3         # practice: Agent 2 plans motion from the M3 cards, Agent 3 renders,
                                             # Agent 4 grades; run again for the redo with Agent 4's feedback
open build/renders/CS-001/compare-M3-*.mp4   # current cut | practice, side by side; scorecard in build/course/
```

Plan and gates: [`docs/plan/animation_course.md`](docs/plan/animation_course.md); the approved video list is
`data/course/pixar_in_a_box.yaml`. Notes are reference material in briefings, never rules.

### Motion tests (previews only)

```bash
scripts/parallax_preview.sh CS-001           # 2.5D parallax from depth maps (~$0.35 once)
scripts/veo_preview.sh CS-001                # Veo-animated panels (~$3.20 for all five), or --panel P4
```

### Private YouTube upload

```bash
scripts/youtube_connect.sh                   # once: sign in to Google and allow uploads to your channel
cs pending                                   # the passing final cut, with its render number and checksum
scripts/release_private.sh CS-001 RENDER_ID SHA256   # approve that exact cut and upload it as a PRIVATE video
cs release show CS-001                       # status and the YouTube Studio link
```

### Final cut and Agent 4 review

```bash
scripts/final_cut.sh CS-001                  # approve the animatic you watched, render the final cut, Agent 4 watches it
open build/renders/CS-001/final-r*.mp4
cs pending                                   # a passing cut waits here for your approval by checksum
```

### Exact storyboard edits

```bash
cs storyboard edit CS-001 --replace "old words" "new words" --replace "more" "changes"
scripts/animatic.sh CS-001                   # waits for the edit, renders the new revision
```

No rewrite by Agent 2; approved panels carry over and only changed narration lines are read again.

### Live animatic (Agent 3)

```bash
scripts/animatic.sh CS-001                   # narration in Kristen's voice + approved panels + labels, cues, captions
open build/renders/CS-001/animatic-r2-render*.mp4
```

Needs every panel approved (`cs images approve`) and Kristen's voice chosen (`cs voice approve`); otherwise the job
waits and says which is missing. About two cents per render; identical narration lines are reused.

### Kristen's voice

```bash
scripts/voice_samples.sh                     # six Gemini voices read a short intro in Kristen's style
scripts/voice_samples.sh --episode CS-001    # or read CS-001's narration (real pacing)
open build/voices/index.html                 # listen
cs voice approve Sulafat                     # editor: Kristen's voice for every narration
cs voice reject Kore --note "too flat"
cs voice list                                # samples, decisions, spend and the current voice
```

About a cent per sample from the Google Cloud credit; Comic Spy stops at `VOICE_SPEND_LIMIT_USD` (default $20).

### Reference Library (inspiration Shorts)

```bash
scripts/reference_study.sh                 # Gemini on Vertex AI studies CS-REF-01…05 and proposes moments
cs references list --status proposed       # review them (each links to the Short and its timestamps)
cs references list --guides                # each Short's style guide
cs references approve CS-REF-01-M01 …      # or: --all-proposed [--source CS-REF-01]
cs references reject CS-REF-01-M02 --note "…"
```

Live episodes are marked live in the database and never mix with fixture output. The agent reads only the approved
sites (Grand Comics Database, Wikipedia, Wikidata, Open Library, TVmaze) through their official APIs, every finding must quote its page word for word, and no claim is verified until you (the editor) confirm the
scene timestamp and comic page yourself. When every open claim has a decision, the research job re-queues itself and
merges your checks into a new revision; a verified brief queues Script and Merchandising.

### Startup and shutdown

| Action | Command |
| --- | --- |
| Start everything (publishing disabled) | `docker compose -f infra/compose.yaml up -d` |
| Start the publisher (simulated private upload only) | `docker compose -f infra/compose.yaml --profile publish up -d publisher` |
| See what's running | `docker compose -f infra/compose.yaml ps` |
| Follow logs | `docker compose -f infra/compose.yaml logs -f worker render` |
| Stop (keeps all data) | `docker compose -f infra/compose.yaml --profile publish down` |
| Wipe everything and start over | `docker compose -f infra/compose.yaml --profile publish down -v` |

`up -d` runs, in order: `db` and `storage` (named volumes `db-data` and `storage-data`), `storage-init` (private, versioned bucket), `migrate` (schema and service logins), then `scheduler`, `worker` and `render`.

### Operating from the command line

```bash
alias cs='docker compose -f infra/compose.yaml run --rm -e DATABASE_URL=postgresql://$OPERATOR_LOGIN:$OPERATOR_PASSWORD@db:5432/comicspy cli'
cs access whoami                 # which login you are and its roles
cs seed                          # §2.3 pilot data (idempotent)
cs trace start CS-001            # queue one fixture episode
cs jobs list                     # status, attempts, blockers and their owners
cs pending                       # final cuts waiting for you, with localhost preview links
cs approve CS-001 --render <id> --sha256 <checksum>
cs trace show CS-001
cs health                        # database, scheduler heartbeat, queue, storage
cs db version                    # current migration version
cs approvals                     # approvals, and why any were invalidated
cs storage gc                    # list unreferenced stored files (add --apply to delete)
```

Previews open from `http://localhost:9000/...` links (`cs pending`) or as files under `build/`. You can also run the CLI natively (Python 3.12 + `pip install -e .`) with `DATABASE_URL=postgresql://…@localhost:5432/comicspy`, `S3_ENDPOINT_URL=http://localhost:9000`.

### Local configuration

| Setting | Default | Purpose |
| --- | --- | --- |
| `OPERATOR_LOGIN`, `OPERATOR_PASSWORD` | none (required) | Your database login. It gets the operator and editor roles, and approvals and audit entries record it. |
| `POSTGRES_PASSWORD` | `comicspy-local-only` | Database owner (migrations). |
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | `comicspy` / `comicspy-local-only` | Storage emulator. |
| `SVC_WORKER_PASSWORD`, `SVC_RENDER_PASSWORD`, `SVC_PUBLISHER_PASSWORD`, `SVC_SCHEDULER_PASSWORD` | local-only values | One login per service. |
| `PROVIDERS` | `fixture` | `fixture`: synthetic, labeled outputs. `live`: real providers (from Milestone 3). |
| `RENDER_CPUS`, `RENDER_MEMORY` | `2`, `4g` | Render container limits. Scratch space is a 4 GB tmpfs. |
| `ANTHROPIC_API_KEY`, `FIRECRAWL_API_KEY`, `VOICESTUDIO_URL`, `VOICESTUDIO_API_KEY` | empty | Only needed when testing a live integration. |
| `YOUTUBE_CHANNEL_ID`, `PUBLISHER_CREDENTIALS_FILE` | empty | Publisher only. Scheduling stays disabled during the pilot. |

Ports are bound to `127.0.0.1` only: PostgreSQL `5432`, storage `9000` (console `9001`).

### Migration version

The schema is at **0025** (`cs db version`):

| Version | Adds |
| --- | --- |
| 0001_core | Episodes, holds, immutable revisions, claims, assets and clearance, jobs, renders, reviews, approvals, releases, metrics, audit |
| 0002_slate_import | Idempotent slate import, `resolve_hold` |
| 0003_queue | Leases, claim tokens, retries with backoff, blockers, operator retry |
| 0004_access | Per-person and per-service logins; approvals and audit entries record the login |
| 0005_invalidation | Approvals invalidated automatically when brief, storyboard, cut, clearance or release copy changes |
| 0006_live_research | Per-episode live flag, editor-only first-hand research confirmations, cost recorded on blocked jobs |
| 0007_comic_from_sources | Comic side may be verified from quoted sources (two approved sites, one database) |
| 0008_reference_library | Reference Library: style guides and editor-reviewed technique moments from the inspiration Shorts |
| 0009_storyboard_notes | Editor revision notes on storyboards (permanent, login recorded) |
| 0010_panel_images | Panel illustrations: every Gemini image request with its cost, and the editor's approve/reject (mirrored into clearances) |
| 0011_voice | Kristen's voice: every speech request with its cost, and the editor's voice pick (append-only) |
| 0012_storyboard_edits | Exact editor edits on storyboard notes (applied word for word, no rewrite) |
| 0013_animatic_approval | The editor's approval of an animatic by checksum; clears the narration it used |
| 0014_animatic_approval_older_renders | Approving an animatic rendered before 0013 clears the narration it reused |
| 0015_panel_depths | Depth maps of approved panels for 2.5D parallax, with their cost |
| 0016_panel_clips | Veo-animated clips of approved panels (preview test), with their cost |
| 0017_knowledge | Agent briefings (pgvector): searchable passages, lessons and editor decisions, work summaries, what each job was briefed with |
| 0018_course | Animation course: the approved Pixar in a Box catalogue and Gemini's study notes per viewing, with cost |
| 0019_course_practice | Animation course practice runs: Agent 2's motion plan and card report, the preview, Agent 4's grade |
| 0020_clip_references | Veo clips made from reference images (Kristen walking through a panel) record which references made them |
| 0021_course_m7 | Animation course Module 7 "Host on location": any approved channel, module M7 |
| 0022_course_unwatched | Course viewings where Gemini never saw the video are recorded as 'unwatched' and keep no notes |
| 0023_course_practice_m7 | Practice runs for Module 7 (its cards build on M3's) |
| 0024_station | Production Station: the editor's notes to each agent (used once, by its next run), drawing requests for the render service, Claude chat history with cost |
| 0025_station_practice_cut | The station can ask the render service to use a practice video as the final cut |

CI (`.github/workflows/ci.yml`) also runs everything on each pull request: tests, the Compose trace and `verify_local.sh`.

## How it fits together

| Component | Implementation |
| --- | --- |
| Operator CLI | `comic-spy` (`app/control/cli.py`). Identity is your database login. |
| Control plane | PostgreSQL holds episodes, holds, immutable document revisions, claims, assets and clearance, jobs and attempts, renders, reviews, checksum-bound approvals, releases and metric windows. |
| Execution | Containerized workers (`app/workers/`) by role: production, render (pinned FFmpeg and bundled font, with resource limits) and publisher (its own process and credentials). Plus a scheduler with a heartbeat. |
| Persistence | Local S3-compatible storage with write-once, attempt-specific keys (`{env}/episodes/{code}/{stage}/r{rev}/a{attempt}/…`). The Obsidian vault in `vault/` holds episode summaries and lessons. |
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

## Open items

1. Before Milestone 3: create the Anthropic, Firecrawl and illustration-provider accounts, install Voice Studio with Qwen3-TTS, and check the model license (decision 0001).
2. Before Milestone 4: a test YouTube channel and its OAuth credentials for the publisher.
3. Playback review of the five inspiration Shorts (CS-REF-01…05) for the Reference Library.
