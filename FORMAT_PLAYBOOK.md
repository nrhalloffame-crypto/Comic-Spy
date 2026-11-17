# Comic Spy Format Playbook

**Version 1.11 · Round 1 · YouTube Shorts**

This playbook is the shared guide for the Lead Agent and Agents 1–6. Each agent uses it to see what it receives, what it hands off, and what needs to be checked before an episode moves forward. Round 1 Shorts use Kristen and five illustrated panels to compare a verified screen moment with verified comic evidence. The Lead Agent assigns the numbered topic and may specify an F01–F05 editorial pattern. Agent 2 selects a supported pattern when useful. The timing ranges are starting points for the pilot and may change after Editorial review.

## Round 1 assignment and evidence

The Fullstack Agent assigns the next eligible topic from Shorts 001–125 in the Content Formatting Guide. Keep each character playlist in its defined order within the publisher sequence: Marvel, DC Comics, Image Comics, IDW Publishing, then Dark Horse Comics. Preserve the Mark Grayson source hold until there is a matching Movieclips upload or the lead approves Prime Video as an exception.

Agent 1 receives the episode ID, character, linked screen clip, moment to verify, and proposed comic anchor. Return claim IDs and wording supported by both sources. Record the screen title, release or cut, and reproducible timestamp or scene locator. Record the comic title, issue, continuity, and page, panel, or reproducible scene locator. Identify Mirage and IDW separately for Leonardo. State what each source shows and label thematic parallels as interpretation. Flag unsupported comparisons as `needs_research` with the missing claim or locator. Use source media as research evidence and identify separate clearance requirements for any asset proposed for production.

## Before writing

1. Open `FORMAT_PLAYBOOK.md` from the shared agent workspace root for each script job. Record the playbook version and selected format ID in the episode record.
2. For Round 1, confirm both the screen and comic locators before drafting. Read the research packet. Each proposed claim needs a claim ID, film title, specific release or cut, source reference, timestamp or scene locator, and a description of what the evidence shows. For a visual reveal, require a timestamp in the identified cut or a precise, reproducible locator within the approved source asset.
3. Select the format and follow **Find and study reference moments** before drafting. Write fresh narration and commentary. Treat details found in a reference video as research leads until independently verified.
4. Map each factual statement to its claim ID. Label original interpretation in the wording with phrases such as “This makes Judy come across as…” A claim about what a filmmaker intended requires a source that supports that intent.
5. If a required claim or release is unresolved, return `needs_research` with the missing item. If the evidence is ready but essential visuals lack clearance, propose an approved original graphic where it can support the reveal. Otherwise return `needs_assets`.

## How a Short moves through production

```mermaid
flowchart TD
    Fullstack["Fullstack Agent · Episode lead"] -->|Send research brief| A1["Agent 1 · Research and fact-checking"]
    A1 -->|Verified evidence| A2["Agent 2 · Script and storyboard"]
    A1 -->|Verified subject| A6["Agent 6 · Amazon affiliate and merchandising"]
    A6 -->|Propose product and disclosure| Affiliate{"Agent 4 · Affiliate approval"}
    Affiliate -->|Approved in-video copy before rendering| A2
    Affiliate -->|Approved placement and disclosure| A5
    A2 -->|Validated shot list| A3["Agent 3 · Video production"]
    A3 -->|Rough animatic| Preview["Agent 4 · Review animatic"]
    Preview -->|Approved panel plan| Final["Agent 3 · Finish illustrated render"]
    Final -->|Exact render and checksum| A4["Agent 4 · Editorial review"]
    A4 -->|Pilot pass| Human["Human editor · Approve exact final cut"]
    Human -->|Approved revision and metadata| A5["Agent 5 · Publishing and growth"]
    A5 -->|Video ID and seven-day results| Results["Fullstack Agent · Review results"]

    classDef emphasis fill:#e0f2fe,stroke:#0369a1,stroke-width:2px,color:#0c4a6e
    class Fullstack,A6,Results emphasis
```

The Fullstack Agent’s brief includes the episode ID, film, proposed claim, and any known cut or scene clues. Agent 1 returns unresolved claims to the Fullstack Agent. Agent 2 uses the Format Playbook and any reviewed Reference Library examples when drafting.

