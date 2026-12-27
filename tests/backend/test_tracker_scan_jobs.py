"""The Tracker's long passes as jobs (core/jobs.py): the replay scan, the combo
pass and deep stats. A start answers with its job id, a second start while one
runs is refused with the running job, and a pass reports its counters at most
twice a second (tracker/store/pass_progress.py). Uses synthetic replays.
"""
import builtins
import os
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from flask import Flask

import tracker.routes.nucleome as bp_module
from core import jobs
from tests.backend.test_slp_game_start_names import game_start, metadata, replay
from tests.gated import needs
from tracker.cloud import vault_sync
from tracker.combos import combo_index
from tracker.stats import deep_stats
from tracker.store import backup, identity, indexer, pass_progress, scan_pool, unlocked_replay_folder
from tracker.store.pass_progress import PassProgress


# --- PassProgress -------------------------------------------------------------

class _Job:
    def __init__(self):
        self.sent = []

    def progress(self, fraction=None, detail=None, **extra):
        self.sent.append((fraction, detail, extra))


def test_a_pass_reports_at_most_every_half_second_unless_forced(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pass_progress.time, "monotonic", lambda: clock[0])
    job = _Job()
    progress = PassProgress(job, "games", failed=0)

    progress.report(total=10)                       # the first always goes
    progress.report(done=1)                         # 0 s later: held
    clock[0] += 0.4
    progress.report(done=2)                         # 0.4 s later: still held
    assert len(job.sent) == 1
    clock[0] += 0.1
    progress.report(done=3)                         # 0.5 s: goes, with the latest
    progress.add(failed=1)
    progress.report(force=True, done=4)             # forced: goes at once
    assert job.sent == [
        (0.0, "0 / 10 games", {"total": 10, "done": 0, "failed": 0}),
        (0.3, "3 / 10 games", {"total": 10, "done": 3, "failed": 0}),
        (0.4, "4 / 10 games", {"total": 10, "done": 4, "failed": 1}),
    ]
    assert progress.counts == {"total": 10, "done": 4, "failed": 1}


def test_a_pass_with_no_total_yet_is_indeterminate():
    job = _Job()
    PassProgress(job, "files").report(force=True, done=5)
    assert job.sent == [(None, None, {"total": 0, "done": 5})]


# --- the start routes -----------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "nucleome.db")
    # Pytest can reuse a temporary path after deleting a passing test's data.
    monkeypatch.setattr(indexer, "_initialized_paths", set())
    monkeypatch.setattr(jobs, "_jobs", {})
    monkeypatch.setattr(bp_module, "NUCLEOME_ENABLED", True)
    monkeypatch.setattr(identity, "_documents_dir", lambda: str(tmp_path))
    monkeypatch.setattr(identity, "read_launcher_settings", lambda: {})
    monkeypatch.setenv("NUCLEUS_PLAY", "0")
    monkeypatch.setattr(scan_pool, "run", lambda fn, *args: fn(*args))
    release = threading.Event()
    app = Flask(__name__)
    app.register_blueprint(bp_module.nucleome_bp)
    test_client = app.test_client()
    test_client.release = release
    yield test_client
    release.set()


def _held(release):
    """A pass body that runs until the test lets it go."""
    def body(job, *_args):
        release.wait(5)
        return {}
    return body


def _wait(job_id):
    deadline = time.time() + 5
    while time.time() < deadline:
        record = jobs.get(job_id)
        if record and record["status"] in jobs.FINAL:
            return record
        time.sleep(0.01)
    raise AssertionError(jobs.get(job_id))


def test_a_replay_scan_answers_its_job_and_a_second_start_names_the_running_one(
        client, tmp_path, monkeypatch):
    seen = []

    def scan(job):
        with closing(indexer.connect()) as conn:
            seen.extend(f["path"] for f in identity.replay_folders(conn))
        client.release.wait(5)
        return {}
    monkeypatch.setattr(indexer, "_scan", scan)
    replays = tmp_path / "Slippi"
    replays.mkdir()

    first = client.post("/api/nucleome/replays/scan")
    assert first.status_code == 200
    body = first.get_json()
    assert body["started"] is True
    job_id = body["job_id"]
    assert jobs.get(job_id)["kind"] == indexer.SCAN_KIND

    second = client.post("/api/nucleome/replays/scan")
    assert second.status_code == 409
    assert second.get_json()["job_id"] == job_id
    remove = client.post("/api/nucleome/replays/folders", json={"action": "remove", "path": str(replays),
                                                               "keep_games": True})
    assert remove.status_code == 409 and remove.json["job_id"] == job_id
    client.release.set()
    assert _wait(job_id)["status"] == "done"
    assert seen == [str(replays)]


