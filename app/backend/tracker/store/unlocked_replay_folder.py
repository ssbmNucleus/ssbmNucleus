"""The replay folder a player chose in Nucleus Unlocked's own settings, read the way the game reads it.

The game's settings (Game > Replays) save ``replay_folder <absolute UTF-8 path>`` and
``replay_month_folders <0 or 1>`` in its port-settings.ini. A saved folder takes precedence over the
``--replay-dir`` the game was started with, so Tracker lists it as a replay source of its own
(identity.replay_folders, which the scan and its ten-minute loop read). Month folders need nothing here:
Tracker reads subfolders. Only that one key is taken from the file.

The files are the ones the game is given as its settings file (``--settings-path``):
  * Play's shared one in the Play folder (play/shelf.GAME_SETTINGS_FILE) and each project game's own copy
    in its profile (play/session_settings.py), while Play is in this build;
  * a standalone start's, the game started outside Nucleus (``standalone_settings_file``), on every
    computer: Tracker is on all of them.

The rules follow the game's (settings_file.cpp in the client: read_setting and check_replay_folder).
Nothing here starts the game: Tracker runs without it.
  * The last ``replay_folder`` line wins. Its value is the rest of the line after the key and any
    spaces or tabs; only the CR of a CRLF line end comes off its end.
  * An empty value is the launch folder: nothing to add.
  * A value the game refuses is ignored, as the game ignores it: a line break, a relative or
    drive-relative path, a character Windows forbids after the drive, a network folder.
  * A folder on a drive that is not there right now is skipped until the drive is back.
  * A settings file that is not a regular file, or is bigger than MAX_SETTINGS_BYTES, is skipped.
Where they part, rarely: a ``\\\\?\\`` path the game takes is refused by Tracker's path gate; on POSIX
that gate trims trailing spaces and refuses a tab; a Ctrl-Z byte ends the file for the game's Windows
text-mode read but not here; a Linux mount point holding a non-breaking space is split there; a relative
LOCALAPPDATA or XDG_DATA_HOME is skipped where the game resolves it against its start folder.
"""

import ntpath
import os
import posixpath
import re
import stat
import string
import subprocess
import sys
from pathlib import Path

from core import gates

KEY = 'replay_folder'
SETTINGS_FILE = 'port-settings.ini'
#: The largest settings file read. The game's own is a few hundred bytes; anything bigger is skipped.
MAX_SETTINGS_BYTES = 1 << 20
#: The client's own data folder for a standalone start (product_identity.h kDataFolder / kDataFolderUnix).
STANDALONE_FOLDER = 'Nucleus Client'
#: What the game's ``file >> key`` skips before a key, and ends it with (C isspace).
_SPACE = ' \t\n\v\f\r'
#: Characters Windows refuses in a path after its drive.
_FORBIDDEN = frozenset('<>:"|?*')
#: GetDriveTypeW answers the game treats as "not usable now": unknown, no root (an unplugged drive), remote.
_DRIVE_UNKNOWN, _DRIVE_NO_ROOT_DIR, _DRIVE_REMOTE = 0, 1, 4
#: Linux mount types the game treats as network folders (is_network_mount).
_NETWORK_TYPES = frozenset({'nfs', 'nfs4', 'cifs', 'smb3', '9p', 'afs', 'ceph', 'autofs', 'fuse.sshfs',
                            'fuse.gvfsd-fuse', 'fuse.davfs'})
MOUNT_TABLE = '/proc/self/mounts'
LINUX = sys.platform.startswith('linux')
MAC = sys.platform == 'darwin'


# --------------------------------------------------------------------------- where

def standalone_settings_file(env=None, platform=None):
    """The settings file a start outside Nucleus uses, resolved from the environment as the client resolves
    it when it starts, or None where it cannot be told:
      * Windows, a double-click: ``%LOCALAPPDATA%\\Nucleus Client`` (standalone_launch_win.h data_dir,
        disc_memory.h standalone_dir, plain_start_args);
      * Linux, Nucleus.sh: ``$XDG_DATA_HOME/Nucleus Client`` when XDG_DATA_HOME is an absolute path, else
        ``$HOME/.local/share/Nucleus Client``;
      * macOS, a Finder start (mac/full_launch.h): ``$XDG_DATA_HOME/melee-unlocked/User/Slippi`` when
        XDG_DATA_HOME is set, else ``~/Library/Application Support/Melee Unlocked/User/Slippi``.
    A relative folder is left out: it depends on the folder the game was started in."""
    env = os.environ if env is None else env
    platform = sys.platform if platform is None else platform
    if platform == 'win32':
        local = env.get('LOCALAPPDATA') or ''
        return ntpath.join(local, STANDALONE_FOLDER, SETTINGS_FILE) if ntpath.isabs(local) else None
    data, home = env.get('XDG_DATA_HOME') or '', env.get('HOME') or ''
    if platform == 'darwin':
        if data:
            folder = posixpath.join(data, 'melee-unlocked') if posixpath.isabs(data) else None
        else:
            folder = posixpath.join(home, 'Library', 'Application Support', 'Melee Unlocked') \
                if posixpath.isabs(home) else None
        return posixpath.join(folder, 'User', 'Slippi', SETTINGS_FILE) if folder else None
    if posixpath.isabs(data):
        return posixpath.join(data, STANDALONE_FOLDER, SETTINGS_FILE)
    if posixpath.isabs(home):
        return posixpath.join(home, '.local', 'share', STANDALONE_FOLDER, SETTINGS_FILE)
    return None


