"""Decode HSD animation tracks from a DAT file."""

import struct


def _read_packed(buf, p):
    """7-bit little-endian varint."""
    result = shift = 0
    while shift <= 28:
        b = buf[p]
        p += 1
        result |= (b & 0x7F) << shift
        shift += 7
        if not (b & 0x80):
            return result, p
    raise ValueError("FOBJ packed value exceeds five bytes")


def _parse_val(buf, p, flag):
    """One key value: format in the flag's top 3 bits, 1/2^shift scale below."""
    fmt, scale = flag & 0xE0, float(1 << (flag & 0x1F))
    if fmt == 0x00:
        return struct.unpack_from('<f', buf, p)[0], p + 4
    if fmt == 0x20:
        return struct.unpack_from('<h', buf, p)[0] / scale, p + 2
    if fmt == 0x40:
        return struct.unpack_from('<H', buf, p)[0] / scale, p + 2
    if fmt == 0x60:
        return struct.unpack_from('<b', buf, p)[0] / scale, p + 1
    if fmt == 0x80:
        return buf[p] / scale, p + 1
    raise ValueError(f"unknown FOBJ value format 0x{fmt:02X}")


def decode_fobj(dat, off):
    """FOBJDesc at data offset `off` -> (track_type, [key dicts]).
    Track type is at +0x0C, value/tangent flags at +0x0D/+0x0E (HSD_FOBJDesc)."""
    ttype = dat.raw[0x20 + off + 0x0C]
    vflag = dat.raw[0x20 + off + 0x0D]
    tflag = dat.raw[0x20 + off + 0x0E]
    length = dat.u32(off + 4)
    buf_off = dat.ptr(off + 0x10)
    if ttype == 40 or buf_off is None:      # HSD_A_J_PTCL: opaque particle ref
        return ttype, []
    buf = dat.raw[0x20 + buf_off: 0x20 + buf_off + length]
    keys = []
    clock = 0.0
    p = 0
    while p < len(buf):
        typ, p = _read_packed(buf, p)
        interp = typ & 0x0F                 # GXInterpolationType
        n = (typ >> 4) + 1
        if interp == 0:
            break
        if interp > 6 or n > len(buf) - p:
            raise ValueError("invalid FOBJ key group")
        for _ in range(n):
            val = tan = 0.0
            t = 0
            if interp in (1, 2, 3):         # CON / LIN / SPL0
                val, p = _parse_val(buf, p, vflag)
                t, p = _read_packed(buf, p)
            elif interp == 4:               # SPL
                val, p = _parse_val(buf, p, vflag)
                tan, p = _parse_val(buf, p, tflag)
                t, p = _read_packed(buf, p)
            elif interp == 5:               # SLP
                tan, p = _parse_val(buf, p, tflag)
            elif interp == 6:               # KEY
                val, p = _parse_val(buf, p, vflag)
            keys.append({"frame": clock, "value": val, "tan": tan,
                         "interp": interp})
            clock += t
    return ttype, keys
