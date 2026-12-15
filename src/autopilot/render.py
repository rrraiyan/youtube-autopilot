import os
import re
import subprocess
import textwrap
from dataclasses import dataclass
from pathlib import Path

from autopilot import captions
from autopilot.checks import ffmpeg_exe
from autopilot.voice import wav_seconds

MAX_CAPTION_WORDS = 12
MAX_SHORT_SECONDS = 59
BACKGROUND = "0x1a1a2e"
# shortcut: first font found among these is used for the fallback card title; if none exists the
# card has no title. Upgrade when the pipeline runs somewhere with none of these fonts.
FONT_CANDIDATES = (
    Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / "arial.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
)
# shortcut: veryfast trades file size for speed, revisit if uploads get too large
VIDEO_OUT = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac"]


def _timestamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def captions_srt(narration: str, seconds: float, max_words: int = MAX_CAPTION_WORDS) -> str:
    chunks = []
    for sentence in re.split(r"(?<=[.!?])\s+", narration.strip()):
        words = sentence.split()
        chunks += [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]
    total = sum(len(c) for c in chunks)
    cues, done = [], 0
    for n, chunk in enumerate(chunks, 1):
        start = seconds * done / total
        done += len(chunk)
        end = seconds * done / total
        cues.append(f"{n}\n{_timestamp(start)} --> {_timestamp(end)}\n{chunk}\n")
    return "\n".join(cues)


def _run(args: list, cwd: Path) -> None:
    r = subprocess.run(
        [ffmpeg_exe(), "-y", "-nostdin", "-hide_banner", *map(str, args)],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-500:]}")


def render_section(
    audio: Path, clip: Path | None, narration: str, title: str, out_path: Path, vertical: bool = False
) -> None:
    seconds = wav_seconds(audio)
    width, height = (1080, 1920) if vertical else (1920, 1080)
    srt = out_path.with_suffix(".srt")
    srt.write_text(captions_srt(narration, seconds, 5 if vertical else MAX_CAPTION_WORDS), encoding="utf-8")
    filters = [f"subtitles={srt.name}"]
    if clip is not None:
        source = ["-stream_loop", "-1", "-i", clip.resolve()]
        filters = [f"scale={width}:{height}:force_original_aspect_ratio=increase", f"crop={width}:{height}", "fps=30", *filters]
    else:
        source = ["-f", "lavfi", "-i", f"color=c={BACKGROUND}:s={width}x{height}:r=30"]
        font = captions.font_file(title, FONT_CANDIDATES)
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
         "-t", f"{min(seconds, MAX_SHORT_SECONDS) if vertical else seconds:.3f}", *VIDEO_OUT, out_path.name],
        cwd=out_path.parent,
    )


def concat(parts: list[Path], out_path: Path) -> None:
    listing = out_path.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts), encoding="utf-8")
    _run(["-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", out_path.name], cwd=out_path.parent)



# --- Many shots per section, on-screen text, Shorts with cards (quality plan, Step 1) ---

BOLD_FONTS = (
    Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / "arialbd.ttf",
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    *FONT_CANDIDATES,
)


@dataclass
class Shot:
    start: float  # seconds into the window
    end: float
    clip: Path | None  # None: plain coloured background
    offset: float = 0.0  # where in the clip to start
    description: str = ""  # what the picture shows; names a character -> layered 2.5D motion, "map" -> plain zoom
    crop: tuple[float, float, float, float] | None = None  # (x, y, width, height) as fractions of the picture; None: all of it
    kind: str = ""  # "photo", "video", "data" or "map"; "" when not known


@dataclass
class Overlay:
    start: float
    end: float
    text: str
    style: str  # "title", "callout" or "card"


def _style(style: str, width: int, height: int) -> tuple[int, str, int]:
    vertical = height > width
    if style == "label":  # a small tag at the top, such as "Part 1/4"
        return (44 if vertical else 36), "h*0.05", 24
    if style == "callout":
        return (120 if vertical else 110), "h*0.12", 12
    if style == "card":
        return (84 if vertical else 80), "(h-text_h)/2", 18
    return (88 if vertical else 76), ("h*0.22" if vertical else "(h-text_h)/2"), (16 if vertical else 28)


STILLS = (".jpg", ".jpeg", ".png")


def _still(i: int, width: int, height: int, length: float, direction: int) -> str:
    """A photo, slowly panned across. A photo whose shape does not fill the frame sits on a blurred copy of itself.

    Landscape frames fit the photo inside a slightly larger frame; vertical frames fill the height, so a wide
    photo is scanned from side to side.
    """
    if height > width:
        fit = f"scale=-2:{round(height * 1.04)}"
    else:
        fit = f"scale={round(width * 1.1)}:{round(height * 1.1)}:force_original_aspect_ratio=decrease"
    # slow zoom, 100% -> 108% (direction 1) or 108% -> 100% (-1), time-based so it is smooth: zoompan jitters
    # shortcut: scale on whole even pixels, so the zoom moves in steps of about one pixel; upgrade if it ever looks steppy
    zoom = f"(1+0.08*t/{length:.4f})" if direction > 0 else f"(1.08-0.08*t/{length:.4f})"
    fit += f",scale=w='2*trunc(iw*{zoom}/2)':h=-2:eval=frame"
    # x runs from one edge to the other when the photo is wider than the frame, else stays centred
    x = f"if(gt(w,W),(W-w)/2*(1+{direction}*(1-2*t/{length:.4f})),(W-w)/2)"
    return (
        f"[{i}:v]split[a{i}][b{i}];"
        f"[a{i}]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},boxblur=24:2[bg{i}];"
        f"[b{i}]{fit}[fg{i}];"
        f"[bg{i}][fg{i}]overlay=x='{x}':y='(H-h)/2':eval=frame,fps=30,setsar=1,"
        f"trim=duration={length:.4f},setpts=PTS-STARTPTS[v{i}]"
    )


