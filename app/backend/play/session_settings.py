"""Give a project its own settings path and merge the game's saved preferences."""

from collections import defaultdict
from codecs import BOM_UTF8
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import time

import file_retry
from play import shelf

logger = logging.getLogger(__name__)

# The client's mod_scan.cpp choice_lines() writes its Mods-folder choices as
# mod_* keys. settings_file.cpp also writes mod_profile and mods_in_direct.
# The cosmetic catalog resolves beside --settings-path in cosmetic_profile.cpp.
SHARED_FILES = ('GeckoCodes.ini', 'LagTestGeckoCodes.ini')
SHARED_FOLDERS = {'ControllerProfiles': '*.profile', 'PhobGCC': '*.ini'}
GECKO_KEYS = {'geckochosen', 'geckocode'}
AUDIO_DEFAULTS = {'volume': 70, 'music_muted': 0}
AUDIO_MERGE_KEYS = {'volume', 'music', 'music_muted'}


class SettingsLockBusy(Exception):
    """The game's settings lock stayed busy for the client's retry window."""


@dataclass(frozen=True)
class SettingsWrite:
    before: bytes | None
    after: bytes | None
    response: dict

    def changed_values(self):
        before, after = _ini_values(self.before), _ini_values(self.after)
        return {key: after.get(key) for key in before.keys() | after.keys()
                if before.get(key) != after.get(key)}


def _wait_for_lock(take, is_busy):
    for attempt in range(36):
        try:
            return take()
        except OSError as exc:
            if not is_busy(exc):
                raise
            if attempt == 35:
                raise SettingsLockBusy from exc
        time.sleep(0.01)


@contextmanager
def settings_write_lock(path):
    """Use the same sidecar and locking protocol as the client's SettingsWriteLock."""
    marker = path.with_name(path.name + '.lock')
    marker.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        create_file = kernel.CreateFileW
        create_file.argtypes = (
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        )
        create_file.restype = wintypes.HANDLE
        close_handle = kernel.CloseHandle
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL
        invalid_handle = ctypes.c_void_p(-1).value

        def take():
            # GENERIC_WRITE, no sharing, OPEN_ALWAYS, TEMPORARY | DELETE_ON_CLOSE.
            handle = create_file(str(marker), 0x40000000, 0, None, 4, 0x04000100, None)
            if handle == invalid_handle:
                raise ctypes.WinError(ctypes.get_last_error())
            return handle

        # ERROR_ACCESS_DENIED also covers a previous handle being closed and deleted.
        handle = _wait_for_lock(take, lambda exc: exc.winerror in (5, 32))
        try:
            yield
        finally:
            close_handle(handle)
    else:
        import fcntl

        fd = os.open(marker, os.O_CREAT | os.O_RDWR, 0o666)
        try:
            _wait_for_lock(lambda: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB),
                           lambda exc: exc.errno in (errno.EWOULDBLOCK, errno.EINTR))
            yield
        finally:
            # Keep the file so all writers continue locking the same inode.
            os.close(fd)


def _lines(path):
    if not path.is_file():
        return []
    return path.read_bytes().decode('utf-8-sig', errors='surrogateescape').splitlines(keepends=True)


def _setting(line):
    # The game's INI uses a space between the key and the rest of its line.
    parts = line.split(maxsplit=1)
    return parts if len(parts) == 2 and not parts[0].startswith(('#', ';', '[')) else (None, '')


def _card_key(key):
    return key is not None and (key.startswith('mod_') or key == 'mods_in_direct')


def _values(lines):
    values = defaultdict(list)
    for line in lines:
        key, value = _setting(line)
        if key is not None and not _card_key(key):
            values[key].append(value.strip())
    if 'geckocode' in values:
        values['geckocode'].sort()
    return dict(values)


