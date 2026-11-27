"""People for the 3D story episodes: Elias (the old keeper) and Tom (his young assistant).

Runs inside Blender only. Each character is built from code, in the soft style of blender/soft_character_test.py:
- a skeleton (armature) with the prototype's bone names;
- soft body shapes grown around a stick figure (Skin modifier) and tied to the bones;
- rigid pieces (coat skirt, collar, buttons) carried whole by one bone;
- a head whose face parts hang from a `head_frame` empty, so at rest their axes match the world: eyes that swivel,
  eyelid half-shells that blink, brows that lift and tilt, cheeks that rise with a smile, and a mouth with shape
  keys (smile, frown, open).

New characters are mostly settings: add an entry to CHARACTERS (colours, proportions, outfit, hair or cap, beard).

Face conventions (key_face):
- eye_yaw: positive looks towards +X at rest (the character's left; screen right when facing the camera).
- eye_pitch: the same sense as core.turn about X on the head: negative looks UP, positive looks down.
- lid_open: 0 closed, 1 open, 1.3 wide. brow_lift: metres (-0.01 .. 0.015). brow_tilt: radians, positive raises the
  inner ends (worry). mouth: -1 frown .. 0 .. 1 smile. mouth_open (optional): 0..1; when left out the mouth opens
  by itself as the brows rise above 0.008 (surprise, fear), so blinks never shut it.
"""
from __future__ import annotations

import math

import bmesh
import bpy
from mathutils import Vector

try:
    from . import core, recipes, spec
except ImportError:  # imported as a plain module with anim3d/ on sys.path
    import core
    import recipes
    import spec

X, Y, Z = core.X, core.Y, core.Z

# ================================================================ look settings

CHARACTERS: dict[str, dict] = {
    "elias": {
        "name": "Elias",
        # height scales every joint's height; shoulders and hips scale widths; girth scales body thickness
        "body": {"height": 1.0, "shoulders": 1.0, "hips": 1.0, "girth": 1.0},
        "head": (0.125, 0.135, 0.15),  # head radii (x, y, z): a little large, for appeal
        "skin": (0.78, 0.55, 0.42),
        "eyes": {"iris": (0.10, 0.16, 0.22), "radius": 0.03, "bags": True},
        "brows": {"color": (0.62, 0.61, 0.60), "size": (0.034, 0.013, 0.012)},
        "cheeks": (0.045, 0.03, 0.035),
        "nose": (0.027, 0.031, 0.033),
        "ears": (0.018, 0.035, 0.045),
        "mouth": {"z": -0.072, "width": 0.035, "color": (0.16, 0.05, 0.05)},
        "beard": {"color": (0.62, 0.61, 0.60), "moustache": True},
        "top": {"kind": "knit_cap", "color": (0.30, 0.30, 0.31)},
        "coat": {"color": (0.03, 0.05, 0.11), "rough": 0.85, "bump": 0.25, "bump_scale": 120,
                 "skirt_bottom": 0.56, "skirt_flare": 1.0, "collar": {"height": 0.07, "flare": 0.035, "open": 0.5},
                 "buttons": {"color": (0.75, 0.55, 0.22), "metal": 1.0, "columns": (-0.055, 0.055),
                             "rows": (1.36, 1.24, 1.12), "size": (0.012, 0.006, 0.012)}},
        "trousers": (0.07, 0.07, 0.075),
        "boots": {"color": (0.07, 0.04, 0.025), "rough": 0.35},
    },
    "tom": {
        "name": "Tom",
        "body": {"height": 0.97, "shoulders": 0.9, "hips": 0.92, "girth": 0.84},
        "head": (0.118, 0.128, 0.145),
        "skin": (0.86, 0.64, 0.52),
        "eyes": {"iris": (0.26, 0.17, 0.08), "radius": 0.03, "bags": False},
        "brows": {"color": (0.20, 0.11, 0.05), "size": (0.031, 0.011, 0.009)},
        "cheeks": (0.036, 0.024, 0.028),
        "nose": (0.021, 0.025, 0.025),
        "ears": (0.017, 0.032, 0.042),
        "mouth": {"z": -0.066, "width": 0.032, "color": (0.30, 0.07, 0.07)},
        "beard": None,
        "top": {"kind": "short_hair", "color": (0.20, 0.11, 0.05)},
        "coat": {"color": (0.95, 0.68, 0.05), "rough": 0.32, "bump": 0.05, "bump_scale": 40,
                 "skirt_bottom": 0.60, "skirt_flare": 1.12, "collar": {"height": 0.10, "flare": 0.022, "open": 0.35},
                 "buttons": {"color": (0.08, 0.07, 0.06), "metal": 0.0, "columns": (0.0,),
                             "rows": (1.37, 1.27, 1.17, 1.07), "size": (0.016, 0.006, 0.007)}},
        "trousers": (0.10, 0.12, 0.17),
        "boots": {"color": (0.06, 0.09, 0.07), "rough": 0.25},
    },
}

