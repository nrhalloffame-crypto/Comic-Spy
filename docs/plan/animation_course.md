# Animation course for Agents 2, 3 and 4 (study plan, approved 2026-11-22)

**Students:** Agent 2 (script and storyboard), Agent 3 (render: push-ins, parallax, Veo motion), Agent 4 (review).
**Source:** Pixar in a Box (Pixar Animation Studios and Khan Academy), every video, watched by Gemini.
Modules focus on six areas; notes from the other topics are kept as reference. Nothing reaches real Shorts until
the editor passes the final exam.

## Phase 1 · Catalogue (no AI cost) → Gate 1
`data/course/pixar_in_a_box.yaml`: every available video, by topic, section and module, with its link and length.
Official uploads only (Pixar, Khan Academy, Khan Academy Labs); no third-party re-uploads.
**Gate 1: the editor approves the list.**

## Phase 2 · Watching (Gemini)
For each video Gemini writes notes in its own words: key ideas with timestamps, the source lesson, and what each
means for Agents 2, 3 and 4. No transcripts are stored; quotes stay at 8 words or fewer. Uses the reference-study
path (Gemini watches public YouTube videos). Hard spend cap $15 (estimate about $4 for 9 h 51 min).
Notes are reference material: searchable in briefings, never rules, never reported on.

## Phase 3 · Cards, modules and cheat sheets → Gate 2
Six modules, each delivered as **principle cards** plus its lines for the cheat sheets:

| Module | Main use |
| --- | --- |
| M1 Pipeline overview | How the stages hand off |
| M2 Storytelling | One idea per Short, hook → reveal → payoff, Kristen's appeal |
| M3 Animation | Timing, spacing, easing, arcs, holds for push-ins, parallax and Veo motion |
| M4 Virtual Cameras | Lens, camera moves, depth of field: when to push in, pan or hold |
| M5 Sets & Staging | Where the eye goes, one focal point, readable silhouettes in 9:16 |
| M6 Color & Lighting | Mood and readability, mainly in the panel art prompts |

- **Principle card:** one principle, its own ID, tagged for the agents it applies to; the principle, what to do,
  what it looks like done wrong, how Agent 4 checks it; source lesson and timestamps.
- **Pinned cheat sheet:** one per agent (8–12 lines), always in that agent's briefing, reported on like any rule.
- System change: a pinned slot in briefings, and course cards searchable as their own group.
- **Gate 2: the editor approves, edits or drops each card, and approves each cheat sheet.** Approved cards wait as
  drafts until graduation.

## Phase 4 · Practice
One exercise per module on CS-001's approved panels: Agent 2 writes a motion and framing plan, Agent 3 renders a
short preview (push-ins and parallax only; no Veo unless the editor allows it), Agent 4 grades it with the module's
checklist. A failed exercise gets one redo with Agent 4's feedback. Previews and scores are kept for the editor.

## Phase 5 · Final exam → Gate 3
A full storyboard → animatic preview → review run on CS-002 applying all six modules.
**Gate 3: the editor watches it and passes or fails it.**

## Phase 6 · Graduation
Approved cards and cheat sheets become active lessons in the three agents' briefings. Principles better enforced in
code (for example easing on push-ins, minimum hold times) are proposed separately and changed only with approval.

## Module 7 · Host on location (added 2026-11-22)
The owner asked for material on "a host walking or presenting". Pixar in a Box has none, so Module 7 adds eight
free public videos (a narrator on screen, walking with weight on two and four legs, staging a walk and talk) and
two Google readings on Veo prompting and reference images: `data/course/m7_host_staging.yaml`, Gate 1 approved 2026-11-22.
The editor supplied the eight links; migration 0021 adds M7 and opens the channel list (Gate 1 approves
channels). Watch with `scripts/course_watch.sh --module M7`, then cards (Gate 2) → practice. Its practice target is COMIC-5 (Kristen walks
through the scene, narrating), built ahead of the course so the first run shows the starting point.
