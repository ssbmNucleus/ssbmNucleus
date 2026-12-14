"""A quick (light) Combo Video export the user's own AI asked for, drawn by the Nucleus window.

The light export is the editor's "Quick export (light)": the window draws every frame (Watch Lite's drawings,
real footage for the clips rendered on their own) and encodes it with WebCodecs, then the backend adds the song
and blends the transitions the window cannot draw (``/export/mux``, transitions.py). No backend code can draw
those frames, so over MCP the window does the same work for the AI:

1. ``start`` makes a ``combo_video_light_export`` job (core/jobs.py: the app's jobs list shows it, Cancel stops
   it) and tells the window over Socket.IO (``mcp_combo_video_light``).
2. The window claims it (``POST /api/nucleome/combo-video/mcp-light/<job>`` ``{state: "claim"}``; only one window
   gets it), reports progress, runs the same mux, and reports ``done`` with the file, or ``error``.
3. No window claims it within ``CLAIM_SECONDS`` (Nucleus is not open, or is open without its window), or one
   stops answering for ``IDLE_SECONDS``: the job fails saying so. A Cancel tells the window to stop
   (``mcp_combo_video_light_cancel``, and ``stop: true`` in its next report's answer).
"""
import os
import threading
import time

from core import jobs

KIND = 'combo_video_light_export'
EVENT = 'mcp_combo_video_light'
CANCEL_EVENT = 'mcp_combo_video_light_cancel'
CLAIM_SECONDS = 20.0
IDLE_SECONDS = 180.0
PHASES = ('encode', 'mux', 'finalize')

NO_WINDOW = ('No Nucleus window took the quick export. It is drawn by the Nucleus window: open SSBM Nucleus '
             '(any page) and call again, or render for real (mode "real"), which needs no window.')

jobs.register_kind(KIND, label='Combo video quick export')

_lock = threading.Lock()
_runs = {}          # job id -> the window's side of one export


def _emit(event, payload):
    try:
        from core.state import get_socketio
        socketio = get_socketio()
        if socketio is not None:
            socketio.emit(event, payload)
    except Exception:  # noqa: BLE001 - the window also finds nothing to do; the claim wait then says so
        pass


def start(stored, frames):
    """Start the quick export of a saved project. -> the job id."""
    name = stored.get('name') or 'Combo video'
    return jobs.start(KIND, lambda job: _run(job, stored['id'], stored['version'], frames),
                      label=f'Quick export: {name}'[:120],
                      params={'timeline_id': stored['id'], 'version': stored['version'], 'frames': frames},
                      single=True, thread_name='combo-video-light')


def _run(job, timeline_id, version, frames):
    record = {'job': job, 'cond': threading.Condition(), 'claimed': False, 'pct': None, 'phase': None,
              'path': None, 'error': None, 'seen': time.monotonic(), 'ended': False}
    with _lock:
        _runs[job.id] = record
    try:
        job.progress(0, 'Waiting for the Nucleus window…', phase='waiting')
        _emit(EVENT, {'job_id': job.id, 'timeline_id': timeline_id, 'version': version, 'frames': frames})
        deadline = time.monotonic() + CLAIM_SECONDS
        with record['cond']:
            while not record['claimed']:
                job.check_stop()
                if time.monotonic() > deadline:
                    raise RuntimeError(NO_WINDOW)
                record['cond'].wait(0.25)
        job.progress(0, 'Drawing in the Nucleus window…', phase='encode')
        shown = None
        while True:
            with record['cond']:
                if record['path'] is None and record['error'] is None:
                    record['cond'].wait(0.5)
                path, error, pct, phase = record['path'], record['error'], record['pct'], record['phase']
                idle = time.monotonic() - record['seen']
            job.check_stop()
            if error:
                raise RuntimeError(f'The Nucleus window could not finish the quick export: {error}')
            if path:
                job.progress(1, 'Quick export saved.', phase='done')
                return {'output': path, 'frames': frames}
            if idle > IDLE_SECONDS:
                raise RuntimeError('The Nucleus window stopped answering during the quick export (closed or '
                                   'reloaded?). Call it again.')
            if (pct, phase) != shown and pct is not None:
                shown = (pct, phase)
                job.progress(pct / 100, {'encode': f'Drawing… {round(pct)}%', 'mux': 'Adding music and transitions…',
                                         'finalize': 'Finishing…'}.get(phase, 'Drawing…'), phase=phase)
    except jobs.Cancelled:
        _emit(CANCEL_EVENT, {'job_id': job.id})
        raise
    finally:
        with record['cond']:
            record['ended'] = True
            record['cond'].notify_all()
        with _lock:
            _runs.pop(job.id, None)


def _inside_recordings(path):
    from ...replays import recording
    if not isinstance(path, str) or not path.lower().endswith('.mp4'):
        return None
    folder = os.path.normcase(os.path.normpath(recording.recording_dir()))
    norm = os.path.normpath(path)
    if not os.path.normcase(norm).startswith(folder + os.sep) or not os.path.isfile(norm):
        return None
    return norm


def report(job_id, body):
    """The window's word on one export. -> (HTTP status, answer). ``stop: true`` asks the window to stop."""
    with _lock:
        record = _runs.get(job_id)
    if record is None:
        return 404, {'error': 'no such quick export (it ended, or was never asked for)', 'stop': True}
    state = body.get('state') if isinstance(body, dict) else None
    with record['cond']:
        if record['ended'] or record['job'].should_stop():
            return 409, {'error': 'the quick export was stopped', 'stop': True}
        if state == 'claim':
            if record['claimed']:
                return 409, {'error': 'another window is drawing it', 'stop': True}
            record['claimed'] = True
        elif not record['claimed']:
            return 409, {'error': 'claim the export first', 'stop': True}
        elif state == 'progress':
            pct, phase = body.get('pct'), body.get('phase')
            if type(pct) not in (int, float) or not 0 <= pct <= 100 or phase not in PHASES:
                return 400, {'error': 'progress needs pct (0-100) and phase (encode, mux or finalize)'}
            record['pct'], record['phase'] = float(pct), phase
        elif state == 'done':
            path = _inside_recordings(body.get('path'))
            if path is None:
                return 400, {'error': 'done needs the path /export/mux answered'}
            record['path'] = path
        elif state == 'error':
            message = body.get('error')
            record['error'] = (message.strip()[:400] if isinstance(message, str) and message.strip()
                               else 'the window gave no reason')
        else:
            return 400, {'error': 'state must be claim, progress, done or error'}
        record['seen'] = time.monotonic()
        record['cond'].notify_all()
    return 200, {'ok': True, 'stop': False}
