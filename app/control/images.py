"""Panel illustrations (Agent 3: "prepare original screen and comic illustrations").

generate  (render service, which holds the Vertex key) Gemini draws each panel of the episode's current
          storyboard as an original 9:16 illustration, with Kristen's approved references attached so
          her design and the house style stay consistent. Every request is recorded with its cost.
list      anyone: attempts, decisions and spend.
sheet     anyone: copy the current images into build/images/<code>/ with an index.html to look at.
approve   editor: the image becomes cleared for production (one approved image per panel).
reject    editor: with a note; the next `generate` redraws that panel and is told why.

Two spending limits apply before every request (decision 0001): the recorded cost of every image
request ever made must stay under IMAGE_SPEND_LIMIT_USD, and each storyboard panel gets at most
MAX_IMAGE_ATTEMPTS_PER_PANEL requests. Google's own $70/month Vertex AI cap sits above both.
"""
from __future__ import annotations

import html
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.adapters.http import ProviderError
from app.adapters.storage import ObjectStore, episode_key, sha256_file
from app.adapters.vertex import IMAGE_TOKENS, ImagePrices
from app.composition import COMPOSITION_RULES, SHOT_GUIDE
from app.control.cast import in_panel, load_cast
from app.control.cast import reference as cast_reference
from app.contracts.handoffs import Panel, Storyboard

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
STYLE_ANCHOR = "reference_portrait"

PURPOSES = {
    "question": "the hook: Kristen asks the episode's question",
    "screen_setup": "what happens in the film (an illustrated reconstruction of the screen moment)",
    "comic_evidence": "what happens in the comic (an illustrated reconstruction of the comic moment)",
    "comparison_reveal": "the reveal: the screen version and the comic version side by side or stacked",
    "character_payoff": "the payoff: Kristen answers the question",
}

RULES = """Rules:
- This is original artwork in Comic Spy's house style: match the line work, colouring and lighting of the \
attached Kristen reference image(s).
- It is a reconstruction, not a copy: never reproduce a film frame, film poster or published comic panel, \
and never imitate a specific comic artist's drawing style.
- Never draw a real actor's likeness. Draw the characters as original designs that suggest the scene \
through setting, clothing colours, posture and action.
- Costumed characters may wear their costume as fans know it, emblem included (owner's decision 2026-12-02, \
docs/decisions/0002-costume-emblems.md), drawn in our house style. Never draw publisher or film logos, \
title lettering, cover layouts or brand marks, and never place an emblem on its own as a graphic.
- No text of any kind: no letters, captions, labels, speech bubbles, sound effects or signatures. The \
editor adds labels and captions later, so keep the top 15% and bottom 20% of the frame free of key detail.
- One clear focal point, large enough to read on a phone screen."""


class ImageError(RuntimeError):
    pass


@dataclass
class PanelOutcome:
    panel_id: str
    attempt: int | None = None
    cost: float = 0.0
    asset_key: str | None = None
    error: str | None = None
    skipped: str | None = None


def estimate_cost(prices: ImagePrices, size: str, reference_images: int = 2) -> float:
    """What one request will cost at most, so the guard stops before crossing the limit."""
    tin = reference_images * 1120 + 1500  # images plus the prompt
    return (tin * prices.input + IMAGE_TOKENS.get(size, 2520) * prices.output_image + 300 * prices.output_text) / 1e6


