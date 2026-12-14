"""Render this clip: one timeline clip's real footage, kept with its project.

The Dolphin step is faked as in test_combo_video_render_job.py: recording
returns a dump name and the cut writes a file, so these cover the cache key,
stale detection, the per-clip job and its queue, and reuse in Render for real."""
import shutil
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask

import tracker.routes.combo_video as routes
from core import child_procs, jobs
from core import state as core_state
from play import client as mu_client, launch, platforms
from tracker.replays import dolphin_config
from tracker.store import indexer
from tracker.video.combo_video import (assemble, camera, clip_cache, replay_positions, store, timeline,
                                       tracked_hook, unlocked)

CV = "/api/nucleome/combo-video"
FOX, FALCO, MARTH = 2, 20, 9


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "nucleome.db")
    monkeypatch.setattr(store, "SONGS_DIR", tmp_path / "songs")
    monkeypatch.setattr(store, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(jobs, "_root_override", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "_jobs", {})
    monkeypatch.setattr(core_state, "get_socketio", lambda: None)
    monkeypatch.setattr(assemble, "QUEUE", assemble._Queue())
    conn = indexer.connect()
    try:
        with conn:
            for gid, stage, players in ((7, 31, f'[{{"port":0,"character":{FOX},"costume":0}},'
                                                 f'{{"port":1,"character":{FALCO},"costume":2}}]'),
                                        (8, 32, f'[{{"port":0,"character":{FOX},"costume":0}},'
                                                 f'{{"port":1,"character":{MARTH},"costume":1}}]')):
                replay = tmp_path / f"game{gid}.slp"
                replay.write_bytes(b"slp")
                conn.execute("INSERT INTO games(id,path,mtime,size,stage,last_frame,players) "
                             "VALUES(?,?,?,?,?,?,?)", (gid, str(replay), 100.0 + gid, 3, stage, 900, players))
    finally:
        conn.close()


@pytest.fixture
def dolphin(tmp_path, monkeypatch):
    """The playback Dolphin, faked: what was recorded and with which ISO."""
    seen = {"records": [], "cuts": [], "isos": [], "gate": None, "cameras": [], "extra": []}

    @contextmanager
    def recorder(job):
        yield

    def record(job, replay, max_end, iso, span=None, codes=None, extra_slots=0):
        seen["records"].append((Path(replay).name, max_end, iso))
        seen["cameras"].append(codes)
        seen["extra"].append(extra_slots)
        if span:
            job.progress(span[1], game_progress=1.0)
        if seen["gate"] is not None:
            assert seen["gate"].wait(10)
        return "dump.avi"

    def cut(dump, entry, out):
        seen["cuts"].append((entry["id"], entry["start_frame"], entry["end_frame"]))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"x" * (entry["end_frame"] - entry["start_frame"] + 1))

    def build(job, selections, stage_list, vanilla):
        iso = str(tmp_path / f"cosmetic{len(seen['isos'])}.iso")
        Path(iso).write_bytes(b"iso")
        job.own("iso", iso)
        seen["isos"].append((selections, stage_list))
        return iso

    monkeypatch.setattr(assemble, "_RecorderSettings", recorder)
    monkeypatch.setattr(assemble, "_record_game", record)
    monkeypatch.setattr(assemble, "_cut_clip", cut)
    monkeypatch.setattr(assemble, "_build_union_iso", build)
    monkeypatch.setattr(assemble, "_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(dolphin_config, "launcher_vanilla_iso", lambda: "vanilla.iso")
    return seen


@pytest.fixture
def skins(tmp_path, monkeypatch):
    """Two Vault skins for Fox and a Battlefield stage skin."""
    paths = {name: tmp_path / f"{name}.zip" for name in ("fox-blue", "fox-red", "bf-night")}
    for path in paths.values():
        path.write_bytes(b"zip")

    def costume(fighter, skin_id, _meta):
        path = paths.get(skin_id)
        return (str(path), None) if path else (None, "unknown skin")

    def stage(sid, variant, _meta):
        if variant != "bf-night" or sid != 31:
            return None, "unknown stage skin"
        return {"code": "GrNBa", "ext": ".dat", "zip_path": str(paths[variant]), "name": "Night"}, None

    monkeypatch.setattr(assemble, "_resolve_skin_costume", costume)
    monkeypatch.setattr(assemble, "_resolve_stage_selection", stage)
    monkeypatch.setattr(assemble, "load_metadata", lambda: {})
    return paths


@pytest.fixture
def client():
    app = Flask(__name__)
    app.register_blueprint(routes.combo_video_bp)
    return app.test_client()


def clip(id, game=7, start=40, end=99, look=None):
    entry = {"id": id, "game_id": game, "name": f"Clip {id}", "start_frame": start,
             "end_frame": end, "transition": "cut"}
    if look:
        entry["look"] = look
    return entry


def save(client, entries, look=None, project_id=None, version=None):
    body = {"name": "Highlights", "timeline": {"entries": entries, "bin": [], "look": look or {}}}
    if project_id is None:
        return client.post(f"{CV}/timelines", json=body).get_json()
    return client.put(f"{CV}/timelines/{project_id}", json={**body, "base_version": version}).get_json()


def wait(job_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        record = jobs.get(job_id)
        if record["status"] in jobs.FINAL:
            return record
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not end: {jobs.get(job_id)}")


def until(check, timeout=10):
    deadline = time.time() + timeout
    while not check():
        assert time.time() < deadline, "condition never held"
        time.sleep(0.02)


def states(client, project_id, entries, look=None):
    body = {"timeline_id": project_id, "timeline": {"entries": entries, "look": look or {}}}
    return client.post(f"{CV}/clip-renders/status", json=body).get_json()


@pytest.fixture
def fake_unlocked(tmp_path, monkeypatch):
    """A Python executable with the recorder CLI and a small fake encoder."""
    folder = tmp_path / "client"
    folder.mkdir()
    monkeypatch.setattr(mu_client, "platform", lambda: platforms.WINDOWS)
    (folder / platforms.WINDOWS.source_exe).touch()
    (folder / "SysPlayback").mkdir()
    iso = tmp_path / "vanilla.iso"
    iso.touch()
    mode_path = tmp_path / "mode"
    mode_path.write_text("success", encoding="ascii")
    script = tmp_path / "fake_client.py"
    script.write_text("""
import json
import math
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
get = lambda flag: args[args.index(flag) + 1]
if args[0] == 'encode':
    assert get('-framerate') == '60'
    frames = list(Path(get('-i')).parent.glob('frame_*.png'))
    assert len(frames) == int(get('-frames:v'))
    Path(args[-1]).write_bytes(b'mp4')
    print(f'frame={len(frames)}')
    raise SystemExit(0)

root = Path(get('--record-video')).parent
assert all(Path(get(flag)).is_relative_to(root) for flag in
           ('--user-dir', '--settings-path', '--sysgen-data-dir', '--replay-dir', '--shader-cache'))
assert Path.cwd().is_relative_to(root)
assert os.environ['MELEE_AGENT_COPY'] == '1'
assert {'--no-remember-iso', '--hidden', '--no-dialogs', '--no-music'}.issubset(args)
assert get('--volume') == '0' and get('--backend') == 'd3d12'
assert get('--fighters-dir') == 'none'
mode = Path(__file__).with_name('mode').read_text(encoding='ascii')
if mode == 'refused':
    raise SystemExit(5)
out = Path(get('--record-video'))
out.mkdir()
times = [float(line) for line in Path(get('--record-schedule')).read_text().splitlines()]
frames = []
for i, value in enumerate(times):
    (out / f'frame_{i:06}.png').write_bytes(b'image')
    frames.append({'replay_frame': math.ceil(value), 'phase': 1 + value - math.ceil(value)})
    if i == 0:
        if mode == 'failed':
            raise SystemExit(70)
        if mode == 'cancel':
            time.sleep(30)
width, height = map(int, get('--record-size').split('x'))
(out / 'frames.json').write_text(json.dumps(dict(width=width, height=height, fps=60, frames=frames)))
""", encoding="utf-8")
    monkeypatch.setattr(launch, "ready_client", lambda: folder)
    monkeypatch.setattr(launch, "retail_iso", lambda: iso)
    monkeypatch.setattr(launch, "check_retail_iso", lambda source: source == iso)
    monkeypatch.setattr(mu_client, "known_facts", lambda _folder: mu_client.clean_info({"record_video": True}))
    monkeypatch.setattr(unlocked, "_supports_recording", lambda: True)

    replay_command = launch.replay_command

    def command(**kwargs):
        cmd = replay_command(**kwargs)
        return replace(cmd, args=[sys.executable, str(script), *cmd.args[1:]])

    monkeypatch.setattr(launch, "replay_command", command)
    run = unlocked._run

    def run_fake(job, args, output, **kwargs):
        if args[0] == "ffmpeg":
            args = [sys.executable, str(script), "encode", *args[1:]]
        return run(job, args, output, **kwargs)

    monkeypatch.setattr(unlocked, "_run", run_fake)
    monkeypatch.setattr(unlocked, "POLL_SECONDS", 0.02)
    return mode_path


def test_unlocked_schedule_matches_timeline_runs_and_holds():
    slow = {**clip("a", start=-123, end=-120), "speed": 0.5}
    assert list(unlocked.schedule(slow)) == [-123, -122.5, -122, -121.5, -121, -120.5, -120, -120]
    warped = {**clip("a", start=0, end=4), "speed": 0.5, "warp": [[2, 0.85]]}
    times = list(unlocked.schedule(warped))
    assert len(times) == timeline.frame_count(warped) == 11
    assert times[:6] == pytest.approx([0, 0.5, 1, 1.5, 2, 2 + 3 / 7])
    assert times[-1] == 4

    held = {**slow, "camera": {"mode": "follow", "freeze": True}}
    hold = camera.freeze_frames(held["camera"])
    times = list(unlocked.schedule(held, freeze_at=-122))
    assert hold > 0
    assert len(times) == timeline.frame_count(held) == 8 + hold
    assert times == [-123, -122.5, -122, -122, *([-122] * hold), -121, -120.5, -120, -120]


def test_unlocked_recording_follows_the_play_gate(fake_unlocked, monkeypatch):
    """Play's code is reached only with its gate open (test_stable_build_imports), also when it is on disk."""
    assert unlocked.installed()[0] is not None
    monkeypatch.setenv("NUCLEUS_PLAY", "0")
    assert unlocked.installed() == (None, "Nucleus Unlocked recording is unavailable in this build.")


def test_unlocked_eligibility_uses_the_effective_camera_and_look(client, fake_unlocked, monkeypatch):
    slow = {**clip("a"), "speed": 0.5}
    available = states(client, None, [slow])
    assert available["unlocked_available"] is True
    assert available["clips"]["a"]["unlocked_block"] is None
    assert "unlocked_available" not in states(client, None, [clip("a")])
    picked = {"characters": {str(FOX): "fox-red"}}
    assert "vanilla look" in states(client, None, [slow], picked)["clips"]["a"]["unlocked_block"]
    override = {**slow, "look": {"characters": {str(FOX): ""}}}
    assert states(client, None, [override], picked)["clips"]["a"]["unlocked_block"] is None

    body = {"timeline": {"entries": [slow], "camera_style": "follow"}}
    blocked = client.post(f"{CV}/clip-renders/status", json=body).get_json()
    assert "game camera" in blocked["clips"]["a"]["unlocked_block"]
    monkeypatch.setattr(mu_client, "known_facts", lambda _folder: mu_client.clean_info({}))
    outdated = states(client, None, [slow])
    assert outdated["unlocked_available"] is False
    assert "Update Nucleus Unlocked" in outdated["clips"]["a"]["unlocked_block"]


def test_unlocked_clip_is_cached_at_speed_and_final_assembly_plays_it_once(
        client, dolphin, fake_unlocked, tmp_path, monkeypatch):
    entry = {**clip("a", end=45), "speed": 0.5, "recorder": "unlocked"}
    saved = save(client, [entry])
    assert saved["timeline"]["entries"][0]["recorder"] == "unlocked"
    rendered = wait(client.post(f"{CV}/clip-renders", json={
        "timeline_id": saved["id"], "clip": entry}).get_json()["job_id"])
    assert rendered["status"] == "done", rendered
    assert not dolphin["records"]
    assert not list(store.CLIPS_DIR.glob(".unlocked-clip-*"))
    status = states(client, saved["id"], [entry])["clips"]["a"]
    assert status["recorder"] == "unlocked" and status["key"] == rendered["result"]["key"]
    changed = states(client, saved["id"], [{**entry, "speed": 0.75}])["clips"]["a"]
    assert changed["state"] == "stale" and changed["changed"] == ["speed"]
    nudged = states(client, saved["id"], [{**entry, "warp": [[42, 0.85]]}])["clips"]["a"]
    assert nudged["state"] == "stale" and nudged["changed"] == ["beat sync"]
    without = {k: v for k, v in entry.items() if k != "recorder"}
    assert clip_cache.make_spec(without, 107.0, {}) == clip_cache.make_spec(clip("a", end=45), 107.0, {})

    monkeypatch.setattr(assemble.recording, "recording_dir", lambda: tmp_path)
    assembled = []
    monkeypatch.setattr(assemble, "_assemble", lambda entries, paths, _song, _out, _music, plans:
                        assembled.append((paths, plans, timeline.frame_count(entries[0]))))
    final = wait(client.post(f"{CV}/export/start", json={"timeline_id": saved["id"]}).get_json()["job_id"])
    assert final["status"] == "done", final
    assert assembled == [([clip_cache.clip_path(status["key"])], [""], 12)]
    with store.connect() as conn:
        assert conn.execute("SELECT frames FROM cv_clip_renders").fetchone()["frames"] == 12


@pytest.mark.parametrize(("mode", "note"), [("missing", "not installed"), ("refused", "refused this replay"),
                                            ("failed", "exit code 70")])
def test_final_render_falls_back_to_dolphin_and_keeps_the_note(
        client, dolphin, fake_unlocked, tmp_path, monkeypatch, mode, note):
    if mode == "missing":
        def missing():
            raise launch.PlayError(mu_client.NOT_INSTALLED)
        monkeypatch.setattr(launch, "ready_client", missing)
    else:
        fake_unlocked.write_text(mode, encoding="ascii")
    entry = {**clip("a"), "speed": 0.5, "recorder": "unlocked"}
    # Another clip asks for the same Dolphin footage and keeps its usual key.
    other = {**clip("b"), "speed": 0.5}
    saved = save(client, [entry, other])
    assembled = []
    monkeypatch.setattr(assemble.recording, "recording_dir", lambda: tmp_path)
    monkeypatch.setattr(assemble, "_assemble", lambda _entries, paths, _song, _out, _music, plans:
                        assembled.append((paths, plans)))
    final = wait(client.post(f"{CV}/export/start", json={"timeline_id": saved["id"]}).get_json()["job_id"])
    assert final["status"] == "done", final
    assert dolphin["records"] == [("game7.slp", 99, "vanilla.iso")]
    assert len(dolphin["cuts"]) == 1
    statuses = states(client, saved["id"], [entry, other])["clips"]
    fallback, ordinary = statuses["a"], statuses["b"]
    assert fallback["state"] == "rendered" and note in fallback["fallback"]
    assert "frame-repeat" in fallback["fallback"] and "recorder" not in fallback
    assert fallback["key"] == ordinary["key"] and "fallback" not in ordinary
    assert assembled[0][0] == [clip_cache.clip_path(ordinary["key"])] * 2
    assert assembled[0][1] == [assemble.effects.remap_filter(entry)] * 2
    assert not list(store.CLIPS_DIR.glob(".unlocked-clip-*"))


def test_cancel_stops_the_owned_unlocked_child_and_removes_pngs(client, dolphin, fake_unlocked):
    fake_unlocked.write_text("cancel", encoding="ascii")
    entry = {**clip("a"), "speed": 0.5, "recorder": "unlocked"}
    saved = save(client, [entry])
    job_id = client.post(f"{CV}/clip-renders", json={
        "timeline_id": saved["id"], "clip": entry}).get_json()["job_id"]
    until(lambda: jobs.get(job_id)["extra"].get("game_progress"))
    assert child_procs.owned_pids()
    assert jobs.cancel(job_id) and wait(job_id)["status"] == "cancelled"
    assert not child_procs.owned_pids() and not list(store.CLIPS_DIR.iterdir())
    assert not dolphin["records"]


def test_unlocked_hard_disk_limit_is_a_clear_refusal(client, dolphin, fake_unlocked, monkeypatch):
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=1))
    entry = {**clip("a"), "speed": 0.5, "recorder": "unlocked"}
    saved = save(client, [entry])
    job = wait(client.post(f"{CV}/clip-renders", json={
        "timeline_id": saved["id"], "clip": entry}).get_json()["job_id"])
    assert job["status"] == "failed" and "Not enough disk space" in job["error"]
    assert not list(store.CLIPS_DIR.iterdir()) and not dolphin["records"]


