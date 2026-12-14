"""The seek bar of a plain Watch (tracker/replays/seek.py).

The playback Dolphin reports where it is with ``--cout`` status lines and
jumps when its comm file gets a new commandId and startFrame. No Dolphin
runs here: its lines are fed by hand, and the launch is a short Python child
that prints them.
"""
import json
import os
import sys
import time

import pytest
from flask import Flask

import tracker.routes.nucleome as bp_module
import tracker.routes.watch  # noqa: F401 - registers the watch routes
from core import jobs
from core import state as core_state
from tracker.replays import dolphin_config, playback, recording, seek, watch_mods


@pytest.fixture(autouse=True)
def job_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_root_override", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_jobs", {})
    monkeypatch.setattr(core_state, "get_socketio", lambda: None)
    monkeypatch.setattr(seek, "_sessions", {})
    return tmp_path / "jobs"


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _session(tmp_path, last=1077, clock=None):
    comm = tmp_path / "comm.json"
    s = seek.Session("watch-1", "g.slp", str(comm), clock=clock or _Clock(),
                     read_last=lambda path: last)
    s.start()
    return s, comm


def _comm(path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# what Dolphin prints, and the comm file it reads
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("line,expected", [
    ("[CURRENT_FRAME] 512\n", ("CURRENT_FRAME", 512)),
    ("[CURRENT_FRAME] -123\r\n", ("CURRENT_FRAME", -123)),
    ("[PLAYBACK_START_FRAME] 900", ("PLAYBACK_START_FRAME", 900)),
    ("[GAME_END_FRAME] 8000", ("GAME_END_FRAME", 8000)),
    ("[PLAYBACK_END_FRAME] 2147483647", None),   # not one the bar uses
    ("[FILE_PATH] C:\\slp\\g.slp", None),
    ("[LRAS]", None),
    ("Loading savestate", None),
    ("", None),
])
def test_status_lines(line, expected):
    assert seek.parse_status(line) == expected


def test_the_first_comm_file_plays_the_whole_replay(tmp_path):
    _s, comm = _session(tmp_path)
    body = _comm(comm)
    assert body["mode"] == "normal" and body["replay"] == "g.slp"
    assert body["startFrame"] == -123 and body["commandId"]
    assert body["isRealTimeMode"] is False


def test_every_write_is_a_new_command_dolphin_notices_within_the_same_second(tmp_path):
    """Dolphin re-reads the file only when its modification time changes,
    possibly to the second, and reloads only on a new commandId."""
    path = str(tmp_path / "comm.json")
    first = seek.write_comm(path, "g.slp")
    first_id = _comm(tmp_path / "comm.json")["commandId"]
    second = seek.write_comm(path, "g.slp", 600, after=first)
    third = seek.write_comm(path, "g.slp", 700, after=second)
    assert first < second < third
    assert int(os.path.getmtime(path)) == third
    body = _comm(tmp_path / "comm.json")
    assert body["startFrame"] == 700 and body["commandId"] != first_id
    assert os.listdir(tmp_path) == ["comm.json"]   # nothing half-written left


# ---------------------------------------------------------------------------
# position
# ---------------------------------------------------------------------------

def test_position_follows_dolphins_frames(tmp_path):
    s, _comm_path = _session(tmp_path)
    assert s.snapshot() == {"first": -123, "last": 1077, "frame": None,
                            "seeking": False, "live": False}
    for line in ("[FILE_PATH] g.slp", "[PLAYBACK_START_FRAME] -123",
                 "[GAME_END_FRAME] 1080", "[CURRENT_FRAME] -123", "[CURRENT_FRAME] 40"):
        s.feed(line)
    # Dolphin's own count of the replay wins over the metadata's
    assert s.snapshot() == {"first": -123, "last": 1080, "frame": 40,
                            "seeking": False, "live": True}


def test_the_replays_length_is_read_once(tmp_path):
    reads = []
    s = seek.Session("watch-1", "g.slp", str(tmp_path / "c.json"),
                     read_last=lambda path: reads.append(path) or None)
    s.start()
    assert s.snapshot()["last"] is None
    s.snapshot()
    assert reads == ["g.slp"]


# ---------------------------------------------------------------------------
# seeking
# ---------------------------------------------------------------------------

def test_a_seek_rewrites_the_comm_file_at_the_frame(tmp_path):
    s, comm = _session(tmp_path)
    before = _comm(comm)["commandId"]
    assert s.seek(600) == 600
    body = _comm(comm)
    assert body["mode"] == "normal" and body["replay"] == "g.slp"
    assert body["startFrame"] == 600 and body["commandId"] != before
    assert s.snapshot()["frame"] == 600 and s.snapshot()["seeking"] is True


@pytest.mark.parametrize("asked,landed", [(-999, -123), (5000, 1077), ("300", 300)])
def test_a_seek_stays_inside_the_replay(tmp_path, asked, landed):
    s, comm = _session(tmp_path)
    assert s.seek(asked) == landed
    assert _comm(comm)["startFrame"] == landed


def test_the_bar_holds_the_target_until_dolphin_plays_it(tmp_path):
    s, _comm_path = _session(tmp_path)
    s.feed("[CURRENT_FRAME] 900")
    s.seek(200)
    # the game before the seek is still playing its last frames
    s.feed("[CURRENT_FRAME] 901")
    assert s.snapshot()["frame"] == 200 and s.snapshot()["seeking"]
    # Dolphin loads the replay again for the seek, then fast-forwards to it
    s.feed("[PLAYBACK_START_FRAME] 200")
    s.feed("[CURRENT_FRAME] 150")
    assert s.snapshot()["frame"] == 200 and s.snapshot()["seeking"]
    s.feed("[CURRENT_FRAME] 200")
    assert s.snapshot()["frame"] == 200 and not s.snapshot()["seeking"]
    s.feed("[CURRENT_FRAME] 230")
    assert s.snapshot()["frame"] == 230


def test_a_second_seek_replaces_the_first(tmp_path):
    s, comm = _session(tmp_path)
    s.seek(200)
    s.seek(700)
    assert _comm(comm)["startFrame"] == 700
    s.feed("[PLAYBACK_START_FRAME] 200")     # the first one, already loading
    s.feed("[CURRENT_FRAME] 200")
    assert s.snapshot()["frame"] == 700 and s.snapshot()["seeking"]
    s.feed("[PLAYBACK_START_FRAME] 700")
    s.feed("[CURRENT_FRAME] 700")
    assert s.snapshot() == {"first": -123, "last": 1077, "frame": 700,
                            "seeking": False, "live": True}


def test_a_seek_dolphin_never_takes_is_dropped(tmp_path):
    clock = _Clock()
    s, _comm_path = _session(tmp_path, clock=clock)
    s.feed("[CURRENT_FRAME] 900")
    s.seek(200)
    clock.now += seek.CONFIRM_TIMEOUT_S - 1
    assert s.snapshot()["seeking"]
    clock.now += 2
    snap = s.snapshot()
    assert not snap["seeking"] and snap["frame"] == 900
    s.feed("[CURRENT_FRAME] 901")
    assert s.snapshot()["frame"] == 901


def test_a_seek_dolphin_took_gets_time_to_fast_forward(tmp_path):
    clock = _Clock()
    s, _comm_path = _session(tmp_path, clock=clock)
    s.seek(1000)
    s.feed("[PLAYBACK_START_FRAME] 1000")
    clock.now += seek.CONFIRM_TIMEOUT_S + 30
    assert s.snapshot()["seeking"]
    clock.now += seek.ARRIVE_TIMEOUT_S
    assert not s.snapshot()["seeking"]


def test_an_ended_watch_writes_no_more(tmp_path):
    s, comm = _session(tmp_path)
    before = comm.read_bytes()
    s.close()
    assert s.seek(300) is None
    assert comm.read_bytes() == before


# ---------------------------------------------------------------------------
# the launch: --cout, and stdout read into the session
# ---------------------------------------------------------------------------

def test_a_seekable_launch_asks_for_status_lines_and_reads_them(monkeypatch):
    launched = {}
    real_popen = playback.subprocess.Popen
    script = ("import sys, time\n"
              "print('[PLAYBACK_START_FRAME] -123', flush=True)\n"
              "for f in range(-123, -100): print('[CURRENT_FRAME] %d' % f, flush=True)\n"
              "time.sleep(30)\n")

    def popen(args, **kwargs):
        launched.update(args=args, stdout=kwargs.get("stdout"))
        return real_popen([sys.executable, "-c", script], stdout=kwargs.get("stdout"),
                          stderr=kwargs.get("stderr"))

    monkeypatch.setattr(playback.subprocess, "Popen", popen)
    monkeypatch.setattr(playback, "_track", lambda *a, **kw: None)
    monkeypatch.setattr(playback, "_early_exit", lambda proc: None)
    lines = []
    proc = playback._launch_playback("dolphin.exe", "comm.json", "game.iso",
                                     on_status=lines.append)
    try:
        assert launched["args"] == ["dolphin.exe", "-i", "comm.json", "--cout",
                                    "-b", "-e", "game.iso"]
        assert launched["stdout"] == playback.subprocess.PIPE
        deadline = time.time() + 20
        while len(lines) < 24 and time.time() < deadline:
            time.sleep(0.05)
        assert [seek.parse_status(x) for x in lines][-1] == ("CURRENT_FRAME", -101)
    finally:
        proc.kill()
        proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def test_other_launches_are_unchanged(monkeypatch):
    launched = {}

    class _Proc:
        stderr = None

    def popen(args, **kwargs):
        launched.update(args=args, stdout=kwargs.get("stdout"))
        return _Proc()

    monkeypatch.setattr(playback.subprocess, "Popen", popen)
    monkeypatch.setattr(playback, "_track", lambda *a, **kw: None)
    monkeypatch.setattr(playback, "_drain_stderr", lambda proc: ())
    monkeypatch.setattr(playback, "_early_exit", lambda proc: None)
    playback._launch_playback("dolphin.exe", "comm.json", "game.iso")
    assert launched == {"args": ["dolphin.exe", "-i", "comm.json", "-b", "-e", "game.iso"],
                        "stdout": playback.subprocess.DEVNULL}


# ---------------------------------------------------------------------------
# the watch job: which watches seek
# ---------------------------------------------------------------------------

class _Played:
    pid = 4343
    stderr_tail = ()

    def __init__(self, during=None):
        self.during = during

    def poll(self):
        return 0

    def wait(self, timeout=None):
        if self.during:
            self.during()
        return 0


@pytest.fixture
def watch(tmp_path, monkeypatch):
    """_run_job with no Dolphin: the launch records what it was given and
    plays the watch out while the job waits on it."""
    user = tmp_path / "User"
    (user / "Config").mkdir(parents=True)
    for _mod in (dolphin_config, playback, recording, watch_mods):
        monkeypatch.setattr(_mod, "_playback_user_dir", lambda: str(user))
    for _mod in (watch_mods, dolphin_config):
        monkeypatch.setattr(_mod, "playback_dolphin_path", lambda: "dolphin.exe")
        monkeypatch.setattr(_mod, "_force_render_window", lambda: None)
    monkeypatch.setattr(watch_mods, "_ensure_video_backend", lambda: None)
    for _mod in (playback, watch_mods, dolphin_config):
        monkeypatch.setattr(_mod, "_clear_old_dumps", lambda: None)
    monkeypatch.setattr(watch_mods, "parse_slp", lambda path: {"last_frame": 1077})
    monkeypatch.setattr(seek, "_replay_last_frame", lambda path: 1077)
    monkeypatch.setattr(watch_mods, "_await_game_end", lambda *a, **kw: "done")
    monkeypatch.setattr(watch_mods, "_stop_proc", lambda proc: None)
    monkeypatch.setattr(watch_mods, "_collect_recording", lambda *a, **kw: "out/g.mp4")
    monkeypatch.setattr(watch_mods.time, "sleep", lambda s: None)
    seen = {}

    def fake_launch(dolphin, comm, iso, job=None, on_status=None):
        with open(comm, encoding="utf-8") as f:
            seen["comm"] = json.load(f)
        seen.update(comm_path=comm, on_status=on_status, job_id=job.id,
                    seekable=job.extra.get("seekable", False))

        def during():
            if on_status:
                on_status("[PLAYBACK_START_FRAME] -123\n")
                on_status("[CURRENT_FRAME] 300\n")
            seen["position"] = seek.position(job.id)
            seen["sought"] = seek.seek(job.id, 600)
        return _Played(during)

    monkeypatch.setattr(watch_mods, "_launch_playback", fake_launch)
    return seen


def _run(**kwargs):
    return jobs.run_inline(watch_mods.WATCH_KIND, lambda job: watch_mods._run_job(
        job, "g.slp", "vanilla.iso", [], **kwargs))


def test_a_plain_watch_seeks(watch):
    done = _run()
    assert done["status"] == "done", done.get("error")
    assert watch["seekable"] is True and watch["on_status"] is not None
    assert watch["comm"]["mode"] == "normal" and watch["comm"]["startFrame"] == -123
    assert watch["position"] == {"first": -123, "last": 1077, "frame": 300,
                                 "seeking": False, "live": True}
    assert watch["sought"] == 600
    # the watch is over: no seek bar, and its comm file is gone
    assert seek.position(watch["job_id"]) is None
    assert seek.seek(watch["job_id"], 100) is None
    assert not os.path.exists(watch["comm_path"])


@pytest.mark.parametrize("kwargs", [{"record": True}, {"clip": (100, 400)}])
def test_recordings_and_clips_do_not_seek(watch, kwargs):
    done = _run(**kwargs)
    assert done["status"] == "done", done.get("error")
    assert watch["on_status"] is None and watch["seekable"] is False
    assert watch["position"] is None and watch["sought"] is None


# ---------------------------------------------------------------------------
# the routes
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    app = Flask(__name__)
    app.register_blueprint(bp_module.nucleome_bp)
    return app.test_client()


def test_routes_answer_only_the_watch_they_name(client, tmp_path):
    s, comm = _session(tmp_path)
    seek._sessions["watch-1"] = s
    assert client.get("/api/nucleome/watch-mods/position?job_id=an-older-watch").status_code == 404
    assert client.get("/api/nucleome/watch-mods/position").status_code == 404
    r = client.get("/api/nucleome/watch-mods/position?job_id=watch-1")
    assert r.status_code == 200 and r.get_json()["last"] == 1077

    assert client.post("/api/nucleome/watch-mods/seek",
                       json={"job_id": "watch-1"}).status_code == 400
    assert client.post("/api/nucleome/watch-mods/seek",
                       json={"job_id": "watch-1", "frame": "soon"}).status_code == 400
    r = client.post("/api/nucleome/watch-mods/seek",
                    json={"job_id": "an-older-watch", "frame": 300})
    assert r.status_code == 404 and _comm(comm)["startFrame"] == -123
    r = client.post("/api/nucleome/watch-mods/seek", json={"job_id": "watch-1", "frame": 99999})
    assert r.status_code == 200 and r.get_json() == {"frame": 1077}
    assert _comm(comm)["startFrame"] == 1077
    r = client.get("/api/nucleome/watch-mods/position?job_id=watch-1")
    assert r.get_json()["seeking"] is True and r.get_json()["frame"] == 1077
