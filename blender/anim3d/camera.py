"""The camera: one keyed camera per shot, from shot["camera"] = {move, framing, angle, subject}.

Film grammar used here (plain words):
- Framing sets how much of the person shows (wide room ... eyes only). Each framing has its own lens: wide shots
  use a short lens, close-ups a long one, so faces are not stretched. If the room is too small for the distance a
  framing needs, the lens gets shorter to keep the framing (never below 18 mm; past that the framing gets looser).
- The subject's head sits on the upper third line; full and wide shots keep the feet in frame.
- A walking subject gets lead room: the frame leaves more space ahead of them than behind.
- The aim follows a smoothed head position, so the walk's bob does not shake the picture.
- Moves ease in and out over the whole shot. Handheld adds slow, small drift (no shake).
- The camera never leaves a circle of set_info.radius - 0.3 around the set's centre (so never inside a wall).
- Depth of field focuses on the subject's head; the f-stop opens up as the framing gets tighter.

Angles: "front" looks from the set's camera_front mark side (where "facing camera" points); three_quarter and side
swing round towards the way the subject faces; over_shoulder looks past another cast member's shoulder; low and
high are the front view from below or above.
"""
from __future__ import annotations

import math

import bpy
from mathutils import Euler, Quaternion, Vector

from . import core

# framing -> (lens mm, visible height at the subject in metres for 9:16, for 16:9, f-stop)
FRAMES = {
    "wide": (24, 4.6, 4.0, 8.0),
    "full": (32, 2.5, 2.3, 5.6),
    "medium": (40, 1.4, 1.05, 4.0),
    "close": (60, 0.75, 0.55, 2.8),
    "extreme_close": (85, 0.38, 0.28, 2.0),
}
# angle -> (degrees swung round from the front view, camera height rule)
ANGLE_SWING = {"front": 0.0, "three_quarter": 35.0, "side": 80.0, "over_shoulder": 0.0, "low": 0.0, "high": 0.0}
MIN_LENS, MAX_LENS = 18.0, 135.0  # below 18 mm a small room bends too much; framing loosens instead
WALL_MARGIN = 0.3


# ---------------------------------------------------------------- reading tracks (tolerant of the Track's shape)

def _lookup(store, f: int, total: int):
    if store is None:
        return None
    if callable(store):
        return store(f)
    if isinstance(store, dict):
        if f in store:
            return store[f]
        if not store:
            return None
        keys = sorted(store)
        return store[min(keys, key=lambda k: abs(k - f))]
    if isinstance(store, (list, tuple)):
        if not store:
            return None
        i = f if len(store) > total else f - 1  # a list may be padded at index 0 or start at frame 1
        return store[max(0, min(len(store) - 1, i))]
    return None


def _field(track, names):
    for n in names:
        if isinstance(track, dict) and n in track:
            return track[n]
        if hasattr(track, n):
            return getattr(track, n)
    return None


def _sample_track(track, total: int):
    """(roots [(x, y)], headings [rad], heads [Vector]) for frames 1..total, read from whatever the Track holds."""
    root_s = _field(track, ("root", "roots", "xy", "root_xy", "pos", "position"))
    head_s = _field(track, ("head", "heads", "head_pos", "head_world", "head_position"))
    hd_s = _field(track, ("heading", "headings", "yaw"))
    roots, heads, headings = [], [], []
    for f in range(1, total + 1):
        h = _lookup(head_s, f, total)
        r = _lookup(root_s, f, total)
        if r is None and h is not None:
            r = (h[0], h[1])
        if h is None and r is not None:
            h = (r[0], r[1], 1.6)
        if r is None:
            r, h = (0.0, 0.0), (0.0, 0.0, 1.6)
        a = _lookup(hd_s, f, total)
        roots.append((float(r[0]), float(r[1])))
        heads.append(Vector((float(h[0]), float(h[1]), float(h[2]))))
        headings.append(float(a) if a is not None else (headings[-1] if headings else 0.0))
    return roots, headings, heads


def _mark_track(mark: dict, total: int):
    xy = tuple(mark.get("xy", (0.0, 0.0)))
    z = float(mark.get("reach_height", mark.get("seat_height", 1.2)))
    return [xy] * total, [float(mark.get("heading", 0.0))] * total, [Vector((xy[0], xy[1], z))] * total


# ---------------------------------------------------------------- small maths

def _smooth(values, frames: float):
    """Gaussian smoothing over about `frames` frames (values: floats or Vectors)."""
    n = len(values)
    if n < 3 or frames < 1:
        return list(values)
    sigma = frames / 2.0
    reach = int(sigma * 3)
    w = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-reach, reach + 1)]
    out = []
    for i in range(n):
        acc, tot = None, 0.0
        for k, wk in zip(range(-reach, reach + 1), w):
            j = min(max(i + k, 0), n - 1)
            acc = values[j] * wk if acc is None else acc + values[j] * wk
            tot += wk
        out.append(acc / tot)
    return out