# ------------------------------------------------------------------ the key

def test_the_key_covers_replay_trim_and_look_and_leaves_defaults_out(monkeypatch):
    base = clip_cache.make_spec(clip("a"), 107.0, {})
    key = clip_cache.spec_key(base)
    assert base == {"v": clip_cache.RENDER_VERSION, "game": 7, "replay": 107.0, "start": 40, "end": 99}
    variants = [
        clip_cache.make_spec(clip("a", start=41), 107.0, {}),
        clip_cache.make_spec(clip("a"), 999.0, {}),                         # replay re-saved
        clip_cache.make_spec(clip("a"), 107.0, {"characters": {"2": "fox-blue"}}),
        clip_cache.make_spec(clip("a"), 107.0, {"stage": "bf-night"}),
    ]
    assert len({key, *map(clip_cache.spec_key, variants)}) == 5
    # the clip's id and name are not part of what Dolphin records
    assert clip_cache.spec_key(clip_cache.make_spec({**clip("b"), "name": "Other"}, 107.0, {})) == key
    # A later per-clip option (the camera) joins the key without moving
    # anyone's footage: at its default it is left out.
    monkeypatch.setattr(clip_cache, "clip_options",
                        lambda entry, *_style: {"camera": entry["camera"]} if entry.get("camera") else {})
    assert clip_cache.spec_key(clip_cache.make_spec({**clip("a"), "camera": None}, 107.0, {})) == key
    assert clip_cache.spec_key(clip_cache.make_spec({**clip("a"), "camera": "p2"}, 107.0, {})) != key


