"""Apple silicon client selection, signed feed, and bundle layout."""
import os
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.paths import BACKEND

sys.path.insert(0, str(BACKEND))

from play import client, client_feed, launch, managed, platforms, project, shelf  # noqa: E402
from tests.backend.test_play_client_feed import Key, encoded  # noqa: E402
from tests.backend.test_play_linux import linux_release, platform_entry, source_of  # noqa: E402


MAC = platforms.MAC
MAC_URL = 'https://releases.ssbmnucleus.net/client/mac'
HOST = 'Nucleus.app/Contents/MacOS/melee_source'
RESOURCES = 'Nucleus.app/Contents/Resources'
LIBRARY = f'{RESOURCES}/melee_game.so'
TOOL = f'{RESOURCES}/bin/spirv-cross'


def mach_o(cpu=0x0100000c, kind=2):
    return struct.pack('<8I', 0xFEEDFACF, cpu, 0, kind, 0, 0, 0, 0)


def universal(arm_slice, *, fat64=False):
    x86 = mach_o(cpu=0x01000007)
    offset = 2 * 1024 * 1024   # beyond the unpacker's first read
    fmt = '>IIQQII' if fat64 else '>5I'
    reserved = (0,) if fat64 else ()
    header = struct.pack('>II', 0xCAFEBABF if fat64 else 0xCAFEBABE, 2)
    header += struct.pack(fmt, 0x01000007, 0, 4096, len(x86), 12, *reserved)
    header += struct.pack(fmt, 0x0100000C, 0, offset, len(arm_slice), 12, *reserved)
    return (header.ljust(4096, b'\0') + x86).ljust(offset, b'\0') + arm_slice


def mac_release(version='0.1.2', *, host=None, tool=None, print_info=None, sys_dir=True):
    files = {HOST: mach_o() if host is None else host, LIBRARY: b'game library',
             TOOL: mach_o() if tool is None else tool, f'{RESOURCES}/SysPlayback/fixture': b'replay resource'}
    if sys_dir:
        files[f'{RESOURCES}/Sys/fixture'] = b'resource'
    return linux_release(version=version, name=MAC.package_name(version), platform=MAC.key,
                         files=files,
                         programs=(HOST, TOOL), modes={HOST: 0o100644, LIBRARY: 0o100755},
                         print_info={'game_public_build': True, **(print_info or {})})


def mac_feed(release, *, base=MAC_URL, min_app='0.10.1'):
    data, sidecar_bytes, sidecar = release
    entry = platform_entry(data, sidecar_bytes, sidecar, base)
    return {'schema': client_feed.FEED_SCHEMA, 'format': 1, 'version': sidecar['version'],
            'minAppVersion': min_app, 'platforms': {MAC.key: entry}}


def signed_mac_offer(release, *, base=MAC_URL, platform=MAC):
    feed = mac_feed(release, base=base)
    entry = feed['platforms'][MAC.key]
    entry['minGlibc'] = 'not a Mac requirement'
    key = Key()
    return client_feed.read_feed(encoded(key.sign(feed)), source_of(key, platform))


@pytest.mark.parametrize(('machine', 'version', 'translated', 'error'), [
    ('arm64', '15.0', False, None), ('arm64', '27.0.1', False, None),
    ('x86_64', '15.1', False, 'requires an Apple silicon Mac'),
    ('x86_64', '15.1', True, 'unavailable under Rosetta'),
    ('arm64', '14.9', False, 'requires macOS 15 or later'), ('arm64', '', False, 'requires macOS 15 or later'),
])
def test_darwin_host_detection(monkeypatch, machine, version, translated, error):
    from core import gates

    monkeypatch.setattr(gates, '_under_rosetta', lambda: translated)
    monkeypatch.setattr(platforms.sys, 'platform', 'darwin')
    monkeypatch.setattr(platforms.system_platform, 'machine', lambda: machine)
    monkeypatch.setattr(platforms.system_platform, 'mac_ver', lambda: (version, (), machine))
    supported = error is None
    assert platforms.current() is (MAC if supported else None)
    assert client.supported() is supported
    reason = client.install_platform_error()
    assert error in reason if error else reason is None
    assert managed._install_platform({}) == {'supported': supported, 'message': reason}
    assert not client.cpu_refused(MAC, read=lambda: pytest.fail('Mac must not read /proc/cpuinfo'))
    assert client.complete_info({'game_public_build': None}, Path('unused'), MAC) == {'game_public_build': None}


