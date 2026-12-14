"""Shot specs -> the per-slot camera table the hook plays.

A shot spec (JSON-able dict):

    {"start": 3400, "end": 3520,              # Slippi frames of game time, inclusive
     "camera": "orbit",                       # game | orbit | hero | behind | push_in | custom
     "target": {"port": 1, "with": 2, "mix": 0.0, "height": null},
     "keys": [{"t": 0, "yaw": 0, "pitch": 10, "dist": 40, "fov": 32,
               "roll": 0, "mix": 0, "height": null}, ...],   # overrides/extends the preset
     "yaw_mode": "world" | "facing",          # facing: 0 = at its face, 90 = front, 180 = its back
     "ease": "smooth" | "linear",
     "smooth": 0.25,                          # target smoothing, seconds (zero lag: both directions)
     "freeze": [{"at": 3480, "frames": 90}],  # hold game frame `at` for N more output frames
     "slowmo": [{"from": 3470, "to": 3490, "factor": 2}],   # each game frame shown `factor` times
     "floor_clamp": true}

Keys are placed on the shot's OUTPUT time (t = 0..1 over every output frame),
so the camera keeps moving through freezes and slow motion. Angles in degrees;
world yaw 0 puts the eye in front of the stage (+z, where the game camera is),
90 to the right (+x). Facing yaw follows the fighter: 0 looks it in the face
from the side it faces, 90 is the front (the game camera's side), 180 is behind
its back, -90 behind the stage; it mirrors when the fighter turns (smoothed).
Pitch above the target is positive, a low hero angle negative.
Distances are in fighter sizes by default ("dist_units": "fighter": one unit
is a stage unit for a fighter whose look-at height is 10, Peach-sized; Pichu's
are half that), or stage units with "dist_units": "stage". The target is the
fighter's feet plus `height` (default: about mid-body for the character).
"""
import math
from dataclasses import dataclass, field

from .hook import HOLD, ROLL_ONLY, SET_CAMERA, SLOT_OFFSET

FPS = 60
DEAD_STATES = set(range(0, 11))
# Height of the look-at point above the feet, by external character id.
HEIGHTS = {24: 5.0, 13: 5.5, 15: 6.0, 4: 6.0, 2: 7.5, 20: 8.0, 12: 11.0, 9: 11.0, 0: 11.0,
           19: 10.0, 18: 11.0, 25: 12.0, 1: 12.0, 5: 13.0}
DEFAULT_HEIGHT = 8.0
SIZE_HEIGHT = 10.0     # look-at height of a "size 1" fighter (dist_units fighter)
# Main floor half-width by stage (floor at y = 0): no eye below it over the stage.
STAGE_HALF_WIDTH = {31: 68.4, 32: 85.6, 2: 63.4, 3: 87.8, 8: 56.0, 28: 77.3}
FLOOR_MARGIN = 1.5
JUMP = 25.0            # units in one frame: a respawn or a warp, never movement

PRESETS = {
    "game": [],
    # a full circle around the target, slightly above
    "orbit": [{"t": 0, "yaw": 0, "pitch": 10, "dist": 42, "fov": 32},
              {"t": 1, "yaw": 360, "pitch": 10, "dist": 42, "fov": 32}],
    # (facing yaw) low, close, slowly drifting across the face: looking up at the hero
    "hero": [{"t": 0, "yaw": 55, "pitch": -7, "dist": 40, "fov": 30},
             {"t": 1, "yaw": 20, "pitch": -3, "dist": 34, "fov": 30}],
    # (facing yaw) over the shoulder, following the fighter's back
    "behind": [{"t": 0, "yaw": 150, "pitch": 14, "dist": 34, "fov": 34},
               {"t": 1, "yaw": 170, "pitch": 10, "dist": 30, "fov": 34}],
    # from wide to close
    "push_in": [{"t": 0, "yaw": 0, "pitch": 8, "dist": 85, "fov": 34},
                {"t": 1, "yaw": 12, "pitch": 4, "dist": 24, "fov": 28}],
}
DEFAULT_KEY = {"yaw": 0.0, "pitch": 10.0, "dist": 40.0, "fov": 32.0, "roll": 0.0, "mix": None,
               "height": None}


@dataclass
class ShotPlan:
    spec: dict
    frames: list                  # game frame shown on each output frame
    entries: list = field(default_factory=list)   # (flags, eye, interest, fov, roll)
    warnings: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def count(self):
        return len(self.frames)


def ease(u, kind="smooth"):
    u = min(1.0, max(0.0, u))
    return u if kind == "linear" else u * u * (3 - 2 * u)


