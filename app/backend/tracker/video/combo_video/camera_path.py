"""A clip's camera path (the "Path" camera): keyframes the camera flies through.

A keyframe is a free camera at a replay frame: the point on the stage it looks
at (``x``, ``y``; z = 0, the stage's plane), its ``distance`` from that point,
``yaw`` (orbit left or right, degrees), ``pitch`` (the eye above that point,
degrees) and ``fov`` (vertical field of view, degrees). The eye and the point
it looks at follow from them as in the tracked presets (tracked.py), so the
same hook plays both.

Between keyframes each of the six numbers follows its own cubic Hermite curve
in time. Tangents are Catmull-Rom's (the slope from the keyframe before to the
one after, over their frames), limited the Fritsch-Carlson way: zero where a
number turns (a keyframe above or below both neighbours) and at most three
times either neighbouring slope. So the curve:

- passes through every keyframe, with one tangent on both sides of it: no kink,
  and no stop unless a number turns there;
- never overshoots: between two keyframes each number stays between their two
  values, so the distance never shrinks past the closer one, the pitch never
  leaves its range (no flip over the top) and the orbit never swings past a
  keyframe. Plain Catmull-Rom overshoots on unevenly spaced keyframes.

The ends have zero tangents: the camera eases out of its first keyframe and
into its last, and holds them before and after. Two keyframes therefore ease
exactly like Move (smoothstep, camera.ease), and one keyframe is a fixed camera.

A keyframe's ``x`` or ``y`` may name a fighter instead of a number: "me" (the
clip's own player), "opponent" or "both" (the midpoint). That number then
follows the fighter's middle on every frame (``tracks``, read from the replay
by framing.py): between two keyframes the fixed parts ease along the curve
above and the followed parts blend in and out with smoothstep, so the camera
passes through every keyframe and tracks the fighter it names. A keyframe may
also say what to frame instead of where to look (``fit``, ``fill``,
``window``): framing.py solves its x, y and distance from the replay and
stores them, so the numbers here are always the last solve.

``table(keyframes, first, last, tracks)`` is the one function that turns
keyframes into the per-frame camera table. The real render hands it to the
tracked camera's hook (assemble.camera_hook, tracked_hook.py); the editor's
preview asks for it (POST /api/nucleome/combo-video/camera-path) and draws its
pan and zoom; framing.path_table resolves fit and followed keyframes first.
"""
import math

KEYS = ("x", "y", "distance", "yaw", "pitch", "fov")
# key -> (default, lowest, highest)
LIMITS = {
    "x": (0.0, -300.0, 300.0),        # the point it looks at, stage units (blast zones reach ~255)
    "y": (20.0, -200.0, 300.0),
    "distance": (140.0, 20.0, 500.0),  # from that point (the tracked presets keep 70-290)
    "yaw": (0.0, -80.0, 80.0),        # orbit, degrees (as Move's)
    "pitch": (8.0, -30.0, 70.0),      # the eye above that point, degrees; never near 90 (a flip)
    "fov": (34.0, 10.0, 90.0),        # vertical, degrees (the tracked presets use 34)
}
MAX_KEYFRAMES = 64
FRAME_LIMIT = 2 ** 31 - 1
TARGETS = ("me", "opponent", "both")   # what a keyframe's x or y may follow, and what it may fit
FOLLOWING = ("x", "y")
FILL = (0.6, 0.05, 1.0)               # a fit's share of the safe picture: default, lowest, highest
WINDOW_MAX = 600                      # frames a fit may look over


def _number(value, default, low, high):
    if type(value) not in (int, float) or not math.isfinite(value):
        value = default
    return round(min(high, max(low, float(value))), 4)


def keyframes(value):
    """Keyframes as stored: dicts with a whole replay ``frame`` and the six
    numbers clamped to LIMITS (a missing one is its default), sorted by frame,
    one per frame (the later wins), at most MAX_KEYFRAMES. Anything else is
    dropped."""
    by_frame = {}
    for item in value if isinstance(value, list) else ():
        if not isinstance(item, dict):
            continue
        frame = item.get("frame")
        if type(frame) is not int or not -FRAME_LIMIT <= frame <= FRAME_LIMIT:
            continue
        by_frame[frame] = _keyframe(item, frame)
    return [by_frame[f] for f in sorted(by_frame)][:MAX_KEYFRAMES]


