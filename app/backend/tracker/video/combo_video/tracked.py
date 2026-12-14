"""Tracked camera presets: a free camera planned from the fighters' real
positions, so both stay in frame.

The plan is the one behind the owner's finished Pichu video (its planner fed
tools/combo_video/cine): every frame the distance is fitted to the two
fighters (the clip's own player and the opponent) at a 34 degree field of
view, max(half width / (tan * aspect), half height / tan) with margins, never
closer than a floor and never past a cap; it rises at once and settles slowly
(a running max, then a box blur), so the camera does not pump. It aims
between the two (``mix``); a pair too far apart to hold leans to the player.
It leans in around the last hit. While the opponent is dead the aim is the
player alone, further back. With a freeze, the game holds the frame 3 frames
after the last hit for FREEZE_FRAMES frames while the camera swings out and
back around it, a little closer.

Presets:
  follow    both fighters, fitted distance, a slow gentle sway;
  close     the same weighted to the clip's own player, tighter margins;
  sweep     follow, with a slow yaw turn across the clip;
  finisher  follow, then after the last hit the aim moves onto the opponent
            and the camera pulls back to watch them fly.

All of it is pure: ``plan(positions, start, end, preset)`` takes a
replay_positions.Positions (one row per Slippi frame) and returns every output
frame's camera, which tracked_hook.py turns into the Gecko code.
"""
import math
from dataclasses import dataclass, field

from .camera import FREEZE_FRAMES, TRACKED
from .replay_positions import DEAD_STATES

FOV = 34.0
TAN = math.tan(math.radians(FOV / 2))
ASPECT = 4 / 3                     # the real render records 4:3
HUD = 0.2                          # the bottom of the picture the percents cover
CAP = 235.0                        # farthest the camera goes (stage units)
FINISH_CAP = 290.0                 # a finisher may pull back further
FREEZE_DELAY = 3                   # the freeze holds this many frames after the hit
SMOOTH_S = 0.3                     # position smoothing (zero lag)
FPS = 60
JUMP = 60.0                        # units in one frame: a warp, never movement (fast moves reach ~20)
REBIRTH_STATES = frozenset((12, 13))   # on the respawn platform: not in the fight yet
FINISH_EASE = 24                   # frames a finisher takes to move onto the opponent
PAD = 60                           # frames read around the clip, for smoothing
# Look-at height above the feet by external character id (mid-body).
HEIGHTS = {24: 5.0, 13: 5.5, 15: 6.0, 4: 6.0, 2: 7.5, 20: 8.0, 12: 11.0, 9: 11.0, 0: 11.0,
           19: 10.0, 18: 11.0, 25: 12.0, 1: 12.0, 5: 13.0}
DEFAULT_HEIGHT = 8.0
# Main floor half-width by stage (floor at y = 0): no eye below it over the stage.
STAGE_HALF_WIDTH = {31: 68.4, 32: 85.6, 2: 63.4, 3: 87.8, 8: 56.0, 28: 77.3}
FLOOR_MARGIN = 1.5
# Blast zones of the legal stages (x half-width, top, bottom): the view stays
# inside them, softly, so it never looks past the backdrop into the void (a
# finisher following a launched opponent to the side did, on Dream Land).
STAGE_BOUNDS = {31: (224.0, 200.0, -108.8), 28: (255.0, 250.0, -123.0), 32: (246.0, 188.0, -140.0),
                2: (198.75, 202.5, -146.25), 8: (175.7, 168.0, -91.0), 3: (230.0, 180.0, -111.0)}
BOUND_SOFT = 15.0
FLOOR_SOFT = 6.0                   # the eye eases onto the floor over this height

