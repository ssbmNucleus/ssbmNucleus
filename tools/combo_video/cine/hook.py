"""The cinematic camera hook, as a Gecko code around a per-frame table.

Source: cine_hook.s (devkitPPC: powerpc-eabi-as -mgekko -mregnames
--defsym TABLE_BYTES=0, objcopy -O binary). A C2 hook at 0x8002A74C, the
epilogue of Camera_8002A4AC. That function runs in the camera's render
callback (fn_800301D0), every rendered frame, also while game logic is frozen;
r30 holds the camera's CObj there.

Per dump slot in [first_slot, first_slot + len(entries)) the table gives:
  flags   bit0 set eye, interest, fov and roll on the CObj (absolute)
          bit1 hold game logic on the next frame (the retail debug freeze bit,
               0x80479D68 bit 0): the scene stays on this frame
          bit2 roll only (puts the roll back after a rolled section)
  eye xyz, interest xyz, fov (degrees), roll (radians)

The hook never writes the game's camera state, so the replay stays in sync.
Its clock counts rendered frames, latched once to the match frame counter
(0x8046B6C4 == 2 -> 126), so dump slot = clock - 2 also after freezes. Both
were measured on real replays in the Slippi playback Dolphin (2026-12-03/04):
a freeze flagged on slots s..s+N-1 holds the frame of slot s on slots s..s+N
and moves on by one frame at slot s+N+1; a 33 KB table loaded fine.

While the game is held, Dolphin does not put every render in the dump: the
held frame stays right, but some held slots repeat the image before (an empty
AVI slot) and a held render can land one slot late. Which slots depends on
the emulated per-frame render cost (HUD, widescreen), not on the host: single
core gives the same slots at 1x, 2x and 3x. Measured on 371-frame bullet-time
shots (2026-12-04): HUD on, 4:3: the release slot of each hold run repeats
(21 of 190 held frames); HUD off, 4:3: none; HUD off, 16:9: 59. The render's
sidecar lists the repeated frames; the camera simply skips one step there.

Known (2026-12-04): Fountain of Dreams renders the camera twice a frame (its
water), so this clock runs at twice the speed there and a shot plays about a
thousand frames early. The app's hook (tracker/video/combo_video/tracked_hook.py,
tools/combo_video/tracked_hook.s) counts by the match frame counter instead.
"""
import struct

HOOK_ADDRESS = 0x8002A74C
ENTRY_BYTES = 36
MAX_TABLE_BYTES = 30 * 1024        # measured fine up to 32 KB of code

_PREFIX = bytes.fromhex("9421FFC07C0802A690010044BF810030")      # up to the bl over the data
_SUFFIX = bytes.fromhex("".join([
    "7FE802A6809F00003884000180DF00042C060000408200203CA0804780A5B6C4",
    "2C050002408200103880007E38C0000190DF0004909F00003884FFFE80BF0008",
    "7C8520502C040000418000D880BF000C7C042800408000CC1C84002438840014",
    "7FBF2214839D00003CA0804888C59D68738000024182001860C6000198C59D68",
    "38000001901F001048000020801F00102C0000004182001454C6063C98C59D68",
    "38000000901F001073800001418200507FC3F378389D00103D808036618C8718",
    "7D8903A64E8004217FC3F378389D00043D808036618C87F07D8903A64E800421",
    "7FC3F378C03D001C3D808036618C9BEC7D8903A64E8004214800000C73800004",
    "418200447FC3F378C03D00203D808036618C99C07D8903A64E80042148000028",
    "801F00102C0000004182001C3CA0804888C59D6854C6063C98C59D6838000000",
    "901F0010BB810030800100447C0803A6382100408001003C",
]))

SET_CAMERA, HOLD, ROLL_ONLY = 1, 2, 4
# Dump slot = Slippi frame + 122 before any hold. Measured 2026-12-04 on a
# replay with a one-frame warp (x -60 at post-frame 76, 0 at 77) and the first
# frame of a special: slot 199 already shows frame 77, while the camera table
# entry for slot 200 lands on slot 200. The first slot is frame -122, not -123.
SLOT_OFFSET = 122


def hook_bytes(first_slot, entries):
    """The hook with its table. ``entries``: (flags, eye, interest, fov, roll)."""
    table = b"".join(struct.pack(">I8f", flags, *eye, *interest, fov, roll)
                     for flags, eye, interest, fov, roll in entries)
    if len(table) > MAX_TABLE_BYTES:
        raise ValueError(f"camera table too large ({len(table)} bytes): split the shots")
    bl = 0x48000001 | ((0x18 + len(table)) & 0x03FFFFFC)
    header = struct.pack(">5I", 0, 0, first_slot & 0xFFFFFFFF, len(entries), 0)
    return _PREFIX + struct.pack(">I", bl) + header + table + _SUFFIX


def gecko_lines(first_slot, entries):
    code = hook_bytes(first_slot, entries)
    if len(code) % 8 == 0:
        code += bytes.fromhex("60000000")          # nop: the last word is the branch back
    code += bytes(4)
    lines = [f"C2{HOOK_ADDRESS & 0x1FFFFFF:06X} {len(code) // 8:08X}"]
    lines += [f"{code[i:i + 4].hex().upper()} {code[i + 4:i + 8].hex().upper()}"
              for i in range(0, len(code), 8)]
    return lines