def test_adding_a_missing_replay_folder_starts_nothing(client, tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "start_scan", lambda: pytest.fail("started a scan"))
    response = client.post("/api/nucleome/replays/folders", json={"action": "add", "path": str(tmp_path / "gone")})
    assert response.status_code == 400
    assert jobs.list_jobs(kind=indexer.SCAN_KIND) == []


def _write_game(path, frame=600):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(replay(game_start([{"port": 1}, {"port": 2}]), metadata(last_frame=frame)))
    return path


def _scan_result(response):
    assert response.status_code == 200, response.json
    record = _wait(response.json["job_id"])
    assert record["status"] == "done", record
    return record["result"]


def _games():
    with closing(indexer.connect()) as conn:
        return dict(conn.execute("SELECT path, id FROM games WHERE parse_ok=1"))


def _attach_history(conn, game_id, path):
    vault_sync.ensure_schema(conn)
    conn.execute("INSERT INTO combos(game_id, port, opp_port, start_frame, end_frame) VALUES(?,1,2,100,200)",
                 (game_id,))
    conn.execute("INSERT INTO clip_refs(ref, game_id, start_frame, end_frame) VALUES('clip',?,100,200)", (game_id,))
    conn.execute("INSERT INTO vault_objects(game_id, content_hash, deriver, bytes) VALUES(?,'test','test',1)",
                 (game_id,))
    conn.execute("INSERT INTO vault_shared_links(url, game_id, shared_at) VALUES('test-url',?,'today')", (game_id,))
    conn.execute("INSERT INTO vault_hashes(path, mtime, size, sha) VALUES(?,1,1,'test')", (path,))
    indexer.kv_set(conn, f"stocks:{game_id}", {"test": True})


def _history(game_id):
    with closing(indexer.connect()) as conn:
        return {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} WHERE game_id=?", (game_id,))]
                for table in ("combos", "clip_refs", "vault_objects", "vault_shared_links")}


def test_two_folders_are_scanned_even_when_their_replays_are_identical(client, tmp_path):
    first = _write_game(tmp_path / "Slippi" / "first.slp")
    archive = tmp_path / "Archive"
    second = _write_game(archive / "Month" / "same-game.SLP")
    assert first.read_bytes() == second.read_bytes()

    added = client.post("/api/nucleome/replays/folders", json={"action": "add", "path": str(archive)})
    assert _scan_result(added)["added"] == 2
    assert set(_games()) == {str(first), str(second)}
    rescan = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert rescan["added"] == rescan["updated"] == rescan["removed"] == 0


def test_overlapping_folders_index_a_replay_once(client, tmp_path, monkeypatch):
    parent = tmp_path / "Slippi"
    child = parent / "Tournament"
    first = _write_game(parent / "first.slp")
    game = _write_game(child / "game.slp")
    # On Windows the automatic parent and the picked child use different separators.
    monkeypatch.setattr(identity, "read_launcher_settings",
                        lambda: {"settings": {"rootSlpPath": parent.as_posix()}})
    route = "/api/nucleome/replays/folders"
    assert _scan_result(client.post(route, json={"action": "add", "path": str(child)}))["added"] == 2
    before = {identity.replay_path_key(path): gid for path, gid in _games().items()}
    assert before.keys() == {identity.replay_path_key(first), identity.replay_path_key(game)}

    result = client.post(route, json={"action": "remove", "path": str(child), "keep_games": False})
    assert result.status_code == 200
    assert list(_games().values()) == [before[identity.replay_path_key(first)]]
    assert game.is_file()
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 1


def test_case_sensitive_replay_names_keep_separate_rows(client, tmp_path, monkeypatch):
    folder = tmp_path / "Slippi"
    folder.mkdir()
    if os.name == "nt":
        subprocess.run(["fsutil", "file", "setCaseSensitiveInfo", str(folder), "enable"],
                       capture_output=True)
    lower = _write_game(folder / "example.slp", frame=600)
    upper = folder / "Example.slp"
    scan_url = "/api/nucleome/replays/scan"
    assert _scan_result(client.post(scan_url))["added"] == 1
    before = _games()

    if upper.exists():
        # Simulate a case-sensitive listing and lookup on volumes that cannot create it.
        twin = _write_game(tmp_path / "twin.slp", frame=700)
        entries = {}
        for name, source in ((upper, twin), (lower, lower)):
            info = source.stat()
            entries[str(name)] = (info.st_mtime, info.st_size)
        monkeypatch.setattr(indexer, "_replay_inventory", lambda _folder: (entries, [], False))
        realpath = os.path.realpath

        def resolve(path, **kwargs):
            if os.fspath(path) == str(upper):
                return os.path.join(realpath(upper.parent, **kwargs), upper.name)
            return realpath(path, **kwargs)

        monkeypatch.setattr(os.path, "realpath", resolve)
        monkeypatch.setattr(scan_pool, "run", lambda fn, path: fn(twin if path == str(upper) else path))
    else:
        _write_game(upper, frame=700)

    result = _scan_result(client.post(scan_url))
    assert (result["added"], result["updated"], result["removed"]) == (1, 0, 0)
    assert _games()[str(lower)] == before[str(lower)]
    with closing(indexer.connect()) as conn:
        assert dict(conn.execute("SELECT path, last_frame FROM games")) == {
            str(lower): 600, str(upper): 700,
        }
    result = _scan_result(client.post(scan_url))
    assert result["added"] == result["updated"] == result["removed"] == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows folder path aliases")
