"""CPU and practice games are not uploaded to the cloud vault, unless the
user shares one by id. Ones uploaded before this rule still count as up."""
import sqlite3

from tracker.cloud import vault_raw, vault_sync
from tracker.store.slp_meta import PLAYER_TYPE_CPU, PLAYER_TYPE_HUMAN

HUMAN, CPU = PLAYER_TYPE_HUMAN, PLAYER_TYPE_CPU


def _db(games):
    """games: {id: [player types]}"""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE games (
        id INTEGER PRIMARY KEY, path TEXT, mtime REAL, size INTEGER,
        duration_s REAL, parse_ok INTEGER, start_at TEXT, players TEXT)""")
    conn.execute("CREATE TABLE game_players (game_id INTEGER, port INTEGER, type INTEGER)")
    conn.executescript(vault_sync.SCHEMA)
    for gid, types in games.items():
        conn.execute("INSERT INTO games VALUES (?,?,?,?,?,1,?,'[]')",
                     (gid, f"g{gid}.slp", 1.0, 10, 60.0, f"2020-01-{gid:02d}T00:00:00Z"))
        for port, kind in enumerate(types):
            conn.execute("INSERT INTO game_players VALUES (?,?,?)", (gid, port, kind))
    return conn


GAMES = {1: [HUMAN, HUMAN],             # a real game
         2: [HUMAN, CPU],               # against a CPU
         3: [HUMAN],                    # solo practice
         4: [HUMAN, HUMAN, CPU, CPU],   # two people and two CPUs
         5: [HUMAN, HUMAN, HUMAN, HUMAN]}


def _ids(rows):
    return sorted(r["id"] for r in rows)


def test_practice_games_are_not_planned():
    conn = _db(GAMES)
    assert _ids(vault_sync.plan(conn)) == [1, 5]
    assert _ids(vault_raw.plan_raw(conn)) == [1, 5]


def test_a_practice_game_shared_by_id_still_uploads():
    conn = _db(GAMES)
    assert _ids(vault_sync.plan(conn, game_ids=[2])) == [2]
    assert _ids(vault_raw.plan_raw(conn, game_ids=[3])) == [3]


def test_status_does_not_call_practice_games_pending():
    conn = _db(GAMES)
    status = vault_sync.status(conn)
    assert (status["games"], status["pending"]) == (2, 2)


def test_a_practice_game_uploaded_earlier_still_counts_as_up():
    conn = _db(GAMES)
    conn.execute("INSERT INTO vault_objects (game_id, deriver, content_hash, bytes) VALUES (2, ?, 'h', 5)",
                 (vault_sync.DERIVER,))
    conn.execute("INSERT INTO vault_objects (game_id, deriver, content_hash, bytes) VALUES (3, ?, 'i', 5)",
                 (vault_sync.DERIVER,))
    conn.execute("INSERT INTO vault_objects (game_id, deriver, content_hash, bytes) VALUES (4, ?, 'j', 5)",
                 (vault_sync.DERIVER,))
    status = vault_sync.status(conn)
    # 1 and 5 are real and waiting; 2, 3 and 4 are practice games already up
    assert (status["games"], status["pushed"], status["pending"]) == (5, 3, 2)