# characters made from recipes (blender/anim3d/cast/*.json); the hand-made ones above win on a name clash
CHARACTERS.update({k: v for k, v in recipes.load_cast().items() if k not in CHARACTERS})

# face settings per mood; keys match key_face's arguments (eyes are left to the caller)
MOOD_FACE: dict[str, dict] = {
    "calm": {"lid_open": 0.92, "brow_lift": 0.0, "brow_tilt": 0.0, "mouth": 0.15},
    "happy": {"lid_open": 0.8, "brow_lift": 0.004, "brow_tilt": 0.08, "mouth": 1.0},
    "sad": {"lid_open": 0.62, "brow_lift": 0.002, "brow_tilt": 0.40, "mouth": -0.8},
    "worried": {"lid_open": 1.05, "brow_lift": 0.005, "brow_tilt": 0.42, "mouth": -0.4},
    "surprised": {"lid_open": 1.3, "brow_lift": 0.015, "brow_tilt": 0.05, "mouth": 0.0},
    "angry": {"lid_open": 0.72, "brow_lift": -0.009, "brow_tilt": -0.42, "mouth": -0.7},
    "curious": {"lid_open": 1.1, "brow_lift": 0.007, "brow_tilt": -0.12, "mouth": 0.3},
    "scared": {"lid_open": 1.3, "brow_lift": 0.013, "brow_tilt": 0.45, "mouth": -0.6},
}
assert set(MOOD_FACE) == set(spec.MOODS)

# ================================================================ skeleton (prototype rest pose, faces -Y)

PROTO_HEAD = (0.125, 0.135, 0.15)
BASE_J = {
    "root": (0, 0, 0), "pelvis": (0, 0, 0.94), "spine": (0, 0, 1.12), "chest": (0, 0, 1.30),
    "neck": (0, 0, 1.47), "head": (0, 0, 1.54), "head_top": (0, 0, 1.86),
}
for _s, _x in (("L", 1), ("R", -1)):
    BASE_J.update({
        f"shoulder_{_s}": (0.20 * _x, 0.01, 1.42), f"elbow_{_s}": (0.25 * _x, 0.03, 1.16),
        f"wrist_{_s}": (0.27 * _x, 0.0, 0.93), f"hand_end_{_s}": (0.275 * _x, -0.01, 0.84),
        f"hip_{_s}": (0.10 * _x, 0, 0.92), f"knee_{_s}": (0.105 * _x, -0.01, 0.51),
        f"ankle_{_s}": (0.105 * _x, 0.02, 0.10), f"toe_{_s}": (0.105 * _x, -0.13, 0.035),
    })

BONES = {
    "pelvis": ("pelvis", "spine", None),
    "spine": ("spine", "chest", "pelvis"),
    "chest": ("chest", "neck", "spine"),
    "neck": ("neck", "head", "chest"),
    "head": ("head", "head_top", "neck"),
}
for _s in "LR":
    BONES.update({
        f"upper_arm_{_s}": (f"shoulder_{_s}", f"elbow_{_s}", "chest"),
        f"forearm_{_s}": (f"elbow_{_s}", f"wrist_{_s}", f"upper_arm_{_s}"),
        f"hand_{_s}": (f"wrist_{_s}", f"hand_end_{_s}", f"forearm_{_s}"),
        f"thigh_{_s}": (f"hip_{_s}", f"knee_{_s}", "pelvis"),
        f"shin_{_s}": (f"knee_{_s}", f"ankle_{_s}", f"thigh_{_s}"),
        f"foot_{_s}": (f"ankle_{_s}", f"toe_{_s}", f"shin_{_s}"),
    })


