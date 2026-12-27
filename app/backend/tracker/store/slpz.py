"""Compressed replays: .slpz, the slpz tool's format (version 0, documented in
github.com/AlexanderHarrison/slpz), turned back into the .slp they came from.

A .slpz holds the .slp's payload table, Game Start and metadata as they are,
and every other event zstd compressed: how many, their commands in order, then
for each command (0..255) its payloads column by column (byte 0 of each, then
byte 1, ...). Unpacking gives the original .slp byte for byte, so everything
downstream (readers, combos, content hashes) sees the same replay. ``pack``
writes the format, for cloud uploads only (cloud/vault_raw.py).

Three ways in, all of which take a .slp too and hand it back untouched:

  open_slp   the bytes in memory, for the readers written in Python
  plain_file a .slp path for one use (peppi_py only takes a path), then gone
  playable   a .slp path that stays a day, for Dolphin and Nucleus Unlocked

The files go in slpz_cache beside the replay index, never beside the replay.
Anything damaged raises SlpParseError, like a damaged .slp. Nothing is
unpacked past MAX_SLP_BYTES, the size limit a .slp has: the declared size is
checked first, and zstd gets a buffer of exactly that size.
"""
import hashlib
import io
import os
import struct
import threading
import time
import uuid
from contextlib import contextmanager

from . import scan_pool
from .slp_meta import (CMD_EVENT_PAYLOADS, CMD_GAME_START, HEADER, MAX_EVENTS, MAX_SLP_BYTES,
                       RAW_START, SlpParseError, _parse_payload_sizes)

VERSION = 0
_FIELDS = struct.Struct(">6I")      # version, four section offsets, unpacked size
# zstd's level in pack(). On real replays 9 is 49% smaller than gzip-6 and
# the whole pack is no slower than gzip; 17 saves 3% more for five times the
# zstd time, 19 4% more for over twenty times.
PACK_LEVEL = 9
KEEP_SECONDS = 24 * 60 * 60
# One pass reads the same replay two or three times in a row (metadata, final
# state, stocks): the last one unpacked is kept, unless it is a giant.
_MEMO_MAX = 32 * 1024 * 1024
_memo = (None, None)
_lock = threading.Lock()


def is_slpz(path):
    return os.fspath(path).lower().endswith(".slpz")


def _head(data):
    """(.slp bytes up to the first compressed event, metadata, compressed
    events, their unpacked size), checked against the file and the limits."""
    if len(data) < _FIELDS.size:
        raise SlpParseError("file too small")
    version, sizes_at, start_at, meta_at, events_at, unpacked = _FIELDS.unpack_from(data)
    if version > VERSION or sizes_at != _FIELDS.size:
        raise SlpParseError("not a slpz file (bad header)")
    if not sizes_at < start_at < meta_at <= events_at <= len(data):
        raise SlpParseError("slpz sections run past the end of the file (truncated)")
    if data[sizes_at] != CMD_EVENT_PAYLOADS or data[start_at] != CMD_GAME_START:
        raise SlpParseError("not a slpz file (bad header)")
    if unpacked < 4 or unpacked + events_at > MAX_SLP_BYTES:
        raise SlpParseError("file too large for a replay" if unpacked >= 4 else "slpz holds no events")
    raw = data[sizes_at:meta_at]
    # the unpacked block leads with its 4-byte event count, which no .slp has
    head = HEADER + struct.pack(">i", len(raw) + unpacked - 4) + raw
    return head, data[meta_at:events_at], data[events_at:], unpacked


def _events(block, sizes):
    """The event stream a .slp has, from an unpacked block."""
    import numpy as np
    total = struct.unpack_from(">I", block)[0]
    if total > MAX_EVENTS:
        raise SlpParseError("too many events")
    if 4 + total > len(block):
        raise SlpParseError("slpz event list runs past its end")
    order = np.frombuffer(block, np.uint8, total, 4)
    columns = np.frombuffer(block, np.uint8, offset=4 + total)
    size_of = np.zeros(256, np.int64)
    for cmd, size in sizes.items():
        size_of[cmd] = size
    counts = np.bincount(order, minlength=256)
    if (counts[size_of == 0]).any():
        raise SlpParseError("slpz event with no payload size")
    if int((counts * size_of).sum()) != len(columns):
        raise SlpParseError("slpz events do not match their sizes")
    ends = np.cumsum(size_of[order] + 1)
    starts = ends - size_of[order] - 1
    out = np.empty(total + len(columns), np.uint8)
    out[starts] = order
    at = 0
    for cmd in np.flatnonzero(counts):
        count, size = int(counts[cmd]), int(size_of[cmd])
        payloads = columns[at:at + count * size].reshape(size, count)
        at += count * size
        to = starts[order == cmd] + 1
        # the shorter side is the Python loop, so no shape of file is slow
        if size <= count:
            for i in range(size):
                out[to + i] = payloads[i]
        else:
            for i, begin in enumerate(to):
                out[begin:begin + size] = payloads[:, i]
    return out.tobytes()


