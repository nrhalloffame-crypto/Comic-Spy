"""3D cast (Phase 2): skeleton guard, recipes, offline Blender service."""
import copy
import importlib.util
import json
import struct
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("skeleton_guard", ROOT / "blender" / "skeleton_guard.py")
sg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sg)

IDENT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _tiny(tmp: Path, rotations=None, ibm_value=None, armature=None) -> Path:
    """Armature → root → pelvis skin with 2 joints, as a GLB."""
    ibms = IDENT + [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -0.9, 0, 1]
    if ibm_value is not None:
        ibms = [ibm_value] * 32
    binary = struct.pack("<32f", *ibms)
    nodes = [
        {"name": "Armature", "children": [1], **(armature or {})},
        {"name": "root", "children": [2], "rotation": [-0.7071068, 0, 0, 0.7071068]},
        {"name": "pelvis", "translation": [0, 0.05, 0.92], "rotation": [0.79, 0, 0, 0.6125]},
    ]
    for name, rot in (rotations or {}).items():
        next(n for n in nodes if n["name"] == name)["rotation"] = rot
    doc = {"asset": {"version": "2.0"}, "nodes": nodes, "skins": [{"joints": [1, 2], "inverseBindMatrices": 0}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "MAT4"}],
           "bufferViews": [{"buffer": 0, "byteLength": len(binary)}],
           "buffers": [{"byteLength": len(binary)}]}
    path = tmp / f"t{len(list(tmp.iterdir()))}.glb"
    sg.write_glb(path, doc, binary)
    return path


def test_guard_passes_an_unchanged_skeleton(tmp_path):
    orig = _tiny(tmp_path)
    out = _tiny(tmp_path)
    report = sg.guard(out, orig)
    assert report == {"joints": 2, "skins": 1, "max_difference": 0.0, "restored": False}


def test_guard_restores_reoriented_bones_and_bind_matrices(tmp_path):
    orig = _tiny(tmp_path)
    out = _tiny(tmp_path, rotations={"pelvis": [0.5, 0.5, 0.5, 0.5]}, ibm_value=2.0)
    report = sg.guard(out, orig)
    assert report["restored"] is True and report["max_difference"] > 0.1
    assert sg.skeleton(*sg.read_gltf(out)) == sg.skeleton(*sg.read_gltf(orig))
    assert sg.guard(out, orig)["restored"] is False


def test_guard_treats_negated_quaternion_as_same_rotation(tmp_path):
    orig = _tiny(tmp_path)
    out = _tiny(tmp_path, rotations={"root": [0.7071068, 0, 0, -0.7071068]})
    assert sg.guard(out, orig)["restored"] is False


def test_guard_refuses_when_the_armature_moved(tmp_path):
    orig = _tiny(tmp_path)
    out = _tiny(tmp_path, armature={"translation": [0, 1, 0]})
    with pytest.raises(sg.SkeletonError):
        sg.guard(out, orig)


def test_guard_refuses_missing_joints(tmp_path):
    orig = _tiny(tmp_path)
    out = _tiny(tmp_path)
    doc, binary = sg.read_gltf(out)
    doc = copy.deepcopy(doc)
    doc["nodes"][2]["name"] = "hips"
    sg.write_glb(out, doc, binary)
    with pytest.raises(sg.SkeletonError):
        sg.guard(out, orig)


def test_every_recipe_is_complete():
    cast = yaml.safe_load((ROOT / "assets" / "cast" / "cast.yaml").read_text())["cast"]
    recipes = {c["slug"]: c["model3d"] for c in cast if c.get("model3d")}
    assert set(recipes) == {"peter_parker", "flash_thompson"}
    for slug, r in recipes.items():
        assert r["file"] == f"{slug}.glb"
        assert r["base"] in ("male", "female")
        assert 1.4 <= float(r["height"]) <= 2.0
        assert 0.6 <= float(r["slim"]) <= 1.0 and 0.9 <= float(r["head_scale"]) <= 1.2
        assert r["outfit"]["kind"] in ("plaid_over_tee", "letterman")
        assert r["hair"]["style"].startswith("Hair_")
        for key in ("skin",):
            assert r[key].startswith("#") and len(r[key]) == 7
        assert r["approved3d"] is None or isinstance(r["approved3d"], str)


def test_blender_service_is_offline_with_read_only_inputs():
    svc = yaml.safe_load((ROOT / "infra" / "compose.yaml").read_text())["services"]["blender"]
    assert svc["network_mode"] == "none" and svc["profiles"] == ["blender"]
    assert "secrets" not in svc and "environment" not in svc
    ro = [v for v in svc["volumes"] if not v.endswith(":ro")]
    assert ro == ["../assets3d/cast:/out"], "only the model output folder may be writable"


def test_build_script_is_deterministic_by_construction():
    text = (ROOT / "blender" / "build_cast.py").read_text()
    assert "random.Random(" in text  # seeded per character
    assert "random.random(" not in text and "time.time(" not in text
    assert json.loads("[]") == []