def _joints(body):
    h = body.get("height", 1.0)
    J = {}
    for name, (x, y, z) in BASE_J.items():
        if name.startswith(("shoulder", "elbow", "wrist", "hand_end")):
            x *= body.get("shoulders", 1.0)
        elif name.startswith(("hip", "knee", "ankle", "toe")):
            x *= body.get("hips", 1.0)
        J[name] = (x, y, z * h if not name.startswith(("ankle", "toe")) else z)
    return J


L = core.lerp

# ================================================================ the character


class Character:
    """A built character: rig, rest orientations, joints, sizes and a face to key."""

    def __init__(self, cid, rig, rest, J, face):
        self.id = cid
        self.rig = rig
        self.rest = rest
        self.J = J
        self.thigh_len = (Vector(J["hip_L"]) - Vector(J["knee_L"])).length
        self.shin_len = (Vector(J["knee_L"]) - Vector(J["ankle_L"])).length
        self.hip_height = J["hip_L"][2]
        self.eye_height = 0.0
        self.height = 0.0
        self.MOOD_FACE = {k: dict(v) for k, v in MOOD_FACE.items()}
        self.objects = []
        self._face = face  # eyes, lids, brows, cheeks (+ rest places), mouth shape keys

    # ------------------------------------------------------------ face
    def _set_face(self, eye_yaw=0.0, eye_pitch=0.0, lid_open=1.0, brow_lift=0.0, brow_tilt=0.0, mouth=0.0,
                  mouth_open=None):
        f = self._face
        o = min(max(lid_open, 0.0), 1.3)
        mouth = min(max(mouth, -1.0), 1.0)
        if mouth_open is None:
            mouth_open = min(max((brow_lift - 0.008) / 0.006, 0.0), 1.0)
        squint = max(mouth, 0.0)  # a real smile pushes the lower lids up a little
        for s, sx in (("L", 1), ("R", -1)):
            f["eye"][s].rotation_euler = (eye_pitch, 0, eye_yaw)
            # upper lid follows the eye down a little; 20 deg closed, -75 open, -104 wide
            f["lid_up"][s].rotation_euler = (math.radians(20 - 95 * o) + 0.5 * max(eye_pitch, -0.3) * min(o, 1.0), 0, 0)
            f["lid_lo"][s].rotation_euler = (math.radians(-12 + 62 * min(o, 1.0) - 14 * squint * min(o, 1.0)), 0, 0)
            f["brow"][s].location = f["brow_rest"][s] + Vector((0, 0, brow_lift))
            f["brow"][s].rotation_euler = (0, brow_tilt * sx, 0)
            f["cheek"][s].location = f["cheek_rest"][s] + Vector((0, -0.003 * squint, 0.006 * squint))
        kb = f["keys"]
        kb["smile"].value = max(mouth, 0.0)
        kb["frown"].value = max(-mouth, 0.0)
        kb["open"].value = min(max(mouth_open, 0.0), 1.0)

    def key_face(self, frame, eye_yaw=0.0, eye_pitch=0.0, lid_open=1.0, brow_lift=0.0, brow_tilt=0.0, mouth=0.0,
                 mouth_open=None):
        """Set and keyframe the whole face at `frame` (see the module notes for the units)."""
        self._set_face(eye_yaw, eye_pitch, lid_open, brow_lift, brow_tilt, mouth, mouth_open)
        f = self._face
        for s in "LR":
            for part in ("eye", "lid_up", "lid_lo", "brow", "cheek"):
                f[part][s].keyframe_insert("rotation_euler", frame=frame)
            f["brow"][s].keyframe_insert("location", frame=frame)
            f["cheek"][s].keyframe_insert("location", frame=frame)
        for k in f["keys"].values():
            k.keyframe_insert("value", frame=frame)


# ================================================================ builder helpers


class _Ctx:
    def __init__(self, cid, rig):
        self.cid, self.rig, self.objects = cid, rig, []

    def n(self, name):
        return f"{self.cid}_{name}"

    def mat(self, name, *a, **k):
        return core.material(self.n(name), *a, **k)

    def keep(self, obj):
        self.objects.append(obj)
        return obj

    def skin(self, name, points, mat, subdiv=2):
        edges = [(i, i + 1) for i in range(len(points) - 1)]
        return self.keep(core.skin_shape(self.rig, self.n(name), points, edges, mat, subdiv))


