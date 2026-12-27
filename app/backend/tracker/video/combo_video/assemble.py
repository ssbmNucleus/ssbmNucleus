"""Record replay footage in Dolphin and assemble the editor's timeline.

Calibrated model (spike 2026-08-07, corrected 2026-12-03 with real dumps):
- Slippi playback (queue mode, -b) plays each item FROM MATCH START (frame
  -123): no seeking, no fast-forward. The frame dump is an AVI with one SLOT
  per 1/60 s of emulated time (its header's rate is 60/1), whatever the wall
  clock does. The game makes a little more than 60 frames in that time
  (about 60.05), so now and then two frames fall in one slot and Dolphin
  drops the second: the slot of a frame drifts, one slot per ~1,100 frames
  (DUMP_DRIFT). dump_slot(frame) = frame + 122 - floor((frame + 122) x
  DUMP_DRIFT + DUMP_PHASE). Measured: slot 199 = frame 77 (cine hook, 2026-12-04), slots
  2068-2070 = frames 1947-1949 (fighter positions, 2026-12-04), and on the
  in-game timer of four real Path renders (2026-12-08, t144): +122 at frames
  600-720, +121 at 780-839, +118/119 at 4689-5089, +115/116 at 7143-7283,
  +114/115 at 7589-7832; the model misses one of those twelve by a frame,
  where the old constant k - 121 cut late clips up to 7 frames late. Which frame
  drops first varies a frame either way from boot to boot. A tracked
  camera's freeze holds game logic while the dump goes on, so every slot
  after it is that many frames later.
- A slot can be EMPTY: when Dolphin presents fewer frames than it emulates,
  ffmpeg's AVI muxer writes a zero-size chunk for each one it skipped. With
  VSync on and emulation unthrottled, the owner's machine left 239 of 925
  slots empty (presentation capped near the display rate while emulation ran
  at ~1.2x). Decoders skip empty chunks, so a cut by decoded-frame index
  comes up short and shifted; cuts go by slot (timestamp) instead, and the
  recorder turns VSync off so slots are filled in the first place.
- Dolphin does NOT auto-exit at queue end; the recorder must stop it. It
  counts the dump's slots as Dolphin writes them (_DumpSlots) and stops once
  the last needed frame is in the file, so a slow or loaded PC only takes
  longer.
- TerminateProcess still leaves a readable AVI (missing index only).

Strategy: per GAME master dump (one boot covers every clip from that game,
recorded to the latest end_frame needed), unthrottled emulation + native EFB
res to claw back wall time, exact frame-index cuts into the per-clip cache
(clip_cache.py: keyed by replay, trim and look). Unlocked can also record a
slow-motion clip at its edit speed. Then one ffmpeg pass applies timing to
Dolphin footage, adds impact effects and transitions, and mixes the song.

Two jobs record: the final render (every clip the cache lacks, then the
assembly) and "Render this clip" (one clip, kept with its project for the
editor's preview). They take turns at the playback Dolphin in the order they
were asked for (_Queue). Clips whose looks fit one ISO share it; a clip that
dresses a character's costume slot differently gets its own.
"""
import glob
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import file_retry
from core import jobs
from core.config import get_subprocess_args
from core.child_env import child_environment
from core.media_tools import get_ffmpeg
from ...replays import dolphin_config, playback, recording, watch_mods
from ...replays.watch_options import _resolve_skin_costume, _resolve_stage_selection
from ...store.games import _fighter_name
from ...store.slpz import playable
from . import camera as cam
from .avi import DumpSlots as _DumpSlots
from . import clip_cache, effects, framing, hits, replay_positions, store, tracked, tracked_hook, transitions
from . import unlocked
from .timeline import FPS, FIRST_FRAME, audio_filter, clip_effects, frame_count, raw_frames

logger = logging.getLogger(__name__)

PLAYBACK_START_FRAME = FIRST_FRAME   # where Slippi playback starts the replay
SLOT_OFFSET = tracked_hook.SLOT_OFFSET   # the camera hooks' clock: Slippi frame + this (they count game frames)
DUMP_FIRST = 122                 # the dump's slot of Slippi frame 0 at boot (slot 0 = frame -122)
DUMP_DRIFT = 0.000918            # slots lost per frame: 60 slots a second against ~60.055 game frames
DUMP_PHASE = 0.21                # where the first loss falls (fitted with DUMP_DRIFT on the measurements above)


def dump_slot(frame):
    """The dump slot that shows Slippi frame ``frame`` (before any freeze), within a frame."""
    return frame + DUMP_FIRST - math.floor((frame + DUMP_FIRST) * DUMP_DRIFT + DUMP_PHASE)
CLIP_GOP = 30                    # keyframe every half second: the editor seeks frame by frame

CLIP_W, CLIP_H = 960, 720        # 4:3 clip canvas
OUT_W, OUT_H = 1280, 720         # final video (clips pillarboxed)

