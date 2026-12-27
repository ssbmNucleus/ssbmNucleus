"""
speed.py -- the speed limit of a harness Dolphin, off while the harness itself
waits for the game and on again whenever a caller has it back.

A start is mostly the game loading and counting frames, and Dolphin holds that
to 60 a second. Slippi Dolphin ignores `EmulationSpeed` (it puts it back to
100% as it boots), but its hotkey "Disable Emulation Speed Limit" works for as
long as it is held. DolphinBoot binds that hotkey to a button of a SECOND
controller pipe of the same Dolphin, one no emulated controller reads, and
registers a SpeedLine here; the harness's own waits (nav, melee_sss,
match_setup) hold it with

    with unlimited(d):
        ...

Whoever films, presses buttons in real time or measures frames a second gets
the normal speed: the limit is only ever off inside those waits, and the button
is HELD to lift it, so a lost pipe or a dead harness puts the limit back by
itself. A boot without a line (another platform's Dolphin, the memory input
backend) just waits at normal speed.
"""

import contextlib
import time

from . import melee_pipe
from .melee_pipe import never_block, pipe_close, pipe_open

BUTTON = "L"
PIPES = 4                       # Slippi Dolphin makes slippibot1..4 for itself
FRAME_COUNTER = 0x80479D60

_lines = {}                     # Dolphin's pid -> its SpeedLine


def speed_pipe(pad_pipe):
    """The pipe beside the controller's own."""
    return pad_pipe % PIPES + 1


def hotkey(pad_pipe):
    """What Hotkeys.ini binds "Disable Emulation Speed Limit" to."""
    return f"`Pipe/0/slippibot{speed_pipe(pad_pipe)}:Button {BUTTON}`"


class SpeedLine:
    """The pipe that lifts one Dolphin's speed limit. `always`: the caller asked
    for a run without the limit (DolphinBoot(turbo=True)), so it is never put
    back."""

    def __init__(self, port, always=False, log=lambda m: None):
        self.port, self.always, self.log = port, always, log
        self.depth = 0
        self._h = None

    def _say(self, word):
        """One write; the pipe is opened anew once if Dolphin has re-armed it."""
        data = f"{word} {BUTTON}\nFLUSH\n".encode("ascii")
        for _ in range(2):
            if self._h is None:
                self._h = pipe_open(self.port)
                if self._h is None:
                    return False
                never_block(self._h)
            if melee_pipe.write_handle(self._h, data):
                return True
            self.close()
        return False

    def lift(self):
        return self._say("PRESS")

    def restore(self):
        return self._say("RELEASE")

    def close(self):
        if self._h is not None:
            pipe_close(self._h)
            self._h = None


def register(pid, line):
    _lines[pid] = line


def forget(pid):
    line = _lines.pop(pid, None)
    if line is not None:
        line.close()


def line_of(d):
    return _lines.get(getattr(d, "pid", None))


def keep(d):
    """Said again now and then by a wait under `unlimited`: a controller refresh
    (the game booting, a scene loading) makes Dolphin's pipes anew, with no
    button held."""
    line = line_of(d)
    if line is not None and (line.depth or line.always):
        line.lift()


def at_normal_speed(d, timeout=0.6, window=0.05):
    """Seen from the game's own frame counter: at most 60 a second again. A
    scene that does not count (it still loads) cannot run away either."""
    end = time.time() + timeout
    while time.time() < end:
        t0, f0 = time.time(), d.u32(FRAME_COUNTER)
        time.sleep(window)
        f1 = d.u32(FRAME_COUNTER)
        if f0 is None or f1 is None:
            return False
        if f1 - f0 <= (time.time() - t0) * 60 + 2:
            return True
    return False


@contextlib.contextmanager
def unlimited(d, proven=False):
    """The speed limit off inside, and back as it was after. `proven`: do not
    return before the game is seen at its normal speed again (for a wait whose
    caller goes on in real time)."""
    line = line_of(d)
    if line is None:
        yield
        return
    line.depth += 1
    line.lift()
    try:
        yield
    finally:
        line.depth -= 1
        if not line.depth and not line.always:
            back = line.restore()
            if proven and back and not at_normal_speed(d):
                back = line.restore() and at_normal_speed(d)
                if not back:
                    line.log("the game still runs above its normal speed after the start")
