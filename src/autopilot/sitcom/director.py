"""The director: reads a finished script once and writes how each line should be played, so the voices keep one
thread through the episode instead of acting every line on its own.

Batched voicing records each character's lines back to back, so the voice never hears what the others just said.
The director puts that back: one arc per character (how they change across the episode) and, for every line, a short
delivery note that follows from the line before it and from how much pressure the character is under at that point.

The director is a Claude agent, not Gemini: it costs no Gemini allowance.

    python -m autopilot.sitcom.director prompt --episode ep01.json --bible bible.md --cast cast.json --out prompt.txt
    (give prompt.txt to a Claude agent, save its JSON answer as answer.json)
    python -m autopilot.sitcom.director apply  --episode ep01.json --cast cast.json --answer answer.json
"""
import argparse
import json
import sys
from pathlib import Path

from autopilot.sitcom.voices import character

MAX_DELIVERY_WORDS = 10  # the voice gets this in square brackets; short notes are not read aloud, long ones may be
MAX_ARC_WORDS = 30
# words that made the voice slow down and leave long silences inside lines (17 Dec 2026 run)
SLOW = ("slow", "pause", "trail", "silence", "drawn", "savour", "savor", "linger", "hollow", "numb", "unhurr", "drag")

PROMPT = """You are the director of a Bangla sitcom episode. The voices are recorded one character at a time, so an actor
never hears the other characters' lines. Your notes are the only thing that tells them what they are reacting to.

SERIES BIBLE:
{bible}

CAST (script name -> key):
{cast}

EPISODE (every line numbered):
{script}

Do this:
1. Find the episode's through-line: what Tahsin wants, what stands in his way, and how the pressure builds to the end.
2. For each character, write their arc in this episode: where they start, what they want, how they change (at most
   {arc_words} words, English).
3. For every line, write:
   - "beat": who or what it replies to and what the character is really doing (their intent and subtext), English.
   - "delivery": how to say it, at most {delivery_words} words, English, for the actor: emotion, energy and pace,
     following from the line before and from where the character is on their arc. Pressure should build, not reset:
     line 30 of a worsening day is not delivered like line 3. Never put story or names in "delivery", only how to say it.
   - Keep the brisk, natural pace of a sitcom: lines follow each other quickly. Change emotion and energy, never speed:
     never ask for slow, drawn-out, savoured, trailing-off or whispered-to-silence lines, pauses or silences (the voice
     then leaves seconds of silence inside lines, which wrecks the timing and the cutting).

Answer as JSON only:
{{"through_line": "<one sentence>",
  "arcs": {{"<cast key>": "<arc>"}},
  "lines": [{{"line": 0, "beat": "<...>", "delivery": "<...>"}}, ...]}}
Give exactly one entry per line, numbered from 0, in order, and an arc for every cast key that speaks."""


def all_lines(ep: dict) -> list[dict]:
    return [ln for sc in ep["scenes"] for ln in sc["lines"]]


def numbered(ep: dict) -> str:
    out, i = [f"TITLE: {ep.get('title')}", f"LOGLINE: {ep.get('logline')}"], 0
    for sc in ep["scenes"]:
        out.append(f"\n[{sc.get('place')}]")
        for ln in sc["lines"]:
            out.append(f"{i}. {ln['who']} ({ln.get('expression')}{', calling from outside the room' if ln.get('offscreen') else ''}): {ln['text']}")
            i += 1
    return "\n".join(out)


def prompt_text(show=None) -> str:
    """The director's instructions for a show; the Bangla comedy (show None or its rig cast) gets PROMPT unchanged."""
    if show is None or show.art == "rig":
        return PROMPT
    kind = f"{show.language} {show.profile['label'].lower()} series"
    lead = show.lead or "the lead"
    return (PROMPT.replace("a Bangla sitcom episode", f"a {kind} episode")
            .replace("what Tahsin wants, what stands in his way", f"what {lead} wants, what stands in their way")
            .replace("Keep the brisk, natural pace of a sitcom: lines follow each other quickly.",
                     f"Keep this show's pace ({show.profile['pace']}), and lines still follow each other without gaps."))


