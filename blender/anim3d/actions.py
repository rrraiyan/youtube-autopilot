"""Motion for the 3D story characters: one character's action list in, keyframes on its rig and face out.

animate() plays the shot frame by frame. Each frame it builds the whole pose in layers:
  1. the body action active at that time (walk_to, turn_to, sit, stand_up, point, pick_up) or standing still;
  2. where the head and eyes look (look_at, the head leading every turn, nod, shake_head);
  3. the face (the cast mood, mood actions, blinks);
  4. short reactions (startle, flinch, sigh, shiver);
  5. idle life that never stops: breathing, slow weight shifts, small eye movements, blinks every 2.5-5 s.
Every body action starts and ends in the plain standing (or seated) pose, with eased fades, so nothing pops.

Feet never slide. After the bones are posed, the root (the rig's origin) is placed so that the lowest point of the
lowest boot stays exactly where it was on the previous frame and rests on the floor. Walking forward, turning on the
spot (pivoting round the planted foot), sitting down (the hips move back over the seat) and leaning all come out of
that one rule: the body travels only as far as the stepping carries it. A walk's stride is tuned beforehand, by
simulating the steps, so that the last step lands on the target.

Conventions (core.turn): angles about X on the spine, neck and head are positive forwards / looking down; about Z
positive turns to the character's left (+X at rest); eye_yaw and eye_pitch use the same senses.
"""
from __future__ import annotations

import math
import random
import zlib
from collections import defaultdict

from mathutils import Quaternion, Vector

try:
    from . import core
except ImportError:  # imported as a plain module with anim3d/ on sys.path
    import core

X, Y, Z = core.X, core.Y, core.Z
SIDES = (("L", 1), ("R", -1))
OTHER = {"L": "R", "R": "L"}
BODY_ACTIONS = ("walk_to", "turn_to", "sit", "stand_up", "point", "pick_up", "idle")
FACE_KEYS = ("lid_open", "brow_lift", "brow_tilt", "mouth")
FACE_REST = {"lid_open": 1.0, "brow_lift": 0.0, "brow_tilt": 0.0, "mouth": 0.0}

STOP_SHORT_CHARACTER = 0.7  # walk_to another character stops this far from them (metres)
STOP_SHORT_CAMERA = 1.2  # walk_to "camera" stops this far from the camera_front mark
SEAT_HEIGHT = 0.45  # when a seat mark has no seat_height
REACH_HEIGHT = 0.8  # when a pick_up mark has no reach_height

# one gait cycle per leg, c from 0 (heel strike) to 1; stance is 0-0.5, swing 0.5-1
KNEE_CURVE = ((0.0, 0.05), (0.12, 0.18), (0.30, 0.07), (0.43, 0.25), (0.52, 0.62), (0.65, 0.98), (0.80, 0.60),
              (0.94, 0.08))
# the boot's angle to the floor, toes up positive: heel strike, flat, heel rises, push off, toes lifted in the swing
PITCH_CURVE = ((0.0, 0.22), (0.08, 0.02), (0.30, 0.0), (0.40, -0.12), (0.50, -0.52), (0.60, -0.30), (0.72, 0.04),
               (0.88, 0.14))

# small posture changes that go with each mood: bone -> (x, y, z) angles; upper arm y is "inwards" (signed per side)
MOOD_POSE = {
    "calm": {},
    "happy": {"chest": (-0.03, 0, 0), "head": (-0.04, 0, 0)},
    "sad": {"head": (0.16, 0, 0), "neck": (0.05, 0, 0), "chest": (0.07, 0, 0), "upper_arm": (0, 0.03, 0)},
    "worried": {"head": (0.06, 0, 0), "chest": (0.03, 0, 0), "upper_arm": (0, 0.03, 0)},
    "surprised": {"head": (-0.06, 0, 0), "chest": (-0.04, 0, 0)},
    "angry": {"head": (0.07, 0, 0), "chest": (-0.02, 0, 0)},
    "curious": {"head": (-0.02, 0.10, 0)},
    "scared": {"head": (0.06, 0, 0), "chest": (0.06, 0, 0), "upper_arm": (0, 0.06, 0)},
}


# ================================================================ small helpers


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _fwd(h):
    """Unit xy vector a character with heading h faces."""
    return Vector((math.sin(h), -math.cos(h)))


def _rot(h, x, y):
    c, s = math.cos(h), math.sin(h)
    return Vector((c * x - s * y, s * x + c * y))


def _curve(keys, c):
    """A smooth closed curve through (c, value) keys, c in [0, 1) (cubic Hermite, periodic)."""
    c %= 1.0
    n = len(keys)
    ext = [(keys[-1][0] - 1, keys[-1][1])] + list(keys) + [(keys[0][0] + 1, keys[0][1]), (keys[1][0] + 1, keys[1][1])]
    j = n
    for i in range(1, n + 1):
        if ext[i][0] <= c < ext[i + 1][0]:
            j = i
            break
    (cm, vm), (c0, v0), (c1, v1), (c2, v2) = ext[j - 1], ext[j], ext[j + 1], ext[j + 2]
    h = c1 - c0
    u = (c - c0) / h
    m0 = (v1 - vm) / (c1 - cm) * h
    m1 = (v2 - v0) / (c2 - c0) * h
    u2, u3 = u * u, u * u * u
    return (2 * u3 - 3 * u2 + 1) * v0 + (u3 - 2 * u2 + u) * m0 + (-2 * u3 + 3 * u2) * v1 + (u3 - u2) * m1


def _aim(base, direction):
    """The bone rotation (in its own frame) that points a bone with posed parent frame `base` along `direction`."""
    local = base.to_3x3().inverted() @ direction
    if local.length < 1e-9:
        return Quaternion()
    return Vector((0, 1, 0)).rotation_difference(local.normalized())


# ================================================================ the track other modules read


class Track:
    """Where a character is on every frame (1..total): `root` {frame: (x, y)}, `heading` {frame: radians} and
    `head` {frame: (x, y, z)}, the middle of the head bone in the world (about eye level)."""

    def __init__(self, cid):
        self.id = cid
        self.root, self.heading, self.head = {}, {}, {}
        self.first = self.last = None

    def add(self, frame, root_xy, heading, head_xyz):
        self.root[frame], self.heading[frame], self.head[frame] = root_xy, heading, head_xyz
        self.first = frame if self.first is None else min(self.first, frame)
        self.last = frame if self.last is None else max(self.last, frame)

    def _at(self, table, frame):
        return table[int(_clamp(int(round(frame)), self.first, self.last))]

    def root_at(self, frame):
        return self._at(self.root, frame)

    def heading_at(self, frame):
        return self._at(self.heading, frame)

    def head_at(self, frame):
        return self._at(self.head, frame)


