import json
import re
import shutil
from dataclasses import asdict
from pathlib import Path

from autopilot.models import Clip, Issue, Script, Source


def slugify(topic: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:60].strip("-") or "video"


DESCRIPTION_LIMIT = 5000
STOCK_SITES = {"pixabay.com": "Pixabay", "pexels.com": "Pexels"}
SHARED = ["Stock video: Pixabay", "Stock video: Pexels", "Public domain images: Wikimedia Commons"]


def _shared_credit(clip: Clip) -> str | None:
    for site, name in STOCK_SITES.items():
        if site in clip.page_url:
            return f"Stock video: {name}"
    if "commons.wikimedia.org" in clip.page_url and re.search(r"\((Public domain|CC0)", clip.author):
        return SHARED[2]
    return None


def _short_author(author: str) -> str:
    return author if len(author) <= 80 else author[:79] + "…"


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def write_package(
    out_dir: Path, script: Script, sources: list[Source], clips: list[Clip | None], issues: list[Issue],
    llm_calls: int = 0, outputs: list[dict] | None = None, music: str | None = None,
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
    description = f"{script.description}\n\nSources:\n" + "\n".join(s.url for s in sources if s.url in cited)
    if credits:
        description += "\n\nFootage:\n" + "\n".join(credits)
    if music:  # the owner adds the real credit here if the track's licence needs one
        description += f"\n\nMusic: {music}"
    if len(description) > DESCRIPTION_LIMIT:  # YouTube rejects longer ones; the caller's list is what the run reports
        issues.append(Issue("limits", f"description is {len(description)} characters, YouTube allows {DESCRIPTION_LIMIT}"))
    _write_json(out_dir / "script.json", script.to_dict())
    _write_json(out_dir / "issues.json", [asdict(i) for i in issues])
    _write_json(out_dir / "metadata.json", {
        "title": script.title,
        "description": description,
        "tags": script.tags,
        "thumbnail_text": script.thumbnail_text,
        "altered_or_synthetic": True,
        "llm_calls": llm_calls,
        **({"music": music} if music else {}),
        "outputs": outputs or [],  # every video file made, with its role: the engine reads this, never guesses names
    })
