"""A .slpz writer for tests, from the format's own description
(github.com/AlexanderHarrison/slpz, Readme.md, version 0). The app only reads
the format, so nothing here ships."""
import struct

import pyarrow

HEADER_SIZE = 24


def wrap(table, start, metadata, block, unpacked=None, version=0, level=3):
    """The five sections as a file. `block` is the unpacked event block."""
    at = [HEADER_SIZE]
    for section in (table, start, metadata):
        at.append(at[-1] + len(section))
    packed = pyarrow.Codec("zstd", compression_level=level).compress(block, asbytes=True)
    return (struct.pack(">6I", version, *at, len(block) if unpacked is None else unpacked)
            + table + start + metadata + packed)


def split(slp):
    """(payload table, Game Start, other events, metadata, {command: size})."""
    end = 15 + struct.unpack(">I", slp[11:15])[0]
    table = slp[15:16 + slp[16]]
    sizes = {table[i]: struct.unpack(">H", table[i + 1:i + 3])[0] for i in range(2, len(table), 3)}
    start_at = 15 + len(table)
    events_at = start_at + 1 + sizes[0x36]
    return table, slp[start_at:events_at], slp[events_at:end], slp[end:], sizes


def columns(events, sizes):
    """The event block: count, commands in order, then per command its
    payloads turned on their side."""
    order, payloads, at = bytearray(), {}, 0
    while at < len(events):
        command = events[at]
        order.append(command)
        payloads.setdefault(command, []).append(events[at + 1:at + 1 + sizes[command]])
        at += 1 + sizes[command]
    turned = b"".join(bytes(column) for command in sorted(payloads)
                      for column in zip(*payloads[command]))
    return struct.pack(">I", len(order)) + bytes(order) + turned


def encode(slp, **kwargs):
    table, start, events, metadata, sizes = split(slp)
    return wrap(table, start, metadata, columns(events, sizes), **kwargs)
