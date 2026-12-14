"""One hidden, muted, isolated Slippi playback Dolphin that records a replay.

The kit is a private copy of the Slippi Launcher's playback Dolphin (binaries
and Sys only, never its User folder) with a User folder of its own
(portable.txt), so a render never reads or changes the owner's Dolphin
settings, Slippi files or GameSettings.

Recording: queue playback from the match start, frame dump on, unthrottled,
single core (dual core lets GPU speed move frames between dump slots: at 3x
the empty slots changed; single core gave the same slots at 1x, 2x and 3x),
VSync off, dump at internal resolution, then count the AVI's slots as Dolphin
writes them (slot k = dump frame k, empty slots included) and stop once the
last needed slot is in the file.

Dolphin runs on a desktop of its own (CreateDesktop), so none of its windows
is ever on the user's screen; it renders and dumps there normally. A watcher
on the user's desktop hides and records any window of its process anyway.
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "app/backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from tracker.video.combo_video.avi import DumpSlots  # noqa: E402

PLAYBACK_DIR = Path(os.environ.get("APPDATA", "")) / "Slippi Launcher" / "playback"
EXE = "Slippi Dolphin.exe"
FIRST_FRAME = -123
MARGIN_SLOTS = 20
BOOT_TIMEOUT_S = 90
STALL_TIMEOUT_S = 60

# Slippi's own optional codes (shipped off in the playback Sys GameSettings).
HIDE_HUD = "$Optional: Hide HUD"                    # timer, percents, stocks
WIDESCREEN = "$Optional: Widescreen 16:9"           # needs AspectRatio = 1
NO_MUSIC = "$Optional: Game Music OFF"
NO_SHAKE = "$Optional: Disable Screen Shake"
SHOW_NAMES = "$Optional: Show Player Names"         # shipped on; off hides name tags
CINE_CODE = "$Nucleus Cine Camera"
# The match HUD camera (made at 0x802F3970.., ifAll) draws GX links 8, 10 and
# 11: percents, stocks, timer, the P1 tags, the off-screen magnifier bubbles,
# GO/GAME. `li r0, 0xD00` -> `li r0, 0` gives it no links, so it draws none of
# them. Rendering only: game logic never reads a link mask.
NO_HUD_CAMERA = ("$Nucleus Hide All HUD", ["042F39AC 38000000", "042FD564 38000000"])
GAME_IDS = ("GALE01r2", "GALE01")
# Ishiiruka EFBScale: 2 = native, 4 = 2x, 6 = 3x
EFB_SCALE = {1: "2", 2: "4", 3: "6"}


class Kit:
    """A private playback Dolphin under ``root``."""

    def __init__(self, root, source=PLAYBACK_DIR):
        self.root = Path(root).resolve()
        self.source = Path(source)
        self.exe = self.root / EXE
        self.user = self.root / "User"

    def ensure(self):
        if not self.exe.exists():
            if not (self.source / EXE).exists():
                raise RuntimeError(f"no playback Dolphin at {self.source}")
            self.root.mkdir(parents=True, exist_ok=True)
            for item in self.source.iterdir():
                if item.name == "User":
                    continue                       # never the owner's settings
                if item.is_dir():
                    shutil.copytree(item, self.root / item.name, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, self.root / item.name)
        (self.root / "portable.txt").touch()
        (self.user / "Config").mkdir(parents=True, exist_ok=True)
        return self

    # ------------------------------------------------------------ settings
    def configure(self, *, scale=1, widescreen=False, audio=False, codec="ffv1",
                  bitrate_kbps=40000, dual_core=False, overclock=1.0):
        set_ini(self.user / "Config" / "Dolphin.ini", {
            ("Core", "EmulationSpeed"): "0.0",
            ("Core", "OverclockEnable"): "True" if overclock != 1.0 else "False",
            ("Core", "Overclock"): f"{float(overclock):.8f}",
            ("Core", "CPUThread"): "True" if dual_core else "False",
            ("Core", "SlippiSaveReplays"): "False",
            ("Core", "SlippiJukeboxEnabled"): "False",
            ("Movie", "DumpFrames"): "True",
            ("Movie", "DumpFramesSilent"): "True",
            ("DSP", "DumpAudio"): "True" if audio else "False",
            ("DSP", "DumpAudioSilent"): "True",
            ("DSP", "Volume"): "0",
            ("Display", "RenderToMain"): "False",
            ("Display", "Fullscreen"): "False",
            ("Display", "RenderWindowAutoSize"): "False",
            ("Interface", "ConfirmStop"): "False",
            ("Interface", "UsePanicHandlers"): "False",
            ("Interface", "OnScreenDisplayMessages"): "False",
            ("Analytics", "Enabled"): "False",
            ("Analytics", "PermissionAsked"): "True",
        })
        set_ini(self.user / "Config" / "GFX.ini", {
            ("Settings", "EFBScale"): EFB_SCALE[int(scale)],
            ("Settings", "InternalResolutionFrameDumps"): "True",
            ("Settings", "AspectRatio"): "1" if widescreen else "2",
            ("Settings", "UseFFV1"): "True" if codec == "ffv1" else "False",
            ("Settings", "BitrateKbps"): str(int(bitrate_kbps)),
            ("Settings", "ShowFPS"): "False",
            ("Hardware", "VSync"): "False",
        })

    def write_codes(self, cine_lines, *, hud=True, names=True, widescreen=False, music=True,
                    shake=True):
        gs = self.user / "GameSettings"
        gs.mkdir(parents=True, exist_ok=True)
        enabled = [WIDESCREEN] * widescreen + [NO_MUSIC] * (not music) \
            + [HIDE_HUD] * (not hud) + [NO_SHAKE] * (not shake)
        disabled = [SHOW_NAMES] if not (names and hud) else []
        own = {}
        if cine_lines:
            own[CINE_CODE] = cine_lines
        if not hud:
            own[NO_HUD_CAMERA[0]] = NO_HUD_CAMERA[1]
        enabled += list(own)
        gecko = ""
        if own:
            gecko = "[Gecko]\n" + "".join(name + "\n" + "".join(l + "\n" for l in code)
                                          for name, code in own.items()) + "\n"
        text = (gecko + "[Gecko_Enabled]\n" + "".join(c + "\n" for c in enabled) + "\n"
                "[Gecko_Disabled]\n" + "".join(c + "\n" for c in disabled))
        for gid in GAME_IDS:
            (gs / f"{gid}.ini").write_text(text, encoding="utf-8")

    def dump_dir(self):
        return self.user / "Dump"

    def clear_dumps(self):
        for sub, pattern in (("Frames", "framedump*.avi"), ("Audio", "*.wav")):
            for f in (self.dump_dir() / sub).glob(pattern):
                f.unlink()


def set_ini(path, updates):
    """Set ``{(section, key): value}`` in an INI file, keeping everything else."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
    todo = dict(updates)
    out, section = [], None

    def flush(sec):
        for (s, k), v in list(todo.items()):
            if s == sec:
                out.append(f"{k} = {v}")
                del todo[(s, k)]

    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            flush(section)
            section = s[1:-1]
            out.append(line)
            continue
        if "=" in s and (section, s.split("=", 1)[0].strip()) in todo:
            key = s.split("=", 1)[0].strip()
            out.append(f"{key} = {todo.pop((section, key))}")
            continue
        out.append(line)
    flush(section)
    for sec in dict.fromkeys(s for s, _k in todo):
        out.append(f"[{sec}]")
        flush(sec)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- hiding
