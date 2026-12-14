"""What the tracked camera reads from a replay: each fighter's position,
action state, percent, facing, whether it is in the air and the last move it
landed on every Slippi frame (peppi_py), one row per frame.

A netplay replay records a frame again each time the game rolls back, so
peppi's columns can hold one frame id several times (and run longer than
last - first + 1 rows). The LAST row of an id is the one the game settled on.
``settled_rows`` keeps that row per frame, so ``index(frame) = frame - first``
holds; a lookup by raw row count would land earlier in time by the duplicates
before it (seconds, late in a long game).
"""
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from ...store import slp_guard
from ...store.game_trace import settled_rows

FIRST_FRAME = -123
DEAD_STATES = frozenset(range(0, 11))     # the Dead* action states, respawn wait excluded
_CACHE_SIZE = 6

_lock = threading.Lock()
_cache = OrderedDict()                    # (path, mtime, size) -> Positions


@dataclass
class Fighter:
    port: int                             # 1..4
    character: int                        # external character id
    x: list = field(default_factory=list)
    y: list = field(default_factory=list)
    state: list = field(default_factory=list)
    percent: list = field(default_factory=list)
    facing: list = field(default_factory=list)          # 1 right, -1 left
    airborne: list = field(default_factory=list)        # bool
    last_attack: list = field(default_factory=list)     # Slippi attack id of the last move it landed (0: none)


@dataclass
class Positions:
    stage: int
    first: int                            # first Slippi frame (-123)
    last: int
    fighters: dict                        # port -> Fighter

    def index(self, frame):
        """The row of a Slippi frame, clamped into the replay."""
        return max(0, min(self.last - self.first, int(frame) - self.first))

    def alive(self, port, frame):
        return self.fighters[port].state[self.index(frame)] not in DEAD_STATES


def _column(column, rows):
    if column is None:
        return [None] * len(rows)
    values = column.to_pylist()
    return [values[r] if r < len(values) else values[-1] for r in rows]


def parse(path):
    """Read a replay (no cache)."""
    game = slp_guard.read_slippi(str(path))
    ids = [int(v) for v in game.frames.id.to_pylist()]
    rows = settled_rows(ids)
    first = ids[0] if ids else FIRST_FRAME
    fighters = {}
    for player, data in zip(game.start.players, game.frames.ports):
        post = data.leader.post
        port = int(player.port) + 1
        fighters[port] = Fighter(
            port=port, character=int(player.character),
            x=[float(v or 0.0) for v in _column(post.position.x, rows)],
            y=[float(v or 0.0) for v in _column(post.position.y, rows)],
            state=[int(v) if v is not None else 0 for v in _column(post.state, rows)],
            percent=[float(v or 0.0) for v in _column(post.percent, rows)],
            facing=[-1 if (v or 0) < 0 else 1 for v in _column(post.direction, rows)],
            airborne=[bool(v) for v in _column(getattr(post, "airborne", None), rows)],
            last_attack=[int(v or 0) for v in _column(getattr(post, "last_attack_landed", None), rows)])
    return Positions(stage=int(game.start.stage), first=first,
                     last=first + len(rows) - 1, fighters=fighters)


def load(path):
    """A replay's positions, kept for the last few replays read (keyed by the
    file's path, mtime and size, so a changed file is read again)."""
    path = Path(path)
    stat = os.stat(path)
    key = (str(path.resolve()), stat.st_mtime, stat.st_size)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    positions = parse(path)
    with _lock:
        _cache[key] = positions
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return positions
