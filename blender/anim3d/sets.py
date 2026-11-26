"""The places of Grey Rock Light: the lamp room, the kitchen and the foot of the stairs.

`SETS` and `MARKS` are plain data (no Blender needed to read them). `build_set(name)` builds a set into the current
scene and returns a `SetInfo` with its marks, lights, camera radius, `key_event` and `ambient`.

Mood: a dark storm outside (sky, sea, rain, a sweeping lighthouse beam), warm oil-lamp light inside, a soft cold
fill. Built from simple shapes with shader detail (stone courses, floorboards, bullseye lens rings) to stay fast in
EEVEE.

Animation works per frame through "channels" (a property plus how it changes over time). `ambient` turns on the
always-on life of every channel; each `key_event` adds a change on top. Calling them in any order gives the same
result, because every call rewrites the keys of the channels it touches from all the layers together.
"""
from __future__ import annotations

import math

try:  # MARKS and SETS can be read without Blender (story writers, tests)
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    from anim3d import core
except ImportError:  # pragma: no cover - outside Blender
    bpy = bmesh = core = Matrix = Vector = None

PI = math.pi
EVENT_TYPES = ("lightning", "lamp_flicker", "door_slam", "wind_gust")


def _polar(r, deg):
    a = math.radians(deg)
    return (round(r * math.cos(a), 3), round(r * math.sin(a), 3))


def _hd(src, dst):
    """Heading (Z rotation) that turns a -Y facing character at src towards dst (same as core.heading_to)."""
    return round(math.atan2(dst[0] - src[0], -(dst[1] - src[1])), 4)


# ================================================================ layout (plain numbers, shared by marks and builders)

LR = {"R": 3.4, "lens": (0.0, 1.1), "desk": (-3.0, -0.2), "door": 135.0, "window": -18.0}
KI = {"R": 3.0, "H": 2.8, "table": (-0.8, 0.5), "stove": _polar(2.55, 60), "window": 110.0, "door": -20.0,
      "shelf": 195.0}
ST = {"R": 3.2, "H": 10.5, "step0": 320.0, "step_deg": 20.0, "rise": 0.19, "r_in": 1.95, "door": 200.0,
      "bell": 165.0, "rope": 95.0, "window": 110.0}

MARKS = {
    "lamp_room": {
        "camera_front": {"xy": (0.0, -3.0), "heading": round(PI, 4)},
        "centre": {"xy": (0.0, -1.5), "heading": 0.0},
        "lens": {"xy": (0.0, -0.3), "heading": round(PI, 4), "reach_height": 1.45},
        "window": {"xy": (2.35, -0.9), "heading": _hd((2.35, -0.9), _polar(3.4, -18)), "reach_height": 1.2},
        "desk": {"xy": (-2.3, -0.2), "heading": round(-PI / 2, 4), "seat_height": 0.6, "reach_height": 0.8},
        "door": {"xy": _polar(2.3, 135), "heading": _hd(_polar(2.3, 135), _polar(3.4, 135))},
    },
    "kitchen": {
        "camera_front": {"xy": (0.0, -2.5), "heading": round(PI, 4)},
        "centre": {"xy": (0.0, -1.3), "heading": 0.0},
        "table": {"xy": (-0.8, -0.3), "heading": round(PI, 4), "reach_height": 0.8},
        "chair_1": {"xy": (-1.75, 0.5), "heading": round(PI / 2, 4), "seat_height": 0.46, "reach_height": 0.8},
        "chair_2": {"xy": (0.15, 0.5), "heading": round(-PI / 2, 4), "seat_height": 0.46, "reach_height": 0.8},
        "stove": {"xy": (0.88, 1.52), "heading": _hd((0.88, 1.52), _polar(2.55, 60)), "reach_height": 0.85},
        "window": {"xy": (-0.68, 1.88), "heading": _hd((-0.68, 1.88), _polar(3.0, 110)), "reach_height": 1.2},
        "shelf": {"xy": (-2.05, -0.75), "heading": _hd((-2.05, -0.75), _polar(2.8, 195)), "reach_height": 1.45},
        "door": {"xy": (2.0, -0.75), "heading": _hd((2.0, -0.75), _polar(3.0, -20))},
    },
    "stairs": {
        "camera_front": {"xy": (0.0, -1.9), "heading": round(PI, 4)},
        "centre": {"xy": (0.0, -0.3), "heading": 0.0},
        "stairs_foot": {"xy": (1.4, -0.66), "heading": _hd((1.4, -0.66), _polar(2.6, 320)), "reach_height": 0.9},
        "door": {"xy": _polar(2.1, 200), "heading": _hd(_polar(2.1, 200), _polar(3.2, 200))},
        "bell": {"xy": _polar(2.0, 160), "heading": _hd(_polar(2.0, 160), _polar(2.85, 165)), "reach_height": 1.6},
        "rope": {"xy": _polar(1.45, 100), "heading": _hd(_polar(1.45, 100), _polar(2.45, 95)), "reach_height": 0.12},
    },
}
RADIUS = {"lamp_room": 3.4, "kitchen": 2.9, "stairs": 2.25}


# ================================================================ SetInfo and the channel system


class SetInfo:
    """A built set: marks, lights, camera radius, and keying for events and always-on life."""

    def __init__(self, name, lights, radius):
        self.name = name
        self.marks = MARKS[name]
        self.lights = lights
        self.radius = radius
        self.centre = (0.0, 0.0)
        self._chans = {}
        self._fps, self._total = 24, 1
        self._ambient_on = False
        self._dirty = set()
        self._events = {}  # event type -> function(set_info, at_seconds) that adds modifiers

    # ---- channels
    def chan(self, key, owner, path, rest, life=None):
        """Register an animatable property. life(t) is its always-on value (defaults to rest)."""
        self._chans[key] = {"owner": owner, "path": path, "rest": rest, "life": life, "mods": []}

    def mod(self, key, fn):
        """Add a change on top: fn(t, frame, value) -> value."""
        if key in self._chans:
            self._chans[key]["mods"].append(fn)
            self._dirty.add(key)

    def _write(self, keys):
        fps, total = self._fps, self._total
        for key in keys:
            c = self._chans[key]
            if not self._ambient_on and not c["mods"]:
                continue
            owner, path = c["owner"], c["path"]
            for f in range(1, total + 1):
                t = (f - 1) / fps
                v = c["life"](t) if (self._ambient_on and c["life"]) else c["rest"]
                for fn in c["mods"]:
                    v = fn(t, f, v)
                setattr(owner, path, v)
                owner.keyframe_insert(path, frame=f)

    # ---- the contract
    def key_event(self, event_type, at_seconds, fps, total_frames):
        """Key lightning, lamp_flicker, door_slam or wind_gust at `at_seconds` on the shot's clock."""
        if event_type not in EVENT_TYPES:
            raise ValueError(f"unknown event '{event_type}', expected one of {', '.join(EVENT_TYPES)}")
        self._fps, self._total = fps, int(total_frames)
        self._dirty = set()
        handler = self._events.get(event_type)
        if handler:
            handler(self, float(at_seconds))
        self._write(sorted(self._dirty))

    def ambient(self, fps, total_frames):
        """Key the always-on life: lamp flicker, the lens beam turning, clouds drifting, rain falling."""
        self._fps, self._total = fps, int(total_frames)
        self._ambient_on = True
        self._write(list(self._chans))


# ---------------------------------------------------------------- shared event and life shapes


def _wobble(t, seed=0.0):
    """A calm oil-flame flicker around 1."""
    return 1 + 0.045 * math.sin(t * 17 + seed) + 0.03 * math.sin(t * 29 + 2 * seed) + 0.02 * math.sin(t * 43 + seed)


def _flash(frame, at, fps):
    """Two quick lightning flashes (and a faint third), counted in frames so they never fall between frames."""
    k = frame - (int(round(at * fps)) + 1)
    return {0: 1.0, 1: 0.45, 2: 0.08, 3: 0.85, 4: 0.35, 5: 0.12, 6: 0.04, 8: 0.25, 9: 0.06}.get(k, 0.0)


def _flicker(t, at, length=1.4):
    """Multiplier for a lamp that gutters: dips, almost goes out, recovers."""
    u = t - at
    if u < 0 or u > length:
        return 1.0
    env = math.sin(PI * u / length)
    jitter = 0.5 + 0.5 * math.sin(u * 61) * math.sin(u * 23 + 1.3)
    out = math.exp(-((u - 0.45 * length) / 0.12) ** 2)  # the near-out moment
    return max(0.05, 1 - env * (0.55 * jitter + 0.4 * out))


def _sway(t, at, amp, period=1.7, decay=2.2, rise=0.35):
    """A damped swing set off by a gust or a slam at `at`."""
    u = t - at
    if u < 0:
        return 0.0
    grow = min(u / rise, 1.0) if rise > 0 else 1.0
    return amp * grow * math.exp(-u / decay) * math.sin(2 * PI * u / period)


# ================================================================ geometry helpers


