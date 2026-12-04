"""Build Comic Spy's 3D cast from the Quaternius base body (run inside Blender, headless).

    blender -b --factory-startup --python blender/build_cast.py -- --cast CAST.yaml --in QUATERNIUS --out OUT [--only SLUG]

For each cast member with a `model3d:` recipe in assets/cast/cast.yaml:
  1. import the CC0 base body (skeleton untouched, so all 86 animation clips still fit);
  2. teen proportions: pull arms and torso toward their bones (`slim`), enlarge the head (`head_scale`);
  3. flat toon colours: skin, eyes, eyebrows, hair;
  4. hair: a Quaternius hairstyle bound to the same Head bone; optional messiness or a lifted quiff;
  5. clothes grown from the body itself (copied regions pushed out along the normals, keeping the body's
     skin weights so they move with every animation): tee, open plaid shirt, letterman jacket, trousers, shoes;
  6. glasses built from boxes and bound to the Head bone;
  7. export one GLB, then skeleton_guard.py restores the exact original skeleton if Blender re-oriented bones.
Everything is seeded: the same recipe gives the same model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
import yaml

# Debian's Blender 3.4 glTF add-on still uses numpy aliases that numpy 1.24 removed (np.bool, ...).
# Restore them before the add-on runs; they are exactly the builtins it meant.
for _alias, _builtin in (("bool", bool), ("int", int), ("float", float), ("object", object), ("str", str)):
    if _alias not in np.__dict__:
        setattr(np, _alias, _builtin)
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skeleton_guard import SkeletonError, guard  # noqa: E402
import face_kit  # noqa: E402

BASES = {
    "male": "Universal Base Characters[Standard]/Base Characters/Godot - UE/Superhero_Male_FullBody.gltf",
    "female": "Universal Base Characters[Standard]/Base Characters/Godot - UE/Superhero_Female_FullBody.gltf",
}
HAIR_DIR = "Universal Base Characters[Standard]/Hairstyles/Rigged to Head Bone/glTF (Godot -Unreal)"

TORSO = {"spine_01", "spine_02", "spine_03", "clavicle_l", "clavicle_r"}
UPPER_ARMS = {"upperarm_l", "upperarm_r"}
LOWER_ARMS = {"lowerarm_l", "lowerarm_r"}
LEGS = {"pelvis", "thigh_l", "thigh_r", "calf_l", "calf_r"}
FEET = {"foot_l", "foot_r", "ball_l", "ball_r", "ball_leaf_l", "ball_leaf_r"}
SLIM = TORSO | UPPER_ARMS | LOWER_ARMS | {"thigh_l", "thigh_r", "calf_l", "calf_r"}
# Limb axis for slimming: from a bone's head to this child's head.
AXIS_CHILD = {
    "spine_01": "spine_02", "spine_02": "spine_03", "spine_03": "neck_01",
    "clavicle_l": "upperarm_l", "clavicle_r": "upperarm_r",
    "upperarm_l": "lowerarm_l", "upperarm_r": "lowerarm_r", "lowerarm_l": "hand_l", "lowerarm_r": "hand_r",
    "thigh_l": "calf_l", "thigh_r": "calf_r", "calf_l": "foot_l", "calf_r": "foot_r",
}
FRONT = Vector((0.0, -1.0, 0.0))  # glTF +Z (the way the body faces) is Blender -Y


def log(msg: str) -> None:
    print(f"[cast3d] {msg}", flush=True)


# ---------------------------------------------------------------- scene helpers
def reset() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_gltf(path: Path) -> list[bpy.types.Object]:
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path), bone_heuristic="BLENDER")
    return [o for o in bpy.data.objects if o not in before]


def material(name: str, color: str, image: bpy.types.Image | None = None) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    c = color.lstrip("#")
    rgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb]  # sRGB → linear
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.9
    bsdf.inputs["Metallic"].default_value = 0.0
    if image is not None:
        tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def set_materials(obj: bpy.types.Object, mats: list[bpy.types.Material]) -> None:
    obj.data.materials.clear()
    for m in mats:
        obj.data.materials.append(m)


def plaid_image(spec: dict, size: int = 256) -> bpy.types.Image:
    """A seamless plaid tile, written pixel by pixel and packed into the GLB."""
    def rgb(h: str) -> tuple[float, float, float]:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

    base, line, accent = rgb(spec["base"]), rgb(spec["line"]), rgb(spec.get("accent", spec["line"]))
    img = bpy.data.images.new("plaid", size, size, alpha=False)
    px = []
    for y in range(size):
        for x in range(size):
            c = base
            if (x % 64) < 12 or (y % 64) < 12:
                c = line
            if ((x + 32) % 64) < 3 or ((y + 32) % 64) < 3:
                c = accent
            if (x % 64) < 12 and (y % 64) < 12:
                c = tuple(v * 0.8 for v in line)  # crossing: darker
            px.extend((*c, 1.0))
    img.pixels = px
    img.pack()
    return img


# ---------------------------------------------------------------- body analysis
def dominant_groups(obj: bpy.types.Object) -> list[str | None]:
    names = {g.index: g.name for g in obj.vertex_groups}
    out = []
    for v in obj.data.vertices:
        best, w = None, 0.0
        for g in v.groups:
            if g.weight > w:
                best, w = names.get(g.group), g.weight
        out.append(best)
    return out


def head_weight(obj: bpy.types.Object) -> list[float]:
    idx = obj.vertex_groups.get("Head")
    out = []
    for v in obj.data.vertices:
        w = 0.0
        if idx is not None:
            for g in v.groups:
                if g.group == idx.index:
                    w = g.weight
        out.append(w)
    return out


def bone_points(arm: bpy.types.Object) -> dict[str, Vector]:
    return {b.name: arm.matrix_world @ b.head_local for b in arm.data.bones}


def closest_on_segment(p: Vector, a: Vector, b: Vector) -> Vector:
    ab = b - a
    t = 0.0 if ab.length_squared == 0 else max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return a + ab * t


# ---------------------------------------------------------------- shaping
def slim_and_head(body: bpy.types.Object, extras: list[bpy.types.Object], heads: dict[str, Vector],
                  slim: float, head_scale: float) -> None:
    """Pull limbs/torso toward their bone axes; scale everything bound to Head around the head bone."""
    mw, mwi = body.matrix_world, body.matrix_world.inverted()
    dom = dominant_groups(body)
    hw = head_weight(body)
    pivot = heads["Head"]
    for v, d, w in zip(body.data.vertices, dom, hw):
        p = mw @ v.co
        if slim != 1.0 and d in SLIM and d in AXIS_CHILD and AXIS_CHILD[d] in heads:
            axis = closest_on_segment(p, heads[d], heads[AXIS_CHILD[d]])
            p = axis + (p - axis) * slim
        if head_scale != 1.0 and w > 0.0:
            p = p.lerp(pivot + (p - pivot) * head_scale, w)
        v.co = mwi @ p
    for obj in extras:  # eyes, eyebrows, hair: all bound to Head
        m, mi = obj.matrix_world, obj.matrix_world.inverted()
        for v in obj.data.vertices:
            p = m @ v.co
            v.co = mi @ (pivot + (p - pivot) * head_scale)


class Cut:
    """A flat plane in world space. With clear=True the side the normal points to is removed (a hem);
    with clear=False it only splits faces along the plane (a clean seam for a colour change).
    `only(world_centre)` limits it to some faces, e.g. one arm, so the infinite plane can't slice the rest."""

    def __init__(self, co: Vector, no: Vector, clear: bool = True, only=None):
        self.co, self.no, self.clear, self.only = co, no.normalized(), clear, only