_user32 = ctypes.windll.user32 if os.name == "nt" else None
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM) if _user32 else None


class WindowGuard:
    """Hides every window of one process as soon as it is visible and keeps
    a record of each catch (time, window rect), for the render's sidecar."""

    def __init__(self, pid):
        self.pid = pid
        self.caught = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        if _user32:
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)
        return False

    def _run(self):
        def each(hwnd, _):
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == self.pid and _user32.IsWindowVisible(hwnd):
                rect = wintypes.RECT()
                _user32.GetWindowRect(hwnd, ctypes.byref(rect))
                _user32.ShowWindow(hwnd, 0)
                self.caught.append({"t": round(time.time(), 3),
                                    "rect": [rect.left, rect.top, rect.right, rect.bottom]})
            return True
        callback = _ENUM(each)
        while not self._stop.is_set():
            _user32.EnumWindows(callback, 0)
            time.sleep(0.002)

    def visible_now(self):
        """Windows of the process that are visible right now (should be none)."""
        if not _user32:
            return 0
        seen = []

        def each(hwnd, _):
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == self.pid and _user32.IsWindowVisible(hwnd):
                seen.append(hwnd)
            return True
        _user32.EnumWindows(_ENUM(each), 0)
        return len(seen)


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD), ("dwXSize", wintypes.DWORD),
                ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE)]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


