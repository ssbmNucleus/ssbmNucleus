"""Play's routes (play/routes/play.py): what the Play page reads, the window-only key on everything
that starts a program or changes the shelf, ids that are only looked up, covers, and the gate."""
from tests.paths import BACKEND
from concurrent.futures import ThreadPoolExecutor
import errno
import io
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

from core import jobs  # noqa: E402
from play import client, launch, session_settings, shelf  # noqa: E402
from play.routes import play as play_routes  # noqa: E402
from play.routes.play import play_bp  # noqa: E402
from tests.backend.test_play_shelf import fake_client, stub_release, use_installed_client  # noqa: E402

UI_KEY = 'window-only-key'
WINDOW = {'X-Nucleus-UI-Key': UI_KEY}


@pytest.fixture
def play(tmp_path, monkeypatch):
    root = tmp_path / 'play'
    monkeypatch.setattr(shelf, 'play_root', lambda: root)
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    monkeypatch.setattr(launch, 'retail_iso', lambda: None)
    monkeypatch.setattr(launch, 'recorded_iso', lambda: None)
    stub_release(monkeypatch)
    return root


@pytest.fixture
def web(play):
    from shared.routes.setup import setup_bp

    app = Flask(__name__)
    app.register_blueprint(play_bp)
    app.register_blueprint(setup_bp)
    return app.test_client()


def _entry(name='Test game', **fields):
    entry_id, folder = shelf.reserve()
    (folder / shelf.DISC_FILE).write_bytes(b'disc')
    return shelf.add({'id': entry_id, 'name': name, 'disc': {'kind': 'owned'},
                      'targets': {'mu': {'available': True}}, 'engine': 'source', **fields})


def test_the_shelf(web):
    data = web.get('/api/play/shelf').get_json()
    assert data['success'] is True
    assert [e['id'] for e in data['entries']] == ['retail', 'vanilla']
    assert data['client'] == {'set': False, 'source': None, 'valid': False, 'error': None, 'folder': ''}
    assert data['managed']['state'] == 'not_installed' and data['managed']['installed'] is None
    assert data['retailIso'] == {'set': False, 'path': None, 'missing': None}
    assert data['running'] is None
    expected_support = None if sys.platform == 'linux' else sys.platform == 'win32'
    assert data['platform']['supported'] is expected_support


def test_the_shelf_names_a_recorded_disc_that_is_gone(web, monkeypatch, tmp_path):
    gone = tmp_path / 'moved' / 'Melee.iso'
    monkeypatch.setattr(launch, 'recorded_iso', lambda: gone)
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': False, 'path': None, 'missing': str(gone)}
    # Still there (only retail_iso's own check failed to find it): nothing is named.
    gone.parent.mkdir()
    gone.write_bytes(b'')
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': False, 'path': None, 'missing': None}
    # In use: nothing is missing.
    monkeypatch.setattr(launch, 'retail_iso', lambda: gone)
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': True, 'path': str(gone), 'missing': None}


@pytest.fixture
def disc_record(monkeypatch, tmp_path):
    """The real record of the user's disc (vanilla_refs), kept in a temp file; every check_vanilla_iso
    answer comes from `verdicts` (path -> verdict), so no test hashes a disc."""
    from shared.routes import setup
    from shared.vanilla_extract import vanilla_refs
    monkeypatch.setattr(vanilla_refs, 'ISO_RECORD_PATH', tmp_path / 'record' / 'vanilla_iso.json')
    monkeypatch.setattr(launch, 'retail_iso', vanilla_refs.known_vanilla_iso)
    monkeypatch.setattr(launch, 'recorded_iso', vanilla_refs.recorded_vanilla_iso)
    verdicts = {}
    monkeypatch.setattr(setup, 'check_vanilla_iso',
                        lambda path: verdicts.get(str(path), {'valid': False, 'message': 'ISO file not found'}))
    return verdicts


def _disc(tmp_path, name='Melee.iso'):
    iso = tmp_path / name
    iso.write_bytes(b'GALE01' + bytes(64))
    return iso


def test_choosing_the_iso_verifies_it_and_records_only_its_path(web, disc_record, tmp_path):
    iso = _disc(tmp_path)
    modded = _disc(tmp_path, 'Modded.iso')
    disc_record[str(modded)] = {'valid': False, 'message': 'This is a modded build.'}
    refused = web.post('/api/play/iso', json={'path': str(modded)}, headers=WINDOW)
    assert refused.status_code == 400
    assert refused.get_json()['error'] == "That file can't be used: This is a modded build."
    assert web.post('/api/play/iso', json={}, headers=WINDOW).status_code == 400
    assert web.get('/api/play/shelf').get_json()['retailIso']['set'] is False
    disc_record[str(iso)] = {'valid': True}
    done = web.post('/api/play/iso', json={'path': str(iso)}, headers=WINDOW)
    assert done.status_code == 200
    assert done.get_json()['retailIso'] == {'set': True, 'path': str(iso), 'missing': None}
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': True, 'path': str(iso), 'missing': None}
    assert web.get('/api/mex/settings/vanilla-iso').json['path'] == str(iso)


