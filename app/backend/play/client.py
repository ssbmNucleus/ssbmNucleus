"""
Every Unlocked game starts from the Nucleus client Play installs and keeps up to date
(play/managed.py, its signed feed in play/client_feed.py). ``require``, ``configured`` and
``status`` describe that installation. A development backend (never a packaged one) started with
``NUCLEUS_DEV_CLIENT_FOLDER`` (tools/dev/client-folder.txt, read by tools/dev/launch.cjs) starts
every game from that folder instead: a client built from source, which need not be a release build.

A folder is used only once it is verified: it holds melee_source.exe and
melee_game.dll (the Source Port) and a Sys folder. The program started is always
one of two fixed names inside the verified folder (``executable``), never a path a
request names. melee_port.exe beside them is the compatibility engine (the Static
Recomp), which plays fighters that have no native code; a folder without it still
plays everything else.

Verifying a folder also reads the client's facts (``facts``): ``melee_source.exe
--print-info`` prints one JSON object (version, engine, CPU baseline and whether this
computer has it, the plugin format and ABI id, which launch options it has) and exits
without a window. It is run as an argument list, never through a shell, with Nucleus's
settings and secrets left out of its environment, no console window and a short
timeout, and only when the program's file names the option (an older one stops on an
unknown option, with a message box). On Linux the programs are melee_source and melee_game.so
(play/platforms.py names them per platform; every check here takes the platform as a value), and
the program cannot read its own library there, so Play reads the library's exported symbols itself
to tell a release build (``library_exports``). The answer is cached in Play's client-info.json
under the program's file stamp (modified time and size), so it is read again only when
the program changes. A client without ``fighters_dir`` and ``no_dialogs`` is too old and is
refused with a sentence saying so.
"""

import json
import os
import struct
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from core import path_safety
from core.child_env import child_environment
from play import platforms, shelf

#: The Windows client's names (platforms.WINDOWS); a Linux client's are platforms.LINUX's.
SOURCE_EXE = 'melee_source.exe'
GAME_DLL = 'melee_game.dll'
COMPAT_EXE = 'melee_port.exe'
SYS_DIR = 'Sys'
SYS_PLAYBACK_DIR = 'SysPlayback'

#: Options Play passes when the client supports them: the one folder of
#: installed fighters and plugins for that run (or `none`), no record of the disc in
#: %LOCALAPPDATA%\MeleeUnlocked\launcher.ini, and no message boxes (a refusal, fatal error or
#: crash is logged and written to a file, and the game exits with its code).
FIGHTERS_DIR_OPTION = '--fighters-dir'
NO_REMEMBER_ISO_OPTION = '--no-remember-iso'
NO_DIALOGS_OPTION = '--no-dialogs'
LAUNCH_OPTIONS = (FIGHTERS_DIR_OPTION, NO_REMEMBER_ISO_OPTION, NO_DIALOGS_OPTION)

_options_cache = {}
_SCAN_CHUNK = 4 * 1024 * 1024

INFO_OPTION = '--print-info'
INFO_TIMEOUT = 10                      # seconds; the answer takes well under one
INFO_DIR = '_info'                     # its working folder, under Play's data folder
INFO_CACHE_FILE = 'client-info.json'   # the cached answers, in Play's folder
_INFO_CACHE_KEEP = 4
_INFO_RETRY = 300          # seconds a failed --print-info is believed before asking again
_INFO_MAX_BYTES = 64 * 1024
#: What a client must have for Play: one fighters folder per launch, and no message boxes.
REQUIRED_FEATURES = ('fighters_dir', 'no_dialogs')
_FEATURES = ('fighters_dir', 'no_remember_iso', 'no_crash_dialog', 'no_dialogs')
#: A release build says both are true (the client's NUCLEUS_PUBLIC_BUILD, client_release.py packages
#: nothing else). The installed Nucleus must be a release build.
PUBLIC_BUILD_FIELDS = ('public_build', 'game_public_build')
NOT_RELEASE_BUILD = ('This is a development build of Nucleus Unlocked. The installed client must report '
                     'public_build and game_public_build as true.')
