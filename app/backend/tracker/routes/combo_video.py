"""Local replay editing, music and video exports for Tracker."""
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file

from core.child_env import child_environment
from core.media_tools import get_ffmpeg
from tracker.store import indexer
from tracker.replays import recording
from tracker.video.combo_video import (assemble, beat_sync, camera, clip_cache, framing, hits, replay_positions, store,
                                       timeline, transitions)
from core import gates

logger = logging.getLogger(__name__)

NUCLEOME_ENABLED = gates.enabled('nucleome')
COMBO_VIDEO_ENABLED = gates.enabled('combo_video')

combo_video_bp = Blueprint("combo_video", __name__,
                           url_prefix="/api/nucleome/combo-video")


@combo_video_bp.before_request
def _refuse_when_gated():
    if not NUCLEOME_ENABLED or not COMBO_VIDEO_ENABLED:
        return jsonify({"error": "the Combo Video editor is not available "
                                 "in this build"}), 404


# ------------------------------------------------------------------- songs

@combo_video_bp.route("/songs", methods=["POST"])
def upload_song():
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify({"error": "no file provided"}), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in store.ALLOWED_EXTS:
        return jsonify({"error": f"unsupported format {ext or '(none)'} — use "
                        + ", ".join(store.ALLOWED_EXTS)}), 400
    name = (request.form.get("name") or Path(f.filename).stem).strip()[:120]
    name = re.sub(r"\s+", " ", name) or "Untitled"
    try:
        song = store.create_song(name, ext, f)
    except OSError as e:
        logger.exception("song upload failed")
        return jsonify({"error": f"could not save song: {e}"}), 500
    # Its beats, once, now (beats.py; Sync hits to the beat and the user's AI read them).
    try:
        store.song_analysis(song)
    except Exception:  # noqa: BLE001 - the song is added; its beats are found when first asked
        logger.exception("song analysis failed")
    return jsonify({"success": True, "song": song})


@combo_video_bp.route("/songs", methods=["GET"])
def list_songs():
    return jsonify({"songs": store.list_songs()})


@combo_video_bp.route("/songs/<int:song_id>", methods=["GET"])
def get_song(song_id):
    song = store.get_song(song_id)
    if song is None:
        return jsonify({"error": "song not found"}), 404
    return jsonify(song)


@combo_video_bp.route("/songs/<int:song_id>", methods=["DELETE"])
def delete_song(song_id):
    try:
        removed = store.delete_song(song_id)
    except PermissionError:
        return jsonify({"error": "The song is in use. Close its preview and retry."}), 409
    if not removed:
        return jsonify({"error": "song not found"}), 404
    return jsonify({"success": True})


@combo_video_bp.route("/songs/<int:song_id>/beats", methods=["GET"])
def song_beats(song_id):
    """The song's beats (seconds into the song), its tempo and length."""
    song = store.get_song(song_id)
    if song is None:
        return jsonify({"error": "song not found"}), 404
    analysis = store.song_analysis(song)
    if analysis is None:
        return jsonify({"error": "The song's beats could not be found."}), 422
    return jsonify({"song_id": song_id, "seconds": analysis.get("seconds"), "tempo": analysis.get("tempo"),
                    "beats": analysis.get("beats") or []})


@combo_video_bp.route("/songs/<int:song_id>/audio", methods=["GET"])
def song_audio(song_id):
    song = store.get_song(song_id)
    if song is None:
        return jsonify({"error": "song not found"}), 404
    path = store.song_path(song_id, song["ext"])
    if not path.exists():
        return jsonify({"error": "song file is missing"}), 404
    # conditional=True gives Range support so <audio> can seek
    return send_file(path, conditional=True)


@combo_video_bp.route("/replays", methods=["GET"])
def list_replays():
    """Browse the whole local replay index, independent of Tracker identity."""
    conn = indexer.connect()
    try:
        return jsonify(indexer.query_games(
            conn, user_codes=[], month=request.args.get("month") or None,
            my_char=request.args.get("my_char", type=int), opp_char=request.args.get("opp_char", type=int),
            stage=request.args.get("stage", type=int), practice=request.args.get("practice") == "1",
            limit=20, offset=max(0, request.args.get("offset", 0, type=int))))
    finally:
        conn.close()


@combo_video_bp.route("/timelines", methods=["GET"])
def list_timelines():
    return jsonify({"timelines": store.list_timelines()})


