"""Replays recorded on a Wii, from the replay folder to the cloud upload.

Slippi Nintendont writes no connect codes, and a console switched off mid-game
leaves a file with raw length 0, no Game End and no metadata. Every replay here
is synthetic (console_replays.py)."""
import hashlib
import time
from contextlib import closing
from pathlib import Path

import pytest
from flask import Flask

from tests.backend.console_replays import PLAYERS, SHAPES, aged, console_replay
from tests.backend.test_slp_game_start_names import (NUCLEUS_PLAYERS, game_start,  # noqa: F401
                                                     library, metadata, replay)
from tests.backend.test_vault_raw_wiring import Transport, stored_slp
from tracker.cloud import vault_client, vault_raw, vault_sync
from tracker.combos import combo_index
from tracker.routes import nucleome
from tracker.stats.aggregate import compute_stats
from tracker.store import identity, indexer, slp_meta
from tracker.video import stage_items

API = "/api/nucleome/replays"
FOX, MARTH = 2, 9


@pytest.fixture
def console(library, monkeypatch):                                    # noqa: F811
    monkeypatch.setattr(identity, "get_netplay_identity", lambda: {"connectCode": "ONE#835"})
    monkeypatch.setattr(nucleome, "VAULT_ENABLED", False)
    # pytest can hand a later test the same folder, so the same database path
    monkeypatch.setattr(vault_raw, "_ensured_paths", set())
    monkeypatch.setattr(vault_sync, "_ensured_paths", set())
    app = Flask(__name__)
    app.register_blueprint(nucleome.nucleome_bp)
    library.client = app.test_client()

    def add(name, data, hours=24):
        library.add(name, data)
        aged(Path(library.folder) / name, hours)
    library.folder = identity._slippi_replay_folders()[0]
    library.put = add
    library.listed = lambda query="": library.client.get(API + query).get_json()["games"]
    library.mark = lambda marks: library.client.post(API + "/me", json={"marks": marks})
    return library


@pytest.mark.parametrize("shape", SHAPES)
def test_every_console_shape_is_listed_with_its_length_and_final_state(console, shape):
    console.put("game.slp", SHAPES[shape]())
    assert console.scan()["added"] == 1
    game, = console.listed()
    assert (game["last_frame"], game["duration_s"]) == (476, 10.0)
    assert [(p["port"], p["character"], p["code"]) for p in game["players"]] == [
        (2, FOX, None), (4, MARTH, None)]
    assert game["user_port"] is None and game["result"] is None
    path = console.row("game.slp")["path"]
    assert slp_meta.read_final_stocks(path) == {2: 4, 4: 3}
    assert slp_meta.read_final_state(path)[4] == {"stocks": 3, "percent": 40.0}
    assert len(combo_index._read_post_frames(path)[0]) == 600
    assert stage_items._read_raw_block(path) is not None


def test_a_recording_in_progress_waits_until_it_is_quiet(console):
    """The live file and the abandoned one hold the same bytes. Uploading the
    live one would leave half a game in the cloud under its own hash."""
    data = SHAPES["powered-off"]()
    console.put("game.slp", data, hours=0)
    assert console.scan()["failed"] == 1
    assert console.row("game.slp")["parse_error"] == slp_meta.UNFINISHED_ERROR
    assert console.listed() == []
    # nothing about the file changes from here on, only the time
    aged(console.row("game.slp")["path"])
    with closing(indexer.connect()) as conn, conn:
        conn.execute("UPDATE games SET mtime = ?", (Path(console.row("game.slp")["path"]).stat().st_mtime,))
    assert console.scan()["updated"] == 1
    assert len(console.listed()) == 1
    assert console.scan()["total"] == 0


def test_an_unfinished_file_without_a_frame_is_not_a_game(console):
    console.put("game.slp", console_replay(frames=0, end=False, finished=False))
    assert console.scan()["failed"] == 1
    assert console.scan()["total"] == 0          # and it is not tried forever


