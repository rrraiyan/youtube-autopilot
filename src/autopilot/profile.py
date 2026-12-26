"""A profile is a folder under profiles/: the channel or brand a video belongs to. Nothing about it is global."""
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from autopilot.timeline import LONG, REEL, Pacing

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ROOT / "profiles"  # one folder per channel or brand; folders starting with "_" are not profiles
# one voice engine per video, in order. gemini-3.8-flash-lite-tts is Google's replacement for gemini-3.1-flash-tts-preview (off on 30 January 2027)
DEFAULT_ENGINES = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "kokoro"]
EXAMPLE_CHARS = 1500
MAX_EXAMPLES = 3
TITLES_FILE = "top_titles.txt"  # written by `python -m autopilot.hooks`; one "views | title" line per title, best first
TITLES_SHOWN = 25  # the writer sees this many: enough to learn hook patterns, few enough to stay cheap
MAX_AI_IMAGES, MAX_AI_REEL_IMAGES = 30, 20  # new AI pictures per run: long video, all reels together
SHARED = "_shared.toml"  # settings every profile starts from; the profile's own keys win (see profiles/_shared.toml)
BANK_PADDING = ("photo", "close-up", "aerial view", "people", "illustration", "diagram")  # neutral: fits any topic


@dataclass
class Profile:
    folder: Path | None = None
    playbook: str = ""
    lessons: str = ""
    examples: list[str] = field(default_factory=list)
    kind: str = "channel"
    name: str = ""
    language: str = "en"
    audience: str = ""
    regions: list[str] = field(default_factory=lambda: ["US", "GB", "IN", "BD"])
    engine: str = "kokoro"
    kokoro_voice: str = "af_heart"
    engines: list[str] = field(default_factory=lambda: list(DEFAULT_ENGINES))  # voice order: Gemini models, then "kokoro"
    gemini_voice: str = "Charon"
    style_tags: str = ""  # e.g. "[low, tense, unhurried]", put before the text for the Gemini voices
    speed: float = 1.0
    style: str = ""
    ai_style: str = ""
    extra_image_sources: list[str] = field(default_factory=list)
    brand: dict = field(default_factory=dict)
    queries: list[str] = field(default_factory=list)  # [listen] queries: what to search YouTube for when mining hooks
    titles: list[str] = field(default_factory=list)  # recently top-viewed titles, best first
    long_pacing: Pacing = LONG
    reel_pacing: Pacing = REEL
    max_ai_images: int = MAX_AI_IMAGES
    max_ai_reel_images: int = MAX_AI_REEL_IMAGES
    reel_count: int | None = None  # [reels] count: exactly this many reels; None keeps the default 3 to 5
    bank_padding: list[str] = field(default_factory=lambda: list(BANK_PADDING))  # [visuals] bank_padding: backup search angles
    caption_look: str = "classic"  # [captions] look: classic, signature or marker (autopilot.captions.LOOKS)
    music_mood: str = ""  # [music] mood: words for the free-licence music search, e.g. "calm ambient space"
    picture_rules: str = ""  # the playbook's "## Pictures" section: given to the picture director and judge
    text_overlays: bool = True  # [visuals] text_overlays: false = no titles, headings, numbers or hooks written over the pictures
    concept: bool = False  # [script] concept: plan hook, question, three reveals and data beats before writing
    raw: dict = field(default_factory=dict)  # the whole toml, so unknown keys are kept

    def brief(self) -> str:
        """The text the writer and editor see: playbook, lessons, example scripts, brand constraints."""
        parts = [self.playbook]
        if self.lessons.strip():
            parts.append("## Lessons learned\n" + self.lessons.strip())
        if self.examples:
            shown = "\n\n---\n\n".join(e.strip()[:EXAMPLE_CHARS] for e in self.examples[:MAX_EXAMPLES])
            parts.append("## Examples to imitate in tone\n" + shown)
        if self.titles:
            parts.append(
                "## Titles that performed recently (views | title)\n"
                "Learn the hook patterns (a question, a number, an open loop). Never copy a title.\n"
                + "\n".join(self.titles[:TITLES_SHOWN])
            )
        if self.kind == "brand":
            lines = ["## Brand constraints"]
            for key, label in (("claims_allowed", "Claims allowed"), ("claims_forbidden", "Claims forbidden")):
                if self.brand.get(key):
                    lines.append(f"{label}: " + "; ".join(self.brand[key]))
            if self.brand.get("colours"):
                lines.append("Brand colours: " + ", ".join(self.brand["colours"]))
            parts.append("\n".join(lines))
        return "\n\n".join(parts)