def _save_timeline(timeline_id=None):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "project must be an object"}), 400
    name = body.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        return jsonify({"error": "project name is required (up to 120 characters)"}), 400
    version = body.get("base_version")
    if timeline_id is not None and (type(version) is not int or not 0 < version < 2**53):
        return jsonify({"error": "project version is required"}), 400
    song_id = body.get("song_id")
    if song_id is not None and (type(song_id) is not int or not 0 < song_id < 2**53
                                or store.get_song(song_id) is None):
        return jsonify({"error": "song not found"}), 400

    conn = indexer.connect()
    bounds = {}

    def source_end(game_id, end):
        if game_id not in bounds:
            row = conn.execute("SELECT last_frame FROM games WHERE id=? AND parse_ok=1",
                               (game_id,)).fetchone()
            if row is None:
                # Keep the edit saveable when a replay has been moved or
                # forgotten. Preview and export will report it unavailable.
                bounds[game_id] = None
            else:
                bounds[game_id] = row["last_frame"]
        return end if bounds[game_id] is None else bounds[game_id]

    try:
        edit = body.get("timeline")
        if not isinstance(edit, dict):
            raise ValueError("timeline must be an object")
        canonical = {
            "entries": timeline.normalize_clips(edit.get("entries"), source_end),
            "bin": timeline.normalize_clips(edit.get("bin", []), source_end),
            "music": timeline.music_settings(edit.get("music", {})),
            "look": timeline.look_settings(edit.get("look")),
            **timeline.style_settings(edit.get("camera_style")),
            **timeline.project_options(edit),
        }
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    finally:
        conn.close()
    # Sync hits to the beat: every clip's warp worked out again for where it now sits (beat_sync.py).
    beat_sync.apply(canonical, store.get_song(song_id) if song_id is not None else None)

    try:
        saved = store.save_timeline(song_id, canonical, name.strip(),
                                    timeline_id=timeline_id, base_version=version)
    except sqlite3.IntegrityError:
        return jsonify({"error": "song was removed while saving"}), 409
    if saved is None:
        if store.get_timeline(timeline_id) is None:
            return jsonify({"error": "project not found"}), 404
        return jsonify({"error": "Project changed elsewhere. Reopen it before saving."}), 409
    # A clip taken off the timeline takes its real render with it.
    clip_cache.forget(saved["id"], keep={entry["id"] for entry in canonical["entries"]})
    return jsonify({**saved, "song_id": song_id, "name": name.strip(), "timeline": canonical})


@combo_video_bp.route("/timelines", methods=["POST"])
def create_timeline():
    return _save_timeline()


@combo_video_bp.route("/timelines/<int:timeline_id>", methods=["PUT"])
def update_timeline(timeline_id):
    return _save_timeline(timeline_id)


@combo_video_bp.route("/timelines/<int:timeline_id>", methods=["GET"])
def get_timeline(timeline_id):
    stored = store.get_timeline(timeline_id)
    if stored is None:
        return jsonify({"error": "timeline not found"}), 404
    return jsonify(stored)


@combo_video_bp.route("/timelines/<int:timeline_id>", methods=["DELETE"])
def delete_timeline(timeline_id):
    if not store.delete_timeline(timeline_id):
        return jsonify({"error": "timeline not found"}), 404
    return jsonify({"success": True})


# ------------------------------------------------------------ lite export

def _safe_name(name):
    return re.sub(r"[^\w-]+", "_", name).strip("_") or "combo_video"


