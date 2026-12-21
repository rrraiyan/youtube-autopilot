"""Run the Autopilot pipeline on Modal (CPU). Usage: see cloud/README.md."""
import contextlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parents[1]
APP = "/root/app"

# Dependencies mirror pyproject.toml (+ the "voice" extra); torch comes from the CPU-only index.
# opencv and transformers are needed by the depth motion (motion.py); without them every still fell back to the plain zoom.
DEPS = ["av<14", "faster-whisper>=1.2.1", "httpx", "imageio-ffmpeg", "open-clip-torch>=4.2.2",
        "opencv-python-headless>=5.1.0.95", "pillow>=13.0.0", "transformers>=5.23.0",
        "kokoro", "soundfile",
        "en-core-web-sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "espeak-ng", "fonts-dejavu-core", "fonts-liberation", "fonts-noto-core")
    .pip_install("torch", "torchvision", index_url="https://download.pytorch.org/whl/cpu", extra_index_url="https://pypi.org/simple")
    .pip_install(*DEPS)
    .env({"PYTHONPATH": f"{APP}/src", "PYTHONUNBUFFERED": "1", "HF_HOME": "/vol/cache/hf", "TORCH_HOME": "/vol/cache/torch",
          "AUTOPILOT_MUSIC": "/vol/cache/music"})  # the owner's tracks, <profile>/ inside: see HANDOVER.md "Run it in the cloud"
    # local code is mounted at start-up, so editing src/ does not rebuild the image
    .add_local_dir(ROOT / "src", f"{APP}/src", ignore=["**/__pycache__", "**/*.pyc"])
    .add_local_dir(ROOT / "profiles", f"{APP}/profiles")
    .add_local_file(ROOT / "playbook.md", f"{APP}/playbook.md")
)

app = modal.App("autopilot", image=image)
cache_vol = modal.Volume.from_name("autopilot-cache", create_if_missing=True)
out_vol = modal.Volume.from_name("autopilot-out", create_if_missing=True)


@app.function(cpu=4, memory=8192, timeout=1800, volumes={"/vol/cache": cache_vol, "/vol/out": out_vol})
def render_one(job) -> str:
    """One section / Short / reel: render_window in its own container, reading clips and narration from the volumes."""
    from autopilot.render import render_window
    cache_vol.reload()
    out_vol.reload()
    args, kwargs = job
    render_window(*args, **kwargs)
    out_vol.commit()
    return str(args[6])


def render_many(jobs) -> None:
    """The pipeline's render runner (AUTOPILOT_RENDERER): fan the jobs out, wait, then see their files."""
    cache_vol.commit()
    out_vol.commit()
    print(f"Rendering {len(jobs)} videos in {len(jobs)} containers...", flush=True)
    for done in render_one.map(jobs, order_outputs=False):
        print(f"  rendered {Path(done).name}", flush=True)
    # shortcut: renders are serialised by _RENDER_LOCK because Volume.reload fails while files are open; overlapping renders needs per-branch volumes.
    for pause in [1, 2, 4, 8, 15, 30, None]:  # about a minute in all
        try:
            out_vol.reload()
            break
        except Exception:
            if pause is None:
                raise
            time.sleep(pause)


@app.function(cpu=8, memory=16384, timeout=7200, volumes={"/vol/cache": cache_vol, "/vol/out": out_vol},
              secrets=[modal.Secret.from_name("autopilot-keys")])
def make(args: list[str]) -> str:
    """Run `python -m autopilot <args> --cache /vol/cache --out /vol/out/<job>`; return the package folder on the out volume."""
    job = os.environ.get("MODAL_TASK_ID", str(int(time.time())))[-8:]
    out = f"/vol/out/{job}"
    link = Path(APP) / "cache"  # relevance.py keeps its model weights in <repo>/cache/models
    if not link.exists():
        link.symlink_to("/vol/cache")
    allow = "--allow-no-relevance" in args
    args = [a for a in args if a != "--allow-no-relevance"]
    if not allow:  # never ship unscored pictures: fail before any work if the picture-check model cannot load
        chk = subprocess.run(["python", "-c", "import sys; from autopilot import relevance; s = relevance.status(); print(s); sys.exit(0 if s['available'] else 3)"],
                             cwd=APP, capture_output=True, text=True)
        print(chk.stdout + chk.stderr[-1500:])
        if chk.returncode != 0:
            raise RuntimeError("picture relevance model not available; pass --allow-no-relevance to run without it")
    os.environ["AUTOPILOT_RENDERER"] = "modal_app:render_many"
    os.chdir(APP)
    package = []

    class Tee:  # log lines go to Modal logs as they happen; the "Package:" line is remembered
        def write(self, text):
            sys.__stdout__.write(text)
            sys.__stdout__.flush()
            m = re.search(r"^Package: (.+)$", text, re.M)
            if m:
                package.append(m.group(1).strip())
            return len(text)

        def flush(self):
            sys.__stdout__.flush()

    from autopilot.__main__ import main as autopilot_main
    with contextlib.redirect_stdout(Tee()):
        code = autopilot_main(["--cache", "/vol/cache", "--out", out, *args])
    package = package[-1] if package else None
    cache_vol.commit()
    out_vol.commit()
    if code or not package:
        raise RuntimeError(f"autopilot exited with code {code}")
    return package


@app.function(cpu=8, memory=16384, timeout=7200, volumes={"/vol/cache": cache_vol, "/vol/out": out_vol},
              secrets=[modal.Secret.from_name("autopilot-keys")])
