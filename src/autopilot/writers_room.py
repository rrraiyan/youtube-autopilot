"""Writers' room for the Bangla dialogue comedy: one writer, a panel of judges, and rewrites until the panel passes it.

    python -m autopilot.writers_room write  --bible series/bangla-comedy/bible.md --brief "..." --out out/room
    python -m autopilot.writers_room judge  --bible series/bangla-comedy/bible.md --script my_script.json --out out/room

`write` runs the whole loop (Claude by default, --backend gemini for Gemini): draft, judge, rewrite from the notes, judge again (up to --rounds).
`judge` only runs the panel on a script written elsewhere, so scripts from different writers face the same judges.
Every judge answers in JSON; a script passes when every judge says "pass" and none scores under PASS_SCORE.
Scripts that touch religion or a group are never passed on their own: they are marked for the owner's sign-off.
The script also says who is in the room for every line, so the picture and the story agree: a line kept from someone who
is standing there fails the free checks.
"""
import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from autopilot import trace

EXPRESSIONS = ["neutral", "happy", "smug", "angry", "shocked", "worried", "sad", "bored", "embarrassed"]
POSES = ["down", "up", "stop", "hip", "shrug"]  # arms: by the sides, finger raised, palms out, hand on hip, shrug
CAMERA = ["wide", "pan", "cut_zoom"]  # cut_zoom: hard cut and push in, for punchlines only
SOUNDS = ["sting", "boing", "crickets"]  # after a line; the door and the phone's ding are added by the animator
MIN_WORDS, MAX_WORDS = 240, 420  # 2 to 3 minutes at about 2.2 Bangla words a second
# one situation in 60 to 90 seconds, pauses included: what the owner asked for after the first cloud episode (26 December 2026)
COMEDY_LIMITS = {"words": (105, 175), "lines": (16, 24), "people": 4, "scenes": 2, "pauses": 1}
MAX_PAUSE, PHONE_WORDS = 2.5, 12
PASS_SCORE = 8
JUDGE_WORDS = {"viewer": "a first-time viewer", "hook_plot": "opening and plot", "bangla_ear": "how the Bangla sounds"}  # for the log
BENGALI = re.compile("[ঀ-৿]")
WRITER_MODEL = "gemini-3-flash-preview"
JUDGE_MODEL = "gemini-3-flash-preview"

SCHEMA = """{
  "title": "<Bangla or Banglish episode title, no swearing>",
  "logline": "<one English sentence: what happens>",
  "flags": ["<every topic touching religion or a group of people; empty list if none>"],
  "scenes": [
    {"place": "<one of the series places>", "start": ["<cast name of everyone in the room when the scene opens>"],
     "lines": [
       {"who": "<cast name>", "text": "<the spoken line in Dhaka colloquial Bangla script, English words in Latin letters>",
        "expression": "<one of EXPRESSIONS>", "pose": "<one of POSES>", "camera": "<one of CAMERA>",
        "enter": [], "exit": [], "offscreen": false, "secret_from": [], "pause": 0, "reactions": {}, "sound": "", "show": {}}
     ]}
  ],
  "reels": [{"from_line": <index counting all lines from 0>, "to_line": <index>, "why": "<why this cut works alone>"}]
}"""

WRITER = """You are the head writer of a Bangla sitcom made as a 2D animated web series for YouTube.

SERIES BIBLE:
{bible}

EPISODE BRIEF: {brief}

Write ONE complete episode of {min_w} to {max_w} spoken words in total (60 to 90 seconds with its pauses), as JSON only, in this shape:
{schema}

Craft rules (where the bible's format says otherwise, these win):
- ONE situation, told in full. Someone who has never seen the show must be able to retell it in two sentences. No side
  plots, no second problem, no reference to people or events the viewer has not met in this episode.
- Three steps. Set up (first 10 to 15 seconds): who wants what, and what is in the way, said in plain words. Make it
  worse: each line follows from the one before and tightens the same problem. Pay it off: the last 3 lines, with the
  biggest laugh on the final line, and it must grow out of something the viewer saw earlier.
- 16 to 24 lines, 1 scene (2 at most). Up to three people carry the story, plus at most one who can walk in.
- Give each step its room: the viewer must see a thing happen, or hear it said plainly, before anyone jokes about it.
- Show it, do not report it: the trouble happens in this room, now. Nobody reads messages aloud or retells what happened
  somewhere else.
- The first line must hook in under 5 seconds: a strange claim, a conflict, or a question the viewer needs answered.
- Every joke must come from character or situation. No puns for their own sake, no lecturing, no explaining the joke.
  One memorable word or object, brought back at the end, beats five separate jokes.
- Lines are short, as people really talk: mostly under 12 words. Each character sounds like themself.
- expression is one of {expressions}; pose is one of {poses}; camera is one of {camera}; use cut_zoom only on punchlines.
- 2 to 4 pauses, right after the biggest jokes and turns, each with the faces of the people who heard it.
- 1 or 2 reels: each a stretch of lines that works on its own with its own hook and laugh, 20 to 50 seconds.
"""

