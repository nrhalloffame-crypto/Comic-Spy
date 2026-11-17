"""Section 1.3 trace: follow one episode across the database, worker logs and private media.

`trace_report` checks, for the episode:
  * every job succeeded, each attempt has a log, and each job consumed the exact revision,
    render or release the previous stage produced;
  * every stored object (renders, captions, references) exists and its bytes still match
    the recorded SHA-256;
  * the approval, release and final render name the same checksum;
  * reporting and memory ran from the release, and the vault summary matches its record.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.adapters.storage import ObjectStore, sha256_file


@dataclass
class TraceReport:
    episode_code: str
    jobs: list[dict] = field(default_factory=list)
    revisions: list[dict] = field(default_factory=list)
    objects: list[dict] = field(default_factory=list)
    renders: list[dict] = field(default_factory=list)
    reviews: list[dict] = field(default_factory=list)
    approval: dict | None = None
    release: dict | None = None
    metric_windows: list[dict] = field(default_factory=list)
    vault_note: dict | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()} | {"ok": self.ok}


def start(conn, episode_code: str) -> int:
    """Queue research for one episode (the scheduler does this for the next eligible topics)."""
    row = conn.execute("SELECT id FROM eligible_episodes WHERE episode_code = %s", (episode_code,)).fetchone()
    if row is None:
        raise RuntimeError(f"{episode_code} is not eligible (held, already started or unknown)")
    return conn.execute("SELECT enqueue_job('research', %s)", (row[0],)).fetchone()[0]


def trace_report(conn, store: ObjectStore, vault_path: Path, episode_code: str) -> TraceReport:
    q = conn.execute
    rep = TraceReport(episode_code)
    episode = q("SELECT id, status FROM episodes WHERE episode_code = %s", (episode_code,)).fetchone()
    if episode is None:
        rep.problems.append("unknown episode")
        return rep
    episode_id = episode[0]

    # Jobs and attempts (worker logs) ------------------------------------------------------
    for (job_id, stage, status, input_key, out_rev, out_render, out_release, attempts) in q(
            """SELECT j.id, j.stage, j.status, j.input_key, j.output_revision_id, j.output_render_id,
                      j.output_release_id,
                      (SELECT jsonb_agg(jsonb_build_object('attempt', a.attempt_no, 'worker', a.worker_id,
                                                           'outcome', a.outcome, 'log_entries', jsonb_array_length(a.log),
                                                           'last', a.log->-1->>'msg')
                                        ORDER BY a.attempt_no) FROM job_attempts a WHERE a.job_id = j.id)
               FROM jobs j WHERE j.episode_id = %s ORDER BY j.id""", (episode_id,)).fetchall():
        rep.jobs.append({"job_id": job_id, "stage": stage, "status": status, "input": input_key,
                         "output": ("rev:%s" % out_rev if out_rev else "render:%s" % out_render if out_render
                                    else "release:%s" % out_release if out_release else None),
                         "attempts": attempts or []})
        if status != "succeeded":
            rep.problems.append(f"job {job_id} ({stage}) is {status}")
        if not attempts or not all(a["log_entries"] > 0 for a in attempts):
            rep.problems.append(f"job {job_id} ({stage}) has an attempt without a log")

    stages = {j["stage"] for j in rep.jobs}
    for required in ("research", "script", "merchandising", "animatic", "editorial_animatic", "render",
                     "editorial_final", "publish", "reporting", "memory"):
        if required not in stages:
            rep.problems.append(f"no {required} job")

    # Handoff chain: each job's input is an output of an earlier job (or the slate / approval) ---
    outputs = {j["output"] for j in rep.jobs if j["output"]}
    for j in rep.jobs:
        if j["input"] == "slate" or j["stage"] == "publish":
            continue
        if j["input"] not in outputs:
            rep.problems.append(f"job {j['job_id']} ({j['stage']}) consumed {j['input']}, which no stage produced")

    # Revisions ------------------------------------------------------------------------------------
    for kind, rev_id, revision, status, sha, content in q(
            """SELECT d.kind, r.id, r.revision, r.handoff_status, r.content_sha256, r.content
               FROM document_revisions r JOIN documents d ON d.id = r.document_id
               WHERE d.episode_id = %s ORDER BY r.id""", (episode_id,)).fetchall():
        actual = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        rep.revisions.append({"kind": kind, "revision_id": rev_id, "revision": revision, "status": status,
                              "sha256": sha})
        if actual != sha:
            rep.problems.append(f"{kind} revision {rev_id} content does not match its checksum")

    # Stored objects -------------------------------------------------------------------------------
    with tempfile.TemporaryDirectory() as tmp:
        for asset_key, object_key, sha, kind in q(
                """SELECT DISTINCT a.asset_key, a.object_key, a.sha256, a.kind FROM assets a
                   WHERE a.episode_id = %s
                      OR a.asset_key IN (SELECT e->>'asset_key' FROM document_revisions r
                                         JOIN documents d ON d.id = r.document_id,
                                         jsonb_array_elements(r.content->'entries') e
                                         WHERE d.episode_id = %s AND d.kind = 'asset_manifest')
                   ORDER BY a.asset_key""", (episode_id, episode_id)).fetchall():
            entry = {"asset_key": asset_key, "kind": kind, "object_key": object_key, "sha256": sha[:12]}
            try:
                dest = Path(tmp) / Path(object_key).name
                store.fetch(object_key, dest)
                entry["verified"] = sha256_file(dest) == sha
            except Exception as exc:  # report every missing object, not just the first
                entry["verified"] = False
                entry["error"] = type(exc).__name__
            rep.objects.append(entry)
            if not entry["verified"]:
                rep.problems.append(f"stored object {object_key} is missing or altered")

    # Renders, reviews, approval, release --------------------------------------------------------
    rep.renders = [dict(zip(("render_id", "kind", "sha256", "storyboard_revision_id"), r)) for r in q(
        "SELECT id, kind, sha256, storyboard_revision_id FROM renders WHERE episode_id = %s ORDER BY id",
        (episode_id,)).fetchall()]
    rep.reviews = [dict(zip(("render_id", "stage", "decision", "reviewer"), r)) for r in q(
        """SELECT v.render_id, v.stage, v.decision, v.reviewer FROM reviews v JOIN renders r ON r.id = v.render_id
           WHERE r.episode_id = %s ORDER BY v.id""", (episode_id,)).fetchall()]
    ap = q("""SELECT id, render_id, render_sha256, approver_identity FROM approvals
              WHERE episode_id = %s AND kind = 'final_release' AND invalidated_at IS NULL""", (episode_id,)).fetchone()
    rl = q("""SELECT id, approval_id, render_sha256, youtube_video_id, status, upload_session_ref FROM releases
              WHERE episode_id = %s""", (episode_id,)).fetchone()
    if ap:
        rep.approval = dict(zip(("approval_id", "render_id", "render_sha256", "editor"), ap))
    if rl:
        rep.release = dict(zip(("release_id", "approval_id", "render_sha256", "video_id", "status",
                                "upload_session_ref"), rl))
    final = next((r for r in rep.renders if r["kind"] == "final"), None)
    if not (final and rep.approval and rep.release):
        rep.problems.append("missing final render, approval or release")
    elif not (final["sha256"] == rep.approval["render_sha256"] == rep.release["render_sha256"]):
        rep.problems.append("final render, approval and release checksums differ")
    elif rep.approval["render_id"] != final["render_id"] or rep.release["approval_id"] != rep.approval["approval_id"]:
        rep.problems.append("approval or release points at a different render")
    if rep.release and not rep.release["video_id"]:
        rep.problems.append("release has no video ID")

    # Reporting and memory ---------------------------------------------------------------------------
    rep.metric_windows = [dict(zip(("source", "window_start", "window_end", "unavailable"), m)) for m in q(
        """SELECT source, window_start, window_end, unavailable FROM metric_windows m
           JOIN releases r ON r.id = m.release_id WHERE r.episode_id = %s""", (episode_id,)).fetchall()]
    if not rep.metric_windows:
        rep.problems.append("no reporting window")
    note = q("""SELECT r.content FROM document_revisions r JOIN documents d ON d.id = r.document_id
                WHERE d.episode_id = %s AND d.kind = 'episode_summary' ORDER BY r.id DESC LIMIT 1""",
             (episode_id,)).fetchone()
    if note:
        content = note[0]
        path = vault_path / content["path"]
        ok = path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == content["markdown_sha256"]
        rep.vault_note = {"path": content["path"], "verified": ok}
        if not ok:
            rep.problems.append(f"vault note {content['path']} is missing or changed")
    else:
        rep.problems.append("no episode summary in the vault")
    return rep


def render_text(rep: TraceReport) -> str:
    out = [f"Trace {rep.episode_code}: {'OK' if rep.ok else 'PROBLEMS'}", "", "Jobs (input -> output, attempts):"]
    for j in rep.jobs:
        att = ", ".join(f"#{a['attempt']} {a['outcome']} by {a['worker']} ({a['log_entries']} log lines)"
                        for a in j["attempts"])
        out.append(f"  {j['job_id']:>4} {j['stage']:<19} {j['status']:<10} {j['input']:<14} -> "
                   f"{str(j['output']):<14} {att}")
    out += ["", "Revisions:"] + [f"  {r['kind']:<16} r{r['revision']} id {r['revision_id']:<5} {r['status']:<22} "
                                 f"sha {r['sha256'][:12]}" for r in rep.revisions]
    out += ["", "Stored objects:"] + [f"  {'ok ' if o['verified'] else 'BAD'} {o['object_key']}  sha {o['sha256']}"
                                      for o in rep.objects]
    out += ["", "Renders:"] + [f"  {r['render_id']:>4} {r['kind']:<8} sha {r['sha256'][:12]}" for r in rep.renders]
    out += ["Reviews:"] + [f"  render {v['render_id']} {v['stage']}: {v['decision']} by {v['reviewer']}"
                           for v in rep.reviews]
    if rep.approval:
        out.append(f"Approval {rep.approval['approval_id']} by {rep.approval['editor']} for render "
                   f"{rep.approval['render_id']} sha {rep.approval['render_sha256'][:12]}")
    if rep.release:
        out.append(f"Release {rep.release['release_id']}: {rep.release['status']}, video {rep.release['video_id']}, "
                   f"session {rep.release['upload_session_ref']}")
    out += [f"Reporting windows: {len(rep.metric_windows)}",
            f"Vault note: {rep.vault_note['path'] if rep.vault_note else 'none'}"
            f"{' (verified)' if rep.vault_note and rep.vault_note['verified'] else ''}"]
    if rep.problems:
        out += ["", "Problems:"] + [f"  - {p}" for p in rep.problems]
    return "\n".join(out)