def test_looking_for_the_iso_records_the_one_slippi_dolphin_points_at(web, disc_record, monkeypatch, tmp_path):
    from shared.routes import setup
    seen = {'slippiPath': 'C:/Slippi/netplay', 'isoPath': None, 'isoFolderPath': None, 'isoProblem': None}
    monkeypatch.setattr(setup, 'detect_paths', lambda: dict(seen))
    nothing = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert nothing['found'] is False and nothing['retailIso']['set'] is False
    assert nothing['slippiPath'] == 'C:/Slippi/netplay'
    iso = _disc(tmp_path)
    seen['isoPath'] = str(iso)
    rejected = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert rejected['found'] is False and rejected['slippiPath'] == seen['slippiPath']
    assert web.get('/api/mex/settings/vanilla-iso').json['path'] is None
    disc_record[str(iso)] = {'valid': True}
    found = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert found['found'] is True
    assert found['retailIso'] == {'set': True, 'path': str(iso), 'missing': None}
    assert web.get('/api/mex/settings/vanilla-iso').json['path'] == str(iso)
    # A disc already in use is kept: nothing is looked for again.
    monkeypatch.setattr(setup, 'detect_paths', lambda: pytest.fail('looked again'))
    again = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert again['found'] is True and again['retailIso']['path'] == str(iso)


def test_looking_for_the_iso_never_fails_the_page(web, disc_record, monkeypatch):
    from shared.routes import setup

    def broken():
        raise OSError('no such drive')
    monkeypatch.setattr(setup, 'detect_paths', broken)
    answer = web.post('/api/play/iso/detect', json={}, headers=WINDOW)
    assert answer.status_code == 200 and answer.get_json()['found'] is False


def test_audio_changes_only_the_requested_keys_in_one_file_replace(web, play, monkeypatch):
    path = shelf.game_settings_file()
    path.parent.mkdir()
    prefix = b'\xef\xbb\xbf# volume in a comment\r\nfullscreen\t1 \n'
    middle = b'\r\nmusic 37\r\nunknown \xff\toption  \n; another comment\r\n'
    suffix = b'last option without a newline'
    original = prefix + b'volume 81\r\n' + middle + b'music_muted 1\n' + suffix
    expected = prefix + b'volume 6\r\n' + middle + b'music_muted 0\n' + suffix
    path.write_bytes(original)
    before = web.get('/api/play/audio')
    assert before.json == {'success': True, 'volume': 81, 'music_muted': 1, 'music': 37}

    replace = session_settings.file_retry.replace
    swaps = []

    def check_replace(source, target, *, timeout):
        assert target == path and source.parent == path.parent
        assert path.read_bytes() == original
        assert source.read_bytes() == expected
        swaps.append(source)
        return replace(source, target, timeout=timeout)

    monkeypatch.setattr(session_settings.file_retry, 'replace', check_replace)
    answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 0}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 6, 'music_muted': 0, 'music': 37}
    assert path.read_bytes() == expected
    assert len(swaps) == 1 and not swaps[0].exists()


def test_audio_defaults_and_creates_a_missing_file(web):
    path = shelf.game_settings_file()
    assert web.get('/api/play/audio').json == {'success': True, 'volume': 70, 'music_muted': 0, 'music': 100}
    assert not path.exists()
    answer = web.patch('/api/play/audio', json={'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 70, 'music_muted': 1, 'music': 100}
    assert path.read_bytes() == b'volume 70\nmusic_muted 1\n'


def test_audio_before_first_launch_imports_the_client_settings(web, tmp_path, monkeypatch):
    folder = fake_client(tmp_path / 'MU')
    use_installed_client(monkeypatch, folder)
    monkeypatch.setattr(launch, 'retail_iso', lambda: tmp_path / 'Melee.iso')
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)
    original = b'fullscreen 1\ncontroller_0 4\nmusic 43\nvolume 80\n'
    source = folder / shelf.GAME_SETTINGS_FILE
    source.write_bytes(original)
    shared = shelf.game_settings_file()
    assert not shared.exists()

    write_settings = shelf.write_settings

    def record_import(**changes):
        # Recording the import can retry. The game may save its INI during that wait.
        with session_settings.settings_write_lock(shared.resolve()):
            assert shared.read_bytes() == original
        return write_settings(**changes)

    monkeypatch.setattr(shelf, 'write_settings', record_import)
    answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 6, 'music_muted': 1, 'music': 43}
    command = launch.plan(shelf.get('vanilla'))
    assert command.args[command.args.index('--settings-path') + 1] == str(shared)
    assert shared.read_bytes() == b'fullscreen 1\ncontroller_0 4\nmusic 43\nvolume 6\nmusic_muted 1\n'
    assert source.read_bytes() == original
    assert shelf.read_settings()[shelf.SETTINGS_SEEDED]['at'] > 0


def test_audio_does_not_read_or_write_while_the_game_holds_its_settings_lock(web, play, monkeypatch):
    play.mkdir()
    path = shelf.game_settings_file()
    lock = path.with_name(path.name + '.lock')
    original = b'volume 80\nmusic_muted 0\n# game settings\n'
    path.write_bytes(original)

    with session_settings.settings_write_lock(path), monkeypatch.context() as patch:
        if os.name == 'nt':
            with pytest.raises(PermissionError):
                lock.read_bytes()
        patch.setattr(session_settings, '_settings_bytes', lambda path: pytest.fail('read without the lock'))
        began = time.monotonic()
        answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
        assert time.monotonic() - began >= 0.3
        assert answer.status_code == 409
        assert answer.json['error'] == 'The game is saving. Try again.'
        assert path.read_bytes() == original

    assert lock.exists() is (os.name != 'nt')
    assert web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW).status_code == 200
    assert path.read_bytes() == original.replace(b'volume 80', b'volume 6')