def _unit(x, y):
    d = math.hypot(x, y)
    return (x / d, y / d) if d > 1e-6 else (0.0, -1.0)


def _rot(v, deg):
    a = math.radians(deg)
    return (v[0] * math.cos(a) - v[1] * math.sin(a), v[0] * math.sin(a) + v[1] * math.cos(a))


def _facing_vec(heading):
    """World direction a character with this heading faces (heading 0 faces -Y, +pi/2 faces +X)."""
    return (math.sin(heading), -math.cos(heading))


def _ray_to_circle(p, d, c, r):
    """Distance from p along unit d to the circle (c, r); p is assumed inside."""
    px, py = p[0] - c[0], p[1] - c[1]
    b = px * d[0] + py * d[1]
    cc = px * px + py * py - r * r
    disc = b * b - cc
    return max(0.0, -b + math.sqrt(disc)) if disc >= 0 else 0.0


def _clamp_circle(v: Vector, c, r) -> Vector:
    dx, dy = v.x - c[0], v.y - c[1]
    d = math.hypot(dx, dy)
    if d > r:
        return Vector((c[0] + dx * r / d, c[1] + dy * r / d, v.z))
    return v


def _noise(t, seed, freqs=(0.23, 0.51, 0.97)):
    """Slow, smooth wobble in about -1..1 (a sum of sines with fixed, seeded phases)."""
    return sum(math.sin(2 * math.pi * f * t + seed * (i + 1) * 1.7) / (i + 1) for i, f in enumerate(freqs)) / 1.83


# ---------------------------------------------------------------- the camera

