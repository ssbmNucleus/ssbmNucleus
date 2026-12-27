"""The quick start: from the boot menu to a running match with no button and no
fixed sleep, Dolphin's speed limit off only while the harness itself waits, and
the buttons still there when the quick way does not get through. The game is a
small model of Melee's scene loop; nothing here boots Dolphin."""
import types

import pytest

from shared.ingame import boot, dolphin_lock, match_setup, melee_css, melee_pipe, melee_sss, nav, observe, speed
from shared.ingame.memory_input import BUTTON_BITS

RECORD, LEAVES_WITH, SSSDATA = 0x80490000, 0x80490100, 0x80490200


class Game:
    """One frame of the clock per 1/60 s at the normal speed, five with the
    limit off. A new scene LOADS for `load` seconds first: its bytes are up, the
    counter stands where the old one left it, and what is written then is lost
    when its loop starts."""

    def __init__(self, major=nav.BOOT_MAJOR, load=0.25):
        self.now, self.load = 0.0, load
        self.major, self.minor, self.count = major, 0, 0
        self.pending_minor = self.loop_break = 0
        self.leaves_with, self.stage = 0, -1
        self.loading, self.left = load, 0.0
        self.record = RECORD
        self.fast, self.fast_seen, self.lost_warps = False, set(), 0
        self.scenes = [(major, 0)]
        self.pid = 4242

    # the clock
    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.left += seconds * (300 if self.fast else 60)
        if self.fast:
            self.fast_seen.add((self.major, self.minor))
        while self.left >= 1:
            self.left -= 1
            self.frame()

    def go(self, major, minor):
        self.major, self.minor, self.loading = major, minor, self.load
        self.scenes.append((major, minor))

    def frame(self):
        if self.loading > 0:
            self.loading -= 1 / 60
            if self.loading <= 0:                    # its loop starts: counter from zero, flag cleared
                self.count = self.loop_break = 0
                self.stage = -1
            return
        self.count += 1
        if self.major == nav.BOOT_MAJOR:
            if self.count > 2:
                self.go(nav.MENU_MAJOR, 0)
        elif self.major == nav.MENU_MAJOR and self.loop_break:
            self.go(self.leaves_with, 0)
        elif (self.major, self.minor) == (2, 0) and self.loop_break:
            self.go(2, self.pending_minor - 1)
        elif (self.major, self.minor) == (2, 1) and self.stage >= 0:
            self.go(2, 2)

    # its memory
    def u8(self, address):
        return {nav.SCENE_MAJOR: self.major, nav.SCENE_MINOR: self.minor}.get(address, 0)

    def u32(self, address):
        return {nav.FRAME_COUNTER: self.count, melee_sss.SSSDATA_PTR: SSSDATA}.get(address, 0)

    def deref(self, address, offset=0):
        if address == nav.SCENE_RECORD:
            return self.record and self.record + offset
        return LEAVES_WITH if address == RECORD + 8 else None

    def write_u8(self, address, value):
        if address == LEAVES_WITH:
            self.leaves_with = value
        elif address == match_setup.LOOP_BREAK:
            self.loop_break = value
            self.lost_warps += self.loading > 0
        elif address == match_setup.PENDING_SCENE:
            self.pending_minor = value

    def write_s8(self, address, value):
        assert address == SSSDATA + melee_sss.FORCE_STAGE_OFFSET
        self.stage = value

    def alive(self):
        return True


class Pad:
    def __init__(self):
        self.pressed = []

    def neutral(self):
        pass

    def tap(self, button, _hold=0.05):
        self.pressed.append(button)

    press = release = tap


@pytest.fixture
def game(monkeypatch):
    game = Game()
    clock = types.SimpleNamespace(time=game.time, monotonic=game.time, sleep=game.sleep)
    for module in (nav, melee_sss, match_setup, observe, speed):
        monkeypatch.setattr(module, "time", clock)

    def said(_handle, data):
        game.fast = data.startswith(b"PRESS")
        return True

    monkeypatch.setattr(speed, "pipe_open", lambda port: port)
    monkeypatch.setattr(speed, "pipe_close", lambda handle: None)
    monkeypatch.setattr(speed, "never_block", lambda handle: None)
    monkeypatch.setattr(melee_pipe, "write_handle", said)
    monkeypatch.setattr(speed, "_lines", {})
    speed.register(game.pid, speed.SpeedLine(2))
    return game