RECORD_MARGIN_FRAMES = 30        # record a hair past the last needed frame
# A tracked camera is planned this many frames past each end of its clip: the
# dump's slots run up to two frames off a constant offset (above), and a cut a
# frame off must not show the game's camera at its edges.
CAMERA_PAD_FRAMES = 12
RECORD_STALL_TIMEOUT_S = 60      # no new dump slot for this long = wedged
BOOT_TIMEOUT_S = 90              # dump must appear within this after launch
RECORD_POLL_S = 0.5

RENDER_KIND = watch_mods.COMBO_RENDER_KIND  # "combo_video_render"
CLIP_KIND = watch_mods.COMBO_CLIP_KIND      # "combo_video_clip_render"


def _clean_render(name, value):
    """Undo what a final render still owned when it ended or Nucleus died
    (core/jobs.py): the playback Dolphin, recorder settings, cosmetic ISO and
    project, and the Unlocked recording scratch directory."""
    if name == "dolphin":
        return playback.close_left_running(value)
    if name == "recorder":
        if os.path.exists(value["dolphin_ini"]):
            _restore_recorder(value)
            return "The playback Dolphin's recording settings were put back."
    elif name == "iso":
        if os.path.exists(value):
            os.remove(value)
    elif name == "project":
        if os.path.basename(value).startswith("combo-video-") and os.path.isdir(value):
            shutil.rmtree(value, ignore_errors=True)
    elif name == "camera_code":
        # the playback Dolphin's GameSettings override with the camera hook,
        # and the user's own override files it replaced
        dolphin_config.remove_playback_overrides(value["gs_dir"], value.get("user_files"))
    elif name == "unlocked_clip":
        unlocked.clean_work(value)
    return None


jobs.register_kind(RENDER_KIND, label="Combo video render", cleanup=_clean_render)
jobs.register_kind(CLIP_KIND, label="Combo video clip render", cleanup=_clean_render)


class _Queue:
    """Renders take turns at the playback Dolphin, first asked, first served.
    A job waiting its turn says so (``extra.queued``) and can be cancelled."""

    def __init__(self):
        self._cond = threading.Condition()
        self._line = []

    @contextmanager
    def turn(self, job):
        with self._cond:
            self._line.append(job.id)
            waited = False
            try:
                while self._line[0] != job.id:
                    job.check_stop()
                    if not waited:
                        waited = True
                        job.progress(detail="Queued behind another render…", queued=True)
                    self._cond.wait(0.25)
                job.check_stop()
            except BaseException:
                self._line.remove(job.id)
                self._cond.notify_all()
                raise
        if waited:
            job.progress(detail="Starting…", queued=False)
        try:
            yield
        finally:
            with self._cond:
                self._line.remove(job.id)
                self._cond.notify_all()


QUEUE = _Queue()


def _watch_busy():
    if jobs.active_job(watch_mods.WATCH_KIND) is not None:
        return "a watch job is using Dolphin — stop it first"
    return None


def start_export(timeline_id, *, stored=None):
    """Start the final render job. Returns (job_id, error); job_id is None
    when it was refused. Every clip renders with its own look (the project's
    skins under the clip's overrides, saved with the project)."""
    busy = _watch_busy()
    if busy:
        return None, busy
    stored = stored or store.get_timeline(timeline_id)
    if stored is None:
        return None, "timeline not found"
    song_id = stored["song_id"]
    song = store.get_song(song_id) if song_id is not None else None
    if song_id is not None and song is None:
        return None, "song not found"
    total = len(stored["timeline"].get("entries") or [])
    if not total:
        return None, "the timeline is empty"
    try:
        job_id = jobs.start(
            RENDER_KIND,
            lambda job: _run_export(job, stored, song),
            label="Combo video render",
            params={"timeline_id": timeline_id, "clip_total": total},
            single=True, thread_name="combo-video-export")
    except jobs.JobBusy:
        return None, "a final render is already running"
    return job_id, None


def start_clip_render(timeline_id, entry, look, camera_style=None):
    """Render one clip as the editor holds it now (its trim, look and camera,
    the project's camera style for a clip without its own), for the project
    ``timeline_id``. Returns ``{"job_id"}``, ``{"rendered": key}`` when its
    footage already exists, or ``{"error", "status"}``."""
    busy = _watch_busy()
    if busy:
        return {"error": busy, "status": 409}
    clip = clip_cache.plan({"look": look, "camera_style": camera_style}, [entry])[0]
    if clip.key is None:
        return {"error": "this clip's replay is no longer in the replay index", "status": 404}
    for running in jobs.list_jobs(kind=CLIP_KIND, active=True):
        params = running.get("params") or {}
        if (params.get("timeline_id"), params.get("clip_id")) == (timeline_id, entry["id"]):
            if params.get("key") == clip.key:
                return {"job_id": running["id"]}
            return {"error": "This clip is already rendering. Cancel it first.",
                    "status": 409, "job_id": running["id"]}
    if clip.path.is_file():
        clip_cache.record(timeline_id, clip)
        return {"rendered": clip.key}
    clip_cache.dismiss(timeline_id, entry["id"])
    try:
        _wants(clip, load_metadata() or {})
    except ValueError as e:
        return {"error": str(e), "status": 400}
    job_id = jobs.start(
        CLIP_KIND, lambda job: _run_clip(job, timeline_id, clip),
        label=f"Render clip: {entry.get('name') or 'clip'}",
        params={"timeline_id": timeline_id, "clip_id": entry["id"], "key": clip.key},
        thread_name="combo-video-clip")
    return {"job_id": job_id}


