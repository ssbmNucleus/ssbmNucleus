"""The playback Dolphin's frame dump, as the Combo Video recorder reads it.

A real dump (12-03, the owner's first "Render this clip") had 925 frame slots
but only 686 frames: with VSync on and emulation unthrottled, Dolphin presented
fewer frames than it emulated, and ffmpeg's AVI muxer wrote a zero-size chunk
for each one it skipped. The cut counted decoded frames, came up short and
failed "Dolphin dump is missing frames". These fakes are shaped like that
dump: an AVI whose slots are video chunks, some of them empty."""
import struct
import threading
import time

import pytest

from core import jobs
from core import state as core_state
from tracker.replays import dolphin_config, playback
from tracker.video.combo_video import assemble


def _chunk(cid, payload):
    return cid + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) & 1 else b"")


def _header():
    """RIFF/AVI, an hdrl list, then an open movi list, as Dolphin starts a dump
    (the list sizes are placeholders until the file is finished)."""
    avih = _chunk(b"avih", struct.pack("<14I", 16666, 0, 0, 0, 0, 0, 1, 0, 640, 528, 0, 0, 0, 0))
    hdrl = b"LIST" + struct.pack("<I", 4 + len(avih)) + b"hdrl" + avih
    return b"RIFF" + struct.pack("<I", 0) + b"AVI " + hdrl + _chunk(b"JUNK", b"\0" * 6) \
        + b"LIST" + struct.pack("<I", 0) + b"movi"


def _slots(present):
    """Video chunks for each slot: a frame when ``present``, else empty."""
    return b"".join(_chunk(b"00dc", b"frame%04d" % i if keep else b"") for i, keep in enumerate(present))


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_root_override", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_jobs", {})
    monkeypatch.setattr(core_state, "get_socketio", lambda: None)


def test_slots_count_the_empty_chunks_and_read_a_growing_file(tmp_path):
    path = tmp_path / "framedump0.avi"
    present = [True, False, False] + [i % 4 != 1 for i in range(97)]   # like the real dumps
    data = _header() + _slots(present)
    path.write_bytes(data[:len(_header()) + 37])      # a frame half written
    slots = assemble._DumpSlots(str(path))
    assert slots.read() == 3                           # a frame and two empty slots so far
    path.write_bytes(data + _chunk(b"idx1", b"\0" * 16))
    assert slots.read() == 100
    assert slots.empty[:4] == [1, 2, 4, 8] and len(slots.empty) == present.count(False)
    assert slots.read() == 100                         # nothing new, nothing counted twice


def test_the_cut_goes_by_slot_and_refuses_a_dump_that_ends_early(tmp_path, monkeypatch):
    path = tmp_path / "framedump0.avi"
    present = [True, False, False] + [i % 4 != 1 for i in range(200)]
    path.write_bytes(_header() + _slots(present))
    calls = []

    def ffmpeg(cmd, timeout=None):
        calls.append(cmd)
        out = tmp_path / "clips" / "x.part.mp4"
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(b"mp4")
        return type("R", (), {"returncode": 0, "stderr": b"", "stdout": b"frame=71\nprogress=end\n"})()

    monkeypatch.setattr(assemble, "_run_ffmpeg", ffmpeg)
    monkeypatch.setattr(assemble, "_ffmpeg", lambda: "ffmpeg")
    entry = {"name": "Falco vs Captain Falcon", "start_frame": -72, "end_frame": -2}   # slots 50..120
    filled = assemble._cut_clip(str(path), entry, tmp_path / "clips" / "x.mp4")
    vf = calls[0][calls[0].index("-vf") + 1]
    # one frame per slot BEFORE the trim: an empty slot repeats the frame before it
    assert vf.startswith("fps=60:start_time=0,trim=start_frame=50:end_frame=121,")
    assert filled == sum(1 for slot in range(50, 121) if not present[slot])
    with pytest.raises(RuntimeError, match="stopped at slot 202, before the end"):
        assemble._cut_clip(str(path), {**entry, "end_frame": 200}, tmp_path / "clips" / "y.mp4")


