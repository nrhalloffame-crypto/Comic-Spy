# 0001 · Pilot dependencies (Implementation Guide §1.1)

**Status:** accepted · 2026-11-17 · updated 2026-11-18 for the local-pilot guide · decided by the channel owner (operator and editor for the pilot)

| Area | Decision | Notes |
| --- | --- | --- |
| Hosting | **Local pilot** on the owner's Apple Silicon Mac | Docker Compose runs PostgreSQL 16, an S3-compatible storage emulator (MinIO build), the scheduler and the workers, all with persistent named volumes. The updated Implementation Guide (2026-11-18) makes this the plan. Cloud hosting, shared staging and a standalone app come after the local pilot. |
| Database | PostgreSQL 16 in Docker (`infra/compose.yaml`) | Managed PostgreSQL comes with the cloud move. Back up with `pg_dump` until then (Section 6). |
| Media storage | MinIO (S3-compatible), bucket `comic-spy-local` | Same write-once (`If-None-Match`) code path as S3. |
| Language model | **Claude** via the Anthropic API for Agents 1 and 2 (Agent 4 assists later) | `ANTHROPIC_API_KEY` from a Claude Console organization linked to the owner's **Ultra** plan. It's paid from the plan's included monthly API credit ($200, refreshed each billing cycle, no rollover). Auto-reload stays **off**, so when the credit runs out, requests stop instead of charging. The worker blocks the job for the operator with the reason; retry it after the monthly refresh. Decided 2026-11-18 over plan login through Claude Code (shares chat limits) and manual chat steps. |
| Research sources | **Approved sites only**, through official APIs (2026-11-20, owner's choice) | The research agent reads only: **Grand Comics Database** (comics.org API, CC BY-SA 4.0, indexed from actual copies), **Wikipedia** and **Wikidata** (Wikimedia APIs with an identifying User-Agent; CC BY-SA / CC0), **Open Library** (CC0, low-volume API) and **TVmaze** (CC BY-SA; TV moments only). No general web search and no scraping; Firecrawl is no longer used for research. Rejected for commercial use: Comic Vine API (non-commercial only), TMDB (needs a paid commercial license), Fandom wikis (terms forbid automated retrieval), Marvel's developer API (retired). Metron is a candidate once its terms are checked. Comic Spy credits these sites where their facts are used. Claude Sonnet 5.5 (`claude-sonnet-5-5`, $2/$10 per million input/output tokens) drafts the brief; each brief is capped by `RESEARCH_MAX_COST_USD` (default $1). |
| Illustration | **Google Gemini image** (Gemini 3.1 Flash Image, `gemini-3.1-flash-image`, GA 2026-05-28), one provider, called through **Vertex AI** | Chosen 2026-11-20 over the two-provider bake-off and a free local model. Images go through **Vertex AI** (now named "Agent Platform" in the console) so they're paid from the Google Cloud **$300 credit** (expires 2027-02-19); that credit can't pay for Gemini API in AI Studio. Project `comic-spy-515317`. The billing account was upgraded to a full account at signup, so Google bills past the credit; spending is capped two ways: (1) a Google **enforced spend cap**, budget `comic-spy-cap`: Vertex AI on this project, **$70/month**, pauses the service when reached, email alerts at 50/80/100%; at most four billing months before the credit expires, so at most $280 against $300 (enforcement isn't instant; the margin covers it). (2) Comic Spy's own **spend guard** (built 2026-11-21, migration 0010): every image request is recorded with its estimated cost, and no new request starts once recorded image cost (all requests ever) plus the next request would pass `IMAGE_SPEND_LIMIT_USD` (default 250). Credentials: service account `comic-spy-render` with role Agent Platform User (`roles/aiplatform.user`); its JSON key lives outside the repo at `~/.comic-spy-secrets/vertex.json` and is mounted only into the render service (`VERTEX_KEY_FILE`). **Fallback** (`GEMINI_BACKEND=studio`): the AI Studio `GEMINI_API_KEY` with prepaid credit, auto-reload off. Comic Spy also caps attempts per panel (`MAX_IMAGE_ATTEMPTS_PER_PANEL`, default 3) and records each job's cost. |
| Voice | **Gemini-TTS on the Google Cloud project** (2026-11-21, owner's choice) | Replaces local Voice Studio, which needs many GB of model downloads on the owner's Mac. Narration is billed to the same Google Cloud project and credit; Comic Spy adds its own voice spend limit, and the editor picks Kristen's voice from a few samples. It runs through **Vertex AI** `generateContent` (the same endpoint and service account as images), so it falls under the $70/month cap. Model `gemini-3.8-flash-tts` (Preview; $0.50 per million text tokens in and $9 per million audio tokens out through 2026-12-31, then $18; 25 audio tokens per second, so a 30-second Short is about a cent); fallback `TTS_MODEL=gemini-3.1-flash-tts-preview`. Voice Studio can be uninstalled. The section below is kept as the earlier decision. |
| Roles | The owner is both **operator and editor** | Approvals are still recorded under the editor identity and bound to the render checksum. |
| Trace (§1.3) | Synthetic **CS-001 fixture**, ending at a **simulated private upload** | No YouTube contact. Real Short 001 is Milestone 3. |

## Voice: Qwen3-TTS through Voice Studio (superseded 2026-11-21 by Gemini-TTS)

- Voice Studio (debpalash/voicestudio, AGPL-3.0) runs as a **separate local service** on port 3900. Comic Spy calls its OpenAI-compatible `POST /v1/audio/speech` and doesn't include or modify its code. AGPL's source-sharing obligation applies only to modified versions offered to others over a network.
- **Don't use Voice Studio's default engine.** OmniVoice's weights are CC-BY-NC (non-commercial), and Voice Studio itself marks it "noncommercial".
- Use **Qwen3-TTS**. The Qwen team released its models and tokenizers under Apache-2.0.
  1. Design Kristen once with *Qwen3-TTS-12Hz-1.7B-VoiceDesign* from a written description. The editor picks a sample.
  2. Save that sample as Kristen's reference recording, with its checksum and provenance recorded.
  3. Narrate every Short with *Qwen3-TTS Base* (reference-based cloning of that synthetic voice) for consistency.
- On Apple Silicon, Voice Studio runs these through MLX (`mlx-community/Qwen3-TTS-12Hz-*` conversions).
- **Before the first published narration:** read the license on the exact MLX conversions Voice Studio downloads (it lists them as "unreviewed"). Record the evidence URL and revision on the narration asset's provenance.
- Voice Studio adds an invisible AudioSeal watermark by default. Keep it, since it supports AI-content disclosure.
- **Fallback:** the same model hosted on DeepInfra (pay-per-use), if the local service is unavailable.

## Research verification (2026-11-20)

Agent 1 reads web pages; it can't watch the film or open the comic. So a live claim is **verified only after the editor
checks both sides first-hand** and records the screen release and timestamp and the comic page with
`comic-spy research confirm` (or rejects it with `research reject`). Confirmations are editor-only, record the
connected login, and can't be edited. Every web finding must quote its page word for word; quotes not found in the
fetched text are dropped, and web pages are never labeled first-hand evidence.

### Comic side from sources (2026-11-20, owner's choice)

The editor confirms the **screen** side first-hand (release, timestamps, what happens). The **comic** side may be
verified from published summaries instead of a page check (`research confirm --comic-from-sources`), only when the
claim carries **quoted findings from at least two approved sites, at least one of them the Grand Comics Database,
Wikidata or Open Library**; the worker re-checks this rule before verifying. A source's type comes from its site,
never from the model's label. Such claims record a scene locator, not a page or panel.
**No exact wording from the comics**: briefs paraphrase, Kristen never quotes comic dialogue or captions, and nothing
on screen reproduces comic text. Claims about exact wording or fine visual detail can't be verified this way.

## Reference study (2026-11-20, owner's choice)

Agent 2 learns technique from the five inspiration Shorts (CS-REF-01…05 in the Format Playbook) through a **reference
study**: Gemini on Vertex AI (`REFERENCE_MODEL`, default `gemini-3.8-flash`) receives each public YouTube URL and Google
fetches the video itself; nothing is downloaded. It returns a style guide (hook, pacing, captions, sound, structure,
ending) and up to eight timestamped technique moments per Short, recorded as reviewed through an **AI timestamped
breakdown**. **No transcripts**: answers are paraphrased and any quote over eight words is removed, so another
creator's narration never enters Comic Spy's records or scripts. Per the Playbook, **only moments an editor approves**
(`comic-spy references approve`) enter Agent 2's lookup; decisions are final and record the editor's login. The study
runs in the render service (the only service with the Vertex key), is capped by `REFERENCE_MAX_COST_USD` (default $1)
per run, and sits under the $70/month Vertex AI spend cap. Token prices used for cost estimates are configurable.

## Agent 2 · Script (2026-11-21)

Claude Sonnet 5.5 drafts the Short from the verified claims only, the Agent 2 sections of the Format Playbook and
the editor-approved Reference Library. The Implementation Guide names **Instructor + Pydantic** for the storyboard
contract. The first build uses Pydantic with Claude's native structured outputs (`output_config.format`) and its own
validate-then-repair loop (one repair pass with the exact failed checks) instead of the Instructor library, because
Instructor's default Anthropic mode forces tool use, which Claude Sonnet 5.5 rejects (see the first live research
run). **The owner chose to keep this approach (2026-11-21)**; Instructor is not used. Checks enforced in code:
verified claim IDs only, no quote over eight words, at most 2.8 spoken words per second, the format's time target,
approved reference IDs only, labeled reconstructions on P2–P4, Kristen with an approved pose on P1 and P5.
Capped by `SCRIPT_MAX_COST_USD` (default $1). **Revisions:** the editor sends a storyboard back with
`storyboard revise --note …`; notes are permanent and record the login (migration 0009), unfinished jobs built on the
old revision are cancelled, and Agent 2 rewrites with the notes first and the previous version as context.

## Consequences

- There's no staging environment or infrastructure-as-code during the pilot (the updated guide removes `infra/iac/`). CI is kept as an extra safety net. The guide adds it "after the local pilot", but it costs nothing and catches regressions.
- Config: `ANTHROPIC_API_KEY`, `FIRECRAWL_API_KEY`, `VOICESTUDIO_URL`, `VOICESTUDIO_API_KEY`, `YOUTUBE_CHANNEL_ID`. Publisher OAuth is read only by the publisher, from `PUBLISHER_CREDENTIALS_FILE`.

## Panel illustrations (2026-11-21)

- `comic-spy images generate CS-001` (render service; `scripts/panel_images.sh`) draws each panel of the current
  storyboard with `gemini-3.1-flash-image` at 9:16, 1K (about $0.07 per image: $0.50 per million input tokens,
  $60 per million image output tokens, 1120 tokens per 1K image). Kristen's approved reference portrait goes along
  as the style anchor, plus her pose for panels where she appears.
- The prompt forbids text in the image (labels and captions are added in the render), film frames, published comic
  panels, imitating a comic artist's style, real actors' likenesses and logos. The art is an original reconstruction.
- Each image is stored write-once as an `illustration` asset with a **pending** production clearance. The editor
  approves (cleared) or rejects with a note (`cs images approve|reject`); a rejected panel is redrawn on the next run
  and told what to fix. `cs images sheet CS-001` builds `build/images/CS-001/index.html` to look at them.
- Limits before each request: the spend guard above, and at most `MAX_IMAGE_ATTEMPTS_PER_PANEL` (default 3) requests
  per panel per storyboard revision. Failed requests count, with their cost.
- **Shot guide** (2026-11-20, owner's choice): `app/composition.py` holds Comic Spy's composition rules in our own
  words (one beat per panel, shot type chosen by the panel's job, importance shown with hold time and scale, lead
  the eye to the next beat) and a default shot per panel: P1 medium on Kristen, P2 wide establishing, P3 close-up
  on the claim's detail, P4 stacked screen-over-comic at matching angle and scale, P5 close medium on Kristen.
  Agent 2 writes each panel's framing from it; the image prompt uses it when the art direction doesn't name a shot.
- **Content-filter blocks** (2026-11-21): Google blocked CS-001 P5 (`IMAGE_PROHIBITED_CONTENT`, about $0.002). The
  per-panel cap now counts drawings, not blocked requests (hard ceiling: twice the cap in requests; every request
  still counts toward the spend guard). Kristen's panels no longer name the film or comic in the prompt, and
  `--direction` lets the editor redraw one panel from a rewritten art direction, e.g. without character names.

## Kristen's voice (2026-11-21)

- `scripts/voice_samples.sh` (render service) has several prebuilt Gemini voices read the same script in Kristen's
  delivery style (warm, curious, brisk detective). `--episode CS-001` reads that episode's narration instead.
  `cs voice sheet` builds `build/voices/index.html` to listen; the editor approves one (`cs voice approve Sulafat`).
- Every speech request is recorded in `tts_requests` (migration 0011) with its cost. Comic Spy stops at
  `VOICE_SPEND_LIMIT_USD` (default $20). Decisions are append-only; the newest approval not since rejected is
  Kristen's voice, and narration uses that voice, model and style.
- Gemini 3.8 TTS takes the delivery style as a separate field (`speechMetadata.style`), since style words in the
  text may be read aloud; if Vertex rejects that field the request is retried once without it. Older models take
  the style as a prompt prefix. Audio is stored as WAV.
- Prices are set conservatively in config ($1 in / $20 out per million tokens) so estimates err high.

## Live animatic (2026-11-21)

- `scripts/animatic.sh CS-001` re-queues the episode's animatic job; the render service builds it from the storyboard's
  **approved** panel images and **Kristen's chosen voice**, and blocks (before paying for anything) if either is missing.
- Narration: one Gemini-TTS request per beat, recorded in `tts_requests`; identical lines (text, voice, model, style)
  are reused on re-renders. Narration assets start with a pending clearance; the editor's review of the cut clears them.
- Timing: beats keep their storyboard slots, stretched when the narration needs longer (plus a 0.35 s breath), and the
  last frame holds 1 s.
- Cues: storyboard highlight effects are drawn as given. Where a beat's visual note asks for an arrow, circle, outline
  or underline, Gemini (`REFERENCE_MODEL`) looks at the approved panel and returns the target's box, the word to
  appear on and an optional label. A cue it can't place is left out and logged.
- Video: 1080x1920, slow push-in per panel (stronger on the reveal), source labels and the reconstruction tag,
  captions burned in above YouTube's buttons and written as WebVTT, H.264 + AAC. `cs render fetch CS-001` copies it to
  `build/renders/CS-001/`.

## Editor feedback on the first CS-001 animatic (2026-11-21)

- **No big source labels on screen.** A small "Illustrated reconstruction" tag sits in the top-left corner of the
  screen, comic and reveal panels (the Content Formatting Guide's reconstruction label); captions stay at the bottom.
  The narration names the film and the comic with their years ("In Spider-Man, from 2002" / "In Amazing Fantasy #15,
  from 1962"), and Agent 2 is told to do this from now on, using the cover date from the claims.
- **Exact edits** (`cs storyboard edit CS-001 --replace FIND REPLACE`): wording changes are applied word for word
  with no model call (migration 0012) and checked like any storyboard. Art directions are never edited, so images
  approved on the earlier revision carry over when a panel's purpose, art direction and Kristen pose are unchanged.
  Unchanged narration lines are reused; only edited lines are read again.

## Final cut and Agent 4 review (2026-11-21)

- **Animatic approval** (`cs render approve CS-001`, migration 0013): the editor approves the newest animatic of the
  current storyboard by its checksum. That clears the narration it used for production
  (`animatic-approval:<id>`). The final cut waits for this approval.
- **Final render**: reuses the approved animatic's narration and saved cue positions (no new model calls), adds the
  WebVTT captions file and an asset manifest listing every panel image and narration line with its clearance.
- **Agent 4** (`editorial_final`, now in the render service with the Vertex key): technical, captions and clearance
  checks as before, then Gemini (`REFERENCE_MODEL`) watches the exact video against the storyboard, the verified
  claims and a rubric (narration matches the script, facts supported, no copied material, reconstruction tag,
  cues on target, captions readable, pacing). Any failed check or defect means "revise" with the beat and owner.
  About a cent per review.
- **Release**: a passing cut shows in `cs pending`; the editor approves the exact checksum with `cs approve`. The
  private YouTube upload itself is Milestone 4.

## Private YouTube upload (Milestone 4, 2026-11-21)

- **Access:** an OAuth client of type *Desktop app* in project `comic-spy-515317`, YouTube Data API v3 enabled, and
  the Google Auth Platform app published ("In production") so the refresh token doesn't expire after 7 days (it
  does in "Testing"). The app is unverified, so Google shows a warning on the owner's one-time sign-in. Scopes:
  `youtube.upload` and `youtube.readonly` (to confirm the channel and reconcile uploads).
- `scripts/youtube_connect.sh` runs the sign-in (PKCE, loopback redirect to localhost:8765) and writes the client ID,
  secret, refresh token and channel ID to `~/.comic-spy-secrets/youtube_oauth.json` (chmod 600), mounted only into
  the publisher. It records `YOUTUBE_CHANNEL_ID` and `PUBLISHER_CREDENTIALS_FILE` in `.env`.
- **Upload:** resumable `videos.insert`, always `private` (uploads from unaudited API projects are private anyway),
  `containsSyntheticMedia: true` (AI narration and illustration), not made for kids, category Entertainment. The
  description carries the payoff line, what the art and voice are, and credit for the sources the verified facts
  came from (GCD, Wikipedia CC BY-SA 4.0; Wikidata, Open Library CC0).
- The session URL is a credential: it stays in the publisher's own volume; the database keeps a reference. A
  dropped connection marks the release `ambiguous` and the retry asks the session what arrived, then finishes or
  resumes; it never starts a second upload.
- A live episode can only be approved for release once `YOUTUBE_CHANNEL_ID` is set (no fixture channel).
- Quota: 100 uploads a day per project (YouTube's upload bucket); Comic Spy uploads one Short at a time.

## 2.5D parallax test (2026-11-21)

- Owner's choice A of three motion options (2.5D parallax; Veo image-to-video at about $0.20 per second; camera
  moves only). `scripts/parallax_preview.sh CS-001` asks Gemini (`IMAGE_MODEL`) for a grayscale depth map of each
  approved panel (white near, black far; about $0.07 each, made once per approved image, counted in the image spend
  guard, migration 0015). FFmpeg cuts each panel into background, middle and near layers by depth; they start
  aligned and then zoom and drift by different amounts, so the scene moves with depth. The approved art is never
  redrawn, and arrows, circles and labels stay where they were.
- It writes a preview file only (`build/renders/<code>/parallax-preview-*.mp4`), reusing the existing narration
  and cue positions. If the owner likes it, parallax becomes part of the animatic and final render.

## Veo-animated panels test (option B, 2026-11-21)

- `scripts/veo_preview.sh CS-001 [--panel P4 ...]` has Veo (`VIDEO_MODEL`, default `veo-3.1-fast-generate-001`,
  us-central1, 720p, 9:16, video only) animate each chosen approved panel from its image, with a prompt to keep the
  art, characters and composition and add only gentle motion suited to the panel (Kristen blinks and her tail
  sways; screen and comic moments play out slowly; the stacked reveal stays still with small movement). Veo 3.1 Fast
  video-only at 720p was $0.08 per second; estimates use $0.10 and stop at `VIDEO_SPEND_LIMIT_USD` (default $20).
  Clips are made once per panel image, model, prompt and length (migration 0016).
- A preview file only, reusing the narration, captions and cue positions; panels not animated use parallax (if
  they have depth maps) or the push-in. Arrows and circles were placed on the still image, so they may drift off
  moving targets; that's part of what the test shows.

## Production knowledge: briefings, work summaries and lessons (2026-11-22)

- The owner chose a store inside the existing PostgreSQL over GBrain (a separate Bun/TypeScript service with its own
  database and embedding keys). The database image is now `pgvector/pgvector:0.8.0-pg16` (same major version, so the
  existing volume carries over) and migration 0017 adds the store. GBrain remains an option if the store outgrows this.
- Sources: the Format Playbook, `KNOWLEDGE_DOCS` (default `docs/plan/ai_production_workflow.md`, build notes
  skipped), the composition rules and approved lessons are **rules**; vault episode summaries, editor notes, review
  defects, rejected claims and rejected art, and agents' work summaries are **context**. Each passage has a stable ID
  (`playbook:choose-the-format`, `L-0007`, `note:review-12`).
- Search: keyword (PostgreSQL full text) plus meaning (Vertex `gemini-embedding-001`, 768 numbers, exact cosine
  search), merged by reciprocal-rank fusion; approved lessons, house rules and context are ranked separately so a few
  lessons aren't drowned out. Embeddings are made only in the render service (the only holder of the Vertex key)
  during `scripts/knowledge_sync.sh`, including one stored search per episode and briefed stage, so production
  workers search by meaning without the key. If search fails, the briefing says so and the agent works from the
  playbook. Embedding price is set at $0.15 per million tokens (`EMBED_USD_PER_MTOK`).
- Enforcement (owner's request): the briefing goes into the agent's instructions with an order of authority (editor
  notes, then hard rules, then playbook and plan, then lessons). Research, script and Agent 4 must return a
  `work_summary` (what I did, key decisions, problems and fixes, a report on every briefed rule as applied or
  not_relevant with a reason, an optional lesson, open issues); an incomplete one gets one repair pass and then
  blocks the job. Agent 4 gets the script agent's rule report and a `rules_followed` rubric check. Measurable rules
  stay in code. Code-only stages get a summary written from the job log. Summaries are permanent, feed the next
  agent's handoff and the vault episode note.
- Lessons: proposed in work summaries (or added by an editor), approved, reworded, rejected or retired only by an
  editor (database-enforced), mirrored to `vault/lessons/`. Which passages each job was briefed with is recorded
  (`knowledge_uses`), so a result can be traced to the lessons behind it.

## Animation course, Phase 2: study notes (2026-11-22)

- The owner approved the study plan (`docs/plan/animation_course.md`) and, at Gate 1, the catalogue
  `data/course/pixar_in_a_box.yaml`: 189 available Pixar in a Box videos (official Pixar, Khan Academy and Khan
  Academy Labs uploads, 9 h 51 min), listed from YouTube playlist PLP8UjARyH0gV5JUFrCeWQTpvt959NhfNH.
- `scripts/course_watch.sh` has Gemini (`REFERENCE_MODEL`, render service) watch each video by its public YouTube
  link, four at a time, core modules first. Notes (`course_notes/1`: summary, key ideas with m:ss, applications for
  Agents 2, 3 and 4, other modules, on-screen examples) are checked, quoted spans over 8 words removed, and stored
  permanently with their cost (migration 0018); failures are stored with the reason and re-watched on the next run.
  Viewings stop at `COURSE_SPEND_LIMIT_USD` ($15, all viewings ever); the estimate is about $4.
- Notes are indexed by `knowledge sync` as context for the agents they apply to; lessons with nothing for any agent
  stay out of briefings. `cs course export` writes one Markdown file per module for Phase 3.

## Animation course: M3 cards and the first practice run (2026-11-22)

- `data/course/cards/M3.yaml` holds the twelve M3 Animation cards (status proposed; the editor reviews them in the
  Gate 2 doc). Practice runs may use proposed cards; real Shorts use approved cards only after graduation.
- The owner asked to see a video made with the course, so R1 and R2 were built now, behind a motion plan that only
  practice runs pass: `live_render.Motion` (move, strength, drift direction, ease, still beat, settle, cue style).
  Moves follow an S-curve (or ease-out), wait and settle as planned, and drift with the line of action; planned
  moves work at 2x size (2700x4800), which cuts zoompan's whole-pixel shimmer by about 60% (771 MB peak for a
  3-layer parallax segment). Rings and arrows settle in (snap: 60% -> 110% -> 100% in 0.2 s; draw: ease-in over
  0.35 s) and fade out; their labels fade in just after. Without a plan the renderer is unchanged.
- `scripts/course_practice.sh CS-001 M3`: Agent 2 (Claude) plans motion with the cards as rules and must report on
  every card; Agent 3 renders a preview from stored inputs (nothing paid) plus a side-by-side with the current
  cut; Agent 4 (Gemini) grades each card (pass at 80% of applicable cards). Running it again gives Agent 2 Agent 4's
  failed cards (the redo). Stored in `course_practice` (migration 0019); about 5 cents a run.
- Second practice run (owner, after the first looked the same as the current cut): moves can now be aimed. Agent 2
  names what a push_in ends on or a pull_out starts on; Agent 3 has Gemini find it in the panel art and the camera
  travels there (zoom 15/25/40%). Agent 2 may animate up to two panels with Veo clips (cards C-M3-11 and 12 in the
  prompt; about $0.08 per second, reused when unchanged). Agent 4 must also judge the cut against the current one
  (described, not shown: the owner asked for no side-by-side); a pass needs 80% of applicable cards and "better" or
  "clearly better".

## Motion comic and natural character movement (2026-11-22)

- Owner: "movement in each scene that matches the narration … like a comic book" (chose word-timed camera and comic
  effects, action effects, sound words, transitions, narration boxes), then "natural movements of every character
  in each scene" (chose Veo on all five panels with the comic camera on top).
- `app/workers/comic.py`: shot beats tied to phrases Kristen says (matched word for word in that panel's lines),
  one eased camera path per panel, jolts that die out in 0.3 s, speed lines, impact bursts and sound words placed on
  the target inside the safe area, comic narration boxes, panel borders, slide/wipe/iris transitions that keep each
  panel on its narration time. Fonts: Bangers and Comic Neue (SIL OFL).
- Every panel's characters are animated by Veo from the approved art, from Agent 2's per-character directions (camera
  held still; faces, glasses, lettering unchanged). Agent 3 has Gemini check each clip for warping and falls back to
  the still panel if it fails. A clip is slowed at most 1.15x, then holds its last frame; the comic camera runs over
  it. About $3-4 the first run; clips are reused when the directions don't change. Practice runs only.


## Kristen walks through the scene (2026-11-22)

- Owner: "did the agents learn the skills to make it where kristen is walking through the scene narrating" (no:
  image-to-video can only animate what is drawn, and Kristen is drawn only in P1 and P5). Chose Veo 3.1
  reference-to-video ("Ingredients to Video") plus a Module 7 course on host staging, tested on CS-001 P2-P4.
- Veo can't combine a first frame with reference images, so a Kristen panel is a new 8-second shot made from three
  asset references: the panel's approved art (the scene) and her approved poses `reference_portrait` and
  `walking_toward_camera` (cleared Kristen references only). `veo-3.1-fast-generate-001`, 9:16, video only;
  $0.80 a clip at the configured $0.10/s, inside `VIDEO_SPEND_LIMIT_USD`. Migration 0020 records the reference
  assets with each clip so a clip is reused only when they match.
- Agent 2 stages her in every panel she isn't drawn in (`host`: entrance, action on the narration, what she must
  never cover); there the clip stages the shot, so beats hold the camera with no effects or sound words, and the
  panel's arrows and circles are left out (they were placed on the old art). Agent 3 checks the clip for her look,
  cat-like walk, warping and covering the evidence, and falls back to the still panel if it fails. Agent 4 grades
  COMIC-5 "Kristen walks through the scene, narrating". Practice runs only.
- Trade-off to judge on the first run: the scene is Veo's re-creation of the panel, not the approved art itself.

## Kristen walks as a cut-out (2026-11-23)

- CS-001 M7 practice with Veo: Kristen's face and glasses warped in every image-to-video clip, her
  reference-to-video shot walked her upright, a panel was refused for copyright even without names, and the
  $20 video limit was spent with almost no usable clips.
- The owner supplied "Kristen Animation References": 20 white-background images (seated poses, expressions,
  walk frames from four sides). `scripts/kristen_cutouts.py` removes the backgrounds and scales them to one size
  (`assets/kristen/cutouts/`, with `poses.yaml`).
- `app/workers/host_walk.py` walks her through a panel as a cut-out on the panel's own art: two walk frames that
  change with distance (no skating), a dip on each contact, a slow-down into the stop, a contact shadow, then a
  held stop pose facing the way she walked. Agent 2 picks enter_from, stop_at and stop_pose; Agent 3 moves the
  stop to the other side if Gemini finds the evidence there. Arrows and circles stay (same art).
- Veo is off by default in practice runs (`scripts/course_practice.sh CS-001 M7 veo` turns it on for the other
  panels' characters). The reference-to-video code stays for later.