def _mesh_object(name, bm, mat):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    core.collection().objects.link(obj)
    obj.data.materials.append(mat)
    for p in me.polygons:
        p.use_smooth = True
    return obj


def _front_y(objs, x, z):
    """World y of the frontmost surface of `objs` at (x, z), looking from the front (-Y). None if missed."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    best = None
    for o in objs:
        mi = o.matrix_world.inverted()
        org = mi @ Vector((x, -3.0, z))
        d = (mi.to_3x3() @ Y).normalized()
        ok, loc, _, _ = o.ray_cast(org, d, depsgraph=dg)
        if ok:
            wy = (o.matrix_world @ loc).y
            best = wy if best is None else min(best, wy)
    return best


def _skirt(c, mat, bottom, top, r_bottom, r_top):
    """The coat below the waist: an open tube flaring to the knees, carried by the pelvis."""
    bpy.ops.mesh.primitive_cone_add(vertices=40, radius1=1.0, radius2=r_top[0] / r_bottom[0], depth=1.0,
                                    end_fill_type="NOTHING", location=(0, 0.01, (bottom + top) / 2))
    o = bpy.context.active_object
    o.name = c.n("coat_skirt")
    o.scale = (r_bottom[0], r_bottom[1], top - bottom)
    bpy.ops.object.transform_apply(scale=True, location=False, rotation=False)
    # the top must match the body's own depth/width ratio
    k = (r_top[1] / r_top[0]) / (r_bottom[1] / r_bottom[0])
    zc = (bottom + top) / 2
    for v in o.data.vertices:
        t = (v.co.z + (top - bottom) / 2) / (top - bottom)
        v.co.y *= 1 + (k - 1) * t
    core.smooth(o)
    o.data.materials.append(mat)
    sol = o.modifiers.new("thickness", "SOLIDIFY")
    sol.thickness = 0.012
    sub = o.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = 2
    core.rigid_on_bone(c.rig, o, "pelvis")
    return c.keep(o)


def _collar(c, mat, z0, r0, height, flare, open_front):
    """A collar around the neck: a short tube that widens upwards, open at the front, carried by the chest."""
    bm = bmesh.new()
    seg, rings = 36, 4
    grid = []
    for j in range(rings):
        t = j / (rings - 1)
        r = (r0[0] + flare * t, r0[1] + flare * t * 0.9)
        z = z0 + height * t
        row = []
        for i in range(seg):
            a = 2 * math.pi * i / seg
            # outward lean at the top, like a collar standing up and rolling open
            row.append(bm.verts.new((r[0] * math.sin(a), -r[1] * math.cos(a) + 0.008, z)))
        grid.append(row)
    for j in range(rings - 1):
        for i in range(seg):
            a = 2 * math.pi * (i + 0.5) / seg
            front = math.cos(a)  # 1 at the front (-Y)
            if front > math.cos(open_front):  # leave a V open at the front
                continue
            bm.faces.new((grid[j][i], grid[j][(i + 1) % seg], grid[j + 1][(i + 1) % seg], grid[j + 1][i]))
    loose = [v for v in bm.verts if not v.link_faces]
    bmesh.ops.delete(bm, geom=loose, context="VERTS")
    o = _mesh_object(c.n("collar"), bm, mat)
    sol = o.modifiers.new("thickness", "SOLIDIFY")
    sol.thickness = 0.012
    sub = o.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = 2
    core.rigid_on_bone(c.rig, o, "chest")
    return c.keep(o)


def _half_shell(name, r, keep_top, mat):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=r)
    gone = [v for v in bm.verts if (v.co.z < -1e-4 if keep_top else v.co.z > 1e-4)]
    bmesh.ops.delete(bm, geom=gone, context="VERTS")
    o = _mesh_object(name, bm, mat)
    sol = o.modifiers.new("thickness", "SOLIDIFY")
    sol.thickness = 0.0025
    sol.offset = 1.0
    return o


def _mouth(c, name, w, h, d, back, curve, mat):
    """A soft dark mouth with shape keys: smile (corners up), frown (corners down), open (taller, rounder)."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=1.0)
    o = _mesh_object(c.n(name), bm, mat)
    unit = [v.co.copy() for v in o.data.vertices]

    def place(fn):
        return [fn(u.x, u.y, u.z) for u in unit]

    basis = place(lambda x, y, z: (x * w, y * d + back * x * x, z * h * (1 - 0.35 * x * x)))
    smile = place(lambda x, y, z: (x * w * 1.1, y * d + back * x * x * 1.2,
                                   z * h * (1.0 + 1.1 * (1 - x * x)) - (h * 0.9 if z < 0 else 0) * (1 - x * x)
                                   + curve * (x * x - 0.3)))
    frown = place(lambda x, y, z: (x * w * 0.95, y * d + back * x * x,
                                   z * h * (1 - 0.35 * x * x) - curve * 0.8 * (x * x - 0.3)))
    opened = place(lambda x, y, z: (x * w * 0.78, y * d + back * x * x, z * h * 3.4 * (1 - 0.25 * x * x) - h * 1.4))
    for v, p in zip(o.data.vertices, basis):
        v.co = p
    o.shape_key_add(name="Basis")
    keys = {}
    for kname, pts in (("smile", smile), ("frown", frown), ("open", opened)):
        kb = o.shape_key_add(name=kname, from_mix=False)
        for i, p in enumerate(pts):
            kb.data[i].co = p
        keys[kname] = kb
    sub = o.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = 1
    c.keep(o)
    return o, keys