STYLES = {
    # margins: room around the pair, x and y (stage units); the y margin sits on
    # top of the look-at height, and the HUD band is kept out of it (fit())
    "follow":   {"margin": (28.0, 20.0), "floor": 95.0, "alone": 115.0, "mix": 0.5, "sway": 15.0},
    # tighter, and it stays near the player: a pair needing more than its cap leans on the player
    "close":    {"margin": (10.0, 14.0), "floor": 70.0, "alone": 90.0, "mix": 0.3, "sway": 10.0, "cap": 130.0},
    "sweep":    {"margin": (28.0, 20.0), "floor": 95.0, "alone": 115.0, "mix": 0.5, "sway": 0.0,
                 "turn": (-35.0, 35.0)},
    "finisher": {"margin": (28.0, 20.0), "floor": 95.0, "alone": 115.0, "mix": 0.5, "sway": 15.0,
                 "finish": True},
}
assert set(STYLES) == set(TRACKED)


@dataclass
class Plan:
    preset: str
    start: int
    end: int
    frames: list                     # the game frame on each output frame (pads included)
    cameras: list                    # (eye, interest, fov) per output frame
    hold: tuple = (0, 0)             # output indexes [from, to) on which the game is held
    me: int = None                   # the clip's own player (port)
    opponent: int = None
    last_hit: int = None             # Slippi frame of the opponent's last damage in the clip
    freeze_at: int = None            # Slippi frame held by the freeze
    stats: dict = field(default_factory=dict)
    pad: tuple = (0, 0)              # frames planned before and after the clip

    @property
    def count(self):
        return len(self.frames)

    @property
    def clip_count(self):
        """The clip's own output frames (its length in the video)."""
        return len(self.frames) - self.pad[0] - self.pad[1]


# ------------------------------------------------------------------ the clip

def damage_frames(positions, port, start, end):
    """Slippi frames in [start, end] on which this fighter's percent rose."""
    f = positions.fighters[port]
    out = []
    for frame in range(max(start, positions.first + 1), min(end, positions.last) + 1):
        i = positions.index(frame)
        if f.percent[i] > f.percent[i - 1] + 1e-6 and f.state[i] not in DEAD_STATES:
            out.append(frame)
    return out


def players(positions, start, end, port=None):
    """(me, opponent): the clip's own player and the one it fights.

    ``port`` names the player; otherwise the opponent is the fighter that took
    the most damage in the clip and the player is whoever else stood nearest
    to it on its last hit (in a 1v1, simply the other one). Without any
    damage: the lowest port and the fighter nearest it."""
    ports = sorted(positions.fighters)
    if not ports:
        raise ValueError("the replay has no fighters")
    if len(ports) == 1:
        return ports[0], None
    taken = {}
    for p in ports:
        f = positions.fighters[p]
        total = 0.0
        for frame in damage_frames(positions, p, start, end):
            i = positions.index(frame)
            total += f.percent[i] - f.percent[i - 1]
        taken[p] = total

    def nearest(to, frame, among):
        i = positions.index(frame)
        t = positions.fighters[to]
        return min(among, key=lambda p: (abs(positions.fighters[p].x[i] - t.x[i])
                                         + abs(positions.fighters[p].y[i] - t.y[i]), p))

    if port in positions.fighters:
        others = [p for p in ports if p != port]
        hurt = max(others, key=lambda p: (taken[p], -p))
        return port, (hurt if taken[hurt] > 0 else nearest(port, start, others))
    hurt = max(ports, key=lambda p: (taken[p], -p))
    if taken[hurt] <= 0:
        me = ports[0]
        return me, nearest(me, start, ports[1:])
    hits = damage_frames(positions, hurt, start, end)
    return nearest(hurt, hits[-1], [p for p in ports if p != hurt]), hurt


HIT_GAP = 8                        # damage frames this close are one move (multi-hits)
MIN_HIT_DAMAGE = 3.0               # a move dealing less is chip damage, not the hit that counts


