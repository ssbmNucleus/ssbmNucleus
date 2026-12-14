"""The hits of a clip, read from its replay: what Cut after the last hit, impact effects, Sync hits to the beat
and the user's AI (combo_video_hits) choose by.

A hit is a move on the clip's opponent: its damage frames within tracked.HIT_GAP of each other (a multi-hit is one
move), on the frame of its last damage, with the damage it dealt. The clip's last hit is tracked.py's (the last
move dealing tracked.MIN_HIT_DAMAGE or more), the one a freeze holds. It killed when the opponent dies within
KILL_WINDOW frames of it without being hit again (a fall after a later 1% is still that hit's kill only when no move
of 3% or more came between). The impacts are the hits that get an effect: the last hit and the biggest others
(BIG_HIT or more), at most MAX_IMPACTS, none within IMPACT_GAP frames of a stronger one. Damage stands in for
knockback: the replay's percent is exact, and in Melee a move's knockback grows with its damage.

Each hit carries the move that dealt it (``move_id``: the Slippi attack id the player last landed on its last
damage frame; tracker/stats/analyzer.ATTACK_NAMES names them), and a kill its direction: the blast zone the opponent
crossed (its Dead action: DeadDown bottom, DeadLeft left, DeadRight right, the DeadUp ones top), on death_frame,
the first frame it is dead.
"""
import os
import threading
from collections import OrderedDict

from . import replay_positions, tracked
from .replay_positions import DEAD_STATES

KILL_WINDOW = 300          # frames after the last hit in which a death is its kill (a launch lasts about 2-4 s)
BIG_HIT = 6.0              # a move dealing this much or more may get an effect
MAX_IMPACTS = 4
IMPACT_GAP = 12            # replay frames: two effects closer than this read as one
KILL_DIRECTIONS = {0: "bottom", 1: "left", 2: "right"}      # any other Dead state (3-10) is off the top

_lock = threading.Lock()
_cache = OrderedDict()     # (replay, start, end, port) -> result


def moves(positions, port, start, end):
    """The moves that hit this fighter in [start, end]: [(first frame, last frame, damage)]."""
    fighter = positions.fighters[port]
    groups = []
    for frame in tracked.damage_frames(positions, port, start, end):
        i = positions.index(frame)
        gained = fighter.percent[i] - fighter.percent[i - 1]
        if groups and frame - groups[-1][1] <= tracked.HIT_GAP:
            groups[-1][1] = frame
            groups[-1][2] += gained
        else:
            groups.append([frame, frame, gained])
    return [tuple(g) for g in groups]


def death_after(positions, port, frame):
    """The first frame after ``frame`` (within KILL_WINDOW) on which this fighter is dead, unless a move of
    MIN_HIT_DAMAGE or more hits it first. None when it lives."""
    fighter = positions.fighters[port]
    later = moves(positions, port, frame + 1, min(positions.last, frame + KILL_WINDOW))
    stop = next((g[0] for g in later if g[2] >= tracked.MIN_HIT_DAMAGE), None)
    for f in range(frame + 1, min(positions.last, frame + KILL_WINDOW) + 1):
        if stop is not None and f >= stop:
            return None
        if fighter.state[positions.index(f)] in DEAD_STATES:
            return f
    return None


def strength(damage, last=False, killed=False):
    """How hard a hit's effect is at the strong setting (1.0 = the Pichu video's kill punch)."""
    if last:
        return 1.0 if killed else max(0.75, min(0.9, 0.35 + damage / 25))
    return round(min(0.9, max(0.45, 0.35 + damage / 25)), 3)


def analyse(positions, start, end, port=None):
    """A clip's hits. -> {player, opponent, hits: [{frame, damage}], last_hit, killed, death_frame, impacts:
    [{frame, strength}]} (frames are replay frames; players are ports)."""
    me, opp = tracked.players(positions, start, end, port)
    out = {"player": me, "opponent": opp, "hits": [], "last_hit": None, "killed": False,
           "death_frame": None, "impacts": []}
    if opp is None:
        return out
    groups = moves(positions, opp, start, end)
    landed = positions.fighters[me].last_attack
    out["hits"] = [{"frame": last, "damage": round(damage, 1),
                    **({"move_id": landed[positions.index(last)]} if landed and landed[positions.index(last)] else {})}
                   for _first, last, damage in groups]
    hit = tracked.last_hit(positions, opp, start, end)
    if hit is None:
        return out
    death = death_after(positions, opp, hit)
    out.update(last_hit=hit, killed=death is not None, death_frame=death)
    if death is not None:
        state = positions.fighters[opp].state[positions.index(death)]
        out["kill_direction"] = KILL_DIRECTIONS.get(state, "top")
    last_damage = next((damage for _f, last, damage in groups if last == hit), 0.0)
    chosen = [(hit, strength(last_damage, last=True, killed=death is not None))]
    for _first, last, damage in sorted(groups, key=lambda g: (-g[2], g[1])):
        if len(chosen) >= MAX_IMPACTS or damage < BIG_HIT:
            break
        if last == hit or any(abs(last - frame) < IMPACT_GAP for frame, _s in chosen):
            continue
        chosen.append((last, strength(damage)))
    out["impacts"] = [{"frame": frame, "strength": s} for frame, s in sorted(chosen)]
    return out


def of_clip(replay, entry, port=None):
    """``analyse`` for a timeline clip's replay file, kept for the last few clips asked."""
    stat = os.stat(replay)
    key = (str(replay), stat.st_mtime, stat.st_size, entry["start_frame"], entry["end_frame"], port)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    result = analyse(replay_positions.load(replay), entry["start_frame"], entry["end_frame"], port)
    with _lock:
        _cache[key] = result
        while len(_cache) > 64:
            _cache.popitem(last=False)
    return result


def clip_port(entry):
    """The player a clip's own tracked camera names (port), if any: the hits are on that player's opponent."""
    camera = entry.get("camera")
    port = camera.get("port") if isinstance(camera, dict) else None
    return port if type(port) is int and 1 <= port <= 4 else None


def cut_end(info, frames, source_end):
    """The end frame of a clip cut ``frames`` after its last hit, or None without one."""
    if info.get("last_hit") is None:
        return None
    return min(source_end, info["last_hit"] + frames)