def _obj(name, bm, mat, shadow=True, mats=None):
    me = bpy.data.meshes.new(name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    core.collection().objects.link(o)
    for m in (mats or [mat]):
        me.materials.append(m)
    if not shadow:
        o.visible_shadow = False
    return o


def _bm_sector(bm, r0, r1, a0, a1, z0, z1, steps=1):
    """A curved block between radii r0..r1, angles a0..a1 (radians), heights z0..z1."""
    rings = []
    for i in range(steps + 1):
        a = a0 + (a1 - a0) * i / steps
        c, s = math.cos(a), math.sin(a)
        rings.append([bm.verts.new((r * c, r * s, z)) for r, z in ((r0, z0), (r1, z0), (r1, z1), (r0, z1))])
    for p, q in zip(rings, rings[1:]):
        for j in range(4):
            bm.faces.new((p[j], p[(j + 1) % 4], q[(j + 1) % 4], q[j]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])


def _ring_wall(name, r0, r1, z0, z1, mat, openings=(), segs=96, shadow=True):
    """A round wall with holes. openings: [(centre_deg, half_width_m, z_bottom, z_top)]."""
    bm = bmesh.new()
    step = 2 * PI / segs
    for i in range(segs):
        a0, a1 = i * step, (i + 1) * step
        mid = (a0 + a1) / 2
        spans = [(z0, z1)]
        for deg, hw, oz0, oz1 in openings:
            half = hw / r0
            d = (mid - math.radians(deg) + PI) % (2 * PI) - PI
            if abs(d) < half:
                new = []
                for s0, s1 in spans:
                    if oz1 <= s0 or oz0 >= s1:
                        new.append((s0, s1))
                        continue
                    if oz0 > s0:
                        new.append((s0, oz0))
                    if oz1 < s1:
                        new.append((oz1, s1))
                spans = new
        for s0, s1 in spans:
            _bm_sector(bm, r0, r1, a0, a1, s0, s1)
    return _obj(name, bm, mat, shadow)


def _disc(name, r, z, thick, mat, segs=64):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r, radius2=r, depth=thick,
                          matrix=Matrix.Translation((0, 0, z - thick / 2)))
    return _obj(name, bm, mat)


def _bm_box(bm, size, loc, rz=0.0, rx=0.0):
    m = Matrix.Translation(loc) @ Matrix.Rotation(rz, 4, "Z") @ Matrix.Rotation(rx, 4, "X") @ Matrix.Diagonal(
        (*size, 1))
    bmesh.ops.create_cube(bm, size=1.0, matrix=m)


def _bm_cyl(bm, r, h, loc, segs=8, r2=None, rot=None):
    m = Matrix.Translation(loc) @ (rot if rot is not None else Matrix.Identity(4))
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r, radius2=r if r2 is None else r2, depth=h,
                          matrix=m)