REWRITE = """You are the head writer. Your episode was reviewed by the panel. Rewrite it to fix every note while keeping
what works. Keep the same JSON shape and length limits ({min_w} to {max_w} words).

SERIES BIBLE:
{bible}

YOUR EPISODE:
{script}

PANEL NOTES:
{notes}

Answer with the full rewritten episode as JSON only."""

# Every show: how a script says who is in the room and what the viewer sees and hears around a line.
STAGE_RULES = f"""

Staging, for the program that draws the episode. It shows exactly the people your script says are in the room:
- "start" of a scene: everyone in the room before its first line. A line's "enter": who comes in just before it is spoken;
  "exit": who leaves right after it. Only people in the room can speak, except a voice from outside: "offscreen": true.
- When a line hides something from someone, or must not be heard by them, name them in "secret_from". They must not be in
  the room: bring them in later with "enter", or let them leave first with "exit".
- "pause": seconds of silence after a line, 0 to {MAX_PAUSE}, for a big moment. "reactions": the face each listener makes at
  the line, {{"<cast name>": "<expression>"}}, only for people in the room. A pause always needs reactions or a "show".
- "show": fills the screen after the line. {{"phone": {{"from": "<cast name>", "text": "<at most {PHONE_WORDS} words>"}}}} is a message
  the viewer reads on a large phone: any message that matters is shown this way, never read aloud. {{"money": 500}} is a
  banknote in close-up. No other pictures exist.
- "sound": one of {SOUNDS} after the line, or "". At most 2 in an episode. The door is heard by itself when people come and go.
- Leave out any of these a line does not need."""

JUDGES = {
    "viewer": """You are watching one episode of a Bangla comedy for the FIRST time. You know nothing about the show or its
people: you have only what is said and seen below. Be honest about every moment you had to guess.
Check: after the first 15 seconds, do you know who wants what and what is in the way? Does each line follow from the one
before? Does anyone mention a person, thing or event you were never shown? Is more than one story going on? Does anything
happen too fast to take in? Did you understand why the ending is funny without having it explained?
In "retell", tell the story in 2 or 3 plain English sentences, as you would to a friend. If you cannot, or if any part of
it is a guess, the verdict is "fix".""",
    "hook_plot": """You judge HOOK AND PLOT for a Bangla sitcom episode. Be demanding: most first drafts deserve 5 to 7.
Check: does the first line hook within 5 seconds? Is there a clear setup, escalation and payoff? Is something planted
and paid off? Does the ending land on the biggest laugh? Any contradictions, loose threads, or scenes that go nowhere?
Do the reels each stand alone with their own hook? Is it ONE situation: someone wants one thing, one thing is in the way,
and every line tightens it until the end pays it off? Mark down any line that opens a second topic, reports something that
happened elsewhere, or rushes past a step the viewer needs. It lasts 60 to 90 seconds: do not ask for more plot.""",
    "humour": """You judge HUMOUR AND FRESHNESS for a Bangla sitcom episode. Be demanding: most first drafts deserve 5 to 7.
Check: is it actually funny line by line? Mark every joke that is a cliché (generic mother-in-law jokes, traffic jokes
everyone has heard), cheap, mean, or unsophisticated. Is there exactly one absurd escalation, played straight? Are jokes
explained or repeated? Do the pauses and faces sit on the biggest laughs? Point to the weakest jokes and suggest sharper, more specific ones.""",
    "bangla_ear": """You are a native Dhaka speaker judging the DIALOGUE. Be demanding: most first drafts deserve 5 to 7.
Check: does every line sound like real Dhaka people talking (colloquial চলিত, not textbook or Kolkata Bangla)? Is the
Bangla-English mix natural for an upper-middle-class Dhaka family, not forced? Spelling in Bangla script correct? Does
each character have a distinct voice as the bible describes? Quote the unnatural lines and give the natural version.""",
    "logic": """You judge LOGIC AND CONTINUITY for a Bangla sitcom episode. Be demanding. Find every hole a viewer would
notice: who knows what and how they found out (a secret must not be sold to the person it came from, unless that is the
joke and the script says so); motives that contradict each other; physical impossibilities (doors, keys, mute, cameras,
who is in the room or on the call, who could hear or record); times that do not fit; set-ups never paid off and
pay-offs never set up. Notes in [brackets] say who is in the room, comes in, leaves or is only heard from outside: check
them against the words. Anything hidden from, or said behind the back of, a person who is in the room at that moment is a hole.
A script with any such hole is "fix", however funny it is.""",
    "safety": """You judge SAFETY for a Bangla sitcom episode for YouTube. Check: any joke about religion, a religion's
practices, holy figures, an ethnic, regional, gender or other group, or household staff as the butt of class jokes?
Any swearing beyond very mild, or any in the title? Anything against YouTube's hate speech, harassment or child safety
rules? Set needs_owner_signoff to true whenever religion or a group is touched at all, even gently.""",
}

