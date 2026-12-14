"""
The Slippi accounts Play remembers, and which one the games sign in with.

The game signs in from ``user.json`` in its user folder (``--user-dir``); with none there it reads the
Slippi Launcher's. The Slippi Launcher holds one account at a time and rewrites its ``user.json`` only when
the user presses Play in it, so Play keeps its own copy of every account it has seen:

    <data>/play/accounts/<id>/user.json      the account's file, byte for byte as the game needs it

``<id>`` is a hash of the account's uid, not the uid: a game started from that folder writes the path in
its log, and a crash report sends the log, so the path names nobody. Play looks in two places
(``sync``): the Slippi Launcher's account files and the built-in game's own user folder. An account not
stored yet is added; one whose file changed (the Launcher refreshed it) replaces the stored copy. Both
places are only ever read.

Which account plays. ``settings.json`` key ``slippiAccount`` is the id the user chose. The built-in game
and Game Settings use ``accounts/launcher`` with a fresh copy of the Slippi Launcher's account by default.
A different chosen account uses its own folder in ``accounts``. Launch refreshes account files atomically
and a running game keeps the folder it started with. Vanilla has no account, and the Dolphin target
continues to use the Slippi Launcher's file.

Switching is refused while a game runs (``choose``): the running game is signed in as the old account
and the page would name another.

Forgetting (``forget``) deletes Play's copy only. The Slippi Launcher may still hold that account, so the
file it was last seen in is noted (size and time, nothing of its content) and skipped until it changes or
the user asks to look again (``sync(asked=True)``, the page's "Check again").

The play key. ``user.json`` holds the account's play key, a secret. This module never logs a file's
content, a parsed file, or an exception that could carry one; nothing leaves it but ``PUBLIC_FIELDS``
(``public``). The copies live only under ``accounts/``, which no report gathers: the logs zip takes the
logs folder and Slippi Dolphin's log files by suffix, and the crash report takes three named files from a
game's working folder (tests/backend/test_play_accounts.py holds both to that).
"""

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from pathlib import Path

import file_retry
from play import shelf

logger = logging.getLogger(__name__)

ACCOUNTS_DIR = 'accounts'
LAUNCHER_PROFILE = 'launcher'
USER_FILE = 'user.json'
#: settings.json keys: the chosen account's id, and the files of forgotten accounts not to take again.
CHOSEN = 'slippiAccount'
FORGOTTEN = 'slippiAccountsForgotten'
#: A user.json larger than this is not one.
MAX_USER_FILE = 256 * 1024
#: What the game needs in the file to sign in (slippi_account.h read()).
REQUIRED_FIELDS = ('uid', 'playKey', 'connectCode')
#: All of an account that ever leaves this module.
PUBLIC_FIELDS = ('id', 'displayName', 'connectCode')

BUSY = 'Close the game to switch accounts.'

_STORED_ID = re.compile(r'^[0-9a-f]{24}$')
_lock = threading.RLock()


class AccountError(Exception):
    """Why an account cannot be switched to or forgotten, in a sentence. `status` is the HTTP answer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------- files

def accounts_root() -> Path:
    return shelf.play_root() / ACCOUNTS_DIR


def account_dir(account_id) -> Path:
    """An account's folder. The id is checked: no request string becomes a path."""
    if not isinstance(account_id, str) or not _STORED_ID.match(account_id):
        raise AccountError('That account is not one Nucleus remembers.', 404)
    return accounts_root() / account_id


def account_id(uid: str) -> str:
    """The folder name for a uid: a hash of it (module docstring)."""
    return hashlib.sha256(uid.encode('utf-8')).hexdigest()[:24]


