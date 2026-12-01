"""3D cast approvals against the real database (migration 0026): the editor's login records decisions, which
are immutable; workers can read them."""
import hashlib

import pytest

psycopg = pytest.importorskip("psycopg")

from app.control import cast3d  # noqa: E402
from app.control.cast3d import Paths  # noqa: E402


@pytest.fixture
def paths(tmp_path):
    (tmp_path / "cast.yaml").write_text("cast:\n  - {slug: test_teen, name: Test Teen, file: t.png, "
                                        "model3d: {file: test_teen.glb}}\n")
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "test_teen.glb").write_bytes(b"model bytes")
    return Paths(cast=tmp_path / "cast.yaml", models=tmp_path / "m", previews=tmp_path)


def test_editor_decides_workers_read_decisions_are_immutable(migrated, logins, paths):
    sha = hashlib.sha256(b"model bytes").hexdigest()
    with psycopg.connect(logins["editor_t"], autocommit=True) as conn:
        cast3d.decide(conn, "test_teen", sha, "approved", None, paths)
        assert cast3d.approved_file(conn, "test_teen", paths).name == "test_teen.glb"
        with pytest.raises(psycopg.Error):
            conn.execute("UPDATE cast3d_decisions SET decision = 'rejected' WHERE slug = 'test_teen'")
        with pytest.raises(psycopg.Error):
            conn.execute("DELETE FROM cast3d_decisions WHERE slug = 'test_teen'")
    with psycopg.connect(logins["worker_t"], autocommit=True) as conn:
        assert {r["slug"]: r["state"] for r in cast3d.status(conn, paths)} == {"test_teen": "approved"}
        with pytest.raises(psycopg.Error):  # only the owner's login decides
            conn.execute("INSERT INTO cast3d_decisions (slug, sha256, decision) VALUES ('test_teen', %s, 'approved')",
                         (sha,))
    with psycopg.connect(migrated, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):  # a rejection must say what to change
            conn.execute("INSERT INTO cast3d_decisions (slug, sha256, decision) VALUES ('test_teen', %s, 'rejected')",
                         (sha,))
