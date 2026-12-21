"""Render a 3D shot (blender/render_shot.py) on Modal, many containers at once, CPU only. Separate from modal_app.py.

    PYTHONUTF8=1 uv run --with modal --with imageio-ffmpeg modal run cloud/blender_app.py \
        --spec blender/shots/lamp_room_window.json [--out out/cloud-3d/lamp_room_window] [--chunk 12] \
        [--engine cycles|eevee] [--scale 100] [--samples 32] [--time-limit 0]
    modal run cloud/blender_app.py::smoke     # check that Blender starts in the image

Each container renders a chunk of frames and sends the PNGs back; this PC saves them and joins them into an mp4.
Cycles on CPU is the default. EEVEE needs a graphics device; on Modal CPU containers it may fail or fall back to
slow software drawing (untested).
"""
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]
BLENDER_VERSION = "5.3.0"  # same as the PC; checked on download.blender.org on 26 November 2026
BLENDER_URL = f"https://download.blender.org/release/Blender5.3/blender-{BLENDER_VERSION}-linux-x64.tar.xz"
BLENDER = "/opt/blender/blender"

image = (
    modal.Image.debian_slim(python_version="3.12")
    # libraries the official Linux build loads even with no window, plus Mesa for an EEVEE attempt
    .apt_install("wget", "xz-utils", "ffmpeg", "libx11-6", "libxi6", "libxxf86vm1", "libxfixes3", "libxrender1",
                 "libxkbcommon0", "libsm6", "libice6", "libgl1", "libegl1", "libgl1-mesa-dri", "libglu1-mesa")
    .run_commands(
        f"wget -q {BLENDER_URL} -O /tmp/blender.tar.xz",
        "mkdir -p /opt/blender && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1",
        "rm /tmp/blender.tar.xz",
        f"{BLENDER} -b --factory-startup --version",
    )
    # the 3D code is uploaded on every run, so editing it does not rebuild the image
    .add_local_dir(ROOT / "blender", "/root/blender", ignore=["**/__pycache__", "**/*.pyc", "**/*.blend*"])
)

app = modal.App("autopilot-3d", image=image)


@app.function(cpu=4, memory=8192, timeout=3600)
def render_frames(spec_json: str, first: int, last: int, engine: str = "cycles", scale: int = 100,
                  samples: int = 32, time_limit: float = 0.0, step: int = 1, tag: int = 0) -> list:
    """Render frames first..last of one shot; returns [(frame, png bytes)]."""
    work = Path(tempfile.mkdtemp())
    (work / "shot.json").write_text(spec_json, encoding="utf-8")
    cmd = [BLENDER, "-b", "--factory-startup", "--python", "/root/blender/render_shot.py", "--",
           "--spec", str(work / "shot.json"), "--out", str(work / "frames"), "--first", str(first),
           "--last", str(last), "--engine", engine, "--scale", str(scale), "--samples", str(samples),
           "--time-limit", str(time_limit), "--step", str(step)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(r.stdout[-3000:], r.stderr[-2000:])
    if r.returncode != 0:
        raise RuntimeError(f"Blender failed on frames {first}-{last} (exit {r.returncode})")
    return [(tag, int(p.stem.split("_")[1]), p.read_bytes()) for p in sorted((work / "frames").glob("frame_*.png"))]


@app.function()
def smoke() -> str:
    r = subprocess.run([BLENDER, "-b", "--factory-startup", "--version"], capture_output=True, text=True)
    print(r.stdout[:300], r.stderr[-500:])
    return "ok" if r.returncode == 0 else "failed"


def ffmpeg_exe() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg  # the project already depends on it

    return imageio_ffmpeg.get_ffmpeg_exe()


@app.local_entrypoint()
def main(spec: str, out: str = "", chunk: int = 12, engine: str = "cycles", scale: int = 100, samples: int = 32,
         time_limit: float = 0.0):
    t0 = time.time()
    spec_path = Path(spec)
    shot = json.loads(spec_path.read_text(encoding="utf-8"))
    fps = int(shot.get("fps", 24))
    total = int(round(shot["seconds"] * fps))
    w, h = shot.get("size", [1080, 1920])
    folder = Path(out or f"out/cloud-3d/{spec_path.stem}")
    frames_dir = folder / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    chunks = [(a, min(a + chunk - 1, total)) for a in range(1, total + 1, chunk)]
    print(f"{total} frames in {len(chunks)} containers ({engine}, {samples} samples, {scale}%)...", flush=True)
    text = json.dumps(shot)
    jobs = [(text, a, b, engine, scale, samples, time_limit) for a, b in chunks]
    n = 0
    for result in render_frames.starmap(jobs, order_outputs=False):
        for _tag, frame, png in result:
            (frames_dir / f"frame_{frame:04d}.png").write_bytes(png)
            n += 1
        print(f"  {n}/{total} frames back", flush=True)
    t1 = time.time()

    mp4 = folder / f"{spec_path.stem}.mp4"
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", "1",
                    "-i", str(frames_dir / "frame_%04d.png"),
                    "-vf", f"scale={w // 2 * 2}:{h // 2 * 2}:flags=lanczos,format=yuv420p",
                    "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-movflags", "+faststart", str(mp4)],
                   check=True)
    print(f"Wrote {mp4}  (render {t1 - t0:.0f}s, encode {time.time() - t1:.0f}s)")


@app.local_entrypoint()
def episode(shots: str, frames_dir: str, fps: int = 24, chunk: int = 12, engine: str = "cycles", scale: int = 50,
            step: int = 2, samples: int = 16):
    """Render every shot of an episode file ({"shots": [...]}) at once into frames_dir/shotNN/frame_NNNN.png.

    Used by `python -m autopilot.story3d --cloud`. Frames already on disk are skipped, so a re-run resumes.
    chunk must be a multiple of step, so every container starts on a frame the step would render.
    """
    t0 = time.time()
    chunk = max(step, chunk // step * step)
    shot_list = json.loads(Path(shots).read_text(encoding="utf-8"))["shots"]
    jobs, wanted = [], {}
    for n, shot in enumerate(shot_list, 1):
        folder = Path(frames_dir) / f"shot{n:02d}"
        folder.mkdir(parents=True, exist_ok=True)
        total = int(round(shot["seconds"] * fps))
        wanted[n] = len(range(1, total + 1, step))
        text = json.dumps(shot)
        for a in range(1, total + 1, chunk):
            b = min(a + chunk - 1, total)
            if all((folder / f"frame_{f:04d}.png").is_file() for f in range(a, b + 1, step)):
                continue
            jobs.append((text, a, b, engine, scale, samples, 0.0, step, n))
    print(f"{len(shot_list)} shots, {len(jobs)} cloud jobs ({engine}, {samples} samples, {scale}%, step {step})...", flush=True)
    got = 0
    for result in render_frames.starmap(jobs, order_outputs=False):
        for n, frame, png in result:
            (Path(frames_dir) / f"shot{n:02d}" / f"frame_{frame:04d}.png").write_bytes(png)
            got += 1
        print(f"  {got} frames back", flush=True)
    for n, want in wanted.items():
        have = len(list((Path(frames_dir) / f"shot{n:02d}").glob("frame_*.png")))
        if have < want:
            raise SystemExit(f"shot {n}: only {have}/{want} frames came back")
    print(f"CLOUD DONE in {time.time() - t0:.0f}s", flush=True)
