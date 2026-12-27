"""
Starting a game from the shelf, and watching it until it closes.

The command line follows Melee Unlocked's launch contract: every path the game
writes goes to the entry's own data folder (``shelf.data_dir``), which is also
its working folder (including the crash files), except

  * the game's settings: one port-settings.ini in the Play folder, shared by every
    game on the shelf (the first game copies the Melee Unlocked folder's own one into it,
    once: ``shelf.seed_game_settings``), and one shared shader cache. The client
    couples its Mods catalog to the settings path, so project sessions stage
    the current shared INI beside their catalog and merge the settings the game saved on exit;
  * the built-in "Nucleus Unlocked" entry (id retail), which uses the Slippi folders the user already
    has: a fresh copy of the account in netplay Dolphin's User/Slippi folder and, as its launch replay folder,
    the one Tracker indexes (Tracker's own choice, else the Slippi Launcher's). A replay folder the
    player saves in the game's own settings (``replay_folder`` in the settings file it is given)
    takes precedence over that launch folder; Tracker reads that setting too and lists the folder
    (tracker/store/unlocked_replay_folder.py, identity.replay_folders), so Tracker keeps seeing its replays;
  * the built-in "Vanilla" entry, whose replays go to that same Tracker folder (its
    User/Slippi folder stays its own: no account).

A Slippi account chosen on the page (play/accounts.py) that is not the one the game would find by
itself is given as ``--user-dir``: that account's own folder in Play's ``accounts`` folder. Vanilla
never gets one.

Unless unlocked_fighters is enabled, all games get ``--fighters-dir none`` to suppress
the client's fallback to a folder beside the game. With the gate open,
the built-in Nucleus Unlocked gets ``--fighters-dir`` pointing to Play's ``Fighters``
folder beside NewStages and MenuMods. The game creates it on first install unless
Play moved earlier installs there. An added entry gets only the fighters its project
brought in ``games/<id>/fighters``, otherwise ``none`` (Fighters stays dimmed).
Vanilla always gets ``none``. ``--no-remember-iso`` keeps the game from
recording the disc in %LOCALAPPDATA%\\MeleeUnlocked\\launcher.ini, and ``--no-dialogs``
turns its message boxes off: a refusal, fatal error or crash is logged, written to a
file and ends the game with its code, and the card says what happened in words
(``describe_exit``, with the game's crash file or an explicit error from its console or log).
A program that predates these options (client.launch_options) does not get them.

The program is always ``client.executable`` inside the verified Nucleus Unlocked
installation folder, started from an argument list (never a shell), detached, and never put in
Nucleus's kill-on-close job (core/child_procs.py): the game restarts itself after
some settings changes by starting a new copy and exiting 0, and the copy must
outlive the old one. The watcher follows such a copy (same program, started by the
one that exited) and reports how the session ended: the exit code, mapped to a
plain sentence, and whether a crash file newer than the launch appeared in the
working folder. The game's console output goes to ``melee_port_console.txt`` in the
working folder (some refusals are printed there and not logged).

A replay from Tracker (``watch_replay``) runs the same program as a replay viewer:
``--replay <file> --sys-dir <Melee Unlocked>\\SysPlayback`` with the user's disc, no
installed fighters, no dialogs, and everything it writes in Play's own ``data/_replay``
folder (the viewer records what it shows in ``_replay/Replays``, cleared before each replay).
Tracker supplies its indexed replay file and the client checks whether its contents can be
played. Tracker does not look up any modded disc.

Job kind ``play_launch`` (one at a time, kept in memory only): its ``extra.phase``
is 'launching' then 'running' (with ``extra.pid``), and its result says how the game
closed ({outcome, exitCode, message, crashed, relaunched}).

Surviving a restart of Nucleus. The job is in memory, but the game outlives Nucleus, so while
a game runs Play keeps ``<data>/play/running.json``: which session it is (entry id, or the
replay viewer or settings window) and the process: its pid, start time and program, read
from the live process (and rewritten when the game restarts itself). It is removed when the
watch ends. At the next start ``reattach`` looks for that process: only when the pid is alive
with the same start time and the same program is it the game (a pid Windows gave to another
program never is), and a new play_launch job (``params.reattached``) watches it, so the card
shows it playing again and notices when it ends. The end is read as usual: the exit code
(Windows answers it for a process Nucleus did not start, as long as the watch is waiting on
it), the crash file and the game's log and console output, which the game still writes in
its working folder. What a restart loses: the restarts counted before it, and anything about
a game that ended while Nucleus was closed (its record is just dropped). Dolphin is never
watched, so never re-attached.

Linux. The same command line starts ``melee_source`` (play/platforms.py) directly, never the
package's Nucleus.sh: that script adds the unpacked folder's own places (its User, Replays and
port-settings.ini, and a remembered disc path), and nothing the player owns may live in a
versions/<version>-<hash> folder that the next update replaces. Every place is on the command line
instead, under Play's data exactly as on Windows (--settings-path, --user-dir, --card-dir,
--replay-dir, --sysgen-data-dir, --log-file, --shader-cache, and the working folder for
crash files). The game is started in its own session (it must outlive the backend), with the
library folders a packaged Nucleus set for itself left out (client.program_environment), and only
on a processor with AVX2 (client.cpu_refused, then the program's own ``cpu_supported``). The
built-in Nucleus entry's Slippi account is looked for where Slippi Dolphin keeps it on Linux
(``slippi_user_dir_candidates``); a game that ends on a signal reads as a crash.

On Linux a detached watcher (shared/play_watch.py, outside the gated play package so app.py may start it) is the child subreaper for the game and its
helpers. It keeps the real wait status through game restarts and reaps other exited descendants.
Its identity in running.json lets a new backend find the replacement during a hand-off. After
reattachment, a current crash file can identify a crash or fatal error if the status is unavailable.
"""

import json
import logging
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field, replace
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from core import gates, jobs
from play import client, platforms, session_settings, shelf

logger = logging.getLogger(__name__)

LAUNCH_KIND = 'play_launch'
jobs.register_kind(LAUNCH_KIND, label='Play', keep=10)
_starting = threading.Lock()

CRASH_FILE = 'melee_port_crash.txt'
CRASH_DUMP = 'melee_port_crash.dmp'
LOG_FILE = 'melee_port.log'
CONSOLE_FILE = 'melee_port_console.txt'
SETTINGS_LOG_FILE = 'melee_settings.log'
SETTINGS_WINDOW_DIR = '_settings'     # the settings window's working folder (not an entry id)
REPLAY_WORK_DIR = '_replay'           # the replay viewer's working folder (not an entry id)
NO_FIGHTERS = 'none'                  # --fighters-dir none: no installed fighters, no plugins

#: The variable older games read plugins from. Never set by Play (--fighters-dir names the
#: one folder), and never inherited either.
PLUGINS_ENV = 'MELEE_FIGHTER_PLUGINS'

EXIT_QUIT = 0
EXIT_CANNOT_OPEN = 1
EXIT_REFUSED = 2
EXIT_NO_AVX2 = 3
EXIT_REPLAY_CLOSED = 4
EXIT_FATAL = 70

_WINDOWS_CRASH_REASONS = {
    0x40000015: 'abort',  # STATUS_FATAL_APP_EXIT
    0xC0000005: 'access violation',
    0xC000001D: 'illegal instruction',
    0xC00000FD: 'stack overflow',
    0xC0000374: 'heap corruption',
}


def game_environment(base=None):
    """The environment a game started from Play gets: Nucleus's own, minus its settings and secrets
    (core/child_env.py: every NUCLEUS_*, a frozen Python's variables, and credentials such as *_API_KEY),
    and minus the library folders a packaged Nucleus put first for itself (client.program_environment)."""
    return client.program_environment(base)