def test_mac_feed_paths_and_modes(tmp_path):
    release = mac_release()
    offer = signed_mac_offer(release)
    data, sidecar_bytes, _ = release
    assert MAC.required_files == (HOST, LIBRARY)
    assert MAC.feed_url == f'{MAC_URL}/latest.json'
    assert offer.platform is MAC and offer.min_glibc is None
    assert offer.url == f'{MAC_URL}/NucleusClient-0.1.2-mac-arm64.zip'
    files = client_feed.read_manifest(sidecar_bytes, offer)
    assert files.executables == {HOST, TOOL}
    archive = tmp_path / 'client.zip'
    archive.write_bytes(data)
    dest = tmp_path / 'out'
    modes = {}
    assert client_feed.extract(archive, dest, files,
                               set_mode=lambda path, mode: modes.update({path.relative_to(dest).as_posix(): mode}))
    assert modes[HOST] == modes[TOOL] == 0o755
    assert modes[LIBRARY] == modes[client_feed.INNER_MANIFEST] == 0o644


def test_mac_feed_cannot_use_another_platforms_urls_or_key():
    release = mac_release()
    with pytest.raises(client_feed.FeedError):
        signed_mac_offer(release, base='https://releases.ssbmnucleus.net/client/linux')
    with pytest.raises(client_feed.FeedError, match='no Linux client'):
        signed_mac_offer(release, platform=platforms.LINUX)


@pytest.mark.parametrize('wrong_header', [
    mach_o(0x01000007), b'\x7fELF' * 8, b'#!/bin/sh\n', mach_o()[:8], mach_o(kind=1), mach_o(kind=6),
    universal(mach_o(cpu=0x01000007)), universal(mach_o(kind=1)), universal(mach_o())[:-1],
], ids=['x86', 'elf', 'script', 'short', 'object', 'dylib-as-host', 'fat-x86', 'fat-object', 'fat-truncated'])
def test_mac_executable_must_be_arm64_mach_o(tmp_path, wrong_header):
    release = mac_release(host=wrong_header)
    data, sidecar_bytes, _ = release
    files = client_feed.read_manifest(sidecar_bytes, signed_mac_offer(release))
    archive = tmp_path / 'client.zip'
    archive.write_bytes(data)
    with pytest.raises(client_feed.FeedError, match='marked as a program but is not one'):
        client_feed.extract(archive, tmp_path / 'out', files)


@pytest.mark.parametrize('fat64,kind', [(False, 2), (True, 6), (True, 8)])
def test_mac_unpacker_accepts_a_universal_image_with_an_arm64_slice(tmp_path, fat64, kind):
    image = universal(mach_o(kind=kind), fat64=fat64)
    release = mac_release(tool=image)
    files = client_feed.read_manifest(release[1], signed_mac_offer(release))
    archive = tmp_path / 'client.zip'
    archive.write_bytes(release[0])
    dest = tmp_path / 'out'
    assert client_feed.extract(archive, dest, files)
    assert (dest / TOOL).read_bytes() == image


def test_mac_bundle_paths_for_game_settings_replays_and_project_checks(tmp_path, monkeypatch):
    folder = tmp_path / 'release'
    play_root = tmp_path / 'play'
    exe = folder / HOST
    exe.parent.mkdir(parents=True)
    exe.write_bytes(mach_o())
    exe.chmod(0o755)
    sys_dir = folder / RESOURCES / 'Sys'
    playback = folder / RESOURCES / 'SysPlayback'
    sys_dir.mkdir(parents=True)
    playback.mkdir()
    (folder / LIBRARY).touch()
    monkeypatch.setattr(client, 'platform', lambda: MAC)
    monkeypatch.setattr(shelf, 'play_root', lambda: play_root)
    monkeypatch.setattr(client, 'facts', lambda *a, **k: dict(fighters_dir=True, no_dialogs=True,
                                                             public_build=True, game_public_build=True))
    assert client.check_folder(folder, release=True) == folder.resolve()
    assert client.describe(folder)['playback'] is True
    commands = [
        (launch.build_command(entry={'id': shelf.RETAIL_ID}, client_folder=folder,
                              play_root=play_root, data_dir=play_root / 'game', retail_iso=tmp_path / 'disc.iso'), sys_dir),
        (launch.settings_window_command(client_folder=folder, play_root=play_root), sys_dir),
        (launch.replay_command(client_folder=folder, play_root=play_root, replay=tmp_path / 'match.slp',
                               retail_iso=tmp_path / 'disc.iso'), playback),
    ]
    for command, resources in commands:
        assert command.args[0] == str(exe)
        assert command.args[command.args.index('--sys-dir') + 1] == str(resources)
    import psutil

    process = SimpleNamespace(info={'name': exe.name}, status=lambda: 'running')
    monkeypatch.setattr(psutil, 'process_iter', lambda _: [process])
    assert project._client_process_running()