def test_a_clip_inherits_the_project_skins_and_overrides_its_own():
    project = timeline.look_settings({"characters": {str(FOX): "fox-blue", str(MARTH): "marth-x"},
                                      "stages": {"31": "bf-night", "32": ""}})
    assert project == {"characters": {"2": "fox-blue", "9": "marth-x"}, "stages": {"31": "bf-night"}}
    # only the characters and the stage of its own replay
    assert timeline.effective_look(project, {}, [FOX, FALCO], 31) == {
        "characters": {"2": "fox-blue"}, "stage": "bf-night"}
    # '' overrides with Vanilla; a missing key inherits
    own = timeline.clip_look({"characters": {str(FOX): "", str(FALCO): "falco-gold"}, "stage": ""})
    assert own == {"characters": {"2": "", "20": "falco-gold"}, "stage": ""}
    assert timeline.effective_look(project, own, [FOX, FALCO], 31) == {"characters": {"20": "falco-gold"}}
    assert timeline.clip_look({"characters": {"x": "a", "2": 5}}) == {}
    with pytest.raises(ValueError):
        timeline.look_settings({"characters": ["fox-blue"]})


def test_looks_are_saved_with_the_project(client):
    saved = save(client, [clip("a", look={"characters": {str(FOX): "fox-red"}, "stage": ""})],
                 look={"characters": {str(FOX): "fox-blue"}})
    reopened = client.get(f"{CV}/timelines/{saved['id']}").get_json()["timeline"]
    assert reopened["look"] == {"characters": {"2": "fox-blue"}, "stages": {}}
    assert reopened["entries"][0]["look"] == {"characters": {"2": "fox-red"}, "stage": ""}


