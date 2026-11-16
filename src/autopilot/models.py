from dataclasses import asdict, dataclass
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


@dataclass
class Script:
    topic: str
    title: str
    description: str
    tags: list[str]
    thumbnail_text: str
    sections: list[Section]
    shorts: list[int]  # section indexes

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
            if not all(isinstance(i, int) and not isinstance(i, bool) for i in shorts):
                raise ValueError("shorts must be ints")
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
                )
                for s in _check(d["sections"], list, "sections")
            ]
            return cls(
                d["topic"], d["title"], d["description"], list(tags),
                d["thumbnail_text"], sections, list(shorts),
            )
        except (KeyError, TypeError) as e:
            raise ValueError(f"invalid script: {e!r}") from e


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
