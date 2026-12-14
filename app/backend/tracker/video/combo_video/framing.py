"""Aiming a Path camera: where the fighters and the stage land in the real picture.

One module for everything that aims the Path camera (docs/dev/APP_MCP.md "Aiming the Path camera"): the replay's
positions as the AI reads them (combo_video_positions), the projection of a camera onto the real picture, the safe
area (the picture minus the HUD), the fit solver (a keyframe that says what to frame), the fighters a keyframe
follows, the framing warnings and the schematic preview (combo_video_preview). The MCP tools, the render's camera
hook (assemble.camera_hook) and the editor's preview (POST /camera-path) call this; camera_path.table stays the only
place a path becomes a per-frame camera.

The picture. The real render dumps the game's own picture, 642x528 (1.216:1), and shows it pillarboxed in the 4:3
clip (875x720 of its 960x720) and in the 1280x720 video. A point is placed on it in picture units: x and y from -1
to 1 across its width and height, x right, y up, (0, 0) its centre. The camera is a pinhole at the eye looking at
the interest point, world up +y (no roll), vertical field of view ``fov``; the tangent of the horizontal half-angle
is LENS_ASPECT times the vertical one's (the game camera's aspect, tools/stages/gamecam.py). Checked against a real
Dolphin render of a path (tests/backend/test_combo_video_framing.py, test_the_projection_lands_on_the_real_render).

The HUD, measured on the game's own frames (liteHud.js holds the same layout): each player's percent display sits at
the bottom in its port's slot (centre x = (-21 + 14 (port - 1)) / 29.54, 0.25 either side, from y -0.47 down to the
picture's edge) whatever the camera does; the timer sits top centre (x -0.27..0.32, y 0.64..0.84). The safe area is
the picture without those bands: x -0.94..0.94, y -0.44..0.62.

Stage units: x right, y up, (0, 0) the middle of the main floor's top. The fighters and the stage's lines stand in
the plane z = 0; the eye is in front of it (z > 0). A fighter is drawn and checked as a box: its feet at its
position, its height twice tracked.HEIGHTS (the camera's mid-body height), its width 1.2 of that height.
"""
import io
import math

from . import camera_path, tracked
from .replay_positions import DEAD_STATES

LENS_ASPECT = 1.2173
PICTURE = (642, 528)
PICTURE_ASPECT = PICTURE[0] / PICTURE[1]
HUD_UNITS = 29.54                      # HUD units across half the picture's width (liteHud.js HALF_H x 1.217)
PERCENT_HALF = 0.25                    # a percent display's half width, picture units
PERCENT_TOP = -0.47
TIMER = (-0.27, 0.64, 0.32, 0.84)      # x0, y0, x1, y1
SAFE = (-0.94, -0.44, 0.94, 0.62)
MIN_HEIGHT = 0.06                      # a fighter shorter than this share of the picture's height is "small"
WIDTH_RATIO = 0.6                      # a fighter's half width, of its mid-body height
FLOOR_EYE = -2.0                       # an eye lower than this over the main stage is under its floor
BACKDROP_YAW = 25.0                    # the game's camera turns at most 17.5 degrees; Yoshi's Story's backdrop
#                                        ended at about 22 in a real render (t114)
BACKDROP_MARGIN = 30.0                 # stage units the look-at point may pass the camera bounds
PORT_COLOURS = {1: (232, 64, 64), 2: (70, 120, 240), 3: (240, 200, 40), 4: (60, 190, 90)}

