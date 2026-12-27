"""The unpacked program files a killed backend leaves in the data scratch.

The packaged backend is one file. Each start unpacks it to ``<scratch>/_MEI<n>`` (about 175 MB) and a normal exit
deletes the folder. A backend that is killed (a stopped start, a forced quit, an antivirus) cannot.
"""
import logging
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

_FOLDER = re.compile(r'^_MEI\d+$')
MIN_AGE_S = 3600    # a younger folder may still be unpacking
_log = logging.getLogger(__name__)


def sweep(scratch, now=None):
    """Delete the leftovers of backends that are gone. -> how many.

    Windows only: it refuses to delete a DLL a program has loaded, and a backend holds its Python DLL for as long as
    it runs, so deleting that file first proves the folder unused.
    """
    if os.name != 'nt':
        return 0
    own = Path(getattr(sys, '_MEIPASS', '')).name
    now = time.time() if now is None else now
    removed = 0
    for folder in Path(scratch).iterdir():
        try:
            if (not _FOLDER.match(folder.name) or folder.name == own or folder.is_symlink() or folder.is_junction()
                    or now - folder.stat().st_mtime < MIN_AGE_S):
                continue
            for dll in folder.glob('python3?*.dll'):
                dll.unlink()
            shutil.rmtree(folder)
            removed += 1
        except OSError:     # in use, or a file the next start can delete
            continue
    return removed


def sweep_in_background(scratch):
    """Deleting a thousand files must not hold up the start."""
    def run():
        removed = sweep(scratch)
        if removed:
            _log.info('Removed %d unpacked program folder(s) a stopped backend left', removed)
    threading.Thread(target=run, name='unpacked-leftovers', daemon=True).start()
