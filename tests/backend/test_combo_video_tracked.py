"""Tracked camera presets: the settings, the planner on synthetic fighter
positions, the hook and its table, the replay loader's rollback handling, and
what a freeze does to a clip's length. No Dolphin here (one real render was
looked at by hand: the commit that added this)."""
import math
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from tracker.video.combo_video import (assemble, camera, clip_cache, replay_positions as rp,
                                       timeline, tracked, tracked_hook)

REPO = Path(__file__).resolve().parents[2]
N = 1200
FIRST = -123


def fighter(port, x=0.0, y=0.0, character=20, percent=None, state=None):
    xs = list(x) if isinstance(x, (list, tuple)) else [float(x)] * N
    ys = list(y) if isinstance(y, (list, tuple)) else [float(y)] * N
    return rp.Fighter(port=port, character=character, x=xs, y=ys, state=list(state or [14] * N),
                      percent=list(percent or [0.0] * N))


def positions(*fighters, stage=31):
    return rp.Positions(stage=stage, first=FIRST, last=FIRST + N - 1,
                        fighters={f.port: f for f in fighters})


def hits_at(*frames, damage=8.0):
    """A percent track that rises on these Slippi frames."""
    pct, total = [], 0.0
    for i in range(N):
        if i + FIRST in frames:
            total += damage
        pct.append(total)
    return pct


def row(frame):
    return frame - FIRST


def distance(cam):
    eye, interest, _fov = cam
    return math.dist(eye, interest)


def in_view(cam, point, aspect=tracked.ASPECT):
    """Whether a world point (z = 0) is inside the camera's view."""
    eye, interest, fov = cam
    f = [interest[i] - eye[i] for i in range(3)]
    fl = math.hypot(*f)
    f = [v / fl for v in f]
    right = [f[2], 0.0, -f[0]]                               # forward x up(0,1,0)
    rl = math.hypot(*right)
    right = [v / rl for v in right]
    up = [right[1] * f[2] - right[2] * f[1], right[2] * f[0] - right[0] * f[2],
          right[0] * f[1] - right[1] * f[0]]
    d = [point[0] - eye[0], point[1] - eye[1], 0.0 - eye[2]]
    z = sum(a * b for a, b in zip(d, f))
    x = sum(a * b for a, b in zip(d, right))
    y = sum(a * b for a, b in zip(d, up))
    t = math.tan(math.radians(fov / 2))
    return z > 0 and abs(x / z) <= t * aspect and abs(y / z) <= t


# ------------------------------------------------------------------ settings

def test_presets_are_stored_with_a_freeze_and_a_port_and_the_old_modes_are_untouched():
    assert camera.camera_settings({"mode": "follow"}) == {"mode": "follow"}
    assert camera.camera_settings({"mode": "close", "freeze": True, "port": 2}) == {
        "mode": "close", "freeze": True, "port": 2}
    assert camera.camera_settings({"mode": "sweep", "freeze": "yes", "port": 9}) == {"mode": "sweep"}
    assert camera.camera_settings({"mode": "game"}) == {"mode": "game"}
    fixed = camera.camera_settings({"mode": "fixed", "start": {"zoom": 0.5}})
    assert fixed["mode"] == "fixed" and "freeze" not in fixed
    assert camera.camera_settings({"mode": "fixed", "start": {}, "freeze": True}) is None
    assert camera.camera_settings([]) is None and camera.camera_settings({"mode": "orbit"}) is None


def test_a_clip_without_its_own_camera_uses_the_project_style():
    assert camera.effective([], "game") is None                     # existing projects: as before
    assert camera.effective([], None) is None
    assert camera.effective([], "follow") == {"mode": "follow"}     # never a freeze from the style
    assert camera.effective({"mode": "game"}, "follow") is None     # its own game camera wins
    assert camera.effective({"mode": "finisher", "freeze": True}, "game") == {
        "mode": "finisher", "freeze": True}
    assert camera.camera_style("bogus") == "game" and camera.camera_style("sweep") == "sweep"


