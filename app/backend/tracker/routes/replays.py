"""Replays: identity (which connect codes are the player's), replay folders
and scans, and the replay list (filters, month buckets, final stocks,
open in the Slippi Launcher, reveal the file).

A scan is a ``replay_scan`` job (core/jobs.py): POST /replays/scan starts one,
and the screen follows its record. Routes attach to nucleome_bp
(tracker/routes/nucleome.py).
"""
import json
import os
import subprocess
import sys
import threading
from contextlib import closing

from flask import jsonify, request

from core import jobs
from core.child_env import child_environment
from core.path_safety import NotLocalPath
from tracker.cloud import vault_client, vault_sync
from tracker.routes import nucleome
from tracker.routes.nucleome import _day_arg, _practice_arg, _synced_game_ids, nucleome_bp
from tracker.store import identity, indexer
from tracker.store.games import _validate_indexed_path
from tracker.store.slp_meta import SlpParseError
from tracker.store.slpz import playable


# identity code helpers moved to tracker.store.identity so other
# blueprints (combo_video) can resolve "me" the same way
_seen_login_codes = identity.seen_login_codes
_user_codes = identity.user_codes


@nucleome_bp.route("/identity", methods=["GET"])
def get_identity():
    conn = indexer.connect()
    try:
        codes = _user_codes(conn)
        login_codes, active = _seen_login_codes(conn)
        accounts = identity.get_launcher_accounts()
        return jsonify({
            "netplay": identity.get_netplay_identity(),
            "launcher_accounts": accounts,
            "replay_root": identity.replay_root(conn),
            "user_codes": codes,
            # Slippi logins seen on this machine and not removed
            "login_codes": login_codes,
            "active_login_code": active,  # the only one locked in the UI
            # codes recovered by matching launcher account names against
            # in-game netplay names — "your other Slippi accounts"
            "account_suggestions": indexer.codes_for_account_names(
                conn, accounts, exclude_codes=codes),
            **indexer.alias_summary(conn, codes),
            "index": indexer.index_counts(conn),
        })
    finally:
        conn.close()


@nucleome_bp.route("/identity/codes", methods=["POST"])
def set_identity_codes():
    """Set the full list of codes that are "me". The active Slippi login
    always stays; a past login left out is forgotten until it is the active
    login again (identity.set_codes)."""
    codes = (request.get_json(silent=True) or {}).get("codes")
    if not isinstance(codes, list) or not all(isinstance(c, str) for c in codes):
        return jsonify({"error": "codes must be a list of strings"}), 400
    conn = indexer.connect()
    try:
        _seen, active = _seen_login_codes(conn)
        before = identity.known_user_codes(conn)
        saved = identity.set_codes(conn, codes, active)
        vault_client.note_codes_edit(conn, before, saved)
        token = (nucleome._stored_token(conn)
                 if nucleome.VAULT_ENABLED and set(saved) != set(before) else None)
    finally:
        conn.close()
    if token:
        _publish_codes(token)
    return jsonify({"user_codes": saved})


def _publish_codes(token):
    """Reconcile the edited list with the cloud vault now, in the background,
    so the phone stops counting a removed code before the next sync. Offline
    is fine: the next sync merges the same edit (vault_client.sync_codes)."""
    def run():
        conn = indexer.connect()
        try:
            vault_client.sync_codes(conn, token)
        except Exception:                                     # noqa: BLE001
            pass
        finally:
            conn.close()

    threading.Thread(target=run, daemon=True, name="identity-codes-publish").start()


@nucleome_bp.route("/replays/scan", methods=["POST"])
def scan_replays():
    with indexer.SCAN_START_LOCK:
        return _busy_scan() or jsonify({"started": True, "job_id": indexer.start_scan()})


def _busy_scan():
    running = jobs.active_job(indexer.SCAN_KIND)
    if running:
        return jsonify({"error": "A replay scan is running. Try again when it finishes.",
                        "job_id": running.id}), 409
    return None


@nucleome_bp.route("/replays/folders", methods=["GET", "POST"])
def replay_folders():
    if request.method == "POST":
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Choose a folder to add or remove."}), 400
        return _edit_replay_folders(body.get("action"), body.get("path"), body.get("keep_games"))
    with closing(indexer.connect()) as conn:
        return jsonify({"folders": identity.replay_folders(conn)})