def _torus(name, major, minor, loc, mat, rot=(0, 0, 0), segs=(48, 8), scale_z=1.0):
    bpy.ops.mesh.primitive_torus_add(major_radius=major, minor_radius=minor, major_segments=segs[0],
                                     minor_segments=segs[1], location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = (1, 1, scale_z)
    o.data.materials.append(mat)
    core.smooth(o)
    return o


def _group(name, loc, heading=0.0):
    e = core.empty(name, loc)
    e.rotation_euler = (0, 0, heading)
    return e


def _put(obj, parent):
    """Parent without keeping the world transform: obj's location is read in parent space."""
    obj.parent = parent
    return obj


def _aim(obj, target):
    d = Vector(target) - obj.location
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def _helix_curve(name, pts, depth, mat, res=3):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = depth
    cu.bevel_resolution = res
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for p, xyz in zip(sp.points, pts):
        p.co = (*xyz, 1)
    o = bpy.data.objects.new(name, cu)
    core.collection().objects.link(o)
    cu.materials.append(mat)
    return o


# ================================================================ shader helpers


def _sock(sockets, ident):
    for s in sockets:
        if s.identifier == ident:
            return s
    return sockets[ident]


def _feed(nt, socket, v):
    if v is None:
        return
    if isinstance(v, (int, float)):
        socket.default_value = v
    elif isinstance(v, tuple):
        socket.default_value = v if len(socket.default_value) == len(v) else (*v, 1)
    else:
        nt.links.new(v, socket)


def _math(nt, op, a=None, b=None, c=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    for i, v in enumerate((a, b, c)):
        _feed(nt, n.inputs[i], v)
    return n.outputs[0]


def _mix(nt, fac, a, b, blend="MIX"):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.blend_type = blend
    _feed(nt, _sock(n.inputs, "Factor_Float"), fac)
    _feed(nt, _sock(n.inputs, "A_Color"), a)
    _feed(nt, _sock(n.inputs, "B_Color"), b)
    return _sock(n.outputs, "Result_Color")


def _ramp(nt, fac, stops):
    n = nt.nodes.new("ShaderNodeValToRGB")
    els = n.color_ramp.elements
    while len(els) < len(stops):
        els.new(0.5)
    for e, (pos, col) in zip(els, stops):
        e.position = pos
        e.color = (*col, 1) if len(col) == 3 else col
    _feed(nt, n.inputs["Fac"], fac)
    return n.outputs["Color"]


def _scale_col(c, k):
    return tuple(min(1.0, x * k) for x in c)


def _stone(name, color, block=(0.5, 0.26), mortar=0.014, wall_r=None, bump=0.35, rough=0.93):
    """Stone in courses: core.material with bump, plus blocks (brick texture) and grime.

    wall_r: unwrap around a round wall of that radius (blocks follow the curve); None lays them out on the floor.
    """
    m = core.material(name, color, rough, bump=bump, bump_scale=7.0)
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    coord = nt.nodes.new("ShaderNodeTexCoord").outputs["Object"]
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(coord, sep.inputs[0])
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    if wall_r:
        ang = _math(nt, "ARCTAN2", sep.outputs["Y"], sep.outputs["X"])
        nt.links.new(_math(nt, "MULTIPLY", ang, wall_r), comb.inputs["X"])
        nt.links.new(sep.outputs["Z"], comb.inputs["Y"])
    else:
        nt.links.new(sep.outputs["X"], comb.inputs["X"])
        nt.links.new(sep.outputs["Y"], comb.inputs["Y"])
    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.5
    brick.inputs["Scale"].default_value = 1.0
    brick.inputs["Brick Width"].default_value = block[0]
    brick.inputs["Row Height"].default_value = block[1]
    brick.inputs["Mortar Size"].default_value = mortar
    brick.inputs["Mortar Smooth"].default_value = 0.4
    brick.inputs["Bias"].default_value = 0.0
    brick.inputs["Color1"].default_value = (*_scale_col(color, 1.18), 1)
    brick.inputs["Color2"].default_value = (*_scale_col(color, 0.78), 1)
    brick.inputs["Mortar"].default_value = (*_scale_col(color, 0.5), 1)
    nt.links.new(comb.outputs[0], brick.inputs["Vector"])
    grime = nt.nodes.new("ShaderNodeTexNoise")
    grime.inputs["Scale"].default_value = 1.6
    grime.inputs["Detail"].default_value = 6.0
    nt.links.new(coord, grime.inputs["Vector"])
    dirt = _ramp(nt, grime.outputs["Fac"], [(0.3, (0.62, 0.62, 0.62)), (0.7, (1.08, 1.08, 1.08))])
    nt.links.new(_mix(nt, 1.0, brick.outputs["Color"], dirt, "MULTIPLY"), bsdf.inputs["Base Color"])
    bump_node = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeBump")
    noise_link = bump_node.inputs["Height"].links[0]
    height = _math(nt, "SUBTRACT", noise_link.from_socket, _math(nt, "MULTIPLY", brick.outputs["Fac"], 1.6))
    nt.links.new(height, bump_node.inputs["Height"])
    return m


def _wood(name, color, planks=None, rough=0.62):
    """Wood grain from core.material(wood=True), grain running along X; planks=(length, width) adds board seams."""
    m = core.material(name, color, rough, wood=True)
    nt = m.node_tree
    mapping = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (0.05, 1.0, 1.0)
    if planks:
        bsdf = nt.nodes["Principled BSDF"]
        base = bsdf.inputs["Base Color"].links[0].from_socket
        coord = nt.nodes.new("ShaderNodeTexCoord").outputs["Object"]
        brick = nt.nodes.new("ShaderNodeTexBrick")
        brick.offset = 0.37
        brick.inputs["Scale"].default_value = 1.0
        brick.inputs["Brick Width"].default_value = planks[0]
        brick.inputs["Row Height"].default_value = planks[1]
        brick.inputs["Mortar Size"].default_value = 0.004
        brick.inputs["Color1"].default_value = (1, 1, 1, 1)
        brick.inputs["Color2"].default_value = (0.72, 0.68, 0.64, 1)
        brick.inputs["Mortar"].default_value = (0.1, 0.1, 0.1, 1)
        nt.links.new(coord, brick.inputs["Vector"])
        nt.links.new(_mix(nt, 1.0, base, brick.outputs["Color"], "MULTIPLY"), bsdf.inputs["Base Color"])
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.4
        nt.links.new(brick.outputs["Fac"], bmp.inputs["Height"])
        bmp.invert = True
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def _see_through(m):
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    m.use_backface_culling = False
    return m


def _glass(name, tint=(0.75, 0.82, 0.9), alpha=0.1, drops=False):
    """Window glass: mostly clear with a faint gloss; drops=True adds rain drops."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    clear.inputs["Color"].default_value = (*tint, 1)
    gloss = nt.nodes.new("ShaderNodeBsdfGlossy")
    gloss.inputs["Roughness"].default_value = 0.08
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.3
    fac = _math(nt, "MULTIPLY_ADD", lw.outputs["Fresnel"], 0.25, alpha)
    if drops:
        coord = nt.nodes.new("ShaderNodeTexCoord").outputs["Object"]
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.0, 1.0, 0.45)
        nt.links.new(coord, mp.inputs["Vector"])
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.inputs["Scale"].default_value = 38.0
        nt.links.new(mp.outputs[0], vor.inputs["Vector"])
        dots = _math(nt, "LESS_THAN", vor.outputs["Distance"], 0.16)
        fac = _math(nt, "MULTIPLY_ADD", dots, 0.15, fac)
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(fac, mix.inputs[0])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(gloss.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return _see_through(m)


def _glow(name, color, amount_socket_default=1.0, along=None, facing=True):
    """Additive glow (beams, rain): emission over transparent. Returns (material, Value node for its strength)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*color, 1)
    amount = nt.nodes.new("ShaderNodeValue")
    amount.outputs[0].default_value = amount_socket_default
    strength = amount.outputs[0]
    if along:  # fade along local Z over `along` metres (a beam fading out)
        coord = nt.nodes.new("ShaderNodeTexCoord").outputs["Object"]
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(coord, sep.inputs[0])
        u = _math(nt, "DIVIDE", _math(nt, "ADD", sep.outputs["Z"], along / 2), along)
        fade = _math(nt, "POWER", _math(nt, "SUBTRACT", 1.0, u, clamp=True), 2.5)
        strength = _math(nt, "MULTIPLY", strength, fade)
    if facing:
        lw = nt.nodes.new("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.5
        soft = _math(nt, "POWER", _math(nt, "SUBTRACT", 1.0, lw.outputs["Facing"], clamp=True), 2.0)
        strength = _math(nt, "MULTIPLY", strength, soft)
    nt.links.new(strength, em.inputs["Strength"])
    add = nt.nodes.new("ShaderNodeAddShader")
    nt.links.new(clear.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])
    return _see_through(m), amount


def _rain_material(name, density=0.66, brightness=0.5):
    """Falling rain streaks (additive). Returns (material, falling-offset socket, strength socket)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (0.62, 0.68, 0.78, 1)
    coord = nt.nodes.new("ShaderNodeTexCoord").outputs["Object"]
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (150.0, 150.0, 0.9)
    mp.inputs["Rotation"].default_value = (0.0, 0.12, 0.0)
    nt.links.new(coord, mp.inputs["Vector"])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 1.0
    nz.inputs["Detail"].default_value = 1.0
    nt.links.new(mp.outputs[0], nz.inputs["Vector"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = density
    mr.inputs["From Max"].default_value = density + 0.1
    nt.links.new(nz.outputs["Fac"], mr.inputs["Value"])
    amount = nt.nodes.new("ShaderNodeValue")
    amount.outputs[0].default_value = brightness
    nt.links.new(_math(nt, "MULTIPLY", mr.outputs["Result"], amount.outputs[0]), em.inputs["Strength"])
    add = nt.nodes.new("ShaderNodeAddShader")
    nt.links.new(clear.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])
    return _see_through(m), mp.inputs["Location"], amount.outputs[0]


def _storm_world():
    """Night storm: drifting clouds over a dark sea with a pale horizon. Returns sockets to animate."""
    w = bpy.data.worlds.new("storm")
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes["Background"]
    gen = nt.nodes.new("ShaderNodeTexCoord").outputs["Generated"]
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(gen, sep.inputs[0])
    elev = sep.outputs["Z"]
    drift = nt.nodes.new("ShaderNodeMapping")
    drift.inputs["Scale"].default_value = (1.0, 1.0, 2.6)
    nt.links.new(gen, drift.inputs["Vector"])
    cloud = nt.nodes.new("ShaderNodeTexNoise")
    cloud.inputs["Scale"].default_value = 2.4
    cloud.inputs["Detail"].default_value = 7.0
    cloud.inputs["Roughness"].default_value = 0.6
    nt.links.new(drift.outputs[0], cloud.inputs["Vector"])
    sky = _ramp(nt, cloud.outputs["Fac"], [(0.36, (0.008, 0.010, 0.016)), (0.72, (0.075, 0.085, 0.10))])
    horizon = _math(nt, "POWER", _math(nt, "SUBTRACT", 1.0, _math(nt, "ABSOLUTE", elev)), 14.0)
    sky = _mix(nt, _math(nt, "MULTIPLY", horizon, 0.6), sky, (0.11, 0.125, 0.15), "ADD")
    flash = nt.nodes.new("ShaderNodeValue")
    flash.outputs[0].default_value = 0.0
    lit = _ramp(nt, cloud.outputs["Fac"], [(0.3, (0.05, 0.06, 0.08)), (0.75, (1.4, 1.5, 1.8))])
    sky = _mix(nt, flash.outputs[0], sky, lit, "ADD")
    seamap = nt.nodes.new("ShaderNodeMapping")
    seamap.inputs["Scale"].default_value = (9.0, 9.0, 60.0)
    nt.links.new(gen, seamap.inputs["Vector"])
    waves = nt.nodes.new("ShaderNodeTexNoise")
    waves.inputs["Scale"].default_value = 1.0
    waves.inputs["Detail"].default_value = 4.0
    nt.links.new(seamap.outputs[0], waves.inputs["Vector"])
    sea = _ramp(nt, waves.outputs["Fac"], [(0.45, (0.003, 0.004, 0.006)), (0.75, (0.03, 0.036, 0.045))])
    sea = _mix(nt, _math(nt, "MULTIPLY", flash.outputs[0], 0.25), sea, (0.4, 0.45, 0.55), "ADD")
    mask = nt.nodes.new("ShaderNodeMapRange")
    mask.inputs["From Min"].default_value = -0.004
    mask.inputs["From Max"].default_value = 0.01
    nt.links.new(elev, mask.inputs["Value"])
    nt.links.new(_mix(nt, mask.outputs["Result"], sea, sky), bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 1.0
    bpy.context.scene.world = w
    return {"flash": flash.outputs[0], "drift": drift.inputs["Location"]}


# ================================================================ shared props


def _mats():
    return {
        "iron": core.material("iron", (0.05, 0.05, 0.055), 0.45, metal=0.85, bump=0.08, bump_scale=40),
        "brass": core.material("brass", (0.78, 0.55, 0.24), 0.28, metal=1.0),
        "wood": _wood("wood", (0.34, 0.2, 0.1)),
        "wood_dark": _wood("wood_dark", (0.2, 0.11, 0.06)),
        "leather": core.material("leather", (0.22, 0.06, 0.035), 0.55, bump=0.1, bump_scale=90),
        "paper": core.material("paper", (0.78, 0.72, 0.58), 0.8),
        "flame": core.material("flame", (1, 0.7, 0.3), 1.0, emission=(1.0, 0.62, 0.24), strength=40),
        "chimney": _glass("chimney_glass", (0.95, 0.9, 0.8), 0.08),
        "rope": core.material("rope", (0.5, 0.38, 0.22), 0.9, bump=0.6, bump_scale=110),
    }


def _oil_lamp(name, loc, M, parent=None, shade=False):
    """A brass oil lamp with a glass chimney and a flame. Returns (root, flame object, flame world position)."""
    root = _group(name, loc)
    if parent:
        _put(root, parent)
    _put(core.box(name + "_foot", (0.075, 0.075, 0.025), (0, 0, 0.0125), M["brass"], kind="cylinder"), root)
    _put(core.blob(name + "_fount", (0.07, 0.07, 0.055), (0, 0, 0.07), M["brass"], subdiv=0, segments=24), root)
    _put(core.box(name + "_collar", (0.03, 0.03, 0.03), (0, 0, 0.13), M["brass"], kind="cylinder", segments=16), root)
    ch = _put(core.blob(name + "_chimney", (0.035, 0.035, 0.1), (0, 0, 0.23), M["chimney"], subdiv=0,
                        segments=20), root)
    ch.visible_shadow = False
    fl = _put(core.blob(name + "_flame", (0.011, 0.011, 0.03), (0, 0, 0.2), M["flame"], subdiv=0, segments=12), root)
    fl.visible_shadow = False
    if shade:
        bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.2, radius2=0.06, depth=0.12, location=(0, 0, 0.3),
                                        end_fill_type="NOTHING")
        s = bpy.context.active_object
        s.name = name + "_shade"
        s.data.materials.append(core.material(name + "_shade_mat", (0.75, 0.68, 0.5), 0.6, emission=(1, 0.6, 0.3),
                                              strength=0.4))
        _put(s, root)
    return root, fl


def _lamp_life(info, key, light, base, seed=0.0, flame=None):
    info.chan(key, light.data, "energy", base, lambda t: base * _wobble(t, seed))
    if flame is not None:
        rest = tuple(flame.scale)
        info.chan(key + "_flame", flame, "scale", rest,
                  lambda t: (rest[0], rest[1], rest[2] * (0.92 + 0.08 * _wobble(t * 1.3, seed + 1))))


def _flicker_event(info, key):
    def handler(_, at):
        info.mod(key, lambda t, f, v: v * _flicker(t, at))
        info.mod(key + "_flame", lambda t, f, v: (v[0], v[1], v[2] * (0.35 + 0.65 * _flicker(t, at))))
    return handler


def _door(name, centre_deg, r, width, height, mat, studs=None, hinge_side=-1):
    """A door in a round wall, hinged on one side. Returns (hinge empty, closed z-rotation, open sign)."""
    a = math.radians(centre_deg)
    half = width / 2 / r
    ha = a + hinge_side * half
    hinge = core.empty(name + "_hinge", (r * math.cos(ha), r * math.sin(ha), 0))
    rz = a + PI / 2 if hinge_side < 0 else a - PI / 2
    hinge.rotation_euler = (0, 0, rz)
    bm = bmesh.new()
    boards = 5
    for i in range(boards):
        w = width / boards
        _bm_box(bm, (w - 0.006, 0.06, height), (w * (i + 0.5), 0, height / 2))
    d = _obj(name, bm, mat)
    _put(d, hinge)
    if studs is not None:
        bm = bmesh.new()
        for z in (0.35, height - 0.35):
            _bm_box(bm, (width * 0.9, 0.075, 0.07), (width * 0.48, 0, z))
        _bm_cyl(bm, 0.05, 0.02, (width * 0.82, -0.05, 1.0), 16, rot=Matrix.Rotation(PI / 2, 4, "X"))
        _put(_obj(name + "_iron", bm, studs), hinge)
    # opening into the room: the free edge swings towards the centre
    sign = 1 if hinge_side < 0 else -1
    return hinge, rz, sign


def _door_events(info, key, rz, sign, ajar=0.5):
    def slam(_, at):
        wide = ajar * 1.3

        def fn(t, f, v):
            u = t - at
            if u < -0.7:  # ajar until the gust takes it
                ang = ajar
            elif u < 0:  # pulled wider
                ang = ajar + (wide - ajar) * core.ease((u + 0.7) / 0.7)
            elif u < 0.13:  # slams, speeding up
                ang = wide * (1 - (u / 0.13) ** 2)
            else:  # a small bounce off the frame
                ang = 0.06 * math.exp(-(u - 0.13) / 0.1) * abs(math.sin((u - 0.13) * 30))
            return (v[0], v[1], v[2] + sign * ang)
        info.mod(key, fn)

    def rattle(_, at):
        info.mod(key, lambda t, f, v: (v[0], v[1], v[2] + sign * abs(_sway(t, at, 0.035, period=0.25, decay=0.5,
                                                                             rise=0.05))))
    return slam, rattle


def _swing_chan(info, key, pivot, axis_index=0, life_amp=0.015, life_period=4.3):
    rest = tuple(pivot.rotation_euler)

    def life(t):
        v = list(rest)
        v[axis_index] += life_amp * math.sin(2 * PI * t / life_period)
        return tuple(v)
    info.chan(key, pivot, "rotation_euler", rest, life)


def _swing_mod(info, key, at, amp, axis_index=0, period=1.7, decay=2.2, rise=0.35):
    def fn(t, f, v):
        v = list(v)
        v[axis_index] += _sway(t, at, amp, period, decay, rise)
        return tuple(v)
    info.mod(key, fn)


def _common_storm(info, world, rain_loc, rain_amt, rain_speed=7.0):
    """Clouds drift, rain falls; lightning flashes the sky; gusts thicken the rain."""
    info.chan("clouds", world["drift"], "default_value", (0.0, 0.0, 0.0), lambda t: (0.018 * t, 0.006 * t, 0.0))
    info.chan("sky_flash", world["flash"], "default_value", 0.0)
    if rain_loc is not None:
        info.chan("rain_fall", rain_loc, "default_value", (0.0, 0.0, 0.0), lambda t: (0.3 * t, 0.0, rain_speed * t))
        base = rain_amt.default_value
        info.chan("rain_amount", rain_amt, "default_value", base, lambda t: base * (1 + 0.15 * math.sin(t * 0.9)))


def _storm_events(info, storm_keys):
    """Lightning: the sky flashes and the cold storm lights spike."""
    def lightning(_, at):
        fps = info._fps
        info.mod("sky_flash", lambda t, f, v: v + _flash(f, at, fps))
        for key, peak in storm_keys:
            info.mod(key, lambda t, f, v, p=peak: v + p * _flash(f, at, fps))
    return lightning


# ================================================================ the lamp room


def _build_lamp_room():
    R = LR["R"]
    lx, ly = LR["lens"]
    M = _mats()
    stone = _stone("whitewash", (0.42, 0.40, 0.36), block=(0.62, 0.3), wall_r=R, bump=0.3)
    floor_mat = _wood("floorboards", (0.24, 0.14, 0.075), planks=(1.6, 0.16))
    iron = M["iron"]
    paint = core.material("painted_iron", (0.06, 0.085, 0.08), 0.5, metal=0.6, bump=0.05)
    world = _storm_world()
    door_deg = LR["door"]
    door_hw = 0.42

    # the room shell
    _disc("floor", R + 0.35, 0.0, 0.1, floor_mat, segs=96)
    _ring_wall("parapet", R, R + 0.3, 0.0, 1.0, stone, [(door_deg, door_hw, -1, 1.95)])
    _ring_wall("sill", R - 0.07, R + 0.35, 1.0, 1.06, M["wood_dark"], [(door_deg, door_hw, -1, 1.95)])
    _ring_wall("glazing", R + 0.12, R + 0.13, 1.06, 3.0, _glass("window_glass", alpha=0.07, drops=True),
               [(door_deg, door_hw, -1, 1.95)], segs=64, shadow=False)
    _ring_wall("cornice", R - 0.05, R + 0.35, 3.0, 3.3, paint, segs=96)
    bm = bmesh.new()
    for k in range(16):
        a = math.radians(11.25 + 22.5 * k)
        _bm_box(bm, (0.06, 0.1, 1.95), (R * 1.035 * math.cos(a), R * 1.035 * math.sin(a), 2.03), rz=a + PI / 2)
    _bm_sector(bm, R + 0.06, R + 0.16, 0, 2 * PI, 1.98, 2.04, steps=64)
    # door frame posts
    for side in (-1, 1):
        a = math.radians(door_deg) + side * door_hw / R
        _bm_box(bm, (0.08, 0.14, 1.95), (R * 1.03 * math.cos(a), R * 1.03 * math.sin(a), 0.975), rz=a + PI / 2)
    _obj("mullions", bm, paint)
    bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=R + 0.35, radius2=0.35, depth=1.25, location=(0, 0, 3.92),
                                    end_fill_type="NOTHING")
    dome = bpy.context.active_object
    dome.name = "dome"
    dome.data.materials.append(paint)
    core.smooth(dome)
    _disc("dome_top", 0.4, 4.6, 0.05, paint, segs=24)

    # outside: gallery rail, rain, the sweeping beams
    bm = bmesh.new()
    for k in range(40):
        a = 2 * PI * k / 40
        _bm_cyl(bm, 0.018, 1.2, (4.35 * math.cos(a), 4.35 * math.sin(a), 0.55), 6)
    _bm_sector(bm, 4.32, 4.38, 0, 2 * PI, 1.12, 1.17, steps=96)
    _obj("gallery_rail", bm, iron)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=False, segments=48, radius1=5.4, radius2=5.4, depth=12,
                          matrix=Matrix.Translation((0, 0, 1.5)))
    rain_mat, rain_loc, rain_amt = _rain_material("rain", density=0.7, brightness=0.3)
    _obj("rain", bm, rain_mat, shadow=False)

    # the great lens on its pedestal
    lens_z = 1.72
    _put(core.box("pedestal", (0.42, 0.42, 0.72), (0, 0, 0.36), paint, kind="cylinder", segments=32),
         _group("lens_base", (lx, ly, 0)))
    base = bpy.data.objects["lens_base"]
    _put(core.box("pedestal_foot", (0.55, 0.55, 0.1), (0, 0, 0.05), paint, kind="cylinder", segments=32), base)
    _put(_torus("pedestal_ring", 0.43, 0.025, (0, 0, 0.72), M["brass"], segs=(48, 8)), base)
    prism = core.material("prism", (0.55, 0.38, 0.16), 0.06, emission=(1.0, 0.55, 0.2), strength=1.0)
    pn = prism.node_tree
    lw = pn.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.35
    pn.links.new(_math(pn, "MULTIPLY_ADD", lw.outputs["Fresnel"], 2.2, 0.25), pn.nodes["Principled BSDF"].inputs[
        "Emission Strength"])
    rings = [(0.86, 0.43), (0.97, 0.49), (1.08, 0.54), (1.19, 0.58), (1.3, 0.61),
             (2.12, 0.61), (2.23, 0.58), (2.34, 0.54), (2.45, 0.49), (2.56, 0.43), (2.66, 0.36), (2.75, 0.28)]
    for i, (z, r) in enumerate(rings):
        o = _torus(f"prism{i}", r, 0.06, (0, 0, z), prism, segs=(40, 8), scale_z=0.85)
        o.visible_shadow = False
        _put(o, base)
    for i, (z, r) in enumerate(((0.8, 0.46), (1.37, 0.64), (2.06, 0.64), (2.8, 0.25))):
        _put(_torus(f"lens_band{i}", r, 0.025, (0, 0, z), M["brass"], segs=(48, 8)), base)
    rotor = _group("lens_rotor", (lx, ly, lens_z))
    drum_mat = core.material("bullseye", (0.55, 0.38, 0.16), 0.05, emission=(1.0, 0.58, 0.24), strength=1.0)
    dn = drum_mat.node_tree
    sep = dn.nodes.new("ShaderNodeSeparateXYZ")
    dn.links.new(dn.nodes.new("ShaderNodeTexCoord").outputs["Object"], sep.inputs[0])
    ang = _math(dn, "ARCTAN2", sep.outputs["Y"], sep.outputs["X"])
    u = _math(dn, "SUBTRACT", _math(dn, "FRACT", _math(dn, "MULTIPLY_ADD", ang, 4 / (2 * PI), 0.5)), 0.5)
    comb = dn.nodes.new("ShaderNodeCombineXYZ")
    dn.links.new(_math(dn, "MULTIPLY", u, 0.97), comb.inputs["X"])
    dn.links.new(_math(dn, "MULTIPLY", sep.outputs["Z"], 0.62), comb.inputs["Y"])
    vm = dn.nodes.new("ShaderNodeVectorMath")
    vm.operation = "LENGTH"
    dn.links.new(comb.outputs[0], vm.inputs[0])
    d = vm.outputs["Value"]
    ringsig = _math(dn, "MULTIPLY_ADD", _math(dn, "SINE", _math(dn, "MULTIPLY", d, 75.0)), 0.5, 0.5)
    core_glow = _math(dn, "EXPONENT", _math(dn, "MULTIPLY", d, -9.0))
    strength = _math(dn, "ADD", _math(dn, "MULTIPLY_ADD", ringsig, 0.9, 0.35), _math(dn, "MULTIPLY", core_glow, 9.0))
    dn.links.new(strength, dn.nodes["Principled BSDF"].inputs["Emission Strength"])
    drum = _put(core.box("lens_drum", (0.62, 0.62, 0.62), (0, 0, 0), drum_mat, kind="cylinder", segments=48), rotor)
    drum.visible_shadow = False
    bm = bmesh.new()
    for k in range(8):
        a = 2 * PI * k / 8 + PI / 8
        _bm_box(bm, (0.025, 0.04, 0.68), (0.645 * math.cos(a), 0.645 * math.sin(a), 0), rz=a)
    _put(_obj("lens_frame", bm, M["brass"]), rotor)
    _put(core.blob("lens_cap", (0.3, 0.3, 0.14), (0, 0, 2.82), M["brass"], subdiv=0, segments=32), base)
    _put(core.box("vent_pipe", (0.07, 0.07, 1.4), (0, 0, 3.5), M["brass"], kind="cylinder", segments=16), base)
    # beams: two lights that turn with the lens, and four soft cones seen out of the windows
    beams = {}
    beam_mat, beam_amt = _glow("beam_glow", (1.0, 0.82, 0.55), 0.1, along=36.0)
    for k in range(4):
        phi = PI / 2 * k
        bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.3, radius2=3.2, depth=36.0, end_fill_type="NOTHING")
        c = bpy.context.active_object
        c.name = f"beam_cone{k}"
        c.data.materials.append(beam_mat)
        c.visible_shadow = False
        c.rotation_euler = (0, PI / 2, phi)
        c.location = (math.cos(phi) * (4.9 + 18.0), math.sin(phi) * (4.9 + 18.0), 0)  # starts outside the glass
        _put(c, rotor)
    for k, nm in enumerate(("beam_a", "beam_b")):
        phi = PI * k
        lt = core.light("SPOT", nm, (0, 0, 0), 450, (1.0, 0.78, 0.5), 0.3)
        lt.data.spot_size = math.radians(30)
        lt.data.spot_blend = 0.6
        lt.rotation_euler = Vector((math.cos(phi), math.sin(phi), -0.22)).to_track_quat("-Z", "Y").to_euler()
        _put(lt, rotor)
        beams[nm] = lt
    burner = _put(core.blob("burner", (0.08, 0.08, 0.12), (0, 0, 0), M["flame"], subdiv=0, segments=16), rotor)
    burner.visible_shadow = False

    # the iron guard rail around the lens
    bm = bmesh.new()
    for k in range(14):
        a = 2 * PI * k / 14
        _bm_cyl(bm, 0.016, 0.95, (0.98 * math.cos(a), 0.98 * math.sin(a), 0.475), 6)
    _bm_sector(bm, 0.965, 0.995, 0, 2 * PI, 0.93, 0.97, steps=48)
    _bm_sector(bm, 0.97, 0.99, 0, 2 * PI, 0.5, 0.52, steps=48)
    _obj("lens_rail", bm, iron).location = (lx, ly, 0)

    # the keeper's desk with the logbook, an oil lamp and a stool
    dx, dy = LR["desk"]
    desk = _group("desk", (dx, dy, 0), PI / 2)  # local -Y faces +X (the room); width along local X
    W = M["wood"]
    _put(core.box("desk_top", (1.15, 0.6, 0.045), (0, 0, 0.76), W), desk)
    for sx in (-0.53, 0.53):
        for sy in (-0.25, 0.25):
            _put(core.box("desk_leg", (0.055, 0.055, 0.74), (sx, sy, 0.37), W), desk)
    _put(core.box("drawer", (0.5, 0.04, 0.12), (0.25, -0.29, 0.66), M["wood_dark"]), desk)
    _put(core.box("drawer_knob", (0.02, 0.02, 0.02), (0.25, -0.32, 0.66), M["brass"], kind="cylinder"), desk)
    _put(core.box("logbook_cover", (0.46, 0.33, 0.012), (0.05, -0.03, 0.789), M["leather"]), desk)
    for side in (-1, 1):
        pg = _put(core.box("logbook_page", (0.215, 0.31, 0.016), (0.05 + side * 0.112, -0.03, 0.8), M["paper"],
                           rot=(0, side * 0.05, 0)), desk)
    _put(core.box("ink", (0.03, 0.03, 0.05), (0.38, 0.1, 0.81), core.material("ink_glass", (0.02, 0.03, 0.05),
                                                                          0.1), kind="cylinder"), desk)
    _put(core.box("pen", (0.004, 0.004, 0.16), (0.33, -0.1, 0.795), M["wood_dark"], rot=(PI / 2, 0, 0.5),
                  kind="cylinder"), desk)
    lamp_root, flame = _oil_lamp("desk_lamp", (-0.42, 0.08, 0.782), M, parent=desk)
    stool = _group("stool", (-2.3, dy, 0))
    _put(core.box("stool_seat", (0.18, 0.18, 0.04), (0, 0, 0.58), W, kind="cylinder", segments=24), stool)
    for k in range(3):
        a = 2 * PI * k / 3
        _put(core.box("stool_leg", (0.022, 0.022, 0.6), (0.12 * math.cos(a), 0.12 * math.sin(a), 0.29), W,
                      rot=(0.12 * math.sin(a), -0.12 * math.cos(a), 0), kind="cylinder", segments=8), stool)
    # an oil can and a rag by the lens, a coat on a hook by the door: small clues of the keeper's work
    _put(core.box("oil_can", (0.09, 0.09, 0.22), (0.75, -0.55, 0.11), M["brass"], kind="cylinder", segments=20),
         base)
    _put(core.box("oil_spout", (0.01, 0.01, 0.2), (0.75, -0.45, 0.25), M["brass"], rot=(0.9, 0, 0), kind="cylinder"),
         base)

    # a storm lantern hanging from the dome over the desk
    hook = (-2.5, 0.75, 3.55)
    pivot = core.empty("lantern_pivot", hook)
    chain_len = 1.25
    _put(core.box("lantern_chain", (0.008, 0.008, chain_len), (0, 0, -chain_len / 2), iron, kind="cylinder",
                  segments=6), pivot)
    lan = _group("lantern", (0, 0, -chain_len))
    _put(lan, pivot)
    _put(core.box("lantern_top", (0.1, 0.1, 0.06), (0, 0, -0.05), iron, kind="cylinder", segments=16), lan)
    _put(core.box("lantern_base", (0.1, 0.1, 0.05), (0, 0, -0.33), iron, kind="cylinder", segments=16), lan)
    lg = _put(core.blob("lantern_glass", (0.075, 0.075, 0.12), (0, 0, -0.19), _glass("lantern_glass_mat",
                                                                                       (1, 0.9, 0.7), 0.15),
                        subdiv=0, segments=20), lan)
    lg.visible_shadow = False
    lfl = _put(core.blob("lantern_flame", (0.012, 0.012, 0.03), (0, 0, -0.2), M["flame"], subdiv=0, segments=10), lan)
    lfl.visible_shadow = False
    lantern_light = _put(core.light("POINT", "lantern", (0, 0, -0.2), 14, (1.0, 0.62, 0.3), 0.05), lan)
    lantern_light.data.use_shadow = False

    # the iron door to the gallery
    hinge, door_rz, door_sign = _door("gallery_door", door_deg, R + 0.15, 0.8, 1.93, paint, studs=iron)

    # lights
    bpy.context.view_layer.update()
    flame_pos = flame.matrix_world.translation.copy()
    lights = {
        "lamp": core.light("POINT", "lamp", (flame_pos.x + 0.0, flame_pos.y, flame_pos.z + 0.03), 70,
                           (1.0, 0.6, 0.28), 0.04),
        "lens": core.light("POINT", "lens", (lx, ly, lens_z), 60, (1.0, 0.62, 0.3), 0.45),
        "storm": core.light("SUN", "storm", (0, 0, 6), 0.06, (0.62, 0.72, 0.95), 0.03),
        "fill": core.light("AREA", "fill", (0.4, -2.7, 2.9), 14, (0.68, 0.78, 1.0), 3.0),
        "lantern": lantern_light,
        **beams,
    }
    lights["storm"].rotation_euler = Vector((-0.55, -0.35, -0.6)).to_track_quat("-Z", "Y").to_euler()
    _aim(lights["fill"], (0, 0.3, 1.0))
    lights["fill"].data.shape = "DISK"

    info = SetInfo("lamp_room", lights, RADIUS["lamp_room"])
    info.centre = (0.0, 0.0)
    # always-on life
    _lamp_life(info, "lamp", lights["lamp"], 70, 0.0, flame)
    _lamp_life(info, "lantern", lantern_light, 14, 2.0, lfl)
    info.chan("lens_turn", rotor, "rotation_euler", (0.0, 0.0, 0.0), lambda t: (0.0, 0.0, 2 * PI * t / 18.0))
    info.chan("lens_glow", lights["lens"].data, "energy", 60, lambda t: 60 * (1 + 0.02 * math.sin(t * 7)))
    info.chan("storm", lights["storm"].data, "energy", 0.06)
    info.chan("fill", lights["fill"].data, "energy", 14)
    _swing_chan(info, "lantern_swing", pivot, 0, life_amp=0.012)
    info.chan("door", hinge, "rotation_euler", (0.0, 0.0, door_rz))
    _common_storm(info, world, rain_loc, rain_amt)

    lightning = _storm_events(info, [("storm", 9.0), ("fill", 220.0)])
    slam, rattle = _door_events(info, "door", door_rz, door_sign, ajar=0.55)

    def door_slam(_, at):
        slam(_, at)
        _swing_mod(info, "lantern_swing", at + 0.13, 0.05, 0, period=1.1, decay=0.9, rise=0.02)
        info.mod("lamp", lambda t, f, v: v * (1 - 0.35 * max(0.0, 1 - abs(t - at - 0.15) / 0.2)))
        info.mod("lantern", lambda t, f, v: v * (1 - 0.4 * max(0.0, 1 - abs(t - at - 0.15) / 0.2)))

    def wind_gust(_, at):
        _swing_mod(info, "lantern_swing", at, 0.16, 0, period=1.9, decay=2.4)
        _swing_mod(info, "lantern_swing", at + 0.25, 0.08, 1, period=2.3, decay=2.0)
        info.mod("lamp", lambda t, f, v: v * (1 - 0.3 * max(0.0, math.sin(PI * min(max((t - at) / 1.2, 0), 1)))))
        info.mod("rain_amount", lambda t, f, v: v * (1 + 1.5 * math.exp(-((t - at - 0.6) / 0.8) ** 2)))
        rattle(_, at)

    info._events = {"lightning": lightning, "lamp_flicker": _flicker_event(info, "lamp"),
                    "door_slam": door_slam, "wind_gust": wind_gust}
    return info


# ================================================================ the kitchen


def _build_kitchen():
    R, H = KI["R"], KI["H"]
    M = _mats()
    world = _storm_world()
    stone = _stone("kitchen_stone", (0.36, 0.33, 0.29), block=(0.55, 0.27), wall_r=R, bump=0.45)
    flags = _stone("flagstones", (0.27, 0.25, 0.23), block=(0.62, 0.46), mortar=0.02, bump=0.3)
    W, WD = M["wood"], M["wood_dark"]
    iron = M["iron"]
    win_deg, win_hw, win_z = KI["window"], 0.38, (0.95, 1.72)
    door_deg, door_hw = KI["door"], 0.48

    _disc("floor", R + 0.5, 0.0, 0.1, flags, segs=96)
    _ring_wall("walls", R, R + 0.5, 0.0, H, stone, [(win_deg, win_hw, *win_z), (door_deg, door_hw, -1, 2.04)])
    ceil_mat = _wood("ceiling_boards", (0.2, 0.12, 0.07), planks=(2.4, 0.18))
    _disc("ceiling", R + 0.5, H + 0.05, 0.1, ceil_mat, segs=96)
    bm = bmesh.new()
    for y in (-1.6, -0.5, 0.6, 1.7):
        half = math.sqrt(max(R ** 2 - y ** 2, 0.1)) + 0.1
        _bm_box(bm, (2 * half, 0.16, 0.2), (0, y, H - 0.1))
    _obj("beams", bm, WD)

    # the window: deep stone reveal, wooden frame, rainy glass, rain beyond
    wa = math.radians(win_deg)
    wc = Vector((math.cos(wa), math.sin(wa), 0))
    win = _group("window", (wc.x * (R + 0.25), wc.y * (R + 0.25), 0), win_deg * PI / 180 - PI / 2)  # local +Y out
    ww, wz0, wz1 = 2 * win_hw, *win_z
    bm = bmesh.new()
    for x in (-ww / 2 + 0.03, 0, ww / 2 - 0.03):
        _bm_box(bm, (0.05, 0.06, wz1 - wz0), (x, 0, (wz0 + wz1) / 2))
    for z in (wz0 + 0.03, (wz0 + wz1) / 2, wz1 - 0.03):
        _bm_box(bm, (ww, 0.06, 0.05), (0, 0, z))
    _put(_obj("window_frame", bm, WD), win)
    bm = bmesh.new()
    _bm_box(bm, (ww - 0.02, 0.004, wz1 - wz0 - 0.02), (0, 0.0, (wz0 + wz1) / 2))
    _put(_obj("window_pane", bm, _glass("kitchen_glass", alpha=0.08, drops=True), shadow=False), win)
    _put(core.box("window_sill", (ww + 0.2, 0.32, 0.05), (0, -0.33, wz0 - 0.025), WD), win)
    rain_mat, rain_loc, rain_amt = _rain_material("rain", density=0.64, brightness=0.6)
    bm = bmesh.new()
    _bm_box(bm, (3.0, 0.01, 4.0), (0, 1.3, 1.3))
    _put(_obj("rain", bm, rain_mat, shadow=False), win)
    # a candle stub and a small brass bell on the sill: a clue's place
    _put(core.box("sill_candle", (0.025, 0.025, 0.08), (0.18, -0.35, wz0 + 0.04), M["paper"], kind="cylinder",
                  segments=12), win)

    # the stove: iron, warm glow through the grate, a kettle, a pipe into the wall
    sx, sy = KI["stove"]
    stove = _group("stove", (sx, sy, 0), _hd((sx, sy), (0, 0)))
    _put(core.box("stove_body", (0.8, 0.58, 0.6), (0, 0, 0.5), iron), stove)
    _put(core.box("stove_top", (0.88, 0.64, 0.04), (0, 0, 0.82), iron), stove)
    for kx in (-0.36, 0.36):
        for ky in (-0.25, 0.25):
            _put(core.box("stove_leg", (0.05, 0.05, 0.2), (kx, ky, 0.1), iron), stove)
    for kx in (-0.2, 0.2):
        _put(core.box("hob_lid", (0.13, 0.13, 0.015), (kx, -0.05, 0.845), iron, kind="cylinder", segments=24), stove)
    fire = core.material("fire_glow", (0.3, 0.08, 0.02), 0.8, emission=(1.0, 0.36, 0.08), strength=9.0)
    _put(core.box("firebox", (0.34, 0.01, 0.2), (-0.12, -0.295, 0.5), fire), stove)
    bm = bmesh.new()
    for k in range(5):
        _bm_box(bm, (0.02, 0.02, 0.22), (-0.26 + k * 0.07, -0.305, 0.5))
    _bm_box(bm, (0.38, 0.02, 0.025), (-0.12, -0.305, 0.61))
    _bm_box(bm, (0.38, 0.02, 0.025), (-0.12, -0.305, 0.39))
    _put(_obj("grate", bm, iron), stove)
    _put(core.box("oven_door", (0.26, 0.02, 0.3), (0.22, -0.3, 0.5), iron), stove)
    _put(core.box("oven_handle", (0.16, 0.025, 0.02), (0.22, -0.325, 0.62), M["brass"]), stove)
    _put(core.box("stove_pipe", (0.07, 0.07, 1.35), (0.2, 0.15, 1.5), iron, kind="cylinder", segments=16), stove)
    _put(core.box("stove_pipe_elbow", (0.07, 0.07, 0.5), (0.2, 0.4, 2.15), iron, rot=(PI / 2, 0, 0), kind="cylinder",
                  segments=16), stove)
    _put(core.blob("kettle", (0.12, 0.12, 0.1), (-0.2, -0.05, 0.94), core.material("copper", (0.7, 0.35, 0.18), 0.3,
                                                                                 metal=1.0), subdiv=0), stove)
    _put(core.box("kettle_spout", (0.015, 0.015, 0.13), (-0.31, -0.05, 0.97), iron, rot=(0, -0.9, 0),
                  kind="cylinder"), stove)
    _put(_torus("kettle_handle", 0.07, 0.008, (-0.2, -0.05, 1.04), iron, rot=(PI / 2, 0, 0), segs=(16, 6)), stove)
    logs = core.material("logs", (0.32, 0.22, 0.14), 0.9, bump=0.4, bump_scale=30)
    for k, (lx, lz) in enumerate(((0.62, 0.06), (0.74, 0.06), (0.68, 0.16))):
        _put(core.box("log", (0.055, 0.055, 0.42), (lx, -0.05, lz), logs, rot=(PI / 2, 0, 0.1 * k), kind="cylinder",
                      segments=10), stove)

    # the table, two chairs, a rug, supper things, the hanging lamp
    tx, ty = KI["table"]
    table = _group("table", (tx, ty, 0))
    _put(core.box("table_top", (1.3, 0.82, 0.05), (0, 0, 0.745), W), table)
    for kx in (-0.58, 0.58):
        for ky in (-0.34, 0.34):
            _put(core.box("table_leg", (0.065, 0.065, 0.72), (kx, ky, 0.36), W), table)
    _put(core.box("rug", (1.15, 0.8, 0.012), (0, 0, 0.006), core.material("rug", (0.32, 0.08, 0.05), 0.95, bump=0.4,
                                                                         bump_scale=140), kind="cylinder",
                  segments=48), table)
    crock = core.material("crockery", (0.75, 0.72, 0.64), 0.35)
    _put(core.box("plate", (0.12, 0.12, 0.01), (-0.35, 0.05, 0.775), crock, kind="cylinder", segments=24), table)
    _put(core.box("plate2", (0.12, 0.12, 0.01), (0.35, -0.05, 0.775), crock, kind="cylinder", segments=24), table)
    _put(core.box("mug", (0.04, 0.04, 0.1), (-0.2, 0.2, 0.82), crock, kind="cylinder", segments=16), table)
    _put(core.blob("loaf", (0.13, 0.08, 0.06), (0.05, 0.18, 0.8), core.material("bread", (0.55, 0.32, 0.12), 0.7,
                                                                                bump=0.2, bump_scale=20),
                   subdiv=0, segments=20), table)
    _put(core.box("candle", (0.02, 0.02, 0.1), (0.1, -0.2, 0.82), M["paper"], kind="cylinder", segments=12), table)

    def chair(name, mark):
        m = MARKS["kitchen"][mark]
        g = _group(name, (*m["xy"], 0), m["heading"])  # sitter faces local -Y; the back is at +Y
        _put(core.box(name + "_seat", (0.44, 0.42, 0.04), (0, 0.02, 0.44), W), g)
        for kx in (-0.19, 0.19):
            for ky in (-0.17, 0.2):
                _put(core.box(name + "_leg", (0.04, 0.04, 0.44), (kx, ky, 0.22), W), g)
            _put(core.box(name + "_post", (0.04, 0.04, 0.55), (kx, 0.21, 0.72), W), g)
        for z in (0.78, 0.95):
            _put(core.box(name + "_slat", (0.42, 0.025, 0.07), (0, 0.21, z), W), g)
        return g
    chair("chair_1", "chair_1")
    chair("chair_2", "chair_2")

    pivot = core.empty("hanging_lamp_pivot", (tx, ty, H))
    _put(core.box("lamp_chain", (0.007, 0.007, 0.8), (0, 0, -0.4), iron, kind="cylinder", segments=6), pivot)
    lamp_root, flame = _oil_lamp("hanging_lamp", (0, 0, -1.08), M, parent=pivot, shade=True)

    # shelves of jars against the wall
    sh = _polar(R - 0.17, KI["shelf"])
    shelf = _group("shelf", (*sh, 0), _hd(sh, (0, 0)))  # local -Y faces the room
    for z in (1.0, 1.4, 1.8):
        _put(core.box("shelf_board", (1.25, 0.26, 0.03), (0, 0.02, z), WD), shelf)
        for kx in (-0.5, 0.5):
            _put(core.box("shelf_bracket", (0.03, 0.18, 0.12), (kx, 0.06, z - 0.075), iron), shelf)
    jar_cols = [(0.55, 0.35, 0.12), (0.2, 0.32, 0.18), (0.6, 0.55, 0.42), (0.35, 0.14, 0.08), (0.5, 0.52, 0.4),
                (0.18, 0.2, 0.3)]
    jar_mats = [core.material(f"jar{i}", c, 0.15, sss=0.0) for i, c in enumerate(jar_cols)]
    tin = core.material("tin", (0.5, 0.5, 0.48), 0.35, metal=0.9)
    rnd = [0.13, 0.71, 0.42, 0.9, 0.27, 0.58, 0.05, 0.83, 0.36, 0.64, 0.19, 0.77]
    i = 0
    for z in (1.0, 1.4, 1.8):
        x = -0.52
        while x < 0.5:
            r = 0.04 + 0.025 * rnd[i % 12]
            h = 0.1 + 0.12 * rnd[(i + 5) % 12]
            mat = tin if rnd[(i + 3) % 12] > 0.75 else jar_mats[i % len(jar_mats)]
            _put(core.box("jar", (r, r, h), (x + r, 0.0, z + 0.015 + h / 2), mat, kind="cylinder", segments=16), shelf)
            if mat is not tin:
                _put(core.box("jar_lid", (r * 0.85, r * 0.85, 0.02), (x + r, 0.0, z + 0.025 + h), WD,
                              kind="cylinder", segments=16), shelf)
            x += 2 * r + 0.03 + 0.03 * rnd[(i + 7) % 12]
            i += 1
    # a row of pegs with a coat and a coil of rope by the door
    da = math.radians(door_deg + 22)
    peg = _group("pegs", (math.cos(da) * (R - 0.05), math.sin(da) * (R - 0.05), 0), da - PI / 2)
    _put(core.box("peg_board", (0.6, 0.04, 0.08), (0, 0, 1.65), WD), peg)
    _put(core.blob("coat", (0.2, 0.08, 0.42), (0.1, -0.08, 1.28), core.material("oilskin", (0.55, 0.42, 0.06), 0.35),
                   subdiv=1, segments=20), peg)
    _put(_torus("rope_coil", 0.13, 0.025, (-0.18, -0.06, 1.45), M["rope"], rot=(PI / 2, 0, 0), segs=(24, 8)), peg)

    hinge, door_rz, door_sign = _door("kitchen_door", door_deg, R + 0.03, 0.92, 2.02, W, studs=iron)

    bpy.context.view_layer.update()
    fp = flame.matrix_world.translation.copy()
    stove_front = stove.matrix_world @ Vector((-0.1, -0.75, 0.42))
    lights = {
        "lamp": core.light("POINT", "lamp", (fp.x, fp.y, fp.z + 0.02), 140, (1.0, 0.62, 0.3), 0.05),
        "stove": core.light("POINT", "stove", tuple(stove_front), 45, (1.0, 0.42, 0.12), 0.15),
        "storm": core.light("SUN", "storm", (0, 0, 5), 0.08, (0.62, 0.72, 0.95), 0.02),
        "window": core.light("AREA", "window", (wc.x * (R - 0.1), wc.y * (R - 0.1), 1.35), 12, (0.6, 0.7, 0.95), 0.8),
        "fill": core.light("AREA", "fill", (0.3, -2.4, 2.4), 35, (0.72, 0.8, 1.0), 2.5),
    }
    lights["storm"].rotation_euler = Vector((-wc.x, -wc.y, -0.55)).to_track_quat("-Z", "Y").to_euler()
    _aim(lights["window"], (wc.x * -1.0, wc.y * -1.0, 0.6))
    _aim(lights["fill"], (-0.3, 0.6, 1.0))
    lights["fill"].data.shape = "DISK"

    info = SetInfo("kitchen", lights, RADIUS["kitchen"])
    _lamp_life(info, "lamp", lights["lamp"], 140, 0.0, flame)
    info.chan("stove", lights["stove"].data, "energy", 45,
              lambda t: 45 * (1 + 0.12 * math.sin(t * 3.1) + 0.07 * math.sin(t * 7.7 + 1) + 0.04 * math.sin(t * 13)))
    fire_sock = fire.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
    info.chan("fire", fire_sock, "default_value", 9.0,
              lambda t: 9.0 * (1 + 0.15 * math.sin(t * 3.1) + 0.08 * math.sin(t * 7.7 + 1)))
    info.chan("storm", lights["storm"].data, "energy", 0.08)
    info.chan("window", lights["window"].data, "energy", 12)
    _swing_chan(info, "lamp_swing", pivot, 0, life_amp=0.01)
    info.chan("door", hinge, "rotation_euler", (0.0, 0.0, door_rz))
    _common_storm(info, world, rain_loc, rain_amt, rain_speed=6.0)

    lightning = _storm_events(info, [("storm", 7.0), ("window", 700.0)])
    slam, rattle = _door_events(info, "door", door_rz, door_sign, ajar=0.6)

    def door_slam(_, at):
        slam(_, at)
        _swing_mod(info, "lamp_swing", at + 0.13, 0.05, 0, period=1.2, decay=0.9, rise=0.02)
        info.mod("lamp", lambda t, f, v: v * (1 - 0.3 * max(0.0, 1 - abs(t - at - 0.15) / 0.2)))

    def wind_gust(_, at):
        _swing_mod(info, "lamp_swing", at, 0.07, 0, period=1.8, decay=2.0)
        info.mod("lamp", lambda t, f, v: v * (1 - 0.25 * max(0.0, math.sin(PI * min(max((t - at) / 1.2, 0), 1)))))
        info.mod("stove", lambda t, f, v: v * (1 + 0.5 * math.exp(-((t - at - 0.5) / 0.5) ** 2)))
        info.mod("rain_amount", lambda t, f, v: v * (1 + 1.5 * math.exp(-((t - at - 0.6) / 0.8) ** 2)))
        rattle(_, at)

    info._events = {"lightning": lightning, "lamp_flicker": _flicker_event(info, "lamp"),
                    "door_slam": door_slam, "wind_gust": wind_gust}
    return info


# ================================================================ the foot of the stairs


def _build_stairs():
    R, H = ST["R"], ST["H"]
    M = _mats()
    world = _storm_world()
    stone = _stone("shaft_stone", (0.38, 0.36, 0.33), block=(0.5, 0.25), wall_r=R, bump=0.45)
    flags = _stone("flagstones", (0.26, 0.24, 0.22), block=(0.6, 0.45), mortar=0.02, bump=0.3)
    iron = M["iron"]
    door_deg, door_hw = ST["door"], 0.5
    win_deg = ST["window"]
    _disc("floor", R + 0.6, 0.0, 0.1, flags, segs=96)
    _ring_wall("shaft", R, R + 0.6, 0.0, H, stone,
               [(door_deg, door_hw, -1, 2.06), (win_deg, 0.3, 2.65, 3.5), (30.0, 0.16, 5.0, 6.1),
                (250.0, 0.16, 7.0, 8.0)], segs=96)
    _disc("top", R + 0.6, H + 0.05, 0.1, iron, segs=64)

    # the spiral stair: iron treads on brackets, balusters, a handrail and an inner stringer
    a0, da, rise, r_in = math.radians(ST["step0"]), math.radians(ST["step_deg"]), ST["rise"], ST["r_in"]
    n_steps = int((H - 0.6) / rise)
    bm_t, bm_b = bmesh.new(), bmesh.new()
    for k in range(n_steps):
        ac = a0 + k * da
        top = rise * (k + 1)
        _bm_sector(bm_t, r_in, R + 0.05, ac - da / 2 - 0.01, ac + da / 2 + 0.01, top - 0.035, top, steps=2)
        c, s = math.cos(ac), math.sin(ac)
        _bm_box(bm_b, (0.035, R - r_in, 0.1), ((r_in + R) / 2 * c, (r_in + R) / 2 * s, top - 0.085),
                rz=ac - PI / 2)
        _bm_cyl(bm_b, 0.014, 0.92, ((r_in + 0.05) * c, (r_in + 0.05) * s, top + 0.46), 6)
    tread = core.material("tread_iron", (0.07, 0.07, 0.075), 0.55, metal=0.7, bump=0.5, bump_scale=35)
    _obj("treads", bm_t, tread)
    _obj("stair_iron", bm_b, iron)
    pts, pts2 = [], []
    for j in range(n_steps * 4):
        u = j / 4.0 - 0.5
        a = a0 + u * da
        pts.append(((r_in + 0.05) * math.cos(a), (r_in + 0.05) * math.sin(a), rise * (u + 1) + 0.92))
        pts2.append(((r_in + 0.02) * math.cos(a), (r_in + 0.02) * math.sin(a), rise * (u + 1) - 0.1))
    _helix_curve("handrail", pts, 0.025, M["wood_dark"])
    _helix_curve("stringer", pts2, 0.06, iron, res=1)
    c0, s0 = math.cos(a0), math.sin(a0)
    _put(core.box("newel", (0.04, 0.04, 1.1), (0, 0, 0.55), iron, kind="cylinder", segments=12),
         _group("newel_base", ((r_in + 0.05) * c0, (r_in + 0.05) * s0, 0)))
    _put(core.blob("newel_ball", (0.055, 0.055, 0.055), (0, 0, 1.13), M["brass"], subdiv=0, segments=20),
         bpy.data.objects["newel_base"])

    # the window high in the wall (back), and the slits further up
    wa = math.radians(win_deg)
    win = _group("window", (math.cos(wa) * (R + 0.3), math.sin(wa) * (R + 0.3), 0), wa - PI / 2)
    bm = bmesh.new()
    _bm_box(bm, (0.04, 0.05, 0.85), (0, 0, 3.075))
    _bm_box(bm, (0.6, 0.05, 0.04), (0, 0, 3.075))
    _put(_obj("window_bars", bm, iron), win)
    bm = bmesh.new()
    _bm_box(bm, (0.6, 0.004, 0.85), (0, 0.02, 3.075))
    _put(_obj("window_pane", bm, _glass("shaft_glass", alpha=0.08, drops=True), shadow=False), win)
    rain_mat, rain_loc, rain_amt = _rain_material("rain", density=0.64, brightness=0.6)
    bm = bmesh.new()
    _bm_box(bm, (3.0, 0.01, 4.0), (0, 1.2, 3.0))
    _put(_obj("rain", bm, rain_mat, shadow=False), win)

    # the bell on its bracket, with a pull rope
    ba = math.radians(ST["bell"])
    bell_r = R - 0.38
    bracket = _group("bell_bracket", (math.cos(ba) * R, math.sin(ba) * R, 0), ba - PI / 2)  # local -Y points in
    bm = bmesh.new()
    _bm_box(bm, (0.05, 0.42, 0.06), (0, -0.21, 1.98))
    _bm_box(bm, (0.04, 0.3, 0.04), (0, -0.12, 1.86), rx=-0.75)
    _bm_box(bm, (0.16, 0.04, 0.22), (0, -0.01, 1.92))
    _put(_obj("bell_arm", bm, iron), bracket)
    pivot = core.empty("bell_pivot", (math.cos(ba) * bell_r, math.sin(ba) * bell_r, 1.95))
    pivot.rotation_euler = (0, 0, ba + PI / 2)
    bronze = core.material("bell_bronze", (0.62, 0.42, 0.18), 0.32, metal=1.0)
    bpy.ops.mesh.primitive_cone_add(vertices=32, radius1=0.17, radius2=0.085, depth=0.24, location=(0, 0, -0.2),
                                    end_fill_type="NOTHING")
    bell = bpy.context.active_object
    bell.name = "bell"
    bell.data.materials.append(bronze)
    core.smooth(bell)
    _put(bell, pivot)
    _put(core.blob("bell_crown", (0.09, 0.09, 0.07), (0, 0, -0.08), bronze, subdiv=0, segments=24), pivot)
    _put(_torus("bell_lip", 0.165, 0.018, (0, 0, -0.32), bronze, segs=(32, 8)), pivot)
    _put(core.box("bell_yoke", (0.03, 0.03, 0.06), (0, 0, -0.02), iron, kind="cylinder"), pivot)
    _put(core.blob("clapper", (0.03, 0.03, 0.03), (0, 0, -0.33), iron, subdiv=0, segments=12), pivot)
    _put(core.box("bell_rope", (0.011, 0.011, 0.62), (0, 0, -0.64), M["rope"], kind="cylinder", segments=8), pivot)
    _put(core.blob("rope_knot", (0.025, 0.025, 0.035), (0, 0, -0.96), M["rope"], subdiv=0, segments=12), pivot)

    # the coil of rope on the floor under the stair
    rp = _polar(2.45, ST["rope"])
    coil = _group("rope_coil", (*rp, 0))
    for k, (rr, z) in enumerate(((0.3, 0.03), (0.24, 0.03), (0.27, 0.085), (0.21, 0.085), (0.25, 0.14))):
        _put(_torus(f"coil{k}", rr, 0.028, (0, 0, z), M["rope"], segs=(32, 8)), coil)
    _put(core.box("rope_end", (0.026, 0.026, 0.6), (0.38, -0.25, 0.03), M["rope"], rot=(PI / 2, 0, 0.9),
                  kind="cylinder", segments=8), coil)

    # a cask and a crate by the wall (front-left), an oil lamp on a wall bracket by the door
    ck = _polar(2.65, 238)
    cask_mat = _wood("cask", (0.3, 0.18, 0.09))
    cask = _group("cask", (*ck, 0))
    _put(core.blob("cask_body", (0.28, 0.28, 0.42), (0, 0, 0.42), cask_mat, subdiv=0, segments=24), cask)
    for z in (0.18, 0.66):
        _put(_torus("cask_hoop", 0.262, 0.012, (0, 0, z), iron, segs=(32, 6)), cask)
    _put(core.box("cask_top", (0.24, 0.24, 0.02), (0, 0, 0.8), cask_mat, kind="cylinder", segments=24), cask)
    cr = _polar(2.55, 255)
    _put(core.box("crate", (0.5, 0.42, 0.4), (0, 0, 0.2), M["wood"]), _group("crate_g", (*cr, 0), math.radians(20)))

    la = math.radians(182)
    sconce = _group("sconce", (math.cos(la) * R, math.sin(la) * R, 0), la - PI / 2)  # local -Y points in
    _put(core.box("sconce_arm", (0.03, 0.24, 0.03), (0, -0.12, 1.42), iron), sconce)
    _put(core.box("sconce_plate", (0.12, 0.02, 0.22), (0, -0.01, 1.45), iron), sconce)
    lamp_root, flame = _oil_lamp("wall_lamp", (0, -0.24, 1.435), M, parent=sconce)
    # a lantern left on a tread higher up: warm light on the spiral from above
    k_up = 21
    au = a0 + k_up * da
    up_pos = ((r_in + 0.5) * math.cos(au), (r_in + 0.5) * math.sin(au), rise * (k_up + 1))
    _, up_flame = _oil_lamp("upper_lamp", up_pos, M)

    hinge, door_rz, door_sign = _door("shaft_door", door_deg, R + 0.03, 0.98, 2.04, M["wood_dark"], studs=iron)

    bpy.context.view_layer.update()
    fp = flame.matrix_world.translation.copy()
    lights = {
        "lamp": core.light("POINT", "lamp", (fp.x, fp.y, fp.z + 0.03), 90, (1.0, 0.6, 0.28), 0.04),
        "upper": core.light("POINT", "upper", (up_pos[0], up_pos[1], up_pos[2] + 0.25), 60, (1.0, 0.62, 0.3), 0.05),
        "storm": core.light("AREA", "storm", (math.cos(wa) * (R - 0.15), math.sin(wa) * (R - 0.15), 3.1), 6,
                            (0.6, 0.7, 0.95), 0.6),
        "fill": core.light("SPOT", "fill", (0.0, 0.0, H - 0.3), 260, (0.62, 0.72, 0.95), 0.6),
        "front": core.light("AREA", "front", (0.0, -2.2, 2.3), 25, (0.75, 0.82, 1.0), 2.0),
    }
    lights["upper"].data.use_shadow = False
    _aim(lights["storm"], (0.4, -1.0, 0.8))
    lights["fill"].rotation_euler = (0, 0, 0)
    lights["fill"].data.spot_size = math.radians(70)
    lights["fill"].data.spot_blend = 0.8
    _aim(lights["front"], (0.0, 0.5, 1.0))
    lights["front"].data.shape = "DISK"

    info = SetInfo("stairs", lights, RADIUS["stairs"])
    _lamp_life(info, "lamp", lights["lamp"], 90, 0.0, flame)
    _lamp_life(info, "upper", lights["upper"], 60, 3.0, up_flame)
    info.chan("storm", lights["storm"].data, "energy", 6)
    info.chan("fill", lights["fill"].data, "energy", 260)
    _swing_chan(info, "bell_swing", pivot, 0, life_amp=0.008, life_period=5.1)
    info.chan("door", hinge, "rotation_euler", (0.0, 0.0, door_rz))
    _common_storm(info, world, rain_loc, rain_amt, rain_speed=6.0)

    lightning = _storm_events(info, [("storm", 1400.0), ("fill", 1500.0)])
    slam, rattle = _door_events(info, "door", door_rz, door_sign, ajar=0.6)

    def door_slam(_, at):
        slam(_, at)
        _swing_mod(info, "bell_swing", at + 0.13, 0.06, 0, period=0.9, decay=0.8, rise=0.02)
        info.mod("lamp", lambda t, f, v: v * (1 - 0.35 * max(0.0, 1 - abs(t - at - 0.15) / 0.2)))

    def wind_gust(_, at):
        _swing_mod(info, "bell_swing", at, 0.22, 0, period=1.3, decay=2.0)
        info.mod("lamp", lambda t, f, v: v * (1 - 0.35 * max(0.0, math.sin(PI * min(max((t - at) / 1.2, 0), 1)))))
        info.mod("upper", lambda t, f, v: v * (1 - 0.3 * max(0.0, math.sin(PI * min(max((t - at - 0.2) / 1.2, 0), 1)))))
        info.mod("rain_amount", lambda t, f, v: v * (1 + 1.5 * math.exp(-((t - at - 0.6) / 0.8) ** 2)))
        rattle(_, at)

    info._events = {"lightning": lightning, "lamp_flicker": _flicker_event(info, "lamp"),
                    "door_slam": door_slam, "wind_gust": wind_gust}
    return info


# ================================================================ the table of sets

SETS = {"lamp_room": _build_lamp_room, "kitchen": _build_kitchen, "stairs": _build_stairs}


def build_set(name):
    """Build a set into the current scene (call core.reset_scene() first) and return its SetInfo."""
    if name not in SETS:
        raise ValueError(f"unknown set '{name}', expected one of {', '.join(SETS)}")
    info = SETS[name]()
    bpy.context.view_layer.update()
    return info