# The legal stages' collision lines, (kind, x0, y0, x1, y1): kind 1 floor, 257 a platform (a floor you can drop
# through), 2 ceiling, 4 and 8 walls. Baked from real games (tools/liteaudit/stage_bake.py,
# frontend tracker/replays/data/stageCollision.json). Fountain of Dreams' side platforms move: drawn at their
# starting heights; Pokemon Stadium's transformations and Yoshi's Story's cloud are not drawn.
STAGES = {
    31: ("Battlefield", [
        (1, -68.4, 0, 68.4, 0), (257, -57.6, 27.2, -20, 27.2), (257, -18.8, 54.4, 18.8, 54.4),
        (257, 20, 27.2, 57.6, 27.2), (4, 68.4, 0, 64.98, -6), (2, 64.98, -6, 35.6, -18), (4, 35.6, -18, 38, -21.2),
        (4, 38, -21.2, 32.8, -24.8), (4, 32.8, -24.8, 30.4, -28.8), (4, 30.4, -28.8, 29.2, -34.8),
        (2, 29.2, -34.8, 10.4, -40), (8, 10.4, -40, 10.31, -31.26), (2, 10.31, -31.26, -10.31, -31.26),
        (4, -10.31, -31.26, -10.4, -40), (2, -10.4, -40, -29.2, -34.8), (8, -29.2, -34.8, -30.4, -28.8),
        (8, -30.4, -28.8, -32.8, -24.8), (8, -32.8, -24.8, -38, -21.2), (8, -38, -21.2, -35.6, -18),
        (2, -35.6, -18, -64.98, -6), (8, -64.98, -6, -68.4, 0)]),
    32: ("Final Destination", [
        (1, -85.57, 0, 85.57, 0), (4, 85.57, 0, 85.57, -10.5), (4, 85.57, -10.5, 65.8, -20.45),
        (4, 65.8, -20.45, 65.84, -31.34), (4, 65.84, -31.34, 61.42, -47.37), (4, 61.42, -47.37, 53.77, -54.26),
        (2, 53.77, -54.26, 47.46, -55.39), (2, 47.46, -55.39, -47.46, -55.39), (2, -47.46, -55.39, -53.77, -54.26),
        (8, -53.77, -54.26, -61.42, -47.37), (8, -61.42, -47.37, -65.84, -31.34), (8, -65.84, -31.34, -65.8, -20.45),
        (8, -65.8, -20.45, -85.57, -10.5), (8, -85.57, -10.5, -85.57, 0)]),
    28: ("Dream Land", [
        (1, -77.27, 0, 77.27, 0), (257, -61.39, 30.14, -31.73, 30.14), (257, 31.7, 30.24, 63.08, 30.24),
        (257, -19.02, 51.43, 19.02, 51.43), (4, 77.27, 0, 76.34, -11.04), (4, 76.34, -11.04, 65.76, -35.76),
        (2, 65.76, -35.76, -65.76, -35.76), (8, -65.76, -35.76, -76.34, -11.04), (8, -76.34, -11.04, -77.27, 0)]),
    8: ("Yoshi's Story", [
        (1, -56, -3.5, -39.2, 0), (1, -39.2, 0, 39.2, 0), (1, 39.2, 0, 56, -3.5), (257, -59.5, 23.45, -28, 23.45),
        (257, 28, 23.45, 59.5, 23.45), (257, -15.75, 42, 15.75, 42), (4, 56, -3.5, 56, -6.65),
        (4, 56, -6.65, 53.73, -10.5), (4, 53.73, -10.5, 53.73, -91), (8, -53.73, -91, -53.73, -10.5),
        (8, -53.73, -10.5, -56, -6.65), (8, -56, -6.65, -56, -3.5)]),
    2: ("Fountain of Dreams", [
        (1, -63.35, 0.62, -53.58, 0.62), (1, -53.58, 0.62, -51.26, 0), (1, -51.26, 0, 51.26, 0),
        (1, 51.26, 0, 53.58, 0.62), (1, 53.58, 0.62, 63.35, 0.62), (257, -49.5, 16.13, -21, 16.13),
        (257, 21, 22.13, 49.5, 22.13), (257, -14.25, 42.75, 14.25, 42.75), (4, 63.35, 0.62, 63.26, -4.4),
        (4, 63.26, -4.4, 56.87, -19.55), (4, 56.87, -19.55, 51.91, -32.21), (4, 51.91, -32.21, 41.18, -41.91),
        (2, 41.18, -41.91, 18.91, -48.67), (4, 18.91, -48.67, 10.17, -61.97), (4, 10.17, -61.97, 8.68, -71.83),
        (4, 8.68, -71.83, 8.44, -140), (8, -8.44, -140, -8.68, -71.83), (8, -8.68, -71.83, -10.17, -61.97),
        (8, -10.17, -61.97, -18.91, -48.67), (2, -18.91, -48.67, -41.18, -41.91), (8, -41.18, -41.91, -51.91, -32.21),
        (8, -51.91, -32.21, -56.87, -19.55), (8, -56.87, -19.55, -63.26, -4.4), (8, -63.26, -4.4, -63.35, 0.62)]),
    3: ("Pokemon Stadium", [
        (1, -87.75, 0, 87.75, 0), (257, -55, 25, -25, 25), (257, 25, 25, 55, 25), (4, 87.75, 0, 87.75, -4),
        (4, 87.75, -4, 73.75, -15), (4, 73.75, -15, 73.75, -17.5), (2, 73.75, -17.5, 60, -17.5),
        (4, 60, -17.5, 60, -38), (2, 60, -38, 15, -60), (4, 15, -60, 15, -112), (8, -15, -112, -15, -60),
        (2, -15, -60, -60, -38), (8, -60, -38, -60, -17.5), (2, -60, -17.5, -73.75, -17.5),
        (8, -73.75, -17.5, -73.75, -15), (8, -73.75, -15, -87.75, -4), (8, -87.75, -4, -87.75, 0)]),
}
# The game camera's own bounds (left, right, bottom, top): the box it keeps what it looks at inside, so the
# stage's backdrop covers what it can show. StageCameraInfo bounds plus offsets (tools/stages/camera_presets.json).
CAMERA_BOUNDS = {31: (-160.0, 160.0, -47.2, 136.0), 32: (-170.0, 170.0, -80.0, 114.0),
                 2: (-123.75, 123.75, -84.75, 112.5), 28: (-165.0, 165.0, -81.0, 190.0),
                 3: (-170.0, 170.0, -60.0, 120.0), 8: (-126.0, 125.3, -49.7, 118.3)}