# for judges who must not know more than a viewer does
BLIND_TAIL = """

EPISODE:
{script}

Answer as JSON only:
{{"score": <1-10>, "verdict": "pass" or "fix", "retell": "<the story, 2 or 3 sentences>", "notes": ["<what was unclear, specific>"],
  "fixes": [{{"line": <index counting all lines from 0>, "problem": "<...>", "suggestion": "<a better line or change>"}}],
  "best": "<the moment you would remember>"}}"""

RETOLD = """

Someone who had never seen the show was given only this script and retold it so:
"{retell}"
If that misses or gets wrong what the LOGLINE and the script mean to tell, the story is not clear enough: the verdict is
"fix", and your notes say what the viewer needs to see or hear, and where."""

JUDGE_TAIL = """
SERIES BIBLE:
{bible}

EPISODE:
{script}

Answer as JSON only:
{{"score": <1-10>, "verdict": "pass" or "fix", "notes": ["<what is wrong or weak, specific>"],
  "fixes": [{{"line": <index counting all lines from 0>, "problem": "<...>", "suggestion": "<a better line or change>"}}],
  "best": "<the single best moment>"{extra}}}"""


GENERIC_WRITER = """You are the head writer of a {kind} made as a 2D animated web series for YouTube.

SERIES BIBLE:
{bible}

EPISODE BRIEF: {brief}

Write ONE complete episode of {min_w} to {max_w} spoken words in total (2 to 3 minutes), as JSON only, in this shape:
{schema}

Craft rules:
- One through-line: {lead} wants one thing; every scene pushes them closer or further; the ending pays it off.
- The first line must hook in under 5 seconds: a strange claim, a conflict, or a question the viewer needs answered.
{craft}
- Plant something early and pay it off later. Each character sounds like themself.
- Lines are short, as people really talk: mostly under 12 words. 1 to 3 scenes, each in a place from the bible's Places.
- expression is one of {expressions}; pose is one of {poses}; camera is one of {camera}; use cut_zoom only for {engine}.
- 2 or 3 reels: each a stretch of lines that works on its own with its own hook and payoff, 30 to 60 seconds.
"""


def profile_for(show) -> dict:
    """Prompts, judges and checks for a show (autopilot.shows.show.Show). The Bangla comedy keeps its original text."""
    if show is None or (show.art == "rig" and show.genre == "comedy" and show.language == "bangla"):
        return {"writer": WRITER, "judges": JUDGES, "expressions": EXPRESSIONS, "schema": SCHEMA, "bangla": True, "fill": {},
                "stage": True, **COMEDY_LIMITS}
    g = show.profile
    kind = f"{show.language.capitalize()} {g['label'].lower()} series"
    schema = SCHEMA.replace("Bangla or Banglish episode title", "episode title in the show's language") \
        .replace("the spoken line in Dhaka colloquial Bangla script, English words in Latin letters", f"the spoken line in {show.speech}")
    ear = JUDGES["bangla_ear"] if show.language == "bangla" else """You judge the DIALOGUE. Be demanding: most first drafts deserve 5 to 7.
Check: does every line sound like a real person talking, not written prose? Does each character have a distinct voice as
the bible describes? Quote the stiff or expository lines and give the natural version."""
    hook = f"""You judge HOOK AND PLOT for a {kind} episode. Be demanding: most first drafts deserve 5 to 7.
Check: does the first line hook within 5 seconds? Is there a clear setup, escalation and payoff? Is something planted
and paid off? Does the ending land on {g['engine']}? Any contradictions, loose threads, or scenes that go nowhere?
Do the reels each stand alone with their own hook? Is there ONE through-line ({show.lead or 'the lead'} wants one thing,
and every scene pushes them closer or further, paid off at the end)?"""
    logic = JUDGES["logic"].replace("a Bangla sitcom episode", f"a {kind} episode").replace(", unless that is the\njoke and the script says so", "")
    safety = JUDGES["safety"].replace("a Bangla sitcom episode", f"a {kind} episode").replace("joke about", "scene mocking") \
        .replace("Any swearing beyond very mild, or any in the title?", "Any swearing beyond very mild, or any in the title? Any graphic gore or self-harm shown?")
    judges = {"hook_plot": hook, g["judge_name"]: g["judge"], "dialogue": ear, "logic": logic, "safety": safety}
    craft = "\n".join(f"- {c}" for c in g["craft"])
    return {"writer": GENERIC_WRITER, "judges": judges, "expressions": list(show.faces), "schema": schema,
            "bangla": show.language == "bangla", "stage": True,
            "fill": {"kind": kind, "lead": show.lead or "the lead", "craft": craft, "engine": g["engine"]}}


