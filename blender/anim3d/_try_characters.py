"""Try the characters: Elias and Tom side by side in a plain lit room, a few poses and every mood.

    blender -b --factory-startup --python blender/anim3d/_try_characters.py -- [--out out/try-characters] [--only full,moods,pose,hands]
Writes small PNG stills and a mood sheet (moods.png) into --out.
"""
import argparse
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402

from anim3d import characters, core, spec  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--out", default="out/try-characters")
ap.add_argument("--only", default="full,moods,pose,hands")
ap.add_argument("--samples", type=int, default=8)
args = ap.parse_args(argv)
only = set(args.only.split(","))
out = Path(args.out).resolve()
out.mkdir(parents=True, exist_ok=True)

scene = core.reset_scene()
X, Y, Z = core.X, core.Y, core.Z

el = characters.build_character("elias")
tm = characters.build_character("tom")
el.rig.location = (-0.42, 0, 0)
tm.rig.location = (0.42, 0, 0)
print("ELIAS", el.height, el.eye_height, el.hip_height, el.thigh_len, el.shin_len)
print("TOM", tm.height, tm.eye_height, tm.hip_height, tm.thigh_len, tm.shin_len)

floor = core.box("floor", (8, 8, 0.02), (0, 0, -0.01), core.material("grey", (0.35, 0.35, 0.36), 0.8))
core.box("backdrop", (8, 0.02, 4), (0, 2.5, 2), core.material("wall", (0.30, 0.30, 0.32), 0.9))
core.light("AREA", "key", (-2.0, -2.6, 3.0), 110, (1.0, 0.93, 0.85), 2.0,
           rot=(math.radians(50), 0, math.radians(-35)))
core.light("AREA", "fill", (2.4, -2.2, 1.6), 40, (0.8, 0.88, 1.0), 2.5, rot=(math.radians(70), 0, math.radians(45)))
core.light("AREA", "rim", (0.5, 2.0, 3.0), 90, (1.0, 0.9, 0.8), 1.5, rot=(math.radians(-45), 0, 0))
world = bpy.data.worlds.new("w")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.05, 0.06, 1)
scene.world = world

cam_data = bpy.data.cameras.new("cam")
cam = bpy.data.objects.new("camera", cam_data)
core.collection().objects.link(cam)
scene.camera = cam
target = core.empty("target")
tr = cam.constraints.new("TRACK_TO")
tr.target, tr.track_axis, tr.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"

scene.render.engine = "BLENDER_EEVEE"
scene.eevee.taa_render_samples = args.samples
scene.view_settings.view_transform = "AgX"
scene.render.image_settings.file_format = "PNG"
scene.render.resolution_percentage = 100


def shoot(name, frame, loc, look, lens, size):
    scene.render.resolution_x, scene.render.resolution_y = size
    cam.location, target.location, cam_data.lens = loc, look, lens
    scene.frame_set(frame)
    path = out / f"{name}.png"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    return path


def key_pose(ch, frame, rots):
    """rots: {bone: [(axis, angle), ...]}; every other bone at rest."""
    for pb in ch.rig.pose.bones:
        q = core.turn(ch.rest, pb.name, Z, 0.0)
        for axis, ang in rots.get(pb.name, []):
            q = q @ core.turn(ch.rest, pb.name, axis, ang)
        pb.rotation_quaternion = q
        pb.keyframe_insert("rotation_quaternion", frame=frame)


# frame 1: calm, rest pose
for ch in (el, tm):
    key_pose(ch, 1, {})
    ch.key_face(1, **ch.MOOD_FACE["calm"])
# frames 2..9: one mood each
for i, mood in enumerate(spec.MOODS):
    for ch in (el, tm):
        key_pose(ch, 2 + i, {})
        ch.key_face(2 + i, eye_yaw=0.0, eye_pitch=0.0, **ch.MOOD_FACE[mood])
# frame 20: Elias points at Tom and looks at him, smiling; Tom raises his hands, scared, looking up and left
key_pose(el, 20, {"upper_arm_R": [(Y, -1.25)], "forearm_R": [(Y, -0.15)], "head": [(Z, -0.45), (X, 0.05)],
                  "neck": [(Z, -0.15)], "chest": [(Z, -0.12)]})
el.key_face(20, eye_yaw=-0.3, eye_pitch=0.0, **el.MOOD_FACE["happy"])
key_pose(tm, 20, {"upper_arm_L": [(X, -1.2), (Y, 0.4)], "forearm_L": [(X, -1.3)],
                  "upper_arm_R": [(X, -1.2), (Y, -0.4)], "forearm_R": [(X, -1.3)],
                  "head": [(Z, 0.3), (X, -0.15)], "spine": [(X, 0.08)],
                  "thigh_L": [(X, -0.3)], "shin_L": [(X, 0.5)]})
tm.key_face(20, eye_yaw=0.25, eye_pitch=-0.2, **tm.MOOD_FACE["scared"])

if "full" in only:
    shoot("full_front", 1, (0, -4.6, 1.15), (0, 0, 0.95), 45, (480, 640))
    shoot("full_three_quarter", 1, (2.8, -3.6, 1.4), (0, 0, 0.95), 45, (480, 640))
if "pose" in only:
    shoot("pose", 20, (0.6, -4.2, 1.2), (0, 0, 1.0), 45, (480, 640))
if "hands" in only:
    shoot("hands", 1, (-0.25, -1.2, 0.95), (-0.42, 0, 0.88), 50, (480, 360))
if "moods" in only:
    tiles = []
    for i, mood in enumerate(spec.MOODS):
        p = shoot(f"mood_{mood}", 2 + i, (0, -2.6, 1.62), (0, 0, 1.6), 60, (480, 240))
        img = bpy.data.images.load(str(p))
        w, h = img.size
        tiles.append(np.array(img.pixels[:]).reshape(h, w, 4))
    rows = [np.concatenate(tiles[r * 2:r * 2 + 2], axis=1) for r in range(4)]
    sheet = np.concatenate(rows[::-1], axis=0)  # images are bottom-up: first row ends at the top
    H, W = sheet.shape[:2]
    im = bpy.data.images.new("sheet", W, H)
    im.pixels = sheet.ravel()
    im.filepath_raw = str(out / "moods.png")
    im.file_format = "PNG"
    im.save()
print("DONE", out)
