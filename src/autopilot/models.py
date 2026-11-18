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


@dataclass
class Short:
    opening: str  # the first words of the sentence the Short starts on
    hook: str = ""  # 2 to 6 words for the opening card; empty means the thumbnail text


@dataclass
class Script:
    topic: str
    title: str
    description: str
    tags: list[str]
    thumbnail_text: str
    sections: list[Section]
    shorts: list[Short]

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
                )
                for s in _check(d["sections"], list, "sections")
            ]
            return cls(
                d["topic"], d["title"], d["description"], list(tags),
                d["thumbnail_text"], sections, [_short(x, sections) for x in shorts],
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