def test_audio_releases_the_game_lock_between_replace_attempts(web, play, monkeypatch):
    play.mkdir()
    path = shelf.game_settings_file().resolve()
    path.write_bytes(b'volume 80\nfullscreen 0\n')
    blocked = threading.Event()
    game_wrote = threading.Event()
    attempts = []
    replace = os.replace

    def blocked_replace(source, target):
        if target == path:
            attempts.append(source.read_bytes())
            blocked.set()
            if not game_wrote.is_set():
                raise PermissionError(errno.EACCES, 'fixture: destination is held')
        return replace(source, target)

    def game_save():
        assert blocked.wait(2)
        began = time.monotonic()
        with session_settings.settings_write_lock(path):
            assert time.monotonic() - began < 0.35
            path.write_bytes(b'volume 80\nfullscreen 1\n')
            game_wrote.set()

    monkeypatch.setattr(os, 'replace', blocked_replace)
    with ThreadPoolExecutor(max_workers=1) as thread:
        writer = thread.submit(game_save)
        answer = web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW)
        writer.result()
    assert answer.status_code == 200
    assert 2 <= len(attempts) <= 3
    assert attempts[0] == b'volume 6\nfullscreen 0\n'
    assert path.read_bytes() == b'volume 6\nfullscreen 1\n'


def test_audio_uses_the_lock_for_a_linked_settings_files_target(web, play):
    play.mkdir()
    path = shelf.game_settings_file()
    target = play / 'actual-settings.ini'
    target.write_bytes(b'volume 80\n')
    try:
        path.symlink_to(target)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f'Could not create a settings symlink: {exc}')

    with session_settings.settings_write_lock(target.resolve()):
        answer = web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW)
        assert answer.status_code == 409
        assert path.is_symlink() and target.read_bytes() == b'volume 80\n'

    assert web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW).status_code == 200
    assert path.is_symlink() and target.read_bytes() == b'volume 6\n'


