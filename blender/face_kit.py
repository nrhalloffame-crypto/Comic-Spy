"""Cartoon faces built in code (docs/3D_PIPELINE.md · "Faces"), called from build_cast.py for recipes with `face:`.

The Quaternius base head has a realistic face: closed sculpted lips, small almond eyes, thin brows. This module
turns it into a cartoon face, all from numbers, no drawings and no AI:

  1. sculpt the head: flatten the realistic lips, carve room for big eyes, and shape the character
     (jaw width, chin length, nose size);
  2. big round eyes (white, iris, pupil, highlight) with skin-coloured upper and lower lids;
  3. thick brows that sit on the skin;
  4. a mouth that sits on the skin: dark inside, teeth and tongue.

Lids, brows and mouth carry shape keys (glTF morph targets) that the renderer mixes per frame:
  lids_*   blink happy angry sad wide smug
  brows_*  angry raise sad shocked smug
  mouth_*  smile grin frown smirk shocked angry, and the talking shapes v_A … v_H (Rhubarb Lip Sync's
           mouth shapes; the basis is X, the relaxed closed mouth).
Everything is measured from the base eyes, so the same code fits the male and female bodies and any head scale.
"""
from __future__ import annotations

import math

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

FRONT = Vector((0.0, -1.0, 0.0))  # the way the body faces (glTF +Z is Blender -Y)
UP = Vector((0.0, 0.0, 1.0))
INTO = Vector((0.0, 1.0, 0.0))  # rays from in front of the face into it


def _smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- measurements
def landmarks(eyes: bpy.types.Object) -> dict:
    """Eye centres, spacing and the mouth line, from the base eye meshes (already head-scaled)."""
    pts = [eyes.matrix_world @ v.co for v in eyes.data.vertices]
    left = [p for p in pts if p.x > 0]
    right = [p for p in pts if p.x <= 0]
    centre = lambda ps: sum(ps, Vector()) / len(ps)  # noqa: E731
    cl, cr = centre(left), centre(right)
    s = (cl - cr).length
    eye_z = (cl.z + cr.z) / 2
    return {"cl": cl, "cr": cr, "s": s, "eye_z": eye_z, "front": min(p.y for p in pts),
            "width": max(p.x for p in left) - min(p.x for p in left),
            # measured on both base heads: the lip line sits 1.09 eye-spacings below the eyes
            "mouth_z": eye_z - 1.09 * s}


def _tree(body: bpy.types.Object) -> BVHTree:
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.transform(body.matrix_world)
    tree = BVHTree.FromBMesh(bm)
    bm.free()
    return tree


def _project(tree: BVHTree, lm: dict, x: float, z: float, off: float) -> Vector:
    """The skin point straight behind (x, z), pushed `off` metres out of the face."""
    hit = tree.ray_cast(Vector((x, lm["front"] - 0.3, z)), INTO, 1.0)
    y = hit[0].y if hit[0] is not None else lm["front"]
    return Vector((x, y - off, z))


