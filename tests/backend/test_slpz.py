"""Compressed replays (.slpz, tracker/store/slpz.py): a .slpz reads exactly as
the .slp it was made from, everywhere a replay is read, and a damaged one is
reported like a damaged .slp.

The replays are the synthetic ones the .slp tests build, at several format
versions, compressed by tests/backend/slpz_encoder.py.
"""
import gzip
import json
import os
import struct
import time
import tracemalloc
from types import SimpleNamespace

import numpy as np
import pytest
from flask import Flask

from tests.backend import slpz_encoder, test_game_trace
from tests.backend.slpz_encoder import encode
from tests.backend.test_game_trace import FALCO, FOX, ICS, V1_0, V3_9, build_slp, tagged
from tests.backend.test_slp_bounds import build as build_318
from tests.backend.test_slp_bounds import nested
from tracker.cloud import vault_raw, vault_sync
from tracker.combos import combo_index
from tracker.replays import playback, seek
from tracker.stats import analyzer
from tracker.store import game_trace, identity, indexer, scan_pool, slp_guard, slp_meta, slpz
from tracker.store.slp_meta import SlpParseError
from tracker.video import stage_items
from tracker.video.combo_video import replay_positions

DAMAGE, WAIT = 0x4B, 0x0E
V2_0 = (2, 0, 1)
# the 2.0 payload sizes: airborne and l-cancel, no frame bookends or names yet
V2_SIZES = {0x36: 0x1A2, 0x37: 0x3F, 0x38: 0x33, 0x39: 2}