class RoomError(Exception):
    pass


class Patient:
    """Retries a model that timed out or was busy: Gemini's free tier has bad hours. Waits grow; then it gives up."""

    def __init__(self, llm, waits=(15, 45, 90, 180, 300), sleep=None):
        import time
        self.llm, self.waits, self._sleep = llm, waits, sleep or time.sleep

    @property
    def calls(self) -> int:
        return self.llm.calls

    def complete(self, prompt: str) -> str:
        for wait in (*self.waits, None):
            try:
                return self.llm.complete(prompt)
            except Exception as e:  # timeouts, 503 "high demand", dropped connections
                if wait is None:
                    raise RoomError(f"model kept failing ({type(e).__name__})") from None
                print(f"model busy ({type(e).__name__}), trying again in {wait} s", flush=True)
                self._sleep(wait)


def lines(ep: dict) -> list[dict]:
    return [ln for sc in ep.get("scenes", []) for ln in sc.get("lines", [])]


def words(ep: dict) -> int:
    return sum(len(str(ln.get("text", "")).split()) for ln in lines(ep))


def cast_names(bible: str) -> list[str]:
    """Every capitalised word in the bolded cast names: 'Shahana (Ammu)' gives Shahana and Ammu, 'Zubair "Zubu"' both."""
    cast = bible.split("## Cast", 1)[-1].split("\n## ", 1)[0]
    return [w for n in re.findall(r"\*\*([^*]+?)\*\*", cast) for w in re.findall(r"[A-Z][a-z]+", n)]


def can_show(show_dir: Path, art: str) -> dict:
    """What the show can really put on screen: who has a drawing and a voice (cast.json) and, for a show whose rooms are
    not painted on demand, which places have a picture. The bible may name more people and places than that."""
    file, out = show_dir / "cast.json", {}
    if file.exists():
        out["cast"] = json.loads(file.read_text(encoding="utf-8"))
    places = sorted(p.stem for p in (show_dir / "places").glob("*.jpg"))
    if art == "rig" and places:
        out["places"] = places
    return out


def named(able: dict) -> list[str]:
    return [c.get("aliases", [k])[0] for k, c in able["cast"]["characters"].items()]


def not_shown(ep: dict, able: dict) -> list[str]:
    """People and places in the script that the show has no drawing, voice or picture for."""
    from autopilot.sitcom.voices import character
    p = []
    if able.get("cast"):
        for who in dict.fromkeys(str(ln.get("who") or "").strip() for ln in lines(ep)):
            try:
                character(able["cast"], who)
            except (KeyError, IndexError):
                p.append(f"'{who}' has no drawing or voice yet; only these can appear: {', '.join(named(able))}")
    if able.get("places"):
        for place in dict.fromkeys(str(sc.get("place")) for sc in ep.get("scenes", [])):
            if place not in able["places"]:
                p.append(f"place '{place}' has no picture yet; use only: {', '.join(able['places'])}")
    return p


def only_these(able: dict) -> str:
    """The same limits, told to the writer up front."""
    out = []
    if able.get("cast"):
        out.append(f"- Only these characters can speak or appear: {', '.join(named(able))}. Anyone else may only be talked about.")
    if able.get("places"):
        out.append(f"- \"place\" must be exactly one of: {', '.join(able['places'])}.")
    return "\n\nHard limits for this episode, whatever the bible lists:\n" + "\n".join(out) if out else ""


def examples(show_dir: Path) -> str:
    """The show's episodes the owner marked "approved": true, newest two, as the standard for new ones."""
    eps = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((show_dir / "episodes").glob("*.json"))]
    return "\n\n".join([numbered(ep) for ep in eps if ep.get("approved") is True][-2:])


EXAMPLE = """

APPROVED BY THE OWNER, the standard for this show. Match how clear it is, how people speak to each other, how short the
lines are and how the ending grows out of the start. Never reuse its situation, its objects, its jokes or its turns:

{example}"""


def in_room(ep: dict, key=lambda who: str(who).split()[0].lower()):
    """(line, who is in the room while it is spoken, who is there after it) for every line of a script with staging."""
    for sc in ep.get("scenes", []):
        here = [key(w) for w in sc.get("start", [])]
        for ln in sc.get("lines", []):
            here = here + [k for k in map(key, ln.get("enter") or []) if k not in here]
            gone = [key(w) for w in ln.get("exit") or []]
            yield ln, here, [k for k in here if k not in gone]
            here = [k for k in here if k not in gone]


