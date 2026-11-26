"""Try the camera on stand-ins: a grey capsule walking across a plain room. Renders tiny stills to out/try-camera/.

    blender -b --factory-startup --python blender/anim3d/_try_camera.py -- [--cases a,b] [--scale 20] [--samples 8]

Needs nothing but core.py and camera.py (no sets, characters or actions).
"""
import argparse
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

from anim3d import camera, core  # noqa: E402

FPS = 24


class FakeTrack:
    """The same three things a real Track gives: root (x, y), heading and head position, per frame."""

    def __init__(self):
        self.root, self.heading, self.head = {}, {}, {}


class FakeSet:
    name = "try_room"
    radius = 3.2
    ceiling = 3.0
    marks = {"camera_front": {"xy": (0.0, -2.6), "heading": math.pi},
             "door": {"xy": (-2.0, 0.4), "heading": 0.0}, "window": {"xy": (2.0, 0.6), "heading": 0.0},
             "bell": {"xy": (0.0, 2.6), "heading": 0.0, "reach_height": 1.9}}
    lights = {}


def build_room():
    wall = core.material("wall", (0.55, 0.5, 0.45), 0.8)
    floor = core.material("floor", (0.32, 0.22, 0.14), 0.6, wood=True)
    accent = core.material("accent", (0.15, 0.3, 0.55), 0.5)
    core.box("floor", (6.4, 6.4, 0.02), (0, 0, -0.01), floor)
    core.box("back", (6.4, 0.1, 3.0), (0, 3.2, 1.5), wall)
    core.box("left", (0.1, 6.4, 3.0), (-3.2, 0, 1.5), wall)
    core.box("right", (0.1, 6.4, 3.0), (3.2, 0, 1.5), wall)
    core.box("front", (6.4, 0.1, 3.0), (0, -3.2, 1.5), wall)
    core.box("ceiling", (6.4, 6.4, 0.05), (0, 0, 3.0), wall)
    core.box("table", (1.0, 0.6, 0.75), (0.8, 1.6, 0.375), accent)
    core.box("window", (1.2, 0.05, 1.0), (2.0, 3.14, 1.6), core.material("glass", (0.6, 0.7, 0.9), 0.1,
                                                                         emission=(0.6, 0.7, 0.9), strength=2.0))
    for x in (-2.0, 0.0, 2.0):  # posts, so camera moves show parallax
        core.box(f"post{x}", (0.12, 0.12, 3.0), (x, 2.4, 1.5), accent)
    core.light("AREA", "key", (-1.5, -2.0, 2.7), 400, (1.0, 0.9, 0.8), size=1.5, rot=(math.radians(50), 0, math.radians(-30)))
    core.light("POINT", "fill", (2.0, 1.0, 2.5), 150, (0.8, 0.85, 1.0), size=0.5)
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.05, 0.06, 1)
    bpy.context.scene.world = w


def capsule(name, color):
    m = core.material(name, color, 0.5)
    body = core.blob(name + "_body", (0.22, 0.16, 0.75), (0, 0, 0.75), m, subdiv=0)
    head = core.blob(name + "_head", (0.13, 0.14, 0.15), (0, 0, 1.62), m, subdiv=0)
    nose = core.blob(name + "_nose", (0.04, 0.05, 0.04), (0, -0.14, 1.62), core.material("nose", (0.8, 0.3, 0.2)), subdiv=0)
    root = core.empty(name)
    for o in (body, head, nose):
        core.hang(o, root)
    return root


def animate_walk(root, path, total, bob=0.03, z=0.0):
    """path(t) -> (x, y, heading). Keys the stand-in and returns a FakeTrack (head with the walk's bob in it)."""
    tr = FakeTrack()
    for f in range(1, total + 1):
        t = (f - 1) / FPS
        x, y, hd = path(t)
        moving = abs(path(t + 0.05)[0] - x) + abs(path(t + 0.05)[1] - y) > 1e-4
        b = bob * abs(math.sin(t * math.pi * 2)) if moving else 0.0
        root.location = (x, y, z + b)
        root.rotation_euler = (0, 0, hd)
        root.keyframe_insert("location", frame=f)
        root.keyframe_insert("rotation_euler", frame=f)
        tr.root[f], tr.heading[f], tr.head[f] = (x, y), hd, (x, y, 1.62 + z + b)
    return tr