# ================================================================ skeleton maths (forward kinematics)


class _Skeleton:
    """Posed bone matrices (armature space) from bone rotations, the same way Blender computes them."""

    def __init__(self, rig):
        bones = list(rig.data.bones)

        def depth(b):
            d = 0
            while b.parent:
                d, b = d + 1, b.parent
            return d

        bones.sort(key=depth)
        self.order = [b.name for b in bones]
        self.parent = {b.name: (b.parent.name if b.parent else None) for b in bones}
        self.M = {b.name: b.matrix_local.copy() for b in bones}
        self.Minv = {k: v.inverted() for k, v in self.M.items()}
        self.rel = {n: (self.Minv[p] @ self.M[n] if p else self.M[n].copy()) for n, p in self.parent.items()}
        self.length = {b.name: b.length for b in bones}

    def fk(self, q):
        P = {}
        for n in self.order:
            p = self.parent[n]
            base = P[p] @ self.rel[n] if p else self.rel[n]
            r = q.get(n)
            P[n] = base @ r.to_matrix().to_4x4() if r is not None else base
        return P


class _Lock:
    """Places the root so the lowest point of the lowest boot keeps its place on the floor."""

    def __init__(self, xy):
        self.xy = Vector(xy)
        self.prev = None
        self.prev_h = 0.0

    def step(self, pts, heading):
        """pts: {(side, i): (local point, height above its rest height)}. Returns the root's height."""
        key = min(pts, key=lambda k: pts[k][1])
        if self.prev is not None:
            cp, cn = self.prev[key][0], pts[key][0]
            self.xy = self.xy + _rot(self.prev_h, cp.x, cp.y) - _rot(heading, cn.x, cn.y)
        self.prev, self.prev_h = pts, heading
        return -pts[key][1]


def _leg(a=0.0, k=0.04, pitch=0.0, roll=0.0, planted=True, u=None):
    """One leg: thigh forward angle a (world), knee bend k, boot angle to the floor (toes up +), sideways roll."""
    return {"a": a, "k": k, "pitch": pitch, "roll": roll, "planted": planted, "u": u}


# ================================================================ stepping turn (used by turn_to, walk_to, sit)


class _Steps:
    """Turn on the spot from h0 to h1 in small steps: the head leads, the body pivots round the planted foot while
    the other foot lifts and comes round; an optional last step brings the twisted foot back in line."""

    def __init__(self, t0, h0, h1, step_time, settle=True, delay=0.15):
        d = _wrap(h1 - h0)
        self.t0, self.h0, self.h1 = t0, h0, h0 + d
        n = 0 if abs(d) < 0.04 else max(1, math.ceil(abs(d) / 0.85))
        side = "L" if d > 0 else "R"  # step first with the foot on the side we turn to
        t = t0 + (delay if n else 0.0)
        self.steps = []
        for _ in range(n):
            self.steps.append((t, step_time, side, d / n))
            t += step_time
            side = OTHER[side]
        if settle and n:
            self.steps.append((t, step_time * 0.85, side, 0.0))
            t += step_time * 0.85
        self.end = t

    def heading(self, t):
        h = self.h0
        for ts, dur, _, dd in self.steps:
            if t >= ts + dur:
                h += dd
            elif t > ts:
                h += dd * core.ease(((t - ts) / dur - 0.12) / 0.72)
        return h

    def pose(self, t, bp):
        bp["heading"] = self.heading(t)
        bp["head_lead"] = _clamp(_wrap(self.h1 - bp["heading"]), -1.1, 1.1) * core.ease((t - self.t0) / 0.22)
        ang = bp["ang"]
        ang["chest"][2] += 0.15 * _clamp(_wrap(self.h1 - bp["heading"]), -0.8, 0.8)
        for ts, dur, side, _ in self.steps:
            if ts <= t < ts + dur:
                u = (t - ts) / dur
                lift = math.sin(math.pi * u)
                bp["legs"][side] = _leg(a=0.20 * lift, k=0.04 + 0.55 * lift, pitch=0.08 * lift, planted=False, u=u)
                piv = OTHER[side]
                bp["legs"][piv]["k"] += 0.05 * lift
                sgn = 1 if piv == "L" else -1
                for s, _ in SIDES:  # hips over the planted foot
                    bp["legs"][s]["roll"] += 0.03 * sgn * lift
                ang["pelvis"][1] += -0.025 * sgn * lift
                ang["spine"][1] += 0.015 * sgn * lift
        bp["idle"] = 0.0 if self.steps and self.t0 <= t < self.end else bp["idle"]
        return bp


# ================================================================ body actions (segments)


class _Turn:
    def __init__(self, m, a, t0):
        p = m.target_xy(a.get("target"), m.frame_of(a["end"]))
        h1 = core.heading_to(m.lock.xy, p) if p is not None and (p - m.lock.xy).length > 0.05 else m.heading
        d = abs(_wrap(h1 - m.heading))
        n = 0 if d < 0.04 else max(1, math.ceil(d / 0.85))
        span = max(a["end"] - t0, 0.4)
        step = _clamp((span - 0.15) / (n + 0.85), 0.3, 0.55) if n else 0.45
        self.steps = _Steps(t0, m.heading, h1, step)
        self.m, self.end = m, self.steps.end

    def done(self, t):
        return t >= self.end

    def pose(self, t, f):
        return self.steps.pose(t, self.m.base_bp())

    def finish(self):
        pass