def test_a_freeze_makes_the_clip_longer_everywhere_its_length_is_counted():
    entry = {"start_frame": 100, "end_frame": 279, "camera": {"mode": "follow", "freeze": True}}
    assert timeline.frame_count(entry) == 180 + camera.FREEZE_FRAMES
    assert timeline.frame_count({**entry, "camera": {"mode": "follow"}}) == 180
    assert timeline.frame_count({**entry, "camera": []}) == 180
    # the freeze changes the clip's render key: a rendered clip goes stale
    plain = clip_cache.make_spec({**entry, "game_id": 1, "camera": {"mode": "follow"}}, 1.0, {})
    frozen = clip_cache.make_spec({**entry, "game_id": 1}, 1.0, {})
    assert clip_cache.spec_key(plain) != clip_cache.spec_key(frozen)
    assert clip_cache._changes(plain, frozen) == ["camera"]
    # the project's style joins the key only for clips without their own camera
    base = clip_cache.make_spec({**entry, "game_id": 1, "camera": []}, 1.0, {})
    styled = clip_cache.make_spec({**entry, "game_id": 1, "camera": []}, 1.0, {}, "follow")
    assert "options" not in base and styled["options"] == {"camera": {"mode": "follow"}}


def test_the_project_style_is_saved_only_when_it_is_not_the_game_camera():
    assert timeline.style_settings("game") == {} and timeline.style_settings(None) == {}
    assert timeline.style_settings("close") == {"camera_style": "close"}


# ------------------------------------------------------------------ the plan

def test_far_apart_fighters_stay_in_frame_and_the_camera_backs_off_to_its_cap():
    me = fighter(1, x=-60.0)
    other = fighter(2, x=60.0, percent=hits_at(300))
    shot = tracked.plan(positions(me, other), 250, 400, "follow")
    assert (shot.me, shot.opponent, shot.last_hit) == (1, 2, 300)
    assert shot.count == 151 and shot.hold == (0, 0) and shot.freeze_at is None
    for cam in shot.cameras:
        assert in_view(cam, (-60.0, 6.0)) and in_view(cam, (60.0, 6.0))
        assert cam[2] == tracked.FOV
    # a pair 300 apart cannot be held under the cap: it leans to the player
    wide = tracked.plan(positions(fighter(1, x=-150.0), fighter(2, x=150.0, percent=hits_at(300))),
                        250, 400, "follow")
    assert max(distance(c) for c in wide.cameras) <= tracked.CAP + 1e-6
    assert all(c[1][0] < 0 for c in wide.cameras[:20])           # aim nearer the player


def test_close_fighters_get_the_floor_distance_and_close_on_me_is_tighter_and_on_the_player():
    me = fighter(1, x=0.0)
    other = fighter(2, x=10.0, percent=hits_at(320))
    follow = tracked.plan(positions(me, other), 100, 200, "follow")
    close = tracked.plan(positions(me, other), 100, 200, "close")
    assert min(distance(c) for c in follow.cameras) >= tracked.STYLES["follow"]["floor"] - 1e-6
    assert max(distance(c) for c in close.cameras) < min(distance(c) for c in follow.cameras)
    assert close.cameras[50][1][0] < follow.cameras[50][1][0]   # weighted to the player at x 0
    assert follow.cameras[50][1][0] == pytest.approx(5.0, abs=0.01)


def test_sweep_turns_across_the_clip_and_follow_only_sways():
    me, other = fighter(1, x=0.0), fighter(2, x=20.0, percent=hits_at(150))
    sweep = tracked.plan(positions(me, other), 100, 300, "sweep")

    def yaw(cam):
        eye, interest, _ = cam
        return math.degrees(math.atan2(eye[0] - interest[0], eye[2] - interest[2]))

    assert yaw(sweep.cameras[0]) == pytest.approx(-35.0, abs=0.5)
    assert yaw(sweep.cameras[-1]) == pytest.approx(35.0, abs=0.5)
    follow = tracked.plan(positions(me, other), 100, 300, "follow")
    assert max(abs(yaw(c)) for c in follow.cameras) <= 15.5