def test_audio_adds_mute_without_changing_an_unterminated_line(web, play):
    play.mkdir()
    path = shelf.game_settings_file()
    path.write_bytes(b'volume 3\r\nmusic 42')
    assert web.get('/api/play/audio').json == {'success': True, 'volume': 3, 'music_muted': 0, 'music': 42}
    answer = web.patch('/api/play/audio', json={'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 3, 'music_muted': 1, 'music': 42}
    assert path.read_bytes() == b'volume 3\r\nmusic_muted 1\r\nmusic 42'


@pytest.mark.parametrize('body', [{}, {'music': 40}, {'volume': True}, {'volume': 101},
                                  {'volume': -1}, {'volume': 6.5}, {'music_muted': '1'}, {'music_muted': 2}])
def test_audio_rejects_invalid_settings(web, body):
    assert web.patch('/api/play/audio', json=body, headers=WINDOW).status_code == 400
    assert not shelf.game_settings_file().exists()


@pytest.mark.parametrize('state', ['running', 'orphaned', 'built-in'])
def test_audio_saves_shared_and_the_recorded_project_even_without_a_launch_job(web, monkeypatch, state):
    entry = _entry(projectKey='fixture-project')
    profile = shelf.project_profile(entry)
    local = profile / shelf.GAME_SETTINGS_FILE
    marker = profile / shelf.SETTINGS_SESSION_FILE
    shared = shelf.game_settings_file()
    shared_original = b'volume 80\nmusic 43\nmusic_muted 0\n# shared\n'
    shared.write_bytes(shared_original)
    launch._session_settings(entry['id'], starting=True)
    local_original = b'mod_profile card\nvolume 30\nmusic_muted 0\n'
    local.write_bytes(local_original)
    initial_marker = shelf.read_json(marker, {})
    job = None if state == 'orphaned' else SimpleNamespace(params={
        'entryId': 'retail' if state == 'built-in' else entry['id'], 'target': shelf.TARGET_MU,
    })
    monkeypatch.setattr(jobs, 'active_job', lambda kind: job if kind == launch.LAUNCH_KIND else None)
    pid = os.getpid()
    created, exe = launch.process_facts(pid)
    shelf.write_json(launch.running_file(), {
        'entryId': 'retail' if state == 'built-in' else entry['id'],
        'pid': pid, 'created': created, 'exe': exe,
    })

    project_live = state in ('running', 'orphaned')
    assert web.get('/api/play/audio').json['volume'] == (30 if project_live else 80)
    answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 6, 'music_muted': 1, 'music': 100 if project_live else 43}
    if project_live:
        initial_marker['settings'].update(volume=['6'], music_muted=['1'])
    assert shelf.read_json(marker, {}) == initial_marker
    assert local.read_bytes() == (
        b'mod_profile card\nvolume 6\nmusic_muted 1\n' if project_live else local_original)
    assert shared.read_bytes() == b'volume 6\nmusic 43\nmusic_muted 1\n# shared\n'


@pytest.fixture
def audio_session(monkeypatch, play):
    entry = _entry(projectKey='fixture-project')
    profile = shelf.project_profile(entry)
    local = profile / shelf.GAME_SETTINGS_FILE
    marker = profile / shelf.SETTINGS_SESSION_FILE
    shared = shelf.game_settings_file()
    shared.write_bytes(b'volume 80\nmusic 43\n# shared\n')
    profile.mkdir()
    local.write_bytes(b'mod_profile card\n')
    work = shelf.data_dir(entry)
    work.mkdir(parents=True)
    command = launch.LaunchCommand(args=['fixture', '--settings-path', str(local)], cwd=work)
    job = SimpleNamespace(params={'entryId': entry['id'], 'target': shelf.TARGET_MU},
                          progress=lambda *args, **kwargs: None, should_stop=lambda: False)
    monkeypatch.setattr(launch, 'start', lambda command: SimpleNamespace(pid=os.getpid()))
    return SimpleNamespace(job=job, command=command, entry_id=entry['id'], local=local,
                           shared=shared, marker=marker)


@pytest.fixture
def staged_session(audio_session, monkeypatch):
    session = audio_session
    launch._session_settings(session.entry_id, starting=True)
    monkeypatch.setattr(jobs, 'active_job', lambda kind: session.job if kind == launch.LAUNCH_KIND else None)
    return session


def test_audio_returns_to_shared_after_project_writeback_before_the_job_ends(web, staged_session):
    session = staged_session
    session.local.write_text('volume 30\n')
    assert web.get('/api/play/audio').json['volume'] == 30
    assert session_settings.read_audio(session.shared)['volume'] == 80

    updated = web.patch('/api/play/audio', json={'volume': 62}, headers=WINDOW)
    assert updated.json['volume'] == 62
    assert session_settings.read_audio(session.local)['volume'] == 62
    assert shelf.read_json(session.marker, {})['settings']['volume'] == ['62']

    launch._session_settings(session.entry_id)
    assert session_settings.read_audio(session.shared)['volume'] == 62
    session.local.write_text('volume 30\n')
    assert web.get('/api/play/audio').json['volume'] == 62


def test_game_fps_save_during_a_top_bar_volume_edit_survives_exit(web, audio_session, monkeypatch):
    session = audio_session
    session.shared.write_bytes(b'volume 80\nmusic 43\nfps 60\n')
    launch._session_settings(session.entry_id, starting=True)
    monkeypatch.setattr(jobs, 'active_job', lambda kind: session.job if kind == launch.LAUNCH_KIND else None)
    write_audio = session_settings.write_audio

    def write_with_in_game_save(path, changes):
        if path == session.local.resolve():
            with session_settings.settings_write_lock(path):
                path.write_bytes(path.read_bytes().replace(b'fps 60', b'fps 75'))
        return write_audio(path, changes)

    monkeypatch.setattr(session_settings, 'write_audio', write_with_in_game_save)
    assert web.patch('/api/play/audio', json={'volume': 62}, headers=WINDOW).json['volume'] == 62
    baseline = shelf.read_json(session.marker, {})['settings']
    launch._session_settings(session.entry_id)
    assert session_settings.settings_values(session.shared)['fps'] == ['75']
    assert baseline == {'volume': ['62'], 'music': ['43'], 'fps': ['60']}


def test_shared_volume_save_just_after_a_top_bar_edit_survives_exit(web, staged_session, monkeypatch):
    session = staged_session
    write_audio = session_settings.write_audio

    def write_with_newer_shared_save(path, changes):
        saved = write_audio(path, changes)
        if path == session.shared.resolve():
            write_audio(path, {'volume': 31})
        return saved

    monkeypatch.setattr(session_settings, 'write_audio', write_with_newer_shared_save)
    assert web.patch('/api/play/audio', json={'volume': 62}, headers=WINDOW).json['volume'] == 62
    assert session_settings.read_audio(session.shared)['volume'] == 31
    baseline = shelf.read_json(session.marker, {})['settings']
    launch._session_settings(session.entry_id)
    assert session_settings.read_audio(session.shared)['volume'] == 31
    assert baseline == {'volume': ['62'], 'music': ['43']}


SAVED_WARNING = "Your change was saved. Closing the project's game may restore the earlier value."


@pytest.mark.parametrize('starts', [True, False])
def test_audio_after_staging_and_before_the_process_record(web, audio_session, monkeypatch, starts):
    session = audio_session

    def start(command):
        assert session.marker.is_file() and not launch.running_file().exists()
        answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
        assert answer.json == {'success': True, 'volume': 6, 'music_muted': 1, 'music': 43}
        game_settings = command.args[command.args.index('--settings-path') + 1]
        assert session_settings.read_audio(Path(game_settings)) == {'volume': 6, 'music_muted': 1, 'music': 43}
        assert session_settings.read_audio(session.shared) == {'volume': 6, 'music_muted': 1, 'music': 43}
        if not starts:
            raise OSError('the game did not launch')
        return SimpleNamespace(pid=os.getpid())

    monkeypatch.setattr(launch, 'start', start)
    monkeypatch.setattr(launch, 'watch', lambda *a, **kw: {
        'exitCode': 0, 'relaunched': 0, 'crashFile': None, 'stoppedWatching': False,
    })
    with monkeypatch.context() as active:
        active.setattr(jobs, 'active_job', lambda kind: session.job if kind == launch.LAUNCH_KIND else None)
        if starts:
            assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
        else:
            with pytest.raises(OSError, match='did not launch'):
                launch.run_session(session.job, session.command, entry_id=session.entry_id)
    assert not session.marker.exists() and not launch.running_file().exists()

    if not starts:
        # The abandoned launch copy can keep the bar edit. The next launch stages from shared again.
        assert web.patch('/api/play/audio', json={'volume': 23, 'music_muted': 0}, headers=WINDOW).status_code == 200
        assert session_settings.read_audio(session.local) == {'volume': 6, 'music_muted': 1, 'music': 43}
        launch._session_settings(session.entry_id, starting=True)
        assert session_settings.read_audio(session.local) == {'volume': 23, 'music_muted': 0, 'music': 43}


def test_audio_during_exit_grace_survives_the_project_writeback(web, audio_session, monkeypatch):
    session = audio_session
    monkeypatch.setattr(launch, 'start', lambda command: SimpleNamespace(pid=os.getpid(), poll=lambda: 0))
    monkeypatch.setattr(launch, 'same_process', lambda **identity: None)
    calls = []

    def successor(*args, **kwargs):
        if not calls:
            assert launch.running_file().is_file()
            exiting = b'volume 6\nmusic 18\nmusic_muted 1\nfullscreen 1\nmod_profile card\n'
            session.local.write_bytes(exiting)
            answer = web.patch('/api/play/audio', json={'volume': 23, 'music_muted': 0}, headers=WINDOW)
            assert answer.json == {'success': True, 'volume': 23, 'music_muted': 0, 'music': 18}
            assert session_settings.read_audio(session.local) == {'volume': 23, 'music_muted': 0, 'music': 18}
        calls.append(True)
        return None

    monkeypatch.setattr(launch, 'find_successor', successor)
    assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
    assert calls and not session.marker.exists() and not launch.running_file().exists()
    assert session.shared.read_bytes() == b'volume 23\n# shared\nmusic_muted 0\nmusic 18\nfullscreen 1\n'


def test_project_music_save_after_bar_edit_wins_on_exit(web, audio_session, monkeypatch):
    session = audio_session
    session.shared.write_bytes(session.shared.read_bytes() + b'music_muted 0\n')
    monkeypatch.setattr(launch, 'start', lambda command: SimpleNamespace(pid=os.getpid(), poll=lambda: 0))
    monkeypatch.setattr(launch, 'same_process', lambda **identity: None)
    saved = False

    def successor(*args, **kwargs):
        nonlocal saved
        if not saved:
            assert session_settings.read_audio(session.local)['music_muted'] == 0
            for mute in (1, 0):
                answer = web.patch('/api/play/audio', json={'music_muted': mute}, headers=WINDOW)
                assert answer.status_code == 200
                assert all(session_settings.read_audio(path)['music_muted'] == mute
                           for path in (session.local, session.shared))
            with session_settings.settings_write_lock(session.local.resolve()):
                session.local.write_bytes(session.local.read_bytes().replace(b'music_muted 0', b'music_muted 1'))
            saved = True
        return None

    monkeypatch.setattr(launch, 'find_successor', successor)
    assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
    assert saved and session_settings.read_audio(session.shared)['music_muted'] == 1


@pytest.mark.parametrize('failed_file', ['local', 'shared', 'marker'])
def test_project_audio_replace_failure_preserves_write_order_and_exit_recovery(
        web, audio_session, monkeypatch, failed_file):
    session = audio_session
    replace = session_settings.file_retry.replace

    def watch(*args, **kwargs):
        assert session_settings.read_audio(session.local)['volume'] == 80
        answer = web.patch('/api/play/audio', json={'volume': 23}, headers=WINDOW)
        assert answer.status_code == 200
        assert all(session_settings.read_audio(path)['volume'] == 23 for path in (session.local, session.shared))
        attempts = []
        blocked = getattr(session, failed_file).resolve()
        local, shared, marker = (path.read_bytes() for path in (session.local, session.shared, session.marker))

        def fail_replace(source, target, **kwargs):
            attempts.append(target)
            if target == blocked:
                raise PermissionError(errno.EACCES, 'fixture: destination is held')
            return replace(source, target, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(session_settings.file_retry, 'replace', fail_replace)
            answer = web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW)
        assert session.marker.read_bytes() == marker
        if failed_file == 'marker':
            assert answer.status_code == 200
            assert answer.json == {'success': True, 'volume': 6, 'music': 43, 'music_muted': 0,
                                   'warning': SAVED_WARNING}
            assert attempts == [session.local.resolve(), session.shared.resolve(), session.marker]
            assert session_settings.read_audio(session.shared)['volume'] == 6
        else:
            assert answer.status_code == 500
            assert answer.json['error'].startswith('Saved to the project.' if failed_file == 'shared'
                                                   else 'Could not save the game settings.')
            assert session.shared.read_bytes() == shared
        if failed_file == 'local':
            assert attempts == [session.local.resolve()] * 3
            assert session.local.read_bytes() == local
        else:
            assert session_settings.read_audio(session.local)['volume'] == 6
        if failed_file == 'shared':
            assert attempts == [session.local.resolve()] + [session.shared.resolve()] * 3
        return {'exitCode': 0, 'relaunched': 0, 'crashFile': None, 'stoppedWatching': False}

    monkeypatch.setattr(launch, 'watch', watch)
    assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
    assert not session.marker.exists() and not launch.running_file().exists()
    assert session_settings.read_audio(session.shared)['volume'] == (23 if failed_file == 'local' else 6)


WINDOW_ONLY = [
    ('post', '/api/play/launch/retail', {}),
    ('patch', '/api/play/audio', {'volume': 6}),
    ('post', '/api/play/settings-window', {}),
    ('post', '/api/play/iso', {'path': 'C:\\Games\\Melee.iso'}),
    ('post', '/api/play/iso/detect', {}),
    ('post', '/api/play/replay', {'path': 'C:\\Replays\\Game.slp'}),
    ('post', '/api/play/reveal', {}),
    ('patch', '/api/play/shelf/retail', {'name': 'x'}),
    ('delete', '/api/play/shelf/retail', None),
    ('post', '/api/play/shelf/retail/cover', None),
    ('post', '/api/play/client/managed/check', {'force': True}),
    ('post', '/api/play/client/managed/install', {}),
    ('post', '/api/play/client/managed/update', {}),
    ('post', '/api/play/client/managed/cancel', {}),
]


@pytest.mark.parametrize('method,url,body', WINDOW_ONLY)
def test_only_the_window_starts_or_changes_anything(web, monkeypatch, method, url, body):
    started = []
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command))
    monkeypatch.setattr('subprocess.Popen', lambda *a, **k: started.append(a))
    call = getattr(web, method)
    assert call(url, json=body).status_code == 403                                     # the token alone
    assert call(url, json=body, headers={'X-Nucleus-UI-Key': 'wrong'}).status_code == 403
    agent = call(url, json=body, headers={**WINDOW, 'X-Nucleus-Agent': 'mcp'})
    assert agent.status_code == 403 and agent.get_json()['code'] == 'automation_caller'
    monkeypatch.delenv('NUCLEUS_UI_APPROVAL_KEY')
    assert call(url, json=body, headers=WINDOW).status_code == 503                    # no key: fail closed
    assert started == []
    assert shelf.read_settings() == {}


