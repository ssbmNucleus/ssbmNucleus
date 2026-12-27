"""The one way the backend hands a .slp to peppi_py: slp_guard.read_slippi.

peppi_py is Rust, and a crafted replay can make it overflow its stack (deeply
nested metadata) or allocate gigabytes (a raw length past the end of the
file). Neither raises: the process it runs in dies. In the serving process
that is the whole backend, and replays come from any folder, download or
vault pull. So, before peppi_py sees a file:

  1. slp_meta.peppi_refusal checks the bytes for the shapes known to do that
     (size, raw length, metadata size and nesting), in every process.
  2. Outside the scan worker (a request, a sync thread), the file is parsed
     in the worker first (scan_pool.run, with PROBE_TIMEOUT). A file that
     crashes or hangs the worker is quarantined there and refused here, so
     this process only parses a file a worker has already parsed: the same
     path, size and mtime. Those are remembered, so it is once per file.
  Inside the worker (scan_pool.in_worker) step 2 is skipped: the worker is
  the isolation, and the scan pool quarantines a file that kills it.

Some replays do not kill peppi_py, they make it panic: pyo3 raises
PanicException (a BaseException), after Rust has printed two lines to stderr.
Every Tracker pass that frame-parses used to meet the same panic again, on
every run, and a library with a few hundred such files filled the console.
So unreadable() answers before peppi_py is called, in every process:

  - A panic we can predict from the bytes is never run: _PANICS_BEFORE_3_7.
  - Any other panic is run once. It is written to the scan pool's unreadable
    list (scan_quarantine.json: path, size, mtime and the peppi-py version)
    and refused from then on, by every pass, until the file or the peppi-py
    version changes.

A refused file raises UnsafeReplay, an ordinary Exception, which the callers
already treat as a replay that will not parse. So does a panic.

NUCLEUS_SCAN_INPROC=1 (tests) skips step 2 like the worker does.
"""
import logging
import os
import threading
import time
from collections import OrderedDict

from . import scan_pool, slp_meta, slpz

logger = logging.getLogger(__name__)

PROBE_TIMEOUT = 60.0
_GOOD_MAX = 4096

# peppi-py versions that panic on every replay written by Slippi 3.0.0 to
# 3.6.x. Frame End in those carries only the frame number, and the reader
# builds an arrow struct with no fields for it ("A StructArray must contain at
# least one field"). Measured 2026-12 with 0.8.6: all 630 finished 3.6.0
# replays of a real library panic, none reads; copies patched to 3.0, 3.2,
# 3.5 and 3.6.5 panic the same; 3.7.0 (which added a field) and 2.0.1 read.
# Add a version here only after checking it: one not listed parses these
# files, and a panic is then recorded per file instead of predicted.
_PANICS_BEFORE_3_7 = frozenset({"0.8.6"})

_reader = None
_skipped = set()                 # files refused as unreadable, for the summary line
_skip_log = [0, 0.0]             # how many it last reported, and when
SKIP_LOG_EVERY = 60.0

_good = OrderedDict()            # file keys a worker parsed without dying
_good_lock = threading.Lock()


class UnsafeReplay(Exception):
    """peppi_py was not run on this file; the message says why."""


def reader_version():
    """The installed peppi-py version: what the unreadable list is keyed on,
    so an upgrade reads those files again. A build without package metadata
    falls back to the size of the native module."""
    global _reader
    if _reader is None:
        try:
            from importlib.metadata import version
            _reader = version("peppi-py")
        except Exception:                                     # noqa: BLE001
            try:
                from importlib.util import find_spec
                _reader = f"build-{os.path.getsize(find_spec('peppi_py._peppi').origin)}"
            except Exception:                                 # noqa: BLE001
                _reader = "unknown"
    return _reader


