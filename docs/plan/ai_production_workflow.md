Comic Spy produces Kristen-led YouTube Shorts that compare a specific
screen moment with a verified comic detail. Round 1 uses original
illustrated panels to show both versions and explain what the comparison
reveals about the character. The first build takes one numbered topic
from research through a rough animatic and an approved vertical render.

## Editorial patterns for the five panel template

  -----------------------------------------------------------------------
  **Section 1 format**      **What the system prepares**
  ------------------------- ---------------------------------------------
  Blink and You'll Miss It  One brief visual detail, a cue for where to
                            look, and an annotated reveal.

  One Question, One Reveal  A specific opening question, the evidence,
                            and a single clear payoff.

  One Movie, Five Details   Five individually verified details from one
                            film, sequenced for variety and clarity.

  Details That Tell the     A visual observation and original commentary
  Story                     about how it serves the story.

  Same Movie, Different     A side-by-side comparison with the releases
  Version                   or versions labeled and verified.
  -----------------------------------------------------------------------

## How we use the five reference videos

Use the reference videos to study hooks, pacing, reveals, and visual
cues. Apply useful techniques to the Round 1 five-panel template. Verify
the screen and comic sources for each episode and assemble the finished
Short from original illustrations.

## Where autonomy starts

The production queue owns every episode from pitch to performance
review. A scheduler checks upcoming slots and starts the next eligible
job. During the pilot, an editor approves every finished Short. Once the
workflow is reliable, standard episodes with verified claims and
approved assets can follow standing publishing rules, while exceptions
go to the editor.

## Round 1 queue and source exceptions

Load Shorts 001--125 from the Content Formatting Guide. Finish each
character playlist in order: Marvel, DC Comics, Image Comics, IDW
Publishing, and Dark Horse Comics. Keep Mark Grayson topics on hold
until a matching Movieclips upload is found or the lead approves Prime
Video as an exception.