_info_lock = threading.RLock()


class ClientError(Exception):
    """Why a folder is not a Nucleus client folder, in a sentence that says what to do."""


UNSUPPORTED = platforms.UNSUPPORTED_MESSAGE


def supported() -> bool:
    """Play starts games on Windows and on Linux (play/platforms.py); not on macOS for now."""
    return platforms.current() is not None


def platform() -> platforms.ClientPlatform:
    """This computer's client platform: the names and rules every check below uses unless it is
    handed another (tests hand one in)."""
    return platforms.host()


def _names(given):
    """`given`, or this computer's platform (for functions whose own parameter is called platform)."""
    return given or platform()


def install_platform_error(min_glibc=None, *, architecture_only=False):
    """Why this host cannot install the offered client. Windows has no additional preflight."""
    if not supported():
        return UNSUPPORTED
    if not platform().posix:
        return None
    return platforms.linux_arch_error() or (
        None if architecture_only else platforms.linux_glibc_error(min_glibc or platforms.DEFAULT_GLIBC))


def cpu_has_avx2(cpuinfo: str) -> bool:
    """Whether Linux's /proc/cpuinfo text lists the avx2 flag (what the client package's own launcher
    script checks before it starts the game)."""
    for line in cpuinfo.splitlines():
        name, _, value = line.partition(':')
        if name.strip() in ('flags', 'Features') and 'avx2' in value.split():
            return True
    return False


def cpu_refused(platform=None, *, read=None) -> bool:
    """True when this is a Linux computer whose processor is known to lack AVX2. The Linux program is
    built for AVX2 throughout, so there it can stop on its first instruction before it answers
    --print-info (the Windows one answers ``cpu_supported`` from a slot that runs first); Play looks
    before it starts anything. False when it cannot tell: the program's own answer then decides."""
    platform = _names(platform)
    if not platform.posix:
        return False
    try:
        text = read() if read is not None else Path('/proc/cpuinfo').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return bool(text.strip()) and not cpu_has_avx2(text)


def local_path(value, *, what='folder', posix=None) -> Path:
    """A path on this computer: the app's one request-path gate (core/path_safety.local_path). On
    Windows a drive-letter absolute path (C:\\...) and nothing else; on Linux an absolute POSIX path
    (/home/...) and nothing else (`posix`, by default whether this computer is one: how a path is
    written belongs to the computer, whichever client is being checked). Anything else is refused
    with ClientError: another computer's share
    (\\\\host\\share, //host, file://host), a device or raw path (\\\\?\\, \\\\.\\, \\??\\), a
    relative path. Shared by every Play route that takes a path from a request."""
    posix = (os.name == 'posix') if posix is None else posix
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ClientError(f'No {what} was given.')
    try:
        text = path_safety.local_path(value, field=what, posix=posix)
    except path_safety.NotLocalPath as refused:
        if refused.reason == 'network':
            raise ClientError(f'That {what} is not on this computer, or is not a plain path. '
                              f'Choose a {what} on one of your drives.')
        example = '/home/you/Games/...' if posix else 'C:\\Games\\...'
        raise ClientError(f'Choose a {what} on one of your drives (a path such as {example}).')
    if posix and not text.startswith('/'):
        # path_safety also takes a drive-letter path off Windows (a WSL development backend converts one);
        # a game is never started from one.
        raise ClientError(f'Choose a {what} on one of your drives (a path such as /home/you/Games/...).')
    return Path(text)


def _resolved_install_folder(value) -> Path:
    """Resolve the installation folder and check that it stays local after following links."""
    try:
        folder = local_path(value).resolve(strict=True)
        local_path(str(folder))
    except OSError:
        raise ClientError('The installation folder does not exist.')
    except ClientError as e:
        raise ClientError('The installation folder must be an absolute path on this computer.') from e
    return folder


