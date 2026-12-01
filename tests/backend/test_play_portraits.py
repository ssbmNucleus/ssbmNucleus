"""Sheik portraits are refreshed beside the game's settings before every client launch."""
import logging
import os
from dataclasses import replace
from pathlib import Path

import pytest

from core import config
from play import launch, platforms
from shared.ingame import boot


CODES = ('PlSkNr', 'PlSkRe', 'PlSkWh', 'PlSkGr', 'PlSkBu')


@pytest.fixture(autouse=True)
def resources(tmp_path, monkeypatch):
    folder = tmp_path / 'resources'
    monkeypatch.setattr(config, 'RESOURCES_DIR', folder)
    return folder


@pytest.fixture
def bundled(resources):
    folder = resources / 'utility' / 'assets' / 'vanilla'
    for code in CODES:
        source = folder / 'Sheik' / code / 'csp.png'
        source.parent.mkdir(parents=True)
        source.write_bytes(b'bundled-portrait-' + code.encode())
    return folder


@pytest.fixture
def vanilla(tmp_path, monkeypatch):
    folder = tmp_path / 'vanilla'
    for code in CODES:
        source = folder / 'Sheik' / code / 'csp.png'
        source.parent.mkdir(parents=True)
        source.write_bytes(b'portrait-' + code.encode())
    monkeypatch.setattr(config, 'VANILLA_ASSETS_DIR', folder)
    return folder


@pytest.fixture(params=['windows', 'linux', 'app_bundle'])
def client_folder(request, tmp_path):
    platform = platforms.WINDOWS if request.param == 'windows' else platforms.LINUX
    folder = tmp_path / 'client'
    if request.param == 'app_bundle':
        # macOS is not enabled yet; exercise the shared launcher with a bundle layout.
        folder = tmp_path / 'Nucleus.app'
        platform = replace(platform, source_exe='Contents/MacOS/melee_source')
    executable = folder / platform.source_exe
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b'stand-in client, never executed')
    return folder, platform


@pytest.fixture(params=['game', 'replay', 'settings'])
def command(request, client_folder, tmp_path):
    folder, platform = client_folder
    root = tmp_path / 'play'
    options = dict(client_folder=folder, play_root=root, platform=platform)
    if request.param == 'game':
        return launch.build_command(**options, entry={'id': 'retail'},
                                    retail_iso=tmp_path / 'melee.iso', data_dir=root / 'data' / 'retail')
    if request.param == 'replay':
        return launch.replay_command(**options, replay=tmp_path / 'game.slp', retail_iso=tmp_path / 'melee.iso')
    return launch.settings_window_command(**options)


def test_every_client_launch_copies_missing_portraits_and_refreshes_them(
        vanilla, command, client_folder, tmp_path, monkeypatch):
    portraits = tmp_path / 'play' / 'Portraits'
    started = []

    def start_detached(args, **kwargs):
        assert {path.name for path in portraits.iterdir()} == {f'{code}.png' for code in CODES}
        for code in CODES:
            assert (portraits / f'{code}.png').read_bytes() == (vanilla / 'Sheik' / code / 'csp.png').read_bytes()
        assert not (Path(kwargs['cwd']) / 'Portraits').exists()
        started.append(args)
        return 'started'

    monkeypatch.setattr(boot, 'start_detached', start_detached)
    assert launch.start(command) == 'started'
    (vanilla / 'Sheik' / 'PlSkNr' / 'csp.png').write_bytes(b'updated portrait')
    assert launch.start(command) == 'started'
    assert started == [command.args, command.args]
    folder, _ = client_folder
    assert not (folder / 'Portraits').exists()
    assert not (Path(command.args[0]).parent / 'Portraits').exists()


def test_project_launch_uses_the_project_settings_folder(vanilla, client_folder, tmp_path, monkeypatch):
    folder, platform = client_folder
    root = tmp_path / 'play'
    profile = root / 'data' / 'project' / 'profile'
    command = launch.build_command(
        client_folder=folder, play_root=root, platform=platform,
        entry={'id': 'project', 'projectKey': 'project'}, retail_iso=tmp_path / 'melee.iso',
        data_dir=profile.parent, settings_file=profile / 'port-settings.ini',
    )

    def start_detached(args, **kwargs):
        portraits = profile / 'Portraits'
        assert {path.name for path in portraits.iterdir()} == {f'{code}.png' for code in CODES}
        assert not (root / 'Portraits').exists()
        assert not (folder / 'Portraits').exists()
        return 'started'

    monkeypatch.setattr(boot, 'start_detached', start_detached)
    assert launch.start(command) == 'started'


def test_first_launch_without_setup_uses_bundled_portraits(
        bundled, command, client_folder, tmp_path, monkeypatch, caplog):
    vanilla = tmp_path / 'vanilla'
    vanilla.mkdir()
    monkeypatch.setattr(config, 'VANILLA_ASSETS_DIR', vanilla)
    portraits = tmp_path / 'play' / 'Portraits'

    def start_detached(args, **kwargs):
        assert {path.name for path in portraits.iterdir()} == {f'{code}.png' for code in CODES}
        for code in CODES:
            assert (portraits / f'{code}.png').read_bytes() == (bundled / 'Sheik' / code / 'csp.png').read_bytes()
        assert not (Path(kwargs['cwd']) / 'Portraits').exists()
        return 'started'

    monkeypatch.setattr(boot, 'start_detached', start_detached)
    with caplog.at_level(logging.WARNING, logger=launch.__name__):
        assert launch.start(command) == 'started'
    assert not [r for r in caplog.records if r.name == launch.__name__ and r.levelno >= logging.WARNING]
    assert list(vanilla.iterdir()) == []
    folder, _ = client_folder
    assert not (folder / 'Portraits').exists()
    assert not (Path(command.args[0]).parent / 'Portraits').exists()


