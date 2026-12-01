"""Short-lived ZIPs awaiting confirmation in the app's report form."""

import json
import logging
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, Timer
from time import monotonic

from core.config import SCRATCH_PATH

logger = logging.getLogger(__name__)
PREVIEW_TTL = 15 * 60
_FILE_PREFIX = 'bug-report-preview-'
_lock = Lock()
_previews = {}


@dataclass
class _Preview:
    path: Path
    owner: str
    meta: dict
    expires: float
    timer: Timer


def _unlink(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning('Could not delete a bug report preview from scratch', exc_info=True)


def _delete_files(path):
    _unlink(path)
    _unlink(path.with_suffix('.json'))


def sweep():
    """At backend startup, delete previews left behind by an earlier run."""
    for suffix in ('.zip', '.json'):
        for path in SCRATCH_PATH.glob(f'{_FILE_PREFIX}*{suffix}'):
            _unlink(path)


def _private_file(name, flags):
    return os.open(name, flags, 0o600)


def save(owner, zip_bytes, meta, manifest):
    preview_id = secrets.token_urlsafe(24)
    path = SCRATCH_PATH / f'{_FILE_PREFIX}{preview_id}.zip'
    manifest = {'previewId': preview_id, **manifest}
    manifest_bytes = json.dumps(manifest).encode()
    stream = open(path, 'xb', opener=_private_file)
    try:
        with stream:
            stream.write(zip_bytes)
        with open(path.with_suffix('.json'), 'xb', opener=_private_file) as stream:
            stream.write(manifest_bytes)
        timer = Timer(PREVIEW_TTL, discard, args=(owner, preview_id))
        timer.daemon = True
        preview = _Preview(path, owner, meta, monotonic() + PREVIEW_TTL, timer)
        with _lock:
            timer.start()
            _previews[preview_id] = preview
    except (OSError, RuntimeError):
        _delete_files(path)
        raise
    return manifest


def _pop(owner, preview_id):
    if not isinstance(preview_id, str):
        return None
    with _lock:
        preview = _previews.get(preview_id)
        if preview is None or preview.owner != owner:
            return None
        del _previews[preview_id]
        preview.timer.cancel()
        return preview


def discard(owner, preview_id):
    preview = _pop(owner, preview_id)
    if preview:
        _delete_files(preview.path)


def take(owner, preview_id):
    """Consume a preview once, with no file left behind if upload later fails."""
    preview = _pop(owner, preview_id)
    if preview is None:
        return None
    try:
        if monotonic() < preview.expires:
            return preview.meta, preview.path.read_bytes()
    except FileNotFoundError:
        return None
    finally:
        _delete_files(preview.path)