def unpack(data):
    """The .slp bytes of a .slpz file's bytes. Raises SlpParseError."""
    head, metadata, packed, unpacked = _head(data)
    try:
        sizes, _end = _parse_payload_sizes(head)
    except (IndexError, struct.error):
        raise SlpParseError("slpz payload table is cut off") from None
    # pyarrow comes with peppi_py. It unpacks into a buffer of the size given
    # and raises OSError when the data is damaged, longer or shorter.
    import pyarrow
    try:
        block = pyarrow.decompress(packed, decompressed_size=unpacked, codec="zstd", asbytes=True)
    except (OSError, MemoryError) as e:
        raise SlpParseError(f"slpz events do not decompress (truncated or corrupt): {e}") from None
    return head + _events(block, sizes) + metadata


def pack(slp):
    """A .slp's bytes as a .slpz, checked to unpack to the very same bytes.
    Raises SlpParseError for a file the format cannot hold, such as a
    recording that was cut off (its raw length is 0 or runs past the end)."""
    import numpy as np
    import pyarrow
    if not slp.startswith(HEADER) or len(slp) < RAW_START:
        raise SlpParseError("not a slp file (bad header)")
    try:
        end = RAW_START + struct.unpack_from(">i", slp, RAW_START - 4)[0]
        sizes, start_at = _parse_payload_sizes(slp)
        events_at = pos = start_at + 1 + sizes[CMD_GAME_START]
        if end > len(slp):
            raise SlpParseError("raw events run past the end of the file")
        order, starts = bytearray(), {}
        while pos < end:
            cmd = slp[pos]
            order.append(cmd)
            starts.setdefault(cmd, []).append(pos + 1)
            pos += 1 + sizes[cmd]
    except (IndexError, KeyError, struct.error):
        raise SlpParseError("events do not match their payload sizes") from None
    if pos != end:
        raise SlpParseError("events do not match their payload sizes")
    data = np.frombuffer(slp, np.uint8)
    block = [struct.pack(">I", len(order)), bytes(order)]
    for cmd in sorted(starts):
        at = np.array(starts[cmd])
        block += [data[at + i].tobytes() for i in range(sizes[cmd])]
    block = b"".join(block)
    head = slp[RAW_START:events_at] + slp[end:]
    packed = pyarrow.Codec("zstd", compression_level=PACK_LEVEL).compress(block, asbytes=True)
    meta_at = _FIELDS.size + events_at - RAW_START
    out = _FIELDS.pack(VERSION, _FIELDS.size, _FIELDS.size + start_at - RAW_START,
                       meta_at, _FIELDS.size + len(head), len(block)) + head + packed
    if unpack(out) != slp:
        raise SlpParseError("replay does not survive slpz")
    return out


def _slp_bytes(path):
    global _memo
    key = scan_pool.file_key(path)
    with _lock:
        if key is not None and _memo[0] == key:
            return _memo[1]
    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_size > MAX_SLP_BYTES:
            raise SlpParseError("file too large for a replay")
        data = unpack(f.read())
    with _lock:
        _memo = (key, data) if len(data) <= _MEMO_MAX else (None, None)
    return data


def open_slp(path, head_only=False):
    """A replay's .slp bytes as a binary file. ``head_only`` skips the events
    of a .slpz: enough for Game Start, which it does not compress."""
    if not is_slpz(path):
        return open(path, "rb")
    if head_only:
        with open(path, "rb") as f:
            # the sections before the metadata: a table (256 B at most) and Game Start (64 KB)
            start = f.read(1 << 17)
            size = os.fstat(f.fileno()).st_size
        cut = len(start) < size and _FIELDS.unpack_from(start)[4] > len(start)
        if not cut:             # else an outsized footer: read it all
            return io.BytesIO(_head(start)[0])
    return io.BytesIO(_slp_bytes(path))


# --- .slp files for readers that take only a path --------------------------

def _folder():
    folder = scan_pool.quarantine_path().with_name("slpz_cache")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def prune():
    """Remove unpacked replays nothing has asked for in KEEP_SECONDS (and what
    a killed worker left). One still open in a player stays (Windows)."""
    folder = scan_pool.quarantine_path().with_name("slpz_cache")
    old = time.time() - KEEP_SECONDS
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        try:
            if entry.stat().st_mtime < old:
                os.remove(entry.path)
        except OSError:
            pass


def _write(path):
    target = _folder() / f"{uuid.uuid4().hex}.tmp.slp"
    try:
        target.write_bytes(_slp_bytes(path))
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


@contextmanager
def plain_file(path):
    """A .slp path to parse `path` from, removed afterwards if it was made."""
    if not is_slpz(path):
        yield path
        return
    target = _write(path)
    try:
        yield str(target)
    finally:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass                    # prune() gets it


def playable(path):
    """The path of a .slp a player can open. Raises SlpParseError or OSError
    when `path` is a .slpz that cannot be unpacked."""
    if not is_slpz(path):
        return path
    prune()
    st = os.stat(path)
    key = f"{os.path.normcase(os.path.abspath(path))}|{st.st_size}|{st.st_mtime_ns}"
    target = _folder() / f"{hashlib.sha256(key.encode('utf-8', 'surrogatepass')).hexdigest()[:32]}.slp"
    try:
        # used again: keep it another day (seldom, so its web cache tag holds)
        if time.time() - target.stat().st_mtime > KEEP_SECONDS / 2:
            os.utime(target)
        return str(target)
    except FileNotFoundError:
        pass
    made = _write(path)
    try:
        os.replace(made, target)
    except OSError:
        made.unlink(missing_ok=True)
        if not target.is_file():    # else another request made it, and it is open
            raise
    return str(target)
