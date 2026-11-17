# Acceptance: Short 001

**Episode:** CS-001 · Marvel · Peter Parker · "What Peter's first dodge tells him about his new reflexes"
**Screen lead:** *Spider-Man* (2002), Peter vs. Flash (Movieclips): https://www.youtube.com/watch?v=jM7Eou4bV-Q
**Comic lead:** *Amazing Fantasy* #15, where Peter discovers his reflexes

Sources: Implementation Guide §7, Format Playbook "First build and pilot check", AI Production Workflow Phase 1.

## Evidence (7.1)
- [ ] Agent 1 confirms the exact segment in the linked upload: release or cut, plus a reproducible timestamp.
- [ ] Agent 1 confirms the comic title, issue, continuity and page/panel locator for the reflexes moment.
- [ ] The brief states the exact comparison the sources support and labels any thematic parallel as interpretation.

## Pipeline (7.2)
- [ ] Storyboard `storyboard/1` validates: five panels, claim IDs mapped to script lines, playbook version recorded.
- [ ] Rough five-panel animatic with temporary narration. On a phone, the eye moves Kristen → screen → comic comparison.
- [ ] Animatic decision is stored against its revision.
- [ ] Final 1080 × 1920 MP4 and separate captions pass ffprobe, decode and caption-timing checks.
- [ ] The human editor approves the exact final render, and the approval checksum matches the render record.
- [ ] Research, storyboard, asset manifest, captions and render links all resolve.

## Failure drills (7.3)
- [ ] Missing claim → `needs_research`, routed to Research, revision blocked from release.
- [ ] Corrupt render input → render stops before final review with an actionable status.
- [ ] Checksum mismatch → approval or release refused (enforced by `approvals_match_render`).

## Release and memory (Milestone 4)
- [ ] Private upload. A simulated lost acknowledgement reconciles to a single video ID.
- [ ] Scheduling pause works. A report fixture attaches to the correct seven-day window.
- [ ] A reviewed lesson is retrieved in a fresh session and traces back to its episode and panel.

## Sign-off
- [ ] A second episode runs from the queue.
- [ ] Operator and Editorial record pilot readiness.
