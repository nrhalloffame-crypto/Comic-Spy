"""Kristen's voice (decision 0001 as updated 2026-11-21: Gemini-TTS on Vertex AI).

samples   (render service, which holds the Vertex key) a few Gemini voices read the same script in
          Kristen's delivery style, so the editor can pick one. With an episode code the script is that
          episode's narration, so the samples also show the real pacing.
list      anyone: samples, decisions, spend and the current voice.
sheet     anyone: copy the samples into build/voices/ with an index.html that plays them.
approve   editor: this sample's voice becomes Kristen's voice for every narration.
reject    editor: with a note.

Every request is recorded in tts_requests with its estimated cost; no request starts once recorded speech
cost plus the next request would pass VOICE_SPEND_LIMIT_USD. Google's $70/month Vertex AI cap sits above.
"""
from __future__ import annotations

import hashlib
import html
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.adapters.http import ProviderError
from app.adapters.storage import ObjectStore, sha256_file, shared_key
from app.adapters.vertex import AUDIO_TOKENS_PER_SECOND, SpeechPrices
from app.contracts.handoffs import Storyboard

# Prebuilt Gemini-TTS voices (Google's labels). A mix of warm, bright and youthful voices to start from.
VOICE_SPEED = 1.5    # owner, 2026-12-03: Kristen's recorded lines play 1.5x faster (pitch kept) in every Short (was 1.25x)


def speed_up(wav: bytes, factor: float = VOICE_SPEED) -> bytes:
    """Play a WAV clip `factor` times faster without changing its pitch (ffmpeg atempo). 1.0 returns it unchanged."""
    import subprocess

    if abs(factor - 1.0) < 1e-6:
        return wav
    if not 0.5 <= factor <= 2.0:
        raise ValueError(f"voice speed {factor} must be between 0.5 and 2.0")
    with tempfile.TemporaryDirectory() as d:
        src, dst = Path(d) / "in.wav", Path(d) / "out.wav"
        src.write_bytes(wav)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter:a", f"atempo={factor}", str(dst)],
                       check=True)
        return dst.read_bytes()


DEFAULT_VOICES = ("Sulafat", "Leda", "Laomedeia", "Despina", "Kore", "Aoede")
KNOWN_VOICES = {
    "Achernar": "soft", "Achird": "friendly", "Algenib": "gravelly", "Algieba": "smooth", "Alnilam": "firm",
    "Aoede": "breezy", "Autonoe": "bright", "Callirrhoe": "easy-going", "Charon": "informative",
    "Despina": "smooth", "Enceladus": "breathy", "Erinome": "clear", "Fenrir": "excitable", "Gacrux": "mature",
    "Iapetus": "clear", "Kore": "firm", "Laomedeia": "upbeat", "Leda": "youthful", "Orus": "firm",
    "Puck": "upbeat", "Pulcherrima": "forward", "Rasalgethi": "informative", "Sadachbia": "lively",
    "Sadaltager": "knowledgeable", "Schedar": "even", "Sulafat": "warm", "Umbriel": "easy-going",
    "Vindemiatrix": "gentle", "Zephyr": "bright", "Zubenelgenubi": "casual",
}

KRISTEN_STYLE = ("Warm, curious and quick-witted, like a friendly detective sharing a discovery with one "
                 "viewer. Clear and upbeat, brisk but never rushed, with a light smile in the voice and a "
                 "small pause before the answer.")

DEFAULT_TEXT = ("Hi, I'm Kristen, and this is Comic Spy. The movie shows one thing, but what did the comic "
                "actually do? Let's look at the evidence, side by side.")


class VoiceError(RuntimeError):
    pass


@dataclass
class SampleOutcome:
    voice: str
    request_id: int | None = None
    seconds: float | None = None
    cost: float = 0.0
    error: str | None = None
    skipped: str | None = None


def total_spend(conn) -> float:
    return float(conn.execute("SELECT coalesce(sum(est_cost_usd), 0) FROM tts_requests").fetchone()[0])


def estimate_cost(prices: SpeechPrices, text: str) -> float:
    """At most: ~1.5 tokens per word in, and speech at 2 words per second (slower than any Short) out."""
    words = max(len(text.split()), 1)
    return (words * 1.5 * prices.input + (words / 2.0 + 2) * AUDIO_TOKENS_PER_SECOND * prices.output_audio) / 1e6


