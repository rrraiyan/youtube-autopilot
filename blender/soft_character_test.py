"""Test shot for 3D story mode, soft look: Elias walks across the lamp room, turns, looks up at the lamp, and
reacts to lightning.

Run inside Blender (free, blender.org), no window:
    blender -b --factory-startup --python blender/soft_character_test.py -- --out out/soft-test --scale 40

How the character is built, all from code:
- A skeleton (armature) with one bone per body part.
- Soft body shapes grown around a stick figure with Blender's Skin modifier and smoothed with Subdivision.
  The stick figure's points are tied to bones, so the armature bends it and the skin follows: no stretching,
  no hand-painted weights.
- A face with eyes that look around and blink, eyelids, eyebrows that show mood, a nose, a beard and a cap.
Motion is keyed bone by bone from simple formulas: heel-to-toe steps, hip sway and drop, a counter-turning
chest, arms that swing a little after the legs, a head that leads every turn, breathing and blinks.
Arguments after "--": --out folder, --scale render size in percent of 1080x1920, --frames (0 = all),
--samples, --still N (render only frame N).
"""
import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

FPS = 24
SECONDS = 10.0
FRAMES = int(FPS * SECONDS)

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--out", default="out/soft-test")
ap.add_argument("--scale", type=int, default=40)
ap.add_argument("--frames", type=int, default=0)
ap.add_argument("--first", type=int, default=1)
ap.add_argument("--redo", default="", help="comma-separated frame numbers to render again")
ap.add_argument("--samples", type=int, default=16)
ap.add_argument("--still", type=int, default=-1)
ap.add_argument("--probe", action="store_true", help="print foot heights and exit")
args = ap.parse_args(argv)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))

# ================================================================ materials


def material(name, color, rough=0.6, metal=0.0, emission=None, strength=0.0, sss=0.0, bump=0.0, bump_scale=60.0,
             alpha=1.0, wood=False):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if sss:
        bsdf.inputs["Subsurface Weight"].default_value = sss
        bsdf.inputs["Subsurface Radius"].default_value = (1.0, 0.35, 0.2)
        bsdf.inputs["Subsurface Scale"].default_value = 0.02
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*emission, 1)
        bsdf.inputs["Emission Strength"].default_value = strength
    if alpha < 1:
        bsdf.inputs["Transmission Weight"].default_value = 1.0
    if bump:  # fine surface texture: wool, knit, hair, skin pores
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = bump_scale
        noise.inputs["Detail"].default_value = 8.0
        b = nt.nodes.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = bump
        nt.links.new(noise.outputs["Fac"], b.inputs["Height"])
        nt.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])
    if wood:
        tex = nt.nodes.new("ShaderNodeTexWave")
        tex.wave_type = "RINGS"
        tex.inputs["Scale"].default_value = 3.0
        tex.inputs["Distortion"].default_value = 6.0
        mapping = nt.nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (1.0, 1.0, 0.15)
        coord = nt.nodes.new("ShaderNodeTexCoord")
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*[c * 0.6 for c in color], 1)
        ramp.color_ramp.elements[1].color = (*color, 1)
        nt.links.new(coord.outputs["Object"], mapping.inputs["Vector"])
        nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


skin = material("skin", (0.78, 0.55, 0.42), 0.5, sss=0.15, bump=0.01, bump_scale=300)
coat = material("coat_wool", (0.03, 0.05, 0.11), 0.85, bump=0.25, bump_scale=120)
trousers = material("trousers", (0.07, 0.07, 0.075), 0.8, bump=0.15, bump_scale=150)
boot = material("boot_leather", (0.07, 0.04, 0.025), 0.35)
knit = material("cap_knit", (0.30, 0.30, 0.31), 0.95, bump=0.6, bump_scale=90)
hair = material("beard", (0.62, 0.61, 0.60), 0.85, bump=0.8, bump_scale=220)
eye_white = material("eye_white", (0.9, 0.88, 0.85), 0.15)
iris = material("iris", (0.10, 0.16, 0.22), 0.1)
pupil = material("pupil", (0.0, 0.0, 0.0), 0.05)
brass = material("brass", (0.75, 0.55, 0.22), 0.3, metal=1.0)

# ================================================================ skeleton

