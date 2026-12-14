"""Local Combo Video song files and saved projects in the Tracker index."""
import json
import logging
import sqlite3
import time

from core.config import STORAGE_PATH
from ...store import indexer
from .timeline import FIRST_FRAME

SONGS_DIR = STORAGE_PATH / "combo_video" / "songs"
CLIPS_DIR = STORAGE_PATH / "combo_video" / "clips"
ALLOWED_EXTS = (".mp3", ".wav", ".ogg", ".m4a", ".flac")

logger = logging.getLogger(__name__)

PROJECT_COLUMNS = """
    id INTEGER PRIMARY KEY,
    song_id INTEGER REFERENCES cv_songs(id) ON DELETE SET NULL,
    name TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    timeline_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
"""


def connect():
    conn = indexer.connect()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS cv_songs (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, ext TEXT NOT NULL,
            created_at REAL NOT NULL
        )""")
        if not any(c["name"] == "analysis_json" for c in conn.execute("PRAGMA table_info(cv_songs)")):
            # The song's beats (beats.py), found once when it is added.
            try:
                with conn:
                    conn.execute("ALTER TABLE cv_songs ADD COLUMN analysis_json TEXT")
            except sqlite3.OperationalError:
                pass                                # another connection added it first
        conn.execute(f"CREATE TABLE IF NOT EXISTS cv_timelines ({PROJECT_COLUMNS})")
        # One real render per project clip (clip_cache.py). The spec is JSON so
        # a later per-clip option joins the key without a schema change.
        conn.execute("""CREATE TABLE IF NOT EXISTS cv_clip_renders (
            timeline_id INTEGER NOT NULL, clip_id TEXT NOT NULL, key TEXT NOT NULL,
            spec_json TEXT NOT NULL, bytes INTEGER NOT NULL DEFAULT 0,
            frames INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
            PRIMARY KEY (timeline_id, clip_id)
        )""")
        # A clip render that failed, by the key it failed at: the clip shows
        # Failed with the reason until it renders or the failure is dismissed.
        conn.execute("""CREATE TABLE IF NOT EXISTS cv_clip_render_failures (
            timeline_id INTEGER NOT NULL, clip_id TEXT NOT NULL, key TEXT NOT NULL,
            error TEXT NOT NULL, failed_at REAL NOT NULL,
            PRIMARY KEY (timeline_id, clip_id)
        )""")
        if any(c["notnull"] for c in conn.execute("PRAGMA table_info(cv_timelines)")
               if c["name"] == "song_id"):
            # Recheck with the write lock held. Old generated edits survive and
            # a project can now exist without a song.
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if any(c["name"] == "params_json"
                       for c in conn.execute("PRAGMA table_info(cv_timelines)")):
                    conn.execute(f"CREATE TABLE cv_editor_projects ({PROJECT_COLUMNS})")
                    columns = "id, song_id, name, version, timeline_json, created_at, updated_at"
                    conn.execute(f"INSERT INTO cv_editor_projects ({columns}) "
                                 f"SELECT {columns} FROM cv_timelines")
                    conn.execute("DROP TABLE cv_timelines")
                    conn.execute("ALTER TABLE cv_editor_projects RENAME TO cv_timelines")
        return conn
    except Exception:
        conn.close()
        raise


def song_path(song_id, ext):
    return SONGS_DIR / f"{song_id}{ext}"


def create_song(name, ext, file_storage):
    """Publish the database row only after its audio file is saved."""
    SONGS_DIR.mkdir(parents=True, exist_ok=True)
    conn = connect()
    dest = None
    try:
        with conn:
            song_id = conn.execute(
                "INSERT INTO cv_songs(name, ext, created_at) VALUES(?,?,?)",
                (name, ext, time.time())).lastrowid
            dest = song_path(song_id, ext)
            file_storage.save(str(dest))
    except Exception:
        if dest is not None:
            dest.unlink(missing_ok=True)
        raise
    finally:
        conn.close()
    return {"id": song_id, "name": name, "ext": ext}


def list_songs():
    conn = connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, ext, created_at FROM cv_songs ORDER BY created_at DESC")]
    finally:
        conn.close()


def get_song(song_id):
    conn = connect()
    try:
        row = conn.execute("SELECT id, name, ext, created_at FROM cv_songs WHERE id=?",
                           (song_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def song_analysis(song, *, compute=True):
    """A song's beats (beats.py): kept in its record, found now when it has none yet (a song added before
    beats were kept, or one whose analysis failed). None when the song cannot be read."""
    from . import beats
    conn = connect()
    try:
        row = conn.execute("SELECT analysis_json, ext, created_at FROM cv_songs WHERE id=?",
                           (song["id"],)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    if row["analysis_json"]:
        try:
            kept = json.loads(row["analysis_json"])
            if kept.get("v") == beats.VERSION:
                return kept if kept.get("beats") is not None else None
        except ValueError:
            pass
    if not compute:
        return None
    from core.media_tools import get_ffmpeg
    ffmpeg, path = get_ffmpeg(), song_path(song["id"], row["ext"])
    if not ffmpeg or not path.is_file():
        return None
    stamp = _stamp(path)
    try:
        analysis = beats.analyse(path, ffmpeg)
    except Exception as e:  # noqa: BLE001 - a song that cannot be read has no beats; it still plays
        logger.warning("could not find the beats of song %s: %s", song["id"], e)
        analysis = {"v": beats.VERSION, "beats": None, "error": str(e)[:200]}
    if _stamp(path) != stamp:
        return None                    # the song was deleted (and its id maybe reused) while it was read
    conn = connect()
    try:
        with conn:
            # only onto the same song: a song deleted meanwhile and its id given to a new one is not it
            kept = conn.execute("UPDATE cv_songs SET analysis_json=? WHERE id=? AND ext=? AND created_at=?",
                                (json.dumps(analysis), song["id"], row["ext"], row["created_at"])).rowcount
    finally:
        conn.close()
    if not kept:
        return None
    return analysis if analysis.get("beats") is not None else None


def _stamp(path):
    try:
        stat = path.stat()
        return stat.st_size, stat.st_mtime_ns
    except OSError:
        return None


def delete_song(song_id):
    conn = connect()
    try:
        with conn:
            # Invalidate open editors using this song before the FK clears it.
            conn.execute("UPDATE cv_timelines SET version=version+1 WHERE song_id=?", (song_id,))
            row = conn.execute("DELETE FROM cv_songs WHERE id=? RETURNING ext",
                               (song_id,)).fetchone()
            if row is None:
                return False
            song_path(song_id, row["ext"]).unlink(missing_ok=True)
        return True
    finally:
        conn.close()


def save_timeline(song_id, timeline, name, *, timeline_id=None, base_version=None):
    now = time.time()
    conn = connect()
    try:
        with conn:
            if timeline_id is None:
                row = conn.execute(
                    "INSERT INTO cv_timelines(song_id, name, timeline_json, created_at, updated_at)"
                    " VALUES(?,?,?,?,?) RETURNING id, version",
                    (song_id, name, json.dumps(timeline), now, now)).fetchone()
            else:
                row = conn.execute(
                    "UPDATE cv_timelines SET song_id=?, name=?, timeline_json=?,"
                    " version=version+1, updated_at=? WHERE id=? AND version=? RETURNING id, version",
                    (song_id, name, json.dumps(timeline), now, timeline_id, base_version)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _legacy_edit(conn, timeline):
    """Open old generated projects as a sequence of their existing cuts."""
    entries = []
    for i, entry in enumerate(timeline.get("entries") or []):
        game = conn.execute("SELECT last_frame FROM games WHERE id=?",
                            (entry["game_id"],)).fetchone()
        indexed_end = game["last_frame"] if game else None
        source_end = max(FIRST_FRAME, indexed_end if indexed_end is not None else entry["end_frame"])
        first = max(FIRST_FRAME, min(entry["start_frame"], source_end))
        last = max(first, min(entry["end_frame"], source_end))
        entries.append({
            "id": f"legacy-{i}", "game_id": entry["game_id"],
            "name": f"Replay {entry['game_id']}", "start_frame": first,
            "end_frame": last, "source_end": source_end,
            "transition": "cut", "camera": [],
        })
    return {"entries": entries, "bin": [],
            "music": {"offset": max(0, timeline.get("t0") or 0),
                      "volume": 100, "fade_out": 0}}


def get_timeline(timeline_id):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM cv_timelines WHERE id=?", (timeline_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        timeline = json.loads(result.pop("timeline_json"))
        if "music" not in timeline:
            timeline = _legacy_edit(conn, timeline)
        result["timeline"] = timeline
        return result
    finally:
        conn.close()


def list_timelines():
    conn = connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, updated_at FROM cv_timelines ORDER BY updated_at DESC, id DESC")]
    finally:
        conn.close()


def delete_timeline(timeline_id):
    conn = connect()
    try:
        with conn:
            deleted = conn.execute("DELETE FROM cv_timelines WHERE id=?", (timeline_id,)).rowcount > 0
    finally:
        conn.close()
    if deleted:
        from . import clip_cache
        clip_cache.forget(timeline_id)
    return deleted
