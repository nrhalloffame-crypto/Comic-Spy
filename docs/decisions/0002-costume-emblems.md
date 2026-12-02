# 0002 · Costume emblems inside Shorts

- **Date:** 2026-12-02
- **Decided by:** the owner (editor)
- **Status:** in force

## Decision

Inside a Short, costumed Marvel and DC characters may be drawn wearing their costume as fans know it, **emblem
included** (Spider-Man's spider, Venom's white spider, Superman's S, Batman's bat), in Comic Spy's house style.

**Never**, anywhere:
- publisher or film logos (Marvel, DC, studio marks), title lettering, comic-cover layouts or brand marks;
- an emblem on its own as a graphic (a logo-like sticker, badge or end card);
- a real actor's likeness, a copied film frame or a copied comic panel (unchanged).

**Never on branding:** channel art (avatar, banner, watermark), channel-wide graphics or any thumbnail designed as
branding. A Short's own thumbnail is a frame picked from inside that Short, so it may show a costume.

## Why

Heroes drawn without their emblems look wrong to fans and read as knock-offs; with them they are recognisable and
clickable. The trade-off, accepted knowingly: it moves closer to the rights holders' trademarks. Commentary
(Kristen's narration, the analysis) stays the point of every Short, which is what fair use rests on.

## Where it is enforced

- Panel drawing rules: `app/control/images.py` (RULES).
- Stop-motion pose rules: `app/control/poses.py` (RULES).
- Agent 4's rubric: `app/workers/review.py` (no_copied_material).

## Revisit

Before monetizing or scaling up costumed-hero Shorts, an hour with an IP lawyer who knows YouTube and fair use
(recommended in the 2026-12-02 discussion).