# Rest pose, character facing -Y (towards the camera). Stylised proportions: a larger head than life.
J = {
    "root": (0, 0, 0), "pelvis": (0, 0, 0.94), "spine": (0, 0, 1.12), "chest": (0, 0, 1.30),
    "neck": (0, 0, 1.47), "head": (0, 0, 1.54), "head_top": (0, 0, 1.86),
}
for s, sx in (("L", 1), ("R", -1)):
    J.update({
        f"shoulder_{s}": (0.20 * sx, 0.01, 1.42), f"elbow_{s}": (0.25 * sx, 0.03, 1.16),
        f"wrist_{s}": (0.27 * sx, 0.0, 0.93), f"hand_end_{s}": (0.275 * sx, -0.01, 0.84),
        f"hip_{s}": (0.10 * sx, 0, 0.92), f"knee_{s}": (0.105 * sx, -0.01, 0.51),
        f"ankle_{s}": (0.105 * sx, 0.02, 0.10), f"toe_{s}": (0.105 * sx, -0.13, 0.035),
    })

# bone name: (head joint, tail joint, parent)
BONES = {
    "pelvis": ("pelvis", "spine", None),
    "spine": ("spine", "chest", "pelvis"),
    "chest": ("chest", "neck", "spine"),
    "neck": ("neck", "head", "chest"),
    "head": ("head", "head_top", "neck"),
}
for s in "LR":
    BONES.update({
        f"upper_arm_{s}": (f"shoulder_{s}", f"elbow_{s}", "chest"),
        f"forearm_{s}": (f"elbow_{s}", f"wrist_{s}", f"upper_arm_{s}"),
        f"hand_{s}": (f"wrist_{s}", f"hand_end_{s}", f"forearm_{s}"),
        f"thigh_{s}": (f"hip_{s}", f"knee_{s}", "pelvis"),
        f"shin_{s}": (f"knee_{s}", f"ankle_{s}", f"thigh_{s}"),
        f"foot_{s}": (f"ankle_{s}", f"toe_{s}", f"shin_{s}"),
    })

arm_data = bpy.data.armatures.new("rig")
rig = bpy.data.objects.new("Elias", arm_data)
col.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for name, (h, t, parent) in BONES.items():
    eb = arm_data.edit_bones.new(name)
    eb.head, eb.tail = J[h], J[t]
    if parent:
        eb.parent = arm_data.edit_bones[parent]
        eb.use_connect = False
bpy.ops.object.mode_set(mode="OBJECT")
REST = {b.name: b.matrix_local.to_3x3() for b in arm_data.bones}  # each bone's rest orientation

# ================================================================ soft body shapes (Skin modifier)