def _apply_cut(bm: bmesh.types.BMesh, ob: bpy.types.Object, cut: Cut) -> None:
    mw = ob.matrix_world
    faces = [f for f in bm.faces if cut.only is None or cut.only(mw @ f.calc_center_median())]
    if not faces:
        return
    edges = list({e for f in faces for e in f.edges})
    verts = list({v for f in faces for v in f.verts})
    co = mw.inverted() @ cut.co
    no = (mw.to_3x3().transposed() @ cut.no).normalized()
    bmesh.ops.bisect_plane(bm, geom=verts + edges + faces, dist=1e-6, plane_co=co, plane_no=no)
    if cut.clear:
        doomed = [f for f in bm.faces if f.is_valid and (cut.only is None or cut.only(mw @ f.calc_center_median()))
                  and (mw @ f.calc_center_median() - cut.co).dot(cut.no) > 0]
        bmesh.ops.delete(bm, geom=doomed, context="FACES")


def garment(body: bpy.types.Object, name: str, keep, offset: float, mats: list[bpy.types.Material],
            cuts=(), face_mat=None, remove_face=None, smooth: int = 4, sole: float | None = None) -> bpy.types.Object:
    """Grow a piece of clothing from the body so it keeps the body's skin weights.

    keep(group, world_pos, world_normal): a generous first selection by bone.
    cuts: planes that trim hems and split seams cleanly (see Cut).
    remove_face(world_centre): after the cuts, faces to drop (e.g. the open V of a shirt front).
    face_mat(world_centre): material slot per face, decided by position against the seams.
    smooth: relax the surface so fabric hides the base body's muscle detail (borders stay put).
    sole: flatten everything below (lowest point + sole) into a flat shoe sole.
    """
    ob = body.copy()
    ob.data = body.data.copy()
    ob.name = name
    ob.data.name = name
    bpy.context.scene.collection.objects.link(ob)
    # Material slots first: Blender clamps face material indices to the slots that exist when the mesh is written.
    set_materials(ob, mats)
    dom = dominant_groups(ob)
    mw = ob.matrix_world
    mwi = mw.inverted()
    nmat = mw.to_3x3().inverted().transposed()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.normal_update()
    bm.verts.ensure_lookup_table()
    kill = [v for v in bm.verts if not keep(dom[v.index], mw @ v.co, (nmat @ v.normal).normalized())]
    bmesh.ops.delete(bm, geom=kill, context="VERTS")
    for cut in cuts:
        _apply_cut(bm, ob, cut)
    if remove_face is not None:
        doomed = [f for f in bm.faces if remove_face(mw @ f.calc_center_median())]
        bmesh.ops.delete(bm, geom=doomed, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
    if face_mat is not None:
        for f in bm.faces:
            f.material_index = face_mat(mw @ f.calc_center_median())
    if smooth:
        inner = [v for v in bm.verts if not v.is_boundary]
        for _ in range(smooth):
            bmesh.ops.smooth_vert(bm, verts=inner, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * offset
    if sole is not None and bm.verts:
        low = min((mw @ v.co).z for v in bm.verts)
        for v in bm.verts:
            w = mw @ v.co
            if w.z < low + sole:
                w.z = low
                v.co = mwi @ w
    bm.to_mesh(ob.data)
    bm.free()
    return ob


def plaid_uvs(obj: bpy.types.Object, scale: float = 9.0) -> None:
    """Box-project UVs so the plaid has even squares (the body's own UVs would stretch it)."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uv = bm.loops.layers.uv.active or bm.loops.layers.uv.new()
    for f in bm.faces:
        n = f.normal
        ax = max(range(3), key=lambda i: abs(n[i]))
        for loop in f.loops:
            c = loop.vert.co
            loop[uv].uv = ((c.y, c.z) if ax == 0 else (c.x, c.z) if ax == 1 else (c.x, c.y))
            loop[uv].uv = (loop[uv].uv[0] * scale, loop[uv].uv[1] * scale)
    bm.to_mesh(obj.data)
    bm.free()


def follow_hips_not_legs(ob: bpy.types.Object, legs=("thigh_l", "thigh_r", "calf_l", "calf_r")) -> None:
    """Tops copy the body's weights, so near the hem they partly follow the thighs, which drag the hem into a
    point when the legs move. Remove leg influence; whatever weight that frees goes to the pelvis."""
    pelvis = ob.vertex_groups.get("pelvis") or ob.vertex_groups.new(name="pelvis")
    leg_groups = [ob.vertex_groups.get(n) for n in legs if ob.vertex_groups.get(n)]
    leg_idx = {g.index for g in leg_groups}
    for v in ob.data.vertices:
        freed = sum(g.weight for g in v.groups if g.group in leg_idx)
        if freed > 0:
            current = next((g.weight for g in v.groups if g.group == pelvis.index), 0.0)
            pelvis.add([v.index], current + freed, "REPLACE")
    for g in leg_groups:
        ob.vertex_groups.remove(g)


def hide_covered_skin(body: bpy.types.Object, groups: set[str]) -> None:
    """Delete skin that clothes cover (keeping a one-vertex border under each hem), so muscles can't poke through."""
    dom = dominant_groups(body)
    bm = bmesh.new()
    bm.from_mesh(body.data)
    bm.verts.ensure_lookup_table()
    covered = {v.index for v in bm.verts if dom[v.index] in groups}
    border = {v.index for v in bm.verts if v.index in covered
              and any(e.other_vert(v).index not in covered for e in v.link_edges)}
    doomed = [v for v in bm.verts if v.index in covered and v.index not in border]
    bmesh.ops.delete(bm, geom=doomed, context="VERTS")
    bm.to_mesh(body.data)
    bm.free()


def bind_to_head(obj: bpy.types.Object, arm: bpy.types.Object) -> None:
    obj.modifiers.clear()
    obj.parent = arm
    obj.vertex_groups.clear()
    g = obj.vertex_groups.new(name="Head")
    g.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm


def bind_to_bone(obj: bpy.types.Object, arm: bpy.types.Object, bone: str) -> None:
    obj.modifiers.clear()
    obj.parent = arm
    obj.vertex_groups.clear()
    g = obj.vertex_groups.new(name=bone)
    g.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm


def add_ring(bm: bmesh.types.BMesh, centre: Vector, radius: float, u: Vector, v: Vector, thick: float,
             depth: float, n: int = 20, arc: tuple[float, float] = (0.0, 2 * math.pi)) -> None:
    """A ring (or arc) of small boxes in the plane spanned by u and v: round frames, hoops, a rolled hood."""
    a0, a1 = arc
    w = u.cross(v).normalized()
    for i in range(n):
        a = a0 + (a1 - a0) * (i + 0.5) / n
        p = centre + (u * math.cos(a) + v * math.sin(a)) * radius
        tangent = (-u * math.sin(a) + v * math.cos(a)).normalized()
        radial = (u * math.cos(a) + v * math.sin(a)).normalized()
        seg = 2 * math.pi * radius * (a1 - a0) / (2 * math.pi) / n * 1.15
        rot = Matrix((tangent, radial, w)).transposed().to_4x4()
        m = Matrix.Translation(p) @ rot @ Matrix.Diagonal((seg, thick, depth, 1.0))
        bmesh.ops.create_cube(bm, size=1.0, matrix=m)


def add_box(bm: bmesh.types.BMesh, centre: Vector, size: Vector) -> None:
    m = Matrix.Translation(centre) @ Matrix.Diagonal((*size, 1.0))
    bmesh.ops.create_cube(bm, size=1.0, matrix=m)


def glasses(arm: bpy.types.Object, eyes: bpy.types.Object, head_scale: float, color: str,
            shape: str = "rect", scale: float = 1.0) -> bpy.types.Object:
    pts = [eyes.matrix_world @ v.co for v in eyes.data.vertices]
    left = [p for p in pts if p.x > 0]
    right = [p for p in pts if p.x <= 0]
    centre = lambda ps: sum(ps, Vector()) / len(ps)  # noqa: E731
    cl, cr = centre(left), centre(right)
    front = min(p.y for p in pts)  # -Y is the front
    k = head_scale
    w, h, t, d = 0.050 * k * scale, 0.034 * k * scale, 0.0045 * k, 0.004 * k
    y = front - 0.011 * k
    bm = bmesh.new()
    if shape == "round":  # thin round wire frames (Kristen)
        r = 0.024 * k * scale
        X, Z = Vector((1, 0, 0)), Vector((0, 0, 1))
        for c in (cl, cr):
            add_ring(bm, Vector((c.x, y, c.z + 0.002 * k)), r, X, Z, t * 0.7, d, n=24)
            outer = c.x + (r if c.x > 0 else -r)
            temple_len = 0.105 * k
            add_box(bm, Vector((outer, y + temple_len / 2, c.z + 0.008 * k)), Vector((t * 0.7, temple_len, t * 0.7)))
        bridge = abs(cl.x - cr.x) - 2 * r
        add_box(bm, Vector(((cl.x + cr.x) / 2, y, (cl.z + cr.z) / 2 + 0.008 * k)), Vector((bridge + t, d, t * 0.7)))
    for c in ((cl, cr) if shape != "round" else ()):
        cx, cz = c.x, c.z + 0.002 * k
        add_box(bm, Vector((cx, y, cz + h / 2)), Vector((w, d, t)))       # top bar (thicker look)
        add_box(bm, Vector((cx, y, cz - h / 2)), Vector((w, d, t * 0.8)))  # bottom bar
        for sx in (-1, 1):
            add_box(bm, Vector((cx + sx * w / 2, y, cz)), Vector((t, d, h)))
        outer = cx + (w / 2 if cx > 0 else -w / 2)
        temple_len = 0.105 * k
        add_box(bm, Vector((outer, y + temple_len / 2, cz + h / 2 - t)), Vector((t * 0.8, temple_len, t * 0.8)))
    bridge_z = (cl.z + cr.z) / 2 + h / 4
    if shape != "round":
        add_box(bm, Vector(((cl.x + cr.x) / 2, y, bridge_z)), Vector((abs(cl.x - cr.x) - w, d, t * 0.8)))
    me = bpy.data.meshes.new("Glasses")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Glasses", me)
    bpy.context.scene.collection.objects.link(ob)
    bind_to_head(ob, arm)
    set_materials(ob, [material("glasses", color)])
    return ob


def earrings(arm: bpy.types.Object, eyes: bpy.types.Object, head_scale: float, color: str) -> bpy.types.Object:
    """Small gold hoops at the ear lobes, placed from the eyes (ears sit behind and a little below them)."""
    pts = [eyes.matrix_world @ v.co for v in eyes.data.vertices]
    k = head_scale
    front = min(p.y for p in pts)
    ez = sum((p.z for p in pts), 0.0) / len(pts)
    bm = bmesh.new()
    for sx in (1, -1):
        centre = Vector((sx * 0.074 * k, front + 0.072 * k, ez - 0.042 * k))
        add_ring(bm, centre, 0.0085 * k, Vector((0, 1, 0)), Vector((0, 0, 1)), 0.0024 * k, 0.0024 * k, n=14)
    me = bpy.data.meshes.new("Earrings")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Earrings", me)
    bpy.context.scene.collection.objects.link(ob)
    bind_to_head(ob, arm)
    set_materials(ob, [material("earrings", color)])
    return ob


def hood(arm: bpy.types.Object, body: bpy.types.Object, heads: dict[str, Vector], color: str, strings: str
         ) -> None:
    """A hoodie's rolled-down hood around the back of the neck, plus two drawstrings on the chest."""
    neck = heads.get("neck_01", heads["spine_03"])
    pts = [body.matrix_world @ v.co for v in body.data.vertices]
    ring_pts = [p for p in pts if abs(p.z - neck.z) < 0.02]
    half_w = max(abs(p.x) for p in ring_pts) if ring_pts else 0.07
    bm = bmesh.new()
    # arc behind and around the neck (front left open), sitting on the shoulders
    add_ring(bm, Vector((0, neck.y + 0.018, neck.z - 0.045)), half_w + 0.022, Vector((1, 0, 0)), Vector((0, 1, 0)),
             0.034, 0.03, n=22, arc=(math.radians(-25), math.radians(205)))
    me = bpy.data.meshes.new("Hood")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("Hood", me)
    bpy.context.scene.collection.objects.link(ob)
    bind_to_bone(ob, arm, "spine_03")
    set_materials(ob, [material("hood", color)])
    # drawstrings: in front of the chest surface, hanging from the collar
    chest = [p for p in pts if abs(p.x) < 0.04 and neck.z - 0.16 < p.z < neck.z - 0.05]
    front_y = min(p.y for p in chest) if chest else neck.y - 0.1
    bm = bmesh.new()
    for sx in (1, -1):
        add_box(bm, Vector((sx * 0.028, front_y - 0.022, neck.z - 0.11)), Vector((0.006, 0.006, 0.13)))
        add_box(bm, Vector((sx * 0.028, front_y - 0.022, neck.z - 0.18)), Vector((0.011, 0.009, 0.016)))  # tip
    me = bpy.data.meshes.new("Drawstrings")
    bm.to_mesh(me)
    bm.free()
    ds = bpy.data.objects.new("Drawstrings", me)
    bpy.context.scene.collection.objects.link(ds)
    bind_to_bone(ds, arm, "spine_03")
    set_materials(ds, [material("drawstrings", strings)])


def hair(arm: bpy.types.Object, base_dir: Path, spec: dict, slug: str) -> bpy.types.Object:
    objs = import_gltf(base_dir / HAIR_DIR / f"{spec['style']}.gltf")
    meshes = [o for o in objs if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"no mesh in hairstyle {spec['style']}")
    h = meshes[0]
    world = h.matrix_world.copy()
    for o in objs:
        if o is not h:
            bpy.data.objects.remove(o, do_unlink=True)
    h.parent = None
    h.matrix_world = world
    for v in h.data.vertices:  # bake the transform so it can be re-parented cleanly
        v.co = world @ v.co
    h.matrix_world = Matrix.Identity(4)
    rng = random.Random(int(hashlib.sha256(slug.encode()).hexdigest()[:8], 16))
    messy, lift = float(spec.get("messy") or 0), float(spec.get("lift") or 0)
    if messy or lift:
        top = max(v.co.z for v in h.data.vertices)
        for v in h.data.vertices:
            if messy:
                v.co += v.normal * (rng.random() * messy)
            if lift and v.co.y < 0 and v.co.z > top - 0.08:  # front of the hairline: quiff
                v.co.z += lift * (1 - (top - v.co.z) / 0.08)
    h.name = "Hair"
    bind_to_head(h, arm)
    set_materials(h, [material("hair", spec["color"])])
    return h


# ---------------------------------------------------------------- one character
def build(slug: str, spec: dict, base_dir: Path, out_dir: Path) -> dict:
    reset()
    src = base_dir / BASES[spec.get("base", "male")]
    objs = import_gltf(src)
    arm = next(o for o in objs if o.type == "ARMATURE")
    meshes = [o for o in objs if o.type == "MESH"]
    body = max(meshes, key=lambda o: len(o.data.vertices))
    eyes = next((o for o in meshes if "eye" in o.name.lower() and "brow" not in o.name.lower()), None)
    brows = next((o for o in meshes if "brow" in o.name.lower()), None)
    for o in meshes:
        if o not in (body, eyes, brows):
            bpy.data.objects.remove(o, do_unlink=True)
    heads = bone_points(arm)
    log(f"{slug}: base {src.name}, body {len(body.data.vertices)} verts, {len(arm.data.bones)} bones")

    # 1) hairstyle first so the head scaling includes it
    extras = [o for o in (eyes, brows) if o]
    hair_obj = hair(arm, base_dir, spec["hair"], slug) if spec.get("hair") else None
    if hair_obj:
        extras.append(hair_obj)
    slim_and_head(body, extras, heads, float(spec.get("slim", 1.0)), float(spec.get("head_scale", 1.0)))

    # 2) colours
    set_materials(body, [material("skin", spec["skin"])])
    # Eyes keep their own textured material (white + iris); a flat colour would paint the whole eyeball.
    if brows:
        set_materials(brows, [material("brows", spec["hair"]["color"] if spec.get("hair") else "#3a2a1e")])

    # 3) clothes: generous bone regions, then flat planes for clean hems, seams and the open front
    o = spec["outfit"]
    up = {k: heads[f"upperarm_{k}"] for k in "lr"}
    elbow = {k: heads[f"lowerarm_{k}"] for k in "lr"}
    wrist = {k: heads[f"hand_{k}"] for k in "lr"}
    upper_dir = {k: (elbow[k] - up[k]).normalized() for k in "lr"}
    fore_dir = {k: (wrist[k] - elbow[k]).normalized() for k in "lr"}
    ankle_z = (heads["foot_l"].z + heads["foot_r"].z) / 2
    chest_y = heads["spine_03"].y
    waist = heads["pelvis"].z + 0.03

    hand_tip = {k: wrist[k] + fore_dir[k] * 0.12 for k in "lr"}
    arm_reach = float(o.get("arm_reach", 0.11))  # how far from the arm bones a face counts as sleeve

    def on_arm(k: str, margin: float = 0.0):
        """Faces of arm k: near the arm's bones (shoulder → elbow → past the hand) and past the shoulder seam."""
        def test(c: Vector) -> bool:
            near = min((c - closest_on_segment(c, up[k], elbow[k])).length,
                       (c - closest_on_segment(c, elbow[k], hand_tip[k])).length)
            return near < arm_reach + margin and (c - up[k]).dot(upper_dir[k]) > -0.02 - margin
        return test

    def torso_only(c: Vector) -> bool:
        return not on_arm("l", 0.03)(c) and not on_arm("r", 0.03)(c)

    def shoulder_seams() -> list[Cut]:
        return [Cut(up[k] + upper_dir[k] * 0.02, upper_dir[k], clear=False,
                    only=lambda c, k=k: (c - up[k]).length < 0.22) for k in "lr"]

    def wrist_hems(back: float = 0.012) -> list[Cut]:
        return [Cut(wrist[k] - fore_dir[k] * back, fore_dir[k], only=on_arm(k)) for k in "lr"]

    def short_sleeves(length: float = 0.13) -> list[Cut]:
        return [Cut(up[k] + upper_dir[k] * length, upper_dir[k], only=on_arm(k)) for k in "lr"]

    def waist_hem(drop: float) -> Cut:  # drop < 0 raises the hem above the waist line
        return Cut(Vector((0, 0, waist - drop)), Vector((0, 0, -1)), only=torso_only)

    def open_front(width: float, flare: float):
        """A V opening that widens toward the collar, on the front of the torso only."""
        def half(z: float) -> float:  # linear, so the planes and this test agree everywhere
            return width + flare * (z - waist) / 0.45
        cuts = []
        for sx in (1, -1):  # the two sides of the V: planes x = sx * half(z)
            n = Vector((1.0, 0.0, -sx * flare / 0.45)).normalized()
            cuts.append(Cut(Vector((sx * half(waist), chest_y, waist)), n, clear=False,
                            only=lambda c: c.y < chest_y and torso_only(c)))
        return cuts, (lambda c: c.y < chest_y - 0.01 and torso_only(c) and abs(c.x) < half(c.z))

    tops = TORSO | {"pelvis"}
    arms = UPPER_ARMS | LOWER_ARMS | {"hand_l", "hand_r"}

    garment(body, "Pants", lambda d, p, n: d in LEGS or d in FEET, float(o.get("pants_offset", 0.010)),
            [material("pants", o["pants"])], cuts=[Cut(Vector((0, 0, ankle_z + 0.035)), Vector((0, 0, -1)))],
            smooth=int(o.get("pants_smooth", 6)))
    shoe_mats = [material("shoes", o["shoes"]), material("soles", o.get("soles", "#2a2a2c"))]
    garment(body, "Shoes", lambda d, p, n: d in FEET or d in ("calf_l", "calf_r"), 0.02, shoe_mats,
            cuts=[Cut(Vector((0, 0, ankle_z + 0.05)), Vector((0, 0, 1))),
                  Cut(Vector((0, 0, 0.022)), Vector((0, 0, 1)), clear=False)],
            face_mat=lambda c: 1 if c.z < 0.022 else 0, smooth=int(o.get("shoe_smooth", 30)), sole=0.014)  # no toe shapes

    if o["kind"] == "plaid_over_tee":
        follow_hips_not_legs(garment(body, "Tee", lambda d, p, n: d in tops or d in UPPER_ARMS, 0.011,
                                     [material("tee", o["tee"])], cuts=[waist_hem(-0.03), *short_sleeves()]))
        front_cuts, front_gap = open_front(0.045, 0.04)
        shirt = garment(body, "Shirt", lambda d, p, n: d in tops or d in arms, 0.022,
                        [material("plaid", "#ffffff", plaid_image(o["plaid"]))],
                        cuts=[waist_hem(0.0), *wrist_hems(), *front_cuts], remove_face=front_gap)
        plaid_uvs(shirt)
        follow_hips_not_legs(shirt)
    elif o["kind"] == "letterman":
        follow_hips_not_legs(garment(body, "Tee", lambda d, p, n: d in tops, 0.011, [material("tee", o["tee"])],
                                     cuts=[waist_hem(-0.03)]))
        stripes = o.get("cuff_stripes") or [o["body"]]
        mats = [material("jacket", o["body"]), material("sleeves", o["sleeves"])]
        mats += [material(f"cuff{i}", c) for i, c in enumerate(stripes)]
        band, first = 0.016, 0.012  # cuff stripe width; first stripe starts this far from the hem
        cuff_cuts = [Cut(wrist[k] - fore_dir[k] * (first + band * i), fore_dir[k], clear=False, only=on_arm(k))
                     for k in "lr" for i in range(len(stripes) + 1)]
        front_cuts, front_gap = open_front(0.03, 0.03)

        def jacket_face(c: Vector) -> int:
            for k in "lr":
                if on_arm(k)(c) and (c - up[k]).dot(upper_dir[k]) > 0.02:
                    back = (wrist[k] - c).dot(fore_dir[k])  # distance up the forearm from the wrist
                    if 0.0 <= back - first < band * len(stripes) and (c - elbow[k]).dot(fore_dir[k]) > 0:
                        return 2 + int((back - first) // band)
                    return 1  # sleeve colour
            return 0  # jacket body colour

        follow_hips_not_legs(garment(body, "Jacket", lambda d, p, n: d in tops or d in arms, 0.026, mats,
                                     cuts=[waist_hem(0.0), *wrist_hems(0.0), *shoulder_seams(), *cuff_cuts,
                                           *front_cuts],
                                     remove_face=front_gap, face_mat=jacket_face))
    elif o["kind"] == "casual":  # background students: tee, long sleeves, or an open shirt over a tee
        style = o.get("top", "tee")
        if style == "open":
            follow_hips_not_legs(garment(body, "Tee", lambda d, p, n: d in tops or d in UPPER_ARMS, 0.011,
                                         [material("tee", o["inner"])], cuts=[waist_hem(-0.03), *short_sleeves()]))
            front_cuts, front_gap = open_front(0.045, 0.04)
            follow_hips_not_legs(garment(body, "Shirt", lambda d, p, n: d in tops or d in arms, 0.022,
                                         [material("shirt", o["color"])],
                                         cuts=[waist_hem(0.0), *wrist_hems(), *front_cuts], remove_face=front_gap))
        elif style == "longsleeve":
            follow_hips_not_legs(garment(body, "Top", lambda d, p, n: d in tops or d in arms, 0.016,
                                         [material("top", o["color"])], cuts=[waist_hem(0.0), *wrist_hems()]))
        else:
            follow_hips_not_legs(garment(body, "Top", lambda d, p, n: d in tops or d in UPPER_ARMS, 0.013,
                                         [material("top", o["color"])], cuts=[waist_hem(0.0), *short_sleeves()]))
    elif o["kind"] == "jacket_over_hoodie":  # Kristen: open brown jacket over a green hoodie
        follow_hips_not_legs(garment(body, "Hoodie", lambda d, p, n: d in tops or d in arms, 0.014,
                                     [material("hoodie", o["hoodie"])], cuts=[waist_hem(0.01), *wrist_hems(0.004)]))
        front_cuts, front_gap = open_front(0.065, 0.06)
        follow_hips_not_legs(garment(body, "Jacket", lambda d, p, n: d in tops or d in arms, 0.030,
                                     [material("jacket", o["jacket"])],
                                     cuts=[waist_hem(0.0), *wrist_hems(0.0), *front_cuts], remove_face=front_gap))
        hood(arm, body, heads, o["hoodie"], o.get("drawstrings", "#efe6d2"))
    else:
        raise ValueError(f"unknown outfit kind {o['kind']}")
    hide_covered_skin(body, TORSO | UPPER_ARMS | LOWER_ARMS | LEGS | FEET)

    # 4) cartoon face (blender/face_kit.py): sculpted head, big eyes with lids, brows, a talking mouth
    face = None
    if spec.get("face") is not None and eyes:
        face = face_kit.build_face(arm, body, eyes, brows, spec, material, bind_to_head, head_weight(body))
        brows = None

    # 5) accessories (glasses sit in front of the cartoon eyes when there are some)
    if spec.get("glasses") and eyes:
        glasses(arm, face["whites"] if face else eyes, float(spec.get("head_scale", 1.0)),
                spec["glasses"].get("color", "#111111"), spec["glasses"].get("shape", "rect"),
                scale=1.22 if face else 1.0)
    if spec.get("earrings") and eyes:
        earrings(arm, eyes, float(spec.get("head_scale", 1.0)), spec["earrings"].get("color", "#c9a227"))
    if face:  # the base eyes only served as measurements
        bpy.data.objects.remove(eyes, do_unlink=True)

    # 6) export + skeleton guard
    out = out_dir / spec["file"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for ob in bpy.data.objects:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(out), export_format="GLB", export_animations=False,
                              export_skins=True, export_yup=True, export_apply=False)
    report = guard(out, src)
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    result = {"slug": slug, "file": str(out.name), "sha256": sha, "bytes": out.stat().st_size,
              "skeleton": report}
    log(json.dumps(result))
    return result


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--cast", required=True, type=Path)
    ap.add_argument("--in", dest="base", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--only", default=None)
    a = ap.parse_args(argv)
    data = yaml.safe_load(a.cast.read_text(encoding="utf-8")) or {}
    results = []
    # Narrator and recurring cast first, then background extras (top-level `extras:` in cast.yaml; not cast references).
    for member in (data.get("narrator") or []) + (data.get("cast") or []) + (data.get("extras") or []):
        spec = member.get("model3d")
        if not spec or (a.only and member["slug"] != a.only):
            continue
        try:
            results.append(build(member["slug"], spec, a.base, a.out))
        except SkeletonError as e:
            log(f"{member['slug']}: FAILED skeleton check: {e}")
            return 3
    if not results:
        log("nothing built (no model3d recipes matched)")
        return 1
    (a.out / "manifest.json").write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    import traceback

    try:
        code = main()
    except Exception:  # noqa: BLE001 - report any crash as a failure, never as success
        traceback.print_exc()
        code = 2
    sys.stdout.flush()
    sys.stderr.flush()
    # Blender ignores the script's return value; exit explicitly so the caller sees failures.
    import os

    os._exit(code)
