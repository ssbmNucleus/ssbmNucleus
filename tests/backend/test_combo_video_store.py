"""Combo Video persistence, including projects created by the old maker."""
import io
import json

import pytest
from flask import Flask

import tracker.routes.combo_video as routes
from tracker.store import indexer
from tracker.video.combo_video import store


CV = "/api/nucleome/combo-video"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "nucleome.db")
    monkeypatch.setattr(store, "SONGS_DIR", tmp_path / "songs")
    app = Flask(__name__)
    app.register_blueprint(routes.combo_video_bp)
    return app.test_client()


def test_upload_range_and_delete_song_without_deleting_project(client):
    response = client.post(f"{CV}/songs", data={
        "file": (io.BytesIO(b"mp3data"), "cool track.mp3"), "name": "Cool Track",
    })
    assert response.status_code == 200
    song_id = response.get_json()["song"]["id"]
    response = client.get(f"{CV}/songs/{song_id}/audio")
    assert response.data == b"mp3data"
    response.close()
    partial = client.get(f"{CV}/songs/{song_id}/audio", headers={"Range": "bytes=0-2"})
    assert partial.status_code == 206 and partial.data == b"mp3"
    partial.close()
    assert client.get(f"{CV}/songs").get_json()["songs"][0]["name"] == "Cool Track"

    saved = store.save_timeline(song_id, {"entries": [], "bin": [], "music": {}}, "Project")
    assert client.delete(f"{CV}/songs/{song_id}").status_code == 200
    assert client.get(f"{CV}/songs/{song_id}").status_code == 404
    assert client.get(f"{CV}/songs/{song_id}/audio").status_code == 404
    project = store.get_timeline(saved["id"])
    assert project["name"] == "Project" and project["song_id"] is None
    assert project["version"] == 2


def test_old_project_and_song_survive_the_schema_upgrade(client):
    conn = indexer.connect()
    try:
        conn.executescript("""
            CREATE TABLE cv_songs (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, ext TEXT NOT NULL,
                duration REAL, created_at REAL NOT NULL,
                analysis_json TEXT, analysis_error TEXT
            );
            INSERT INTO cv_songs(id,name,ext,created_at) VALUES(1,'Old song','.mp3',1);
            CREATE TABLE cv_timelines (
                id INTEGER PRIMARY KEY,
                song_id INTEGER NOT NULL REFERENCES cv_songs(id) ON DELETE CASCADE,
                name TEXT, version INTEGER NOT NULL DEFAULT 1, params_json TEXT,
                timeline_json TEXT NOT NULL, created_at REAL, updated_at REAL
            );
        """)
        with conn:
            conn.execute("INSERT INTO cv_timelines VALUES(2,1,'Old edit',3,NULL,?,1,1)",
                         (json.dumps({"t0": 2.5, "entries": [
                             {"game_id": 7, "start_frame": 30, "end_frame": 99, "t_start": 4.5},
                         ]}),))
    finally:
        conn.close()

    project = store.get_timeline(2)
    assert project["name"] == "Old edit" and project["version"] == 3 and project["song_id"] == 1
    assert project["timeline"]["music"] == {"offset": 2.5, "volume": 100, "fade_out": 0}
    assert project["timeline"]["entries"] == [{
        "id": "legacy-0", "game_id": 7, "name": "Replay 7", "start_frame": 30,
        "end_frame": 99, "source_end": 99, "transition": "cut", "camera": [],
    }]
    assert store.save_timeline(None, project["timeline"], "New edit",
                               timeline_id=2, base_version=3) == {"id": 2, "version": 4}
    assert store.get_timeline(2)["song_id"] is None


def test_upload_rejects_non_audio_ext(client):
    resp = client.post(f"{CV}/songs", data={"file": (io.BytesIO(b"x"), "song.hps")})
    assert resp.status_code == 400
    assert ".mp3" in resp.get_json()["error"]


def test_tracker_gate_still_refuses_routes(client, monkeypatch):
    monkeypatch.setattr(routes, "NUCLEOME_ENABLED", False)
    assert client.get(f"{CV}/songs").status_code == 404