def skin_shape(name, points, edges, mat, subdiv=2):
    """A smooth shape grown around a stick figure. points: [(position, radius_x, radius_y, bone)]."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([p[0] for p in points], edges, [])
    obj = bpy.data.objects.new(name, mesh)
    col.objects.link(obj)
    obj.data.materials.append(mat)
    groups = {}
    for i, (_, _, _, bone) in enumerate(points):
        g = groups.get(bone) or obj.vertex_groups.new(name=bone)
        groups[bone] = g
        g.add([i], 1.0, "REPLACE")
    arm_mod = obj.modifiers.new("rig", "ARMATURE")  # first: bend the stick figure
    arm_mod.object = rig
    sk = obj.modifiers.new("skin", "SKIN")  # then grow the body around it
    sk.use_smooth_shade = True
    sub = obj.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = subdiv
    for i, p in enumerate(points):
        mesh.skin_vertices[0].data[i].radius = (p[1], p[2])
    mesh.skin_vertices[0].data[0].use_root = True
    obj.parent = rig
    return obj


def lerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


# trousers: from the hips down each leg, ending inside the boots
pts, edges = [((0, 0, 0.95), 0.12, 0.085, "pelvis")], []
for s in "LR":
    base = len(pts)
    pts += [
        (J[f"hip_{s}"], 0.088, 0.085, "pelvis"),
        (lerp(J[f"hip_{s}"], J[f"knee_{s}"], 0.5), 0.085, 0.085, f"thigh_{s}"),
        (J[f"knee_{s}"], 0.065, 0.068, f"thigh_{s}"),
        (lerp(J[f"knee_{s}"], J[f"ankle_{s}"], 0.4), 0.062, 0.065, f"shin_{s}"),
        (lerp(J[f"knee_{s}"], J[f"ankle_{s}"], 0.85), 0.05, 0.052, f"shin_{s}"),
    ]
    edges += [(0, base), (base, base + 1), (base + 1, base + 2), (base + 2, base + 3), (base + 3, base + 4)]
skin_shape("trousers", pts, edges, trousers)

# coat: separate pieces, each a simple chain, so the Skin modifier never has to join awkward branches
skin_shape("coat_body", [((0, 0, 0.93), 0.185, 0.145, "pelvis"), ((0, 0, 0.98), 0.185, 0.145, "spine"), ((0, 0, 1.15), 0.20, 0.15, "spine"),
                         ((0, 0, 1.33), 0.225, 0.16, "chest"), ((0, 0, 1.45), 0.17, 0.125, "chest"),
                         ((0, 0, 1.51), 0.095, 0.085, "neck")],
           [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)], coat)


def flared_skirt():
    """The coat below the waist: a soft open tube that flares to the knees, carried by the pelvis."""
    bpy.ops.mesh.primitive_cone_add(vertices=40, radius1=1.0, radius2=0.66, depth=1.0, end_fill_type="NOTHING",
                                    location=(0, 0.01, 0.77))
    o = bpy.context.active_object
    o.name = "coat_skirt"
    o.scale = (0.25, 0.185, 0.42)
    bpy.ops.object.transform_apply(scale=True, location=False, rotation=False)
    for poly in o.data.polygons:
        poly.use_smooth = True
    o.data.materials.append(coat)
    g = o.vertex_groups.new(name="pelvis")
    g.add(list(range(len(o.data.vertices))), 1.0, "REPLACE")
    solid = o.modifiers.new("thickness", "SOLIDIFY")
    solid.thickness = 0.012
    sub = o.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = 2
    arm_mod = o.modifiers.new("rig", "ARMATURE")
    arm_mod.object = rig
    bpy.ops.object.modifier_move_to_index(modifier="rig", index=0)
    o.parent = rig


flared_skirt()
for s_ in "LR":
    skin_shape(f"sleeve_{s_}", [
        (lerp(J[f"shoulder_{s_}"], (0, 0, 1.38), 0.45), 0.08, 0.08, "chest"),
        (J[f"shoulder_{s_}"], 0.072, 0.072, "chest"),
        (lerp(J[f"shoulder_{s_}"], J[f"elbow_{s_}"], 0.5), 0.062, 0.062, f"upper_arm_{s_}"),
        (J[f"elbow_{s_}"], 0.055, 0.055, f"upper_arm_{s_}"),
        (lerp(J[f"elbow_{s_}"], J[f"wrist_{s_}"], 0.8), 0.052, 0.052, f"forearm_{s_}"),
        (lerp(J[f"elbow_{s_}"], J[f"wrist_{s_}"], 0.98), 0.057, 0.057, f"forearm_{s_}"),
    ], [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)], coat)

# hands and boots
for s in "LR":
    w, e = J[f"wrist_{s}"], J[f"hand_end_{s}"]
    skin_shape(f"hand_{s}", [(lerp(w, e, 0.05), 0.035, 0.022, f"hand_{s}"), (lerp(w, e, 0.55), 0.045, 0.024, f"hand_{s}"),
                             (e, 0.033, 0.02, f"hand_{s}")], [(0, 1), (1, 2)], skin)
    a, t = J[f"ankle_{s}"], J[f"toe_{s}"]
    skin_shape(f"boot_{s}", [((a[0], a[1], a[2] + 0.06), 0.06, 0.06, f"shin_{s}"), (a, 0.06, 0.07, f"foot_{s}"),
                             (lerp(a, t, 0.7), 0.055, 0.045, f"foot_{s}"), (t, 0.045, 0.03, f"foot_{s}")],
               [(0, 1), (1, 2), (2, 3)], boot)

# neck
skin_shape("neck", [((0, 0, 1.46), 0.07, 0.07, "neck"), ((0, 0, 1.58), 0.068, 0.068, "head")], [(0, 1)], skin)

# ================================================================ head and face (rigid, carried by the head bone)


def on_bone(obj, bone):
    """Fix an object to a bone so it moves with it."""
    bpy.context.view_layer.update()  # make sure the object's own size and place are applied first
    mw = obj.matrix_world.copy()
    obj.parent = rig
    obj.parent_type = "BONE"
    obj.parent_bone = bone
    bpy.context.view_layer.update()
    obj.matrix_world = mw


def blob(name, size, loc, mat, bone="head", rot=(0, 0, 0), kind="sphere", segments=40):
    if kind == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1, segments=segments, ring_count=segments // 2, location=loc, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, vertices=segments, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    obj.data.materials.append(mat)
    for p in obj.data.polygons:
        p.use_smooth = True
    sub = obj.modifiers.new("smooth", "SUBSURF")
    sub.levels = sub.render_levels = 1
    if bone:
        on_bone(obj, bone)
    return obj


HEAD_C = Vector((0, 0, 1.69))
head_frame = bpy.data.objects.new("head_frame", None)
col.objects.link(head_frame)
head_frame.location = HEAD_C
on_bone(head_frame, "head")


def hang(obj, parent):
    """Plain parenting that keeps the object where it is."""
    bpy.context.view_layer.update()
    obj.parent = parent
    obj.matrix_parent_inverse = parent.matrix_world.inverted()

blob("head", (0.125, 0.135, 0.15), HEAD_C, skin)
blob("nose", (0.026, 0.03, 0.032), (0, -0.135, 1.685), skin)
for sx in (1, -1):
    blob(f"ear_{sx}", (0.018, 0.035, 0.045), (0.124 * sx, 0.0, 1.69), skin)
    blob(f"cheek_{sx}", (0.045, 0.03, 0.035), (0.06 * sx, -0.10, 1.655), skin)
blob("beard", (0.115, 0.085, 0.10), (0, -0.065, 1.595), hair)
blob("moustache", (0.06, 0.025, 0.018), (0, -0.135, 1.645), hair)
blob("cap", (0.133, 0.142, 0.075), (0, 0.005, 1.80), knit)
blob("cap_band", (0.131, 0.14, 0.03), (0, 0.005, 1.775), knit, kind="cylinder")
blob("cap_brim", (0.10, 0.065, 0.012), (0, -0.105, 1.765), knit, rot=(math.radians(-10), 0, 0), kind="cylinder")

# eyes: a white ball, an iris and pupil that swivel with an eye joint, and upper and lower lids that blink
EYE_R = 0.03
eye_pivots, upper_lids, lower_lids, brows = {}, {}, {}, {}
for s, sx in (("L", 1), ("R", -1)):
    c = Vector((0.047 * sx, -0.112, 1.715))
    piv = bpy.data.objects.new(f"eye_pivot_{s}", None)
    col.objects.link(piv)
    piv.location = c
    hang(piv, head_frame)
    ball = blob(f"eye_{s}", (EYE_R,) * 3, c, eye_white, bone=None)
    ball.parent = piv
    ball.matrix_parent_inverse = piv.matrix_world.inverted()
    for nm, r, mat, depth in (("iris", 0.016, iris, 0.0045), ("pupil", 0.008, pupil, 0.0062)):
        d = blob(f"{nm}_{s}", (r, depth, r), c + Vector((0, -EYE_R + depth * 0.6, 0)), mat, bone=None)
        d.parent = piv
        d.matrix_parent_inverse = piv.matrix_world.inverted()
    eye_pivots[s] = piv
    # eyelids: skin-coloured shells just larger than the eye, hinged at the eye centre
    for kind, store, start in (("upper", upper_lids, 0), ("lower", lower_lids, 1)):
        hinge = bpy.data.objects.new(f"lid_{kind}_{s}", None)
        col.objects.link(hinge)
        hinge.location = c
        hang(hinge, head_frame)
        bpy.ops.mesh.primitive_uv_sphere_add(radius=EYE_R * 1.12, segments=32, ring_count=16, location=c)
        lid = bpy.context.active_object
        lid.name = f"lidshell_{kind}_{s}"
        lid.data.materials.append(skin)
        # keep only the top (or bottom) half of the sphere
        keep_top = kind == "upper"
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="DESELECT")
        bpy.ops.object.mode_set(mode="OBJECT")
        for v in lid.data.vertices:
            v.select = (v.co.z < -1e-4) if keep_top else (v.co.z > 1e-4)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.delete(type="VERT")
        bpy.ops.object.mode_set(mode="OBJECT")
        for p in lid.data.polygons:
            p.use_smooth = True
        lid.parent = hinge
        lid.matrix_parent_inverse = hinge.matrix_world.inverted()
        store[s] = hinge
    # eyebrows: thick grey tufts that lift and tilt with the mood
    b = blob(f"brow_{s}", (0.032, 0.012, 0.011), c + Vector((0.004 * sx, -0.012, 0.046)), hair, bone=None,
             rot=(0, math.radians(-8 * sx), 0))
    bh = bpy.data.objects.new(f"brow_pivot_{s}", None)
    col.objects.link(bh)
    bh.location = c + Vector((0.004 * sx, -0.012, 0.046))
    hang(bh, head_frame)
    b.parent = bh
    b.matrix_parent_inverse = bh.matrix_world.inverted()
    brows[s] = bh

# ================================================================ the lamp room (from the first test)

stone = material("whitewash", (0.30, 0.29, 0.27), 0.95, bump=0.3, bump_scale=8)
floor_wood = material("floorboards", (0.22, 0.14, 0.08), 0.7, wood=True)
iron = material("iron", (0.08, 0.08, 0.09), 0.5, metal=0.8)
glass = material("lens_glass", (0.95, 0.85, 0.6), 0.05, emission=(1.0, 0.62, 0.28), strength=2.5, alpha=0.5)
storm = material("storm_window", (0.03, 0.04, 0.06), 1.0, emission=(0.18, 0.25, 0.36), strength=0.35)


def box(name, size, loc, mat, rot=(0, 0, 0), kind="cube", segments=32):
    if kind == "cube":
        bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, vertices=segments, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = size
    o.data.materials.append(mat)
    return o


R, WALL_H = 3.4, 3.6
bpy.ops.mesh.primitive_cylinder_add(radius=R, depth=WALL_H, vertices=48, location=(0, 0, WALL_H / 2))
walls = bpy.context.active_object
walls.data.materials.append(stone)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.flip_normals()
bpy.ops.object.mode_set(mode="OBJECT")
box("floor", (R, R, 0.04), (0, 0, -0.02), floor_wood, kind="cylinder", segments=48)
box("ceiling", (R, R, 0.04), (0, 0, WALL_H), iron, kind="cylinder", segments=48)
for i, ang in enumerate((-35, 0, 35)):
    a = math.radians(90 + ang)
    x, y = (R - 0.02) * math.cos(a), (R - 0.02) * math.sin(a)
    rot = (math.radians(90), 0, a + math.radians(90))
    box(f"window{i}", (1.0, 1.7, 0.02), (x, y, 1.9), storm, rot=rot)
    for dz in (-0.42, 0.42):
        box(f"bar{i}{dz}", (1.04, 0.04, 0.05), (x * 0.995, y * 0.995, 1.9 + dz), iron, rot=rot)
LAMP = (0.6, 1.3)
box("pedestal", (0.28, 0.28, 0.9), (*LAMP, 0.45), brass, kind="cylinder")
box("lens", (0.42, 0.42, 0.8), (*LAMP, 1.3), glass, kind="cylinder")
for k in range(8):
    a = k * math.pi / 4
    box(f"cage{k}", (0.012, 0.012, 1.0), (LAMP[0] + 0.45 * math.cos(a), LAMP[1] + 0.45 * math.sin(a), 1.32), iron, kind="cylinder")
box("desk", (0.9, 0.5, 0.06), (-1.9, 1.6, 0.78), floor_wood)
for dx in (-0.4, 0.4):
    for dy in (-0.2, 0.2):
        box(f"desk_leg{dx}{dy}", (0.05, 0.05, 0.76), (-1.9 + dx, 1.6 + dy, 0.38), floor_wood)
box("logbook", (0.3, 0.22, 0.04), (-1.85, 1.55, 0.83), material("leather", (0.25, 0.06, 0.04), 0.6))


def light(kind, name, loc, energy, color, size=0.5, rot=(0, 0, 0)):
    data = bpy.data.lights.new(name, kind)
    data.energy = energy
    data.color = color
    if hasattr(data, "shadow_soft_size"):
        data.shadow_soft_size = size
    obj = bpy.data.objects.new(name, data)
    obj.location, obj.rotation_euler = loc, rot
    col.objects.link(obj)
    return obj


lamp_light = light("POINT", "lamp_glow", (*LAMP, 1.3), 300, (1.0, 0.7, 0.38), 0.4)
storm_light = light("AREA", "storm_fill", (0, 3.0, 2.0), 90, (0.55, 0.68, 0.9), 2.5, rot=(math.radians(-70), 0, 0))
light("AREA", "cold_key", (-2.2, -2.0, 2.8), 35, (0.75, 0.82, 1.0), 1.5, rot=(math.radians(50), 0, math.radians(-40)))
overhead = light("SPOT", "overhead", (-0.6, -0.3, 3.4), 220, (1.0, 0.85, 0.65), 0.3)
overhead.data.spot_size = math.radians(70)
light("AREA", "face_fill", (0.6, -2.6, 1.8), 18, (1.0, 0.85, 0.7), 1.0, rot=(math.radians(75), 0, 0))
world = bpy.data.worlds.new("night")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.01, 0.012, 0.02, 1)
scene.world = world

# ================================================================ soft contact shadows
# The room's lights barely shade the floor, so the feet looked as if they floated. A soft dark patch under
# each boot and under the body follows them across the floor (it never leaves the floor).


def shadow_material(strength):
    m = bpy.data.materials.new(f"contact_shadow_{strength}")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    dark = nt.nodes.new("ShaderNodeBsdfDiffuse")
    dark.inputs["Color"].default_value = (0, 0, 0, 1)
    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = "SPHERICAL"
    coord = nt.nodes.new("ShaderNodeTexCoord")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0, 0, 0, 1)
    ramp.color_ramp.elements[1].position = 0.9
    ramp.color_ramp.elements[1].color = (strength, strength, strength, 1)
    nt.links.new(coord.outputs["Object"], grad.inputs["Vector"])
    nt.links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix.inputs["Fac"])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(dark.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    return m


def contact_shadow(name, size, bone, strength):
    bpy.ops.mesh.primitive_circle_add(vertices=32, radius=1, fill_type="NGON", location=(0, 0, 0.004))
    o = bpy.context.active_object
    o.name = name
    o.scale = (size[0], size[1], 1)
    o.data.materials.append(shadow_material(strength))
    con = o.constraints.new("COPY_LOCATION")
    con.target, con.subtarget = rig, bone
    con.use_z = False
    rot = o.constraints.new("COPY_ROTATION")
    rot.target = rig
    rot.use_x = rot.use_y = False
    return o


contact_shadow("shadow_body", (0.38, 0.30), "pelvis", 0.45)
for s_ in "LR":
    contact_shadow(f"shadow_foot_{s_}", (0.11, 0.16), f"foot_{s_}", 0.75)

# ================================================================ motion


def ease(p):
    p = min(max(p, 0.0), 1.0)
    return p * p * (3 - 2 * p)


def window(t, a, b, fade=0.3):
    """1 between a and b, easing in and out over `fade` seconds."""
    return ease((t - a) / fade) * (1 - ease((t - b) / fade))


def turn(bone, axis, angle):
    """A rotation about a world axis (as the rest pose sees it), expressed in the bone's own frame."""
    local = (REST[bone].inverted() @ axis).normalized()
    return Quaternion(local, angle)