class _SlowDolphin:
    """A playback Dolphin on a loaded PC: its frame dump grows a few slots at a
    time with frames skipped, while its audio dump (the old stop signal) runs
    far ahead. Stops writing when terminated."""

    def __init__(self, user, audio_ahead):
        self.user, self.audio_ahead = user, audio_ahead
        self.stopped = threading.Event()
        self.written = 0
        self.returncode = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        frames = self.user / "Dump" / "Frames" / "framedump0.avi"
        audio = self.user / "Dump" / "Audio" / "dspdump.wav"
        time.sleep(0.05)                                   # boot
        with open(frames, "wb") as f:
            f.write(_header())
            while not self.stopped.is_set():
                f.write(_slots([self.written % 3 != 1 for _ in range(1)]))
                f.flush()
                self.written += 1
                with open(audio, "ab") as a:
                    a.truncate((self.written + self.audio_ahead) * 128000 // 60)
                time.sleep(0.002)

    def poll(self):
        return self.returncode

    def terminate(self):
        self.stopped.set()
        self.returncode = 1

    def wait(self, timeout=None):
        return self.returncode

    kill = terminate


def test_a_slow_run_records_until_the_dump_holds_the_last_frame(tmp_path, monkeypatch):
    user = tmp_path / "User"
    (user / "Dump" / "Frames").mkdir(parents=True)
    (user / "Dump" / "Audio").mkdir(parents=True)
    monkeypatch.setattr(dolphin_config, "_playback_user_dir", lambda: str(user))
    monkeypatch.setattr(dolphin_config, "playback_dolphin_path", lambda: "Slippi Dolphin.exe")
    monkeypatch.setattr(playback, "_identity", lambda proc, exe: None)
    monkeypatch.setattr(assemble, "RECORD_POLL_S", 0.01)
    monkeypatch.setattr(assemble.time, "sleep", lambda s: threading.Event().wait(min(s, 0.01)))
    fake = {}
    monkeypatch.setattr(assemble.subprocess, "Popen",
                        lambda cmd, **k: fake.setdefault("proc", _SlowDolphin(user, audio_ahead=600)))

    job = jobs.Job(assemble.CLIP_KIND)
    dump = assemble._record_game(job, "game.slp", 60, "vanilla.iso", span=(0.0, 1.0))
    need = assemble.dump_slot(60) + 1 + assemble.RECORD_MARGIN_FRAMES
    slots = assemble._DumpSlots(dump)
    assert slots.read() >= need                # every needed frame is in the file
    assert slots.empty                         # though Dolphin skipped some
    assert job.fraction == 1.0 and job.extra["game_progress"] == 1.0
    assert fake["proc"].stopped.is_set()       # then the recorder stopped it


def test_recording_turns_vsync_off_mutes_and_puts_both_back(tmp_path, monkeypatch):
    user = tmp_path / "User"
    (user / "Config").mkdir(parents=True)
    dol, gfx = user / "Config" / "Dolphin.ini", user / "Config" / "GFX.ini"
    dol.write_text("[DSP]\nVolume = 35\n[Core]\nEmulationSpeed = 1.00000000\n")
    gfx.write_text("[Hardware]\nVSync = True\n[Settings]\nInternalResolutionFrameDumps = False\n")
    for _mod in (dolphin_config, playback):
        monkeypatch.setattr(_mod, "_playback_user_dir", lambda: str(user))
    read = dolphin_config._read_ini_key
    job = jobs.Job(assemble.CLIP_KIND)
    with assemble._RecorderSettings(job):
        assert read(str(gfx), "Hardware", "VSync") == "False"
        assert read(str(gfx), "Settings", "InternalResolutionFrameDumps") == "True"
        assert read(str(dol), "DSP", "Volume") == "0"
        assert read(str(dol), "Core", "EmulationSpeed") == "0.0"
    assert read(str(gfx), "Hardware", "VSync") == "True"
    assert read(str(gfx), "Settings", "InternalResolutionFrameDumps") == "False"
    assert read(str(dol), "DSP", "Volume") == "35"
    assert read(str(dol), "Core", "EmulationSpeed") == "1.00000000"
    # a record from before these keys existed restores what it names
    prior = {"dolphin_ini": str(dol), "gfx_ini": str(gfx), "speed": "0.75", "efb": None, "aspect": None}
    assemble._restore_recorder(prior)
    assert read(str(dol), "Core", "EmulationSpeed") == "0.75"
    assert read(str(gfx), "Hardware", "VSync") == "True"


@pytest.mark.slow
def test_a_real_dump_with_skipped_frames_cuts_to_the_exact_slots(tmp_path):
    """ffmpeg writes the dump the way Dolphin's does (mpeg4 in AVI, frames
    dropped with their timestamps kept, so the muxer writes empty chunks).
    Each frame shows its slot number in binary as 8 bars, so the cut shows
    which slot each of its frames came from."""
    import subprocess
    from core.media_tools import get_ffmpeg
    ffmpeg = get_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg is not installed")
    src, dump = tmp_path / "src.avi", tmp_path / "framedump0.avi"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=black:s=64x48:r=60:d=4,geq=lum='if(bitand(N,pow(2,floor(X/8))),235,16)'"
                    ":cb=128:cr=128", "-c:v", "mpeg4",
                    "-q:v", "1", "-g", "1", str(src)], check=True)
    # skip like the real dump: every other frame in a stretch, and two at the start
    drop = "gt(between(n,1,2)+between(n,100,180)*mod(n,2),0)"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(src), "-c", "copy",
                    "-bsf:v", f"noise=drop='{drop}'", str(dump)], check=True)
    slots = assemble._DumpSlots(str(dump))
    assert slots.read() == 240 and len(slots.empty) == 2 + 40

    entry = {"name": "clip", "start_frame": 90 - assemble.DUMP_FIRST,
             "end_frame": 199 - assemble.DUMP_FIRST}                           # slots 90..199

    def slots_shown(path):
        bars = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-vf", "scale=8:1:flags=area",
                               "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        return [sum(1 << bit for bit in range(8) if bars[i + bit] > 128) for i in range(0, len(bars), 8)]

    assert slots_shown(src)[:5] == [0, 1, 2, 3, 4]
    assert assemble._cut_clip(str(dump), entry, tmp_path / "clip.mp4") == 40
    shown = slots_shown(tmp_path / "clip.mp4")
    # each frame is its own slot, or for a skipped slot the one before it
    expected = [slot if slot not in slots.empty else slot - 1 for slot in range(90, 200)]
    assert shown == expected

