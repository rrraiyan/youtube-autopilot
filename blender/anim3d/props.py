"""Story props: small objects a shot can show ("props": [{"kind": "logbook", "at": "table"}]).

Runs inside Blender. Each prop is a few soft primitives in the same toy-like style as the sets. A prop placed at a
mark with a reach_height (a table, shelf or stove) sits on that surface, about half a metre in front of where a
character stands; at any other mark it sits on the floor half a metre to the side. The names live in spec.PROPS so code outside Blender
(the planner, checks) knows them; add a builder here and a name there to add a prop.
"""
from __future__ import annotations

import math

try:
    from . import core
except ImportError:
    import core

AHEAD = 0.55  # metres in front of a mark with a surface
SIDE = 0.5  # metres to the side of a floor mark


def _m():
    return {
        "brass": core.material("prop_brass", (0.78, 0.55, 0.24), 0.28, metal=1.0),
        "iron": core.material("prop_iron", (0.06, 0.06, 0.065), 0.45, metal=0.85),
        "leather": core.material("prop_leather", (0.22, 0.06, 0.035), 0.55),
        "paper": core.material("prop_paper", (0.80, 0.74, 0.60), 0.8),
        "glass": core.material("prop_glass", (0.70, 0.80, 0.75), 0.05),
        "wood": core.material("prop_wood", (0.30, 0.17, 0.08), 0.6),
        "rope": core.material("prop_rope", (0.50, 0.38, 0.22), 0.9, bump=0.6, bump_scale=110),
        "flame": core.material("prop_flame", (1, 0.7, 0.3), 1.0, emission=(1.0, 0.62, 0.24), strength=30),
        "red": core.material("prop_red", (0.50, 0.04, 0.03), 0.5),
    }


def _lantern(n, M):
    return [core.box(n + "_base", (0.07, 0.07, 0.03), (0, 0, 0.015), M["brass"], kind="cylinder"),
            core.box(n + "_glass", (0.06, 0.06, 0.13), (0, 0, 0.095), M["glass"], kind="cylinder"),
            core.blob(n + "_flame", (0.012, 0.012, 0.025), (0, 0, 0.09), M["flame"]),
            core.box(n + "_cap", (0.075, 0.075, 0.03), (0, 0, 0.175), M["brass"], kind="cylinder"),
            core.box(n + "_ring", (0.03, 0.03, 0.03), (0, 0, 0.21), M["brass"], kind="cylinder")]


def _logbook(n, M):
    return [core.box(n + "_cover", (0.26, 0.19, 0.035), (0, 0, 0.0175), M["leather"]),
            core.box(n + "_pages", (0.25, 0.18, 0.028), (0.004, 0, 0.0175), M["paper"])]


def _letter(n, M):
    return [core.box(n + "_paper", (0.16, 0.11, 0.004), (0, 0, 0.002), M["paper"], rot=(0, 0, 0.3)),
            core.blob(n + "_seal", (0.014, 0.014, 0.004), (0.02, 0.0, 0.006), M["red"])]


def _key(n, M):
    return [core.box(n + "_bow", (0.025, 0.025, 0.006), (-0.05, 0, 0.003), M["iron"], kind="cylinder"),
            core.box(n + "_shaft", (0.09, 0.012, 0.008), (0.0, 0, 0.004), M["iron"]),
            core.box(n + "_bit", (0.012, 0.025, 0.008), (0.04, 0.012, 0.004), M["iron"])]


def _bolt(n, M):
    return [core.box(n + "_head", (0.025, 0.025, 0.012), (0, 0, 0.012), M["iron"], kind="cylinder", segments=6, rot=(0, math.pi / 2, 0)),
            core.box(n + "_shank", (0.008, 0.008, 0.09), (0.05, 0, 0.012), M["iron"], kind="cylinder", rot=(0, math.pi / 2, 0))]


def _bottle(n, M):
    return [core.box(n + "_body", (0.04, 0.04, 0.16), (0, 0, 0.08), M["glass"], kind="cylinder"),
            core.box(n + "_neck", (0.015, 0.015, 0.06), (0, 0, 0.19), M["glass"], kind="cylinder"),
            core.box(n + "_cork", (0.014, 0.014, 0.02), (0, 0, 0.23), M["wood"], kind="cylinder")]


def _rope_coil(n, M):
    return [core.blob(n + f"_loop{i}", (0.16 - 0.015 * i, 0.16 - 0.015 * i, 0.03), (0, 0, 0.03 + 0.045 * i), M["rope"], kind="cylinder")
            for i in range(3)]


def _toolbox(n, M):
    return [core.box(n + "_box", (0.36, 0.18, 0.15), (0, 0, 0.075), M["wood"]),
            core.box(n + "_handle", (0.26, 0.02, 0.06), (0, 0, 0.18), M["iron"])]


BUILDERS = {"lantern": _lantern, "logbook": _logbook, "letter": _letter, "key": _key, "bolt": _bolt,
            "bottle": _bottle, "rope_coil": _rope_coil, "toolbox": _toolbox}


def place_all(props: list[dict], marks: dict) -> list:
    """Build every prop of the shot at its mark. Returns the created objects."""
    if not props:
        return []
    M = _m()
    made = []
    for i, p in enumerate(props):
        m = marks.get(p.get("at"))
        build = BUILDERS.get(p.get("kind"))
        if not m or not build:
            continue
        h = m.get("heading", 0.0)
        if "reach_height" in m:  # on the surface in front of the character
            x, y = m["xy"][0] + math.sin(h) * AHEAD, m["xy"][1] - math.cos(h) * AHEAD
            z = max(0.0, m["reach_height"] - 0.03)
        else:  # on the floor beside the character (in front would block the camera at open marks)
            x, y = m["xy"][0] + math.cos(h) * SIDE, m["xy"][1] + math.sin(h) * SIDE
            z = 0.0
        root = core.empty(f"prop{i}_{p['kind']}", (x, y, z))
        root.rotation_euler[2] = h
        for obj in build(f"prop{i}_{p['kind']}", M):
            obj.parent = root  # parts are built around the origin, so they follow the empty
            made.append(obj)
    return made