def check_looks(timeline):
    """The first skin or stage skin of the timeline that cannot be resolved,
    as an error message, or None."""
    meta = load_metadata() or {}
    for clip in clip_cache.plan(timeline):
        if clip.key is None:
            continue
        try:
            _wants(clip, meta)
        except ValueError as e:
            return str(e)
    return None


# ------------------------------------------------------------------ helpers

def _ffmpeg():
    path = get_ffmpeg()
    if not path:
        raise RuntimeError("ffmpeg is required for the final render")
    return path


def _run_ffmpeg(cmd, timeout):
    """ffmpeg under a windowless service parent: -nostdin + a closed stdin,
    or it can wedge waiting on its interactive keyboard interface."""
    cmd = [cmd[0], "-nostdin", *cmd[1:]]
    return subprocess.run(cmd, capture_output=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, **get_subprocess_args())


_GRAPH_OPTION = {}


def graph_option(ffmpeg):
    """The ffmpeg option that reads a filter graph from a file: ``-/filter_complex`` (ffmpeg 7 and later; the
    bundled 9.0 no longer knows ``-filter_complex_script``), or ``-filter_complex_script`` for an older ffmpeg
    found on PATH. Asked once per ffmpeg."""
    if ffmpeg not in _GRAPH_OPTION:
        option = "-/filter_complex"
        try:
            proc = subprocess.run([ffmpeg, "-hide_banner", "-version"], capture_output=True, timeout=20,
                                  stdin=subprocess.DEVNULL, **get_subprocess_args())
            found = re.search(rb"version n?(\d+)\.", proc.stdout or b"")
            if found and int(found.group(1)) < 7:
                option = "-filter_complex_script"
        except (OSError, subprocess.TimeoutExpired):
            pass
        _GRAPH_OPTION[ffmpeg] = option
    return _GRAPH_OPTION[ffmpeg]


@contextmanager
def graph_file(ffmpeg, graph, near):
    """The arguments that hand ffmpeg a filter graph in a file beside ``near``, removed after: a montage's graph
    (speed, freeze and impacts on 20 clips) is longer than a Windows command line may be (32,767 characters)."""
    path = Path(near).with_name(f"{Path(near).stem}.{uuid.uuid4().hex[:8]}.graph.txt")
    path.write_text(graph, encoding="utf-8")
    try:
        yield [graph_option(ffmpeg), str(path)]
    finally:
        path.unlink(missing_ok=True)


def load_metadata():
    from core.metadata import load_metadata as load
    return load()


def _wants(clip, meta):
    """What an ISO must hold to dress one clip: ``{("char", fighter, costume
    slot): costume zip or None, ("stage", stage id): stage zip or None}`` (None
    is the vanilla look), with the stage install specs by stage id. Raises
    ValueError naming a skin that cannot be resolved."""
    chars_meta = meta.get("characters") or {}
    picks = clip.look.get("characters") or {}
    wants, stages = {}, {}
    for player in clip.players:
        cid = player.get("character")
        fighter = _fighter_name(cid) if cid is not None else None
        if not fighter:
            continue
        path, skin = None, picks.get(str(cid))
        if skin:
            path, err = _resolve_skin_costume(fighter, skin, chars_meta)
            if err:
                raise ValueError(f"{fighter}: {err}")
        wants[("char", fighter, player.get("costume") or 0)] = path
    stage_pick = clip.look.get("stage")
    selection = None
    if stage_pick:
        selection, err = _resolve_stage_selection(clip.stage, stage_pick, meta)
        if err:
            raise ValueError(err)
        stages[clip.stage] = selection
    wants[("stage", clip.stage)] = selection["zip_path"] if selection else None
    return wants, stages


def _iso_groups(pending):
    """Share one ISO between clips whose looks agree on every costume slot
    and stage they both use. ``pending`` is [(clip, wants, stages)]; returns
    [{"wants", "stages", "clips"}] in the order first asked."""
    groups = []
    for clip, wants, stages in pending:
        for group in groups:
            if all(group["wants"].get(k, v) == v for k, v in wants.items()):
                group["wants"].update(wants)
                group["stages"].update(stages)
                group["clips"].append(clip)
                break
        else:
            groups.append({"wants": dict(wants), "stages": dict(stages), "clips": [clip]})
    return groups


