"""Test shot for 3D story mode: Elias walks across the lamp room, turns to the camera, looks up at the lamp.

Run inside Blender (free, blender.org), no window:
    blender -b --factory-startup --python blender/lamp_room_test.py -- --out out/anim-test --scale 50 --frames 0

Everything is built from code: a wooden figurine made of rigid parts on a joint hierarchy (no skinning, so
nothing can stretch or melt), a round lamp room, lights, a camera, and a walk cycle keyed frame by frame.
Arguments after "--": --out folder for PNG frames, --scale render size in percent of 1080x1920,
--frames how many frames to render (0 = all), --samples render samples.
"""
import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

FPS = 24
SECONDS = 10.0
FRAMES = int(FPS * SECONDS)

# ---------------------------------------------------------------- arguments

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--out", default="out/anim-test")
ap.add_argument("--scale", type=int, default=50)
ap.add_argument("--frames", type=int, default=0)
ap.add_argument("--samples", type=int, default=24)
ap.add_argument("--still", type=int, default=-1, help="render only this frame number")
args = ap.parse_args(argv)

# ---------------------------------------------------------------- helpers

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection


def material(name, color, rough=0.6, metal=0.0, emission=None, strength=0.0, wood=False, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*emission, 1)
        bsdf.inputs["Emission Strength"].default_value = strength
    if alpha < 1:
        bsdf.inputs["Alpha"].default_value = alpha
        bsdf.inputs["Transmission Weight"].default_value = 1.0
    if wood:  # wood grain: stretched noise through bands of light and dark brown
        tex = nt.nodes.new("ShaderNodeTexWave")
        tex.wave_type = "RINGS"
        tex.inputs["Scale"].default_value = 3.0
        tex.inputs["Distortion"].default_value = 6.0
        tex.inputs["Detail"].default_value = 3.0
        mapping = nt.nodes.new("ShaderNodeMapping")
        mapping.inputs["Scale"].default_value = (1.0, 1.0, 0.15)
        coord = nt.nodes.new("ShaderNodeTexCoord")
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*[c * 0.55 for c in color], 1)
        ramp.color_ramp.elements[1].color = (*color, 1)
        nt.links.new(coord.outputs["Object"], mapping.inputs["Vector"])
        nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def smooth(obj):
    for p in obj.data.polygons:
        p.use_smooth = True


def part(kind, name, size, loc, mat, parent=None, rot=(0, 0, 0), smooth_it=True, segments=32):
    """A mesh part. kind: sphere, cylinder, cone, cube. size: radius (and depth) or dimensions."""
    if kind == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1, segments=segments, ring_count=segments // 2)
    elif kind == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, vertices=segments)
    elif kind == "cone":
        bpy.ops.mesh.primitive_cone_add(radius1=1, radius2=size[3] if len(size) > 3 else 0, depth=1, vertices=segments)
    else:
        bpy.ops.mesh.primitive_cube_add(size=1)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size[:3]
    obj.rotation_euler = rot
    obj.location = loc
    obj.data.materials.append(mat)
    if smooth_it and kind != "cube":
        smooth(obj)
    if parent is not None:
        obj.parent = parent
        obj.matrix_parent_inverse = parent.matrix_world.inverted()
    return obj


def joint(name, loc, parent=None):
    """An empty that acts as a joint: its children turn around it."""
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.05
    col.objects.link(e)
    e.location = loc
    if parent is not None:
        e.parent = parent
        e.location = Vector(loc) - parent.matrix_world.translation
    bpy.context.view_layer.update()
    return e


def limb(name, top, length, radius, mat, joint_mat, parent):
    """A joint at `top` with a rigid limb hanging straight down from it, and a ball at the joint."""
    j = joint(name, top, parent)
    part("sphere", name + "_ball", (radius * 1.15,) * 3, top, joint_mat, j)
    mid = (top[0], top[1], top[2] - length / 2)
    part("cylinder", name + "_bone", (radius, radius, length * 0.92), mid, mat, j)
    return j


# ---------------------------------------------------------------- the figurine (Elias)

wood = material("wood", (0.62, 0.42, 0.24), 0.55, wood=True)
wood_dark = material("wood_dark", (0.40, 0.26, 0.14), 0.5, wood=True)
navy = material("coat_navy", (0.035, 0.06, 0.13), 0.75)
grey_knit = material("cap_grey", (0.32, 0.32, 0.33), 0.9)
beard_grey = material("beard_grey", (0.55, 0.55, 0.56), 0.8)
paint_black = material("paint_black", (0.01, 0.01, 0.01), 0.3)
boots = material("boots", (0.08, 0.05, 0.03), 0.45)

H = 1.75  # figurine height in the scene (the world is built at human scale)
hip_h, knee_h, ankle_h = 0.92, 0.50, 0.08
shoulder_h, elbow_h, wrist_h = 1.44, 1.16, 0.90