def is_release_build(info) -> bool:
    """True when a client's facts say it is a release build (PUBLIC_BUILD_FIELDS all true)."""
    return isinstance(info, dict) and all(info.get(name) is True for name in PUBLIC_BUILD_FIELDS)


def check_folder(value, *, release=False, platform=None) -> Path:
    """The verified, resolved Nucleus installation folder `value` names. Raises ClientError.
    With `release`, it must be a release build too.
    `platform` is whose client it must be (default: this computer's)."""
    platform = _names(platform)
    exe = platform.source_exe
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ClientError('The installation folder is missing.')
    folder = _resolved_install_folder(value)
    if not folder.is_dir():
        raise ClientError('The installation path must point to a folder.')
    missing = [name for name, ok in (
        (exe, (folder / exe).is_file()),
        (platform.game_library, (folder / platform.game_library).is_file()),
        (SYS_DIR + ('/' if platform.posix else '\\'), (folder / SYS_DIR).is_dir()),
    ) if not ok]
    if missing:
        raise ClientError(f'The installation folder is incomplete: it has no {", ".join(missing)}.')
    if platform.posix and os.name == 'posix' and not os.access(folder / exe, os.X_OK):
        raise ClientError(f'{exe} in that folder is not marked as a program, so it cannot be started '
                          f'(chmod +x {exe}).')
    play = shelf.play_root().resolve()
    if folder == play or play in folder.parents or folder in play.parents:
        # The game refuses a data folder inside its own folder, and Play keeps its games' saves in its own.
        raise ClientError("The installation folder must be separate from SSBM Nucleus's game data.")
    info = facts(folder, platform=platform)
    lacking = [name for name in REQUIRED_FEATURES if not info.get(name)]
    if lacking:
        version = info.get('version') or 'this version'
        raise ClientError(f'This Nucleus Unlocked ({version}) is too old for SSBM Nucleus: it cannot start each game with '
                          'its own fighters and without message boxes. Update Nucleus Unlocked and try again.')
    if release and not is_release_build(info):
        raise ClientError(NOT_RELEASE_BUILD)
    return folder


NOT_INSTALLED = 'Nucleus Unlocked is not installed yet. Press Install on its card.'

#: A development backend started with this variable starts every game from that folder (dev_folder).
DEV_FOLDER_ENV = 'NUCLEUS_DEV_CLIENT_FOLDER'


def dev_folder(env=None):
    """The client folder a development backend was started with (DEV_FOLDER_ENV), or None. A frozen
    (packaged) backend never reads the variable."""
    if getattr(sys, 'frozen', False):
        return None
    value = ((os.environ if env is None else env).get(DEV_FOLDER_ENV) or '').strip()
    return value or None


def _dev_error(e):
    return ClientError(f"The development client folder ({DEV_FOLDER_ENV}) can't be used: {e}")


def _managed_folder(*, check_update=False):
    """The active managed client's folder (play/managed.py), not yet verified, or None."""
    from play import managed
    return managed.active_folder(check_update=check_update)


def require(*, check_update=False):
    """The verified installation games start from: the development folder when a dev backend has one
    (dev_folder; never checked for updates), else the installed client. An unusable one raises
    ClientError. When check_update is set, a verified newer release raises managed.UpdateRequired."""
    dev = dev_folder()
    if dev:
        try:
            return check_folder(dev)
        except ClientError as e:
            raise _dev_error(e) from None
    folder = _managed_folder(check_update=check_update)
    if folder is None:
        raise ClientError(NOT_INSTALLED)
    try:
        return check_folder(folder, release=True)
    except ClientError as e:
        raise ClientError(f"The installed Nucleus Unlocked can't be used: {e} Install it again from its card.")


# --------------------------------------------------------------------------- the client's facts

def _clean_text(value, limit):
    if not isinstance(value, str):
        return None
    text = ''.join(ch for ch in value if ch >= ' ').strip()
    return text[:limit] or None