def test_fallback_is_per_color_and_existing_vanilla_takes_priority(vanilla, bundled, tmp_path, caplog):
    for code in CODES[:2]:
        (vanilla / 'Sheik' / code / 'csp.png').unlink()
    root = tmp_path / 'play'
    with caplog.at_level(logging.WARNING, logger=launch.__name__):
        launch._sync_sheik_portraits(root)
    for code in CODES:
        source = bundled if code in CODES[:2] else vanilla
        assert (root / 'Portraits' / f'{code}.png').read_bytes() == (source / 'Sheik' / code / 'csp.png').read_bytes()
    assert not [r for r in caplog.records if r.name == launch.__name__ and r.levelno >= logging.WARNING]


def test_identical_portraits_are_left_alone(vanilla, tmp_path, monkeypatch):
    root = tmp_path / 'play'
    launch._sync_sheik_portraits(root)
    portraits = root / 'Portraits'
    before = {}
    for portrait in portraits.iterdir():
        os.utime(portrait, ns=(1_000_000_000, 1_000_000_000))
        before[portrait.name] = portrait.stat().st_mtime_ns

    def unexpected_copy(*args, **kwargs):
        pytest.fail('Identical portraits must not be copied')

    monkeypatch.setattr(launch.tempfile, 'NamedTemporaryFile', unexpected_copy)
    launch._sync_sheik_portraits(root)
    assert {p.name: p.stat().st_mtime_ns for p in portraits.iterdir()} == before


def test_different_portrait_is_replaced_atomically_even_with_same_size_and_time(vanilla, tmp_path, monkeypatch):
    root = tmp_path / 'play'
    launch._sync_sheik_portraits(root)
    source = vanilla / 'Sheik' / 'PlSkNr' / 'csp.png'
    destination = root / 'Portraits' / 'PlSkNr.png'
    stale = b'x' * source.stat().st_size
    destination.write_bytes(stale)
    os.utime(destination, ns=(source.stat().st_atime_ns, source.stat().st_mtime_ns))
    replacements = []
    real_replace = Path.replace

    def replace_portrait(temporary, target):
        assert target == destination
        assert temporary.parent == destination.parent and temporary != destination
        assert temporary.read_bytes() == source.read_bytes()
        assert destination.read_bytes() == stale
        replacements.append(target)
        return real_replace(temporary, target)

    monkeypatch.setattr(Path, 'replace', replace_portrait)
    launch._sync_sheik_portraits(root)
    assert replacements == [destination]
    assert destination.read_bytes() == source.read_bytes()
    assert {p.name for p in destination.parent.iterdir()} == {f'{code}.png' for code in CODES}


def test_missing_sources_log_once_and_launch_still_proceeds(vanilla, command, tmp_path, monkeypatch, caplog):
    for code in CODES[:2]:
        (vanilla / 'Sheik' / code / 'csp.png').unlink()
    monkeypatch.setattr(boot, 'start_detached', lambda *args, **kwargs: 'started')
    with caplog.at_level(logging.WARNING, logger=launch.__name__):
        assert launch.start(command) == 'started'
    warnings = [r for r in caplog.records if r.name == launch.__name__ and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert all(code in warnings[0].message for code in CODES[:2])
    portraits = tmp_path / 'play' / 'Portraits'
    assert {p.name for p in portraits.iterdir()} == {f'{code}.png' for code in CODES[2:]}


def test_failed_copy_keeps_old_portrait_cleans_temporary_and_launches(vanilla, tmp_path, monkeypatch, caplog):
    root = tmp_path / 'play'
    portraits = root / 'Portraits'
    portraits.mkdir(parents=True)
    destination = portraits / 'PlSkNr.png'
    destination.write_bytes(b'old portrait')
    real_replace = Path.replace

    def fail_replace(temporary, target):
        if target == destination:
            raise PermissionError('portrait is locked')
        return real_replace(temporary, target)

    monkeypatch.setattr(Path, 'replace', fail_replace)
    monkeypatch.setattr(boot, 'start_detached', lambda *args, **kwargs: 'started')
    command = launch.LaunchCommand(args=['client', '--settings-path', str(root / 'port-settings.ini')], cwd=root)
    with caplog.at_level(logging.WARNING, logger=launch.__name__):
        assert launch.start(command) == 'started'
    warnings = [r for r in caplog.records if r.name == launch.__name__ and r.levelno == logging.WARNING]
    assert len(warnings) == 1 and 'portrait is locked' in warnings[0].message
    assert destination.read_bytes() == b'old portrait'
    assert {p.name for p in portraits.iterdir()} == {f'{code}.png' for code in CODES}
    for code in CODES[1:]:
        assert (portraits / f'{code}.png').read_bytes() == (vanilla / 'Sheik' / code / 'csp.png').read_bytes()


def test_launch_without_settings_path_does_not_copy_portraits(vanilla, tmp_path, monkeypatch):
    monkeypatch.setattr(boot, 'start_detached', lambda *args, **kwargs: 'started')
    command = launch.LaunchCommand(args=['dolphin', '-e', 'melee.iso'], cwd=tmp_path)
    assert launch.start(command) == 'started'
    assert not (tmp_path / 'Portraits').exists()