root = joint("root", (0, 0, 0))
hips = joint("hips", (0, 0, hip_h), root)
chest = joint("chest", (0, 0, 1.08), hips)

# torso: wooden pelvis, coat over chest, coat skirt over the hips
part("sphere", "pelvis", (0.13, 0.09, 0.08), (0, 0, hip_h + 0.06), wood, hips)
part("cone", "coat_body", (0.165, 0.115, 0.46, 1.22), (0, 0, 1.23), navy, chest)
part("cylinder", "belt", (0.172, 0.122, 0.05), (0, 0, 1.02), material("belt", (0.05, 0.03, 0.02), 0.4), chest)
part("sphere", "coat_shoulders", (0.21, 0.14, 0.08), (0, 0, 1.44), navy, chest)
part("cone", "coat_skirt", (0.25, 0.18, 0.50, 0.68), (0, 0, 0.78), navy, hips)
for i, z in enumerate((1.32, 1.20, 1.08)):  # painted wooden buttons
    part("sphere", f"button{i}", (0.018, 0.012, 0.018), (0, -0.135, z), wood_dark, chest)

neck = joint("neck", (0, 0, 1.50), chest)
part("cylinder", "neck_bone", (0.045, 0.045, 0.08), (0, 0, 1.53), wood, neck)
head = joint("head", (0, 0, 1.56), neck)
part("sphere", "head_ball", (0.11, 0.115, 0.13), (0, 0, 1.66), wood, head)
part("sphere", "beard", (0.10, 0.07, 0.08), (0, -0.05, 1.59), beard_grey, head)
for side in (-1, 1):
    part("sphere", f"eye{side}", (0.012,) * 3, (side * 0.038, -0.108, 1.685), paint_black, head)
part("cylinder", "cap", (0.118, 0.123, 0.07), (0, 0.005, 1.76), grey_knit, head)
part("sphere", "cap_top", (0.118, 0.123, 0.04), (0, 0.005, 1.795), grey_knit, head)
part("cylinder", "cap_brim", (0.09, 0.06, 0.012), (0, -0.09, 1.735), grey_knit, head, rot=(math.radians(-8), 0, 0))

legs, arms = {}, {}
for side, sx in (("L", 0.09), ("R", -0.09)):
    thigh = limb("thigh_" + side, (sx, 0, hip_h - 0.04), hip_h - 0.04 - knee_h, 0.055, wood, wood_dark, hips)
    shin = limb("shin_" + side, (sx, 0, knee_h), knee_h - ankle_h, 0.045, wood, wood_dark, thigh)
    foot = joint("foot_" + side, (sx, 0, ankle_h), shin)
    part("sphere", "boot_" + side, (0.06, 0.12, 0.055), (sx, -0.04, 0.05), boots, foot)
    legs[side] = (thigh, shin, foot)

    ax = sx * 2.45
    upper = limb("arm_" + side, (ax, 0, shoulder_h - 0.02), shoulder_h - 0.02 - elbow_h, 0.058, navy, wood_dark, chest)
    fore = limb("fore_" + side, (ax, 0, elbow_h), elbow_h - wrist_h, 0.04, navy, wood_dark, upper)
    hand = joint("hand_" + side, (ax, 0, wrist_h), fore)
    part("sphere", "hand_" + side, (0.04, 0.035, 0.06), (ax, 0, wrist_h - 0.05), wood, hand)
    arms[side] = (upper, fore)

# ---------------------------------------------------------------- the lamp room

stone = material("whitewash", (0.30, 0.29, 0.27), 0.95)
floor_wood = material("floorboards", (0.22, 0.14, 0.08), 0.7, wood=True)
brass = material("brass", (0.75, 0.55, 0.22), 0.3, metal=1.0)
iron = material("iron", (0.08, 0.08, 0.09), 0.5, metal=0.8)
glass = material("lens_glass", (0.95, 0.85, 0.6), 0.05, emission=(1.0, 0.62, 0.28), strength=2.5, alpha=0.5)
storm = material("storm_window", (0.03, 0.04, 0.06), 1.0, emission=(0.18, 0.25, 0.36), strength=0.35)

R, WALL_H = 3.4, 3.6
bpy.ops.mesh.primitive_cylinder_add(radius=R, depth=WALL_H, vertices=48, location=(0, 0, WALL_H / 2))
walls = bpy.context.active_object
walls.name = "walls"
walls.data.materials.append(stone)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.flip_normals()
bpy.ops.object.mode_set(mode="OBJECT")
part("cylinder", "floor", (R, R, 0.04), (0, 0, -0.02), floor_wood, smooth_it=False, segments=48)
part("cylinder", "ceiling", (R, R, 0.04), (0, 0, WALL_H), iron, smooth_it=False, segments=48)