# -------------------------------------------------------- the per-clip job

def test_render_this_clip_records_only_its_trim_and_keeps_it_with_the_project(client, dolphin):
    entries = [clip("a", start=40, end=99), clip("b", game=8, start=10, end=30)]
    saved = save(client, entries)
    before = states(client, saved["id"], entries)
    assert {k: v["state"] for k, v in before["clips"].items()} == {"a": "light", "b": "light"}

    started = client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"], "clip": entries[0]})
    record = wait(started.get_json()["job_id"])
    assert record["status"] == "done" and record["kind"] == assemble.CLIP_KIND
    assert record["progress"] == 1.0
    assert dolphin["records"] == [("game7.slp", 99, "vanilla.iso")]
    assert dolphin["cuts"] == [("a", 40, 99)]

    after = states(client, saved["id"], entries)
    a = after["clips"]["a"]
    assert a["state"] == "rendered" and a["bytes"] == 60
    assert a["url"] == f"{CV}/clip-renders/{a['key']}/video"
    assert after["clips"]["b"]["state"] == "light"
    assert after["disk"] == {"project_bytes": 60, "cache_bytes": 60}
    video = client.get(a["url"], headers={"Range": "bytes=0-9"})
    assert video.status_code == 206 and video.data == b"x" * 10
    video.close()

    # A request for footage that exists answers at once and starts nothing.
    again = client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"], "clip": entries[0]})
    assert again.get_json() == {"rendered": a["key"]}
    # an unsaved project cannot own a render
    assert client.post(f"{CV}/clip-renders", json={"clip": entries[0]}).status_code == 400


