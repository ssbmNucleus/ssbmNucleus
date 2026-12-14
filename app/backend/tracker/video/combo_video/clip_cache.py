"""Real footage of one timeline clip, kept with its project.

A clip render is what the playback Dolphin records for one clip: its replay,
its frame range and its look (the Vault skins and the stage skin it is dressed
in). Its cache key is the hash of a *spec*:

    {"v": RENDER_VERSION, "game": 7, "replay": <replay mtime>, "start": 35,
     "end": 124, "skins": {"2": "<skin id>"}, "stage_skin": "<variant id>",
     "options": {...}}

A field at its default is left out of the spec. A later per-clip option that
changes what Dolphin records (a camera angle) goes under "options" the same way:
a clip that does not use it keeps its key and its footage, and the database does
not change, since the spec is stored as JSON. Unlocked footage is already
at speed, so its spec also includes its recorder, speed and beat sync.
Impact effects are applied to either recording at assembly. Bump RENDER_VERSION
only when the recorder or the cut changes what every render looks like.

Files are shared by key (CLIPS_DIR/<key>.mp4). "Render this clip" writes one;
"Render for real" writes one for each clip it records and reuses those it finds.
A record ties one project clip to the key it was last rendered at, so a clip
whose trim, skins or replay changed since is shown as stale, and its footage
can be deleted. One record per clip: a new render replaces the old record, and
an old file goes once no record names it.
"""
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field, replace

from ...store import indexer
from . import store, unlocked
from . import camera as cam
from .timeline import clip_effects, clip_speed, effective_look, frame_count, raw_frames

logger = logging.getLogger(__name__)

RENDER_VERSION = 6               # 5: cuts two frames earlier (dump slot = Slippi frame + 121); 6: the dump's
#                                  slot follows its drift (assemble.dump_slot), late clips were cut up to 7 late
_KEY = re.compile(r"[0-9a-f]{32}")


def clip_options(entry, camera_style="game"):
    """Render options of one clip beyond its trim and look, defaults left out:
    the camera it renders with (camera.py: its own, else the project's camera
    style), when it is not the game's own."""
    camera = cam.effective(entry.get("camera"), camera_style)
    return {"camera": camera} if camera else {}


def unlocked_block(camera, look):
    if camera:
        return "Real slow motion requires the game camera."
    if look:
        return "Real slow motion requires the vanilla look, without Vault skins or a custom ISO."
    return None


def make_spec(entry, replay_mtime, look, camera_style="game"):
    spec = {"v": RENDER_VERSION, "game": entry["game_id"], "replay": replay_mtime,
            "start": entry["start_frame"], "end": entry["end_frame"]}
    if look.get("characters"):
        spec["skins"] = dict(sorted(look["characters"].items()))
    if look.get("stage"):
        spec["stage_skin"] = look["stage"]
    options = clip_options(entry, camera_style)
    speed = clip_speed(entry)
    if entry.get("recorder") == unlocked.RECORDER and speed < 1 and not unlocked_block(
            options.get("camera"), look):
        options.update(recorder=unlocked.RECORDER, speed=speed, warp=entry.get("warp") or [])
    if options:
        spec["options"] = options
    return spec


def spec_key(spec):
    blob = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def valid_key(key):
    return isinstance(key, str) and _KEY.fullmatch(key) is not None


def clip_path(key):
    return store.CLIPS_DIR / f"{key}.mp4"


def _size(path):
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


@dataclass
class Clip:
    """One timeline entry as the renderer sees it."""
    entry: dict
    spec: dict = None            # None: the replay is not in the index
    key: str = None
    look: dict = field(default_factory=dict)
    replay: str = None           # the .slp path
    players: list = field(default_factory=list)
    stage: int = None
    camera: dict = None          # the camera it renders with (None: the game's)

    @property
    def path(self):
        return clip_path(self.key) if self.key else None

    @property
    def at_speed(self):
        return bool(self.spec and self.spec.get("options", {}).get("recorder") == unlocked.RECORDER)

    def dolphin(self):
        """The vanilla Dolphin recording to use if this Unlocked recording fails."""
        spec = dict(self.spec)
        del spec["options"]
        return replace(self, spec=spec, key=spec_key(spec))


