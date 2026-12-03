"""Ranking Shorts (owner's pilot, 2026-12-02): a leaderboard down the left fills as short stop-motion entries play.

The spec (assets/ranking/<CODE>.yaml) lists the title, Kristen's intro line and the entries in play order (rank,
label, emoji, line, source). Every entry names where its fact comes from, with the year (owner, 2026-12-03): a comic
title, issue and year, or a movie/show title and release year; the Short shows it on screen while the entry plays. This module voices the lines in Kristen's approved voice and writes the render plan
(build/ranking/<CODE>/plan.json): when each entry starts and how long it holds, so pictures follow the voice.
Lines play at VOICE_SPEED (1.25x, pitch kept) unless the spec sets voice_speed. Each speech request is recorded in tts_requests and counts toward VOICE_SPEND_LIMIT_USD.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import yaml

from app.config import REPO_ROOT

OUT_ROOT = REPO_ROOT / "build" / "ranking"
GAP = 0.12            # seconds between one line ending and the next starting
TAIL = 0.45           # hold after an entry's line, so the punchline lands
MIN_ENTRY = 3.4       # seconds an entry stays on screen at least
SOURCE_KINDS = ("comic", "movie", "tv")   # the icon on the on-screen source tag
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
        src = str(e.get("source") or "").strip()
        if not re.search(r"\b(19|20)\d{2}\b", src):
            raise RankingError(f"{path.name}: {e['id']} needs a source with its year, e.g. "
                               "'The Amazing Spider-Man #25 (1965)' or 'Spider-Man (2002 film)' (owner, 2026-12-03)")
        if e.get("source_kind", "comic") not in SOURCE_KINDS:
            raise RankingError(f"{path.name}: {e['id']} source_kind must be one of {', '.join(SOURCE_KINDS)}")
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


def voice_lines(conn, gemini, spec: dict, out_dir: Path, *, prices, spend_limit: float, store, env: str,
                actor: str = "ranking") -> dict[str, float]:
    """Kristen reads the intro and each entry's line (identical lines are reused). Each clip is kept in object
    storage as an asset, like voice samples, so its speech request is on the record. Returns seconds per line id."""
    from app.adapters.http import ProviderError
    from app.adapters.vertex import wav_seconds
    from app.control.voice import VOICE_SPEED, current_voice, estimate_cost, speed_up, total_spend

    voice = current_voice(conn)
    if not voice:
        raise RankingError("no approved Kristen voice yet (scripts/voice_samples.sh, then approve one)")
    out_dir.mkdir(parents=True, exist_ok=True)
    speed = float(spec.get("voice_speed", VOICE_SPEED))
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
            _record(conn, store, env, actor, spec["code"], key, digest, path, voice, text, res)
        elif not _recorded(conn, spec["code"], key, digest):  # spoken earlier but its record was lost
            _record(conn, store, env, actor, spec["code"], key, digest, path, voice, text, None)
        fast = speed_up(path.read_bytes(), speed)   # the stored clip is as spoken; the Short plays it faster
        (out_dir / f"{key}.wav").write_bytes(fast)
        seconds[key] = wav_seconds(fast)
    return seconds


def _asset_key(code: str, key: str, digest: str) -> str:
    return f"{code}-LINE-{key}-{digest}"


def _recorded(conn, code: str, key: str, digest: str) -> bool:
    return conn.execute("SELECT 1 FROM assets WHERE asset_key = %s", (_asset_key(code, key, digest),)).fetchone() \
        is not None


def _record(conn, store, env: str, actor: str, code: str, key: str, digest: str, path: Path, voice: dict, text: str,
            res) -> None:
    """Store the clip and record the request (res None: a clip spoken earlier whose record was lost; its cost is
    estimated from the clip length so the spend guard still counts it)."""
    import json as _json

    from app.adapters.storage import sha256_file, shared_key
    from app.adapters.vertex import wav_seconds

    from app.adapters.storage import ObjectExists

    object_key = shared_key(env, "ranking", path.name)
    try:
        store.put_immutable(object_key, path, "audio/wav")
    except ObjectExists:  # stored by an earlier run whose database record didn't land; the name carries the hash
        pass
    seconds = res.seconds if res else wav_seconds(path.read_bytes())
    cost = res.cost_usd if res else round(seconds * 0.0005, 6)
    provenance = {"origin": "tts", "created_by": actor, "tool": voice["model"],
                  "prompt_or_brief_ref": f"{code} {key}" + ("" if res else " (record restored)")}
    with conn.transaction():
        asset_id = conn.execute(
            """INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
               VALUES (%s, 'other', %s, %s, 'audio/wav', %s, %s::jsonb, %s) RETURNING id""",
            (_asset_key(code, key, digest), object_key, sha256_file(path), path.stat().st_size,
             _json.dumps(provenance), actor)).fetchone()[0]
        conn.execute("""INSERT INTO tts_requests (purpose, voice_name, model, style, text, input_tokens, output_tokens,
                            seconds, est_cost_usd, outcome, asset_id)
                        VALUES ('sample', %s, %s, %s, %s, %s, %s, %s, %s, 'generated', %s)""",
                     (voice["voice"], voice["model"], voice["style"], text, res.input_tokens if res else 0,
                      res.output_tokens if res else 0, seconds, cost, asset_id))


def write_plan(spec_path: Path, seconds: dict[str, float], out_root: Path = OUT_ROOT) -> Path:
    spec = load_spec(spec_path)
    out = out_root / spec["code"]
    out.mkdir(parents=True, exist_ok=True)
    path = out / "plan.json"
    path.write_text(json.dumps(plan(spec, seconds), indent=2, ensure_ascii=False) + "\n")
    return path