def test_a_dead_opponent_leaves_the_aim_on_the_player_and_finisher_follows_the_flight():
    state = [14] * N
    for i in range(row(330), N):
        state[i] = 4                                             # dead from frame 330
    flight = [20.0 + max(0, i - row(300)) * 2.5 for i in range(N)]   # flies off after the hit
    me = fighter(1, x=0.0)
    other = fighter(2, x=flight, percent=hits_at(300), state=state)
    follow = tracked.plan(positions(me, other), 250, 400, "follow")
    after = follow.cameras[row(380) - row(250)]
    assert abs(after[1][0]) < 3.0                                # back on the player at x 0
    assert distance(after) == pytest.approx(tracked.STYLES["follow"]["alone"], abs=8.0)
    finisher = tracked.plan(positions(me, other), 250, 400, "finisher")
    o = row(325) - row(250)                                      # mid-flight, before it dies
    assert finisher.cameras[o][1][0] > follow.cameras[o][1][0]   # aims more at the opponent
    assert distance(finisher.cameras[o]) > distance(follow.cameras[o])   # and pulls back


def test_a_fighter_off_screen_is_held_at_its_last_living_place_not_followed_off():
    state = [14] * N
    for i in range(row(200), N):
        state[i] = 1                                             # dead: the game parks it far away
    xs = [30.0 if i < row(200) else 9000.0 for i in range(N)]
    shot = tracked.plan(positions(fighter(1), fighter(2, x=xs, state=state)), 150, 260, "follow")
    assert all(abs(c[1][0]) < 40 for c in shot.cameras)
    assert all(distance(c) <= tracked.CAP + 1e-6 for c in shot.cameras)


def test_a_padded_plan_films_past_both_ends_without_moving_the_freeze():
    me, other = fighter(1, x=0.0), fighter(2, x=30.0, percent=hits_at(250))
    plain = tracked.plan(positions(me, other), 200, 300, "follow", freeze=True)
    padded = tracked.plan(positions(me, other), 200, 300, "follow", freeze=True, pad=12)
    assert padded.pad == (12, 12) and padded.clip_count == plain.count
    assert padded.frames[:12] == list(range(188, 200)) and padded.frames[-12:] == list(range(301, 313))
    assert padded.hold == (plain.hold[0] + 12, plain.hold[1] + 12)
    flat = lambda cams: [v for cam in cams for part in cam[:2] for v in part]   # noqa: E731
    assert flat(padded.cameras[12:-12]) == pytest.approx(flat(plain.cameras), abs=1e-2)
    edge = tracked.plan(positions(me, other), FIRST + 5, 300, "follow", pad=12)
    assert edge.pad == (5, 12)                                   # never before the replay's first frame


