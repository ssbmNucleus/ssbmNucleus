"""The replay folder saved in Nucleus Unlocked's own settings (tracker/store/unlocked_replay_folder.py),
found where the client keeps its settings file and read with the game's rules (settings_file.cpp in the
client: read_setting and check_replay_folder). Synthetic settings files and environments only: the
standalone file is resolved from a made-up environment, never this computer's.
Tracker listing it as a source is in test_tracker_scan_jobs.py."""
import os
import sys

import pytest

from tests.gated import needs
from tests.paths import BACKEND

sys.path.insert(0, str(BACKEND))

from tracker.store import unlocked_replay_folder as replay_folder  # noqa: E402

windows = pytest.mark.skipif(os.name != 'nt', reason='Windows path rules')


def _value(text):
    return replay_folder.saved_value(text.encode('utf-8'))


def test_nothing_saved_is_the_launch_folder():
    assert _value('') == ''
    assert _value('volume 70\nreplay_month_folders 1\n') == ''
    assert replay_folder.game_folder('') is None


def test_the_value_is_read_as_the_game_reads_it():
    assert _value('volume 70\nreplay_folder E:\\Melee Replays\nmusic 100\n') == 'E:\\Melee Replays'
    # Spaces and tabs after the key go; spaces at the end are part of the folder; only a CRLF's CR comes off.
    assert _value('replay_folder \t E:\\Replays  \r\n') == 'E:\\Replays  '
    assert _value('   replay_folder E:\\Indented\n') == 'E:\\Indented'
    # The last line wins, even an empty one (the launch folder again).
    assert _value('replay_folder E:\\First\nreplay_folder E:\\Second\n') == 'E:\\Second'
    assert _value('replay_folder E:\\First\nreplay_folder\n') == ''
    assert _value('replay_folder E:\\Last line, no line end') == 'E:\\Last line, no line end'
    # Only that exact key: not a longer one, not one behind a byte-order mark the game does not skip.
    assert _value('replay_folders E:\\Other\n') == ''
    assert _value('\ufeffreplay_folder E:\\Bom\n') == ''


def test_a_line_break_inside_the_value_is_refused():
    assert _value('replay_folder E:\\Re\rplays\n') == 'E:\\Re\rplays'
    # Windows reads the file in text mode (CR LF is a line end), so CR CR LF leaves one CR, which comes off.
    assert _value('replay_folder E:\\Replays\r\r\n') == ('E:\\Replays' if os.name == 'nt' else 'E:\\Replays\r')
    assert replay_folder.game_folder('E:\\Re\rplays') is None
    assert replay_folder.game_folder('E:\\Re\nplays') is None
    assert replay_folder.game_folder('E:\\Re\0plays') is None


@windows
@pytest.mark.parametrize('value', [
    'Replays', '.\\Replays', 'D:Replays', '\\Replays',            # relative and drive-relative
    '\\\\host\\share\\Replays', '//host/share/Replays',           # network
    '\\\\?\\UNC\\host\\share',                                    # an extended network path
    'C:\\Re|plays', 'C:\\Replays?', 'C:\\a:b',                    # characters Windows forbids
    '1:\\Replays', '"C:\\Replays"',
])
def test_windows_refuses_what_the_game_refuses(monkeypatch, value):
    monkeypatch.setattr(replay_folder, 'drive_type', lambda root: 3)
    assert replay_folder.game_folder(value) is None


@windows
@pytest.mark.parametrize('value', ['\\\\?\\C:\\Replays', '\\\\?\\Volume{01234567-89ab-cdef-0123-456789abcdef}\\Replays'])
def test_tracker_skips_an_extended_local_path_on_purpose(monkeypatch, value):
    # The game takes these; Tracker's own path gate (core.path_safety.local_path) refuses every \\?\ path,
    # so it is never scanned. A known limit: rare, typed by hand.
    monkeypatch.setattr(replay_folder, 'drive_type', lambda root: 3)
    assert replay_folder.game_folder(value) is None