def episode_narration(conn, episode_code: str) -> str:
    row = conn.execute("""SELECT r.content FROM episodes e JOIN document_revisions r
                          ON r.id = e.current_storyboard_revision_id WHERE e.episode_code = %s""",
                       (episode_code,)).fetchone()
    if row is None:
        raise VoiceError(f"{episode_code} has no storyboard yet")
    sb = Storyboard.model_validate(row[0])
    return " ".join(b.voiceover.strip() for b in sb.beats if b.voiceover.strip())


def current_voice(conn) -> dict | None:
    row = conn.execute("SELECT voice_name, model, style, sample_request_id, decided_by, decided_at "
                       "FROM kristen_voice").fetchone()
    if row is None:
        return None
    return dict(zip(("voice", "model", "style", "sample_request_id", "decided_by", "decided_at"), row))


def samples(conn, store: ObjectStore, gemini, *, env: str, voices: list[str], text: str, style: str,
            model: str, prices: SpeechPrices, spend_limit: float, actor: str) -> list[SampleOutcome]:
    """conn must be in autocommit mode: each request's record commits on its own."""
    unknown = [v for v in voices if v not in KNOWN_VOICES]
    if unknown:
        raise VoiceError(f"unknown voice {', '.join(unknown)}; choose from {', '.join(sorted(KNOWN_VOICES))}")
    if not text.strip():
        raise VoiceError("the sample script is empty")
    per_request = estimate_cost(prices, text)
    outcomes: list[SampleOutcome] = []
    with tempfile.TemporaryDirectory(prefix="voice-samples-") as tmpdir:
        for voice in voices:
            same = conn.execute("""SELECT id FROM tts_requests WHERE purpose = 'sample' AND outcome = 'generated'
                                   AND voice_name = %s AND model = %s AND style = %s AND text = %s""",
                                (voice, model, style, text)).fetchone()
            if same:
                outcomes.append(SampleOutcome(voice, same[0], skipped="already has this sample"))
                continue
            spent = total_spend(conn)
            if spent + per_request > spend_limit:
                outcomes.append(SampleOutcome(voice, skipped=f"spend guard: ${spent:.2f} of VOICE_SPEND_LIMIT_USD="
                                              f"${spend_limit:.2f} used; no more speech requests"))
                continue
            try:
                res = gemini.speak(model, text, voice, style, prices=prices)
            except ProviderError as exc:
                conn.execute("""INSERT INTO tts_requests (purpose, voice_name, model, style, text, est_cost_usd,
                                    outcome, error) VALUES ('sample', %s, %s, %s, %s, %s, 'failed', %s)""",
                             (voice, model, style, text, exc.cost, str(exc)[:1000]))
                if exc.status == 404:
                    raise VoiceError(f"speech model {model!r} isn't available to this project; set TTS_MODEL in "
                                     ".env (for example gemini-3.1-flash-tts-preview)") from None
                if exc.kind in ("auth", "quota"):
                    raise
                outcomes.append(SampleOutcome(voice, cost=exc.cost, error=str(exc)))
                continue
            digest = hashlib.sha256(f"{model}\n{style}\n{text}".encode()).hexdigest()[:10]
            path = Path(tmpdir) / f"{voice.lower()}-{digest}.wav"
            path.write_bytes(res.wav)
            object_key = shared_key(env, "voice-samples", path.name)
            store.put_immutable(object_key, path, "audio/wav")
            provenance = {"origin": "tts", "created_by": "voice_samples", "tool": res.model,
                          "prompt_or_brief_ref": f"voice sample {voice}" + ("" if res.style_sent else " (no style)")}
            with conn.transaction():
                asset_id = conn.execute(
                    """INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance,
                                           created_by)
                       VALUES (%s, 'other', %s, %s, 'audio/wav', %s, %s::jsonb, %s) RETURNING id""",
                    (f"VOICE-SAMPLE-{voice.upper()}-{digest}", object_key, sha256_file(path), path.stat().st_size,
                     json.dumps(provenance), actor)).fetchone()[0]
                rid = conn.execute(
                    """INSERT INTO tts_requests (purpose, voice_name, model, style, text, input_tokens, output_tokens,
                                                 seconds, est_cost_usd, outcome, asset_id)
                       VALUES ('sample', %s, %s, %s, %s, %s, %s, %s, %s, 'generated', %s) RETURNING id""",
                    (voice, model, style if res.style_sent else "", text, res.input_tokens, res.output_tokens,
                     res.seconds, res.cost_usd, asset_id)).fetchone()[0]
            outcomes.append(SampleOutcome(voice, rid, res.seconds, res.cost_usd))
    conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s, 'voice.samples', "
                 "'voice', %s, %s::jsonb)",
                 (actor, model, json.dumps({"voices": voices, "made": [o.voice for o in outcomes if o.seconds],
                                            "cost": round(sum(o.cost for o in outcomes), 6)})))
    return outcomes


