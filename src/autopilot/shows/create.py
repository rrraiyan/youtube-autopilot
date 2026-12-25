"""A new show from a few lines: Claude (the owner's plan, no Gemini allowance) writes the show's bible, cast and places
from the name, genre, premise and character notes; then every character is painted (master + faces) for approval.

    python -m autopilot.shows.create --slug night-guard --name "Night Guard" --genre horror --language bangla \\
        --premise "..." --characters "Rafi, 30s night guard, nervous ..."
"""
import argparse
import json
import re
import sys
from pathlib import Path

from autopilot.shows.genres import GENRES, genre
from autopilot.shows.show import SERIES, Show

# Gemini speech voices and their character, from Google's speech-generation guide (checked 2025; names unchanged since)
VOICES = {"Zephyr": "bright, female", "Puck": "upbeat, male", "Charon": "informative, male", "Kore": "firm, female",
          "Fenrir": "excitable, male", "Leda": "youthful, female", "Orus": "firm, male", "Aoede": "breezy, female",
          "Callirrhoe": "easy-going, female", "Autonoe": "bright, female", "Enceladus": "breathy, male",
          "Iapetus": "clear, male", "Umbriel": "easy-going, male", "Algieba": "smooth, male", "Despina": "smooth, female",
          "Erinome": "clear, female", "Algenib": "gravelly, male", "Rasalgethi": "informative, male",
          "Laomedeia": "upbeat, female", "Achernar": "soft, female", "Alnilam": "firm, male", "Schedar": "even, male",
          "Gacrux": "mature, female", "Pulcherrima": "forward, female", "Achird": "friendly, male",
          "Zubenelgenubi": "casual, male", "Vindemiatrix": "gentle, female", "Sadachbia": "lively, male",
          "Sadaltager": "knowledgeable, male", "Sulafat": "warm, female"}
TTS_MODEL = "gemini-3.8-flash-tts"

PROMPT = """You are the show-runner creating a new 2D animated web series for YouTube (episodes of 2 to 3 minutes,
dialogue-driven, 1 to 3 scenes each). Build the series from the owner's notes below. Keep everything they asked for;
invent only what is missing, in the spirit of the genre.

NAME: {name}
GENRE: {genre} ({engine} is what each episode builds to)
LANGUAGE OF THE DIALOGUE: {speech}
PREMISE: {premise}
CHARACTERS (the owner's notes): {characters}
LOOK: {look}

Answer as JSON only:
{{"lead": "<the main character's first name>",
  "look": "<one line: the visual style for every picture, keep the owner's if given>",
  "bible": "<markdown with exactly these sections: ## Format, ## Language, ## Story (the lead's long-term want and what
             stands in the way), ## Tone, ## Cast (one line per character: **Name** (other names they are called):
             who they are, how they talk), ## Places (3 to 5 lines: - **key**: what it looks like; key is one lowercase
             word or words joined by _), ## Themes, ## Never (what the show never does)>",
  "characters": [{{"key": "<lowercase first name>", "name": "<Name>", "aliases": ["<every name others use for them>"],
                   "look": "<visual description for a painter: age, build, face, hair, clothes with colours, one prop>",
                   "voice": "<one of the voices below, fitting their age, gender and manner; no two characters share one>",
                   "style": "[<how the voice actor should sound: age, accent, manner>]",
                   "height": <on-screen height in pixels, 1250 to 1500, taller for adults>}}]}}
2 to 6 characters. VOICES: {voices}"""


def check(answer, language: str) -> list[str]:
    if not isinstance(answer, dict):
        return ["not a JSON object"]
    p = []
    bible = str(answer.get("bible", ""))
    for sec in ("## Cast", "## Places", "## Story"):
        if sec not in bible:
            p.append(f"bible is missing {sec}")
    chars = answer.get("characters") or []
    if not 2 <= len(chars) <= 6:
        p.append("2 to 6 characters")
    keys, voices = set(), set()
    for c in chars:
        k = str(c.get("key", ""))
        if not re.fullmatch(r"[a-z]{2,20}", k) or k in keys:
            p.append(f"character key '{k}' must be a unique lowercase first name")
        keys.add(k)
        if c.get("voice") not in VOICES or c.get("voice") in voices:
            p.append(f"{k}: voice must be one of the list and not shared")
        voices.add(c.get("voice"))
        if f"**{c.get('name')}" not in bible:
            p.append(f"{k}: **{c.get('name')}** is not in the bible's Cast")
        if not c.get("look"):
            p.append(f"{k}: no look")
    places = re.findall(r"\*\*([a-z_]+)\*\*\s*:", bible.split("## Places", 1)[-1].split("\n## ", 1)[0])
    if len(places) < 2:
        p.append("## Places needs 2 or more lines like - **key**: description")
    if str(answer.get("lead", "")).lower() not in keys:
        p.append("lead must be one of the characters")
    return p


def create(llm, slug: str, name: str, genre_name: str, language: str, premise: str, characters: str, look: str = "") -> Show:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", slug):
        raise ValueError("slug must be lowercase letters, digits and dashes")
    d = SERIES / slug
    if (d / "bible.md").exists():
        raise ValueError(f"{d} already exists")
    g = genre(genre_name)
    show = Show(d, name=name, genre=genre_name if genre_name in GENRES else "drama", language=language, premise=premise,
                art="painted", faces=list(g["faces"]), look=look or g["look"])
    from autopilot.writers_room import ask_json
    answer = ask_json(llm, PROMPT.format(name=name, genre=g["label"], engine=g["engine"], speech=show.speech, premise=premise,
                                         characters=characters or "(invent them)", look=show.look,
                                         voices=json.dumps(VOICES)), lambda a: check(a, language))
    show.lead, show.look = answer["lead"].capitalize(), answer.get("look") or show.look
    show.save()
    (d / "bible.md").write_text(answer["bible"].strip() + "\n", encoding="utf-8")
    cast = {"_note": f"made by autopilot.shows.create for {name}", "tts_model": TTS_MODEL, "characters": {
        c["key"]: {"art": f"characters/{c['key']}", "faces": show.faces, "height": int(c.get("height", 1400)),
                   "voice": c["voice"], "style": c["style"], "aliases": c.get("aliases") or [c["name"]], "look": c["look"]}
        for c in answer["characters"]}}
    (d / "cast.json").write_text(json.dumps(cast, ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "episodes").mkdir(exist_ok=True)
    return show


def paint_cast(show: Show, painter=None, log=print) -> None:
    from autopilot.shows import paint
    painter = painter or paint.Painter()
    cast = json.loads(show.cast.read_text(encoding="utf-8"))
    for key, c in cast["characters"].items():
        paint.paint_character(painter, show.dir, key, c["look"], show.look, show.faces, log=log)


def main(argv=None) -> int:
    from autopilot.claude_cli import ClaudeCLI
    ap = argparse.ArgumentParser(prog="autopilot.shows.create")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--genre", choices=sorted(GENRES), required=True)
    ap.add_argument("--language", choices=["bangla", "english"], default="bangla")
    ap.add_argument("--premise", required=True)
    ap.add_argument("--characters", default="")
    ap.add_argument("--look", default="")
    ap.add_argument("--no-paint", action="store_true")
    a = ap.parse_args(argv)
    show = create(ClaudeCLI("opus"), a.slug, a.name, a.genre, a.language, a.premise, a.characters, a.look)
    print(f"created {show.dir}", flush=True)
    if not a.no_paint:
        paint_cast(show, log=lambda m: print(m, flush=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