def prompt(ep: dict, bible: str, cast: dict, show=None) -> str:
    speakers = dict.fromkeys(character(cast, ln["who"]) for ln in all_lines(ep))
    listing = "\n".join(f"- {ln_who} -> {key}" for key in speakers
                        for ln_who in sorted({ln["who"] for ln in all_lines(ep) if character(cast, ln["who"]) == key}))
    return prompt_text(show).format(bible=bible, cast=listing, script=numbered(ep), arc_words=MAX_ARC_WORDS,
                         delivery_words=MAX_DELIVERY_WORDS)


def check(ep: dict, cast: dict, answer) -> list[str]:
    """Free checks on the director's answer: one note per line, in order, short enough, an arc for every speaker."""
    if not isinstance(answer, dict):
        return ["the answer is not a JSON object"]
    p = []
    lines = all_lines(ep)
    notes = answer.get("lines")
    if not isinstance(notes, list) or [n.get("line") for n in notes if isinstance(n, dict)] != list(range(len(lines))):
        p.append(f"'lines' must have one entry per line, numbered 0 to {len(lines) - 1} in order")
    else:
        for n in notes:
            d = str(n.get("delivery", "")).strip()
            if not d:
                p.append(f"line {n['line']}: no delivery")
            elif len(d.split()) > MAX_DELIVERY_WORDS:
                p.append(f"line {n['line']}: delivery has {len(d.split())} words, at most {MAX_DELIVERY_WORDS}")
            elif any(w in d.lower() for w in SLOW):
                p.append(f"line {n['line']}: delivery '{d}' asks for slowness or silence; change emotion and energy, not speed")
            elif any(c in d for c in "[]"):
                p.append(f"line {n['line']}: delivery must not contain square brackets")
            if not str(n.get("beat", "")).strip():
                p.append(f"line {n['line']}: no beat")
    arcs = answer.get("arcs") if isinstance(answer.get("arcs"), dict) else {}
    for key in dict.fromkeys(character(cast, ln["who"]) for ln in lines):
        arc = str(arcs.get(key, "")).strip()
        if not arc:
            p.append(f"no arc for {key}")
        elif len(arc.split()) > MAX_ARC_WORDS:
            p.append(f"arc for {key} has {len(arc.split())} words, at most {MAX_ARC_WORDS}")
        elif any(c in arc for c in "[]"):
            p.append(f"arc for {key} must not contain square brackets")
    if not str(answer.get("through_line", "")).strip():
        p.append("no through_line")
    return p


def apply(ep: dict, answer: dict) -> dict:
    """The episode with the direction written in: 'direction' at the top, 'beat' and 'delivery' on every line."""
    ep = json.loads(json.dumps(ep))
    ep["direction"] = {"through_line": answer["through_line"], "arcs": answer["arcs"]}
    for ln, n in zip(all_lines(ep), answer["lines"]):
        ln["beat"], ln["delivery"] = n["beat"].strip(), n["delivery"].strip()
    return ep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="autopilot.sitcom.director")
    ap.add_argument("mode", choices=["prompt", "apply"])
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--cast", type=Path, required=True)
    ap.add_argument("--bible", type=Path)
    ap.add_argument("--answer", type=Path)
    ap.add_argument("--out", type=Path, help="prompt: where to write it; apply: new episode file (default: overwrite)")
    a = ap.parse_args(argv)
    ep = json.loads(a.episode.read_text(encoding="utf-8"))
    cast = json.loads(a.cast.read_text(encoding="utf-8"))
    if a.mode == "prompt":
        text = prompt(ep, a.bible.read_text(encoding="utf-8"), cast)
        (a.out.write_text(text, encoding="utf-8") if a.out else sys.stdout.write(text))
        return 0
    answer = json.loads(a.answer.read_text(encoding="utf-8"))
    problems = check(ep, cast, answer)
    if problems:
        print("the direction fails the checks:\n- " + "\n- ".join(problems))
        return 1
    (a.out or a.episode).write_text(json.dumps(apply(ep, answer), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"direction written for {len(answer['lines'])} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