def _replace(path, write, *, timeout=file_retry.DEFAULT_TIMEOUT):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.settings-', delete=False) as stream:
        temporary = Path(stream.name)
    try:
        write(temporary)
        file_retry.replace(temporary, path, timeout=timeout)
    finally:
        temporary.unlink(missing_ok=True)


def _write_lines(path, lines):
    data = ''.join(line if line.endswith('\n') else line + '\n' for line in lines)
    _replace(path.resolve(), lambda target: target.write_bytes(data.encode('utf-8', errors='surrogateescape')))


def _settings_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def settings_bytes(path):
    return file_retry.retry_locked(_settings_bytes, path)


def audio_values(data):
    audio = {**AUDIO_DEFAULTS, 'music': 100}
    for line in (data or b'').removeprefix(BOM_UTF8).splitlines():
        key, value = _setting(line.decode('utf-8', errors='surrogateescape'))
        if key in ('volume', 'music'):
            try:
                audio[key] = max(0, min(100, int(value)))
            except ValueError:
                pass
        elif key == 'music_muted':
            audio[key] = int(value.strip() == '1')
    return audio


def read_audio(path):
    return audio_values(settings_bytes(path))


def _patch_audio(original, changes):
    data = original or b''
    if original is None:
        changes = {**AUDIO_DEFAULTS, **changes}

    lines = data.removeprefix(BOM_UTF8).splitlines(keepends=True)
    missing = changes.copy()
    newline = b'\n'
    for index, line in enumerate(lines):
        content = line.rstrip(b'\r\n')
        ending = line[len(content):]
        if ending:
            newline = ending
        key, _ = _setting(content.decode('utf-8', errors='surrogateescape'))
        if key in changes:
            lines[index] = f'{key} {changes[key]}'.encode('ascii') + ending
            missing.pop(key, None)

    # Insert before an unterminated last line so that line keeps its original bytes.
    end = len(lines) - 1 if lines and not lines[-1].endswith((b'\r', b'\n')) else len(lines)
    lines[end:end] = [f'{key} {value}'.encode('ascii') + newline for key, value in missing.items()]
    return (BOM_UTF8 if data.startswith(BOM_UTF8) else b'') + b''.join(lines)


def write_audio(path, changes):
    """Patch the INI and capture this attempt's changes under the game lock."""
    path = path.resolve()
    for attempt in range(3):
        with settings_write_lock(path):
            original = _settings_bytes(path)
            updated = _patch_audio(original, changes)
            try:
                if updated != original:
                    _replace(path, lambda target: target.write_bytes(updated), timeout=0)
            except OSError:
                if attempt == 2:
                    raise
            else:
                return SettingsWrite(original, updated, audio_values(updated))
        # A blocked replace must give the game a turn before we read and try again.
        time.sleep(0.1)


def _ini_values(data):
    return _values((data or b'').decode('utf-8-sig', errors='surrogateescape').splitlines())


def settings_values(path):
    return _ini_values(settings_bytes(path))


def record_baseline(profile, project_write, shared_write):
    """Advance the baseline using only changes captured by the two saves."""
    changes = shared_write.changed_values()
    # Prefer the shared save for the exit comparison. Include project-only changes
    # when the shared file already held the requested value.
    changes.update((key, value) for key, value in project_write.changed_values().items()
                   if key not in AUDIO_MERGE_KEYS or key not in changes)
    if not changes:
        return

    marker = profile / shelf.SETTINGS_SESSION_FILE
    initial = json.loads(marker.read_text(encoding='utf-8'))
    settings = initial.get('settings') if isinstance(initial, dict) else None
    if not isinstance(settings, dict):
        before_shared = shared_write.before
        digest = hashlib.sha256(before_shared).hexdigest() if before_shared is not None else None
        if not isinstance(initial, dict) or 'sha256' not in initial or initial['sha256'] != digest:
            raise ValueError('Missing project settings baseline')
        settings = _ini_values(before_shared)
        initial['settings'] = settings

    for key, value in changes.items():
        if value is not None:
            settings[key] = value
        else:
            settings.pop(key, None)
    shelf.write_json(marker, initial)


