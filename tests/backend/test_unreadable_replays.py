"""A replay peppi_py panics on costs one parse attempt, not one per pass per
run (tracker/store/slp_guard.py, the unreadable list in scan_pool.py).

pyo3 turns a Rust panic into PanicException, a BaseException, after Rust has
printed two lines to stderr. Each Tracker pass caught it and moved on, so each
pass met it again, on every run: a library with 700 such replays filled the
console. Now a predictable panic never runs, and any other runs once per file
and peppi-py version, whichever pass or process meets it first.
"""
import json
import logging
import os

import peppi_py
import pytest

from core import jobs
from tests.backend import scan_pool_tasks as tasks
from tests.backend.test_slp_bounds import build
from tracker.cloud import vault_sync
from tracker.stats import analyzer, deep_stats
from tracker.store import game_trace, indexer, scan_pool, slp_guard, slp_meta


class _Panic(BaseException):
    """What pyo3 raises for a Rust panic: not an Exception, and matched by
    name because pyo3_runtime cannot be imported."""


_Panic.__name__ = _Panic.__qualname__ = "PanicException"
_Panic.__module__ = "pyo3_runtime"

PANIC = ('called `Result::unwrap()` on an `Err` value: '
         'OutOfSpec("A StructArray must contain at least one field")')


def _new_run(monkeypatch):
    """Everything a restarted backend has forgotten; the file on disk stays."""
    monkeypatch.setattr(scan_pool, "_q_cache",
                        {"path": None, "stamp": None, "entries": [], "unreadable": {}})
    monkeypatch.setattr(slp_guard, "_good", type(slp_guard._good)())
    monkeypatch.setattr(slp_guard, "_skipped", set())
    monkeypatch.setattr(slp_guard, "_skip_log", [0, 0.0])
    monkeypatch.setattr(game_trace, "_CACHE", {})
    monkeypatch.setattr(game_trace, "_CACHE_ORDER", [])


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("NUCLEUS_SCAN_INPROC", "1")
    monkeypatch.setattr(scan_pool, "QUARANTINE_PATH", tmp_path / "scan_quarantine.json")
    monkeypatch.setattr(slp_guard, "_reader", "9.9.9")
    _new_run(monkeypatch)
    return tmp_path / "scan_quarantine.json"


@pytest.fixture
def reader(monkeypatch):
    """A peppi_py that panics on every file, and the paths it was given."""
    calls = []

    def panics(path, **kwargs):
        calls.append(path)
        raise _Panic(PANIC)

    monkeypatch.setattr(peppi_py, "read_slippi", panics)
    return calls


def _slp(tmp_path, version=(3, 18, 0), name="game.slp"):
    data = bytearray(build())
    start = slp_meta._parse_payload_sizes(bytes(data[:4096]))[1]
    data[start + 1:start + 4] = bytes(version)
    path = tmp_path / name
    path.write_bytes(bytes(data))
    return str(path)


def _every_pass(path):
    """The frame-parsing passes, each as its worker function runs it."""
    assert game_trace.load_trace(path) is None            # watch, coach, conversions
    assert analyzer.analyze_game(path) == []              # deep stats
    assert vault_sync.derive_blob(path) is None           # vault sync
    with pytest.raises(slp_guard.UnsafeReplay):
        slp_guard.read_slippi(path)                       # combo video


def test_a_panicking_replay_is_parsed_once_across_passes_and_runs(
        store, reader, tmp_path, monkeypatch):
    path = _slp(tmp_path)
    _every_pass(path)
    assert reader == [path]
    _new_run(monkeypatch)                                  # the app restarted
    _every_pass(path)
    assert reader == [path]

    saved = json.loads(store.read_text(encoding="utf-8"))
    assert saved["files"] == []                            # not quarantined: other
    assert scan_pool.run(tasks.echo, path) == "game.slp"   # readers still get it
    key = scan_pool.file_key(path)
    assert [(e["path"], e["size"], e["mtime_ns"], e["reader"]) for e in saved["unreadable"]] \
        == [key + ("9.9.9",)]
    assert "StructArray" in saved["unreadable"][0]["why"]
    assert "could not read it before" in slp_guard.unreadable(path)


def test_a_changed_file_or_a_new_reader_version_is_read_again(
        store, reader, tmp_path, monkeypatch):
    path = _slp(tmp_path)
    _every_pass(path)
    with open(path, "ab") as f:                            # the file changed
        f.write(b"\0")
    _every_pass(path)
    assert len(reader) == 2
    monkeypatch.setattr(slp_guard, "_reader", "9.9.10")    # peppi-py was upgraded
    assert slp_guard.unreadable(path) is None
    _every_pass(path)
    _every_pass(path)
    assert len(reader) == 3