def _edit_replay_folders(action, value, keep_games):
    if action not in ("add", "remove"):
        return jsonify({"error": "Choose a folder to add or remove."}), 400
    if action == "remove" and not isinstance(keep_games, bool):
        return jsonify({"error": "Choose whether to keep or forget the folder's games."}), 400
    try:
        path = identity.replay_folder_path(value, field="path")
        with indexer.SCAN_START_LOCK:
            busy = _busy_scan()
            if busy:
                return busy
            if action == "add":
                identity.check_replay_folder(path)
            with closing(indexer.connect()) as conn:
                error = _save_replay_folders(conn, action, path, keep_games)
                if error:
                    return jsonify({"error": error}), 400
                folders = identity.replay_folders(conn)
            job_id = indexer.start_scan() if action == "add" else None
    except NotLocalPath as error:
        return jsonify({"error": str(error), "code": "not_a_local_path", "field": "path"}), 400
    except (OSError, ValueError) as error:
        return jsonify({"error": f"Cannot open that replay folder. {error}"}), 400
    return jsonify({"folders": folders, "started": job_id is not None, "job_id": job_id})


def _save_replay_folders(conn, action, path, keep_games):
    key = identity.replay_path_key(path)
    folders = {identity.replay_path_key(f["path"]): f["source"]
               for f in identity.replay_folders(conn, check_availability=False)}
    added = identity.added_replay_folders(conn)
    if action == "add":
        if key not in folders:
            indexer.kv_set(conn, identity.REPLAY_FOLDERS_KEY, [*added.values(), path])
        return None
    if folders.get(key) != "added":
        return "Choose one of the folders you added."

    del added[key]
    legacy = indexer.kv_get(conn, identity.LEGACY_REPLAY_ROOT_KEY)
    try:
        removed_legacy = identity.replay_path_key(identity.replay_folder_path(legacy)) == key
    except NotLocalPath:
        removed_legacy = False
    # A legacy override also supplies Unlocked's write destination. Drop
    # it atomically when the user removes it from the list.
    with conn:
        conn.execute("INSERT INTO kv(key, value) VALUES(?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (identity.REPLAY_FOLDERS_KEY, json.dumps(list(added.values()))))
        if removed_legacy:
            conn.execute("DELETE FROM kv WHERE key=?", (identity.LEGACY_REPLAY_ROOT_KEY,))
        if not keep_games:
            indexer.forget_replay_folder(conn, key)
    return None


@nucleome_bp.route("/replays/status", methods=["GET"])
def index_status():
    """Index counts; a running scan is its job's record."""
    conn = indexer.connect()
    try:
        return jsonify({"index": indexer.index_counts(conn)})
    finally:
        conn.close()


def _result_arg():
    v = request.args.get("result")
    return v if v in ("win", "loss") else None


def _teams_arg():
    v = request.args.get("teams")
    return {"singles": 0, "doubles": 1}.get(v)  # None if unset/other


def _int_arg(name):
    v = request.args.get(name)
    return int(v) if v not in (None, "") else None


def _browser_filters(conn):
    day = _day_arg("date")
    scope = "offline" if request.args.get("result") == "offline" else "browser"
    return dict(user_codes=_user_codes(conn), scope=scope,
                my_char=_int_arg("my_char"), opp_char=_int_arg("opp_char"),
                stage=_int_arg("stage"), opponent=request.args.get("opponent") or None,
                result=_result_arg(), teams=_teams_arg(), start=day, end=day,
                practice=_practice_arg())


@nucleome_bp.route("/replays", methods=["GET"])
def list_replays():
    conn = indexer.connect()
    try:
        result = indexer.query_games(
            conn, **_browser_filters(conn), month=request.args.get("month") or None,
            limit=min(_int_arg("limit") or 50, 200), offset=_int_arg("offset") or 0)
        # `synced` drives the row's share-link button: only a game already in
        # the cloud vault has a public page to link to.
        synced = _synced_game_ids(conn, [g["id"] for g in result["games"]])
        links = {}
        if nucleome.VAULT_ENABLED:
            vault_sync.ensure_schema(conn)
            ids = [g["id"] for g in result["games"]]
            if ids:
                marks = ",".join("?" for _ in ids)
                links = {r["game_id"]: r["url"].split("/combo/")[0] for r in conn.execute(
                    f"SELECT game_id, url FROM vault_shared_links WHERE game_id IN ({marks})", ids)}
        for g in result["games"]:
            g["share_url"] = links.get(g["id"])
            g["synced"] = g["id"] in synced
        return jsonify(result)
    except ValueError:
        return jsonify({"error": "bad numeric filter"}), 400
    finally:
        conn.close()


@nucleome_bp.route("/replays/me", methods=["POST"])
def mark_me():
    """Which player the user was in offline games: {marks: {game id: port or
    null}}. Answers `similar`, the unmarked offline games (same shape) where
    one player used the same character, when a single game was marked;
    `practice` includes the games a list with practice=1 shows."""
    body = request.get_json(silent=True) or {}
    marks = body.get("marks")
    if not isinstance(marks, dict) or not marks:
        return jsonify({"error": "marks must map game ids to ports"}), 400
    with closing(indexer.connect()) as conn:
        try:
            with conn:
                for game_id, port in marks.items():
                    indexer.set_me_port(conn, int(game_id), port)
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        (game_id, port), *more = marks.items()
        similar = ({} if more or port is None
                   else indexer.same_character_games(conn, int(game_id), port,
                                                     practice=body.get("practice") is True))
        return jsonify({"similar": similar})


@nucleome_bp.route("/replays/facets", methods=["GET"])
def replay_facets():
    conn = indexer.connect()
    try:
        scope = request.args.get("scope")
        source = request.args.get("source") or "online"  # the Stats page's filter
        if source not in indexer.STATS_SOURCES:
            return jsonify({"error": "bad source"}), 400
        codes = [] if scope == "library" else _user_codes(conn)
        return jsonify(indexer.filter_facets(conn, codes, include_offline=scope == "browser",
                                             practice=_practice_arg(), source=source))
    finally:
        conn.close()


@nucleome_bp.route("/replays/months", methods=["GET"])
def replay_months():
    """[{ym, count}] month buckets for the collapsible list, honouring the
    active filters (same args as /replays minus paging)."""
    conn = indexer.connect()
    try:
        return jsonify({"months": indexer.query_month_buckets(conn, **_browser_filters(conn))})
    except ValueError:
        return jsonify({"error": "bad numeric filter"}), 400
    finally:
        conn.close()


@nucleome_bp.route("/replays/watch", methods=["POST"])
def watch_replay():
    path = (request.get_json(silent=True) or {}).get("path")
    conn = indexer.connect()
    try:
        valid = _validate_indexed_path(conn, path)
    finally:
        conn.close()
    if not valid:
        return jsonify({"error": "unknown replay path"}), 404
    try:
        valid = playable(valid)
        if sys.platform == "win32":
            os.startfile(valid)  # opens with the .slp handler (Slippi Launcher)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", valid], env=child_environment())
        else:
            subprocess.Popen(["xdg-open", valid], env=child_environment())
        return jsonify({"ok": True})
    except (OSError, SlpParseError) as e:
        return jsonify({"error": str(e)}), 500


@nucleome_bp.route("/replays/stocks", methods=["POST"])
def get_stocks():
    """Final stock counts for a batch of games, for the row summary. Body:
    {game_ids: [..]} -> {game_id: {port: stocks}}. Read from each .slp's last
    frame (cheap) and cached in the kv store keyed by game id + file mtime."""
    from tracker.store.slp_meta import read_final_stocks
    ids = (request.get_json(silent=True) or {}).get("game_ids")
    if not isinstance(ids, list):
        return jsonify({"error": "game_ids must be a list"}), 400
    out = {}
    conn = indexer.connect()
    try:
        for gid in ids[:200]:
            row = conn.execute(
                "SELECT path FROM games WHERE id=? AND parse_ok=1", (gid,)).fetchone()
            if not row or not os.path.exists(row["path"]):
                continue
            try:
                mtime = int(os.path.getmtime(row["path"]))
            except OSError:
                continue
            ck = f"stocks:{gid}"
            cached = indexer.kv_get(conn, ck)
            if cached and cached.get("m") == mtime:
                out[str(gid)] = cached["s"]
                continue
            stocks = {str(p): s for p, s in read_final_stocks(row["path"]).items()}
            indexer.kv_set(conn, ck, {"m": mtime, "s": stocks})
            out[str(gid)] = stocks
    finally:
        conn.close()
    return jsonify(out)


@nucleome_bp.route("/replays/reveal", methods=["POST"])
def reveal_replay():
    path = (request.get_json(silent=True) or {}).get("path")
    conn = indexer.connect()
    try:
        valid = _validate_indexed_path(conn, path)
    finally:
        conn.close()
    if not valid:
        return jsonify({"error": "unknown replay path"}), 404
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(valid)], env=child_environment())
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(valid)], env=child_environment())
    return jsonify({"ok": True})