class PlayError(Exception):
    """Why a game cannot start, in a sentence that says what to do. `status` is the HTTP answer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@contextmanager
def exclusive_start():
    """Serialize starting a game and reserving the offline project importer."""
    if not _starting.acquire(blocking=False):
        raise PlayError('A game or project export is already starting.', 409)
    try:
        yield
    finally:
        _starting.release()


def _one_start(start_session):
    """Reserve the launch before planning it, then hand off to the single play_launch job."""
    @wraps(start_session)
    def guarded(*args, **kwargs):
        from play import managed, project
        with exclusive_start(), managed.reserve_client():
            if project.importing():
                raise PlayError('Wait for the project export to finish.', 409)
            running = jobs.active_job(LAUNCH_KIND)
            if running is not None:
                raise jobs.JobBusy(LAUNCH_KIND, running.id)
            return start_session(*args, **kwargs)
    return guarded


@dataclass
class LaunchCommand:
    args: list
    cwd: Path
    env_set: dict = field(default_factory=dict)     # variables the game gets on top of the environment
    env_unset: tuple = (PLUGINS_ENV,)               # variables it must not inherit
    make_dirs: tuple = ()
    console: Path = None                            # where its console output goes (None: nowhere)
    replay: bool = False                            # a replay viewer: exit 1 means the replay

    def environment(self, base=None):
        env = game_environment(base)
        for name in self.env_unset:
            env.pop(name, None)
        env.update(self.env_set)
        return env


# --------------------------------------------------------------------------- the command line

def _launch_flags(options, fighters_dir):
    """The launch options a program that knows `options` gets (client.LAUNCH_OPTIONS)."""
    flags = []
    if client.FIGHTERS_DIR_OPTION in options:
        flags += [client.FIGHTERS_DIR_OPTION, str(fighters_dir) if fighters_dir is not None else NO_FIGHTERS]
    if client.NO_REMEMBER_ISO_OPTION in options:
        flags.append(client.NO_REMEMBER_ISO_OPTION)
    if client.NO_DIALOGS_OPTION in options:
        flags.append(client.NO_DIALOGS_OPTION)
    return flags


def build_command(*, client_folder, entry, retail_iso, play_root, data_dir,
                  user_dir=None, replay_dir=None, fighters_dir=None,
                  options=client.LAUNCH_OPTIONS, extra_args=(), platform=None, settings_file=None):
    """The command that starts `entry`. Every path is given: this only arranges them.

    `client_folder` must be one client.check_folder verified. `user_dir` is a Play-owned
    account profile (None: the entry's own). `replay_dir` is Tracker's replay folder or None
    to record under the entry. `fighters_dir` is the project's fighters folder (None: ``none``,
    no installed fighters and no plugins). Nucleus Unlocked uses the shared Play folder.
    `options` are the launch options the program
    accepts (client.launch_options). `extra_args` is for tests only (``--hidden --frames 600``).
    `platform` selects the program and resource paths (default: this computer's client)."""
    folder, play_root, data = Path(client_folder), Path(play_root), Path(data_dir)
    exe = client.executable(folder, platform=platform)
    vanilla = bool((entry.get('options') or {}).get('vanilla'))
    if not gates.enabled('unlocked_fighters'):
        fighters_dir = None
    elif entry.get('id') == shelf.RETAIL_ID and not vanilla:
        fighters_dir = play_root / shelf.SHARED_FIGHTERS_DIR
    elif vanilla or entry.get('builtin') or entry.get('id') in shelf.BUILTIN_IDS:
        fighters_dir = None             # Vanilla never has installed fighters
    card_dir = data / 'User' / 'GC' / 'CardA'      # --vanilla-only adds VanillaOnly itself
    user_dir = _play_user_dir(play_root, user_dir or data / 'User' / 'Slippi')
    replays = Path(replay_dir) if replay_dir else data / shelf.REPLAY_DIR

    args = [str(exe), '--iso', str(retail_iso),
            '--threaded-renderer',
            '--settings-path', str(settings_file or play_root / shelf.GAME_SETTINGS_FILE),
            '--sys-dir', str(client.sys_directory(folder, platform=platform)),
            '--user-dir', str(user_dir),
            '--sysgen-data-dir', str(data),
            '--card-dir', str(card_dir),
            '--replay-dir', str(replays),
            '--log-file', str(data / LOG_FILE),
            '--shader-cache', str(play_root / shelf.SHADER_CACHE_DIR),
            *_launch_flags(options, fighters_dir)]
    if vanilla:
        args.append('--vanilla-only')
    args.extend(str(a) for a in extra_args)
    dirs = [data, card_dir, play_root / shelf.SHADER_CACHE_DIR, user_dir]
    if not replay_dir:
        dirs.append(replays)
    return LaunchCommand(args=args, cwd=data, make_dirs=tuple(dirs), console=data / CONSOLE_FILE)


def _play_user_dir(play_root, path):
    path = Path(path)
    if not path.resolve().is_relative_to(play_root.resolve()):
        raise PlayError('The game user folder must be inside Play data.')
    return path


def settings_window_command(*, client_folder, play_root, user_dir=None, options=client.LAUNCH_OPTIONS, platform=None):
    """The game's own settings window, on its own: no disc, the shared settings file."""
    folder, play_root = Path(client_folder), Path(play_root)
    work = play_root / shelf.DATA_DIR / SETTINGS_WINDOW_DIR
    user_dir = _play_user_dir(play_root, user_dir or play_root / shelf.DATA_DIR / shelf.RETAIL_ID / 'User' / 'Slippi')
    cards, replays, shaders = work / 'User' / 'GC' / 'CardA', work / shelf.REPLAY_DIR, play_root / shelf.SHADER_CACHE_DIR
    args = [str(client.executable(folder, platform=platform)), '--settings-window',
            '--settings-path', str(play_root / shelf.GAME_SETTINGS_FILE),
            '--sys-dir', str(client.sys_directory(folder, platform=platform)),
            '--user-dir', str(user_dir),
            '--sysgen-data-dir', str(work),
            '--card-dir', str(cards),
            '--replay-dir', str(replays),
            '--shader-cache', str(shaders),
            '--log-file', str(work / SETTINGS_LOG_FILE)]
    if client.NO_DIALOGS_OPTION in options:
        args.append(client.NO_DIALOGS_OPTION)
    return LaunchCommand(args=args, cwd=work, make_dirs=(work, user_dir, cards, replays, shaders),
                         console=work / CONSOLE_FILE)


def replay_command(*, client_folder, replay, retail_iso, play_root, options=client.LAUNCH_OPTIONS, extra_args=(),
                   platform=None):
    """The replay viewer for `replay`: the Source Port with the SysPlayback folder, the user's
    disc, no installed fighters, and its log, recording and saves in Play's own _replay folder.
    Every path is given: this only arranges them."""
    folder, play_root = Path(client_folder), Path(play_root)
    work = play_root / shelf.DATA_DIR / REPLAY_WORK_DIR
    args = [str(client.executable(folder, platform=platform)),
            '--iso', str(retail_iso),
            '--replay', str(replay),
            '--sys-dir', str(client.sys_directory(folder, playback=True, platform=platform)),
            '--threaded-renderer',
            '--settings-path', str(play_root / shelf.GAME_SETTINGS_FILE),
            '--user-dir', str(work / 'User' / 'Slippi'),
            '--sysgen-data-dir', str(work),
            '--replay-dir', str(work / 'Replays'),
            '--log-file', str(work / LOG_FILE),
            '--shader-cache', str(play_root / shelf.SHADER_CACHE_DIR),
            *_launch_flags(options, None)]
    replay_args = [str(arg) for arg in extra_args]
    if client.REPLAY_SPEED_OPTION not in options and client.REPLAY_SPEED_OPTION in replay_args:
        index = replay_args.index(client.REPLAY_SPEED_OPTION)
        del replay_args[index:index + 2]
    args.extend(replay_args)
    return LaunchCommand(args=args, cwd=work, console=work / CONSOLE_FILE, replay=True,
                         make_dirs=(work, work / 'Replays', work / 'User' / 'Slippi',
                                    play_root / shelf.SHADER_CACHE_DIR))


def tracker_replay_folder():
    """The built-in games' shared replay destination: Tracker's legacy override
    when it still exists, else the Slippi Launcher's (tracker identity.replay_root).
    None when there is none (the game then keeps its replays in its own folder)."""
    try:
        from tracker.store import identity, indexer
    except Exception:  # noqa: BLE001 - Tracker not in this build
        logger.debug('Play: Tracker is not available', exc_info=True)
        return None
    try:
        conn = indexer.connect()
        try:
            found = identity.replay_root(conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - its store unreadable: the Slippi Launcher's folder
        logger.debug('Play: Tracker\'s replay folder could not be read', exc_info=True)
        try:
            found = identity.get_replay_root()
        except Exception:  # noqa: BLE001
            logger.debug('Play: no Slippi replay folder', exc_info=True)
            found = None
    return found if found and os.path.isdir(found) else None


ACCOUNT_FILE = 'user.json'            # the Slippi sign-in, in the Slippi user folder


def slippi_user_dir_candidates(platform, *, home, env, launcher=None):
    """Where the player's Slippi user folder (the one holding user.json, their sign-in) may be, best
    first. `home` is the home folder, `env` the environment, `launcher` the Slippi Launcher's own
    folder (shared.ingame.boot.launcher_dir()).

    Windows: the Launcher's netplay Dolphin is portable, ``<Launcher>/netplay/User/Slippi``
    for the stable build and ``<Launcher>/netplay-beta/User/Slippi`` for mainline beta.
    macOS: Slippi Dolphin uses ``~/Library/Application Support/com.project-slippi.dolphin``
    with a portable-style User folder per Dolphin build. Older builds used flat folders.
    Linux: Slippi Dolphin keeps its user folder in its own XDG places, not under the Launcher's
    (slippi-launcher's ishiiruka_installation.ts and mainline_installation.ts; the same list the game
    itself searches, port/runtime/hle/slippi_account.h): the stable build's ``~/.config/SlippiOnline``,
    the mainline build's ``~/.config/slippi-dolphin/netplay`` (and ``netplay-beta``), the XDG data
    home, a portable ``netplay/User`` under the Launcher's folder, and the Flatpak's copies. In each
    the account is in ``Slippi/``."""
    out = []

    def add(*parts):
        path = os.path.join(*parts)
        if path not in out:
            out.append(path)

    if launcher:
        add(launcher, 'netplay', 'User', 'Slippi')
        if platform == platforms.WINDOWS:
            add(launcher, 'netplay-beta', 'User', 'Slippi')
    if not home:
        return out
    if platform == platforms.MAC:
        support = os.path.join(home, 'Library', 'Application Support')
        dolphin = os.path.join(support, 'com.project-slippi.dolphin')
        add(dolphin, 'netplay', 'User', 'Slippi')
        add(dolphin, 'netplay-beta', 'User', 'Slippi')
        add(dolphin, 'Slippi')
        add(support, 'Slippi', 'Slippi')
        add(support, 'SlippiOnline', 'Slippi')
        return out
    if platform != platforms.LINUX:
        return out
    config = (env.get('XDG_CONFIG_HOME') or '').strip() or os.path.join(home, '.config')
    data = (env.get('XDG_DATA_HOME') or '').strip() or os.path.join(home, '.local', 'share')
    flatpak = os.path.join(home, '.var', 'app', 'com.project_slippi.Launcher')
    for base in (config, os.path.join(home, '.config')):
        add(base, 'SlippiOnline', 'Slippi')
        add(base, 'slippi-dolphin', 'netplay', 'Slippi')
        add(base, 'slippi-dolphin', 'netplay-beta', 'Slippi')
        add(base, 'SlippiDolphin', 'Slippi')
    for base in (data, os.path.join(home, '.local', 'share')):
        add(base, 'SlippiOnline', 'Slippi')
        add(base, 'SlippiDolphin', 'Slippi')
    for kind in ('config', 'data'):
        add(flatpak, kind, 'SlippiOnline', 'Slippi')
        add(flatpak, kind, 'SlippiDolphin', 'Slippi')
    return out


def pick_slippi_user_dir(candidates, *, is_dir=os.path.isdir, is_file=os.path.isfile):
    """The first candidate that holds a sign-in (user.json), else the first that exists, else None
    (the entry then keeps its own folder, and the game looks for the account itself)."""
    existing = [path for path in candidates if is_dir(path)]
    for path in existing:
        if is_file(os.path.join(path, ACCOUNT_FILE)):
            return path
    return existing[0] if existing else None


def slippi_user_dirs(platform):
    """Account folder candidates for this machine, in launch preference order."""
    from shared.ingame.boot import launcher_dir

    return slippi_user_dir_candidates(
        platform, home=os.path.expanduser('~'), env=os.environ, launcher=launcher_dir())


def slippi_folders(platform=None):
    """(user dir, replay dir) of the user's own Slippi setup, each None when not found: Slippi
    Dolphin's Slippi user folder (their account; slippi_user_dir_candidates) and the folder Tracker
    indexes."""
    platform = platform or client.platform()
    user_dir = None
    try:
        user_dir = pick_slippi_user_dir(slippi_user_dirs(platform))
    except Exception:  # noqa: BLE001 - no Slippi Launcher: the entry's own folder
        logger.debug('Play: no Slippi user folder', exc_info=True)
    return user_dir, tracker_replay_folder()


def retail_iso():
    """The user's Melee disc as Nucleus recorded it at setup, or None."""
    from shared.vanilla_extract.vanilla_refs import known_vanilla_iso
    return known_vanilla_iso()


# Said wherever a game cannot start for want of the disc; the Unlocked page's cards have the button
# that finds or chooses it (POST /api/play/iso, /api/play/iso/detect).
NEEDS_ISO = 'Nucleus Unlocked needs your Melee ISO. Choose it on the Unlocked page.'


def recorded_iso():
    """The disc path Nucleus recorded at setup even when its file is gone, or None (never recorded)."""
    from shared.vanilla_extract.vanilla_refs import recorded_vanilla_iso
    return recorded_vanilla_iso()


def missing_iso():
    """The recorded disc's path when its file is no longer there (moved, renamed, a drive not
    connected), else None."""
    try:
        path = recorded_iso()
        return path if path is not None and not path.is_file() else None
    except (OSError, ValueError):
        return None


def no_iso_message():
    """Why no game can start without a disc: where the recorded one was, when it is gone, else that
    none is set."""
    gone = missing_iso()
    if gone is not None:
        return f'Your Melee ISO was not found at {gone}. Choose it again on the Unlocked page.'
    return NEEDS_ISO


def check_retail_iso(iso):
    """Raise PlayError unless `iso` is the unmodified NTSC 1.02 disc (MD5, cached per file)."""
    # verify_iso_file's checks live with the setup routes; imported here, at use, so the rule
    # stays one rule.
    from shared.routes.setup import check_vanilla_iso
    verdict = check_vanilla_iso(iso)
    if not verdict.get('valid'):
        raise PlayError(f"Your Melee ISO can't be used: {verdict.get('message') or 'it is not the original disc.'} "
                        'Choose it again in Settings > Files & setup > Vanilla ISO.')


def set_retail_iso(path):
    """Save the disc through the same verified setting as the Settings window."""
    from shared.routes.setup import save_vanilla_iso
    if not isinstance(path, str) or not path.strip():
        raise PlayError('Choose your Melee ISO file.')
    iso = Path(path.strip())
    try:
        verdict = save_vanilla_iso(iso)
    except OSError as error:
        raise PlayError('Nucleus could not save where your Melee ISO is. Try again.', 500) from error
    if not verdict.get('valid'):
        raise PlayError(f"That file can't be used: {verdict.get('message') or 'it is not the original disc.'}")
    return iso


def detect_retail_iso():
    """Look for the user's Melee disc where first-time setup looks (the ISO folder their Slippi
    Dolphin is set to, shared/routes/setup.py detect_paths) and record it when found.
    -> {'found': bool, 'isoPath', 'slippiPath', 'problem'}; a disc already in use is kept."""
    from shared.routes.setup import detect_paths
    known = retail_iso()
    if known is not None:
        return {'found': True, 'isoPath': str(known), 'slippiPath': None, 'problem': None}
    seen = detect_paths()
    path = seen.get('isoPath')
    if path:
        try:
            known = set_retail_iso(path)
        except PlayError as error:
            logger.warning('Play: could not save the detected Melee ISO: %s', error)
    return {'found': known is not None, 'isoPath': str(known) if known is not None else None,
            'slippiPath': seen.get('slippiPath'), 'problem': seen.get('isoProblem')}


CPU_MESSAGE = "This computer's processor cannot run Nucleus Unlocked: it needs a processor with AVX2."


def ready_client(*, check_update=False):
    """The verified Melee Unlocked folder a launch starts from, once its facts say this
    computer can run it. Raises PlayError saying what to do."""
    if not client.supported():
        raise PlayError(client.unsupported_reason())
    if client.cpu_refused():
        raise PlayError(CPU_MESSAGE)
    try:
        folder = client.require(check_update=check_update)
    except client.ClientError as e:
        raise PlayError(str(e))
    if (client.known_facts(folder) or {}).get('cpu_supported') is False:
        raise PlayError(CPU_MESSAGE)
    return folder


def _seed_settings(folder):
    """The Melee Unlocked folder's own settings, copied into Play's once (shelf.seed_game_settings). A copy
    that fails never stops a game: it then starts with the game's defaults."""
    try:
        shelf.seed_game_settings(folder)
    except OSError:
        logger.warning('Play: the Melee Unlocked settings could not be copied', exc_info=True)


def _account_profile(entry, launcher_dir):
    from play import accounts

    try:
        return accounts.launch_user_dir(entry, launcher_dir=launcher_dir)
    except OSError as e:
        raise PlayError('Play could not prepare its copy of the Slippi account.') from e


def plan(entry, *, extra_args=(), check_update=False):
    """The command for an entry, from the shelf, the Nucleus Unlocked installation and the
    user's disc. Raises PlayError for what the user has to fix first."""
    folder = ready_client(check_update=check_update)
    iso = retail_iso()
    if iso is None:
        raise PlayError(no_iso_message())
    launcher_dir = replays = None
    if entry['id'] == shelf.RETAIL_ID:
        if gates.enabled('unlocked_fighters'):
            shelf.move_legacy_fighters()
        launcher_dir, replays = slippi_folders()
        if launcher_dir and replays and Path(replays).resolve().is_relative_to(Path(launcher_dir).resolve()):
            replays = None
    elif entry['id'] in shelf.BUILTIN_IDS:
        replays = tracker_replay_folder()     # Vanilla: the replays Tracker sees, never the user's account
    user_dir = _account_profile(entry, launcher_dir)
    _seed_settings(folder)
    fighters = shelf.fighters_dir(entry) if gates.enabled('unlocked_fighters') else None
    try:
        options = client.launch_options(client.executable(folder))
        return build_command(
            client_folder=folder, entry=entry, retail_iso=iso, play_root=shelf.play_root(),
            data_dir=shelf.data_dir(entry), user_dir=user_dir, replay_dir=replays,
            fighters_dir=fighters if fighters is not None and fighters.is_dir() else None, options=options,
            extra_args=extra_args, settings_file=(
                shelf.project_profile(entry) / shelf.GAME_SETTINGS_FILE if entry.get('projectKey') else None))
    except client.ClientError as e:
        raise PlayError(str(e))


# --------------------------------------------------------------------------- start and watch

def _sync_sheik_portraits(play_root):
    """The game ships no Nintendo-derived portraits; the app provides Sheik's from
    its own vanilla assets beside the shared settings, never in the client install.
    Refresh only missing/different files atomically; failures must not stop launch.
    """
    from core.config import RESOURCES_DIR, VANILLA_ASSETS_DIR

    portraits = Path(play_root) / 'Portraits'
    failures = []
    for color in ('Nr', 'Re', 'Wh', 'Gr', 'Bu'):
        code = f'PlSk{color}'
        temporary = None
        try:
            source = VANILLA_ASSETS_DIR / 'Sheik' / code / 'csp.png'
            if not source.is_file():
                # Unlocked can launch before first-run setup copies the bundled PNGs.
                source = RESOURCES_DIR / 'utility' / 'assets' / 'vanilla' / 'Sheik' / code / 'csp.png'
            contents = source.read_bytes()
            destination = portraits / f'{code}.png'
            if destination.is_file() and destination.read_bytes() == contents:
                continue
            portraits.mkdir(parents=True, exist_ok=True)
            try:
                with tempfile.NamedTemporaryFile(dir=portraits, prefix=f'.{code}-',
                                                 suffix='.tmp', delete=False) as output:
                    temporary = Path(output.name)
                    output.write(contents)
                temporary.replace(destination)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        except OSError as error:
            failures.append(f'{code}: {error}')
    if failures:
        logger.warning('Play: Sheik portraits could not be copied; continuing launch: %s', '; '.join(failures))


def start(command: LaunchCommand, *, supervise=False):
    """Start the game: detached, from an argument list, never owned (module docstring). Its
    console output goes to `command.console` (written anew each launch) when there is one."""
    for folder in command.make_dirs:
        Path(folder).mkdir(parents=True, exist_ok=True)
    if '--settings-path' in command.args:
        settings = Path(command.args[command.args.index('--settings-path') + 1])
        _sync_sheik_portraits(settings.parent)
    if supervise:
        from shared.play_watch import LinuxWatch

        if command.console is not None:
            Path(command.console).parent.mkdir(parents=True, exist_ok=True)
        return LinuxWatch(command)
    from shared.ingame.boot import start_detached
    own = detached_options()
    if command.console is None:
        return start_detached(command.args, cwd=str(command.cwd), env=command.environment(),
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **own)
    Path(command.console).parent.mkdir(parents=True, exist_ok=True)
    with open(command.console, 'wb') as console:      # the game keeps its own handle
        return start_detached(command.args, cwd=str(command.cwd), env=command.environment(),
                              stdin=subprocess.DEVNULL, stdout=console, stderr=subprocess.STDOUT, **own)


def detached_options(os_name=None) -> dict:
    """What makes a started game outlive the backend, beyond start_detached's own flags: on POSIX a
    session of its own, so a signal sent to the backend's process group (Nucleus closing, a Ctrl+C in
    a development terminal) does not reach the game. Windows needs nothing more (DETACHED_PROCESS)."""
    return {'start_new_session': True} if (os_name or os.name) == 'posix' else {}


def card_work(entry_id, work=None):
    """The card's own data folder. A redirected card or data folder has no reportable files."""
    try:
        expected = shelf.play_root().resolve() / shelf.DATA_DIR / entry_id
        if expected.resolve() == expected and (work is None or work.resolve() == expected):
            return expected
    except (OSError, RuntimeError):
        pass
    return None


def card_file(work, path, *, since=None):
    """Accept a regular, unlinked file directly inside this working folder."""
    if work is None or path is None:
        return None
    path = Path(path)
    try:
        if path.parent != work or path.is_symlink() or path.resolve() != work.resolve() / path.name:
            return None
        facts = path.stat()
        if stat.S_ISREG(facts.st_mode) and facts.st_nlink == 1 and (since is None or facts.st_mtime >= since):
            return path
    except (OSError, RuntimeError):
        pass
    return None


def crash_file(working_dir: Path, since: float):
    """The crash report the game left in its working folder after `since`, or None."""
    working_dir = Path(working_dir)
    for name in (CRASH_FILE, CRASH_DUMP):
        if path := card_file(working_dir, working_dir / name, since=since - 1.0):
            return path
    return None


_TAIL_BYTES = 64 * 1024
_MAX_DETAIL = 300
# Error headers from the client's host_exit and crash_report, and explicit launch refusals
# from its option parser and disc setup. Routine logs also use words like "fails" and "refused".
_FAILURE_LINE = re.compile(
    r'^(?:\[game\]\s+)?(?:fatal(?: error)?:|crash:|exception(?: text)?:|refus(?:al|ed):|'
    r'assert(?:ion)?(?: failed)?:|assertion .*\bfailed[.!]?$|'
    r'(?:unhandled|uncaught)(?: C\+\+)? exception\b|terminate called after throwing\b|'
    r'game stopped at\b|unknown option\b|cannot (?:open ISO|play replay)\b|'
    r'Sys generation failed:|This Melee disc is modded\b|'
    r"Some of (?:Melee|Nucleus) Unlocked's files are missing\b|"
    r'--vanilla-only requires an unmodified Melee\b)', re.IGNORECASE,
)
_RUN_START = re.compile(r'^(?:(?:Melee|Nucleus) Unlocked \d|dialogs:)', re.IGNORECASE)


def _tail_lines(path):
    """The last lines of a text file the game wrote (at most _TAIL_BYTES), or []."""
    if path is None:
        return []
    try:
        with open(path, 'rb') as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - _TAIL_BYTES - 1))
            raw = stream.read(_TAIL_BYTES + 1)
            if size > _TAIL_BYTES:
                raw = raw.partition(b'\n')[2]  # ignore a line cut by the byte limit
    except OSError:
        return []
    return [line.strip() for line in raw.decode('utf-8', 'replace').splitlines()]