def list_samples(conn) -> list[dict]:
    cols = ("id", "voice", "model", "style", "seconds", "cost", "outcome", "error", "decision", "note",
            "object_key", "text")
    rows = conn.execute("""SELECT t.id, t.voice_name, t.model, t.style, t.seconds, t.est_cost_usd, t.outcome, t.error,
                                  d.decision, d.note, a.object_key, t.text
                           FROM tts_requests t LEFT JOIN assets a ON a.id = t.asset_id
                           LEFT JOIN LATERAL (SELECT decision, note FROM kristen_voice_decisions
                                              WHERE tts_request_id = t.id ORDER BY id DESC LIMIT 1) d ON true
                           WHERE t.purpose = 'sample' ORDER BY t.id""").fetchall()
    return [dict(zip(cols, r)) for r in rows]


def _newest_sample(conn, voice: str) -> int:
    row = conn.execute("""SELECT max(id) FROM tts_requests WHERE purpose = 'sample' AND outcome = 'generated'
                          AND voice_name = %s""", (voice,)).fetchone()
    if row[0] is None:
        raise VoiceError(f"there's no {voice} sample yet")
    return row[0]


def decide(conn, voice: str, decision: str, note: str | None, sample_id: int | None = None) -> int:
    """Approve or reject a voice's newest sample (or a given sample). Returns the sample's request id."""
    if decision == "rejected" and not note:
        raise VoiceError("a rejection needs --note")
    rid = sample_id or _newest_sample(conn, voice)
    conn.execute("INSERT INTO kristen_voice_decisions (tts_request_id, decision, note) VALUES (%s, %s, %s)",
                 (rid, decision, note))
    return rid


def write_sheet(conn, store: ObjectStore, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = list_samples(conn)
    chosen = current_voice(conn)
    cards = []
    for r in reversed(rows):
        if r["outcome"] != "generated":
            body = f'<p class="err">{html.escape(r["error"] or "no audio")}</p>'
        else:
            name = f"{r['voice'].lower()}-{r['id']}.wav"
            try:
                if not (out_dir / name).exists():
                    store.fetch(r["object_key"], out_dir / name)
                body = f'<audio controls preload="none" src="{name}"></audio>'
            except (OSError, RuntimeError) as exc:   # shown on the page rather than hiding every other sample
                body = f'<p class="err">audio missing from storage: {html.escape(str(exc)[:200])}</p>'
        state = r["decision"] or ("failed" if r["outcome"] != "generated" else "waiting")
        css = state
        if chosen and chosen["sample_request_id"] == r["id"]:
            state, css = "Kristen's voice", "approved"
        note = f'<p class="note">{html.escape(r["note"])}</p>' if r["note"] else ""
        secs = f" · {float(r['seconds']):.1f}s" if r["seconds"] else ""
        cards.append(f"""<section class="{css}"><h2>{html.escape(r['voice'])}
<span>{html.escape(KNOWN_VOICES.get(r['voice'], ''))} · {html.escape(state)}{secs}</span></h2>{body}{note}</section>""")
    text = rows[-1]["text"] if rows else ""
    index = out_dir / "index.html"
    index.write_text(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Kristen voice samples</title>
<style>
body{{font:15px/1.45 -apple-system,system-ui,sans-serif;margin:24px;background:#111;color:#eee;max-width:760px}}
section{{background:#1c1c1c;border-radius:10px;padding:14px 16px;margin:0 0 14px;border-left:4px solid #444}}
section.approved{{border-left-color:#3a3}} section.rejected{{border-left-color:#a33;opacity:.6}}
h2{{font-size:17px;margin:0 0 8px}} h2 span{{font-size:13px;color:#aaa;font-weight:400;margin-left:8px}}
audio{{width:100%}} .note,.err{{color:#e99;font-size:13px}} blockquote{{color:#ccc;border-left:3px solid #555;margin:0 0 18px;padding-left:12px}}
</style></head><body>
<h1>Kristen voice samples</h1>
<blockquote>{html.escape(text)}</blockquote>
<p>Pick one: <code>cs voice approve Sulafat</code> · Not right: <code>cs voice reject Kore --note "too flat"</code></p>
{''.join(cards)}
</body></html>""", encoding="utf-8")
    return index