def stage_view(stage):
    """A stage as the AI reads it (stage units), or None for a stage without geometry here."""
    if stage not in STAGES:
        return None
    name, lines = STAGES[stage]
    half, top, bottom = tracked.STAGE_BOUNDS[stage]
    left, right, low, high = CAMERA_BOUNDS[stage]
    kinds = {1: "floor", 257: "platform", 2: "ceiling", 4: "wall", 8: "wall"}
    return {"id": stage, "name": name,
            "lines": [{"kind": kinds[k], "from": [x0, y0], "to": [x1, y1]} for k, x0, y0, x1, y1 in lines],
            "main_floor": {"y": 0, "x": [-tracked.STAGE_HALF_WIDTH[stage], tracked.STAGE_HALF_WIDTH[stage]]},
            "platforms": [{"y": y0, "x": [x0, x1]} for k, x0, y0, x1, _y1 in lines if k == 257],
            "blast_zones": {"left": -half, "right": half, "top": top, "bottom": bottom},
            "camera_bounds": {"left": left, "right": right, "bottom": low, "top": high}}


# ------------------------------------------------------------------ the projection

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


class View:
    """One camera, (eye, interest, fov) as camera_path.table gives it, projecting stage points onto the picture."""

    def __init__(self, eye, interest, fov):
        self.eye = tuple(eye)
        self.interest = tuple(interest)
        self.fov = fov
        self.f = _unit(_sub(interest, eye))
        right = _cross(self.f, (0.0, 1.0, 0.0))
        self.r = _unit(right) if _dot(right, right) > 1e-12 else (1.0, 0.0, 0.0)
        self.u = _cross(self.r, self.f)
        self.ty = math.tan(math.radians(fov) / 2)
        self.tx = self.ty * LENS_ASPECT

    def depth(self, point):
        return _dot(_sub(point, self.eye), self.f)

    def project(self, x, y, z=0.0):
        """(picture x, picture y, depth) of a stage point, or None behind the eye."""
        d = (x - self.eye[0], y - self.eye[1], z - self.eye[2])
        depth = _dot(d, self.f)
        if depth <= 1e-3:
            return None
        return _dot(d, self.r) / (depth * self.tx), _dot(d, self.u) / (depth * self.ty), depth

    @property
    def yaw(self):
        return math.degrees(math.atan2(self.eye[0] - self.interest[0], self.eye[2] - self.interest[2]))