# ---------------------------------------------------------------- sculpting the head
def sculpt(body: bpy.types.Object, head_w: list[float], lm: dict, f: dict, eye_c: list[Vector], r: float) -> None:
    mw, mwi = body.matrix_world, body.matrix_world.inverted()
    s, mz = lm["s"], lm["mouth_z"]
    P = [mw @ v.co for v in body.data.vertices]
    head = [i for i, w in enumerate(head_w) if w > 0.5]
    front = [i for i in head if P[i].y < lm["front"] + 0.06]

    # 1) flatten the realistic lips: fit a smooth surface to the skin around them, then pull them onto it
    rx, rz = 0.52 * s, 0.34 * s

    def rad(p: Vector) -> float:
        return math.hypot(p.x / rx, (p.z - mz) / rz)

    ring = [P[i] for i in front if 1.05 < rad(P[i]) < 1.8 and P[i].z < mz + 0.5 * rz]
    if len(ring) >= 6:
        A = np.array([[1, p.x, p.z - mz, p.x * p.x, (p.z - mz) ** 2, p.x * (p.z - mz)] for p in ring])
        coef, *_ = np.linalg.lstsq(A, np.array([p.y for p in ring]), rcond=None)
        for i in front:
            k = 1.0 - _smooth((rad(P[i]) - 0.75) / 0.3)
            if k > 0:
                dz = P[i].z - mz
                y = float(coef @ np.array([1, P[i].x, dz, P[i].x ** 2, dz * dz, P[i].x * dz]))
                P[i] = Vector((P[i].x, P[i].y + (y - P[i].y) * k, P[i].z))

    # 2) nose size, around a point just behind the tip
    band = [i for i in front if abs(P[i].x) < 0.012 and mz + 0.1 * s < P[i].z < lm["eye_z"] - 0.4 * s]
    nose = float(f.get("nose", 1.0))
    if band and nose != 1.0:
        tip = min((P[i] for i in band), key=lambda p: p.y)
        c = tip + INTO * 0.3 * s
        for i in front:
            k = 1.0 - _smooth(((P[i] - c).length - 0.25 * s) / (0.2 * s))
            if k > 0:
                P[i] = c + (P[i] - c) * (1 + (nose - 1) * k)

    # 3) jaw width and chin length, growing toward the bottom of the face
    jaw, chin = float(f.get("jaw", 1.0)), float(f.get("chin", 0.0))
    for i in head:
        p = P[i]
        if p.z < mz:
            t = _smooth((mz - p.z) / (0.9 * s))
            x = p.x * (1 + (jaw - 1) * t)
            z = p.z - chin * _smooth((mz - p.z) / (0.8 * s)) * (1 - _smooth(abs(p.x) / (0.7 * s)))
            P[i] = Vector((x, p.y, z))

    # 4) carve room for the big eyes: skin in front of an eyeball moves just behind its surface
    for c in eye_c:
        for i in front:
            p = P[i]
            d = math.hypot(p.x - c.x, p.z - c.z)
            if d < 1.3 * r and p.y < c.y:
                inside = math.sqrt(max(r * r - min(d, r) ** 2, 0.0))
                target = c.y - inside + 0.0015
                k = 1.0 - _smooth((d - r) / (0.3 * r))
                if p.y < target:
                    P[i] = Vector((p.x, p.y + (target - p.y) * k, p.z))

    for v, p in zip(body.data.vertices, P):
        v.co = mwi @ p


# ---------------------------------------------------------------- mesh helpers
def _new_object(name: str, verts: list[Vector], faces: list[tuple], mats: list, face_mat: list[int] | None
                ) -> bpy.types.Object:
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    for m in mats:
        ob.data.materials.append(m)
    if face_mat:
        for poly, mi in zip(ob.data.polygons, face_mat):
            poly.material_index = mi
    for poly in ob.data.polygons:
        poly.use_smooth = True
    return ob


def _add_keys(ob: bpy.types.Object, keys: dict[str, list[Vector]]) -> None:
    ob.shape_key_add(name="Basis", from_mix=False)
    for name, coords in keys.items():
        kb = ob.shape_key_add(name=name, from_mix=False)
        for d, co in zip(kb.data, coords):
            d.co = co


def _basis(axis: Vector) -> tuple[Vector, Vector]:
    a = axis.normalized()
    ref = Vector((0, 0, 1)) if abs(a.z) < 0.9 else Vector((1, 0, 0))
    b1 = a.cross(ref).normalized()
    return b1, a.cross(b1).normalized()


def _cap_points(c: Vector, r: float, axis: Vector, thetas: list[float], seg: int) -> list[Vector]:
    """A spherical cap around `axis`: the pole, then one ring per polar angle in `thetas`."""
    a = axis.normalized()
    b1, b2 = _basis(a)
    pts = [c + a * r]
    for th in thetas:
        for j in range(seg):
            ph = 2 * math.pi * j / seg
            pts.append(c + (a * math.cos(th) + (b1 * math.cos(ph) + b2 * math.sin(ph)) * math.sin(th)) * r)
    return pts


def _cap_faces(rings: int, seg: int, base: int = 0) -> list[tuple]:
    faces = [(base, base + 1 + (j + 1) % seg, base + 1 + j) for j in range(seg)]
    for k in range(rings - 1):
        o0, o1 = base + 1 + k * seg, base + 1 + (k + 1) * seg
        faces += [(o0 + j, o0 + (j + 1) % seg, o1 + (j + 1) % seg, o1 + j) for j in range(seg)]
    return faces


