"""Automatic 3D characters: every series character the 3D system lacks gets a recipe designed by the AI.

The writer describes characters in plain words (profiles/<series>/series.toml: name, look, outfit). One cheap AI call
turns the missing ones into recipes using only the allowed words in blender/anim3d/recipes.py, each recipe is checked,
and the good ones are saved to blender/anim3d/cast/<id>.json, where the 3D builder picks them up. Free (Gemini free tier).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "blender"))  # at the end, so blender/catalogue.py never hides the real "catalogue" package spaCy needs
from anim3d import recipes  # noqa: E402  (plain Python, no Blender needed)

PROMPT = """You design 3D characters for an animated series. Each character must be described with ONLY these fields and values:
{fields}
"name" is the character's name, letters only. Pick values that match the description; choose distinct coat colours so the
characters are easy to tell apart, and keep them consistent with the series' look.

CHARACTERS TO DESIGN:
{people}

Answer with JSON only: {{"characters": [{{"name": "...", "age": "...", ...every field above...}}]}}"""


def missing(series: dict, known: list[str]) -> list[dict]:
    return [c for c in series.get("characters", []) if c["name"].lower() not in known]


def prompt_for(people: list[dict]) -> str:
    fields = "\n".join(f"- {k}: {', '.join(v)}" for k, v in recipes.FIELDS.items())
    lines = "\n".join(f"- {c['name']}: {c.get('look', '')} Outfit: {c.get('outfit', '')}" for c in people)
    return PROMPT.format(fields=fields, people=lines)


def design(series: dict, known: list[str], llm, folder: Path = recipes.CAST_DIR) -> dict:
    """Design and save recipes for the series characters the 3D system lacks. Returns {saved: [...], problems: {...}}."""
    people = missing(series, known)
    report = {"saved": [], "problems": {}}
    if not people or llm is None:
        return report
    try:
        text = re.sub(r"^```\w*\s*|\s*```$", "", llm.complete(prompt_for(people)).strip())
        data = json.loads(text)
        designed = data["characters"] if isinstance(data, dict) else data
    except Exception as e:  # no recipes this time; the episode goes on with the characters that exist
        report["problems"]["all"] = [f"designer failed ({type(e).__name__})"]
        return report
    wanted = {c["name"].lower() for c in people}
    for r in designed:
        if not isinstance(r, dict) or str(r.get("name", "")).lower() not in wanted:
            continue
        bad = recipes.problems(r)
        if bad:
            report["problems"][r["name"]] = bad
            continue
        recipes.save(r, folder)
        report["saved"].append(r["name"])
    return report