Agent 2 can draft from verified evidence when no reviewed reference fits. Agent 6 records `no_product_match` when there is no suitable item, and the Short proceeds. A shop-only placement goes to Editorial for review and stays outside the render. If a revision is requested, the responsible agent fixes it and sends the updated work back through the affected checks before release.

## Round 1 five-panel template

Thumbnail the full Short before finishing illustrations. Mark the reading order and hold the comparison long enough to read both sources on a phone. Use the approved Kristen narrator and pose references. Keep her natural four-legged proportions and costume consistent. Kristen can stay in voiceover during dense evidence. Introduce Screen and Comic labels on first appearance, identify the film and comic issue, and visibly label illustrated reconstructions. Stack comparison panels or use sequential cuts when a split view makes the evidence too small.

| Panel | What Agent 2 writes and thumbnails |
| --- | --- |
| 1 · Kristen’s question | Ask one specific question about the screen moment. Use an approved pose when Kristen appears. |
| 2 · Screen setup | Establish the action and where to look. Label the screen source. |
| 3 · Comic evidence | Show the relevant comic moment and identify the issue and continuity as needed. |
| 4 · Comparison reveal | Show the verified connection or difference. Plan the inset, panel layout, and hold around the evidence. |
| 5 · Character payoff | Answer Kristen’s question and explain what the comparison reveals about the character. |

## Choose the format

F01–F05 guide hooks, emphasis, and reveals within the Round 1 template when the evidence supports them. F03’s five details are five separate claims, and F05’s release labels identify actual versions. For a screen-to-comic comparison, use the verified screen and comic labels. The legacy F01–F05 timing targets are editorial starting points.

| Format ID | Format | Choose it when… | Pilot target |
| --- | --- | --- | --- |
| F01 | Blink and You’ll Miss It | A quick background action, object, or visual gag is the main payoff. | 15–25 sec |
| F02 | One Question, One Reveal | A specific question creates curiosity and one piece of evidence gives a clear answer. | 20–30 sec |
| F03 | One Movie, Five Details | The same film has five distinct, verified details with visuals that read quickly. | 35–50 sec |
| F04 | Details That Tell the Story | The visual detail supports a specific observation about character, plot, or theme. | 25–40 sec |
| F05 | Same Movie, Different Version | Two identified releases depict the same moment differently and both can be verified. | 25–40 sec |

If two formats fit, choose based on the viewer’s payoff. Use F01 when the payoff is spotting something, F02 when it is answering a question, or F04 when it is understanding what a detail adds to the story. If the assigned format cannot be supported, return the reason and propose a supported alternative to the lead agent.

## Find and study reference moments

After selecting a format and before drafting, identify what the viewer needs help seeing or understanding. Tag the evidence type, such as quick motion, small prop, before-and-after change, multiple details, story implication, or release difference. Query the Reference Library by format ID and evidence type. Rank exact matches first, then consider a different format if its technique solves the same viewing problem. Prefer clear, accessible examples with a precise timestamp range. Retrieve one or two useful moments. A match can come from any movie.

For each moment, review the timestamped segment or its reviewed breakdown. Identify what the viewer sees before the reveal, what directs their eye, what marks the reveal, how long the evidence stays visible, and which words or sounds align with it. Translate the technique into original directions for this episode's verified evidence and approved assets. If no accessible moment helps, continue with the verified brief and format rules and set `references_used: []`.

### Section 1 inspiration videos

These are the five selected source videos for the Reference Library. Each video can yield multiple moments. Use the source ID as a prefix for each reviewed moment, such as `CS-REF-01-M01`. Only reviewed moments with a timestamp range and an observed editing technique enter Agent 2's lookup or `references_used`.

