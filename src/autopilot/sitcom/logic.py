"""Logic editor: finds the story holes a viewer would notice ("wait, how does she know that?") and fixes them with the
smallest change, before any voice is recorded. Runs on every script automatically (see autopilot.sitcom.prepare).

It checks, fixes, then checks the fixed script again, up to `rounds` times, until no major hole is left.
Fixes only change what lines say: every line keeps its speaker and its place, so the staging (who stands where,
who enters after which line) still fits. Staging problems are reported for a person to fix, not changed here.
"""
import json

from autopilot.sitcom.director import all_lines
from autopilot.writers_room import cast_names, numbered, validate

MAX_EXTRA_WORDS = 5  # a fix may add this many words to a line: longer fixes explained the plot and killed the joke

PROMPT = """You are the story editor of a Bangla family sitcom (2D animated, YouTube). Your only job is LOGIC and
CONTINUITY: the holes a viewer notices and thinks "wait, that makes no sense".

SERIES BIBLE:
{bible}

EPISODE (lines numbered from 0 across scenes):
{script}
{earlier}
Check every line for:
- who knows what, and how and when they found out; secrets that are sold, told or used must make sense for everyone
  involved (no one is sold information that came from them, unless that is the joke and the script says so);
- motives that contradict each other, or a character acting against the bible;
- physical impossibilities: doors and keys, mute, cameras, who is in the room or on the call, who could hear or record;
- timeline: what happens at what time, and whether the times fit together;
- things set up and never paid off, or paid off without being set up; anything the viewer is never told but needs.

Severity: a hole is "major" if a viewer would stop and think "wait, that makes no sense". Always major:
- information sold, told or traded back to the person it came from, or to someone who already has it
  (example: a sister takes her brother's schedule from his girlfriend's calendar, sells it to their mother, then
  offers to sell the recording of what followed to that same girlfriend);
- a character doing something they physically could not (recording a call they were not on, hearing through
  headphones), or knowing something no one told them.
Fix the cause, not the symptom: change where the information came from rather than explaining it away.

Fix each hole with the smallest change to what is said.
Keep fixed lines short and punchy: no longer than the original line plus 5 words; never fix a hole by having a
character explain the plot. A punchline must still end on the joke. Keep the joke, the rhythm and the length about the same.
Write fixed lines in Dhaka colloquial Bangla in Bangla script with English words in Latin letters, as the bible says.
Hard limits: do not add or remove lines; never change who speaks a line; only change the text of lines that need it.
If a hole can only be fixed by staging (someone must leave or enter), put it in "staging_notes" instead.

Answer as JSON only:
{{"holes": [{{"lines": [<line numbers>], "problem": "<one plain English sentence>", "severity": "major" or "minor"}}],
  "changes": [{{"line": <number>, "text": "<the new line>", "why": "<which hole it fixes>"}}],
  "staging_notes": ["<...>"],
  "through_line": "<one sentence: what the main character wants, what stands in the way, how it ends>"}}
If the script has no holes, answer with empty lists."""

EARLIER = """
An earlier pass already fixed these holes; check the fixes worked and did not open new holes:
{notes}
"""


def check_answer(ep: dict, answer, names: list[str]) -> list[str]:
    if not isinstance(answer, dict):
        return ["the answer is not a JSON object"]
    p = []
    lines = all_lines(ep)
    n = len(lines)
    for h in answer.get("holes", []):
        if h.get("severity") not in ("major", "minor"):
            p.append(f"hole {h.get('problem', '')[:40]!r}: severity must be major or minor")
    seen = set()
    for c in answer.get("changes", []):
        i = c.get("line")
        if not isinstance(i, int) or not 0 <= i < n:
            p.append(f"change for line {i}: there is no such line (0 to {n - 1})")
        elif i in seen:
            p.append(f"line {i} is changed twice")
        elif not str(c.get("text", "")).strip():
            p.append(f"line {i}: the new text is empty")
        elif len(c["text"].split()) > len(lines[i]["text"].split()) + MAX_EXTRA_WORDS:
            p.append(f"line {i}: the fix is too long ({len(c['text'].split())} words, the line had "
                     f"{len(lines[i]['text'].split())}); keep it short and punchy")
        seen.add(i)
    if not p:
        # still a sound script; its size was settled in the writers' room, and older scripts are longer
        p += validate(apply(ep, answer), names, {"words": None})
    return p


def apply(ep: dict, answer: dict) -> dict:
    ep = json.loads(json.dumps(ep))
    lines = all_lines(ep)
    for c in answer.get("changes", []):
        lines[c["line"]]["text"] = c["text"].strip()
    return ep


def majors(answer: dict) -> int:
    return sum(h.get("severity") == "major" for h in answer.get("holes", []))


def prompt_text(show=None) -> str:
    """The editor's instructions for a show; the Bangla comedy (show None or its rig cast) gets PROMPT unchanged."""
    if show is None or show.art == "rig":
        return PROMPT
    kind = f"{show.language} {show.profile['label'].lower()} series"
    return (PROMPT.replace("a Bangla family sitcom (2D animated, YouTube)", f"a {kind} (2D animated, YouTube)")
            .replace(", unless that is the joke and the script says so", "")
            .replace("A punchline must still end on the joke. Keep the joke, the rhythm and the length about the same.",
                     "Keep the rhythm, the mood and the length about the same.")
            .replace("Write fixed lines in Dhaka colloquial Bangla in Bangla script with English words in Latin letters, as the bible says.",
                     f"Write fixed lines in {show.speech}, as the bible says."))


def fix(llm, ep: dict, bible: str, rounds: int = 3, show=None) -> tuple[dict, list[dict]]:
    """Check and fix until no major hole is left or `rounds` passes have run. Returns the script and every pass."""
    from autopilot.writers_room import ask_json

    names, passes = cast_names(bible), []
    for _ in range(rounds):
        notes = "\n".join(f"- lines {h['lines']}: {h['problem']}" for p in passes for h in p["holes"])
        prompt = prompt_text(show).format(bible=bible, script=numbered(ep), earlier=EARLIER.format(notes=notes) if notes else "")
        answer = ask_json(llm, prompt, lambda a: check_answer(ep, a, names))
        passes.append(answer)
        ep = apply(ep, answer)
        if not majors(answer):
            break
    return ep, passes


def report(original: dict, fixed: dict, passes: list[dict]) -> str:
    before, after = all_lines(original), all_lines(fixed)
    out = ["# Logic check", ""]
    for n, p in enumerate(passes, 1):
        out.append(f"## Pass {n}: {majors(p)} major, {len(p.get('holes', [])) - majors(p)} minor")
        out += [f"- **{h['severity']}**, lines {h['lines']}: {h['problem']}" for h in p.get("holes", [])]
        out += [f"- staging (for a person to fix): {s}" for s in p.get("staging_notes", [])]
        out.append("")
    out.append("## Lines changed")
    for i, (a, b) in enumerate(zip(before, after)):
        if a["text"] != b["text"]:
            out += [f"- line {i} ({a['who']})", f"  - before: {a['text']}", f"  - after: {b['text']}"]
    if passes:
        out += ["", f"**Through-line:** {passes[-1].get('through_line', '')}"]
    return "\n".join(out) + "\n"
