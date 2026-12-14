"""A clip's camera: the settings, the Gecko hook built from them, and the
playback Dolphin's GameSettings override that carries it while recording.

The hook's mechanism (what it reframes and its clock) was measured on a real
replay in the playback Dolphin, 2026-12-03 (camera.py)."""
import math
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from core import jobs
from core import state as core_state
from tracker.replays import dolphin_config
from tracker.video.combo_video import assemble, camera

REPO = Path(__file__).resolve().parents[2]


def test_settings_clamp_hold_a_fixed_framing_and_drop_the_game_camera():
    fixed = camera.camera_settings({"mode": "fixed", "start": {"zoom": 0.1, "yaw": 200, "lift": "high"},
                                    "end": {"zoom": 2.0}})
    assert fixed["start"] == {"zoom": 0.3, "yaw": 80.0, "pan_x": 0.0, "pan_y": 0.0, "lift": 0.0}
    assert fixed["end"] == fixed["start"]                     # a fixed camera holds
    move = camera.camera_settings({"mode": "move", "start": {}, "end": {"zoom": 0.5, "yaw": -30}})
    assert move["end"]["zoom"] == 0.5 and move["start"]["zoom"] == 1.0
    for game in ([], None, {"mode": "orbit"}, {"mode": "fixed"}, {"mode": "move", "start": {}, "end": {}}):
        assert camera.camera_settings(game) is None             # the game's own camera


def test_the_code_reframes_exactly_the_clips_frames_on_the_hook_clock():
    settings = camera.camera_settings({"mode": "move", "start": {"zoom": 1.0, "yaw": -30},
                                       "end": {"zoom": 0.5, "yaw": 35, "lift": 25, "pan_y": 6}})
    lines = camera.gecko_code(settings, 280, 520)
    assert lines[0] == f"C202A74C {len(lines) - 1:08X}"
    code = bytes.fromhex("".join(line.replace(" ", "") for line in lines[1:]))
    assert code[-4:] == bytes(4)                               # where the handler branches back
    assert code[:0x14] == camera.HOOK[:0x14]
    enabled, *floats = struct.unpack(">I12f", code[0x14:0x14 + 52])
    assert enabled == 1
    # clock = dump slot + 2 (measured) = Slippi frame + 123, since slot k
    # shows frame k - 121: the hook reframes exactly the clip's cut
    assert floats[:2] == [280 + 123, 520 + 123]
    assert camera.CLOCK_OFFSET == assemble.SLOT_OFFSET + 2
    assert floats[2:4] == [1.0, 0.5]                           # zoom, start and end
    assert floats[6:8] == [0.0, 6.0]                           # pan y
    assert [round(f, 5) for f in floats[8:10]] == [round(math.radians(-30), 5), round(math.radians(35), 5)]
    assert floats[10:12] == [0.0, 25.0]                        # lift
    assert camera.ease(0) == 0 and camera.ease(0.5) == 0.5 and camera.ease(1) == 1


def test_the_hook_matches_its_source(tmp_path):
    """camera.py carries the assembled hook; rebuild it from the source when
    devkitPPC is installed."""
    as_ = shutil.which("powerpc-eabi-as") or "C:/devkitPro/devkitPPC/bin/powerpc-eabi-as.exe"
    objcopy = as_.replace("-as", "-objcopy")
    if not Path(as_).exists() and not shutil.which("powerpc-eabi-as"):
        pytest.skip("devkitPPC is not installed")
    src = REPO / "tools" / "combo_video" / "camera_hook.s"
    subprocess.run([as_, "-mgekko", "-mregnames", "-o", str(tmp_path / "hook.o"), str(src)], check=True)
    subprocess.run([objcopy, "-O", "binary", str(tmp_path / "hook.o"), str(tmp_path / "hook.bin")], check=True)
    assert (tmp_path / "hook.bin").read_bytes() == camera.HOOK


@pytest.fixture
def user(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_root_override", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_jobs", {})
    monkeypatch.setattr(core_state, "get_socketio", lambda: None)
    user = tmp_path / "User"
    (user / "GameSettings").mkdir(parents=True)
    monkeypatch.setattr(dolphin_config, "_playback_user_dir", lambda: str(user))
    return user


def test_recording_carries_the_hook_and_puts_the_users_own_override_back(user):
    mine = user / "GameSettings" / "GALE01r2.ini"
    mine.write_text("[Gecko_Enabled]\n$Optional: Hide HUD\n", encoding="utf-8")
    settings = camera.camera_settings({"mode": "fixed", "start": {"zoom": 0.55}})
    job = jobs.Job(assemble.CLIP_KIND)
    with assemble._camera_code(job, {camera.GECKO_NAME: camera.gecko_code(settings, 280, 520)}):
        text = mine.read_text(encoding="utf-8")
        assert "[Gecko]\n$SSBM Nucleus: Combo Video camera\nC202A74C " in text
        assert text.count(camera.GECKO_NAME) == 2              # defined, then enabled
        assert job.owned["camera_code"]["gs_dir"] == str(user / "GameSettings")
    assert mine.read_text(encoding="utf-8") == "[Gecko_Enabled]\n$Optional: Hide HUD\n"
    assert not (user / "GameSettings" / "GALE01.ini").exists()
    assert job.owned == {}
    # the game's own camera writes nothing
    with assemble._camera_code(job, None):
        assert mine.read_text(encoding="utf-8").startswith("[Gecko_Enabled]")


def test_a_render_nucleus_died_in_takes_its_hook_back_out(user):
    settings = camera.camera_settings({"mode": "fixed", "start": {"zoom": 0.55}})
    job = jobs.Job(assemble.CLIP_KIND)
    ctx = assemble._camera_code(job, {camera.GECKO_NAME: camera.gecko_code(settings, 0, 10)})
    ctx.__enter__()                                            # recording ... and Nucleus dies
    owned = job.owned["camera_code"]
    assert (user / "GameSettings" / "GALE01r2.ini").exists()
    assemble._clean_render("camera_code", owned)               # the next start's recovery
    assert not (user / "GameSettings" / "GALE01r2.ini").exists()
