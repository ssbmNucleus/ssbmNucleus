"""A netplay replay records a frame again on each rollback, so peppi's rows
run ahead of Slippi frames by the re-recordings before them. Code that counts
rows as frames, or adds a row index to the first frame, lands early or counts
rolled-back states (the audit in the camera-presets change)."""
import json
import sqlite3

import peppi_py

from tests.backend.test_game_trace import INT_FALCO, INT_FOX, build_slp
from tracker.cloud import vault_raw
from tracker.mcp import data_tools
from tracker.stats import analyzer, deep_stats
from tracker.store import game_trace as gt
from tracker.store import indexer
from tracker.store.game_trace import settled_rows
from tracker.video import interactions, stage_items, viz_export


class _FakeTrace:
    """A GameTrace stand-in: two fighters over n rows (as in test_viz_export_followers)."""

    def __init__(self, n):
        self.n, self.path, self.stage, self.is_teams = n, "fake.slp", 31, False
        self.start_frame, self.frame_ids, self.followers = -123, None, []
        self.players = [object(), object()]

        def port(char):
            return {"char": char, "team": None, "state": [14] * n, "pct": [0.0] * n, "stocks": [4] * n,
                    "lcan": [0] * n, "buttons": [0] * n, "x": [float(i) for i in range(n)], "y": [0.0] * n,
                    "air": [0] * n, "lastatk": [0] * n, "dir": [1] * n, "joy_x": [0.0] * n,
                    "joy_y": [0.0] * n, "cstick_x": [0.0] * n, "cstick_y": [0.0] * n, "form": [10] * n,
                    "state_age": [0.0] * n, "shield": [60.0] * n}
        self.data = [port(2), port(20)]

    def index_of_frame(self, slippi_frame):
        return max(0, min(slippi_frame - self.start_frame, self.n - 1))

    def form_series(self, i):
        return None

    def display_char(self, i):
        return "Fox" if i == 0 else "Falco"


def test_settled_rows_keep_the_last_recording_of_each_frame():
    assert settled_rows([0, 1, 2, 3, 2, 3, 4, 5]) == [0, 1, 4, 5, 6, 7]
    assert settled_rows([0, 2, 3]) == [0, 0, 1, 2]          # a gap repeats the frame before
    assert settled_rows([]) == []


class _Trace:
    def __init__(self, ids, states):
        self.frame_ids = ids
        self.start_frame = ids[0] if ids else -123
        self.data = [{"state": states}]


def test_a_moment_is_as_long_as_its_frames_not_its_rows():
    shield = 179
    # 24 frames of shield (100..123), with frames 110..119 recorded again: 34 rows
    ids = list(range(90, 124)) + list(range(110, 120)) + list(range(124, 140))
    states = [shield if 100 <= f <= 123 else 14 for f in ids]
    raw = data_tools._runs(states, {shield}, 30)
    assert raw                                                 # the old row count found one
    settled, first = data_tools._settled_states(_Trace(ids, states), 0)
    assert first == 90 and len(settled) == 50
    assert data_tools._runs(settled, {shield}, 30) == []       # 24 frames is not 30
    (a, b), = data_tools._runs(settled, {shield}, 20)
    assert (first + a, first + b) == (100, 123)
    # a state that only existed in a rolled-back timeline is not a moment
    ids = list(range(0, 50)) + list(range(20, 50))
    states = [14] * 50 + [shield] * 30                         # the re-recording replaced it
    settled, first = data_tools._settled_states(_Trace(ids, states), 0)
    assert data_tools._runs(settled, {shield}, 10) == [(20, 49)]
    states = [shield if 20 <= i < 50 else 14 for i in range(50)] + [14] * 30
    settled, _ = data_tools._settled_states(_Trace(ids, states), 0)
    assert data_tools._runs(settled, {shield}, 10) == []


def test_a_bundle_window_keeps_the_conversions_inside_it_in_frames(monkeypatch):
    trace = _FakeTrace(n=40)
    # frames -123..-104 then -113..-94 again (a rollback re-recorded ten frames)
    trace.frame_ids = list(range(-123, -103)) + list(range(-113, -93))

    def convs(_trace, i):
        return [{"start_frame": -120, "end_frame": -119}, {"start_frame": -106, "end_frame": -104},
                {"start_frame": -90, "end_frame": -88}]

    monkeypatch.setattr(viz_export, "detect_conversions", convs)
    bundle = viz_export.build_viz_bundle(trace, 25, 39)        # rows 25..39 = frames -108..-94
    starts = [c["start_frame"] for c in bundle["conversions"]["0"]]
    # the old window (first frame + row) was frames -98..-84: it dropped -106 and kept -90
    assert starts == [-106]


# ---------------------------------------------------------------------------
# Stats over a netplay replay: one row per frame (the 2026-12-04 audit).
# Each fixture is a real .slp (built in-test, parsed by peppi) holding a
# rollback whose EARLIER recording differs from what the game settled on;
# every result must equal the same game recorded without the rollback.
# ---------------------------------------------------------------------------
_DMG, _WAIT, _DEAD = 75, 14, 0
_A = 0x0100


