"""SQLite replay index for nucleOME mode.

Scans the listed replay directories (a ``replay_scan`` job: from Replays, or
from the cloud loop when automatic processing is on) into
storage/nucleome.db, incrementally: files are re-parsed only when their
(mtime, size) changed, or once when their row was written by an older parser
that this one improves on (PARSE_BASIS), and rows for deleted files are pruned.
"""
import json
import os
import sqlite3
import stat
import threading
from pathlib import Path

from core import jobs
from core.config import STORAGE_PATH
from . import backup, identity
from .pass_progress import PassProgress
from .slp_meta import (GS_NAMES_VERSION, PLAYER_TYPE_CPU, PLAYER_TYPE_HUMAN, SlpParseError,
                       UNFINISHED_ERROR, game_start_names, parse_slp, read_final_state)

# Vanilla stage ids only — replays on modded stages ("Stage 326") are indexed
# but never surfaced: supporting them isn't worth it (no names, no icons,
# usually unwatchable without the exact build).
VANILLA_STAGE_IDS = (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17,
                     18, 19, 20, 22, 23, 24, 25, 27, 28, 29, 30, 31, 32)
_STAGE_MARKS = ",".join(str(s) for s in VANILLA_STAGE_IDS)

# Same call for characters: replays featuring MODDED characters ("Char 35",
# external id > 25) are indexed but never surfaced — no names, no icons, and
# the watch pipeline can't dress them.
VANILLA_CHAR_IDS = tuple(range(26))
_CHAR_MARKS = ",".join(str(c) for c in VANILLA_CHAR_IDS)
_NO_MODDED_CHARS = ("g.id NOT IN (SELECT game_id FROM game_players "
                    f"WHERE character IS NULL OR character NOT IN ({_CHAR_MARKS}))")

# Practice: a CPU in any port (Training has one, and Home-Run Contest's Sandbag
# is one), or fewer than two people (Target Test). The lists leave these games
# out unless asked for them (`practice`); the phone has the same rule (isPractice,
# frontend/src/tracker/replays/replayLabel.js).
PRACTICE_GAME_IDS = f"""SELECT game_id FROM game_players GROUP BY game_id
    HAVING SUM(type = {PLAYER_TYPE_HUMAN}) < 2 OR SUM(type = {PLAYER_TYPE_CPU}) > 0"""

DB_PATH = STORAGE_PATH / "nucleome.db"

# A scan is a job (core/jobs.py). It runs every ten minutes under the cloud
# loop and owns nothing to put back, so its records stay in memory.
SCAN_KIND = "replay_scan"
SCAN_START_LOCK = threading.RLock()
jobs.register_kind(SCAN_KIND, label="Replay scan", keep=5)

