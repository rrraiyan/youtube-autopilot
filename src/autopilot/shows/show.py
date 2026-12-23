"""A show folder: series/<slug>/ with show.json (genre, language, look, lead), bible.md (story rules and cast),
cast.json (voices and art), places/ (painted rooms), characters/ (painted faces) and episodes/.

The Bangla comedy predates show.json: without one, a folder is read as that show (comedy, Bangla, code-drawn rigs)."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from autopilot.shows.genres import genre

SERIES = Path("series")
LANGUAGES = {"bangla": "Dhaka colloquial Bangla in Bangla script, English words in Latin letters",
             "english": "natural spoken English"}


@dataclass
class Show:
    dir: Path
    name: str = ""
    genre: str = "comedy"
    language: str = "bangla"
    look: str = ""
    lead: str = ""
    premise: str = ""
    art: str = "painted"  # "painted" (AI-painted, from characters/) or "rig" (code-drawn, Bangla comedy only)
    faces: list[str] = field(default_factory=list)

    @property
    def slug(self) -> str:
        return self.dir.name

    @property
    def bible(self) -> Path:
        return self.dir / "bible.md"

    @property
    def cast(self) -> Path:
        return self.dir / "cast.json"

    @property
    def places(self) -> Path:
        return self.dir / "places"

    @property
    def characters(self) -> Path:
        return self.dir / "characters"

    @property
    def profile(self) -> dict:
        return genre(self.genre)

    @property
    def speech(self) -> str:
        return LANGUAGES.get(self.language, LANGUAGES["english"])

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        data = {k: getattr(self, k) for k in ("name", "genre", "language", "look", "lead", "premise", "art", "faces")}
        (self.dir / "show.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load(path: Path | str) -> Show:
    d = Path(path)
    if d.suffix:  # a file inside the show (bible.md, cast.json): use its folder
        d = d.parent
    f = d / "show.json"
    if not f.exists():
        return Show(d, name="Bangla comedy", genre="comedy", language="bangla", lead="Tahsin", art="rig",
                    faces=["neutral", "happy", "smug", "angry", "shocked", "worried", "sad", "bored", "embarrassed"])
    data = json.loads(f.read_text(encoding="utf-8"))
    s = Show(d, **{k: v for k, v in data.items() if k in Show.__dataclass_fields__ and k != "dir"})
    if not s.faces:
        s.faces = list(s.profile["faces"])
    if not s.look:
        s.look = s.profile["look"]
    return s


def all_shows() -> list[Show]:
    return [load(d) for d in sorted(SERIES.iterdir()) if d.is_dir() and (d / "bible.md").exists()] if SERIES.exists() else []