# ================================================================ build


def build_character(cid: str) -> Character:
    """Build one character from CHARACTERS at the origin, facing -Y. The actions module moves the rig."""
    cfg = CHARACTERS[cid]
    body = cfg["body"]
    g = body.get("girth", 1.0)
    shw = body.get("shoulders", 1.0)
    J = _joints(body)
    rig, rest = core.build_rig(cfg["name"], J, BONES)
    c = _Ctx(cid, rig)

    # ---------------------------------------------------------------- materials
    skin = c.mat("skin", cfg["skin"], 0.5, sss=cfg.get("sss", 0.15), bump=0.01, bump_scale=300)
    cc = cfg["coat"]
    coat = c.mat("coat", cc["color"], cc["rough"], bump=cc["bump"], bump_scale=cc["bump_scale"])
    trousers = c.mat("trousers", cfg["trousers"], 0.8, bump=0.15, bump_scale=150)
    boot = c.mat("boots", cfg["boots"]["color"], cfg["boots"]["rough"])
    eye_white = c.mat("eye_white", (0.9, 0.88, 0.85), 0.15)
    iris = c.mat("iris", cfg["eyes"]["iris"], 0.1)
    pupil = c.mat("pupil", (0.0, 0.0, 0.0), 0.05)
    brow_mat = c.mat("brows", cfg["brows"]["color"], 0.85, bump=0.8, bump_scale=220)
    mouth_mat = c.mat("mouth", cfg["mouth"]["color"], 0.45)

    # ---------------------------------------------------------------- body
    pts = [((0, 0, J["pelvis"][2] + 0.01), 0.12 * g, 0.085 * g, "pelvis")]
    edges = []
    for s in "LR":
        base = len(pts)
        hip, knee, ankle = J[f"hip_{s}"], J[f"knee_{s}"], J[f"ankle_{s}"]
        pts += [
            (hip, 0.088 * g, 0.085 * g, "pelvis"),
            (L(hip, knee, 0.5), 0.085 * g, 0.085 * g, f"thigh_{s}"),
            (knee, 0.066 * g, 0.068 * g, f"thigh_{s}"),
            (L(knee, ankle, 0.4), 0.063 * g, 0.065 * g, f"shin_{s}"),
            (L(knee, ankle, 0.85), 0.052 * g, 0.054 * g, f"shin_{s}"),
        ]
        edges += [(0, base), (base, base + 1), (base + 1, base + 2), (base + 2, base + 3), (base + 3, base + 4)]
    c.keep(core.skin_shape(rig, c.n("trousers"), pts, edges, trousers))

    zp, zs, zc, zn = J["pelvis"][2], J["spine"][2], J["chest"][2], J["neck"][2]
    c.skin("coat_body", [
        ((0, 0, zp - 0.01), 0.185 * g, 0.145 * g, "pelvis"), ((0, 0, zp + 0.04), 0.185 * g, 0.145 * g, "spine"),
        ((0, 0, (zs + zc) / 2 - 0.06), 0.20 * g, 0.15 * g, "spine"), ((0, 0, zc + 0.03), 0.225 * g * shw, 0.16 * g, "chest"),
        ((0, 0, zn - 0.02), 0.17 * g * shw, 0.125 * g, "chest"), ((0, 0, zn + 0.04), 0.095 * g, 0.085 * g, "neck"),
    ], coat)
    flare = cc.get("skirt_flare", 1.0)
    _skirt(c, coat, cc["skirt_bottom"] * body.get("height", 1.0), zp + 0.04,
           (0.25 * g * flare, 0.185 * g * flare), (0.185 * g, 0.145 * g))
    for s in "LR":
        sh, el, wr = J[f"shoulder_{s}"], J[f"elbow_{s}"], J[f"wrist_{s}"]
        c.skin(f"sleeve_{s}", [
            (L(sh, (0, 0, sh[2] - 0.04), 0.45), 0.08 * g, 0.08 * g, "chest"),
            (sh, 0.072 * g, 0.072 * g, "chest"),
            (L(sh, el, 0.5), 0.062 * g, 0.062 * g, f"upper_arm_{s}"),
            (el, 0.055 * g, 0.055 * g, f"upper_arm_{s}"),
            (L(el, wr, 0.8), 0.052 * g, 0.052 * g, f"forearm_{s}"),
            (L(el, wr, 0.98), 0.058 * g, 0.058 * g, f"forearm_{s}"),
        ], coat)

    # hands: a mitten (palm and fingers in one soft piece) with a separate thumb on the front
    for s, sx in (("L", 1), ("R", -1)):
        w, e = J[f"wrist_{s}"], J[f"hand_end_{s}"]
        hb = f"hand_{s}"
        curl = (0, -0.012, 0)
        c.skin(f"mitten_{s}", [
            (L(w, e, -0.3), 0.022, 0.026, hb),
            (L(w, e, 0.1), 0.024, 0.032, hb),
            (L(w, e, 0.5), 0.024, 0.042, hb),
            (L(w, e, 1.05), 0.022, 0.041, hb),
            (tuple(a + b for a, b in zip(L(w, e, 1.45), curl)), 0.019, 0.034, hb),
            (tuple(a + b for a, b in zip(L(w, e, 1.62), (0, -0.022, 0))), 0.013, 0.022, hb),
        ], skin)
        inward = -0.008 * sx
        c.skin(f"thumb_{s}", [
            (tuple(a + b for a, b in zip(L(w, e, 0.25), (inward, -0.016, 0))), 0.015, 0.015, hb),
            (tuple(a + b for a, b in zip(L(w, e, 0.6), (inward * 2.2, -0.040, 0))), 0.013, 0.013, hb),
            (tuple(a + b for a, b in zip(L(w, e, 0.95), (inward * 2.6, -0.052, 0))), 0.0105, 0.0105, hb),
        ], skin)
        a, t = J[f"ankle_{s}"], J[f"toe_{s}"]
        c.skin(f"boot_{s}", [((a[0], a[1], a[2] + 0.06), 0.06, 0.06, f"shin_{s}"), (a, 0.06, 0.07, f"foot_{s}"),
                            (L(a, t, 0.7), 0.055, 0.045, f"foot_{s}"), (t, 0.045, 0.03, f"foot_{s}")], boot)

    # ---------------------------------------------------------------- head
    hd = cfg["head"]
    k = (hd[0] / PROTO_HEAD[0], hd[1] / PROTO_HEAD[1], hd[2] / PROTO_HEAD[2])
    HC = Vector((0, 0, J["head"][2] + 0.15 * k[2]))
    c.skin("neck", [((0, 0, zn - 0.01), 0.07 * max(g, 0.93), 0.07 * max(g, 0.93), "neck"), ((0, 0, HC.z - 0.11 * k[2]), 0.068 * max(g, 0.93), 0.068 * max(g, 0.93), "head")],
           skin)

    head_frame = core.empty(c.n("head_frame"), HC)
    core.on_bone(head_frame, rig, "head")
    c.keep(head_frame)

    def at(off):
        return HC + Vector((off[0] * k[0], off[1] * k[1], off[2] * k[2]))

    def part(name, size, off, mat, rot=(0, 0, 0), kind="sphere", subdiv=1):
        o = core.blob(c.n(name), size, at(off), mat, rot=rot, kind=kind, subdiv=subdiv)
        core.hang(o, head_frame)
        return c.keep(o)

    head = part("head", hd, (0, 0, 0), skin)
    part("nose", cfg["nose"], (0, -0.135, -0.005), skin)
    for s, sx in (("L", 1), ("R", -1)):
        part(f"ear_{s}", cfg["ears"], (0.124 * sx, 0.0, 0.0), skin)
    surface = [head]

    beard = cfg.get("beard")
    if beard:
        bmat = c.mat("beard", beard["color"], 0.85, bump=0.8, bump_scale=220)
        surface.append(part("beard", (0.115 * k[0], 0.085 * k[1], 0.10 * k[2]), (0, -0.065, -0.095), bmat))
        if beard.get("moustache"):
            for s, sx in (("L", 1), ("R", -1)):
                part(f"moustache_{s}", (0.036, 0.022, 0.017), (0.026 * sx, -0.137, -0.047), bmat,
                     rot=(0, math.radians(18 * sx), math.radians(-14 * sx)))

    top = cfg["top"]
    tmat = c.mat("top", top["color"], 0.95 if top["kind"] == "knit_cap" else 0.7,
                 bump=0.6 if top["kind"] == "knit_cap" else 0.9, bump_scale=90 if top["kind"] == "knit_cap" else 260)
    if top["kind"] == "knit_cap":
        part("cap", (0.133 * k[0], 0.142 * k[1], 0.075 * k[2]), (0, 0.005, 0.11), tmat)
        part("cap_band", (0.131 * k[0], 0.14 * k[1], 0.03 * k[2]), (0, 0.005, 0.085), tmat, kind="cylinder")
        part("cap_brim", (0.10 * k[0], 0.065 * k[1], 0.012), (0, -0.105, 0.075), tmat,
             rot=(math.radians(-10), 0, 0), kind="cylinder")
    elif top["kind"] == "short_hair":
        # a soft cap of hair over the skull, then tufts along the hairline and crown so it reads as hair
        part("hair_cap", (hd[0] * 1.07, hd[1] * 1.06, hd[2] * 0.86), (0, 0.018, 0.04), tmat)
        tufts = [  # (offset, size, rotation degrees): a side-swept fringe, sideburns, a little volume on top
            ((-0.045, -0.108, 0.092), (0.060, 0.032, 0.024), (28, -14, -8)),
            ((0.012, -0.116, 0.100), (0.058, 0.030, 0.024), (30, -18, 6)),
            ((0.066, -0.098, 0.084), (0.044, 0.030, 0.022), (26, -28, 24)),
            ((0.112, -0.030, 0.012), (0.018, 0.034, 0.050), (0, 0, 0)),
            ((-0.112, -0.030, 0.012), (0.018, 0.034, 0.050), (0, 0, 0)),
            ((0.01, -0.03, 0.150), (0.085, 0.075, 0.032), (8, -6, 0)),
            ((0.0, 0.07, 0.125), (0.09, 0.06, 0.04), (-25, 0, 0)),
        ]
        for i, (off, size, rot) in enumerate(tufts):
            part(f"hair_tuft_{i}", size, off, tmat, rot=tuple(math.radians(r) for r in rot))

    # cheeks (they rise with a smile)
    cheeks, cheek_rest = {}, {}
    for s, sx in (("L", 1), ("R", -1)):
        ck = part(f"cheek_{s}", cfg.get("cheeks", (0.045, 0.03, 0.035)), (0.06 * sx, -0.10, -0.035), skin)
        cheeks[s] = ck
        cheek_rest[s] = ck.location.copy()

    # eyes, lids, brows
    er = cfg["eyes"]["radius"]
    eyes, lids_up, lids_lo, brows, brow_rest = {}, {}, {}, {}, {}
    for s, sx in (("L", 1), ("R", -1)):
        cpos = at((0.047 * sx, -0.106, 0.025))
        piv = core.empty(c.n(f"eye_pivot_{s}"), cpos)
        core.hang(piv, head_frame)
        ball = core.blob(c.n(f"eye_{s}"), (er,) * 3, cpos, eye_white)
        core.hang(ball, piv)
        c.keep(ball)
        for nm, r, mat, depth in (("iris", er * 0.62, iris, 0.0045), ("pupil", er * 0.30, pupil, 0.0062)):
            d = core.blob(c.n(f"{nm}_{s}"), (r, depth, r), cpos + Vector((0, -er + depth * 0.6, 0)), mat)
            core.hang(d, piv)
            c.keep(d)
        eyes[s] = piv
        for kind, store in (("upper", lids_up), ("lower", lids_lo)):
            hinge = core.empty(c.n(f"lid_{kind}_{s}"), cpos)
            core.hang(hinge, head_frame)
            shell = _half_shell(c.n(f"lidshell_{kind}_{s}"), er * 1.08, kind == "upper", skin)
            shell.location = cpos
            core.hang(shell, hinge)
            c.keep(shell)
            store[s] = hinge
        if cfg["eyes"].get("bags"):  # age: soft pouches under the eyes
            part(f"eye_bag_{s}", (0.028, 0.012, 0.010), (0.049 * sx, -0.117, -0.003), skin,
                 rot=(0, math.radians(-6 * sx), 0))
        bpos = cpos + Vector((0.004 * sx, -0.012, 0.046 * k[2]))
        bh = core.empty(c.n(f"brow_pivot_{s}"), bpos)
        core.hang(bh, head_frame)
        b = core.blob(c.n(f"brow_{s}"), cfg["brows"]["size"], bpos, brow_mat, rot=(0, 0, 0))
        core.hang(b, bh)
        c.keep(b)
        brows[s] = bh
        brow_rest[s] = bh.location.copy()

    # mouth: placed on the face (or beard) surface, curving back with it
    mc = cfg["mouth"]
    mz = HC.z + mc["z"] * k[2]
    mw = mc["width"]
    y0 = _front_y(surface, 0.0, mz)
    y1 = _front_y(surface, mw, mz)
    if y0 is None:
        y0 = HC.y - hd[1]
    back = (y1 - y0) if y1 is not None else 0.004
    mouth, keys = _mouth(c, "mouth", mw, 0.0046, 0.006, back, 0.014, mouth_mat)
    mouth.location = (0, y0 + 0.0012, mz)
    core.hang(mouth, head_frame)

    # coat collar and buttons
    col_cfg = cc.get("collar")
    if col_cfg:
        _collar(c, coat, zn - 0.035, (0.10 * g * 1.05, 0.088 * g * 1.1), col_cfg["height"], col_cfg["flare"],
                col_cfg["open"])
    bt = cc.get("buttons")
    if bt:
        bmat = c.mat("buttons", bt["color"], 0.3, metal=bt.get("metal", 0.0))
        coat_body = [o for o in c.objects if o.name == c.n("coat_body")]
        for i, z in enumerate(bt["rows"]):
            zz = z * body.get("height", 1.0)
            for j, x in enumerate(bt["columns"]):
                x *= g
                yy = _front_y(coat_body, x, zz)
                if yy is None:
                    continue
                o = core.blob(c.n(f"button_{i}_{j}"), bt["size"], (x, yy + 0.001, zz), bmat)
                core.on_bone(o, rig, "chest" if zz > J["chest"][2] - 0.02 else "spine")
                c.keep(o)

    # ---------------------------------------------------------------- floor contact
    c.keep(core.contact_shadow(rig, c.n("shadow_body"), (0.38 * g, 0.30 * g), "pelvis", 0.45))
    for s in "LR":
        c.keep(core.contact_shadow(rig, c.n(f"shadow_foot_{s}"), (0.11, 0.16), f"foot_{s}", 0.75))

    # ---------------------------------------------------------------- the Character
    for d in (eyes, lids_up, lids_lo, brows, cheeks):
        for o in d.values():
            o.rotation_mode = "XYZ"
    face = {"eye": eyes, "lid_up": lids_up, "lid_lo": lids_lo, "brow": brows, "brow_rest": brow_rest,
            "cheek": cheeks, "cheek_rest": cheek_rest, "keys": keys}
    for bone, (h, _, _) in BONES.items():  # bone names too: where each bone starts
        J.setdefault(bone, J[h])
    ch = Character(cid, rig, rest, J, face)
    ch.objects = c.objects
    ch.head_frame = head_frame
    bpy.context.view_layer.update()
    ch.eye_height = eyes["L"].matrix_world.translation.z
    top_z = 0.0
    for o in c.objects:
        if o.type == "MESH" and "shadow" not in o.name:
            top_z = max(top_z, max((o.matrix_world @ Vector(v)).z for v in o.bound_box))
    ch.height = top_z
    ch._set_face(**MOOD_FACE["calm"])
    return ch