def test_a_differently_cased_root_matches_existing_rows(client, tmp_path, monkeypatch):
    folder = tmp_path / "Slippi"
    game = _write_game(folder / "game.slp")
    removed = _write_game(folder / "removed.slp")
    scan_url = "/api/nucleome/replays/scan"
    assert _scan_result(client.post(scan_url))["added"] == 2
    before = _games()

    alias = str(folder.with_name("sLiPpI"))
    monkeypatch.setattr(identity, "read_launcher_settings",
                        lambda: {"settings": {"rootSlpPath": alias}})
    stamp = game.stat()
    os.utime(game, (stamp.st_atime, stamp.st_mtime + 10))
    removed.unlink()
    result = _scan_result(client.post(scan_url))
    assert (result["added"], result["updated"], result["removed"]) == (0, 1, 1)
    assert _games() == {str(game): before[str(game)]}


@pytest.mark.parametrize("disconnect", [True, False])
def test_missing_or_empty_folder_keeps_games_while_another_folder_is_pruned(client, tmp_path, disconnect):
    slippi = tmp_path / "Slippi"
    kept = _write_game(slippi / "kept.slp")
    archive = tmp_path / "Archive"
    survivor = _write_game(archive / "survivor.slp")
    removed = _write_game(archive / "removed.slp")
    added = client.post("/api/nucleome/replays/folders", json={"action": "add", "path": str(archive)})
    assert _scan_result(added)["added"] == 3
    original = _games()

    if disconnect:
        slippi.rename(tmp_path / "Disconnected")
    else:
        kept.unlink()
        (slippi / "readme.txt").touch()
    removed.unlink()

    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["removed"] == 1
    assert ("is missing" if disconnect else "appears empty") in result["warning"]
    assert _games() == {str(kept): original[str(kept)], str(survivor): original[str(survivor)]}
    [primary, extra] = client.get("/api/nucleome/replays/folders").json["folders"]
    assert not primary["available"] and extra["available"]

    _write_game(kept)
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["warning"] is None
    assert client.get("/api/nucleome/replays/folders").json["folders"][0]["available"]
    assert _games()[str(kept)] == original[str(kept)]


def test_removing_a_folder_keeps_its_games_even_after_rescan(client, tmp_path):
    _write_game(tmp_path / "Slippi" / "first.slp")
    archive = tmp_path / "Archive"
    game = _write_game(archive / "game.slp")
    folder_url = "/api/nucleome/replays/folders"
    assert _scan_result(client.post(folder_url, json={"action": "add", "path": str(archive)}))["added"] == 2
    before = _games()
    removed = client.post(folder_url, json={"action": "remove", "path": str(archive), "keep_games": True})
    assert removed.status_code == 200 and removed.json["job_id"] is None
    assert all(f["path"] != str(archive) for f in removed.json["folders"])
    game.unlink()
    _write_game(archive / "new.slp")
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["added"] == result["removed"] == 0
    assert _games() == before


