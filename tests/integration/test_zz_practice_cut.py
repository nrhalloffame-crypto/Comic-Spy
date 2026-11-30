"""Using a practice cut as the final cut (migration 0025, app/control/promote.py), through the station.

Runs last (after test_trace has taken CS-001 through release). It gives CS-001 a final cut whose captions live in
this test's store, records a practice video for it, and checks the whole path: the station's request, the render
service's checks and storage, the new final render, and Agent 4's final review. Nothing is left queued.
"""
import json
import shutil
import subprocess
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")

CODE = "CS-001"
NAME = "practice-M3-a9-20261130-120000.mp4"


@pytest.fixture
def env(migrated, first_import, logins, tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg/ffprobe not installed")
    from app.adapters.storage import LocalStore
    from app.config import load_settings
    from app.control.promote import practice_dir

    settings = load_settings({"DATABASE_URL": migrated, "APP_ENV": "test", "STORAGE_BACKEND": "local",
                              "LOCAL_STORAGE_ROOT": str(tmp_path / "store"), "VAULT_PATH": str(tmp_path / "vault"),
                              "RENDER_TMP_DIR": str(tmp_path / "render"), "LEASE_SECONDS": "60"})
    store = LocalStore(settings.local_storage_root, settings.max_upload_bytes)
    folder = practice_dir(CODE)
    folder.mkdir(parents=True, exist_ok=True)
    made = []

    def video(name: str, seconds: float = 26.0, size: str = "1080x1920"):
        out = folder / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=navy:s={size}:d={seconds}:r=24",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)],
                       check=True)
        made.append(out)
        return out

    def as_login(login):
        return lambda: psycopg.connect(logins[login], autocommit=True)

    yield settings, store, as_login, video, migrated
    for f in made:
        f.unlink(missing_ok=True)


def _base_final(owner_url, store, settings) -> int:
    """CS-001's newest final cut, re-registered with captions in this test's store (same storyboard, manifest)."""
    from app.workers.render import write_fixture_captions

    settings.render_tmp_dir.mkdir(parents=True, exist_ok=True)
    captions = write_fixture_captions(settings.render_tmp_dir / "base.vtt")
    tag = uuid.uuid4().hex[:8]   # each test makes its own base cut
    key = f"test/episodes/CS-001/render/r1/a99/base-{tag}.vtt"
    obj = store.put_immutable(key, captions, "text/vtt")
    with psycopg.connect(owner_url, autocommit=True) as conn:
        r = conn.execute("""SELECT r.episode_id, r.storyboard_revision_id, r.manifest_revision_id, r.media_asset_id,
                                   r.sha256 FROM renders r JOIN episodes e ON e.id = r.episode_id
                            WHERE e.episode_code = %s AND r.kind = 'final'
                              AND r.storyboard_revision_id = e.current_storyboard_revision_id
                            ORDER BY r.id DESC LIMIT 1""", (CODE,)).fetchone()
        assert r, "test_trace should have left CS-001 with a final cut"
        cap = conn.execute("""INSERT INTO assets (asset_key, episode_id, kind, object_key, sha256, content_type,
                                                  byte_size, provenance, created_by)
                              VALUES (%s, %s, 'captions', %s, %s, 'text/vtt', %s,
                                      '{"origin": "test"}', 'test') RETURNING id""",
                           (f"CS-001-PRACTICE-TEST-BASE-{tag}-VTT", r[0], key, obj.sha256, obj.byte_size)).fetchone()[0]
        return conn.execute("""INSERT INTO renders (episode_id, kind, storyboard_revision_id, manifest_revision_id,
                                   renderer_image, ffmpeg_build, settings, media_asset_id, captions_asset_id, sha256,
                                   checks)
                               VALUES (%s, 'final', %s, %s, 'test', 'test', '{}', %s, %s, %s, '{"errors": []}')
                               RETURNING id""", (r[0], r[1], r[2], r[3], cap, r[4])).fetchone()[0]


def _record_practice(owner_url, name: str, *, clips=(), when="now()"):
    with psycopg.connect(owner_url, autocommit=True) as conn:
        conn.execute(f"""INSERT INTO course_practice (episode_id, module, step, attempt, content, created_at)
                         SELECT id, 'M3', 'render', 9, %s::jsonb, {when} FROM episodes WHERE episode_code = %s""",
                     (json.dumps({"file": f"build/renders/{CODE}/{name}", "seconds": 26.0, "clips": list(clips)}), CODE))


