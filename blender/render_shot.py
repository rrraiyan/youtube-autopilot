"""Render one 3D shot from a shot list (see blender/anim3d/CONTRACT.md and anim3d/spec.py).

    blender -b --factory-startup --python blender/render_shot.py -- --spec blender/shots/lamp_room_window.json \
        --out out/shot1 [--first N --last N --scale 50 --samples 16 --still N --engine eevee|cycles --time-limit 20]

Writes frame_0001.png, frame_0002.png ... into --out. Each frame is rendered as its own still (Blender's animation
render left early frames dark here). With EEVEE, a frame that comes out nearly black (this laptop's graphics chip
sometimes drops the lights) is rendered again, up to 4 tries.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy  # noqa: E402

from anim3d import actions, camera, characters, core, props, sets, spec  # noqa: E402


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="render_shot.py")
    ap.add_argument("--spec", required=True, help="a shot list JSON file, or an episode file {\"shots\": [...]}")
    ap.add_argument("--out", required=True, help="folder for frame_%%04d.png")
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--last", type=int, default=0, help="0 = the shot's last frame")
    ap.add_argument("--scale", type=int, default=100, help="percent of the shot's size")
    ap.add_argument("--samples", type=int, default=0, help="0 = 16 for EEVEE, 32 for Cycles")
    ap.add_argument("--still", type=int, default=0, help="render only this frame")
    ap.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    ap.add_argument("--time-limit", type=float, default=0.0, help="Cycles: most seconds per frame (0 = no limit)")
    ap.add_argument("--skip-existing", action="store_true", help="keep frames already rendered (resume after a crash)")
    ap.add_argument("--step", type=int, default=1, help="render every Nth frame (2 = animation on twos, half the time)")
    ap.add_argument("--outline", type=float, default=0.0, help="ink outlines, line width in pixels at full size (0 = off; try 3)")
    ap.add_argument("--dark", type=float, default=0.03, help="EEVEE: re-render a frame darker than this (0 = off)")
    return ap.parse_args(argv)


def build(shot):
    """Set, characters, motion, set life and camera for the shot. Returns the number of frames."""
    fps = int(shot.get("fps", 24))
    total = int(round(shot["seconds"] * fps))
    scene = core.reset_scene()
    scene.render.fps = fps
    scene.frame_start, scene.frame_end = 1, total

    set_info = sets.build_set(shot["set"])
    props.place_all(shot.get("props", []), sets.MARKS[shot["set"]])
    cast = shot["characters"]
    people = {c["id"]: characters.build_character(c["id"]) for c in cast}
    tracks = {}
    for c in cast:  # in cast order; each sees the tracks of those already animated
        mine = [a for a in shot.get("actions", []) if a.get("who") == c["id"]]
        tracks[c["id"]] = actions.animate(people[c["id"]], c, mine, set_info, fps, total, dict(tracks))
    set_info.ambient(fps, total)
    for e in shot.get("events", []):
        set_info.key_event(e["type"], e["at"], fps, total)
    camera.setup_camera(shot, set_info, tracks, fps, total)
    return total


def render_settings(shot, args):
    scene = bpy.context.scene
    w, h = shot.get("size", [1080, 1920])
    scene.render.resolution_x, scene.render.resolution_y = w, h
    if args.outline > 0:  # ink lines on silhouettes and creases (Blender's Freestyle), scaled with the frame size
        scene.render.use_freestyle = True
        scene.render.line_thickness_mode = "RELATIVE"
        scene.render.line_thickness = args.outline
        fs = scene.view_layers[0].freestyle_settings
        lineset = fs.linesets[0] if len(fs.linesets) else fs.linesets.new("ink")
        if lineset.linestyle is None:
            lineset.linestyle = bpy.data.linestyles.new("ink")
        ls = lineset.linestyle
        # only outer outlines: creases and borders would trace every wall seam and the soft shadow discs
        lineset.select_by_edge_types = True
        lineset.select_silhouette, lineset.select_border, lineset.select_crease = True, False, False
        lineset.select_external_contour = True
        fs.crease_angle = 2.0
        ls.color = (0.06, 0.04, 0.035)
        ls.alpha = 0.85
    scene.render.resolution_percentage = args.scale
    scene.view_settings.view_transform = "AgX"
    scene.render.image_settings.file_format = "PNG"
    if args.engine == "cycles":
        scene.render.engine = "CYCLES"
        cy = scene.cycles
        cy.device = "CPU"
        cy.samples = args.samples or 32
        cy.use_adaptive_sampling = True
        cy.adaptive_threshold = 0.05
        cy.use_denoising = True
        cy.denoiser = "OPENIMAGEDENOISE"
        cy.max_bounces = 6
        cy.time_limit = args.time_limit
    else:
        scene.render.engine = "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = args.samples or 16


def brightness(path) -> float:
    """Mean of a sparse sample of pixel values (0 black .. 1 white)."""
    img = bpy.data.images.load(str(path), check_existing=False)
    px = img.pixels[:]
    bpy.data.images.remove(img)
    step = 4 * 97
    return sum(px[i] for i in range(0, len(px), step)) / max(1, len(px) // step)


def render_frames(frames, out: Path, check_dark: bool, dark: float):
    scene = bpy.context.scene
    average = None
    for f in frames:
        t0 = time.time()
        scene.frame_set(f)
        path = out / f"frame_{f:04d}.png"
        scene.render.filepath = str(path)
        for attempt in range(4):
            bpy.ops.render.render(write_still=True)
            if not check_dark:
                break
            bright = brightness(path)
            # a failed frame is nearly black; a legitimately dark storm scene is not, so compare with the
            # running average of good frames, and use the absolute floor only for the first frame
            if (average is None and bright >= dark) or (average is not None and bright >= 0.45 * average):
                break
            print(f"frame {f} came out dark ({bright:.3f}), rendering again (try {attempt + 2} of 4)", flush=True)
        if check_dark:
            average = bright if average is None else 0.8 * average + 0.2 * bright
        print(f"frame {f} done in {time.time() - t0:.1f}s", flush=True)


def render_one(shot, out: Path, args, frames=None):
    total = build(shot)
    render_settings(shot, args)
    out.mkdir(parents=True, exist_ok=True)
    if frames is None:
        frames = range(max(1, args.first), min(args.last or total, total) + 1, max(1, args.step))
    if args.skip_existing:
        frames = [f for f in frames if not (out / f"frame_{f:04d}.png").is_file()]
    render_frames(frames, out, args.engine == "eevee" and args.dark > 0, args.dark)
    (out / "shot.json").write_text(json.dumps(shot, indent=1), encoding="utf-8")


def main():
    args = parse_args()
    data = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    shots = data["shots"] if isinstance(data, dict) and "shots" in data else [data]
    marks = {n: list(m) for n, m in sets.MARKS.items()}
    for n, shot in enumerate(shots):
        problems = spec.validate(shot, marks, characters.CHARACTERS)
        if problems:
            print(f"Shot {n + 1} has problems:", *("  - " + p for p in problems), sep="\n", flush=True)
            sys.exit(2)
    out = Path(args.out).resolve()
    if len(shots) == 1:
        render_one(shots[0], out, args, [args.still] if args.still else None)
    else:  # an episode: one Blender process for every shot saves the start-up and shader compile each time
        for n, shot in enumerate(shots, 1):
            t0 = time.time()
            render_one(shot, out / f"shot{n:02d}", args)
            print(f"SHOT {n}/{len(shots)} done in {time.time() - t0:.0f}s", flush=True)
    print("DONE", out, flush=True)

main()