def walk_across(t):
    """Door to window over 3 s (heading +X), then turn to camera by 3.6 s and stand."""
    p = core.ease(t / 3.0)
    x = -2.0 + 4.0 * p
    turn = core.ease((t - 3.0) / 0.6)
    return x, 0.4, math.pi / 2 * (1 - turn)


def stand(xy, heading):
    return lambda t: (xy[0], xy[1], heading)


# name: (size, camera, seconds, frame to render, two people?)
CASES = {
    "push_in_mid": ([1080, 1920], {"move": "push_in", "framing": "medium", "angle": "front"}, 5.0, 36, False),
    "push_in_end": ([1080, 1920], {"move": "push_in", "framing": "medium", "angle": "front"}, 5.0, 120, False),
    "pan_follow_full": ([1080, 1920], {"move": "pan_follow", "framing": "full", "angle": "three_quarter"}, 5.0, 40, False),
    "wide_static_land": ([1920, 1080], {"move": "static", "framing": "wide", "angle": "front"}, 5.0, 40, False),
    "close_handheld": ([1080, 1920], {"move": "handheld", "framing": "close", "angle": "front"}, 5.0, 110, False),
    "ecu_low": ([1080, 1920], {"move": "static", "framing": "extreme_close", "angle": "low"}, 5.0, 110, False),
    "over_shoulder": ([1080, 1920], {"move": "static", "framing": "medium", "angle": "over_shoulder"}, 3.0, 40, True),
    "orbit_side": ([1920, 1080], {"move": "orbit", "framing": "medium", "angle": "side"}, 4.0, 90, False),
    "crane_high": ([1080, 1920], {"move": "crane_up", "framing": "full", "angle": "high"}, 4.0, 90, False),
    "dolly_left": ([1920, 1080], {"move": "dolly_left", "framing": "medium", "angle": "three_quarter"}, 4.0, 90, False),
}


def run_case(name, out, scale, samples):
    size, cam, seconds, frame, two = CASES[name]
    core.reset_scene()
    scene = bpy.context.scene
    total = int(seconds * FPS)
    build_room()
    tracks = {}
    a = capsule("elias", (0.25, 0.3, 0.45))
    if two:
        tracks["elias"] = animate_walk(a, stand((-0.6, 0.2), core.heading_to((-0.6, 0.2), (0.6, 0.6))), total)
        b = capsule("tom", (0.85, 0.7, 0.15))
        tracks["tom"] = animate_walk(b, stand((0.6, 0.6), core.heading_to((0.6, 0.6), (-0.6, 0.2))), total)
        cast = [{"id": "tom"}, {"id": "elias"}]
        cam = dict(cam, subject="tom")
    else:
        tracks["elias"] = animate_walk(a, walk_across, total)
        cast = [{"id": "elias"}]
        cam = dict(cam, subject="elias")
    shot = {"set": "try_room", "seconds": seconds, "fps": FPS, "size": size, "characters": cast, "camera": cam}
    c = camera.setup_camera(shot, FakeSet(), tracks, FPS, total)
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = samples
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = scale
    scene.view_settings.view_transform = "AgX"
    scene.frame_start, scene.frame_end = 1, total
    scene.frame_set(frame)
    scene.render.filepath = str(out / f"{name}_f{frame:03d}.png")
    for attempt in range(4):  # EEVEE on this laptop sometimes drops the lights: render again if dark
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(scene.render.filepath, check_existing=False)
        px = img.pixels[:]
        bright = sum(px[i] for i in range(0, len(px), 4 * 97)) / max(1, len(px) // (4 * 97))
        bpy.data.images.remove(img)
        if bright > 0.2:  # a lit frame of this room is about 0.3-0.5
            break
        print(f"{name} came out dark ({bright:.3f}), rendering again")
    print("CASE", name, c["anim3d"], "cam at", tuple(round(v, 2) for v in c.matrix_world.translation))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=",".join(CASES))
    ap.add_argument("--out", default="out/try-camera")
    ap.add_argument("--scale", type=int, default=20)
    ap.add_argument("--samples", type=int, default=8)
    args = ap.parse_args(argv)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name in args.cases.split(","):
        run_case(name, out, args.scale, args.samples)


main()
