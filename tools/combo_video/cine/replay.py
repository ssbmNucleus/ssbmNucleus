"""What the camera needs from a replay: each fighter's position, facing and
action state per frame (peppi_py), which port is whom, and a copy of the
replay dressed in another costume."""
from dataclasses import dataclass, field
from pathlib import Path

FIRST_FRAME = -123

# Action states by name, for finding moments (vanilla action state ids).
STATES = {
    "dead": range(0, 11),
    "idle": [14],                                   # Wait
    "walk": [15, 16, 17],
    "dash": [20],
    "run": [21],
    "crouch": [39, 40, 41],                         # SquatWait and friends
    "taunt": [264, 265],                            # AppealSR / AppealSL
    "smash": range(58, 65),                         # AttackS4*, AttackHi4, AttackLw4 (charge included)
    "special": range(341, 400),                     # the character's own states (Pichu: thunder, ...)
}


@dataclass
class Fighter:
    port: int                      # 1..4
    character: int                 # external character id
    costume: int
    code: str
    x: list = field(default_factory=list)
    y: list = field(default_factory=list)
    facing: list = field(default_factory=list)
    state: list = field(default_factory=list)
    stocks: list = field(default_factory=list)
    percent: list = field(default_factory=list)


@dataclass
class Replay:
    path: Path
    stage: int
    first: int                     # first Slippi frame (-123)
    last: int
    fighters: dict                 # port -> Fighter

    def index(self, frame):
        return max(0, min(self.last - self.first, frame - self.first))

    def fighter(self, who):
        """A fighter by port number (1-4), connect code or character id."""
        if isinstance(who, int) and who in self.fighters:
            return self.fighters[who]
        for f in self.fighters.values():
            if isinstance(who, str) and f.code.upper() == who.upper():
                return f
            if isinstance(who, dict) and who.get("character") == f.character:
                return f
        raise KeyError(f"no fighter {who!r} in {self.path.name} "
                       f"(ports {sorted(self.fighters)})")


def load(path):
    import peppi_py
    game = peppi_py.read_slippi(str(path))
    frames = game.frames.id.to_pylist()
    # A netplay replay records a frame again each time the game rolls back.
    # Keep the LAST recording of each frame (the one the game settled on) and
    # one row per frame, so index(frame) = frame - first holds. Without this
    # every lookup lands earlier in time by the duplicates before it, and the
    # camera aims at where the fighters were.
    last_row = {}
    for row, frame in enumerate(frames):
        last_row[frame] = row
    first, last = frames[0], max(last_row)
    rows, prev = [], last_row[first]
    for frame in range(first, last + 1):
        prev = last_row.get(frame, prev)          # a gap repeats the frame before it
        rows.append(prev)

    def pick(column):
        values = column.to_pylist()
        return [values[r] for r in rows]

    fighters = {}
    for player, data in zip(game.start.players, game.frames.ports):
        post = data.leader.post
        port = int(player.port) + 1
        fighters[port] = Fighter(
            port=port, character=player.character, costume=player.costume,
            code=(player.netplay.code if player.netplay else "") or "",
            x=pick(post.position.x), y=pick(post.position.y),
            facing=pick(post.direction), state=pick(post.state),
            stocks=pick(post.stocks), percent=pick(post.percent))
    return Replay(Path(path), game.start.stage, first, last, fighters)


JUMP = 25.0            # units in one frame: a respawn or a warp


def jumps(fighter):
    """Indexes where the fighter's position jumps (respawn, warp)."""
    return [i for i in range(1, len(fighter.x))
            if abs(fighter.x[i] - fighter.x[i - 1]) + abs(fighter.y[i] - fighter.y[i - 1]) > JUMP]


def segment(replay, fighter, frame):
    """The frames around ``frame`` with no position jump: (first, last)."""
    i = replay.index(frame)
    cuts = jumps(fighter)
    lo = max([c for c in cuts if c <= i], default=0)
    hi = min([c - 1 for c in cuts if c > i], default=len(fighter.x) - 1)
    return lo + replay.first, hi + replay.first


def find_moments(replay, who, kind, *, alone=40.0, min_frames=30):
    """Stretches where a fighter is in an action (STATES[kind]), every other
    fighter is at least ``alone`` units away and the fighter does not jump
    (respawn, warp): (first frame, last frame)."""
    me = replay.fighter(who)
    wanted = set(STATES[kind])
    others = [f for f in replay.fighters.values() if f.port != me.port]
    cut = set(jumps(me))
    out, start = [], None
    for i, state in enumerate(me.state):
        far = all(abs(o.x[i] - me.x[i]) + abs(o.y[i] - me.y[i]) >= alone for o in others)
        if i in cut and start is not None:
            if i - start >= min_frames:
                out.append((start + replay.first, i - 1 + replay.first))
            start = None
        if state in wanted and far:
            start = i if start is None else start
        elif start is not None:
            if i - start >= min_frames:
                out.append((start + replay.first, i - 1 + replay.first))
            start = None
    if start is not None and len(me.state) - start >= min_frames:
        out.append((start + replay.first, len(me.state) - 1 + replay.first))
    return out


def with_costume(path, port, costume, out_dir):
    """A copy of the replay with one port's costume changed (the Game Start
    event's costume byte; costume is cosmetic, the replay stays in sync)."""
    data = bytearray(Path(path).read_bytes())
    raw = data.index(b"raw[$U#l") + 12            # UBJSON raw array, then the events
    if data[raw] != 0x35:
        raise ValueError("not a Slippi replay (no event payloads first)")
    start = raw + 1 + data[raw + 1]               # the Game Start event (0x36)
    if data[start] != 0x36:
        raise ValueError("Game Start event not where the payload sizes put it")
    data[start + 0x68 + 0x24 * (port - 1)] = costume
    out = Path(out_dir) / f"{Path(path).stem}-p{port}-c{costume}.slp"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(data))
    return out
