"""Combo Video editor HTTP contracts, with synthetic replay metadata."""
import io
from pathlib import Path

import pytest
from flask import Flask

import tracker.routes.combo_video as routes
from tracker.store import indexer
from tracker.video.combo_video import store


def inline_graph(cmd):
    """The command with its filter graph file read back inline as -filter_complex (the file goes after the run)."""
    for flag in ("-/filter_complex", "-filter_complex_script"):
        if flag in cmd:
            i = cmd.index(flag)
            return [*cmd[:i], "-filter_complex", Path(cmd[i + 1]).read_text(encoding="utf-8"), *cmd[i + 2:]]
    return cmd


CV = "/api/nucleome/combo-video"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "nucleome.db")
    monkeypatch.setattr(store, "SONGS_DIR", tmp_path / "songs")
    conn = indexer.connect()
    try:
        with conn:
            conn.execute("INSERT INTO games(id,path,mtime,size,stage,last_frame) "
                         "VALUES(7,'synthetic.slp',1,1,31,420)")
    finally:
        conn.close()
    app = Flask(__name__)
    app.register_blueprint(routes.combo_video_bp)
    return app.test_client()


@pytest.fixture
def song_id(client):
    resp = client.post(f"{CV}/songs", data={"file": (io.BytesIO(b"audio"), "Intro.wav")})
    return resp.get_json()["song"]["id"]


def clip(id, start, end, transition="cut"):
    return {"id": id, "game_id": 7, "name": "Fox vs Falco", "start_frame": start,
            "end_frame": end, "transition": transition, "camera": {"future": True}}


def project(song_id=None):
    return {"name": "Weekend highlights", "song_id": song_id, "timeline": {
        "entries": [clip("first", -20, 79), clip("second", 300, 411, "fade")],
        "bin": [clip("source", 17, 101)],
        "music": {"offset": 0.5, "volume": 65, "fade_out": 1.2},
    }}


def test_save_load_update_and_list_project(client, song_id):
    body = project()
    created = client.post(f"{CV}/timelines", json=body)
    assert created.status_code == 200
    initial = created.get_json()
    path = f"{CV}/timelines/{initial['id']}"
    assert initial["version"] == 1 and initial["song_id"] is None
    assert initial["timeline"]["entries"][0]["camera"] == []
    assert initial["timeline"]["entries"][0]["source_end"] == 420
    assert initial["timeline"]["bin"][0]["id"] == "source"
    assert client.get(path).get_json()["timeline"] == initial["timeline"]

    body.update(base_version=1, song_id=song_id, name="Final edit")
    body["timeline"]["entries"].reverse()
    saved = client.put(path, json=body).get_json()
    assert saved["version"] == 2 and saved["song_id"] == song_id
    reopened = client.get(path).get_json()
    assert reopened["name"] == "Final edit"
    assert [e["id"] for e in reopened["timeline"]["entries"]] == ["second", "first"]
    assert reopened["timeline"]["music"] == body["timeline"]["music"]
    assert client.put(path, json=body).status_code == 409
    assert client.get(f"{CV}/timelines").get_json()["timelines"][0]["id"] == saved["id"]
    assert client.delete(path).status_code == 200
    assert client.get(path).status_code == 404


def test_replay_ranges_and_invalid_projects(client):
    assert client.get(f"{CV}/replays").get_json()["games"][0]["last_frame"] == 420
    for start, end in [(5, 4), (-124, 4), (4, 421), (0.5, 11)]:
        body = project()
        body["timeline"]["entries"] = [clip("bad", start, end)]
        assert client.post(f"{CV}/timelines", json=body).status_code == 400
    body = project()
    body["timeline"]["entries"].append(body["timeline"]["entries"][0])
    assert client.post(f"{CV}/timelines", json=body).status_code == 400


def test_light_export_uses_music_settings_and_keeps_the_video_length(client, song_id, tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "get_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(routes.recording, "recording_dir", lambda: tmp_path)
    calls = []

    def run(args, timeout):
        assert Path(args[args.index("-i") + 1]).read_bytes() == b"webcodecs MP4"
        assert timeout == 600
        calls.append(inline_graph(args))
        Path(args[-1]).write_bytes(b"finished MP4")
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(routes.assemble, "_run_ffmpeg", run)
    monkeypatch.setitem(routes.assemble._GRAPH_OPTION, "ffmpeg", "-/filter_complex")
    opts = {"name": "Weekend highlights", "frames": "120", "codec": "avc",
            "song_id": str(song_id), "music": '{"offset":0.5,"volume":65,"fade_out":0.3}'}

    def export(**fields):
        return client.post(f"{CV}/export/mux", data={
            **fields, "video": (io.BytesIO(b"webcodecs MP4"), "video.mp4")})

    response = export(**opts)
    assert response.status_code == 200
    assert Path(response.get_json()["path"]).read_bytes() == b"finished MP4"
    args = calls[0]
    filters = args[args.index("-filter_complex") + 1]
    assert "atrim=start=0.5" in filters and "volume=0.65" in filters
    assert "end_sample=96000" in filters and "st=1.700000000:d=0.300000000" in filters
    assert args[args.index("-c:v") + 1] == "copy" and "-shortest" not in args
    assert export(frames="120", codec="vp9").status_code == 200
    assert "-an" in calls[1] and "libx264" in calls[1]
    assert export(**{**opts, "music": '{"volume":101}'}).status_code == 400
    assert export(**{**opts, "song_id": "4242"}).status_code == 404


def test_final_export_uses_the_saved_version_and_returns_a_job(client, song_id, monkeypatch):
    saved = client.post(f"{CV}/timelines", json=project(song_id)).get_json()
    calls = []
    answers = iter([("render-1", None), (None, "a watch job is using Dolphin")])

    def start(timeline_id, *, stored):
        assert timeline_id == saved["id"]
        calls.append(stored)
        return next(answers)

    monkeypatch.setattr(routes.assemble, "start_export", start)
    body = {"timeline_id": saved["id"], "version": 1}
    response = client.post(f"{CV}/export/start", json=body)
    assert response.get_json() == {"started": True, "job_id": "render-1"}
    assert calls[0]["timeline"] == saved["timeline"]
    assert client.post(f"{CV}/export/start", json=body).status_code == 409
    assert client.post(f"{CV}/export/start", json={**body, "version": 2}).status_code == 409
    assert len(calls) == 2
    assert client.post(f"{CV}/export/start", json={"timeline_id": 999999}).status_code == 404
