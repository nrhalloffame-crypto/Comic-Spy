"""Final-cut QC before a Short is posted (docs/STOP_MOTION.md · "QC before posting").

Checks a finished MP4 the way a careful editor would before uploading, in code:

- length: the picture has every frame for its duration and the sound runs to the end (a mux with `-shortest` or a
  short audio track silently drops the last frames);
- format: 1080 × 1920 at 30 fps with an audio track;
- loudness: integrated loudness near -14 LUFS (what YouTube plays back at) with true peaks under -1 dBTP;
  `fix` writes a normalised copy instead of guessing;
- brightness: the average stays bright (comic art should, mean luma 80+ of 255), and dark frames are listed;
- caption band: a contact strip of the caption area, every half second, to look at (nothing may touch captions);
- narration: Gemini transcribes the final mix and the words are compared with the script, so music and sound
  effects never bury a line (a few cents a check; skipped without a script).

Lessons after the bright-kit QC list (ScriptForge / bright mode), shared with the owner by its developer.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

TARGET_LUFS, LUFS_TOLERANCE, MAX_TRUE_PEAK = -14.0, 1.5, -1.0
MIN_BRIGHTNESS, DARK = 80.0, 50.0
MIN_WORD_MATCH = 0.92
BAND = {"y": 1290, "h": 330}     # where captions sit in our layouts (1405-1500 lines), with margin


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    warn_only: bool = False


@dataclass
class Report:
    file: str
    checks: list[Check] = field(default_factory=list)
    cost_usd: float = 0.0

    @property
    def passed(self) -> bool:
        return all(c.ok or c.warn_only for c in self.checks)

    def to_json(self) -> str:
        return json.dumps({"file": self.file, "passed": self.passed, "cost_usd": self.cost_usd,
                           "checks": [asdict(c) for c in self.checks]}, indent=2)


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=False, check=False)


def probe(path: Path) -> dict:
    r = _run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_format", "-of", "json", str(path)])
    if r.returncode:
        raise RuntimeError(f"ffprobe failed: {r.stderr.decode(errors='replace')[-400:]}")
    return json.loads(r.stdout)


def length_checks(info: dict, fps: float = 30.0) -> list[Check]:
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    out: list[Check] = []
    if v is None:
        return [Check("format", False, "no video stream")]
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    num, den = (v.get("r_frame_rate") or "0/1").split("/")
    rate = float(num) / float(den or 1)
    out.append(Check("format", (w, h) == (1080, 1920) and abs(rate - fps) < 0.01 and a is not None,
                     f"{w}x{h} at {rate:g} fps, {'with' if a else 'NO'} audio"))
    vdur = float(v.get("duration") or info.get("format", {}).get("duration") or 0)
    frames = int(v.get("nb_read_frames") or v.get("nb_frames") or 0)
    expected = round(vdur * rate)
    out.append(Check("frames", abs(frames - expected) <= 1, f"{frames} frames for {vdur:.3f} s (expected {expected})"))
    if a is not None:
        adur = float(a.get("duration") or 0)
        out.append(Check("audio length", adur >= vdur - 0.1,
                         f"audio {adur:.3f} s vs picture {vdur:.3f} s" +
                         ("" if adur >= vdur - 0.1 else ": the sound stops early (re-mux with padded audio)")))
    return out


def parse_loudness(stderr: str) -> tuple[float | None, float | None]:
    """Integrated loudness (LUFS) and true peak (dBTP) from ffmpeg's ebur128 summary."""
    summary = stderr[stderr.rfind("Summary:"):] if "Summary:" in stderr else stderr
    i = re.search(r"I:\s+(-?[\d.]+|-inf)\s+LUFS", summary)
    p = re.search(r"Peak:\s+(-?[\d.]+|-inf)\s+dBFS", summary)
    f = lambda m: None if not m or m.group(1) == "-inf" else float(m.group(1))  # noqa: E731
    return f(i), f(p)


def loudness_check(path: Path) -> Check:
    r = _run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true", "-vn", "-f", "null",
              "-"])
    lufs, peak = parse_loudness(r.stderr.decode(errors="replace"))
    if lufs is None:
        return Check("loudness", False, "no loudness reading (silent or no audio)")
    ok = abs(lufs - TARGET_LUFS) <= LUFS_TOLERANCE and (peak is None or peak <= MAX_TRUE_PEAK)
    return Check("loudness", ok, f"{lufs:.1f} LUFS (target {TARGET_LUFS:g} ± {LUFS_TOLERANCE:g}), true peak "
                 f"{'n/a' if peak is None else f'{peak:.1f} dBTP'} (≤ {MAX_TRUE_PEAK:g})")