def test_a_changed_trim_or_skin_marks_the_render_stale_and_offers_it_again(client, dolphin, skins):
    entries = [clip("a")]
    saved = save(client, entries)
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                 "clip": entries[0]}).get_json()["job_id"])
    rendered = states(client, saved["id"], entries)["clips"]["a"]

    trimmed = [clip("a", end=120)]
    stale = states(client, saved["id"], trimmed)["clips"]["a"]
    assert stale["state"] == "stale" and stale["changed"] == ["trim"]
    assert stale["url"] == rendered["url"] and stale["key"] != rendered["key"]
    # the project's default skin for Fox reaches this clip
    dressed = states(client, saved["id"], entries, {"characters": {str(FOX): "fox-blue"}})["clips"]["a"]
    assert dressed["state"] == "stale" and dressed["changed"] == ["skins"]
    assert dressed["look"] == {"characters": {"2": "fox-blue"}}
    # Marth is not in this replay: his skin changes nothing
    assert states(client, saved["id"], entries,
                  {"characters": {str(MARTH): "marth-x"}})["clips"]["a"]["state"] == "rendered"
    # back to the rendered trim: rendered again, nothing re-recorded
    assert states(client, saved["id"], entries)["clips"]["a"]["state"] == "rendered"

    # Re-rendering the new trim replaces the old footage on disk.
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                 "clip": trimmed[0]}).get_json()["job_id"])
    now = states(client, saved["id"], trimmed)
    assert now["clips"]["a"]["state"] == "rendered"
    assert not clip_cache.clip_path(rendered["key"]).exists()
    assert now["disk"]["cache_bytes"] == 81


def test_a_dressed_clip_builds_its_skins_and_a_bad_skin_is_refused(client, dolphin, skins):
    entry = clip("a", look={"characters": {str(FOX): "fox-red"}, "stage": "bf-night"})
    saved = save(client, [entry])
    job = wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                       "clip": entry}).get_json()["job_id"])
    assert job["status"] == "done" and job["owned"] == {}
    selections, stage_list = dolphin["isos"][0]
    assert selections == [{"fighter": selections[0]["fighter"], "slot": 0,
                           "costume_path": str(skins["fox-red"])}]
    assert stage_list[0]["zip_path"] == str(skins["bf-night"])
    assert dolphin["records"][0][2].endswith("cosmetic0.iso")
    assert not Path(dolphin["records"][0][2]).exists()   # the throwaway ISO is gone

    bad = clip("b", look={"characters": {str(FOX): "no-such-skin"}})
    response = client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"], "clip": bad})
    assert response.status_code == 400 and "unknown skin" in response.get_json()["error"]