def _clean_detail(line):
    line = ''.join(ch for ch in line if ch >= ' ').strip().rstrip('.')
    line = re.sub(r',? version [0-9][\w.\-]*$', '', line)          # "FATAL: ..., version 1.0.6"
    if line.upper().startswith('FATAL:'):
        line = line[6:].strip()
    return line[:_MAX_DETAIL] or None


def failure_detail(*, console=None, log=None, crash=None):
    """Find the reason in the crash file, then look for an explicit error in the console or log."""
    if crash is not None and Path(crash).suffix == '.txt':
        for line in _tail_lines(crash):
            if line and not line.lower().startswith('stack'):
                if detail := _clean_detail(line):
                    return detail
    for source in (console, log):
        for line in reversed(_tail_lines(source)):
            if _RUN_START.match(line):  # the client can append when log rotation fails
                break
            if _FAILURE_LINE.match(line) and (detail := _clean_detail(line)):
                return detail
    return None


def describe_exit(code, crashed=False, *, detail=None, folder=None, replay=False):
    """(outcome, message) for how a session ended. `detail` is failure_detail's line, `folder`
    the working folder the log and crash files are in, `replay` true for the replay viewer."""
    where = f'in {folder}' if folder else 'in its data folder'
    said = f': {detail}' if detail else ''
    if code == EXIT_FATAL:
        return 'fatal', f'The game stopped on an error{said}. The log is {where}.'
    log_note = '' if detail else ' Its log has no error line.'
    # POSIX signals are small negative return codes. Windows statuses can be signed or unsigned.
    if code is not None and (code < -255 or code >= 0x80000000 or code in _WINDOWS_CRASH_REASONS):
        status = code & 0xFFFFFFFF
        reason = _WINDOWS_CRASH_REASONS.get(status)
        label = f'{reason}, ' if reason else ''
        return 'crashed', f'The game stopped unexpectedly ({label}code 0x{status:08X}){said}.{log_note}'
    if crashed:
        return 'crashed', f'The game crashed{said}.{log_note}'
    if code is None:
        return 'quit', 'Closed.'
    if code < 0:
        # POSIX: the game was ended by a signal (11 a bad memory access, 4 an instruction this processor
        # lacks, 6 an abort, 9 or 15 ended from outside).
        return 'crashed', f'The game stopped unexpectedly (signal {-code}){said}.{log_note}'
    if code in (EXIT_QUIT, EXIT_REPLAY_CLOSED):
        return 'quit', 'Closed.'
    if code == EXIT_CANNOT_OPEN:
        if replay:
            return 'disc_error', f'The game could not open the replay{said}.'
        return 'disc_error', (f'The game could not open the disc{said}. Check that your Melee ISO is still '
                              'where Nucleus expects it (Settings > Files & setup > Vanilla ISO).')
    if code == EXIT_REFUSED:
        if detail and detail.lower().startswith('unknown option'):
            return 'refused', (f'The game did not accept how Nucleus started it ({detail}). '
                               'This Nucleus Unlocked may be older than this SSBM Nucleus: update it.')
        if detail:
            return 'refused', f'The game refused to start this disc{said}.'
        return 'refused', f'The game refused to start this disc. The log {where} says why.'
    if code == EXIT_NO_AVX2:
        return 'cpu', CPU_MESSAGE
    return 'stopped', f'The game stopped with code {code}{said}. Its log is {where}.'


