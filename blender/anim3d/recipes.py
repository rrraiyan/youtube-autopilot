"""Character recipes: a short, plain description becomes a full 3D character (an entry for characters.CHARACTERS).

Plain Python (no Blender), so the story side can check a recipe before anything renders. A recipe holds only words
from the lists below, so a writer AI can fill it in and nothing it invents can break the build:

    {"name": "Mara", "age": "adult", "build": "slim", "height": "tall", "skin": "brown",
     "hair": "short_hair", "hair_color": "black", "beard": "none", "eyes": "brown",
     "coat": "green", "coat_length": "long", "trousers": "grey", "boots": "brown"}

Recipes live as JSON files in blender/anim3d/cast/ (one per character, file name = id); characters.py loads them.
"""
from __future__ import annotations

import json
from pathlib import Path

CAST_DIR = Path(__file__).resolve().parent / "cast"

COLOURS = {  # linear RGB, chosen to read well under warm lamp light
    "black": (0.02, 0.02, 0.02), "charcoal": (0.06, 0.06, 0.065), "grey": (0.30, 0.30, 0.31), "white": (0.80, 0.80, 0.78),
    "navy": (0.03, 0.05, 0.11), "blue": (0.05, 0.15, 0.45), "teal": (0.02, 0.25, 0.25), "green": (0.06, 0.22, 0.07),
    "olive": (0.18, 0.20, 0.06), "yellow": (0.95, 0.68, 0.05), "orange": (0.85, 0.30, 0.04), "red": (0.55, 0.04, 0.03),
    "maroon": (0.25, 0.03, 0.04), "purple": (0.20, 0.06, 0.30), "pink": (0.85, 0.35, 0.45), "brown": (0.18, 0.09, 0.04),
    "tan": (0.50, 0.33, 0.17), "cream": (0.78, 0.70, 0.52),
}
HAIR_COLOURS = {"black": (0.03, 0.025, 0.02), "dark_brown": (0.10, 0.05, 0.025), "brown": (0.20, 0.11, 0.05),
                "auburn": (0.35, 0.08, 0.03), "blonde": (0.75, 0.55, 0.25), "grey": (0.62, 0.61, 0.60),
                "white": (0.85, 0.85, 0.83)}
SKINS = {  # linear values: the renderer brightens them, so real brown skin needs low numbers
    "very_light": (0.82, 0.60, 0.50), "light": (0.72, 0.48, 0.37), "medium": (0.56, 0.35, 0.24),
    "tan": (0.38, 0.21, 0.12), "brown": (0.20, 0.10, 0.055), "dark": (0.09, 0.045, 0.025)}
EYES = {"blue": (0.10, 0.16, 0.22), "brown": (0.26, 0.17, 0.08), "green": (0.10, 0.22, 0.12), "grey": (0.25, 0.27, 0.28),
        "dark": (0.06, 0.04, 0.03)}
AGES = ("child", "young", "adult", "old")
BUILDS = ("slim", "average", "stocky")
HEIGHTS = ("short", "average", "tall")
HAIR = ("short_hair", "knit_cap")
BEARDS = ("none", "full")
COAT_LENGTHS = ("short", "long")

FIELDS = {  # field -> allowed values
    "age": AGES, "build": BUILDS, "height": HEIGHTS, "skin": tuple(SKINS), "hair": HAIR,
    "hair_color": tuple(HAIR_COLOURS), "beard": BEARDS, "eyes": tuple(EYES), "coat": tuple(COLOURS),
    "coat_length": COAT_LENGTHS, "trousers": tuple(COLOURS), "boots": tuple(COLOURS),
}
DEFAULTS = {"age": "adult", "build": "average", "height": "average", "skin": "medium", "hair": "short_hair",
            "hair_color": "brown", "beard": "none", "eyes": "brown", "coat": "navy", "coat_length": "long",
            "trousers": "charcoal", "boots": "brown"}


def problems(recipe: dict) -> list[str]:
    """What is wrong with a recipe, in plain words; [] means it can be built."""
    if not isinstance(recipe, dict):
        return ["a recipe must be an object"]
    out = []
    name = recipe.get("name")
    if not isinstance(name, str) or not name.strip() or not name.replace(" ", "").replace("-", "").isalpha():
        out.append("name must be letters only")
    for field, allowed in FIELDS.items():
        v = recipe.get(field, DEFAULTS[field])
        if v not in allowed:
            out.append(f"{field} must be one of {', '.join(allowed)} (got {v!r})")
    if recipe.get("age") == "child" and recipe.get("beard", "none") != "none":
        out.append("a child has no beard")
    return out


