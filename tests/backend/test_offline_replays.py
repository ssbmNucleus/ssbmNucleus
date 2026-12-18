"""A mixed folder should be browsable without claiming the anonymous players."""
from contextlib import closing
from pathlib import Path

import pytest
from flask import Flask

from tests.backend.test_slp_game_start_names import (NUCLEUS_PLAYERS, game_start,
                                                      library, metadata, old_index, replay)
from tracker.routes import combo_video, nucleome, watch
from tracker.stats.aggregate import compute_stats
from tracker.store import identity, indexer

API = "/api/nucleome"
CV = API + "/combo-video"


@pytest.fixture
def mixed(library, monkeypatch):
    monkeypatch.setattr(identity, "get_netplay_identity", lambda: {"connectCode": "ONE#835"})
    monkeypatch.setattr(nucleome, "VAULT_ENABLED", False)
    app = Flask(__name__)
    app.register_blueprint(nucleome.nucleome_bp)
    app.register_blueprint(combo_video.combo_video_bp)
    library.add("online.slp", replay(game_start(NUCLEUS_PLAYERS), metadata()))
    library.add("other.slp", replay(game_start([{"port": 1}, {"port": 2, "code": "ABC#1"}]), metadata()))
    library.scan()
    with closing(indexer.connect()) as conn:
        before = compute_stats(conn, ["ONE#835"])
        assert before["overview"]["games"] == 1
    players = [{"port": 2, "character": 20}, {"port": 4, "character": 9}]
    library.add("console.slp", replay(game_start(players, version=(3, 8, 0)),
                                     dict(metadata(), playedOn="wii", startAt="2026-01-09T12:00:00Z")))
    library.add("local.slp", replay(game_start([{"port": 1}, {"port": 3, "type": 1}]),
                                   {"lastFrame": 200}))
    assert library.scan()["added"] == 2
    with closing(indexer.connect()) as conn:
        assert compute_stats(conn, ["ONE#835"]) == before
        assert compute_stats(conn, [])["overview"]["games"] == 0
    return app.test_client(), library.row("console.slp")


def test_browse_mixed_folder_and_filter_without_assigning_a_port(mixed):
    client, console = mixed

    def browse(path=""):
        return client.get(API + "/replays" + path).get_json()

    assert browse("/months")["months"] == [{"ym": "2026-01", "count": 2}, {"ym": "unknown", "count": 1}]
    page = browse("?month=2026-01&limit=1")
    assert page["total"] == 2
    game, = page["games"]
    assert game["id"] == console["id"]
    assert game["user_port"] is game["result"] is None
    assert [p["port"] for p in game["players"]] == [2, 4]
    assert browse("?month=2026-01&offset=1")["games"][0]["user_port"] == 1
    assert browse("?month=unknown")["total"] == 1
    assert browse("?result=offline")["total"] == 2
    assert browse("/months?result=offline&my_char=20")["months"] == [{"ym": "2026-01", "count": 1}]
    assert browse("?result=win")["total"] == 1
    assert browse("?result=loss")["total"] == 0
    assert browse("?opponent=ABC")["total"] == 0
    for side in ("my_char=20&opp_char=9", "my_char=9&opp_char=20"):
        query = "?" + side + "&stage=31&date=2026-01-09"
        assert browse("/months" + query)["months"] == [{"ym": "2026-01", "count": 1}]
        assert browse(query)["games"] == [game]
    assert browse("?my_char=20&opp_char=20")["total"] == 0
    assert browse("?my_char=20&date=2026-01-01")["total"] == 0
    for side in ("my_characters", "opp_characters"):
        assert 20 in {r["character"] for r in browse("/facets?scope=browser")[side]}
        assert 20 not in {r["character"] for r in browse("/facets")[side]}


def test_preexisting_index_needs_no_rescan(old_index, monkeypatch):
    monkeypatch.setattr(identity, "get_netplay_identity", lambda: {"connectCode": "FOOT#69"})
    monkeypatch.setattr(nucleome, "VAULT_ENABLED", False)
    app = Flask(__name__)
    app.register_blueprint(nucleome.nucleome_bp)
    client = app.test_client()
    expected = old_index.row("offline.slp")
    games = client.get(API + "/replays?result=offline").get_json()["games"]
    assert expected["id"] in {g["id"] for g in games}
    assert all(g["user_port"] is None and g["result"] is None for g in games)
    assert dict(old_index.row("offline.slp")) == dict(expected)
    assert client.get(API + "/replays?result=win").get_json()["total"] == 1


def test_watch_and_save_offline_range(mixed, monkeypatch, tmp_path):
    client, console = mixed
    found = client.get(CV + "/replays?my_char=9&opp_char=20&stage=31&month=2026-01").get_json()
    assert found["total"] == 1
    game, = found["games"]
    assert game["id"] == console["id"] and game["user_port"] is None
    assert client.get(CV + "/replays?stage=32").get_json()["total"] == 0
    assert client.get(API + f"/lite/slp/{game['id']}").data == Path(console["path"]).read_bytes()
    iso = tmp_path / "dummy.iso"
    iso.touch()
    calls = []
    monkeypatch.setattr(watch, "load_metadata", lambda: {})
    monkeypatch.setattr(watch.watch_mods, "start_job", lambda path, *a, **kw: calls.append(path) or "job")
    assert client.post(API + "/watch-mods/start", json={
        "game_id": game["id"], "isoPath": str(iso)}).get_json()["started"]
    assert calls == [console["path"]]
    clip = {"id": "clip", "game_id": game["id"], "start_frame": 10, "end_frame": 180}
    saved = client.post(CV + "/timelines", json={"name": "Local", "timeline": {"entries": [clip]}})
    assert saved.get_json()["timeline"]["entries"][0]["source_end"] == 600


def test_existing_offline_combo_available_to_editor_only(mixed):
    client, console = mixed
    with closing(indexer.connect()) as conn, conn:
        conn.execute("INSERT INTO combos(game_id,port,opp_port,start_frame,end_frame,moves) "
                     "VALUES(?,2,4,10,180,4)", (console["id"],))
        conn.execute("INSERT INTO combos(game_id,port,opp_port,code,opp_code,start_frame,end_frame,moves) "
                     "SELECT id,2,1,'ABC#1',NULL,10,180,4 FROM games WHERE path LIKE '%other.slp'")
    assert client.get(API + "/combos?mine=me").get_json()["total"] == 0
    assert client.get(API + "/combos?mine=vs").get_json()["total"] == 0
    rows = client.get(API + "/combos?mine=clips").get_json()["combos"]
    assert [c["game"]["id"] for c in rows] == [console["id"]]