WALK_END, TURN_START, TURN_END = 5.6, 5.5, 7.0
START_X, END_X, PATH_Y = -1.7, 0.4, -0.25
STEP = 0.55  # seconds per step
STRIDE = 0.33  # metres per step
THIGH = J["hip_L"][2] - J["knee_L"][2]
SHIN = J["knee_L"][2] - J["ankle_L"][2]


def walk_weight(t):
    return ease(t / 0.45) * (1 - ease((t - (WALK_END - 0.5)) / 0.5))


def pose(t):
    """Rotation of every bone (quaternions) and the root's place and heading at time t."""
    w = walk_weight(t)
    # the turn: two small settling steps, so the feet keep moving while the body comes round
    tp = ease((t - TURN_START) / (TURN_END - TURN_START))
    shuffle = math.sin(math.pi * min(max((t - TURN_START) / (TURN_END - TURN_START), 0), 1)) * 0.45
    amp = max(w, shuffle)
    ph = math.pi * t / STEP  # left leg forward at sin(ph) = 1
    s, c = math.sin(ph), math.cos(ph)

    # travel: distance follows the walk weight, so the start and stop ease
    travelled = sum(walk_weight(k / 48) for k in range(int(t * 48))) / 48 * STRIDE / STEP
    x = min(START_X + travelled, END_X)
    heading = math.radians(90) * (1 - tp)  # 90: walking towards +X; 0: facing the camera

    q = {}
    lowest = 0.0  # how far the lower ankle is below the hips, to keep that foot on the floor
    # legs: hip swing, knee that folds during the swing and softens at heel strike, heel-to-toe foot roll
    for side, sign in (("L", 1), ("R", -1)):
        p = ph if side == "L" else ph + math.pi
        swing = math.sin(p)
        q[f"thigh_{side}"] = turn(f"thigh_{side}", X, -0.42 * swing * amp)
        knee = 0.75 * max(0.0, math.sin(p - 0.9)) ** 1.4 + 0.12 * max(0.0, math.cos(p)) ** 6
        q[f"shin_{side}"] = turn(f"shin_{side}", X, (knee * amp) + 0.04)
        hip_a = -0.42 * swing * amp
        lowest = max(lowest, THIGH * math.cos(hip_a) + SHIN * math.cos(hip_a + knee * amp + 0.04))
        roll = 0.35 * max(0.0, swing) ** 3 - 0.3 * max(0.0, -math.sin(p + 0.5)) ** 3  # toe up at strike, push off
        q[f"foot_{side}"] = turn(f"foot_{side}", X, -roll * amp)

    # pelvis: drops onto the standing leg, turns with the forward leg; chest turns against it
    q["pelvis"] = turn("pelvis", Z, 0.10 * s * amp) @ turn("pelvis", Y, 0.05 * c * amp)
    breathe = math.sin(2 * math.pi * t / 3.4)
    q["spine"] = turn("spine", X, -0.05 * w) @ turn("spine", Z, -0.08 * s * amp)
    q["chest"] = turn("chest", Z, -0.10 * s * amp) @ turn("chest", X, 0.015 * breathe)

    # arms: swing against the legs a beat later, elbows bend more on the forward swing
    for side, sign in (("L", 1), ("R", -1)):
        p = (ph + math.pi if side == "L" else ph) - 0.35
        sw = math.sin(p)
        q[f"upper_arm_{side}"] = turn(f"upper_arm_{side}", X, -0.32 * sw * amp) @ turn(f"upper_arm_{side}", Y, 0.07 * sign)
        q[f"forearm_{side}"] = turn(f"forearm_{side}", X, -(0.28 + 0.25 * max(0.0, sw) * amp))
        q[f"hand_{side}"] = turn(f"hand_{side}", X, -0.15 - 0.1 * max(0.0, -sw) * amp)

    # head: steady while walking, leads the turn, then looks up at the lamp and back to the camera
    lead = ease((t - (TURN_START - 0.35)) / 0.9) * (1 - tp)  # the head arrives before the body
    look_lamp = window(t, 7.5, 8.45, 0.5)
    startle = window(t, 8.6, 9.3, 0.15)
    yaw = math.radians(-35) * lead + math.radians(28) * look_lamp + math.radians(-6) * startle
    pitch = math.radians(-12) * look_lamp + math.radians(4) * startle
    q["head"] = turn("head", Z, yaw) @ turn("head", X, pitch + 0.06 * c * w * 0.3)
    q["neck"] = turn("neck", Z, yaw * 0.3) @ turn("neck", X, 0.01 * breathe)

    # root: walking bob, a slight sway onto the standing leg, a settle after stopping
    bob = lowest - (THIGH + SHIN)  # planted: the body drops exactly as much as the standing leg shortens
    sway = 0.012 * s * amp
    root_loc = Vector((x, PATH_Y, bob)) + Vector((math.cos(heading) * 0, sway, 0))
    root_rot = Quaternion(Z, heading)
    return q, root_loc, root_rot, look_lamp, startle


