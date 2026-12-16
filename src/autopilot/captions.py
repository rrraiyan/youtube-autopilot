"""Word-by-word (karaoke) captions as an ASS subtitle file: a few words on screen, the one being spoken in yellow."""
import os
import re
from pathlib import Path

from autopilot.align import Word, spread_words
from autopilot.timeline import Spoken

WHITE, YELLOW, BLACK = "&H00FFFFFF&", "&H0000FFFF&", "&H00000000&"  # ASS colours are blue-green-red
GROUP_WORDS = {False: 4, True: 3}  # most words on screen at once, by vertical?
GROUP_CHARS = {False: 32, True: 18}
WINDOWS_FONTS = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
FONTS = (  # (file, font name) in order of preference: bold sans
    (WINDOWS_FONTS / "ariblk.ttf", "Arial Black"),
    (WINDOWS_FONTS / "arialbd.ttf", "Arial"),
    (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), "DejaVu Sans"),
    (Path("/System/Library/Fonts/Supplemental/Arial Black.ttf"), "Arial Black"),
    (Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"), "Arial"),
)


# Bangla needs a font that has Bengali letters; the renderer (HarfBuzz in ffmpeg) then joins them into conjuncts.
# Linux: the Debian/Ubuntu package fonts-noto-core puts Noto Sans Bengali under /usr/share/fonts/truetype/noto.
BANGLA_FONTS = (
    (WINDOWS_FONTS / "Nirmala.ttc", "Nirmala UI"),
    (Path("/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf"), "Noto Sans Bengali"),
    (Path("/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf"), "Noto Sans Bengali"),
    (WINDOWS_FONTS / "kalpurush.ttf", "Kalpurush"),
)
BENGALI = re.compile("[ঀ-৿]")


def is_bangla(text: str) -> bool:
    return bool(BENGALI.search(text or ""))


def font(text: str = "") -> tuple[str, Path | None]:
    """The font name to ask for and the folder to look in (None: let the system choose); a Bangla font for Bangla text."""
    for file, name in (BANGLA_FONTS if is_bangla(text) else ()) + FONTS:
        if file.exists():
            return name, file.parent
    return "Arial", None


def font_file(text: str, candidates) -> Path | None:
    """The font file to draw `text` with: a Bangla font when the text has Bangla letters, else the first candidate found."""
    files = [f for f, _ in BANGLA_FONTS] if is_bangla(text) else []
    return next((f for f in [*files, *candidates] if f.exists()), None)


def _time(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def _clean(word: str) -> str:
    return word.replace("\\", "").replace("{", "(").replace("}", ")")


def groups(sentences: list[Spoken], vertical: bool) -> list[list[Word]]:
    """All the words, in runs of 2 to 4 (3 in vertical video) that never cross a sentence end."""
    out = []
    for s in sentences:
        words = s.words or spread_words(s.text, s.start, s.end)
        run: list[Word] = []
        for k, w in enumerate(words):
            run.append(w)
            chars = sum(len(x.text) + 1 for x in run)
            last = k == len(words) - 1
            stop = w.text[-1:] in ",;:.!?" and len(run) >= 2
            if last or stop or len(run) >= GROUP_WORDS[vertical] or (len(run) >= 2 and chars > GROUP_CHARS[vertical]):
                out.append(run)
                run = []
    return out


def karaoke_ass(sentences: list[Spoken], start: float, end: float, vertical: bool = False,
                low: list[tuple[float, float]] = ()) -> str:
    """The captions for the window [start, end) of the timeline; times in the file count from `start`.

    `low` are timeline spans (same clock as `start`/`end`), such as data scenes, where a vertical video's captions drop to the
    bottom of the frame; a group whose first word starts inside a span is drawn there. 16:9 captions already sit low."""
    width, height = (1080, 1920) if vertical else (1920, 1080)
    name, _ = font(" ".join(s.text for s in sentences if s.end > start and s.start < end))
    size, outline = (88, 8) if vertical else (74, 7)
    margin_v = round(height * (0.27 if vertical else 0.10))  # bottom edge: lower third for 16:9, about 70% down for 9:16
    low_style = f"Style: KaraokeLow,{name},{size},{WHITE},{WHITE},{BLACK},{BLACK},-1,0,0,0,100,100,0,0,1,{outline},0,2,60,60,{round(height * 0.06)},1"
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Karaoke,{name},{size},{WHITE},{WHITE},{BLACK},{BLACK},-1,0,0,0,100,100,0,0,1,{outline},0,2,60,60,{margin_v},1",
        *([low_style] if low and vertical else []),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    every = groups([s for s in sentences if s.end > start and s.start < end], vertical)
    for g, group in enumerate(every):
        style = "KaraokeLow" if vertical and any(a <= group[0].start < b for a, b in low) else "Karaoke"
        # the last word is held a moment, but never into the next group: overlapping lines would be stacked by the renderer
        hold = min(group[-1].end + 0.05, every[g + 1][0].start) if g + 1 < len(every) else group[-1].end + 0.05
        for k, word in enumerate(group):
            a = word.start
            b = group[k + 1].start if k + 1 < len(group) else hold  # no blink between words of a group
            a, b = max(a, start), min(b, end)
            if b - a < 0.02:
                continue
            text = " ".join(
                f"{{\\c{YELLOW}}}{_clean(w.text)}{{\\c{WHITE}}}" if i == k else _clean(w.text) for i, w in enumerate(group)
            )
            lines.append(f"Dialogue: 0,{_time(a - start)},{_time(b - start)},{style},,0,0,0,,{text}")
    return "\n".join(lines) + "\n"
