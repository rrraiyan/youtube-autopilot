"""Word-by-word (karaoke) captions as an ASS subtitle file: a few words on screen, the one being spoken in yellow."""
import os
import re
from dataclasses import dataclass
from pathlib import Path

from autopilot.align import Word, spread_words
from autopilot.timeline import Spoken

WHITE, YELLOW, BLACK = "&H00FFFFFF&", "&H0000FFFF&", "&H00000000&"  # ASS colours are blue-green-red
GROUP_WORDS = {False: 4, True: 3}  # most words on screen at once, by vertical?
GROUP_CHARS = {False: 32, True: 18}
WINDOWS_FONTS = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
ASSETS = Path(__file__).resolve().parents[2] / "assets" / "fonts"  # free (OFL) fonts kept in the repo, so cloud runs look the same
FONTS = (  # (file, font name) in order of preference: bold sans
    (WINDOWS_FONTS / "ariblk.ttf", "Arial Black"),
    (ASSETS / "ArchivoBlack-Regular.ttf", "Archivo Black"),  # 22 Dec: GitHub's machines have no Arial Black; this is the close match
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


@dataclass(frozen=True)
class Look:
    """A caption look: the channel's signature. Colours are ASS (&HAABBGGRR&)."""
    font: tuple = ()  # (file, name) tried before FONTS
    upper: bool = False
    size: tuple = (74, 88)  # 16:9, 9:16
    outline: tuple = (7, 8)
    shadow: int = 0
    back: str = BLACK  # shadow colour
    text: str = WHITE
    active: str = YELLOW
    active_tags: str = ""  # extra tags on the spoken word (e.g. a small pop)
    active_outline: str = ""  # a different outline colour and width on the spoken word, e.g. a highlighter mark
    spacing: int = 0


LOOKS = {
    # the original look: bold white words, the spoken one in yellow
    "classic": Look(),
    # tall condensed capitals, the spoken word in warm amber with a small pop and a soft shadow
    "signature": Look(font=(ASSETS / "Anton-Regular.ttf", "Anton"), upper=True, size=(92, 128), outline=(6, 7), shadow=4,
                      back="&H96000000&", active="&H0000B3FF&", active_tags="\\fscx112\\fscy112", spacing=1),
    # heavy words, the spoken one marked like a highlighter: dark letters on an amber band
    "marker": Look(font=(ASSETS / "ArchivoBlack-Regular.ttf", "Archivo Black"), size=(72, 100), outline=(6, 7), shadow=2,
                   back="&H96000000&", active="&H00141414&", active_outline="&H0000B3FF&,16"),
}
LOOK = {"name": "classic"}  # set once per run from the profile's [captions] look (set_look)


def set_look(name: str | None) -> str:
    """Use the named look for every caption of this run; an unknown or empty name keeps "classic". Returns the name used."""
    LOOK["name"] = name if name in LOOKS else "classic"
    return LOOK["name"]


def look() -> Look:
    return LOOKS[LOOK["name"]]


def font(text: str = "") -> tuple[str, Path | None]:
    """The font name to ask for and the folder to look in (None: let the system choose); a Bangla font for Bangla text."""
    first = () if is_bangla(text) or not look().font else (tuple(look().font),)
    for file, name in first + (BANGLA_FONTS if is_bangla(text) else ()) + FONTS:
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
    lk = look()
    name, _ = font(" ".join(s.text for s in sentences if s.end > start and s.start < end))
    size, outline = lk.size[vertical], lk.outline[vertical]
    margin_v = round(height * (0.27 if vertical else 0.10))  # bottom edge: lower third for 16:9, about 70% down for 9:16

    def style(label: str, margin: int) -> str:
        return (f"Style: {label},{name},{size},{lk.text},{lk.text},{BLACK},{lk.back},-1,0,0,0,100,100,{lk.spacing},0,1,"
                f"{outline},{lk.shadow},2,60,60,{margin},1")

    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        style("Karaoke", margin_v),
        *([style("KaraokeLow", round(height * 0.06))] if low and vertical else []),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    on = f"{{\\c{lk.active}{lk.active_tags}"
    off = f"{{\\c{lk.text}" + ("\\fscx100\\fscy100" if lk.active_tags else "")
    if lk.active_outline:
        colour, width_ = lk.active_outline.split(",")
        on += f"\\3c{colour}\\bord{width_}"
        off += f"\\3c{BLACK}\\bord{outline}"
    on, off = on + "}", off + "}"
    every = groups([s for s in sentences if s.end > start and s.start < end], vertical)
    for g, group in enumerate(every):
        kind = "KaraokeLow" if vertical and any(a <= group[0].start < b for a, b in low) else "Karaoke"
        # the last word is held a moment, but never into the next group: overlapping lines would be stacked by the renderer
        hold = min(group[-1].end + 0.05, every[g + 1][0].start) if g + 1 < len(every) else group[-1].end + 0.05
        for k, word in enumerate(group):
            a = word.start
            b = group[k + 1].start if k + 1 < len(group) else hold  # no blink between words of a group
            a, b = max(a, start), min(b, end)
            if b - a < 0.02:
                continue
            words = [_clean(w.text).upper() if lk.upper and not is_bangla(w.text) else _clean(w.text) for w in group]
            text = " ".join(f"{on}{w}{off}" if i == k else w for i, w in enumerate(words))
            lines.append(f"Dialogue: 0,{_time(a - start)},{_time(b - start)},{kind},,0,0,0,,{text}")
    return "\n".join(lines) + "\n"


def with_message(ass: str, sender: str, text: str, boxes: dict, start: float, end: float) -> str:
    """The same captions plus a phone message inside its drawn bubble, with the sender above it; drawn here for the same
    reason as the headline. boxes: "name" and "text", each (left, top, right, bottom) in the frame."""
    events = ""
    for part, words, size in (("name", sender, 60), ("text", text, 76)):
        left, top, right, bottom = boxes[part]
        width = int(re.search(r"PlayResX: (\d+)", ass)[1])
        colour = WHITE if part == "name" else BLACK
        events += (f"Dialogue: 2,{_time(start)},{_time(end)},Message,,{left},{width - right},0,,"
                   f"{{\\an5\\pos({(left + right) // 2},{(top + bottom) // 2})\\fs{size}\\c{colour}\\fn{font(words)[0]}}}{_clean(words)}\n")
    if "Style: Message" not in ass:
        style = f"Style: Message,{font(text)[0]},76,{BLACK},{BLACK},{BLACK},{BLACK},-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1"
        ass = ass.replace("\n\n[Events]", f"\n{style}\n\n[Events]", 1)
    return ass + events


def with_headline(ass: str, text: str, seconds: float) -> str:
    """The same captions plus a Short's hook in a box at the top for the first seconds, above the faces. Drawn as a caption,
    not with drawtext, because only the caption renderer joins Bangla conjuncts such as "ম্ম"."""
    name, _ = font(text)
    style = f"Style: Headline,{name},84,{WHITE},{WHITE},&H001C32B8,&H001C32B8,-1,0,0,0,100,100,0,0,3,16,0,8,90,90,100,1"
    ass = ass.replace("\n\n[Events]", f"\n{style}\n\n[Events]", 1)
    return f"{ass}Dialogue: 1,{_time(0)},{_time(seconds)},Headline,,0,0,0,,{_clean(text)}\n"