def game_frames(spec):
    """The game frame on each output frame, with freezes and slow motion."""
    start, end = int(spec["start"]), int(spec["end"])
    if end < start:
        raise ValueError("end comes before start")
    freezes = {int(f["at"]): int(f["frames"]) for f in spec.get("freeze") or []}
    slow = {}
    for s in spec.get("slowmo") or []:
        for f in range(int(s["from"]), int(s["to"]) + 1):
            slow[f] = max(1, int(s.get("factor", 2)))
    for at in freezes:
        if not start <= at <= end:
            raise ValueError(f"freeze at {at} is outside the shot {start}..{end}")
    out = []
    for f in range(start, end + 1):
        out += [f] * slow.get(f, 1)
        out += [f] * freezes.get(f, 0)
    return out


def _smooth(values, frames):
    """Zero-lag exponential smoothing (forward, then backward)."""
    if frames <= 0 or len(values) < 2:
        return list(values)
    alpha = 1 - math.exp(-1 / frames)
    fwd = [values[0]]
    for v in values[1:]:
        fwd.append(fwd[-1] + alpha * (v - fwd[-1]))
    back = [fwd[-1]]
    for v in reversed(fwd[:-1]):
        back.append(back[-1] + alpha * (v - back[-1]))
    return back[::-1]


def _track(replay, fighter, frames, smooth_s):
    """Smoothed (x, y, facing) of a fighter over game frames [lo, hi], holding
    the last living position while it is dead."""
    lo, hi = frames
    xs, ys, fs = [], [], []
    last = None
    for f in range(lo, hi + 1):
        i = replay.index(f)
        if fighter.state[i] in DEAD_STATES and last is not None:
            xs.append(last[0]); ys.append(last[1]); fs.append(last[2])
            continue
        last = (fighter.x[i], fighter.y[i], fighter.facing[i] or 1.0)
        xs.append(last[0]); ys.append(last[1]); fs.append(last[2])
    # A jump (a respawn, a warp) is a cut, not a pan: smooth each side alone.
    cuts = [0] + [i for i in range(1, len(xs))
                  if abs(xs[i] - xs[i - 1]) + abs(ys[i] - ys[i - 1]) > JUMP] + [len(xs)]
    n = smooth_s * FPS
    sx, sy, sf = [], [], []
    for a, b in zip(cuts, cuts[1:]):
        sx += _smooth(xs[a:b], n)
        sy += _smooth(ys[a:b], n)
        sf += _smooth(fs[a:b], n * 3)
    return {f: v for f, v in zip(range(lo, hi + 1), zip(sx, sy, sf))}


def _keys(spec):
    base = PRESETS.get(spec.get("camera", "orbit"))
    if base is None:
        if spec.get("camera") != "custom":
            raise ValueError(f"unknown camera {spec.get('camera')!r}")
        base = []
    keys = [dict(DEFAULT_KEY, **k) for k in base]
    for k in spec.get("keys") or []:
        t = float(k.get("t", 0))
        hit = next((x for x in keys if abs(x["t"] - t) < 1e-9), None)
        if hit:
            hit.update(k)
        else:
            keys.append(dict(DEFAULT_KEY, **k))
    keys.sort(key=lambda k: float(k["t"]))
    return keys


def _at(keys, t, kind):
    if t <= keys[0]["t"]:
        return keys[0]
    for a, b in zip(keys, keys[1:]):
        if t <= b["t"]:
            u = ease((t - a["t"]) / max(1e-9, b["t"] - a["t"]), kind)
            out = {}
            for name in DEFAULT_KEY:
                va, vb = a.get(name), b.get(name)
                if va is None or vb is None:
                    out[name] = vb if va is None else va
                else:
                    out[name] = va + (vb - va) * u
            return out
    return keys[-1]