def test_an_ordinary_error_or_an_interrupt_is_not_remembered(store, tmp_path, monkeypatch):
    path = _slp(tmp_path)
    real = peppi_py.read_slippi

    def truncated(path, **kwargs):
        raise OSError("I/O error: failed to fill whole buffer")

    monkeypatch.setattr(peppi_py, "read_slippi", truncated)
    assert game_trace.load_trace(path) is None

    def interrupted(path, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(peppi_py, "read_slippi", interrupted)
    with pytest.raises(KeyboardInterrupt):
        game_trace.load_trace(path)
    assert slp_guard.unreadable(path) is None and not store.exists()
    monkeypatch.setattr(peppi_py, "read_slippi", real)
    assert len(analyzer.analyze_game(path, min_frames=1)) == 2      # and it does read


@pytest.mark.parametrize("version, refused", [
    ((2, 0, 1), False), ((3, 0, 0), True), ((3, 6, 0), True), ((3, 6, 9), True),
    ((3, 7, 0), False), ((3, 18, 0), False)])
def test_the_panic_on_slippi_3_0_to_3_6_is_predicted_not_run(
        store, reader, tmp_path, monkeypatch, version, refused):
    """peppi-py 0.8.6 panics on every replay of these versions (measured on
    630 real ones), so they never reach it and nothing is printed."""
    monkeypatch.setattr(slp_guard, "_reader", "0.8.6")
    path = _slp(tmp_path, version)
    assert slp_meta.slp_version(path) == version
    _every_pass(path)
    assert reader == ([] if refused else [path])
    why = slp_guard.unreadable(path)
    if refused:
        assert why == f"peppi-py 0.8.6 cannot read Slippi {'.'.join(map(str, version))} replays"
        assert not store.exists()                          # predicted, nothing to record

    # a version nobody checked is not assumed to panic: it is run, once
    monkeypatch.setattr(slp_guard, "_reader", "0.9.0")
    del reader[:]
    _every_pass(path)
    assert reader == [path]


def test_skipped_replays_are_one_running_count_not_a_line_each(
        store, reader, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(slp_guard, "_reader", "0.8.6")
    clock = [1000.0]
    monkeypatch.setattr(slp_guard.time, "monotonic", lambda: clock[0])
    paths = [_slp(tmp_path, (3, 6, 0), f"g{i}.slp") for i in range(5)]

    def lines():
        return [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO]

    with caplog.at_level(logging.INFO, logger=slp_guard.logger.name):
        for _pass in range(2):
            for path in paths[:4]:
                assert game_trace.load_trace(path) is None
        assert lines() == ["slp_guard: 1 unreadable replay skipped so far (the latest: "
                           "peppi-py 0.8.6 cannot read Slippi 3.6.0 replays)"]
        clock[0] += slp_guard.SKIP_LOG_EVERY
        assert game_trace.load_trace(paths[0]) is None       # a minute on: the count
        clock[0] += slp_guard.SKIP_LOG_EVERY
        assert game_trace.load_trace(paths[0]) is None       # nothing new: no line
        assert [line.split(" (")[0] for line in lines()[1:]] == [
            "slp_guard: 4 unreadable replays skipped so far"]
        assert game_trace.load_trace(paths[4]) is None
        assert lines()[2:] == ["slp_guard: 5 unreadable replays skipped so far (the latest: "
                               "peppi-py 0.8.6 cannot read Slippi 3.6.0 replays)"]
    assert reader == []


def test_a_replay_with_no_version_to_read_is_left_to_the_reader(tmp_path):
    for name, data in (("empty.slp", b""), ("short.slp", build()[:17]), ("other.slp", b"x" * 64)):
        (tmp_path / name).write_bytes(data)
        assert slp_meta.slp_version(str(tmp_path / name)) is None
    assert slp_meta.slp_version(str(tmp_path / "gone.slp")) is None


def test_a_panic_in_the_worker_is_not_repeated_in_this_process(
        store, reader, tmp_path, monkeypatch):
    """Outside the worker a file is probed there first. The probe used to
    swallow the panic and say "fine", and this process then panicked too."""
    monkeypatch.delenv("NUCLEUS_SCAN_INPROC")
    worker_calls = []

    def worker(fn, path, timeout=None):
        worker_calls.append(fn)
        return fn(path)

    monkeypatch.setattr(scan_pool, "run", worker)
    path = _slp(tmp_path)
    assert game_trace.load_trace(path) is None
    assert worker_calls == [slp_guard.probe] and reader == [path]
    assert game_trace.load_trace(path) is None               # and no second probe
    assert worker_calls == [slp_guard.probe] and reader == [path]


def test_a_real_worker_writes_the_list_this_process_reads(tmp_path, monkeypatch):
    """The worker is told where the list is: one file for both sides."""
    monkeypatch.delenv("NUCLEUS_SCAN_INPROC", raising=False)
    monkeypatch.setattr(scan_pool, "QUARANTINE_PATH", tmp_path / "scan_quarantine.json")
    monkeypatch.setattr(scan_pool, "_unavailable_until", 0.0)
    scan_pool._shutdown()                                    # a worker started for this path
    path = tmp_path / "game.slp"
    path.write_bytes(b"slp")
    try:
        assert scan_pool.run(tasks.mark_unreadable, str(path)) != os.getpid()
    finally:
        scan_pool._shutdown()
    entry = scan_pool.unreadable(scan_pool.file_key(str(path)), "worker-reader")
    assert entry["why"] == "it panicked in the worker"
    assert scan_pool.unreadable(scan_pool.file_key(str(path)), "another-reader") is None


def test_both_lists_share_the_file_and_keep_their_newest(store, tmp_path, monkeypatch):
    monkeypatch.setattr(scan_pool, "UNREADABLE_MAX", 2)
    paths = []
    for i in range(3):
        paths.append(tmp_path / f"g{i}.slp")
        paths[-1].write_bytes(b"slp")
    keys = [scan_pool.file_key(str(p)) for p in paths]
    scan_pool._quarantine(keys[0], tasks.crash, "crashed the replay worker")
    for key in keys:
        scan_pool.mark_unreadable(key, "9.9.9", "it panicked")
    scan_pool.mark_unreadable(keys[1], "9.9.9", "it panicked again")    # now the newest
    _new_run(monkeypatch)
    assert [bool(scan_pool.unreadable(k, "9.9.9")) for k in keys] == [False, True, True]
    assert scan_pool.quarantined(keys[0])["what"] == "crashed the replay worker"
    saved = json.loads(store.read_text(encoding="utf-8"))
    assert [e["why"] for e in saved["unreadable"]] == ["it panicked", "it panicked again"]
    scan_pool._quarantine(keys[2], tasks.crash, "crashed the replay worker")
    assert scan_pool.unreadable(keys[1], "9.9.9")            # a quarantine keeps the list


def test_a_list_file_from_an_older_build_still_reads(store, tmp_path):
    store.write_text(json.dumps({"files": [], "unreadable": "not a list"}), encoding="utf-8")
    path = tmp_path / "g.slp"
    path.write_bytes(b"slp")
    key = scan_pool.file_key(str(path))
    assert scan_pool.unreadable(key, "9.9.9") is None and scan_pool.quarantined(key) is None
    store.write_text(json.dumps({"files": []}), encoding="utf-8")
    assert scan_pool.unreadable(key, "9.9.9") is None
    assert scan_pool.unreadable(None, "9.9.9") is None
    scan_pool.mark_unreadable(None, "9.9.9", "not a file")   # nothing to key on
    assert json.loads(store.read_text(encoding="utf-8")) == {"files": []}


def test_deep_stats_skips_unreadable_replays_without_the_worker_and_says_how_many(
        store, reader, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(slp_guard, "_reader", "0.8.6")
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "nucleome.db")
    games = []
    conn = indexer.connect()
    for n, version in enumerate([(3, 6, 0), (3, 6, 0), (3, 18, 0)], start=1):
        path = _slp(tmp_path, version, f"g{n}.slp")
        conn.execute("INSERT INTO games(id, path, mtime, size) VALUES (?,?,?,?)",
                     (n, path, 1.0, os.path.getsize(path)))
        games.append({"id": n, "path": path, "start_at": None, "mtime": 1.0,
                      "size": os.path.getsize(path), "my_port": 1, "my_char": 2,
                      "my_code": "ME#1"})
    conn.commit()
    conn.close()
    monkeypatch.setattr(deep_stats, "_candidates", lambda conn, **kw: games)
    sent = []
    real_run = scan_pool.run
    monkeypatch.setattr(scan_pool, "run", lambda fn, *a, **kw: sent.append(a[0]) or real_run(fn, *a, **kw))

    with caplog.at_level(logging.INFO, logger=deep_stats.logger.name):
        record = jobs.run_inline(deep_stats.MINE_KIND, lambda job: deep_stats._mine(job, None))
    assert record["status"] == "done"
    assert record["result"] == {"total": 3, "done": 3, "failed": 3}
    assert sent == [games[2]["path"]] and reader == [games[2]["path"]]
    summary = [r.getMessage() for r in caplog.records if "cannot read" in r.getMessage()]
    assert summary == ["deep stats: skipped 2 replays the replay reader cannot read (peppi-py 0.8.6)"]