def test_games_an_older_version_indexed_without_a_length_get_one_once(console):
    console.put("game.slp", SHAPES["no-metadata"]())
    console.scan()
    with closing(indexer.connect()) as conn, conn:
        conn.execute("UPDATE games SET last_frame = NULL, duration_s = NULL, parse_basis = 'gs-names-1'")
    assert console.scan()["updated"] == 1
    assert console.listed()[0]["last_frame"] == 476
    assert console.scan()["total"] == 0


def test_the_event_walk_crosses_its_read_blocks(tmp_path, monkeypatch):
    """The last frame does not depend on where a 4 MB read happens to end."""
    path = tmp_path / "game.slp"
    path.write_bytes(SHAPES["no-metadata"]())
    data = path.read_bytes()

    class Short:
        def __init__(self, size): self.size, self.at = size, 0
        def seek(self, at): self.at = at
        def read(self, _n): return data[self.at:self.at + self.size]
    for size in (5, 97, 1000):
        end, why, last = slp_meta._events_end(Short(size), data[:4096], len(data))
        assert (end, why, last) == (len(data) - 1, None, 476)


def test_marking_a_port_scores_the_game_and_leaves_stats_alone(console):
    console.put("game.slp", console_replay())
    console.put("online.slp", replay(game_start(NUCLEUS_PLAYERS), metadata()))
    console.scan()
    with closing(indexer.connect()) as conn:
        before = compute_stats(conn, ["ONE#835"])
    gid, online = console.row("game.slp")["id"], console.row("online.slp")["id"]
    for port, result in ((2, "win"), (4, "loss")):
        assert console.mark({gid: port}).status_code == 200
        game = next(g for g in console.listed() if g["id"] == gid)
        assert (game["user_port"], game["result"]) == (port, result)
        assert gid in {g["id"] for g in console.listed(f"?result={result}")}
    assert [g["id"] for g in console.listed("?result=offline")] == [gid]
    with closing(indexer.connect()) as conn:
        assert compute_stats(conn, ["ONE#835"]) == before
    # a port nobody sat in, a game with codes, an unknown game: nothing changes
    for marks in ({gid: 1}, {online: 1}, {gid + 99: 2}, {gid: None, online: 1}, {}):
        assert console.mark(marks).status_code == 400
    assert console.row("game.slp")["me_port"] == 4
    assert console.mark({gid: None}).status_code == 200
    assert next(g for g in console.listed() if g["id"] == gid)["result"] is None


def test_the_same_character_is_offered_only_where_one_player_used_it(console):
    fox, marth, falco = ({"character": c} for c in (FOX, MARTH, 20))
    seats = lambda *ps: [dict(p, port=i + 1) for i, p in enumerate(ps)]           # noqa: E731
    games = {"first": PLAYERS, "again": seats(marth, fox), "ditto": seats(fox, fox),
             "cpu": seats(falco, dict(fox, type=1)), "without": seats(falco, marth)}
    for name, players in games.items():
        console.put(name + ".slp", replay(game_start(players, version=(3, 8, 0)), metadata()))
    console.put("online.slp", replay(game_start(
        [dict(p, character=FOX) for p in NUCLEUS_PLAYERS[:1]] + NUCLEUS_PLAYERS[1:]), metadata()))
    console.scan()
    ids = {name: str(console.row(name + ".slp")["id"]) for name in games}
    similar = console.mark({ids["first"]: 2}).get_json()["similar"]
    assert similar == {ids["again"]: 2}
    console.mark(similar)
    assert console.row("again.slp")["me_port"] == 2
    assert console.mark({ids["first"]: 2}).get_json()["similar"] == {}