def clean_info(raw) -> dict:
    """The facts Play keeps from a --print-info answer: known keys, checked types, short strings."""
    if not isinstance(raw, dict):
        raise ClientError('Nucleus Unlocked did not say what it is.')
    abi = raw.get('plugin_abi')
    abi = abi.lower() if isinstance(abi, str) and 0 < len(abi) <= 64 and all(
        c in '0123456789abcdefABCDEF' for c in abi) else None
    fmt = raw.get('plugin_format')
    linked = raw.get('linked_fighters')
    info = {
        'version': _clean_text(raw.get('version'), 40),
        'engine': _clean_text(raw.get('engine'), 20),
        'cpu_baseline': _clean_text(raw.get('cpu_baseline'), 20),
        'cpu_supported': raw.get('cpu_supported') if isinstance(raw.get('cpu_supported'), bool) else None,
        'game_library': _clean_text(raw.get('game_library'), 80),
        'plugin_format': fmt if isinstance(fmt, int) and not isinstance(fmt, bool) and 0 <= fmt < 1 << 16 else None,
        'plugin_abi': abi,
        'linked_fighters': [t for t in (_clean_text(x, 64) for x in linked[:64]) if t]
        if isinstance(linked, list) else [],
    }
    for name in _FEATURES:
        info[name] = raw.get(name) is True
    for name in PUBLIC_BUILD_FIELDS:      # true, false, or None when the client does not say
        info[name] = raw.get(name) if isinstance(raw.get(name), bool) else None
    return info


# --------------------------------------------------------------------------- a Linux library's exports

_ELF_MAX_SECTIONS = 4096
_ELF_MAX_SYMBOLS = 1 << 20
_SHT_DYNSYM = 11
PUBLIC_BUILD_SYMBOL = 'mu_public_build'


def library_exports(path, symbol) -> bool:
    """Whether the 64-bit ELF library at `path` exports `symbol` (a defined entry of its dynamic symbol
    table), or None when the file is not such a library or cannot be read. Only the file is read: nothing
    in it runs. The Linux game library exports ``mu_public_build`` exactly when it is a release build
    (the client's NUCLEUS_PUBLIC_BUILD), which the Windows program reads itself and the Linux one
    cannot (its --print-info says ``"game_public_build": null``)."""
    wanted = symbol.encode('ascii')
    try:
        with open(path, 'rb') as stream:
            head = stream.read(64)
            if len(head) < 64 or head[:4] != b'\x7fELF' or head[4] != 2 or head[5] != 1:
                return None                                  # not ELF, not 64-bit, or not little-endian
            section_at, = struct.unpack_from('<Q', head, 0x28)
            entry_size, count = struct.unpack_from('<HH', head, 0x3A)
            if entry_size != 64 or not 0 < count <= _ELF_MAX_SECTIONS:
                return None
            stream.seek(section_at)
            table = stream.read(64 * count)
            if len(table) != 64 * count:
                return None
            sections = [struct.unpack_from('<IIQQQQIIQQ', table, 64 * i) for i in range(count)]
            for _name, kind, _flags, _addr, offset, size, link, _info, _align, each in sections:
                if kind != _SHT_DYNSYM:
                    continue
                if each != 24 or link >= count or size // 24 > _ELF_MAX_SYMBOLS:
                    return None
                names_at, names_size = sections[link][4], sections[link][5]
                if names_size > 64 * 1024 * 1024:
                    return None
                stream.seek(names_at)
                names = stream.read(names_size)
                stream.seek(offset)
                symbols = stream.read(size - size % 24)
                for at in range(0, len(symbols), 24):
                    name_at, _info, _other, defined_in = struct.unpack_from('<IBBH', symbols, at)
                    if defined_in and names[name_at:name_at + len(wanted) + 1] == wanted + b'\0':
                        return True
                return False
    except (OSError, struct.error):
        return None
    return None