def last_hit(positions, port, start, end):
    """The Slippi frame of the last hit that counts on this fighter in the
    clip: the last frame of the last move (damage frames within HIT_GAP of
    each other) dealing MIN_HIT_DAMAGE or more, so a 1% jolt after the
    launcher does not take its place; any last damage when no move is that
    big; None without damage. Found rendering a real kill: a stray 1% hit 13
    frames before the death put the freeze and the finisher on it."""
    f = positions.fighters[port]
    groups = []
    for frame in damage_frames(positions, port, start, end):
        i = positions.index(frame)
        gained = f.percent[i] - f.percent[i - 1]
        if groups and frame - groups[-1][1] <= HIT_GAP:
            groups[-1][1] = frame
            groups[-1][2] += gained
        else:
            groups.append([frame, frame, gained])
    if not groups:
        return None
    big = [g for g in groups if g[2] >= MIN_HIT_DAMAGE]
    return (big or groups)[-1][1]


def freeze_frame(positions, start, end, port=None):
    """The Slippi frame a freeze holds: 3 frames after the opponent's last hit
    in the clip (last_hit; the hit spark showing), or the clip's last frame
    when it has none. -> (frame, last hit or None)."""
    _me, opp = players(positions, start, end, port)
    hit = last_hit(positions, opp, start, end) if opp is not None else None
    if hit is None:
        return end, None
    return min(end, hit + FREEZE_DELAY), hit


def output_frames(start, end, freeze_at=None):
    """The game frame shown on each output frame: the clip, with ``freeze_at``
    held FREEZE_FRAMES more frames."""
    out = []
    for frame in range(start, end + 1):
        out.append(frame)
        if frame == freeze_at:
            out += [frame] * FREEZE_FRAMES
    return out


# ------------------------------------------------------------------ helpers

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


def _track(positions, port, lo, hi):
    """Raw and smoothed (x, y) of a fighter on frames lo..hi, holding the last
    living position while it is dead; a respawn or a warp is a cut, each side
    smoothed alone. ``present``: alive and off the respawn platform, i.e. in
    the fight (the camera leaves a fighter out while it is not).
    -> (raw [(x, y)], smooth [(x, y)], present [bool])"""
    f = positions.fighters[port]
    raw, present, dead, last = [], [], [], None
    for frame in range(lo, hi + 1):
        i = positions.index(frame)
        living = f.state[i] not in DEAD_STATES
        if living or last is None:
            last = (f.x[i], f.y[i])
        raw.append(last)
        dead.append(not living)
        present.append(living and f.state[i] not in REBIRTH_STATES)
    cuts = [0] + [k for k in range(1, len(raw))
                  if (dead[k - 1] and not dead[k])
                  or abs(raw[k][0] - raw[k - 1][0]) + abs(raw[k][1] - raw[k - 1][1]) > JUMP]
    cuts.append(len(raw))
    n = SMOOTH_S * FPS
    sx, sy = [], []
    for a, b in zip(cuts, cuts[1:]):
        sx += _smooth([p[0] for p in raw[a:b]], n)
        sy += _smooth([p[1] for p in raw[a:b]], n)
    return raw, list(zip(sx, sy)), present


def fit(a, b, mix, margin):
    """The distance that shows fighters ``a`` and ``b`` (x, y) aimed at the
    point ``mix`` of the way from a to b, with margins (x, y), at FOV, above
    the HUD (the view is lowered by HUD of its half height, plan())."""
    ax, ay = a[0] + (b[0] - a[0]) * mix, a[1] + (b[1] - a[1]) * mix
    hx = max(abs(a[0] - ax), abs(b[0] - ax)) + margin[0]
    hy = max(abs(a[1] - ay), abs(b[1] - ay)) + margin[1]
    return max(hx / (TAN * ASPECT), hy / (TAN * (1 - HUD)))


def _settle(values, rise=18, blur=14):
    """Never pump: a running max over +-rise frames, then a box blur."""
    n = len(values)
    peak = [max(values[max(0, k - rise):k + rise + 1]) for k in range(n)]
    return [sum(peak[max(0, k - blur):k + blur + 1]) / len(peak[max(0, k - blur):k + blur + 1])
            for k in range(n)]