def match(version=V3_9, frames=3600, rollback=False):
    """A game with combos, a stock lost, items and (rollback) frames recorded twice."""
    out = []
    for f in range(-123, frames):
        ports = tagged(f)
        hit = f > 0 and f % 200 < 40
        ports[1].update(state=DAMAGE if hit else WAIT, pct=float(f % 200 // 10 * 7 if hit else 0),
                        stocks=4 if f < frames // 2 else 3)
        ports[0].update(lastatk=1 + f % 5, buttons=0x100 * (f % 3 == 0))
        out.append((f, ports))
        if rollback and f % 50 == 0:
            out.append((f, {p: dict(kw, x=kw["x"] + 0.5) for p, kw in ports.items()}))
    items = {f: [{"spawn": 1, "x": float(f)}] for f in range(100, 140)} if version == V3_9 else None
    return build_slp(out, version=version, items=items)


def versioned(data, version):
    """The same replay stamped as another format version."""
    data = bytearray(data)
    start = slp_meta._parse_payload_sizes(bytes(data[:4096]))[1]
    data[start + 1:start + 4] = bytes(version)
    return bytes(data)


GAMES = {
    "1.0": lambda: match(V1_0),
    "2.0.1": lambda: match(V2_0),
    "3.7": lambda: versioned(match(), (3, 7, 0)),
    "3.9": match,
    "3.9-rollback": lambda: match(rollback=True),
    "3.9-climbers": lambda: build_slp(
        [(f, {0: {"x": float(f), "nana": {"x": -float(f)}}, 1: {"x": 5.0}}) for f in range(-123, 300)],
        players=[{"char": ICS, "code": "IC#1"}, {"char": FALCO, "code": "FF#2"}]),
    "3.9-four-players": lambda: build_slp(
        [(f, tagged(f, range(4))) for f in range(-123, 100)], teams=True,
        players=[{"char": c} for c in (FOX, FALCO, ICS, FOX)]),
    "3.18": lambda: build_318(frames=700),
}


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "data" / "nucleome.db")
    monkeypatch.setattr(indexer, "_initialized_paths", set())
    monkeypatch.setattr(scan_pool, "QUARANTINE_PATH", None)
    monkeypatch.setenv("NUCLEUS_SCAN_INPROC", "1")
    monkeypatch.setitem(test_game_trace._SIZES, V2_0, V2_SIZES)
    monkeypatch.setattr(game_trace, "_CACHE", {})
    monkeypatch.setattr(game_trace, "_CACHE_ORDER", [])
    monkeypatch.setattr(slpz, "_memo", (None, None))
    (tmp_path / "data").mkdir()
    (tmp_path / "replays").mkdir()


@pytest.fixture
def pair(tmp_path):
    def write(data, name="Game"):
        plain, packed = tmp_path / "replays" / f"{name}.slp", tmp_path / "replays" / f"{name}_c.slpz"
        plain.write_bytes(data)
        packed.write_bytes(encode(data))
        return str(plain), str(packed)
    return write


def cache_files(tmp_path):
    folder = tmp_path / "data" / "slpz_cache"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


# --- the format --------------------------------------------------------------

def test_the_readmes_own_example_unpacks():
    """`cmd ABCD cmd2 EFG cmd ABCD cmd3 HI cmd2 EFG`, its block as the format's
    description prints it, so this does not depend on the encoder above."""
    table = bytes([0x35, 13, 0x36, 0, 1, 0x40, 0, 4, 0x41, 0, 3, 0x42, 0, 2])
    block = struct.pack(">I", 5) + bytes([0x40, 0x41, 0x40, 0x42, 0x41]) + b"AABBCCDD" b"EEFFGG" b"HI"
    raw = table + b"\x36!" + b"\x40ABCD\x41EFG\x40ABCD\x42HI\x41EFG"
    assert (slpz.unpack(slpz_encoder.wrap(table, b"\x36!", b"meta", block))
            == b"{U\x03raw[$U#l" + struct.pack(">I", len(raw)) + raw + b"meta")


@pytest.mark.parametrize("game", GAMES)
def test_every_reader_gets_the_same_result(pair, game):
    data = GAMES[game]()
    plain, packed = pair(data)
    assert slpz.unpack(encode(data)) == data

    def both(read):
        a, b = read(plain), read(packed)
        assert _same(a, b), read
        return a

    parsed = both(slp_meta.parse_slp)
    assert parsed["players"] and parsed["version"].startswith(game.split("-")[0])
    both(slp_meta.slp_version)
    both(slp_meta.game_start_names)
    assert both(slp_meta.read_final_stocks)
    both(slp_meta.read_final_state)
    assert both(indexer.parse_for_index)[1] is None
    combos, error = both(lambda p: combo_index.extract_for_scan(p, [1, 2]))
    assert error is None and (combos or game not in ("1.0", "2.0.1", "3.9"))
    both(stage_items._scan)
    assert both(slp_meta.peppi_refusal) is None
    # what comes out of peppi: Watch Lite, coach, stats, vault, Combo Video
    trace = both(game_trace.load_trace)
    assert (trace is None) == (game == "1.0")       # too old for a trace, as a .slp is
    assert both(analyzer.analyze_game) or game not in ("2.0.1", "3.9")
    assert both(replay_positions.parse).fighters
    bundle = both(lambda p: _bundle(vault_sync.derive_blob(p)))
    assert (bundle is None) == (trace is None)
    assert gzip.decompress(both(vault_raw.compress_slp)) == data


def _bundle(blob):
    """A vault bundle without the one field that is the file's own name."""
    bundle = json.loads(gzip.decompress(blob)) if blob else None
    if bundle:
        assert bundle["meta"].pop("file").startswith("Game")
    return bundle


def _same(a, b):
    """Field for field, through the objects' own attributes; the path aside."""
    if hasattr(a, "__dict__") and not isinstance(a, type):
        a, b = ({k: v for k, v in vars(x).items() if k not in ("path", "_path", "game", "_game")}
                for x in (a, b))
    if isinstance(a, dict):
        a, b = ({k: v for k, v in x.items() if k not in ("path", "file")} for x in (a, b))
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, np.ndarray):
        return a.dtype == b.dtype and np.array_equal(a, b, equal_nan=a.dtype.kind == "f")
    return type(a) is type(b) and (a == b or (a != a and b != b))


def test_the_comparison_above_tells_replays_apart(pair):
    a, _ = pair(match(), "A")
    b, _ = pair(match(rollback=True), "B")
    for read in (game_trace.load_trace, replay_positions.parse):
        assert _same(read(a), read(a)) and not _same(read(a), read(b)), read


# --- damaged and hostile files ----------------------------------------------

