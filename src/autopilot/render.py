import json
import logging
import os
import re
import subprocess
import textwrap
from dataclasses import dataclass
from pathlib import Path

from autopilot import captions
from autopilot.checks import ffmpeg_exe
from autopilot.voice import wav_seconds

log = logging.getLogger(__name__)
MAX_CAPTION_WORDS = 12
MIN_PAN_SECONDS = 2.5  # a shot shorter than this only zooms, with no sideways drift
MAX_PAN_SHARE = 0.03  # sideways drift at its quickest: this share of the frame width per second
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
VIDEO_OUT = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k"]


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


def concat(parts: list[Path], out_path: Path, audio: Path | None = None) -> None:
    """The parts joined without re-encoding. With `audio` (the whole narration the parts were cut from), the joined sound is
    replaced by one encode of it: each part's own AAC encode starts and ends with a small overshoot, and joined they put peaks
    near 0 dBFS into the finished video (16 Dec: -0.3 dBTP measured where the narration itself peaked under -3)."""
    listing = out_path.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in parts), encoding="utf-8")
    if audio is None:
        _run(["-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", out_path.name], cwd=out_path.parent)
        return
    joined = out_path.with_name(out_path.stem + ".joined.mp4")
    _run(["-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", joined.name], cwd=out_path.parent)
    _run(["-i", joined.name, "-i", str(audio.resolve()), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
          "-shortest", out_path.name], cwd=out_path.parent)
    joined.unlink(missing_ok=True)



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


def _crop_filter(crop: tuple[float, float, float, float] | None) -> str:
    """ffmpeg filter (with a trailing comma) that keeps only the crop box of the picture; empty for None or a box too small to use."""
    if not crop:
        return ""
    x, y, w, h = (min(max(v, 0.0), 1.0) for v in crop)
    w, h = min(w, 1 - x), min(h, 1 - y)
    if w < 0.05 or h < 0.05:
        return ""
    return f"crop=w=iw*{w:.4f}:h=ih*{h:.4f}:x=iw*{x:.4f}:y=ih*{y:.4f},"


def _still(i: int, width: int, height: int, length: float, direction: int, crop: tuple[float, float, float, float] | None = None) -> str:
    """A photo, slowly pushed in (or out). A photo whose shape does not fill the frame sits on a blurred copy of itself.

    Moves ease in and out. A shot under 2.5 s only zooms (in or out, as `direction` says). A picture wider than the frame may drift sideways, but never
    faster than 3% of the frame width per second at its quickest, and not at all in a vertical frame or a short shot: the
    frame shows the middle of the crop box (the whole picture when there is none).
    """
    if height > width:
        fit = f"scale=-2:{round(height * 1.04)}"
    else:
        fit = f"scale={round(width * 1.1)}:{round(height * 1.1)}:force_original_aspect_ratio=decrease"
    p = f"min(t/{length:.4f},1)"
    ease = f"({p}*{p}*(3-2*{p}))"  # smoothstep: 0 -> 1, slow at both ends
    amount = 0.08 * min(1.0, length / 4)
    # slow zoom, ease-in-out, time-based so it is smooth: zoompan jitters
    # shortcut: scale on whole even pixels, so the zoom moves in steps of about one pixel; upgrade if it ever looks steppy
    zoom = f"(1+{amount:.4f}*{ease})" if direction > 0 else f"(1+{amount:.4f}*(1-{ease}))"
    fit += f",scale=w='2*trunc(iw*{zoom}/2)':h=-2:eval=frame"
    # a sideways drift of at most MAX_PAN_SHARE * width * length / 1.5 in total: smoothstep peaks at 1.5x its average speed
    reach = 0.0 if (height > width or length < MIN_PAN_SECONDS) else MAX_PAN_SHARE * width * length / 3
    x = f"(W-w)/2+if(gt(w,W),clip({direction}*{reach:.2f}*(1-2*{ease}),-(w-W)/2,(w-W)/2),0)"
    return (
        f"[{i}:v]{_crop_filter(crop)}split[a{i}][b{i}];"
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
        return motion.still_segment(shot.clip, length, size, out, previous, i, shot.description, shot.crop)
    except Exception:
        log.warning("depth motion failed for %s, using the plain zoom", shot.clip, exc_info=True)
        return None


FADE = 0.4  # seconds a soft cross-fade between two shots lasts
FADE_EVERY = 4  # about one cut in this many is a cross-fade in the long video


def _fades(shots: list[Shot], vertical: bool) -> set[int]:
    """Indexes of shots that cross-fade into the next one: every FADE_EVERYth cut of the long video, never two in a row."""
    if vertical:
        return set()
    return {i for i in range(FADE_EVERY - 1, len(shots) - 1, FADE_EVERY)
            if shots[i].end - shots[i].start >= 1.0 and shots[i + 1].end - shots[i + 1].start >= 2 * FADE}


def moves_file(video: Path) -> Path:
    """Where render_window saves the camera move of each shot of `video` (a list, None for a card or a video clip)."""
    return video.with_name(f"{video.stem}.moves.json")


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
    moves: list[str | None] = []  # the camera move of each shot, saved beside the video for the quality checks
    fades = _fades(shots, vertical)
    for i, shot in enumerate(shots):
        length = shot.end - shot.start + (FADE if i in fades else 0.0)  # a fading shot runs on under the next one
        timing = f"trim=duration={length:.4f},setpts=PTS-STARTPTS"
        moves.append(None)
        if shot.clip is None:
            inputs += ["-f", "lavfi", "-i", f"color=c={BACKGROUND}:s={width}x{height}:r=30"]
        elif shot.clip.suffix.lower() in STILLS:
            moving = _moving_still(shot, i, (width, height), length, work / f"{out_path.stem}.motion{i}.mp4", last_move)
            if moving is None:  # no depth model, an error, or a map: the plain zoom below
                inputs += ["-loop", "1", "-framerate", "30", "-i", shot.clip.resolve()]
                chains.append(_still(i, width, height, length, 1 if i % 2 == 0 else -1, shot.crop))
                moves[i] = "zoom_in" if i % 2 == 0 else "zoom_out"
                continue
            last_move = moves[i] = moving[1]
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
    graph, parts, i = list(chains), [], 0
    while i < len(shots):
        if i in fades:
            graph.append(f"[v{i}][v{i + 1}]xfade=transition=fade:duration={FADE}:offset={shots[i].end - shots[i].start:.4f}[x{i}]")
            parts.append(f"[x{i}]")
            i += 2
        else:
            parts.append(f"[v{i}]")
            i += 1
    graph.append("".join(parts) + f"concat=n={len(parts)}:v=1:a=0[base]")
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
    moves_file(out_path).write_text(json.dumps(moves), encoding="utf-8")
