# anim3d: how the 3D modules fit together

One shot list in (`spec.py`), one folder of PNG frames out. Blender 5.3 runs everything from code, with no window:

```
blender -b --factory-startup --python blender/render_shot.py -- --spec shot.json --out out/shot1 [--first N --last N --scale 50 --samples 16 --still N]
```

World rules: metres, Z up, floor at z = 0. A character at rest faces -Y. Heading is the Z rotation in radians: 0 faces -Y (towards a front camera), +pi/2 faces +X. `core.heading_to(src, dst)` gives the heading to look from one point to another.

Every module imports shared helpers from `core.py` and must not change `core.py` or `spec.py`. Ask the lead if you need a new helper, or add a private one in your own file.

## sets.py — places

- `SETS: dict[str, callable]`: set name to builder. Must include `lamp_room`, `kitchen`, `stairs`.
- `MARKS: dict[str, dict[str, dict]]`: set name to `{mark: {"xy": (x, y), "heading": rad, ...}}`. Optional keys: `"seat_height"` (for `sit`), `"reach_height"` (for `pick_up` and `point`). Every set has a `"camera_front"` mark and at least five others. Story writers and `spec.validate` read the mark names from this table without building anything.
- `build_set(name) -> SetInfo`, a small class with:
  - `name`
  - `marks` (the same as `MARKS[name]`)
  - `lights: dict[str, bpy light object]`
  - `radius`: how far the camera may go from the centre
  - `key_event(event_type, at_seconds, fps, total_frames)`: keys lightning, lamp flicker, door slam or wind gust
  - `ambient(fps, total_frames)`: keys the always-on life of the set (a flickering lamp, rain on the windows)

## characters.py — people

- `CHARACTERS: dict[str, dict]`: id to look settings. Must include `elias` (older keeper: navy wool coat, grey knit cap, grey beard, stern but kind) and `tom` (younger, slimmer assistant: bright yellow oilskin raincoat, no hat, short brown hair, nervous and curious). The soft, lifelike style of `blender/soft_character_test.py`, not wooden.
- `build_character(cid) -> Character`, a class with:
  - `id`, `rig` (armature object), `rest` (for `core.turn`)
  - `J`: rest joint positions, the same joint and bone names as `soft_character_test.py`: pelvis, spine, chest, neck, head, `upper_arm_L`/`R`, `forearm_L`/`R`, `hand_L`/`R`, `thigh_L`/`R`, `shin_L`/`R`, `foot_L`/`R`
  - `thigh_len`, `shin_len`, `hip_height`, `eye_height`, `height`
  - `key_face(frame, eye_yaw, eye_pitch, lid_open, brow_lift, brow_tilt, mouth)`: eyes in radians in the head's frame; `lid_open` 0 is closed, 1 open, 1.3 wide; `brow_lift` in metres (about -0.01 to 0.015); `brow_tilt` in radians (positive is the inner ends up, which reads as worry); `mouth` from -1 (frown) through 0 to 1 (smile), shown under the moustache or beard. No lip-sync.
  - `MOOD_FACE: dict[mood, dict]`: the face settings for each of `spec.MOODS`

## actions.py — motion

- `animate(character, cast_entry, actions, set_info, fps, total_frames, others) -> Track`
  - `cast_entry`: the shot's `characters[i]`
  - `actions`: only this character's actions
  - `others`: `{id: Track}` of characters already animated (for targets that are characters)
  - It keys the rig (location and rotation), every bone (quaternions via `core.turn`) and the face (through `character.key_face`) on every frame from 1 to total_frames.
  - Idle life is always on: breathing, small weight shifts, blinks every 2.5 to 5 seconds. Feet stay planted: the body drops as the standing leg shortens. No foot slides.
  - Implements every action in `spec.ACTIONS`; moods ease over about 0.3 s.
- `Track`: per frame, the character's root `(x, y)`, its heading, and the head's world position (frame -> values), so the camera can follow and others can look at it.

## camera.py — the camera

- `setup_camera(shot, set_info, tracks: dict[id, Track], fps, total_frames) -> camera object`
  - Keys a camera for `shot["camera"]`: move, framing, angle, subject. Frames 9:16 or 16:9 from `shot["size"]`.
  - Depth of field focused on the subject's head. Never inside a wall: stays within `set_info.radius - 0.3` of the centre. Smooth, with no jitter except for `handheld`.

## render_shot.py — the entry point (owned by the camera module's builder)

1. Read the spec. Run `spec.validate(shot, {n: list(m) for n, m in MARKS.items()}, CHARACTERS)`; stop with the problems listed if there are any.
2. `core.reset_scene()`, then `build_set`, `build_character` for each cast member, `animate` each character in cast order, `set_info.ambient` plus `key_event` for each event, then `setup_camera`.
3. Render settings: EEVEE (or Cycles with `--engine cycles`), AgX, the given scale and samples. Render each frame as its own still: Blender's animation render left early frames dark here.
4. Write `frame_%04d.png` into `--out`.

## cloud/blender_app.py — rendering on Modal (owned by the camera module's builder)

- A Modal app with Blender installed in the container image (the official Linux build).
- One function renders a range of frames for a spec. A `main` splits a shot's frames across many containers, collects the PNGs and encodes an mp4 with FFmpeg.
- Modal has no GPU here: default to Cycles on CPU, with an option to try EEVEE.
- It can't be run on Prangon's laptop (no Modal sign-in), so keep it small and readable, and say what is untested.
