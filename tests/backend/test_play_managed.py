"""The game client Play installs and keeps up to date (play/managed.py): install, update, the
switch, and every failure leaving the version that worked in place. The feed is served by a
stand-in session, signed with a throwaway key; the client is the stand-in client of the shelf tests,
whose --print-info is stubbed. Everything runs in a temporary data folder."""
from tests.paths import BACKEND
import errno
import hashlib
import inspect
import io
import json
import os
import stat
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socket import socket
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

from core import jobs  # noqa: E402
from play import client, client_feed, launch, managed, platforms, shelf  # noqa: E402
from play.routes.play import play_bp  # noqa: E402
from tests.backend.test_play_client_feed import HOST, Key, Reply, Session, make_feed  # noqa: E402
from tests.backend.test_play_linux import linux_feed, linux_release  # noqa: E402
from tests.backend.test_play_mac import mac_feed, mac_release  # noqa: E402
from tests.backend.test_play_shelf import RELEASE_BUILD, fake_client, stub_info, stub_release  # noqa: E402

UI_KEY = 'window-only-key'
WINDOW = {'X-Nucleus-UI-Key': UI_KEY}


def client_release(version, *, exe=None, assets=None):
    """(zip, sidecar bytes, sidecar) of a stand-in client folder (fake_client) as client_release.py packs it."""
    files = {
        client.SOURCE_EXE: exe or (b'MZ ' + ' '.join(client.LAUNCH_OPTIONS).encode() + f' {version}'.encode()),
        client.GAME_DLL: b'MZ game ' + version.encode(),
        'Sys/codes.ini': b'[codes]\n',
    }
    files.update(assets or {})
    name = client_feed.PACKAGE_NAME.format(version=version)
    sidecar = {'format': 1, 'kind': client_feed.MANIFEST_KIND, 'name': name, 'version': version,
               'git_commit': '81447d35c0ffee81447d35c0ffee81447d35c0f', 'git_dirty': False,
               'notes': [], 'print_info': {'version': version, 'engine': 'source', **RELEASE_BUILD},
               'files': [{'path': p, 'size': len(d), 'sha256': hashlib.sha256(d).hexdigest()}
                         for p, d in sorted(files.items())]}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path, data in sorted(files.items()):
            archive.writestr(f'{name}/{path}', data)
        archive.writestr(f'{name}/{client_feed.INNER_MANIFEST}', json.dumps(sidecar).encode())
    data = buffer.getvalue()
    sidecar['zip'] = {'name': f'{name}.zip', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return data, json.dumps(sidecar).encode(), sidecar


class Server:
    """The releases site, as a stand-in session: publish() puts a release and its signed feed up."""

    def __init__(self, key):
        self.key, self.routes = key, {}
        self.session = Session(self.routes)

    def publish(self, version, *, min_app='0.9.3', zip_bytes=None, feed_changes=None, sign=True, assets=None):
        data, sidecar_bytes, sidecar = client_release(version, assets=assets)
        feed = make_feed(data, sidecar_bytes, sidecar, min_app=min_app)
        for field, value in (feed_changes or {}).items():
            feed['platforms'][client_feed.PLATFORM_KEY][field] = value
        name = sidecar['name']
        self.routes[f'{HOST}/{name}.zip'] = zip_bytes if zip_bytes is not None else data
        self.routes[f'{HOST}/{name}.manifest.json'] = sidecar_bytes
        signed = self.key.sign(feed) if sign else feed
        self.routes[client_feed.CLIENT_FEED_URL] = json.dumps(signed).encode()
        return data


@pytest.fixture
def server(tmp_path, monkeypatch):
    root = tmp_path / 'data' / 'play'
    monkeypatch.setattr(shelf, 'play_root', lambda: root)
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setattr(client, 'supported', lambda: True)
    monkeypatch.setenv('NUCLEUS_APP_VERSION', '0.9.3')
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    monkeypatch.delenv(client_feed.TEST_FEED_ENV, raising=False)
    monkeypatch.delenv(client_feed.TEST_KEY_ENV, raising=False)
    monkeypatch.setattr(managed, '_checked', {'at': None, 'offer': None, 'error': None})
    monkeypatch.setattr(managed, '_in_use', lambda folder: False)
    stub_release(monkeypatch, version='1.0.7')
    key = Key()
    site = Server(key)
    # The production origin and paths, a throwaway key: what a test may sign is never the real key.
    monkeypatch.setattr(client_feed, 'production_source', key.source)
    monkeypatch.setattr(managed, 'make_fetcher',
                        lambda src, **options: client_feed.Fetcher(src, session=site.session, **options))
    return site


def _wait(job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        record = jobs.get(job_id)
        if record and record['status'] in ('done', 'failed', 'cancelled'):
            return record
        time.sleep(0.02)
    raise AssertionError(f'job {job_id} did not end')


def _install(action='install'):
    return _wait(managed.start(action))


def _leftovers():
    root = managed.managed_root()
    return sorted(str(p.relative_to(root)) for sub in (managed.STAGING_DIR, managed.DOWNLOADS_DIR)
                  for p in (root / sub).glob('*'))


def _versions():
    folder = managed.managed_root() / managed.VERSIONS_DIR
    return sorted(p.name.split('-')[0] for p in folder.iterdir()) if folder.is_dir() else []


# --------------------------------------------------------------------------- install

def test_nothing_installed_says_so(server):
    status = managed.status()
    assert status['state'] == 'not_installed' and status['installed'] is None and status['job'] is None
    assert client.configured() is None
    with pytest.raises(client.ClientError, match='not installed yet'):
        client.require()


def test_install_downloads_checks_unpacks_and_switches(server, monkeypatch):
    server.publish('1.0.7')
    record = _install()
    assert record['status'] == 'done', record
    assert record['result'] == {'outcome': 'installed', 'version': '1.0.7'}
    status = managed.status()
    assert status['state'] == 'installed' and status['installed']['version'] == '1.0.7'
    folder = client.require()
    assert folder.parent == managed.managed_root() / managed.VERSIONS_DIR
    assert (folder / client.SOURCE_EXE).is_file() and (folder / 'Sys' / 'codes.ini').read_bytes() == b'[codes]\n'
    assert client.status()['source'] == 'managed' and client.status()['valid'] is True
    # Beside Play's data, never inside it; nothing left in staging or downloads.
    assert shelf.play_root().resolve() not in folder.parents
    assert _leftovers() == []
    # Saves, settings and the disc are Play's own: the install wrote nothing there but the --print-info
    # answer client.check_folder keeps for every client it checks.
    assert sorted(p.name for p in shelf.play_root().iterdir()) == ['client-info.json']


def test_the_feed_is_checked_before_any_download(server):
    server.publish('1.0.7', sign=False)
    record = _install()
    assert record['status'] == 'failed' and 'not signed' in record['error']
    assert server.session.asked == [server.session.asked[0]] and 'latest.json' in server.session.asked[0]
    status = managed.status()
    assert status['state'] == 'failed' and 'not signed' in status['error'] and status['errorAction'] == 'install'


def test_a_download_that_is_not_the_one_the_feed_names_installs_nothing(server):
    good = server.publish('1.0.7')
    server.publish('1.0.7', zip_bytes=good[:-1] + bytes([good[-1] ^ 1]))
    record = _install()
    assert record['status'] == 'failed' and 'SHA-256' in record['error']
    assert managed.status()['installed'] is None and _versions() == [] and _leftovers() == []


def test_an_app_too_old_for_the_client_is_told_to_update_first(server, monkeypatch):
    server.publish('1.0.7', min_app='0.9.4')
    record = _install()
    assert record['status'] == 'failed'
    assert 'needs SSBM Nucleus 0.9.4 or newer' in record['error']
    assert len(server.session.asked) == 1 and _versions() == []
    # Prerelease tags do not count against it.
    monkeypatch.setenv('NUCLEUS_APP_VERSION', '0.9.4-play-preview.1')
    assert _install()['status'] == 'done'


def test_a_client_that_says_another_version_is_not_switched_to(server, monkeypatch):
    server.publish('1.0.7')
    stub_release(monkeypatch, version='1.0.6')
    record = _install()
    assert record['status'] == 'failed' and 'says it is version 1.0.6, not 1.0.7' in record['error']
    assert managed.status()['installed'] is None and _versions() == [] and _leftovers() == []


def test_a_client_that_fails_its_check_is_not_switched_to(server, monkeypatch):
    server.publish('1.0.7')
    stub_release(monkeypatch, version='1.0.7', no_dialogs=False)
    record = _install()
    assert record['status'] == 'failed' and 'did not pass its check' in record['error']
    assert _versions() == []


@pytest.mark.parametrize('said', [
    {'public_build': True, 'game_public_build': False},
    {'public_build': False, 'game_public_build': True},
    {'public_build': True, 'game_public_build': None},     # the library could not be read
    {},                                                      # a client that does not say (older than the field)
])
def test_a_development_build_is_never_installed(server, monkeypatch, said):
    server.publish('1.0.7')
    stub_info(monkeypatch, version='1.0.7', **said)
    record = _install()
    assert record['status'] == 'failed'
    assert 'did not pass its check' in record['error'] and 'development build' in record['error']
    assert managed.status()['installed'] is None and _versions() == [] and _leftovers() == []


def test_an_installed_client_that_becomes_a_development_build_is_refused(server, monkeypatch):
    server.publish('1.0.7')
    assert _install()['status'] == 'done'
    assert client.require().is_dir()
    # The same client turns out not to be a release build (its answer is asked again).
    (shelf.play_root() / client.INFO_CACHE_FILE).unlink()
    stub_info(monkeypatch, version='1.0.7', public_build=False, game_public_build=False)
    with pytest.raises(client.ClientError, match='development build'):
        client.require()
    status = client.status()
    assert status['source'] == 'managed' and status['valid'] is False and 'development build' in status['error']


# --------------------------------------------------------------------------- update

def test_an_update_switches_only_once_the_new_one_passed(server, monkeypatch):
    server.publish('1.0.7')
    assert _install()['status'] == 'done'
    old = client.require()
    server.publish('1.0.8')
    status = managed.check(force=True)
    assert status['updateAvailable'] is True and status['available']['version'] == '1.0.8'
    stub_release(monkeypatch, version='1.0.8')
    record = _install('update')
    assert record['status'] == 'done' and record['result'] == {'outcome': 'installed', 'version': '1.0.8'}
    assert managed.status()['installed']['version'] == '1.0.8' and managed.status()['updateAvailable'] is False
    assert client.require() != old
    # The old one goes once nothing runs from it.
    managed.purge()
    assert _versions() == ['1.0.8'] and not old.exists()
    # Nothing newer: an update says so and downloads nothing.
    asked = len(server.session.asked)
    assert _install('update')['result'] == {'outcome': 'current', 'version': '1.0.8'}
    assert len(server.session.asked) == asked + 1


def _asset(folder, relative, data=b'player file'):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _install_011(server, monkeypatch):
    server.publish('0.1.1')
    stub_release(monkeypatch, version='0.1.1')
    assert _install()['status'] == 'done'
    return client.require()


def _publish_012(server, monkeypatch, *, assets=None):
    server.publish('0.1.2', assets=assets)
    stub_release(monkeypatch, version='0.1.2')


def test_update_011_to_012_moves_only_whole_texture_packs(server, monkeypatch):
    old = _install_011(server, monkeypatch)
    first = _asset(old, 'TexturePacks/My Pack/first.png', b'first')
    second = _asset(old, 'TexturePacks/My Pack/subfolder/second.png', b'second')
    disabled = _asset(old, 'TexturePacks/Disabled.zip', b'third')
    other = ('Load/Textures/GAL/fourth.png', 'Dump/Textures/fifth.png', 'MusicPacks/track.wav',
             'Borders/border.png', 'VideoBackgrounds/menu.png', 'Shaders/edited.slangp')
    for name in other:
        _asset(old, name)
    settings = shelf.game_settings_file()
    original_settings = b'customtextures 1\nprefetchtextures 1\ntexpackoff Disabled.zip\n'
    settings.write_bytes(original_settings)

    rename = os.rename
    calls = []

    def track_rename(source, destination):
        calls.append((source, destination))
        return rename(source, destination)

    monkeypatch.setattr(managed.os, 'rename', track_rename)
    _publish_012(server, monkeypatch, assets={'Shaders/bundled.pak': b'0.1.2 bundle'})
    assert _install('update')['result'] == {'outcome': 'installed', 'version': '0.1.2'}
    new = client.require(check_update=True)
    assert sorted(calls) == sorted((pack, new / 'TexturePacks' / pack.name) for pack in (first.parent, disabled))
    assert not list((old / 'TexturePacks').iterdir())
    command = launch.settings_window_command(client_folder=new, play_root=shelf.play_root())
    program = Path(command.args[0]).parent
    for file, data in ((first, b'first'), (second, b'second'), (disabled, b'third')):
        assert (program / file.relative_to(old)).read_bytes() == data
    assert Path(command.args[command.args.index('--settings-path') + 1]).read_bytes() == original_settings
    assert all((old / name).is_file() and not (new / name).exists() for name in other)
    assert (new / 'Shaders/bundled.pak').read_bytes() == b'0.1.2 bundle'
    managed.purge()
    assert not old.exists()


def test_case_collision_leaves_the_whole_old_pack_in_place(server, monkeypatch):
    old = _install_011(server, monkeypatch)
    source = _asset(old, 'TexturePacks/My Pack/old.png')
    existing = 'TexturePacks/my pack/new.png'
    _publish_012(server, monkeypatch, assets={existing: b'newer pack'})
    monkeypatch.setattr(managed, 'sys', SimpleNamespace(platform='win32'))
    assert _install('update')['status'] == 'done'
    new = client.require()
    managed.purge()
    assert source.read_bytes() == b'player file'
    assert (new / existing).read_bytes() == b'newer pack'
    assert [item.name for item in (new / 'TexturePacks').iterdir()] == ['my pack']
    assert not (new / 'TexturePacks/my pack/old.png').exists()


@pytest.mark.parametrize('kind', ['symlink', 'reparse', 'bind mount'])
def test_linked_or_mounted_pack_stays_with_the_retired_version(server, monkeypatch, tmp_path, kind):
    old = _install_011(server, monkeypatch)
    external = _asset(tmp_path, 'external/untouched.png')
    pack = old / 'TexturePacks' / 'Linked Pack'
    pack.parent.mkdir()
    if kind == 'symlink':
        try:
            pack.symlink_to(external.parent, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f'Directory symlinks unavailable: {exc}')
    else:
        _asset(pack, 'keep.png')
        if kind == 'reparse':
            lstat = Path.lstat

            def reparse(path, *args, **kwargs):
                if path == pack:
                    return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return lstat(path, *args, **kwargs)

            monkeypatch.setattr(Path, 'lstat', reparse)
        else:
            # A same-device Linux bind mount is absent from Path.is_mount().
            encoded = os.fsencode(pack.resolve()).replace(b'\\', b'\\134').replace(b' ', b'\\040')
            monkeypatch.setattr(managed, 'sys', SimpleNamespace(platform='linux'))
            monkeypatch.setattr(managed, 'open', lambda *args: io.BytesIO(b'1 0 0:1 / ' + encoded + b' rw\n'),
                                raising=False)

    _publish_012(server, monkeypatch)
    assert _install('update')['status'] == 'done'
    new = client.require()
    managed.purge()
    assert not (new / 'TexturePacks' / pack.name).exists()
    assert external.read_bytes() == b'player file'
    if kind == 'symlink':
        assert pack.is_symlink()
    else:
        assert (pack / 'keep.png').read_bytes() == b'player file'


@pytest.mark.parametrize('failure', [PermissionError('locked pack'), OSError(errno.EXDEV, 'different volume')])
@pytest.mark.parametrize('during_game', [False, True])
def test_pack_rename_failure_does_not_block_update_or_launch(server, monkeypatch, caplog, failure, during_game):
    old = _install_011(server, monkeypatch)
    pack = _asset(old, 'TexturePacks/Locked/keep.png')
    movable = _asset(old, 'TexturePacks/Movable/move.png')
    _publish_012(server, monkeypatch)
    rename = os.rename

    def fail_rename(source, destination):
        if source == pack.parent:
            raise failure
        return rename(source, destination)

    monkeypatch.setattr(managed.os, 'rename', fail_rename)
    monkeypatch.setattr(managed, '_session_running', lambda: during_game)
    assert _install('update')['result']['outcome'] == ('pending' if during_game else 'installed')
    if during_game:
        assert client.require() == old and movable.is_file()
        monkeypatch.setattr(managed, '_session_running', lambda: False)
    new = client.require(check_update=True)
    assert new != old and managed.status()['error'] is None
    assert not (new / 'TexturePacks/Locked').exists()
    assert (new / movable.relative_to(old)).read_bytes() == b'player file'
    managed.purge()
    assert pack.read_bytes() == b'player file'
    assert 'could not move texture pack' in caplog.text


@pytest.mark.parametrize('empty_folder', [False, True])
def test_no_packs_means_no_move_or_destination_access(server, monkeypatch, empty_folder):
    old = _install_011(server, monkeypatch)
    if empty_folder:
        (old / 'TexturePacks').mkdir()
    _publish_012(server, monkeypatch)
    calls = []

    def track(method, name):
        def tracked(path, *args, **kwargs):
            if isinstance(path, Path) and 'TexturePacks' in path.parts:
                calls.append((name, path))
            return method(path, *args, **kwargs)
        return tracked

    with monkeypatch.context() as patch:
        for name in ('lstat', 'iterdir', 'mkdir'):
            patch.setattr(Path, name, track(getattr(Path, name), name))
        patch.setattr(managed.os, 'rename', track(os.rename, 'rename'))
        assert _install('update')['result'] == {'outcome': 'installed', 'version': '0.1.2'}
        new = client.require(check_update=True)
        managed.purge()

    expected = [('lstat', old / 'TexturePacks')]
    if empty_folder:
        expected.append(('iterdir', old / 'TexturePacks'))
    # Activation and cleanup add only read-only probes of the source folder.
    assert calls == expected * 2
    assert not old.exists() and not (new / 'TexturePacks').exists()
    state = managed._read()
    assert set(state) == {'active'} and set(state['active']) == {'version', 'dir', 'installedAt', 'commit', 'sha256'}


def test_startup_recovers_missing_packs_only_from_older_versions_when_idle(server, monkeypatch):
    _publish_012(server, monkeypatch)
    assert _install()['status'] == 'done'
    active = client.require()
    old, later = (active.parent / name for name in ('0.1.1-0123abcd', '0.1.3-0123abcd'))
    missing = 'TexturePacks/Older.zip'
    _asset(old, missing)
    conflict = _asset(old, 'TexturePacks/Current/old.png')
    keep = _asset(active, 'TexturePacks/Current/keep.png', b'current pack')
    future = _asset(later, 'TexturePacks/Later.zip')

    with monkeypatch.context() as patch:
        patch.setattr(managed, '_session_running', lambda: True)
        managed.startup()
        assert (old / missing).is_file() and not (active / missing).exists()
    managed.purge()
    assert (old / missing).is_file() and not (active / missing).exists()
    managed.startup()

    assert (active / missing).read_bytes() == b'player file' and not (old / missing).exists()
    assert keep.read_bytes() == b'current pack' and not (keep.parent / conflict.name).exists()
    assert conflict.is_file() and future.is_file()


def test_cleanup_checks_for_texture_packs_added_after_activation(server, monkeypatch):
    old = _install_011(server, monkeypatch)
    _publish_012(server, monkeypatch)
    assert _install('update')['status'] == 'done'
    added = _asset(old, 'TexturePacks/Late.zip')
    managed.purge()
    assert added.read_bytes() == b'player file'


def test_a_failed_update_leaves_the_old_version_active(server, monkeypatch):
    server.publish('1.0.7')
    assert _install()['status'] == 'done'
    old = client.require()
    good = server.publish('1.0.8')
    server.publish('1.0.8', zip_bytes=good + b'tail')
    record = _install('update')
    assert record['status'] == 'failed'
    status = managed.status()
    assert status['state'] == 'installed' and status['installed']['version'] == '1.0.7'
    assert status['error'] and status['errorAction'] == 'update'
    assert client.require() == old and (old / client.SOURCE_EXE).is_file()
    assert _versions() == ['1.0.7'] and _leftovers() == []
    # The next good try clears the reason.
    server.publish('1.0.8')
    stub_release(monkeypatch, version='1.0.8')
    assert _install('update')['status'] == 'done' and managed.status()['error'] is None


def test_an_update_waits_for_the_game_to_close(server, monkeypatch):
    server.publish('1.0.7')
    assert _install()['status'] == 'done'
    old = client.require()
    server.publish('1.0.8')
    stub_release(monkeypatch, version='1.0.8')
    running = {'now': True}
    monkeypatch.setattr(managed, '_session_running', lambda: running['now'])
    record = _install('update')
    assert record['result'] == {'outcome': 'pending', 'version': '1.0.8'}
    status = managed.status()
    assert status['installed']['version'] == '1.0.7' and status['pending']['version'] == '1.0.8'
    assert client.require() == old
    managed.purge()
    assert _versions() == ['1.0.7', '1.0.8']             # nothing removed while a game runs
    running['now'] = False
    assert managed.status()['installed']['version'] == '1.0.8' and managed.status()['pending'] is None
    assert client.require() != old


def test_update_needs_an_installed_client(server):
    with pytest.raises(managed.InstallError, match='not installed yet'):
        managed.start('update')
    with pytest.raises(managed.InstallError):
        managed.start('delete')


# --------------------------------------------------------------------------- cancel, one at a time

def test_cancel_stops_the_download_and_leaves_nothing(server):
    data = server.publish('1.0.7')
    reached, go = threading.Event(), threading.Event()

    def slow(at):
        if at:
            reached.set()
            go.wait(10)
    server.routes[f'{HOST}/NucleusClient-1.0.7-win64.zip'] = Reply(
        200, data, {'Content-Length': str(len(data))}, chunk=max(1, len(data) // 4), on_chunk=slow)
    job_id = managed.start('install')
    assert reached.wait(10)
    with pytest.raises(jobs.JobBusy):
        managed.start('install')
    status = managed.status()
    assert status['state'] == 'installing' and status['job']['phase'] == 'downloading'
    assert managed.cancel() is True
    go.set()
    record = _wait(job_id)
    assert record['status'] == 'cancelled'
    assert managed.status()['state'] == 'not_installed' and managed.status()['error'] is None
    assert _leftovers() == [] and _versions() == []
    assert managed.cancel() is False


def test_cancel_returns_at_once_while_the_server_sends_nothing(server):
    # The server stops sending partway: the Cancel must not wait for it (or for the read timeout).
    data = server.publish('1.0.7')
    reached, go = threading.Event(), threading.Event()

    def stall(at):
        if at:
            reached.set()
            go.wait(20)
    server.routes[f'{HOST}/NucleusClient-1.0.7-win64.zip'] = Reply(
        200, data, {'Content-Length': str(len(data))}, chunk=max(1, len(data) // 4), on_chunk=stall)
    job_id = managed.start('install')
    try:
        assert reached.wait(10)
        asked = time.monotonic()
        assert managed.cancel() is True
        record = _wait(job_id, timeout=5)
        assert record['status'] == 'cancelled'
        assert time.monotonic() - asked < 1.5
        status = managed.status()
        assert status['state'] == 'not_installed' and status['error'] is None
        assert _leftovers() == [] and _versions() == []       # the partial download is gone already
    finally:
        go.set()
    readers = [t for t in threading.enumerate() if t.name == 'client-download-reader']
    for reader in readers:
        reader.join(5)
        assert not reader.is_alive()                          # the abandoned reader ended on its own


def test_a_feed_that_cannot_be_read_is_a_plain_check_error(server):
    status = managed.check(force=True)
    assert status['checkError'] == 'The download server answered HTTP 404. Try again later.'
    assert status['available'] is None and status['state'] == 'not_installed'


def test_startup_tidies_what_a_crash_left(server):
    root = managed.managed_root()
    (root / managed.STAGING_DIR / ('a' * 32)).mkdir(parents=True)
    (root / managed.DOWNLOADS_DIR).mkdir(parents=True)
    (root / managed.DOWNLOADS_DIR / ('b' * 32 + '.zip')).write_bytes(b'partial')
    (root / managed.VERSIONS_DIR / '1.0.5-0123abcd').mkdir(parents=True)
    managed.startup()
    assert _leftovers() == [] and _versions() == []


# --------------------------------------------------------------------------- the routes

@pytest.fixture
def web(server):
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    return app.test_client()


def test_the_routes(web, server):
    server.publish('1.0.7')
    assert web.get('/api/play/client/managed').get_json()['managed']['state'] == 'not_installed'
    checked = web.post('/api/play/client/managed/check', json={'force': True}, headers=WINDOW).get_json()
    assert checked['managed']['available']['version'] == '1.0.7'
    started = web.post('/api/play/client/managed/install', json={}, headers=WINDOW).get_json()
    record = _wait(started['job_id'])
    assert record['status'] == 'done'
    shelf_answer = web.get('/api/play/shelf').get_json()
    assert shelf_answer['managed']['installed']['version'] == '1.0.7'
    assert shelf_answer['client']['source'] == 'managed' and shelf_answer['client']['valid'] is True
    assert web.post('/api/play/client/managed/cancel', json={}, headers=WINDOW).get_json()['cancelled'] is False
    refused = web.post('/api/play/client/managed/update', json={}, headers={'X-Nucleus-UI-Key': 'wrong'})
    assert refused.status_code == 403


def _package_root(exe):
    return Path(exe).parents[len(Path(platforms.host().source_exe).parts) - 1]


@pytest.fixture(params=platforms.ALL, ids=lambda platform: platform.feed_dir)
def launch_site(request, web, server, monkeypatch, tmp_path):
    """Launch through the window route against the documented loopback feed on each platform."""
    platform = request.param
    bodies, requested, started = {}, [], []
    stalls = {}
    key = server.key

    def stall(path, *, headers=False, drip=False):
        reached, release, disconnected = threading.Event(), threading.Event(), threading.Event()
        stalls[path] = (headers, reached, release, drip, disconnected)
        return (reached, release, disconnected) if drip else (reached, release)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            requested.append(path)
            if path not in bodies:
                self.send_error(404)
                return
            body = bodies[path]
            pause = stalls.get(path)
            if pause and pause[3] and not pause[2].is_set():
                headers, reached, release, _, disconnected = pause
                try:
                    if headers:
                        self.wfile.write(b'HTTP/1.1 200 OK\r\nX-Drip: ')
                        piece = b' '
                    else:
                        self.wfile.write(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n')
                        piece = b'1\r\n \r\n'
                    reached.set()
                    while not release.wait(0.03):
                        self.wfile.write(piece)
                except OSError:
                    disconnected.set()
                return
            if pause and pause[0] and not pause[2].is_set():
                pause[1].set()
                pause[2].wait(10)
            try:
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                if pause and not pause[0] and not pause[2].is_set():
                    self.wfile.write(body[:1])
                    pause[1].set()
                    pause[2].wait(10)
                    body = body[1:]
                self.wfile.write(body)
            except OSError:
                pass   # the caller already timed out

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as http:
        thread = threading.Thread(target=http.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        directory = platform.path_prefix.rstrip('/')
        feed_path = f'{directory}/latest.json'
        origin = f'http://127.0.0.1:{http.server_port}'
        pem = tmp_path / 'feed.pem'
        pem.write_text(key.pem, encoding='ascii')
        monkeypatch.setenv(client_feed.TEST_FEED_ENV, origin + feed_path)
        monkeypatch.setenv(client_feed.TEST_KEY_ENV, str(pem))
        monkeypatch.setenv('NUCLEUS_APP_VERSION', '0.10.1')
        monkeypatch.setattr(platforms, 'host', lambda: platform)
        if platform is platforms.LINUX:
            monkeypatch.setattr(os, 'confstr', lambda _: 'glibc 2.39', raising=False)
        monkeypatch.setattr(client, 'cpu_refused', lambda: False)
        monkeypatch.setattr(client_feed, 'production_source', lambda *_: pytest.fail('unexpected production feed'))
        monkeypatch.setattr(managed, 'make_fetcher', client_feed.Fetcher)
        monkeypatch.setattr(launch, 'retail_iso', lambda: tmp_path / 'stand-in.iso')
        monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)
        monkeypatch.setattr(launch, 'run_session',
                            lambda job, command, **kwargs: started.append(command) or {'outcome': 'quit'})

        def read_info(exe, *, cwd):
            version = _package_root(exe).name.split('-')[0]
            return client.clean_info({'version': version, 'engine': 'source', 'cpu_supported': True,
                                      'fighters_dir': True, 'no_dialogs': True, **RELEASE_BUILD})
        monkeypatch.setattr(client, 'read_info', read_info)

        def publish(version, *, valid=True, min_app='0.10.0'):
            if platform is platforms.LINUX:
                archive, manifest, info = linux_release(version)
                feed = linux_feed(archive, manifest, info, base=origin + directory, min_app=min_app)
            elif platform is platforms.MAC:
                archive, manifest, info = mac_release(version)
                feed = mac_feed((archive, manifest, info), base=origin + directory, min_app=min_app)
            else:
                archive, manifest, info = client_release(version)
                feed = make_feed(archive, manifest, info, base=origin + directory, min_app=min_app)
            signed = (key if valid else Key()).sign(feed)
            bodies.update({feed_path: json.dumps(signed).encode(), f'{directory}/{info["name"]}.zip': archive,
                           f'{directory}/{info["name"]}.manifest.json': manifest})

        def start():
            return web.post('/api/play/launch/vanilla', json={'target': 'mu'}, headers=WINDOW)

        try:
            publish('1.0.7')
            installed = _install()
            assert installed['status'] == 'done', installed
            requested.clear()
            yield start, publish, feed_path, requested, started, stall
        finally:
            for _, _, release, _, _ in stalls.values():
                release.set()
            http.shutdown()
            thread.join()
            request = managed._checking
            if request is not None:
                try:
                    request.result(timeout=3)
                except client_feed.FeedError:
                    pass


@contextmanager
def _make_feed_unreachable(monkeypatch, feed_path):
    # Keep the port reserved and unlistened to, on the same loopback interface.
    with socket() as unused, monkeypatch.context() as env:
        unused.bind(('127.0.0.1', 0))
        env.setenv(client_feed.TEST_FEED_ENV, f'http://127.0.0.1:{unused.getsockname()[1]}{feed_path}')
        yield


@pytest.mark.parametrize('launch_site', (platforms.LINUX, platforms.MAC), indirect=True)
def test_posix_install_directories_are_private_under_a_permissive_umask(launch_site, monkeypatch):
    _, publish, _, _, _, _ = launch_site
    root = managed.managed_root()
    managed_dirs = [root, *(root / name for name in (managed.VERSIONS_DIR, managed.STAGING_DIR, managed.DOWNLOADS_DIR))]
    modes = {}
    if os.name != 'posix':
        # Exercise the POSIX branch on a Windows test runner. Native runs inspect the resulting modes.
        monkeypatch.setattr(client_feed, 'os', SimpleNamespace(**(vars(os) | {'name': 'posix'})))
        monkeypatch.setattr(Path, 'chmod', lambda path, mode: modes.update({path: mode}))
    for path in managed_dirs:
        path.chmod(0o777)
    old_umask = os.umask(0)
    try:
        publish('1.0.8')
        assert _install('update')['status'] == 'done'
    finally:
        os.umask(old_umask)
    final = client.require()
    sys_dir = client.sys_directory(final)
    if os.name == 'posix':
        assert all(stat.S_IMODE(path.stat().st_mode) == 0o700 for path in [*managed_dirs, final, sys_dir])
    else:
        staged = next(path for path in modes if path.parent == root / managed.STAGING_DIR)
        assert all(modes[path] == 0o700 for path in [*managed_dirs, staged, staged / sys_dir.relative_to(final)])


def test_play_checks_again_after_the_page_said_up_to_date_and_requires_the_update(launch_site, web):
    start, publish, feed_path, requested, started, _ = launch_site
    page = web.post('/api/play/client/managed/check', json={'force': True}, headers=WINDOW).get_json()
    assert page['managed']['updateAvailable'] is False and requested == [feed_path]

    publish('1.0.8')
    reply = start()
    assert reply.status_code == 409
    failure = reply.get_json()
    assert failure['code'] == 'client_update_required'
    assert failure['offer']['version'] == '1.0.8'
    assert failure['error'] == 'Update required: everyone online has to be on the same version.'
    assert requested == [feed_path, feed_path] and not started
    assert web.get('/api/play/shelf').get_json()['managed']['updateAvailable'] is True

    updated = web.post('/api/play/client/managed/update', json={}, headers=WINDOW).get_json()
    assert _wait(updated['job_id'])['status'] == 'done'
    reply = start()
    assert reply.status_code == 200
    assert _wait(reply.get_json()['job_id'])['status'] == 'done'
    assert _package_root(started[0].args[0]).name.startswith('1.0.8-')
    assert web.get('/api/play/shelf').get_json()['managed']['updateAvailable'] is False


@pytest.mark.parametrize('outcome', ['same', 'unreachable', 'bad_signature', 'timeout'])
def test_play_starts_without_a_verified_newer_offer(launch_site, web, outcome, monkeypatch, caplog):
    start, publish, feed_path, requested, started, stall = launch_site
    if outcome != 'same':
        # A previous successful check must not lock the player out after the next check fails.
        publish('1.0.8')
        assert start().status_code == 409
        requested.clear()
    if outcome == 'unreachable':
        with _make_feed_unreachable(monkeypatch, feed_path):
            reply = start()
        assert 'could not reach the download server' in caplog.text
    else:
        if outcome == 'bad_signature':
            publish('1.0.8', valid=False)
        if outcome == 'timeout':
            # The launch waits 0.25 s. The stalled request itself runs 8 s (its idle limit and its
            # own deadline; the stall holds 10 s), so a start well inside that, with 'timed out'
            # in the log, is the launch deadline's doing. The 5 s bound has room for a busy machine.
            monkeypatch.setattr(managed, 'LAUNCH_CHECK_TIMEOUT', 0.25)
            monkeypatch.setattr(managed, 'make_fetcher', lambda src, **_: client_feed.Fetcher(src, timeout=8))
            stall(feed_path)
        began = time.monotonic()
        reply = start()
        assert requested == [feed_path]
        if outcome == 'timeout':
            assert time.monotonic() - began < 5
            assert 'the launch update check timed out' in caplog.text
        if outcome == 'bad_signature':
            assert 'The client feed is not signed by Nucleus' in caplog.text
    assert reply.status_code == 200
    assert _wait(reply.get_json()['job_id'])['status'] == 'done'
    assert _package_root(started[0].args[0]).name.startswith('1.0.7-')
    status = web.get('/api/play/shelf').get_json()['managed']
    assert status['updateAvailable'] is (outcome != 'same')
    if outcome in ('unreachable', 'bad_signature'):
        assert status['checkError']


def test_page_and_launch_share_one_request_and_second_start_is_refused(launch_site, web, monkeypatch):
    start, publish, feed_path, requested, started, stall = launch_site
    publish('1.0.8')
    reached, release = stall(feed_path)
    launch_waits = threading.Event()
    real_request = managed._feed_request

    def request(*, use_cache=False):
        future = real_request(use_cache=use_cache)
        if not use_cache:
            launch_waits.set()
        return future

    monkeypatch.setattr(managed, '_feed_request', request)
    monkeypatch.setattr(managed, 'CHECK_EVERY', 0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        page = pool.submit(web.post, '/api/play/client/managed/check', json={}, headers=WINDOW)
        try:
            assert reached.wait(2)
            launch_request = pool.submit(start)
            assert launch_waits.wait(2)
            for path, body in [('/api/play/launch/retail', {'target': 'mu'}),
                               ('/api/play/replay', {'path': 'stand-in.slp'})]:
                response = web.post(path, json=body, headers=WINDOW)
                assert response.status_code == 409
                assert 'already starting' in response.get_json()['error']
                assert not launch_request.done()   # the refusal arrived while the first check was still waiting
            assert requested == [feed_path]
        finally:
            release.set()
        verdict = launch_request.result(timeout=3).get_json()
        assert verdict['code'] == 'client_update_required'
        status = page.result(timeout=3).get_json()['managed']
        assert status['available'] == verdict['offer']
        assert status['verifiedAt'] == verdict['verifiedAt']
        expected = [feed_path]
        if platforms.host() is platforms.LINUX:
            package = platforms.LINUX.package_name('1.0.8')
            expected.append(f'{feed_path.rsplit("/", 1)[0]}/{package}.manifest.json')
        assert requested == expected and not started

    # A failing page check that returns after the verdict must preserve that verified offer.
    publish('1.0.8', valid=False)
    failed = web.post('/api/play/client/managed/check', json={'force': True}, headers=WINDOW).get_json()['managed']
    assert 'not signed' in failed['checkError']
    assert failed['available'] == verdict['offer'] and failed['updateAvailable']
    assert failed['verifiedAt'] == verdict['verifiedAt']


def test_repeated_launch_timeouts_do_not_start_more_feed_requests(launch_site, monkeypatch):
    start, _, feed_path, requested, started, stall = launch_site
    # Each launch gives up on the feed after 0.15 s. The one request they share must outlive both
    # and end at its own deadline (FEED_REQUEST_TIMEOUT, 8 s): the stall holds the feed for 10 s
    # and the idle limit is above that, so neither can end it first, and a busy machine has the
    # 8 s for the two launches.
    monkeypatch.setattr(managed, 'LAUNCH_CHECK_TIMEOUT', 0.15)
    monkeypatch.setattr(managed, 'FEED_SOCKET_TIMEOUT', 12)
    reached, release = stall(feed_path, headers=True)
    try:
        for _ in range(2):
            response = start()
            assert response.status_code == 200
            assert _wait(response.get_json()['job_id'])['status'] == 'done'
        assert reached.is_set()
        assert requested == [feed_path] and len(started) == 2
        assert managed._checking is not None
        assert managed.check(force=True)['checkError'] == client_feed.TIMEOUT_MESSAGE
        cleared = time.monotonic() + 3      # the request's worker lets go of it just after the deadline
        while managed._checking is not None and time.monotonic() < cleared:
            time.sleep(0.02)
        assert managed._checking is None and requested == [feed_path]
    finally:
        release.set()
    assert managed.check(force=True)['checkError'] is None
    assert requested == [feed_path, feed_path]


@pytest.mark.parametrize('next_check', ['page', 'start'])
def test_an_expired_check_cannot_hold_up_the_next_one(launch_site, monkeypatch, next_check):
    start, publish, feed_path, requested, started, _ = launch_site
    publish('1.0.8')
    monkeypatch.setattr(managed, 'FEED_REQUEST_TIMEOUT', 0.5)
    parked, release = threading.Event(), threading.Event()
    real_fetch = client_feed.fetch_offer

    def slow_completion(*args, **kwargs):
        offer = real_fetch(*args, **kwargs)
        if offer.version == '1.0.8':
            parked.set()
            assert release.wait(5)
        return offer

    monkeypatch.setattr(client_feed, 'fetch_offer', slow_completion)
    first = managed._feed_request()
    try:
        assert parked.wait(2)
        with pytest.raises(TimeoutError):
            first.result()
        publish('1.0.7')
        if next_check == 'page':
            assert managed.check()['available']['version'] == '1.0.7'
            assert not started
        else:
            response = start()
            assert response.status_code == 200
            assert _wait(response.get_json()['job_id'])['status'] == 'done'
            assert started
        assert requested == [feed_path, feed_path]
    finally:
        release.set()
        managed._release_feed_request(first)
    # The superseded worker must not publish its late answer over the fresh check.
    done = threading.Event()
    first.add_done_callback(lambda _: done.set())
    assert done.wait(2)
    status = managed.status()
    assert status['available']['version'] == '1.0.7' and not status['checkError']


@pytest.mark.parametrize('headers', [True, False], ids=['dripping-headers', 'dripping-body'])
def test_every_feed_entry_point_closes_a_dripping_connection_at_its_deadline(
        launch_site, monkeypatch, tmp_path, caplog, headers):
    start, _, feed_path, _, started, stall = launch_site
    # The deadline under test is `budget`. The drip never stops and never idles the socket, so
    # only that deadline can end a read before the drip is released (in `finally`, after every
    # wait). The waits get `slack` on top for a busy machine; budget + slack stays under the
    # fetcher's 4 s socket timeout, so no other limit can stand in for the deadline either.
    budget, slack = 0.5, 2.5
    fetcher = client_feed.Fetcher(client_feed.source(), timeout=4)
    offer = client_feed.fetch_offer(fetcher)
    feed_url = fetcher.src.feed_url
    path_for = lambda url: urlsplit(url).path
    monkeypatch.setattr(client_feed.Fetcher, 'FILE_LIST_TIMEOUT', budget)
    monkeypatch.setattr(client_feed.Fetcher, 'DOWNLOAD_TIMEOUT', budget)
    monkeypatch.setattr(managed, 'FEED_REQUEST_TIMEOUT', budget)
    monkeypatch.setattr(managed, 'LAUNCH_CHECK_TIMEOUT', budget + slack)
    entry_points = {
        'Fetcher.get_bytes': (feed_path, lambda: fetcher.get_bytes(feed_url, limit=client_feed.MAX_FEED_BYTES)),
        'Fetcher.download': (path_for(offer.url), lambda: fetcher.download(
            offer.url, tmp_path / 'drip.zip', size=offer.size, sha256=offer.sha256, suffix='.zip')),
        'fetch_offer': (feed_path, lambda: client_feed.fetch_offer(fetcher)),
        'fetch_file_list': (path_for(offer.manifest_url), lambda: client_feed.fetch_file_list(fetcher, offer)),
    }
    local_only = {'parse_version', 'app_version_tuple', 'production_source', 'source', 'checked_url', 'canonical_bytes',
                  'strict_json', 'verify_signed', 'parse_feed', 'read_feed', 'safe_member_path', 'read_manifest',
                  'check_bytes', 'default_set_mode', 'ensure_install_directory', 'extract'}
    public_functions = {name for name, fn in inspect.getmembers(client_feed, inspect.isfunction)
                        if fn.__module__ == client_feed.__name__ and not name.startswith('_')}
    public_fetcher_methods = {f'Fetcher.{name}' for name, _ in inspect.getmembers(type(fetcher), inspect.isfunction)
                              if not name.startswith('_')}
    assert set(entry_points) == (public_functions - local_only) | public_fetcher_methods

    def times_out(read):
        with pytest.raises(client_feed.FeedError, match='took too long'):
            read()

    with ThreadPoolExecutor(max_workers=1) as pool:
        for name, (path, read) in entry_points.items():
            reached, release, disconnected = stall(path, headers=headers, drip=True)
            try:
                attempt = pool.submit(times_out, read)
                attempt.result(timeout=budget + slack)
                assert reached.is_set(), name
                assert disconnected.wait(slack), name
            finally:
                release.set()

    # The same failure is treated like an unreachable feed on a real start through the window route.
    _, release, disconnected = stall(feed_path, headers=headers, drip=True)
    try:
        began = time.monotonic()
        response = start()
        # Under the launch's own limit (budget + slack): the feed request's deadline ended the wait.
        assert time.monotonic() - began < budget + slack
        assert response.status_code == 200
        assert _wait(response.get_json()['job_id'])['status'] == 'done'
        assert _package_root(started[0].args[0]).name.startswith('1.0.7-')
        assert 'the launch update check' in caplog.text
        assert disconnected.wait(slack)
    finally:
        release.set()
    assert managed.check()['checkError'] is None         # a completed timeout is retryable too


@pytest.mark.parametrize('stage', ['feed headers', 'feed body', 'manifest headers', 'manifest body', 'zip headers', 'zip body'])
def test_cancel_during_any_network_stage_of_an_update(launch_site, web, stage):
    start, publish, feed_path, requested, started, stall = launch_site
    publish('1.0.8')
    assert start().status_code == 409
    package = platforms.host().package_name('1.0.8')
    directory = feed_path.rsplit('/', 1)[0]
    paths = {'feed': feed_path, 'manifest': f'{directory}/{package}.manifest.json', 'zip': f'{directory}/{package}.zip'}
    reached, release, disconnected = stall(paths[stage.split()[0]], headers=stage.endswith('headers'), drip=True)
    # The drip never ends on its own and a deadline would end the job as 'failed', so 'cancelled'
    # is Cancel's doing, and the drip seeing its connection close before the release below is
    # Cancel closing it. The waits only have room for a busy machine.
    try:
        response = web.post('/api/play/client/managed/update', json={}, headers=WINDOW)
        assert response.status_code == 200
        assert reached.wait(10), requested
        assert web.post('/api/play/client/managed/cancel', json={}, headers=WINDOW).get_json()['cancelled']
        record = _wait(response.get_json()['job_id'], timeout=5)
        assert record['status'] == 'cancelled'
        status = managed.status()
        assert status['job'] is None and status['retryPlay']
        assert 'update was canceled' in status['error']
        assert status['installed']['version'] == '1.0.7' and not started
        assert not _leftovers()
        assert disconnected.wait(3)
    finally:
        release.set()


@pytest.mark.parametrize('asset', ['manifest.json', 'zip'])
def test_stalled_update_times_out_then_the_installed_client_can_start_offline(launch_site, web, monkeypatch, asset):
    start, publish, feed_path, _, started, stall = launch_site
    publish('1.0.8')
    assert start().status_code == 409
    package = platforms.host().package_name('1.0.8')
    reached, release = stall(f'{feed_path.rsplit("/", 1)[0]}/{package}.{asset}')
    monkeypatch.setattr(client_feed.Fetcher, 'FILE_LIST_TIMEOUT', 0.5)
    monkeypatch.setattr(client_feed.Fetcher, 'DOWNLOAD_TIMEOUT', 0.5)
    # The stall holds the asset for 10 s and the idle limit is the Fetcher's own 30 s, so the
    # update failing with the timeout message inside these waits (under 10 s after the stall
    # began) is the 0.5 s deadline's doing. The waits only have room for a busy machine.
    try:
        update = web.post('/api/play/client/managed/update', json={}, headers=WINDOW).get_json()
        assert reached.wait(10)
        record = _wait(update['job_id'], timeout=6)
        assert record['status'] == 'failed' and client_feed.TIMEOUT_MESSAGE in record['error'], record
        status = managed.status()
        assert status['retryPlay'] and status['error'] == record['error']

        with _make_feed_unreachable(monkeypatch, feed_path):
            reply = start()
            assert reply.status_code == 200
            assert _wait(reply.get_json()['job_id'])['status'] == 'done'
        assert _package_root(started[0].args[0]).name.startswith('1.0.7-')
    finally:
        release.set()

    assert managed.status()['retryPlay']
    reply = start()
    assert reply.status_code == 409 and reply.get_json()['offer']['version'] == '1.0.8'
    status = managed.status()
    assert not status['retryPlay'] and status['error'] == record['error']


def test_a_newer_client_that_needs_a_newer_app_still_blocks_play(launch_site):
    start, publish, _, _, started, _ = launch_site
    publish('1.0.8', min_app='0.11.0')
    reply = start()
    assert reply.status_code == 409
    assert reply.get_json()['offer']['appTooOld'] is True
    assert 'Update SSBM Nucleus to 0.11.0 or newer first.' in reply.get_json()['error']
    assert not started


def test_the_managed_replay_viewer_also_requires_a_verified_update(launch_site, web):
    _, publish, feed_path, requested, started, _ = launch_site
    publish('1.0.8')
    reply = web.post('/api/play/replay', json={'path': 'stand-in.slp'}, headers=WINDOW)
    assert reply.status_code == 409
    assert reply.get_json()['code'] == 'client_update_required'
    assert requested == [feed_path] and not started