def make_story(args: list[str]) -> str:
    """Story mode: `python -m autopilot.story <args> --cache /vol/cache --out /vol/out/<job>`; return the episode folder."""
    job = os.environ.get("MODAL_TASK_ID", str(int(time.time())))[-8:]
    os.chdir(APP)
    link = Path(APP) / "cache"
    if not link.exists():
        link.symlink_to("/vol/cache")
    package = []

    class Tee:
        def write(self, text):
            sys.__stdout__.write(text)
            sys.__stdout__.flush()
            m = re.search(r"^Package: (.+)$", text, re.M)
            if m:
                package.append(m.group(1).strip())
            return len(text)

        def flush(self):
            sys.__stdout__.flush()

    from autopilot.story import main as story_main
    with contextlib.redirect_stdout(Tee()):
        code = story_main(["--cache", "/vol/cache", "--out", f"/vol/out/{job}", *args])
    cache_vol.commit()
    out_vol.commit()
    if code or not package:
        raise RuntimeError(f"story exited with code {code}")
    return package[-1]


@app.local_entrypoint()
def main(profile: str, topic: str = "", from_package: str = "", allow_no_relevance: bool = False, story: bool = False, story_args: str = ""):
    """--story: make a story episode (topic = premise; story_args e.g. "--continue-with A") instead of a video."""
    t0 = time.time()
    args = ["--profile", profile]
    if story:
        import shlex
        args += shlex.split(story_args) + (["--premise", topic] if topic else [])
        print("Running the story in the cloud...")
        package = make_story.remote(args)
        local = Path("out") / "cloud" / ("story-" + Path(package).name)
        rel = package.removeprefix("/vol/out/")
        n = 0
        for e in out_vol.listdir(rel, recursive=True):
            p = Path(e.path)
            if e.type == modal.volume.FileEntryType.FILE and p.suffix.lower() in (".mp4", ".json", ".jpg", ".png") and "work" not in p.parts:
                target = local / p.relative_to(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "wb") as fh:
                    for chunk in out_vol.read_file(e.path):
                        fh.write(chunk)
                n += 1
        print(f"Downloaded {n} files to {local}")
        print(f"Cloud story run {time.time() - t0:.0f}s total")
        return
    if from_package:
        src = Path(from_package)
        dest = f"/uploads/{int(t0)}"
        with out_vol.batch_upload() as up:
            for f in src.rglob("*"):
                if f.is_file() and f.suffix.lower() not in (".mp4",) and "work" not in f.relative_to(src).parts:
                    up.put_file(str(f), f"{dest}/{f.relative_to(src).as_posix()}")
        args += ["--from-package", f"/vol/out{dest}"]
    if allow_no_relevance:
        args.append("--allow-no-relevance")
    args += ["--", topic]
    print("Running in the cloud...")
    package = make.remote(args)
    t1 = time.time()
    rel = package.removeprefix("/vol/out/")
    local = Path("out") / "cloud" / (re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:60] or "job")
    n = 0
    for e in out_vol.listdir(rel, recursive=True):
        p = Path(e.path)
        if e.type == modal.volume.FileEntryType.FILE and p.suffix.lower() in (".mp4", ".json", ".jpg", ".jpeg", ".png", ".txt", ".md") \
                and "work" not in p.parts:
            target = local / p.relative_to(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "wb") as fh:
                for chunk in out_vol.read_file(e.path):
                    fh.write(chunk)
            n += 1
    print(f"Downloaded {n} files to {local}")
    print(f"Cloud run {t1 - t0:.0f}s, download {time.time() - t1:.0f}s, total {time.time() - t0:.0f}s")


# Renders one 1920x1080, 6 s depth-motion clip of a generated picture and prints how long it took; exits 1 if depth motion fails.
DEPTH_SMOKE = """
import tempfile, time
from pathlib import Path
import numpy as np, cv2
from autopilot import motion
d = Path(tempfile.mkdtemp())
img = np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
img = cv2.GaussianBlur(img, (0, 0), 12)
cv2.imwrite(str(d / 'p.png'), img)
t0 = time.time()
motion.parallax_clip(d / 'p.png', 6.0, (1920, 1080), 'truck_left', d / 'o.mp4')
print('depth motion ok: 6 s shot rendered in %.1f s' % (time.time() - t0))
"""


@app.function(cpu=4, memory=8192, timeout=900, volumes={"/vol/cache": cache_vol})
def smoke() -> str:
    """Check the image: `modal run cloud/modal_app.py::smoke`. Also renders one 6 s depth-motion shot and prints the time."""
    r = subprocess.run(["python", "-m", "autopilot", "--help"], cwd=APP, capture_output=True, text=True)
    print((r.stdout + r.stderr)[-600:])
    r = subprocess.run(["python", "-c", "import autopilot.relevance as r, open_clip; open_clip.create_model_and_transforms(r.MODEL, pretrained=r.WEIGHTS, cache_dir='/vol/cache/models'); print('clip ok')"],
                       cwd=APP, capture_output=True, text=True)
    print((r.stdout + r.stderr)[-900:])
    clip_ok = subprocess.run(["python", "-c", DEPTH_SMOKE], cwd=APP, capture_output=True, text=True)
    print((clip_ok.stdout + clip_ok.stderr)[-1500:])
    return "ok" if r.returncode == 0 and clip_ok.returncode == 0 else "failed"