# ---------------------------------------------------------------- eyes and lids
def eyes_and_lids(lm: dict, f: dict, centres: list[Vector], r: float, mat, skin: str, iris_color: str
                  ) -> tuple[bpy.types.Object, bpy.types.Object, bpy.types.Object]:
    seg = 28
    # whites
    bm = bmesh.new()
    for c in centres:
        bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=18, radius=r, matrix=Matrix.Translation(c))
    me = bpy.data.meshes.new("EyeWhites")
    bm.to_mesh(me)
    bm.free()
    whites = bpy.data.objects.new("EyeWhites", me)
    bpy.context.scene.collection.objects.link(whites)
    whites.data.materials.append(mat("eye_white", "#f7f4ec"))
    for poly in whites.data.polygons:
        poly.use_smooth = True

    # iris, pupil, highlight: caps on the front of each eyeball, a hair outside it
    iris_th = math.radians(34 * float(f.get("iris", 1.0)))
    verts, faces, fm = [], [], []
    for c in centres:
        for th, rr, mi, axis in ((iris_th, 1.004, 0, FRONT), (iris_th * 0.45, 1.008, 1, FRONT),
                                 (math.radians(7), 1.012, 2,
                                  (FRONT + Vector((0.32 if c.x > 0 else 0.32, 0, 0.42))).normalized())):
            rings = [th * (k + 1) / 4 for k in range(4)]
            base = len(verts)
            verts += _cap_points(c, r * rr, axis, rings, seg)
            fs = _cap_faces(len(rings), seg, base)
            faces += fs
            fm += [mi] * len(fs)
    parts = _new_object("EyeParts", verts, faces,
                        [mat("iris", iris_color), mat("pupil", "#141414"), mat("eye_light", "#ffffff")], fm)

    # lids: skin caps from the top and the bottom pole; the last ring of the upper lid is the lash line
    lash = float(f.get("lashes", 0.10))
    n_rings = 6

    def lid(c: Vector, upper: bool, theta: float, tilt: float) -> list[Vector]:
        side = 1.0 if c.x > 0 else -1.0  # tilt > 0: the inner corner (toward the nose) drops
        rot = Matrix.Rotation(math.radians(tilt) * side * (1 if upper else -1), 3, FRONT)
        axis = rot @ (UP if upper else -UP)
        th = math.radians(theta)
        inner = max(th - lash, 0.05) if upper else th
        thetas = [inner * (k + 1) / (n_rings - 1) for k in range(n_rings - 1)] + [th]
        return _cap_points(c, r * (1.045 if upper else 1.035), axis, thetas, seg)

    shapes = {  # (upper theta, upper tilt, lower theta, lower tilt): degrees from each pole
        "rest": (56, 0, 38, 0),
        "lids_blink": (101, 0, 81, 0),
        "lids_happy": (62, 0, 78, 0),
        "lids_angry": (72, 24, 44, 0),
        "lids_sad": (64, -22, 40, 0),
        "lids_wide": (34, 0, 26, 0),
        "lids_smug": (84, 6, 50, 0),
    }

    def all_lids(u_th, u_tilt, l_th, l_tilt) -> list[Vector]:
        pts = []
        for c in centres:
            pts += lid(c, True, u_th, u_tilt)
            pts += lid(c, False, l_th, l_tilt)
        return pts

    verts = all_lids(*shapes["rest"])
    per = 1 + n_rings * seg
    faces, fm = [], []
    for e in range(len(centres)):
        for upper in (True, False):
            base = (2 * e + (0 if upper else 1)) * per
            fs = _cap_faces(n_rings, seg, base)
            faces += fs
            # the band between the last two rings of the upper lid is the dark lash line
            fm += [1 if upper and i >= len(fs) - seg else 0 for i in range(len(fs))]
    lids = _new_object("Lids", verts, faces, [mat("lid", skin), mat("lash", f.get("lash_color", "#1b1511"))], fm)
    _add_keys(lids, {k: all_lids(*v) for k, v in shapes.items() if k != "rest"})
    return whites, parts, lids