def body(fighter, i):
    """A fighter's box on row ``i``: (x, feet y, half width, height), stage units."""
    h = tracked.HEIGHTS.get(fighter.character, tracked.DEFAULT_HEIGHT)
    return fighter.x[i], fighter.y[i], WIDTH_RATIO * h, 2 * h


def in_fight(fighter, i):
    """Alive and off the respawn platform."""
    return fighter.state[i] not in DEAD_STATES and fighter.state[i] not in tracked.REBIRTH_STATES


def box_on_picture(view, box):
    """The picture box (x0, y0, x1, y1) of a fighter's box, or None when part of it is behind the eye."""
    x, y, w, h = box
    pts = [view.project(px, py) for px, py in ((x - w, y), (x + w, y), (x - w, y + h), (x + w, y + h))]
    if any(p is None for p in pts):
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def hud_boxes(ports):
    """The picture boxes the HUD covers: name -> (x0, y0, x1, y1): the timer and each port's percent display."""
    out = {"timer": TIMER}
    for port in sorted(ports):
        centre = (-21 + 14 * (port - 1)) / HUD_UNITS
        out[f"percent P{port}"] = (centre - PERCENT_HALF, -1.0, centre + PERCENT_HALF, PERCENT_TOP)
    return out


# ------------------------------------------------------------------ followed fighters

def players(positions, start, end):
    """(me, opponent) of a clip, as the tracked presets pick them (the opponent may be None)."""
    return tracked.players(positions, start, end)


def tracks(positions, me, opp, lo, hi):
    """The followed points on frames lo..hi: TARGET -> function(frame) -> (x, y), each fighter's middle (feet + its
    mid-body height), held while it is dead and smoothed (tracked._track); "both" is the midpoint while both are in
    the fight, else the one that is, smoothed again so a death does not jump."""
    lo, hi = int(lo), int(hi)
    series = {}
    present = {}
    for name, port in (("me", me), ("opponent", opp if opp is not None else me)):
        _raw, smooth, alive = tracked._track(positions, port, lo, hi)
        h = tracked.HEIGHTS.get(positions.fighters[port].character, tracked.DEFAULT_HEIGHT)
        series[name] = [(x, y + h) for x, y in smooth]
        present[name] = alive
    both = []
    for k in range(hi - lo + 1):
        a, b = series["me"][k], series["opponent"][k]
        if present["me"][k] == present["opponent"][k]:
            both.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        else:
            both.append(a if present["me"][k] else b)
    n = tracked.SMOOTH_S * tracked.FPS
    series["both"] = list(zip(tracked._smooth([p[0] for p in both], n), tracked._smooth([p[1] for p in both], n)))
    return {name: _sampled(lo, points) for name, points in series.items()}


def _sampled(lo, points):
    last = len(points) - 1

    def at(frame):
        k = min(last, max(0.0, frame - lo))
        i = int(k)
        j = min(last, i + 1)
        t = k - i
        return (points[i][0] + (points[j][0] - points[i][0]) * t, points[i][1] + (points[j][1] - points[i][1]) * t)
    return at


# ------------------------------------------------------------------ fit

def _fit_boxes(positions, ports, frames):
    boxes = []
    for frame in frames:
        i = positions.index(frame)
        for port in ports:
            fighter = positions.fighters[port]
            if in_fight(fighter, i):
                boxes.append(body(fighter, i))
    return boxes


