"""Ranking Shorts (owner's pilot, 2026-12-02): a leaderboard down the left fills as short stop-motion entries play.

The spec (assets/ranking/<CODE>.yaml) lists the title, Kristen's intro line and the entries in play order (rank,
label, emoji, line). This module voices the lines in Kristen's approved voice and writes the render plan
(build/ranking/<CODE>/plan.json): when each entry starts and how long it holds, so pictures follow the voice.
Each speech request is recorded in tts_requests and counts toward VOICE_SPEND_LIMIT_USD.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from app.config import REPO_ROOT

OUT_ROOT = REPO_ROOT / "build" / "ranking"
GAP = 0.12            # seconds between one line ending and the next starting
TAIL = 0.45           # hold after an entry's line, so the punchline lands
MIN_ENTRY = 3.4       # seconds an entry stays on screen at least
LAST_HOLD = 0.9       # extra hold on the last entry before the cut back to the start


class RankingError(RuntimeError):
    pass


def load_spec(path: Path) -> dict:
    spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("code", "title", "intro", "slots", "entries"):
        if key not in spec:
            raise RankingError(f"{path.name}: missing {key!r}")
    ranks = [e["rank"] for e in spec["entries"]]
    if len(set(ranks)) != len(ranks) or not all(1 <= r <= spec["slots"] for r in ranks):
        raise RankingError(f"{path.name}: ranks must be unique and within 1..{spec['slots']}")
    for e in spec["entries"]:
        if not 1 <= len(e["label"]) <= 14:
            raise RankingError(f"{path.name}: label {e['label']!r} must be 1-14 characters to fit the leaderboard")
    return spec


def plan(spec: dict, seconds: dict[str, float]) -> dict:
    """Times for the render: the intro plays over the first entry; each entry lasts its line plus a tail."""
    t = 0.0
    intro = seconds["intro"]
    entries = []
    for i, e in enumerate(spec["entries"]):
        voice_at = (intro + GAP) if i == 0 else 0.0
        length = max(MIN_ENTRY, voice_at + seconds[e["id"]] + TAIL)
        if i == len(spec["entries"]) - 1:
            length += LAST_HOLD
        entries.append({**e, "start": round(t, 3), "duration": round(length, 3), "voice_at": round(voice_at, 3),
                        "voice_seconds": round(seconds[e["id"]], 3)})
        t += length
    return {"code": spec["code"], "title": spec["title"], "slots": spec["slots"], "intro": spec["intro"],
            "intro_seconds": round(intro, 3), "duration": round(t, 3), "entries": entries}


def voice_lines(conn, gemini, spec: dict, out_dir: Path, *, prices, spend_limit: float) -> dict[str, float]:
    """Kristen reads the intro and each entry's line (identical lines are reused). Returns seconds per line id."""
    from app.adapters.http import ProviderError
    from app.adapters.vertex import wav_seconds
    from app.control.voice import current_voice, estimate_cost, total_spend

    voice = current_voice(conn)
    if not voice:
        raise RankingError("no approved Kristen voice yet (scripts/voice_samples.sh, then approve one)")
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = {"intro": spec["intro"], **{e["id"]: e["line"] for e in spec["entries"]}}
    seconds: dict[str, float] = {}
    for key, text in lines.items():
        digest = hashlib.sha256(f"{voice['model']}\n{voice['voice']}\n{voice['style']}\n{text}".encode()).hexdigest()[:10]
        path = out_dir / f"{key}-{digest}.wav"
        if not path.exists():
            spent = total_spend(conn)
            if spent + estimate_cost(prices, text) > spend_limit:
                raise RankingError(f"voice spend guard: ${spent:.2f} of ${spend_limit:.2f} used")
            try:
                res = gemini.speak(voice["model"], text, voice["voice"], voice["style"], prices=prices)
            except ProviderError as exc:
                conn.execute("""INSERT INTO tts_requests (purpose, voice_name, model, style, text, est_cost_usd,
                                    outcome, error) VALUES ('sample', %s, %s, %s, %s, %s, 'failed', %s)""",
                             (voice["voice"], voice["model"], voice["style"], text, exc.cost, str(exc)[:1000]))
                raise
            path.write_bytes(res.wav)
            conn.execute("""INSERT INTO tts_requests (purpose, voice_name, model, style, text, input_tokens,
                                output_tokens, seconds, est_cost_usd, outcome)
                            VALUES ('sample', %s, %s, %s, %s, %s, %s, %s, %s, 'generated')""",
                         (voice["voice"], voice["model"], voice["style"], text, res.input_tokens, res.output_tokens,
                          res.seconds, res.cost_usd))
        link = out_dir / f"{key}.wav"
        link.write_bytes(path.read_bytes())
        seconds[key] = wav_seconds(path.read_bytes())
    return seconds


def write_plan(spec_path: Path, seconds: dict[str, float], out_root: Path = OUT_ROOT) -> Path:
    spec = load_spec(spec_path)
    out = out_root / spec["code"]
    out.mkdir(parents=True, exist_ok=True)
    path = out / "plan.json"
    path.write_text(json.dumps(plan(spec, seconds), indent=2, ensure_ascii=False) + "\n")
    return path