def panel_prompt(sb: Storyboard, panel: Panel, beat_visuals: list[str], rejected_notes: list[str],
                 direction: str | None = None, editor_notes: list[str] | None = None,
                 cast: list | None = None, first_cast_image: int = 2) -> str:
    """direction replaces the storyboard's art direction (and its edit notes) when the editor rewrites it,
    for example to describe a scene without the names that set off Google's content filter. Kristen's
    panels never name the film or comic: they show her, and the names only invite the filter."""
    lines = [f"Draw one original illustration: panel {panel.panel_id} of 5 in a vertical (9:16) YouTube Short "
             f"for Comic Spy, which compares a superhero film moment with the comic it draws on."]
    if not panel.kristen_pose and not direction:
        lines.append(f"Film: {sb.screen_release}. Comic: {sb.comic_issue}.")
    lines += [f"This panel is {PURPOSES[panel.purpose]}.",
              f"Art direction: {direction or panel.illustration_direction}",
             f"Framing: {panel.framing}",
             f"Default shot for this panel (the art direction and framing above win if they differ): "
             f"{SHOT_GUIDE[panel.purpose]}"]
    if beat_visuals and not direction:
        lines.append("Edit notes for this panel: " + " ".join(beat_visuals))
    if panel.kristen_pose:
        if panel.kristen_pose.value == STYLE_ANCHOR:
            lines.append("Kristen, the channel's narrator, appears in this panel as in the attached reference "
                         "portrait.")
        else:
            lines.append(f"Kristen, the channel's narrator, appears in this panel in the pose of the second "
                         f"attached image ({panel.kristen_pose.value.replace('_', ' ')}).")
        lines.append("Keep her design exactly as in the references: same face, proportions, outfit, glasses and "
                     "colours. Do not add other characters' features to her.")
    else:
        lines.append("Kristen does not appear in this panel: the first attached image is a style reference only.")
    for i, member in enumerate(cast or []):
        lines.append(f"Attached image {first_cast_image + i} is the channel's official reference for {member.name}. "
                     f"Whenever {member.name} appears, draw him exactly as in that picture: same face, hair, build, "
                     f"clothes and colours, in this panel's pose and lighting. Do not copy its background or framing."
                     + (f" ({member.look})" if member.look else ""))
    if rejected_notes:
        lines.append("Earlier drafts of this panel were rejected by the editor. Fix this: "
                     + " ".join(f"({n})" for n in rejected_notes))
    if editor_notes:
        lines.append("The editor's notes for these drawings (follow them unless they would break the rules below): "
                     + " ".join(f"({n})" for n in editor_notes))
    return "\n".join(lines) + "\n\n" + COMPOSITION_RULES + "\n\n" + RULES


def _current(conn, code: str):
    row = conn.execute("""SELECT e.id, e.live, r.id, r.revision, r.content FROM episodes e
                          JOIN document_revisions r ON r.id = e.current_storyboard_revision_id
                          WHERE e.episode_code = %s""", (code,)).fetchone()
    if row is None:
        raise ImageError(f"{code} has no storyboard yet")
    return row


def _kristen_reference(conn, store: ObjectStore, pose: str, tmp: Path) -> tuple[bytes, str]:
    key = f"KRISTEN-{pose.upper().replace('_', '-')}"
    row = conn.execute("""SELECT a.object_key, a.content_type, c.status FROM assets a
                          LEFT JOIN current_asset_clearances c ON c.asset_id = a.id AND c.intended_use = 'production'
                          WHERE a.asset_key = %s""", (key,)).fetchone()
    if row is None:
        raise ImageError(f"Kristen reference {key} isn't in storage; run `comic-spy seed` first")
    if row[2] != "cleared":
        raise ImageError(f"Kristen reference {key} isn't cleared for production ({row[2] or 'no decision'})")
    path = store.fetch(row[0], tmp / f"{key}.ref")
    return path.read_bytes(), row[1]


def _panel_key(p: dict | Panel) -> tuple:
    d = p if isinstance(p, dict) else p.model_dump(mode="json")
    return d.get("purpose"), d.get("illustration_direction"), d.get("kristen_pose")