def test_forgetting_a_missing_folder_deletes_its_games_and_attached_history(client, tmp_path):
    first = _write_game(tmp_path / "Slippi" / "first.slp")
    archive = tmp_path / "Archive"
    game = _write_game(archive / "Month" / "game.slp")
    with closing(indexer.connect()) as conn:
        indexer.kv_set(conn, identity.LEGACY_REPLAY_ROOT_KEY, archive.as_posix())
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 2
    before = _games()
    path = os.path.join(archive.as_posix(), "Month", game.name)
    gid = before[path]
    with closing(indexer.connect()) as conn:
        _attach_history(conn, gid, path)
    offline = tmp_path / "Disconnected"
    archive.rename(offline)

    route = "/api/nucleome/replays/folders"
    payload = {"action": "remove", "path": str(archive)}
    assert client.post(route, json=payload).status_code == 400
    assert _games() == before and all(_history(gid).values())
    removed = client.post(route, json={**payload, "keep_games": False})
    assert removed.status_code == 200 and removed.json["job_id"] is None
    assert [f["path"] for f in removed.json["folders"]] == [str(first.parent)]
    assert _games() == {str(first): before[str(first)]}
    assert not any(_history(gid).values())
    with closing(indexer.connect()) as conn:
        assert indexer.kv_get(conn, f"stocks:{gid}") is None
        assert indexer.kv_get(conn, identity.LEGACY_REPLAY_ROOT_KEY) is None
        assert conn.execute("SELECT COUNT(*) FROM game_players WHERE game_id=?", (gid,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM vault_hashes").fetchone()[0] == 0
    assert (offline / "Month" / game.name).is_file()


def test_an_upgraded_single_folder_user_keeps_their_path_and_history(client, tmp_path):
    chosen = tmp_path / "My Replays"
    game = _write_game(chosen / "game.slp")
    (tmp_path / "Archive").mkdir()
    # The old scanner used exactly this spelling for its root and file paths.
    legacy_root = (tmp_path / "Archive" / ".." / chosen.name).as_posix()
    legacy_path = f"{legacy_root}/{game.name}"
    with closing(indexer.connect()) as conn, conn:
        indexer.kv_set(conn, identity.LEGACY_REPLAY_ROOT_KEY, legacy_root)
        stat = game.stat()
        parsed, error = indexer.parse_for_index(legacy_path)
        game_id = indexer._upsert_game(conn, legacy_path, stat.st_mtime, stat.st_size, parsed, error)
        _attach_history(conn, game_id, legacy_path)
    history = _history(game_id)

    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["added"] == result["updated"] == result["removed"] == 0
    assert _games() == {legacy_path: game_id}
    assert _history(game_id) == history

    offline = tmp_path / "Disconnected"
    chosen.rename(offline)
    assert "is missing" in _scan_result(client.post("/api/nucleome/replays/scan"))["warning"]
    offline.rename(chosen)
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 0
    assert _games() == {legacy_path: game_id} and _history(game_id) == history

    os.utime(game, (stat.st_atime, stat.st_mtime + 10))
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["updated"] == 1 and result["added"] == result["removed"] == 0
    assert _games() == {legacy_path: game_id}
    assert _history(game_id) == {**history, "vault_objects": []}


def test_game_delete_guard_blocks_older_scan_and_allows_current_pruning(client, tmp_path):
    first = _write_game(tmp_path / "Slippi" / "first.slp")
    archive = tmp_path / "Archive"
    game = _write_game(archive / "game.slp")
    _write_game(archive / "survivor.slp")
    route = "/api/nucleome/replays/folders"
    assert _scan_result(client.post(route, json={"action": "add", "path": str(archive)}))["added"] == 3
    before = _games()
    gid = before[str(game)]
    with closing(indexer.connect()) as conn:
        _attach_history(conn, gid, str(game))
        conn.execute(f"DROP TRIGGER {backup.GAME_DELETE_GUARD}")
    # Reopening also heals a missing guard when the schema is already cached.
    indexer.connect().close()
    history = _history(gid)
    with closing(sqlite3.connect(indexer.DB_PATH)) as older:
        older.execute("PRAGMA foreign_keys=ON")
        omitted_by_old_scan = [(path,) for path in before if path != str(first)]
        with pytest.raises(sqlite3.OperationalError, match=backup.GAME_DELETE_AUTH), older:
            older.executemany("DELETE FROM games WHERE path=?", omitted_by_old_scan)
    assert _games() == before and _history(gid) == history

    game.unlink()
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["removed"] == 1
    assert str(game) not in _games()
    history = _history(gid)
    assert all(not history[table] for table in ("combos", "clip_refs", "vault_objects"))


@needs("play")
def test_slippi_and_unlocked_are_automatic_folders(client, tmp_path, monkeypatch):
    from play import shelf

    monkeypatch.setenv("NUCLEUS_PLAY", "1")
    monkeypatch.setattr(shelf, "play_root", lambda: tmp_path / "Play")
    launcher = _write_game(tmp_path / "Launcher" / "game.slp")
    unlocked = _write_game(shelf.data_dir({"id": shelf.RETAIL_ID}) / shelf.REPLAY_DIR / "game.slp")
    monkeypatch.setattr(identity, "read_launcher_settings",
                        lambda: {"settings": {"rootSlpPath": str(launcher.parent)}})
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 2
    assert set(_games()) == {str(launcher), str(unlocked)}
    folders = client.get("/api/nucleome/replays/folders").json["folders"]
    assert [(f["source"], f["path"]) for f in folders] == [
        ("slippi", str(launcher.parent)), ("unlocked", str(unlocked.parent))]


@needs("play")
def test_unlocked_folder_is_listed_only_when_the_game_saves_there(client, tmp_path, monkeypatch):
    from play import shelf

    monkeypatch.setenv("NUCLEUS_PLAY", "1")
    monkeypatch.setattr(shelf, "play_root", lambda: tmp_path / "Play")
    own = shelf.data_dir({"id": shelf.RETAIL_ID}) / shelf.REPLAY_DIR
    launcher = tmp_path / "Launcher"
    launcher.mkdir()
    monkeypatch.setattr(identity, "read_launcher_settings",
                        lambda: {"settings": {"rootSlpPath": str(launcher)}})
    sources = lambda: [(f["source"], f["path"]) for f in client.get("/api/nucleome/replays/folders").json["folders"]]
    # The game saves to the Slippi folder: its own, never created, is not listed.
    assert sources() == [("slippi", str(launcher))]
    # No Slippi folder: the game keeps its replays in its own folder, so that is listed.
    launcher.rmdir()
    monkeypatch.setattr(identity, "_documents_dir", lambda: str(tmp_path / "Documents"))
    assert ("unlocked", str(own)) in sources()


CHOSEN = "Nucleus Unlocked (chosen folder)"


@pytest.fixture
def play_settings(client, tmp_path, monkeypatch):
    """Play on, its folder in tmp_path, a Slippi folder, and a writer for the game's shared settings file."""
    from play import shelf

    monkeypatch.setenv("NUCLEUS_PLAY", "1")
    monkeypatch.setattr(shelf, "play_root", lambda: tmp_path / "Play")
    (tmp_path / "Slippi").mkdir(exist_ok=True)

    def write(*lines, path=None):
        _write_settings(path or shelf.game_settings_file(), *lines)

    # What GetDriveTypeW answers for a drive root, where a test says so (Windows).
    write.drives = drives = {}
    real = unlocked_replay_folder.drive_type
    monkeypatch.setattr(unlocked_replay_folder, "drive_type",
                        lambda root: drives[root.upper()] if root.upper() in drives else real(root))
    return write


@pytest.fixture
def standalone_settings(client, tmp_path, monkeypatch):
    """A Nucleus Unlocked started outside Nucleus: LOCALAPPDATA (XDG_DATA_HOME off Windows) in tmp_path,
    a Slippi folder, and a writer for the settings file the client keeps there. Play stays as `client`
    leaves it, off, unless the test also takes play_settings."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    (tmp_path / "Slippi").mkdir(exist_ok=True)
    path = Path(unlocked_replay_folder.standalone_settings_file())
    assert tmp_path in path.parents
    return lambda *lines: _write_settings(path, *lines)


def _write_settings(path, *lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(line + "\n" for line in ("volume 70", *lines)).encode("utf-8"))


def _sources(client):
    return [(f["source"], f["path"]) for f in client.get("/api/nucleome/replays/folders").json["folders"]]


@needs("play")
def test_nothing_saved_adds_no_chosen_folder(client, tmp_path, play_settings):
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    play_settings("replay_month_folders 1")
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    play_settings("replay_folder")                              # empty: the launch folder
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]


@needs("play")
def test_a_chosen_folder_is_a_source_and_its_month_folders_are_scanned(client, tmp_path, play_settings):
    chosen = tmp_path / "Melee Replays"
    flat = _write_game(chosen / "Game_20261130T120000.slp")
    monthly = _write_game(chosen / "2026-11" / "Game_20261130T130000.slp", frame=700)
    play_settings(f"replay_folder {chosen}", "replay_month_folders 1")
    folders = client.get("/api/nucleome/replays/folders").json["folders"]
    assert folders == [
        {"path": str(tmp_path / "Slippi"), "source": "slippi", "name": "Slippi Launcher", "available": True},
        {"path": str(chosen), "source": "chosen", "name": CHOSEN, "available": True}]
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["added"] == 2 and result["warning"] is None
    assert set(_games()) == {str(flat), str(monthly)}
    # It follows the game's setting: it cannot be removed here.
    removed = client.post("/api/nucleome/replays/folders", json={"action": "remove", "path": str(chosen),
                                                                 "keep_games": True})
    assert removed.status_code == 400


@needs("play")
def test_a_chosen_folder_inside_a_listed_one_is_not_doubled(client, tmp_path, play_settings):
    inside = tmp_path / "Slippi" / "Chosen"
    game = _write_game(inside / "2026-11" / "game.slp")
    play_settings(f"replay_folder {inside}")
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    play_settings(f"replay_folder {tmp_path / 'Slippi'}")       # the Slippi folder itself
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    archive = tmp_path / "Archive"
    archive.mkdir()
    added = client.post("/api/nucleome/replays/folders", json={"action": "add", "path": str(archive)})
    _scan_result(added)
    play_settings(f"replay_folder {archive / 'Chosen'}")
    (archive / "Chosen").mkdir()
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi")), ("added", str(archive))]
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 0
    assert set(_games()) == {str(game)}


@needs("play")
def test_a_project_profile_has_its_own_chosen_folder(client, tmp_path, play_settings):
    from play import shelf

    shared, own = tmp_path / "Shared replays", tmp_path / "Project replays"
    shared.mkdir()
    game = _write_game(own / "game.slp")
    play_settings(f"replay_folder {shared}")
    entry_id, _ = shelf.reserve()
    entry = shelf.add({"id": entry_id, "name": "Project game", "projectKey": "project-1", "disc": {"kind": "retail"}})
    play_settings(f"replay_folder {own}", path=shelf.project_profile(entry) / shelf.GAME_SETTINGS_FILE)
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi")), ("chosen", str(shared)), ("chosen", str(own))]
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 1
    assert set(_games()) == {str(game)}


@needs("play")
def test_a_missing_chosen_folder_is_skipped_quietly_and_comes_back(client, tmp_path, play_settings):
    drive = tmp_path / "USB"
    chosen = drive / "Replays"
    game = _write_game(chosen / "game.slp")
    play_settings(f"replay_folder {chosen}")
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 1
    unplugged = tmp_path / "unplugged"
    drive.rename(unplugged)                                     # the drive is gone
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert (result["removed"], result["warning"]) == (0, None)
    assert set(_games()) == {str(game)}                         # its games are kept
    unplugged.rename(drive)                                     # and back
    assert ("chosen", str(chosen)) in _sources(client)
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert (result["added"], result["removed"], result["warning"]) == (0, 0, None)
    assert set(_games()) == {str(game)}


@needs("play")
@pytest.mark.skipif(os.name != "nt", reason="Windows drive letters")
def test_a_chosen_folder_on_a_drive_that_is_not_there_is_skipped(client, tmp_path, play_settings):
    chosen = tmp_path / "Replays"
    _write_game(chosen / "game.slp")
    play_settings(f"replay_folder {chosen}")
    root = chosen.anchor.upper()
    for kind in (1, 0, 4):            # no root (unplugged), unknown, a network drive
        play_settings.drives[root] = kind
        assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    del play_settings.drives[root]
    assert ("chosen", str(chosen)) in _sources(client)


@needs("play")
@pytest.mark.parametrize("value", ["Replays", "./Replays", "{folder}\rmore", "\\\\host\\share", "//host/share"])
def test_a_value_the_game_refuses_is_ignored(client, tmp_path, play_settings, monkeypatch, value):
    folder = tmp_path / "Replays"
    _write_game(folder / "game.slp")
    _write_game(folder / "more" / "game.slp")
    monkeypatch.chdir(tmp_path)
    play_settings("replay_folder " + value.format(folder=folder))
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 0


def test_a_folder_chosen_in_a_start_outside_nucleus_is_a_source_without_play(
        client, tmp_path, standalone_settings):
    chosen = tmp_path / "Standalone replays"
    game = _write_game(chosen / "2026-11" / "game.slp")
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    standalone_settings(f"replay_folder {chosen}", "replay_month_folders 1")
    folders = client.get("/api/nucleome/replays/folders").json["folders"]
    assert folders == [
        {"path": str(tmp_path / "Slippi"), "source": "slippi", "name": "Slippi Launcher", "available": True},
        {"path": str(chosen), "source": "chosen", "name": CHOSEN, "available": True}]
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["added"] == 1 and result["warning"] is None
    assert set(_games()) == {str(game)}
    standalone_settings(f"replay_folder {tmp_path / 'Slippi' / 'Inside'}")   # inside a listed folder
    (tmp_path / "Slippi" / "Inside").mkdir()
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]
    standalone_settings("replay_folder Replays")                              # one the game refuses
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi"))]


@needs("play")
def test_play_and_a_start_outside_nucleus_naming_one_folder_list_it_once(
        client, tmp_path, play_settings, standalone_settings):
    chosen, other = tmp_path / "Melee Replays", tmp_path / "Standalone replays"
    chosen.mkdir()
    other.mkdir()
    play_settings(f"replay_folder {chosen}")
    standalone_settings(f"replay_folder {chosen}")
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi")), ("chosen", str(chosen))]
    standalone_settings(f"replay_folder {other}")
    assert _sources(client) == [("slippi", str(tmp_path / "Slippi")), ("chosen", str(chosen)), ("chosen", str(other))]


@needs("play")
@pytest.mark.parametrize("play_has", ["child", "parent"])
def test_nested_chosen_folders_list_only_the_outer_one_whatever_the_order(
        client, tmp_path, play_settings, standalone_settings, play_has):
    parent = tmp_path / "Parent"
    child = parent / "Child"
    game = _write_game(child / "2026-11" / "game.slp")
    # The parent as a player may type it: another case on Windows, and a trailing separator.
    typed = (str(parent).upper() if os.name == "nt" else str(parent)) + os.sep
    play_settings(f"replay_folder {child if play_has == 'child' else typed}")
    standalone_settings(f"replay_folder {typed if play_has == 'child' else child}")
    sources = _sources(client)
    assert [source for source, _path in sources] == ["slippi", "chosen"]
    assert os.path.normcase(os.path.normpath(sources[1][1])) == os.path.normcase(str(parent))
    with closing(indexer.connect()) as conn:                    # the roots the scan walks: Child is not one
        roots = [f["path"] for f in identity.replay_folders(conn, check_availability=False)]
    assert roots == [str(tmp_path / "Slippi"), sources[1][1]]
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 1
    # Found once, under the folder as it was typed (paths keep their root's spelling).
    assert [os.path.normcase(path) for path in _games()] == [os.path.normcase(str(game))]


@pytest.mark.parametrize("path", [r"\\host\share", r"\??\UNC\host@SSL\share", "C:relative", "./relative"])
def test_request_path_gate_runs_before_disk_checks(client, monkeypatch, path):
    monkeypatch.setattr(identity, "check_replay_folder", lambda *_: pytest.fail("probed a refused path"))
    response = client.post("/api/nucleome/replays/folders", json={"action": "add", "path": path})
    assert response.status_code == 400
    assert response.json["code"] == "not_a_local_path" and response.json["field"] == "path"


def test_saved_paths_pass_the_gate_before_disk_checks(client, tmp_path, monkeypatch):
    bad = r"\\host\share"
    monkeypatch.setattr(identity, "read_launcher_settings", lambda: {"settings": {"rootSlpPath": bad}})
    with closing(indexer.connect()) as conn:
        indexer.kv_set(conn, identity.LEGACY_REPLAY_ROOT_KEY, bad)
        assert [f["path"] for f in identity.replay_folders(conn)] == [str(tmp_path / "Slippi")]
        indexer.kv_set(conn, identity.REPLAY_FOLDERS_KEY, [bad, "relative"])
    real_lstat = Path.lstat
    valid = tmp_path / "Slippi"

    def lstat(path):
        assert path == valid or path in valid.parents, path
        return real_lstat(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", lstat)
        assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows junctions")
def test_junctions_are_skipped_before_enumeration(client, tmp_path, monkeypatch):
    root = tmp_path / "Slippi"
    game = _write_game(root / "game.slp")
    for link in (root / "junction", tmp_path / "Alias"):
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(root)], check=True, capture_output=True)
    scandir = os.scandir
    visited = []

    def record(path):
        visited.append(Path(path))
        return scandir(path)

    with monkeypatch.context() as patch:
        patch.setattr(indexer.os, "scandir", record)
        result = _scan_result(client.post("/api/nucleome/replays/scan"))
    # The scan also clears old unpacked .slpz copies from its own cache folder.
    assert [path for path in visited if path.name != "slpz_cache"] == [root]
    assert "junction" in result["warning"] and _games().keys() == {str(game)}
    for path in (tmp_path / "Alias", tmp_path / "Alias" / "nested"):
        response = client.post("/api/nucleome/replays/folders", json={"action": "add", "path": str(path)})
        assert response.status_code == 400 and "junction" in response.json["error"]


def test_symbolic_links_are_skipped(client, tmp_path):
    root = tmp_path / "Slippi"
    root.mkdir()
    game = _write_game(tmp_path / "Outside" / "game.slp")
    try:
        (root / "link.slp").symlink_to(game)
        (root / "link").symlink_to(game.parent, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"Creating symbolic links is unavailable: {error}")
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["added"] == result["failed"] == 0
    assert "Skipped linked replay path" in result["warning"]


def test_partial_scan_warns_and_keeps_games_in_unreadable_subfolders(client, tmp_path, monkeypatch):
    root = tmp_path / "Slippi"
    private = root / "Unreadable"
    _write_game(root / "visible.slp")
    _write_game(private / "inaccessible.slp")
    assert _scan_result(client.post("/api/nucleome/replays/scan"))["added"] == 2
    before = _games()
    scandir = os.scandir

    def restricted(path):
        if Path(path) == private:
            raise PermissionError("cannot list Unreadable")
        return scandir(path)

    with monkeypatch.context() as patch:
        patch.setattr(indexer.os, "scandir", restricted)
        result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert "cannot list Unreadable" in result["warning"] and result["removed"] == 0
    assert _games() == before
    assert client.get("/api/nucleome/replays/folders").json["folders"][0]["available"]


def test_file_open_failure_warns_and_protects_only_the_affected_folder(client, tmp_path, monkeypatch):
    root = tmp_path / "Slippi"
    archive = tmp_path / "Archive"
    changed = _write_game(root / "changed.slp")
    hidden = _write_game(root / "absent.slp")
    removed = _write_game(archive / "removed.slp")
    _write_game(archive / "survivor.slp")
    assert _scan_result(client.post("/api/nucleome/replays/folders",
                                    json={"action": "add", "path": str(archive)}))["added"] == 4
    before = _games()
    hidden.unlink()
    removed.unlink()
    _write_game(changed, frame=2160)
    open_file = builtins.open

    def restricted(path, *args, **kwargs):
        if path == str(changed):
            raise PermissionError("file open denied")
        return open_file(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", restricted)
        result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert "file open denied" in result["warning"] and str(changed) in result["warning"]
    assert result["failed"] == result["removed"] == 1
    before.pop(str(removed))
    assert _games() == before
    result = _scan_result(client.post("/api/nucleome/replays/scan"))
    assert result["warning"] is None and result["updated"] == result["removed"] == 1
    assert _games()[str(changed)] == before[str(changed)]


def test_a_combo_pass_answers_its_job_and_a_second_start_names_the_running_one(
        client, monkeypatch):
    monkeypatch.setattr(combo_index, "_scan", _held(client.release))
    first = client.post("/api/nucleome/combos/scan")
    assert first.status_code == 200
    job_id = first.get_json()["job_id"]
    assert jobs.get(job_id)["kind"] == combo_index.SCAN_KIND

    second = client.post("/api/nucleome/combos/scan")
    assert second.status_code == 409
    assert second.get_json()["job_id"] == job_id
    client.release.set()
    assert _wait(job_id)["status"] == "done"


def test_deep_stats_answers_its_job_and_a_busy_start_carries_the_running_record(
        client, monkeypatch):
    monkeypatch.setitem(sys.modules, "peppi_py", sys.modules.get("peppi_py") or object())
    monkeypatch.setattr(deep_stats, "_mine", _held(client.release))
    first = client.post("/api/nucleome/deep/start", json={"character": 20})
    assert first.status_code == 200
    job_id = first.get_json()["job_id"]
    assert jobs.get(job_id)["params"] == {"character": 20, "source": "online"}
    assert deep_stats.active_mining()["id"] == job_id

    second = client.post("/api/nucleome/deep/start", json={"character": 2})
    assert second.status_code == 409
    body = second.get_json()
    assert body["started"] is False and "already running" in body["reason"]
    assert body["job"]["id"] == job_id and body["job"]["status"] == "running"
    client.release.set()
    assert _wait(job_id)["status"] == "done"
    assert deep_stats.active_mining() is None



def test_a_combo_pass_ends_with_its_counts_as_the_job_result(client, tmp_path, monkeypatch):
    """The counters the window showed while it ran are the record's result."""
    from tracker.store import scan_pool
    present = tmp_path / "game.slp"
    present.write_bytes(b"slp")
    broken = tmp_path / "broken.slp"
    broken.write_bytes(b"slp")
    games = [{"id": n, "path": str(path), "mtime": 1.0, "players": "[]"}
             for n, path in enumerate((present, broken, tmp_path / "gone.slp"), start=1)]
    monkeypatch.setattr(combo_index, "_ensure_frame_basis", lambda conn: None)
    monkeypatch.setattr(combo_index, "_candidates", lambda conn: games)
    monkeypatch.setattr(combo_index, "_store_game_combos", lambda conn, game, extracted: None)
    combos = [{"moves": [1, 2, 3, 4]}, {"moves": [1, 2]}]
    monkeypatch.setattr(scan_pool, "run", lambda fn, path, ports: (
        (combos, None) if path == str(present) else (None, "peppi: truncated replay")))

    record = jobs.run_inline(combo_index.SCAN_KIND, combo_index._scan)
    assert record["status"] == "done"
    assert record["result"] == {"total": 3, "done": 3, "found": 1, "failed": 1}
    assert record["extra"] == record["result"]
    assert record["progress"] == 1.0