def session_of(pid, os_name=None):
    """POSIX: the session the live process `pid` is in (a game Play started leads one of its own,
    launch.detached_options, and the copy it starts on a restart stays in it). None on Windows, or
    when the process is gone."""
    if (os_name or os.name) != 'posix':
        return None
    try:
        return os.getsid(pid)
    except OSError:
        return None


def find_successor(pid, exe_name, since, *, session=None, session_of=session_of):
    """The copy of the game a closing one started (a restart): same program, started after the
    session began, and its parent the closing process. On POSIX the copy has another parent as soon
    as the closing one exits, so there a process in the game's own `session` (other than the closing
    one) counts as well. None when there is none."""
    import psutil
    candidates = []
    for process in psutil.process_iter(['pid', 'ppid', 'name', 'create_time']):
        info = process.info
        if (info.get('name') or '').lower() != exe_name.lower() or (info.get('create_time') or 0) < since - 1.0:
            continue
        if info.get('ppid') == pid:
            return process
        if session is not None and info.get('pid') != pid and session_of(info.get('pid')) == session:
            candidates.append(process)
    # Several quick restarts can be waiting to be reaped. Read their statuses in launch order.
    return min(candidates, key=lambda process: (process.info['create_time'], process.pid), default=None)


def _wait_popen(proc, should_stop, poll):
    while True:
        code = proc.poll()
        if code is not None:
            return code
        if should_stop():
            return None
        time.sleep(poll)