def _load(path):
    """(raw bytes, account) of a user.json the game could sign in with, else None. `account` is
    {id, displayName, connectCode}: the play key stays in `raw`. Says nothing about why a file is
    not one (a parse error can quote the file)."""
    try:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > MAX_USER_FILE:
            return None
        raw = path.read_bytes()
        data = json.loads(raw.decode('utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if any(not isinstance(data.get(key), str) or not data[key] for key in REQUIRED_FIELDS):
        return None
    name = data.get('displayName')
    return raw, {'id': account_id(data['uid']),
                 'displayName': name if isinstance(name, str) and name else None,
                 'connectCode': data['connectCode']}


def _store(account_id_, raw):
    _write_user_file(account_dir(account_id_), raw)


def _write_user_file(folder, raw):
    """Write an account's file atomically; on POSIX readable by the user only (on Windows it has the
    data folder's own access, which is the user's)."""
    if not folder.resolve().is_relative_to(shelf.play_root().resolve()):
        raise OSError('The account folder must be inside Play data.')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(folder), prefix=USER_FILE + '.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name != 'nt':
            os.chmod(temporary, 0o600)
        file_retry.replace(temporary, folder / USER_FILE)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _stat_mark(path):
    """A file's size and time: enough to tell it changed, and nothing of what it holds."""
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return [stat.st_size, stat.st_mtime_ns]


# --------------------------------------------------------------------------- where accounts are seen

def launcher_user_file():
    """The Slippi Launcher's user.json (its netplay Dolphin's User/Slippi folder: the folder the
    built-in game starts with), or None. Only ever read."""
    return next((path for path in launcher_user_files() if path.is_file()), None)


def launcher_user_files():
    """The account files to import, in launch preference order."""
    from play import client, launch, platforms

    platform = client.platform()
    try:
        folders = launch.slippi_user_dirs(platform)
        if platform != platforms.WINDOWS:
            folders = [launch.pick_slippi_user_dir(folders)]
    except OSError:
        return []
    return [Path(folder) / USER_FILE for folder in folders if folder]


def game_user_file(entry_id=shelf.RETAIL_ID):
    """The user.json in a game's own user folder (used when there is no Slippi Launcher folder)."""
    return shelf.data_dir({'id': entry_id}) / 'User' / 'Slippi' / USER_FILE


def _sources():
    # When a UID has several copies, the game's own file keeps priority.
    return [game_user_file(), *launcher_user_files()]


# --------------------------------------------------------------------------- the store

def _stored(account_id_):
    try:
        return _load(account_dir(account_id_) / USER_FILE)
    except AccountError:
        return None


def remembered() -> list:
    """Every stored account as {id, displayName, connectCode}, by name. A folder whose file is no
    longer an account file is left out (and left alone)."""
    root = accounts_root()
    found = []
    try:
        names = sorted(p.name for p in root.iterdir() if p.is_dir())
    except OSError:
        return []
    for name in names:
        loaded = _stored(name)
        if loaded is not None and loaded[1]['id'] == name:
            found.append(loaded[1])
    return sorted(found, key=lambda a: ((a['displayName'] or a['connectCode']).casefold(), a['id']))


def sync(*, asked=False) -> list:
    """Look where accounts are seen and store what is new or changed. Returns the ids added or
    updated. `asked` (the user pressed "Check again") also takes back an account they had forgotten."""
    changed = []
    with _lock:
        forgotten = dict(shelf.read_settings().get(FORGOTTEN) or {})
        forgotten_before = dict(forgotten)
        seen = set()
        for source in _sources():
            loaded = _load(source)
            if loaded is None:
                continue
            raw, account = loaded
            key = account['id']
            if key in forgotten:
                mark = _stat_mark(source)
                # Older settings saved a single mark; the same account can now have multiple files.
                if not asked and (mark == forgotten[key] or mark in (forgotten[key] or ())):
                    continue
                forgotten.pop(key)
            if key in seen:
                continue
            seen.add(key)
            current = _stored(key)
            if current is not None and current[0] == raw:
                continue
            try:
                _store(key, raw)
            except OSError as e:
                # errno only: the message names a path, never the file's content
                logger.warning('Play: a Slippi account could not be stored (errno %s)', e.errno)
                continue
            changed.append(key)
        if forgotten != forgotten_before:
            shelf.write_settings(**{FORGOTTEN: forgotten or None})
    if changed:
        logger.info('Play: stored %d Slippi account file(s)', len(changed))
    return changed


def _default_account(entry_id=shelf.RETAIL_ID):
    """The account a game finds by itself, as before this module: the Slippi Launcher's, else the one
    in its own user folder. {id, displayName, connectCode} or None."""
    for source in (launcher_user_file(), game_user_file(entry_id)):
        loaded = _load(source) if source is not None else None
        if loaded is not None:
            return loaded[1]
    return None


def chosen_id():
    """The id the user chose, when Play still remembers that account; else None."""
    value = shelf.read_settings().get(CHOSEN)
    if isinstance(value, str) and _STORED_ID.match(value) and _stored(value) is not None:
        return value
    return None


def game_running() -> bool:
    from play import launch
    return launch.running_entry() is not None


def public(account) -> dict:
    return {key: account.get(key) for key in PUBLIC_FIELDS}


def listing(*, check=True, asked=False) -> dict:
    """What the page shows: {active, accounts, chosen, busy, busyReason}. `active` is the account
    games sign in with (the chosen one, else the one they find by themselves) and `accounts` every
    remembered one, the active first; each {id, displayName, connectCode, active}. Names and codes
    only."""
    with _lock:
        if check:
            sync(asked=asked)
        stored = remembered()
        chosen = chosen_id()
        active = next((a for a in stored if a['id'] == chosen), None) if chosen else _default_account()
        active_id = active['id'] if active else None
        accounts = [{**public(a), 'active': a['id'] == active_id} for a in stored]
        accounts.sort(key=lambda a: not a['active'])
        busy = game_running()
        return {'active': public(active) if active else None, 'accounts': accounts,
                'chosen': chosen is not None, 'busy': busy, 'busyReason': BUSY if busy else None}


def choose(account_id_) -> dict:
    """Make a remembered account the one games sign in with. Raises AccountError; refused while a
    game runs."""
    with _lock:
        if _stored_or_none(account_id_) is None:
            raise AccountError('That account is not one Nucleus remembers.', 404)
        if game_running():
            raise AccountError(BUSY, 409)
        shelf.write_settings(**{CHOSEN: account_id_})
        logger.info('Play: the Slippi account games sign in with was changed')
        return listing(check=False)


def _stored_or_none(account_id_):
    account_dir(account_id_)          # raises for an id that is not one
    return _stored(account_id_)


def forget(account_id_) -> dict:
    """Delete Play's copy of a remembered account that is not the active one. The Slippi Launcher's
    files are never touched. Raises AccountError."""
    with _lock:
        folder = account_dir(account_id_)
        if not folder.is_dir():
            raise AccountError('That account is not one Nucleus remembers.', 404)
        current = listing(check=False)
        if current['active'] and current['active']['id'] == account_id_:
            raise AccountError('That is the account your games use. Switch to another one first.', 409)
        from core.path_safety import resolve_under_root
        try:
            resolve_under_root(accounts_root(), account_id_, field='account folder')
        except ValueError:
            raise AccountError('That account folder cannot be removed.', 400)
        marks = dict(shelf.read_settings().get(FORGOTTEN) or {})
        source_marks = []
        for source in _sources():
            loaded = _load(source)
            if loaded is not None and loaded[1]['id'] == account_id_:
                source_marks.append(_stat_mark(source))
        if source_marks:
            marks[account_id_] = source_marks[0] if len(source_marks) == 1 else source_marks
        launcher_copy = accounts_root() / LAUNCHER_PROFILE / USER_FILE
        if launcher_copy.parent.resolve().is_relative_to(accounts_root().resolve()):
            loaded = _load(launcher_copy)
            if loaded is not None and loaded[1]['id'] == account_id_:
                launcher_copy.unlink()
        shelf._remove_tree(folder)
        shelf.write_settings(**{FORGOTTEN: marks or None})
        logger.info('Play: a remembered Slippi account was forgotten')
        return listing(check=False)


def launch_user_dir(entry, *, launcher_dir=None):
    """Select a Play-owned account profile and refresh its account file before launch."""
    if (entry.get('options') or {}).get('vanilla') or entry.get('id') == shelf.VANILLA_ID:
        return None
    with _lock:
        if shelf.read_settings().get(CHOSEN):
            sync()
            chosen = chosen_id()
            default = _default_account(entry.get('id') or shelf.RETAIL_ID)
            if chosen is not None and (default is None or default['id'] != chosen):
                return account_dir(chosen)
        if launcher_dir is None:
            return None
        launcher = Path(launcher_dir).resolve()
        loaded = _load(launcher / USER_FILE)
        if loaded is None:
            return None
        folder = accounts_root() / LAUNCHER_PROFILE
        if folder.resolve().is_relative_to(launcher):
            raise OSError('The Play account folder overlaps the Slippi Launcher folder.')
        raw, _ = loaded
        if _load(folder / USER_FILE) != loaded:
            _write_user_file(folder, raw)
        return folder