def _merge(base: dict, over: dict) -> dict:
    """`over` on top of `base`, table by table (a profile that sets one [visuals] key keeps the shared others)."""
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _shared() -> dict:
    path = PROFILES / SHARED
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def picture_rules(playbook: str) -> str:
    """The playbook's "## Pictures" section without its heading ("" when there is none)."""
    m = re.search(r"^##\s+Pictures\s*$(.*?)(?=^##\s|\Z)", playbook, re.M | re.S)
    return m.group(1).strip() if m else ""


def available() -> list[str]:
    return sorted(p.name for p in PROFILES.iterdir() if p.is_dir() and not p.name.startswith("_") and (p / "profile.toml").is_file()) if PROFILES.is_dir() else []


def load_profile(name: str | None) -> Profile:
    """No name: the root playbook.md with today's defaults. Unknown name: exit with the list of profiles."""
    if not name:
        return _build(None, _shared(), (ROOT / "playbook.md").read_text(encoding="utf-8"), name)
    if name not in available():
        print(f"Unknown profile: {name}. Available: {', '.join(available())}", file=sys.stderr)
        raise SystemExit(2)
    folder = PROFILES / name
    own = tomllib.loads((folder / "profile.toml").read_text(encoding="utf-8"))
    return _build(folder, _merge(_shared(), own), (folder / "playbook.md").read_text(encoding="utf-8"), name, own)


def _build(folder: Path | None, data: dict, playbook: str, name: str | None, own: dict | None = None) -> Profile:
    """A Profile from the merged settings (shared, then the profile's own)."""
    voice, visuals, pacing = data.get("voice", {}), data.get("visuals", {}), data.get("pacing", {})
    defaults = Profile()
    lessons = folder / "lessons.md" if folder else None
    examples = sorted(e for e in (folder / "examples").glob("*.*") if e.name != TITLES_FILE) if folder and (folder / "examples").is_dir() else []
    titles_file = folder / "examples" / TITLES_FILE if folder else None
    titles = [t.strip() for t in titles_file.read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")] if titles_file and titles_file.is_file() else []
    return Profile(
        folder=folder,
        playbook=playbook,
        lessons=lessons.read_text(encoding="utf-8") if lessons and lessons.is_file() else "",
        examples=[e.read_text(encoding="utf-8") for e in examples if e.is_file()],
        kind=data.get("kind", defaults.kind),
        name=data.get("name", name or ""),
        language=data.get("language", defaults.language),
        audience=data.get("audience", ""),
        regions=data.get("regions", defaults.regions),
        engine=voice.get("engine", defaults.engine),
        kokoro_voice=voice.get("kokoro_voice", defaults.kokoro_voice),
        engines=voice.get("engines", defaults.engines),
        gemini_voice=voice.get("gemini_voice", defaults.gemini_voice),
        style_tags=voice.get("style_tags", defaults.style_tags),
        speed=voice.get("speed", defaults.speed),
        style=voice.get("style", ""),
        ai_style=visuals.get("ai_style", ""),
        extra_image_sources=visuals.get("extra_image_sources", []),
        brand=data.get("brand", {}),
        queries=data.get("listen", {}).get("queries", []),
        titles=titles,
        long_pacing=Pacing(pacing.get("shot_min", LONG.min_shot), pacing.get("shot_max", LONG.max_shot)),
        reel_pacing=Pacing(pacing.get("reel_shot_min", REEL.min_shot), pacing.get("reel_shot_max", REEL.max_shot)),
        max_ai_images=visuals.get("max_ai_images", MAX_AI_IMAGES),
        max_ai_reel_images=visuals.get("max_ai_reel_images", MAX_AI_REEL_IMAGES),
        reel_count=data.get("reels", {}).get("count"),
        concept=bool(data.get("script", {}).get("concept", False)),
        text_overlays=bool(visuals.get("text_overlays", True)),
        bank_padding=[str(w) for w in visuals.get("bank_padding", BANK_PADDING)],
        picture_rules=picture_rules(playbook),
        music_mood=str(data.get("music", {}).get("mood", "")),
        caption_look=str(data.get("captions", {}).get("look", "classic")),
        raw=own if own is not None else data,
    )