def test_the_freeze_holds_three_frames_after_the_last_hit_and_swings_around_it():
    me, other = fighter(1, x=0.0), fighter(2, x=30.0, percent=hits_at(277, 327))
    shot = tracked.plan(positions(me, other), 200, 400, "follow", freeze=True)
    assert shot.last_hit == 327 and shot.freeze_at == 330
    assert shot.count == 201 + camera.FREEZE_FRAMES
    j = shot.frames.index(330)
    assert shot.hold == (j, j + camera.FREEZE_FRAMES)
    assert shot.frames[j:j + camera.FREEZE_FRAMES + 1] == [330] * (camera.FREEZE_FRAMES + 1)
    assert shot.frames[j + camera.FREEZE_FRAMES + 1] == 331
    # the camera moves through the hold: out and back around the frozen hit
    mid = shot.cameras[j + camera.FREEZE_FRAMES // 2]
    assert math.dist(mid[0], shot.cameras[j][0]) > 40             # swung well around
    assert mid[1][0] == shot.cameras[j][1][0]                    # same place: the game is held
    assert abs(mid[1][1] - shot.cameras[j][1][1]) < 5            # (lowered a little less, closer)
    for o in range(1, shot.count):                               # and never a jump in or out of it
        assert math.dist(shot.cameras[o][0], shot.cameras[o - 1][0]) < 6.0
    assert tracked.freeze_frame(positions(me, other), 200, 400) == (330, 327)
    # no hit in the clip: the freeze holds its last frame, so its length never depends on the replay
    calm = tracked.plan(positions(fighter(1), fighter(2, x=30.0)), 200, 260, "follow", freeze=True)
    assert calm.freeze_at == 260 and calm.count == 61 + camera.FREEZE_FRAMES


def test_the_clips_player_is_the_one_doing_the_damage_unless_a_port_is_named():
    a, b = fighter(1, x=0.0, percent=hits_at(150)), fighter(2, x=20.0, percent=hits_at(160, 170, 180))
    assert tracked.players(positions(a, b), 100, 200) == (1, 2)     # 2 took the damage
    assert tracked.players(positions(a, b), 100, 200, port=2) == (2, 1)
    calm = positions(fighter(3, x=0.0), fighter(1, x=50.0), fighter(4, x=10.0))
    assert tracked.players(calm, 100, 200) == (1, 4)                 # lowest port, nearest other


def test_rollback_duplicates_do_not_shift_the_positions_the_camera_aims_at():
    # frames 0..5 with 2 and 3 recorded again after a rollback: the last row wins
    assert rp.settled_rows([0, 1, 2, 3, 2, 3, 4, 5]) == [0, 1, 4, 5, 6, 7]
    assert rp.settled_rows([0, 2, 3]) == [0, 0, 1, 2]               # a gap repeats the frame before
    assert rp.settled_rows([]) == []

    class Col:
        def __init__(self, values):
            self.values = values

        def to_pylist(self):
            return list(self.values)

    rows = rp.settled_rows([-123, -122, -121, -122, -121, -120])
    assert rp._column(Col([0.0, 1.0, 2.0, 11.0, 12.0, 13.0]), rows) == [0.0, 11.0, 12.0, 13.0]


# ------------------------------------------------------------------ the hook

def test_the_table_fits_with_a_stride_and_interpolates_towards_the_last_frame():
    cams = [((float(i), 0.0, 100.0), (float(i), 0.0, 0.0), 34.0) for i in range(10)]
    assert tracked_hook.stride_for(10) == 1
    steps = tracked_hook.table(cams, 1)
    assert len(steps) == 11 and steps[-1] == cams[-1]
    steps = tracked_hook.table(cams, 4)
    assert [s[0][0] for s in steps] == [0.0, 4.0, 8.0, 9.0]
    big = tracked_hook.MAX_STEPS * 3
    stride = tracked_hook.stride_for(big)
    assert stride == 4 and (big - 1) // stride + 2 <= tracked_hook.MAX_STEPS
    code = tracked_hook.hook_bytes(422, [cams[0]] * big, hold=(5, 85))
    assert len(code) <= tracked_hook.MAX_TABLE_BYTES + 600


def test_the_code_carries_its_slots_stride_and_hold_and_ends_in_the_branch_slot():
    cams = [((1.0, 2.0, 3.0), (4.0, 5.0, 6.0), 34.0)] * 3
    code = tracked_hook.hook_bytes(2422, cams, hold=(1, 2))
    pre = len(tracked_hook._PREFIX)
    bl = struct.unpack(">I", code[pre:pre + 4])[0]
    assert bl & 0xFC000003 == 0x48000001
    assert pre + (bl & 0x03FFFFFC) == len(code) - len(tracked_hook._SUFFIX)
    assert struct.unpack(">8I", code[pre + 4:pre + 36]) == (0, 0, 2422, 3, 0, 1, 1, 2)
    assert struct.unpack(">4I", code[pre + 4 + 0x28:pre + 4 + 0x38]) == (0, 1, 0, 0)   # k starts at 1
    assert struct.unpack(">7f", code[pre + 4 + 0x38:pre + 4 + 0x38 + 28]) == (1, 2, 3, 4, 5, 6, 34)
    lines = tracked_hook.gecko_lines(2422, cams)
    head, n = lines[0].split()
    assert head == "C202A74C" and int(n, 16) == len(lines) - 1
    assert lines[-1].endswith("00000000")


def test_the_hook_matches_its_source(tmp_path):
    """tracked_hook.py carries the assembled hook; rebuild it from the source
    when devkitPPC is installed."""
    as_ = shutil.which("powerpc-eabi-as") or "C:/devkitPro/devkitPPC/bin/powerpc-eabi-as.exe"
    if not Path(as_).exists():
        pytest.skip("devkitPPC is not installed")
    objcopy = as_.replace("-as", "-objcopy")
    src = REPO / "tools" / "combo_video" / "tracked_hook.s"
    subprocess.run([as_, "-mgekko", "-mregnames", "--defsym", "TABLE_BYTES=0",
                    "-o", str(tmp_path / "hook.o"), str(src)], check=True, capture_output=True)
    subprocess.run([objcopy, "-O", "binary", str(tmp_path / "hook.o"), str(tmp_path / "hook.bin")], check=True)
    built = (tmp_path / "hook.bin").read_bytes()
    header = 4 + tracked_hook._HEADER
    assert built[:0x10] == tracked_hook._PREFIX
    assert built[0x10 + header:] == tracked_hook._SUFFIX
    empty = tracked_hook.hook_bytes(0, [((0.0,) * 3, (0.0,) * 3, 0.0)])
    assert empty[:0x14] == built[:0x10] + struct.pack(">I", 0x48000001 | (header + 2 * 28))
    # the data block's initial values are the source's (the slot count aside)
    ours, theirs = empty[0x14:0x14 + tracked_hook._HEADER], built[0x14:0x10 + header]
    assert ours[:0x0C] + ours[0x10:] == theirs[:0x0C] + theirs[0x10:]


def test_a_tracked_clip_gets_its_hook_planned_from_the_replay(monkeypatch):
    me, other = fighter(1, x=0.0), fighter(2, x=30.0, percent=hits_at(150))
    monkeypatch.setattr(rp, "load", lambda path: positions(me, other))
    entry = {"id": "c", "name": "clip", "start_frame": 100, "end_frame": 199,
             "camera": {"mode": "follow", "freeze": True}}
    clip = clip_cache.Clip(entry, {}, "k" * 32, {}, "game.slp", [], 31,
                           camera.effective(entry["camera"]))
    codes, extra = assemble.camera_hook(clip)
    assert list(codes) == [tracked_hook.GECKO_NAME] and extra == camera.FREEZE_FRAMES
    lines = codes[tracked_hook.GECKO_NAME]
    code = bytes.fromhex("".join(line.replace(" ", "") for line in lines[1:]))
    pre = len(tracked_hook._PREFIX)
    first, count, _held, stride, hold_from, hold_to = struct.unpack(">6I", code[pre + 12:pre + 36])
    pad = assemble.CAMERA_PAD_FRAMES                             # planned past both ends
    assert first == 100 - pad + tracked_hook.SLOT_OFFSET and count == 100 + camera.FREEZE_FRAMES + 2 * pad
    assert (stride, hold_to - hold_from) == (1, camera.FREEZE_FRAMES)
    # the game's own camera: no code; fixed and move keep their reframing hook
    assert assemble.camera_hook(clip_cache.Clip(entry, camera=None)) == (None, 0)
    fixed = camera.camera_settings({"mode": "fixed", "start": {"zoom": 0.5}})
    codes, extra = assemble.camera_hook(clip_cache.Clip(entry, camera=fixed))
    assert list(codes) == [camera.GECKO_NAME] and extra == 0


def steps(shot):
    """The largest move of the eye and of the point it looks at in one frame,
    and the largest change of the eye's velocity (a jolt)."""
    c = shot.cameras
    eye = max(math.dist(c[k][0], c[k - 1][0]) for k in range(1, len(c)))
    aim = max(math.dist(c[k][1], c[k - 1][1]) for k in range(1, len(c)))
    jolt = max(math.dist([2 * c[k][0][i] - c[k - 1][0][i] - c[k + 1][0][i] for i in range(3)], [0, 0, 0])
               for k in range(1, len(c) - 1))
    return eye, aim, jolt


def test_an_opponent_respawning_in_the_clip_never_snaps_the_camera():
    # found rendering a real kill: the opponent's respawn at the clip's end jumped the aim 140 units
    state = [14] * N
    for i in range(row(300), row(360)):
        state[i] = 4                                             # dead
    for i in range(row(360), row(420)):
        state[i] = 12                                            # on the respawn platform
    xs = [40.0 + max(0, i - row(250)) * 3.0 if i < row(300) else 0.0 for i in range(N)]
    ys = [0.0 if i < row(360) else 110.0 for i in range(N)]
    other = fighter(2, x=xs, y=ys, state=state, percent=hits_at(250))
    for preset in tracked.STYLES:
        shot = tracked.plan(positions(fighter(1, x=20.0), other), 200, 440, preset, pad=12)
        eye, aim, jolt = steps(shot)
        assert aim < 6 and eye < 8 and jolt < 2, (preset, eye, aim, jolt)
        on_platform = shot.cameras[row(400) - row(200) + 12]
        assert abs(on_platform[1][0] - 20.0) < 3                 # still on the player, not the platform


def test_the_finisher_eases_onto_the_opponent_after_the_hit_without_a_jump():
    xs = [0.0 if i < row(300) else min(250.0, (i - row(300)) * 4.0) for i in range(N)]
    me, other = fighter(1, x=-120.0), fighter(2, x=xs, percent=hits_at(300))
    follow = tracked.plan(positions(me, other), 250, 360, "follow", pad=12)
    finisher = tracked.plan(positions(me, other), 250, 360, "finisher", pad=12)
    eye, aim, jolt = steps(finisher)
    assert eye < 8 and aim < 6 and jolt < 2
    end = -13
    assert finisher.cameras[end][1][0] > follow.cameras[end][1][0] + 30        # on the flying opponent
    assert distance(finisher.cameras[end]) > distance(follow.cameras[end]) + 20  # and further back


def test_close_on_me_is_tighter_than_follow_and_stays_on_the_player():
    me, other = fighter(1, x=0.0), fighter(2, x=160.0, percent=hits_at(300))
    follow = tracked.plan(positions(me, other), 250, 350, "follow")
    close = tracked.plan(positions(me, other), 250, 350, "close")
    mid = 50
    assert distance(close.cameras[mid]) < distance(follow.cameras[mid]) - 40
    assert close.cameras[mid][1][0] < follow.cameras[mid][1][0] - 30
    assert in_view(close.cameras[mid], (0.0, 6.0))


def test_the_freeze_swing_starts_and_ends_without_a_jolt():
    me, other = fighter(1, x=0.0), fighter(2, x=30.0, percent=hits_at(300))
    shot = tracked.plan(positions(me, other), 250, 350, "follow", freeze=True)
    _eye, _aim, jolt = steps(shot)
    assert jolt < 1.5


def test_a_chip_hit_after_the_launcher_does_not_take_the_freeze_or_the_finisher():
    # found rendering a real kill: a 1% jolt 13 frames before the death held the freeze
    pct = [0.0 if i < row(300) else 9.0 if i < row(380) else 10.0 for i in range(N)]
    other = fighter(2, x=40.0, percent=pct)
    assert tracked.last_hit(positions(fighter(1), other), 2, 250, 420) == 300
    assert tracked.freeze_frame(positions(fighter(1), other), 250, 420) == (303, 300)
    # a multi-hit move counts as one hit, ending on its last frame; small hits alone still count
    multi = [0.0 if i < row(300) else 2.0 if i < row(304) else 4.0 for i in range(N)]
    assert tracked.last_hit(positions(fighter(1), fighter(2, x=40.0, percent=multi)), 2, 250, 420) == 304
    chip = [0.0 if i < row(300) else 1.0 for i in range(N)]
    assert tracked.last_hit(positions(fighter(1), fighter(2, x=40.0, percent=chip)), 2, 250, 420) == 300


def test_the_view_never_looks_past_the_blast_zones():
    # found rendering a real kill on Dream Land: the finisher followed the launched
    # opponent so far right that the frame showed the void past the backdrop
    xs = [0.0 if i < row(300) else min(250.0, (i - row(300)) * 4.0) for i in range(N)]
    shot = tracked.plan(positions(fighter(1, x=-60.0), fighter(2, x=xs, percent=hits_at(300)), stage=28),
                        250, 380, "finisher")
    x_half, top, bottom = tracked.STAGE_BOUNDS[28]
    for eye, interest, fov in shot.cameras:
        d = math.dist(eye, interest)
        half_w = d * math.tan(math.radians(fov / 2)) * tracked.ASPECT
        assert interest[0] + half_w <= x_half + 1e-6 and interest[0] - half_w >= -x_half - 1e-6
    assert steps(shot)[2] < 2                                    # eased against the bound, no jolt
