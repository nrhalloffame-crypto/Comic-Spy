"""Storage cleanup selection and local listing/deletion (§3.3)."""
import os
from datetime import datetime, timedelta, timezone

from app.adapters.storage import LocalStore
from app.control.storage_gc import select_unreferenced

NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)


def test_only_old_unreferenced_objects_are_candidates():
    objects = [("e/a1/kept.mp4", NOW - timedelta(days=30)),
               ("e/a2/orphan.mp4", NOW - timedelta(days=30)),
               ("e/a3/fresh-orphan.mp4", NOW - timedelta(hours=2))]
    rep = select_unreferenced(objects, {"e/a1/kept.mp4"}, timedelta(days=7), NOW)
    assert [k for k, _ in rep.candidates] == ["e/a2/orphan.mp4"]
    assert (rep.scanned, rep.referenced, rep.too_recent) == (3, 1, 1)


def test_local_store_lists_and_deletes(tmp_path):
    store = LocalStore(tmp_path / "s", 1024)
    src = tmp_path / "x.vtt"
    src.write_text("WEBVTT\n")
    store.put_immutable("local/episodes/CS-001/render/r1/a1/x.vtt", src, "text/vtt")
    store.put_immutable("local/shared/kristen/x.vtt", src, "text/vtt")
    keys = [k for k, _ in store.list_keys("local/episodes/")]
    assert keys == ["local/episodes/CS-001/render/r1/a1/x.vtt"]
    store.delete(keys[0])
    assert not store.exists(keys[0]) and store.exists("local/shared/kristen/x.vtt")
