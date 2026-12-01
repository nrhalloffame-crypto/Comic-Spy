"""3D cast approvals (Phase 2b): states, fingerprint checks and the station card's inputs, without a database."""
import hashlib
from pathlib import Path

import pytest

from app.control import cast3d
from app.control.cast3d import CastError, Paths

CAST_YAML = """cast:
  - slug: peter_parker
    name: Peter Parker
    file: peter_parker.png
    model3d: {file: peter_parker.glb}
  - slug: flash_thompson
    name: Flash Thompson
    file: flash_thompson.png
    model3d: {file: flash_thompson.glb}
  - slug: no_model
    name: Someone 2D only
    file: x.png
"""


class FakeConn:
    """Answers cast3d.latest()'s query from a list of (slug, sha, decision, note) rows, newest last."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.inserted = []

    def execute(self, sql, params=None):
        if sql.lstrip().startswith("INSERT"):
            self.inserted.append(params)
            self.rows.append(params)
            return self
        latest = {}
        for slug, sha, decision, note in self.rows:
            latest[slug] = (slug, sha, decision, note, "owner", None)
        self._result = list(latest.values())
        return self

    def fetchall(self):
        return self._result


@pytest.fixture
def paths(tmp_path):
    (tmp_path / "cast.yaml").write_text(CAST_YAML)
    models, previews = tmp_path / "models", tmp_path / "previews"
    models.mkdir()
    previews.mkdir()
    (models / "peter_parker.glb").write_bytes(b"peter v1")
    (previews / "turnaround_peter_parker.png").write_bytes(b"png")
    return Paths(cast=tmp_path / "cast.yaml", models=models, previews=previews)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def by_slug(rows):
    return {r["slug"]: r for r in rows}


def test_states_missing_waiting(paths):
    s = by_slug(cast3d.status(FakeConn(), paths))
    assert set(s) == {"peter_parker", "flash_thompson"}          # 2D-only members are ignored
    assert s["peter_parker"]["state"] == "waiting" and s["peter_parker"]["sha256"] == sha(b"peter v1")
    assert s["peter_parker"]["preview"] is True
    assert s["flash_thompson"]["state"] == "missing" and s["flash_thompson"]["preview"] is False


def test_approval_is_for_the_exact_file(paths):
    conn = FakeConn()
    cast3d.decide(conn, "peter_parker", sha(b"peter v1"), "approved", None, paths)
    assert by_slug(cast3d.status(conn, paths))["peter_parker"]["state"] == "approved"
    assert cast3d.approved_file(conn, "peter_parker", paths).name == "peter_parker.glb"
    # Rebuilt model: waits again, flagged as changed, and can't be used until approved again.
    (paths.models / "peter_parker.glb").write_bytes(b"peter v2")
    row = by_slug(cast3d.status(conn, paths))["peter_parker"]
    assert row["state"] == "waiting" and row["changed_since_approval"] is True
    with pytest.raises(CastError, match="isn't approved"):
        cast3d.approved_file(conn, "peter_parker", paths)


def test_stale_page_cannot_approve_a_newer_file(paths):
    (paths.models / "peter_parker.glb").write_bytes(b"peter v2")
    with pytest.raises(CastError, match="changed since this page loaded"):
        cast3d.decide(FakeConn(), "peter_parker", sha(b"peter v1"), "approved", None, paths)


def test_rejection_needs_a_note_and_is_recorded(paths):
    conn = FakeConn()
    with pytest.raises(CastError, match="what should change"):
        cast3d.decide(conn, "peter_parker", sha(b"peter v1"), "rejected", "  ", paths)
    cast3d.decide(conn, "peter_parker", sha(b"peter v1"), "rejected", "slimmer shoulders", paths)
    row = by_slug(cast3d.status(conn, paths))["peter_parker"]
    assert row["state"] == "rejected" and row["last"]["note"] == "slimmer shoulders"


def test_unknown_or_unbuilt_models_are_refused(paths):
    with pytest.raises(CastError, match="no 3D recipe"):
        cast3d.decide(FakeConn(), "no_model", "a" * 64, "approved", None, paths)
    with pytest.raises(CastError, match="isn't built yet"):
        cast3d.decide(FakeConn(), "flash_thompson", "a" * 64, "approved", None, paths)
    with pytest.raises(CastError, match="approved or rejected"):
        cast3d.decide(FakeConn(), "peter_parker", sha(b"peter v1"), "maybe", None, paths)


def test_preview_cannot_escape_the_folder(paths):
    assert cast3d.preview("../../etc/passwd", paths) is None
    assert cast3d.preview("Peter", paths) is None
    assert cast3d.preview("peter_parker", paths) == paths.previews / "turnaround_peter_parker.png"


def test_station_mounts_models_read_only():
    import yaml

    root = Path(__file__).resolve().parents[2]
    vols = yaml.safe_load((root / "infra" / "compose.yaml").read_text())["services"]["station"]["volumes"]
    assert "../assets3d/cast:/app/assets3d/cast:ro" in vols and "../build/render3d:/app/build/render3d:ro" in vols