def solve(boxes, yaw, pitch, fov, fill, safe=SAFE):
    """x, y and distance that put ``boxes`` (fighter boxes, stage units) in the middle of the safe area at this yaw,
    pitch and fov, the boxes together spanning ``fill`` of its width or height (whichever they reach first).
    -> ({x, y, distance}, the fill reached, notes)."""
    corners = [(x + sx * w, y + sy * h) for x, y, w, h in boxes for sx in (-1, 1) for sy in (0, 1)]
    if not corners:
        raise ValueError("nothing to frame")
    ya, pa = math.radians(yaw), math.radians(pitch)
    back = (math.cos(pa) * math.sin(ya), math.sin(pa), math.cos(pa) * math.cos(ya))   # interest -> eye
    probe = View(back, (0.0, 0.0, 0.0), fov)
    f, r, u = probe.f, probe.r, probe.u
    cx, cy = (safe[0] + safe[2]) / 2, (safe[1] + safe[3]) / 2
    hw, hh = (safe[2] - safe[0]) / 2 * fill, (safe[3] - safe[1]) / 2 * fill
    look = (sum(p[0] for p in corners) / len(corners), sum(p[1] for p in corners) / len(corners), 0.0)
    distance = 150.0
    for _ in range(100):
        eye = (look[0] + distance * back[0], look[1] + distance * back[1], distance * back[2])
        view = View(eye, look, fov)
        projected = [view.project(x, y) for x, y in corners]
        if any(p is None or p[2] < 1.0 for p in projected):
            distance *= 1.5
            continue
        xs, ys = [p[0] for p in projected], [p[1] for p in projected]
        depth = sum(p[2] for p in projected) / len(projected)
        scale = max((max(xs) - min(xs)) / (2 * hw), (max(ys) - min(ys)) / (2 * hh), 1e-3)
        ex, ey = (max(xs) + min(xs)) / 2 - cx, (max(ys) + min(ys)) / 2 - cy
        if abs(scale - 1) < 1e-5 and abs(ex) < 1e-5 and abs(ey) < 1e-5:
            break
        moved = tuple(eye[k] + r[k] * ex * depth * view.tx + u[k] * ey * depth * view.ty for k in range(3))
        t = -moved[2] / f[2]
        look = (moved[0] + t * f[0], moved[1] + t * f[1], 0.0)
        distance = max(1.0, t + depth * (scale - 1))
    notes = []
    out = {"x": look[0], "y": look[1], "distance": distance}
    for key in out:
        _default, low, high = camera_path.LIMITS[key]
        if not low <= out[key] <= high:
            notes.append(f"{key} {out[key]:.1f} is past its range {low} to {high}: held at the limit, so the fill "
                         "is not reached")
            out[key] = min(high, max(low, out[key]))
    out = {k: round(v, 2) for k, v in out.items()}
    reached = _reached(boxes, out, yaw, pitch, fov, safe)
    return out, reached, notes


def _reached(boxes, values, yaw, pitch, fov, safe=SAFE):
    view = View(*camera_path.camera({**values, "yaw": yaw, "pitch": pitch, "fov": fov}))
    pics = [box_on_picture(view, b) for b in boxes]
    if any(p is None for p in pics):
        return None
    span_x = max(p[2] for p in pics) - min(p[0] for p in pics)
    span_y = max(p[3] for p in pics) - min(p[1] for p in pics)
    return round(max(span_x / (safe[2] - safe[0]), span_y / (safe[3] - safe[1])), 3)


def resolve(keys, positions, me, opp):
    """The keyframes with every fit solved from the replay (x, y, distance set; the fit kept), and what was
    solved: [{frame, fit, fill, reached, x, y, distance, notes?}]."""
    out, solved = [], []
    for key in camera_path.keyframes(keys):
        if not key.get("fit"):
            out.append(key)
            continue
        ports = {"me": [me], "opponent": [opp if opp is not None else me], "both": [p for p in (me, opp)
                                                                                   if p is not None]}[key["fit"]]
        first, last = key.get("window") or (key["frame"], key["frame"])
        boxes = _fit_boxes(positions, ports, range(first, last + 1))
        if not boxes:       # nobody in the fight there: frame where they were last
            boxes = [body(positions.fighters[p], positions.index(key["frame"])) for p in ports]
        values, reached, notes = solve(boxes, key["yaw"], key["pitch"], key["fov"], key["fill"])
        key = {**key, **values}
        out.append(key)
        solved.append({"frame": key["frame"], "fit": key["fit"], "fill": key["fill"], "reached": reached, **values,
                       **({"window": key["window"]} if key.get("window") else {}), **({"notes": notes} if notes else {})})
    return out, solved