def _frame(f, hits, death):
    """Frame f of a timeline: Fox (port 0) jabs Falco (port 1) at `hits`
    (10% each, hitstun for 20 frames) and presses A every 10 frames; Falco
    loses a stock at `death` (dead for 30 frames, percent back to 0)."""
    landed = [h for h in hits if h <= f]
    pct = 0.0 if f >= death else 10.0 * len(landed)
    stun = any(h <= f < h + 20 for h in landed) and f < death
    falco = {"internal": INT_FALCO, "pct": pct, "stocks": 3 if f >= death else 4,
             "state": _DEAD if death <= f < death + 30 else (_DMG if stun else _WAIT)}
    fox = {"internal": INT_FOX, "lastatk": 2 if landed else 0, "x": float(f),
           "buttons": _A if f % 10 == 0 else 0}
    return f, {0: fox, 1: falco}


def _timeline(first, last, hits=(100, 110, 120), death=300):
    return [_frame(f, hits, death) for f in range(first, last + 1)]


def _rollback_game(tmp_path, name="rolled.slp"):
    """The clean timeline, plus two rollbacks whose first recordings were
    wrong: the second hit first recorded at 112 instead of 110, and the death
    first recorded at 295 instead of 300 (a raw walk loses that stock twice)."""
    wrong_hits = _timeline(95, 125, hits=(100, 112, 120))
    wrong_death = _timeline(290, 305, death=295)
    frames = (_timeline(-123, 125)[:-31] + wrong_hits + _timeline(95, 305)[:-16]
              + wrong_death + _timeline(290, 500))
    path = tmp_path / name
    path.write_bytes(build_slp(frames))
    return str(path)


def _clean_game(tmp_path):
    path = tmp_path / "clean.slp"
    path.write_bytes(build_slp(_timeline(-123, 500)))
    return str(path)


def _rows_without_file(rows):
    return [{k: v for k, v in r.items() if k != "file"} for r in rows]


def test_the_rollback_fixture_does_double_count_when_walked_raw(tmp_path):
    game = peppi_py.read_slippi(_rollback_game(tmp_path))
    stocks = game.frames.ports[1].leader.post.stocks.to_pylist()
    assert sum(1 for a, b in zip(stocks, stocks[1:]) if b < a) == 2
    assert len(game.frames.id) == 624 + 31 + 16


def test_analyze_game_counts_frames_not_rows(tmp_path):
    rolled = analyzer.analyze_game(_rollback_game(tmp_path), min_frames=1)
    clean = analyzer.analyze_game(_clean_game(tmp_path), min_frames=1)
    assert _rows_without_file(rolled) == _rows_without_file(clean)
    fox, falco = rolled
    assert [d["f"] for d in falco["deaths"]] == [300 + 123]   # frames since -123
    assert falco["minutes"] == round(624 / 3600, 2)
    assert fox["apm"] == round(63 / (624 / 3600), 1)          # A on every 10th frame
    assert fox["dmg_per_conv"] == 30.0                         # 3 hits, once each


def test_analyze_game_minimum_length_is_frames(tmp_path):
    # 624 frames recorded in 671 rows: long enough by rows, not by frames
    assert analyzer.analyze_game(_rollback_game(tmp_path), min_frames=650) == []


def test_detect_conversions_counts_each_hit_once(tmp_path):
    rolled = gt.load_trace(_rollback_game(tmp_path))
    clean = gt.load_trace(_clean_game(tmp_path))
    assert rolled.n == clean.n + 47                            # raw rows stay
    for port in (0, 1):
        assert (interactions.detect_conversions(rolled, port)
                == interactions.detect_conversions(clean, port))
    (conv,) = interactions.detect_conversions(rolled, 0)
    ev = conv["evidence"]
    assert (ev["hits"], ev["damage"], conv["start_frame"]) == (3, 30.0, 100)
    assert conv["detector"] == {"name": "conversions", "version": 2}


def test_settled_trace_rows_are_frames(tmp_path):
    t = gt.load_trace(_rollback_game(tmp_path))
    s = t.settled()
    assert s is t.settled() and s.settled() is s and s.frame_ids is None
    assert s.n == 624 and s.start_frame == -123
    assert [s.at(i).slippi_frame for i in (0, 223, 623)] == [-123, 100, 500]
    assert s.index_of_frame(110) == 233
    assert s.data[1]["pct"][s.index_of_frame(111)] == 20.0     # the settled hit
    clean = gt.load_trace(_clean_game(tmp_path))
    assert clean.settled() is clean


def _laser(spawn, x):
    return {"spawn": spawn, "x": x, "owner": 0}