def _group_selections(group):
    """The watch_mods install specs of one ISO: costumes, then stage skins."""
    selections = []
    for want, path in sorted(group["wants"].items(), key=str):
        if want[0] == "char" and path:
            selections.append({"fighter": want[1], "slot": want[2], "costume_path": path})
    return selections, list(group["stages"].values())


SPEED_KEY = ("Core", "EmulationSpeed")
EFB_KEY = ("Settings", "EFBScale")
# Unthrottled emulation outruns a VSync-capped presentation, and Dolphin dumps
# only what it presents: VSync off, or frames go missing from the dump.
VSYNC_KEY = ("Hardware", "VSync")
# A dump at window size restarts in a new file when the window is resized;
# at internal resolution it keeps one size for the whole match.
DUMP_RES_KEY = ("Settings", "InternalResolutionFrameDumps")
# Renders are silent: the clip carries no game audio and the PC is not a TV.
VOLUME_KEY = ("DSP", "Volume")
# key -> (ini, value while recording, Dolphin's default to restore when absent)
_RECORDER_KEYS = {
    "speed": ("dolphin_ini", SPEED_KEY, "0.0", "1.0"),
    "efb": ("gfx_ini", EFB_KEY, "2", "0"),
    "vsync": ("gfx_ini", VSYNC_KEY, "False", "False"),
    "dump_res": ("gfx_ini", DUMP_RES_KEY, "True", "False"),
    "volume": ("dolphin_ini", VOLUME_KEY, "0", "100"),
}


def _restore_recorder(prior):
    """Put back what _RecorderSettings changed (``prior`` is what it owned;
    a record from an older Nucleus names fewer keys)."""
    dolphin_config._set_dump_flags(False, prior["dolphin_ini"])
    dolphin_config._restore_aspect(prior["gfx_ini"], prior["aspect"])
    for name, (ini, key, _value, default) in _RECORDER_KEYS.items():
        if name in prior:
            dolphin_config._set_ini_keys(
                prior[ini], {key: prior[name] if prior[name] is not None else default})


class _RecorderSettings:
    """Dump flags + 4:3 + unthrottled speed + native EFB res + VSync off +
    one dump size + muted, restored on exit. The job owns what was there
    before it changes anything, so a render Nucleus died in is put back at
    the next start (_clean_render)."""

    def __init__(self, job):
        self.job = job

    def __enter__(self):
        user = dolphin_config._playback_user_dir()
        if not user:
            raise RuntimeError("Slippi playback Dolphin User dir not found")
        self.dolphin_ini = os.path.join(user, "Config", "Dolphin.ini")
        self.gfx_ini = os.path.join(user, "Config", "GFX.ini")
        inis = {"dolphin_ini": self.dolphin_ini, "gfx_ini": self.gfx_ini}
        self.prior = {
            **inis,
            "aspect": dolphin_config._read_ini_key(self.gfx_ini, *dolphin_config._ASPECT_KEY),
            **{name: dolphin_config._read_ini_key(inis[ini], *key)
               for name, (ini, key, _value, _default) in _RECORDER_KEYS.items()},
        }
        self.job.own("recorder", self.prior)
        dolphin_config._force_render_window()
        dolphin_config._set_dump_flags(True)
        dolphin_config._force_aspect(self.gfx_ini)
        for ini in inis:
            dolphin_config._set_ini_keys(inis[ini], {
                key: value for i, key, value, _default in _RECORDER_KEYS.values() if i == ini})
        return self

    def __exit__(self, *exc):
        try:
            _restore_recorder(self.prior)
            self.job.release("recorder")
        except OSError:
            # Still owned: the job's end tries again (_clean_render).
            logger.warning("could not restore Dolphin recording settings",
                           exc_info=True)
        return False


def camera_hook(clip):
    """The Gecko code that films one clip with its camera, and the dump slots
    it adds (a freeze): ``({name: lines}, extra slots)``, or (None, 0) for
    the game's own camera. A tracked camera is planned from the replay's
    fighter positions (tracked.py); a path's table comes from its keyframes
    (framing.path_table: fits solved and followed fighters read from the
    replay, then camera_path.table, the table the editor previews). Both are played
    by the tracked hook, a few frames past each end of the clip."""
    camera, entry = clip.camera, clip.entry
    if not camera:
        return None, 0
    start, end = entry["start_frame"], entry["end_frame"]
    if cam.is_path(camera):
        before = max(0, min(CAMERA_PAD_FRAMES, start - PLAYBACK_START_FRAME))
        keys = camera["keyframes"]
        positions = replay_positions.load(clip.replay) if framing.needs_replay(keys) else None
        cameras, _solved = framing.path_table(keys, start - before, end + CAMERA_PAD_FRAMES, positions, start, end)
        return {tracked_hook.GECKO_NAME: tracked_hook.gecko_lines(start - before + SLOT_OFFSET, cameras)}, 0
    if not cam.is_tracked(camera):
        return {cam.GECKO_NAME: cam.gecko_code(camera, start, end)}, 0
    shot = tracked.plan(replay_positions.load(clip.replay), start, end, camera["mode"],
                        freeze=bool(camera.get("freeze")), port=camera.get("port"), pad=CAMERA_PAD_FRAMES)
    if shot.clip_count != raw_frames(entry):
        raise RuntimeError(f"the camera plan of {entry.get('name', 'a clip')} has {shot.clip_count} "
                           f"frames, not {raw_frames(entry)}")
    lines = tracked_hook.gecko_lines(start - shot.pad[0] + SLOT_OFFSET, shot.cameras, shot.hold)
    return {tracked_hook.GECKO_NAME: lines}, shot.clip_count - (end - start + 1)