def setup_camera(shot: dict, set_info, tracks: dict, fps: int, total_frames: int):
    """Make, key and return the scene camera for this shot (see the module notes)."""
    scene = bpy.context.scene
    cam_spec = shot.get("camera", {}) or {}
    move = cam_spec.get("move", "static")
    framing = cam_spec.get("framing", "medium")
    angle = cam_spec.get("angle", "front")
    cast = [c["id"] for c in shot.get("characters", [])]
    subject = cam_spec.get("subject") or (cast[0] if cast else None)
    marks = getattr(set_info, "marks", {}) or {}
    centre = tuple(getattr(set_info, "centre", getattr(set_info, "center", (0.0, 0.0))))[:2]
    limit = max(0.5, float(getattr(set_info, "radius", 3.0)) - WALL_MARGIN)
    ceiling = float(getattr(set_info, "ceiling", getattr(set_info, "height", 3.0)))
    n = total_frames

    w, h = shot.get("size", [1080, 1920])
    portrait = h >= w
    aspect = w / h
    lens0, h_port, h_land, fstop = FRAMES.get(framing, FRAMES["medium"])
    vis_h = h_port if portrait else h_land
    sensor_h = 36.0 if portrait else 36.0 / (16 / 9)  # a full-frame body, turned upright for 9:16

    # subject path: smoothed so the camera never copies the walk's bob or sway
    if subject in tracks:
        roots, headings, heads = _sample_track(tracks[subject], n)
    elif subject in marks:
        roots, headings, heads = _mark_track(marks[subject], n)
    else:
        roots, headings, heads = [(0.0, 0.0)] * n, [0.0] * n, [Vector((0, 0, 1.6))] * n
    head_s = _smooth(heads, fps * 0.5)
    head_s = [Vector((a.x, a.y, b.z)) for a, b in zip(head_s, _smooth(heads, fps * 1.2))]  # z even calmer
    root_v = _smooth([Vector((x, y, 0)) for x, y in roots], fps * 0.6)

    # the front view: from the subject towards the camera_front mark (where "facing camera" looks)
    mid = root_v[n // 2]
    if "camera_front" in marks:
        cf = marks["camera_front"]["xy"]
        front = _unit(cf[0] - mid.x, cf[1] - mid.y)
    else:  # no camera_front mark: look at the way the subject ends up facing
        front = _facing_vec(headings[-1])
    # three_quarter and side are measured from the way the subject ends up facing, on whichever side has more
    # room (leaning towards the front view when both have room)
    swing = ANGLE_SWING.get(angle, 0.0)
    face = _facing_vec(headings[-1])
    p_end = (root_v[-1].x, root_v[-1].y)
    view = front  # unit vector from subject to camera (horizontal)
    side_sign = 1.0 if (front[0] * face[1] - front[1] * face[0]) >= 0 else -1.0
    if swing:
        def score(c):
            room = min(_ray_to_circle(p_end, c, centre, limit), 3.0)
            return room * (1.0 + 0.5 * (c[0] * front[0] + c[1] * front[1]))
        options = [(_rot(face, swing), 1.0), (_rot(face, -swing), -1.0)]
        view, side_sign = max(options, key=lambda o: score(o[0]))
        side_sign = -side_sign  # orbit and fallbacks swing back towards the face

    # wide / static shots must hold the whole walk: widen the view until the path fits across
    right = (-view[1], view[0])  # camera's right as seen from the camera looking back at the subject
    if framing == "wide" or (move == "static" and framing == "full"):
        across = [r.x * right[0] + r.y * right[1] for r in root_v]
        need_w = (max(across) - min(across)) + 0.9
        vis_h = max(vis_h, need_w / aspect)
    vis_w = vis_h * aspect

    # which other character, for over_shoulder
    other = None
    if angle == "over_shoulder":
        others = [c for c in cast if c != subject and c in tracks]
        if others:
            def gap(cid):
                o = _sample_track(tracks[cid], n)[0][n // 2]
                return math.hypot(o[0] - mid.x, o[1] - mid.y)
            other = min(others, key=gap)
        else:
            view = _rot(face, ANGLE_SWING["three_quarter"] * -side_sign)  # no one to look past: a 3/4 view

    # where the camera's eye sits, before any move
    def cam_height(hd: Vector, d: float) -> float:
        if angle == "low":  # about 20 degrees below the eye line
            return max(0.4, hd.z - max(0.3, 0.38 * d))
        if angle == "high":  # about 25 degrees above it
            return min(hd.z + max(0.35, 0.47 * d), ceiling - 0.3)
        if framing == "wide":
            return 1.4
        return hd.z - 0.04  # eye level

    def aim_z(hd: Vector, vh: float) -> float:
        z = hd.z - vh / 6.0  # head on the upper third line
        if framing == "full":
            z = min(z, vh / 2 - 0.1)  # keep the feet in frame
        elif framing == "wide":
            z = 1.2  # nearly level, so the room's verticals stay upright
        return z

    # lens: shorten it if the room is too small for the distance this framing needs
    lens = lens0
    dist = vis_h * lens / sensor_h
    push = {"push_in": (1.35, 0.8), "pull_out": (0.8, 1.35)}.get(move, (1.0, 1.0))
    if other is None:
        worst = 1.0
        for i in range(0, n, max(1, n // 12)):
            avail = _ray_to_circle((root_v[i].x, root_v[i].y), view, centre, limit)
            worst = min(worst, avail / (dist * max(push)) if dist > 0 else 1.0)
        if worst < 1.0:
            lens = max(MIN_LENS, lens * worst)
            dist = vis_h * lens / sensor_h

    # keyed values per frame
    seed = sum(ord(ch) for ch in f"{shot.get('set')}{subject}{move}") % 97
    cam_pos, aim_pos = [], []
    lead_raw = []
    for i in range(n):
        vel = (root_v[min(i + 1, n - 1)] - root_v[max(i - 1, 0)]) * (fps / 2.0)
        walk = (vel.x * right[0] + vel.y * right[1]) / 1.0
        fx, fy = _facing_vec(headings[i])
        look = 0.6 * (fx * right[0] + fy * right[1])  # standing in profile: leave room on the side they look to
        speed = min(1.0, vel.length / 0.4)
        lead_raw.append(max(-1.0, min(1.0, walk * speed + look * (1 - speed))))
    lead = _smooth(lead_raw, fps * 0.8)
    o_heads = _smooth(_sample_track(tracks[other], n)[2], fps * 0.6) if other else None

    for i in range(n):
        t = i / fps
        p = core.ease(i / max(1, n - 1))
        hd = head_s[i]
        base_xy = Vector((hd.x, hd.y, 0))
        v = view
        d = dist
        if move in ("push_in", "pull_out"):
            d = dist * (push[0] + (push[1] - push[0]) * p)
        elif move == "orbit":
            v = _rot(view, (-20 + 40 * p) * side_sign)  # 40 degrees round, ending nearer the face
        if move == "static":
            # locked off: a wide/full frame holds the whole path; tighter frames hold where the subject ends up
            if vis_h > (h_port if portrait else h_land) + 1e-6:
                base_xy = sum(root_v, Vector((0, 0, 0))) / n
                hd_for_aim = Vector((base_xy.x, base_xy.y, sum(x.z for x in head_s) / n))
            else:
                hd_for_aim = head_s[-1]
                base_xy = Vector((hd_for_aim.x, hd_for_aim.y, 0))
        elif move == "pan_follow":
            # a tripod near the middle of the walk that trucks a little with the subject, panning to keep them
            # (pushed back along the view so it stays the framing's distance from the subject)
            c0 = sum(root_v, Vector((0, 0, 0))) / n
            hxy = Vector((hd.x, hd.y, 0))
            b = c0 + (hxy - c0) * 0.35 - hxy
            bv = b.x * v[0] + b.y * v[1]
            s_ = -bv + math.sqrt(max(0.0, bv * bv - (b.length_squared - d * d)))
            base_xy = hxy + b + Vector((v[0], v[1], 0)) * s_ - Vector((v[0], v[1], 0)) * d
            hd_for_aim = hd
        else:
            hd_for_aim = hd

        if other is not None:
            oh = o_heads[i]
            away = _unit(oh.x - hd.x, oh.y - hd.y)  # from subject towards the other character
            sideways = (-away[1], away[0])
            pos = Vector((oh.x + away[0] * 0.55 + sideways[0] * 0.32, oh.y + away[1] * 0.55 + sideways[1] * 0.32,
                          oh.z + 0.02))
        else:
            pos = Vector((base_xy.x + v[0] * d, base_xy.y + v[1] * d, cam_height(hd_for_aim, d)))
            if move == "crane_up":
                pos.z = 0.6 + (min(hd_for_aim.z + 1.1, ceiling - 0.3) - 0.6) * p
            if move in ("dolly_left", "dolly_right"):
                r_cam = (v[1], -v[0])  # the camera's own right, looking at the subject
                s = (1 if move == "dolly_right" else -1) * (-0.6 + 1.2 * p) * max(0.6, d * 0.5)
                pos.x += r_cam[0] * s
                pos.y += r_cam[1] * s
        aim = Vector((hd_for_aim.x, hd_for_aim.y, aim_z(hd_for_aim, vis_h)))
        if move != "static":
            # lead room: aim a little ahead of a walking subject so the space opens in front of them
            r_cam = Vector(((pos.x - aim.x), (pos.y - aim.y), 0)).normalized()
            r_cam = Vector((-r_cam.y, r_cam.x, 0))  # camera right (looking from pos to aim)
            # `right` is the shot's fixed camera right; r_cam follows moves such as orbit
            sign = 1.0 if Vector((right[0], right[1], 0)).dot(r_cam) >= 0 else -1.0
            aim += r_cam * (lead[i] * sign * vis_w / 6.0)
        if move == "handheld":
            amp = 0.012 + 0.01 * (vis_h / 2.0)
            pos += Vector((_noise(t, seed), _noise(t, seed + 3), _noise(t, seed + 7) * 0.6)) * amp
            aim += Vector((_noise(t * 1.3, seed + 11), _noise(t * 1.3, seed + 13), _noise(t * 1.3, seed + 17))) * amp * 0.6
        pos = _clamp_circle(pos, centre, limit)
        pos.z = min(max(pos.z, 0.3), ceiling - 0.2)
        cam_pos.append(pos)
        aim_pos.append(aim)

    if move != "handheld":  # clamping at the wall can kink the path: smooth it out again
        cam_pos = [_clamp_circle(p, centre, limit) for p in _smooth(cam_pos, fps * 0.4)]

    # the camera object
    data = bpy.data.cameras.new("shot_cam")
    data.lens = lens
    data.sensor_fit = "VERTICAL" if portrait else "HORIZONTAL"
    data.sensor_width = 36.0
    data.sensor_height = 36.0 if portrait else 24.0
    data.clip_start, data.clip_end = 0.05, 100.0
    data.dof.use_dof = True
    data.dof.aperture_fstop = fstop
    cam = bpy.data.objects.new("shot_cam", data)
    core.collection().objects.link(cam)
    scene.camera = cam
    focus = core.empty("cam_focus")
    data.dof.focus_object = focus
    aim_empty = core.empty("cam_aim")  # kept for anyone who wants to see where the camera looks

    if other is not None:  # over the shoulder: set the lens from the actual distance to keep the framing
        dd = sum((cam_pos[i] - head_s[i]).length for i in range(n)) / n
        data.lens = max(MIN_LENS, min(MAX_LENS, dd * sensor_h / vis_h))

    cam.rotation_mode = "XYZ"
    prev = None
    for i in range(n):
        f = i + 1
        t = i / fps
        cam.location = cam_pos[i]
        q = (aim_pos[i] - cam_pos[i]).to_track_quat("-Z", "Y")
        if move == "handheld":
            q = q @ Quaternion((0, 0, 1), math.radians(0.5) * _noise(t * 0.8, seed + 23))
        e = q.to_euler("XYZ", prev) if prev is not None else q.to_euler("XYZ")
        prev = e
        cam.rotation_euler = e
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        focus.location = head_s[i]
        focus.keyframe_insert("location", frame=f)
        aim_empty.location = aim_pos[i]
        aim_empty.keyframe_insert("location", frame=f)
    cam["anim3d"] = f"{move}/{framing}/{angle} subject={subject} lens={data.lens:.0f}mm"
    return cam