def _wait_psutil(process, should_stop, poll):
    """Wait for a process Nucleus did not start (psutil): its exit code, or None when that is
    not known (it ended between two waits, or its pid now names another process)."""
    import psutil
    while True:
        try:
            code = process.wait(timeout=poll)
            # psutil returns an IntEnum for POSIX signals. Session records require a plain integer.
            return int(code) if code is not None else None
        except psutil.TimeoutExpired:
            if should_stop():
                return None
            still = getattr(process, 'is_running', None)     # also false once the pid is reused
            if still is not None and not still():
                return None
        except psutil.NoSuchProcess:
            return None


def watch(proc, *, exe_name, working_dir, since, on_running=None, should_stop=lambda: False,
          poll=0.5, successor=None, successor_grace=1.5, linux_session=None):
    """Wait for a session to end, following the game across its own restarts. `proc` is the
    Popen that started it, or a psutil process found again after a restart of Nucleus.
    Returns {exitCode, relaunched, crashFile, stoppedWatching}. `successor` defaults to
    find_successor, looked up when called (so a stand-in for it is the one used)."""
    if successor is None:
        # The session is read now, while the game runs; a game Play started leads it. A session
        # shared with Nucleus itself (a game some other way started) is never searched.
        own = linux_session if linux_session is not None else session_of(proc.pid)
        if own is not None and own == session_of(os.getpid()):
            own = None
        # find_successor is looked up when called, and called as before where there is no session.
        successor = lambda closing, name, began: (  # noqa: E731
            find_successor(closing, name, began) if own is None
            else find_successor(closing, name, began, session=own))
    relaunched = 0
    pid = proc.pid
    ours = hasattr(proc, 'poll')
    if ours:
        code = _wait_popen(proc, should_stop, poll)
    else:
        code = _wait_psutil(proc, should_stop, poll)
    # A game found again after a restart of the backend may exit with no code and have restarted all the same.
    while code == 0 or (code is None and not ours and os.name == 'posix' and not should_stop()):
        # A restart: the closing game started its copy before it exited.
        deadline = time.time() + successor_grace
        follow = successor(pid, exe_name, since)
        while follow is None and time.time() < deadline:
            time.sleep(0.25)
            follow = successor(pid, exe_name, since)
        if follow is None:
            break
        relaunched += 1
        pid = follow.pid
        logger.info('Play: the game restarted itself (pid %s)', pid)
        if on_running is not None:
            on_running(pid)
        ours = False
        code = _wait_psutil(follow, should_stop, poll)
    stopped = should_stop()
    found = crash_file(working_dir, since)
    return {'exitCode': code, 'relaunched': relaunched, 'crashFile': found, 'stoppedWatching': stopped}


def _session_settings(entry_id, *, starting=False):
    """Bridge the client's coupled settings and catalog paths for a project session."""
    if entry_id:
        # The settings window and game both reserve _starting and run as a
        # single play_launch job. Keep seeding and writeback in that discipline.
        with _starting, shelf.locked():
            entry = shelf.find(entry_id)
            if entry and entry.get('projectKey'):
                session_settings.sync(shelf.project_profile(entry), shelf.game_settings_file(), starting=starting)


def _project_settings_file(entry_id):
    entry = shelf.find(entry_id)
    if entry and entry.get('projectKey'):
        profile = shelf.project_profile(entry)
        if (profile / shelf.SETTINGS_SESSION_FILE).is_file():
            return profile / shelf.GAME_SETTINGS_FILE
    return None


def game_settings_file():
    """Select the settings in use, under the shelf lock."""
    # The marker spans staging through exit writeback. The job can precede running.json,
    # and running.json can outlive the job when Nucleus stops watching.
    job = jobs.active_job(LAUNCH_KIND)
    if job is not None and job.params.get('target') == shelf.TARGET_MU:
        project = _project_settings_file(job.params.get('entryId'))
        if project is not None:
            return project
    record = shelf.read_json(running_file(), {})
    return _project_settings_file(record.get('entryId')) or shelf.game_settings_file()


def _import_game_settings(folder):
    try:
        shelf.seed_game_settings(folder, write_lock=session_settings.settings_write_lock)
    except session_settings.SettingsLockBusy as exc:
        raise PlayError('The game is saving. Try again.', 409) from exc


def _save_audio(path, changes):
    try:
        return session_settings.write_audio(path.resolve(), changes)
    except session_settings.SettingsLockBusy as exc:
        raise PlayError('The game is saving. Try again.', 409) from exc
    except OSError as exc:
        logger.warning('Play: could not save %s', path, exc_info=True)
        raise PlayError('Could not save the game settings.', 500) from exc