def _damaged():
    good = encode(build_318(frames=40))
    table, start, events, meta, sizes = slpz_encoder.split(build_318(frames=40))
    block = slpz_encoder.columns(events, sizes)

    def field(i, value):
        return good[:4 * i] + struct.pack(">I", value) + good[4 * i + 4:]

    def shaped(new_block, **kwargs):
        return slpz_encoder.wrap(table, start, meta, new_block, **kwargs)

    packed_at = struct.unpack_from(">I", good, 16)[0]
    return {
        "empty": b"", "header-only": good[:24], "short-header": good[:10],
        "cut-in-the-table": good[:30], "cut-in-game-start": good[:200],
        "cut-in-the-events": good[:packed_at + 40], "cut-by-one-byte": good[:-1],
        "junk-after": good + b"junk", "not-a-replay": b"not a replay at all" * 40,
        "bytes-flipped": good[:packed_at + 20] + bytes(b ^ 0xFF for b in good[packed_at + 20:]),
        "newer-format": field(0, 1), "table-offset": field(1, 0), "start-offset": field(2, 2 ** 32 - 1),
        "start-before-table": field(2, 3), "metadata-offset": field(3, 2 ** 31),
        "events-offset": field(4, 2 ** 32 - 1), "size-zero": field(5, 0), "size-short": field(5, len(block) - 1),
        "size-long": field(5, len(block) + 1), "size-4gb": field(5, 2 ** 32 - 1),
        "count-past-end": shaped(b"\xff\xff\xff\xff" + block[4:]),
        "count-short": shaped(struct.pack(">I", 3) + block[4:]),
        "unknown-command": shaped(block[:4] + b"\xEE" + block[5:]),
        "columns-short": shaped(block[:-5]),
        "no-table": slpz_encoder.wrap(b"\x35", start, meta, block),
    }


@pytest.mark.parametrize("damage", _damaged())
def test_a_damaged_file_is_reported_like_a_damaged_slp(tmp_path, damage):
    path = str(tmp_path / "replays" / "bad.slpz")
    with open(path, "wb") as f:
        f.write(_damaged()[damage])
    started = time.monotonic()
    with pytest.raises(SlpParseError):
        slp_meta.parse_slp(path)
    parsed, error = indexer.parse_for_index(path)
    assert parsed is None and isinstance(error, str) and not error.startswith("unexpected")
    assert combo_index.extract_for_scan(path, [1, 2])[1]
    assert slp_meta.read_final_stocks(path) == {} == slp_meta.read_final_state(path)
    slp_meta.slp_version(path), slp_meta.game_start_names(path)         # an answer or none, never an error
    assert isinstance(slp_meta.peppi_refusal(path), str)
    with pytest.raises(slp_guard.UnsafeReplay):
        slp_guard.read_slippi(path)
    assert game_trace.load_trace(path) is None
    assert stage_items._scan(path)[0] == {}
    assert vault_sync.derive_blob(path) is None
    assert time.monotonic() - started < 5
    assert cache_files(tmp_path) == []


def test_every_cut_of_a_file_is_an_error_not_a_crash():
    good = encode(build_318(frames=3))
    for end in range(len(good)):
        with pytest.raises(SlpParseError):
            slpz.unpack(good[:end])


def test_a_bomb_is_refused_before_it_is_unpacked(monkeypatch):
    """300 MB of zeros packs to a few KB. Neither the size it declares nor a
    small declared size gets it unpacked."""
    table, start, _events, meta, _sizes = slpz_encoder.split(build_318(frames=1))
    bomb = slpz_encoder.wrap(table, start, meta, bytes(300 * 1024 * 1024))
    assert len(bomb) < 100_000
    lying = bomb[:20] + struct.pack(">I", 5000) + bomb[24:]
    import pyarrow
    before = pyarrow.total_allocated_bytes()
    tracemalloc.start()
    try:
        for data in (bomb, lying):
            with pytest.raises(SlpParseError):
                slpz.unpack(data)
        assert tracemalloc.get_traced_memory()[1] < 5_000_000
    finally:
        tracemalloc.stop()
    assert pyarrow.total_allocated_bytes() == before
    monkeypatch.setattr(slpz, "MAX_SLP_BYTES", 1000)
    with pytest.raises(SlpParseError, match="too large"):
        slpz.unpack(encode(build_318(frames=3)))


# --- pack: what cloud uploads can be stored as -------------------------------

@pytest.mark.parametrize("game", GAMES)
def test_pack_writes_the_format_and_unpacks_to_the_same_bytes(monkeypatch, game):
    data = GAMES[game]()
    monkeypatch.setattr(slpz, "PACK_LEVEL", 3)
    packed = slpz.pack(data)
    assert packed == encode(data)           # the format's own description, same level
    assert slpz.unpack(packed) == data


