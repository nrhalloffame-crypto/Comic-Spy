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
HOOK_MIN = 3.0       # the hook: Kristen beside the title and the ranking criterion, while she says the intro
SPLASH_HOLD = 0.8    # the number 1 entry gets extra time to land (Content Formatting Guide, 2026-12-03)
CLOSE_HOLD = 1.4     # the close: the full top five beside Kristen, held after her question
LAST_HOLD = 0.9       # extra hold on the last entry before the cut back to the start


class RankingError(RuntimeError):
    pass


def load_spec(path: Path) -> dict:
    spec = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if spec.get("format") == "fast" and "intro" not in spec and (spec.get("tease") or {}).get("line"):
        spec["intro"] = spec["tease"]["line"]   # the fast format's opening line is its tease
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
    if spec.get("format") == "fast":
        _check_fast(path, spec)
    if spec.get("hook_pose") or spec.get("close") or spec.get("format") == "fast":   # the guide's countdown: 5 to 1 in order, with a close
        if [e["rank"] for e in spec["entries"]] != list(range(spec["slots"], 0, -1)):
            raise RankingError(f"{path.name}: entries must count down from {spec['slots']} to 1 in play order")
        if not spec.get("criterion"):
            raise RankingError(f"{path.name}: state the ranking criterion (e.g. 'Ranked by Peter's personal risk')")
    return spec


# The fast format (owner, 2026-12-03, from the retention research and Studio data: viewers give us ~16 s, half swipe in
# the first second, the big drop is at 3-8 s): open on the #1 moment with a 3-8 word line, count 5 to 1 with one short
# line per entry, no leaderboard sidebar, end on a loop (the last line runs into the first), comment prompt on screen
# only. Target 20-25 s.
FAST_TEASE_MIN = 1.6
FAST_ENTRY_MIN = 2.8
FAST_TAIL = 0.22
FAST_ONE_EXTRA = 0.5     # the number 1 lands a beat longer
FAST_MAX_WORDS = 12      # per spoken line
FAST_TEASE_WORDS = 10    # the opening question (owner, 2026-12-03: "Are you fan enough to know these iconic Batman entrances?")
# pace: tight (owner, 2026-12-04, from CS-006's Studio data read with ScriptForge: 78% viewed but 55% swiped at second
# one, a drop when #5 starts and another when the already-seen #1 returns): the opening line lands in under 2 s, the
# entries run ~2.5 s, #1 holds longer, and the opening shows #1 hidden (a silhouette with "GUESS #1?").
TIGHT = {"tease_words": 8, "max_words": 8, "entry_min": 2.3, "tail": 0.15, "one_extra": 0.9}


def _pace(spec: dict) -> dict:
    if spec.get("pace") == "tight":
        return TIGHT
    if spec.get("pace") not in (None, "normal"):
        raise RankingError(f"pace must be normal or tight, not {spec.get('pace')!r}")
    return {"tease_words": FAST_TEASE_WORDS, "max_words": FAST_MAX_WORDS, "entry_min": FAST_ENTRY_MIN,
            "tail": FAST_TAIL, "one_extra": FAST_ONE_EXTRA}


def _check_fast(path: Path, spec: dict) -> None:
    tease = spec.get("tease") or {}
    if not tease.get("line") or tease.get("from") not in {e["id"] for e in spec["entries"]}:
        raise RankingError(f"{path.name}: the fast format opens on the number 1 moment: tease: {{from: <entry id>, line: ...}}")
    pace = _pace(spec)
    if len(tease["line"].split()) > pace["tease_words"]:
        raise RankingError(f"{path.name}: the tease line must be {pace['tease_words']} words or fewer (it plays in "
                           "the first seconds)")
    for e in spec["entries"]:
        if len(e["line"].split()) > pace["max_words"]:
            raise RankingError(f"{path.name}: {e['id']} line is {len(e['line'].split())} words; this pace allows "
                               f"{pace['max_words']}")


def plan_fast(spec: dict, seconds: dict[str, float]) -> dict:
    tease = spec["tease"]
    pace = _pace(spec)
    t = max(FAST_TEASE_MIN, seconds["intro"] + pace["tail"])
    out = {"code": spec["code"], "title": spec["title"], "slots": spec["slots"], "intro": tease["line"],
           "intro_seconds": round(seconds["intro"], 3), "criterion": spec.get("criterion", ""), "fast": True,
           "comment": spec.get("comment", "WHICH ONE IS YOUR #1?"),
           "tease": {"id": tease["from"], "start": 0.0, "duration": round(t, 3),
                     "hide": bool(tease.get("hide")), "prompt": tease.get("prompt", "GUESS #1?"),
                     **({"look": tease["look"]} if tease.get("look") else {})}}
    entries = []
    for e in spec["entries"]:
        length = max(pace["entry_min"], seconds[e["id"]] + pace["tail"]) + (pace["one_extra"] if e["rank"] == 1 else 0.0)
        entries.append({**e, "start": round(t, 3), "duration": round(length, 3), "voice_at": 0.0,
                        "voice_seconds": round(seconds[e["id"]], 3)})
        t += length
    out["entries"] = entries
    out["duration"] = round(t, 3)
    return out


def plan(spec: dict, seconds: dict[str, float]) -> dict:
    """Times for the render. With a hook (spec `hook_pose`), Kristen opens on screen with the title and criterion
    while she says the intro, the entries count down after it, and a close (spec `close` + `close_pose`) shows the full
    ranking beside her. Without one (the first pilots), the intro plays over the first entry."""
    if spec.get("format") == "fast":
        return plan_fast(spec, seconds)
    intro = seconds["intro"]
    hooked = bool(spec.get("hook_pose"))
    t = max(HOOK_MIN, intro + TAIL) if hooked else 0.0
    out = {"code": spec["code"], "title": spec["title"], "slots": spec["slots"], "intro": spec["intro"],
           "intro_seconds": round(intro, 3), "criterion": spec.get("criterion", "")}
    if hooked:
        out["hook"] = {"id": spec["hook_pose"], "start": 0.0, "duration": round(t, 3)}
    entries = []
    for i, e in enumerate(spec["entries"]):
        voice_at = (intro + GAP) if (i == 0 and not hooked) else 0.0
        length = max(MIN_ENTRY, voice_at + seconds[e["id"]] + TAIL)
        if e["rank"] == 1 and hooked:
            length += SPLASH_HOLD
        if i == len(spec["entries"]) - 1 and not spec.get("close"):
            length += LAST_HOLD
        entries.append({**e, "start": round(t, 3), "duration": round(length, 3), "voice_at": round(voice_at, 3),
                        "voice_seconds": round(seconds[e["id"]], 3)})
        t += length
    out["entries"] = entries
    if spec.get("close"):
        length = seconds["close"] + CLOSE_HOLD
        out["close"] = {"id": spec.get("close_pose"), "line": spec["close"], "start": round(t, 3),
                        "duration": round(length, 3), "voice_seconds": round(seconds["close"], 3)}
        t += length
    out["duration"] = round(t, 3)
    return out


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
    if spec.get("format") == "fast":
        lines = {"intro": spec["tease"]["line"], **{e["id"]: e["line"] for e in spec["entries"]}}  # the tease is the opening line
    if spec.get("close"):
        lines["close"] = spec["close"]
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