def settings_files():
    """The settings files the game is given: Play's shared one, each project game's own copy, then a
    standalone start's."""
    files = []
    if gates.enabled('play'):
        from play import shelf
        files.append(shelf.game_settings_file())
        try:
            entries = shelf.entries()
        except shelf.ShelfError:
            entries = []
        for entry in entries:
            if entry.get('projectKey'):
                try:
                    files.append(shelf.project_profile(entry) / shelf.GAME_SETTINGS_FILE)
                except shelf.ShelfError:
                    continue
    standalone = standalone_settings_file()
    if standalone:
        files.append(Path(standalone))
    return files


def read_settings(path):
    """A settings file's bytes, or None when it is not a regular file of at most MAX_SETTINGS_BYTES or cannot
    be read: skipped quietly, as a missing file is. A link or junction the player made is followed, as the
    game follows it."""
    # O_NONBLOCK: a FIFO in its place answers at once instead of waiting for a writer, and is then refused.
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    with os.fdopen(fd, 'rb') as stream:
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SETTINGS_BYTES:
                return None
            data = stream.read(MAX_SETTINGS_BYTES + 1)       # it may have grown since fstat
        except OSError:
            return None
    return data if len(data) <= MAX_SETTINGS_BYTES else None


def saved_folders():
    """Each folder those files name that the game saves to now, in that order, once each."""
    found = []
    for path in settings_files():
        data = read_settings(path)
        if data is None:
            continue
        folder = game_folder(saved_value(data))
        if folder and folder not in found:
            found.append(folder)
    return found


# --------------------------------------------------------------------------- the key

def _settings_lines(text):
    """(key, rest of its line) pairs as the game reads them: ``file >> key`` then ``getline``."""
    i, end = 0, len(text)
    while True:
        while i < end and text[i] in _SPACE:
            i += 1
        if i >= end:
            return
        j = i
        while j < end and text[j] not in _SPACE:
            j += 1
        stop = text.find('\n', j)
        stop = end if stop < 0 else stop
        yield text[i:j], text[j:stop]
        i = stop + 1


def saved_value(data):
    """The ``replay_folder`` value the game loads from a settings file's bytes; '' for none."""
    text = data.decode('utf-8', errors='surrogateescape')
    if os.name == 'nt':
        text = text.replace('\r\n', '\n')       # the game opens the file in text mode
    value = ''
    for key, rest in _settings_lines(text):
        if key == KEY:
            value = rest.lstrip(' \t')
            if value.endswith('\r'):
                value = value[:-1]
    return value


# --------------------------------------------------------------------------- the game's check

def game_folder(value):
    """`value` when the game saves replays there now, else None."""
    if not value or '\r' in value or '\n' in value or '\0' in value:
        return None
    usable = _windows_folder(value) if os.name == 'nt' else _posix_folder(value)
    return value if usable else None


def drive_type(root):
    """GetDriveTypeW for a drive root such as ``D:\\``."""
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(root)


def _windows_folder(value):
    if any('\udc80' <= ch <= '\udcff' for ch in value):
        return False                            # not UTF-8: the game cannot name it
    local = value.replace('/', '\\')
    if local.startswith('\\\\'):
        # \\host\share is a network folder. The game also takes \\?\C:\..., which Tracker's own path
        # gate (core.path_safety.local_path) refuses, so it is never scanned either way.
        return False
    if not (len(local) >= 3 and local[1:3] == ':\\' and local[0] in string.ascii_letters):
        return False
    if _FORBIDDEN.intersection(local[3:]):
        return False
    return drive_type(local[:3]) not in (_DRIVE_UNKNOWN, _DRIVE_NO_ROOT_DIR, _DRIVE_REMOTE)


def _posix_folder(value):
    if value.startswith(('\\\\', '//')):
        return False                            # a Windows UNC path, typed by hand
    if not value.startswith('/'):
        return False
    return not network_mount(value)


def _unescape(field):
    return re.sub(r'\\([0-7]{3})', lambda match: chr(int(match.group(1), 8)), field)


def linux_mounts(text):
    """(mount point, network) from /proc/self/mounts text, as the game reads it with getmntent."""
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 3:
            source, mount, kind = (_unescape(field) for field in fields[:3])
            yield mount, source.startswith('//') or ':/' in source or kind in _NETWORK_TYPES


def mac_mounts(text):
    """(mount point, network) from mount(8)'s output on macOS: ``<from> on <point> (<type>, <flags>)``,
    where "local" is the MNT_LOCAL flag the game reads with getmntinfo."""
    for line in text.splitlines():
        head, paren, flags = line.rpartition(' (')
        _source, on, mount = head.partition(' on ')
        if paren and on:
            yield mount, 'local' not in {flag.strip() for flag in flags.rstrip(')').split(',')}


def mount_table():
    """This computer's mounts as (mount point, network), from the system's table so a share that is gone
    is never probed; [] where it cannot be read (the game then counts nothing as a network folder)."""
    try:
        if LINUX:
            with open(MOUNT_TABLE, encoding='utf-8', errors='surrogateescape') as stream:
                return list(linux_mounts(stream.read()))
        if MAC:
            from core.config import get_subprocess_args
            listed = subprocess.run(['/sbin/mount'], capture_output=True, text=True, errors='surrogateescape',
                                    timeout=5, check=False, **get_subprocess_args())
            return list(mac_mounts(listed.stdout))
    except (OSError, subprocess.SubprocessError):
        pass
    return []


def network_mount(path, mounts=None):
    """Whether the longest mount containing `path` is a network one."""
    path = posixpath.normpath(path)
    best, network = 0, False
    for mount, remote in (mount_table() if mounts is None else mounts):
        if (len(mount) >= best and path.startswith(mount)
                and (mount == '/' or len(path) == len(mount) or path[len(mount)] == '/')):
            best, network = len(mount), remote
    return network