def unreadable(path):
    """Why peppi_py cannot read `path`, or None. Never calls it: a 4 KB read
    for the predicted panic, then the list of files it panicked on before."""
    reader = reader_version()
    if reader in _PANICS_BEFORE_3_7:
        version = slp_meta.slp_version(path)
        if version is not None and (3, 0, 0) <= version < (3, 7, 0):
            return (f"peppi-py {reader} cannot read Slippi "
                    f"{'.'.join(str(v) for v in version)} replays")
    entry = scan_pool.unreadable(scan_pool.file_key(path), reader)
    if entry is not None:
        return f"peppi-py {reader} could not read it before ({entry.get('why')})"
    return None


def _read(path, **kwargs):
    """The one call into peppi_py. A panic is remembered for every later
    pass and process, and raised as UnsafeReplay."""
    import peppi_py             # looked up per call, so a test's stand-in is used
    try:
        with slpz.plain_file(path) as slp:
            return peppi_py.read_slippi(slp, **kwargs)
    except BaseException as e:
        # pyo3_runtime is not importable, so the panic is matched by name
        if type(e).__name__ != "PanicException":
            raise
        why = "it panicked: " + (str(e).strip().splitlines() or ["no message"])[0][:200]
        scan_pool.mark_unreadable(scan_pool.file_key(path), reader_version(), why)
        raise UnsafeReplay(f"peppi-py {reader_version()} could not read it ({why})") from None


def probe(path):
    """Run in the scan worker: parse the file once. True however peppi_py
    took it -- an ordinary error is a corrupt file, which the caller's own
    parse reports the same way. Dying or hanging (the scan pool sees those)
    refuses a file, and so does a panic: the reason, a string."""
    why = unreadable(path)
    if why:
        return why
    try:
        _read(path)
    except UnsafeReplay as e:
        return str(e)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:                                     # noqa: BLE001
        pass
    return True


def _known_good(key):
    with _good_lock:
        if key in _good:
            _good.move_to_end(key)
            return True
    return False


def _remember(key):
    with _good_lock:
        _good[key] = True
        _good.move_to_end(key)
        while len(_good) > _GOOD_MAX:
            _good.popitem(last=False)


def refusal(path):
    """Why peppi_py must not parse `path` in this process, or None."""
    return _refusal(path)[0]


def _refusal(path):
    """(why, known): `known` when the reader simply cannot read the file,
    which is counted (_note_skipped) instead of logged file by file."""
    why = slp_meta.peppi_refusal(path)
    if why:
        return why, False
    why = unreadable(path)
    if why:
        return why, True
    if scan_pool.in_worker() or scan_pool.inproc():
        return None, False
    key = scan_pool.file_key(path)
    if key is None:
        return "the file could not be read", False
    if _known_good(key):
        return None, False
    try:
        why = scan_pool.run(probe, path, timeout=PROBE_TIMEOUT)
    except scan_pool.ScanFailed as e:
        return str(e), False
    except scan_pool.WorkerUnavailable as e:
        return f"it was not read because {e}", False
    if isinstance(why, str):
        return why, True        # it panicked in the worker: not again here
    _remember(key)
    return None, False


def _note_skipped(path, why):
    """One INFO line with the running count, at most every SKIP_LOG_EVERY
    seconds: a pass that meets 700 of these must not print 700 lines."""
    logger.debug("slp_guard: not parsing %s: %s", path, why)
    now = time.monotonic()
    with _good_lock:
        _skipped.add(os.path.normcase(os.fspath(path)))
        count = len(_skipped)
        if count == _skip_log[0] or (_skip_log[0] and now - _skip_log[1] < SKIP_LOG_EVERY):
            return
        _skip_log[:] = [count, now]
    logger.info("slp_guard: %d unreadable replay%s skipped so far (the latest: %s)",
                count, "" if count == 1 else "s", why)


def read_slippi(path, **kwargs):
    """peppi_py.read_slippi(path, **kwargs) once the file passed refusal();
    raises UnsafeReplay when it did not."""
    why, known = _refusal(path)
    if why:
        if known:
            _note_skipped(path, why)
        else:
            logger.info("slp_guard: not parsing %s: %s", path, why)
        raise UnsafeReplay(why)
    return _read(path, **kwargs)
