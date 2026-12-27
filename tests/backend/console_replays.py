"""Synthetic replays shaped like Slippi Nintendont (Wii) recordings.

Nothing here comes from a real game. What the console does differently, from
project-slippi/Nintendont kernel/SlippiFileWriter.c: the footer's `players` is
empty, `playedOn` is "nintendont", `consoleNick` is set, `startAt` has no time
zone, and the raw length stays 0 (with no footer) in a file it never finished.
"""
import os
import struct
import time

from tests.backend.test_slp_game_start_names import game_start, metadata, replay, ubjson
from tracker.store import slp_meta

PLAYERS = [{"port": 2, "character": 2}, {"port": 4, "character": 9}]   # Fox, Marth
INTERNAL = {2: 1, 9: 18, 20: 22}
FIRST = -123
# payload sizes by replay version (Slippi SPEC.md)
SIZES = {
    (1, 7, 1): {0x36: 0x1A1, 0x37: 0x3F, 0x38: 0x25, 0x39: 1},
    (2, 0, 1): {0x36: 0x1A2, 0x37: 0x3F, 0x38: 0x33, 0x39: 2},
    (3, 8, 0): {0x36: 0x1A4, 0x37: 0x3F, 0x38: 0x4C, 0x39: 2, 0x3A: 8, 0x3B: 0x2A, 0x3C: 8},
}


def _event(cmd, sizes):
    ev = bytearray(1 + sizes[cmd])
    ev[0] = cmd
    return ev


def _pose(slot, frame):
    """(action state, x, y, airborne): the first player jumps once from the floor."""
    if slot == 0 and 30 <= frame < 60:
        return 25, -20.0, 5.0 + 20 * (1 - abs(frame - 45) / 15), 1
    if slot == 1 and 100 <= frame < 120:
        return 75, 20.0, 0.0, 0                 # damaged by the first player
    return 14, -20.0 if slot == 0 else 20.0, 0.0, 0


def aged(path, hours=24):
    """Make the file at `path` one nobody is writing to any more."""
    then = time.time() - hours * 3600
    os.utime(path, (then, then))
    return path


def console_replay(version=(3, 8, 0), frames=600, players=PLAYERS, end=True, meta=True,
                   finished=True, nick="Wii", cut=0):
    """end: the Game End event. meta: the footer. finished=False: raw length 0
    and no footer. cut: bytes missing from the end of the file."""
    sizes = SIZES[version]
    out = [bytes([0x35, 1 + 3 * len(sizes)])
           + b"".join(bytes([c]) + struct.pack(">H", s) for c, s in sizes.items()),
           game_start(players, version=version, size=sizes[0x36])]
    last = FIRST + frames - 1
    for frame in range(FIRST, last + 1):
        if 0x3A in sizes:
            ev = _event(0x3A, sizes)
            struct.pack_into(">iI", ev, 1, frame, 7)
            out.append(bytes(ev))
        for cmd in (0x37, 0x38):
            for slot, p in enumerate(players):
                ev = _event(cmd, sizes)
                struct.pack_into(">iB", ev, 1, frame, p["port"] - 1)
                state, x, y, air = _pose(slot, frame)
                if cmd == 0x37:
                    struct.pack_into(">H", ev, 0x0B, state)
                else:
                    ev[0x07] = INTERNAL[p["character"]]
                    struct.pack_into(">H", ev, 0x08, state)
                    struct.pack_into(">fff", ev, 0x0A, x, y, 1.0 if slot == 0 else -1.0)
                    struct.pack_into(">ff", ev, 0x16, 40.0 if slot and frame >= 100 else 0.0, 60.0)
                    ev[0x1E], ev[0x20] = (14 if slot == 0 else 0), 6
                    ev[0x21] = 3 if slot and frame >= 300 else 4
                    struct.pack_into(">f", ev, 0x22, float((frame - FIRST) % 30))
                    if sizes[cmd] > 0x2F:
                        ev[0x2F] = air
                out.append(bytes(ev))
        if 0x3C in sizes:
            ev = _event(0x3C, sizes)
            struct.pack_into(">ii", ev, 1, frame, frame)
            out.append(bytes(ev))
    if end:
        ev = _event(0x39, sizes)
        ev[1] = 2 if version >= (2, 0, 0) else 3
        if len(ev) > 2:
            ev[2] = 0xFF
        out.append(bytes(ev))
    raw = b"".join(out)
    head = slp_meta.HEADER + struct.pack(">i", len(raw) if finished else 0)
    footer = b"U\x08metadata" + ubjson({
        "startAt": "2026-01-09T20:15:00", "lastFrame": last, "consoleNick": nick,
        "players": {}, "playedOn": "nintendont"}) + b"}"
    if not meta:
        footer = b"}"
    if not finished:
        footer = b""
    data = head + raw + footer
    return data[:-cut] if cut else data


# name -> file bytes: every shape a console leaves behind
SHAPES = {
    "modern": lambda: console_replay(),
    "old": lambda: console_replay(version=(1, 7, 1)),
    "early": lambda: console_replay(version=(2, 0, 1)),
    "no-game-end": lambda: console_replay(end=False),
    "no-metadata": lambda: console_replay(meta=False),
    "powered-off": lambda: console_replay(end=False, finished=False, cut=40),
    "old-powered-off": lambda: console_replay(version=(1, 7, 1), end=False, finished=False, cut=20),
}


def _seats(*players, stage=31):
    """(character, type) per seat, ports in order."""
    return replay(game_start([{"port": i + 1, "character": c, "type": t}
                              for i, (c, t) in enumerate(players)], stage=stage), metadata())


# Offline games as Nucleus Unlocked records them: who sits in each port and on
# which stage. Versus and Training match real recordings the client made. Target
# Test (gm_801B6428, stages 33 to 57) and Home-Run Contest (gm_801B999C, the
# Sandbag is a CPU, character 31, stage 84) are read from the game's source.
HUMAN, CPU = 0, 1
PRACTICE = {
    "cpu": lambda: _seats((2, HUMAN), (9, CPU)),
    "cpu-only": lambda: _seats((2, CPU), (9, CPU)),
    "two-and-cpu": lambda: _seats((2, HUMAN), (9, HUMAN), (20, CPU)),
    "training": lambda: _seats((2, HUMAN), (2, CPU), stage=32),
    "solo": lambda: _seats((2, HUMAN)),
}
STADIUM = {
    "target-test": lambda: _seats((2, HUMAN), stage=0x23),
    "home-run": lambda: _seats((2, HUMAN), (31, CPU), stage=0x54),
}
TOGETHER = {
    "versus": lambda: _seats((2, HUMAN), (9, HUMAN)),
    "four": lambda: _seats((2, HUMAN), (9, HUMAN), (20, HUMAN), (0, HUMAN)),
}