def plan(timeline, entries=None):
    """The spec, key, look and camera of each clip, from the replay index.
    ``timeline`` gives the project's look and ``camera_style``."""
    look = timeline.get("look") or {}
    style = cam.camera_style(timeline.get("camera_style"))
    if entries is None:
        entries = timeline.get("entries") or []
    conn = indexer.connect()
    try:
        rows, out = {}, []
        for entry in entries:
            gid = entry["game_id"]
            if gid not in rows:
                rows[gid] = conn.execute(
                    "SELECT path, mtime, stage, players FROM games WHERE id=?",
                    (gid,)).fetchone()
            row = rows[gid]
            if row is None:
                out.append(Clip(entry))
                continue
            players = json.loads(row["players"] or "[]")
            clip_look = effective_look(look, entry.get("look"),
                                       [p.get("character") for p in players], row["stage"])
            spec = make_spec(entry, row["mtime"], clip_look, style)
            out.append(Clip(entry, spec, spec_key(spec), clip_look, row["path"],
                            players, row["stage"], (spec.get("options") or {}).get("camera")))
        return out
    finally:
        conn.close()


def _changes(old, new):
    """What differs between the spec a clip was rendered at and its spec now."""
    changed = []
    if (old.get("game"), old.get("replay")) != (new.get("game"), new.get("replay")):
        changed.append("replay")
    if (old.get("start"), old.get("end")) != (new.get("start"), new.get("end")):
        changed.append("trim")
    if old.get("skins") != new.get("skins"):
        changed.append("skins")
    if old.get("stage_skin") != new.get("stage_skin"):
        changed.append("stage skin")
    old_options, new_options = old.get("options", {}), new.get("options", {})
    if (old_options.get("recorder"), new_options.get("recorder")) == (unlocked.RECORDER, unlocked.RECORDER):
        if old_options["speed"] != new_options["speed"]:
            changed.append("speed")
        if old_options["warp"] != new_options["warp"]:
            changed.append("beat sync")
    elif old_options.get("recorder") != new_options.get("recorder"):
        changed.append("recorder")
    if old_options.get("camera") != new_options.get("camera"):
        changed.append("camera")
    if old.get("v") != new.get("v"):
        changed.append("renderer")
    return changed


def _records(conn, timeline_id):
    return {row["clip_id"]: row for row in conn.execute(
        "SELECT clip_id, key, spec_json, bytes, frames, created_at FROM cv_clip_renders "
        "WHERE timeline_id=?", (timeline_id,))}


def _failures(conn, timeline_id):
    return {row["clip_id"]: row for row in conn.execute(
        "SELECT clip_id, key, error, failed_at FROM cv_clip_render_failures WHERE timeline_id=?",
        (timeline_id,))}


def fail(timeline_id, clip, error):
    """Remember that rendering this clip at its key failed, and why."""
    conn = store.connect()
    try:
        with conn:
            conn.execute(
                "INSERT INTO cv_clip_render_failures(timeline_id, clip_id, key, error, failed_at)"
                " VALUES(?,?,?,?,?) ON CONFLICT(timeline_id, clip_id) DO UPDATE SET"
                " key=excluded.key, error=excluded.error, failed_at=excluded.failed_at",
                (timeline_id, clip.entry["id"], clip.key, str(error)[:500], time.time()))
    finally:
        conn.close()


def dismiss(timeline_id, clip_id):
    """Forget a clip's failed render (the user dismissed it, or renders again)."""
    conn = store.connect()
    try:
        with conn:
            return conn.execute("DELETE FROM cv_clip_render_failures WHERE timeline_id=? AND clip_id=?",
                                (timeline_id, clip_id)).rowcount > 0
    finally:
        conn.close()


