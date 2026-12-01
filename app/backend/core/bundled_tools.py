"""Make a bundled non-Windows tool binary runnable (xdelta3, UnRAR).

A tool shipped under utility/<tool>-linux or utility/<tool>-mac can arrive without its execute bit: a
checkout from the Windows tree has none, and 0.10.0's AppImage packed xdelta3 that way (issue 63). An
AppImage is mounted read-only, so setting the bit in place cannot work there. This sets it where it
can, and otherwise runs a private copy from a writable folder that does have the bit.
"""

import logging
import os
import shutil
import stat
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)


def _executable(path: Path) -> bool:
    return os.access(path, os.X_OK)


def _private_copy(path: Path) -> Path:
    """A copy of `path` with the execute bit, in a per-user folder under the system temp folder.
    Refreshed when the bundled file's size or time differs (a newer app version)."""
    try:
        uid = str(os.getuid())
    except AttributeError:      # Windows has no getuid; this module is not used there
        uid = 'user'
    folder = Path(tempfile.gettempdir()) / f'ssbm-nucleus-tools-{uid}' / path.parent.name
    copy = folder / path.name
    src = path.stat()
    try:
        cur = copy.stat()
        fresh = cur.st_size == src.st_size and int(cur.st_mtime) == int(src.st_mtime)
    except OSError:
        fresh = False
    if not fresh or not _executable(copy):
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder.parent, 0o700)
        tmp = folder / f'.{path.name}.{os.getpid()}.part'
        shutil.copy2(path, tmp)
        os.chmod(tmp, src.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp, copy)
        logger.warning('[tools] %s had no execute bit; running a copy from %s', path, copy)
    return copy


def runnable(path: Path) -> Path:
    """`path` itself when it can run, after setting its execute bit if that is allowed, else a private
    executable copy. Returns `path` unchanged on Windows or when nothing works (the caller's error then
    names the bundled file)."""
    if os.name == 'nt' or _executable(path):
        return path
    try:
        path.chmod(path.stat().st_mode | 0o111)
    except OSError:
        pass
    if _executable(path):
        return path
    try:
        return _private_copy(path)
    except OSError as e:
        logger.warning('[tools] could not make %s runnable: %s', path, e)
        return path