def test_launching_says_what_is_missing(web, monkeypatch, tmp_path):
    monkeypatch.setattr(client, 'supported', lambda: True)
    reply = web.post('/api/play/launch/retail', json={}, headers=WINDOW)
    assert reply.status_code == 400 and reply.get_json()['error'] == client.NOT_INSTALLED
    assert web.post('/api/play/launch/nope', json={}, headers=WINDOW).status_code == 404
    assert web.post('/api/play/launch/retail', json={'target': 'wii'}, headers=WINDOW).status_code == 400
    monkeypatch.setattr(client, 'supported', lambda: False)
    reply = web.post('/api/play/launch/retail', json={}, headers=WINDOW)
    assert reply.status_code == 400 and reply.get_json()['error'] == 'Nucleus Unlocked runs on Windows and Linux only for now.'


def test_launching_starts_the_verified_game(web, monkeypatch, tmp_path):
    monkeypatch.setattr(client, 'supported', lambda: True)
    folder = fake_client(tmp_path / 'MU').resolve()
    use_installed_client(monkeypatch, folder)
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    monkeypatch.setattr(launch, 'check_retail_iso', lambda iso: None)
    monkeypatch.setattr(launch, 'slippi_folders', lambda: (None, None))
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)
    started = []

    class Done:
        pid = 4242

        def poll(self):
            return 0
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command) or Done())
    monkeypatch.setattr(launch, 'find_successor', lambda *a: None)
    reply = web.post('/api/play/launch/vanilla', json={'target': 'mu', 'exe': 'C:\\evil.exe'}, headers=WINDOW)
    assert reply.status_code == 200
    job_id = reply.get_json()['job_id']
    deadline = time.time() + 10
    while jobs.get(job_id)['status'] not in ('done', 'failed') and time.time() < deadline:
        time.sleep(0.05)
    record = jobs.get(job_id)
    assert record['status'] == 'done' and record['params'] == {'entryId': 'vanilla', 'target': 'mu'}
    assert started[0].args[0] == str(folder / 'melee_source.exe')
    assert 'C:\\evil.exe' not in started[0].args