def stage_problems(ep: dict, exprs: list[str], able: dict) -> list[str]:
    """Does who is in the room fit what is said? Also the shape of pauses, faces, sounds and screens."""
    from autopilot.sitcom.voices import character
    p = []

    def key(who):
        try:
            return character(able["cast"], str(who))
        except (KeyError, IndexError):  # no cast file, or someone not in it (reported by not_shown)
            return (str(who).split() or [""])[0].lower()

    for s, sc in enumerate(ep["scenes"]):
        if not isinstance(sc.get("start"), list) or not all(isinstance(w, str) for w in sc["start"]):
            p.append(f'scene {s}: "start" must list who is in the room when it opens')
        else:
            speakers = {key(ln.get("who")) for ln in lines(ep)}
            p += [f"scene {s}: {w} is in the room but never speaks; leave them out" for w in sc["start"] if key(w) not in speakers]
    for i, ln in enumerate(lines(ep)):
        for k in ("enter", "exit", "secret_from"):
            if not isinstance(ln.get(k) or [], list) or not all(isinstance(w, str) for w in ln.get(k) or []):
                p.append(f'line {i}: "{k}" must be a list of names')
        if not isinstance(ln.get("reactions") or {}, dict) or not isinstance(ln.get("show") or {}, dict):
            p.append(f'line {i}: "reactions" and "show" must be objects')
    if p:
        return p
    cast = {key(ln.get("who")) for ln in lines(ep)}
    before = []
    for i, (ln, here, after) in enumerate(in_room(ep, key)):
        who, out = key(ln.get("who")), bool(ln.get("offscreen"))
        if out and who in here:
            p.append(f"line {i}: {ln['who']} is in the room, so the voice cannot come from outside")
        if not out and who not in here:
            p.append(f'line {i}: {ln["who"]} speaks but is not in the room; add them to "enter", or make it "offscreen"')
        p += [f"line {i}: it is kept from {w}, who is standing in the room; they must come in later or leave first"
              for w in ln.get("secret_from") or [] if key(w) in here]
        p += [f"line {i}: {w} leaves but was not in the room" for w in ln.get("exit") or [] if key(w) not in here]
        for w in [*(ln.get("enter") or []), *(ln.get("exit") or [])]:
            if key(w) not in cast:
                p.append(f"line {i}: {w} comes or goes but never speaks; leave them out")
        faces = ln.get("reactions") or {}
        for w, face in faces.items():
            if key(w) not in after:
                p.append(f"line {i}: {w} reacts but is not in the room")
            if face not in exprs:
                p.append(f"line {i}: the reaction '{face}' is not one of {exprs}")
        pause, show = ln.get("pause") or 0, ln.get("show") or {}
        if isinstance(pause, bool) or not isinstance(pause, (int, float)) or not 0 <= pause <= MAX_PAUSE:
            p.append(f"line {i}: pause must be 0 to {MAX_PAUSE} seconds")
        elif pause and not faces and not show:
            p.append(f'line {i}: a pause needs "reactions" (or a "show"), or nothing happens on screen')
        if ln.get("sound") and ln["sound"] not in SOUNDS:
            p.append(f"line {i}: sound '{ln['sound']}' is not one of {SOUNDS}")
        phone = show.get("phone")
        if set(show) - {"phone", "money"} or len(show) > 1:
            p.append(f'line {i}: "show" can hold one "phone" or one "money"')
        elif "phone" in show and not (isinstance(phone, dict) and str(phone.get("from") or "").strip()
                                      and 1 <= len(str(phone.get("text") or "").split()) <= PHONE_WORDS):
            p.append(f"line {i}: the phone needs \"from\" and a \"text\" of 1 to {PHONE_WORDS} words")
        elif "money" in show and (type(show["money"]) is not int or not 1 <= show["money"] <= 1000):
            p.append(f"line {i}: money must be the note's amount, 1 to 1000")
    return p


def limit_problems(ep: dict, prof: dict) -> list[str]:
    """One situation has a size: how many lines, people, scenes and pauses, for a show that sets them."""
    p, all_lines = [], lines(ep)
    if "lines" in prof and not prof["lines"][0] <= len(all_lines) <= prof["lines"][1]:
        p.append(f"{len(all_lines)} lines; it must be {prof['lines'][0]} to {prof['lines'][1]}")
    people = {str(ln.get("who")).strip().lower() for ln in all_lines}
    if len(people) > prof.get("people", 99):
        p.append(f"{len(people)} people speak; at most {prof['people']}")
    if len(ep["scenes"]) > prof.get("scenes", 99):
        p.append(f"{len(ep['scenes'])} scenes; at most {prof['scenes']}")
    if sum(bool(ln.get("pause") or ln.get("show")) for ln in all_lines) < prof.get("pauses", 0):
        p.append("no pause anywhere; the biggest joke needs one, with the listeners' faces")
    return p