def _moving_still(shot: Shot, i: int, size: tuple[int, int], length: float, out: Path, previous: str | None):
    """(moving clip, its move) for a still with depth parallax, or None to use the plain zoom. Never raises."""
    try:
        from autopilot import motion
        if not motion.enabled() or shot.kind == "map" or "map" in shot.description.lower().split():
            return None
        return motion.still_segment(shot.clip, length, size, out, previous, i, shot.description)
    except Exception:
        return None


def render_window(
    narration: Path, start: float, end: float, shots: list[Shot], overlays: list[Overlay], srt_text: str,
    out_path: Path, vertical: bool = False, tail: float = 0.0,
) -> None:
    """Render narration[start:end] plus `tail` seconds of silence, with the given shots and on-screen text.

    Every shot is scaled, cropped and timed in one filter graph, so the result has exactly the right
    length; a clip that runs short freezes on its last frame instead of ending early.
    """
    width, height = (1080, 1920) if vertical else (1920, 1080)
    total = end - start + tail
    work = out_path.parent
    inputs, chains, last_move = [], [], None
    for i, shot in enumerate(shots):
        length = shot.end - shot.start
        timing = f"trim=duration={length:.4f},setpts=PTS-STARTPTS"
        if shot.clip is None:
            inputs += ["-f", "lavfi", "-i", f"color=c={BACKGROUND}:s={width}x{height}:r=30"]
        elif shot.clip.suffix.lower() in STILLS:
            moving = _moving_still(shot, i, (width, height), length, work / f"{out_path.stem}.motion{i}.mp4", last_move)
            if moving is None:  # no depth model, an error, or a map: the plain zoom below
                inputs += ["-loop", "1", "-framerate", "30", "-i", shot.clip.resolve()]
                chains.append(_still(i, width, height, length, 1 if i % 2 == 0 else -1))
                continue
            last_move = moving[1]
            inputs += ["-i", moving[0].resolve()]
        else:
            inputs += ["-ss", f"{shot.offset:.3f}", "-i", shot.clip.resolve()]
        chains.append(
            f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
            f"fps=30,setsar=1,{timing},"
            f"tpad=stop_mode=clone:stop_duration={length:.4f},{timing}[v{i}]"
        )
    audio = len(shots)
    inputs += ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", narration.resolve()]
    graph = chains + ["".join(f"[v{i}]" for i in range(len(shots))) + f"concat=n={len(shots)}:v=1:a=0[base]"]
    last = "base"
    for n, overlay in enumerate(overlays):
        font = captions.font_file(overlay.text, BOLD_FONTS)  # a Bangla font for Bangla text: Arial has no Bengali letters
        if font:
            font_arg = font.as_posix().replace(":", r"\:")
            size, y, wrap = _style(overlay.style, width, height)
            spacing = 12
            if captions.is_bangla(overlay.text):  # vowel signs count as letters but take no width; Bangla fonts have tall lines
                wrap, spacing = round(wrap * 1.6), -round(size * 0.45)
            text_file = out_path.with_name(f"{out_path.stem}.text{n}.txt")
            text_file.write_text(textwrap.fill(overlay.text, wrap), encoding="utf-8")
            graph.append(
                f"[{last}]drawtext=fontfile='{font_arg}':textfile={text_file.name}:expansion=none"
                f":fontcolor=white:fontsize={size}:line_spacing={spacing}:box=1:boxcolor=black@0.55:boxborderw=28"
                f":x=(w-text_w)/2:y={y}:enable='between(t,{overlay.start:.3f},{overlay.end:.3f})'[o{n}]"
            )
            last = f"o{n}"
    if srt_text.strip():  # srt_text is SRT, or an ASS file (karaoke captions) when it starts with [Script Info]
        if srt_text.lstrip().startswith("[Script Info]"):
            ass = out_path.with_suffix(".ass")
            ass.write_text(srt_text, encoding="utf-8")
            fonts = captions.font(srt_text)[1]
            where = ":fontsdir='" + fonts.as_posix().replace(":", r"\:") + "'" if fonts else ""
            graph.append(f"[{last}]ass={ass.name}{where}[sub]")
        else:
            srt = out_path.with_suffix(".srt")
            srt.write_text(srt_text, encoding="utf-8")
            graph.append(f"[{last}]subtitles={srt.name}[sub]")
        last = "sub"
    graph.append(f"[{audio}:a]apad=whole_dur={total:.3f}[aud]")
    _run(
        [*inputs, "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "[aud]",
         "-t", f"{total:.3f}", *VIDEO_OUT, out_path.name],
        cwd=work,
    )
