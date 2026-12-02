"""Director's study of a YouTube Short (owner's request, 2026-12-02).

Gemini on Vertex watches the Short itself (Google fetches it; nothing is downloaded) at 4 frames a second and
writes a shot-by-shot breakdown the way a film director would: every cut with timestamps, shot size, angle,
camera and subject motion, how the picture was made, on-screen text and its animation, sound, pacing, the hook
and the ending, and how Comic Spy could make the same kind of Short with its own pipeline. Results go to
build/render3d/direct/<video id>.json for review; nothing is stored in the database or approved.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DIRECTOR_PROMPT = """You are a film director and Shorts editor studying this YouTube Short frame by frame, to teach a
small team how to make videos like it. Watch every frame. Be concrete and exact; describe, never quote more than a
few words of any narration or lyrics. Return JSON only, in this shape:

{
 "title_on_screen": "the title or hook text shown, if any",
 "duration_s": 0.0,
 "premise": "one sentence: what the video is about and its angle",
 "format": "e.g. comic vs film comparison, countdown, explainer, story, reaction",
 "hook": {"first_frame": "exactly what is on screen at 0.0s", "first_words": "the first spoken idea (paraphrased)",
          "why_it_stops_the_scroll": "", "seconds_to_first_payoff": 0.0},
 "shots": [
  {"start": 0.0, "end": 0.0,
   "shot": "extreme close-up | close-up | medium | wide | insert | split-screen | text card | other",
   "angle": "eye level | low | high | overhead | dutch | flat graphic",
   "camera": "static | push in | pull out | pan | tilt | zoom | shake | whip | parallax | none",
   "subject_motion": "what moves inside the frame and how (smooth video, stop-motion poses, puppet cut-outs, "
                     "morph, still image)",
   "source": "film footage | comic panel | AI image | AI video | 3D | motion graphics | host on camera | other",
   "composition": "where the subject sits, what is foreground/background, empty space, framing for text",
   "on_screen_text": [{"text": "short", "position": "top|middle|bottom|over subject", "style": "font, colour, outline",
                       "animation": "pop, typewriter, word-by-word, slide, none", "timing": "in/out seconds"}],
   "graphics_and_effects": "arrows, circles, zoom boxes, flashes, speed lines, glitch, colour grade, stickers",
   "transition_out": "hard cut | match cut | whip | zoom | flash | wipe | jump cut | morph",
   "audio": "narration tone, music change, sound effect, silence",
   "purpose": "what this shot does for the story or retention"}
 ],
 "pacing": {"cuts": 0, "average_shot_s": 0.0, "fastest_section": "", "slowest_section": "",
            "rhythm_notes": "how cuts follow the beat or the narration"},
 "narration": {"voice": "human/AI, gender, energy, speed (words per minute estimate)", "structure": "beats in order",
               "tricks": "questions, cliffhangers, callbacks, direct address"},
 "music_and_sound": {"music": "style, energy, where it changes", "sfx": "list with times", "mix": "voice vs music"},
 "captions": {"style": "font, size, colour, outline, words per line", "position": "", "animation": ""},
 "art_direction": {"palette": "", "texture": "film grain, halftone, clean", "lighting": "", "consistency": ""},
 "retention_devices": ["each technique that keeps viewers watching, with its timestamp"],
 "ending": {"last_seconds": "what happens", "loop": "does the end lead back into the start?", "call_to_action": ""},
 "how_it_was_likely_made": "tools and steps, as a director would guess from the frames",
 "comic_spy_recipe": ["numbered steps to make a Short like this with: AI-drawn comic panels in a fixed house style, "
                      "stop-motion key poses with in-betweens (~3-4 drawings a second), a comic effects layer "
                      "(sound-effect bursts, action lines, impact frames, print texture), a narrator character "
                      "(Kristen, a teen girl), AI narration, burned-in captions, red circles and labels"],
 "what_to_copy": ["the strongest 3-5 ideas worth adopting"],
 "what_to_avoid": ["anything that would be a copyright, clearance or quality risk for us"]
}"""

VIDEO_ID = re.compile(r"(?:shorts/|watch\?v=|youtu\.be/)([\w-]{6,})")


def video_id(url: str) -> str:
    m = VIDEO_ID.search(url)
    if not m:
        raise ValueError(f"not a YouTube video URL: {url}")
    return m.group(1)


def study(gemini, model: str, urls: list[str], out_dir: Path, *, fps: float = 4.0, max_cost: float = 3.0,
          redo: bool = False) -> list[dict]:
    """Watch each Short and save its breakdown; skips ones already studied unless redo. Stops at max_cost."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results, spent = [], 0.0
    for url in urls:
        vid = video_id(url)
        path = out_dir / f"{vid}.json"
        if path.exists() and not redo:
            results.append({"id": vid, "status": "already studied", "cost": 0.0})
            continue
        if spent >= max_cost:
            results.append({"id": vid, "status": f"skipped: ${spent:.2f} spent (limit ${max_cost:.2f})", "cost": 0.0})
            continue
        try:
            res = gemini.json_from_video(model, url, DIRECTOR_PROMPT, max_tokens=32768, fps=fps)
        except Exception as exc:  # noqa: BLE001 — one failed video must not stop the rest
            cost = float(getattr(exc, "cost", 0.0) or 0.0)
            spent += cost
            results.append({"id": vid, "status": f"failed: {exc}"[:300], "cost": cost})
            continue
        spent += res.cost_usd
        path.write_text(json.dumps({"url": url, "model": res.model, "fps": fps, "cost_usd": res.cost_usd,
                                    "breakdown": res.data}, indent=2, ensure_ascii=False) + "\n")
        results.append({"id": vid, "status": "studied", "cost": res.cost_usd})
    return results