# three tall windows on the back wall, glowing with storm light, with iron frames
window_glows = []
for i, ang in enumerate((-35, 0, 35)):
    a = math.radians(90 + ang)
    x, y = (R - 0.02) * math.cos(a), (R - 0.02) * math.sin(a)
    rot = (math.radians(90), 0, a + math.radians(90))
    w = part("cube", f"window{i}", (1.0, 1.7, 0.02), (x, y, 1.9), storm, rot=rot)
    window_glows.append(w)
    for dz in (-0.42, 0.42):
        part("cube", f"bar{i}{dz}", (1.04, 0.04, 0.05), (x * 0.995, y * 0.995, 1.9 + dz), iron, rot=rot)

# the great lamp: brass pedestal, glowing lens, iron cage
LAMP = (0.6, 1.3)
part("cylinder", "pedestal", (0.28, 0.28, 0.9), (*LAMP, 0.45), brass)
part("cylinder", "lens", (0.42, 0.42, 0.8), (*LAMP, 1.3), glass)
part("sphere", "lens_top", (0.42, 0.42, 0.22), (*LAMP, 1.72), glass)
for k in range(8):
    a = k * math.pi / 4
    part("cylinder", f"cage{k}", (0.012, 0.012, 1.0), (LAMP[0] + 0.45 * math.cos(a), LAMP[1] + 0.45 * math.sin(a), 1.32), iron)
# a desk with the logbook, so the room reads as lived in
part("cube", "desk", (0.9, 0.5, 0.06), (-1.9, 1.6, 0.78), floor_wood)
for dx in (-0.4, 0.4):
    for dy in (-0.2, 0.2):
        part("cube", f"desk_leg{dx}{dy}", (0.05, 0.05, 0.76), (-1.9 + dx, 1.6 + dy, 0.38), floor_wood)
part("cube", "logbook", (0.3, 0.22, 0.04), (-1.85, 1.55, 0.83), material("leather", (0.25, 0.06, 0.04), 0.6))

# ---------------------------------------------------------------- lights

def light(kind, name, loc, energy, color, size=0.5, rot=(0, 0, 0)):
    data = bpy.data.lights.new(name, kind)
    data.energy = energy
    data.color = color
    if hasattr(data, "shadow_soft_size"):
        data.shadow_soft_size = size
    obj = bpy.data.objects.new(name, data)
    obj.location = loc
    obj.rotation_euler = rot
    col.objects.link(obj)
    return obj

lamp_light = light("POINT", "lamp_glow", (*LAMP, 1.3), 300, (1.0, 0.7, 0.38), 0.4)
storm_light = light("AREA", "storm_fill", (0, 3.0, 2.0), 90, (0.55, 0.68, 0.9), 2.5, rot=(math.radians(-70), 0, 0))
key = light("AREA", "cold_key", (-2.2, -2.0, 2.8), 35, (0.75, 0.82, 1.0), 1.5, rot=(math.radians(50), 0, math.radians(-40)))

world = bpy.data.worlds.new("night")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.01, 0.012, 0.02, 1)
scene.world = world

# ---------------------------------------------------------------- animation

def ease(p):
    p = min(max(p, 0.0), 1.0)
    return p * p * (3 - 2 * p)


WALK_END, TURN_END = 6.0, 7.4
START_X, END_X, PATH_Y = -1.6, 0.45, -0.2
STEP_SECONDS = 0.55  # one step; a full cycle is two steps
T_HIP, T_KNEE, T_ARM = math.radians(24), math.radians(38), math.radians(20)