def complete_info(info: dict, folder: Path, platform) -> dict:
    """`info` with what the program could not say about its own library filled in by reading the
    library's file: on Linux, ``game_public_build`` (null from the program) becomes whether
    melee_game.so exports PUBLIC_BUILD_SYMBOL. A program that answered true or false is believed."""
    if platform.posix and info.get('game_public_build') is None:
        info = dict(info)
        info['game_public_build'] = library_exports(Path(folder) / platform.game_library, PUBLIC_BUILD_SYMBOL)
        if info.get('game_library') is None and info['game_public_build'] is not None:
            info['game_library'] = platform.game_library
    return info


def program_environment(base=None) -> dict:
    """The environment a client program gets from Play: Nucleus's own without its settings and secrets
    (core/child_env.py), and without the library folders a packaged Nucleus put ahead of everything for
    itself. On Linux a frozen backend's LD_LIBRARY_PATH names its own bundled libraries (PyInstaller
    keeps the player's own value in LD_LIBRARY_PATH_ORIG) and an AppImage's names folders inside it
    (APPDIR); the game must load the libraries in its own lib/ folder, and the system's, never those."""
    env = child_environment(base)
    if 'LD_LIBRARY_PATH_ORIG' in env:
        original = env.pop('LD_LIBRARY_PATH_ORIG')
        if original:
            env['LD_LIBRARY_PATH'] = original
        else:
            env.pop('LD_LIBRARY_PATH', None)
    inside = [folder for folder in (env.get('APPDIR'), getattr(sys, '_MEIPASS', None)) if folder]
    if inside and env.get('LD_LIBRARY_PATH'):
        kept = [part for part in env['LD_LIBRARY_PATH'].split(':')
                if part and not any(part == folder or part.startswith(folder.rstrip('/') + '/') for folder in inside)]
        if kept:
            env['LD_LIBRARY_PATH'] = ':'.join(kept)
        else:
            env.pop('LD_LIBRARY_PATH', None)
    return env


def read_info(exe: Path, *, cwd: Path) -> dict:
    """What `exe --print-info` says about itself, as clean_info keeps it. Raises ClientError.

    An argument list (never a shell), Nucleus's settings and secrets out of the environment
    (core/child_env.py), no console window, INFO_TIMEOUT seconds at most (then the process is
    ended through its own handle), and only for a program whose file names the option."""
    exe = Path(exe)
    if INFO_OPTION not in mentions(exe, (INFO_OPTION,)):
        raise ClientError('This Nucleus Unlocked is too old for SSBM Nucleus: it cannot say which version it is. '
                          'Update Nucleus Unlocked and try again.')
    Path(cwd).mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    try:
        done = subprocess.run([str(exe), INFO_OPTION], cwd=str(cwd), env=program_environment(), shell=False,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=INFO_TIMEOUT, creationflags=flags)
    except subprocess.TimeoutExpired:
        raise ClientError(f'Nucleus Unlocked did not answer within {INFO_TIMEOUT} seconds when asked which version '
                          'it is.')
    except OSError as e:
        raise ClientError(f'Nucleus Unlocked could not be started to ask which version it is ({e.strerror or e}).')
    text = (done.stdout or b'')[:_INFO_MAX_BYTES].decode('utf-8', 'replace').strip()
    raw = None
    for candidate in [text, *reversed(text.splitlines())]:
        try:
            raw = json.loads(candidate)
            break
        except ValueError:
            continue
    if isinstance(raw, dict) and raw.get('error'):
        raise ClientError(f"Nucleus Unlocked could not say which version it is: {_clean_text(str(raw['error']), 200)}")
    if done.returncode != 0 or not isinstance(raw, dict):
        raise ClientError(f'Nucleus Unlocked did not say which version it is (exit code {done.returncode}).')
    return clean_info(raw)


def _recent(stamp, seconds) -> bool:
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return False
    return 0 <= (datetime.now(timezone.utc) - when).total_seconds() < seconds