@windows
def test_windows_takes_a_local_folder_on_a_drive_that_is_there(monkeypatch):
    drives = {}
    monkeypatch.setattr(replay_folder, 'drive_type', lambda root: drives.get(root.upper(), 3))
    assert replay_folder.game_folder('E:\\Melee\\Replays') == 'E:\\Melee\\Replays'
    assert replay_folder.game_folder('f:/Melee/Replays') == 'f:/Melee/Replays'
    for kind in (0, 1, 4):          # unknown, no root (unplugged), a network drive
        drives['E:\\'] = kind
        assert replay_folder.game_folder('E:\\Melee\\Replays') is None
    drives['E:\\'] = 2              # removable, plugged back in
    assert replay_folder.game_folder('E:\\Melee\\Replays') == 'E:\\Melee\\Replays'


@windows
def test_an_unplugged_drive_letter_is_skipped():
    import string
    letter = next((c for c in reversed(string.ascii_uppercase) if replay_folder.drive_type(f'{c}:\\') == 1), None)
    if letter is None:
        pytest.skip('every drive letter is in use')
    assert replay_folder.game_folder(f'{letter}:\\Replays') is None


def test_posix_folders(monkeypatch):
    monkeypatch.setattr(replay_folder, 'network_mount', lambda path: path.startswith('/mnt/share'))
    assert replay_folder._posix_folder('/home/me/Replays')
    for value in ('Replays', './Replays', '~/Replays', '//host/share', '\\\\host\\share', '/mnt/share/Replays'):
        assert not replay_folder._posix_folder(value), value


def test_linux_network_mounts_come_from_the_mount_table():
    mounts = list(replay_folder.linux_mounts('\n'.join([
        '/dev/sda1 / ext4 rw 0 0',
        '//nas/melee /mnt/nas cifs rw 0 0',
        'server:/export /mnt/nfs nfs4 rw 0 0',
        '/dev/sdb1 /mnt/nas/local ext4 rw 0 0',
        'sshfs#me@host: /mnt/ssh\\040drive fuse.sshfs rw 0 0',
        'tmpfs /mnt/nasty tmpfs rw 0 0',
    ]) + '\n'))
    mounted = lambda path: replay_folder.network_mount(path, mounts)
    assert not mounted('/home/me/Replays')
    assert mounted('/mnt/nas') and mounted('/mnt/nas/Replays/2026-11')
    assert not mounted('/mnt/nas/local/Replays')          # the longest mount decides
    assert not mounted('/mnt/nasty/Replays')              # a name that only starts the same
    assert mounted('/mnt/nfs/Replays') and mounted('/mnt/ssh drive/Replays')
    assert not replay_folder.network_mount('/mnt/nas', [])   # no table: nothing counts as a network folder


def test_mac_network_mounts_are_the_ones_mount_does_not_call_local():
    mounts = list(replay_folder.mac_mounts('\n'.join([
        '/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)',
        '/dev/disk3s5 on /System/Volumes/Data (apfs, local, journaled, nobrowse)',
        '//me@nas/melee on /Volumes/melee (smbfs, nodev, nosuid, mounted by me)',
        'nas:/export on /Volumes/nfs share (nfs, asynchronous)',
        '/dev/disk5s1 on /Volumes/USB (msdos, local, nodev, nosuid, noowners)',
    ]) + '\n'))
    mounted = lambda path: replay_folder.network_mount(path, mounts)
    assert not mounted('/Users/me/Replays') and not mounted('/Volumes/USB/Replays')
    assert mounted('/Volumes/melee/Replays') and mounted('/Volumes/nfs share/Replays')


@pytest.mark.parametrize('platform, env, expected', [
    ('win32', {'LOCALAPPDATA': 'C:\\Users\\me\\AppData\\Local'},
     'C:\\Users\\me\\AppData\\Local\\Nucleus Client\\port-settings.ini'),
    ('win32', {}, None),
    ('win32', {'LOCALAPPDATA': 'AppData\\Local'}, None),          # relative: depends on where it started
    ('linux', {'XDG_DATA_HOME': '/data', 'HOME': '/home/me'}, '/data/Nucleus Client/port-settings.ini'),
    ('linux', {'XDG_DATA_HOME': 'data', 'HOME': '/home/me'},       # Nucleus.sh takes only an absolute one
     '/home/me/.local/share/Nucleus Client/port-settings.ini'),
    ('linux', {'HOME': '/home/me'}, '/home/me/.local/share/Nucleus Client/port-settings.ini'),
    ('linux', {}, None),
    ('darwin', {'HOME': '/Users/me'},
     '/Users/me/Library/Application Support/Melee Unlocked/User/Slippi/port-settings.ini'),
    ('darwin', {'XDG_DATA_HOME': '/data', 'HOME': '/Users/me'},
     '/data/melee-unlocked/User/Slippi/port-settings.ini'),
    ('darwin', {'XDG_DATA_HOME': 'data', 'HOME': '/Users/me'}, None),
    ('darwin', {}, None),
])
def test_a_start_outside_nucleus_keeps_its_settings_where_the_client_puts_them(platform, env, expected):
    assert replay_folder.standalone_settings_file(env, platform) == expected