def test_renaming_and_removing(web):
    entry = _entry()
    reply = web.patch(f"/api/play/shelf/{entry['id']}", json={'name': 'New name', 'description': 'About it'},
                      headers=WINDOW)
    assert reply.get_json()['entry']['name'] == 'New name'
    assert web.patch('/api/play/shelf/retail', json={'name': 'x'}, headers=WINDOW).status_code == 400
    assert web.patch('/api/play/shelf/..%2F..%2Fx', json={'name': 'x'}, headers=WINDOW).status_code == 404
    assert web.delete('/api/play/shelf/vanilla', headers=WINDOW).status_code == 400
    assert web.delete(f"/api/play/shelf/{entry['id']}", headers=WINDOW).get_json()['success'] is True
    assert web.delete(f"/api/play/shelf/{entry['id']}", headers=WINDOW).status_code == 404


def test_a_running_game_is_not_removed(web, monkeypatch):
    entry = _entry()
    monkeypatch.setattr(launch, 'running_entry', lambda: entry['id'])
    assert web.delete(f"/api/play/shelf/{entry['id']}", headers=WINDOW).status_code == 409
    assert shelf.find(entry['id']) is not None


@pytest.mark.parametrize('params, message', [
    ({'entryId': None, 'settingsWindow': True}, 'The game settings window is already open'),
    ({'entryId': 'some-game'}, 'A game is running'),
])
def test_game_settings_says_what_is_already_open(web, monkeypatch, params, message):
    class Running:
        id = 'running-job'

    Running.params = params

    def busy():
        raise jobs.JobBusy(launch.LAUNCH_KIND, Running.id)

    monkeypatch.setattr(launch, 'open_settings_window', busy)
    monkeypatch.setattr(jobs, 'active_job', lambda kind: Running if kind == launch.LAUNCH_KIND else None)
    answer = web.post('/api/play/settings-window', headers=WINDOW)
    assert answer.status_code == 409
    assert answer.get_json()['error'].startswith(message)


