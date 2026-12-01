"""Keep the Quaternius skeleton exact after a Blender round trip (pure Python, no bpy).

Blender's glTF exporter writes bones with its own "edit bone" orientation, which can differ from the original
file. Animation clips from the Universal Animation Libraries set each bone's local rotation directly, so a
re-oriented skeleton would twist every pose. This module compares the exported skeleton with the original and,
when they differ, restores the original joint transforms and inverse bind matrices by joint name. That is valid
because vertex rest positions don't depend on bone orientation: same joint world matrices + their original
inverse bind matrices = the same skinning. If the armature node itself moved, it refuses (exit code 3) instead of
writing a file that would deform wrongly.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

TRS = ("translation", "rotation", "scale")
IDENTITY = {"translation": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1]}


class SkeletonError(RuntimeError):
    pass


def read_gltf(path: Path) -> tuple[dict, bytes]:
    data = path.read_bytes()
    if path.suffix.lower() == ".glb":
        if data[:4] != b"glTF":
            raise SkeletonError(f"{path} is not a GLB file")
        n = struct.unpack_from("<I", data, 12)[0]
        doc = json.loads(data[20:20 + n])
        rest = data[20 + n:]
        binary = b""
        if len(rest) >= 8:
            blen, btype = struct.unpack_from("<II", rest, 0)
            if btype == 0x004E4942:  # "BIN\0"
                binary = rest[8:8 + blen]
        return doc, binary
    doc = json.loads(data)
    uri = doc["buffers"][0]["uri"]
    return doc, (path.parent / uri).read_bytes()


def write_glb(path: Path, doc: dict, binary: bytes) -> None:
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    binary += b"\0" * ((4 - len(binary) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(binary)
    out = struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(js), 0x4E4F534A) + js
    out += struct.pack("<II", len(binary), 0x004E4942) + binary
    path.write_bytes(out)


def _accessor_floats(doc: dict, binary: bytes, index: int) -> tuple[int, list[float]]:
    acc = doc["accessors"][index]
    view = doc["bufferViews"][acc["bufferView"]]
    if acc["componentType"] != 5126 or acc["type"] != "MAT4":
        raise SkeletonError("inverse bind matrices must be float MAT4")
    stride = view.get("byteStride", 64)
    if stride != 64:
        raise SkeletonError("interleaved inverse bind matrices are not supported")
    offset = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    count = acc["count"]
    return offset, list(struct.unpack_from(f"<{16 * count}f", binary, offset))


def skeleton(doc: dict, binary: bytes) -> dict[str, dict]:
    """Joint name → {trs, ibm (16 floats)} for the first skin."""
    skin = doc["skins"][0]
    _, ibms = _accessor_floats(doc, binary, skin["inverseBindMatrices"])
    out = {}
    for k, node_index in enumerate(skin["joints"]):
        node = doc["nodes"][node_index]
        trs = {key: node.get(key, IDENTITY[key]) for key in TRS}
        out[node["name"]] = {"trs": trs, "ibm": ibms[16 * k:16 * k + 16]}
    return out


def _delta(a: list[float], b: list[float]) -> float:
    return max(abs(x - y) for x, y in zip(a, b))


def _quat_delta(a: list[float], b: list[float]) -> float:
    # q and -q are the same rotation
    return min(_delta(a, b), _delta(a, [-x for x in b]))


def _parent_of(doc: dict) -> dict[int, int]:
    parents = {}
    for i, node in enumerate(doc["nodes"]):
        for c in node.get("children", []):
            parents[c] = i
    return parents


def guard(exported: Path, original: Path, tol: float = 1e-4) -> dict:
    """Check the exported skeleton against the original; restore it if needed. Returns a report."""
    doc, binary = read_gltf(exported)
    odoc, obinary = read_gltf(original)
    want = skeleton(odoc, obinary)
    skin = doc["skins"][0]
    names = [doc["nodes"][j]["name"] for j in skin["joints"]]
    missing = sorted(set(want) - set(names))
    if missing:
        raise SkeletonError(f"exported skeleton is missing joints: {missing[:8]}")

    # The armature (skeleton root's parent) must not have moved: mesh bind matrices depend on it.
    parents, oparents = _parent_of(doc), _parent_of(odoc)
    root = doc["nodes"].index(next(n for n in doc["nodes"] if n.get("name") == "root"))
    oroot = odoc["nodes"].index(next(n for n in odoc["nodes"] if n.get("name") == "root"))
    arm = doc["nodes"][parents[root]] if root in parents else {}
    oarm = odoc["nodes"][oparents[oroot]] if oroot in oparents else {}
    for key in TRS:
        if _delta(arm.get(key, IDENTITY[key]), oarm.get(key, IDENTITY[key])) > tol:
            raise SkeletonError(f"armature node {key} changed in export; refusing to patch")

    worst = 0.0
    for skin in doc["skins"]:
        for j in skin["joints"]:
            node = doc["nodes"][j]
            if node.get("name") not in want:
                continue
            for key in TRS:
                a, b = node.get(key, IDENTITY[key]), want[node["name"]]["trs"][key]
                worst = max(worst, _quat_delta(a, b) if key == "rotation" else _delta(a, b))
    report = {"joints": len(names), "skins": len(doc["skins"]), "max_difference": round(worst, 6),
              "restored": False}
    if worst <= tol:
        return report

    # Restore original joint transforms and inverse bind matrices by name, in every skin.
    buf = bytearray(binary)
    for skin in doc["skins"]:
        offset, _ = _accessor_floats(doc, bytes(buf), skin["inverseBindMatrices"])
        for k, j in enumerate(skin["joints"]):
            node = doc["nodes"][j]
            if node.get("name") not in want:
                continue
            struct.pack_into("<16f", buf, offset + 64 * k, *want[node["name"]]["ibm"])
    for node in doc["nodes"]:
        if node.get("name") in want and "mesh" not in node:
            for key in TRS:
                value = want[node["name"]]["trs"][key]
                if value == IDENTITY[key]:
                    node.pop(key, None)
                else:
                    node[key] = value
    write_glb(exported, doc, bytes(buf))
    report["restored"] = True
    return report


if __name__ == "__main__":  # python3 skeleton_guard.py exported.glb original.gltf
    import sys

    try:
        print(json.dumps(guard(Path(sys.argv[1]), Path(sys.argv[2]))))
    except SkeletonError as e:
        print(f"skeleton guard: {e}", file=sys.stderr)
        sys.exit(3)