def game_audio(changes=None):
    """Read the live settings and save to shared as well as the project's launch copy."""
    if changes is None:
        with shelf.locked():
            return session_settings.read_audio(game_settings_file())

    # Client verification takes its own locks and can call back into the shelf.
    folder = client.configured() if not shelf.game_settings_file().exists() else None
    with shelf.locked():
        shared = shelf.game_settings_file()
        active = game_settings_file()
        if active == shared:
            _import_game_settings(folder)
            return _save_audio(shared, changes).response

        project_write = _save_audio(active, changes)
        try:
            _import_game_settings(folder)
            shared_write = _save_audio(shared, changes)
        except (PlayError, shelf.ShelfError, OSError) as exc:
            detail = str(exc) if isinstance(exc, (PlayError, shelf.ShelfError)) else 'Could not access the shared settings.'
            raise PlayError(f'Saved to the project. The shared save failed. {detail}',
                            getattr(exc, 'status', 500)) from exc

        try:
            session_settings.record_baseline(active.parent, project_write, shared_write)
        except (OSError, ValueError):
            logger.warning('Play: could not update the project settings baseline', exc_info=True)
            return {**project_write.response,
                    'warning': "Your change was saved. Closing the project's game may restore the earlier value."}
        return project_write.response


def run_session(job, command: LaunchCommand, *, entry_id, check_disc=None):
    """The play_launch job: check the disc, start the game, watch it, say how it ended."""
    job.progress(None, 'Starting...', phase='launching', entryId=entry_id)
    if check_disc is not None:
        job.progress(None, 'Checking your Melee disc...', phase='launching')
        check_disc()
    since = time.time()
    _session_settings(entry_id, starting=True)
    from play import portrait_link
    portrait_entry = None
    if entry_id and entry_id != shelf.VANILLA_ID and client.mentions(Path(command.args[0]), (portrait_link.NONCE_HEADER,)):
        entry = shelf.find(entry_id)
        if entry:
            portrait_entry = entry_id if entry.get('projectKey') else shelf.RETAIL_ID
    with portrait_link.open_session(portrait_entry) as credentials:
        if credentials:
            command = replace(command, env_set={**command.env_set, **credentials})
        try:
            proc = start(command, supervise=True) if sys.platform == 'linux' else start(command)
        except Exception:
            _session_settings(entry_id)
            raise
        return follow_session(job, proc, command, entry_id=entry_id, since=since)


def follow_session(job, proc, command: LaunchCommand, *, entry_id, since, supervisor=None):
    """Watch a started (or re-attached) game until it ends, with running.json naming it all the
    while, and say how it ended."""
    worker = None
    if sys.platform == 'linux':
        from shared.play_watch import LinuxWatch

        if isinstance(proc, LinuxWatch):
            worker = proc
    if worker:
        supervisor = worker.supervisor

    def running(pid, identity=None):
        job.progress(None, 'Running', phase='running', pid=pid)
        if supervisor is not None:
            noted = remember_running(job.params, pid, identity=identity, supervisor=supervisor, since=since)
        else:
            noted = remember_running(job.params, pid)
        process = _session_process(noted)
        if session is not None and card_work(entry_id, command.cwd) is not None:
            if process:
                session['process'] = process
            remember_session(command.cwd, session)
        return process

    session = None
    first = worker.process if worker else None
    pid = first['pid'] if first else proc.pid
    logger.info('Play: watching %s (pid %s) for %s', Path(command.args[0]).name, pid, entry_id or 'settings')
    process = running(pid, first)
    entry = shelf.find(entry_id) if entry_id else None
    project_session = entry and entry.get('projectKey')
    if entry_id is not None and card_work(entry_id, command.cwd) is not None:
        from play import crash_report
        session = last_session(command.cwd) if job.params.get('reattached') else None
        if not session or session.get('ended_at') or session.get('target') != shelf.TARGET_MU:
            session = {'started_at': since, 'target': shelf.TARGET_MU, 'game': crash_report.game_facts(),
                       'app_version': crash_report.app_version()}
        if process:
            session['process'] = process
        remember_session(command.cwd, session)
    # Keep Linux sessions available for reattachment after the watcher stops.
    # Project sessions also keep their marker until their settings are merged back.
    keep_running = bool(project_session or supervisor)
    try:
        if worker:
            code, relaunched = None, 0
            for event in worker.events(job.should_stop, 0.5):
                if 'process' in event:
                    relaunched += 1
                    running(event['process']['pid'], event['process'])
                else:
                    code = event['exitCode']
            ended = {'exitCode': code, 'relaunched': relaunched, 'crashFile': crash_file(command.cwd, since),
                     'stoppedWatching': code is None}
        else:
            anchor = same_process(**supervisor) if supervisor else None
            ended = watch(proc, exe_name=Path(command.args[0]).name, working_dir=command.cwd, since=since,
                          on_running=running, should_stop=job.should_stop,
                          linux_session=session_of(anchor.pid) if anchor else None)
        if ended['stoppedWatching']:
            return {'outcome': 'unwatched', 'exitCode': None, 'crashed': False, 'relaunched': ended['relaunched'],
                    'message': 'Nucleus stopped watching the game; it keeps running.'}
        if project_session:
            _session_settings(entry_id)
        keep_running = False
        result = session_result(command, ended, entry_id=entry_id, since=since)
        logger.info('Play: %s ended: %s (exit %s)', entry_id or 'settings', result['outcome'], result['exitCode'])
        if session is not None and card_work(entry_id, command.cwd) is not None:
            remember_session(command.cwd, {**session, 'ended_at': time.time(), 'result': result})
        return result
    finally:
        if not keep_running:
            forget_running()


def session_result(command: LaunchCommand, ended, *, entry_id, since=None, for_report=False):
    """The play_launch result for a session `watch` saw end."""
    code = ended['exitCode']
    work = command.cwd
    if entry_id is not None and card_work(entry_id, work) is None:
        work = None
    crash = card_file(work, ended['crashFile'])
    recorded = ended.get('outcome')
    crashed = crash is not None or (recorded == 'crashed' and (code is None or code >= 0))
    reported = code is None and (recorded == 'fatal' or (recorded is None and crash is not None and reported_error(crash)))
    detail = None
    if code not in (None, EXIT_QUIT, EXIT_REPLAY_CLOSED, EXIT_NO_AVX2) or crashed or (for_report and code is None):
        detail = failure_detail(console=card_file(work, command.console, since=since),
                                log=card_file(work, _log_file(command), since=since),
                                crash=card_file(work, command.cwd / CRASH_FILE, since=since)
                                if crashed or code == EXIT_FATAL else None)
    outcome, message = describe_exit(EXIT_FATAL if reported else code, crashed, detail=detail,
                                     folder=None if for_report else str(command.cwd), replay=command.replay)
    if for_report and outcome == 'quit' and detail:
        message = f'The game closed. Its log reports: {detail}.'
    return {'outcome': outcome, 'exitCode': code, 'message': message, 'crashed': outcome == 'crashed',
            'relaunched': ended['relaunched'], 'detail': detail}


def reported_error(crash) -> bool:
    """Whether a crash file is the game's own report of an error it stopped on (it starts with
    ``FATAL:``, what the game exits 70 for) and not a crash. Asked only when the exit code is not
    known: on POSIX, for a game this process is not the parent of (module docstring)."""
    if crash is None or Path(crash).suffix != '.txt':
        return False
    for line in _tail_lines(crash):
        if line:
            return line.upper().startswith('FATAL:')
    return False


def _log_file(command: LaunchCommand):
    """The --log-file a command names, or None."""
    args = list(command.args)
    if '--log-file' in args and args.index('--log-file') + 1 < len(args):
        return Path(args[args.index('--log-file') + 1])
    return None


# --------------------------------------------------------------------------- across a restart of Nucleus

RUNNING_FILE = 'running.json'
LAST_SESSION_FILE = 'last-session.json'
#: The session keys running.json keeps: which card's game it is (entryId), or which other window.
_SESSION_KEYS = ('entryId', 'replay', 'settingsWindow')
#: How far apart two readings of one process's start time may be (psutil reads the same number each time).
SAME_START = 0.01
_OUTCOMES = frozenset({'fatal', 'crashed', 'quit', 'disc_error', 'refused', 'cpu', 'stopped'})
_VERSION = re.compile(r'[0-9][a-zA-Z0-9.+_-]{0,63}')
_COMMIT = re.compile(r'[0-9a-fA-F]{7,64}')
_SESSION_MAX_BYTES = 16 * 1024


def _timestamp(value):
    return type(value) in (int, float) and 0 < value < 253402214400


def _session_process(record):
    if not isinstance(record, dict):
        return None
    pid, created, exe = record.get('pid'), record.get('created'), record.get('exe')
    if (type(pid) is int and 0 < pid <= 0xFFFFFFFF and _timestamp(created)
            and isinstance(exe, str) and 0 < len(exe) <= 4096 and '\0' not in exe):
        return {'pid': pid, 'created': created, 'exe': exe}
    return None


