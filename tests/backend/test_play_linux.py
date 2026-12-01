"""Nucleus Unlocked on Linux (play/platforms.py and every rule that takes a platform): its own signed
feed, its package (a ZIP and sidecar like the Windows one, with the programs marked executable), the
release-build check that reads the game library itself, the install, and the command that starts the
game. The platform is handed to each rule as a value, so all of this runs on any host; the few
checks that need real file modes are skipped where there are none. No network, throwaway keys."""
from tests.paths import BACKEND, REPO
import hashlib
import io
import json
import os
import platform as system_platform
import stat
import struct
import sys
import threading
import time
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

from core import jobs  # noqa: E402
from play import client, client_feed, launch, managed, platforms, routing, shelf  # noqa: E402
from play.routes.play import play_bp  # noqa: E402
from tests.backend.test_play_client_feed import Key, Session, encoded, make_feed, make_release  # noqa: E402
from tests.backend.test_play_shelf import use_installed_client  # noqa: E402

LINUX, WINDOWS = platforms.LINUX, platforms.WINDOWS
LINUX_HOST = 'https://releases.ssbmnucleus.net/client/linux'
WINDOWS_HOST = 'https://releases.ssbmnucleus.net/client/windows'
COMMIT = '6cd53a2146841c2158606f702f2e923a95907cbf'
#: What the Linux program answers (0.1.1): it cannot read its own library, so three fields are null.
LINUX_INFO = {'version': '0.1.1', 'product': 'Nucleus', 'upstream': 'Melee Unlocked', 'engine': 'source',
              'cpu_baseline': 'AVX2', 'cpu_supported': True, 'game_library': None, 'plugin_format': None,
              'plugin_abi': None, 'linked_fighters': None, 'fighters_folder': None, 'fighters_dir': True,
              'no_crash_dialog': True, 'no_dialogs': True, 'public_build': True, 'game_public_build': None}


# --------------------------------------------------------------------------- stand-ins