def test_items_from_a_rolled_back_timeline_are_not_kept(tmp_path):
    """Recorded first with a laser (spawn 5) on 22..30 and a needle (spawn 6)
    living to 30; re-recorded from 20 without the laser and with the needle
    gone after 19. Only the final recording counts: no phantom laser, no
    needle tail (the re-recording has no event of either to rewind by)."""
    def frames(first, last, laser, needle_to):
        out = []
        for f in range(first, last + 1):
            its = []
            if laser and f >= 22:
                its.append(_laser(5, float(f)))
            if 10 <= f <= needle_to:
                its.append(_laser(6, 100.0 + f))
            out.append((f, {0: {}, 1: {"internal": INT_FALCO}}, its))
        return out
    rolled = frames(-123, 30, True, 30) + frames(20, 60, False, 19)
    clean = frames(-123, 60, False, 19)
    a = tmp_path / "items_rolled.slp"
    b = tmp_path / "items_clean.slp"
    a.write_bytes(build_slp(rolled))
    b.write_bytes(build_slp(clean))
    got = stage_items.read_items(str(a))
    assert got == stage_items.read_items(str(b))
    (needle,) = got.values()
    assert needle["start"] == 10 and len(needle["x"]) == 10


# --- stored and uploaded results ---------------------------------------------

def test_analyzer_version_marks_rows_for_re_mining(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "deep.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(indexer.SCHEMA)
    deep_stats.ensure_schema(conn)
    monkeypatch.setattr(deep_stats, "_user_codes", lambda c: ["AAA#111"])
    for gid in (1, 2, 3):
        conn.execute("INSERT INTO games(id, path, mtime, size, parse_ok, is_teams, stage, start_at) "
                     "VALUES(?,?,?,?,1,0,31,?)", (gid, f"g{gid}.slp", 1.0, 10, f"2026-11-0{gid}"))
        conn.executemany("INSERT INTO game_players(game_id, port, type, character, code) VALUES(?,?,0,?,?)",
                         [(gid, 1, 2, "AAA#111"), (gid, 2, 20, "BBB#222")])
    # game 1 mined by v4, game 2 by the current analyzer, game 3 never
    for gid, version in ((1, deep_stats.ANALYZER_VERSION - 1), (2, deep_stats.ANALYZER_VERSION)):
        conn.execute("INSERT INTO deep_rows(game_id, character, analyzer_version, row, replay_mtime, "
                     "replay_size, perspective_code, status) VALUES(?,2,?,?,1.0,10,'AAA#111','complete')",
                     (gid, version, json.dumps({"apm": 1})))
    cov = deep_stats.char_status(conn, 2)
    assert cov == {"mined": 1, "pending": 2, "total": 3, "stale": 1}

    started = []
    monkeypatch.setattr(deep_stats, "start_mining", lambda c, source: started.append((c, source)) or {"started": True})
    monkeypatch.setattr(deep_stats, "_resumed", set())
    monkeypatch.setattr(deep_stats.jobs, "active_job", lambda kind: None)
    assert deep_stats.resume_after_update(cov, 2) is True
    assert deep_stats.resume_after_update(cov, 2) is False          # once per run
    assert deep_stats.resume_after_update(dict(cov, stale=0), 9) is False
    assert started == [(2, "online")]


def test_conversion_sidecars_from_the_old_detector_do_not_upload_again(tmp_path):
    """A detector fix must not re-upload every user's library: only a game
    with no sidecar yet is planned, whatever built the ones already there."""
    conn = sqlite3.connect(tmp_path / "conv.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(indexer.SCHEMA)
    # a ledger written before CONV_DERIVER existed (no deriver column)
    conn.execute("CREATE TABLE vault_raw_conv (game_id INTEGER PRIMARY KEY, content_hash TEXT NOT NULL, "
                 "codec TEXT NOT NULL, bytes INTEGER NOT NULL, pushed_at TEXT NOT NULL)")
    for gid in (1, 2, 3):
        conn.execute("INSERT INTO games(id, path, mtime, size, parse_ok, start_at) VALUES(?,?,1.0,10,1,?)",
                     (gid, f"g{gid}.slp", f"2026-11-0{gid}"))
        conn.executemany("INSERT INTO game_players(game_id, port, type) VALUES(?,?,0)",
                         [(gid, 1), (gid, 2)])
    conn.execute("INSERT INTO vault_raw_conv VALUES(1, 'h1', 'json-gz1', 9, 'then')")
    conn.commit()
    vault_raw.ensure_raw_schema(conn)
    conn.executemany("INSERT INTO vault_raw VALUES(?,?,'gz1',25,'now')",
                     [(1, "h1"), (2, "h2"), (3, "h3")])
    conn.execute("INSERT INTO vault_raw_conv(game_id, content_hash, codec, bytes, pushed_at, deriver) "
                 "VALUES(2, 'h2', 'json-gz1', 9, 'now', ?)", (vault_raw.CONV_DERIVER,))
    # 1: old detector (no deriver), 2: current, 3: none yet
    assert [r["game_id"] for r in vault_raw.plan_conversions(conn)] == [3]
    # the label follows the detector that wrote the body
    assert vault_raw.CONV_DERIVER == f"conv-v{interactions._DETECTOR['version']}"