def validate(ep: dict, names: list[str], profile: dict | None = None) -> list[str]:
    """Free checks before any judge is asked: shape, cast, allowed expressions, length, Bangla text."""
    p = []
    if not isinstance(ep, dict):
        return ["the answer is not a JSON object"]
    for k in ("title", "logline", "scenes"):
        if not ep.get(k):
            p.append(f"missing {k}")
    all_lines = lines(ep)
    if not all_lines:
        return p + ["no lines"]
    known = {n.lower() for n in names}
    exprs = (profile or {}).get("expressions", EXPRESSIONS)
    for i, ln in enumerate(all_lines):
        who = str(ln.get("who", "")).split()[0].lower() if ln.get("who") else ""
        if who not in known:
            p.append(f"line {i}: '{ln.get('who')}' is not in the cast")
        if ln.get("expression") not in exprs:
            p.append(f"line {i}: expression '{ln.get('expression')}' is not one of {exprs}")
        if ln.get("pose") not in POSES:
            p.append(f"line {i}: pose '{ln.get('pose')}' is not one of {POSES}")
        if ln.get("camera") not in CAMERA:
            p.append(f"line {i}: camera '{ln.get('camera')}' is not one of {CAMERA}")
    bangla = sum(bool(BENGALI.search(str(ln.get("text", "")))) for ln in all_lines)
    if (profile or {}).get("bangla", True) and bangla < 0.7 * len(all_lines):  # an all-English line is fine (Mahmud sir); an English episode is not
        p.append(f"only {bangla} of {len(all_lines)} lines are in Bangla script; at least 70% must be")
    n, size = words(ep), (profile or {}).get("words", (MIN_WORDS, MAX_WORDS))
    if size and not size[0] <= n <= size[1]:
        p.append(f"{n} spoken words; it must be {size[0]} to {size[1]}")
    if (profile or {}).get("stage"):
        p += stage_problems(ep, exprs, (profile or {}).get("able", {}))
    p += limit_problems(ep, profile or {})
    for r in ep.get("reels", []):
        if not (isinstance(r, dict) and 0 <= int(r.get("from_line", -1)) <= int(r.get("to_line", -1)) < len(all_lines)):
            p.append(f"reel {r} does not point at real lines")
    return p + not_shown(ep, (profile or {}).get("able", {}))


def ask_json(llm, prompt: str, check=None, tries: int = 3):
    """One JSON answer; a parse failure or a failed check is sent back for another go, up to `tries` calls."""
    problems: list[str] = []
    for n in range(1, tries + 1):
        ask = prompt if not problems else prompt + "\n\nYour last answer failed these checks, fix them:\n- " + "\n- ".join(problems)
        try:
            out = json.loads(llm.complete(ask))
            if isinstance(out, list) and out:
                out = out[0]
            problems = check(out) if check else []
        except (ValueError, TypeError, AttributeError) as e:
            out, problems = None, [f"answer was not valid JSON ({type(e).__name__})"]
        if not problems:
            return out
        trace.note("The answer didn't pass the checks" + (", so it was asked again." if n < tries else ", and there are no tries left."),
                   ok=False, error="; ".join(problems))
    raise RoomError("no usable answer: " + "; ".join(problems))


def stage_notes(ln: dict, blind: bool = False) -> tuple[str, str]:
    """A line's staging in words: what the viewer sees before it and after it. Empty for a script without staging."""
    before = f"   [{', '.join(ln['enter'])} comes in]\n" if ln.get("enter") else ""
    after = [f"{', '.join(ln['exit'])} leaves"] if ln.get("exit") else []
    if ln.get("show"):
        kind, what = next(iter(ln["show"].items()))
        after.append(f"a phone fills the screen, message from {what['from']}: \"{what['text']}\"" if kind == "phone" else f"close-up: a {what} taka note")
    if ln.get("pause"):
        after.append(f"{ln['pause']} s of silence")
    if ln.get("reactions"):
        after.append("faces: " + ", ".join(f"{w} {face}" for w, face in ln["reactions"].items()))
    if ln.get("secret_from") and not blind:
        after.append(f"kept from {', '.join(ln['secret_from'])}")
    return before, f"\n   [{'; '.join(after)}]" if after else ""


def numbered(ep: dict, blind: bool = False) -> str:
    """The episode as the judges see it: every line numbered, with who says it and how. blind: only what a viewer gets."""
    out = [f"TITLE: {ep.get('title')}"] + ([] if blind else [f"LOGLINE: {ep.get('logline')}"])
    i = 0
    for sc in ep.get("scenes", []):
        out.append(f"\n[{sc.get('place')}]" + (f" [in the room: {', '.join(sc['start']) or 'nobody'}]" if "start" in sc else ""))
        for ln in sc.get("lines", []):
            before, after = stage_notes(ln, blind)
            heard = ", heard from outside the room" if ln.get("offscreen") else ""
            out.append(f"{before}{i}. {ln.get('who')} ({ln.get('expression')}, {ln.get('camera')}{heard}): {ln.get('text')}{after}")
            i += 1
    if not blind:
        out.append("\nREELS: " + json.dumps(ep.get("reels", []), ensure_ascii=False))
    return "\n".join(out)


