"""Writers' room for the Bangla dialogue comedy: one writer, a panel of four judges, and rewrites until the panel passes it.

    python -m autopilot.writers_room write  --bible series/bangla-comedy/bible.md --brief "..." --out out/room
    python -m autopilot.writers_room judge  --bible series/bangla-comedy/bible.md --script my_script.json --out out/room

`write` runs the whole loop (Claude by default, --backend gemini for Gemini): draft, judge, rewrite from the notes, judge again (up to --rounds).
`judge` only runs the panel on a script written elsewhere, so scripts from different writers face the same judges.
Every judge answers in JSON; a script passes when every judge says "pass" and none scores under PASS_SCORE.
Scripts that touch religion or a group are never passed on their own: they are marked for the owner's sign-off.
"""
import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

EXPRESSIONS = ["neutral", "happy", "smug", "angry", "shocked", "worried", "sad", "bored", "embarrassed"]
POSES = ["down", "up", "stop", "hip", "shrug"]  # arms: by the sides, finger raised, palms out, hand on hip, shrug
CAMERA = ["wide", "pan", "cut_zoom"]  # cut_zoom: hard cut and push in, for punchlines only
WORDS_PER_SECOND = 2.2  # rough Bangla speaking rate; 2 to 3 minutes is about 260 to 400 words
MIN_WORDS, MAX_WORDS = 240, 420
PASS_SCORE = 8
BENGALI = re.compile("[ঀ-৿]")
WRITER_MODEL = "gemini-3-flash-preview"
JUDGE_MODEL = "gemini-3-flash-preview"

SCHEMA = """{
  "title": "<Bangla or Banglish episode title, no swearing>",
  "logline": "<one English sentence: what happens>",
  "flags": ["<every topic touching religion or a group of people; empty list if none>"],
  "scenes": [
    {"place": "<one of the series places>",
     "lines": [
       {"who": "<cast name>", "text": "<the spoken line in Dhaka colloquial Bangla script, English words in Latin letters>",
        "expression": "<one of EXPRESSIONS>", "pose": "<one of POSES>", "camera": "<one of CAMERA>"}
     ]}
  ],
  "reels": [{"from_line": <index counting all lines from 0>, "to_line": <index>, "why": "<why this cut works alone>"}]
}"""

WRITER = """You are the head writer of a Bangla sitcom made as a 2D animated web series for YouTube.

SERIES BIBLE:
{bible}

EPISODE BRIEF: {brief}

Write ONE complete episode of {min_w} to {max_w} spoken words in total (2 to 3 minutes), as JSON only, in this shape:
{schema}

Craft rules:
- One through-line: Tahsin wants one thing; every scene and joke pushes him closer or further; the ending pays it off.
- The first line must hook in under 5 seconds: a strange claim, a conflict, or a question the viewer needs answered.
- A clear setup, escalation, the absurd moment played straight, and a payoff that lands in the last 3 lines; the final line is the biggest laugh.
- Every joke must come from character or situation. No puns for their own sake, no lecturing, no explaining the joke.
- Plant something early and pay it off later. Each character sounds like themself.
- Lines are short, as people really talk: mostly under 12 words. 1 to 3 scenes.
- expression is one of {expressions}; pose is one of {poses}; camera is one of {camera}; use cut_zoom only on punchlines.
- 2 or 3 reels: each a stretch of lines that works on its own with its own hook and laugh, 30 to 60 seconds.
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

JUDGES = {
    "hook_plot": """You judge HOOK AND PLOT for a Bangla sitcom episode. Be demanding: most first drafts deserve 5 to 7.
Check: does the first line hook within 5 seconds? Is there a clear setup, escalation and payoff? Is something planted
and paid off? Does the ending land on the biggest laugh? Any contradictions, loose threads, or scenes that go nowhere?
Do the reels each stand alone with their own hook? Is there ONE through-line (Tahsin wants one thing, and every scene
pushes him closer or further, paid off at the end)? Mark down any scene or joke that jumps to a new topic without moving
that goal: the episode must feel like one story, not a string of sketches.""",
    "humour": """You judge HUMOUR AND FRESHNESS for a Bangla sitcom episode. Be demanding: most first drafts deserve 5 to 7.
Check: is it actually funny line by line? Mark every joke that is a cliché (generic mother-in-law jokes, traffic jokes
everyone has heard), cheap, mean, or unsophisticated. Is there exactly one absurd escalation, played straight? Are jokes
explained or repeated? Point to the weakest jokes and suggest sharper, more specific ones.""",
    "bangla_ear": """You are a native Dhaka speaker judging the DIALOGUE. Be demanding: most first drafts deserve 5 to 7.
