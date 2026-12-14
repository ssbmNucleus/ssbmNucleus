"""A Combo Video final render is a ``combo_video_render`` job (core/jobs.py).
What it changes in the playback Dolphin (dump flags, unthrottled speed, EFB
scale, aspect) and the throwaway cosmetic ISO and project it builds are owned by
the job, so they are put back or removed when it ends, or at the next start when
Nucleus died with it running."""
import json

import pytest

from core import jobs
from core import state as core_state
from tracker.replays import dolphin_config, playback, recording, watch_mods
from tracker.video.combo_video import assemble


@pytest.fixture(autouse=True)
def job_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_root_override", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_jobs", {})
    monkeypatch.setattr(core_state, "get_socketio", lambda: None)
    return tmp_path / "jobs"


@pytest.fixture
def user(tmp_path, monkeypatch):
    user = tmp_path / "User"
    (user / "Config").mkdir(parents=True)
    for _mod in (dolphin_config, playback, recording):
        monkeypatch.setattr(_mod, "_playback_user_dir", lambda: str(user))
    return user


def _die(job_dir, job):
    """Rewrite the job's record as one a dead process left running."""
    path = job_dir / f"{job.id}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record.update(status="running", owner={"pid": 999999999, "created": 1.0})
    path.write_text(json.dumps(record), encoding="utf-8")


def test_recovery_puts_back_what_a_dead_render_changed(job_dir, user, tmp_path):
    dol = str(user / "Config" / "Dolphin.ini")
    gfx = str(user / "Config" / "GFX.ini")
    dolphin_config._set_ini_keys(dol, {assemble.SPEED_KEY: "0.75"})
    dolphin_config._set_ini_keys(gfx, {dolphin_config._ASPECT_KEY: "3"})
    iso = tmp_path / "artifacts" / "build.iso"
    iso.parent.mkdir()
    iso.write_bytes(b"iso")
    project = tmp_path / "projects" / "combo-video-1234abcd"
    project.mkdir(parents=True)

    # a render sets the recorder up, then Nucleus dies mid-recording
    job = jobs.Job(assemble.RENDER_KIND)
    job.own("project", str(project))
    job.own("iso", str(iso))
    assemble._RecorderSettings(job).__enter__()
    assert dolphin_config._read_ini_key(dol, "Core", "EmulationSpeed") == "0.0"
    assert dolphin_config._read_ini_key(dol, "Movie", "DumpFrames") == "True"
    assert dolphin_config._read_ini_key(gfx, "Settings", "EFBScale") == "2"
    _die(job_dir, job)

    recovered = jobs.recover_interrupted()
    assert [r["id"] for r in recovered] == [job.id]
    assert dolphin_config._read_ini_key(dol, "Core", "EmulationSpeed") == "0.75"
    assert dolphin_config._read_ini_key(dol, "Movie", "DumpFrames") == "False"
    assert dolphin_config._read_ini_key(dol, "DSP", "DumpAudio") == "False"
    assert dolphin_config._read_ini_key(gfx, "Settings", "EFBScale") == "0"
    assert dolphin_config._read_ini_key(gfx, "Settings", "AspectRatio") == "3"
    assert not iso.exists() and not project.exists()
    record = jobs.get(job.id)
    assert record["status"] == "interrupted" and record["owned"] == {}
    assert record["notes"] == ["The playback Dolphin's recording settings were put back."]


def test_a_finished_recorder_releases_what_it_put_back(user):
    dol = str(user / "Config" / "Dolphin.ini")
    job = jobs.Job(assemble.RENDER_KIND)
    with assemble._RecorderSettings(job):
        assert "recorder" in job.owned
    assert job.owned == {}
    assert dolphin_config._read_ini_key(dol, "Core", "EmulationSpeed") == "1.0"
    assert dolphin_config._read_ini_key(dol, "Movie", "DumpFrames") == "False"


class _Worker:
    """The build worker: answers the REST calls _build_union_iso makes."""

    def __init__(self, project_dir, iso):
        self.project_dir, self.iso, self.calls = project_dir, iso, []

    def start(self):
        pass

    def stop(self):
        pass

    def api(self, method, route, body=None, timeout=300):
        self.calls.append((route, body))
        if route == "/api/mex/project/create":
            return {"projectPath": str(self.project_dir / "project.mexproj")}
        if route == "/api/mex/export/start":
            return {"artifactId": "export-1"}
        if route == "/api/jobs/export-1":
            return {"job": {"status": "done", "result": {"path": str(self.iso)}}}
        return {}


def test_the_cosmetic_iso_is_the_one_the_export_job_wrote(tmp_path, monkeypatch):
    # The filename handed to /export/start is only a suggestion; the render
    # used to wait for a file by that name, which is never written.
    monkeypatch.setattr(watch_mods.time, "sleep", lambda _s: None)
    project = tmp_path / "projects" / "combo-video-1"
    project.mkdir(parents=True)
    iso = tmp_path / "artifacts" / "export-1.iso"
    iso.parent.mkdir()
    iso.write_bytes(b"iso")
    worker = _Worker(project, iso)
    monkeypatch.setattr(watch_mods, "_Worker", lambda: worker)

    job = jobs.Job(assemble.RENDER_KIND)
    assert assemble._build_union_iso(job, [], [], "vanilla.iso") == str(iso)
    assert job.owned == {"project": str(project), "iso": str(iso)}
    assert ("/api/jobs/export-1", None) in worker.calls


def test_a_second_render_is_refused(monkeypatch):
    stored = {"song_id": 1, "timeline": {"entries": [{}]}}
    monkeypatch.setattr(assemble.store, "get_timeline", lambda _id: stored)
    monkeypatch.setattr(assemble.store, "get_song", lambda _id: {"id": 1})
    running = jobs.Job(assemble.RENDER_KIND)
    running.status = "running"
    jobs._jobs[running.id] = running

    job_id, error = assemble.start_export(7)
    assert job_id is None and "already running" in error


def test_render_cleanup_removes_only_its_own_project_folder(tmp_path, monkeypatch):
    """A record naming any other folder (a user's build) is never deleted."""
    mine = tmp_path / "combo-video-1234abcd"
    (mine / "files").mkdir(parents=True)
    users = tmp_path / "My Build"
    users.mkdir()
    named_file = tmp_path / "combo-video-notes.txt"
    named_file.write_text("notes")
    for path in (mine, users, named_file):
        assert assemble._clean_render("project", str(path)) is None
    assert not mine.exists()
    assert users.exists() and named_file.exists()
    assert assemble._clean_render("iso", str(tmp_path / "gone.iso")) is None

    closed = []
    monkeypatch.setattr(playback, "close_left_running",
                        lambda identity: closed.append(identity) or "Closed the playback Dolphin.")
    identity = {"pid": 4242, "created": 1.0}
    assert assemble._clean_render("dolphin", identity) == "Closed the playback Dolphin."
    assert closed == [identity]