def pose(t):
    """Every joint's rotation and the figurine's place at time t (seconds)."""
    walking = t < WALK_END
    # walk weight eases in over the first half second and out over the last
    w = ease(t / 0.5) * ease((WALK_END - t) / 0.6) if walking else 0.0
    # after the walk, two small shuffle steps carry the turn
    turn_p = ease((t - WALK_END) / (TURN_END - WALK_END))
    shuffle = math.sin(math.pi * min(max((t - WALK_END) / (TURN_END - WALK_END), 0), 1)) * 0.35
    phase = 2 * math.pi * t / (2 * STEP_SECONDS)

    # position: a steady walk with eased start and stop
    p = ease(t / WALK_END) if walking else 1.0
    x = START_X + (END_X - START_X) * (0.5 * p + 0.5 * min(t / WALK_END, 1.0))
    facing = math.radians(90) * (1 - turn_p)  # 90 = walking to +X, 0 = facing the camera
    bob = (abs(math.sin(phase)) - 0.6) * 0.025 * w

    amp = w + shuffle
    s = math.sin(phase)
    out = {
        "root": ((x, PATH_Y, 0), (0, 0, facing)),
        "hips": ((0, 0, bob), (0, 0, s * 0.08 * w)),
        "chest": (None, (math.radians(4) * w, 0, -s * 0.12 * w)),
        "thigh_L": (None, (-s * T_HIP * amp, 0, 0)),
        "thigh_R": (None, (s * T_HIP * amp, 0, 0)),
        "shin_L": (None, (max(0.0, math.sin(phase + 1.2)) * T_KNEE * amp + 0.05 * amp, 0, 0)),
        "shin_R": (None, (max(0.0, math.sin(phase + 1.2 + math.pi)) * T_KNEE * amp + 0.05 * amp, 0, 0)),
        "arm_L": (None, (s * T_ARM * amp, 0, math.radians(-7))),
        "arm_R": (None, (-s * T_ARM * amp, 0, math.radians(7))),
        "fore_L": (None, (-math.radians(12) - abs(s) * 0.15 * amp, 0, 0)),
        "fore_R": (None, (-math.radians(12) - abs(s) * 0.15 * amp, 0, 0)),
    }
    # after the turn: breathe, look up at the lamp, then back to the camera
    look = ease((t - 7.8) / 0.7) * (1 - ease((t - 9.1) / 0.6))
    breathe = math.sin(2 * math.pi * t / 3.2) * 0.012
    out["head"] = (None, (math.radians(-14) * look + s * 0.03 * w, 0, math.radians(32) * look))
    out["neck"] = (None, (breathe * 2, 0, 0))
    out["chest"] = (None, (out["chest"][1][0] + breathe, 0, out["chest"][1][2]))
    return out


objects = {o.name: o for o in bpy.data.objects}
rest = {name: (obj.location.copy()) for name, obj in objects.items() if obj.type == "EMPTY"}

for f in range(1, FRAMES + 1):
    t = (f - 1) / FPS
    for name, (loc, rot) in pose(t).items():
        obj = objects[name]
        if loc is not None:
            obj.location = Vector(loc) + (rest[name] if name != "root" else Vector())
            obj.keyframe_insert("location", frame=f)
        obj.rotation_euler = rot
        obj.keyframe_insert("rotation_euler", frame=f)
    # a lightning flash through the windows at 8.6 s
    flash = max(0.0, 1 - abs(t - 8.6) / 0.08) + 0.6 * max(0.0, 1 - abs(t - 8.85) / 0.06)
    storm_light.data.energy = 90 + 3000 * flash
    storm_light.data.keyframe_insert("energy", frame=f)
    flicker = 300 * (1 + 0.04 * math.sin(t * 17) + 0.03 * math.sin(t * 29))
    lamp_light.data.energy = flicker
    lamp_light.data.keyframe_insert("energy", frame=f)

# ---------------------------------------------------------------- camera

cam_data = bpy.data.cameras.new("cam")
cam_data.lens = 32
cam = bpy.data.objects.new("camera", cam_data)
col.objects.link(cam)
scene.camera = cam
target = bpy.data.objects.new("look_at", None)
col.objects.link(target)
track = cam.constraints.new("TRACK_TO")
track.target = target
track.track_axis = "TRACK_NEGATIVE_Z"
track.up_axis = "UP_Y"
for f in range(1, FRAMES + 1):
    t = (f - 1) / FPS
    x = pose(t)["root"][0][0]
    # the camera trails the walk a little, then pushes in slowly once Elias faces it
    push = ease((t - 6.5) / 3.5)
    cam.location = (x * 0.6 + 0.1, -3.3 + 0.9 * push, 1.25 + 0.1 * push)
    cam.keyframe_insert("location", frame=f)
    target.location = (x * 0.85, PATH_Y, 1.15 + 0.25 * push)
    target.keyframe_insert("location", frame=f)

# ---------------------------------------------------------------- render settings

scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x, scene.render.resolution_y = 1080, 1920
scene.render.resolution_percentage = args.scale
scene.render.fps = FPS
scene.frame_start, scene.frame_end = 1, FRAMES if args.frames <= 0 else args.frames
scene.eevee.taa_render_samples = args.samples
scene.view_settings.view_transform = "AgX"
scene.view_settings.exposure = -0.6
scene.view_settings.look = "AgX - Medium High Contrast" if "AgX - Medium High Contrast" in [
    i.identifier for i in scene.view_settings.bl_rna.properties["look"].enum_items_static] else "None"
scene.render.image_settings.file_format = "PNG"
out = Path(args.out).resolve()
out.mkdir(parents=True, exist_ok=True)
scene.render.filepath = str(out / "frame_")
if args.still >= 0:
    scene.frame_set(args.still)
    scene.render.filepath = str(out / f"still_{args.still:04d}.png")
    bpy.ops.render.render(write_still=True)
else:
    bpy.ops.render.render(animation=True)
print("DONE", out)