def test_pack_refuses_what_the_format_cannot_hold(monkeypatch):
    data = build_318(frames=3)
    raw = struct.unpack(">I", data[11:15])[0]
    def raw_length(n):
        return data[:11] + struct.pack(">I", n) + data[15:]
    table, start, *_ = slpz_encoder.split(data)
    unknown = bytearray(data)
    unknown[15 + len(table) + len(start)] = 0xEE       # the first event's command
    for bad in (b"", b"not a replay" * 9, data[:15], data[:40], data[:-raw // 2], raw_length(0),
                raw_length(raw - 3), raw_length(raw + 1), bytes(unknown)):
        with pytest.raises(SlpParseError):
            slpz.pack(bad)
    # never a body that would unpack to something else
    monkeypatch.setattr(slpz, "unpack", lambda _body: data[:-1])
    with pytest.raises(SlpParseError, match="does not survive"):
        slpz.pack(data)


def test_the_checks_before_peppi_see_inside_a_slpz(pair, monkeypatch):
    import peppi_py
    monkeypatch.setattr(peppi_py, "read_slippi", lambda *a, **k: pytest.fail("reached peppi"))
    _plain, packed = pair(build_318(meta=nested(20_000)))
    with pytest.raises(slp_guard.UnsafeReplay, match="nested too deeply"):
        slp_guard.read_slippi(packed)


def test_a_replay_peppi_panics_on_is_remembered_by_its_own_path(pair, monkeypatch, tmp_path):
    import peppi_py
    Panic = type("PanicException", (BaseException,), {})
    calls = []

    def panics(path, **_kwargs):
        calls.append(path)
        raise Panic("no")
    monkeypatch.setattr(peppi_py, "read_slippi", panics)
    _plain, packed = pair(build_318())
    for _ in range(2):
        with pytest.raises(slp_guard.UnsafeReplay):
            slp_guard.read_slippi(packed)
    assert len(calls) == 1 and calls[0].endswith(".slp")
    assert cache_files(tmp_path) == []


# --- the library -------------------------------------------------------------

class _Job:
    id = "scan"

    def should_stop(self):
        return False

    def check_stop(self):
        pass

    def progress(self, *args, **kwargs):
        pass


@pytest.fixture
def library(tmp_path, monkeypatch):
    folder = tmp_path / "replays"
    monkeypatch.setattr(identity, "_slippi_replay_folders", lambda: [str(folder)])

    def scan():
        result = indexer._scan(_Job())
        conn = indexer.connect()
        try:
            return result, {os.path.basename(r["path"]): dict(r)
                            for r in conn.execute("SELECT * FROM games")}
        finally:
            conn.close()
    return SimpleNamespace(folder=folder, scan=scan)


def test_a_scan_indexes_both_kinds_and_leaves_the_folder_alone(library):
    data = match()
    (library.folder / "A.slp").write_bytes(data)
    (library.folder / "B.SLPZ").write_bytes(encode(data))
    (library.folder / "bad.slpz").write_bytes(encode(data)[:-9])
    result, rows = library.scan()
    assert (result["added"], result["failed"]) == (2, 1)
    own = {"id", "path", "mtime", "size"}
    a, b = ({k: v for k, v in rows[n].items() if k not in own} for n in ("A.slp", "B.SLPZ"))
    assert a == b and a["parse_ok"] == 1 and len(json.loads(a["players"])) == 2
    assert rows["bad.slpz"]["parse_ok"] == 0 and "truncated or corrupt" in rows["bad.slpz"]["parse_error"]
    assert sorted(p.name for p in library.folder.iterdir()) == ["A.slp", "B.SLPZ", "bad.slpz"]
    assert library.scan()[0]["updated"] == 0


def test_a_replay_compressed_in_place_stays_one_game_with_its_id(library):
    data = match()
    plain, packed = library.folder / "G.slp", library.folder / "G.slpz"
    plain.write_bytes(data)
    first = library.scan()[1]["G.slp"]
    conn = indexer.connect()
    vault_raw.ensure_raw_schema(conn)
    conn.execute("INSERT INTO vault_raw(game_id, content_hash, codec, bytes, pushed_at) "
                 "VALUES(?,?,?,?,?)", (first["id"], "h", vault_raw.RAW_CODEC, 1, "now"))
    conn.commit()
    conn.close()

    packed.write_bytes(encode(data))                    # the slpz tool, which keeps the .slp
    assert list(library.scan()[1]) == ["G.slp"]
    plain.unlink()                                      # ... or with --rm
    result, rows = library.scan()
    assert list(rows) == ["G.slpz"] and rows["G.slpz"]["id"] == first["id"]
    assert (result["added"], result["removed"]) == (0, 0)
    conn = indexer.connect()
    assert conn.execute("SELECT COUNT(*) FROM vault_raw").fetchone()[0] == 1    # not uploaded again
    conn.close()
    plain.write_bytes(data)                             # and unpacked again
    packed.unlink()
    rows = library.scan()[1]
    assert list(rows) == ["G.slp"] and rows["G.slp"]["id"] == first["id"]


def test_the_vault_sees_the_same_game(pair):
    plain, packed = pair(match())
    conn = indexer.connect()
    try:
        vault_sync.ensure_schema(conn)
        assert vault_sync.content_hash(conn, plain) == vault_sync.content_hash(conn, packed)
        with open(packed, "r+b") as f:
            f.truncate(900)
        with pytest.raises(OSError):                    # what its callers skip a file for
            vault_sync.content_hash(conn, packed)
    finally:
        conn.close()


# --- playing -----------------------------------------------------------------

def test_players_get_a_plain_slp_from_the_app_folder(pair, tmp_path):
    data = match()
    plain, packed = pair(data)
    assert slpz.playable(plain) == plain
    comm = playback._write_comm([{"path": p, "startFrame": -123, "endFrame": 9} for p in (plain, packed)])
    with open(comm, encoding="utf-8") as f:
        first, second = (entry["path"] for entry in json.load(f)["queue"])
    os.remove(comm)
    assert first == plain
    assert os.path.dirname(second) == str(tmp_path / "data" / "slpz_cache")
    with open(second, "rb") as f:
        assert f.read() == data
    seeked = tmp_path / "comm.json"
    seek.write_comm(str(seeked), packed, 60)
    assert json.loads(seeked.read_text())["replay"] == second           # the same file, not another
    assert len(cache_files(tmp_path)) == 1
    assert sorted(os.listdir(tmp_path / "replays")) == ["Game.slp", "Game_c.slpz"]


def test_open_with_the_system_player_gets_a_slp(pair, monkeypatch):
    from tracker.video import anim_fetch
    monkeypatch.setattr(anim_fetch, "ensure_anim_zips", lambda: None)
    from tracker.routes import nucleome, replays
    opened = []
    monkeypatch.setattr(nucleome, "NUCLEOME_ENABLED", True)
    monkeypatch.setattr(replays, "_validate_indexed_path", lambda conn, path: path)
    monkeypatch.setattr(replays.sys, "platform", "win32")
    monkeypatch.setattr(replays.os, "startfile", opened.append, raising=False)
    app = Flask(__name__)
    app.register_blueprint(nucleome.nucleome_bp)
    _plain, packed = pair(build_318())
    assert app.test_client().post("/api/nucleome/replays/watch", json={"path": packed}).status_code == 200
    assert opened == [slpz.playable(packed)] and opened[0].endswith(".slp")


def test_unpacked_files_go_after_a_day_unused(pair, tmp_path):
    _plain, packed = pair(build_318())
    first = slpz.playable(packed)
    used, stale = time.time() - slpz.KEEP_SECONDS * 0.75, time.time() - slpz.KEEP_SECONDS * 2
    os.utime(first, (used, used))
    slpz.prune()
    assert slpz.playable(packed) == first and time.time() - os.stat(first).st_mtime < 60
    os.utime(first, (stale, stale))
    slpz.prune()
    assert cache_files(tmp_path) == []


def test_watch_lite_is_sent_the_slp(pair, monkeypatch):
    from tracker.video import anim_fetch
    monkeypatch.setattr(anim_fetch, "ensure_anim_zips", lambda: None)
    from tracker.routes import nucleome
    from tracker.routes import lite  # noqa: F401 - registers the routes
    monkeypatch.setattr(nucleome, "NUCLEOME_ENABLED", True)
    data = match()
    plain, packed = pair(data)
    conn = indexer.connect()
    conn.executemany("INSERT INTO games(id,path,mtime,size,parse_ok) VALUES(?,?,0,0,1)", [(1, plain), (2, packed)])
    conn.executemany("INSERT INTO game_players(game_id,port,type) VALUES(?,?,0)", [(g, p) for g in (1, 2) for p in (1, 2)])
    conn.commit()
    conn.close()
    app = Flask(__name__)
    app.register_blueprint(nucleome.nucleome_bp)
    web = app.test_client()
    for route in ("slp", "conversions", "clip"):
        a, b = (web.get(f"/api/nucleome/lite/{route}/{g}") for g in (1, 2))
        assert (a.status_code, b.status_code) == (200, 200), route
        if route == "clip":
            a_bundle, b_bundle = (r.get_json()["bundle"] for r in (a, b))
            assert (a_bundle["meta"].pop("file"), b_bundle["meta"].pop("file")) == ("Game.slp", "Game_c.slpz")
            assert a_bundle == b_bundle
        else:
            assert a.data == b.data
        if route == "slp":
            assert b.data == data
        a.close(), b.close()
    with open(packed, "r+b") as f:
        f.truncate(900)
    assert web.get("/api/nucleome/lite/slp/2").status_code == 422