@combo_video_bp.route("/export/mux", methods=["POST"])
def export_mux():
    """Finish a browser-encoded Watch Lite video with the project's music."""
    video = request.files.get("video")
    if video is None:
        return jsonify({"error": "no video provided"}), 400
    try:
        frames = int(request.form.get("frames", ""))
        if not 0 < frames <= 2**31 - 1:
            raise ValueError("invalid frame count")
        song_id = request.form.get("song_id")
        song_id = int(song_id) if song_id else None
        if song_id is not None and not 0 < song_id < 2**53:
            raise ValueError("invalid song ID")
        music = timeline.music_settings(json.loads(request.form.get("music", "{}")))
    except ValueError:
        return jsonify({"error": "invalid frame count or music settings"}), 400
    try:
        # The transitions the window could not draw (transitions.py), blended over its video.
        blend = transitions.mux_graph(request.form.get("clips"), frames)
    except ValueError as exc:
        return jsonify({"error": f"invalid clips: {exc}"}), 400
    song = store.get_song(song_id) if song_id is not None else None
    if song_id is not None and song is None:
        return jsonify({"error": "song not found"}), 404
    codec = request.form.get("codec", "avc")
    if codec not in ("avc", "vp9"):
        return jsonify({"error": "unsupported video codec"}), 400
    ffmpeg = get_ffmpeg()
    if not ffmpeg:
        return jsonify({"error": "ffmpeg is required to finish the export"}), 500

    rec_dir = Path(recording.recording_dir())
    rec_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = _safe_name(request.form.get("name", "")[:60])
    out_path = rec_dir / f"{name}_light_{stamp}_{uuid.uuid4().hex[:6]}.mp4"
    partial = out_path.with_suffix(".part.mp4")

    try:
        with tempfile.TemporaryDirectory(prefix="combo-video-") as work:
            raw = Path(work) / "video.mp4"
            video.save(raw)
            args = [ffmpeg, "-y", "-v", "error", "-i", str(raw)]
            graph = [blend] if blend else []
            if song:
                song_file = store.song_path(song["id"], song["ext"])
                if not song_file.is_file():
                    return jsonify({"error": "song file is missing"}), 404
                args += ["-i", str(song_file)]
                graph.append(timeline.audio_filter("1:a", music, frames))
            if graph:
                # in a file: the blends of many clips are longer than a Windows command line may be
                graph_path = Path(work) / "graph.txt"
                graph_path.write_text(";".join(graph), encoding="utf-8")
                args += [assemble.graph_option(ffmpeg), str(graph_path)]
            args += ["-map", "[vout]" if blend else "0:v"]
            if song:
                args += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
            else:
                args += ["-an"]
            args += (["-c:v", "copy"] if codec == "avc" and not blend else
                     ["-c:v", "libx264", "-preset", "medium", "-crf", "18",
                      "-pix_fmt", "yuv420p"])
            proc = assemble._run_ffmpeg([*args, "-movflags", "+faststart", str(partial)], 600)
            if proc.returncode != 0:
                err = (proc.stderr or b"").decode("utf-8", "replace").strip()
                logger.error("combo video mux failed: %s", err)
                return jsonify({"error": f"ffmpeg mux failed: {err[-400:]}"}), 500
            partial.replace(out_path)
    except (OSError, subprocess.TimeoutExpired):
        logger.exception("combo video export failed")
        return jsonify({"error": "Could not finish the MP4 export."}), 500
    finally:
        partial.unlink(missing_ok=True)
    return jsonify({"success": True, "path": str(out_path)})


# ----------------------------------------------------------- final render

@combo_video_bp.route("/export/start", methods=["POST"])
def export_start():
    """Start the real-footage final render of a saved timeline. Clips whose
    up-to-date footage is cached (Render this clip, an earlier render) are
    reused; the rest are recorded with their looks."""
    body = request.get_json(silent=True) or {}
    timeline_id = body.get("timeline_id")
    stored = store.get_timeline(timeline_id) if type(timeline_id) is int else None
    if stored is None:
        return jsonify({"error": "timeline not found"}), 404
    entries = stored["timeline"].get("entries") or []
    if not entries:
        return jsonify({"error": "the timeline is empty"}), 400

    if body.get("version", stored["version"]) != stored["version"]:
        return jsonify({"error": "Project changed. Save it again before rendering."}), 409

    # Each clip renders with the project's skins under its own overrides, both
    # saved with the project. A caller may still name the project's skins here
    # (the playlist vocabulary: char_selections / stage_selections).
    if body.get("char_selections") or body.get("stage_selections"):
        try:
            look = timeline.look_settings({"characters": body.get("char_selections") or {},
                                           "stages": body.get("stage_selections") or {}})
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        stored = {**stored, "timeline": {**stored["timeline"], "look": look}}
    err = assemble.check_looks(stored["timeline"])
    if err:
        return jsonify({"error": err}), 400

    job_id, err = assemble.start_export(timeline_id, stored=stored)
    if not job_id:
        return jsonify({"error": err}), 409
    # The render is a job (core/jobs.py): follow it at /api/jobs/<job_id>,
    # cancel it at /api/jobs/<job_id>/cancel.
    return jsonify({"started": True, "job_id": job_id})


