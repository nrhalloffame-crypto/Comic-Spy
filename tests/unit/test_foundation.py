"""Config, slate file, migrations planning, storage and render checks."""
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.adapters.storage import LocalStore, ObjectExists, StorageError, episode_key
from app.config import load_settings
from app.contracts.slate import SlateDocument
from app.control.slate_import import load_slate
from app.db import Migration, MigrationError, discover, plan
from app.workers.render import probe, render_fixture_preview

ROOT = Path(__file__).resolve().parents[2]


# --- config -------------------------------------------------------------------

def test_config_requires_postgres_and_bucket():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        load_settings({"DATABASE_URL": "sqlite://x", "STORAGE_BACKEND": "local"})
    with pytest.raises(RuntimeError, match="S3_BUCKET is required"):
        load_settings({"DATABASE_URL": "postgresql://h/db"})


def test_staging_must_use_environment_specific_s3():
    with pytest.raises(RuntimeError, match="private S3"):
        load_settings({"DATABASE_URL": "postgresql://h/db", "APP_ENV": "staging", "STORAGE_BACKEND": "local"})
    with pytest.raises(RuntimeError, match="environment-specific"):
        load_settings({"DATABASE_URL": "postgresql://h/db", "APP_ENV": "staging", "S3_BUCKET": "comic-spy-prod"})


def test_redacted_hides_credentials():
    s = load_settings({"DATABASE_URL": "postgresql://user:secret@db:5432/cs", "STORAGE_BACKEND": "local"})
    assert "secret" not in str(s.redacted())


# --- slate --------------------------------------------------------------------

def test_round1_slate_is_complete():
    doc, sha = load_slate(ROOT / "data" / "slate" / "round1.yaml")
    assert [e.slate_number for e in doc.episodes] == list(range(1, 126))
    held = [e.slate_number for e in doc.episodes if e.source_hold]
    assert held == list(range(51, 76))
    assert {e.character for e in doc.episodes if e.source_hold} == {"Mark Grayson"}
    assert doc.episodes[0].topic.startswith("What Peter")
    assert len(sha) == 64


def test_slate_rejects_hold_mismatch_and_bad_order():
    raw = yaml.safe_load((ROOT / "data" / "slate" / "round1.yaml").read_text())
    bad = {**raw, "episodes": [dict(raw["episodes"][0], source_hold=True)] + raw["episodes"][1:]}
    with pytest.raises(ValidationError, match="hold must match"):
        SlateDocument.model_validate(bad)
    swapped = {**raw, "episodes": [raw["episodes"][60]] + raw["episodes"][:60]}
    with pytest.raises(ValidationError):
        SlateDocument.model_validate(swapped)


# --- migrations -----------------------------------------------------------------

def test_real_migrations_are_discoverable():
    found = discover()
    assert [m.version for m in found][:2] == ["0001", "0002"]


def _m(v, sha="a" * 64):
    return Migration(v, f"{v}_x.sql", Path(f"{v}_x.sql"), sha)


def test_plan_detects_drift_and_unknown_versions():
    available = [_m("0001"), _m("0002")]
    assert [m.version for m in plan(available, {"0001": "a" * 64})] == ["0002"]
    with pytest.raises(MigrationError, match="changed after it was applied"):
        plan(available, {"0001": "b" * 64})
    with pytest.raises(MigrationError, match="not in this checkout"):
        plan(available, {"0003": "a" * 64})


# --- storage ----------------------------------------------------------------------

def test_episode_keys_are_attempt_specific_and_safe():
    assert episode_key("local", "CS-001", "render", 2, 1, "final.mp4") == "local/episodes/CS-001/render/r2/a1/final.mp4"
    with pytest.raises(StorageError):
        episode_key("local", "../etc", "render", 1, 1, "x.mp4")


def test_local_store_is_write_once(tmp_path):
    store = LocalStore(tmp_path / "store", max_bytes=1024)
    src = tmp_path / "a.vtt"
    src.write_text("WEBVTT\n")
    obj = store.put_immutable("local/x/a.vtt", src, "text/vtt")
    assert store.exists(obj.key) and len(obj.sha256) == 64
    with pytest.raises(ObjectExists):
        store.put_immutable("local/x/a.vtt", src, "text/vtt")
    with pytest.raises(StorageError, match="not accepted"):
        store.put_immutable("local/x/b.exe", src, "application/x-msdownload")
    big = tmp_path / "big.vtt"
    big.write_bytes(b"x" * 2048)
    with pytest.raises(StorageError, match="above"):
        store.put_immutable("local/x/big.vtt", big, "text/vtt")


# --- render -------------------------------------------------------------------------

@pytest.mark.slow
def test_fixture_preview_passes_checks(settings, tmp_path, needs_ffmpeg):
    media, captions, checks = render_fixture_preview(settings, ROOT / "tests" / "fixtures" / "kristen", tmp_path)
    assert checks.passed, checks.errors
    assert (checks.width, checks.height) == (1080, 1920)
    assert checks.captions_within_timeline


def test_corrupt_render_fails_checks(settings, tmp_path, needs_ffmpeg):
    bad = tmp_path / "corrupt.mp4"
    bad.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    checks = probe(settings, bad)
    assert not checks.passed


def test_captions_outside_timeline_fail(settings, tmp_path, needs_ffmpeg):
    import subprocess

    clip = tmp_path / "short.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:d=2",
                    "-f", "lavfi", "-i", "sine=d=2", "-shortest", "-pix_fmt", "yuv420p", str(clip)], check=True)
    vtt = tmp_path / "c.vtt"
    vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:05.000\nlate\n")
    checks = probe(settings, clip, vtt)
    assert checks.captions_within_timeline is False
    assert any("outside" in e for e in checks.errors)