def _version_value(value, pattern=_VERSION):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _validated_session(record):
    if not isinstance(record, dict):
        return None
    start, target = record.get('started_at'), record.get('target')
    if not _timestamp(start) or target not in (shelf.TARGET_MU, shelf.TARGET_DOLPHIN):
        return None
    session = {'started_at': start, 'target': target}
    if target == shelf.TARGET_DOLPHIN:
        return session
    if process := _session_process(record.get('process')):
        session['process'] = process
    game = record.get('game')
    if isinstance(game, dict):
        session['game'] = {
            'version': _version_value(game.get('version')), 'build': _version_value(game.get('build')),
            'commit': _version_value(game.get('commit'), _COMMIT),
            'source': game.get('source') if game.get('source') in ('managed', 'dev') else None,
        }
    session['app_version'] = _version_value(record.get('app_version'))
    end = record.get('ended_at')
    if _timestamp(end) and end >= start:
        session['ended_at'] = end
        result = record.get('result')
        if isinstance(result, dict):
            code, relaunched, outcome = result.get('exitCode'), result.get('relaunched'), result.get('outcome')
            session['result'] = {
                'exitCode': code if type(code) is int and -0x80000000 <= code <= 0xFFFFFFFF else None,
                'relaunched': relaunched if type(relaunched) is int and 0 <= relaunched <= 0xFFFFFFFF else None,
                'outcome': outcome if isinstance(outcome, str) and outcome in _OUTCOMES else None,
            }
    return session


def running_file() -> Path:
    return shelf.play_root() / RUNNING_FILE


def last_session(work: Path):
    """The latest session in this card's working folder, including after Nucleus restarts."""
    path = card_file(work, work / LAST_SESSION_FILE)
    if path is None:
        return None
    try:
        with path.open('rb') as stream:
            data = stream.read(_SESSION_MAX_BYTES + 1)
        if len(data) <= _SESSION_MAX_BYTES:
            return _validated_session(json.loads(data))
    except (OSError, ValueError, RecursionError):
        logger.warning('Play: could not read %s', LAST_SESSION_FILE, exc_info=True)
    return None


def remember_session(work: Path, record):
    try:
        if session := _validated_session(record):
            shelf.write_json(work / LAST_SESSION_FILE, session)
    except OSError:
        logger.warning('Play: could not write %s', LAST_SESSION_FILE, exc_info=True)


def _program(path):
    return os.path.normcase(os.path.normpath(str(path)))


def process_facts(pid):
    """(start time, program) of the live process `pid`, or None when it cannot be read."""
    import psutil
    try:
        process = psutil.Process(pid)
        return process.create_time(), process.exe()
    except (psutil.Error, OSError, ValueError):
        return None


def remember_running(params, pid, *, identity=None, supervisor=None, since=None):
    """Write running.json for the game a play_launch job watches now: the session (`params`'
    entryId, or replay / settingsWindow) and the process: pid, start time and program, read
    from the live process. Never stops the watch: a record that cannot be written is logged."""
    try:
        if identity is None:
            facts = process_facts(pid)
            if facts is None:
                return None
            identity = {'pid': int(pid), 'created': facts[0], 'exe': facts[1]}
        record = {key: params.get(key) for key in _SESSION_KEYS if params.get(key) is not None}
        record.update(identity)
        if supervisor is not None:
            record.update(supervisor=supervisor, startedAt=since)
        shelf.write_json(running_file(), record)
        return record
    except Exception:  # noqa: BLE001 - the game plays on; only a restart of Nucleus would lose it
        logger.warning('Play: could not note the running game for a restart', exc_info=True)
        return None


def forget_running():
    """Remove running.json (the watch ended, or what it named is not running any more)."""
    try:
        with shelf.locked():
            running_file().unlink(missing_ok=True)
    except OSError:
        logger.warning('Play: could not remove %s', RUNNING_FILE, exc_info=True)


def same_process(pid, created, exe):
    """The live process `pid` when it is the one recorded: the same start time and the same
    program. None otherwise (it ended, or Windows gave its pid to another program since)."""
    import psutil
    try:
        process = psutil.Process(int(pid))
        if abs(process.create_time() - float(created)) > SAME_START:
            return None
        if _program(process.exe()) != _program(exe):
            return None
        return process if process.is_running() else None
    except (psutil.Error, OSError, ValueError, TypeError):
        return None


def _game_from_marker(record, work):
    """Find the recorded game, or the replacement in its still-live Linux supervisor's session."""
    identity = _session_process(record)
    if identity is None:
        return None
    process = same_process(**identity)
    if process is not None or sys.platform != 'linux':
        return process
    supervisor = _session_process(record.get('supervisor'))
    anchor = same_process(**supervisor) if supervisor else None
    if anchor is None:
        return None
    import psutil

    session = session_of(anchor.pid)
    if session is None or session == session_of(os.getpid()):
        return None
    candidates = []
    for child in anchor.children(recursive=True):
        try:
            created = child.create_time()
            if (created >= identity['created'] and session_of(child.pid) == session
                    and _program(child.exe()) == _program(identity['exe'])
                    and Path(child.cwd()).resolve() == work.resolve()):
                candidates.append((created, child.pid, child))
        except (psutil.Error, OSError):
            continue
    return min(candidates)[-1] if candidates else None


def session_is_running(entry_id, session):
    """Check the recorded identity even if Nucleus no longer has a watching job."""
    if session.get('ended_at'):
        return False
    identity = session.get('process')
    if identity and same_process(**identity):
        return True
    # Older records only had an identity in running.json. A newer marker can also
    # identify a replacement before the watcher has written its new PID.
    try:
        record = shelf.read_json(running_file(), {})
        work = card_work(entry_id)
        return bool(work and record.get('entryId') == entry_id
                    and (identity is None or record.get('startedAt') == session.get('started_at'))
                    and _game_from_marker(record, work))
    except (OSError, shelf.ShelfError):
        return False


def _found_again(record):
    """(process, command, params, label) for the session running.json names when its game is
    still running, else None. The command only says where the game's log, console output and
    crash files are (made from the entry id, never from the record) and the program's name
    (to follow a restart); it is never started."""
    identity = _session_process(record)
    if identity is None:
        return None
    if not client.supported():
        return None
    entry_id = record.get('entryId')
    if entry_id is not None:
        entry = shelf.find(entry_id)
        if entry is None:
            return None
        work = shelf.data_dir(entry)
        log, replay, label = work / LOG_FILE, False, f"Play {entry['name']}"
        params = {'entryId': entry['id'], 'target': shelf.TARGET_MU}
    elif record.get('replay') is True:
        work = shelf.play_root() / shelf.DATA_DIR / REPLAY_WORK_DIR
        log, replay, label = work / LOG_FILE, True, 'Watch a replay'
        params = {'entryId': None, 'replay': True}
    elif record.get('settingsWindow') is True:
        work = shelf.play_root() / shelf.DATA_DIR / SETTINGS_WINDOW_DIR
        log, replay, label = work / SETTINGS_LOG_FILE, False, 'Game settings'
        params = {'entryId': None, 'settingsWindow': True}
    else:
        return None
    process = _game_from_marker(record, work)
    if process is None:
        return None
    command = LaunchCommand(args=[identity['exe'], '--log-file', str(log)], cwd=work, console=work / CONSOLE_FILE,
                            replay=replay)
    return process, command, {**params, 'reattached': True}, label


def reattach():
    """At startup (app.py, after the job recovery): when the game an earlier run of Nucleus was
    watching is still running, a play_launch job watches it again (module docstring). Returns
    that job's id, or None, and then running.json is dropped."""
    record = shelf.read_json(running_file(), {}) if running_file().exists() else {}
    if not record:
        return None
    try:
        found = _found_again(record)
    except Exception:  # noqa: BLE001 - never blocks startup: the record is dropped
        logger.warning('Play: the game left running could not be checked', exc_info=True)
        found = None
    if found is None:
        logger.info('Play: the game the last run was watching is not running any more')
        try:
            _session_settings(record.get('entryId'))
        except OSError:
            logger.warning('Play: could not recover the project’s shared settings', exc_info=True)
        else:
            forget_running()
        return None
    process, command, params, label = found
    started = record.get('startedAt')
    since = float(started if _timestamp(started) else record['created'])
    supervisor = _session_process(record.get('supervisor')) if sys.platform == 'linux' else None
    logger.info('Play: %s is still running (pid %s); watching it again', label, process.pid)

    def run(job):
        result = follow_session(job, process, command, entry_id=params['entryId'], since=since, supervisor=supervisor)
        return {**result, 'reattached': True}
    return jobs.start(LAUNCH_KIND, run, label=label, single=True, params=params)