def approved_images(conn, storyboard_revision_id: int, sb: Storyboard) -> dict[str, dict]:
    """panel -> approved, production-cleared image for this storyboard revision. An image approved on an
    earlier revision of the same storyboard carries over when the panel's purpose, art direction and Kristen
    pose are unchanged (exact edits never touch them), so wording fixes don't force redraws."""
    rows = conn.execute(
        """SELECT p.panel_id, p.storyboard_revision_id, r.revision, r.content, a.asset_key, a.sha256, a.object_key,
                  p.attempt
           FROM panel_images p JOIN assets a ON a.id = p.asset_id
           JOIN current_asset_clearances c ON c.asset_id = a.id AND c.intended_use = 'production'
           JOIN document_revisions r ON r.id = p.storyboard_revision_id
           WHERE p.episode_id = (SELECT d.episode_id FROM document_revisions x JOIN documents d ON d.id = x.document_id
                                 WHERE x.id = %s)
             AND p.status = 'approved' AND c.status = 'cleared'
           ORDER BY (p.storyboard_revision_id = %s) DESC, r.revision DESC""",
        (storyboard_revision_id, storyboard_revision_id)).fetchall()
    wanted = {p.panel_id: _panel_key(p) for p in sb.panels}
    out: dict[str, dict] = {}
    for pid, rev_id, revision, content, asset_key, sha, object_key, attempt in rows:
        if pid in out or pid not in wanted:
            continue
        if rev_id != storyboard_revision_id:
            old = next((p for p in content.get("panels", []) if p.get("panel_id") == pid), None)
            if old is None or _panel_key(old) != wanted[pid]:
                continue
        out[pid] = {"asset_key": asset_key, "sha256": sha, "object_key": object_key, "revision": revision,
                    "attempt": attempt, "carried": rev_id != storyboard_revision_id}
    return out


def total_spend(conn) -> float:
    """Every image request ever: panel drawings, depth maps and stop-motion pose frames."""
    return float(conn.execute("SELECT (SELECT coalesce(sum(est_cost_usd), 0) FROM panel_images) + "
                              "(SELECT coalesce(sum(est_cost_usd), 0) FROM panel_depths) + "
                              "(SELECT coalesce(sum(est_cost_usd), 0) FROM pose_frames)").fetchone()[0])


