import os
import re
import subprocess
from pathlib import Path

from autopilot.checks import ffmpeg_exe
from autopilot.voice import wav_seconds

MAX_CAPTION_WORDS = 12
BACKGROUND = "0x1a1a2e"
# shortcut: first font found among these is used for the fallback card title; if none exists the
# card has no title. Upgrade when the pipeline runs somewhere with none of these fonts.
FONT_CANDIDATES = (
    Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / "arial.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
)
VIDEO_OUT = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac"]


def _timestamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def captions_srt(narration: str, seconds: float) -> str:
    chunks = []
    for sentence in re.split(r"(?<=[.!?])\s+", narration.strip()):
        words = sentence.split()
        chunks += [" ".join(words[i : i + MAX_CAPTION_WORDS]) for i in range(0, len(words), MAX_CAPTION_WORDS)]
    total = sum(len(c) for c in chunks)
    cues, done = [], 0
    for n, chunk in enumerate(chunks, 1):
        start = seconds * done / total
        done += len(chunk)
        end = seconds * done / total
        cues.append(f"{n}\n{_timestamp(start)} --> {_timestamp(end)}\n{chunk}\n")
    return "\n".join(cues)


def _run(args: list, cwd: Path) -> None:
    r = subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", *map(str, args)], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-500:]}")


def render_section(audio: Path, clip: Path | None, narration: str, title: str, out_path: Path) -> None:
    seconds = wav_seconds(audio)
    srt = out_path.with_suffix(".srt")
    srt.write_text(captions_srt(narration, seconds), encoding="utf-8")
    filters = [f"subtitles={srt.name}"]
    if clip is not None:
        source = ["-stream_loop", "-1", "-i", clip.resolve()]
        filters = ["scale=1920:1080:force_original_aspect_ratio=increase", "crop=1920:1080", "fps=30", *filters]
    else:
        source = ["-f", "lavfi", "-i", f"color=c={BACKGROUND}:s=1920x1080:r=30"]
        font = next((f for f in FONT_CANDIDATES if f.exists()), None)
        if title.strip() and font:
            title_file = out_path.with_suffix(".title.txt")
            title_file.write_text(title, encoding="utf-8")
            font_arg = font.as_posix().replace(":", r"\:")
            filters.insert(0, (
                f"drawtext=fontfile='{font_arg}':textfile={title_file.name}:expansion=none"
                ":fontcolor=white:fontsize=72:x=(w-text_w)/2:y=(h-text_h)/2"
            ))
    _run(
        [*source, "-i", audio.resolve(), "-vf", ",".join(filters), "-map", "0:v", "-map", "1:a",
         "-t", f"{seconds:.3f}", *VIDEO_OUT, out_path.name],
        cwd=out_path.parent,
    )


def concat(parts: list[Path], out_path: Path) -> None:
    listing = out_path.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts), encoding="utf-8")
    _run(["-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", out_path.name], cwd=out_path.parent)


def render_short(section_video: Path, out_path: Path) -> None:
    _run(
        ["-i", section_video.resolve(), "-vf", "crop=ih*9/16:ih,scale=1080:1920", "-t", "59", *VIDEO_OUT, out_path.name],
        cwd=out_path.parent,
    )