def _soft_max(value, low, soft):
    """max(value, low), eased: equal to value from low + soft up, never below low."""
    if value >= low + soft:
        return value
    return low + soft * math.exp((value - low - soft) / soft)


def _keep_inside(center, half, low, high):
    """The view centre moved so [center - half, center + half] stays in
    [low, high], softly; centred when the view is wider than that."""
    if 2 * half >= high - low:
        return (low + high) / 2
    center = _soft_max(center, low + half, BOUND_SOFT)
    return -_soft_max(-center, -(high - half), BOUND_SOFT)


def _ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


# ------------------------------------------------------------------ the plan

def plan(positions, start, end, preset, *, freeze=False, port=None, pad=0):
    """Every output frame of a clip filmed with a tracked preset. ``pad``
    frames more are planned on each side (within the replay), so a cut a
    frame or two off its slots never shows the game's camera (assemble.py)."""
    if preset not in STYLES:
        raise ValueError(f"unknown camera preset {preset!r}")
    start, end = int(start), int(end)
    if end < start:
        raise ValueError("the clip ends before it starts")
    style = STYLES[preset]
    me, opp = players(positions, start, end, port)
    hits = damage_frames(positions, opp, start, end) if opp is not None else []
    hit = last_hit(positions, opp, start, end) if opp is not None else None
    freeze_at = None
    if freeze:
        freeze_at = min(end, hit + FREEZE_DELAY) if hit is not None else end
    before = max(0, min(int(pad), start - positions.first))
    after = max(0, min(int(pad), positions.last - end))
    frames = (list(range(start - before, start)) + output_frames(start, end, freeze_at)
              + list(range(end + 1, end + after + 1)))

    lo, hi = start - before - PAD, end + after + PAD
    raw_me, sm_me, alive_me = _track(positions, me, lo, hi)
    if opp is not None:
        raw_op, sm_op, alive_op = _track(positions, opp, lo, hi)
    else:
        raw_op, sm_op, alive_op = raw_me, sm_me, [False] * len(raw_me)
    finish = style.get("finish") and hit is not None
    mx, my = style["margin"]
    n = hi - lo + 1

    # Two framings per game frame, the follow one and (a finisher after its
    # last hit) one on the opponent, pulled back; a finisher eases from the
    # first to the second over FINISH_EASE frames, so nothing jumps at the hit.
    need, need_finish, alone = [], [], []
    for k in range(n):
        both = alive_me[k] and alive_op[k]
        alone.append(None if both else (1.0 if alive_op[k] and not alive_me[k] else 0.0))
        if both:
            need.append(fit(raw_me[k], raw_op[k], style["mix"], (mx, my)))
            need_finish.append(fit(raw_me[k], raw_op[k], 0.75, (mx, my)) * 1.3)
        else:
            need.append(style["alone"])
            need_finish.append(style["alone"])
    settled, settled_finish = _settle(need), _settle(need_finish)
    dist, mix = [], []
    for k in range(n):
        frame = lo + k
        # follow: a pair too far apart to hold leans to the player
        cap = style.get("cap", CAP)
        over = max(1.0, settled[k] / cap)
        d = min(cap, max(style["floor"], settled[k]))
        m = style["mix"] / over ** 1.6
        if hit is not None:
            w = max(0.0, 1 - abs(frame - hit) / 30.0)   # lean in around the last hit
            if w:
                tight = max(70.0, fit(raw_me[k], raw_op[k], 0.5, (18.0, 15.0)))
                d += (min(d, max(tight, d * 0.78)) - d) * w     # never wider
        wf = _ease((frame - hit) / FINISH_EASE) if finish and frame > hit else 0.0
        if wf:
            # finisher: onto the opponent, further back; too far apart, all on the opponent
            over_f = max(1.0, settled_finish[k] / FINISH_CAP)
            d_f = min(FINISH_CAP, max(style["floor"], settled_finish[k]))
            m_f = 1 - 0.25 / over_f ** 1.6
            d, m = d + (d_f - d) * wf, m + (m_f - m) * wf
        if alone[k] is not None:
            m = alone[k]
        dist.append(d)
        mix.append(m)
    mix = _smooth(mix, 0.2 * FPS)
    dist = _smooth(dist, 0.25 * FPS)     # ease in and out of the floor, the cap and the lean-in
    h_me = HEIGHTS.get(positions.fighters[me].character, DEFAULT_HEIGHT)
    h_op = HEIGHTS.get(positions.fighters[opp].character, DEFAULT_HEIGHT) if opp is not None else h_me

    hold_from = frames.index(freeze_at, before) if freeze_at is not None else 0
    hold = (hold_from, hold_from + FREEZE_FRAMES) if freeze_at is not None else (0, 0)
    half = STAGE_HALF_WIDTH.get(positions.stage)
    bounds = STAGE_BOUNDS.get(positions.stage)
    count = len(frames) - before - after
    turn = style.get("turn")
    cameras, clamped = [], 0
    for o_all, frame in enumerate(frames):
        o = o_all - before                   # the clip's own output frame
        k = frame - lo
        m = mix[k]
        x = sm_me[k][0] + (sm_op[k][0] - sm_me[k][0]) * m
        y = sm_me[k][1] + (sm_op[k][1] - sm_me[k][1]) * m + h_me + (h_op - h_me) * m
        d = dist[k]
        if turn:
            yaw = turn[0] + (turn[1] - turn[0]) * _ease(o / max(1, count - 1))
            pitch = 9.0
        else:
            yaw = style["sway"] * math.sin(2 * math.pi * o / 420)
            pitch = 8.0 + 3.0 * math.sin(2 * math.pi * o / 610)
        if hold[0] <= o_all <= hold[1] and freeze_at is not None:
            u = (o_all - hold[0]) / FREEZE_FRAMES
            yaw += 70.0 * math.sin(math.pi * u) ** 2          # out and back around the hit, no jolt
            pitch += (5.0 + 4.0 * u - pitch) * _ease(min(1.0, 4 * u)) * _ease(min(1.0, 4 * (1 - u)))
            close = max(62.0, fit(raw_me[k], raw_op[k], 0.5, (15.0, 13.0))) if alive_op[k] else d
            d += (min(d, close) - d) * _ease(min(1.0, 4 * u)) * _ease(min(1.0, 4 * (1 - u)))
        y -= HUD * d * TAN                 # the fighters sit above the percents
        if bounds is not None:
            x = _keep_inside(x, d * TAN * ASPECT, -bounds[0], bounds[0])
            y = _keep_inside(y, d * TAN, bounds[2], bounds[1])
        ya, pa = math.radians(yaw), math.radians(pitch)
        eye = [x + d * math.cos(pa) * math.sin(ya), y + d * math.sin(pa),
               d * math.cos(pa) * math.cos(ya)]
        if half is not None:
            # over the stage the eye stays above its floor: a soft floor, faded in
            # over 20 units past the edge, so the eye never jolts onto it
            over_stage = min(1.0, max(0.0, (half + 30 - abs(eye[0])) / 20))
            soft = (eye[1] if eye[1] >= FLOOR_MARGIN + FLOOR_SOFT
                    else FLOOR_MARGIN + FLOOR_SOFT * math.exp((eye[1] - FLOOR_MARGIN - FLOOR_SOFT) / FLOOR_SOFT))
            if over_stage and soft != eye[1]:
                eye[1] += (soft - eye[1]) * _ease(over_stage)
                clamped += 1
        cameras.append((tuple(eye), (x, y, 0.0), FOV))
    stats = {"distance": [round(min(dist[f - lo] for f in frames), 1),
                          round(max(dist[f - lo] for f in frames), 1)],
             "hits": len(hits), "floor_clamped": clamped}
    return Plan(preset=preset, start=start, end=end, frames=frames, cameras=cameras, hold=hold,
                me=me, opponent=opp, last_hit=hit, freeze_at=freeze_at, stats=stats,
                pad=(before, after))