class _Walk:
    def __init__(self, m, a, t0):
        self.m, self.a, self.t0 = m, a, t0
        self.span_end = max(a["end"], t0 + 0.5)
        self.plan = None
        self.end = None
        self.turn = None
        self.tg = t0
        dest = m.walk_dest(a, m.lock.xy, m.frame_of(a["end"]))
        if dest is None or (dest - m.lock.xy).length < 0.12:
            self.end = t0  # nothing to do
            return
        h = core.heading_to(m.lock.xy, dest)
        d = _wrap(h - m.heading)
        if abs(d) > 0.15:
            n = max(1, math.ceil(abs(d) / 0.85))
            step = _clamp(0.3 * (self.span_end - t0) / (n + 1), 0.32, 0.45)
            self.turn = _Steps(t0, m.heading, h, step, settle=False, delay=0.12)
            self.tg = self.turn.end

    def done(self, t):
        return self.end is not None and t >= self.end

    def _make_plan(self, t):
        m = self.m
        dest = m.walk_dest(self.a, m.lock.xy, m.frame_of(self.a["end"]))
        D = (dest - m.lock.xy).length
        if D < 0.12:
            self.end = t
            return
        lead = max(("L", "R"), key=lambda s: abs(m.yaw_rel[s]) + (0.001 if s == "L" else 0))
        self.plan = m.plan_gait(D, max(self.span_end - t, 0.3), lead)
        self.plan.update(t0=t, h0=m.heading, h=core.heading_to(m.lock.xy, dest), dest=dest)
        self.end = t + self.plan["N"] * self.plan["tau"]

    def pose(self, t, f):
        m = self.m
        bp = m.base_bp()
        if self.turn is not None and t < self.tg:
            return self.turn.pose(t, bp)
        if self.plan is None and self.end is None:
            self._make_plan(t)
        if self.plan is None:
            return bp
        p = self.plan
        tw = t - p["t0"]
        bp["heading"] = p["h0"] + _wrap(p["h"] - p["h0"]) * core.ease(tw / p["tau"])
        m.gait(p, tw, bp)
        return bp

    def finish(self):
        pass


class _Sit:
    def __init__(self, m, a, t0, up=False):
        self.m, self.up = m, up
        if up:
            self.th, self.psi = m.seat
            self.steps = None
            self.ts = t0
        else:
            mk = m.marks.get(a.get("target")) or {}
            self.th, self.psi = m.seat_angles(mk.get("seat_height", SEAT_HEIGHT))
            if "heading" in mk:
                h1 = mk["heading"]
            elif "xy" in mk and (Vector(mk["xy"]) - m.lock.xy).length > 0.1:
                h1 = core.heading_to(Vector(mk["xy"]), m.lock.xy)  # face away from the seat
            else:
                h1 = m.heading
            self.steps = _Steps(t0, m.heading, h1, 0.42) if abs(_wrap(h1 - m.heading)) > 0.2 else None
            self.ts = self.steps.end if self.steps else t0
        end = a["end"] if a else t0 + 1.2
        self.end = self.ts + _clamp(end - self.ts, 1.0, 1.6)

    def done(self, t):
        return t >= self.end

    def pose(self, t, f):
        m = self.m
        bp = m.base_bp(seated=False)
        if self.steps is not None and t < self.ts:
            return self.steps.pose(t, bp)
        p = _clamp((t - self.ts) / (self.end - self.ts), 0.0, 1.0)
        m.apply_sit(bp, 1.0 - p if self.up else p, self.th, self.psi)
        return bp

    def finish(self):
        if self.up:
            self.m.seat = None
        else:
            self.m.seat = (self.th, self.psi)


class _Reach:
    """point (arm straight towards the target) and pick_up (lean, reach the target, bring the hand back)."""

    def __init__(self, m, a, t0, pick):
        self.m, self.pick, self.t0 = m, pick, t0
        self.target = a.get("target")
        p = m.point_of(self.target, m.frame_of(t0), REACH_HEIGHT if pick else None)
        self.p = p
        if pick:
            self.end = t0 + _clamp(a["end"] - t0, 1.2, 3.0)
        else:
            self.end = t0 + max(a["end"] - t0, 0.6)
        if p is None:
            self.side = "R"
        else:
            v = p.xy - m.lock.xy
            loc = _rot(-m.heading, v.x, v.y)
            self.side = "L" if loc.x > 0.02 else "R"
            h = p.z
            self.lean = _clamp((1.3 - h) / 0.9, 0.08, 0.75)
            self.squat = _clamp((0.65 - h) / 0.45, 0.0, 1.0)
            self.yaw = _clamp(_wrap(core.heading_to(m.lock.xy, p.xy) - m.heading), -0.6, 0.6)

    def done(self, t):
        return t >= self.end

    def pose(self, t, f):
        m = self.m
        bp = m.base_bp()
        if self.p is None:
            return bp
        p = m.point_of(self.target, f, REACH_HEIGHT if self.pick else None) or self.p
        ang = bp["ang"]
        sign = 1 if self.side == "L" else -1
        if self.pick:
            r = (t - self.t0) / (self.end - self.t0)
            w = core.ease(r / 0.4) * (1 - core.ease((r - 0.6) / 0.4))
            wa = core.ease(r / 0.36) * (1 - core.ease((r - 0.62) / 0.33))
            ang["pelvis"][0] += self.lean * 0.45 * w
            ang["spine"][0] += self.lean * 0.30 * w
            ang["chest"][0] += self.lean * 0.25 * w
            ang["head"][0] -= self.lean * 0.3 * w
            if not m.seat:
                sq = self.squat * w
                for s, _ in SIDES:
                    lg = bp["legs"][s]
                    lg["a"] += 0.9 * sq
                    lg["k"] += 1.35 * sq + 0.08 * w
                    lg["a"] += 0.04 * w
            ang["spine"][2] += self.yaw * 0.3 * w
            ang["chest"][2] += self.yaw * 0.4 * w
            bp["arms"][self.side] = {"target": p, "w": wa, "pole": (sign * 0.8, 0.6, -0.6)}
            bp["look"].append((p, w))
        else:
            dur = self.end - self.t0
            fade = min(0.45, dur / 3)
            w = core.ease((t - self.t0) / fade) * (1 - core.ease((t - (self.end - fade)) / fade))
            ang["spine"][2] += self.yaw * 0.2 * w
            ang["chest"][2] += self.yaw * 0.35 * w
            bp["arms"][self.side] = {"target": p, "w": w, "pole": (sign * 0.5, 0.6, -1.0), "point": True}
            bp["look"].append((p, w))
        bp["idle"] *= 1 - w
        return bp

    def finish(self):
        pass


# ================================================================ the motion of one character