# The parser basis each games row was written under (games.parse_basis; NULL
# on rows from before it existed). A parser change that can fill in what older
# rows lack bumps PARSE_BASIS and teaches _reparse_candidates which rows those
# are: the next replay scan (a background job, never startup) re-parses just
# those, and stamps every row it looks at, so each is looked at once. Never
# select everything: a library is 30k games.
#   gs-names-1  names and connect codes from GameStart when the metadata
#               footer has none (slp_meta, 2026-11)
#   length-1    the last frame from the events when the footer has none
#               (2026-12, _retry_candidates)
PARSE_BASIS = "length-1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    mtime REAL NOT NULL,
    size INTEGER NOT NULL,
    parse_ok INTEGER NOT NULL DEFAULT 1,
    parse_error TEXT,
    start_at TEXT,
    played_on TEXT,
    version TEXT,
    stage INTEGER,
    is_teams INTEGER,
    last_frame INTEGER,
    duration_s REAL,
    end_method INTEGER,
    lras_initiator INTEGER,
    placements TEXT,
    players TEXT,
    parse_basis TEXT  -- PARSE_BASIS the row was written under (older stores: ALTER below)
);
CREATE TABLE IF NOT EXISTS game_players (
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    port INTEGER NOT NULL,
    type INTEGER NOT NULL,
    character INTEGER,
    costume INTEGER,
    code TEXT,
    name TEXT
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS rank_samples (
    code TEXT NOT NULL,
    at TEXT NOT NULL,
    rating REAL NOT NULL,
    tier TEXT,
    wins INTEGER,
    losses INTEGER
);
CREATE TABLE IF NOT EXISTS combos (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    port INTEGER NOT NULL,
    opp_port INTEGER NOT NULL,
    code TEXT,
    opp_code TEXT,
    name TEXT,
    opp_name TEXT,
    character INTEGER,
    opp_character INTEGER,
    stage INTEGER,
    start_at TEXT,
    start_frame INTEGER NOT NULL,
    end_frame INTEGER NOT NULL,
    start_percent REAL,
    end_percent REAL,
    damage REAL,
    moves INTEGER,
    hits INTEGER,
    did_kill INTEGER NOT NULL DEFAULT 0,
    true_combo INTEGER,
    opening_move INTEGER,
    ending_move INTEGER,
    moves_json TEXT
);
-- opaque, tool-issued clip references. Randall can hallucinate raw frame
-- numbers in a clip token; a ref is a hash of REAL frames minted by a tool, so
-- a fabricated token simply doesn't resolve (see tracker.video.clip_refs).
CREATE TABLE IF NOT EXISTS clip_refs (
    ref TEXT PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    start_frame INTEGER NOT NULL,
    end_frame INTEGER NOT NULL,
    label TEXT,
    created REAL
);
CREATE INDEX IF NOT EXISTS idx_combos_game ON combos(game_id);
CREATE INDEX IF NOT EXISTS idx_combos_code ON combos(code, character);
CREATE INDEX IF NOT EXISTS idx_combos_opp_code ON combos(opp_code);
CREATE INDEX IF NOT EXISTS idx_combos_damage ON combos(damage);
CREATE INDEX IF NOT EXISTS idx_combos_start ON combos(start_at);
-- Browse the newest highlights without sorting complete combo/JSON rows.
-- The trailing filters also let the exact result count use the same index.
CREATE INDEX IF NOT EXISTS idx_combos_code_recent ON combos(
    code, start_at DESC, game_id DESC, start_frame ASC, id ASC, moves, damage);
CREATE INDEX IF NOT EXISTS idx_combos_opp_recent ON combos(
    opp_code, start_at DESC, game_id DESC, start_frame ASC, id ASC, moves, damage);
CREATE INDEX IF NOT EXISTS idx_rank_samples_code ON rank_samples(code, at);
CREATE INDEX IF NOT EXISTS idx_games_start ON games(start_at DESC);
CREATE INDEX IF NOT EXISTS idx_games_stage ON games(stage);
CREATE INDEX IF NOT EXISTS idx_gp_game ON game_players(game_id);
CREATE INDEX IF NOT EXISTS idx_gp_code ON game_players(code);
CREATE INDEX IF NOT EXISTS idx_gp_char ON game_players(character);
CREATE INDEX IF NOT EXISTS idx_gp_code_char ON game_players(code, character);
CREATE INDEX IF NOT EXISTS idx_gp_game_char ON game_players(game_id, character);
"""


# Schema/migration DDL runs once per database per process. It used to run on
# every connect(), which made every request a WRITER: the no-op CREATEs still
# take the write lock, so while the launch chain (scan/combos/upload) held it,
# every read endpoint — including the /vault/status the Settings panel polls
# every 2s — queued behind work it didn't need. Under WAL, a connection that
# only reads never waits on writers; skipping the DDL is what makes reads
# actually read-only. Keyed by path because tests point DB_PATH elsewhere.
_initialized_paths = set()
_init_lock = threading.Lock()


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    path = str(DB_PATH)
    try:
        if path not in _initialized_paths or not _has_delete_guard(conn):
            with _init_lock:
                if path not in _initialized_paths or not _has_delete_guard(conn):
                    _init_schema(conn)
                    _initialized_paths.add(path)
    except BaseException:
        conn.close()
        raise
    return conn


def _has_delete_guard(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name=?",
                        (backup.GAME_DELETE_GUARD,)).fetchone() is not None


def parse_for_index(path):
    """parse_slp for the background scan, run in the scan_pool worker.

    Returns (parsed, error). An OSError signals an unreadable file, while a
    string is a parse failure that can be stored with the file's stamp.
    """
    try:
        parsed = parse_slp(path)
        # End-of-game state (stocks/percent) whenever the result can't be
        # trusted to placements: pre-3.13 files have none, and LRAS placements
        # are officially undefined — the state is the only honest way to score
        # those games.
        if parsed.get("placements") is None or parsed.get("end_method") == 7:
            parsed["final_state"] = read_final_state(
                path, parsed.get("last_frame"), raise_io=True)
        return parsed, None
    except OSError as e:
        return None, e
    except SlpParseError as e:
        return None, str(e)
    except Exception as e:  # never let one weird file kill the scan
        return None, f"unexpected: {type(e).__name__}: {e}"


def reparse_for_index(path):
    """parse_for_index for an unchanged file whose row an older parser wrote
    (PARSE_BASIS), run in the scan_pool worker. (None, None) is "nothing to
    change": GameStart names nobody, as in every offline game, which so costs
    one small read instead of a parse."""
    try:
        names = game_start_names(path, raise_io=True)
    except OSError as e:
        return None, e
    if not any(name or code for name, code in names.values()):
        return None, None
    return parse_for_index(path)


def _init_schema(conn):
    # WAL is persistent in the file; setting it here (not per-connect) keeps
    # later connections from taking even the brief journal-mode check lock.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    backup.install_game_delete_guard(conn)
    # migrations (executescript only CREATEs; new columns need ALTER)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(games)")}
    if "final_state" not in cols:
        conn.execute("ALTER TABLE games ADD COLUMN final_state TEXT")
        conn.commit()
    if "combos_at" not in cols:
        # mtime the combo pass last extracted this game at (NULL = never);
        # a mismatch with games.mtime marks the game stale for re-extraction
        conn.execute("ALTER TABLE games ADD COLUMN combos_at REAL")
        conn.commit()
    if "parse_basis" not in cols:
        # PARSE_BASIS a row was written under; NULL = before it existed. An
        # ADD COLUMN only, no rewrite: the scan does the re-parsing.
        conn.execute("ALTER TABLE games ADD COLUMN parse_basis TEXT")
        conn.commit()
    if "me_port" not in cols:
        # the port the user picked as theirs in a game with no connect codes
        conn.execute("ALTER TABLE games ADD COLUMN me_port INTEGER")
        conn.commit()
    combo_cols = {r[1] for r in conn.execute("PRAGMA table_info(combos)")}
    if "start_rf" not in combo_cols:
        # Row-frame basis (meta.start_frame + bundle row index) for the
        # derived-bundle viewers: rollback netplay re-emits corrected frames
        # as extra rows, so true Slippi frames drift against the arrays the
        # viewers index (game_trace.py). start_frame/end_frame stay TRUE
        # frames for Dolphin seeking; uploads prefer these when present.
        # combos.py owns the re-extraction (kv "combos_frame_basis").
        conn.execute("ALTER TABLE combos ADD COLUMN start_rf INTEGER")
        conn.execute("ALTER TABLE combos ADD COLUMN end_rf INTEGER")
        conn.commit()
    if "true_combo" not in combo_cols:
        # 1 = victim never regained control between hits (true combo),
        # 0 = string, NULL = extracted before the flag existed. Un-stamp
        # combos_at so the next combo scan re-extracts everything with it.
        conn.execute("ALTER TABLE combos ADD COLUMN true_combo INTEGER")
        conn.execute("UPDATE games SET combos_at = NULL")
        conn.commit()
    if "score" not in combo_cols:
        # the "Best" sort's highlight score (tracker/combos/highlight.py); NULL
        # until the combo_rank job scores the row from its other columns
        conn.execute("ALTER TABLE combos ADD COLUMN score REAL")
        conn.commit()


# ---------------------------------------------------------------------------
# kv helpers (user code overrides etc.)
# ---------------------------------------------------------------------------

def kv_get(conn, key, default=None):
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value"])
    except json.JSONDecodeError:
        return default


def kv_set(conn, key, value):
    conn.execute(
        "INSERT INTO kv(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))
    conn.commit()


def kv_del(conn, key):
    conn.execute("DELETE FROM kv WHERE key=?", (key,))
    conn.commit()


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

def _upsert_game(conn, path, mtime, size, parsed, error=None):
    if parsed is None:
        row = (path, mtime, size, 0, error, None, None, None, None, None,
               None, None, None, None, None, None, None, PARSE_BASIS)
    else:
        row = (path, mtime, size, 1, None,
               parsed.get("start_at"), parsed.get("played_on"), parsed.get("version"),
               parsed.get("stage"), int(bool(parsed.get("is_teams"))),
               parsed.get("last_frame"), parsed.get("duration_s"),
               parsed.get("end_method"), parsed.get("lras_initiator"),
               json.dumps(parsed.get("placements")) if parsed.get("placements") is not None else None,
               json.dumps(parsed.get("final_state")) if parsed.get("final_state") else None,
               json.dumps(parsed.get("players")), PARSE_BASIS)
    conn.execute(
        """INSERT INTO games(path, mtime, size, parse_ok, parse_error, start_at,
               played_on, version, stage, is_teams, last_frame, duration_s,
               end_method, lras_initiator, placements, final_state, players,
               parse_basis)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(path) DO UPDATE SET
               mtime=excluded.mtime, size=excluded.size,
               parse_ok=excluded.parse_ok, parse_error=excluded.parse_error,
               start_at=excluded.start_at, played_on=excluded.played_on,
               version=excluded.version, stage=excluded.stage,
               is_teams=excluded.is_teams, last_frame=excluded.last_frame,
               duration_s=excluded.duration_s, end_method=excluded.end_method,
               lras_initiator=excluded.lras_initiator,
               placements=excluded.placements,
               final_state=excluded.final_state, players=excluded.players,
               parse_basis=excluded.parse_basis,
               -- another game now sits at this path: the pick was for the old one
               me_port=CASE WHEN games.start_at IS excluded.start_at
                             AND games.players IS excluded.players
                            THEN games.me_port END""",
        row)
    # SQLite leaves lastrowid unchanged when the conflict branch updates an
    # existing row, so it may identify an unrelated game inserted earlier on
    # this connection. Resolve the row through the same unique key used by the
    # upsert before replacing its players.
    game_id = conn.execute(
        "SELECT id FROM games WHERE path=?", (path,)).fetchone()["id"]
    conn.execute("DELETE FROM game_players WHERE game_id=?", (game_id,))
    if parsed is not None:
        conn.executemany(
            "INSERT INTO game_players(game_id, port, type, character, costume, code, name) "
            "VALUES(?,?,?,?,?,?,?)",
            [(game_id, p["port"], p["type"], p.get("character"), p.get("costume"),
              # codes stored uppercase so lookups can hit idx_gp_code directly
              (p.get("code") or None) and p["code"].strip().upper(),
              p.get("name")) for p in parsed.get("players") or []])
    return game_id


# Cloud upload ledgers, keyed by game id. A file whose content changed at the
# same path keeps its id, so its old upload would still count as this
# content's and the new content would never upload (F-E-3).
_UPLOAD_LEDGERS = ("vault_objects", "vault_raw", "vault_raw_conv", "vault_raw_combos")


def _forget_uploads(conn, game_id):
    for table in _UPLOAD_LEDGERS:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (table,)).fetchone():
            conn.execute(f"DELETE FROM {table} WHERE game_id=?", (game_id,))


def _delete_games(conn, paths):
    if paths:
        conn.create_function(backup.GAME_DELETE_AUTH, 0, lambda: 1)
        conn.executemany("DELETE FROM games WHERE path=?", ((path,) for path in paths))


def forget_replay_folder(conn, folder_key):
    """Delete the folder's indexed games and their local data in the caller's transaction."""
    games = [(row["id"], row["path"]) for row in conn.execute("SELECT id, path FROM games")
             if folder_key in map(str, Path(identity.replay_path_key(row["path"])).parents)]
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    # Most dependent rows cascade. These local references predate the foreign keys.
    if "vault_shared_links" in tables:
        conn.executemany("DELETE FROM vault_shared_links WHERE game_id=?", ((gid,) for gid, _ in games))
    if "vault_hashes" in tables:
        conn.executemany("DELETE FROM vault_hashes WHERE path=?", ((path,) for _, path in games))
    conn.executemany("DELETE FROM kv WHERE key=?", ((f"stocks:{gid}",) for gid, _ in games))
    _delete_games(conn, [path for _, path in games])


def _version(text):
    try:
        return tuple(int(x) for x in (text or "").split("."))
    except ValueError:
        return ()


def _reparse_candidates(conn):
    """Paths of rows written under an older PARSE_BASIS that this parser can
    improve, newest game first: parsed, from a replay that carries GameStart
    names (3.9.0+), with no name and no code for any human player. One query
    over the index (idx_gp_game), well under a second on 30k games."""
    rows = conn.execute(
        """SELECT g.path, g.version FROM games g
            WHERE g.parse_ok = 1 AND IFNULL(g.parse_basis, '') != ?
              AND EXISTS (SELECT 1 FROM game_players gp
                           WHERE gp.game_id = g.id AND gp.type = ?)
              AND NOT EXISTS (SELECT 1 FROM game_players gp
                               WHERE gp.game_id = g.id AND gp.type = ?
                                 AND (gp.name IS NOT NULL OR gp.code IS NOT NULL))
            ORDER BY g.start_at DESC, g.id DESC""",
        (PARSE_BASIS, PLAYER_TYPE_HUMAN, PLAYER_TYPE_HUMAN)).fetchall()
    return [r["path"] for r in rows if _version(r["version"]) >= GS_NAMES_VERSION]


def _retry_candidates(conn):
    """Paths of unchanged files to parse again in full: recordings that looked
    like they were still being written, and rows an older PARSE_BASIS left
    without a last frame."""
    return [r["path"] for r in conn.execute(
        "SELECT path FROM games WHERE (parse_ok = 0 AND parse_error = ?) OR "
        "(parse_ok = 1 AND last_frame IS NULL AND IFNULL(parse_basis, '') != ?)",
        (UNFINISHED_ERROR, PARSE_BASIS))]


def _store_reparse(conn, path, mtime, size, parsed):
    """Store the re-parse of an unchanged file (PARSE_BASIS); parsed None =
    nothing new, or it failed. Only when its players changed is the row
    rewritten, as a fresh scan would write it, and combos_at cleared so the
    combo pass copies the names into the game's combo rows. The content is
    the same, so its cloud upload ledgers stay. Every row looked at is
    stamped, so it is not looked at again. True when the row changed."""
    row = conn.execute("SELECT id, players FROM games WHERE path=?", (path,)).fetchone()
    if row is None:
        return False
    if parsed is not None:
        try:
            same = json.loads(row["players"] or "[]") == parsed.get("players")
        except ValueError:
            same = False
        if not same:
            _upsert_game(conn, path, mtime, size, parsed)
            conn.execute("UPDATE games SET combos_at = NULL WHERE id=?", (row["id"],))
            return True
    conn.execute("UPDATE games SET parse_basis=? WHERE id=?", (PARSE_BASIS, row["id"]))
    return False


def _replay_inventory(folder):
    """Walk the same .slp / .slpz tree without descending through links or junctions."""
    files = {}
    errors = []
    pending = [folder]
    while pending:
        directory = pending.pop()
        try:
            # Recheck ancestors before visiting each directory, even if they
            # were safe when their children were first listed.
            identity.check_replay_folder(directory)
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = os.path.join(directory, entry.name)
                    if entry.is_symlink():
                        errors.append(f"Skipped linked replay path or junction: {path}")
                    elif entry.is_dir(follow_symlinks=False):
                        pending.append(path)
                    elif entry.name.lower().endswith((".slp", ".slpz")):
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except OSError as error:
                            errors.append(str(error))
                            continue
                        if identity.is_replay_link(info):
                            errors.append(f"Skipped linked replay path or junction: {path}")
                        elif stat.S_ISREG(info.st_mode):
                            files[path] = (info.st_mtime, info.st_size)
        except (FileNotFoundError, NotADirectoryError) as error:
            if directory == folder and not files:
                return files, errors, True
            errors.append(str(error))
        except (OSError, ValueError) as error:
            errors.append(str(error))
    return files, errors, False


def _twin(path_key):
    """The key of the same replay in its other form: Game.slp <-> Game.slpz.
    The slpz tool and Nucleus Unlocked write one beside the other."""
    stem, ext = os.path.splitext(path_key)
    return stem + (".slp" if ext.lower() == ".slpz" else ".slpz")


def _follow_twins(conn, stored_paths, seen):
    """Replays compressed or unpacked in place since the last scan: the same
    game, so its row (and the combos, clips, links and uploads on its id)
    moves to the new file. Returns {old path: new path}."""
    moved = {}
    for key, (path, _stamp) in seen.items():
        old = stored_paths.get(_twin(key))
        if old is not None and key not in stored_paths:
            conn.execute("UPDATE games SET path=? WHERE path=?", (path, old))
            moved[old] = path
    return moved


def _collect_replays(known_keys, folders):
    """Collect files and prune only under a complete, nonempty listed root."""
    roots = {}
    warnings = []
    for value in folders:
        try:
            folder = identity.replay_folder_path(value)
        except ValueError as error:
            warnings.append(str(error))
            continue
        roots.setdefault(identity.replay_path_key(folder), folder)
    indexed = {key: [] for key in roots}
    for path, path_key in known_keys.items():
        # If listed roots are nested, the most specific one decides whether
        # its history can be pruned, even when the parent found other games.
        for parent in Path(path_key).parents:
            if (key := str(parent)) in indexed:
                indexed[key].append(path)
                break

    seen = {}
    prunable = {}
    empty = []
    for key, folder in roots.items():
        files, errors, missing = _replay_inventory(folder)
        for path, stamp in files.items():
            seen.setdefault(identity.replay_path_key(path), (path, stamp))
        if errors:
            more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
            warnings.append(f"Could not scan all of {folder}: {errors[0]}{more}")
        if not files and indexed[key]:
            empty.append(folder)
            if not errors:
                reason = "is missing" if missing else "appears empty"
                warnings.append(f"{folder} {reason}. Its indexed games were kept.")
        elif not errors and not missing:
            prunable[key] = indexed[key]
    # The slpz tool keeps the .slp unless told not to: one game, not two.
    for key in [k for k in seen if k.lower().endswith(".slpz") and _twin(k) in seen]:
        del seen[key]
    absent = {root: [path for path in paths if known_keys[path] not in seen]
              for root, paths in prunable.items()}
    return seen, absent, empty, warnings


def _scan(job):
    # Inside the job, so a database that cannot open fails the scan instead
    # of leaving it running for the life of the backend (F-J-14).
    conn = connect()
    try:
        progress = PassProgress(job, "files", added=0, updated=0, removed=0, failed=0)
        known = {r["path"]: (r["mtime"], r["size"])
                 for r in conn.execute("SELECT path, mtime, size FROM games")}
        known_keys = {path: identity.replay_path_key(path) for path in known}
        stored_paths = {key: path for path, key in known_keys.items()}
        replay_dirs = [f["path"] for f in identity.replay_folders(conn, check_availability=False)]
        seen, absent, empty, warnings = _collect_replays(known_keys, replay_dirs)
        moved = _follow_twins(conn, stored_paths, seen)
        stored_paths.update((identity.replay_path_key(path), path) for path in moved.values())
        absent = {root: [path for path in paths if path not in moved]
                  for root, paths in absent.items()}
        todo = []
        retry = set(_retry_candidates(conn))
        for key, (path, stamp) in seen.items():
            stored = stored_paths.get(key)
            if known.get(stored) != stamp or stored in retry:
                todo.append((path, stored, stamp, False))
        # Unchanged files whose rows an older parser wrote and this one can
        # improve. A row whose file this walk did not reach keeps its old
        # stamp and is looked at when a later walk reaches it.
        queued = {item[1] for item in todo}
        for stored in _reparse_candidates(conn):
            key = known_keys.get(stored)
            if key in seen and stored_paths[key] == stored and stored not in queued:
                todo.append((seen[key][0], stored, known[stored], True))

        progress.report(force=True, total=len(todo))
        read_errors = []

        from . import scan_pool, slpz
        slpz.prune()
        for i, (path, stored, (mtime, size), reparse) in enumerate(todo):
            # parsing is the expensive part -- off-process, so indexing a big
            # replay folder cannot make the app unresponsive
            # A file that crashes or hangs the worker is ScanFailed: recorded
            # as failed like any unparseable replay (and quarantined, so it is
            # not tried again until it changes). WorkerUnavailable is not the
            # file's fault and stops the pass, recording nothing.
            try:
                info = identity.replay_path_stat(path)
                if not stat.S_ISREG(info.st_mode):
                    raise OSError(f"Replay file is no longer a regular file: {path}")
                parsed, error = scan_pool.run(
                    reparse_for_index if reparse else parse_for_index, path)
            except ValueError as e:
                parsed, error = None, OSError(str(e))  # path validation, including a newly linked ancestor
            except OSError as e:
                parsed, error = None, e
            except scan_pool.ScanFailed as e:
                parsed, error = None, str(e)
            if isinstance(error, OSError):
                read_errors.append(f"Could not read replay file {path}: {error}")
                # A read failure makes every listed ancestor incomplete.
                for parent in Path(identity.replay_path_key(path)).parents:
                    absent.pop(str(parent), None)
                progress.add(failed=1)
            elif reparse:
                # a failed re-parse keeps the row the old parser wrote
                if _store_reparse(conn, stored, mtime, size, None if error else parsed):
                    progress.add(updated=1)
                elif error:
                    progress.add(failed=1)
            else:
                game_id = _upsert_game(conn, stored or path, mtime, size, parsed, error)
                if stored in known:         # not one that moved: that is the same content
                    _forget_uploads(conn, game_id)
                if error:
                    progress.add(failed=1)
                else:
                    progress.add(**{"updated" if stored is not None else "added": 1})
            progress.report(done=i + 1)
            if (i + 1) % 200 == 0:
                conn.commit()
        removed_paths = [path for paths in absent.values() for path in paths]
        _delete_games(conn, removed_paths)
        if empty != kv_get(conn, identity.EMPTY_REPLAY_FOLDERS_KEY, []):
            kv_set(conn, identity.EMPTY_REPLAY_FOLDERS_KEY, empty)
        conn.commit()
        progress.add(removed=len(removed_paths))
        if read_errors:
            more = f" (+{len(read_errors) - 1} more)" if len(read_errors) > 1 else ""
            warnings.append(read_errors[0] + more)
        progress.report(force=True)
        return {**progress.counts, "warning": " ".join(warnings) or None}
    finally:
        conn.close()


def start_scan():
    """Start a background scan: its job id, or None while one is running."""
    with SCAN_START_LOCK:
        try:
            return jobs.start(SCAN_KIND, _scan, single=True,
                              thread_name="nucleome-replay-scan")
        except jobs.JobBusy:
            return None


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def index_counts(conn):
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(parse_ok) AS ok FROM games").fetchone()
    return {"indexed": row["n"] or 0, "parsed": row["ok"] or 0}


# A No-Contest game with tied stocks needs at least this percent gap before
# we call a winner — anything closer is a handwarmer/early quit, not a game.
LRAS_PERCENT_GAP = 25.0


def infer_result(user_port, placements, end_method, lras_initiator, final_state):
    """True=win, False=loss, None=undecidable, for a 2-player game.

    - GAME!/TIME! endings trust placements (verified: end-state inference
      agrees with placements on 100% of GAME! files), falling back to the
      recorded end-of-game state for pre-3.13 files.
    - No Contest (LRAS) NEVER trusts placements (slippi-js calls them
      undefined for this ending, and they contradict the game state in
      ~15% of files): more stocks wins; tied stocks needs a real percent
      deficit; a dead-even quit counts as no game at all. The old
      "quitter loses" convention poisoned long-running head-to-heads
      where one side habitually quit out.
    """
    if user_port is None:
        return None
    p = user_port - 1
    if end_method != 7 and placements and 0 <= p < len(placements):
        placement = placements[p]
        if placement == 0:
            return True
        if placement is not None and placement > 0:
            return False
    fs = final_state or {}
    mine = fs.get(str(user_port)) or fs.get(user_port)
    others = [v for k, v in fs.items() if int(k) != user_port]
    if mine and len(others) == 1:
        theirs = others[0]
        if mine["stocks"] != theirs["stocks"]:
            return mine["stocks"] > theirs["stocks"]
        gap = LRAS_PERCENT_GAP if end_method == 7 else 0.5
        if abs(mine["percent"] - theirs["percent"]) > gap:
            return mine["percent"] < theirs["percent"]
    return None


def _result_for(game, user_port):
    """Derive W/L ('win'/'loss'/None) for a parsed 2-player game row."""
    if user_port is None:
        return None
    placements = json.loads(game["placements"]) if game["placements"] else None
    final_state = json.loads(game["final_state"]) if game["final_state"] else None
    res = infer_result(user_port, placements, game["end_method"],
                       game["lras_initiator"], final_state)
    return None if res is None else ("win" if res else "loss")


def user_port_of(game, players, codes):
    """The user's port in a game: the player under one of their connect codes
    (`codes`, uppercase), else the port they picked (set_me_port), else None."""
    port = next((p["port"] for p in players
                 if (p.get("code") or "").upper() in codes), None)
    if port is None and any(p["port"] == game["me_port"] for p in players):
        return game["me_port"]
    return port


def set_me_port(conn, game_id, port):
    """Record which port the user played in an offline game; None clears it.
    ValueError unless it is a human player of a game without connect codes."""
    players = conn.execute(
        "SELECT port, type, code FROM game_players WHERE game_id=?", (game_id,)).fetchall()
    if not players or any(p["code"] for p in players):
        raise ValueError("Only a game with no connect codes can be marked.")
    if port is not None and not any(
            p["port"] == port and p["type"] == PLAYER_TYPE_HUMAN for p in players):
        raise ValueError("Choose one of the game's players.")
    conn.execute("UPDATE games SET me_port=? WHERE id=?", (port, game_id))


def same_character_games(conn, game_id, port, practice=False):
    """{game id: port} of the other listed offline games nobody is marked in
    where exactly one human plays the character `port` played in `game_id`."""
    played = "" if practice else f"AND g.id NOT IN ({PRACTICE_GAME_IDS})"
    return {r["game_id"]: r["port"] for r in conn.execute(
        f"""SELECT gp.game_id, MIN(gp.port) AS port
              FROM game_players gp JOIN games g ON g.id = gp.game_id
             WHERE gp.type = ? AND gp.game_id != ? AND g.me_port IS NULL
               AND gp.character = (SELECT character FROM game_players
                                    WHERE game_id = ? AND port = ?)
               AND g.parse_ok = 1 AND g.stage IN ({_STAGE_MARKS}) AND {_NO_MODDED_CHARS}
               AND gp.game_id IN ({OFFLINE_GAME_IDS}) {played}
             GROUP BY gp.game_id HAVING COUNT(*) = 1""",
        (PLAYER_TYPE_HUMAN, game_id, game_id, port))}


# Start from the indexed blank codes, then rule out partially identified
# games. Never assign this port to the user, even when filtering by character.
_OFFLINE_PLAYER = """((me.code IS NULL OR me.code = '') AND NOT EXISTS (
    SELECT 1 FROM game_players known
    WHERE known.game_id = me.game_id AND known.code != ''))"""
OFFLINE_GAME_IDS = f"SELECT me.game_id FROM game_players me WHERE {_OFFLINE_PLAYER}"

# The games Stats counts: 1v1s between two people on a listed stage with listed
# characters. `g` is the game.
_SINGLES = f"""g.parse_ok = 1 AND g.is_teams = 0 AND g.stage IN ({_STAGE_MARKS}) AND {_NO_MODDED_CHARS}
    AND (SELECT COUNT(*) FROM game_players x WHERE x.game_id = g.id) = 2"""

# Which of them are the user's: "online" under one of their connect codes,
# "offline" where nobody has a code and they marked their port (set_me_port).
STATS_SOURCES = ("online", "offline", "all")
# Who the user was in a row of my_singles: their code, or the port they marked.
PERSPECTIVE = "COALESCE(NULLIF(me.code, ''), 'port:' || me.port)"

# The offline games among them: the player on the marked port.
_MARKED_FROM = "games g CROSS JOIN game_players me ON me.game_id = g.id AND me.port = g.me_port"
_MARKED = f"g.me_port IS NOT NULL AND me.type = {PLAYER_TYPE_HUMAN} AND {_OFFLINE_PLAYER}"
_VERSUS = "JOIN game_players op ON op.game_id = g.id AND op.port != me.port"


def check_source(source):
    if source not in STATS_SOURCES:
        raise ValueError(f"source must be one of: {', '.join(STATS_SOURCES)}")


def my_singles(conn, user_codes, columns, where=(), params=(), source="online"):
    """The user's own 1v1s against people (_SINGLES), oldest first, one row a
    game. `columns` and `where` read `g` (the game), `me` and `op` (its players)."""
    check_source(source)
    codes = [c.upper() for c in user_codes if c]
    passes = []
    # CROSS JOIN keeps the small side first: never let SQLite plan the online
    # one from the games table (83s vs 0.2s on 20k games).
    if source != "offline" and codes:
        passes.append(("game_players me CROSS JOIN games g ON g.id = me.game_id",
                       f"me.code IN ({','.join('?' for _ in codes)})", codes))
    if source != "online":
        passes.append((_MARKED_FROM, _MARKED, []))
    # a game where BOTH codes are the user's (played yourself) matches twice:
    # keep the first perspective only
    found = {}
    for tables, mine, mine_params in passes:
        for row in conn.execute(
                f"""SELECT g.id, g.start_at, {columns} FROM {tables} {_VERSUS}
                     WHERE {' AND '.join([mine, _SINGLES, f'op.type = {PLAYER_TYPE_HUMAN}', *where])}
                     ORDER BY g.start_at, g.id""", [*mine_params, *params]):
            found.setdefault(row["id"], row)
    rows = list(found.values())
    if len(passes) > 1:
        rows.sort(key=lambda r: (r["start_at"] or "", r["id"]))
    return rows


def my_combos_where(conn, user_codes, source="online", against=False):
    """(SQL, params) for the `combos` rows where the user attacks, or with
    `against` is hit: under one of their connect codes, and with `source`
    offline or all on the port they marked in an offline game my_singles
    counts (a combo keeps both ports, an offline one no codes)."""
    check_source(source)
    codes = list(user_codes) if source != "offline" else []
    marks = ",".join("?" for _ in codes)
    where, params = ((f"code NOT IN ({marks}) AND opp_code IN ({marks})", codes * 2) if against
                     else (f"code IN ({marks})", codes))
    if source == "online" or (source == "all" and not conn.execute(
            "SELECT EXISTS(SELECT 1 FROM games WHERE me_port IS NOT NULL)").fetchone()[0]):
        return where, params
    port = "opp_port" if against else "port"
    marked = f"""(game_id, {port}) IN (SELECT g.id, g.me_port FROM {_MARKED_FROM} {_VERSUS}
        WHERE {_MARKED} AND {_SINGLES} AND op.type = {PLAYER_TYPE_HUMAN})"""
    return (f"({where} OR {marked})" if codes else marked), params


def offline_single_counts(conn):
    """{marked, unmarked}: the offline 1v1s Stats counts, and those it would
    count once the user says which player they were."""
    row = conn.execute(
        f"""SELECT COUNT(g.me_port) AS marked, COUNT(*) AS total FROM games g
             WHERE {_SINGLES} AND g.id IN ({OFFLINE_GAME_IDS})
               AND g.id NOT IN ({PRACTICE_GAME_IDS})""").fetchone()
    return {"marked": row["marked"], "unmarked": row["total"] - row["marked"]}


def _build_filter(codes, my_char, opp_char, stage, opponent, month=None, teams=None,
                  start=None, end=None, scope="personal", practice=False):
    """Shared browser filters. Personal queries only see matching codes.
    For browsing, either offline player can match the first character.
    Select game IDs so multiple matching ports still produce one row."""
    where = ["g.parse_ok = 1", f"g.stage IN ({_STAGE_MARKS})", _NO_MODDED_CHARS]
    if not practice:
        where.append(f"g.id NOT IN ({PRACTICE_GAME_IDS})")
    params = []
    slots = []
    if scope == "offline":
        slots.append(_OFFLINE_PLAYER)
    elif codes:
        marks = ",".join("?" for _ in codes)
        match = f"me.code IN ({marks})"
        slots.append(f"({match} OR {_OFFLINE_PLAYER})" if scope == "browser" else match)
        params.extend(codes)
    if my_char is not None:
        slots.append("me.character = ?")
        params.append(my_char)
    if opp_char is not None or opponent:
        other = ["op.game_id = me.game_id"]
        if my_char is not None:
            other.append("op.port != me.port")
        elif codes and scope != "offline":
            # With no first character selected even a solo offline port
            # can match. Online, never match the user's own port as opponent.
            other.append("(op.port != me.port OR NULLIF(me.code, '') IS NULL)")
        if opp_char is not None:
            other.append("op.character = ?")
            params.append(opp_char)
        if opponent:
            other.append("(op.code LIKE ? OR op.name LIKE ?)")
            params.extend([f"%{opponent.upper()}%", f"%{opponent}%"])
        slots.append("EXISTS (SELECT 1 FROM game_players op WHERE " + " AND ".join(other) + ")")
    if slots:
        where.append("g.id IN (SELECT me.game_id FROM game_players me WHERE " + " AND ".join(slots) + ")")
    if stage is not None:
        where.append("g.stage=?")
        params.append(stage)
    if teams is not None:
        where.append("g.is_teams=?")
        params.append(int(teams))
    if month == "unknown":
        where.append("NULLIF(g.start_at, '') IS NULL")
    elif month:
        where.append("substr(g.start_at, 1, 7) = ?")
        params.append(month)
    # inclusive YYYY-MM-DD day bounds (aggregate._fetch_rows' idiom)
    if start:
        where.append("substr(g.start_at, 1, 10) >= ?")
        params.append(start)
    if end:
        where.append("substr(g.start_at, 1, 10) <= ?")
        params.append(end)
    return " AND ".join(where), params


def _iter_results(conn, codes, where_sql, params, limit=-1, offset=0):
    """Yield (game_row, players, user_port, result) for the filtered set,
    newest first. Win/loss filters need final-state inference before paging."""
    code_set = set(codes)
    rows = conn.execute(
        f"SELECT g.* FROM games g WHERE {where_sql} "
        f"ORDER BY g.start_at DESC, g.id DESC LIMIT ? OFFSET ?", params + [limit, offset])
    for g in rows:
        players = json.loads(g["players"]) if g["players"] else []
        user_port = user_port_of(g, players, code_set)
        res = _result_for(g, user_port) if len(players) == 2 else None
        yield g, players, user_port, res


def query_month_buckets(conn, user_codes, my_char=None, opp_char=None,
                        stage=None, opponent=None, result=None, teams=None,
                        start=None, end=None, scope="personal", practice=False):
    """[{ym: 'YYYY-MM', count: N}] newest first, honouring the same filters
    as query_games — the collapsible month sections in the browser."""
    codes = [c.upper() for c in user_codes if c]
    where_sql, params = _build_filter(
        codes, my_char, opp_char, stage, opponent, teams=teams, start=start, end=end,
        scope=scope, practice=practice)
    if result:
        # win/loss counts need per-game inference; group in Python
        counts = {}
        for g, _players, _up, res in _iter_results(conn, codes, where_sql, params):
            if res == result:
                ym = (g["start_at"] or "")[:7]
                counts[ym] = counts.get(ym, 0) + 1
        return [{"ym": ym or "unknown", "count": counts[ym]} for ym in sorted(counts, reverse=True)]
    rows = conn.execute(
        f"SELECT substr(COALESCE(g.start_at, ''), 1, 7) AS ym, COUNT(*) AS n "
        f"FROM games g WHERE {where_sql} "
        f"GROUP BY ym ORDER BY ym DESC", params).fetchall()
    return [{"ym": r["ym"] or "unknown", "count": r["n"]} for r in rows]


def _game_dict(g, players, user_port, res):
    return {
        "id": g["id"],
        "path": g["path"],
        "start_at": g["start_at"],
        "stage": g["stage"],
        "is_teams": bool(g["is_teams"]),
        "duration_s": g["duration_s"],
        # last Slippi frame (game starts at -123) — the full-game playlist end
        "last_frame": g["last_frame"],
        "players": players,
        "user_port": user_port,
        "result": res,
    }


def query_games(conn, user_codes, my_char=None, opp_char=None, stage=None,
                opponent=None, month=None, result=None, teams=None,
                limit=50, offset=0, start=None, end=None, scope="personal",
                practice=False):
    """Filterable game list, newest first. `user_codes` identifies "me".
    `month` ('YYYY-MM') restricts to one month's games, `start`/`end`
    (inclusive YYYY-MM-DD) to a period; `result` (win/loss) and `teams` (0/1)
    narrow further. `practice` adds the PRACTICE_GAME_IDS."""
    codes = [c.upper() for c in user_codes if c]
    where_sql, params = _build_filter(
        codes, my_char, opp_char, stage, opponent, month, teams, start, end, scope, practice)

    if result:
        # win/loss can't be a SQL predicate (final-state inference) — filter
        # the month's rows in Python, then page. A month is bounded (hundreds).
        matched = [_game_dict(g, players, up, res)
                   for g, players, up, res
                   in _iter_results(conn, codes, where_sql, params)
                   if res == result]
        return {"total": len(matched), "games": matched[offset:offset + limit]}

    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM games g WHERE {where_sql}",
        params).fetchone()["n"]
    games = [_game_dict(*row) for row in _iter_results(conn, codes, where_sql, params, limit, offset)]
    return {"total": total, "games": games}


def alias_summary(conn, user_codes):
    """All (code, name) pairs seen for the user's codes + top opponent codes."""
    codes = [c.upper() for c in user_codes if c]
    aliases = []
    if codes:
        marks = ",".join("?" for _ in codes)
        aliases = [dict(r) for r in conn.execute(
            f"SELECT code, name, COUNT(*) AS games FROM game_players "
            f"WHERE code IN ({marks}) AND name IS NOT NULL "
            f"GROUP BY code, name ORDER BY games DESC LIMIT 25", codes)]
    top_codes = [dict(r) for r in conn.execute(
        "SELECT code, COUNT(*) AS games FROM game_players "
        "WHERE code IS NOT NULL GROUP BY code ORDER BY games DESC LIMIT 8")]
    return {"aliases": aliases, "top_codes": top_codes}


def codes_for_account_names(conn, names, exclude_codes=()):
    """Codes whose in-game netplay name exactly matches a Slippi launcher
    account name — the launcher only stores the ACTIVE account's connect code
    on disk, but replays played on the other accounts carry both the name and
    the code, so this recovers 'Player' -> ABCD#123 style matches."""
    exclude = {c.upper() for c in exclude_codes}
    out = []
    for name in names:
        if not name:
            continue
        for r in conn.execute(
                "SELECT code, COUNT(*) AS games FROM game_players "
                "WHERE name = ? AND code IS NOT NULL "
                "GROUP BY code ORDER BY games DESC LIMIT 3", (name,)):
            if r["code"] not in exclude:
                out.append({"account": name, "code": r["code"], "games": r["games"]})
    out.sort(key=lambda s: -s["games"])
    return out


def filter_facets(conn, user_codes, include_offline=False, practice=False, source="online"):
    """Distinct characters/stages with counts, for the filter dropdowns.
    `source` (STATS_SOURCES) offline or all counts the user's character in the
    offline games they marked, alone or on top of their online ones."""
    if source != "online":
        counts = {r["character"]: r["games"] for r in filter_facets(
            conn, user_codes, practice=practice)["my_characters"]} if source == "all" and any(user_codes) else {}
        for row in my_singles(conn, (), "me.character AS character", source="offline"):
            counts[row["character"]] = counts.get(row["character"], 0) + 1
        return {"my_characters": [{"character": c, "games": counts[c]}
                                  for c in sorted(counts, key=counts.get, reverse=True)]}
    played = "" if practice else f"AND {{}} NOT IN ({PRACTICE_GAME_IDS})"
    codes = [c.upper() for c in user_codes if c]
    facets = {"my_characters": [], "opp_characters": [], "stages": []}
    if codes:
        marks = ",".join("?" for _ in codes)
        facets["my_characters"] = [dict(r) for r in conn.execute(
            f"SELECT character, COUNT(*) AS games FROM game_players "
            f"WHERE code IN ({marks}) AND character IN ({_CHAR_MARKS}) {played.format('game_id')} "
            f"GROUP BY character ORDER BY games DESC", codes)]
        facets["opp_characters"] = [dict(r) for r in conn.execute(
            f"SELECT gp.character, COUNT(*) AS games FROM game_players gp "
            f"JOIN game_players me ON me.game_id = gp.game_id AND me.code IN ({marks}) "
            f"WHERE gp.port != me.port AND gp.character IN ({_CHAR_MARKS}) "
            f"{played.format('gp.game_id')} GROUP BY gp.character ORDER BY games DESC", codes)]
    else:
        facets["my_characters"] = [dict(r) for r in conn.execute(
            f"SELECT character, COUNT(*) AS games FROM game_players "
            f"WHERE character IN ({_CHAR_MARKS}) {played.format('game_id')} "
            "GROUP BY character ORDER BY games DESC")]
        facets["opp_characters"] = facets["my_characters"]
    if codes and include_offline:
        # Both character menus can match any offline port. Count mirrors once.
        offline = dict(conn.execute(
            f"SELECT character, COUNT(DISTINCT game_id) FROM game_players "
            f"WHERE game_id IN ({OFFLINE_GAME_IDS}) AND character IN ({_CHAR_MARKS}) "
            f"{played.format('game_id')} GROUP BY character"))
        for side in ("my_characters", "opp_characters"):
            counts = offline.copy()
            for row in facets[side]:
                char = row["character"]
                counts[char] = counts.get(char, 0) + row["games"]
            facets[side] = [{"character": c, "games": counts[c]}
                            for c in sorted(counts, key=counts.get, reverse=True)]
    facets["stages"] = [dict(r) for r in conn.execute(
        f"SELECT stage, COUNT(*) AS games FROM games "
        f"WHERE parse_ok=1 AND stage IN ({_STAGE_MARKS}) {played.format('id')} "
        f"GROUP BY stage ORDER BY games DESC")]
    return facets