def start(game, pad, log=lambda m: None):
    assert nav.nav_to_css(game, pad, log=log)
    cursor = types.SimpleNamespace(read_pos=lambda tries=3: (0.0, 0.0))
    assert nav.wait_css_ready(game, cursor, log=log)
    match_setup.warp_to_stage_select(game)
    stages = melee_sss.StageCursor(game, pad)
    assert stages.wait_for_stage_select()
    assert stages.force_select(0x20)


def test_a_match_starts_without_a_button(game):
    pad = Pad()
    start(game, pad)
    assert pad.pressed == []
    assert game.scenes == [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)]
    assert game.lost_warps == 0
    assert (game.major, game.minor) == (2, 2) and 1 <= game.count < 30      # at the head of the countdown


def test_the_limit_is_off_for_the_start_and_on_again_for_the_caller(game):
    seen = []
    pad = Pad()
    assert nav.nav_to_css(game, pad)
    seen.append(game.fast)
    match_setup.warp_to_stage_select(game)
    seen.append(game.fast)
    assert melee_sss.StageCursor(game, pad).force_select(0x20)
    seen.append(game.fast)
    assert seen == [False, False, False]
    assert {(1, 0), (2, 0), (2, 1), (2, 2)} <= game.fast_seen


def test_a_caller_who_wants_no_limit_keeps_it_off(game):
    speed.register(game.pid, speed.SpeedLine(2, always=True))
    start(game, Pad())
    assert game.fast


def test_without_a_line_the_same_start_runs_at_normal_speed(game):
    speed.forget(game.pid)
    start(game, Pad())
    assert not game.fast_seen and (game.major, game.minor) == (2, 2)


def test_a_menu_that_is_not_melees_is_left_to_the_buttons(game, monkeypatch):
    game.record = None
    lines, driven = [], []
    monkeypatch.setattr(nav, "_drive_menu", lambda d, p, *a, **k: driven.append(d.fast) or True)
    assert nav.nav_to_css(game, Pad(), log=lines.append)
    assert driven == [False]                                 # and those at the normal speed
    assert any("the old way" in line for line in lines)


def test_the_online_screen_still_ends_the_run(game):
    game.go(nav.MENU_MAJOR, 0)
    write = game.write_u8
    game.write_u8 = lambda address, value: write(address, nav.ONLINE_CSS if address == LEAVES_WITH else value)
    pad = Pad()
    with pytest.raises(nav.OnlineAbort):
        nav.nav_to_css(game, pad)
    assert pad.pressed == ["B", "B"] and not game.fast       # held, and let go


def test_a_warp_said_into_a_loading_screen_is_said_again(game):
    game.go(2, 0)
    assert match_setup.warp_to_stage_select(game)
    assert game.lost_warps == 1 and (game.major, game.minor) == (2, 1)


def test_a_screen_that_has_stood_for_long_is_ready_at_once(game):
    game.go(2, 0)
    game.sleep(5)
    cursor, before = types.SimpleNamespace(read_pos=lambda tries=3: (0.0, 0.0)), game.now
    assert nav.wait_css_ready(game, cursor)
    assert game.now - before < 0.2


def test_a_stage_that_never_loads_is_the_callers_to_judge(game):
    game.go(2, 1)
    game.sleep(1)
    game.load = 1e9
    assert melee_sss.StageCursor(game, Pad()).force_select(0x20)
    assert not game.fast


def test_the_countdown_ends_on_the_same_frame_with_and_without_the_limit(game):
    ends = {}
    for unlimited in (False, True):
        game.go(2, 2)
        game.sleep(0.3)
        first, before = game.count, game.now
        assert observe.wait_game_frames(game, 200, unlimited=unlimited)
        ends[unlimited] = game.count - first, game.now - before
        assert not game.fast
    assert abs(ends[True][0] - ends[False][0]) <= 2
    assert ends[True][1] < ends[False][1] / 2


class Paused(Game):
    """A match whose START pauses it, and whose four buttons quit it: only
    pressed anew, after the game has seen START let go."""

    def __init__(self):
        super().__init__(major=2)
        self.held, self.seen, self.paused = 0, 0, False

    def neutral(self):
        self.held = 0

    def frame(self):
        super().frame()
        if (self.major, self.minor) != (2, 2) or self.loading > 0:
            return
        fresh, self.seen = self.held & ~self.seen, self.held
        if fresh & 0x1000 and not self.paused:
            self.paused = True
        elif self.paused and self.held == 0x1160 and fresh & 0x1000:
            self.go(2, 0)

    def u8(self, address):
        return 2 * self.paused if address == nav.PAUSE_BITS else super().u8(address)

    def u32(self, address):
        return self.seen if address == nav.PAD_BUTTONS else super().u32(address)

    def tap(self, button, hold):
        self.frame_of([f"PRESS {button}"])
        self.sleep(hold)
        self.frame_of([f"RELEASE {button}"])

    def frame_of(self, lines):
        for line in lines:
            word, _, button = line.partition(" ")
            if word in ("PRESS", "RELEASE"):
                bit = BUTTON_BITS[button]
                self.held = self.held | bit if word == "PRESS" else self.held & ~bit