def test_a_second_request_queues_and_a_queued_render_can_be_cancelled(client, dolphin):
    entries = [clip("a"), clip("b", game=8), clip("c", start=200, end=260)]
    saved = save(client, entries)
    dolphin["gate"] = threading.Event()
    post = lambda entry: client.post(f"{CV}/clip-renders", json={
        "timeline_id": saved["id"], "clip": entry}).get_json()
    first = post(entries[0])["job_id"]
    until(lambda: dolphin["records"])
    second = post(entries[1])["job_id"]
    third = post(entries[2])["job_id"]
    until(lambda: jobs.get(third)["extra"].get("queued"))
    assert jobs.get(second)["extra"]["queued"] is True
    assert dolphin["records"] == [("game7.slp", 99, "vanilla.iso")]
    # the same clip asked again follows the job already running
    assert post(entries[0]) == {"job_id": first}

    assert jobs.cancel(second)
    assert wait(second)["status"] == "cancelled"
    dolphin["gate"].set()
    assert wait(first)["status"] == "done"
    assert wait(third)["status"] == "done"
    assert [cut[0] for cut in dolphin["cuts"]] == ["a", "c"]
    clips = states(client, saved["id"], entries)["clips"]
    assert {k: v["state"] for k, v in clips.items()} == {"a": "rendered", "b": "light", "c": "rendered"}


def test_a_clip_render_waits_for_a_watch_and_a_watch_waits_for_it(client, dolphin):
    from tracker.replays import watch_mods
    entries = [clip("a")]
    saved = save(client, entries)
    watch = jobs.Job(watch_mods.WATCH_KIND)
    watch.status = "running"
    jobs._jobs[watch.id] = watch
    refused = client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"], "clip": entries[0]})
    assert refused.status_code == 409 and "watch" in refused.get_json()["error"]
    watch.status = "done"

    dolphin["gate"] = threading.Event()
    job_id = client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                     "clip": entries[0]}).get_json()["job_id"]
    with pytest.raises(watch_mods.Busy):
        watch_mods.start_job("game.slp", "vanilla.iso", [])
    dolphin["gate"].set()
    wait(job_id)


def test_deleting_a_render_frees_its_disk_and_removing_the_clip_drops_it(client, dolphin):
    entries = [clip("a"), clip("b", game=8)]
    saved = save(client, entries)
    for entry in entries:
        wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                     "clip": entry}).get_json()["job_id"])
    clips = states(client, saved["id"], entries)["clips"]
    a_key = clips["a"]["key"]
    deleted = client.delete(f"{CV}/timelines/{saved['id']}/clip-renders/a?key={a_key}").get_json()
    assert deleted == {"success": True, "freed_bytes": 60, "shared": False}
    assert states(client, saved["id"], entries)["clips"]["a"]["state"] == "light"

    # b leaves the timeline: saving the project drops its footage
    b_path = clip_cache.clip_path(clips["b"]["key"])
    assert b_path.exists()
    save(client, entries[:1], project_id=saved["id"], version=saved["version"])
    assert not b_path.exists()

    # a deleted project takes the rest with it
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                 "clip": entries[0]}).get_json()["job_id"])
    assert clip_cache.cache_bytes() == 60
    assert client.delete(f"{CV}/timelines/{saved['id']}").status_code == 200
    assert clip_cache.cache_bytes() == 0


# -------------------------------------------------------- Render for real

def test_render_for_real_reuses_up_to_date_clip_renders(client, dolphin, monkeypatch, tmp_path):
    monkeypatch.setattr(assemble.recording, "recording_dir", lambda: tmp_path / "videos")
    assembled = []

    def fake_assemble(entries, paths, song, out, music, plans=None):
        assembled.append([Path(p).read_bytes() for p in paths])
        out.write_bytes(b"final")

    monkeypatch.setattr(assemble, "_assemble", fake_assemble)
    entries = [clip("a"), clip("b", game=8, start=10, end=30), clip("c", start=300, end=309)]
    saved = save(client, entries)
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                 "clip": entries[0]}).get_json()["job_id"])
    dolphin["records"].clear(), dolphin["cuts"].clear()
    # a stale render is not reused: c was rendered at another trim
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                 "clip": clip("c", start=300, end=320)}).get_json()["job_id"])
    dolphin["records"].clear(), dolphin["cuts"].clear()

    started = client.post(f"{CV}/export/start", json={"timeline_id": saved["id"],
                                                      "version": saved["version"]}).get_json()
    job = wait(started["job_id"])
    assert job["status"] == "done", job["error"]
    assert job["extra"]["reused"] == 1 and job["extra"]["clip_done"] == 3
    # a was not recorded again; b and c were
    assert sorted(dolphin["cuts"]) == [("b", 10, 30), ("c", 300, 309)]
    assert sorted(r[0] for r in dolphin["records"]) == ["game7.slp", "game8.slp"]
    assert [len(clip_bytes) for clip_bytes in assembled[0]] == [60, 21, 10]
    # every clip now shows its real footage in the editor
    clips = states(client, saved["id"], entries)["clips"]
    assert {v["state"] for v in clips.values()} == {"rendered"}


