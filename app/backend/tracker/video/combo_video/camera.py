"""A clip's camera for its real render: the game's own view, reframed.

The playback Dolphin runs one more Gecko code while it records a clip that
sets a camera: a C2 hook at 0x8002A74C, the shared epilogue of Camera_8002A4AC
(the per-frame function that hands the camera to its CObj; r30 is the CObj
there). After the game has set its camera for the frame, the hook reads the
CObj's eye and interest and, on the clip's frames, replaces them with the
game's view moved by an eased offset: pan the point it looks at, orbit the
eye around it (yaw), scale the distance (zoom) and raise the eye (lift). The
game's own camera state is not written, so its next frame is its own again,
and the fighters do not depend on it (the HUD percentages of a reframed render
match the game camera's).

The hook keeps its own clock: frames it has run, pinned to the match's frame
counter (0x8046B6C4, 0 until GO) once that counts. Measured against the frame
dump of a real replay (2026-12-03): dump slot k is reframed exactly when the
clock is k + 2, before GO too. Slot k shows Slippi frame k - 121 (assemble.py),
so clock = Slippi frame + 123 and the hook reframes exactly the clip's cut.

Source: tools/combo_video/camera_hook.s (devkitPPC powerpc-eabi-as -mgekko
-mregnames, then objcopy -O binary). tests/backend/test_combo_video_camera.py
checks this copy against it when the assembler is installed.

Tracked presets (Follow, Close on me, Sweep, Finisher) are the other kind of
clip camera: a free camera planned from the fighters' real positions
(tracked.py) and played by a hook of its own (tracked_hook.py). A clip with a
tracked preset may also freeze on its last hit, which makes it FREEZE_FRAMES
longer. A Path camera flies through keyframes the user placed along the clip
(camera_path.py); its per-frame table plays on the tracked hook too. A clip
that sets no camera of its own uses the project's camera style
(``camera_style``: the game's camera unless the project picks a preset).
"""
import math
import struct

from . import camera_path

HOOK_ADDRESS = 0x8002A74C
CLOCK_OFFSET = 123          # hook clock = Slippi frame + this = dump slot + 2
GECKO_NAME = "$SSBM Nucleus: Combo Video camera"
_DATA = 0x14                # the parameter block inside the code

HOOK = bytes.fromhex("".join([
    "9421FF807C0802A690010084BF8100704800006D000000000000000000000000",
    "3F8000003F800000000000000000000000000000000000000000000000000000",
    "000000000000000040400000400000003F800000000000003E2AAAAB3C088888",
    "39500D013F0000003D2AAAAB3AB60B610000000043300000800000007FE802A6",
    "809F005C388400013CA0804780A5B6C42C050002418000083885007C909F005C",
    "807F00002C030000418201FC6C8480009081000C3C00433090010008C8210008",
    "C85F0060FC211028FC200818C05F0004C07F0008FC011000418001CCFC011800",
    "418101C4EC831028C0BF0040FC04280040810010EC211028EC21202448000008",
    "FC202890C05F0034C07F0038EC83107CECA10072ECC50132C05F000CC07F0010",
    "EC631028EC4311BAD0410014C05F0014C07F0018EC631028EC4311BAD0410018",
    "C05F001CC07F0020EC631028EC4311BAD041001CC05F0024C07F0028EC631028",
    "EC4311BAD0410020C05F002CC07F0030EC631028EC4311BAD04100247FC3F378",
    "388100303D808036618C86AC7D8903A64E8004217FC3F378388100403D808036",
    "618C87847D8903A64E800421C0210040C0410030EC211028C0610044C0810034",
    "EC632028C0A10048C0C10038ECA53028C0E10020ED0701F2C13F004CC15F0048",
    "ED29523CC15F0044ED295238C15F003CED29523AED2901F2C17F0058C19F0054",
    "ED6B623CC19F0050ED6B6238ED6B523AED850272ED8162F8EDA502F2EDA16A7A",
    "C0010014ED8C0032EC630032EDAD0032C0010024EC63002AC0210030C0010018",
    "EC21002AD0210030C0410034C001001CEC42002AD0410034C0810038ED81602A",
    "D1810040EC62182AD0610044EDA4682AD1A100487FC3F378388100303D808036",
    "618C87187D8903A64E8004217FC3F378388100403D808036618C87F07D8903A6",
    "4E800421BB810070800100847C0803A6382100808001003C",
]))