def test_a_match_is_quit_as_soon_as_the_game_has_let_go_of_start(monkeypatch):
    game = Paused()
    game.minor = 2
    monkeypatch.setattr(nav, "time", types.SimpleNamespace(time=game.time, sleep=game.sleep))
    pad = types.SimpleNamespace(tap=game.tap, frame=game.frame_of)
    game.sleep(1)
    before = game.now
    assert nav.reset_to_css(game, pad)
    assert (game.major, game.minor) == (2, 0) and game.held == 0
    assert game.now - before < 0.8                           # (1.9 s with the sleeps it had)


class Hand:
    """Port 1's hand as the game keeps it, behind a pointer; a deflection under
    a tenth of the way does not move it. The old fixed place reads a stranger."""

    def __init__(self, entity=0x81130180):
        self.entity, self.x, self.y, self.state = entity, -31.0, -2.5, 0
        self.pid, self.now = 1, 0.0

    def deref(self, address, offset=0):
        assert address == melee_css.P1_HAND
        return self.entity

    def f32(self, address):
        return {0x81130180 + 0x0C: self.x, 0x81130180 + 0x10: self.y,
                melee_css.P1_CURSOR_X: 3.0, melee_css.P1_CURSOR_Y: 2.8}[address]

    def u8(self, address):
        return {0x81130180 + 0x05: self.state, melee_css.P1_LOCKED: 1}[address]

    def main(self, x, y):
        self.x += 2 * (x - 0.5) if abs(x - 0.5) >= 0.1 else 0
        self.y += 2 * (y - 0.5) if abs(y - 0.5) >= 0.1 else 0

    def center(self):
        pass


def test_the_hand_is_read_where_the_game_keeps_it(monkeypatch):
    hand = Hand()
    cursor = melee_css.Cursor(hand, hand)
    assert cursor.pos() == pytest.approx((-29.42, -7.1))
    assert not cursor.locked()
    hand.state = 2
    assert cursor.locked()
    hand.entity = None                                       # no such pointer: the old places
    assert cursor.pos() == (3.0, 2.8) and cursor.locked()


def test_the_hand_does_not_stand_just_beside_its_cell(monkeypatch):
    hand = Hand()
    clock = types.SimpleNamespace(time=lambda: hand.now, sleep=lambda s: setattr(hand, "now", hand.now + s))
    monkeypatch.setattr(melee_css, "time", clock)
    assert melee_css.Cursor(hand, hand).move_to(-21.02, 6.76)
    assert hand.now < 3


def hotkeys(instance):
    text = (instance.user_dir / "Config" / "Hotkeys.ini").read_text(encoding="utf-8")
    return next(line for line in text.splitlines() if "Speed Limit" in line)


def test_a_boot_binds_the_limit_to_the_pipe_beside_its_pad(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "resolve_dolphin", lambda _path: ("dolphin.exe", None))
    for pad, beside in ((1, 2), (3, 4), (4, 1)):
        instance = boot.DolphinBoot("melee.iso", None, tmp_path / "runs", pipe_index=pad).prepare()
        assert hotkeys(instance) == f"Keys/Disable Emulation Speed Limit = `Pipe/0/slippibot{beside}:Button L`"


def test_a_pipe_two_dolphins_share_is_never_pressed(monkeypatch, tmp_path):
    instance = boot.DolphinBoot("melee.iso", None, tmp_path, pipe_index=1)
    monkeypatch.setattr(boot.os, "name", "nt")
    monkeypatch.setattr(dolphin_lock, "slot_count", lambda: 1)
    monkeypatch.setattr(melee_pipe, "_PIPE_PREFIX", melee_pipe.STOCK_PIPE_PREFIX)
    assert instance._has_speed_line()
    monkeypatch.setattr(dolphin_lock, "slot_count", lambda: 2)
    assert not instance._has_speed_line()                    # two stock Dolphins: one set of names
    monkeypatch.setattr(melee_pipe, "_PIPE_PREFIX", "slipslotB")
    assert instance._has_speed_line()                        # a slot's own copy: names of its own
    instance.input_backend = "memory"
    assert not instance._has_speed_line()