def generate(conn, store: ObjectStore, gemini, *, env: str, episode_code: str, panels: list[str] | None,
             model: str, size: str, prices: ImagePrices, spend_limit: float, max_attempts: int,
             actor: str, direction: str | None = None,
             editor_notes: list[str] | None = None) -> list[PanelOutcome]:
    """editor_notes: the editor's station notes for Agent 3 on this Short (added to every panel's prompt).
    conn must be in autocommit mode: each panel's records commit on their own, so a request that was
    paid for is recorded even if a later one fails."""
    episode_id, live, rev_id, revision, content = _current(conn, episode_code)
    if not live:
        raise ImageError(f"{episode_code} is a fixture episode; images are only drawn for live episodes")
    sb = Storyboard.model_validate(content)
    wanted = [p for p in sb.panels if not panels or p.panel_id in panels]
    if panels and len(wanted) != len(set(panels)):
        raise ImageError(f"unknown panel in {panels}; use P1-P5")
    if direction and len(wanted) != 1:
        raise ImageError("--direction rewrites one panel's art direction; name exactly one --panel")
    per_request = estimate_cost(prices, size)
    outcomes: list[PanelOutcome] = []
    with tempfile.TemporaryDirectory(prefix="panel-images-") as tmpdir:
        tmp = Path(tmpdir)
        refs: dict[str, tuple[bytes, str]] = {}
        cast_refs: dict[str, tuple[bytes, str]] = {}
        cast = load_cast()
        carried = {pid: a for pid, a in approved_images(conn, rev_id, sb).items() if a["carried"]}
        for panel in wanted:
            pid = panel.panel_id
            if pid in carried and not panels:
                outcomes.append(PanelOutcome(pid, skipped=f"approved on storyboard revision {carried[pid]['revision']} "
                                             "(same art direction)"))
                continue
            history = conn.execute("""SELECT attempt, outcome, status, decision_note FROM panel_images
                                      WHERE storyboard_revision_id = %s AND panel_id = %s ORDER BY attempt""",
                                   (rev_id, pid)).fetchall()
            live_images = [h for h in history if h[1] == "generated" and h[2] in ("proposed", "approved")]
            if live_images and not panels:
                state = "approved" if any(h[2] == "approved" for h in live_images) else "waiting for your review"
                outcomes.append(PanelOutcome(pid, skipped=f"has an image {state} (attempt {live_images[-1][0]})"))
                continue
            if any(h[2] == "approved" for h in live_images):
                outcomes.append(PanelOutcome(pid, skipped="already approved; reject it first to redraw"))
                continue
            # The cap counts drawings: a request Google blocks costs about $0.002 and still counts toward the
            # spend guard, but doesn't use up a try. A hard ceiling of twice the cap stops endless retries.
            drawn = sum(1 for h in history if h[1] == "generated")
            if drawn >= max_attempts or len(history) >= 2 * max_attempts:
                why = f"{max_attempts} drawings" if drawn >= max_attempts else f"{len(history)} requests"
                outcomes.append(PanelOutcome(pid, skipped=f"reached {why} for this storyboard revision; revise the "
                                             "storyboard or raise MAX_IMAGE_ATTEMPTS_PER_PANEL"))
                continue
            spent = total_spend(conn)
            if spent + per_request > spend_limit:
                outcomes.append(PanelOutcome(pid, skipped=f"spend guard: ${spent:.2f} of IMAGE_SPEND_LIMIT_USD="
                                             f"${spend_limit:.2f} used; no more image requests"))
                continue
            poses = [STYLE_ANCHOR] + ([panel.kristen_pose.value] if panel.kristen_pose
                                      and panel.kristen_pose.value != STYLE_ANCHOR else [])
            for pose in poses:
                if pose not in refs:
                    refs[pose] = _kristen_reference(conn, store, pose, tmp)
            visuals = [b.graphic_instructions for b in sb.beats if b.panel_id == pid and b.graphic_instructions]
            notes = [h[3] for h in history if h[2] == "rejected" and h[3]]
            members = in_panel([direction or panel.illustration_direction, panel.kristen_line or "", *visuals], cast)
            for m in members:
                if m.slug not in cast_refs:
                    cast_refs[m.slug] = cast_reference(conn, store, env, m, tmp, actor)
            prompt = panel_prompt(sb, panel, visuals[:3], notes[-2:], direction, editor_notes,
                                  cast=members, first_cast_image=len(poses) + 1)
            attempt = (history[-1][0] if history else 0) + 1
            try:
                res = gemini.generate_image(model, prompt,
                                            [refs[p] for p in poses] + [cast_refs[m.slug] for m in members],
                                            prices=prices, aspect_ratio="9:16", image_size=size)
            except ProviderError as exc:
                conn.execute("""INSERT INTO panel_images (episode_id, storyboard_revision_id, panel_id, attempt, model,
                                    image_size, prompt, est_cost_usd, outcome, error)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'failed', %s)""",
                             (episode_id, rev_id, pid, attempt, model, size, prompt, exc.cost, str(exc)[:1000]))
                if exc.status == 404:
                    raise ImageError(f"image model {model!r} isn't available to this project (Google may have "
                                     "retired it); set IMAGE_MODEL in .env to a current model") from None
                if exc.kind in ("auth", "quota"):
                    raise
                outcomes.append(PanelOutcome(pid, attempt, exc.cost, error=str(exc)))
                continue
            ext = EXTENSIONS.get(res.mime_type)
            if ext is None:
                raise ImageError(f"Gemini returned {res.mime_type}, which storage doesn't accept")
            asset_key = f"{episode_code}-R{revision}-{pid}-A{attempt}"
            path = tmp / f"{pid}.{ext}"
            path.write_bytes(res.image)
            object_key = episode_key(env, episode_code, "illustration", revision, attempt, path.name)
            store.put_immutable(object_key, path, res.mime_type)
            provenance = {"origin": "original_illustration", "created_by": "agent3_render", "tool": res.model,
                          "prompt_or_brief_ref": f"storyboard r{revision} {pid}", "source_refs": list(panel.claim_ids)}
            with conn.transaction():
                asset_id = conn.execute(
                    """INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type, byte_size,
                                           provenance, created_by)
                       VALUES (%s, %s, 'illustration', %s, %s, %s, %s, %s::jsonb, %s) RETURNING id""",
                    (asset_key, episode_id, object_key, sha256_file(path), res.mime_type, path.stat().st_size,
                     json.dumps(provenance), actor)).fetchone()[0]
                conn.execute("""INSERT INTO asset_clearances (asset_id, intended_use, status, decided_by)
                                VALUES (%s, 'production', 'pending', %s)""", (asset_id, actor))
                conn.execute("""INSERT INTO panel_images (episode_id, storyboard_revision_id, panel_id, attempt, model,
                                    image_size, prompt, input_tokens, output_tokens, est_cost_usd, outcome, asset_id)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'generated', %s)""",
                             (episode_id, rev_id, pid, attempt, res.model, size, prompt, res.input_tokens,
                              res.output_tokens, res.cost_usd, asset_id))
            outcomes.append(PanelOutcome(pid, attempt, res.cost_usd, asset_key))
    conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s, 'images.generate', "
                 "'episode', %s, %s::jsonb)",
                 (actor, episode_code, json.dumps({"revision": revision, "model": model, "size": size,
                                                    "drawn": [o.panel_id for o in outcomes if o.asset_key],
                                                    "cost": round(sum(o.cost for o in outcomes), 6)})))
    return outcomes