Check: does every line sound like real Dhaka people talking (colloquial চলিত, not textbook or Kolkata Bangla)? Is the
Bangla-English mix natural for an upper-middle-class Dhaka family, not forced? Spelling in Bangla script correct? Does
each character have a distinct voice as the bible describes? Quote the unnatural lines and give the natural version.""",
    "logic": """You judge LOGIC AND CONTINUITY for a Bangla sitcom episode. Be demanding. Find every hole a viewer would
notice: who knows what and how they found out (a secret must not be sold to the person it came from, unless that is the
joke and the script says so); motives that contradict each other; physical impossibilities (doors, keys, mute, cameras,
who is in the room or on the call, who could hear or record); times that do not fit; set-ups never paid off and
pay-offs never set up. A script with any such hole is "fix", however funny it is.""",
    "safety": """You judge SAFETY for a Bangla sitcom episode for YouTube. Check: any joke about religion, a religion's
practices, holy figures, an ethnic, regional, gender or other group, or household staff as the butt of class jokes?
Any swearing beyond very mild, or any in the title? Anything against YouTube's hate speech, harassment or child safety
rules? Set needs_owner_signoff to true whenever religion or a group is touched at all, even gently.""",
}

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
        return {"writer": WRITER, "judges": JUDGES, "expressions": EXPRESSIONS, "schema": SCHEMA, "bangla": True, "fill": {}}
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
            "bangla": show.language == "bangla",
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


def not_shown(ep: dict, able: dict) -> list[str]:
    """People and places in the script that the show has no drawing, voice or picture for."""
    from autopilot.sitcom.voices import character
    p = []
    if able.get("cast"):
        named = [c.get("aliases", [k])[0] for k, c in able["cast"]["characters"].items()]
        for who in dict.fromkeys(str(ln.get("who") or "").strip() for ln in lines(ep)):
            try:
                character(able["cast"], who)
            except (KeyError, IndexError):
                p.append(f"'{who}' has no drawing or voice yet; only these can appear: {', '.join(named)}")
    if able.get("places"):
        for place in dict.fromkeys(str(sc.get("place")) for sc in ep.get("scenes", [])):
            if place not in able["places"]:
                p.append(f"place '{place}' has no picture yet; use only: {', '.join(able['places'])}")
    return p


def only_these(able: dict) -> str:
    """The same limits, told to the writer up front."""
    out = []
    if able.get("cast"):
        named = [c.get("aliases", [k])[0] for k, c in able["cast"]["characters"].items()]
        out.append(f"- Only these characters can speak or appear: {', '.join(named)}. Anyone else may only be talked about.")
    if able.get("places"):
        out.append(f"- \"place\" must be exactly one of: {', '.join(able['places'])}.")
    return "\n\nHard limits for this episode, whatever the bible lists:\n" + "\n".join(out) if out else ""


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
    n = words(ep)
    if not MIN_WORDS <= n <= MAX_WORDS:
        p.append(f"{n} spoken words; it must be {MIN_WORDS} to {MAX_WORDS}")
    for r in ep.get("reels", []):
        if not (isinstance(r, dict) and 0 <= int(r.get("from_line", -1)) <= int(r.get("to_line", -1)) < len(all_lines)):
            p.append(f"reel {r} does not point at real lines")
    return p + not_shown(ep, (profile or {}).get("able", {}))


def ask_json(llm, prompt: str, check=None, tries: int = 3):
    """One JSON answer; a parse failure or a failed check is sent back for another go, up to `tries` calls."""
    problems: list[str] = []
    for _ in range(tries):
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
    raise RoomError("no usable answer: " + "; ".join(problems))


def numbered(ep: dict) -> str:
    """The episode as the judges see it: every line numbered, with who says it and how."""
    out = [f"TITLE: {ep.get('title')}", f"LOGLINE: {ep.get('logline')}"]
    i = 0
    for sc in ep.get("scenes", []):
        out.append(f"\n[{sc.get('place')}]")
        for ln in sc.get("lines", []):
            out.append(f"{i}. {ln.get('who')} ({ln.get('expression')}, {ln.get('camera')}): {ln.get('text')}")
            i += 1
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
    for name, brief in (profile or {}).get("judges", JUDGES).items():
        extra = ', "needs_owner_signoff": <true or false>, "reasons": ["<...>"]' if name == "safety" else ""
        prompt = brief + JUDGE_TAIL.format(bible=bible, script=numbered(ep), extra=extra)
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
    fill = dict(bible=bible, min_w=MIN_WORDS, max_w=MAX_WORDS)
    limits = only_these(prof.get("able", {}))
    ep = ask_json(writer, prof["writer"].format(brief=brief, schema=prof["schema"], expressions=prof["expressions"], poses=POSES,
                                                camera=CAMERA, **fill, **prof["fill"]) + limits, check)
    history = []
    for n in range(rounds):
        r = Round(ep, judge(judges, bible, ep, prof))
        history.append(r)
        if passed(r.verdicts) or n == rounds - 1:
            break
        try:
            ep = ask_json(writer, REWRITE.format(script=json.dumps(ep, ensure_ascii=False, indent=1), notes=notes_text(r.verdicts), **fill) + limits, check)
        except RoomError as e:  # keep the last judged draft rather than lose the run
            print(f"rewrite failed, keeping round {n + 1}: {e}")
            break
    return history


def report(history: list[Round], writer_name: str) -> str:
    final = history[-1]
    ep = final.script
    signoff = needs_signoff(ep, final.verdicts)
    out = [f"# {ep.get('title')} ({writer_name})", "", f"_{ep.get('logline')}_", "",
           "| Round | " + " | ".join(final.verdicts) + " | Average |", "|---" * (len(final.verdicts) + 2) + "|"]
    for i, r in enumerate(history, 1):
        out.append(f"| {i} | " + " | ".join(f"{v['score']} {v['verdict']}" for v in r.verdicts.values()) + f" | {r.average():.1f} |")
    out += ["", f"**Panel result:** {'passed' if passed(final.verdicts) else 'not passed yet'}. "
            f"**Owner sign-off needed:** {'yes' if signoff else 'no'}. Words: {words(ep)}.", "", "## Script", "", "```", numbered(ep), "```",
            "", "## Final panel notes", "", notes_text(final.verdicts)]
    for name, v in final.verdicts.items():
        if v.get("best"):
            out.append(f"\nBest moment ({name}): {v['best']}")
    return "\n".join(out) + "\n"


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
    ap.add_argument("--backend", choices=["claude", "gemini"], default="claude", help="who writes and judges")
    a = ap.parse_args(argv)
    load_env()
    import httpx
    key, slow = os.environ["GEMINI_API_KEY"], httpx.Client(timeout=360)  # a whole episode can take minutes to write
    if a.backend == "claude":  # the owner's choice: Claude writes and judges, Gemini only speaks
        from autopilot.claude_cli import ClaudeCLI
        writer, judges = Patient(ClaudeCLI("opus")), Patient(ClaudeCLI("opus"))
    else:
        writer = Patient(GeminiLLM(key, os.environ.get("ROOM_WRITER_MODEL", WRITER_MODEL), slow, waits=()))
        judges = Patient(GeminiLLM(key, os.environ.get("ROOM_JUDGE_MODEL", JUDGE_MODEL), slow, waits=()))
    bible = a.bible.read_text(encoding="utf-8")
    a.out.mkdir(parents=True, exist_ok=True)
    from autopilot.shows.show import load as load_show
    show = load_show(a.bible)
    profile = {**profile_for(show), "able": can_show(a.bible.parent, show.art)}
    if a.mode == "write":
        history = run_room(writer, judges, bible, a.brief, a.rounds, profile)
    else:
        ep = json.loads(a.script.read_text(encoding="utf-8"))
        problems = validate(ep, cast_names(bible), profile)
        if problems:
            print("script fails the free checks:\n- " + "\n- ".join(problems))
            return 1
        history = [Round(ep, judge(judges, bible, ep, profile))]
    stem = a.out / a.name
    stem.with_suffix(".json").write_text(json.dumps(history[-1].script, ensure_ascii=False, indent=1), encoding="utf-8")
    (a.out / f"{a.name}-panel.json").write_text(json.dumps([r.verdicts for r in history], ensure_ascii=False, indent=1), encoding="utf-8")
    stem.with_suffix(".md").write_text(report(history, a.name), encoding="utf-8")
    print(f"{a.name}: {len(history)} round(s), average {history[-1].average():.1f}, passed={passed(history[-1].verdicts)}, "
          f"Gemini calls {writer.calls + judges.calls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
