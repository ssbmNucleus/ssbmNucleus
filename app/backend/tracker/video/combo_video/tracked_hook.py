"""The tracked camera's hook: a Gecko code that plays a camera table.

Source: tools/combo_video/tracked_hook.s (devkitPPC: powerpc-eabi-as -mgekko
-mregnames --defsym TABLE_BYTES=0, then objcopy -O binary);
tests/backend/test_combo_video_tracked.py checks this copy against it when
the assembler is installed. A C2 hook at 0x8002A74C, the epilogue of
Camera_8002A4AC, which runs in the camera's render callback every rendered
frame, also while game logic is held; r30 is the camera's CObj there.

For each dump slot in [first_slot, first_slot + count) it sets the CObj's eye,
interest and fov to the table, a step every ``stride`` slots, interpolated
linearly between steps, and on the slots in [hold_from, hold_to) of the clip
it sets the retail debug freeze bit (0x80479D68 bit 0): the game holds the
frame it shows on the next frame while the camera keeps moving. Game camera
state is never written, so the replay stays in sync.

The slot it renders is the match frame counter (0x8046B6C4) + 122 + the
frames held so far: a camera set at counter f lands in slot f + 122 (measured
with both earlier hooks). The dump showed Slippi frame k - 121 in slot k
then (assemble.py; the dump's own slots drift from the game's frames,
assemble.dump_slot, but this clock counts game frames), so the counter is
the Slippi frame - 1 and a clip's first slot is its first frame + SLOT_OFFSET. A stage may render the
camera more than once a frame: Fountain of Dreams twice (its water), measured
2026-12-04 when the first version of this hook, which counted calls as
frames like the tools/combo_video/cine hook it comes from, played a clip's
table at twice the speed 1100 frames early. So the hook counts its calls per
logic frame (k, from the frame before) and a held frame is k calls. Before GO
the counter stands still and the slot is calls - 2 (one call a frame there).
Measured with the cine hook in the Slippi playback Dolphin (2026-12-03/04): a
hold flagged on slots s..s+N-1 shows the frame of slot s on slots s..s+N and
moves on at slot s+N+1; a 33 KB table loaded fine.
"""
import struct

HOOK_ADDRESS = 0x8002A74C
GECKO_NAME = "$SSBM Nucleus: Combo Video tracked camera"
SLOT_OFFSET = 121                   # dump slot = Slippi frame + this, before any hold (assemble.py)
STEP_BYTES = 28                     # eye xyz, interest xyz, fov
MAX_TABLE_BYTES = 30 * 1024         # measured fine up to 33 KB of code
MAX_STEPS = MAX_TABLE_BYTES // STEP_BYTES

_PREFIX = bytes.fromhex("9421FFA07C0802A690010064BF410048")      # up to the bl over the data
_SUFFIX = bytes.fromhex("".join([
    "7FE802A6809F000038840001909F00003CA0804780A5B6C42C0500014080000C",
    "3884FFFE4800008480DF000480FF00287C05300041820050811F00342C080000",
    "41820028813F002C3907FFFF7D084BD6813F00307D294214913F003039000000",
    "911F0034480000182C060001418000102C0700014180000890FF002C90BF0004",
    "38E0000038E7000190FF002838E7FFFF813F002C7CE74BD63885007A813F0030",
    "7C844A147C843A1480BF00087C8520502C0400004180013080BF000C7C042800",
    "408001243CA0804888C59D6880FF00187C0438004180002880FF001C7C043800",
    "4080001C60C6000198C59D6838000001901F0010901F003448000020801F0010",
    "2C0000004182001454C6063C98C59D6838000000901F001080FF00147D043BD6",
    "7D2839D67D2920503C0043306D298000900100089121000C6CE7800090010010",
    "90E10014C8210008C8410010C87F0020FC211828FC421828FC211024FC200818",
    "1D08001C390800387D5F421439610018392000077D2903A6C04A0000C06A001C",
    "EC631028EC43107AD04B0000394A0004396B00044200FFE47FC3F37838810024",
    "3D808036618C87187D8903A64E8004217FC3F378388100183D808036618C87F0",
    "7D8903A64E8004217FC3F378C02100303D808036618C9BEC7D8903A64E800421",
    "48000028801F00102C0000004182001C3CA0804888C59D6854C6063C98C59D68",
    "38000000901F0010BB410048800100647C0803A6382100608001003C",
]))
_MAGIC = struct.pack(">2I", 0x43300000, 0x80000000)
_HEADER = 0x38                      # the data block before the table


def stride_for(count):
    """The fewest slots per table step that fit ``count`` slots in the table
    (one step more than the slots it covers, for the last interpolation)."""
    stride = 1
    while (count - 1) // stride + 2 > MAX_STEPS:
        stride += 1
    return stride


def table(cameras, stride):
    """Steps every ``stride`` slots from per-slot cameras (eye, interest, fov),
    plus the step the last slot interpolates towards."""
    count = len(cameras)
    steps = [cameras[min(i, count - 1)] for i in range(0, count, stride)]
    steps.append(cameras[min(len(steps) * stride, count - 1)])
    return steps


def hook_bytes(first_slot, cameras, hold=(0, 0)):
    """The hook with its data block and table. ``cameras``: one
    (eye, interest, fov) per output slot; ``hold``: slot indexes [from, to)."""
    if not cameras:
        raise ValueError("a tracked camera needs at least one frame")
    stride = stride_for(len(cameras))
    steps = table(cameras, stride)
    body = b"".join(struct.pack(">7f", *eye, *interest, fov) for eye, interest, fov in steps)
    header = (struct.pack(">8I", 0, 0, first_slot & 0xFFFFFFFF, len(cameras), 0, stride,
                          int(hold[0]), int(hold[1])) + _MAGIC
              + struct.pack(">4I", 0, 1, 0, 0))     # calls this frame, calls a frame, held, held now
    bl = 0x48000001 | ((4 + _HEADER + len(body)) & 0x03FFFFFC)
    return _PREFIX + struct.pack(">I", bl) + header + body + _SUFFIX


def gecko_lines(first_slot, cameras, hold=(0, 0)):
    """The hook as Gecko code lines (a C2 insert)."""
    code = hook_bytes(first_slot, cameras, hold)
    if len(code) % 8 == 0:
        code += bytes.fromhex("60000000")          # nop: the last word is the branch back
    code += bytes(4)
    lines = [f"C2{HOOK_ADDRESS & 0x1FFFFFF:06X} {len(code) // 8:08X}"]
    lines += [f"{code[i:i + 4].hex().upper()} {code[i + 4:i + 8].hex().upper()}"
              for i in range(0, len(code), 8)]
    return lines