def face(t, look_lamp, startle):
    """Eye direction, lid openness and brow lift. Returns (eye yaw, eye pitch, lid open 0..1, brow lift, brow tilt)."""
    blinks = (1.3, 4.1, 6.9, 9.6)
    blink = max((max(0.0, 1 - abs(t - b) / 0.07) for b in blinks), default=0.0)
    open_ = 1.0 - blink + 0.25 * startle  # wide eyes when startled
    eye_yaw = math.radians(15) * look_lamp + math.radians(-10) * startle
    eye_pitch = math.radians(-14) * look_lamp
    brow = 0.006 * look_lamp + 0.012 * startle  # curious, then surprised
    brow_tilt = math.radians(10) * startle
    return eye_yaw, eye_pitch, open_, brow, brow_tilt


bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="POSE")
for pb in rig.pose.bones:
    pb.rotation_mode = "QUATERNION"
bpy.ops.object.mode_set(mode="OBJECT")
rig.rotation_mode = "QUATERNION"
for side in "LR":
    for o in (eye_pivots[side], upper_lids[side], lower_lids[side], brows[side]):
        o.rotation_mode = "XYZ"
brow_rest = {s: brows[s].location.copy() for s in "LR"}

for f in range(1, FRAMES + 1):
    t = (f - 1) / FPS
    q, loc, rot, look_lamp, startle = pose(t)
    rig.location, rig.rotation_quaternion = loc, rot
    rig.keyframe_insert("location", frame=f)
    rig.keyframe_insert("rotation_quaternion", frame=f)
    for name, value in q.items():
        pb = rig.pose.bones[name]
        pb.rotation_quaternion = value
        pb.keyframe_insert("rotation_quaternion", frame=f)
    ey, ep, op, br, tilt = face(t, look_lamp, startle)
    for side, sx in (("L", 1), ("R", -1)):
        eye_pivots[side].rotation_euler = (ep, 0, ey)
        eye_pivots[side].keyframe_insert("rotation_euler", frame=f)
        # lids: rotate the half shells around the eye; open = clear of the iris, closed = meet in the middle
        o = min(max(op, 0.0), 1.3)
        upper_lids[side].rotation_euler = (math.radians(20 - 95 * o), 0, 0)  # 20: closed, -75: open, -104: wide
        lower_lids[side].rotation_euler = (math.radians(-12 + 62 * min(o, 1.0)), 0, 0)
        upper_lids[side].keyframe_insert("rotation_euler", frame=f)
        lower_lids[side].keyframe_insert("rotation_euler", frame=f)
        brows[side].location = brow_rest[side] + Vector((0, 0, br))
        brows[side].rotation_euler = (0, -tilt * sx, 0)
        brows[side].keyframe_insert("location", frame=f)
        brows[side].keyframe_insert("rotation_euler", frame=f)
    flash = max(0.0, 1 - abs(t - 8.6) / 0.08) + 0.6 * max(0.0, 1 - abs(t - 8.85) / 0.06)
    storm_light.data.energy = 90 + 3000 * flash
    storm_light.data.keyframe_insert("energy", frame=f)
    lamp_light.data.energy = 300 * (1 + 0.04 * math.sin(t * 17) + 0.03 * math.sin(t * 29))
    lamp_light.data.keyframe_insert("energy", frame=f)