def fake_elf(*exported, undefined=()):
    """A minimal 64-bit little-endian ELF file whose dynamic symbol table defines `exported` (and
    names `undefined` without defining them): what client.library_exports reads of melee_game.so."""
    names = b'\0'
    symbols = struct.pack('<IBBHQQ', 0, 0, 0, 0, 0, 0)
    for name, defined_in in [(n, 7) for n in exported] + [(n, 0) for n in undefined]:
        symbols += struct.pack('<IBBHQQ', len(names), 0x11, 0, defined_in, 0x1000, 4)
        names += name.encode() + b'\0'
    names_at, symbols_at = 64, 64 + len(names)
    sections_at = symbols_at + len(symbols)
    header = bytearray(64)
    header[:6] = b'\x7fELF\x02\x01'
    struct.pack_into('<Q', header, 0x28, sections_at)
    struct.pack_into('<HH', header, 0x3A, 64, 3)
    table = struct.pack('<IIQQQQIIQQ', 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    table += struct.pack('<IIQQQQIIQQ', 0, 3, 0, 0, names_at, len(names), 0, 0, 1, 0)             # .dynstr
    table += struct.pack('<IIQQQQIIQQ', 0, 11, 0, 0, symbols_at, len(symbols), 1, 1, 8, 24)       # .dynsym
    return bytes(header) + names + symbols + table


PROGRAM = b'\x7fELF source port ' + ' '.join(client.LAUNCH_OPTIONS).encode() + b' --print-info'
RELEASE_LIBRARY = fake_elf('mu_fighter_plugin_info', 'mu_public_build')
DEVELOPMENT_LIBRARY = fake_elf('mu_fighter_plugin_info', undefined=('mu_public_build',))
LINUX_FILES = {
    'melee_source': PROGRAM,
    'melee_game.so': RELEASE_LIBRARY,
    'Nucleus.sh': b'#!/bin/sh\nexec ./melee_source "$@"\n',
    'bin/spirv-cross': b'\x7fELF tool',
    'lib/libSDL2-2.0.so.0': b'\x7fELF library',
    'Sys/codes.ini': b'[codes]\n',
    'README.txt': b'Nucleus Unlocked for Linux\n',
}
LINUX_PROGRAMS = ('melee_source', 'Nucleus.sh', 'bin/spirv-cross')


def linux_release(version='0.1.1', files=None, *, programs=LINUX_PROGRAMS, platform='linux-x86_64', name=None,
                  modes=None, extra_entries=(), entry_changes=None, print_info=None, min_glibc=None):
    """(zip, sidecar bytes, sidecar) of a Linux client as the client's tools/package_linux_release.py is
    to write it: the Windows layout (one folder, release-manifest.json inside, the sidecar beside the
    ZIP with `zip`), plus "platform" and "executable": true on the programs."""
    files = dict(LINUX_FILES if files is None else files)
    name = name or LINUX.package_name(version)
    entries = []
    for path, data in sorted(files.items()):
        entry = {'path': path, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        if path in programs:
            entry['executable'] = True
        entry.update((entry_changes or {}).get(path, {}))
        entries.append(entry)
    sidecar = {'format': 1, 'kind': client_feed.MANIFEST_KIND, 'name': name, 'version': version,
               'git_commit': COMMIT, 'git_dirty': False, 'created': '2026-11-25T20:00:00Z',
               'toolchains': {'host': 'GNU 14.2.0', 'game': 'GNU 14.2.0'}, 'plugin_format': None,
               'plugin_abi': None, 'notes': [], 'print_info': {**LINUX_INFO, 'version': version, **(print_info or {})},
               'files': entries}
    if platform is not None:
        sidecar['platform'] = platform
    if min_glibc is not None:
        sidecar['min_glibc'] = min_glibc
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path, data in sorted(files.items()):
            info = zipfile.ZipInfo(f'{name}/{path}', date_time=(2026, 11, 25, 20, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (modes or {}).get(path, 0o100755 if path in programs else 0o100644) << 16
            archive.writestr(info, data)
        info = zipfile.ZipInfo(f'{name}/{client_feed.INNER_MANIFEST}', date_time=(2026, 11, 25, 20, 0, 0))
        info.external_attr = 0o100644 << 16
        archive.writestr(info, (json.dumps(sidecar, indent=2) + '\n').encode())
        for path, data, mode in extra_entries:
            info = zipfile.ZipInfo(path, date_time=(2026, 11, 25, 20, 0, 0))
            info.external_attr = mode << 16
            archive.writestr(info, data)
    data = buffer.getvalue()
    sidecar['zip'] = {'name': f'{name}.zip', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return data, json.dumps(sidecar, indent=2).encode(), sidecar


def platform_entry(zip_bytes, sidecar_bytes, sidecar, base):
    return {'url': f'{base}/{sidecar["name"]}.zip', 'size': len(zip_bytes),
            'sha256': hashlib.sha256(zip_bytes).hexdigest(),
            'manifest': {'url': f'{base}/{sidecar["name"]}.manifest.json', 'size': len(sidecar_bytes),
                         'sha256': hashlib.sha256(sidecar_bytes).hexdigest()}}


def linux_feed(zip_bytes, sidecar_bytes, sidecar, *, base=LINUX_HOST, min_app='0.10.1'):
    return {'schema': client_feed.FEED_SCHEMA, 'format': 1, 'version': sidecar['version'], 'minAppVersion': min_app,
            'notes': f'Nucleus {sidecar["version"]}', 'pub_date': '2026-11-25T20:00:00Z', 'commit': COMMIT,
            'platforms': {LINUX.key: platform_entry(zip_bytes, sidecar_bytes, sidecar, base)}}


def source_of(key, platform):
    """The production origin and folder of `platform`, with a throwaway key."""
    return replace(client_feed.production_source(platform), public_key=key.public)


def offer_and_files(release=None, platform=LINUX):
    data, sidecar_bytes, sidecar = release or linux_release()
    key = Key()
    offer = client_feed.read_feed(encoded(key.sign(linux_feed(data, sidecar_bytes, sidecar))), source_of(key, platform))
    return data, client_feed.read_manifest(sidecar_bytes, offer)


def unpack(tmp_path, release=None, **kw):
    data, files = offer_and_files(release)
    archive = tmp_path / 'client.zip'
    archive.write_bytes(data)
    modes = {}
    kw.setdefault('set_mode', lambda path, mode: modes.__setitem__(
        Path(path).relative_to(tmp_path / 'out').as_posix(), mode))
    written = client_feed.extract(archive, tmp_path / 'out', files, **kw)
    return written, modes


# --------------------------------------------------------------------------- the platforms

def test_each_platform_has_its_own_feed_folder_and_names():
    assert WINDOWS.feed_url == 'https://releases.ssbmnucleus.net/client/windows/latest.json'
    assert LINUX.feed_url == 'https://releases.ssbmnucleus.net/client/linux/latest.json'
    assert (WINDOWS.path_prefix, LINUX.path_prefix) == ('/client/windows/', '/client/linux/')
    assert (WINDOWS.key, LINUX.key) == ('windows-x86_64', 'linux-x86_64')
    assert WINDOWS.package_name('0.1.1') == 'NucleusClient-0.1.1-win64'
    assert LINUX.package_name('0.1.1') == 'NucleusClient-0.1.1-linux-x86_64'
    assert LINUX.required_files == ('melee_source', 'melee_game.so') and LINUX.required_executables == ('melee_source',)
    assert WINDOWS.required_files == ('melee_source.exe', 'melee_game.dll') and WINDOWS.required_executables == ()


def test_what_a_shipped_windows_app_reads_is_unchanged():
    """A Windows 0.10.0 app reads exactly these; the Windows platform record must never drift from them."""
    assert client_feed.CLIENT_FEED_URL == WINDOWS.feed_url
    assert client_feed.CLIENT_PATH_PREFIX == WINDOWS.path_prefix
    assert client_feed.PLATFORM_KEY == WINDOWS.key
    assert client_feed.PACKAGE_NAME.format(version='0.1.1') == WINDOWS.package_name('0.1.1')
    assert client_feed.RELEASES_HOST == platforms.RELEASES_HOST
    assert (client.SOURCE_EXE, client.GAME_DLL, client.COMPAT_EXE) == (
        WINDOWS.source_exe, WINDOWS.game_library, WINDOWS.compat_exe)
    src = client_feed.production_source(WINDOWS)
    assert (src.feed_url, src.scheme, src.host, src.port, src.path_prefix, src.test, src.platform) == (
        client_feed.CLIENT_FEED_URL, 'https', 'releases.ssbmnucleus.net', 443, '/client/windows/', False, WINDOWS)


@pytest.mark.parametrize('system, expected', [
    ('win32', WINDOWS), ('linux', LINUX), ('linux2', LINUX), ('darwin', None), ('cygwin', None), (None, None)])
def test_which_computers_have_a_client(system, expected):
    assert platforms.for_system(system) is expected


def test_play_is_supported_on_windows_and_linux_and_says_so_elsewhere(monkeypatch):
    for system, supported in (('win32', True), ('linux', True), ('darwin', False)):
        monkeypatch.setattr(platforms.sys, 'platform', system)
        assert client.supported() is supported
    assert client.UNSUPPORTED == 'Nucleus Unlocked runs on Windows and Linux only for now.'
    # Where there is no client the names fall back to Windows; nothing is ever started there.
    assert platforms.host() is WINDOWS
    monkeypatch.setattr(platforms.sys, 'platform', 'linux')
    assert platforms.host() is LINUX and client.platform() is LINUX
    assert platforms.by_key('linux') is LINUX and platforms.by_key('windows-x86_64') is WINDOWS
    assert platforms.by_key('mac') is None


# --------------------------------------------------------------------------- the feed

def test_the_linux_feed_is_read_by_a_linux_app():
    data, sidecar_bytes, sidecar = linux_release()
    key = Key()
    offer = client_feed.read_feed(encoded(key.sign(linux_feed(data, sidecar_bytes, sidecar))), source_of(key, LINUX))
    assert offer.version == '0.1.1' and offer.platform is LINUX and offer.min_app_version == '0.10.1'
    assert offer.url == f'{LINUX_HOST}/NucleusClient-0.1.1-linux-x86_64.zip'
    assert offer.manifest_url == f'{LINUX_HOST}/NucleusClient-0.1.1-linux-x86_64.manifest.json'
    assert offer.size == len(data) and offer.commit == COMMIT


def test_a_feed_signed_for_one_platform_is_refused_by_the_other():
    key = Key()
    linux = encoded(key.sign(linux_feed(*linux_release())))
    windows = encoded(key.sign(make_feed(*make_release())))
    with pytest.raises(client_feed.FeedError, match='it has no Windows client'):
        client_feed.read_feed(linux, source_of(key, WINDOWS))
    with pytest.raises(client_feed.FeedError, match='it has no Linux client'):
        client_feed.read_feed(windows, source_of(key, LINUX))
    # And each is read by its own.
    assert client_feed.read_feed(windows, source_of(key, WINDOWS)).platform is WINDOWS
    assert client_feed.read_feed(linux, source_of(key, LINUX)).platform is LINUX


def test_a_feed_with_both_platforms_gives_each_its_own_and_keeps_each_in_its_folder():
    key = Key()
    win = make_release()
    lin = linux_release(version='1.0.7')
    both = make_feed(*win)
    both['platforms'][LINUX.key] = platform_entry(*lin, LINUX_HOST)
    signed = encoded(key.sign(both))
    assert client_feed.read_feed(signed, source_of(key, WINDOWS)).url.endswith('-win64.zip')
    assert client_feed.read_feed(signed, source_of(key, LINUX)).url.endswith('-linux-x86_64.zip')
    # A Linux entry that points into the Windows folder (or the reverse) is not a trusted address.
    crossed = make_feed(*win)
    crossed['platforms'][LINUX.key] = platform_entry(*lin, WINDOWS_HOST)
    with pytest.raises(client_feed.FeedError, match='does not trust'):
        client_feed.read_feed(encoded(key.sign(crossed)), source_of(key, LINUX))
    crossed = make_feed(*win, base=LINUX_HOST)
    with pytest.raises(client_feed.FeedError, match='does not trust'):
        client_feed.read_feed(encoded(key.sign(crossed)), source_of(key, WINDOWS))


@pytest.mark.parametrize('url', [
    'http://releases.ssbmnucleus.net/client/linux/x.zip',
    'https://releases.ssbmnucleus.net/client/windows/x.zip',
    'https://releases.ssbmnucleus.net/client/x.zip',
    'https://releases.ssbmnucleus.net/client/linux/../windows/x.zip',
    'https://releases.ssbmnucleus.net/client/linux%2Fx.zip',
    'https://releases.ssbmnucleus.net.example.com/client/linux/x.zip',
    'https://user@releases.ssbmnucleus.net/client/linux/x.zip',
    'https://releases.ssbmnucleus.net:8443/client/linux/x.zip',
])
def test_linux_downloads_stay_on_the_release_server_under_the_linux_folder(url):
    src = client_feed.production_source(LINUX)
    assert client_feed.checked_url(f'{LINUX_HOST}/x.zip', src, suffix='.zip')
    with pytest.raises(client_feed.FeedError):
        client_feed.checked_url(url, src, suffix='.zip')


def test_a_redirect_out_of_the_linux_folder_is_refused():
    from tests.backend.test_play_client_feed import Reply
    key = Key()
    src = source_of(key, LINUX)
    session = Session({f'{LINUX_HOST}/a.zip': Reply(302, headers={'Location': f'{WINDOWS_HOST}/a.zip'}),
                       f'{WINDOWS_HOST}/a.zip': b'never read'})
    with pytest.raises(client_feed.FeedError, match='does not trust'):
        client_feed.Fetcher(src, session=session).get_bytes(f'{LINUX_HOST}/a.zip', limit=100, suffix='.zip')
    assert session.asked == [f'{LINUX_HOST}/a.zip']


def test_the_real_feed_and_the_stand_in_follow_the_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(client_feed, '_frozen', lambda: False)
    assert client_feed.source({}, platform=LINUX).feed_url == LINUX.feed_url
    assert client_feed.source({}, platform=WINDOWS).feed_url == WINDOWS.feed_url
    key = Key()
    pem = tmp_path / 'key.pem'
    pem.write_text(key.pem, encoding='ascii')
    env = {client_feed.TEST_FEED_ENV: 'http://127.0.0.1:8123/latest.json', client_feed.TEST_KEY_ENV: str(pem)}
    stand_in = client_feed.source(env, platform=LINUX)
    assert stand_in.test is True and stand_in.platform is LINUX and stand_in.public_key == key.public
    # A packaged build reads neither variable, on either platform.
    monkeypatch.setattr(client_feed, '_frozen', lambda: True)
    for platform in (WINDOWS, LINUX):
        packaged = client_feed.source(env, platform=platform)
        assert packaged.test is False and packaged.feed_url == platform.feed_url
        assert packaged.public_key == client_feed.production_source(platform).public_key
    # Asked for this computer's, it answers for this computer.
    monkeypatch.setattr(platforms, 'host', lambda: LINUX)
    assert client_feed.source({}).feed_url == LINUX.feed_url and client_feed.production_source().platform is LINUX


# --------------------------------------------------------------------------- the sidecar

def test_the_linux_sidecar_names_its_platform_and_its_programs():
    _data, files = offer_and_files()
    assert files.name == 'NucleusClient-0.1.1-linux-x86_64' and files.platform is LINUX
    assert files.executables == frozenset(LINUX_PROGRAMS)
    assert set(files.files) == set(LINUX_FILES) and files.commit == COMMIT


@pytest.mark.parametrize('release, why', [
    (dict(platform=None), "it is for 'None', not for linux-x86_64"),
    (dict(platform='windows-x86_64'), "it is for 'windows-x86_64', not for linux-x86_64"),
    (dict(name='NucleusClient-0.1.1-win64'), 'it names its folder'),
    (dict(files={k: v for k, v in LINUX_FILES.items() if k != 'melee_source'}), 'it has no melee_source'),
    (dict(files={k: v for k, v in LINUX_FILES.items() if k != 'melee_game.so'}), 'it has no melee_game.so'),
    (dict(files={**LINUX_FILES, 'melee_source.exe': b'MZ'}, programs=('melee_source.exe',)),
     'it does not mark melee_source as a program'),
    (dict(programs=('Nucleus.sh',)), 'it does not mark melee_source as a program'),
    (dict(entry_changes={'README.txt': {'executable': 'yes'}}), 'does not say plainly whether it is a program'),
    (dict(entry_changes={'README.txt': {'executable': 1}}), 'does not say plainly whether it is a program'),
    (dict(files={**LINUX_FILES, 'lib/a:b.so': b'\x7fELF'}), 'a file path Nucleus refuses'),
    (dict(files={**LINUX_FILES, 'README.TXT': b'x'}), 'twice'),
])
def test_a_linux_sidecar_that_is_off_is_refused(release, why):
    data, sidecar_bytes, sidecar = linux_release(**release)
    key = Key()
    feed = linux_feed(data, sidecar_bytes, sidecar)
    if 'name' in release:      # the feed names the files the sidecar's own name would have
        feed['platforms'][LINUX.key] = platform_entry(data, sidecar_bytes, {'name': LINUX.package_name('0.1.1')},
                                                      LINUX_HOST)
    offer = client_feed.read_feed(encoded(key.sign(feed)), source_of(key, LINUX))
    with pytest.raises(client_feed.FeedError) as refused:
        client_feed.read_manifest(sidecar_bytes, offer)
    assert why in str(refused.value)


def test_a_windows_app_refuses_a_linux_sidecar_and_ignores_executable_marks():
    key = Key()
    # A Windows release whose sidecar marks a file executable installs as before: the mark means nothing there.
    data, sidecar_bytes, sidecar = make_release()
    marked = json.loads(sidecar_bytes)
    marked['files'][0]['executable'] = 'anything'
    marked_bytes = json.dumps(marked).encode()
    feed = make_feed(data, marked_bytes, sidecar)
    offer = client_feed.read_feed(encoded(key.sign(feed)), source_of(key, WINDOWS))
    files = client_feed.read_manifest(marked_bytes, offer)
    assert files.executables == frozenset() and files.platform is WINDOWS
    # One that says it is for Linux is refused, whatever else it says.
    marked['platform'] = 'linux-x86_64'
    marked_bytes = json.dumps(marked).encode()
    offer = client_feed.read_feed(encoded(key.sign(make_feed(data, marked_bytes, sidecar))), source_of(key, WINDOWS))
    with pytest.raises(client_feed.FeedError, match="it is for 'linux-x86_64', not for windows-x86_64"):
        client_feed.read_manifest(marked_bytes, offer)
    # Saying Windows, or nothing (every sidecar so far), is accepted.
    marked['platform'] = 'windows-x86_64'
    marked_bytes = json.dumps(marked).encode()
    offer = client_feed.read_feed(encoded(key.sign(make_feed(data, marked_bytes, sidecar))), source_of(key, WINDOWS))
    assert client_feed.read_manifest(marked_bytes, offer).version == '1.0.7'


# --------------------------------------------------------------------------- unpacking and file modes

def test_only_the_marked_programs_get_the_executable_bit(tmp_path):
    # The ZIP's own mode bits say the opposite of the sidecar everywhere: they are never used.
    lying = {path: (0o100644 if path in LINUX_PROGRAMS else 0o100777) for path in LINUX_FILES}
    written, modes = unpack(tmp_path, linux_release(modes=lying))
    assert written == sum(len(data) for data in LINUX_FILES.values())
    assert modes == {**{path: 0o644 for path in LINUX_FILES}, **{path: 0o755 for path in LINUX_PROGRAMS},
                     client_feed.INNER_MANIFEST: 0o644}
    assert (client_feed.MODE_PROGRAM, client_feed.MODE_FILE) == (0o755, 0o644)
    for path, data in LINUX_FILES.items():
        assert (tmp_path / 'out' / path).read_bytes() == data


@pytest.mark.parametrize('content, why', [
    (b'MZ a Windows program', 'is marked as a program but is not one'),
    (b'plain text', 'is marked as a program but is not one'),
    (b'', 'is marked as a program but is empty'),
])
def test_a_marked_file_that_is_not_a_program_installs_nothing(tmp_path, content, why):
    release = linux_release(files={**LINUX_FILES, 'tools/extra': content},
                            programs=LINUX_PROGRAMS + ('tools/extra',))
    with pytest.raises(client_feed.FeedError) as refused:
        unpack(tmp_path, release)
    assert why in str(refused.value) and "'tools/extra'" in str(refused.value)


@pytest.mark.parametrize('extra, why', [
    (('NucleusClient-0.1.1-linux-x86_64/lib/libz.so.1', b'/usr/lib/libz.so.1', 0o120777), 'a link or special file'),
    (('NucleusClient-0.1.1-linux-x86_64/dev/null', b'', 0o020666), 'a link or special file'),
    (('NucleusClient-0.1.1-linux-x86_64/../escape', b'x', 0o100644), 'a file path Nucleus refuses'),
    (('other/melee_source', b'\x7fELF', 0o100755), 'outside its folder'),
    (('/etc/profile.d/x.sh', b'#!/bin/sh', 0o100755), 'outside its folder'),
    (('NucleusClient-0.1.1-linux-x86_64/bin/unlisted', b'\x7fELF', 0o100755), 'its file list does not name'),
    (('NucleusClient-0.1.1-linux-x86_64/melee_source', PROGRAM, 0o100755), 'twice'),
])
def test_the_unpack_rules_hold_for_a_linux_package(tmp_path, extra, why):
    with pytest.raises(client_feed.FeedError) as refused:
        unpack(tmp_path, linux_release(extra_entries=[extra]))
    assert why in str(refused.value)
    assert not (tmp_path / 'escape').exists()


def test_a_file_that_differs_from_the_sidecar_stops_a_linux_install(tmp_path):
    data, sidecar_bytes, sidecar = linux_release()
    other, _, _ = linux_release(files={**LINUX_FILES, 'melee_source': PROGRAM[:-1] + b'X'})
    key = Key()
    offer = client_feed.read_feed(encoded(key.sign(linux_feed(data, sidecar_bytes, sidecar))), source_of(key, LINUX))
    files = client_feed.read_manifest(sidecar_bytes, offer)
    archive = tmp_path / 'other.zip'
    archive.write_bytes(other)
    with pytest.raises(client_feed.FeedError):
        client_feed.extract(archive, tmp_path / 'out', files, set_mode=None)


def test_where_file_modes_are_set():
    assert client_feed.default_set_mode(WINDOWS) is None
    assert client_feed.default_set_mode(LINUX) is (os.chmod if os.name == 'posix' else None)


@pytest.mark.skipif(os.name != 'posix', reason='real file modes')
def test_installed_files_have_the_modes_the_sidecar_gives_them(tmp_path):
    data, files = offer_and_files()
    archive = tmp_path / 'client.zip'
    archive.write_bytes(data)
    old = os.umask(0o077)       # whatever the player's umask is
    try:
        client_feed.extract(archive, tmp_path / 'out', files)
    finally:
        os.umask(old)
    for path in LINUX_FILES:
        mode = stat.S_IMODE((tmp_path / 'out' / path).stat().st_mode)
        assert mode == (0o755 if path in LINUX_PROGRAMS else 0o644), path
    assert os.access(tmp_path / 'out' / 'melee_source', os.X_OK)
    assert not os.access(tmp_path / 'out' / 'lib' / 'libSDL2-2.0.so.0', os.X_OK)


# --------------------------------------------------------------------------- a release build, on Linux

def test_reading_what_a_library_exports(tmp_path):
    library = tmp_path / 'melee_game.so'
    library.write_bytes(RELEASE_LIBRARY)
    assert client.library_exports(library, 'mu_public_build') is True
    assert client.library_exports(library, 'mu_fighter_plugin_info') is True
    assert client.library_exports(library, 'mu_public') is False            # a prefix is not the name
    assert client.library_exports(library, 'mu_public_build_x') is False
    library.write_bytes(DEVELOPMENT_LIBRARY)                                 # named, but not defined here
    assert client.library_exports(library, 'mu_public_build') is False
    assert client.library_exports(library, 'mu_fighter_plugin_info') is True
    for junk in (b'', b'MZ a Windows library', b'\x7fELF\x01\x01' + bytes(100), RELEASE_LIBRARY[:80],
                 b'\x7fELF\x02\x02' + RELEASE_LIBRARY[6:]):
        library.write_bytes(junk)
        assert client.library_exports(library, 'mu_public_build') is None
    assert client.library_exports(tmp_path / 'missing.so', 'mu_public_build') is None


def test_a_linux_release_build_is_told_from_its_library(tmp_path):
    said = client.clean_info(LINUX_INFO)
    assert said['public_build'] is True and said['game_public_build'] is None
    (tmp_path / 'melee_game.so').write_bytes(RELEASE_LIBRARY)
    info = client.complete_info(said, tmp_path, LINUX)
    assert info['game_public_build'] is True and client.is_release_build(info)
    assert info['game_library'] == 'melee_game.so' and said['game_public_build'] is None      # not changed in place
    (tmp_path / 'melee_game.so').write_bytes(DEVELOPMENT_LIBRARY)
    assert client.is_release_build(client.complete_info(said, tmp_path, LINUX)) is False
    (tmp_path / 'melee_game.so').write_bytes(b'not a library')
    assert client.is_release_build(client.complete_info(said, tmp_path, LINUX)) is False
    # The program's own word is never overruled, and the program must be a release build as well.
    (tmp_path / 'melee_game.so').write_bytes(RELEASE_LIBRARY)
    for program_says in (False, True):
        told = client.complete_info({**said, 'game_public_build': program_says}, tmp_path, LINUX)
        assert told['game_public_build'] is program_says
    development = client.complete_info({**said, 'public_build': False}, tmp_path, LINUX)
    assert client.is_release_build(development) is False
    # Windows: what the program says, and nothing is read from the folder.
    untouched = client.complete_info(said, tmp_path, WINDOWS)
    assert untouched is said and client.is_release_build(untouched) is False


def linux_client(root: Path, library=RELEASE_LIBRARY):
    root.mkdir(parents=True, exist_ok=True)
    (root / 'melee_source').write_bytes(PROGRAM)
    (root / 'melee_game.so').write_bytes(library)
    (root / 'Sys').mkdir(exist_ok=True)
    (root / 'SysPlayback').mkdir(exist_ok=True)
    if os.name == 'posix':
        os.chmod(root / 'melee_source', 0o755)
    return root


@pytest.fixture
def linux(tmp_path, monkeypatch):
    """This computer answers as a Linux one would: its platform, and a client whose program says
    what the 0.1.1 Linux program says."""
    monkeypatch.setattr(shelf, 'play_root', lambda: tmp_path / 'data' / 'play')
    monkeypatch.setattr(platforms, 'host', lambda: LINUX)
    monkeypatch.setattr(system_platform, 'machine', lambda: 'x86_64')
    monkeypatch.setattr(os, 'confstr', lambda _: 'glibc 2.39', raising=False)
    monkeypatch.setattr(client, 'supported', lambda: True)
    monkeypatch.setattr(client, 'cpu_refused', lambda *a, **k: False)
    asked = []

    def read_info(exe, *, cwd):
        asked.append(Path(exe))
        return client.clean_info(LINUX_INFO)
    monkeypatch.setattr(client, 'read_info', read_info)
    return asked


def test_a_linux_client_folder_is_verified_by_its_own_names(linux, tmp_path, monkeypatch):
    folder = linux_client(tmp_path / 'client')
    use_installed_client(monkeypatch, folder)
    checked = client.check_folder(str(folder), release=True)
    assert checked == folder.resolve() and linux == [folder.resolve() / 'melee_source']
    assert client.executable(checked, 'source') == checked / 'melee_source'
    described = client.status()
    assert described['valid'] is True and described['version'] == '0.1.1' and described['playback'] is True
    assert described['engines'] == {'source': True, 'compat': False}
    with pytest.raises(client.ClientError) as none:
        client.executable(checked, 'compat')
    assert str(none.value) == client.NO_COMPAT_ENGINE
    # A Windows client folder is not a Linux one, and the sentence names the Linux files.
    windows = tmp_path / 'windows'
    windows.mkdir()
    for name in ('melee_source.exe', 'melee_game.dll'):
        (windows / name).write_bytes(b'MZ')
    with pytest.raises(client.ClientError) as wrong:
        client.check_folder(str(windows))
    assert 'it has no melee_source, melee_game.so, Sys/' in str(wrong.value)
    assert 'melee_source.exe' not in str(wrong.value)


def test_a_linux_development_build_is_never_the_installed_client(linux, tmp_path):
    folder = linux_client(tmp_path / 'client', library=DEVELOPMENT_LIBRARY)
    with pytest.raises(client.ClientError) as refused:
        client.check_folder(str(folder), release=True)
    assert str(refused.value) == client.NOT_RELEASE_BUILD
    # A folder picked by hand (developers) may be one.
    assert client.check_folder(str(folder)) == folder.resolve()


@pytest.mark.skipif(os.name != 'posix', reason='real file modes')
def test_a_program_without_its_executable_bit_is_named(linux, tmp_path):
    folder = linux_client(tmp_path / 'client')
    os.chmod(folder / 'melee_source', 0o644)
    with pytest.raises(client.ClientError, match='not marked as a program'):
        client.check_folder(str(folder))


# --------------------------------------------------------------------------- paths, the processor, the environment

def test_a_path_is_written_the_way_the_computer_writes_paths():
    assert client.local_path('/home/me/Nucleus', posix=True) == Path('/home/me/Nucleus')
    for refused in ('C:\\Games\\Nucleus', 'relative/folder', '//server/share', 'file:///home/me', '~/Nucleus'):
        with pytest.raises(client.ClientError):
            client.local_path(refused, posix=True)
    with pytest.raises(client.ClientError, match='/home/you/Games'):
        client.local_path('relative', posix=True)
    assert client.local_path('C:\\Games\\Nucleus', posix=False) == Path('C:\\Games\\Nucleus')
    with pytest.raises(client.ClientError, match=r'C:\\Games'):
        client.local_path('/home/me/Nucleus', posix=False)


CPUINFO_AVX2 = 'processor\t: 0\nmodel name\t: Intel(R) Core(TM) i5-4590\nflags\t\t: fpu vme sse sse2 avx avx2 bmi2\n'
CPUINFO_OLD = 'processor\t: 0\nmodel name\t: Intel(R) Core(TM) i5-2500\nflags\t\t: fpu vme sse sse2 avx\n'


def test_the_processor_is_checked_before_anything_is_started():
    assert client.cpu_has_avx2(CPUINFO_AVX2) is True and client.cpu_has_avx2(CPUINFO_OLD) is False
    assert client.cpu_has_avx2('model name : avx2 in a name\nflags : sse sse2 avx2_like\n') is False
    assert client.cpu_refused(LINUX, read=lambda: CPUINFO_OLD) is True
    assert client.cpu_refused(LINUX, read=lambda: CPUINFO_AVX2) is False
    # When it cannot tell, the program's own answer decides; Windows never looks.
    assert client.cpu_refused(LINUX, read=lambda: '') is False

    def unreadable():
        raise OSError('no /proc')
    assert client.cpu_refused(LINUX, read=unreadable) is False
    assert client.cpu_refused(WINDOWS, read=lambda: CPUINFO_OLD) is False


def test_a_processor_without_avx2_is_told_so_before_install_or_launch(linux, monkeypatch, tmp_path):
    monkeypatch.setattr(client, 'cpu_refused', lambda *a, **k: True)
    monkeypatch.setattr(client, 'require', lambda: pytest.fail('nothing is checked or started'))
    with pytest.raises(launch.PlayError) as refused:
        launch.ready_client()
    assert str(refused.value) == launch.CPU_MESSAGE
    with pytest.raises(managed.InstallError, match='needs a processor with AVX2'):
        managed.start('install')


def test_the_game_gets_its_own_libraries_not_the_packaged_apps(monkeypatch):
    base = {'PATH': '/usr/bin', 'HOME': '/home/me', 'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0',
            'XDG_RUNTIME_DIR': '/run/user/1000', 'NUCLEUS_BACKEND_TOKEN': 't', 'OPENROUTER_API_KEY': 'k',
            '_MEIPASS2': '/tmp/_MEIabc'}
    plain = client.program_environment(base)
    assert plain == {'PATH': '/usr/bin', 'HOME': '/home/me', 'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0',
                     'XDG_RUNTIME_DIR': '/run/user/1000'}
    # A frozen backend: PyInstaller put its own folder first and kept the player's value beside it.
    frozen = client.program_environment({**base, 'LD_LIBRARY_PATH': '/tmp/_MEIabc', 'LD_LIBRARY_PATH_ORIG': ''})
    assert 'LD_LIBRARY_PATH' not in frozen and 'LD_LIBRARY_PATH_ORIG' not in frozen
    frozen = client.program_environment({**base, 'LD_LIBRARY_PATH': '/tmp/_MEIabc:/opt/mine',
                                         'LD_LIBRARY_PATH_ORIG': '/opt/mine'})
    assert frozen['LD_LIBRARY_PATH'] == '/opt/mine' and 'LD_LIBRARY_PATH_ORIG' not in frozen
    # An AppImage: folders inside it are left out, the player's own stay.
    image = client.program_environment({**base, 'APPDIR': '/tmp/.mount_Nucleus',
                                        'LD_LIBRARY_PATH': '/tmp/.mount_Nucleus/usr/lib:/opt/mine:/tmp/.mount_Nucleus'})
    assert image['LD_LIBRARY_PATH'] == '/opt/mine'
    image = client.program_environment({**base, 'APPDIR': '/tmp/.mount_Nucleus',
                                        'LD_LIBRARY_PATH': '/tmp/.mount_Nucleus/usr/lib'})
    assert 'LD_LIBRARY_PATH' not in image
    # The game's environment is that one, and Windows' is what it was (nothing of this is set there).
    command = launch.LaunchCommand(args=['x'], cwd=Path('.'))
    assert command.environment({**base, 'LD_LIBRARY_PATH': '/tmp/_MEIabc', 'LD_LIBRARY_PATH_ORIG': ''}) == plain
    assert launch.game_environment({'PATH': 'C:/Windows', 'APPDATA': 'C:/Users/me'}) == {
        'PATH': 'C:/Windows', 'APPDATA': 'C:/Users/me'}


# --------------------------------------------------------------------------- starting the game

ENTRY = {'id': 'retail', 'name': 'Nucleus Unlocked', 'builtin': True}


def command_for(platform, folder, tmp_path, **kw):
    return launch.build_command(
        client_folder=folder, entry=kw.pop('entry', ENTRY), retail_iso=tmp_path / 'melee.iso',
        play_root=tmp_path / 'play', data_dir=tmp_path / 'play' / 'data' / 'retail', platform=platform, **kw)


def test_linux_starts_the_program_itself_with_every_place_named(tmp_path):
    lin = linux_client(tmp_path / 'linux')
    win = tmp_path / 'windows'
    win.mkdir()
    (win / 'melee_source.exe').write_bytes(b'MZ')
    slippi, replays = tmp_path / 'SlippiOnline' / 'Slippi', tmp_path / 'Slippi'
    linux_cmd = command_for(LINUX, lin, tmp_path, slippi_user_dir=slippi, replay_dir=replays)
    windows_cmd = command_for(WINDOWS, win, tmp_path, slippi_user_dir=slippi, replay_dir=replays)
    assert linux_cmd.args[0] == str(lin / 'melee_source')
    assert Path(linux_cmd.args[0]).name not in ('Nucleus.sh', 'melee_source.exe')
    play, data = tmp_path / 'play', tmp_path / 'play' / 'data' / 'retail'
    assert linux_cmd.args[1:] == [
        '--iso', str(tmp_path / 'melee.iso'), '--threaded-renderer',
        '--settings-path', str(play / shelf.GAME_SETTINGS_FILE),
        '--sys-dir', str(lin / 'Sys'),
        '--user-dir', str(slippi),
        '--sysgen-data-dir', str(data),
        '--card-dir', str(data / 'User' / 'GC' / 'CardA'),
        '--replay-dir', str(replays),
        '--log-file', str(data / 'melee_port.log'),
        '--shader-cache', str(play / shelf.SHADER_CACHE_DIR),
        '--fighters-dir', 'none', '--no-remember-iso', '--no-dialogs']
    # The same options in the same order as Windows: only the program and its Sys folder differ.
    assert [a for a in linux_cmd.args[1:] if a != str(lin / 'Sys')] == \
           [a for a in windows_cmd.args[1:] if a != str(win / 'Sys')]
    # Nothing the game writes is inside the client folder (a versions/ folder is replaced by an update).
    writes = ('--settings-path', '--user-dir', '--sysgen-data-dir', '--card-dir', '--replay-dir', '--log-file',
              '--shader-cache')
    for option in writes:
        place = Path(linux_cmd.args[linux_cmd.args.index(option) + 1])
        assert lin not in place.parents and place != lin, option
    assert linux_cmd.cwd == data and lin not in Path(linux_cmd.console).parents
    assert all(lin not in Path(folder).parents for folder in linux_cmd.make_dirs)


def test_the_other_linux_windows_use_the_program_too(tmp_path):
    lin = linux_client(tmp_path / 'linux')
    settings = launch.settings_window_command(client_folder=lin, play_root=tmp_path / 'play', platform=LINUX)
    assert settings.args[:2] == [str(lin / 'melee_source'), '--settings-window']
    assert settings.args[settings.args.index('--settings-path') + 1] == str(tmp_path / 'play' / shelf.GAME_SETTINGS_FILE)
    replay = launch.replay_command(client_folder=lin, replay=tmp_path / 'a.slp', retail_iso=tmp_path / 'melee.iso',
                                   play_root=tmp_path / 'play', platform=LINUX)
    assert replay.args[0] == str(lin / 'melee_source') and replay.replay is True
    assert replay.args[replay.args.index('--sys-dir') + 1] == str(lin / 'SysPlayback')
    # A program that does not name an option does not get it (an older client), as on Windows.
    older = command_for(LINUX, lin, tmp_path, options=frozenset({client.FIGHTERS_DIR_OPTION}))
    assert '--no-remember-iso' not in older.args and '--no-dialogs' not in older.args
    assert client.launch_options(lin / 'melee_source') == frozenset(client.LAUNCH_OPTIONS)


def test_plan_on_linux_reads_the_installed_program(linux, monkeypatch, tmp_path):
    folder = linux_client(tmp_path / 'client')
    use_installed_client(monkeypatch, folder)
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    monkeypatch.setattr(launch, 'slippi_folders', lambda: (str(tmp_path / 'SlippiOnline' / 'Slippi'), None))
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)
    cmd = launch.plan(shelf.get('retail'))
    assert cmd.args[0] == str(folder.resolve() / 'melee_source')
    assert cmd.args[cmd.args.index('--user-dir') + 1] == str(tmp_path / 'SlippiOnline' / 'Slippi')
    assert cmd.args[cmd.args.index('--sys-dir') + 1] == str(folder.resolve() / 'Sys')
    assert '--no-dialogs' in cmd.args and cmd.args[cmd.args.index('--fighters-dir') + 1] == 'none'
    vanilla = launch.plan(shelf.get('vanilla'))
    assert vanilla.args[-1] == '--vanilla-only'
    assert Path(vanilla.args[vanilla.args.index('--user-dir') + 1]).is_relative_to(shelf.play_root())


def test_a_started_game_gets_a_session_of_its_own_on_posix():
    assert launch.detached_options('posix') == {'start_new_session': True}
    assert launch.detached_options('nt') == {}
    assert launch.detached_options() == ({'start_new_session': True} if os.name == 'posix' else {})


def test_a_game_ended_by_a_signal_reads_as_a_crash():
    outcome, message = launch.describe_exit(-11, folder='/home/me/play/data/retail')
    assert outcome == 'crashed' and message == ('The game stopped unexpectedly (signal 11). '
                                                'Its log has no error line.')
    assert launch.describe_exit(-4, detail='illegal instruction')[1].startswith(
        'The game stopped unexpectedly (signal 4): illegal instruction.')
    # The exit codes both platforms share, and Windows' own, read as before.
    assert launch.describe_exit(3)[0] == 'cpu' and launch.describe_exit(0)[0] == 'quit'
    assert launch.describe_exit(70)[0] == 'fatal' and launch.describe_exit(2)[0] == 'refused'
    assert launch.describe_exit(0xC0000005)[1].startswith('The game stopped unexpectedly (access violation, code 0xC0000005)')


class _Process:
    def __init__(self, pid, ppid, name, created):
        self.pid, self.info = pid, {'pid': pid, 'ppid': ppid, 'name': name, 'create_time': created}


def test_a_restarted_copy_is_found_by_the_games_session_on_posix(monkeypatch):
    import psutil
    # The game (pid 100, leading session 100) started its copy 200 and exited: the copy now has pid 1 as
    # its parent. 300 is the same program in another session; 400 a shader tool in the game's session.
    table = [_Process(200, 1, 'melee_source', 50.0), _Process(300, 1, 'melee_source', 50.0),
             _Process(400, 200, 'spirv-cross', 51.0), _Process(150, 1, 'melee_source', 10.0)]
    sessions = {200: 100, 300: 300, 400: 100, 150: 100}
    monkeypatch.setattr(psutil, 'process_iter', lambda attrs=None: iter(table))
    find = lambda pid, **kw: launch.find_successor(pid, 'melee_source', 40.0, session_of=sessions.get, **kw)  # noqa: E731
    assert find(100) is None                                   # Windows' rule alone: no child of 100 is left
    assert find(100, session=100).pid == 200                    # the copy, by the session (150 is older than it)
    assert find(200, session=100) is None                       # the copy itself is not its own successor
    assert find(100, session=999) is None
    # Where the parent is still known (Windows, or caught in time) that is enough, session or not.
    table[0] = _Process(200, 100, 'melee_source', 50.0)
    assert find(100).pid == 200
    assert launch.session_of(os.getpid(), 'nt') is None
    assert launch.session_of(os.getpid()) == (os.getsid(os.getpid()) if os.name == 'posix' else None)


def test_an_end_without_an_exit_code_is_read_from_the_crash_file(tmp_path, monkeypatch):
    """POSIX tells only a process's parent its exit code: for a copy the game started itself, or a game
    found again after a restart of Nucleus, the crash file says how it ended."""
    monkeypatch.setattr(shelf, 'play_root', lambda: tmp_path)
    work = tmp_path / shelf.DATA_DIR / 'retail'
    work.mkdir(parents=True)
    command = launch.LaunchCommand(args=['melee_source', '--log-file', str(work / 'melee_port.log')], cwd=work,
                                   console=work / 'melee_port_console.txt')
    crash = work / launch.CRASH_FILE
    crash.write_text('FATAL: the stage file is missing, version 0.1.1\n', encoding='utf-8')
    assert launch.reported_error(crash) is True
    ended = {'exitCode': None, 'relaunched': 1, 'crashFile': crash, 'stoppedWatching': False}
    result = launch.session_result(command, ended, entry_id='retail')
    assert result['outcome'] == 'fatal' and result['exitCode'] is None and result['crashed'] is False
    assert result['message'] == f'The game stopped on an error: the stage file is missing. The log is in {work}.'
    crash.write_text('Unhandled signal 11\nstack 0: ...\n', encoding='utf-8')
    assert launch.reported_error(crash) is False
    result = launch.session_result(command, ended, entry_id='retail')
    assert result['outcome'] == 'crashed' and result['crashed'] is True
    # No crash file: a plain close. And a known exit code is never second-guessed.
    assert launch.session_result(command, {**ended, 'crashFile': None}, entry_id='retail')['outcome'] == 'quit'
    crash.write_text('FATAL: x\n', encoding='utf-8')
    known = launch.session_result(command, {**ended, 'exitCode': 2}, entry_id='retail')
    assert known['outcome'] == 'crashed' and known['exitCode'] == 2
    assert launch.reported_error(None) is False and launch.reported_error(work / 'melee_port_crash.dmp') is False


# --------------------------------------------------------------------------- the player's Slippi folders

def test_where_the_slippi_account_is_looked_for():
    j = os.path.join
    windows = launch.slippi_user_dir_candidates(WINDOWS, home='C:/Users/me', env={},
                                                launcher=j('C:/Users/me/AppData/Roaming', 'Slippi Launcher'))
    assert windows == [j('C:/Users/me/AppData/Roaming', 'Slippi Launcher', 'netplay', 'User', 'Slippi')]
    home = '/home/me'
    found = launch.slippi_user_dir_candidates(LINUX, home=home, env={}, launcher=j(home, '.config', 'Slippi Launcher'))
    assert found[:4] == [
        j(home, '.config', 'Slippi Launcher', 'netplay', 'User', 'Slippi'),
        j(home, '.config', 'SlippiOnline', 'Slippi'),
        j(home, '.config', 'slippi-dolphin', 'netplay', 'Slippi'),
        j(home, '.config', 'slippi-dolphin', 'netplay-beta', 'Slippi')]
    assert j(home, '.local', 'share', 'SlippiOnline', 'Slippi') in found
    assert j(home, '.var', 'app', 'com.project_slippi.Launcher', 'config', 'SlippiOnline', 'Slippi') in found
    assert len(found) == len(set(found))
    # XDG homes the player moved come first, the defaults stay behind them.
    moved = launch.slippi_user_dir_candidates(LINUX, home=home, launcher=None,
                                              env={'XDG_CONFIG_HOME': '/cfg', 'XDG_DATA_HOME': '/data'})
    assert moved[0] == j('/cfg', 'SlippiOnline', 'Slippi')
    assert moved.index(j('/cfg', 'SlippiOnline', 'Slippi')) < moved.index(j(home, '.config', 'SlippiOnline', 'Slippi'))
    assert j('/data', 'SlippiOnline', 'Slippi') in moved
    assert launch.slippi_user_dir_candidates(LINUX, home='', env={}, launcher=None) == []


def test_the_folder_with_the_sign_in_wins():
    a, b, c = '/a/Slippi', '/b/Slippi', '/c/Slippi'
    pick = launch.pick_slippi_user_dir
    assert pick([a, b, c], is_dir=lambda p: False, is_file=lambda p: False) is None
    assert pick([a, b, c], is_dir=lambda p: p in (b, c), is_file=lambda p: False) == b
    assert pick([a, b, c], is_dir=lambda p: p in (b, c),
                is_file=lambda p: p == os.path.join(c, 'user.json')) == c
    assert pick([], is_dir=lambda p: True, is_file=lambda p: True) is None


def test_slippi_folders_on_linux_finds_slippi_dolphins_own_folder(monkeypatch, tmp_path):
    home = tmp_path / 'home'
    account = home / '.config' / 'SlippiOnline' / 'Slippi'
    account.mkdir(parents=True)
    (account / 'user.json').write_text('{}', encoding='utf-8')
    (home / '.config' / 'Slippi Launcher').mkdir()           # the Launcher is there, with no portable netplay/User
    monkeypatch.setattr(os.path, 'expanduser', lambda p: str(home) if p == '~' else p)
    monkeypatch.delenv('XDG_CONFIG_HOME', raising=False)
    monkeypatch.delenv('XDG_DATA_HOME', raising=False)
    from shared.ingame import boot
    monkeypatch.setattr(boot, 'launcher_dir', lambda *parts: os.path.join(str(home), '.config', 'Slippi Launcher', *parts))
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: str(home / 'Slippi'))
    assert launch.slippi_folders(LINUX) == (str(account), str(home / 'Slippi'))
    # Windows looks only under the Launcher's netplay folder, as before.
    assert launch.slippi_folders(WINDOWS) == (None, str(home / 'Slippi'))


# --------------------------------------------------------------------------- added games

def test_an_added_game_that_needs_code_cannot_start_on_linux(monkeypatch, tmp_path):
    entry = {'id': 'g1', 'name': 'Mod', 'disc': {'kind': 'owned'}, 'options': {'engine': 'auto'},
             'fighters': [{'name': 'Wolf', 'file': 'PlWf.dat', 'code': routing.CODE_OWN}]}
    plugins = tmp_path / 'fighters'
    plugins.mkdir()
    (plugins / routing.plugin_name('Wolf')).write_bytes(b'MZ a Windows plugin')
    monkeypatch.setattr(routing, 'own_fighters', lambda e: plugins)
    monkeypatch.setattr(client, 'known_facts', lambda folder: None)
    # Windows: its plugin covers it. Linux loads no plugins and has no compatibility engine.
    assert routing.effective_engine(entry, None, platform=WINDOWS) == (shelf.ENGINE_SOURCE, None)
    assert routing.effective_engine(entry, None, platform=LINUX) == (shelf.ENGINE_COMPAT, client.NO_COMPAT_ENGINE)
    clone = {**entry, 'fighters': [{'name': 'Dr. Luigi', 'file': 'PlDl.dat', 'code': routing.CODE_NONE}]}
    assert routing.effective_engine(clone, None, platform=LINUX) == (shelf.ENGINE_SOURCE, None)
    assert routing.effective_engine(ENTRY, None, platform=LINUX) == (shelf.ENGINE_SOURCE, None)
    with pytest.raises(client.ClientError) as refused:
        client.executable(tmp_path, shelf.ENGINE_COMPAT, platform=LINUX)
    assert 'Play it in Dolphin' in str(refused.value)


# --------------------------------------------------------------------------- install and update, end to end

class LinuxServer:
    def __init__(self, key):
        self.key, self.routes = key, {}
        self.session = Session(self.routes)
        self.base = LINUX_HOST

    def publish(self, version, *, feed_glibc=None, **release):
        data, sidecar_bytes, sidecar = linux_release(version, **release)
        name = sidecar['name']
        self.routes[f'{self.base}/{name}.zip'] = data
        self.routes[f'{self.base}/{name}.manifest.json'] = sidecar_bytes
        feed = linux_feed(data, sidecar_bytes, sidecar, base=self.base)
        if feed_glibc is not None:
            feed['platforms'][LINUX.key]['minGlibc'] = feed_glibc
        self.routes[f'{self.base}/latest.json'] = encoded(self.key.sign(feed))
        return data


@pytest.fixture
def linux_site(linux, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setenv('NUCLEUS_APP_VERSION', '0.10.1')
    monkeypatch.delenv(client_feed.TEST_FEED_ENV, raising=False)
    monkeypatch.delenv(client_feed.TEST_KEY_ENV, raising=False)
    monkeypatch.setattr(managed, '_checked', {'at': None, 'offer': None, 'error': None})
    key = Key()
    site = LinuxServer(key)
    real = client_feed.production_source
    monkeypatch.setattr(client_feed, 'production_source', lambda platform=None: replace(real(platform), public_key=key.public))
    monkeypatch.setattr(managed, 'make_fetcher',
                        lambda src, **options: client_feed.Fetcher(src, session=site.session, **options))
    # The program answers with the version of the folder it is in.
    def read_info(exe, *, cwd):
        version = Path(exe).parent.name.split('-')[0]
        return client.clean_info({**LINUX_INFO, 'version': version})
    monkeypatch.setattr(client, 'read_info', read_info)
    return site


def _wait(job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        record = jobs.get(job_id)
        if record and record['status'] in ('done', 'failed', 'cancelled'):
            return record
        time.sleep(0.02)
    raise AssertionError(f'job {job_id} did not end')


@pytest.fixture
def preflight_page(linux_site, monkeypatch, tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = linux_site.base + urlsplit(self.path).path
            linux_site.session.asked.append(url)
            data = linux_site.routes.get(url)
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', 'preflight-window')
    monkeypatch.setattr(launch, 'retail_iso', lambda: None)
    monkeypatch.setattr(launch, 'missing_iso', lambda: None)
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    key_path = tmp_path / 'feed.pem'
    key_path.write_text(linux_site.key.pem, encoding='ascii')
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        linux_site.base = f'http://127.0.0.1:{server.server_port}'
        monkeypatch.setenv(client_feed.TEST_FEED_ENV, f'{linux_site.base}/latest.json')
        monkeypatch.setenv(client_feed.TEST_KEY_ENV, str(key_path))
        monkeypatch.setattr(managed, 'make_fetcher', client_feed.Fetcher)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield app.test_client(), {'X-Nucleus-UI-Key': 'preflight-window'}
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize(('feed_glibc', 'sidecar_glibc', 'floor'), [
    (None, None, '2.38'), ('2.39', None, '2.39'), (None, '2.40', '2.40'), ('2.41', '2.40', '2.41'),
    ('2.40', '2.41', '2.41'),
])
def test_linux_glibc_preflight_blocks_the_archive(linux_site, preflight_page, monkeypatch,
                                                  feed_glibc, sidecar_glibc, floor):
    monkeypatch.setattr(os, 'confstr', lambda _: 'glibc 2.35')
    linux_site.publish('0.1.1', feed_glibc=feed_glibc, min_glibc=sidecar_glibc)
    page, headers = preflight_page
    # A direct install request with no cached check still must never request the ZIP.
    response = page.post('/api/play/client/managed/install', headers=headers)
    job = _wait(response.get_json()['job_id'])
    assert job['status'] == 'failed'
    platform = page.get('/api/play/shelf').get_json()['platform']
    assert platform['supported'] is False
    assert f'glibc {floor} or newer' in platform['message'] and 'glibc 2.35' in platform['message']
    if floor == '2.38':
        assert 'Ubuntu 24.04 or newer' in platform['message']
    blocked = page.post('/api/play/client/managed/install', headers=headers)
    assert blocked.status_code == 400 and blocked.get_json()['error'] == platform['message']
    assert not any(url.endswith('.zip') for url in linux_site.session.asked)


def test_linux_arm_has_no_install_or_feed_requests(linux_site, preflight_page, monkeypatch):
    monkeypatch.setattr(system_platform, 'machine', lambda: 'aarch64')
    page, headers = preflight_page
    assert page.post('/api/play/client/managed/check', headers=headers).status_code == 200
    platform = page.get('/api/play/shelf').get_json()['platform']
    assert platform['supported'] is False and 'x86-64' in platform['message'] and 'aarch64' in platform['message']
    response = page.post('/api/play/client/managed/install', headers=headers)
    assert response.status_code == 400 and response.get_json()['error'] == platform['message']
    assert not linux_site.session.asked


def test_linux_page_check_can_allow_a_release_with_a_lower_explicit_floor(linux_site, preflight_page, monkeypatch):
    monkeypatch.setattr(os, 'confstr', lambda _: 'glibc 2.35')
    linux_site.publish('0.1.1', min_glibc='2.35')
    page, headers = preflight_page
    assert page.get('/api/play/shelf').get_json()['platform'] == {'supported': None, 'message': None}
    assert page.post('/api/play/client/managed/check', headers=headers).status_code == 200
    assert page.get('/api/play/shelf').get_json()['platform']['supported'] is True
    response = page.post('/api/play/client/managed/install', headers=headers)
    assert _wait(response.get_json()['job_id'])['result']['outcome'] == 'installed'


@pytest.mark.parametrize(('floor', 'supported'), [('2.35', True), ('2.40', False)])
def test_linux_shelf_waits_for_the_signed_sidecar(linux_site, preflight_page, monkeypatch, floor, supported):
    monkeypatch.setattr(os, 'confstr', lambda _: 'glibc 2.35')
    linux_site.publish('0.1.1', feed_glibc='2.35', min_glibc=floor)
    manifest_requested, finish = threading.Event(), threading.Event()
    fetch = client_feed.fetch_file_list

    def delayed_manifest(*args, **kwargs):
        manifest_requested.set()
        assert finish.wait(5)
        return fetch(*args, **kwargs)

    monkeypatch.setattr(client_feed, 'fetch_file_list', delayed_manifest)
    page, headers = preflight_page
    check = threading.Thread(target=lambda: page.post('/api/play/client/managed/check', headers=headers))
    check.start()
    try:
        assert manifest_requested.wait(5)
        assert page.get('/api/play/shelf').get_json()['platform'] == {'supported': None, 'message': None}
    finally:
        finish.set()
        check.join(10)
    platform = page.get('/api/play/shelf').get_json()['platform']
    assert platform['supported'] is supported
    assert (platform['message'] is None) is supported


def test_linux_shelf_reports_a_manifest_failure_without_guessing_the_floor(linux_site, preflight_page):
    linux_site.publish('0.1.1', feed_glibc='2.38')
    manifest = next(url for url in linux_site.routes if url.endswith('.manifest.json'))
    linux_site.routes[manifest] = b'bad manifest'
    page, headers = preflight_page
    assert page.post('/api/play/client/managed/check', headers=headers).get_json()['managed']['checkError']
    assert page.get('/api/play/shelf').get_json()['platform'] == {'supported': None, 'message': None}


def test_linux_installs_from_its_own_feed_and_updates(linux_site):
    linux_site.publish('0.1.1')
    record = _wait(managed.start('install'))
    assert record['status'] == 'done', record
    assert record['result'] == {'outcome': 'installed', 'version': '0.1.1'}
    # Only the Linux folder of the release server was asked.
    assert linux_site.session.asked and all(url.startswith(LINUX_HOST + '/') for url in linux_site.session.asked)
    folder = client.require()
    assert folder.parent == managed.managed_root() / managed.VERSIONS_DIR and folder.name.startswith('0.1.1-')
    assert (folder / 'melee_source').read_bytes() == PROGRAM and (folder / 'melee_game.so').is_file()
    assert not (folder / 'melee_source.exe').exists()
    if os.name == 'posix':
        assert os.access(folder / 'melee_source', os.X_OK) and os.access(folder / 'Nucleus.sh', os.X_OK)
        assert stat.S_IMODE((folder / 'Sys' / 'codes.ini').stat().st_mode) == 0o644
    status = client.status()
    assert status['source'] == 'managed' and status['valid'] is True and status['version'] == '0.1.1'
    # Play's own data holds nothing of the client but its cached answer; the client folder is beside it.
    assert shelf.play_root().resolve() not in folder.parents
    # An update switches to the new folder and the old one goes.
    linux_site.publish('0.1.2')
    assert managed.check(force=True)['updateAvailable'] is True
    record = _wait(managed.start('update'))
    assert record['result'] == {'outcome': 'installed', 'version': '0.1.2'}
    newer = client.require()
    assert newer.name.startswith('0.1.2-') and newer != folder
    managed.purge()
    assert [p.name.split('-')[0] for p in (managed.managed_root() / managed.VERSIONS_DIR).iterdir()] == ['0.1.2']


def test_a_linux_development_build_is_not_installed(linux_site):
    linux_site.publish('0.1.1', files={**LINUX_FILES, 'melee_game.so': DEVELOPMENT_LIBRARY})
    record = _wait(managed.start('install'))
    assert record['status'] == 'failed'
    status = managed.status()
    assert status['state'] == 'failed' and 'development build' in status['error']
    assert client.configured() is None
    assert list((managed.managed_root() / managed.VERSIONS_DIR).iterdir()) == []


def test_a_windows_release_is_never_installed_on_linux(linux_site):
    """The Windows feed, re-signed and served at the Linux address, still offers no Linux client."""
    data, sidecar_bytes, sidecar = make_release()
    linux_site.routes[LINUX.feed_url] = encoded(linux_site.key.sign(make_feed(data, sidecar_bytes, sidecar)))
    record = _wait(managed.start('install'))
    assert record['status'] == 'failed'
    assert 'it has no Linux client' in managed.status()['error']
    assert linux_site.session.asked == [url for url in linux_site.session.asked if 'latest.json' in url]


# --------------------------------------------------------------------------- the publisher's side

@pytest.fixture
def publisher():
    sys.path.insert(0, str(REPO / 'tools' / 'build'))
    try:
        import client_feed as tool
    finally:
        sys.path.pop(0)
    return tool


def write_release(folder, release):
    data, sidecar_bytes, sidecar = release
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / f'{sidecar["name"]}.zip'
    manifest = folder / f'{sidecar["name"]}.manifest.json'
    archive.write_bytes(data)
    manifest.write_bytes(sidecar_bytes)
    return archive, manifest


def test_the_publisher_builds_a_linux_feed_the_linux_app_accepts(publisher, tmp_path):
    archive, manifest = write_release(tmp_path, linux_release())
    feed = publisher.build_feed(archive, manifest, min_app_version='0.10.1', platform='linux')
    assert list(feed['platforms']) == ['linux-x86_64'] and feed['version'] == '0.1.1' and feed['commit'] == COMMIT
    entry = feed['platforms']['linux-x86_64']
    assert entry['url'] == f'{LINUX_HOST}/NucleusClient-0.1.1-linux-x86_64.zip'
    assert entry['manifest']['url'] == f'{LINUX_HOST}/NucleusClient-0.1.1-linux-x86_64.manifest.json'
    key = Key()
    offer = client_feed.read_feed(encoded(key.sign(feed)), source_of(key, LINUX))
    assert client_feed.read_manifest(manifest.read_bytes(), offer).executables == frozenset(LINUX_PROGRAMS)
    assert publisher.platform_out_dir(LINUX).parts[-2:] == ('client', 'linux')
    assert publisher.platform_base_url(LINUX) == LINUX_HOST
    command = publisher.release_command(archive, manifest, '0.10.1', '', True, LINUX)
    assert '--client-platform linux' in command and command.endswith('--dry-run')


@pytest.mark.parametrize('release, platform, why', [
    (dict(files={**LINUX_FILES, 'melee_game.so': DEVELOPMENT_LIBRARY}), 'linux', 'does not export mu_public_build'),
    (dict(print_info={'public_build': False}), 'linux', 'this is not a release build'),
    (dict(print_info={'game_public_build': False}), 'linux', 'this is not a release build'),
    (dict(print_info={'public_build': None}), 'linux', 'this is not a release build'),
    (dict(), 'windows', 'the files must be named NucleusClient-0.1.1-win64.zip'),
    (dict(platform=None), 'linux', 'the app would refuse this release'),
    (dict(programs=()), 'linux', 'the app would refuse this release'),
])
def test_the_publisher_refuses_what_the_linux_app_would(publisher, tmp_path, release, platform, why):
    archive, manifest = write_release(tmp_path, linux_release(**release))
    with pytest.raises(SystemExit) as refused:
        publisher.build_feed(archive, manifest, min_app_version='0.10.1', platform=platform)
    assert why in str(refused.value)


def test_the_publisher_reads_the_library_or_says_it_must(publisher, tmp_path):
    archive, manifest = write_release(tmp_path, linux_release())
    with pytest.raises(SystemExit) as refused:
        publisher.build_feed(archive, manifest, min_app_version='0.10.1', platform='linux', unpack_check=False)
    assert 'run without --no-unpack-check' in str(refused.value)
    # A program that says so itself (once the client's --print-info reads its library) needs no second look.
    said = write_release(tmp_path / 'said', linux_release(print_info={'game_public_build': True}))
    feed = publisher.build_feed(*said, min_app_version='0.10.1', platform='linux', unpack_check=False)
    assert 'linux-x86_64' in feed['platforms']


def test_the_windows_publishing_flow_is_what_it_was(publisher, tmp_path):
    archive, manifest = write_release(tmp_path, make_release())
    feed = publisher.build_feed(archive, manifest, min_app_version='0.10.0')
    assert list(feed['platforms']) == ['windows-x86_64']
    assert feed['platforms']['windows-x86_64']['url'] == f'{WINDOWS_HOST}/NucleusClient-1.0.7-win64.zip'
    assert publisher.OUT_DIR == publisher.platform_out_dir(WINDOWS)
    assert publisher.BASE_URL == publisher.platform_base_url(WINDOWS) == WINDOWS_HOST
    command = publisher.release_command(archive, manifest, '0.10.0', '', False, WINDOWS)
    assert '--client-platform' not in command
    assert command == publisher.release_command(archive, manifest, '0.10.0', '', False)
    with pytest.raises(SystemExit) as refused:
        publisher.build_feed(archive, manifest, min_app_version='0.10.0', platform='linux')
    assert 'the files must be named NucleusClient-1.0.7-linux-x86_64.zip' in str(refused.value)


def test_each_platforms_client_is_published_to_its_own_folder():
    sys.path.insert(0, str(REPO / 'tools' / 'build'))
    try:
        import release_to_r2
    finally:
        sys.path.pop(0)
    assert release_to_r2.CLIENT_PREFIX == release_to_r2.client_prefix() == 'client/windows'
    assert release_to_r2.client_prefix('linux') == 'client/linux'
    with pytest.raises(SystemExit):
        release_to_r2.client_prefix('mac')
