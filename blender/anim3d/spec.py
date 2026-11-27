"""The shot list: what one 3D shot shows. Plain Python (no Blender), so the story writer and tests can use it.

A shot is a JSON object:

{
  "set": "lamp_room",                       # a set from anim3d.sets.SETS
  "seconds": 6.0,                           # length; the voice timing decides it
  "fps": 24,
  "size": [1080, 1920],                     # width, height (9:16 for reels)
  "characters": [                           # who is in the shot and where they start
    {"id": "elias", "at": "door", "facing": "camera", "mood": "calm"}
  ],
  "actions": [                              # what they do, on the shot's clock (seconds)
    {"who": "elias", "do": "walk_to", "target": "window", "start": 0.0, "end": 3.0},
    {"who": "elias", "do": "look_at", "target": "lamp", "start": 3.2, "end": 4.6},
    {"who": "elias", "do": "mood", "value": "surprised", "start": 4.6, "end": 6.0}
  ],
  "camera": {"move": "push_in", "subject": "elias", "framing": "medium", "angle": "front"},
  "events": [{"type": "lightning", "at": 4.6}]
}

"at" and "target" are named spots (marks) of the set, another character's id, or "camera".
"""
from __future__ import annotations

ACTIONS = {
    "walk_to": "walk to a mark or a character, feet planted, turning to face the way",
    "turn_to": "turn on the spot to face a mark, a character or the camera",
    "look_at": "turn head and eyes (not the body) towards a mark, a character or the camera",
    "idle": "stand: breathe, shift weight, blink",
    "point": "raise an arm and point at a target",
    "sit": "sit down on a chair or stool at the target mark",
    "stand_up": "stand up from sitting",
    "pick_up": "reach down or forward to a target and bring the hand back",
    "mood": "facial expression held for the span: value from MOODS",
    "react": "a short body reaction: value from REACTIONS",
    "nod": "nod the head",
    "shake_head": "shake the head",
}
MOODS = ("calm", "happy", "sad", "worried", "surprised", "angry", "curious", "scared")
REACTIONS = ("startle", "flinch", "sigh", "shiver")
FACINGS = ("camera", "left", "right", "away")
MOVES = ("static", "push_in", "pull_out", "pan_follow", "orbit", "dolly_left", "dolly_right", "crane_up", "handheld")
FRAMINGS = ("wide", "full", "medium", "close", "extreme_close")
ANGLES = ("front", "three_quarter", "side", "over_shoulder", "low", "high")
EVENTS = ("lightning", "lamp_flicker", "door_slam", "wind_gust")
# story objects a shot can show at a mark (blender/anim3d/props.py builds them)
PROPS = ("lantern", "logbook", "letter", "key", "bolt", "bottle", "rope_coil", "toolbox")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(shot: dict, sets: dict | None = None, characters: dict | None = None) -> list[str]:
    """Problems with a shot, in plain words; [] means it can be rendered.

    `sets` maps set name -> list of mark names, `characters` maps id -> anything; both optional (then only the
    shape is checked).
    """
    problems = []
    if not isinstance(shot, dict):
        return ["the shot must be an object"]
    set_name = shot.get("set")
    if not isinstance(set_name, str):
        problems.append("set: missing")
    elif sets is not None and set_name not in sets:
        problems.append(f"set: unknown '{set_name}'")
    marks = set(sets.get(set_name, [])) if sets and isinstance(set_name, str) else None
    seconds = shot.get("seconds")
    if not _num(seconds) or not 0.5 <= seconds <= 30:
        problems.append("seconds: must be a number from 0.5 to 30")
        seconds = 30.0
    if "fps" in shot and shot["fps"] not in (24, 25, 30):
        problems.append("fps: must be 24, 25 or 30")
    size = shot.get("size", [1080, 1920])
    if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and 64 <= v <= 4096 for v in size)):
        problems.append("size: must be [width, height]")

    cast = shot.get("characters", [])
    if not isinstance(cast, list) or not cast:
        problems.append("characters: at least one")
        cast = []
    ids = []
    for c in cast:
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str):
            problems.append("characters: each needs an id")
            continue
        if characters is not None and cid not in characters:
            problems.append(f"characters: unknown '{cid}'")
        if cid in ids:
            problems.append(f"characters: '{cid}' twice")
        ids.append(cid)
        if marks is not None and c.get("at") not in marks:
            problems.append(f"characters: '{cid}' starts at unknown mark '{c.get('at')}'")
        if c.get("facing", "camera") not in FACINGS and c.get("facing") not in (marks or set()) | set(ids):
            problems.append(f"characters: '{cid}' facing '{c.get('facing')}' is not known")
        if c.get("mood", "calm") not in MOODS:
            problems.append(f"characters: '{cid}' mood '{c.get('mood')}' is not one of {', '.join(MOODS)}")

    targets = (marks or set()) | set(ids) | {"camera"}
    for n, a in enumerate(shot.get("actions", [])):
        where = f"actions[{n}]"
        if not isinstance(a, dict):
            problems.append(f"{where}: must be an object")
            continue
        if a.get("who") not in ids:
            problems.append(f"{where}: who '{a.get('who')}' is not in the shot")
        do = a.get("do")
        if do not in ACTIONS:
            problems.append(f"{where}: unknown action '{do}'")
        start, end = a.get("start"), a.get("end")
        if not (_num(start) and _num(end) and 0 <= start < end <= seconds + 1e-6):
            problems.append(f"{where}: start and end must be inside the shot, start before end")
        if do in ("walk_to", "turn_to", "look_at", "point", "sit", "pick_up"):
            if marks is not None and a.get("target") not in targets:
                problems.append(f"{where}: target '{a.get('target')}' is not a mark, a character or 'camera'")
        if do == "mood" and a.get("value") not in MOODS:
            problems.append(f"{where}: mood must be one of {', '.join(MOODS)}")
        if do == "react" and a.get("value") not in REACTIONS:
            problems.append(f"{where}: reaction must be one of {', '.join(REACTIONS)}")
    # one character cannot do two body actions at once (mood, look_at, nod and react may overlap others)
    body = ("walk_to", "turn_to", "sit", "stand_up", "point", "pick_up")
    for cid in ids:
        spans = sorted((a["start"], a["end"]) for a in shot.get("actions", [])
                       if isinstance(a, dict) and a.get("who") == cid and a.get("do") in body
                       and _num(a.get("start")) and _num(a.get("end")))
        for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
            if s2 < e1 - 1e-6:
                problems.append(f"actions: '{cid}' has two body actions at once ({s1}-{e1} and {s2}-{e2})")

    cam = shot.get("camera", {})
    if not isinstance(cam, dict):
        problems.append("camera: must be an object")
    else:
        if cam.get("move", "static") not in MOVES:
            problems.append(f"camera: move must be one of {', '.join(MOVES)}")
        if cam.get("framing", "medium") not in FRAMINGS:
            problems.append(f"camera: framing must be one of {', '.join(FRAMINGS)}")
        if cam.get("angle", "front") not in ANGLES:
            problems.append(f"camera: angle must be one of {', '.join(ANGLES)}")
        if "subject" in cam and cam["subject"] not in ids + list(marks or []):
            problems.append(f"camera: subject '{cam['subject']}' is not in the shot")
    for n, e in enumerate(shot.get("events", [])):
        if not isinstance(e, dict) or e.get("type") not in EVENTS or not _num(e.get("at")):
            problems.append(f"events[{n}]: needs a type from {', '.join(EVENTS)} and a time 'at'")
    for n, p in enumerate(shot.get("props", [])):
        if not isinstance(p, dict) or p.get("kind") not in PROPS:
            problems.append(f"props[{n}]: kind must be one of {', '.join(PROPS)}")
        elif marks is not None and p.get("at") not in marks:
            problems.append(f"props[{n}]: at '{p.get('at')}' is not a mark of this set")
    return problems