def plan_shot(replay, spec):
    """Every output frame of one shot: the game frame it shows, whether the
    game holds after it, and the camera."""
    frames = game_frames(spec)
    plan = ShotPlan(spec=spec, frames=frames)
    camera = spec.get("camera", "orbit")
    holds = [i + 1 < len(frames) and frames[i + 1] == frames[i] for i in range(len(frames))]
    if camera == "game":
        plan.entries = [(HOLD if h else 0, (0, 0, 0), (0, 0, 0), 0.0, 0.0) for h in holds]
        return plan

    tgt = spec.get("target") or {}
    me = replay.fighter(tgt.get("port", 1))
    other = replay.fighter(tgt["with"]) if tgt.get("with") is not None else None
    pad = 90
    span = (frames[0] - pad, frames[-1] + pad)
    smooth_s = float(spec.get("smooth", 0.25))
    track_me = _track(replay, me, span, smooth_s)
    track_other = _track(replay, other, span, smooth_s) if other else None
    keys = _keys(spec)
    kind = spec.get("ease", "smooth")
    facing_mode = spec.get("yaw_mode", "facing" if camera in ("hero", "behind") else "world")
    half = STAGE_HALF_WIDTH.get(replay.stage)
    size = 1.0 if spec.get("dist_units", "fighter") == "stage" else         HEIGHTS.get(me.character, DEFAULT_HEIGHT) / SIZE_HEIGHT
    clamped = behind = 0
    rolled = False
    n = len(frames)
    for j, f in enumerate(frames):
        k = _at(keys, j / (n - 1) if n > 1 else 0.0, kind)
        mix = k["mix"] if k["mix"] is not None else float(tgt.get("mix", 0.0))
        height = k["height"] if k["height"] is not None else float(
            tgt.get("height") or HEIGHTS.get(me.character, DEFAULT_HEIGHT))
        x, y, facing = track_me[f]
        if track_other is not None and mix:
            ox, oy, _ = track_other[f]
            x, y = x + (ox - x) * mix, y + (oy - y) * mix
        target = (x, y + height, 0.0)
        if facing_mode == "facing":
            yaw = math.radians(90.0 - k["yaw"]) * max(-1.0, min(1.0, facing))
        else:
            yaw = math.radians(k["yaw"])
        pitch = math.radians(k["pitch"])
        d = k["dist"] * size
        eye = [target[0] + d * math.cos(pitch) * math.sin(yaw),
               target[1] + d * math.sin(pitch),
               target[2] + d * math.cos(pitch) * math.cos(yaw)]
        if spec.get("floor_clamp", True) and half is not None and abs(eye[0]) <= half + 10 \
                and eye[1] < FLOOR_MARGIN:
            eye[1] = FLOOR_MARGIN
            clamped += 1
        if eye[2] < 0:
            behind += 1
        roll = math.radians(k["roll"] or 0.0)
        rolled = rolled or bool(roll)
        plan.entries.append((SET_CAMERA | (HOLD if holds[j] else 0), tuple(eye), target,
                             float(k["fov"]), roll))
    if rolled:
        plan.entries.append((ROLL_ONLY, (0, 0, 0), (0, 0, 0), 0.0, 0.0))   # roll back after
    if clamped:
        plan.warnings.append(f"eye kept above the floor on {clamped} frames")
    if behind:
        plan.warnings.append(f"camera behind the stage on {behind} frames (background may be thin)")
    plan.stats = {"clamped": clamped, "behind": behind}
    return plan


@dataclass
class Recording:
    """Shots that one Dolphin boot records: their slots and the hook table."""
    shots: list                   # ShotPlan
    first_slots: list             # dump slot of each shot's first output frame
    table_first: int
    table: list

    @property
    def last_slot(self):
        return self.first_slots[-1] + self.shots[-1].count - 1

    @property
    def last_frame(self):
        return self.shots[-1].frames[-1]


def plan_recordings(replay, specs, *, max_table_entries=800):
    """Group a replay's shots into Dolphin boots: in frame order, sharing a
    boot while their frames do not overlap and the table between them stays
    small. Returns [Recording] and the input order of every shot."""
    plans = sorted(((plan_shot(replay, s), i) for i, s in enumerate(specs)),
                   key=lambda p: p[0].frames[0])
    recordings, current, extra = [], None, 0
    for plan, _i in plans:
        first_slot = plan.frames[0] + SLOT_OFFSET + extra
        if current is not None:
            prev = current.shots[-1]
            overlap = plan.frames[0] <= prev.frames[-1]
            size = first_slot + len(plan.entries) - current.table_first
            if overlap or size > max_table_entries:
                recordings.append(current)
                current, extra = None, 0
                first_slot = plan.frames[0] + SLOT_OFFSET
        if current is None:
            current = Recording([], [], first_slot, [])
        gap = first_slot - (current.table_first + len(current.table))
        current.table += [(0, (0, 0, 0), (0, 0, 0), 0.0, 0.0)] * gap
        current.table += plan.entries
        current.shots.append(plan)
        current.first_slots.append(first_slot)
        extra += plan.count - (plan.frames[-1] - plan.frames[0] + 1)
    if current is not None:
        recordings.append(current)
    order = [i for _p, i in plans]
    return recordings, order