def freeze_at(clip):
    """The Slippi frame a clip's freeze holds (its last hit, tracked.py), for
    the light preview to hold the same frame; None without a freeze or when
    the replay cannot be read."""
    if not (clip.camera or {}).get("freeze") or not clip.replay:
        return None
    from . import replay_positions, tracked
    entry = clip.entry
    try:
        positions = replay_positions.load(clip.replay)
        frame, _hit = tracked.freeze_frame(positions, entry["start_frame"], entry["end_frame"],
                                           clip.camera.get("port"))
        return frame
    except Exception:  # noqa: BLE001 - the preview then holds the clip's last frame
        logger.warning("could not find the last hit of %s", entry.get("name"), exc_info=True)
        return None


def status(timeline_id, timeline):
    """Each clip's footage, for the editor's current (maybe unsaved) timeline:
    ``rendered`` (a file for its current key), ``failed`` (its last render
    failed: ``error``; ``failed_here`` when at its current key; the old
    footage if there is some), ``stale`` (it
    was rendered, but its trim, look or replay changed since), ``light`` (never
    rendered) or ``missing`` (its replay left the index). Also the disk the
    project's renders use and the whole clip cache."""
    clips = plan(timeline)
    conn = store.connect()
    try:
        records = _records(conn, timeline_id) if timeline_id is not None else {}
        failures = _failures(conn, timeline_id) if timeline_id is not None else {}
    finally:
        conn.close()
    out, used = {}, {}
    slow = any(clip.key and clip_speed(clip.entry) < 1 for clip in clips)
    source, unavailable = unlocked.installed() if slow else (None, None)
    for clip in clips:
        clip_id = clip.entry["id"]
        record = records.get(clip_id)
        if clip.key is None:
            out[clip_id] = {"state": "missing"}
            continue
        info = {"key": clip.key, "look": clip.look}
        if clip_speed(clip.entry) < 1:
            info["unlocked_block"] = unlocked_block(clip.camera, clip.look) or unavailable
        held = freeze_at(clip)
        if held is not None:
            info["freeze_at"] = held
        if clip_effects(clip.entry, timeline.get("effects")) != "off":
            # the hits its impact effects land on, for the preview to draw them
            from . import hits
            try:
                info["impacts"] = hits.of_clip(clip.replay, clip.entry, hits.clip_port(clip.entry))["impacts"]
            except Exception:  # noqa: BLE001 - the preview then draws no effects
                logger.warning("could not read the hits of %s", clip.entry.get("name"), exc_info=True)
        size = _size(clip.path)
        old_size = _size(clip_path(record["key"])) if record else None
        old_spec = json.loads(record["spec_json"]) if record else None
        fallback = old_spec.get("fallback") if old_spec else None
        if size is not None:
            info.update(state="rendered", bytes=size)
            if clip.at_speed:
                info["recorder"] = unlocked.RECORDER
            used[clip.key] = size
        elif old_size is not None and fallback and fallback["requested"] == clip.spec:
            info.update(state="rendered", key=record["key"], bytes=old_size, fallback=fallback["reason"])
            used[record["key"]] = old_size
        elif record is not None and old_size is not None:
            info.update(state="stale", bytes=old_size, rendered_key=record["key"],
                        changed=_changes(fallback["requested"] if fallback else old_spec, clip.spec))
            used[record["key"]] = old_size
        else:
            info["state"] = "light"
        failure = failures.get(clip_id)
        if info["state"] != "rendered" and failure is not None:
            # It sticks until the clip renders or the user dismisses it, also
            # when the trim or skins changed since (the page may have
            # reloaded the saved project mid-render, without the skins used).
            info.update(state="failed", error=failure["error"], failed_at=failure["failed_at"],
                        failed_here=failure["key"] == clip.key)
        out[clip_id] = info
    for record in records.values():
        size = _size(clip_path(record["key"]))
        if size is not None:
            used[record["key"]] = size
    result = {"clips": out, "disk": {"project_bytes": sum(used.values()), "cache_bytes": cache_bytes()}}
    if slow:
        result["unlocked_available"] = source is not None
    return result