def list_images(conn, episode_code: str) -> tuple[int, list[dict]]:
    _, _, rev_id, revision, _ = _current(conn, episode_code)
    cols = ("panel", "attempt", "outcome", "status", "cost", "error", "note", "decided_by", "object_key",
            "content_type", "model")
    rows = conn.execute("""SELECT p.panel_id, p.attempt, p.outcome, p.status, p.est_cost_usd, p.error,
                                  p.decision_note, p.decided_by, a.object_key, a.content_type, p.model
                           FROM panel_images p LEFT JOIN assets a ON a.id = p.asset_id
                           WHERE p.storyboard_revision_id = %s ORDER BY p.panel_id, p.attempt""",
                        (rev_id,)).fetchall()
    return revision, [dict(zip(cols, r)) for r in rows]


def decide(conn, episode_code: str, panel_id: str, attempt: int | None, decision: str, note: str | None) -> int:
    """Approve or reject one image; attempt None means the panel's newest image. Returns the attempt."""
    if decision == "rejected" and not note:
        raise ImageError("a rejection needs --note saying what to fix (the next drawing is told)")
    _, _, rev_id, revision, _ = _current(conn, episode_code)
    if attempt is None:
        row = conn.execute("""SELECT max(attempt) FROM panel_images WHERE storyboard_revision_id = %s
                              AND panel_id = %s AND outcome = 'generated'""", (rev_id, panel_id)).fetchone()
        if row[0] is None:
            raise ImageError(f"{panel_id} has no image yet on storyboard revision {revision}")
        attempt = row[0]
    row = conn.execute("""SELECT outcome, status FROM panel_images
                          WHERE storyboard_revision_id = %s AND panel_id = %s AND attempt = %s""",
                       (rev_id, panel_id, attempt)).fetchone()
    if row is None:
        raise ImageError(f"{episode_code} storyboard revision {revision} has no {panel_id} attempt {attempt}")
    if row[0] != "generated":
        raise ImageError(f"{panel_id} attempt {attempt} produced no image")
    if decision == "approved":
        if row[1] != "proposed":
            raise ImageError(f"{panel_id} attempt {attempt} is already {row[1]}")
        other = conn.execute("""SELECT attempt FROM panel_images WHERE storyboard_revision_id = %s
                                AND panel_id = %s AND status = 'approved'""", (rev_id, panel_id)).fetchone()
        if other:
            raise ImageError(f"{panel_id} attempt {other[0]} is already approved; reject it first")
    elif row[1] == "rejected":
        raise ImageError(f"{panel_id} attempt {attempt} is already rejected")
    conn.execute("""UPDATE panel_images SET status = %s, decision_note = %s
                    WHERE storyboard_revision_id = %s AND panel_id = %s AND attempt = %s""",
                 (decision, note, rev_id, panel_id, attempt))
    return attempt