@contextmanager
def _camera_code(job, codes):
    """While Dolphin records, its GameSettings override carries a clip's
    camera hook (``codes``: camera_hook); the user's own override files come
    back after. Nothing for the game's own camera."""
    if not codes:
        yield
        return
    gs_dir = dolphin_config._game_settings_dir()
    if not gs_dir:
        raise RuntimeError("Slippi playback Dolphin User dir not found")
    owned = {"gs_dir": gs_dir, "user_files": dolphin_config._user_overrides(gs_dir)}
    job.own("camera_code", owned)
    dolphin_config.write_playback_overrides(gs_dir, codes=codes)
    try:
        yield
    finally:
        _clean_render("camera_code", owned)
        job.release("camera_code")


def _record_game(job, replay_path, max_end_frame, iso_path, span=None, codes=None, extra_slots=0):
    """Boot playback for one game, dump until max_end_frame is captured,
    terminate. Returns the dump AVI path (in Dolphin's dump dir). It stops on
    the dump's own slot count, never on time, so a slow emulator only takes
    longer. With ``span`` (lo, hi) the job's progress moves from lo to hi as
    it records. ``codes`` is a clip's camera hook (camera_hook) and
    ``extra_slots`` the frames its freeze adds to the dump."""
    dolphin = dolphin_config.playback_dolphin_path()
    if not dolphin:
        raise RuntimeError("Slippi playback Dolphin not found")
    with _camera_code(job, codes):
        return _record(job, dolphin, replay_path, max_end_frame, iso_path, span, extra_slots)


def _record(job, dolphin, replay_path, max_end_frame, iso_path, span, extra_slots=0):
    user = dolphin_config._playback_user_dir()
    frames_glob = os.path.join(user, "Dump", "Frames", "framedump*.avi")

    dolphin_config._clear_old_dumps()
    need = dump_slot(max_end_frame) + 1 + extra_slots + RECORD_MARGIN_FRAMES

    fd, comm = tempfile.mkstemp(suffix=".json", prefix="combo_video_comm_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"mode": "queue", "replay": "", "isRealTimeMode": False,
                   "commandId": uuid.uuid4().hex,
                   "queue": [{"path": playable(replay_path),
                              "startFrame": PLAYBACK_START_FRAME,
                              "endFrame": int(max_end_frame) + 60}]}, f)
    proc = subprocess.Popen([dolphin, "-i", comm, "-b", "-e", iso_path], env=child_environment())
    identity = playback._identity(proc, dolphin)
    if identity:
        job.own("dolphin", identity)
    slots = None
    try:
        boot_deadline = time.time() + BOOT_TIMEOUT_S
        last_count, last_growth = 0, time.time()
        while True:
            job.check_stop()
            if proc.poll() is not None:
                # early exit is fine IF we already have what we need
                break
            dumps = sorted(glob.glob(frames_glob))
            if len(dumps) > 1:
                raise RuntimeError("Dolphin restarted its frame dump mid-recording "
                                   "(the picture size changed)")
            if dumps and slots is None:
                slots = _DumpSlots(dumps[0])
            count = slots.read() if slots else 0
            if count != last_count:
                last_count, last_growth = count, time.time()
            done = round(min(1.0, count / need), 3)
            if span:
                job.progress(span[0] + (span[1] - span[0]) * done, game_progress=done)
            else:
                job.progress(game_progress=done)
            if count >= need:
                break
            if not count and time.time() > boot_deadline:
                raise RuntimeError("Dolphin never started dumping "
                                   "(is the playback Dolphin healthy?)")
            if count and time.time() - last_growth > RECORD_STALL_TIMEOUT_S:
                raise RuntimeError("recording stalled — Dolphin stopped emitting")
            time.sleep(RECORD_POLL_S)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        if proc.poll() is not None:
            job.release("dolphin")
        try:
            os.remove(comm)
        except OSError:
            pass

    dumps = sorted(glob.glob(frames_glob))
    if not dumps:
        raise RuntimeError("no frame dump was produced")
    # the dump index is unwritten after terminate; give the file a beat to close
    time.sleep(1)
    return dumps[0]


