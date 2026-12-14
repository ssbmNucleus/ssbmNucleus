"""The cinematic camera tool (tools/combo_video/cine): hook bytes, shot math,
recording groups, the dump reader and the replay helpers. No Dolphin here."""
import math
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from tools.combo_video.cine import dolphin, hook, replay as replays, shots  # noqa: E402
from tools.combo_video.cine.render import _runs, output_size  # noqa: E402


def fake_replay(frames=600, x=None, y=None, facing=None, state=None, character=12, stage=32,
                others=()):
    n = frames
    me = replays.Fighter(port=1, character=character, costume=0, code="TEST#1",
                         x=list(x or [0.0] * n), y=list(y or [0.0] * n),
                         facing=list(facing or [1.0] * n), state=list(state or [14] * n),
                         stocks=[4] * n, percent=[0.0] * n)
    fighters = {1: me}
    for i, (ox, oy) in enumerate(others, start=2):
        fighters[i] = replays.Fighter(port=i, character=20, costume=0, code="",
                                      x=[ox] * n, y=[oy] * n, facing=[1.0] * n,
                                      state=[14] * n, stocks=[4] * n, percent=[0.0] * n)
    return replays.Replay(Path("fake.slp"), stage, -123, -123 + n - 1, fighters)


# ------------------------------------------------------------------ hook

def test_hook_bytes_layout():
    entries = [(1, (1.0, 2.0, 3.0), (4.0, 5.0, 6.0), 30.0, 0.5)] * 3
    code = hook.hook_bytes(300, entries)
    pre = len(hook._PREFIX)
    bl = struct.unpack(">I", code[pre:pre + 4])[0]
    # the bl jumps over the 20-byte header and the table, landing on the suffix
    assert bl & 0xFC000003 == 0x48000001
    assert pre + (bl & 0x03FFFFFC) == len(code) - len(hook._SUFFIX)
    assert struct.unpack(">5I", code[pre + 4:pre + 24]) == (0, 0, 300, 3, 0)
    first = struct.unpack(">I8f", code[pre + 24:pre + 24 + hook.ENTRY_BYTES])
    assert first[0] == 1 and first[1:4] == (1.0, 2.0, 3.0) and first[7] == 30.0


def test_gecko_lines_are_a_c2_code_ending_in_the_branch_slot():
    lines = hook.gecko_lines(200, [(0, (0, 0, 0), (0, 0, 0), 0.0, 0.0)] * 5)
    head, n = lines[0].split()
    assert head == "C202A74C" and int(n, 16) == len(lines) - 1
    assert lines[-1].endswith("00000000")
    assert all(len(l) == 17 for l in lines[1:])