# key -> (default, lowest, highest); yaw in degrees here, radians in the code
LIMITS = {
    "zoom": (1.0, 0.3, 3.0),     # times the game camera's distance (below 1 is closer)
    "yaw": (0.0, -80.0, 80.0),   # degrees around the point the game looks at
    "pan_x": (0.0, -100.0, 100.0),
    "pan_y": (0.0, -100.0, 100.0),
    "lift": (0.0, -80.0, 80.0),  # raises the eye, in stage units
}
MODES = ("fixed", "move")
PATH = "path"               # keyframes a free camera flies through (camera_path.py)
# Free cameras planned from the fighters' positions (tracked.py).
TRACKED = ("follow", "close", "sweep", "finisher")
LABELS = {"game": "Game camera", "fixed": "Fixed framing", "move": "Move", PATH: "Path", "follow": "Follow",
          "close": "Close on me", "sweep": "Sweep", "finisher": "Finisher"}
FREEZE_FRAMES = 80          # a freeze on the last hit holds it this many more frames


def _framing(value):
    value = value if isinstance(value, dict) else {}
    out = {}
    for key, (default, low, high) in LIMITS.items():
        number = value.get(key, default)
        if type(number) not in (int, float) or not math.isfinite(number):
            number = default
        out[key] = round(min(high, max(low, float(number))), 4)
    return out


def camera_settings(value):
    """A clip's own camera as stored, or None when it sets none (it then uses
    the project's camera style; also anything that is not a camera):

    - ``{"mode": "game"}``: the game's own camera, whatever the project's style;
    - ``{"mode": "fixed"|"move", "start": framing, "end": framing}``: the game's
      view reframed (a fixed camera holds its start framing for the whole
      clip; one at the game's own framing is None, as before presets);
    - ``{"mode": <tracked preset>, "freeze": True?, "port": 1-4?}``: a tracked
      camera (tracked.py), freezing on the clip's last hit when asked, on
      ``port``'s fighter when given, else on the clip's own player;
    - ``{"mode": "path", "keyframes": [{frame, x, y, distance, yaw, pitch,
      fov}, ...]}``: a free camera flying through keyframes at replay frames
      (camera_path.py); one without a keyframe is None.
    """
    if not isinstance(value, dict):
        return None
    mode = value.get("mode")
    if mode == "game":
        return {"mode": "game"}
    if mode == PATH:
        keys = camera_path.keyframes(value.get("keyframes"))
        return {"mode": PATH, "keyframes": keys} if keys else None
    if mode in TRACKED:
        out = {"mode": mode}
        if value.get("freeze") is True:
            out["freeze"] = True
        port = value.get("port")
        if type(port) is int and 1 <= port <= 4:
            out["port"] = port
        return out
    if mode not in MODES:
        return None
    start = _framing(value.get("start"))
    end = _framing(value.get("end")) if mode == "move" else dict(start)
    if start == _framing(None) and end == start:
        return None                       # the game's camera after all
    return {"mode": mode, "start": start, "end": end}


def camera_style(value):
    """A project's camera style for clips without a camera of their own: a
    tracked preset, or "game" (the default: such clips render as before)."""
    return value if value in TRACKED else "game"


def effective(camera, style="game"):
    """The camera a clip renders with: its own, else the project's style (a
    preset without a freeze). None is the game's own camera."""
    own = camera_settings(camera)
    if own is None:
        style = camera_style(style)
        return {"mode": style} if style != "game" else None
    return None if own["mode"] == "game" else own


def is_tracked(settings):
    return isinstance(settings, dict) and settings.get("mode") in TRACKED


def is_path(settings):
    return isinstance(settings, dict) and settings.get("mode") == PATH


def freeze_frames(camera):
    """The frames a clip's own camera adds to it: its freeze on the last hit."""
    own = camera_settings(camera)
    return FREEZE_FRAMES if own and own.get("freeze") else 0


def ease(t):
    """The hook's easing (smoothstep), for anything that previews it."""
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def gecko_code(camera, start_frame, end_frame):
    """The hook as Gecko code lines, set to reframe Slippi frames
    start_frame..end_frame with this camera (camera_settings form)."""
    code = bytearray(HOOK)
    a, b = camera["start"], camera["end"]
    values = [start_frame + CLOCK_OFFSET, end_frame + CLOCK_OFFSET,
              a["zoom"], b["zoom"], a["pan_x"], b["pan_x"], a["pan_y"], b["pan_y"],
              math.radians(a["yaw"]), math.radians(b["yaw"]), a["lift"], b["lift"]]
    code[_DATA:_DATA + 4] = struct.pack(">I", 1)
    code[_DATA + 4:_DATA + 4 + 4 * len(values)] = struct.pack(f">{len(values)}f", *values)
    if len(code) % 8 == 0:
        code += bytes.fromhex("60000000")          # nop: the last word is the branch back
    code += bytes(4)
    lines = [f"C2{HOOK_ADDRESS & 0x1FFFFFF:06X} {len(code) // 8:08X}"]
    lines += [f"{code[i:i + 4].hex().upper()} {code[i + 4:i + 8].hex().upper()}"
              for i in range(0, len(code), 8)]
    return lines