class _Motion:
    def __init__(self, character, cast_entry, actions, set_info, fps, total_frames, others):
        self.ch = character
        self.rig = character.rig
        self.rest = character.rest
        self.fps = fps
        self.n = int(total_frames)
        self.others = dict(others or {})
        self.marks = dict(getattr(set_info, "marks", None) or {})
        self.cid = getattr(character, "id", None) or cast_entry.get("id", "someone")
        self.sk = _Skeleton(self.rig)
        self.T, self.S = character.thigh_len, character.shin_len
        rng = random.Random(zlib.crc32(str(self.cid).encode()))
        self.rng = rng

        # boot contact points (armature space at rest): heel, ball, toe, all at the sole's rest height
        self.contact = {}
        for s, _ in SIDES:
            b = self.rig.data.bones[f"foot_{s}"]
            ank, toe = b.head_local.copy(), b.tail_local.copy()
            z = toe.z
            ball = ank.lerp(toe, 0.7)
            pts = [Vector((ank.x, ank.y + 0.035, z)), Vector((ball.x, ball.y, z)), Vector((toe.x, toe.y, z))]
            inv = self.sk.Minv[f"foot_{s}"]
            self.contact[s] = [(inv @ p, p.z) for p in pts]
        self.ankle_z = self.rig.data.bones["foot_L"].head_local.z

        acts = sorted((a for a in actions if isinstance(a, dict) and "start" in a and "end" in a),
                      key=lambda a: a["start"])
        self.body = [a for a in acts if a.get("do") in BODY_ACTIONS and a.get("do") != "idle"]
        self.looks = [a for a in acts if a.get("do") == "look_at"]
        self.nods = [a for a in acts if a.get("do") == "nod"]
        self.shakes = [a for a in acts if a.get("do") == "shake_head"]
        self.moods = [a for a in acts if a.get("do") == "mood"]
        self.reacts = [a for a in acts if a.get("do") == "react"]
        self.base_mood = cast_entry.get("mood", "calm")

        # idle life, different for each character
        self.ph = [rng.uniform(0, 2 * math.pi) for _ in range(6)]
        self.breath = rng.uniform(3.3, 4.0)
        t, self.blinks = rng.uniform(0.4, 2.0), []
        while t < self.n / fps + 1:
            self.blinks.append(t)
            t += rng.uniform(2.5, 5.0)
        t, self.saccades = 0.0, [(0.0, 0.0, 0.0)]
        while t < self.n / fps + 1:
            t += rng.uniform(0.8, 2.4)
            self.saccades.append((t, rng.uniform(-0.08, 0.08), rng.uniform(-0.035, 0.035)))
        self.flinch_side = rng.choice((-1, 1))

        # where the character starts
        at = cast_entry.get("at")
        mk = self.marks.get(at) or {}
        xy = Vector(mk.get("xy", (0.0, 0.0)))
        self.heading = self.initial_heading(cast_entry, xy)
        self.seat = None
        first = self.body[0] if self.body else None
        if first and first["do"] == "stand_up":
            self.seat = self.seat_angles(mk.get("seat_height", SEAT_HEIGHT))
            self.heading = mk.get("heading", self.heading)
        elif first and first["do"] == "sit" and first.get("target") == at and mk:
            hs = mk.get("heading", self.heading)
            xy = xy + _fwd(hs) * self.seat_offset(mk.get("seat_height", SEAT_HEIGHT))
        self.lock = _Lock(xy)
        self.yaw_rel = {"L": 0.0, "R": 0.0}
        self.foot_world = {"L": self.heading, "R": self.heading}
        self.was_planted = {"L": True, "R": True}
        self.lift_yaw = {"L": 0.0, "R": 0.0}
        self.lift_u0 = {"L": 0.0, "R": 0.0}
        self.seg = None
        self.bi = 0
        self.pending = None
        self.head_prev = Vector((xy.x, xy.y, character.eye_height or 1.6))

    # ------------------------------------------------------------ places

    def frame_of(self, t):
        return int(_clamp(round(t * self.fps) + 1, 1, self.n))

    def initial_heading(self, cast_entry, xy):
        facing = cast_entry.get("facing", "camera")
        cam = self.marks.get("camera_front")
        if facing in ("camera", "left", "right", "away"):
            base = core.heading_to(xy, cam["xy"]) if cam else 0.0
            return base + {"camera": 0.0, "left": -math.pi / 2, "right": math.pi / 2, "away": math.pi}[facing]
        p = self.target_xy(facing, 1)
        return core.heading_to(xy, p) if p is not None and (p - xy).length > 0.05 else 0.0

    def target_xy(self, target, f):
        if target == "camera":
            cam = self.marks.get("camera_front")
            return Vector(cam["xy"]) if cam else Vector((0.0, -4.0))
        if target in self.others:
            return Vector(self.others[target].root_at(f))
        if target in self.marks:
            return Vector(self.marks[target]["xy"])
        if target is not None:
            print(f"[actions] {self.cid}: target '{target}' is not a mark, an animated character or 'camera'")
        return None

    def point_of(self, target, f, default_h=None):
        """A 3D point for look_at, point and pick_up."""
        if target == "camera":
            cam = self.marks.get("camera_front")
            xy = cam["xy"] if cam else (0.0, -4.0)
            return Vector((xy[0], xy[1], self.ch.eye_height or 1.6))
        if target in self.others:
            return Vector(self.others[target].head_at(f))
        m = self.marks.get(target)
        if m:
            dh = default_h if default_h is not None else 0.8 * (self.ch.eye_height or 1.6)
            h = m.get("look_height", m.get("reach_height", dh))
            return Vector((m["xy"][0], m["xy"][1], h))
        return None

    def walk_dest(self, a, from_xy, f_end):
        tg = a.get("target")
        short = 0.0
        if tg == "camera":
            p, short = self.target_xy(tg, f_end), STOP_SHORT_CAMERA
        elif tg in self.others:
            p, short = self.target_xy(tg, f_end), STOP_SHORT_CHARACTER
        elif tg in self.marks:
            m = self.marks[tg]
            p = Vector(m["xy"])
            if "seat_height" in m:  # stop in front of a seat, so that sitting puts the hips over it
                hs = m.get("heading", core.heading_to(p, from_xy))
                p = p + _fwd(hs) * self.seat_offset(m["seat_height"])
        else:
            self.target_xy(tg, f_end)  # prints the warning
            return None
        v = p - from_xy
        if short:
            p = from_xy + v * max(0.0, (v.length - short) / max(v.length, 1e-6))
        return p

    # ------------------------------------------------------------ seats

    def seat_angles(self, seat_h):
        """Thigh angle forward and shin angle (feet forward of the knees +) that put the hips on the seat."""
        hip = self.ch.hip_height
        drop = seat_h + 0.1 * hip / 0.92 - self.ankle_z
        th = 1.45
        c = (drop - self.T * math.cos(th)) / self.S
        if c >= 1.0:
            psi = 0.0
            th = max(0.5, math.acos(_clamp((drop - self.S) / self.T, 0.0, 1.0)))
        else:
            psi = math.acos(max(c, math.cos(0.75)))
        return th, psi

    def seat_offset(self, seat_h):
        """How far the feet end up in front of the hips when seated (the hips move back this much)."""
        th, psi = self.seat_angles(seat_h)
        q = {}
        legs = {s: _leg(a=th, k=th - psi) for s, _ in SIDES}
        self.leg_quats(q, legs, (0.0, 0.0, 0.0), {"L": 0.0, "R": 0.0})
        P = self.sk.fk(q)
        pts = self.contacts(P)
        d = 0.0
        for s, _ in SIDES:
            local, _ = self.contact[s][1]
            rest = self.sk.M[f"foot_{s}"] @ local
            d += -(pts[(s, 1)][0].y - rest.y) / 2
        return d

    def apply_sit(self, bp, p, th, psi):
        """Pose for sitting down at progress p (0 standing .. 1 seated); stand_up plays it backwards."""
        low = core.ease(p)
        lean = math.sin(math.pi * p)
        theta = th * low
        sh = psi * low - 0.22 * lean
        for s, _ in SIDES:
            bp["legs"][s].update(a=theta, k=theta - sh + 0.04 * (1 - low), pitch=0.0)
        ang = bp["ang"]
        ang["pelvis"][0] += 0.45 * lean + 0.04 * low
        ang["spine"][0] += 0.08 * lean
        ang["chest"][0] += 0.06 * lean - 0.03 * low
        ang["head"][0] += -0.3 * lean - 0.02 * low
        ang["neck"][0] += -0.1 * lean
        for s, sign in SIDES:
            ang[f"upper_arm_{s}"][0] += -0.35 * lean
            wk = core.ease((p - 0.55) / 0.45)
            if wk > 0:
                bp["arms"][s] = {"knee": True, "w": wk, "pole": (sign * 1.0, 0.6, 0.2)}
        bp["seated"] = low
        bp["idle"] *= 1 - low

    # ------------------------------------------------------------ walking

    def gait(self, plan, tw, bp):
        """Fill bp with the walk at time tw since the gait started."""
        A, N, tau = plan["A"], plan["N"], plan["tau"]
        total = N * tau
        tw = _clamp(tw, 0.0, total)
        R = min(tau, total / 2)
        env = core.ease(tw / R) * (1 - core.ease((tw - (total - R)) / R))
        g = env * _clamp(A / 0.35, 0.55, 1.25)
        lead = plan["lead"]
        c = {lead: 0.75 + tw / (2 * tau)}
        c[OTHER[lead]] = c[lead] + 0.5
        for s, _ in SIDES:
            cc = c[s] % 1.0
            planted = cc < 0.5
            bp["legs"][s] = _leg(a=A * env * math.cos(2 * math.pi * cc),
                                 k=_curve(KNEE_CURVE, cc) * g + 0.04 * (1 - g),
                                 pitch=_curve(PITCH_CURVE, cc) * g,
                                 planted=planted, u=None if planted else (cc - 0.5) / 0.5)
        ang = bp["ang"]
        fl = math.cos(2 * math.pi * c["L"])  # left leg forward amount
        st = math.sin(2 * math.pi * c["L"])  # left leg mid-stance
        ang["pelvis"][2] += -0.07 * g * fl  # the hip of the forward leg comes forward
        ang["pelvis"][1] += -0.035 * g * st  # the swing side drops
        for s, _ in SIDES:
            bp["legs"][s]["roll"] += 0.03 * g * st  # hips over the standing foot
        ang["spine"][2] += 0.06 * g * fl
        ang["chest"][2] += 0.06 * g * fl  # shoulders turn against the hips
        ang["spine"][0] += 0.035 * env
        ang["head"][0] += -0.03 * env
        amp = 0.75 * A * env
        for s, sign in SIDES:
            sw = math.cos(2 * math.pi * c[OTHER[s]] - 0.35)  # arms swing with the opposite leg, a beat late
            ang[f"upper_arm_{s}"][0] += -amp * sw
            ang[f"forearm_{s}"][0] += -0.25 * max(0.0, sw) * env
            ang[f"hand_{s}"][0] += -0.1 * max(0.0, -sw) * env
        bp["walk"] = env
        bp["idle"] *= 1 - env
        return bp

    def sim_travel(self, plan):
        """How far a planned gait carries the body (simulated with the same feet-on-the-floor rule)."""
        lock = _Lock((0.0, 0.0))
        total = plan["N"] * plan["tau"]
        k = 0
        while True:
            tw = min(k / self.fps, total)
            bp = {"legs": {s: _leg() for s, _ in SIDES}, "ang": defaultdict(lambda: [0.0, 0.0, 0.0]), "idle": 1.0}
            self.gait(plan, tw, bp)
            q = {}
            pel = bp["ang"]["pelvis"]
            q["pelvis"] = self.pelvis_quat(pel)
            self.leg_quats(q, bp["legs"], pel, {"L": 0.0, "R": 0.0})
            lock.step(self.contacts(self.sk.fk(q)), 0.0)
            if tw >= total:
                break
            k += 1
        return -lock.xy.y

    def plan_gait(self, D, W, lead):
        """Steps (N), step time (tau) and stride angle (A) for a straight walk of D metres in about W seconds."""
        best = None
        for N in range(1, 120):
            tau = W / N
            L = D / max(N - 1, 0.7)
            if 0.42 <= tau <= 0.72 and 0.18 <= L <= 0.8:
                cost = ((tau - 0.56) / 0.08) ** 2 + ((L - 0.58) / 0.12) ** 2
                if best is None or cost < best[0]:
                    best = (cost, N, tau)
        if best:
            N, tau = best[1], best[2]
        elif D / W > 1.0:  # too little time: walk briskly and arrive late rather than slide
            N, tau = max(2, math.ceil(D / 0.75) + 1), 0.42
        else:  # lots of time: a slow walk that arrives early
            N, tau = max(2, math.ceil(D / 0.3) + 1), 0.72
        for _ in range(40):
            plan = {"N": N, "tau": tau, "lead": lead, "A": 0.75}
            if self.sim_travel(plan) >= D:
                break
            N += 1
        lo, hi = 0.0, 0.75
        for _ in range(18):
            mid = (lo + hi) / 2
            plan["A"] = mid
            if self.sim_travel(plan) < D:
                lo = mid
            else:
                hi = mid
        plan["A"] = (lo + hi) / 2
        return plan

    # ------------------------------------------------------------ bones

    def turn(self, bone, axis, angle):
        return core.turn(self.rest, bone, axis, angle)

    def pelvis_quat(self, pel):
        return self.turn("pelvis", Z, pel[2]) @ self.turn("pelvis", X, pel[0]) @ self.turn("pelvis", Y, pel[1])

    def leg_quats(self, q, legs, pel, yaw_rel):
        px, py, pz = pel
        for s, _ in SIDES:
            lg = legs[s]
            th, sh, ft = f"thigh_{s}", f"shin_{s}", f"foot_{s}"
            q[th] = (self.turn(th, Z, yaw_rel[s] - 0.9 * pz) @ self.turn(th, Y, lg["roll"] - 0.85 * py)
                     @ self.turn(th, X, -(lg["a"] + px)))
            q[sh] = self.turn(sh, X, lg["k"])
            q[ft] = self.turn(ft, X, -(lg["pitch"] - (lg["a"] - lg["k"])))

    def contacts(self, P):
        out = {}
        for s, _ in SIDES:
            Pf = P[f"foot_{s}"]
            for i, (local, rz) in enumerate(self.contact[s]):
                v = Pf @ local
                out[(s, i)] = (v, v.z - rz)
        return out

    def foot_yaw(self, s, leg, heading):
        """A planted foot keeps its direction on the floor; a lifted one comes back in line with the body."""
        if leg["planted"]:
            if not self.was_planted[s]:
                self.foot_world[s] = heading + self.yaw_rel[s]
            yaw = _wrap(self.foot_world[s] - heading)
        else:
            u = leg["u"] if leg["u"] is not None else 1.0
            if self.was_planted[s]:
                self.lift_yaw[s], self.lift_u0[s] = self.yaw_rel[s], u
            prog = (u - self.lift_u0[s]) / max(1e-3, 1.0 - self.lift_u0[s])
            yaw = self.lift_yaw[s] * (1 - core.ease(prog / 0.8))
        self.was_planted[s] = leg["planted"]
        self.yaw_rel[s] = yaw
        return yaw

    def ik_arm(self, q, P, s, target, pole, extend=False):
        """Upper arm and forearm rotations that bring the hand to `target` (armature space)."""
        sk = self.sk
        ua, fa, hd = f"upper_arm_{s}", f"forearm_{s}", f"hand_{s}"
        base_ua = P[sk.parent[ua]] @ sk.rel[ua]
        S = base_ua.translation.copy()
        l1 = sk.length[ua]
        l2 = sk.length[fa] + 0.6 * sk.length[hd]
        d = target - S
        if d.length < 1e-6:
            d = Vector((0, -0.3, 0))
        dn = d.normalized()
        dist = (l1 + l2) * 0.97 if extend else _clamp(d.length, 0.12, (l1 + l2) * 0.995)
        cos_a = _clamp((l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist), -1.0, 1.0)
        A = math.acos(cos_a)
        pv = Vector(pole)
        perp = pv - dn * pv.dot(dn)
        if perp.length < 1e-6:
            perp = Vector((0, 1, 0)) - dn * dn.y
        perp.normalize()
        elbow = S + dn * (l1 * math.cos(A)) + perp * (l1 * math.sin(A))
        q_ua = _aim(base_ua, elbow - S)
        base_fa = (base_ua @ q_ua.to_matrix().to_4x4()) @ sk.rel[fa]
        q_fa = _aim(base_fa, S + dn * dist - base_fa.translation)
        return {ua: q_ua, fa: q_fa}

    # ------------------------------------------------------------ the layers

    def base_bp(self, seated=None):
        bp = {"heading": self.heading, "legs": {s: _leg() for s, _ in SIDES},
              "ang": defaultdict(lambda: [0.0, 0.0, 0.0]), "arms": {}, "look": [], "head_lead": 0.0,
              "idle": 1.0, "seated": 0.0, "walk": 0.0}
        if (self.seat if seated is None else seated):
            self.apply_sit(bp, 1.0, *self.seat)
        return bp

    def next_segment(self, t):
        if self.pending is not None:
            a, self.pending = self.pending, None
            return self.make_segment(a, t)
        while self.bi < len(self.body):
            a = self.body[self.bi]
            if a["start"] > t + 1e-6:
                return None
            self.bi += 1
            if self.seat and a["do"] in ("walk_to", "turn_to"):  # stand up first
                self.pending = a
                return _Sit(self, None, t, up=True)
            seg = self.make_segment(a, t)
            if seg is not None:
                return seg
        return None

    def make_segment(self, a, t):
        do = a["do"]
        if do == "walk_to":
            return _Walk(self, a, t)
        if do == "turn_to":
            return _Turn(self, a, t)
        if do == "sit":
            return None if self.seat else _Sit(self, a, t)
        if do == "stand_up":
            return _Sit(self, a, t, up=True) if self.seat else None
        if do in ("point", "pick_up"):
            return _Reach(self, a, t, pick=(do == "pick_up"))
        return None

    def body_pose(self, t, f):
        if self.seg is not None and self.seg.done(t):
            self.seg.finish()
            self.seg = None
        if self.seg is None:
            self.seg = self.next_segment(t)
            while self.seg is not None and self.seg.done(t):  # an action with nothing to do
                self.seg.finish()
                self.seg = self.next_segment(t)
        return self.seg.pose(t, f) if self.seg is not None else self.base_bp()

    def mood_weights(self, t):
        w = {self.base_mood: 1.0}
        for a in self.moods:
            k = core.window(t, a["start"], a["end"], 0.3)
            if k > 0 and a.get("value"):
                for m in w:
                    w[m] *= 1 - k
                w[a["value"]] = w.get(a["value"], 0.0) + k
        return w

    def reactions(self, t, ang, legs, seated, face):
        stand = 1.0 - seated
        for a in self.reacts:
            v, r = a.get("value"), t - a["start"]
            span = a["end"] - a["start"]
            if r < 0 or r > max(span, 2.6) + 0.5:
                continue
            if v == "startle":
                j = core.ease(r / 0.07) * (1 - core.ease((r - 0.18) / 0.8))
                ang["chest"][0] += -0.14 * j
                ang["spine"][0] += -0.05 * j
                ang["head"][0] += -0.10 * j
                ang["neck"][0] += -0.04 * j
                for s, sign in SIDES:
                    ang[f"upper_arm_{s}"][0] += -0.30 * j
                    ang[f"upper_arm_{s}"][1] += -0.10 * sign * j
                    ang[f"forearm_{s}"][0] += -0.5 * j
                    legs[s]["k"] += 0.16 * j * stand
                    legs[s]["a"] += 0.08 * j * stand
                face["lid_open"] += 0.35 * j
                face["brow_lift"] += 0.012 * j
                face["brow_tilt"] += 0.08 * j
                face["mouth"] += -0.2 * j
            elif v == "flinch":
                j = core.ease(r / 0.09) * (1 - core.ease((r - 0.3) / 0.6))
                sd = self.flinch_side
                ang["chest"][0] += 0.16 * j
                ang["chest"][2] += 0.22 * sd * j
                ang["spine"][2] += 0.10 * sd * j
                ang["head"][0] += 0.18 * j
                ang["head"][2] += 0.30 * sd * j
                for s, sign in SIDES:
                    ang[f"upper_arm_{s}"][0] += -0.45 * j
                    ang[f"upper_arm_{s}"][1] += 0.10 * sign * j
                    ang[f"forearm_{s}"][0] += -1.1 * j
                    legs[s]["k"] += 0.14 * j * stand
                    legs[s]["a"] += 0.07 * j * stand
                face["lid_mul"] *= 1 - 0.65 * j
                face["brow_tilt"] += 0.15 * j
                face["brow_lift"] += -0.004 * j
                face["mouth"] += -0.4 * j
            elif v == "sigh":
                inh = core.ease(r / 0.8) * (1 - core.ease((r - 0.8) / 0.5))
                exh = core.ease((r - 0.8) / 0.6) * (1 - core.ease((r - 1.8) / 0.7))
                ang["chest"][0] += -0.05 * inh + 0.08 * exh
                ang["spine"][0] += 0.03 * exh
                ang["head"][0] += -0.05 * inh + 0.12 * exh
                for s, sign in SIDES:
                    ang[f"upper_arm_{s}"][1] += 0.03 * sign * exh
                face["lid_open"] += -0.25 * exh
                face["brow_tilt"] += 0.08 * exh
                face["brow_lift"] += 0.003 * inh
                face["mouth"] += -0.15 * exh
            elif v == "shiver":
                e = core.window(r, 0.0, max(span, 1.0), 0.3)
                osc = 0.6 * math.sin(2 * math.pi * 9.5 * r) + 0.4 * math.sin(2 * math.pi * 13.7 * r + 1.0)
                ang["chest"][0] += 0.07 * e
                ang["chest"][2] += 0.025 * osc * e
                ang["chest"][1] += 0.015 * osc * e
                ang["head"][1] += 0.02 * osc * e
                ang["head"][0] += 0.05 * e
                for s, sign in SIDES:  # arms wrapped round the body
                    ang[f"upper_arm_{s}"][0] += -0.35 * e
                    ang[f"upper_arm_{s}"][1] += 0.18 * sign * e
                    ang[f"forearm_{s}"][0] += -1.5 * e
                    legs[s]["k"] += 0.05 * e * stand
                face["lid_open"] += -0.1 * e
                face["brow_tilt"] += 0.12 * e
                face["brow_lift"] += 0.002 * osc * e
                face["mouth"] += -0.3 * e

    def gaze(self, t, f, bp, ang):
        """Head, neck (and chest beyond about 70 degrees) and eyes towards what the character looks at."""
        head, h = self.head_prev, bp["heading"]
        srcs = []
        for a in self.looks:
            # a look that begins with the shot is already under way (the character was looking before the cut),
            # so it does not swing round from neutral in the first few frames
            s0 = a["start"] - (0.6 if a["start"] <= 0.25 else 0.0)
            ws = core.window(t, s0 + 0.06, a["end"], 0.4)
            wf = core.window(t, s0, a["end"], 0.14)
            if ws <= 0 and wf <= 0:
                continue
            p = self.point_of(a.get("target"), f)
            if p is not None:
                srcs.append((p, ws, wf))
        for p, w in bp["look"]:
            srcs.append((p, w, min(1.0, w * 1.6)))
        ys = ps = yf = pf = 0.0
        wmax = 0.0
        for p, ws, wf in srcs:
            d = p.xy - head.xy
            yaw = _wrap(core.heading_to(head.xy, p.xy) - h) if d.length > 0.05 else 0.0
            pitch = math.atan2(head.z - p.z, max(d.length, 0.05))
            ys += (yaw - ys) * ws
            ps += (pitch - ps) * ws
            yf += (yaw - yf) * wf
            pf += (pitch - pf) * wf
            wmax = max(wmax, ws, wf)
        lead = bp["head_lead"] * (1 - wmax)
        ys += lead
        yf += lead
        ya = 0.9 * ys
        nh = _clamp(ya, -1.2, 1.2)
        torso = _clamp(ya - nh, -0.8, 0.8)
        ang["head"][2] += 0.65 * nh
        ang["neck"][2] += 0.35 * nh
        ang["chest"][2] += 0.6 * torso
        ang["spine"][2] += 0.4 * torso
        pa = 0.85 * _clamp(ps, -0.35, 0.3)  # a head tipped further makes the cap swallow the face; the eyes do the rest
        ang["head"][0] += 0.7 * pa
        ang["neck"][0] += 0.3 * pa
        ey = _clamp(yf - (nh + torso), -0.5, 0.5)
        ep = _clamp(pf - pa, -0.35, 0.35)
        # small idle eye movements when not looking at anything in particular
        free = 1.0 - min(1.0, wmax + abs(bp["head_lead"]))
        sx = sy = 0.0
        for i in range(1, len(self.saccades)):
            ts, dx, dy = self.saccades[i]
            if ts > t:
                break
            k = core.ease((t - ts) / 0.06)
            sx += (dx - sx) * k
            sy += (dy - sy) * k
        return ey + sx * free, ep + sy * free

    def compose(self, t, f, bp):
        ang, legs = bp["ang"], bp["legs"]
        idle = bp["idle"]
        # resting arms, breathing, slow weight shifts, a head that never quite holds still
        for s, sign in SIDES:
            ang[f"upper_arm_{s}"][1] += 0.07 * sign
            ang[f"forearm_{s}"][0] += -0.28
            ang[f"hand_{s}"][0] += -0.15
        br = math.sin(2 * math.pi * t / self.breath + self.ph[0])
        ang["chest"][0] += -0.014 * br
        ang["spine"][0] += -0.006 * br
        ang["neck"][0] += 0.012 * br
        for s, sign in SIDES:
            ang[f"upper_arm_{s}"][1] += 0.008 * sign * br
        shift = 0.7 * math.sin(2 * math.pi * t / 7.1 + self.ph[1]) + 0.3 * math.sin(2 * math.pi * t / 11.3 + self.ph[2])
        if idle > 0:
            for s, sign in SIDES:
                legs[s]["roll"] += 0.022 * shift * idle
                if shift * sign < 0:  # the leg carrying less weight relaxes its knee
                    legs[s]["k"] += 0.07 * abs(shift) * idle
            ang["pelvis"][1] += -0.025 * shift * idle
            ang["spine"][1] += 0.015 * shift * idle
            ang["chest"][1] += 0.01 * shift * idle
        ang["head"][2] += 0.03 * math.sin(2 * math.pi * t / 5.3 + self.ph[3])
        ang["head"][0] += 0.012 * math.sin(2 * math.pi * t / 4.1 + self.ph[4])

        # mood posture and face
        mw = self.mood_weights(t)
        face = dict.fromkeys(FACE_KEYS, 0.0)
        face["lid_mul"] = 1.0
        mf = getattr(self.ch, "MOOD_FACE", {}) or {}
        for mood, w in mw.items():
            vals = mf.get(mood, {})
            for k in FACE_KEYS:
                face[k] += w * vals.get(k, FACE_REST[k])
            for bone, (x, y, z) in MOOD_POSE.get(mood, {}).items():
                if bone == "upper_arm":
                    for s, sign in SIDES:
                        ang[f"upper_arm_{s}"][1] += w * y * sign
                else:
                    a3 = ang[bone]
                    a3[0] += w * x
                    a3[1] += w * y
                    a3[2] += w * z

        self.reactions(t, ang, legs, bp["seated"], face)

        for a in self.nods:
            w = core.window(t, a["start"], a["end"], 0.15)
            if w > 0:
                v = math.sin(math.pi * (t - a["start"]) / 0.6) ** 2
                ang["head"][0] += 0.17 * w * v
                ang["neck"][0] += 0.05 * w * v
        for a in self.shakes:
            w = core.window(t, a["start"], a["end"], 0.15)
            if w > 0:
                v = math.sin(2 * math.pi * (t - a["start"]) / 0.62)
                ang["head"][2] += 0.30 * w * v
                ang["neck"][2] += 0.08 * w * v

        eyes = self.gaze(t, f, bp, ang)

        q = {}
        pel = ang["pelvis"]
        q["pelvis"] = self.pelvis_quat(pel)
        yaw_rel = {s: self.foot_yaw(s, legs[s], bp["heading"]) for s, _ in SIDES}
        self.leg_quats(q, legs, pel, yaw_rel)
        for bone, (x, y, z) in list(ang.items()):
            if bone == "pelvis" or bone not in self.rest:
                continue
            q[bone] = self.turn(bone, Z, z) @ self.turn(bone, X, x) @ self.turn(bone, Y, y)
        return q, face, eyes

    def blink(self, t):
        b = 0.0
        for tb in self.blinks:
            r = t - tb
            if r < -0.1:
                break
            if 0 <= r < 0.05:
                b = max(b, r / 0.05)
            elif 0.05 <= r < 0.09:
                b = 1.0
            elif 0.09 <= r < 0.2:
                b = max(b, 1 - (r - 0.09) / 0.11)
        return b

    # ------------------------------------------------------------ the frame loop

    def run(self):
        rig = self.rig
        rig.rotation_mode = "QUATERNION"
        for pb in rig.pose.bones:
            pb.rotation_mode = "QUATERNION"
        track = Track(self.cid)
        hd_len = self.sk.length.get("head", 0.3)
        for f in range(1, self.n + 1):
            t = (f - 1) / self.fps
            bp = self.body_pose(t, f)
            self.heading = bp["heading"]
            q, face, eyes = self.compose(t, f, bp)
            P = self.sk.fk(q)
            z = self.lock.step(self.contacts(P), self.heading)
            root = Vector((self.lock.xy.x, self.lock.xy.y, z))
            for s, spec_ in bp["arms"].items():
                w = spec_["w"]
                if w <= 1e-3:
                    continue
                if spec_.get("knee"):
                    target = P[f"shin_{s}"].translation + Vector((0.0, -0.03, 0.07))
                else:
                    d = Vector(spec_["target"]) - root
                    loc = _rot(-self.heading, d.x, d.y)
                    target = Vector((loc.x, loc.y, d.z))
                for bone, val in self.ik_arm(q, P, s, target, spec_["pole"], spec_.get("point", False)).items():
                    q[bone] = q[bone].slerp(val, w) if bone in q else val
            hm = P["head"] @ Vector((0.0, hd_len / 2, 0.0)) if "head" in P else Vector((0, 0, 1.6))
            hw = _rot(self.heading, hm.x, hm.y)
            head = Vector((root.x + hw.x, root.y + hw.y, root.z + hm.z))
            self.head_prev = head

            rig.location = root
            rig.rotation_quaternion = Quaternion(Z, self.heading)
            rig.keyframe_insert("location", frame=f)
            rig.keyframe_insert("rotation_quaternion", frame=f)
            for name in self.sk.order:
                pb = rig.pose.bones[name]
                pb.rotation_quaternion = q.get(name, Quaternion())
                pb.keyframe_insert("rotation_quaternion", frame=f)

            lid = _clamp((face["lid_open"]) * face["lid_mul"] * (1 - self.blink(t)), 0.0, 1.35)
            self.ch.key_face(f, eyes[0], eyes[1], lid, face["brow_lift"], face["brow_tilt"],
                             _clamp(face["mouth"], -1.0, 1.0))
            track.add(f, (root.x, root.y), self.heading, (head.x, head.y, head.z))
        if self.seg is not None:
            self.seg.finish()
        return track


def animate(character, cast_entry, actions, set_info, fps, total_frames, others) -> Track:
    """Key `character`'s rig, bones and face on every frame from 1 to total_frames and return its Track.

    cast_entry: the shot's characters[i] ({"id", "at", "facing", "mood"}); actions: only this character's actions;
    set_info: needs `.marks`; others: {id: Track} of characters already animated (targets that are characters).
    """
    return _Motion(character, cast_entry, actions, set_info, fps, total_frames, others).run()