def write_sheet(conn, store: ObjectStore, episode_code: str, out_dir: Path) -> Path:
    """Copy the current storyboard revision's images next to an index.html, newest attempt first."""
    _, _, _, revision, content = _current(conn, episode_code)
    sb = Storyboard.model_validate(content)
    _, rows = list_images(conn, episode_code)
    out_dir.mkdir(parents=True, exist_ok=True)
    spend = total_spend(conn)
    cards = []
    for panel in sb.panels:
        attempts = [r for r in rows if r["panel"] == panel.panel_id]
        figs = []
        for r in sorted(attempts, key=lambda r: -r["attempt"]):
            label = f"attempt {r['attempt']} · {r['status'] if r['outcome'] == 'generated' else 'failed'}"
            if r["outcome"] == "generated":
                name = f"{panel.panel_id}-a{r['attempt']}.{EXTENSIONS.get(r['content_type'], 'png')}"
                if not (out_dir / name).exists():
                    store.fetch(r["object_key"], out_dir / name)
                img = f'<img src="{name}" alt="{panel.panel_id} attempt {r["attempt"]}">'
            else:
                img = f'<div class="failed">{html.escape(r["error"] or "no image")}</div>'
            note = f'<p class="note">{html.escape(r["note"])}</p>' if r["note"] else ""
            figs.append(f'<figure class="{r["status"]}">{img}<figcaption>{label}</figcaption>{note}</figure>')
        if not figs:
            figs.append('<div class="failed">not drawn yet</div>')
        who = f" · Kristen: {html.escape(panel.kristen_pose.value)}" if panel.kristen_pose else ""
        line = f"<p><b>Kristen:</b> {html.escape(panel.kristen_line)}</p>" if panel.kristen_line else ""
        labels = (f"<p><b>Labels added later:</b> {html.escape(' / '.join(panel.source_labels))}</p>"
                  if panel.source_labels else "")
        cards.append(f"""<section><h2>{panel.panel_id} · {html.escape(panel.purpose.replace('_', ' '))}{who}</h2>
{line}<p><b>Art direction:</b> {html.escape(panel.illustration_direction)}</p>{labels}
<div class="row">{''.join(figs)}</div></section>""")
    index = out_dir / "index.html"
    index.write_text(f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>{episode_code} panels · storyboard r{revision}</title>
<style>
body{{font:15px/1.45 -apple-system,system-ui,sans-serif;margin:24px;background:#111;color:#eee}}
h1{{font-size:20px}} h2{{font-size:16px;margin:0 0 6px}} section{{margin:0 0 28px;padding:16px;background:#1c1c1c;border-radius:10px}}
p{{margin:4px 0;color:#ccc}} .row{{display:flex;gap:14px;flex-wrap:wrap;margin-top:10px}}
figure{{margin:0;width:240px}} img{{width:240px;aspect-ratio:9/16;object-fit:cover;border-radius:8px;border:3px solid #444}}
figure.approved img{{border-color:#3a3}} figure.rejected img{{border-color:#a33;opacity:.55}}
figcaption{{font-size:13px;color:#aaa;margin-top:4px}} .note{{font-size:13px;color:#e99}}
.failed{{width:240px;aspect-ratio:9/16;display:flex;align-items:center;justify-content:center;text-align:center;
padding:10px;box-sizing:border-box;background:#2a1a1a;color:#e99;border-radius:8px;font-size:13px}}
</style></head><body>
<h1>{episode_code} · storyboard revision {revision} · image spend so far ${spend:.2f}</h1>
<p>Approve: <code>cs images approve {episode_code} P1 P2</code> · Reject: <code>cs images reject {episode_code} P3 --note "what to fix"</code> (the newest image of each panel; add <code>--attempt N</code> for an older one)</p>
{''.join(cards)}
</body></html>""", encoding="utf-8")
    return index