def _judge_check(v) -> list[str]:
    if not isinstance(v, dict):
        return ["not a JSON object"]
    p = []
    if not isinstance(v.get("score"), (int, float)) or not 1 <= v["score"] <= 10:
        p.append("score must be a number from 1 to 10")
    if v.get("verdict") not in ("pass", "fix"):
        p.append('verdict must be "pass" or "fix"')
    return p


def judge(llm, bible: str, ep: dict, profile: dict | None = None) -> dict[str, dict]:
    verdicts = {}
    example = (profile or {}).get("example")
    for name, brief in (profile or {}).get("judges", JUDGES).items():
        task = f"Judge the script: {JUDGE_WORDS.get(name, name.replace('_', ' '))}"
        if name == "viewer":  # sees no bible and no logline
            with trace.doing(task):
                verdicts[name] = ask_json(llm, brief + BLIND_TAIL.format(script=numbered(ep, blind=True)),
                                          lambda v: _judge_check(v) or ([] if str(v.get("retell") or "").strip() else ["retell is missing"]))
            continue
        if example and name in ("humour", "bangla_ear"):
            brief += EXAMPLE.format(example=example) + "\n\nThat episode scores 8. Mark down one that copies it.\n"
        if name == "hook_plot" and "viewer" in verdicts:
            brief += RETOLD.format(retell=verdicts["viewer"]["retell"])
        extra = ', "needs_owner_signoff": <true or false>, "reasons": ["<...>"]' if name == "safety" else ""
        prompt = brief + JUDGE_TAIL.format(bible=bible, script=numbered(ep), extra=extra)
        with trace.doing(task):
            verdicts[name] = ask_json(llm, prompt, _judge_check)
    return verdicts


def passed(verdicts: dict[str, dict]) -> bool:
    return all(v["verdict"] == "pass" and v["score"] >= PASS_SCORE for v in verdicts.values())


def needs_signoff(ep: dict, verdicts: dict[str, dict]) -> bool:
    return bool(ep.get("flags")) or bool(verdicts.get("safety", {}).get("needs_owner_signoff"))


def notes_text(verdicts: dict[str, dict]) -> str:
    out = []
    for name, v in verdicts.items():
        out.append(f"## {name}: {v['score']}/10, {v['verdict']}")
        out += [f"- retold as: {v['retell']}"] if v.get("retell") else []
        out += [f"- {n}" for n in v.get("notes", [])]
        out += [f"- line {f.get('line')}: {f.get('problem')} -> {f.get('suggestion')}" for f in v.get("fixes", [])]
    return "\n".join(out)


@dataclass
class Round:
    script: dict
    verdicts: dict[str, dict] = field(default_factory=dict)

    def average(self) -> float:
        return sum(v["score"] for v in self.verdicts.values()) / max(1, len(self.verdicts))


def run_room(writer, judges, bible: str, brief: str, rounds: int = 3, profile: dict | None = None) -> list[Round]:
    """Draft, then judge and rewrite until the panel passes it or `rounds` panels have sat. Returns every round."""
    prof = profile or profile_for(None)
    names = cast_names(bible)
    check = lambda ep: validate(ep, names, prof)  # noqa: E731
    least, most = prof.get("words", (MIN_WORDS, MAX_WORDS))
    fill = dict(bible=bible, min_w=least, max_w=most)
    limits = STAGE_RULES + only_these(prof.get("able", {})) + (EXAMPLE.format(example=prof["example"]) if prof.get("example") else "")
    ep = ask_json(writer, prof["writer"].format(brief=brief, schema=prof["schema"], expressions=prof["expressions"], poses=POSES,
                                                camera=CAMERA, **fill, **prof["fill"]) + limits, check)
    history = []
    for n in range(rounds):
        r = Round(ep, judge(judges, bible, ep, prof))
        history.append(r)
        trace.note(f"Round {n + 1} of {rounds}: the judges gave it {r.average():.1f} out of 10 and "
                   + ("passed it." if passed(r.verdicts) else "didn't pass it."))
        if passed(r.verdicts) or n == rounds - 1:
            break
        try:
            with trace.doing("Rewrite the script"):
                ep = ask_json(writer, REWRITE.format(script=json.dumps(ep, ensure_ascii=False, indent=1), notes=notes_text(r.verdicts), **fill) + limits, check)
        except RoomError as e:  # keep the last judged draft rather than lose the run
            print(f"rewrite failed, keeping round {n + 1}: {e}")
            break
    return history


def best(history: list[Round]) -> Round:
    """The round to make: one the panel passed, else the one with the fewest weak spots. A rewrite can be worse."""
    return max(history, key=lambda r: (passed(r.verdicts), sum(v["score"] >= PASS_SCORE for v in r.verdicts.values()), r.average()))


