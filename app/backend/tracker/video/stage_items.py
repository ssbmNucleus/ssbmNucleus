"""stage_items — projectiles/items + stage-state events from the raw .slp stream.

peppi_py's high-level API hands us fighter frames but (in the builds we ship)
no Item Update frames and none of the 3.18+ stage events, so Falco lasers,
needles, turnips, and Pokemon Stadium transformations were simply invisible in
Watch Lite. This module walks the raw UBJSON event block itself — the same
fixed-size-event walk slp_meta.read_final_stocks does — and pulls out:

  - Item Update (0x3B, slp >= 3.0.0 — present in every replay back to 2020):
    one "track" per contiguous life of a spawn id, with per-frame position,
    facing and state. Spawn ids are recycled by the game, so a frame gap or a
    type change under the same id starts a new track.
  - Fountain of Dreams platform heights (0x3F) and Pokemon Stadium
    transformations (0x41), both declared from slp 3.18.0 (2024+) — older
    files just yield empty lists.

Rollbacks: netplay replays record a frame again on each rollback, with that
frame's whole item block (Frame Start 0x3A .. Bookend). Only the LAST recording
of a frame is what happened, so the walk keeps every recording's block and
reads one per frame through game_trace.settled_rows, the shared reader the
fighter arrays use. Patching tracks in place (the old way: rewind a spawn id's
track to a re-emitted frame) kept items a rolled-back timeline spawned and the
final one did not, and tails of items that died earlier after the rollback:
phantom lasers in Watch Lite. Stage events settle the same way.

Everything here mirrors read_final_stocks' defensive stance: any malformed,
truncated, or still-being-written file returns empty structures, never raises.
"""
import struct

from ..store.game_trace import settled_rows
from ..store.slp_meta import (HEADER, MAX_SLP_BYTES, RAW_START, SlpParseError,
                              _parse_payload_sizes)

CMD_FRAME_START = 0x3A
CMD_ITEM_UPDATE = 0x3B
CMD_FOD_PLATFORM = 0x3F
CMD_STADIUM_TRANSFORM = 0x41

# Item Update payload offsets (relative to the byte AFTER the command byte;
# the SPEC.md table counts the command byte at 0x0, so these are spec - 1).
_ITEM_FRAME_OFF = 0x00      # int32  frame number
_ITEM_TYPE_OFF = 0x04       # uint16 item type id
_ITEM_STATE_OFF = 0x06      # uint8  item state
_ITEM_FACING_OFF = 0x07     # float  facing direction (-1/+1, NaN for some)
_ITEM_XPOS_OFF = 0x13       # float  x position
_ITEM_YPOS_OFF = 0x17       # float  y position
_ITEM_SPAWN_OFF = 0x21      # uint32 spawn id
_ITEM_OWNER_OFF = 0x29      # int8   owner port index, -1 = none (slp >= 3.6)
_ITEM_MIN_SIZE = _ITEM_SPAWN_OFF + 4   # enough for everything through spawn id

# Hard cap on distinct item tracks kept in memory. A pathological / corrupt
# file that "spawns" garbage every event must not balloon a library sync; a
# real game is a few hundred tracks at most (an 18k-event laser game is ~1.5k).
MAX_ITEM_TRACKS = 5000
# Item records held before settling (every recording of every frame). A long
# laser game is ~20k; this only bounds a garbage file's memory.
MAX_ITEM_EVENTS = 2_000_000


def _read_raw_block(path):
    """(data, sizes, first_event_off, raw_end) for the raw event block, or
    None on any structural problem. `data` is the file's bytes from offset 0
    through the end of the raw block — event offsets index into it directly."""
    import os
    try:
        size = os.path.getsize(path)
        if size > MAX_SLP_BYTES:
            return None
        with open(path, "rb") as f:
            head = f.read(4096)
            if not head.startswith(HEADER):
                return None
            raw_len = struct.unpack(
                ">i", head[len(HEADER):len(HEADER) + 4])[0]
            if raw_len <= 0:
                # Killed sessions leave the raw length 0; locate the metadata
                # footer from the tail instead (same recovery as parse_slp).
                f.seek(max(0, size - 65536))
                tail_chunk = f.read()
                idx = tail_chunk.rfind(b"U\x08metadata{")
                if idx < 0:
                    return None
                raw_len = (max(0, size - 65536) + idx) - RAW_START
                if raw_len <= 0:
                    return None
            sizes, first_off = _parse_payload_sizes(head)
            raw_end = min(RAW_START + raw_len, size)
            f.seek(0)
            data = f.read(raw_end)
    except (OSError, SlpParseError, struct.error, IndexError):
        return None
    if first_off >= len(data):
        return None
    return data, sizes, first_off, raw_end