| Source ID | Video | Indexing status |
| --- | --- | --- |
| CS-REF-01 | [Short 1](https://www.youtube.com/shorts/KJUHWBx95sY) | Pending playback review |
| CS-REF-02 | [Short 2](https://www.youtube.com/shorts/EC2myFQB3iE) | Pending playback review |
| CS-REF-03 | [Short 3](https://www.youtube.com/shorts/E0JQD05IXzQ) | Pending playback review |
| CS-REF-04 | [Short 4](https://www.youtube.com/shorts/i88bZPaX4g0) | Pending playback review |
| CS-REF-05 | [Short 5](https://www.youtube.com/shorts/DDdx61pCSSs) | Pending playback review |

### Reference Library entry

Review the five listed videos and log as many usable moments as they support. Record a stable reference ID, source video title and URL or internal media reference, start and end timestamps, applicable format IDs, evidence type, observed setup and reveal, cue and approximate hold timing, and when the technique helps. Record whether the moment was inspected directly or reviewed through a timestamped breakdown. Build coverage across all five formats where the videos support it and leave unsupported formats without a match. Reference entries document editing techniques. Film claims still go through Agent 1, and production media uses approved assets.

## F01 · Blink and You’ll Miss It

- **0–3 sec — Hook.** Name the film or establish the scene and tell viewers where to look. Example hook pattern — “Watch the doorway as everyone leaves.”
- **3–8 sec — Setup.** Show enough of the moment for viewers to orient themselves. Keep the area of interest visible in the vertical frame.
- **8–17 sec — Reveal.** Replay, crop, freeze, or highlight the exact motion or object. Name what viewers can see in plain language.
- **17–25 sec — Payoff.** End with a short observation that adds something to the visual gag, or end immediately after the reveal if it stands on its own.

**Visual reference guide.** Study how the edit establishes the frame before drawing attention to a fast movement or small object. Use a cue when viewers might look in the wrong place and a tighter replay when they need another look. Specify the framing target, source range, action onset, cue type and position, and the replay range and speed if used.

**Inspiration video** · [Short 1 (CS-REF-01)](https://www.youtube.com/shorts/KJUHWBx95sY)

**Ready when** the key moment can be identified quickly at phone size and the highlight lands as the narration calls it out.

## F02 · One Question, One Reveal

- **0–3 sec — Question.** Ask one concrete question about what happens, changes, or appears in the scene.
- **3–10 sec — Context.** Give the viewer enough information to understand the question and make a guess.
- **10–20 sec — Answer.** Show the evidence and answer the question directly in narration and captions.
- **20–30 sec — Payoff.** Add a brief observation if it deepens the answer. Cut redundant recap.

**Visual reference guide.** Study the cut from a question to the evidence that answers it. Use a setup shot if the answer needs context. Specify the setup and evidence ranges, the visible answer, the narration phrase the reveal aligns to, and the hold after the answer appears.

**Inspiration video** · [Short 2 (CS-REF-02)](https://www.youtube.com/shorts/EC2myFQB3iE)

**Ready when** the verified evidence answers the exact question posed in the hook. For a transformation, match the before and after views and identify the visual change.

## F03 · One Movie, Five Details

- **0–3 sec — Promise.** Name the film and promise five details.
- **3–42 sec — Five reveals.** Open with a detail that reads quickly. Vary the next three by subject or visual rhythm. Reserve the strongest remaining surprise for #5. Give each item its own claim ID, locator, and short visual cue.
- **42–50 sec — Finish.** Let the fifth reveal serve as the ending. Use a brief closing line only if it adds an observation or invites a specific response.

**Visual reference guide.** Study how distinct reveals are separated and given enough time to register. Use numbering when it helps orient viewers. Give each item its own edit range, source range, on-screen cue, and claim ID. Identify which item closes the Short and where each transition lands.

**Inspiration video** · [Short 3 (CS-REF-03)](https://www.youtube.com/shorts/E0JQD05IXzQ)

**Ready when** the five details are distinct, each has independent support, and the visuals are readable at the planned pace. If fewer than five pass, return the gap or pitch a single-detail episode.

## F04 · Details That Tell the Story

- **0–4 sec — Hook.** Introduce the scene and the detail that makes it worth revisiting.
- **4–13 sec — Observation.** Show the specific action, prop, or framing choice and state what is visible.
- **13–30 sec — Interpretation.** Explain how that detail shapes a viewer’s understanding of the character, scene, plot, or theme. Connect the interpretation to something concrete in the film.
- **30–40 sec — Payoff.** Finish with the clearest implication for the scene or character.

**Visual reference guide.** Study an edit that lets viewers see the detail before hearing its story implication. Use a visual transition where the narration moves into interpretation. Specify the observation shot, the line that begins commentary, and the supporting footage or approved graphic for each point.

**Inspiration video** · [Short 4 (CS-REF-04)](https://www.youtube.com/shorts/i88bZPaX4g0)

**Ready when** an editor can point to the evidence for the observation and identify which sentence is Comic Spy’s interpretation.

## F05 · Same Movie, Different Version

- **0–4 sec — Hook.** Identify the movie and the moment that differs.
- **4–14 sec — Establish both versions.** Show each release with its verified label. Include year, market, platform, or cut name when that identifies the source.
- **14–28 sec — Compare.** Use matched frames, sequential cuts, or a readable side-by-side. Keep the labels visible and call out the exact difference.
- **28–40 sec — Payoff.** Explain what changes for the viewer. Include a reason for the change only when a reliable source supports it.

**Visual reference guide.** Study how clear labels and matched framing expose a difference. Use side-by-side when both details remain legible on a phone and sequential cuts when either needs more space. Specify both source ranges, verified release labels, matching action or frame, display order or layout, and when to cue the difference.

**Inspiration video** · [Short 5 (CS-REF-05)](https://www.youtube.com/shorts/DDdx61pCSSs)

**Ready when** both releases are identified, both locators are reproducible, and the comparison shows the same story moment.

## Technique example · Judy Hopps between tickets

This example demonstrates a visual technique. Use Short 001 below for Round 1 acceptance.

**Format:** F02. **Status:** `needs_research` until the researcher identifies the cut and verifies the moment.

| Beat | Sample narration | Shot direction |
| --- | --- | --- |
| Hook | “What does Judy Hopps do between parking tickets?” | Establish Judy on her parking enforcement route using an approved visual. |
| Reveal | “Watch her head just before she crosses. She checks both ways.” | If verified, hold long enough to show both movements and highlight them as they happen. |
| Commentary | “It’s a small moment that makes her come across as a cop who follows the rules even on parking duty.” | Let the end of the action play, with captions timed to the commentary. |

The example is a draft pattern. Replace its reveal if the identified scene does not support the wording. A claim about jaywalking or creator intent would require its own evidence.

### From reference technique to render instructions

This illustration uses planned Short timings. Agent 1 still has to verify the film cut, crossing locator, and exact action. Replace bracketed fields with verified values and approved asset IDs before production.

| Short timing | Agent 2 direction for Agent 3 |
| --- | --- |
| 00:00–00:03 | Use [approved setup asset and source in/out]. Frame Judy and the curb in 9:16. Ask the hook while establishing her position. |
| 00:03–00:10 | Use [approved crossing asset and source in/out]. Play at normal speed and frame the curb and Judy’s head. Preserve both verified turns in the cut. |
| 00:10–00:16 | If the normal-speed action needs emphasis at phone size, use the same approved clip with [replay source in/out] and a tighter crop centered on Judy’s head. Put the highlight beside her head at [first turn source offset] and align the answer phrase to the replay. If the first view is clear, use that view as the reveal and revise the beat timings before handoff. |
| 00:16–00:23 | Hold the end of the crossing with [approved asset and source in/out]. Caption the commentary as interpretation and align captions to the recorded voiceover. |

The technique is to establish the viewer's eyeline, show the movement in context, and replay it when needed. The film claim stays attached to its verified claim ID. Add a reference ID to the episode only after applying a technique from a real indexed moment.

## Agent 2 handoff

Send the lead agent an episode record with these fields. Planned times guide production. Caption timing is finalized against the recorded narration.

| Field | Required contents |
| --- | --- |
| Episode | Episode ID and slate number, revision, publisher and character playlist, screen release or cut, comic issue and continuity, format ID when used, playbook version, and target duration. |
| Round 1 storyboard | Five numbered panels in a versioned Instructor/Pydantic JSON record. For each panel record the purpose, Kristen’s line and pose if visible, source labels, claim IDs and locators, illustration directions and reconstruction label, framing, hold, captions, and transition. |
| Reviewed lessons | Record the GBrain lesson IDs and source links that influenced the storyboard separately from inspiration references. |
| Editorial | Original hook, full narration, payoff, and two accurate title options. |
| Shot list | Beat ID and order, planned Short start/end, exact voiceover, claim IDs, evidence locator, approved production asset ID and source in/out or original graphic instructions, framing and layout, and timed caption, highlight, replay, and transition directions where applicable. Use source-relative times for asset cuts and Short-relative times for the edit. |
| `references_used` | Array of entries with `reference_id`, `technique`, and `beat_id`. Use an empty array if no reference informed the edit. Keep render directions on the shot-list beat so Agent 3 can execute the edit directly. |
| Evidence | Claim IDs matched to exact script lines, source links or internal evidence references, and separate labels for observation and interpretation. |
| Asset notes | Clearance reference for proposed footage, stills, music, and voice assets, or the specific replacement or clearance needed. |
| Status | `ready_for_production`, `needs_research`, or `needs_assets`. For a hold, include the blocking claim or shot and what would resolve it. |

Before marking an episode `ready_for_production`, read the voiceover aloud, confirm the hook pays off on screen, check the verified claim and asset references against the shot list, and make sure important details and captions fit the vertical frame. During the pilot, the finished Short goes to the editor for approval. After comparable seven-day results are available, the lead agent can propose one change at a time, such as an earlier reveal. The editor approves playbook revisions before agents use them.

## First build and pilot check

Use Short 001 first. Verify Peter’s dodge against Flash in *Spider-Man* (2002) in the linked Movieclips lead and the proposed *Amazing Fantasy* #15 anchor before scripting. Review the rough animatic on a phone. Finish the cut, record the human editor’s approval against its checksum, and verify that research, storyboard, asset manifest, captions, and render links resolve. Rehearse missing evidence, a corrupt asset, and a checksum mismatch. Each should identify its owner and block the affected revision. Test private upload recovery without a duplicate, the scheduling pause, and retrieval of a reviewed lesson in a fresh session. Run a second queued episode before broader pilot use.

Index reviewed moments from the five listed videos and connect reference lookup to Agent 2 after format selection and before drafting. For each format, take one verified brief and produce two shot lists from the same evidence and approved assets, one with lookup and one without, wherever the library has a usable match. Have Agent 3 record whether the directions were executable without clarification. Have Editorial compare whether the reveal reads at phone size and count requested revisions. Record formats without a usable match as coverage gaps.

## 3. Video Production

**Owner:** Agent 3. Render the approved shot list in FFmpeg, then use each preview and Editorial decision to improve future renders.

### Animatic and final delivery

Build a rough five-panel animatic using thumbnails and temporary narration. Send it to Agent 4 with panel IDs to review reading order, holds and labels before finishing the original art. Then align captions, framing cues and transitions to Kristen’s recorded narration and mix approved music with it. Export the final 1080 × 1920 MP4 and separate captions. Run ffprobe for dimensions, duration and streams, decode the MP4, and verify caption timing. Register the storyboard revision, FFmpeg build and settings, technical checks, render checksum, and exact asset manifest with clearance and provenance.

### Shared render instructions

Every effect identifies the beat, approved asset ID, source timebase, and start and end in the Short. Use source-relative times for footage and Short-relative times for output. When a cue aligns to narration, record the exact phrase and resolve it to a timestamp against the recorded voiceover. Use normalized coordinates from 0 to 1 with the origin at the top left. Mark whether coordinates refer to the source frame or the output after cropping.

| Effect | Required fields |
| --- | --- |
| Crop | Source in/out, framing target and bounding box, output aspect ratio, and crop bounds or timed keyframes for a moving subject. |
| Highlight | Target bounds or tracked positions, cue type, style, Short in/out, and narration anchor if used. Define the overlay position after the crop and check that it leaves the evidence readable. |
| Replay | Source in/out, playback speed, framing target and crop bounds, Short in/out, and source-audio treatment. At normal speed, a two-second source range takes two seconds. At half speed, it takes four seconds. |
| Freeze | Exact source frame or timestamp, hold duration and insertion point in the Short, framing target, overlay cue if used, and audio treatment during the hold. |
| Side-by-side | Both approved asset IDs and source ranges, matched frames or synchronization points, crop and panel bounds for each side, verified release labels, Short in/out, and audio source or mute instruction. If the evidence is too small on a phone, flag the beat and propose sequential cuts for review. |

### Voiceover overrun and render blockers

Measure recorded voiceover before locking cue timing. Extend a hold or use approved shot handles when that keeps the evidence and captions readable and fits the format target. Recalculate downstream cues and preview the affected beats. If the narration still runs long, send Agent 2 the beat, available time, measured duration, and a targeted trim request. If an asset is missing or an edit would hide or cut out the evidence, flag the beat with the asset ID, time range, and proposed fix. Keep the affected revision out of the release queue until resolved.

### Test and evolve after each render

1. **Inspect the baseline.** Watch the rendered Short at phone size. Record any framing misses, late cues, caption collisions, voiceover overruns, and revision requests.
2. **Run one comparison.** For a defect or a plausible improvement, produce a candidate from the same shot list and assets. Change one setting, such as the crop’s minimum margin around a moving target. Keep the baseline and candidate render IDs.
3. **Score and repeat.** Compare evidence visibility, cue alignment, caption readability, and production rework. Ask Agent 4 to review the candidate, then rerun the change on a different episode of the same format and an unchanged regression example. Adopt it after review if it improves the target and preserves the other checks. Otherwise keep the existing preset and log what failed.

## 4. Editorial Quality and Rights

**Owner:** Agent 4. Review the exact render revision, route each defect to the owner who can fix it, and improve review rules using confirmed misses and false alarms.

### Animatic and final review

Review the rough animatic on a phone before Production finishes the art. Watch the final cut muted for panel order, readable evidence, captions, and source and reconstruction labels. Listen with sound to check Kristen’s narration against both sources and confirm her last line answers the opening question. Store the animatic decision by revision. During the pilot, final release approval comes from the authenticated human editor and is tied to the exact final render checksum.

### Decision rubric

- **`pass`** means the approved evidence is visible and supports the Short’s wording. Required clearance, captions, and disclosures pass the shared checks.
- **`revise`** means the evidence and rights are in place and a specific production, script, or metadata change can resolve the defect.
- **`hold`** means the release depends on unresolved evidence, asset clearance, or another required approval. Log what would clear the hold.

| Format | Pass | Revise and next owner | Hold and next owner |
| --- | --- | --- | --- |
| F01 · Blink and You’ll Miss It | The detail is visible at phone size and the cue lands on the action. | The reveal is cropped out of frame. **Agent 3** adjusts framing and rerenders. | The source cut cannot be verified. **Agent 1** confirms the release and locator. |
| F02 · One Question, One Reveal | The visible evidence answers the question asked. | The question promises more than the verified reveal answers. **Agent 2** rewrites it. | The source does not establish the claimed answer. **Agent 1** verifies or replaces the claim. |
| F03 · One Movie, Five Details | Five distinct, verified details are readable in the approved cut. | One verified detail flashes by too quickly. **Agent 3** adjusts the hold. | A fifth distinct claim lacks evidence. **Agent 1** verifies a replacement or returns the gap. |
| F04 · Details That Tell the Story | The edit shows the observation and makes the interpretation clear. | The narration presents an interpretation as a fact. **Agent 2** rewrites it. | A factual claim about creator intent lacks a source. **Agent 1** verifies it or returns it for removal. |
| F05 · Same Movie, Different Version | Both releases are identified and the same story moment is readable in each. | The panels show mismatched frames despite verified matching locators. **Agent 3** realigns the comparison. | One release is unidentified. **Agent 1** verifies and records it before review resumes. |

For every format, confirm footage, stills, music, and voice assets have clearance for the intended use. Check caption readability, timing, and overlaps at phone size. Where affiliate placement applies, compare the approved disclosure, placement, and destination against the actual render and release materials. Route a missing affiliate package to Agent 6 and a missing disclosure overlay in an otherwise approved package to Agent 3.

Record episode ID, exact revision and render ID, decision, format ID, beat ID or start/end timestamp, defect and supporting evidence, next owner, and what must change. For a pass, record release checks and route the approved revision to Agent 5. Review a corrected render as a new revision.

### Inspect AI pilot and review improvements

1. **Build a labeled test set from Comic Spy renders.** Keep the approved version and controlled defect versions together. Start with a clean example, an F01 crop that hides the reveal, an F05 release-ID gap, missing comic evidence, a misleading payoff, a missing reconstruction label, and cases covering captions, rights, and affiliate disclosures. Provide the render or timestamped frame and audio evidence alongside the relevant source, clearance, and approval records.
2. **Score detection and routing independently.** Compare Agent 4’s decision to an editor-reviewed answer key. Record whether it spotted the defect, cited the correct beat or timestamp, chose the right status, and routed it to the right owner. Track false passes on defective cuts and false holds on clean cuts.
3. **Test one rubric change at a time.** Turn confirmed misses or false alarms into new regression cases. Run the old and proposed review rules on those cases and on held-back episodes. Keep the cases used to design a rule distinct from the held-back cases used to judge it. Promote a change after Editorial review if it corrects the target problem without adding false passes for critical evidence, rights, or disclosure checks.

### Shared improvement record

For each experiment, log the format and episode IDs, baseline and candidate revisions, one change tested, metric or review criterion, defect and next owner, outcome, and the approved preset or rubric version. The lead can use Agent 5’s seven-day results to nominate pacing changes for testing. Keep audience performance and editorial correctness as separate measures. Retain the previous preset or rubric so the lead can revert a change if it creates regressions.

## 5. Publishing and Growth

**Owner:** Agent 5. Publish the exact approved revision and report comparable seven-day results to the lead agent by format and tested change.

### Release checklist

Pilot uploads start private. Persist the resumable upload session and resulting YouTube video ID. Reconcile a lost response before retrying and send ambiguous uploads to the operator. Confirm processing, captions, and applicable checks. Use YouTube Studio for required steps, including while a required API audit is pending. Keep automatic scheduling disabled until explicitly enabled. The proposed threshold is 10 consecutive reviewed Shorts without material factual, rights, or technical corrections, plus verified channel authorization.

- [ ] Match the episode ID, revision, render ID, and Editorial approval against the file queued for upload. Use the approved title and metadata. Send changes to the cut, title, or promotional wording back for approval before release.
- [ ] Watch the approved cut against the title and apply the check for its format below. Confirm the named film, character, release, count, or comparison matches the evidence and the cut.
- [ ] Confirm the correct channel, scheduled time and time zone, and any approved promotional destination and disclosure. Preview the upload and check processing, captions, and visibility before release.
- [ ] Save the YouTube video ID with the slate number, publisher and character playlist, approved revision and checksum, render ID, format ID, final title, publication time, and tested change. Record `none` if the episode runs without an experiment. For a test, record the variant and baseline, such as `first reveal at 4s vs. 8s`.
- [ ] Confirm that the published Short matches the approved release record and log its live URL.

| Format | Title check against the approved cut |
| --- | --- |
| F01 · Blink and You’ll Miss It | The named visual detail appears and is readable in the reveal. |
| F02 · One Question, One Reveal | The cut answers the title’s question with visible evidence. |
| F03 · One Movie, Five Details | A title promising five details matches exactly five distinct, verified details from the named movie in the approved cut. |
| F04 · Details That Tell the Story | The title reflects the observation or interpretation presented. Claims about creator intent need their own evidence. |
| F05 · Same Movie, Different Version | The named versions and difference match the releases and scene shown in the comparison. |

### Seven-day report

Use each Short’s first seven days after public release. Use a consistent YouTube Studio reporting convention across the batch and record the actual window. If the source only supports calendar dates, use the same date convention for all comparable rows and label it. Mark unavailable metrics as `unavailable` and refresh delayed data using the original window.

| Episode / approved revision | YouTube video ID | Format ID | Tested change / variant | Public release / reporting window | Views | Engaged views | Stayed to watch % | Avg. view duration | Avg. % viewed | Subscribers gained |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Fill per Short | Fill per Short | F01–F05 | Baseline, variant, or none | Date, time zone, window start/end | Count | Count | % | Seconds | % | Count |

Send the lead one row per Short and summarize by playlist, format and tested change. Include sample sizes and medians for the same metrics across comparable rows. Flag material differences such as runtime, topic, or release timing before drawing conclusions from a test. [YouTube Studio metric definitions](https://support.google.com/youtube/answer/12220281)

## 6. Amazon Affiliate and Merchandising

**Owner:** Agent 6. Evaluate each product against the episode and send Editorial a complete package for any proposed placement.

### Product fit and placement

| Decision | Rule |
| --- | --- |
| Direct match | The product has a specific, explainable tie to the Short’s verified movie, featured character, or featured object. Check the exact listing and variant. A figure of the character featured in the reveal or a replica of the object discussed can qualify. Generic movie merchandise or an item connected only by genre fails the direct-match test. Describe the connection accurately and verify any claim that a product is official, licensed, or identical to the on-screen item. |
| In the Short | Use only when a direct match adds value after the reveal and fits the approved pacing. Send exact spoken wording, any on-screen copy, the disclosure, intended beat, and destination to Agent 2 before script lock and rendering. Agent 2 puts approved copy and disclosure cues in the shot list for Agent 3. If the cut is already locked, use the shop page if appropriate or proceed without promotion. |
| Shop page only | Use when a relevant product belongs in a film or character collection but a mention would interrupt the Short, distract from the reveal, or arrive after script lock. Publish approved product copy and disclosure on the shop page. If an approved Short refers viewers to the shop, verify the actual clickable path, such as a channel profile link. Shorts description and comment URLs are non-clickable. [YouTube link placement](https://support.google.com/youtube/answer/13748639) |
| No suitable product | Record `no_product_match` with a brief reason. The Short continues without a product mention or affiliate placement. |

### Editorial handoff

| Field | Required details |
| --- | --- |
| Episode and placement | Episode ID, revision, format ID, proposed placement, and the beat if it appears in the Short. |
| Product and fit | Product name, exact variant, Amazon marketplace, ASIN, and one sentence explaining the connection. |
| Tracked link | Approved Amazon Associates link. Check that it opens the correct listing and variant and carries the intended tracking ID. |
| Destination | Audience-facing placement and its URL, such as the Shop the Toys listing reached via the channel profile. Record the click path to the Amazon listing. |
| Wording and disclosure | Exact product copy, call to action, disclosure wording, and where each appears. For an in-video endorsement, include a clear disclosure in the video at the mention, using narration and readable on-screen text. Place a clear affiliate disclosure near the tracked link and display the required Amazon Associate statement where applicable. [Amazon Associates disclosure guidance](https://affiliate-program.amazon.com/help/node/topic/GPXFHVYZMTGPUMPE) · [FTC video disclosure guidance](https://www.ftc.gov/system/files/documents/plain-language/1001a-influencer-guide-508_1.pdf) |

Agent 6 sends the complete package to Editorial and routes any approved in-video wording to Agent 2 before rendering. Agent 5 uses only the approved destination and disclosure in the release. A rejected match or incomplete package stays out of the Short while the episode continues.

## Shared episode records and production memory

PostgreSQL holds the current status, owner, input and output revisions, claims, rights, approvals, and release record. Use the versioned handoff contracts and register output references and the next eligible stage together. Store previews, illustrations, captions and renders in private object storage, linked by asset IDs and checksums. Retry transient failures within the configured limit and route missing evidence, assets, clearance or approval to the responsible owner. Revalidate affected approvals when claims, cuts, assets or release copy change.

Each agent adds a short lesson to its handoff. Research records what verified the scene. Script records the reference technique used. Production records framing or timing fixes. Editorial records the defect and resolution. Publishing and Merchandising add results with the reporting window or tracking scope. Agent 6 monitors the approved listing, routes material replacements for review, and reports clicks, orders and commissions at the tracking scope available. Label shared tracking IDs as aggregate.

The Fullstack Agent writes one Markdown summary per episode in the project Obsidian vault under `episodes/`. Include episode and format IDs, tags, outcome, and links to exact script, render, and review revisions. Attach seven-day results when available. Draft reusable lessons under `lessons/` with the evidence and where it applies. Editorial reviews lessons before GBrain indexes them for production use. Keep inspiration moments in the Reference Library. The lead retrieves relevant reviewed lesson IDs and source links before assignment. If retrieval fails, use the current playbook. Test lessons on later episodes before proposing a playbook change.

### Related project documents

- [Comic Spy Content Formatting Guide](https://chatgpt.com/library?file_id=libfile_79c1f5e1db8c8191b7b775817adeb90c&account_id=personal)
- [Comic Spy AI Production Workflow](https://chatgpt.com/library?file_id=libfile_65b3e730a84881918273be31a7ea2b68&account_id=personal)
- [Comic Spy Implementation Guide](https://chatgpt.com/library?file_id=libfile_a71acf19190481918ecfb06778351f93&account_id=personal)