def char_id(recipe: dict) -> str:
    return recipe["name"].strip().lower().replace(" ", "_").replace("-", "_")


def build_settings(recipe: dict) -> dict:
    """The full settings dict characters.build_character needs. Call problems() first."""
    r = {**DEFAULTS, **{k: v for k, v in recipe.items() if v is not None}}
    age, build, height = r["age"], r["build"], r["height"]
    h = {"short": 0.93, "average": 1.0, "tall": 1.05}[height] * {"child": 0.72, "young": 0.97, "adult": 1.0, "old": 0.98}[age]
    girth = {"slim": 0.84, "average": 0.95, "stocky": 1.1}[build]
    width = {"slim": 0.9, "average": 0.97, "stocky": 1.06}[build]
    head = 1.06 if age == "child" else 1.0  # children get relatively bigger heads, for appeal
    hair_rgb = HAIR_COLOURS["grey" if age == "old" and r["hair_color"] in ("black", "dark_brown", "brown") else r["hair_color"]]
    coat = COLOURS[r["coat"]]
    bright = sum(coat) / 3 > 0.35
    long_coat = r["coat_length"] == "long"
    return {
        "name": r["name"].strip(),
        "body": {"height": round(h, 3), "shoulders": width, "hips": round(width * 1.01, 3), "girth": girth},
        "head": tuple(round(v * head, 4) for v in (0.12, 0.13, 0.147)),
        "skin": SKINS[r["skin"]],
        # light scattering under the skin glows on thin parts (hands, ears); deeper tones need much less of it
        "sss": {"very_light": 0.15, "light": 0.15, "medium": 0.12, "tan": 0.06, "brown": 0.03, "dark": 0.02}[r["skin"]],
        "eyes": {"iris": EYES[r["eyes"]], "radius": 0.032 if age == "child" else 0.03, "bags": age == "old"},
        "brows": {"color": hair_rgb, "size": (0.032, 0.012, 0.011 if age == "old" else 0.009)},
        "cheeks": (0.04, 0.027, 0.031),
        "nose": (0.022, 0.026, 0.027) if age in ("child", "young") else (0.026, 0.03, 0.031),
        "ears": (0.017, 0.033, 0.043),
        "mouth": {"z": -0.068, "width": 0.033, "color": (0.28, 0.07, 0.07)},
        "beard": None if r["beard"] == "none" else {"color": hair_rgb, "moustache": True},
        "top": {"kind": r["hair"], "color": hair_rgb if r["hair"] == "short_hair" else COLOURS["grey"]},
        "coat": {"color": coat, "rough": 0.35 if bright else 0.85, "bump": 0.05 if bright else 0.25,
                 "bump_scale": 40 if bright else 120, "skirt_bottom": 0.56 if long_coat else 0.66,
                 "skirt_flare": 1.05, "collar": {"height": 0.08, "flare": 0.03, "open": 0.4},
                 "buttons": {"color": (0.75, 0.55, 0.22) if not bright else (0.08, 0.07, 0.06), "metal": 0.0 if bright else 1.0,
                             "columns": (0.0,), "rows": (1.36, 1.25, 1.14), "size": (0.013, 0.006, 0.010)}},
        "trousers": COLOURS[r["trousers"]],
        "boots": {"color": COLOURS[r["boots"]], "rough": 0.35},
    }


def load_cast(folder: Path = CAST_DIR) -> dict[str, dict]:
    """id -> settings for every valid recipe file in folder (invalid ones are skipped with a message)."""
    out = {}
    for f in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else []:
        try:
            recipe = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            print(f"recipe {f.name}: not valid JSON, skipped")
            continue
        bad = problems(recipe)
        if bad:
            print(f"recipe {f.name}: " + "; ".join(bad) + " (skipped)")
            continue
        out[char_id(recipe)] = build_settings(recipe)
    return out


def save(recipe: dict, folder: Path = CAST_DIR) -> Path:
    bad = problems(recipe)
    if bad:
        raise ValueError("; ".join(bad))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{char_id(recipe)}.json"
    path.write_text(json.dumps(recipe, indent=1), encoding="utf-8")
    return path