def test_covers(web):
    from PIL import Image
    entry = _entry()
    assert web.get(f"/api/play/shelf/{entry['id']}/cover").status_code == 404
    picture = io.BytesIO()
    Image.new('RGB', (64, 32), (1, 2, 3)).save(picture, format='GIF')
    reply = web.post(f"/api/play/shelf/{entry['id']}/cover", headers=WINDOW,
                     data={'cover': (io.BytesIO(picture.getvalue()), 'cover.gif')}, content_type='multipart/form-data')
    assert reply.get_json()['entry']['hasCover'] is True
    served = web.get(f"/api/play/shelf/{entry['id']}/cover")
    assert served.status_code == 200 and served.mimetype == 'image/png'
    assert served.data.startswith(b'\x89PNG')
    bad = web.post(f"/api/play/shelf/{entry['id']}/cover", headers=WINDOW,
                   data={'cover': (io.BytesIO(b'<html>'), 'x.html')}, content_type='multipart/form-data')
    assert bad.status_code == 400
    assert web.get('/api/play/shelf/retail/cover').status_code == 404


def test_account_line_has_name_and_code_only(web, monkeypatch):
    import tracker.store.identity as identity
    monkeypatch.setattr(identity, 'get_netplay_identity',
                        lambda: {'displayName': 'Fox', 'connectCode': 'FOX#123', 'uid': 'u'})
    data = web.get('/api/play/account').get_json()
    assert data == {'success': True, 'signedIn': True, 'displayName': 'Fox', 'connectCode': 'FOX#123'}
    monkeypatch.setattr(identity, 'get_netplay_identity', lambda: {})
    assert web.get('/api/play/account').get_json()['signedIn'] is False


def test_reveal_opens_the_games_data_folder(web, monkeypatch):
    opened = []

    def open_folder(args, **kwargs):
        opened.append(args)
        return SimpleNamespace(wait=lambda timeout: 0)

    monkeypatch.setattr('subprocess.Popen', open_folder)
    assert web.post('/api/play/reveal', headers=WINDOW).status_code == 200
    folder = shelf.play_root() / shelf.DATA_DIR
    assert opened[0][-1] == os.path.normpath(str(folder)) and folder.is_dir()
    assert web.post('/api/play/reveal/retail', headers=WINDOW).status_code == 404


@pytest.mark.parametrize('fails', [False, True], ids=['success', 'launch-error'])
def test_reveal_uses_explorer_and_reports_its_launch_failure(web, monkeypatch, fails):
    environment = {'NUCLEUS_TEST': 'explorer'}
    calls = []

    def open_folder(args, *, env):
        calls.append((args, env))
        if fails:
            raise OSError('Explorer could not start')
        return SimpleNamespace()

    monkeypatch.setattr(play_routes, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(play_routes, 'child_environment', lambda: environment)
    monkeypatch.setattr(play_routes.subprocess, 'Popen', open_folder)
    response = web.post('/api/play/reveal', headers=WINDOW)
    folder = shelf.play_root() / shelf.DATA_DIR
    path = os.path.normpath(str(folder))
    assert calls == [(['explorer', path], environment)] and folder.is_dir()
    if fails:
        assert response.status_code == 500
        assert response.get_json() == {
            'success': False, 'error': f'Could not open the data folder. You can open it here: {path}',
        }
    else:
        assert response.status_code == 200
        assert response.get_json() == {'success': True}


@pytest.mark.parametrize('available', [True, False])
@pytest.mark.skipif(sys.platform != 'linux', reason='runs the actual Linux folder-opening command')
def test_reveal_reports_the_path_when_the_linux_opener_fails(web, tmp_path, monkeypatch, available):
    monkeypatch.setenv('PATH', str(tmp_path))
    if available:
        opener = tmp_path / 'xdg-open'
        opener.write_text('#!/bin/sh\nexit 41\n', encoding='ascii')
        opener.chmod(0o700)
    response = web.post('/api/play/reveal', headers=WINDOW)
    assert response.status_code == 500
    result = response.get_json()
    assert result['success'] is False and str(shelf.play_root() / shelf.DATA_DIR) in result['error']


def test_the_gate_closes_play(monkeypatch):
    from core import gates
    monkeypatch.setenv('NUCLEUS_PLAY', '0')
    assert gates.enabled('play') is False
    monkeypatch.setenv('NUCLEUS_PLAY', '1')
    assert gates.enabled('play') is True
    assert 'NUCLEUS_PLAY' in gates.packaged_off_env()


# --------------------------------------------------------------------------- replays from Tracker

class _Index:
    """tracker.store.indexer.connect's stand-in: knows the replays in `paths`."""
    def __init__(self, paths):
        self.paths, self.closed = set(paths), 0

    def close(self):
        self.closed += 1


@pytest.fixture
def indexed(monkeypatch, tmp_path):
    from tracker.store import games, indexer, slp_meta
    index = _Index([])
    monkeypatch.setattr(indexer, 'connect', lambda: index)
    monkeypatch.setattr(games, '_validate_indexed_path',
                        lambda conn, path: path if path in conn.paths else None)
    checked = []
    monkeypatch.setattr(slp_meta, 'peppi_refusal', lambda path: checked.append(path) or None)
    index.checked = checked
    return index


def _replay(tmp_path, name='Game_20261122T235023.slp'):
    path = tmp_path / 'Slippi' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'{U\x03raw')
    return path


