"""The user's saved Slippi Dolphin folder, shared by desktop and backend tools."""

import os
import threading

from core.config import STORAGE_PATH
from core.path_safety import local_path
from shared.game_path_record import migrate_record, read_record, snapshot, write_record

SLIPPI_RECORD_PATH = STORAGE_PATH / 'slippi_dolphin.json'
_lock = threading.Lock()


def slippi_setting():
    """Return (path, configured). A null record marks an explicit clear."""
    record = read_record(SLIPPI_RECORD_PATH)
    return record.get('path'), 'path' in record


def slippi_snapshot():
    return snapshot(read_record(SLIPPI_RECORD_PATH))


def migrate_slippi_setting(path):
    path = local_path(path)
    with _lock:
        return snapshot(migrate_record(SLIPPI_RECORD_PATH, path, os.path.isdir))


def save_slippi_setting(path):
    with _lock:
        write_record(SLIPPI_RECORD_PATH, {**read_record(SLIPPI_RECORD_PATH), 'path': path})