# ------------------------------------------------------------ clip renders
#
# "Render this clip": the final render's recorder for one timeline clip,
# kept with the project (clip_cache.py). The editor sends its current clips,
# saved or not, so a change to the recording settings shows as stale.

def _editor_timeline(body):
    """The editor's clips and project skins from a request, validated."""
    edit = body.get("timeline")
    if not isinstance(edit, dict):
        raise ValueError("timeline must be an object")
    return {"entries": timeline.normalize_clips(edit.get("entries") or [],
                                                lambda _game, end: max(end, 2**31 - 1)),
            "look": timeline.look_settings(edit.get("look")),
            **timeline.style_settings(edit.get("camera_style")),
            **timeline.project_options(edit)}


def _project_id(body):
    timeline_id = body.get("timeline_id")
    if timeline_id is None:
        return None
    if type(timeline_id) is not int or store.get_timeline(timeline_id) is None:
        raise LookupError("project not found")
    return timeline_id


def _clip_url(key):
    return f"{combo_video_bp.url_prefix}/clip-renders/{key}/video"


@combo_video_bp.route("/clip-renders/status", methods=["POST"])
def clip_render_status():
    """Each clip's footage: rendered, stale (and what changed), light or
    missing; plus recorder availability, any fallback note, and disk usage."""
    body = request.get_json(silent=True) or {}
    try:
        edit = _editor_timeline(body)
        timeline_id = _project_id(body)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    result = clip_cache.status(timeline_id, edit)
    for info in result["clips"].values():
        if info["state"] == "rendered":
            info["url"] = _clip_url(info["key"])
        elif info.get("rendered_key"):           # stale, or failed with old footage
            info["url"] = _clip_url(info["rendered_key"])
    return jsonify(result)


@combo_video_bp.route("/clip-renders", methods=["POST"])
def clip_render_start():
    """Render one clip of a saved project as the editor holds it now. Answers
    ``{job_id}`` (follow it at /api/jobs; a second request queues behind the
    first), or ``{rendered: key}`` when that footage already exists."""
    body = request.get_json(silent=True) or {}
    try:
        timeline_id = _project_id(body)
        edit = _editor_timeline({"timeline": {"entries": [body.get("clip")],
                                              "look": body.get("look"),
                                              "camera_style": body.get("camera_style")}})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    if timeline_id is None:
        return jsonify({"error": "Save the project before rendering a clip."}), 400
    result = assemble.start_clip_render(timeline_id, edit["entries"][0], edit["look"],
                                        edit.get("camera_style"))
    if "error" in result:
        return jsonify({k: v for k, v in result.items() if k != "status"}), result["status"]
    return jsonify(result)


CAMERA_PATH_MAX_FRAMES = 36000          # ten minutes of replay


@combo_video_bp.route("/camera-path", methods=["POST"])
def camera_path_table():
    """A Path camera's per-frame table for the editor's preview: the same
    function the real render hands to its hook (framing.path_table, then
    camera_path.table). Body ``{camera: {mode: "path", keyframes},
    start_frame, end_frame, game_id?}`` (replay frames; game_id is the clip's
    game, needed when a keyframe fits or follows the fighters) -> ``{first,
    cameras: [[eye x, y, z, interest x, y, z, fov], ...]}``, one row per
    frame from start_frame to end_frame."""
    body = request.get_json(silent=True) or {}
    settings = camera.camera_settings(body.get("camera"))
    start, end = body.get("start_frame"), body.get("end_frame")
    if not camera.is_path(settings):
        return jsonify({"error": "camera must be a path with at least one keyframe"}), 400
    if type(start) is not int or type(end) is not int or not 0 <= end - start < CAMERA_PATH_MAX_FRAMES:
        return jsonify({"error": "invalid replay frame range"}), 400
    positions = None
    if framing.needs_replay(settings["keyframes"]):
        game_id = body.get("game_id")
        path = beat_sync.replay_paths([game_id]).get(game_id) if type(game_id) is int else None
        if not path or not os.path.isfile(path):
            return jsonify({"error": "this path frames or follows the fighters: it needs the clip's replay"}), 400
        positions = replay_positions.load(path)
    rows, _info = framing.path_table(settings["keyframes"], start, end, positions, start, end)
    return jsonify({"first": start, "cameras": [[round(v, 3) for v in (*eye, *interest, fov)]
                                                for eye, interest, fov in rows]})