def test_a_mark_survives_a_rescan_but_not_another_game_at_the_same_path(console):
    console.put("game.slp", console_replay())
    console.scan()
    console.mark({console.row("game.slp")["id"]: 2})
    console.put("game.slp", console_replay(), hours=2)      # copied again
    assert console.scan()["updated"] == 1
    assert console.row("game.slp")["me_port"] == 2
    console.put("game.slp", console_replay(players=[{"port": 2, "character": 20}, PLAYERS[1]]))
    console.scan()
    assert console.row("game.slp")["me_port"] is None


@pytest.mark.parametrize("shape", SHAPES)
def test_every_console_shape_uploads_whole_and_a_later_mark_follows(console, shape, monkeypatch):
    monkeypatch.setattr(vault_client, "_codes_for_sync", lambda *_: {"ONE#835"})
    data = SHAPES[shape]()
    console.put("game.slp", data)
    console.scan()
    gid = console.row("game.slp")["id"]
    with closing(indexer.connect()) as conn:
        cloud = Transport(monkeypatch)
        assert vault_client.sync_raw("token", conn=conn)["pushed"] == 1
        (_url, body), = cloud.puts
        assert stored_slp(body) == data
        meta = cloud.games[0]["meta"]
        assert cloud.games[0]["content_hash"] == hashlib.sha256(data).hexdigest()
        assert (meta["user_port"], meta["result"], meta["duration_s"]) == (None, None, 10.0)
        assert meta["end_stocks"] == {"2": 4, "4": 3}
        combo_index._store_game_combos(conn, console.row("game.slp"),
                                       combo_index.extract_combos(console.row("game.slp")["path"], [2, 4]))
        conn.commit()
        assert vault_client.commit_pending_combos("token", conn=conn)["refreshed"] == 1
        assert vault_client.commit_pending_combos("token", conn=conn)["refreshed"] == 0
        for port, result in ((2, "win"), (None, None)):
            console.mark({gid: port})
            assert vault_client.commit_pending_combos("token", conn=conn)["refreshed"] == 1
            sent = cloud.games[-1]["meta"]
            assert (sent["user_port"], sent["result"]) == (port, result)
            assert vault_client.commit_pending_combos("token", conn=conn)["refreshed"] == 0
        assert len(cloud.puts) == 1                          # the replay itself goes up once


def test_a_console_library_marked_in_one_go_fills_the_offline_stats(console, monkeypatch):
    """From files on disk to numbers: scan, mark_my_games, the Stats routes, and deep stats mined for the marked
    port. Online stays as it was."""
    from core import jobs
    from tracker.mcp.mark_games import mark_my_games
    monkeypatch.setattr(jobs, "_root_override", Path(console.folder) / "jobs")
    for n in range(3):
        console.put(f"local-{n}.slp", console_replay(frames=4000, players=[
            {"port": 2, "character": FOX}, {"port": 4, "character": MARTH}] if n else [
            {"port": 1, "character": MARTH}, {"port": 3, "character": FOX}]))
    assert console.scan()["added"] == 3
    done = mark_my_games(character="Fox", date="2026-01-09")
    assert done["marked"] == 3 and {g["port"] for g in done["games"]} == {2, 3}
    base = API.rsplit("/", 1)[0]
    assert console.client.get(f"{base}/stats").get_json()["overview"]["games"] == 0
    offline = console.client.get(f"{base}/stats?source=offline").get_json()
    assert offline["overview"]["games"] == 3 and offline["offline_games"] == {"marked": 3, "unmarked": 0}
    started = console.client.post(f"{base}/deep/start", json={"character": FOX, "source": "offline"}).get_json()
    deadline = time.monotonic() + 120
    while jobs.get(started["job_id"])["status"] in jobs.ACTIVE and time.monotonic() < deadline:
        time.sleep(0.05)
    pack = console.client.get(f"{base}/deep/pack?character={FOX}&source=offline").get_json()
    assert pack["n_games"] == 3 and pack["coverage"]["pending"] == 0
    assert console.client.get(f"{base}/deep/pack?character={FOX}").get_json().get("n_games") is None
