"""The team's shared asset library in the project's own Cloudflare R2 bucket (the same S3_* settings the engine uploads with).

Layout in the bucket (any file name):
    library/music/<profile>/*.mp3|wav|m4a|ogg|flac     background tracks the team has cleared for use
    library/examples/<profile>/*.txt|md                 example scripts the writer imitates in tone

Optional by design: without the five S3_* settings, or without the `aws` command, or when the bucket cannot be read, every
call returns nothing (with one note) and the pipeline falls back to what it did before. Read-only: nothing is ever written.
"""
import os
import shutil
import subprocess
from pathlib import Path

from autopilot import calllog

S3_KEYS = ("S3_ENDPOINT", "S3_BUCKET", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
PREFIX = "library"
TEXT_TYPES = (".txt", ".md")


def available(env) -> bool:
    return all(env.get(k) for k in S3_KEYS) and shutil.which("aws") is not None


def fetch(kind: str, profile: str, dest: Path, env=None, run=None) -> Path | None:
    """Copy library/<kind>/<profile>/ from the bucket into `dest` (only new or changed files) and return `dest`; None when
    the library is not set up or cannot be read."""
    env, run = os.environ if env is None else env, run or subprocess.run
    if not available(env):
        return None
    dest.mkdir(parents=True, exist_ok=True)
    cmd = ["aws", "s3", "sync", f"s3://{env['S3_BUCKET']}/{PREFIX}/{kind}/{profile}/", str(dest), "--endpoint-url", env["S3_ENDPOINT"],
           "--only-show-errors"]
    keys = {"AWS_ACCESS_KEY_ID": env["S3_ACCESS_KEY_ID"], "AWS_SECRET_ACCESS_KEY": env["S3_SECRET_ACCESS_KEY"],
            "AWS_DEFAULT_REGION": env["S3_REGION"]}
    try:
        done = run(cmd, env={**os.environ, **keys}, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        calllog.degrade("library", f"the shared library ({kind}) could not be read ({type(e).__name__}); using the fallbacks")
        return None
    if done.returncode != 0:
        calllog.degrade("library", f"the shared library ({kind}) could not be read (aws exit {done.returncode}); using the fallbacks")
        return None
    return dest


def example_scripts(profile: str, cache_dir: Path, env=None, limit: int = 3, run=None) -> list[str]:
    """Up to `limit` example scripts for the profile from the library; [] when there are none or no library."""
    folder = fetch("examples", profile, cache_dir / "library" / "examples" / profile, env, run)
    if folder is None:
        return []
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in TEXT_TYPES)[:limit]
    return [t for t in (p.read_text(encoding="utf-8", errors="replace").strip() for p in files) if t]