@combo_video_bp.route("/clip-hits", methods=["POST"])
def clip_hits():
    """The hits of the editor's clips, from their replays (hits.py): each move on the opponent with its damage,
    the last hit (what Cut after the last hit cuts after), whether it killed, and the impacts effects land on."""
    body = request.get_json(silent=True) or {}
    try:
        entries = timeline.normalize_clips(body.get("clips") or [], lambda _game, end: max(end, 2**31 - 1))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if len(entries) > 200:
        return jsonify({"error": "too many clips"}), 400
    paths = beat_sync.replay_paths(e["game_id"] for e in entries)
    out = {}
    for entry in entries:
        path = paths.get(entry["game_id"])
        if not path or not os.path.exists(path):
            out[entry["id"]] = {"error": "The replay is no longer in Tracker."}
            continue
        try:
            out[entry["id"]] = hits.of_clip(path, entry, hits.clip_port(entry))
        except Exception as e:  # noqa: BLE001 - said per clip
            logger.warning("could not read the hits of %s", entry["name"], exc_info=True)
            out[entry["id"]] = {"error": f"The replay could not be read: {e}"}
    return jsonify({"clips": out})


@combo_video_bp.route("/beat-sync", methods=["POST"])
def beat_sync_preview():
    """The warps Sync hits to the beat gives the editor's current clips (what a save would keep)."""
    body = request.get_json(silent=True) or {}
    song_id = body.get("song_id")
    song = store.get_song(song_id) if type(song_id) is int else None
    try:
        edit = _editor_timeline(body)
        edit["music"] = timeline.music_settings((body.get("timeline") or {}).get("music", {}))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    edit["beat_sync"] = True
    warps = beat_sync.apply(edit, song)
    return jsonify({"warps": {e["id"]: warps.get(e["id"]) for e in edit["entries"]},
                    "synced": any(warps.get(e["id"]) for e in edit["entries"])})


@combo_video_bp.route("/clip-renders/<key>/video", methods=["GET"])
def clip_render_video(key):
    path = clip_cache.clip_path(key) if clip_cache.valid_key(key) else None
    if path is None or not path.is_file():
        return jsonify({"error": "clip render not found"}), 404
    return send_file(path, mimetype="video/mp4", conditional=True)


@combo_video_bp.route("/timelines/<int:timeline_id>/clip-renders/<clip_id>/failure", methods=["DELETE"])
def clip_render_dismiss(timeline_id, clip_id):
    """Dismiss a clip's failed render: it shows its footage state again."""
    return jsonify({"success": True, "dismissed": clip_cache.dismiss(timeline_id, clip_id)})


@combo_video_bp.route("/timelines/<int:timeline_id>/clip-renders/<clip_id>", methods=["DELETE"])
def clip_render_delete(timeline_id, clip_id):
    """Delete one clip's real render. ``key`` (the footage the editor shows for
    it) goes too unless another clip's render uses it."""
    key = request.args.get("key") or ""
    freed = clip_cache.forget(timeline_id, clip_id, also={key} if key else ())
    shared = bool(key) and clip_cache.clip_path(key).is_file() if clip_cache.valid_key(key) else False
    return jsonify({"success": True, "freed_bytes": freed, "shared": shared})


@combo_video_bp.route("/export/reveal", methods=["POST"])
def export_reveal():
    path = (request.get_json(silent=True) or {}).get("path") or ""
    rec_dir = os.path.normpath(recording.recording_dir())
    norm = os.path.normpath(path)
    if not (norm.startswith(rec_dir + os.sep) and os.path.exists(norm)):
        return jsonify({"error": "unknown export"}), 404
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", norm], env=child_environment())
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(norm)], env=child_environment())
    return jsonify({"ok": True})


# --------------------------------------------------- the user's AI (MCP)
#
# A quick (light) export the user's own AI asked for (combo_video/mcp_light.py)
# is drawn by the window, like the editor's own: the window claims it, says how
# far it is, and hands back the finished file (or why it failed).

@combo_video_bp.route("/mcp-light/<job_id>", methods=["POST"])
def mcp_light_report(job_id):
    from tracker.video.combo_video import mcp_light
    status, answer = mcp_light.report(job_id, request.get_json(silent=True) or {})
    return jsonify(answer), status