def needs_replay(keys):
    keys = camera_path.keyframes(keys)
    return camera_path.follows(keys) or any(k.get("fit") for k in keys)


def path_table(keys, first, last, positions=None, start=None, end=None):
    """camera_path.table for a clip's path from ``first`` to ``last``, its fits solved and its followed fighters
    read from ``positions`` (the clip runs start..end: that picks "me" and "opponent"). -> (rows, {keys: the
    keyframes as solved, solved: resolve's list, me, opponent})."""
    keys = camera_path.keyframes(keys)
    if positions is None:
        if needs_replay(keys):
            raise ValueError("this camera path frames or follows the fighters: it needs the clip's replay")
        return camera_path.table(keys, first, last), {"keys": keys, "solved": [], "me": None, "opponent": None}
    me, opp = players(positions, start, end)
    keys, solved = resolve(keys, positions, me, opp)
    follow = None
    if camera_path.follows(keys):
        lo = min(first, *(k["frame"] for k in keys)) - tracked.PAD      # read around them: the smoothing settles
        hi = max(last, *(k["frame"] for k in keys)) + tracked.PAD
        follow = tracks(positions, me, opp, lo, hi)
    info = {"keys": keys, "solved": solved, "me": me, "opponent": opp}
    return camera_path.table(keys, first, last, follow), info


# ------------------------------------------------------------------ warnings

KINDS = {
    "outside": "less than half of the fighter is in the picture",
    "under_percent": "the fighter's middle is under a percent display",
    "under_timer": "the fighter's middle is under the timer",
    "small": f"the fighter is shorter than {MIN_HEIGHT:.0%} of the picture's height",
    "below_floor": "the camera's eye is below the main stage's floor",
    "past_backdrop": "the view may run past the stage's backdrop (looking outside the game camera's bounds, turned "
                     f"more than {BACKDROP_YAW:.0f} degrees, or the eye past a blast zone)",
}
MAX_WARNINGS = 40


def check(rows, first, positions, start, end):
    """Framing warnings for a clip's camera rows (camera_path.table from ``first``) over its frames start..end:
    [{kind, port?, from, to, frames, what}] (replay frames), the longest first, at most MAX_WARNINGS."""
    ports = sorted(positions.fighters)
    huds = hud_boxes(ports)
    stage = positions.stage
    half = tracked.STAGE_HALF_WIDTH.get(stage)
    bounds = CAMERA_BOUNDS.get(stage)
    blast = tracked.STAGE_BOUNDS.get(stage)
    hits = {}
    for frame in range(start, end + 1):
        k = frame - first
        if not 0 <= k < len(rows):
            continue
        view = View(*rows[k])
        i = positions.index(frame)
        for port in ports:
            fighter = positions.fighters[port]
            if not in_fight(fighter, i):
                continue
            box = body(fighter, i)
            for kind in _fighter_warnings(view, box, huds):
                hits.setdefault((kind, port), []).append(frame)
        eye, look = view.eye, view.interest
        if half is not None and eye[1] < FLOOR_EYE and abs(eye[0]) < half:
            hits.setdefault(("below_floor", None), []).append(frame)
        past = abs(view.yaw) > BACKDROP_YAW
        if bounds is not None:
            past = past or not (bounds[0] - BACKDROP_MARGIN <= look[0] <= bounds[1] + BACKDROP_MARGIN
                                and bounds[2] - BACKDROP_MARGIN <= look[1] <= bounds[3] + BACKDROP_MARGIN)
        if blast is not None:
            past = past or abs(eye[0]) > blast[0] or not blast[2] <= eye[1] <= blast[1]
        if past:
            hits.setdefault(("past_backdrop", None), []).append(frame)
    out = []
    for (kind, port), frames in hits.items():
        for run in _runs(frames):
            item = {"kind": kind, **({"port": port} if port else {}), "from": run[0], "to": run[-1],
                    "frames": len(run), "what": KINDS[kind]}
            out.append(item)
    out.sort(key=lambda w: (-w["frames"], w["from"], w["kind"]))
    return out[:MAX_WARNINGS]