def _scan(path, sizes=None, want_items=True, want_stage=True):
    """One pass over the raw event stream collecting item tracks and stage
    events. Returns (items, stage) — empty structures on any failure.

    `sizes` may be a pre-parsed {cmd: payload_size} table (callers that
    already walked the header can pass it); the file's own table is
    authoritative when None.

    Every recording of a frame is kept as a block (its Frame Start opens it;
    a file without Frame Starts, never a real one with items, blocks by runs
    of one frame id) and settled_rows picks the last block per frame, the
    one the game settled on. Tracks are then built frame by frame from
    those blocks only.
    """
    items = {}
    stage = {"fod": [], "stadium": []}
    blk = _read_raw_block(path)
    if blk is None:
        return items, stage
    data, file_sizes, pos, end = blk
    sizes = file_sizes if sizes is None else sizes

    item_size = sizes.get(CMD_ITEM_UPDATE)
    parse_items = (want_items and item_size is not None
                   and item_size >= _ITEM_MIN_SIZE)
    has_owner = parse_items and item_size >= _ITEM_OWNER_OFF + 1

    unpack_i32 = struct.Struct(">i").unpack_from
    unpack_u16 = struct.Struct(">H").unpack_from
    unpack_u32 = struct.Struct(">I").unpack_from
    unpack_f32 = struct.Struct(">f").unpack_from

    # blocks: [frame, item records, fod events, stadium events], one per
    # RECORDING of a frame, in stream order. A stage event outside its
    # frame's block (only in files without Frame Starts) is kept loose and
    # settled last-wins per frame, the old way.
    blocks = []
    cur = None
    n_events = 0
    loose = [[], []]

    def stage_list(frame, kind):
        return cur[kind] if cur is not None and cur[0] == frame else loose[kind - 2]

    def block(frame):
        nonlocal cur
        if cur is None or cur[0] != frame:
            cur = [frame, [], [], []]
            blocks.append(cur)
        return cur

    try:
        while pos < end:
            cmd = data[pos]
            sz = sizes.get(cmd)
            if not sz:
                break   # unknown (or empty) event = can't safely skip; keep what we have
            p = pos + 1
            if p + sz > end:
                break   # truncated final event
            if cmd == CMD_FRAME_START and sz >= 4:
                # a new recording of this frame, even one with no items: an
                # item the rollback removed must not survive in the old block
                cur = [unpack_i32(data, p)[0], [], [], []]
                blocks.append(cur)
            elif parse_items and cmd == CMD_ITEM_UPDATE:
                if n_events < MAX_ITEM_EVENTS:
                    n_events += 1
                    facing = unpack_f32(data, p + _ITEM_FACING_OFF)[0]
                    owner = -1
                    if has_owner:
                        owner = struct.unpack_from(">b", data, p + _ITEM_OWNER_OFF)[0]
                    block(unpack_i32(data, p + _ITEM_FRAME_OFF)[0])[1].append((
                        unpack_u32(data, p + _ITEM_SPAWN_OFF)[0],
                        unpack_u16(data, p + _ITEM_TYPE_OFF)[0],
                        owner,
                        round(unpack_f32(data, p + _ITEM_XPOS_OFF)[0], 1),
                        round(unpack_f32(data, p + _ITEM_YPOS_OFF)[0], 1),
                        1 if facing > 0 else (-1 if facing < 0 else 0),  # NaN -> 0
                        data[p + _ITEM_STATE_OFF]))
            elif want_stage and cmd == CMD_FOD_PLATFORM and sz >= 9:
                # payload: frame i32 @0, platform u8 @4 (0=right 1=left),
                # height f32 @5 (spec offsets minus the command byte)
                frame = unpack_i32(data, p)[0]
                stage_list(frame, 2).append((frame, data[p + 4],
                                             round(unpack_f32(data, p + 5)[0], 2)))
            elif want_stage and cmd == CMD_STADIUM_TRANSFORM and sz >= 8:
                # payload: frame i32 @0, transformation event u16 @4,
                # transformation id u16 @6
                frame = unpack_i32(data, p)[0]
                stage_list(frame, 3).append((frame, unpack_u16(data, p + 4)[0],
                                             unpack_u16(data, p + 6)[0]))
            pos += 1 + sz
    except (struct.error, IndexError):
        pass    # keep whatever parsed cleanly before the corruption

    fod, stadium = {}, {}
    for ev in loose[0]:
        fod[(ev[0], ev[1])] = ev
    for ev in loose[1]:
        stadium[ev[0]] = ev
    # stable: recordings of one frame keep their stream order, so the last
    # block of a frame is still its last recording
    blocks.sort(key=lambda b: b[0])
    ids = [b[0] for b in blocks]
    # live[spawn_id] = the open track for that spawn id. A track closes when
    # its id skips a frame or changes type: the id was recycled.
    live = {}
    n_tracks = 0
    for k, row in enumerate(settled_rows(ids)):
        frame, recs, fod_evs, std_evs = blocks[row]
        if frame != ids[0] + k:
            continue                     # a frame missing from the stream
        for spawn, typ, owner, x, y, d, st in recs:
            tr = live.get(spawn)
            if tr is not None and tr["start"] + len(tr["x"]) == frame + 1:
                continue                 # the same spawn id twice in one frame
            if tr is None or tr["type"] != typ or tr["start"] + len(tr["x"]) != frame:
                if n_tracks >= MAX_ITEM_TRACKS:
                    continue             # memory cap: ignore further new items
                tr = {"type": typ, "owner": owner, "start": frame,
                      "x": [], "y": [], "dir": [], "state": []}
                live[spawn] = tr
                items.setdefault(spawn, []).append(tr)
                n_tracks += 1
            tr["x"].append(x)
            tr["y"].append(y)
            tr["dir"].append(d)
            tr["state"].append(st)
        # last event per (frame, platform) / per frame, in frame order, so
        # consumers replay the lists as a simple monotone timeline
        for ev in fod_evs:
            fod[(ev[0], ev[1])] = ev
        for ev in std_evs:
            stadium[ev[0]] = ev
    stage["fod"] = sorted(fod.values())
    stage["stadium"] = sorted(stadium.values())
    return items, stage


