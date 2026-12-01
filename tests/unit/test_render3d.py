"""3D render engine guards (docs/3D_PIPELINE.md). The renders themselves are checked on the Mac by
scripts/render3d.sh selftest (same frame twice → identical fingerprint); these tests keep the setup honest."""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
R3D = ROOT / "render3d"


def test_packages_are_pinned_exactly():
    deps = json.loads((R3D / "package.json").read_text())["dependencies"]
    loose = {name: v for name, v in deps.items() if not re.fullmatch(r"\d+\.\d+\.\d+", v)}
    assert not loose, f"pin exact versions (no ^ or ~): {loose}"
    remotion = {v for name, v in deps.items() if name == "remotion" or name.startswith("@remotion/")}
    assert len(remotion) == 1, "all Remotion packages must share one version"


def test_scenes_are_deterministic():
    """Same frame, same picture: no wall-clock time or unseeded randomness in scene code."""
    offenders = []
    for path in (R3D / "src").rglob("*.ts*"):
        text = path.read_text()
        for bad in ("Math.random(", "Date.now(", "performance.now(", "new Date("):
            if bad in text:
                offenders.append(f"{path.relative_to(ROOT)}: {bad}")
    assert not offenders, offenders


def test_render3d_service_is_offline_and_read_only():
    svc = yaml.safe_load((ROOT / "infra" / "compose.yaml").read_text())["services"]["render3d"]
    assert svc["network_mode"] == "none"
    assert svc["profiles"] == ["render3d"]
    assert "environment" not in svc or not any("KEY" in k or "PASSWORD" in k or "SECRET" in k
                                               for k in svc["environment"]), "no credentials in render3d"
    assert "secrets" not in svc
    assets = [v for v in svc["volumes"] if "assets3d" in v]
    assert assets and all(v.endswith(":ro") for v in assets), "models must be mounted read-only"


def test_large_3d_files_stay_out_of_git_and_build_contexts():
    gitignore = (ROOT / ".gitignore").read_text().splitlines()
    for pattern in ("/assets3d/", "*.glb", "*.gltf", "*.fbx", "*.blend"):
        assert pattern in gitignore
    dockerignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert "assets3d" in dockerignore and "**/node_modules" in dockerignore


def test_composition_matches_shorts_format():
    root = (R3D / "src" / "Root.tsx").read_text()
    assert "WIDTH = 1080" in root and "HEIGHT = 1920" in root and "FPS = 30" in root