# ================================================================ camera

cam_data = bpy.data.cameras.new("cam")
cam_data.lens = 35
cam_data.dof.use_dof = True
cam_data.dof.aperture_fstop = 2.8
cam = bpy.data.objects.new("camera", cam_data)
col.objects.link(cam)
scene.camera = cam
target = bpy.data.objects.new("look_at", None)
col.objects.link(target)
cam_data.dof.focus_object = target
track = cam.constraints.new("TRACK_TO")
track.target = target
track.track_axis = "TRACK_NEGATIVE_Z"
track.up_axis = "UP_Y"
for f in range(1, FRAMES + 1):
    t = (f - 1) / FPS
    _, loc, _, _, _ = pose(t)
    push = 0.75 * ease((t - 6.3) / 3.2)  # once he faces us, push in towards the face
    cam.location = (loc.x * 0.6 + 0.1, -3.2 + 1.9 * push, 1.25 + 0.38 * push)
    cam.keyframe_insert("location", frame=f)
    target.location = (loc.x * 0.85, PATH_Y, 1.12 + 0.55 * push)
    target.keyframe_insert("location", frame=f)

# ================================================================ render

if args.probe:
    for f in range(1, FRAMES + 1, 6):
        scene.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        mw = rig.matrix_world
        lows = []
        for s_ in "LR":
            pb = rig.pose.bones[f"foot_{s_}"]
            lows.append(min((mw @ pb.head).z, (mw @ pb.tail).z))
        boots = [o.evaluated_get(dg) for o in bpy.data.objects if o.name.startswith("boot_")]
        bz = min(min((o.matrix_world @ v.co).z for v in o.to_mesh().vertices) for o in boots)
        print(f"PROBE f={f} ankle/toe min z L={lows[0]:.3f} R={lows[1]:.3f} boot bottom={bz:.3f} root z={rig.location.z:.3f}")
    raise SystemExit

scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x, scene.render.resolution_y = 1080, 1920
scene.render.resolution_percentage = args.scale
scene.render.fps = FPS
scene.frame_start, scene.frame_end = 1, FRAMES if args.frames <= 0 else args.frames
scene.eevee.taa_render_samples = args.samples
scene.view_settings.view_transform = "AgX"
scene.view_settings.exposure = -0.4
scene.render.image_settings.file_format = "PNG"
out = Path(args.out).resolve()
out.mkdir(parents=True, exist_ok=True)
scene.render.filepath = str(out / "frame_")
if args.still >= 0:
    scene.frame_set(args.still)
    scene.render.filepath = str(out / f"still_{args.still:04d}.png")
    bpy.ops.render.render(write_still=True)
else:
    # one still per frame: Blender's animation render left the first seconds dark on this scene
    last = FRAMES if args.frames <= 0 else args.frames
    frames = range(args.first, last + 1)
    if args.redo:
        frames = [int(v) for v in args.redo.split(",") if v.strip()]
    previous = None
    for f in frames:
        scene.frame_set(f)
        scene.render.filepath = str(out / f"frame_{f:04d}.png")
        # On this laptop's graphics chip a frame sometimes renders with the lights missing (nearly black).
        # Check each frame's brightness and render it again, up to 4 tries.
        for attempt in range(4):
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(scene.render.filepath, check_existing=False)
            px = img.pixels[:]
            bright = sum(px[i] for i in range(0, len(px), 4 * 97)) / max(1, len(px) // (4 * 97))
            bpy.data.images.remove(img)
            if bright > 0.12 and (previous is None or bright > 0.5 * previous):
                break
            print(f"frame {f} came out dark ({bright:.3f}), rendering again")
        previous = bright if previous is None else 0.8 * previous + 0.2 * bright
print("DONE", out)