def cache_bytes():
    try:
        return sum(p.stat().st_size for p in store.CLIPS_DIR.glob("*.mp4"))
    except OSError:
        return 0


def record(timeline_id, clip, *, fallback_for=None, reason=None):
    """Tie a project clip to the footage just made (or found) for it. The
    clip's previous render goes when nothing else names it."""
    size = _size(clip.path)
    if size is None:
        raise FileNotFoundError(clip.path)
    frames = frame_count(clip.entry) if clip.at_speed else raw_frames(clip.entry)
    spec = clip.spec if fallback_for is None else {
        **clip.spec, "fallback": {"requested": fallback_for.spec, "reason": reason},
    }
    conn = store.connect()
    try:
        with conn:
            old = conn.execute("SELECT key FROM cv_clip_renders WHERE timeline_id=? AND clip_id=?",
                               (timeline_id, clip.entry["id"])).fetchone()
            conn.execute(
                "INSERT INTO cv_clip_renders(timeline_id, clip_id, key, spec_json, bytes, frames,"
                " created_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(timeline_id, clip_id) DO UPDATE"
                " SET key=excluded.key, spec_json=excluded.spec_json, bytes=excluded.bytes,"
                " frames=excluded.frames, created_at=excluded.created_at",
                (timeline_id, clip.entry["id"], clip.key, json.dumps(spec), size, frames,
                 time.time()))
            conn.execute("DELETE FROM cv_clip_render_failures WHERE timeline_id=? AND clip_id=?",
                         (timeline_id, clip.entry["id"]))
        if old is not None and old["key"] != clip.key:
            _drop_unused(conn, {old["key"]})
    finally:
        conn.close()


def _drop_unused(conn, keys):
    """Delete each file no record names any more; returns the bytes freed."""
    freed = 0
    for key in keys:
        if conn.execute("SELECT 1 FROM cv_clip_renders WHERE key=? LIMIT 1", (key,)).fetchone():
            continue
        path = clip_path(key)
        size = _size(path) or 0
        try:
            path.unlink(missing_ok=True)
            freed += size
        except OSError:
            # Open in a preview on Windows: it stays, unnamed, until the next delete.
            logger.warning("could not delete clip render %s", path, exc_info=True)
    return freed


def forget(timeline_id, clip_id=None, *, keep=None, also=()):
    """Delete the render records of a project (or of one clip, or of every clip
    not in ``keep``) and each file nothing else names, also the files of the
    keys in ``also`` (footage a clip found by key without a record of its own).
    Returns the bytes freed."""
    conn = store.connect()
    try:
        with conn:
            rows = conn.execute("SELECT clip_id, key FROM cv_clip_renders WHERE timeline_id=?",
                                (timeline_id,)).fetchall()
            gone = [row for row in rows
                    if (clip_id is None or row["clip_id"] == clip_id)
                    and (keep is None or row["clip_id"] not in keep)]
            conn.executemany("DELETE FROM cv_clip_renders WHERE timeline_id=? AND clip_id=?",
                             [(timeline_id, row["clip_id"]) for row in gone])
            failed = conn.execute("SELECT clip_id FROM cv_clip_render_failures WHERE timeline_id=?",
                                  (timeline_id,)).fetchall()
            conn.executemany("DELETE FROM cv_clip_render_failures WHERE timeline_id=? AND clip_id=?",
                             [(timeline_id, row["clip_id"]) for row in failed
                              if (clip_id is None or row["clip_id"] == clip_id)
                              and (keep is None or row["clip_id"] not in keep)])
        return _drop_unused(conn, {row["key"] for row in gone} | {k for k in also if valid_key(k)})
    finally:
        conn.close()
