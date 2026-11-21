"""Comic Spy's shot guide: how each panel is composed (owner's choice A, 2026-11-20).

Written in our own words from general comics-composition practice (one beat per panel, shot type chosen by
purpose, size and time signal importance, guide the eye to the next beat). A Short shows one full-screen
9:16 panel at a time, so page-level ideas (tiers, gutters) become edit choices instead: cuts, holds and
push-ins. Used by Agent 2 when it writes each panel's framing, and by the image prompt as the default
shot when the art direction doesn't name one.
"""
from __future__ import annotations

SHOT_GUIDE: dict[str, str] = {
    "question": "Medium shot of Kristen, centered, looking or moving toward the viewer; a simple background "
                "that hints at the episode's setting. She is the only focal point.",
    "screen_setup": "Wide establishing shot of the film moment: show where it happens and who is involved, "
                    "with the key action in the middle third so the viewer reads the situation at a glance.",
    "comic_evidence": "Close-up or tight medium shot on the one detail the claim is about (a face, a hand, an "
                      "object, a motion); background simplified so nothing competes with that detail.",
    "comparison_reveal": "Split frame stacked top and bottom: the screen version on top, the comic version below, "
                         "separated by a plain horizontal band. Both halves use the same camera angle and scale "
                         "so the difference is the only thing that changes; the difference sits where the eye "
                         "lands in each half.",
    "character_payoff": "Close medium shot of Kristen with a clear expression that answers the question, "
                        "slightly closer than in the opening panel.",
}

COMPOSITION_RULES = """Composition (Comic Spy shot guide):
- One beat per panel: a single moment and a single focal point.
- Choose the shot by the panel's job: wide to establish a scene, close-up or inset to prove a detail, \
medium for Kristen talking to the viewer.
- Importance is shown with time and scale, not clutter: the reveal panel gets the longest hold or a push-in.
- Lead the eye: the subject's gaze, motion or pointing guides toward the detail and toward the next beat; \
in the stacked reveal the eye reads top (screen) then bottom (comic).
- Keep the top 15% and bottom 20% of the frame clear for labels and captions."""
