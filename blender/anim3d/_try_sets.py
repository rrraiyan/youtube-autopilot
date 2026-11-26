"""Try the sets: build one, add a stand-in camera and two grey 1.75 m people, key events, render small stills.

blender -b --factory-startup --python blender/anim3d/_try_sets.py -- --set lamp_room [--frames 1,30] [--scale 25]
    [--samples 8] [--view front|left|right|up] [--tag name]
Stills go to out/try-sets/<set>_<view>_<tag>_f<frame>.png.
"""
import argparse
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

from anim3d import core, sets, spec  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--set", default="lamp_room")
ap.add_argument("--frames", default="1")
ap.add_argument("--scale", type=int, default=25)
ap.add_argument("--samples", type=int, default=8)
ap.add_argument("--view", default="front")
ap.add_argument("--tag", default="")
ap.add_argument("--people", default="")
args = ap.parse_args(argv)

FPS, TOTAL = 24, 72
PEOPLE = {"lamp_room": ("door", "window"), "kitchen": ("table", "stove"), "stairs": ("centre", "door")}
LOOK = {"lamp_room": (0.0, 0.4, 1.35), "kitchen": (-0.3, 0.6, 1.15), "stairs": (0.0, 1.0, 1.7)}

# the pure-data table must be readable and valid for spec.validate
for name, marks in sets.MARKS.items():
    assert "camera_front" in marks and len(marks) >= 6, name
    pts = [(n, m["xy"]) for n, m in marks.items() if n != "camera_front"]
    for i, (a, pa) in enumerate(pts):
        for b, pb in pts[i + 1:]:
            d = math.dist(pa, pb)
            if d < 1.2:
                print(f"WARN {name}: {a}-{b} only {d:.2f} m apart")

t0 = time.time()
scene = core.reset_scene()
info = sets.build_set(args.set)
print(f"BUILD {args.set} {time.time() - t0:.1f}s objects={len(bpy.data.objects)} lights={list(info.lights)}")
t1 = time.time()
info.ambient(FPS, TOTAL)
info.key_event("lightning", 1.0, FPS, TOTAL)  # frames 25.. flash
info.key_event("wind_gust", 0.2, FPS, TOTAL)
info.key_event("door_slam", 2.0, FPS, TOTAL)
info.key_event("lamp_flicker", 0.5, FPS, TOTAL)
print(f"KEYS {time.time() - t1:.1f}s")

grey = core.material("standin", (0.5, 0.5, 0.5), 0.6)
names = args.people.split(",") if args.people else PEOPLE[args.set]
for n in names:
    m = info.marks[n]
    core.blob(f"person_{n}", (0.22, 0.17, 0.875), (*m["xy"], 0.875), grey, subdiv=0, segments=24)
    core.blob(f"nose_{n}", (0.05, 0.05, 0.05), (m["xy"][0] - 0.2 * math.sin(m["heading"]),
                                                m["xy"][1] - 0.2 * math.cos(m["heading"]), 1.6), grey, subdiv=0)

cam_data = bpy.data.cameras.new("cam")
cam_data.lens = 22
cam = bpy.data.objects.new("camera", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
cf = info.marks["camera_front"]["xy"]
look = Vector(LOOK[args.set])
if args.view == "front":
    cam.location = (cf[0], cf[1], 1.55)
elif args.view == "up":
    cam.location = (cf[0], cf[1], 1.2)
    look = Vector((0.0, 0.6, 5.0))
else:
    s = -1 if args.view == "left" else 1
    r = info.radius - 0.35
    a = math.radians(-90 + s * 55)
    cam.location = (r * math.cos(a), r * math.sin(a), 1.6)
    look = Vector((-s * 0.4, 0.3, 1.2))
cam.rotation_euler = (look - cam.location).to_track_quat("-Z", "Y").to_euler()

scene.render.engine = "BLENDER_EEVEE"
scene.render.resolution_x, scene.render.resolution_y = 1080, 1920
scene.render.resolution_percentage = args.scale
scene.eevee.taa_render_samples = args.samples
scene.view_settings.view_transform = "AgX"
scene.render.fps = FPS
out = HERE.parents[1] / "out" / "try-sets"
out.mkdir(parents=True, exist_ok=True)
for f in [int(x) for x in args.frames.split(",")]:
    scene.frame_set(f)
    path = out / f"{args.set}_{args.view}{'_' + args.tag if args.tag else ''}_f{f:03d}.png"
    scene.render.filepath = str(path)
    t2 = time.time()
    bpy.ops.render.render(write_still=True)
    print(f"RENDER {path.name} {time.time() - t2:.2f}s")
print("DONE")
