"""The seek bar of a plain Watch: where the playback Dolphin is in the replay,
how long the replay is, and jumping to another frame of it.

Slippi's playback Dolphin (the Ishiiruka playback build Watch runs) already
has both halves; this module only talks to them:

- Where it is. Started with ``--cout`` it prints status lines on stdout
  (EXI_DeviceSlippi.cpp): ``[PLAYBACK_START_FRAME] n`` and
  ``[GAME_END_FRAME] n`` when it loads a replay, then ``[CURRENT_FRAME] n``
  for each frame it plays from the start frame on.
- Jumping. It re-reads its comm file (``-i``) whenever the file's
  modification time changes (SlippiReplayComm.cpp). A new ``commandId`` ends
  the game it is playing and loads the replay again, fast-forwarding to the
  file's ``startFrame`` -- the start-at-a-frame mechanism Watch's combo clips
  already use. So a seek rewrites the running Dolphin's comm file; Dolphin is
  not restarted, and the capture in the popup stays attached.

Only a plain watch of one whole replay seeks (normal comm mode): a recording
runs on the audio dump's clock, and combo clips and playlists play a queue.
"""

import json
import math
import os
import re
import threading
import time
import uuid

import file_retry

from ..store.slpz import playable
from .playback import FIRST_SLIPPI_FRAME as FIRST_FRAME
# A seek Dolphin has not taken within this long (it never loaded the replay
# again) is dropped, and the bar follows Dolphin's frames again.
CONFIRM_TIMEOUT_S = 10.0
# A seek it took but never reached (the replay ended first) is dropped too.
ARRIVE_TIMEOUT_S = 180.0

_STATUS = re.compile(r"^\[(CURRENT_FRAME|PLAYBACK_START_FRAME|GAME_END_FRAME)\]\s+(-?\d+)\s*$")


def parse_status(line):
    """(tag, frame) for a status line the playback Dolphin prints with
    --cout, else None."""
    found = _STATUS.match(line.strip())
    return (found.group(1), int(found.group(2))) if found else None


def write_comm(path, replay_path, start_frame=FIRST_FRAME, after=None):
    """Write the normal-mode comm file that plays ``replay_path`` from
    ``start_frame``, with a new commandId; returns the modification time it
    gave the file.

    Dolphin only re-reads the file when its modification time changes, and
    may compare whole seconds, so the time is always past ``after`` (the one
    this wrote last). Written beside and swapped in whole, so Dolphin never
    parses half a file."""
    body = {"mode": "normal", "replay": playable(replay_path), "startFrame": int(start_frame),
            "isRealTimeMode": False, "commandId": uuid.uuid4().hex}
    stamp = math.floor(time.time())
    if after is not None:
        stamp = max(stamp, after + 1)
    tmp = f"{path}.next"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f)
        os.utime(tmp, (stamp, stamp))
        file_retry.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return stamp


def _replay_last_frame(replay_path):
    """The replay's last frame from its metadata, or None."""
    from ..store.slp_meta import parse_slp
    try:
        last = parse_slp(replay_path).get("last_frame")
    except Exception:  # noqa: BLE001 - unreadable: Dolphin's own count fills it in
        return None
    return last if isinstance(last, int) and last > FIRST_FRAME else None


class Session:
    """One plain watch's position and seeks. ``feed`` takes Dolphin's stdout
    lines (its own thread), ``snapshot`` and ``seek`` serve the routes."""

    def __init__(self, job_id, replay_path, comm_path, clock=time.monotonic,
                 read_last=None):
        self.job_id = job_id
        self.replay_path = replay_path
        self.comm_path = comm_path
        self._clock = clock
        self._read_last = read_last or _replay_last_frame
        self._lock = threading.Lock()
        self._stamp = None
        self._frame = None          # the last frame Dolphin played
        self._last = None           # Dolphin's count of the replay's last frame
        self._meta_last = None      # the metadata's, read on first ask
        self._meta_read = False
        self._heard = False         # Dolphin has printed a status line
        self._target = None         # a seek Dolphin has not played up to yet
        self._taken = False         # ...but it has loaded the replay for it
        self._asked_at = None
        self._closed = False

    def start(self):
        """Write the comm file the watch launches Dolphin with."""
        with self._lock:
            self._stamp = write_comm(self.comm_path, self.replay_path, FIRST_FRAME)

    def feed(self, line):
        status = parse_status(line)
        if status is None:
            return
        tag, frame = status
        with self._lock:
            self._heard = True
            if tag == "GAME_END_FRAME":
                self._last = frame
            elif tag == "PLAYBACK_START_FRAME":
                if self._target is not None and frame == self._target:
                    self._taken = True
            else:  # CURRENT_FRAME
                if self._target is not None:
                    # Frames of the game before the seek, or of the
                    # fast-forward to it, leave the bar at the target.
                    if not self._taken or frame < self._target:
                        return
                    self._target = None
                self._frame = frame

    def _expire(self):
        if self._target is None:
            return
        waited = self._clock() - self._asked_at
        if waited > (ARRIVE_TIMEOUT_S if self._taken else CONFIRM_TIMEOUT_S):
            self._target = None

    def last_frame(self):
        with self._lock:
            if self._last is not None:
                return self._last
            if self._meta_read:
                return self._meta_last
        meta = self._read_last(self.replay_path)
        with self._lock:
            self._meta_last, self._meta_read = meta, True
            return self._last if self._last is not None else meta

    def snapshot(self):
        """{first, last, frame, seeking, live}: frames are Slippi frames;
        ``frame`` is None until Dolphin reports one (the seek's target while
        it seeks); ``live`` once Dolphin has reported anything at all."""
        last = self.last_frame()
        with self._lock:
            self._expire()
            seeking = self._target is not None
            return {"first": FIRST_FRAME, "last": last,
                    "frame": self._target if seeking else self._frame,
                    "seeking": seeking, "live": self._heard}

    def seek(self, frame):
        """Ask Dolphin to play from ``frame`` (clamped to the replay); returns
        the frame asked for, or None once the watch has ended."""
        last = self.last_frame()
        frame = max(FIRST_FRAME, int(frame))
        if last is not None:
            frame = min(frame, last)
        with self._lock:
            if self._closed:
                return None
            self._stamp = write_comm(self.comm_path, self.replay_path, frame,
                                     after=self._stamp)
            self._target, self._taken, self._asked_at = frame, False, self._clock()
        return frame

    def close(self):
        """No more writes: the watch is ending and deletes the comm file."""
        with self._lock:
            self._closed = True


# the plain watch running now, by job id (one watch at a time; an old
# popup's id finds nothing)
_sessions = {}
_sessions_lock = threading.Lock()


def open_session(job_id, replay_path, comm_path):
    """Start seeking for watch ``job_id``: writes its first comm file."""
    session = Session(job_id, replay_path, comm_path)
    session.start()
    with _sessions_lock:
        _sessions[job_id] = session
    return session


def close_session(job_id):
    with _sessions_lock:
        session = _sessions.pop(job_id, None)
    if session:
        session.close()


def _session(job_id):
    with _sessions_lock:
        return _sessions.get(job_id)


def position(job_id):
    """Watch ``job_id``'s snapshot, or None when it cannot seek (or ended)."""
    session = _session(job_id)
    return session.snapshot() if session else None


def seek(job_id, frame):
    """Seek watch ``job_id``; returns the frame asked for, or None."""
    session = _session(job_id)
    return session.seek(frame) if session else None
