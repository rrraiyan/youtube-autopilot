"""Next-episode ideas for a show, from its bible, the episodes made so far and the comments on them. Claude writes them.

    python -m autopilot.sitcom.dashboard ideas <show>   (the PC watcher runs this when the dashboard asks)
"""
import json
from pathlib import Path

from autopilot.shows.show import Show

COUNT = 4
PROMPT = """You are the head writer of "{name}", a {genre} web series for YouTube (episodes of 2 to 3 minutes,
dialogue-driven, 1 to 3 scenes; every episode builds to {engine}).

THE SHOW'S BIBLE:
{bible}

EPISODES SO FAR, oldest first, with the team's comments on each:
{episodes}

IDEAS ALREADY OFFERED (do not repeat them; the team set aside the ones marked dismissed):
{offered}

Pitch the next {count} episodes. Each one must:
- follow on from the story so far (continuity, running threads, what the lead wants), and act on the team's comments;
- where YouTube results are given, lean towards the characters and situations people kept watching (the share watched counts more
  than views), without repeating an episode;
- be makeable: only the cast in the bible plus at most one new minor character, 1 to 3 places;
- be different from the others in this list (a different situation and a different character in the spotlight).
Answer as JSON only: {{"ideas": [{{"title": "<short title>", "pitch": "<2 or 3 plain English sentences: the situation,
the turn, how it ends>", "why": "<one line: what in the story or the comments this builds on>"}}]}}"""


def local_episodes(show: Show) -> list[dict]:
    """Episodes saved in the show folder (made before the dashboard existed)."""
    out = []
    for f in sorted((show.dir / "episodes").glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"title": d.get("title", f.stem), "brief": d.get("logline", ""), "status": "made", "comments": []})
    return out


def describe(episodes: list[dict]) -> str:
    lines = []
    for i, e in enumerate(episodes, 1):
        lines.append(f"{i}. {e.get('title') or '(untitled)'} [{e.get('status', '')}]: {str(e.get('brief', ''))[:500]}")
        if e.get("results"):
            lines.append(f"   - on YouTube: {str(e['results'])[:600]}")
        lines += [f"   - comment from {c.get('author', '?')}: {str(c.get('text', ''))[:400]}" for c in e.get("comments", [])]
    return "\n".join(lines) or "(none yet: this will be the first episode)"


def check(answer) -> list[str]:
    ideas = answer.get("ideas") if isinstance(answer, dict) else None
    if not isinstance(ideas, list) or len(ideas) != COUNT:
        return [f"give exactly {COUNT} ideas"]
    p = []
    for i, x in enumerate(ideas, 1):
        if not isinstance(x, dict) or not str(x.get("title", "")).strip() or len(str(x.get("pitch", "")).split()) < 12:
            p.append(f"idea {i} needs a title and a pitch of 2 or 3 sentences")
    if len({str(x.get("title", "")).strip().lower() for x in ideas if isinstance(x, dict)}) < len(ideas):
        p.append("titles must differ")
    return p


def suggest(llm, show: Show, context: dict) -> list[dict]:
    from autopilot.writers_room import ask_json
    seen = {str(e.get("title", "")).strip().lower() for e in context.get("episodes", [])}
    episodes = [e for e in local_episodes(show) if str(e["title"]).strip().lower() not in seen] + list(context.get("episodes", []))
    offered = "\n".join(f"- {i.get('title')} ({i.get('status')})" for i in context.get("ideas", [])) or "(none)"
    g = show.profile
    answer = ask_json(llm, PROMPT.format(name=show.name, genre=g["label"].lower(), engine=g["engine"], count=COUNT,
                                         bible=show.bible.read_text(encoding="utf-8")[:12000],
                                         episodes=describe(episodes), offered=offered), check)
    return [{"title": str(x["title"]).strip()[:200], "pitch": str(x["pitch"]).strip()[:1500], "why": str(x.get("why", "")).strip()[:600]}
            for x in answer["ideas"]]