def test_practice_cut_becomes_the_final_cut(env, logins):
    from app.control.promote import PromoteError, practice_file, promote
    from app.station import actions, queries
    from app.station.actions import ActionError
    from app.station.tasks import run_next
    from app.workers.base import run_until_idle
    from app.workers.registry import RENDER_HANDLERS

    settings, store, as_login, video, owner = env
    base = _base_final(owner, store, settings)
    path = video(NAME)
    _record_practice(owner, NAME)

    # Only this Short's own practice videos, by name.
    for bad in ("../secrets.mp4", "practice.mp4", "practice-M3-a9-20261130-120001.mp4"):
        with pytest.raises(PromoteError):
            practice_file(CODE, bad)

    # The station lists it and asks the render service to use it.
    with psycopg.connect(logins["editor_t"]) as conn:
        ep = queries.episode(conn, CODE)
        cuts = queries.practice_cuts(conn, ep)
        assert [c["file"] for c in cuts][:1] == [NAME] and cuts[0]["url"] == f"/practice/{CODE}/{NAME}"
        with pytest.raises(ActionError, match="choose one"):
            actions.use_practice_cut(conn, CODE, "../../.env")
        r = actions.use_practice_cut(conn, CODE, NAME)
        conn.commit()
        assert "Agent 4" in r["message"]

    render = as_login("render_t")
    assert run_next(render, settings, store) is True
    with psycopg.connect(logins["editor_t"]) as conn:
        task = queries.tasks(conn, ep["id"])[0]
        assert task["kind"] == "promote_practice" and task["status"] == "done", task
        render_id = task["result"]["render_id"]
        row = conn.execute("""SELECT r.kind, r.sha256, r.settings, a.object_key, a.provenance, e.current_render_id
                              FROM renders r JOIN assets a ON a.id = r.media_asset_id
                              JOIN episodes e ON e.id = r.episode_id WHERE r.id = %s""", (render_id,)).fetchone()
    from app.control.promote import _sha256

    kind, sha, rsettings, object_key, provenance, current = row
    assert kind == "final" and sha == _sha256(path) and current == render_id       # the exact file, now current
    assert rsettings["file"] == NAME and rsettings["base_final_render"] == base and provenance["origin"] == "practice"
    assert store.exists(object_key)

    # Again: nothing new, same render.
    with render() as conn:
        again = promote(conn, store, settings, CODE, NAME, "editor_t")
    assert again["already"] and again["render_id"] == render_id

    # Agent 4's final review watches those exact bytes (fixture episode: technical, captions, clearance) and passes.
    ran = run_until_idle(render, settings, store, RENDER_HANDLERS, ["editorial_final"])
    assert [c.stage for c in ran] == ["editorial_final"]
    with psycopg.connect(logins["editor_t"]) as conn:
        decision = conn.execute("""SELECT decision, release_checks FROM reviews WHERE render_id = %s
                                   AND stage = 'final'""", (render_id,)).fetchone()
        assert decision[0] == "pass" and decision[1]["captions"] and decision[1]["clearance"]
        view = queries.agent_view(conn, settings, CODE, 3)
        assert view["output"]["final"]["practice_file"] == NAME and view["output"]["final"]["review"] == "pass"
        assert conn.execute("""SELECT count(*) FROM jobs j JOIN episodes e ON e.id = j.episode_id
                               WHERE e.episode_code = %s AND j.status IN ('queued', 'retry_wait')""",
                            (CODE,)).fetchone()[0] == 0


def test_practice_cuts_that_cannot_be_used(env):
    from app.control.promote import PromoteError, promote

    settings, store, as_login, video, owner = env
    _base_final(owner, store, settings)
    render = as_login("render_t")

    clip_cut = "practice-M3-a9-20261130-130000.mp4"
    video(clip_cut)
    _record_practice(owner, clip_cut, clips=["P2"])
    with render() as conn, pytest.raises(PromoteError, match="AI video clips"):
        promote(conn, store, settings, CODE, clip_cut, "editor_t")

    old_cut = "practice-M3-a9-20200101-000000.mp4"
    video(old_cut)
    _record_practice(owner, old_cut, when="'2020-01-01'::timestamptz")
    with render() as conn, pytest.raises(PromoteError, match="before"):
        promote(conn, store, settings, CODE, old_cut, "editor_t")

    unrecorded = "practice-M3-a9-20261130-140000.mp4"
    video(unrecorded)
    with render() as conn, pytest.raises(PromoteError, match="wasn't made by a practice run"):
        promote(conn, store, settings, CODE, unrecorded, "editor_t")

    landscape = "practice-M3-a9-20261130-150000.mp4"
    video(landscape, size="1920x1080")
    _record_practice(owner, landscape)
    with render() as conn, pytest.raises(PromoteError, match="technical checks"):
        promote(conn, store, settings, CODE, landscape, "editor_t")