def test_only_a_regular_settings_file_of_at_most_a_mebibyte_is_read(tmp_path, monkeypatch):
    line = b'replay_folder E:\\Too big\n'
    limit = replay_folder.MAX_SETTINGS_BYTES
    at_limit, too_big = tmp_path / 'at-limit.ini', tmp_path / 'too-big.ini'
    at_limit.write_bytes(b'replay_folder E:\\At limit\n'.ljust(limit, b' '))
    too_big.write_bytes(line.ljust(limit + 1, b' '))
    folder = tmp_path / 'folder.ini'
    folder.mkdir()
    assert len(replay_folder.read_settings(at_limit)) == limit
    assert replay_folder.read_settings(too_big) is None
    assert replay_folder.read_settings(folder) is None
    assert replay_folder.read_settings(tmp_path / 'missing.ini') is None
    # Skipped quietly, as a missing file is: the next file is still read.
    monkeypatch.setattr(replay_folder, 'settings_files', lambda: [too_big, folder, tmp_path / 'missing.ini', at_limit])
    monkeypatch.setattr(replay_folder, 'game_folder', lambda value: value or None)
    assert replay_folder.saved_folders() == ['E:\\At limit']


@pytest.mark.skipif(not hasattr(os, 'mkfifo'), reason='a POSIX FIFO')
def test_a_fifo_in_place_of_the_settings_file_is_skipped_without_waiting(tmp_path):
    fifo = tmp_path / 'port-settings.ini'
    os.mkfifo(fifo)
    assert replay_folder.read_settings(fifo) is None


@needs('play')
def test_the_shared_file_each_project_profile_and_a_start_outside_nucleus_are_read(tmp_path, monkeypatch):
    from play import shelf
    monkeypatch.setenv('NUCLEUS_PLAY', '1')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'Local'))
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'share'))
    monkeypatch.setattr(shelf, 'play_root', lambda: tmp_path / 'play')
    monkeypatch.setattr(replay_folder, 'game_folder', lambda value: value or None)
    assert replay_folder.saved_folders() == []          # no Play folder, no start outside Nucleus yet
    shared = shelf.game_settings_file()
    shared.parent.mkdir(parents=True)
    shared.write_text('volume 70\nreplay_folder E:\\Shared\n', encoding='utf-8')
    entry_id, _folder = shelf.reserve()
    entry = shelf.add({'id': entry_id, 'name': 'Project game', 'projectKey': 'project-1', 'disc': {'kind': 'retail'}})
    other_id, _folder = shelf.reserve()
    shelf.add({'id': other_id, 'name': 'Added disc', 'disc': {'kind': 'owned'}})
    profile = shelf.project_profile(entry)
    standalone = replay_folder.standalone_settings_file()
    assert standalone.startswith(str(tmp_path))
    assert replay_folder.settings_files() == [shared, profile / shelf.GAME_SETTINGS_FILE,
                                              replay_folder.Path(standalone)]
    profile.mkdir()
    (profile / shelf.GAME_SETTINGS_FILE).write_text('replay_folder E:\\Shared\n', encoding='utf-8')
    assert replay_folder.saved_folders() == ['E:\\Shared']          # once
    (profile / shelf.GAME_SETTINGS_FILE).write_text('replay_folder E:\\Project\n', encoding='utf-8')
    os.makedirs(os.path.dirname(standalone))
    with open(standalone, 'w', encoding='utf-8') as stream:
        stream.write('replay_folder E:\\Standalone\n')
    assert replay_folder.saved_folders() == ['E:\\Shared', 'E:\\Project', 'E:\\Standalone']


def test_without_play_only_a_start_outside_nucleus_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv('NUCLEUS_PLAY', '0')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'Local'))
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / 'share'))
    standalone = replay_folder.standalone_settings_file()
    assert replay_folder.settings_files() == [replay_folder.Path(standalone)]
