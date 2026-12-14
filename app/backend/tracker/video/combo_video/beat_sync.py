"""Sync hits to the beat: nudge each clip's speed, run by run between its hits, so the hits land on the song's
beats (the Pichu video's ``plan_clip``, scratch edit.py, within a tighter range).

Each clip is planned in order on the video's clock, starting where the clip before it ends. Its anchors are its
impacts (hits.py: the last hit and the biggest others). From the clip's start, each anchor goes to the beat (the
first and the last anchor) or half beat (the others) that needs the smallest nudge of the clip's speed, between
WARP_MIN and WARP_MAX and at least MIN_STEP video frames after the anchor before; an anchor no beat fits in that
range keeps the clip's own speed. After the last hit the clip plays at its own speed again (a freeze's hold
included, never nudged). The result is each clip's ``warp`` ([[replay frame, nudge], ...], timeline.py): saved
with the project, so every export and the editor play the same frames. It is worked out again on every save while
the project's ``beat_sync`` is on (the song, its offset, a trim or the order may have moved a clip), and dropped
when it is off.
"""
import bisect
import logging
import math

from . import beats, hits
from .timeline import WARP_MAX, WARP_MIN, clip_speed, frame_count, out_len

logger = logging.getLogger(__name__)

MIN_STEP = 9               # video frames between two anchors at least (edit.py's)


def grids(analysis, offset):
    """(beats, beats and half beats) on the video's clock, in video frames."""
    full = beats.video_beats(analysis, offset)
    half = sorted(set(full + [(a + b) // 2 for a, b in zip(full, full[1:])]))
    return full, half


def _nudge(d, base, gap):
    """The nudge, to the thousandth the warp keeps, that plays ``d`` replay frames in exactly ``gap`` video
    frames at ``base`` speed, or None when none in range does."""
    exact = d / (base * gap)
    for step in (0, 1, -1, 2, -2, 3, -3):
        nudge = round(exact + step * 0.001, 3)
        if WARP_MIN <= nudge <= WARP_MAX and out_len(d, base * nudge) == gap:
            return nudge
    return None


def plan_clip(entry, anchors, t0, full, half, targets=None):
    """The warp of one clip that starts at video frame ``t0``: [[replay frame, nudge], ...], or None when no
    hit could be put on a beat. ``anchors`` are replay frames of its hits; ``targets`` (a dict), when given, gets
    each placed hit's video frame. Every hit starts a run of its own, also one at the clip's own speed: a run's
    length is rounded on its own, so joining two runs would move the hits after them by a frame."""
    start, end = entry["start_frame"], entry["end_frame"]
    base = clip_speed(entry)
    anchors = sorted({f for f in anchors if start < f <= end})
    if not anchors:
        return None
    warp, f0, t, placed = [], start, t0, {}
    for i, hit in enumerate(anchors):
        d = hit - f0
        grid = full if i == 0 or i == len(anchors) - 1 else half
        best = None
        for g in grid[bisect.bisect_left(grid, t + MIN_STEP):]:
            exact = d / (base * (g - t))
            if exact > WARP_MAX:
                continue
            if exact < WARP_MIN:
                break
            nudge = _nudge(d, base, g - t)
            if nudge is not None and (best is None or abs(math.log(nudge)) < abs(math.log(best[0]))):
                best = (nudge, g)
        nudge = best[0] if best else 1.0
        warp.append([f0, nudge])
        t += out_len(d, base * nudge)
        if best:
            placed[hit] = t
        f0 = hit
    if not placed:
        return None
    warp.append([f0, 1.0])
    if warp[0] == [start, 1.0]:
        warp.pop(0)                    # the clip's first run starts there anyway
    if targets is not None:
        targets.update(placed)
    return warp


def sync(entries, analysis, offset, replay_of):
    """Every clip's warp on this song: {clip id: warp or None}. ``replay_of(entry)`` is its replay file (None
    when it is gone). A clip whose hits cannot be read keeps its own speed."""
    full, half = grids(analysis, offset)
    out, t = {}, 0
    for entry in entries:
        plain = {k: v for k, v in entry.items() if k != "warp"}
        warp = None
        replay = replay_of(entry)
        if full and replay:
            try:
                info = hits.of_clip(replay, entry, hits.clip_port(entry))
                warp = plan_clip(plain, [i["frame"] for i in info["impacts"]], t, full, half)
            except Exception:  # noqa: BLE001 - that clip plays at its own speed
                logger.warning("could not sync %s to the beat", entry.get("name"), exc_info=True)
        out[entry["id"]] = warp
        t += frame_count({**plain, **({"warp": warp} if warp else {})})
    return out


def replay_paths(game_ids):
    """{game id: replay file} from the Tracker index."""
    from ...store import indexer
    ids = sorted(set(game_ids))
    if not ids:
        return {}
    conn = indexer.connect()
    try:
        marks = ",".join("?" for _ in ids)
        return {row["id"]: row["path"] for row in conn.execute(
            f"SELECT id, path FROM games WHERE id IN ({marks})", ids)}
    finally:
        conn.close()


def apply(timeline, song):
    """Set (beat_sync on, a song with beats) or drop every timeline clip's warp, in place."""
    entries = timeline.get("entries") or []
    analysis = None
    if timeline.get("beat_sync") and song is not None:
        from . import store
        analysis = store.song_analysis(song)
    if not analysis:
        for entry in entries:
            entry.pop("warp", None)
        return {}
    paths = replay_paths(e["game_id"] for e in entries)
    warps = sync(entries, analysis, (timeline.get("music") or {}).get("offset", 0),
                 lambda e: paths.get(e["game_id"]))
    for entry in entries:
        if warps.get(entry["id"]):
            entry["warp"] = warps[entry["id"]]
        else:
            entry.pop("warp", None)
    return warps