def test_watching_a_tracker_replay_in_melee_unlocked(web, monkeypatch, tmp_path, indexed):
    monkeypatch.setattr(client, 'supported', lambda: True)
    folder = fake_client(tmp_path / 'MU').resolve()
    use_installed_client(monkeypatch, folder)
    status = web.get('/api/play/replay').get_json()
    assert status['available'] is False and 'SysPlayback' in status['reason']
    (folder / client.SYS_PLAYBACK_DIR).mkdir()
    assert 'Melee ISO' in web.get('/api/play/replay').get_json()['reason']
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    monkeypatch.setattr(launch, 'check_retail_iso', lambda iso: None)
    assert web.get('/api/play/replay').get_json() == {'success': True, 'available': True, 'reason': None}

    replay = _replay(tmp_path)
    indexed.paths.add(str(replay))
    work = shelf.play_root() / shelf.DATA_DIR / launch.REPLAY_WORK_DIR
    (work / 'Replays').mkdir(parents=True)
    (work / 'Replays' / 'Game_old.slp').write_bytes(b'an earlier recording')
    (work / 'Replays' / 'notes.txt').write_text('kept')
    started = []

    class Done:
        pid = 4343

        def poll(self):
            return 4                         # the viewer was closed
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command) or Done())
    monkeypatch.setattr(launch, 'find_successor', lambda *a: None)
    reply = web.post('/api/play/replay', json={'path': str(replay)}, headers=WINDOW)
    assert reply.status_code == 200, reply.get_json()
    job_id = reply.get_json()['job_id']
    deadline = time.time() + 10
    while jobs.get(job_id)['status'] not in ('done', 'failed') and time.time() < deadline:
        time.sleep(0.05)
    record = jobs.get(job_id)
    assert record['status'] == 'done', record.get('error')
    assert record['params'] == {'entryId': None, 'replay': True, 'file': replay.name}
    assert record['result']['outcome'] == 'quit'
    [command] = started
    args = command.args
    assert args[0] == str(folder / 'melee_source.exe') and command.replay is True
    assert args[args.index('--replay') + 1] == str(replay)
    assert args[args.index('--sys-dir') + 1] == str(folder / 'SysPlayback')
    assert args[args.index('--replay-dir') + 1] == str(work / 'Replays')
    assert args[args.index('--fighters-dir') + 1] == 'none' and '--no-dialogs' in args
    assert indexed.checked == [str(replay)] and indexed.closed == 1
    assert sorted(p.name for p in (work / 'Replays').iterdir()) == ['notes.txt']    # old recordings cleared
    assert launch.running_entry() is None


def test_only_an_indexed_local_replay_is_watched(web, monkeypatch, tmp_path, indexed):
    from tracker.store import slp_meta
    monkeypatch.setattr(client, 'supported', lambda: True)
    folder = fake_client(tmp_path / 'MU').resolve()
    (folder / client.SYS_PLAYBACK_DIR).mkdir()
    use_installed_client(monkeypatch, folder)
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    started = []
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command))
    replay = _replay(tmp_path)

    def refused(body):
        reply = web.post('/api/play/replay', json=body, headers=WINDOW)
        return reply.status_code, reply.get_json()['error']

    assert refused({}) == (400, 'Say which replay to watch.')
    assert refused({'path': str(replay)}) == (404, 'That replay is not in Tracker.')       # not indexed
    share = '\\\\host\\share\\Game.slp'
    indexed.paths.update({share, str(tmp_path / 'Slippi' / 'notes.txt')})
    status, error = refused({'path': share})
    assert status == 400 and 'not on this computer' in error
    (tmp_path / 'Slippi' / 'notes.txt').write_text('x')
    assert refused({'path': str(tmp_path / 'Slippi' / 'notes.txt')}) == (400, 'That is not a replay file.')
    indexed.paths.add(str(replay))
    monkeypatch.setattr(slp_meta, 'peppi_refusal', lambda path: 'the raw event length is negative')
    assert refused({'path': str(replay)}) == (400, 'That replay cannot be played: the raw event length is negative.')
    assert started == []


def test_replay_shape_checks_are_slp_metas(tmp_path):
    """The real slp_meta checks (not the fixture's stand-in) refuse a file that is not a replay."""
    from tracker.store import slp_meta
    junk = tmp_path / 'junk.slp'
    junk.write_bytes(b'not a replay at all' * 4)
    assert slp_meta.peppi_refusal(str(junk)) == 'the file is not a Slippi replay'