def _fighter_warnings(view, box, huds):
    pic = box_on_picture(view, box)
    if pic is None:
        return ["outside"]
    x0, y0, x1, y1 = pic
    area = max(1e-9, (x1 - x0) * (y1 - y0))
    seen = max(0.0, min(1.0, x1) - max(-1.0, x0)) * max(0.0, min(1.0, y1) - max(-1.0, y0))
    if seen / area < 0.5:
        return ["outside"]
    out = []
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    for name, (hx0, hy0, hx1, hy1) in huds.items():
        if hx0 <= mx <= hx1 and hy0 <= my <= hy1:
            out.append("under_timer" if name == "timer" else "under_percent")
    if (y1 - y0) / 2 < MIN_HEIGHT:
        out.append("small")
    return out


def _runs(frames):
    runs, current = [], []
    for frame in frames:
        if current and frame != current[-1] + 1:
            runs.append(current)
            current = []
        current.append(frame)
    if current:
        runs.append(current)
    return runs


# ------------------------------------------------------------------ positions for the AI

def action_name(state):
    from shared.ingame.motion_states import CHAR_SPECIFIC_BASE, MOTION_STATES
    if state >= CHAR_SPECIFIC_BASE:
        return f"Special{state - CHAR_SPECIFIC_BASE}"
    return MOTION_STATES.get(state, f"State{state}")


def positions_view(positions, frames, me, opp):
    """What combo_video_positions answers for ``frames`` (replay frames): per fighter one list per field."""
    fighters = []
    for port in sorted(positions.fighters):
        f = positions.fighters[port]
        rows = [positions.index(frame) for frame in frames]
        h = tracked.HEIGHTS.get(f.character, tracked.DEFAULT_HEIGHT)
        fighters.append({
            "port": port, "role": "me" if port == me else "opponent" if port == opp else None,
            "character": f.character, "height": round(2 * h, 1), "width": round(2 * WIDTH_RATIO * h, 1),
            "x": [round(f.x[i], 2) for i in rows], "y": [round(f.y[i], 2) for i in rows],
            "facing": [f.facing[i] if f.facing else 1 for i in rows],
            "alive": [f.state[i] not in DEAD_STATES for i in rows],
            "airborne": [bool(f.airborne[i]) if f.airborne else None for i in rows],
            "action": [action_name(f.state[i]) for i in rows],
            "percent": [round(f.percent[i], 1) for i in rows]})
    return fighters


# ------------------------------------------------------------------ the schematic

def _clip_segment(view, a, b):
    """The part of segment a-b (stage points) in front of the eye, projected, or None."""
    near = 1.0
    da, db = view.depth(a), view.depth(b)
    if da < near and db < near:
        return None
    if da < near or db < near:
        t = (near - da) / (db - da)
        cut = tuple(a[k] + (b[k] - a[k]) * t for k in range(3))
        a, b = (cut, b) if da < near else (a, cut)
    pa, pb = view.project(*a), view.project(*b)
    return None if pa is None or pb is None else (pa[:2], pb[:2])