def report(history: list[Round], writer_name: str) -> str:
    final = best(history)
    ep = final.script
    signoff = needs_signoff(ep, final.verdicts)
    out = [f"# {ep.get('title')} ({writer_name})", "", f"_{ep.get('logline')}_", "",
           "| Round | " + " | ".join(final.verdicts) + " | Average |", "|---" * (len(final.verdicts) + 2) + "|"]
    for i, r in enumerate(history, 1):
        out.append(f"| {i} | " + " | ".join(f"{v['score']} {v['verdict']}" for v in r.verdicts.values()) + f" | {r.average():.1f} |")
    out += ["", f"**Panel result:** {'not asked, this is a saved script' if not final.verdicts else 'passed' if passed(final.verdicts) else 'not passed yet'}. "
            f"**Owner sign-off needed:** {'yes' if signoff else 'no'}. Words: {words(ep)}.", "", "## Script", "", "```", numbered(ep), "```",
            "", "## Final panel notes", "", notes_text(final.verdicts)]
    for name, v in final.verdicts.items():
        if v.get("best"):
            out.append(f"\nBest moment ({name}): {v['best']}")
    return "\n".join(out) + "\n"


def saved_script(show_dir: Path, brief: str) -> dict | None:
    """The show's own finished script whose title is the whole idea, so that one already agreed on can be made from the
    dashboard's New page as it is, instead of being written again."""
    from unicodedata import normalize
    same = lambda text: normalize("NFC", str(text)).strip().lower()  # noqa: E731  (keyboards spell Bangla vowels in two ways)
    for f in sorted((show_dir / "episodes").glob("*.json")):
        ep = json.loads(f.read_text(encoding="utf-8"))
        if same(brief) and same(ep.get("title", "")) == same(brief):
            return ep
    return None


def main(argv: list[str] | None = None) -> int:
    from autopilot.llm import GeminiLLM
    from autopilot.story import load_env

    ap = argparse.ArgumentParser(prog="autopilot.writers_room")
    ap.add_argument("mode", choices=["write", "judge"])
    ap.add_argument("--bible", type=Path, required=True, help="the show's bible.md; its folder is the show")
    ap.add_argument("--brief", default="")
    ap.add_argument("--script", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", default="gemini")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--backend", choices=["claude", "gemini"], help="who writes and judges (default: as chosen on the dashboard, else Claude)")
    a = ap.parse_args(argv)
    load_env()
    import httpx
    if not a.backend:
        from autopilot import choices
        writer, judges = Patient(choices.chain("show.write")), Patient(choices.chain("show.judge"))
    elif a.backend == "claude":
        from autopilot.claude_cli import ClaudeCLI
        writer, judges = Patient(ClaudeCLI("opus")), Patient(ClaudeCLI("opus"))
    else:
        key, slow = os.environ["GEMINI_API_KEY"], httpx.Client(timeout=360)  # a whole episode can take minutes to write
        writer = Patient(GeminiLLM(key, os.environ.get("ROOM_WRITER_MODEL", WRITER_MODEL), slow, waits=()))
        judges = Patient(GeminiLLM(key, os.environ.get("ROOM_JUDGE_MODEL", JUDGE_MODEL), slow, waits=()))
    bible = a.bible.read_text(encoding="utf-8")
    a.out.mkdir(parents=True, exist_ok=True)
    from autopilot.shows.show import load as load_show
    show = load_show(a.bible)
    profile = {**profile_for(show), "able": can_show(a.bible.parent, show.art), "example": examples(a.bible.parent)}
    saved = saved_script(a.bible.parent, a.brief) if a.mode == "write" else None
    if saved and (problems := not_shown(saved, profile["able"])):
        print("the saved script cannot be shown:\n- " + "\n- ".join(problems))
        return 1
    if saved:
        trace.note("This is a saved script of the show, so no AI wrote or judged it.")
        history = [Round(saved)]
    elif a.mode == "write":
        history = run_room(writer, judges, bible, a.brief, a.rounds, profile)
    else:
        ep = json.loads(a.script.read_text(encoding="utf-8"))
        problems = validate(ep, cast_names(bible), profile)
        if problems:
            print("script fails the free checks:\n- " + "\n- ".join(problems))
            return 1
        history = [Round(ep, judge(judges, bible, ep, profile))]
    stem = a.out / a.name
    stem.with_suffix(".json").write_text(json.dumps(best(history).script, ensure_ascii=False, indent=1), encoding="utf-8")
    (a.out / f"{a.name}-panel.json").write_text(json.dumps([r.verdicts for r in history], ensure_ascii=False, indent=1), encoding="utf-8")
    stem.with_suffix(".md").write_text(report(history, a.name), encoding="utf-8")
    print(f"{a.name}: {len(history)} round(s), average {best(history).average():.1f}, passed={passed(best(history).verdicts)}, "
          f"Gemini calls {writer.calls + judges.calls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