def facts(folder: Path, *, platform=None) -> dict:
    """The facts of the client in a folder (read_info, completed by complete_info), cached under its
    program's file stamp: read again only when the program changes. A failure is kept for _INFO_RETRY
    seconds, so a program that does not answer is not started again on every look. Raises ClientError."""
    platform = _names(platform)
    exe = Path(folder) / platform.source_exe
    stamp = file_stamp(exe)
    cache_file = shelf.play_root() / INFO_CACHE_FILE
    with _info_lock:
        cache = shelf.read_json(cache_file, {})
        cached = cache.get(str(exe))
        if isinstance(cached, dict) and cached.get('stamp') == stamp and stamp is not None:
            # An answer kept before Play read the public-build fields is asked again.
            if isinstance(cached.get('info'), dict) and all(k in cached['info'] for k in PUBLIC_BUILD_FIELDS):
                return cached['info']
            if isinstance(cached.get('error'), str) and _recent(cached.get('readAt'), _INFO_RETRY):
                raise ClientError(cached['error'])
        record = {'stamp': stamp, 'readAt': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        try:
            record['info'] = complete_info(read_info(exe, cwd=shelf.play_root() / shelf.DATA_DIR / INFO_DIR),
                                           folder, platform)
        except ClientError as e:
            record['error'] = str(e)
        # The newest few programs asked; one folder is normally all there is.
        kept = {k: v for k, v in cache.items() if k != str(exe) and isinstance(v, dict)}
        kept = dict(sorted(kept.items(), key=lambda kv: str(kv[1].get('readAt')))[-(_INFO_CACHE_KEEP - 1):])
        kept[str(exe)] = record
        shelf.write_json(cache_file, kept)
        if 'error' in record:
            raise ClientError(record['error'])
        return record['info']


def known_facts(folder):
    """facts(folder), or None when there is no folder or it cannot say (never raises)."""
    if folder is None:
        return None
    try:
        return facts(folder)
    except ClientError:
        return None


NO_COMPAT_ENGINE = ('This game has fighters with code of their own, which Nucleus Unlocked cannot run on '
                    'this computer yet. Play it in Dolphin.')


def executable(folder: Path, engine: str, *, platform=None) -> Path:
    """The program to start in a folder `check_folder` verified: always one of the platform's fixed
    names (never a launcher script: every path a game uses is given on its command line)."""
    platform = _names(platform)
    if engine == shelf.ENGINE_COMPAT and platform.compat_exe is None:
        raise ClientError(NO_COMPAT_ENGINE)
    name = platform.compat_exe if engine == shelf.ENGINE_COMPAT else platform.source_exe
    exe = Path(folder) / name
    if not exe.is_file():
        if engine == shelf.ENGINE_COMPAT:
            raise ClientError(f'This game needs the compatibility engine ({name}), '
                              'and your Nucleus Unlocked folder does not have it.')
        raise ClientError(f'{name} is missing from your Nucleus Unlocked folder.')
    return exe


def file_stamp(path: Path):
    """(modified time in ns, size) of a file, the key its cached facts are kept under, or None."""
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return [stat.st_mtime_ns, stat.st_size]


def mentions(path: Path, needles) -> frozenset:
    """Which of `needles` (text) a program file contains, read once per file stamp.

    A Melee Unlocked program matches each option by its exact text, so a program whose file does
    not hold an option's text cannot accept it: such an option is never passed to it (the
    compatibility engine of a 1.0.6 install predates the launch options and stops on an unknown
    one). Reading the file runs nothing."""
    stamp = file_stamp(path)
    if stamp is None:
        return frozenset()
    key = (str(path), tuple(stamp), tuple(needles))
    cached = _options_cache.get(key)
    if cached is not None:
        return cached
    wanted = {n: n.encode('ascii') for n in needles}
    found = set()
    overlap = max(len(b) for b in wanted.values()) if wanted else 0
    tail = b''
    try:
        with open(path, 'rb') as stream:
            while len(found) < len(wanted):
                chunk = stream.read(_SCAN_CHUNK)
                if not chunk:
                    break
                window = tail + chunk
                found.update(n for n, b in wanted.items() if n not in found and b in window)
                tail = window[-overlap:]
    except OSError:
        return frozenset()
    result = frozenset(found)
    _options_cache[key] = result
    return result


def launch_options(exe: Path) -> frozenset:
    """Which of LAUNCH_OPTIONS the program `exe` accepts (``mentions``)."""
    return mentions(exe, LAUNCH_OPTIONS)


def describe(folder: Path) -> dict:
    """What a verified folder offers: its version and facts (--print-info), which engines are
    there, and whether it can play replays (SysPlayback)."""
    info = known_facts(folder) or {}
    names = platform()
    return {
        'folder': str(folder),
        'version': info.get('version') or file_version(Path(folder) / names.source_exe),
        'engines': {shelf.ENGINE_SOURCE: True,
                    shelf.ENGINE_COMPAT: bool(names.compat_exe) and (Path(folder) / names.compat_exe).is_file()},
        'engine': info.get('engine'),
        'cpuBaseline': info.get('cpu_baseline'),
        'cpuSupported': info.get('cpu_supported'),
        'pluginFormat': info.get('plugin_format'),
        'pluginAbi': info.get('plugin_abi'),
        'linkedFighters': info.get('linked_fighters') or [],
        'features': {name: bool(info.get(name)) for name in _FEATURES},
        'playback': (Path(folder) / SYS_PLAYBACK_DIR).is_dir(),
    }


def verify(folder) -> dict:
    """{valid, error} plus describe() for a verified installation."""
    try:
        return {'valid': True, 'error': None, **describe(check_folder(folder, release=True))}
    except ClientError as e:
        return {'valid': False, 'error': str(e), 'folder': str(folder)}


def configured():
    """The client folder games start from (``require``), verified now, or None."""
    try:
        return require()
    except ClientError:
        return None


def status() -> dict:
    """The client games start from: {set, source, valid, error, folder, version, engines, ...}.
    `source` is 'dev' (a development backend's own folder, dev_folder), 'managed' when installed, else None."""
    dev = dev_folder()
    if dev:
        try:
            return {'set': True, 'source': 'dev', 'valid': True, 'error': None, **describe(check_folder(dev))}
        except ClientError as e:
            return {'set': True, 'source': 'dev', 'valid': False, 'error': str(_dev_error(e)), 'folder': dev}
    folder = _managed_folder()
    if folder is not None:
        return {'set': True, 'source': 'managed', **verify(folder)}
    return {'set': False, 'source': None, 'valid': False, 'error': None, 'folder': ''}


def file_version(path: Path):
    """The file version in a Windows program's version resource ('1.2.3.4'), or None."""
    if os.name != 'nt' or not Path(path).is_file():
        return None
    try:
        import ctypes
        from ctypes import wintypes
        version = ctypes.WinDLL('version', use_last_error=True)
        version.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        version.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        version.GetFileVersionInfoW.restype = wintypes.BOOL
        version.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                           ctypes.POINTER(wintypes.UINT)]
        version.VerQueryValueW.restype = wintypes.BOOL
        size = version.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        block = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(str(path), 0, size, block):
            return None
        pointer, length = ctypes.c_void_p(), wintypes.UINT()
        if not version.VerQueryValueW(block, '\\', ctypes.byref(pointer), ctypes.byref(length)) or not length.value:
            return None

        class FixedFileInfo(ctypes.Structure):
            _fields_ = [(name, wintypes.DWORD) for name in (
                'signature', 'struc_version', 'file_ms', 'file_ls', 'product_ms', 'product_ls',
                'flags_mask', 'flags', 'os', 'type', 'subtype', 'date_ms', 'date_ls')]

        info = FixedFileInfo.from_address(pointer.value)
        if info.signature != 0xFEEF04BD:
            return None
        return (f'{info.file_ms >> 16}.{info.file_ms & 0xFFFF}.'
                f'{info.file_ls >> 16}.{info.file_ls & 0xFFFF}')
    except (OSError, AttributeError, ValueError):
        return None