def _flatten_items(items):
    """{spawn_id: [track, ...]} -> {spawn_id: track} for the single-life case,
    keeping the public contract of one dict entry per contiguous life. Recycled
    ids get synthetic keys "id#n" so no life is silently dropped."""
    out = {}
    for spawn, tracks in items.items():
        for n, tr in enumerate(tracks):
            out[spawn if n == 0 else f"{spawn}#{n}"] = tr
    return out


def read_items(path, sizes=None):
    """All item lives in a replay:

        {spawn_id: {"type": int, "owner": int (port index, -1 = none),
                    "start": first Slippi frame, "x": [...], "y": [...],
                    "dir": [...], "state": [...]}}

    x/y rounded to 1 decimal; arrays are per-frame from "start". Recycled
    spawn ids yield one entry per life (later lives keyed "id#n"). Returns {}
    for files with no items or on any parse problem — never raises."""
    items, _ = _scan(path, sizes=sizes, want_stage=False)
    return _flatten_items(items)


def read_stage_events(path):
    """Dynamic-stage events (slp >= 3.18, 2024+ replays; empty lists before):

        {"fod":     [(frame, platform, height), ...],   # platform 0=right 1=left
         "stadium": [(frame, transformation_event, transformation_id), ...]}

    Never raises; malformed files return the empty structure."""
    _, stage = _scan(path, want_items=False)
    return stage


def read_items_and_stage(path):
    """Both of the above from a single walk of the file — what the viz bundle
    exporter calls, since it always wants both."""
    items, stage = _scan(path)
    return _flatten_items(items), stage


if __name__ == "__main__":
    import json
    import sys
    items, stage = read_items_and_stage(sys.argv[1])
    print(f"{len(items)} item tracks")
    by_type = {}
    for tr in items.values():
        by_type.setdefault(tr["type"], []).append(len(tr["x"]))
    for t, lens in sorted(by_type.items()):
        print(f"  type {t:3d}: {len(lens)} tracks, avg life "
              f"{sum(lens) / len(lens):.0f} frames")
    print("fod events:", len(stage["fod"]),
          "stadium events:", len(stage["stadium"]))
    if stage["stadium"]:
        print(json.dumps(stage["stadium"][:10]))