class HiddenDesktopProcess:
    """A process started on a desktop of its own (CreateDesktop): its windows
    exist and render, but never on the user's screen, not even for a frame."""
    GENERIC_ALL = 0x10000000

    def __init__(self, args, cwd):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.CreateDesktopW.restype = wintypes.HANDLE
        self._k32, self._u32 = k32, u32
        self.desktop_name = f"nucleus-cine-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.desktop = u32.CreateDesktopW(self.desktop_name, None, None, 0, self.GENERIC_ALL, None)
        if not self.desktop:
            raise OSError(ctypes.get_last_error(), "CreateDesktop failed")
        si = _STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        si.lpDesktop = self.desktop_name
        si.dwFlags = 1                                  # STARTF_USESHOWWINDOW
        si.wShowWindow = 0                              # SW_HIDE
        pi = _PROCESS_INFORMATION()
        cmd = subprocess.list2cmdline([str(a) for a in args])
        k32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p,
                                       ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
                                       ctypes.c_void_p, wintypes.LPCWSTR,
                                       ctypes.POINTER(_STARTUPINFOW),
                                       ctypes.POINTER(_PROCESS_INFORMATION)]
        ok = k32.CreateProcessW(str(args[0]), ctypes.create_unicode_buffer(cmd), None, None,
                                False, 0x08000000, None, str(cwd), ctypes.byref(si),
                                ctypes.byref(pi))           # CREATE_NO_WINDOW
        if not ok:
            err = ctypes.get_last_error()
            u32.CloseDesktop(self.desktop)
            raise OSError(err, "CreateProcess failed")
        k32.CloseHandle(pi.hThread)
        self._handle = pi.hProcess
        self.pid = pi.dwProcessId
        self.returncode = None

    def poll(self):
        if self.returncode is None:
            code = wintypes.DWORD()
            self._k32.GetExitCodeProcess(self._handle, ctypes.byref(code))
            if code.value != 259:                       # STILL_ACTIVE
                self.returncode = code.value
        return self.returncode

    def terminate(self):
        if self.poll() is None:
            self._k32.TerminateProcess(self._handle, 1)

    kill = terminate

    def wait(self, timeout=None):
        ms = 0xFFFFFFFF if timeout is None else int(timeout * 1000)
        if self._k32.WaitForSingleObject(self._handle, ms) == 0x102:   # WAIT_TIMEOUT
            raise subprocess.TimeoutExpired(str(self.pid), timeout)
        return self.poll()

    def desktop_windows(self):
        """Windows of this process on its own desktop (visible there or not)."""
        seen = []

        def each(hwnd, _):
            pid = wintypes.DWORD()
            self._u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == self.pid:
                seen.append(hwnd)
            return True
        self._u32.EnumDesktopWindows(self.desktop, _ENUM(each), 0)
        return len(seen)

    def close(self):
        self.terminate()
        try:
            self.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass
        self._k32.CloseHandle(self._handle)
        self._u32.CloseDesktop(self.desktop)


def record(kit, iso, replay, last_frame, last_slot, *, log=print, on_slot=None):
    """Play ``replay`` from the match start and dump until ``last_slot`` (plus
    a margin) is in the AVI. Returns (avi path, wav path or None, info)."""
    kit.clear_dumps()
    comm = kit.root / f"comm-{uuid.uuid4().hex[:8]}.json"
    comm.write_text(json.dumps({
        "mode": "queue", "replay": "", "isRealTimeMode": False, "commandId": uuid.uuid4().hex,
        "queue": [{"path": str(Path(replay).resolve()), "startFrame": FIRST_FRAME,
                   "endFrame": int(last_frame) + 90}]}), encoding="utf-8")
    need = last_slot + 1 + MARGIN_SLOTS
    frames_dir = kit.dump_dir() / "Frames"
    t0 = time.time()
    proc = HiddenDesktopProcess([kit.exe, "-i", comm, "-b", "-e", Path(iso).resolve()], kit.root)
    info = {"pid": proc.pid, "need_slots": need, "desktop": proc.desktop_name}
    slots, first_slot_at = None, None
    try:
        with WindowGuard(proc.pid) as guard:
            last_count, last_growth = 0, time.time()
            while True:
                if proc.poll() is not None:
                    break
                dumps = sorted(frames_dir.glob("framedump*.avi"))
                if len(dumps) > 1:
                    raise RuntimeError("Dolphin restarted its frame dump (the picture size changed)")
                if dumps and slots is None:
                    slots = DumpSlots(dumps[0])
                count = slots.read() if slots else 0
                if count and first_slot_at is None:
                    first_slot_at = time.time()
                if count != last_count:
                    last_count, last_growth = count, time.time()
                    if on_slot:
                        on_slot(count, need)
                if count >= need:
                    break
                if not count and time.time() - t0 > BOOT_TIMEOUT_S:
                    raise RuntimeError("Dolphin never started dumping")
                if count and time.time() - last_growth > STALL_TIMEOUT_S:
                    raise RuntimeError(f"recording stalled at slot {count}")
                time.sleep(0.1)
            info["visible_at_end"] = guard.visible_now()
            info["windows_on_own_desktop"] = proc.desktop_windows()
        info["windows_caught"] = guard.caught
    finally:
        proc.close()
        comm.unlink(missing_ok=True)
    t1 = time.time()
    info.update(boot_s=round((first_slot_at or t1) - t0, 2),
                record_s=round(t1 - (first_slot_at or t1), 2), wall_s=round(t1 - t0, 2))
    dumps = sorted(frames_dir.glob("framedump*.avi"))
    if not dumps:
        raise RuntimeError("no frame dump was produced")
    time.sleep(0.5)
    final = DumpSlots(dumps[0])
    final.read()
    info.update(slots=final.slots, empty=final.empty)
    if final.slots < last_slot + 1:
        raise RuntimeError(f"the dump stopped at slot {final.slots - 1}, before {last_slot}")
    wavs = sorted((kit.dump_dir() / "Audio").glob("*.wav"))
    log(f"recorded {final.slots} slots in {info['wall_s']} s "
        f"(boot {info['boot_s']} s, {len(final.empty)} empty, "
        f"{len(info['windows_caught'])} window catches)")
    return dumps[0], (wavs[0] if wavs else None), info