def normalise(path: Path, out: Path) -> Path:
    """A copy at -14 LUFS / -1.5 dBTP; the picture is copied untouched."""
    r = _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-c:v", "copy",
              "-af", f"loudnorm=I={TARGET_LUFS:g}:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
              str(out)])
    if r.returncode:
        raise RuntimeError(f"loudness fix failed: {r.stderr.decode(errors='replace')[-400:]}")
    return out


def brightness_values(path: Path) -> list[float]:
    n = 64 * 36 * 3
    r = _run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vf", "fps=2,scale=64:36", "-pix_fmt", "rgb24",
              "-f", "rawvideo", "-"])
    raw = r.stdout
    return [sum(0.2126 * raw[k * n + i] + 0.7152 * raw[k * n + i + 1] + 0.0722 * raw[k * n + i + 2]
                for i in range(0, n, 3)) / (n / 3) for k in range(len(raw) // n)]


def brightness_check(values: list[float]) -> Check:
    if not values:
        return Check("brightness", False, "no frames read")
    mean = sum(values) / len(values)
    dark = [f"{k / 2:.1f}s" for k, x in enumerate(values) if x < DARK]
    return Check("brightness", mean >= MIN_BRIGHTNESS,
                 f"mean {mean:.0f}/255 (≥ {MIN_BRIGHTNESS:g}); dark frames: {', '.join(dark[:12]) or 'none'}",
                 warn_only=True)


def caption_strip(path: Path, out: Path) -> Check:
    r = _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-vf",
              f"fps=2,crop=1080:{BAND['h']}:0:{BAND['y']},scale=360:-1,tile=6x15:padding=12:color=red",
              "-frames:v", "1", str(out)])
    return Check("caption band", r.returncode == 0, f"look at {out.name}: nothing may touch the captions",
                 warn_only=True)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", (text or "").lower().replace("’", "'").replace("'", ""))


def word_match(script: str, heard: str) -> tuple[float, list[str]]:
    """How much of the script survives in what was heard (0-1), and the script words that went missing."""
    want, got = words(script), words(heard)
    if not want:
        return 1.0, []
    sm = SequenceMatcher(None, want, got, autojunk=False)
    kept = sum(b.size for b in sm.get_matching_blocks())
    missing: list[str] = []
    for tag, i1, i2, _, _ in sm.get_opcodes():
        if tag in ("delete", "replace"):
            missing.extend(want[i1:i2])
    return kept / len(want), missing


TRANSCRIBE = ("Transcribe the spoken narration in this audio exactly, word for word, ignoring music and sound effects. "
              'Return JSON: {"transcript": "..."}')


def narration_check(gemini, model: str, path: Path, script: str, workdir: Path) -> tuple[Check, float]:
    wav = workdir / "qc_narration.mp3"
    r = _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
              "-b:a", "48k", str(wav)])
    if r.returncode:
        return Check("narration", False, "could not extract the audio"), 0.0
    res = gemini.json_from_media(model, wav.read_bytes(), "audio/mpeg", TRANSCRIBE, max_tokens=4096)
    score, missing = word_match(script, str((res.data or {}).get("transcript", "")))
    detail = f"{score:.0%} of the script heard (≥ {MIN_WORD_MATCH:.0%})"
    if missing:
        detail += f"; missing or misheard: {' '.join(missing[:20])}"
    return Check("narration", score >= MIN_WORD_MATCH, detail), res.cost_usd


def run(path: Path, *, script: str | None = None, gemini=None, model: str | None = None,
        fix_loudness: bool = False, workdir: Path | None = None) -> tuple[Report, Path]:
    """All checks; with fix_loudness a normalised copy (<name>_qc.mp4) is written and checked instead."""
    workdir = workdir or path.parent
    target = path
    if fix_loudness and not loudness_check(path).ok:
        target = normalise(path, path.with_name(path.stem + "_qc.mp4"))
    rep = Report(str(target))
    rep.checks += length_checks(probe(target))
    rep.checks.append(loudness_check(target))
    rep.checks.append(brightness_check(brightness_values(target)))
    rep.checks.append(caption_strip(target, workdir / f"{target.stem}_captions.png"))
    if script and gemini is not None and model:
        check, cost = narration_check(gemini, model, target, script, workdir)
        rep.checks.append(check)
        rep.cost_usd += cost
    (workdir / f"{target.stem}_qc.json").write_text(rep.to_json() + "\n")
    return rep, target