# ---------------------------------------------------------------- brows
def brows(tree: BVHTree, lm: dict, f: dict, centres: list[Vector], r: float, mat, color: str) -> bpy.types.Object:
    K = 12
    thick = float(f.get("brow_thick", 1.0)) * r * 0.42
    arch = float(f.get("brow_arch", 0.25))
    lift = float(f.get("brow_height", 1.0))

    def points(d_in: float, d_out: float, d_all: float, asym: float = 0.0) -> list[Vector]:
        pts = []
        for c in centres:
            side = 1.0 if c.x > 0 else -1.0
            extra = asym * side  # smug: one brow up, the other down
            x0, x1 = c.x - side * 1.05 * r, c.x + side * 1.25 * r
            for k in range(K):
                u = k / (K - 1)
                x = x0 + (x1 - x0) * u
                zc = (c.z + r * (1.38 * lift + arch * math.sin(math.pi * u))
                      + r * (d_in * (1 - u) + d_out * u + d_all + extra))
                t = thick * (1 - 0.45 * u)
                for z, off in ((zc + t / 2, 0.0036), (zc - t / 2, 0.0036), (zc - t / 2, 0.0009), (zc + t / 2, 0.0009)):
                    pts.append(_project(tree, lm, x, z, off))
        return pts

    verts = points(0, 0, 0)
    faces = []
    for e in range(len(centres)):
        base = e * K * 4
        for k in range(K - 1):
            a, b = base + k * 4, base + (k + 1) * 4
            for q in range(4):
                faces.append((a + q, a + (q + 1) % 4, b + (q + 1) % 4, b + q))
        faces.append(tuple(base + q for q in range(4)))
        faces.append(tuple(base + (K - 1) * 4 + q for q in (3, 2, 1, 0)))
    ob = _new_object("Brows3D", verts, faces, [mat("brows", color)], None)
    _add_keys(ob, {
        "brows_angry": points(-0.55, 0.12, -0.05),
        "brows_raise": points(0.25, 0.25, 0.25),
        "brows_sad": points(0.45, -0.12, 0.0),
        "brows_shocked": points(0.55, 0.45, 0.4),
        "brows_smug": points(0.0, 0.1, 0.05, asym=0.3),
    })
    return ob


# ---------------------------------------------------------------- mouth
# (width, upper height, lower height, corner lift, right-corner extra, roundness power, teeth, tongue)
# Heights and lifts are fractions of half the mouth width; the basis is X, the relaxed closed mouth.
MOUTH = {
    "basis": (1.00, 0.06, 0.06, 0.00, 0.0, 2.0, 0.00, 0.00),
    "v_A": (0.92, 0.035, 0.035, 0.00, 0.0, 2.0, 0.00, 0.00),
    "v_B": (1.00, 0.16, 0.16, 0.00, 0.0, 4.0, 0.15, 0.00),
    "v_C": (0.95, 0.28, 0.45, 0.00, 0.0, 3.0, 0.17, 0.14),
    "v_D": (1.00, 0.36, 0.85, 0.00, 0.0, 3.0, 0.20, 0.24),
    "v_E": (0.72, 0.30, 0.45, 0.00, 0.0, 2.0, 0.12, 0.10),
    "v_F": (0.48, 0.18, 0.22, 0.00, 0.0, 2.0, 0.00, 0.00),
    "v_G": (0.95, 0.14, 0.10, 0.00, 0.0, 3.0, 0.14, 0.00),
    "v_H": (0.95, 0.28, 0.45, 0.00, 0.0, 3.0, 0.15, 0.30),
    "mouth_smile": (1.14, 0.06, 0.06, 0.30, 0.0, 2.0, 0.00, 0.00),
    "mouth_grin": (1.18, 0.16, 0.50, 0.26, 0.0, 4.0, 0.24, 0.00),
    "mouth_frown": (0.90, 0.06, 0.06, -0.24, 0.0, 2.0, 0.00, 0.00),
    "mouth_smirk": (1.04, 0.06, 0.06, 0.02, 0.34, 2.0, 0.00, 0.00),
    "mouth_shocked": (0.55, 0.45, 0.62, 0.00, 0.0, 2.0, 0.10, 0.14),
    "mouth_angry": (0.98, 0.13, 0.13, -0.16, 0.0, 4.0, 0.15, 0.00),
}