def _cut_clip(dump_avi, entry, out_path):
    """Cut the clip's frames by dump SLOT, not by decoded frame: fps with
    start_time=0 turns the AVI's timeline into one frame per slot (an empty
    slot repeats the frame before it), so the clip starts on dump_slot of its
    first frame however many frames Dolphin skipped. A clip with a freeze runs that many
    slots longer (its camera hook held the game). Then normalize to the 4:3
    canvas."""
    a = dump_slot(entry["start_frame"])
    b = a + raw_frames(entry) - 1
    name = entry.get("name", "a clip")
    dump = _DumpSlots(dump_avi)
    if dump.read() < b + 1:
        raise RuntimeError(f"The Dolphin recording stopped at slot {dump.slots - 1}, "
                           f"before the end of {name} (slot {b}, frame {entry['end_frame']})")
    filled = sum(1 for slot in dump.empty if a <= slot <= b)
    if filled:
        logger.warning("%s: Dolphin skipped %d of its %d frames; they repeat the frame before",
                       name, filled, b - a + 1)
    vf = (f"fps={FPS}:start_time=0,trim=start_frame={a}:end_frame={b + 1},setpts=PTS-STARTPTS,"
          f"scale={CLIP_W}:{CLIP_H}:force_original_aspect_ratio=decrease,"
          f"pad={CLIP_W}:{CLIP_H}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # write to a temp name first — a killed/partial cut must never be
    # mistaken for a cached clip
    tmp_path = out_path.with_suffix(".part.mp4")
    # No B-frames and a short GOP: the editor's preview and the light export
    # seek these frame by frame, and each seek decodes from the last keyframe.
    cmd = [_ffmpeg(), "-y", "-v", "error", "-i", dump_avi, "-vf", vf,
           "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
           "-g", str(CLIP_GOP), "-bf", "0", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-progress", "pipe:1", str(tmp_path)]
    try:
        proc = _run_ffmpeg(cmd, timeout=1800)
        if proc.returncode != 0 or not tmp_path.exists():
            err = (proc.stderr or b"").decode("utf-8", "replace")
            raise RuntimeError(f"clip cut failed: {err[-300:]}")
        counts = [int(line.removeprefix(b"frame=")) for line in proc.stdout.splitlines()
                  if line.startswith(b"frame=")]
        if not counts or counts[-1] != raw_frames(entry):
            raise RuntimeError(f"The cut of {name} has {counts[-1] if counts else 0} frames, "
                               f"not {raw_frames(entry)}")
        file_retry.replace(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return filled


def clip_plan(clip, project_effects="off"):
    """The filters between one clip's footage and the transitions: its speed (and beat sync) and its impact
    effects (effects.py), from its replay's hits. -> (filters, {freeze_at, impacts})."""
    entry = clip.entry
    freeze_at = clip_cache.freeze_at(clip)
    intensity = clip_effects(entry, project_effects)
    impacts = []
    if intensity != "off" and clip.replay:
        try:
            impacts = hits.of_clip(clip.replay, entry, hits.clip_port(entry))["impacts"]
        except Exception:  # noqa: BLE001 - the clip renders without effects rather than not at all
            logger.warning("could not read the hits of %s", entry.get("name"), exc_info=True)
    return (effects.clip_filters(entry, impacts, intensity, freeze_at, CLIP_W, CLIP_H, at_speed=clip.at_speed),
            {"freeze_at": freeze_at, "impacts": impacts})


def _assemble(entries, clip_paths, song_file, out_path, music, plans=None):
    """Join the clips with their transitions (transitions.py: a dip to black, or an xfade blend over the cut)
    without moving any frame or changing the length, then mix the song. ``plans[i]`` is clip i's speed and
    effects filters (clip_plan); none plays the footage as it is."""
    ff = _ffmpeg()
    inputs = []
    total_frames = 0
    for i, e in enumerate(entries):
        inputs += ["-i", str(clip_paths[i])]
        total_frames += frame_count(e)
    plans = plans or [""] * len(entries)
    filters = transitions.video_graph(
        [f"{i}:v" for i in range(len(entries))], entries,
        lambda i: f"{plans[i]}pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    if song_file:
        inputs += ["-i", str(song_file)]
        filters.append(audio_filter(f"{len(entries)}:a", music, total_frames))
    partial = out_path.with_suffix(".part.mp4")
    try:
        with graph_file(ff, ";".join(filters), partial) as graph:
            cmd = [ff, "-y", "-v", "error", *inputs, *graph,
                   "-map", "[vout]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                   "-pix_fmt", "yuv420p", "-r", str(FPS), "-movflags", "+faststart"]
            if song_file:
                cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
            proc = _run_ffmpeg([*cmd, str(partial)], timeout=3600)
        if proc.returncode != 0 or not partial.exists():
            err = (proc.stderr or b"").decode("utf-8", "replace")
            raise RuntimeError(f"assembly failed: {err[-400:]}")
        file_retry.replace(partial, out_path)
    finally:
        partial.unlink(missing_ok=True)


def _build_union_iso(job, selections, stage_list, vanilla_iso):
    """One stateless cosmetic ISO covering the whole timeline (the
    playlist-start recipe, run against a throwaway project). The job owns the
    project and the ISO, so its end (or the next start) removes them."""
    worker = watch_mods._Worker()
    try:
        job.progress(detail="Starting build worker…", phase="building-iso")
        worker.start()
        job.check_stop()
        job.progress(detail="Creating a fresh project…")
        name = f"combo-video-{uuid.uuid4().hex[:8]}"
        created = worker.api("POST", "/api/mex/project/create",
                             {"isoPath": vanilla_iso, "projectName": name},
                             timeout=600)
        project_path = created["projectPath"]
        job.own("project", os.path.dirname(project_path))
        worker.api("POST", "/api/mex/project/open",
                   {"projectPath": project_path}, timeout=300)
        job.check_stop()
        watch_mods._install_selections(worker, selections, stage_list,
                                       os.path.dirname(project_path), job)
        job.check_stop()
        job.progress(detail="Building the ISO… (a minute or two)", phase="building-iso")
        # The filename is only a suggestion: the ISO is the one the export
        # job's record names (watch_mods._await_export).
        started = worker.api("POST", "/api/mex/export/start",
                             {"filename": f"combo_video_{uuid.uuid4().hex[:8]}.iso"})
        iso_path = watch_mods._await_export(worker, started["artifactId"], job)
        job.own("iso", iso_path)
        return iso_path
    finally:
        worker.stop()


# ---------------------------------------------------------------- the jobs

def _drop_iso(job):
    """Remove a cosmetic ISO and its project once its clips are recorded."""
    for name in ("iso", "project"):
        value = job.owned.get(name)
        if value is None:
            continue
        try:
            _clean_render(name, value)
            job.release(name)
        except OSError:
            # Still owned: the job's end tries again (_clean_render).
            logger.warning("could not remove the render's %s", name, exc_info=True)


def _render_clips(job, pending, vanilla, on_clip, span=None):
    """Record and cut every pending clip: one ISO per look group, one
    Dolphin boot per game in it. ``on_clip(clip)`` runs after each cut."""
    for group in _iso_groups(pending):
        job.check_stop()
        selections, stage_list = _group_selections(group)
        iso_path = (_build_union_iso(job, selections, stage_list, vanilla)
                    if selections or stage_list else vanilla)
        try:
            # One Dolphin boot per game for the clips seen by the game's own
            # camera; a clip with a camera of its own gets a boot to itself,
            # since its hook films one clip's frames (and a freeze moves every
            # slot after it).
            games = {}
            for clip in group["clips"]:
                games.setdefault((clip.replay, clip.key if clip.camera else None), []).append(clip)
            with _RecorderSettings(job):
                for gi, ((replay_path, _own), clips) in enumerate(games.items()):
                    job.check_stop()
                    t_rec = time.time()
                    if cam.is_tracked(clips[0].camera):
                        job.progress(detail=f"Planning the camera of {clips[0].entry.get('name', 'a clip')}…")
                    codes, extra = camera_hook(clips[0])
                    job.progress(detail=f"Recording game {gi + 1}/{len(games)} "
                                        f"({len(clips)} clip{'s' if len(clips) != 1 else ''})…",
                                 phase="recording", game_progress=0)
                    dump = _record_game(job, replay_path, max(c.entry["end_frame"] for c in clips),
                                        iso_path, span, codes=codes, extra_slots=extra)
                    job.progress(detail="Cutting clips…", phase="cutting")
                    for clip in clips:
                        _cut_clip(dump, clip.entry, clip.path)
                        on_clip(clip)
                    job.progress(secs_per_clip=round((time.time() - t_rec) / len(clips), 1))
        finally:
            if iso_path != vanilla:
                _drop_iso(job)


def _pending(clips, meta):
    """The clips that have no footage yet, each key once, with their looks."""
    pending, seen = [], set()
    for clip in clips:
        if clip.key in seen or clip.path.is_file():
            continue
        seen.add(clip.key)
        try:
            pending.append((clip, *_wants(clip, meta)))
        except ValueError as e:
            raise RuntimeError(str(e)) from e
    return pending


def _record_pending(job, pending, on_clip, span=None):
    """Record Unlocked clips, then let Dolphin batch its clips and any fallbacks."""
    dolphin = {}
    fallbacks = {}
    by_dolphin_key = {}
    for clip, wants, stages in pending:
        job.check_stop()
        if clip.at_speed:
            try:
                unlocked.record(job, clip, ffmpeg=_ffmpeg(), width=CLIP_W, height=CLIP_H,
                                gop=CLIP_GOP, span=span)
            except unlocked.RecordingError as e:
                actual = clip.dolphin()
                reason = f"{e} Used Dolphin with frame-repeat slow motion."
                fallbacks[clip.key] = reason
                job.progress(detail=f"{clip.entry.get('name', 'Clip')}: {e} Switching to Dolphin…")
            else:
                on_clip(clip)
                continue
        else:
            actual = clip
        if actual.path.is_file():
            on_clip(clip)
        else:
            dolphin.setdefault(actual.key, (actual, wants, stages))
            by_dolphin_key.setdefault(actual.key, []).append(clip)

    def finished(actual):
        for requested in by_dolphin_key[actual.key]:
            on_clip(requested)

    if dolphin:
        _render_clips(job, list(dolphin.values()), _vanilla_iso(), finished, span=span)
    return fallbacks


def _remember_clip(timeline_id, clip, fallbacks):
    reason = fallbacks.get(clip.key)
    if reason:
        actual = clip.dolphin()
        clip_cache.record(timeline_id, actual, fallback_for=clip, reason=reason)
        return actual, reason
    clip_cache.record(timeline_id, clip)
    return clip, None


def _vanilla_iso():
    vanilla = dolphin_config.launcher_vanilla_iso()
    if not vanilla:
        raise RuntimeError("no vanilla ISO found (set one in the Slippi "
                           "Launcher settings)")
    return vanilla


def _run_export(job, stored, song):
    """The render job's work (core/jobs.py). Returns ``{output}``; its record's
    ``extra`` carries ``phase``, ``clip_done``, ``reused`` and ``secs_per_clip``."""
    timeline = stored["timeline"]
    entries = timeline.get("entries") or []
    try:
        if not entries:
            raise RuntimeError("the timeline is empty")
        job.progress(0, "Starting…", phase="starting")
        _ffmpeg()  # fail fast
        with QUEUE.turn(job):
            clips = clip_cache.plan(timeline, entries)
            for clip in clips:
                if clip.key is None or not os.path.exists(clip.replay):
                    raise RuntimeError(f"replay for game {clip.entry['game_id']} is missing")
            pending = _pending(clips, load_metadata() or {})
            todo = {clip.key for clip, _w, _s in pending}
            done = sum(1 for clip in clips if clip.key not in todo)
            job.progress(done / len(entries), clip_done=done, reused=done)

            def finished(clip):
                nonlocal done
                done += sum(1 for c in clips if c.key == clip.key)
                job.progress(done / len(entries), clip_done=done)

            fallbacks = _record_pending(job, pending, finished)
            job.check_stop()
            # Every clip now has footage: the editor shows it as rendered.
            clips = [_remember_clip(stored["id"], clip, fallbacks)[0] for clip in clips]

        job.progress(detail="Assembling the video…", phase="assembling")
        rec_dir = Path(recording.recording_dir())
        rec_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe = "".join(c if c.isalnum() or c in "-_" else "_"
                       for c in stored["name"] or "")[:60] or "combo_video"
        out_path = rec_dir / f"{safe}_final_{stamp}_{uuid.uuid4().hex[:6]}.mp4"
        song_file = store.song_path(song["id"], song["ext"]) if song else None
        project_effects = timeline.get("effects") or "off"
        plans = [clip_plan(clip, project_effects)[0] for clip in clips]
        _assemble(entries, [clip.path for clip in clips], song_file, out_path, timeline["music"], plans)
        job.progress(1, "Final render saved.")
        return {"output": str(out_path)}
    except jobs.Cancelled:
        raise
    except Exception as e:
        logger.exception("combo video final render failed")
        raise RuntimeError(f"{type(e).__name__}: {e}") from e


def _run_clip(job, timeline_id, clip):
    """"Render this clip": the final render's recorder for one clip. Returns
    ``{key, bytes}``; the footage is recorded against the project's clip."""
    try:
        job.progress(0, "Starting…", phase="starting")
        _ffmpeg()
        with QUEUE.turn(job):
            fallbacks = {}
            if not clip.path.is_file():
                if not os.path.exists(clip.replay):
                    raise RuntimeError("the replay file is missing")
                pending = _pending([clip], load_metadata() or {})
                fallbacks = _record_pending(job, pending, lambda _clip: None, span=(0.02, 0.9))
            job.check_stop()
            clip, reason = _remember_clip(timeline_id, clip, fallbacks)
        job.progress(1, "Rendered.")
        return {"key": clip.key, "bytes": clip.path.stat().st_size, **({"fallback": reason} if reason else {})}
    except jobs.Cancelled:
        raise
    except Exception as e:
        logger.exception("combo video clip render failed")
        reason = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
        # The clip shows it as Failed until it renders or the user dismisses
        # it, across reloads and restarts (the job record alone does not).
        try:
            clip_cache.fail(timeline_id, clip, reason)
        except Exception:  # noqa: BLE001 - the job still fails with the reason
            logger.exception("could not record the clip render failure")
        raise RuntimeError(reason) from e
