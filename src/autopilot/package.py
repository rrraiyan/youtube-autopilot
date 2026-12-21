import json
import re
import shutil
from dataclasses import asdict
from pathlib import Path

from autopilot import calllog
from autopilot.models import Clip, Issue, Script, Source


def slugify(topic: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:60].strip("-") or "video"


DESCRIPTION_LIMIT = 5000
STOCK_SITES = {"pixabay.com": "Pixabay", "pexels.com": "Pexels"}
SHARED = [
    "Stock media: Pixabay", "Stock media: Pexels", "Public domain images: Wikimedia Commons",
    "Public domain images: museum collections",
]
MUSEUMS = ("metmuseum.org", "artic.edu")


def _shared_credit(clip: Clip) -> str | None:
    for site, name in STOCK_SITES.items():
        if site in clip.page_url:
            return f"Stock media: {name}"
    if "commons.wikimedia.org" in clip.page_url and re.search(r"\((Public domain|CC0)", clip.author):
        return SHARED[2]
    if any(site in clip.page_url for site in MUSEUMS) and re.search(r"\((Public domain|CC0)", clip.author):
        return SHARED[3]
    return None


def _short_author(author: str) -> str:
    """Shorten a long creator name; the "(licence, source)" ending is a legal credit and is always kept whole."""
    cut = author.rfind(" (") if author.endswith(")") else -1
    name, tail = (author[:cut], author[cut:]) if cut > 0 else (author, "")
    return (name if len(name) <= 80 else name[:79] + "…") + tail


def _grouped(credits: list[str]) -> list[str]:
    """Credit lines without their links, one per creator and licence: "ell brown (CC BY 2.0, Openverse) x5"."""
    names = [c.rsplit(" - ", 1)[0] for c in credits]
    seen = sorted(set(names), key=names.index)
    return [n + (f" x{names.count(n)}" if names.count(n) > 1 else "") for n in seen]


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def shots_json(shots: list, card_from: float | None = None) -> list[dict]:
    """A video's shots for shots.json: start, end, picture file name (None for a card), move, kind, crop.
    The move is chosen while rendering and is not kept, so it is None unless a Shot carries one. Shots that start at or
    after `card_from` (seconds) are the deliberate end card."""
    return [
        {
            "start": round(s.start, 3), "end": round(s.end, 3), "picture": s.clip.name if s.clip else None,
            "move": getattr(s, "move", None), "kind": s.kind, "crop": list(s.crop) if s.crop else None,
            **({"end_card": True} if card_from is not None and s.start >= card_from - 1e-6 else {}),
        }
        for s in shots
    ]


def write_package(
    out_dir: Path, script: Script, sources: list[Source], clips: list[Clip | None], issues: list[Issue],
    llm_calls: int = 0, outputs: list[dict] | None = None, music: str | None = None,
    picture_fallbacks: dict | None = None, relevance: dict | None = None, voice: dict | None = None,
    extra: dict | None = None, shots: dict[str, list[dict]] | None = None,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out_dir / "sources", ignore_errors=True)
    (out_dir / "sources").mkdir()
    for n, source in enumerate(sources):
        (out_dir / "sources" / f"{n}.txt").write_text(f"{source.url}\n\n{source.text}", encoding="utf-8")
    cited = {c.source_url for section in script.sections for c in section.claims}
    # credits the licence does not ask for (stock sites, public domain, CC0) share one line each kind, so the
    # description stays under YouTube's limit; every licence that needs a credit keeps its own line
    lines = [_shared_credit(c) or f"{_short_author(c.author)} - {c.page_url}" for c in clips if c]
    credits = sorted(set(lines), key=lines.index)
    credits = [x for x in credits if x not in SHARED] + [x for x in SHARED if x in credits]
    head = f"{script.description}\n\nSources:\n" + "\n".join(s.url for s in sources if s.url in cited)
    tail = (f"\n\nMusic: {music}" if "(CC" in music else f"\n\nMusic: {Path(music).stem}") if music else ""  # the owner adds the real credit here if the track's licence needs one
    description = head + ("\n\nFootage:\n" + "\n".join(credits) if credits else "") + tail
    if credits:  # every credit with its link, for a pinned comment when the description has no room for them
        (out_dir / "credits.txt").write_text("Footage:\n" + "\n".join(credits) + tail + "\n", encoding="utf-8")
    if len(description) > DESCRIPTION_LIMIT:  # one line per creator and licence, the links moved to the pinned comment
        description = head + "\n\nFootage (links to every picture in the pinned comment):\n" + "\n".join(_grouped(credits)) + tail
    if len(description) > DESCRIPTION_LIMIT:  # YouTube rejects longer ones; the caller's list is what the run reports
        issues.append(Issue("limits", f"description is {len(description)} characters, YouTube allows {DESCRIPTION_LIMIT}"))
    _write_json(out_dir / "script.json", script.to_dict())
    if shots is not None:  # video file name -> its shots; packages made before this existed have no shots.json
        _write_json(out_dir / "shots.json", shots)
    _write_json(out_dir / "issues.json", [asdict(i) for i in issues])
    models = calllog.LOG.write(out_dir)  # model_calls.json: every model attempt of this run (nothing when no model was called)
    _write_json(out_dir / "metadata.json", {
        "title": script.title,
        "description": description,
        "tags": script.tags,
        "thumbnail_text": script.thumbnail_text,
        "altered_or_synthetic": True,
        "llm_calls": llm_calls,
        **({"music": music} if music else {}),
        **({"picture_fallbacks": picture_fallbacks} if picture_fallbacks is not None else {}),
        **({"relevance": relevance} if relevance is not None else {}),
        **({"voice": voice} if voice is not None else {}),  # engine, voice name and how many TTS calls were made
        **({"models": models} if models else {}),  # per role and model: calls ok/failed, average and longest seconds
        "degraded": calllog.LOG.degraded(),  # every place the run went on in a weaker way (a skipped step, a fallback); [] when none
        **(extra or {}),  # e.g. "reels": every reel's hook variants for manual A/B tests
        "outputs": outputs or [],  # every video file made, with its role: the engine reads this, never guesses names
    })