def test_table_too_large_is_refused():
    with pytest.raises(ValueError):
        hook.hook_bytes(0, [(0, (0, 0, 0), (0, 0, 0), 0.0, 0.0)] * (hook.MAX_TABLE_BYTES // 36 + 1))


@pytest.mark.skipif(not shutil.which("powerpc-eabi-as") and
                    not Path("C:/devkitPro/devkitPPC/bin/powerpc-eabi-as.exe").exists(),
                    reason="devkitPPC not installed")
def test_hook_bytes_match_the_source(tmp_path):
    tools = Path(shutil.which("powerpc-eabi-as") or "C:/devkitPro/devkitPPC/bin/powerpc-eabi-as.exe").parent
    src = REPO / "tools" / "combo_video" / "cine" / "cine_hook.s"
    obj, binary = tmp_path / "h.o", tmp_path / "h.bin"
    subprocess.run([str(tools / "powerpc-eabi-as"), "-mgekko", "-mregnames",
                    "--defsym", "TABLE_BYTES=0", "-o", str(obj), str(src)], check=True)
    subprocess.run([str(tools / "powerpc-eabi-objcopy"), "-O", "binary", str(obj), str(binary)],
                   check=True)
    assert binary.read_bytes() == hook.hook_bytes(0, [])


# ------------------------------------------------------------------ shot math

def test_game_frames_freeze_and_slowmo():
    spec = {"start": 10, "end": 14, "freeze": [{"at": 12, "frames": 3}],
            "slowmo": [{"from": 13, "to": 14, "factor": 2}]}
    assert shots.game_frames(spec) == [10, 11, 12, 12, 12, 12, 13, 13, 14, 14]
    with pytest.raises(ValueError):
        shots.game_frames({"start": 10, "end": 14, "freeze": [{"at": 20, "frames": 3}]})


def test_orbit_circles_the_fighter_once_and_holds_follow_the_frames():
    rep = fake_replay(x=[20.0] * 600)
    spec = {"start": 100, "end": 160, "camera": "orbit", "target": {"port": 1},
            "freeze": [{"at": 130, "frames": 30}]}
    plan = shots.plan_shot(rep, spec)
    assert plan.count == 61 + 30 == len(plan.entries)
    holds = [bool(e[0] & hook.HOLD) for e in plan.entries]
    assert sum(holds) == 30 and holds[30:60] == [True] * 30 and not holds[60]
    yaws = [math.degrees(math.atan2(e[1][0] - e[2][0], e[1][2] - e[2][2])) % 360
            for e in plan.entries]
    assert abs(yaws[0]) < 1e-6 or abs(yaws[0] - 360) < 1e-6
    turned = sum(((b - a + 180) % 360) - 180 for a, b in zip(yaws, yaws[1:]))
    assert abs(turned - 360) < 1e-6 or abs(turned) < 1e-6   # a full circle ends where it began
    for flags, eye, target, fov, _roll in plan.entries:
        assert flags & hook.SET_CAMERA and abs(target[0] - 20.0) < 1e-6
        assert abs(math.dist(eye, target) - 42 * 1.1) < 1e-6         # Peach: size 1.1


def test_facing_yaw_mirrors_with_the_fighter():
    right = shots.plan_shot(fake_replay(facing=[1.0] * 600),
                            {"start": 50, "end": 50, "camera": "custom", "yaw_mode": "facing",
                             "keys": [{"t": 0, "yaw": 0, "pitch": 0, "dist": 10}],
                             "dist_units": "stage"})
    left = shots.plan_shot(fake_replay(facing=[-1.0] * 600),
                           {"start": 50, "end": 50, "camera": "custom", "yaw_mode": "facing",
                            "keys": [{"t": 0, "yaw": 0, "pitch": 0, "dist": 10}],
                            "dist_units": "stage"})
    assert right.entries[0][1][0] == pytest.approx(10.0)        # in front of a right-facer
    assert left.entries[0][1][0] == pytest.approx(-10.0)


def test_eye_is_kept_above_the_floor_over_the_stage():
    plan = shots.plan_shot(fake_replay(), {"start": 50, "end": 60, "camera": "custom",
                                           "keys": [{"t": 0, "pitch": -80, "dist": 40}]})
    assert all(e[1][1] >= shots.FLOOR_MARGIN for e in plan.entries)
    assert plan.stats["clamped"] == 11 and plan.warnings


def test_tracking_cuts_at_a_respawn_instead_of_panning():
    x = [-60.0] * 300 + [0.0] * 300
    plan = shots.plan_shot(fake_replay(x=x), {"start": 150, "end": 200, "camera": "custom",
                                              "keys": [{"t": 0, "dist": 30}]})
    targets = [e[2][0] for e in plan.entries]
    jump = 300 - 123 - 150
    assert targets[jump - 1] == pytest.approx(-60.0) and targets[jump] == pytest.approx(0.0)


def test_game_camera_shots_only_carry_holds():
    plan = shots.plan_shot(fake_replay(), {"start": 0, "end": 3, "camera": "game",
                                           "freeze": [{"at": 1, "frames": 2}]})
    assert [e[0] for e in plan.entries] == [0, hook.HOLD, hook.HOLD, 0, 0, 0]


def test_recordings_share_a_boot_unless_frames_overlap():
    rep = fake_replay(frames=2000)
    a = {"start": 100, "end": 200, "camera": "orbit", "freeze": [{"at": 150, "frames": 40}]}
    b = {"start": 300, "end": 350, "camera": "hero"}
    c = {"start": 320, "end": 400, "camera": "behind"}           # overlaps b
    recs, order = shots.plan_recordings(rep, [c, a, b])
    assert order == [1, 2, 0]
    assert [len(r.shots) for r in recs] == [2, 1]
    one = recs[0]
    assert one.first_slots == [100 + hook.SLOT_OFFSET, 300 + hook.SLOT_OFFSET + 40]   # b slides
    assert len(one.table) == one.first_slots[1] - one.table_first + 51
    assert recs[1].first_slots == [320 + hook.SLOT_OFFSET]


def test_runs_compacts_the_frame_map():
    frames = shots.game_frames({"start": 40, "end": 44, "slowmo": [{"from": 42, "to": 43}],
                                "freeze": [{"at": 44, "frames": 5}]})
    assert _runs(frames) == [[40, 41, 1], [42, 43, 2], [44, 44, 6]]


def test_output_size_by_scale_and_aspect():
    assert output_size({"height": None, "scale": 1, "widescreen": False}) == (640, 480)
    assert output_size({"height": None, "scale": 3, "widescreen": True}) == (1920, 1080)


# ------------------------------------------------------------------ dolphin side

def test_set_ini_replaces_adds_and_keeps(tmp_path):
    ini = tmp_path / "Dolphin.ini"
    ini.write_text("[Core]\nEmulationSpeed = 1.0\nOther = x\n[DSP]\nVolume = 100\n")
    dolphin.set_ini(ini, {("Core", "EmulationSpeed"): "0.0", ("DSP", "DumpAudio"): "False",
                          ("Movie", "DumpFrames"): "True"})
    text = ini.read_text()
    assert "EmulationSpeed = 0.0" in text and "Other = x" in text and "Volume = 100" in text
    assert "[DSP]\nVolume = 100\nDumpAudio = False" in text
    assert "[Movie]\nDumpFrames = True" in text


def test_dump_slots_count_empty_chunks(tmp_path):
    def chunk(cid, data):
        return cid + struct.pack("<I", len(data)) + data + (b"\0" if len(data) & 1 else b"")
    movi = chunk(b"00dc", b"abc") + chunk(b"00dc", b"") + chunk(b"01wb", b"zz") + chunk(b"00dc", b"x")
    avi = b"RIFF" + struct.pack("<I", 0) + b"AVI " + b"LIST" + struct.pack("<I", 0) + b"movi" + movi
    path = tmp_path / "framedump0.avi"
    path.write_bytes(avi[:-3])                       # last frame still being written
    slots = dolphin.DumpSlots(path)
    assert slots.read() == 2 and slots.empty == [1]
    path.write_bytes(avi)
    assert slots.read() == 3


def test_codes_file_hides_hud_and_names(tmp_path):
    kit = dolphin.Kit(tmp_path)
    kit.write_codes(["C202A74C 00000001", "60000000 00000000"], hud=False, widescreen=True,
                    music=False)
    text = (tmp_path / "User" / "GameSettings" / "GALE01r2.ini").read_text()
    enabled = text.split("[Gecko_Enabled]")[1].split("[Gecko_Disabled]")[0]
    for name in (dolphin.WIDESCREEN, dolphin.NO_MUSIC, dolphin.HIDE_HUD, dolphin.CINE_CODE,
                 dolphin.NO_HUD_CAMERA[0]):
        assert name in enabled
    assert dolphin.SHOW_NAMES in text.split("[Gecko_Disabled]")[1]
    assert "042F39AC 38000000" in text


# ------------------------------------------------------------------ replay helpers

def test_moments_need_the_fighter_alone_and_no_respawn():
    state = [14] * 100 + [264] * 80 + [14] * 100 + [264] * 80 + [14] * 240
    x = [0.0] * 600
    for i in range(330, 600):
        x[i] = 50.0                                   # warp in the middle of the 2nd taunt
    rep = fake_replay(state=state, x=x, others=[(200.0, 0.0)])
    found = replays.find_moments(rep, 1, "taunt", min_frames=20)
    assert found == [(100 - 123, 179 - 123), (280 - 123, 329 - 123), (330 - 123, 359 - 123)]
    near = fake_replay(state=state, others=[(10.0, 0.0)])
    assert replays.find_moments(near, 1, "taunt") == []
    assert replays.segment(rep, rep.fighters[1], 0) == (-123, 329 - 123)


def test_with_costume_patches_the_game_start_byte(tmp_path):
    payload_sizes = bytes([0x35, 7, 0x36, 0x01, 0xA0, 0x37, 0x00, 0x40])
    game_start = bytearray(0x1A1)
    game_start[0] = 0x36
    data = b"{U\x03raw[$U#l" + struct.pack(">I", 8 + len(game_start)) + payload_sizes + bytes(game_start)
    src = tmp_path / "Game.slp"
    src.write_bytes(data)
    out = replays.with_costume(src, 2, 3, tmp_path / "out")
    patched = out.read_bytes()
    start = data.index(b"raw[$U#l") + 12 + 1 + 7
    assert patched[start + 0x68 + 0x24] == 3
    assert sum(a != b for a, b in zip(patched, data)) == 1