@_one_start
def launch(entry_id, *, target=None, slippi_path=None):
    """Start a play_launch job for a shelf entry. Returns the job id. Raises PlayError,
    managed.UpdateRequired or jobs.JobBusy."""
    entry = shelf.get(entry_id)
    target = target or entry.get('lastTarget') or entry.get('defaultTarget') or shelf.TARGET_MU
    targets = entry.get('targets') or {}
    if target not in targets:
        raise PlayError('That game cannot be played there.')
    if not targets[target].get('available'):
        raise PlayError(targets[target].get('reason') or 'That game cannot be played there.')
    if target == shelf.TARGET_DOLPHIN:
        return _launch_dolphin(entry, slippi_path)
    command = plan(entry, check_update=True)
    iso = retail_iso()
    with shelf.locked():
        _still_the_same_files(entry)
        job_id = jobs.start(LAUNCH_KIND, lambda job: run_session(job, command, entry_id=entry['id'],
                                                                 check_disc=lambda: check_retail_iso(iso)),
                            label=f"Play {entry['name']}", single=True,
                            params={'entryId': entry['id'], 'target': target})
    shelf.update(entry['id'], last_target=target)
    return job_id


def _still_the_same_files(entry):
    """Under the shelf lock, just before a game starts: refuse when a replace swapped the
    entry's files since its command was made (shelf.replace refuses, under the same lock, once
    the game is running, so the two never cross)."""
    if shelf.folder_of(entry['id']) != shelf.files_folder(entry):
        raise PlayError('This game changed on the shelf just now. Press Play again.', 409)


def dolphin_command(slippi_path, disc):
    """The user's own Slippi Dolphin booting `disc`: the same program and arguments as the
    Dolphin play Nucleus already has (shared.ingame.boot.launch_real), started with the
    game environment."""
    if not slippi_path:
        raise PlayError('Choose your Slippi Dolphin folder to play in Dolphin.')
    try:
        folder = client.local_path(slippi_path)
    except client.ClientError as e:
        raise PlayError(f'Your Slippi Dolphin folder cannot be used: {e}')
    from shared.ingame.boot import resolve_dolphin
    try:
        exe, _ = resolve_dolphin(str(folder))
    except Exception as e:  # noqa: BLE001 - resolve_dolphin says what is missing
        raise PlayError(f'Slippi Dolphin was not found there: {e}')
    exe = Path(exe)
    return LaunchCommand(args=[str(exe), '-e', str(disc)], cwd=exe.parent, env_unset=(), console=None)


def _launch_dolphin(entry, slippi_path):
    """Hand the retail disc to the user's own Slippi Dolphin."""
    disc = retail_iso()
    if disc is None:
        raise PlayError(no_iso_message())
    command = dolphin_command(slippi_path, disc)

    def run(job):
        job.progress(None, 'Starting Dolphin...', phase='launching', entryId=entry['id'])
        since = time.time()
        start(command)
        if work := card_work(entry['id']):
            remember_session(work, {'started_at': since, 'target': shelf.TARGET_DOLPHIN})
        return {'outcome': 'started', 'exitCode': None, 'crashed': False, 'relaunched': 0,
                'message': 'Started in Dolphin.'}

    with shelf.locked():
        _still_the_same_files(entry)
        job_id = jobs.start(LAUNCH_KIND, run, label=f"Play {entry['name']} in Dolphin", single=True,
                            params={'entryId': entry['id'], 'target': shelf.TARGET_DOLPHIN})
    shelf.update(entry['id'], last_target=shelf.TARGET_DOLPHIN)
    return job_id


REPLAY_NO_PLAYBACK = ('This Nucleus Unlocked cannot play replays: its folder has no SysPlayback folder. '
                      'Update Nucleus Unlocked.')
REPLAY_SUFFIXES = ('.slp', '.slpz')
REPLAY_SPEEDS = ('1', '0.5', '0.25', '0.2', '0.1')


def replay_status():
    """Whether a replay can start, and the speed choices the installed viewer accepts."""
    try:
        folder = ready_client()
        exe = client.executable(folder)
    except (PlayError, client.ClientError) as e:
        return {'available': False, 'reason': str(e)}
    if not client.sys_directory(folder, playback=True).is_dir():
        return {'available': False, 'reason': REPLAY_NO_PLAYBACK}
    if retail_iso() is None:
        return {'available': False, 'reason': no_iso_message()}
    speeds = REPLAY_SPEEDS if client.REPLAY_SPEED_OPTION in client.launch_options(exe) else ()
    return {'available': True, 'reason': None, 'replay_speeds': speeds}


def checked_replay(path) -> Path:
    """The replay `path` names, once it is one Tracker indexed (the rule /replays/watch uses),
    on this computer, a .slp or .slpz file, and within slp_meta's size and shape checks (slp_guard's
    first step). Raises PlayError."""
    if not isinstance(path, str) or not path.strip():
        raise PlayError('Say which replay to watch.')
    from tracker.store import indexer, slp_meta
    from tracker.store.games import _validate_indexed_path
    conn = indexer.connect()
    try:
        indexed = _validate_indexed_path(conn, path)
    finally:
        conn.close()
    if not indexed:
        raise PlayError('That replay is not in Tracker.', 404)
    try:
        replay = client.local_path(indexed, what='replay')
    except client.ClientError as e:
        raise PlayError(f"That replay can't be opened here: {e}")
    if replay.suffix.lower() not in REPLAY_SUFFIXES or not replay.is_file():
        raise PlayError('That is not a replay file.')
    why = slp_meta.peppi_refusal(str(replay))
    if why:
        raise PlayError(f'That replay cannot be played: {why}.')
    return replay


def _clear_recordings(folder: Path):
    """The viewer's own recordings from earlier replays (only replay files in _replay/Replays)."""
    if not folder.is_dir():
        return
    for item in folder.iterdir():
        if item.is_file() and item.suffix.lower() in REPLAY_SUFFIXES:
            try:
                item.unlink()
            except OSError:
                pass


@_one_start
def watch_replay(path, *, extra_args=()):
    """Start a play_launch job that plays a Tracker replay in Melee Unlocked's replay viewer.
    Returns the job id. Raises PlayError, managed.UpdateRequired or jobs.JobBusy."""
    folder = ready_client(check_update=True)
    if not client.sys_directory(folder, playback=True).is_dir():
        raise PlayError(REPLAY_NO_PLAYBACK)
    iso = retail_iso()
    if iso is None:
        raise PlayError(no_iso_message())
    replay = checked_replay(path)
    from tracker.store import slp_meta, slpz
    try:
        plain = slpz.playable(str(replay))      # clients from before .slpz play it too
    except (OSError, slp_meta.SlpParseError) as e:
        raise PlayError(f'That replay cannot be played: {e}.')
    _seed_settings(folder)
    try:
        command = replay_command(client_folder=folder, replay=plain, retail_iso=iso, play_root=shelf.play_root(),
                                 options=client.launch_options(client.executable(folder)),
                                 extra_args=extra_args)
    except client.ClientError as e:
        raise PlayError(str(e))

    def run(job):
        _clear_recordings(command.cwd / 'Replays')
        return run_session(job, command, entry_id=None, check_disc=lambda: check_retail_iso(iso))
    return jobs.start(LAUNCH_KIND, run, label=f'Watch {replay.name}', single=True,
                      params={'entryId': None, 'replay': True, 'file': replay.name})


@_one_start
def open_settings_window():
    """Start a play_launch job that shows the game's own settings window. Returns the job id."""
    folder = ready_client()
    _seed_settings(folder)
    launcher_dir, _ = slippi_folders()
    try:
        command = settings_window_command(
            client_folder=folder, play_root=shelf.play_root(),
            user_dir=_account_profile({'id': shelf.RETAIL_ID}, launcher_dir),
            options=client.launch_options(client.executable(folder)))
    except client.ClientError as e:
        raise PlayError(str(e))
    return jobs.start(LAUNCH_KIND, lambda job: run_session(job, command, entry_id=None),
                      label='Game settings', single=True, params={'entryId': None, 'settingsWindow': True})


def running_entry():
    """The entry id of the game running now (None when the settings window or nothing is)."""
    job = jobs.active_job(LAUNCH_KIND)
    return None if job is None else job.params.get('entryId')