def mouth(tree: BVHTree, lm: dict, f: dict, mat) -> bpy.types.Object:
    W = 0.62 * lm["s"] * float(f.get("mouth_size", 1.0))
    mz = lm["mouth_z"] + float(f.get("mouth_height", 0.0)) * lm["s"]
    n = 14  # samples along each lip
    cols = 12  # teeth / tongue strip columns

    def curves(spec):
        w, hu, hl, corner, right, pw, _, _ = spec
        half = W / 2 * w

        def prof(u: float) -> float:
            return max(1 - abs(u) ** pw, 0.0) ** (1 / pw)

        def lift(u: float) -> float:
            return (corner + (right if u > 0 else 0.0)) * (W / 2) * u * u

        def up(u: float) -> float:
            return mz + hu * (W / 2) * prof(u) + lift(u)

        def lo(u: float) -> float:
            return mz - hl * (W / 2) * prof(u) + lift(u)
        return half, up, lo

    def points(spec) -> list[Vector]:
        half, up, lo = curves(spec)
        teeth, tongue = spec[6] * W / 2, spec[7] * W / 2
        pts = [_project(tree, lm, 0.0, (up(0) + lo(0)) / 2, 0.0006)]  # fan centre
        us = [-1 + 2 * k / (n - 1) for k in range(n)]
        for u in us:  # upper lip, left to right
            pts.append(_project(tree, lm, u * half, up(u), 0.0006))
        for u in reversed(us[1:-1]):  # lower lip, right to left
            pts.append(_project(tree, lm, u * half, lo(u), 0.0006))
        for j in range(cols):  # teeth strip: from the upper lip down `teeth`, never past the lower lip
            u = -0.86 + 1.72 * j / (cols - 1)
            top = up(u) - 0.0004
            bottom = max(top - teeth, lo(u) + 0.0003) if teeth > 0 else top
            pts.append(_project(tree, lm, u * half, top, 0.0010))
            pts.append(_project(tree, lm, u * half, min(bottom, top), 0.0010))
        for j in range(cols):  # tongue strip: from the lower lip up `tongue`
            u = -0.7 + 1.4 * j / (cols - 1)
            bottom = lo(u) + 0.0004
            top = min(bottom + tongue * max(1 - abs(u) ** 2, 0), up(u) - 0.0003) if tongue > 0 else bottom
            pts.append(_project(tree, lm, u * half, bottom, 0.0008))
            pts.append(_project(tree, lm, u * half, max(top, bottom), 0.0008))
        return pts

    rim = n + (n - 2)
    faces, fm = [], []
    for k in range(rim):
        faces.append((0, 1 + k, 1 + (k + 1) % rim))
        fm.append(0)
    t0 = 1 + rim
    for j in range(cols - 1):
        a, b = t0 + 2 * j, t0 + 2 * (j + 1)
        faces.append((a, b, b + 1, a + 1))
        fm.append(1)
    g0 = t0 + 2 * cols
    for j in range(cols - 1):
        a, b = g0 + 2 * j, g0 + 2 * (j + 1)
        faces.append((a, a + 1, b + 1, b))
        fm.append(2)
    ob = _new_object("Mouth", points(MOUTH["basis"]), faces,
                     [mat("mouth_inside", "#4a1717"), mat("teeth", "#f4f0e6"), mat("tongue", "#c4554f")], fm)
    _add_keys(ob, {name: points(spec) for name, spec in MOUTH.items() if name != "basis"})
    return ob


# ---------------------------------------------------------------- everything
def build_face(arm, body, eyes, base_brows, spec: dict, mat, bind_to_head, head_w: list[float]) -> dict:
    """Sculpt the head and add the cartoon face parts. Returns the new eye whites (for glasses placement)."""
    f = spec["face"] or {}
    lm = landmarks(eyes)
    r = 0.5 * lm["width"] * 1.15 * float(f.get("eye_size", 1.0))
    spread = float(f.get("eye_spread", 1.0))
    centres = []
    for c in (lm["cl"], lm["cr"]):
        centres.append(Vector((c.x * spread, lm["front"] + 0.2 * r, c.z + float(f.get("eye_lift", 0.0)) * lm["s"])))
    sculpt(body, head_w, lm, f, centres, r)
    tree = _tree(body)
    hair_color = (spec.get("hair") or {}).get("color", "#3a2a1e")
    whites, parts, lids = eyes_and_lids(lm, f, centres, r, mat, spec["skin"], spec.get("eyes", "#4a3526"))
    br = brows(tree, lm, f, centres, r, mat, f.get("brow_color", hair_color))
    mo = mouth(tree, lm, f, mat)
    for ob in (whites, parts, lids, br, mo):
        bind_to_head(ob, arm)
    if base_brows is not None:
        bpy.data.objects.remove(base_brows, do_unlink=True)
    return {"whites": whites, "r": r, "landmarks": lm}