[Comic Spy Content Formatting
Guide](https://chatgpt.com/library?file_id=libfile_79c1f5e1db8c8191b7b775817adeb90c&account_id=personal)

# From Idea to Finished Short

  -----------------------------------------------------------------------
  **Stage**             **Automatic work and handoff**
  --------------------- -------------------------------------------------
  1\. Assign a slate    Load the numbered episode, source clip,
  topic                 character, and comic lead. Reuse verified clip
                        context across distinct comparisons.

  2\. Verify both       Record the screen timestamp, comic issue and
  sources               continuity, reproducible locator, and one
                        supported comparison.

  3\. Write and         Write Kristen's question and answer. Deliver five
  thumbnail             numbered panels with source labels, pose
                        references, illustration directions, and holds.

  4\. Review the rough  Assemble rough panels and temporary narration.
  animatic              Check phone-size readability and evidence order
                        before making finished art.

  5\. Assemble the      Use original illustrated panels, Kristen's
  final Short           narration, captions, transitions, and approved
                        music. Export a vertical MP4 and asset manifest.

  6\. Review the        Check reading order muted and narration with
  finished cut          sound. Record the approved revision or identify
                        the exact panel that needs revision.
  -----------------------------------------------------------------------

## First episode from the Round 1 slate

Start with Short 001, Peter's first dodge against Flash in Spider-Man
(2002). Verify the exact moment in the linked Movieclips upload and the
proposed Amazing Fantasy #15 comparison. Build a rough five-panel
animatic with temporary narration. On a phone, check that viewers can
follow Kristen's question, distinguish the two versions, and explain
what the comparison reveals about Peter. The Uncle Ben example in the
guide demonstrates the format.

## How we build the first version

Use a scheduled Python or low-code workflow, one production database,
private media storage, a language model for research and scripting, a
text-to-speech service, and an FFmpeg rendering worker. Build one
vertical template first and keep the scene-by-scene instructions
structured so other formats can use the same renderer.

# Agent 1 Research and Fact Checking

Agent 1 verifies both sides of a Round 1 comparison. The Fullstack Agent
supplies the episode ID, character, Movieclips lead, screen moment to
verify, and proposed comic anchor.

## Find the screen moment and comic evidence

Start from the linked Movieclips lead. Confirm the title and relevant
timestamp or scene locator. Reuse verified scene context for topics
grouped by source clip, then locate the distinct evidence for each
Short. Use dzhng/deep-research when a source or locator needs
investigation. \[5, 6\]

Verify the comic title, issue, continuity, and a reproducible page,
panel, or scene locator. Identify Mirage and IDW separately for
Leonardo. Capture what each source shows and which moment or action
supports the comparison.

## Verify what the comparison supports

For Short 001, verify Peter's first dodge and the comic moment about his
reflexes. State the exact comparison the sources support. Describe a
thematic parallel as such. Narrow or hold the topic if either source
omits the key detail or two planned Shorts would make the same point.

## Hand off a brief with both sources

Return the episode ID, claim IDs, screen and comic locators, source
labels, and the supported comparison. Separate observations from
interpretation. Mark unresolved evidence needs_research with the
specific gap and route it to the lead.

Use source clips and panels for research. Give Script the verified
details for original illustrated reconstructions and record any separate
asset clearance requirements.

# Integrate the Deep Research Repository

## Call the research function from a small wrapper

Pin a reviewed upstream commit and keep the TypeScript integration in
the Comic Spy workspace. Have Agent 1 call a small noninteractive Node
wrapper around the exported deepResearch() function. The wrapper accepts
the episode ID, exact question, known cut or clues, and search limits.
It returns structured JSON for the episode record. Start with one search
round and expand only when the first pass leaves a specific gap. The
upstream CLI asks follow-up questions and writes a text report. \[5, 6\]

## Keep sources attached to findings

The upstream implementation returns learnings and visited URLs as
separate lists. Adapt the result-processing step to retain one record
per finding with its source URL, supporting excerpt, source type, and
any release or timestamp clue. Prefer firsthand sources, keep
conflicting evidence visible, and record missing or failed searches
separately from successful searches that found no useful leads. A URL
alone cannot establish which claim it supports. \[6\]

Keep Firecrawl and model credentials in the runtime environment. Log the
search outcome against the episode ID so the lead can see whether to
retry, use the footage index, or ask for a source. Agent 1 assigns
verification status only after checking the underlying evidence.

## Pilot the integration with paired sources

Use Short 001 and two additional slate topics with known evidence.
Include a plausible comparison that the sources do not support. Test a
search timeout and a missing comic or screen source. Report the blocker
without marking the comparison verified.

Review the results against a human-checked answer key. Track how often
Agent 1 finds the scene, how often it marks an unsupported claim
verified, and the time and search cost per brief. Use the results to
decide when to expand the clip catalog or index full films.

## Repository references

\[5\] Project setup and usage • github.com/dzhng/deep-research

\[6\] Research function and result handling •
github.com/dzhng/deep-research/blob/main/src/deep-research.ts

# Agent 2 Script and Storyboard

Agent 2 owns Kristen's narration and the numbered storyboard. It
receives the episode ID, verified screen and comic evidence, source
labels, and the approved Kristen narrator reference.

## Use the Format Playbook and Reference Library

Use the Content Formatting Guide's five-panel sequence for Round 1.
Record the format ID and playbook version when using an editorial
pattern. Retrieve one or two useful timestamped techniques and record
references_used. Record reviewed GBrain lesson IDs separately when they
influence the storyboard.

Start with the five selected inspiration videos. For any video we have
permission to process, extract timestamped frames with FFmpeg and obtain
captions or a transcript. Analyze ordered frames and narration for
setup, hook, reveal, and visual cues. Sample more densely around fast
edits. When only a transcript is available, record visual details as
unknown. Store each useful moment with its reference ID, source,
timestamps, format tags, and the technique it demonstrates.

## Thumbnail the comparison before finished art

Thumbnail five panels in order: Kristen's question, screen setup, comic
evidence, comparison reveal, and character payoff. Mark the viewer's eye
path and where the edit should pause. Use an inset or a push-in for
small details. Stack Screen and Comic panels when viewers can read both
on a phone.

Use Kristen's approved pose references where they guide attention.
Walking toward camera can introduce the question, and reading a comic
can introduce the issue. Let Kristen stay in voiceover during a dense
evidence beat. Keep her natural four-legged proportions and approved
costume consistent.

## Hand off the numbered storyboard

Return a versioned JSON record containing each panel ID and purpose,
Kristen's line and pose if visible, both source labels where relevant,
claim IDs, evidence locators, illustration and framing directions, edit
timing, planned hold, captions, and transitions. Label reconstructions.
Production asset IDs refer to the approved artwork and other media used
in the Short.

Store inspiration technique and affected panel in references_used. Route
missing evidence as needs_research and missing production visuals as
needs_assets. Send a complete storyboard to Agent 3 as
ready_for_production for the rough animatic.

# Integrate the Instructor Repository

## Generate the script and shot list with one schema

Use Instructor in Agent 2's Python worker to generate typed output with
a Pydantic schema. We chose it because the background job can produce
the exact fields Agent 3 consumes, validate their structure, and retry
when validation fails. Keep the Format Playbook as the source for format
rules and timing targets.

## Validate footage and evidence against the episode

Match factual narration and illustrations to both verified sources.
Check that the labels identify the film and comic issue on first
appearance. Resolve existing production asset IDs, describe required
original illustrations, and verify that the comparison answers the
opening question.

## Pilot every format with and without references

Run one verified brief per format through the worker with and without
reference retrieval. Compare whether Agent 3 can execute the directions
directly, whether the reveal is easier to see, and whether Editorial
requests fewer revisions. Test a missing claim and a missing asset to
confirm that the correct agent receives an actionable blocker. Add
successful Comic Spy examples to the catalog once editorial notes and
performance results are available.

## Repository and workflow references

Instructor • github.com/567-labs/instructor

Comic Spy Format Playbook •
chatgpt.com/library?file_id=libfile_190aa52935f08191befd5ecae57ba173

# Agent 3 Video Production

Agent 3 owns the rough animatic and finished Short. It receives Agent
2's numbered panels and the Kristen reference. It prepares original
screen and comic illustrations, arranges them vertically, and mixes
approved music with narration.

## Prepare media and time the edit

Create a rough five-panel animatic for phone review using thumbnail art
and temporary narration. Check reading order, holds, and labels before
making finished illustrations. For the final cut, use Kristen's recorded
narration to time captions, framing cues, and transitions. Label
reconstructions and give the evidence enough time on screen to read.

## Hand off the exact render

Send the animatic for review with panel IDs before finishing artwork.
Hand off the final 1080 × 1920 MP4, separate captions, technical checks,
storyboard revision, and exact asset manifest to Agent 4. Flag missing
assets or a panel that cannot be executed as specified.

## Integrate the FFmpeg Repository

Use a pinned FFmpeg build and a Python worker that translates shot-list
fields into render instructions. We chose FFmpeg because it can trim,
crop, overlay captions and graphics, mix audio, and export the vertical
Short in a background job. Start with one template and reuse it across
the five formats.

Use ffprobe to inspect dimensions, duration, and stream presence. Run a
decode check and verify caption cues fall within the finished timeline.
Record the FFmpeg build and settings with each render. Reuse completed
media during retries and keep the exact build identifiable for licensing
review if it is distributed.

## Pilot the animatic and final render

Start with Short 001. Check that the rough panel order reads at phone
size, then render the finished illustrations with captions, narration,
and approved music. Test a missing asset and a corrupt file so an
incomplete render stops before final review.

## Repository and workflow references

FFmpeg • github.com/FFmpeg/FFmpeg

Filters • ffmpeg.org/ffmpeg-filters.html

ffprobe • ffmpeg.org/ffprobe.html

# Agent 4 Editorial Quality and Rights

Agent 4 owns independent review of the finished Short. It receives the
exact render, verified claims, script, production asset manifest, and
any affiliate materials.

## Review the reveal and check rights

Watch muted to check panel order, phone-size legibility, source labels,
and reconstruction labels. Watch with sound to confirm Kristen's
narration matches the evidence and the final line answers her opening
question. Check the exact illustration and audio assets against their
approval records and review any affiliate disclosure.

## Hand off a decision tied to the render

Record pass, revise, or hold with the exact revision, panel ID or
timestamp, reason, and next owner. Animatic approval lets Production
finish the panels. Final human pilot approval applies to the exact final
render and checksum. Route unsupported comparisons to Research or Script
and unreadable or mistimed panels to Production.

## Integrate the Inspect AI Repository

Use the same production review worker during evaluation. In production,
reuse FFmpeg to extract evidence frames and Instructor to validate the
decision record. Use Inspect AI to score the worker against
editor-labeled cases. We chose it for custom scoring of the status,
defect identified, and owner selected. The human editor gives final
release approval during the pilot.

## Pilot clean cuts and deliberate defects

Test a clean cut alongside missing comic evidence, a misleading payoff,
a cropped-out reveal, a missing reconstruction label, missing clearance,
and a missing affiliate disclosure. Track false passes and re-run the
evaluation when the review rules change.

## Repository and workflow references

Inspect AI • github.com/UKGovernmentBEIS/inspect_ai

Custom scoring • inspect.aisi.org.uk/scorers.html

# Agent 5 Publishing and Growth

Agent 5 owns uploads, the release calendar, and YouTube reporting. It
receives the approved render, episode number, publisher and character
playlist, metadata, captions, slot, and approved affiliate instructions
when applicable.

## Upload privately and schedule the approved version

Match the file to final human pilot approval. Upload privately, save the
upload session and video ID, confirm processing and applicable checks,
and set a future release time when eligible. Follow the existing YouTube
Studio path for checks or release steps that require it, including while
a required API audit is pending.

## Confirm release and hand off performance

Verify the Short went live, record the actual release time, and link the
video ID to the numbered episode and playlist. Reconcile interrupted
uploads before retrying. Record comparable seven-day results by episode
and playlist, including engaged views, average percentage viewed, and
subscriber gains where available.

## Integrate the Google API Python Client Repository

Use the official Python client for the YouTube Data API and YouTube
Analytics API. We chose it because one worker can manage upload,
schedule, and reporting calls. Keep channel authorization in runtime
credentials and store the approved render revision, upload session,
video ID, publishing outcome, and reporting window in the episode
record.

## Pilot one Short from approval to reporting

Test private upload, a simulated interruption, and scheduling after
approval. Confirm that recovery creates no duplicate, the approved
version goes live in its assigned slot, and the seven-day report
attaches to the correct video ID.

## Repository and workflow references

Google API Python Client •
github.com/googleapis/google-api-python-client

Resumable uploads •
developers.google.com/youtube/v3/guides/using_resumable_upload_protocol

YouTube Analytics •
developers.google.com/youtube/analytics/reference/reports/query

# Agent 6 Amazon Affiliate and Merchandising

Agent 6 owns product discovery, affiliate materials, and reporting. It
can start in parallel once Research identifies the character. Route
proposed product wording through Script before rendering and through
Editorial before release. A Short can proceed without a product match.

## Find a product that fits the episode

Look for a relevant toy or collectible and verify the character,
variant, and Amazon product ID (ASIN). For the Judy Hopps episode,
confirm the listing contains the intended figure. Record
no_product_match if nothing fits and let the Short continue.

## Hand off the affiliate package and results

Record the ASIN, approved tracked link, disclosure, Shop the Toys
destination, and proposed call to action. Send Agent 2 any proposed
in-video wording before rendering. Send the full package to Agent 4 and
pass the approved destination to Agent 5. Monitor listing availability
and route material replacements for review. Report clicks, orders, and
commissions at the level supported by the tracking ID.

## Integrate the Python Amazon Creators API Wrapper

Use sergioteula/python-amazon-paapi once Comic Spy is eligible for
Creators API access. We chose it because the Python wrapper supports
keyword and exact ASIN lookup. Put a small adapter around it to
normalize results, handle partial responses, and check that links carry
the intended tracking ID. Keep product selection, disclosures, and
episode mappings in Comic Spy's catalog.

Start with links created through approved Associates tools and import
Associates report exports. Verify the destination before release. Use
the YouTube channel profile to direct viewers to Shop the Toys.

## Pilot three product outcomes

Test a strong match, a weak match, and an unavailable listing. Confirm
the strong match produces a complete package, the weak match can proceed
without merchandising, and the unavailable listing routes for
replacement. Verify tracking against the imported report and label
shared tracking IDs as aggregate results.

## Repository and workflow references

Python Amazon Creators API wrapper •
github.com/sergioteula/python-amazon-paapi

Creators API registration •
affiliate-program.amazon.com/creatorsapi/docs/en-us/onboarding/register-for-creators-api

Associates reporting •
affiliate-program.amazon.com/help/node/topic/GMWAK55DQX8JEK7C

# Publishing and Exception Handling

## What the system can publish on its own

After the pilot and an explicit decision to enable automatic publishing,
a standard episode can proceed when its claims are verified, each asset
is covered for the intended use, the script passes editorial rules, the
render passes quality checks, and a slot is available. Store approval
against the exact episode revision and render. Changing narration,
visuals or factual claims reruns the relevant checks.

## How a private upload becomes a scheduled release

Upload privately and save the YouTube video ID. Confirm processing and
applicable upload checks before scheduling. Where a check is visible
only in YouTube Studio, route it to the editor before release. Use the
channel's approved schedule and verify that the timestamp is in the
future. Confirm the video is live after the slot and log the result.
Upload and schedule through YouTube Studio while any required API audit
is pending. \[1, 2\]

  -----------------------------------------------------------------------
  **Exception**              **System response**
  -------------------------- --------------------------------------------
  Evidence missing or        Hold the episode, attach the unresolved
  release unclear            claim, and fill the slot from the approved
                             backlog.

  Asset clearance or         Hold scheduling and notify the editor. Swap
  platform claim unresolved  to an approved visual when it still makes
                             the point, then regenerate and recheck the
                             cut.

  Audio, caption or render   Retry the failed stage up to two times for
  error                      transient errors. Reuse completed assets and
                             route persistent failures with a preview or
                             error log.

  Upload timeout or missed   Reconcile the upload session and recorded
  slot                       video ID before another attempt. Hold
                             ambiguous uploads for review. Queue missed
                             releases for the next eligible slot.

  Issue found after release  Notify the channel owner with the episode
                             record and video ID. The owner can pause
                             scheduling and decide whether to correct,
                             unlist or remove the Short.
  -----------------------------------------------------------------------

## What the production queue stores

Each record has a unique episode ID, publisher and character playlist,
topic number, owner, screen and comic evidence links, storyboard and
render revisions, asset and rights records, approval, status, slot, and
YouTube video ID. Store the animatic decision with its revision. Workers
resume from the last successful stage and claim each job once per
revision.

# Production Memory with Obsidian and GBrain

Use a project-only Obsidian vault for episode summaries and reviewed
lessons. GBrain indexes the Markdown so the Fullstack Agent can retrieve
relevant examples before assigning work. The episode database continues
to control active status, revisions, rights records, and publishing
approvals.

## Capture what each agent learned

Add a short note to the episode handoff. Research records what located
or verified the scene. Script records the reference technique it used.
Production records fixes to framing, timing, or the render. Editorial
records the defect and how it was resolved. Publishing and Merchandising
attach channel or affiliate results when available and identify the
reporting window or tracking scope.

## Write one Obsidian note per episode

After production, the Fullstack Agent combines the handoffs into one
Markdown summary with the episode ID, format ID, tags, outcome, and
links to exact script, render, and review revisions. Add a link to later
results when they become available. Draft a separate reusable lesson
when an episode supports one, and attach the evidence and any limits.
The editor reviews the lesson before it is used as production guidance.

## Index reviewed notes and retrieve them before work

Start with GBrain keyword search on a small set of reviewed notes. Sync
after edits. For Git-backed sources, commit Markdown changes before
syncing. During the pilot the Fullstack Agent queries GBrain and passes
relevant lesson IDs and source links with the assignment. Add semantic
retrieval when keyword search misses lessons that describe the same
problem in different words.

## Test retrieval and promote repeatable lessons

Seed a case where the side-by-side reveal was unreadable on a phone and
stacked panels fixed it. In a new session, retrieve the reviewed lesson
and trace it to the episode and panel. Apply it to a later storyboard,
then compare reveal clarity and revision count before proposing a
playbook change.

Repository reference • [GBrain repository and Markdown source
setup](https://github.com/garrytan/gbrain)

# Rollout and Performance Review

  -----------------------------------------------------------------------
  **Phase**                   **What we build and how we know it works**
  --------------------------- -------------------------------------------
  1\. Automate assembly       Verify both sources for Short 001. Review a
                              five-panel animatic on a phone, then create
                              and approve the final vertical render.

  2\. Automate the production Add idea intake, supported-claim drafting,
  queue                       media generation, approval, private uploads
                              and analytics collection. Keep final human
                              review during the 28-day test.

  3\. Enable publishing for   Proposed threshold before switching on
  eligible episodes           automatic scheduling: 10 consecutive
                              reviewed Shorts without material factual,
                              rights or technical corrections. Verify the
                              real channel's upload and scheduling
                              access. Keep exceptions and post-release
                              corrections with the editor.
  -----------------------------------------------------------------------

## Round 1 pilot and publishing cadence

Start with the Short 001 animatic and approved final render, then work
through the 125-topic slate in the defined character and publisher
order. If the team runs the existing 28-day capacity test, use 56 Shorts
as a throughput target within the slate. Maintain playlist order and
resolve held source leads before assigning those episodes. Track staffed
minutes and variable cost per approved Short.

## Use results to improve the next batch

Collect comparable seven-day results for each episode. Compare engaged
views, stayed-to-watch rate, average percentage viewed and subscribers
gained where available. Use YouTube Studio for metrics that the
integration cannot retrieve. Review medians by format, annotate unusual
results, and test one change at a time, such as revealing the detail
earlier. The editor approves changes to production templates and rules.
\[3\] Link the seven-day results from the episode record to the Obsidian
summary and review any lesson proposed for reuse.

Original commentary, independently sourced claims, and cleared assets
belong in every production record. A consistent editing template should
support different stories and perspectives. YouTube evaluates reused and
inauthentic content under its monetization policies. \[4\]

## YouTube references

\[1\] Upload restrictions •
developers.google.com/youtube/data/revision_history

\[2\] Scheduling fields • developers.google.com/youtube/v3/docs/videos

\[3\] Shorts analytics • support.google.com/youtube/answer/12220281

\[4\] Channel monetization policies •
support.google.com/youtube/answer/1311392