def test_clips_dressed_differently_get_their_own_iso(client, dolphin, skins, monkeypatch, tmp_path):
    monkeypatch.setattr(assemble.recording, "recording_dir", lambda: tmp_path / "videos")
    monkeypatch.setattr(assemble, "_assemble", lambda e, p, s, out, m, plans=None: out.write_bytes(b"final"))
    entries = [clip("a"), clip("b", game=8), clip("c", start=300, end=309,
                                                 look={"characters": {str(FOX): "fox-red"}})]
    saved = save(client, entries, look={"characters": {str(FOX): "fox-blue"}})
    job = wait(client.post(f"{CV}/export/start", json={"timeline_id": saved["id"]}).get_json()["job_id"])
    assert job["status"] == "done", job["error"]
    # a and b share Fox in blue (one ISO); c wants Fox's same slot in red
    assert [[s["costume_path"] for s in sel] for sel, _stages in dolphin["isos"]] == [
        [str(skins["fox-blue"])], [str(skins["fox-red"])]]
    assert job["owned"] == {}

    refused = client.put(f"{CV}/timelines/{saved['id']}", json={
        "name": "Highlights", "base_version": saved["version"],
        "timeline": {"entries": entries, "look": {"characters": {str(FOX): "gone"}}}}).get_json()
    response = client.post(f"{CV}/export/start", json={"timeline_id": saved["id"],
                                                       "version": refused["version"]})
    assert response.status_code == 400 and "unknown skin" in response.get_json()["error"]


def test_a_failed_render_sticks_as_failed_until_it_renders_or_is_dismissed(client, dolphin, monkeypatch):
    entries = [clip("a")]
    saved = save(client, entries)

    def broken(job, replay, max_end, iso, span=None, codes=None, extra_slots=0):
        raise RuntimeError("Dolphin never started dumping (is the playback Dolphin healthy?)")

    works = assemble._record_game          # the fixture's fake Dolphin
    monkeypatch.setattr(assemble, "_record_game", broken)
    job = wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                       "clip": entries[0]}).get_json()["job_id"])
    assert job["status"] == "failed"
    failed = states(client, saved["id"], entries)["clips"]["a"]
    assert failed["state"] == "failed" and failed["failed_here"] is True
    assert failed["error"].startswith("Dolphin never started dumping")
    # Nucleus restarted: the job record is gone, the failure is not
    monkeypatch.setattr(jobs, "_jobs", {})
    assert states(client, saved["id"], entries)["clips"]["a"]["state"] == "failed"
    # the page reopened the project without the skins the render used: still shown
    other = states(client, saved["id"], [clip("a", end=120)])["clips"]["a"]
    assert other["state"] == "failed" and other["failed_here"] is False
    # dismissed, it is a light clip again
    assert client.delete(f"{CV}/timelines/{saved['id']}/clip-renders/a/failure").get_json()["dismissed"]
    assert states(client, saved["id"], entries)["clips"]["a"]["state"] == "light"

    # it fails again, then Try again renders: the failure is gone with the footage
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                 "clip": entries[0]}).get_json()["job_id"])
    assert states(client, saved["id"], entries)["clips"]["a"]["state"] == "failed"
    monkeypatch.setattr(assemble, "_record_game", works)
    assert wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"],
                                                        "clip": entries[0]}).get_json()["job_id"])["status"] == "done"
    assert states(client, saved["id"], entries)["clips"]["a"]["state"] == "rendered"


# ------------------------------------------------------------- the camera

FRAMED = {"mode": "fixed", "start": {"zoom": 0.55, "yaw": 25, "lift": 10}}


def test_a_clip_camera_is_saved_and_its_change_marks_the_render_stale(client, dolphin):
    entries = [clip("a", look=None)]
    entries[0]["camera"] = FRAMED
    saved = save(client, entries)
    kept = client.get(f"{CV}/timelines/{saved['id']}").get_json()["timeline"]["entries"][0]["camera"]
    assert kept == {"mode": "fixed", "start": {"zoom": 0.55, "yaw": 25.0, "pan_x": 0.0, "pan_y": 0.0, "lift": 10.0},
                    "end": {"zoom": 0.55, "yaw": 25.0, "pan_x": 0.0, "pan_y": 0.0, "lift": 10.0}}
    wait(client.post(f"{CV}/clip-renders", json={"timeline_id": saved["id"], "clip": entries[0]}).get_json()["job_id"])
    framed = states(client, saved["id"], entries)["clips"]["a"]
    assert framed["state"] == "rendered"
    # back to the game camera: another key, and the framed render is stale
    game = states(client, saved["id"], [{**entries[0], "camera": []}])["clips"]["a"]
    assert game["state"] == "stale" and game["changed"] == ["camera"] and game["key"] != framed["key"]
    moved = states(client, saved["id"], [{**entries[0], "camera": {**FRAMED, "start": {"zoom": 0.6}}}])
    assert moved["clips"]["a"]["changed"] == ["camera"]