def schematic(rows, first, positions, frames, width=480):
    """A strip of schematic frames (PNG bytes): the picture of each replay frame in ``frames`` through its camera
    row, with the stage's lines, blast zones and the game camera's bounds projected, each fighter as a box of its
    size in its port's colour with a nose on the side it faces, the HUD's areas shaded and the safe area dashed.
    Deliberately schematic: no models, no backdrop."""
    from PIL import Image, ImageDraw, ImageFont
    width = int(width)
    height = round(width / PICTURE_ASPECT)
    band = 30
    cols = min(4, len(frames))
    lines_n = math.ceil(len(frames) / cols)
    sheet = Image.new("RGB", (cols * width + (cols - 1) * 6, lines_n * (height + band)), (16, 16, 22))
    label = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.load_default(size=max(11, width // 34))
    except TypeError:              # an old Pillow
        font = ImageFont.load_default()
    stage = positions.stage
    ports = sorted(positions.fighters)
    huds = hud_boxes(ports)
    for n, frame in enumerate(frames):
        ox, oy = (n % cols) * (width + 6), (n // cols) * (height + band)
        view = View(*rows[frame - first])
        tile = Image.new("RGB", (width, height), (24, 26, 34))
        draw = ImageDraw.Draw(tile, "RGBA")

        def px(p):
            return (p[0] + 1) / 2 * width, (1 - p[1]) / 2 * height

        def segment(a, b, colour, w=1):
            seg = _clip_segment(view, (*a, 0.0), (*b, 0.0))
            if seg:
                draw.line([px(seg[0]), px(seg[1])], fill=colour, width=w)

        if stage in STAGES:
            half, top, bottom = tracked.STAGE_BOUNDS[stage]
            box = [(-half, bottom), (half, bottom), (half, top), (-half, top)]
            for a, b in zip(box, box[1:] + box[:1]):
                segment(a, b, (200, 60, 60), 2)
            left, right, low, high = CAMERA_BOUNDS[stage]
            box = [(left, low), (right, low), (right, high), (left, high)]
            for a, b in zip(box, box[1:] + box[:1]):
                segment(a, b, (110, 110, 70), 1)
            for kind, x0, y0, x1, y1 in STAGES[stage][1]:
                colour, w = {1: ((80, 220, 235), 3), 257: ((80, 220, 235), 2)}.get(kind, ((120, 130, 150), 1))
                segment((x0, y0), (x1, y1), colour, w)
        else:
            segment((-80, 0), (80, 0), (80, 220, 235), 2)
        i = positions.index(frame)
        for port in ports:
            fighter = positions.fighters[port]
            if fighter.state[i] in DEAD_STATES:
                continue
            x, y, w, h = body(fighter, i)
            colour = PORT_COLOURS.get(port, (220, 220, 220))
            outline = [(x - w, y), (x + w, y), (x + w, y + h), (x - w, y + h)]
            pts = [view.project(*p) for p in outline]
            if any(p is None for p in pts):
                continue
            alpha = 120 if fighter.state[i] in tracked.REBIRTH_STATES else 220
            draw.polygon([px(p) for p in pts], fill=(*colour, alpha // 2), outline=(*colour, alpha))
            face = fighter.facing[i] if fighter.facing else 1
            nose = [view.project(x + face * w, y + 0.55 * h), view.project(x + face * (w + 0.5 * w), y + 0.7 * h),
                    view.project(x + face * w, y + 0.85 * h)]
            if all(nose):
                draw.polygon([px(p) for p in nose], fill=(*colour, alpha))
        for name, (x0, y0, x1, y1) in huds.items():
            draw.rectangle([px((x0, y1)), px((x1, y0))], fill=(255, 255, 255, 40), outline=(255, 255, 255, 90))
        for a, b in (((SAFE[0], SAFE[1]), (SAFE[2], SAFE[1])), ((SAFE[2], SAFE[1]), (SAFE[2], SAFE[3])),
                     ((SAFE[2], SAFE[3]), (SAFE[0], SAFE[3])), ((SAFE[0], SAFE[3]), (SAFE[0], SAFE[1]))):
            (ax, ay), (bx, by) = px(a), px(b)
            steps = max(1, int(math.hypot(bx - ax, by - ay) // 8))
            for s in range(0, steps, 2):
                draw.line([(ax + (bx - ax) * s / steps, ay + (by - ay) * s / steps),
                           (ax + (bx - ax) * (s + 1) / steps, ay + (by - ay) * (s + 1) / steps)],
                          fill=(255, 255, 255, 70))
        draw.rectangle([0, 0, width - 1, height - 1], outline=(90, 90, 100))
        sheet.paste(tile, (ox, oy))
        eye, look = view.eye, view.interest
        dist = math.dist(eye, look) or 1.0
        pitch = math.degrees(math.asin(max(-1.0, min(1.0, (eye[1] - look[1]) / dist))))
        label.text((ox + 4, oy + height + 3), f"frame {frame}  look {look[0]:.0f},{look[1]:.0f}  dist {dist:.0f}  "
                   f"yaw {view.yaw:.0f}  pitch {pitch:.0f}  fov {view.fov:.0f}", fill=(225, 225, 225), font=font)
    out = io.BytesIO()
    sheet.save(out, "PNG")
    return out.getvalue()
