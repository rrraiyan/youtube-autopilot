from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Source:
    url: str
    title: str
    text: str


@dataclass
class Claim:
    text: str
    source_url: str
    quote: str


@dataclass
class Section:
    narration: str
    visual_query: str
    claims: list[Claim]
    heading: str = ""  # 2 to 5 words shown on screen when the section starts; optional
    shots: list[str] = field(default_factory=list)  # one picture description per sentence; optional
    beats: list[dict] = field(default_factory=list)  # data scenes; see BEAT_TYPES


# A data beat is {"type": one of these, ...}: its values and the source quote for each value. Lane D fixes the other keys.
BEAT_TYPES = ("compare_bars", "counter", "timeline", "process", "map_route")


@dataclass
class Concept:
    """What the script must deliver, chosen before it is written."""
    hook: str = ""
    question: str = ""  # the one open question that runs through the video
    reveals: list[str] = field(default_factory=list)


@dataclass
class Short:
    opening: str  # the first words of the sentence the Short starts on
    hook: str = ""  # 2 to 6 words for the opening card; empty means the thumbnail text


@dataclass
class Reel:
    """A standalone vertical video written as its own mini-story: hook, open question, payoff, cliffhanger."""
    title: str
    hook: str  # spoken first; variant A, the one that is rendered
    hook_variants: list[str]  # two other openings, kept in metadata.json for manual A/B tests
    lines: list[str]  # the sentences between the hook and the cliffhanger
    shots: list[str]  # one picture description per spoken sentence (hook and cliffhanger included)
    cliffhanger: str  # the last spoken line: points to the next part or the full video
    part: int = 0  # 1-based, set by position
    of: int = 0
    beats: list[dict] = field(default_factory=list)  # data scenes; see BEAT_TYPES

    def spoken(self) -> str:
        """Everything the voice says, in order, each part closed with a full stop if it has no end mark."""
        return " ".join(_closed(t) for t in [self.hook, *self.lines, self.cliffhanger])

    def label(self) -> str:
        return f"Part {self.part}/{self.of}"

    @classmethod
    def from_dict(cls, d: dict) -> "Reel":
        if not isinstance(d, dict):
            raise ValueError("each reel must be an object")
        try:
            return cls(
                _check(d["title"], str, "title"), _check(d["hook"], str, "hook"), _strings(d.get("hook_variants", []), "hook_variants"),
                _strings(d["lines"], "lines"), _strings(d["shots"], "shots"), _check(d["cliffhanger"], str, "cliffhanger"),
                _check(d.get("part", 0), int, "part"), _check(d.get("of", 0), int, "of"), _beats(d.get("beats", [])),
            )
        except KeyError as e:
            raise ValueError(f"invalid reel: missing {e}") from e


def _closed(text: str) -> str:
    text = text.strip()
    return text if text[-1:] in ".!?" or not text else text + "."


@dataclass
class Script:
    topic: str
    title: str
    description: str
    tags: list[str]
    thumbnail_text: str
    sections: list[Section]
    shorts: list[Short]
    reels: list[Reel] = field(default_factory=list)  # standalone vertical videos; empty: Shorts are cut from the long video
    concept: Concept = field(default_factory=Concept)

    def narration(self) -> str:
        return "\n\n".join(s.narration for s in self.sections)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Script":
        try:
            for key in ("topic", "title", "description", "thumbnail_text"):
                _check(d[key], str, key)
            tags = _check(d["tags"], list, "tags")
            shorts = _check(d["shorts"], list, "shorts")
            if not all(isinstance(t, str) for t in tags):
                raise ValueError("tags must be strings")
            sections = [
                Section(
                    _check(s["narration"], str, "narration"),
                    _check(s["visual_query"], str, "visual_query"),
                    [
                        Claim(
                            _check(c["text"], str, "text"),
                            _check(c["source_url"], str, "source_url"),
                            _check(c["quote"], str, "quote"),
                        )
                        for c in _check(s["claims"], list, "claims")
                    ],
                    _check(s.get("heading", ""), str, "heading"),
                    _strings(s.get("shots", []), "shots"),
                    _beats(s.get("beats", [])),
                )
                for s in _check(d["sections"], list, "sections")
            ]
            c = _check(d.get("concept", {}), dict, "concept")
            concept = Concept(_check(c.get("hook", ""), str, "hook"), _check(c.get("question", ""), str, "question"),
                              _strings(c.get("reveals", []), "reveals"))
            return cls(
                d["topic"], d["title"], d["description"], list(tags),
                d["thumbnail_text"], sections, [_short(x, sections) for x in shorts],
                [Reel.from_dict(r) for r in _check(d.get("reels", []), list, "reels")], concept,
            )
        except (KeyError, TypeError) as e:
            raise ValueError(f"invalid script: {e!r}") from e


def _short(value, sections: list[Section]) -> Short:
    if isinstance(value, dict):
        return Short(_check(value["opening"], str, "opening"), _check(value.get("hook", ""), str, "hook"))
    if isinstance(value, int) and not isinstance(value, bool):  # old packages: a section index
        in_range = 0 <= value < len(sections)  # an index out of range gets an empty opening, which the limits check reports
        from autopilot.timeline import split_sentences  # here, not at the top: timeline imports this module

        first = (split_sentences(sections[value].narration) or [""])[0] if in_range else ""
        return Short(" ".join(first.split()[:6]))
    raise ValueError("each short must be an object or a section number")


def _strings(value, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{name} must be a list of strings")
    return list(value)


def _beats(value) -> list[dict]:
    """Beats are optional graphics: a malformed one is dropped, never a reason to reject the whole script."""
    if not isinstance(value, list):
        return []
    return [dict(b) for b in value if isinstance(b, dict) and b.get("type") in BEAT_TYPES]


def _check(value, kind: type, name: str):
    if not isinstance(value, kind):
        raise ValueError(f"{name} must be {kind.__name__}")
    return value


@dataclass
class Issue:
    check: str
    detail: str


@dataclass
class Clip:
    path: Path
    page_url: str
    author: str
    seconds: float = 0.0  # length as the stock site reports it (whole seconds); 0 if unknown
    tags: frozenset[str] = frozenset()  # words describing the clip, for matching it to what is said