def test_mac_slippi_paths_use_application_support(tmp_path):
    dolphin = tmp_path / 'Library' / 'Application Support' / 'com.project-slippi.dolphin'
    stable, beta = (dolphin / build / 'User' / 'Slippi' for build in ('netplay', 'netplay-beta'))
    stable.mkdir(parents=True)
    beta.mkdir(parents=True)
    (beta / 'user.json').write_text('{}')
    candidates = launch.slippi_user_dir_candidates(MAC, home=tmp_path, env={'XDG_CONFIG_HOME': '/linux'})
    assert candidates[:2] == [str(stable), str(beta)]
    assert launch.pick_slippi_user_dir(candidates) == str(beta)
    assert all(os.path.commonpath((tmp_path, path)) == str(tmp_path) for path in candidates)


def publisher_fixture(tmp_path, **release_options):
    from tools.build import client_feed as publisher

    data, raw, sidecar = mac_release(**release_options)
    archive = tmp_path / sidecar['zip']['name']
    manifest = tmp_path / f'{sidecar["name"]}.manifest.json'
    archive.write_bytes(data)
    manifest.write_bytes(raw)
    return publisher, archive, manifest


def test_mac_publisher_accepts_only_bundles_with_both_public_build_flags(tmp_path):
    for library_public in (None, True):
        publisher, archive, manifest = publisher_fixture(tmp_path, print_info={'game_public_build': library_public})
        local = 'http://127.0.0.1:18773'
        options = dict(min_app_version='0.10.1', platform='mac', base_url=local, allow_adhoc=True)
        if library_public is None:
            with pytest.raises(SystemExit, match='public_build and game_public_build are true'):
                publisher.build_feed(archive, manifest, **options)
        else:
            feed = publisher.build_feed(archive, manifest, **options)
            assert feed['platforms'][MAC.key]['url'] == f'{local}/{archive.name}'


def test_mac_publisher_refuses_a_missing_sys_directory_before_checking_the_signature(tmp_path, monkeypatch):
    publisher, archive, manifest = publisher_fixture(tmp_path, sys_dir=False)
    monkeypatch.setattr(publisher, '_verify_mac_release', lambda _: pytest.fail('check layout first'))
    options = dict(min_app_version='0.10.1', platform='mac')
    with pytest.raises(SystemExit, match='Contents/Resources/Sys/'):
        publisher.build_feed(archive, manifest, **options)
    with pytest.raises(SystemExit, match='require the unpack check'):
        publisher.build_feed(archive, manifest, **options, unpack_check=False)


@pytest.mark.parametrize('signature', ['adhoc', 'developer-id', 'notarized'])
def test_public_mac_feed_requires_developer_id_and_notarization(tmp_path, monkeypatch, signature):
    publisher, archive, manifest = publisher_fixture(tmp_path, tool=universal(mach_o()))
    monkeypatch.setattr(publisher, 'sys', SimpleNamespace(platform='darwin', path=sys.path))
    checks = []

    def run(args, **options):
        assert Path(args[-1]).is_dir() and options['check']
        checks.append(Path(args[0]).name)
        if checks[-1] == 'codesign':
            assert any(arg.startswith('-R=anchor apple generic') for arg in args)
            if signature == 'adhoc':
                raise subprocess.CalledProcessError(1, args, stderr='code failed to satisfy specified requirement')
        source = 'Notarized Developer ID' if signature == 'notarized' else 'Developer ID'
        return SimpleNamespace(stderr=f'source={source}\n')

    monkeypatch.setattr(publisher.subprocess, 'run', run)
    options = dict(min_app_version='0.10.1', platform='mac')
    with pytest.raises(SystemExit, match='requires a Mac feed on http://127.0.0.1'):
        publisher.build_feed(archive, manifest, **options, allow_adhoc=True)
    if signature == 'notarized':
        assert publisher.build_feed(archive, manifest, **options)['platforms'][MAC.key]['url'] == f'{MAC_URL}/{archive.name}'
    else:
        reason = 'Developer ID Application' if signature == 'adhoc' else 'Developer ID notarization'
        with pytest.raises(SystemExit, match=reason):
            publisher.build_feed(archive, manifest, **options)
    assert checks == (['codesign'] if signature == 'adhoc' else ['codesign', 'spctl'])