def retain_card_settings(source, target):
    card = [line for line in _lines(source) if _card_key(_setting(line)[0])]
    if card:
        _write_lines(target, card)


def _side_files(folder):
    candidates = [folder / name for name in SHARED_FILES]
    for name, pattern in SHARED_FOLDERS.items():
        root = folder / name
        if root.is_dir() and not root.is_symlink() and not root.is_junction():
            candidates.extend(root.rglob(pattern))
    paths = {}
    for path in candidates:
        if path.is_file() and path.resolve().is_relative_to(folder.resolve()):
            paths[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return paths


def _sync_file(root, destination, name, present):
    path = destination / name
    if not path.parent.resolve().is_relative_to(destination.resolve()):
        raise OSError(f'The settings folder for {name} points outside Play.')
    if present:
        _replace(path, lambda target: shutil.copyfile(root / name, target))
    else:
        path.unlink(missing_ok=True)


def _initial_values(shared, initial):
    before = initial.get('settings')
    if before is None:
        # Recover an older session when the shared INI still matches its launch hash.
        current = hashlib.sha256(shared.read_bytes()).hexdigest() if shared.is_file() else None
        if current == initial.get('sha256'):
            before = _values(_lines(shared))
    return before


def _merge(profile, shared, local, initial):
    saved = _lines(local)
    before = _initial_values(shared, initial)
    if local.is_file() and before is not None:
        after = _values(saved)
        changed = {key for key in before.keys() | after.keys()
                   if not _card_key(key) and before.get(key) != after.get(key)}
        if 'GeckoCodes.ini' not in initial.get('sideFiles', {}):
            # With no bank loaded, a settings save can omit every selection.
            changed -= GECKO_KEYS
        if changed:
            shared_lines = _lines(shared)
            current = _values(shared_lines)
            # A later project save wins when shared audio still matches the recorded baseline.
            changed -= {key for key in changed & AUDIO_MERGE_KEYS if current.get(key) != before.get(key)}
            if changed:
                lines = [line for line in shared_lines if _setting(line)[0] not in changed]
                lines.extend(line for line in saved if _setting(line)[0] in changed)
                _write_lines(shared, lines)

    before_files = initial.get('sideFiles', {})
    saved_files = _side_files(profile)
    shared_files = _side_files(shared.parent)
    for name in before_files.keys() | saved_files.keys():
        # A new revision of a shared side file takes precedence over the session copy.
        if saved_files.get(name) != before_files.get(name) == shared_files.get(name):
            _sync_file(profile, shared.parent, name, name in saved_files)


def sync(profile, shared, *, starting):
    """Run inside Play's settings/launch lock, including recovery following a crash."""
    local = profile / shelf.GAME_SETTINGS_FILE
    marker = profile / shelf.SETTINGS_SESSION_FILE
    consumed = profile / shelf.CONSUMED_SETTINGS_SESSION_FILE
    if marker.is_file():
        # A crash after the rename can lose this writeback, but cannot replay
        # it over preferences saved by a newer session.
        file_retry.replace(marker, consumed)
        _merge(profile, shared, local, shelf.read_json(consumed, {}))
    file_retry.retry_locked(consumed.unlink, missing_ok=True)
    if starting:
        preferences = [line for line in _lines(shared) if not _card_key(_setting(line)[0])]
        card = [line for line in _lines(local) if _card_key(_setting(line)[0])]
        _write_lines(local, preferences + card)
        shared_files = _side_files(shared.parent)
        for name in _side_files(profile).keys() - shared_files.keys():
            _sync_file(shared.parent, profile, name, False)
        for name in shared_files:
            _sync_file(shared.parent, profile, name, True)
        shelf.write_json(marker, {'settings': _values(preferences), 'sideFiles': shared_files})