def test_a_framed_clip_records_alone_with_the_hook_set_to_its_frames(client, dolphin, monkeypatch, tmp_path):
    monkeypatch.setattr(assemble.recording, "recording_dir", lambda: tmp_path / "videos")
    monkeypatch.setattr(assemble, "_assemble", lambda e, p, s, out, m, plans=None: out.write_bytes(b"final"))
    framed = {**clip("c", start=300, end=360), "camera": FRAMED}
    entries = [clip("a"), clip("b", start=120, end=180), framed]
    saved = save(client, entries)
    job = wait(client.post(f"{CV}/export/start", json={"timeline_id": saved["id"]}).get_json()["job_id"])
    assert job["status"] == "done", job["error"]
    # a and b (game camera) share one boot of game 7; c gets its own, reframed
    assert sorted((r[0], r[1]) for r in dolphin["records"]) == [("game7.slp", 180), ("game7.slp", 360)]
    cameras = [c for c in dolphin["cameras"] if c]
    assert cameras == [{camera.GECKO_NAME: camera.gecko_code(camera.camera_settings(FRAMED), 300, 360)}]
    assert dolphin["extra"] == [0, 0]


def _positions():
    """Fox (port 1) hits Falco (port 2) on frames 50 and 80 of game 7."""
    n = 1100
    pct = [0.0 if i < 50 + 123 else 8.0 if i < 80 + 123 else 16.0 for i in range(n)]
    return replay_positions.Positions(stage=31, first=-123, last=-123 + n - 1, fighters={
        1: replay_positions.Fighter(1, FOX, [0.0] * n, [0.0] * n, [14] * n, [0.0] * n),
        2: replay_positions.Fighter(2, FALCO, [30.0] * n, [0.0] * n, [14] * n, pct)})


def test_the_project_style_films_clips_without_a_camera_and_a_freeze_lengthens_its_clip(
        client, dolphin, monkeypatch, tmp_path):
    monkeypatch.setattr(replay_positions, "load", lambda path: _positions())
    monkeypatch.setattr(assemble.recording, "recording_dir", lambda: tmp_path / "videos")
    final = {}
    monkeypatch.setattr(assemble, "_assemble",
                        lambda e, p, s, out, m, plans=None: (final.update(frames=[timeline.frame_count(x) for x in e]),
                                                 out.write_bytes(b"final")))
    frozen = {**clip("f", start=20, end=99), "camera": {"mode": "finisher", "freeze": True}}
    entries = [clip("a"), {**clip("g", start=120, end=180), "camera": {"mode": "game"}}, frozen]
    body = {"name": "Styled", "timeline": {"entries": entries, "bin": [], "look": {}, "camera_style": "follow"}}
    saved = client.post(f"{CV}/timelines", json=body).get_json()
    assert saved["timeline"]["camera_style"] == "follow"
    assert saved["timeline"]["entries"][2]["camera"] == {"mode": "finisher", "freeze": True}
    status = client.post(f"{CV}/clip-renders/status", json={"timeline_id": saved["id"], "timeline": {
        "entries": entries, "look": {}, "camera_style": "follow"}}).get_json()["clips"]
    assert status["f"]["freeze_at"] == 83                          # 3 frames after the last hit, at 80
    assert "freeze_at" not in status["a"]
    # the style is part of the key of a clip without its own camera only
    plain = client.post(f"{CV}/clip-renders/status", json={"timeline_id": saved["id"], "timeline": {
        "entries": entries, "look": {}}}).get_json()["clips"]
    assert plain["a"]["key"] != status["a"]["key"] and plain["g"]["key"] == status["g"]["key"]
    assert plain["f"]["key"] == status["f"]["key"]
    job = wait(client.post(f"{CV}/export/start", json={"timeline_id": saved["id"]}).get_json()["job_id"])
    assert job["status"] == "done", job["error"]
    # a (the style: follow) and f (its own finisher) record alone with the tracked hook; g with the game's camera
    hooked = [c for c in dolphin["cameras"] if c]
    assert len(hooked) == 2 and all(list(c) == [tracked_hook.GECKO_NAME] for c in hooked)
    assert sorted(dolphin["extra"]) == [0, 0, camera.FREEZE_FRAMES]
    assert final["frames"] == [60, 61, 80 + camera.FREEZE_FRAMES]   # the music and the video count the freeze