def _keyframe(item, frame):
    """One keyframe as stored: the six numbers (x or y may instead name a TARGET it follows), plus a fit when it
    has one (``fit``: a TARGET, ``fill``, ``window``: [first, last] replay frames, optional)."""
    fit = item.get("fit") if item.get("fit") in TARGETS else None
    out = {"frame": frame}
    for key in KEYS:
        value = item.get(key)
        out[key] = value if key in FOLLOWING and value in TARGETS and not fit else _number(value, *LIMITS[key])
    if fit:
        out["fit"] = fit
        out["fill"] = _number(item.get("fill"), *FILL)
        window = item.get("window")
        if (isinstance(window, list) and len(window) == 2 and all(type(v) is int for v in window)
                and window[0] <= window[1] <= window[0] + WINDOW_MAX and abs(window[0]) <= FRAME_LIMIT):
            out["window"] = list(window)
    return out


def follows(keys):
    """True when a keyframe's x or y follows a fighter (the table then needs the replay's tracks)."""
    return any(isinstance(k.get(key), str) for k in keys for key in FOLLOWING)


def _tangents(times, values):
    """Catmull-Rom tangents, Fritsch-Carlson limited; zero at both ends."""
    n = len(values)
    out = [0.0] * n
    for i in range(1, n - 1):
        before = (values[i] - values[i - 1]) / (times[i] - times[i - 1])
        after = (values[i + 1] - values[i]) / (times[i + 1] - times[i])
        if before * after <= 0:
            continue                       # it turns (or rests) here: no overshoot past it
        slope = (values[i + 1] - values[i - 1]) / (times[i + 1] - times[i - 1])
        out[i] = math.copysign(min(abs(slope), 3 * abs(before), 3 * abs(after)), slope)
    return out


class Path:
    """The six numbers of a camera path at any (also fractional) frame.

    ``tracks``: TARGET -> function(frame) -> (x, y), the followed fighters' middles (framing.tracks); needed when
    a keyframe's x or y names one. A followed number is split in two: its fixed part (0 at a following keyframe)
    follows the curve, and each keyframe's followed part is weighted in by smoothstep between it and its
    neighbours, so two keyframes following the same fighter track it exactly."""

    def __init__(self, keys, tracks=None):
        keys = keyframes(keys)
        if not keys:
            raise ValueError("a camera path needs at least one keyframe")
        self.times = [k["frame"] for k in keys]
        self.refs = {key: [k[key] if isinstance(k[key], str) else None for k in keys] for key in FOLLOWING}
        if any(any(refs) for refs in self.refs.values()) and not tracks:
            raise ValueError("this camera path follows the fighters: its table needs the replay")
        self.tracks = tracks or {}
        self.values = {key: [0.0 if isinstance(k[key], str) else k[key] for k in keys] for key in KEYS}
        self.tangents = {key: _tangents(self.times, self.values[key]) for key in KEYS}

    def _followed(self, key, i, frame):
        ref = self.refs[key][i] if key in self.refs else None
        return self.tracks[ref](frame)[FOLLOWING.index(key)] if ref else 0.0

    def at(self, frame):
        times = self.times
        if frame <= times[0] or frame >= times[-1]:
            i = 0 if frame <= times[0] else len(times) - 1
            return {key: self.values[key][i] + self._followed(key, i, frame) for key in KEYS}
        i = next(k for k in range(len(times) - 1) if times[k] <= frame < times[k + 1])
        h = times[i + 1] - times[i]
        u = (frame - times[i]) / h
        u2, u3 = u * u, u * u * u
        h00, h10, h01, h11 = 2 * u3 - 3 * u2 + 1, u3 - 2 * u2 + u, 3 * u2 - 2 * u3, u3 - u2
        out = {}
        for key in KEYS:
            p, m = self.values[key], self.tangents[key]
            out[key] = h00 * p[i] + h10 * h * m[i] + h01 * p[i + 1] + h11 * h * m[i + 1]
            if key in FOLLOWING:
                out[key] += h00 * self._followed(key, i, frame) + h01 * self._followed(key, i + 1, frame)
        return out


def camera(values):
    """(eye, interest, fov) of one set of the six numbers: the eye orbits the
    point it looks at like the tracked presets' (tracked.plan)."""
    x, y, d = values["x"], values["y"], values["distance"]
    ya, pa = math.radians(values["yaw"]), math.radians(values["pitch"])
    eye = (x + d * math.cos(pa) * math.sin(ya), y + d * math.sin(pa), d * math.cos(pa) * math.cos(ya))
    return eye, (x, y, 0.0), values["fov"]


def table(keys, first, last, tracks=None):
    """The camera on every replay frame from ``first`` to ``last``: one
    (eye, interest, fov) per frame, what the tracked hook plays. ``tracks``
    (Path) when a keyframe follows a fighter."""
    first, last = int(first), int(last)
    if last < first:
        raise ValueError("the camera path ends before it starts")
    path = Path(keys, tracks)
    return [camera(path.at(frame)) for frame in range(first, last + 1)]
