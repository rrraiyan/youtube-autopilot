"""A second opinion on a finished package: `python -m autopilot.score out/<slug>`.

One cheap AI call scores the script on the five rows of the niche-test scorecard (docs/niche-test.md). The AI reads
the script, the picture descriptions and the footage credits only; it cannot see or hear the video.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from autopilot.checks import parse_json
from autopilot.llm import LLM, GeminiLLM

ROWS = {
    "hook": "a hook in the first 30 seconds",
    "pictures": "the pictures match the words (judge from the picture descriptions and the footage credits)",
    "learned": "a viewer learns something new",
    "next": "a viewer would watch the next one",
    "facts": "no factual doubts (claims backed by their quotes, nothing stated as fact that is a guess)",
}
NOTE = "AI second opinion from the script, picture descriptions and credits only; it cannot see or hear the video."

PROMPT = """You review a finished YouTube video package. You cannot see the video, only the text below.

TITLE: {title}

FIRST 30 SECONDS OF NARRATION (about 80 words):
{opening}

FULL NARRATION:
{narration}

PICTURE DESCRIPTIONS, one per sentence, by section:
{shots}

FOOTAGE CREDITS:
{credits}

CLAIMS AND THEIR QUOTES:
{claims}

Score each row from 1 (poor) to 5 (excellent) with one sentence of reason:
{rows}

Answer with JSON only, in this shape:
{{{shape}}}
"""


def score(folder: Path, llm: LLM) -> dict:
    script = json.loads((folder / "script.json").read_text(encoding="utf-8"))
    description = json.loads((folder / "metadata.json").read_text(encoding="utf-8")).get("description", "")
    credits = description.partition("Footage:")[2].strip() or "(none: plain cards only)"
    narration = "\n\n".join(s["narration"] for s in script["sections"])
    prompt = PROMPT.format(
        title=script["title"],
        opening=" ".join(narration.split()[:80]),
        narration=narration,
        shots="\n".join(f"{n}: " + "; ".join(s.get("shots", [])) for n, s in enumerate(script["sections"])),
        credits=credits,
        claims="\n".join(f"- {c['text']} | {c['quote']}" for s in script["sections"] for c in s["claims"]),
        rows="\n".join(f'- "{k}": {v}' for k, v in ROWS.items()),
        shape=", ".join(f'"{k}": {{"score": 1, "why": "..."}}' for k in ROWS),
    )
    answer = parse_json(llm.complete(prompt))
    scores = {}
    for key in ROWS:
        item = answer[key]
        if not (isinstance(item["score"], int) and 1 <= item["score"] <= 5):
            raise ValueError(f"score for {key} is not 1 to 5")
        scores[key] = {"score": item["score"], "why": str(item["why"])}
    card = {"note": NOTE, "scores": scores, "total": sum(v["score"] for v in scores.values()), "out_of": 5 * len(ROWS)}
    (folder / "scorecard.json").write_text(json.dumps(card, indent=2, ensure_ascii=False), encoding="utf-8")
    return card


def main(argv: list[str] | None = None, llm: LLM | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot.score", description="Score a finished package (AI second opinion).")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    if llm is None:
        if not os.environ.get("GEMINI_API_KEY"):
            print("Missing environment variable: GEMINI_API_KEY", file=sys.stderr)
            return 2
        llm = GeminiLLM(os.environ["GEMINI_API_KEY"], os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest"))
    try:
        card = score(args.folder, llm)
    except (OSError, ValueError, KeyError, TypeError) as e:  # unreadable package, or an answer that is not a scorecard
        print(f"Could not score {args.folder}: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(json.dumps(card, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
