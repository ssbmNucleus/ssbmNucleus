"""Play's remembered Slippi accounts (play/accounts.py and its routes): what is stored and where, an
account seen for the first time or refreshed, switching and how it reaches the game's command line,
the refusal while a game runs, forgetting, and that an account file's play key never reaches an
answer, a log line, the logs zip or a crash report.

Every account here is made up. The Slippi Launcher's folder is a temp folder that the tests only
ever check was left exactly as it was."""
from tests.paths import BACKEND
import io
import json
import logging
import sys
import zipfile
from pathlib import Path

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

from core import jobs  # noqa: E402
from play import accounts, client, crash_report, launch, platforms, shelf  # noqa: E402
from play.routes.play import play_bp  # noqa: E402
from shared.ingame import boot  # noqa: E402
from tests.backend.test_play_shelf import fake_client, stub_release, use_installed_client  # noqa: E402

UI_KEY = 'window-only-key'
WINDOW = {'X-Nucleus-UI-Key': UI_KEY}
SECRET = 'FAKE-PLAY-KEY-'           # every made-up play key starts with this


def user_json(name, code, uid, *, key=None, **more):
    return json.dumps({'uid': uid, 'playKey': key or f'{SECRET}{uid}', 'connectCode': code,
                       'displayName': name, 'latestVersion': '3.5.2', **more}, indent=2).encode()


FOX = user_json('Fox Fixture', 'FOX#123', 'uidFoxFixture0001')
FALCO = user_json('Falco Fixture', 'FALC#456', 'uidFalcoFixture002')
FOX_UID, FALCO_UID = 'uidFoxFixture0001', 'uidFalcoFixture002'
FOX_ID, FALCO_ID = accounts.account_id(FOX_UID), accounts.account_id(FALCO_UID)


@pytest.fixture
def play(tmp_path, monkeypatch):
    root = tmp_path / 'play'
    monkeypatch.setattr(shelf, 'play_root', lambda: root)
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setattr(jobs, '_jobs', {})
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    stub_release(monkeypatch)
    return root


@pytest.fixture
def slippi(tmp_path, monkeypatch, play):
    """A stand-in Slippi Launcher user folder; `slippi.hold(FOX)` is the Launcher writing its file."""
    folder = tmp_path / 'Slippi Launcher' / 'netplay' / 'User' / 'Slippi'
    folder.mkdir(parents=True)
    monkeypatch.setattr(accounts, 'launcher_user_files', lambda: [folder / 'user.json'])
    monkeypatch.setattr(launch, 'slippi_folders', lambda: (str(folder), None))
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)

    class Launcher:
        dir = folder
        file = folder / 'user.json'

        def hold(self, raw):
            self.file.write_bytes(raw)
            return self
    return Launcher()


@pytest.fixture
def web(play):
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    return app.test_client()


def _both(slippi):
    """Fox then Falco were each signed in at the Slippi Launcher; it holds Falco now."""
    slippi.hold(FOX)
    accounts.sync()
    slippi.hold(FALCO)
    accounts.sync()


def _running(monkeypatch, entry_id='retail'):
    """A game is running (launch.running_entry: the active play_launch job's entry)."""
    monkeypatch.setattr(launch, 'running_entry', lambda: entry_id)


# --------------------------------------------------------------------------- the store

def test_nothing_is_stored_and_nobody_is_signed_in_without_an_account(play):
    assert accounts.listing() == {'active': None, 'accounts': [], 'chosen': False, 'busy': False,
                                  'busyReason': None}
    assert not accounts.accounts_root().exists()


def test_the_launchers_account_is_stored_byte_for_byte_and_is_the_active_one(play, slippi):
    slippi.hold(FOX)
    seen = accounts.listing()
    fox = {'id': FOX_ID, 'displayName': 'Fox Fixture', 'connectCode': 'FOX#123'}
    assert seen['active'] == fox and seen['accounts'] == [{**fox, 'active': True}]
    assert seen['chosen'] is False                       # nobody chose: this is the Launcher's account
    stored = play / 'accounts' / FOX_ID / 'user.json'
    assert stored.read_bytes() == FOX
    assert accounts.sync() == []                         # seen already: nothing is written again


def test_a_second_account_is_remembered_and_the_first_is_kept(play, slippi):
    _both(slippi)
    seen = accounts.listing()
    assert [a['connectCode'] for a in seen['accounts']] == ['FALC#456', 'FOX#123']   # the active first
    assert seen['active']['id'] == FALCO_ID              # no choice made: still whatever the Launcher holds
    assert (play / 'accounts' / FOX_ID / 'user.json').read_bytes() == FOX


def test_both_windows_builds_feed_the_account_picker(web, tmp_path, monkeypatch, no_real_slippi_account):
    launcher = tmp_path / 'Slippi Launcher'
    for build, raw in [('netplay', FOX), ('netplay-beta', FALCO)]:
        folder = launcher / build / 'User' / 'Slippi'
        folder.mkdir(parents=True)
        (folder / 'user.json').write_bytes(raw)
    monkeypatch.setattr(boot, 'launcher_dir', lambda: str(launcher))
    monkeypatch.setattr(client, 'platform', lambda: platforms.WINDOWS)
    monkeypatch.setattr(accounts, 'launcher_user_files', no_real_slippi_account)

    listed = web.get('/api/play/accounts').get_json()
    assert [(a['connectCode'], a['active']) for a in listed['accounts']] == [('FOX#123', True), ('FALC#456', False)]
    switched = web.post('/api/play/accounts/active', json={'id': FALCO_ID}, headers=WINDOW)
    assert switched.get_json()['active']['connectCode'] == 'FALC#456'
    assert (accounts.account_dir(FALCO_ID) / 'user.json').read_bytes() == FALCO


def test_a_refreshed_file_replaces_the_stored_copy(play, slippi):
    slippi.hold(FOX)
    accounts.sync()
    newer = user_json('Fox Renamed', 'FOX#123', FOX_UID, key=f'{SECRET}rotated')
    slippi.hold(newer)
    assert accounts.sync() == [FOX_ID]
    assert (play / 'accounts' / FOX_ID / 'user.json').read_bytes() == newer
    assert accounts.listing()['active']['displayName'] == 'Fox Renamed'


def test_the_games_own_user_folder_is_looked_at_too(play):
    own = accounts.game_user_file()
    own.parent.mkdir(parents=True)
    own.write_bytes(FOX)
    seen = accounts.listing()
    assert seen['active']['id'] == FOX_ID and (play / 'accounts' / FOX_ID / 'user.json').read_bytes() == FOX


@pytest.mark.parametrize('raw', [
    b'', b'not json', b'[]', b'{"uid": "uidFoxFixture0001"}',
    json.dumps({'uid': 'uidFoxFixture0001', 'playKey': '', 'connectCode': 'FOX#123'}).encode(),
    json.dumps({'uid': 7, 'playKey': 'k', 'connectCode': 'FOX#123'}).encode(),
    b'{"uid": "u", "playKey": "k", "connectCode": "FOX#123", "pad": "' + b'x' * accounts.MAX_USER_FILE + b'"}',
], ids=['empty', 'not json', 'not an object', 'no key', 'empty key', 'uid not text', 'too large'])
def test_a_file_the_game_could_not_sign_in_with_is_not_an_account(play, slippi, raw):
    slippi.hold(raw)
    assert accounts.listing()['accounts'] == [] and not accounts.accounts_root().exists()


def test_an_accounts_folder_is_named_by_a_hash_of_its_uid(play, slippi):
    """Never the uid itself: the game logs its user folder, and a uid is no folder name to trust."""
    assert FOX_UID not in FOX_ID and len(FOX_ID) == 24
    odd = '..\\..\\escape/me'
    slippi.hold(user_json('Odd', 'ODD#1', odd))
    key = accounts.listing()['active']['id']
    assert key == accounts.account_id(odd) and (play / 'accounts' / key / 'user.json').is_file()
    assert [p.name for p in (play / 'accounts').iterdir()] == [key]
    assert sorted(p.name for p in play.iterdir()) == ['accounts']       # nothing outside the accounts folder


# --------------------------------------------------------------------------- switching

def test_switching_changes_the_active_account_and_survives_a_restart(play, slippi):
    _both(slippi)
    after = accounts.choose(FOX_ID)
    assert after['active']['connectCode'] == 'FOX#123' and after['chosen'] is True
    assert [(a['connectCode'], a['active']) for a in after['accounts']] == [('FOX#123', True), ('FALC#456', False)]
    # A restart is this module with nothing in memory: the choice is in settings.json.
    assert shelf.read_settings()[accounts.CHOSEN] == FOX_ID
    assert accounts.listing()['active']['id'] == FOX_ID
    # The Launcher signing in elsewhere does not undo the choice.
    slippi.hold(user_json('Marth Fixture', 'MRTH#789', 'uidMarthFixture03'))
    seen = accounts.listing()
    assert seen['active']['id'] == FOX_ID and len(seen['accounts']) == 3


def test_an_unknown_account_cannot_be_chosen(play, slippi):
    slippi.hold(FOX)
    accounts.sync()
    for bad in (FALCO_ID, FOX_UID, '..', '', None, 'a/b', 'C:\\Windows', FOX_ID + '/../' + FOX_ID):
        with pytest.raises(accounts.AccountError) as refused:
            accounts.choose(bad)
        assert refused.value.status == 404
    assert accounts.CHOSEN not in shelf.read_settings()


def test_switching_is_refused_while_a_game_runs(play, slippi, monkeypatch):
    _both(slippi)
    _running(monkeypatch)
    assert accounts.listing()['busy'] is True
    assert accounts.listing()['busyReason'] == 'Close the game to switch accounts.'
    with pytest.raises(accounts.AccountError) as refused:
        accounts.choose(FOX_ID)
    assert refused.value.status == 409 and str(refused.value) == 'Close the game to switch accounts.'
    assert accounts.CHOSEN not in shelf.read_settings()
    _running(monkeypatch, None)                         # the game closed
    assert accounts.choose(FOX_ID)['busy'] is False


def test_the_settings_window_does_not_block_a_switch(play, slippi):
    _both(slippi)
    done = []

    def window(job):                                     # a play_launch job with no entry: it signs in nowhere
        done.append(accounts.choose(FOX_ID)['active']['id'])
        return {'outcome': 'closed'}
    jobs.run_inline(launch.LAUNCH_KIND, window, label='Play', params={'settingsWindow': True})
    assert done == [FOX_ID]


# --------------------------------------------------------------------------- how a switch reaches the game

@pytest.fixture
def ready(play, tmp_path, monkeypatch):
    """A client and a disc, so launch.plan answers a command."""
    monkeypatch.setattr(client, 'supported', lambda: True)
    use_installed_client(monkeypatch, fake_client(tmp_path / 'MeleeUnlocked'))
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)


def _user_dir(entry_id='retail'):
    args = launch.plan(shelf.get(entry_id)).args
    return Path(args[args.index('--user-dir') + 1])


def test_the_default_account_is_copied_and_refreshed_at_each_launch(play, slippi, ready):
    slippi.hold(FOX)
    folder = _user_dir()
    assert folder == play / 'accounts' / 'launcher'
    assert (folder / 'user.json').read_bytes() == FOX
    slippi.hold(FALCO)
    assert _user_dir() == folder and (folder / 'user.json').read_bytes() == FALCO


def test_launch_and_settings_leave_slippi_untouched(play, slippi, ready, monkeypatch):
    slippi.hold(FOX)
    (slippi.dir / 'disc-path').write_text('original disc')
    before = _tree(slippi.dir)
    command = launch.plan(shelf.get('retail'))
    profile = Path(command.args[command.args.index('--user-dir') + 1])

    # The real client can create tmp/ and delete disc-path under --user-dir.
    writer = """
import sys
from pathlib import Path
user = Path(sys.argv[sys.argv.index('--user-dir') + 1])
(user / 'tmp').mkdir()
(user / 'tmp' / 'settings.runtime').write_text('client state')
(user / 'disc-path').unlink(missing_ok=True)
"""
    command.args[:1] = [sys.executable, '-c', writer]
    assert launch.start(command).wait(timeout=15) == 0
    assert (profile / 'tmp' / 'settings.runtime').is_file()
    assert _tree(slippi.dir) == before
    assert sorted(p.name for p in slippi.dir.iterdir()) == ['disc-path', 'user.json']

    monkeypatch.setattr(jobs, 'start', lambda kind, run, **kw: run(None))
    monkeypatch.setattr(launch, 'run_session', lambda job, command, **kw: command)
    settings = launch.open_settings_window()
    assert Path(settings.args[settings.args.index('--user-dir') + 1]) == profile
    for flag in ('--settings-path', '--sysgen-data-dir', '--log-file', '--card-dir', '--replay-dir', '--shader-cache'):
        assert Path(settings.args[settings.args.index(flag) + 1]).is_relative_to(play)


def test_the_chosen_account_is_the_games_user_folder(play, slippi, ready):
    _both(slippi)                                        # the Launcher holds Falco
    accounts.choose(FOX_ID)
    folder = _user_dir()
    assert folder == play / 'accounts' / FOX_ID
    assert json.loads((folder / 'user.json').read_bytes())['connectCode'] == 'FOX#123'   # what the game reads
    # The current Launcher account also uses the Play-owned profile.
    accounts.choose(FALCO_ID)
    assert _user_dir() == play / 'accounts' / 'launcher'


def test_a_launch_brings_the_chosen_accounts_copy_up_to_date(play, slippi, ready):
    _both(slippi)
    accounts.choose(FOX_ID)
    own = accounts.game_user_file()                      # Fox's file turns up refreshed in the game's own folder
    own.parent.mkdir(parents=True)
    newer = user_json('Fox Fixture', 'FOX#123', FOX_UID, key=f'{SECRET}rotated')
    own.write_bytes(newer)
    assert (_user_dir() / 'user.json').read_bytes() == newer


def test_vanilla_never_gets_an_account(play, slippi, ready):
    _both(slippi)
    accounts.choose(FOX_ID)
    assert _user_dir('vanilla') == play / 'data' / 'vanilla' / 'User' / 'Slippi'


def test_a_chosen_account_that_was_deleted_by_hand_falls_back(play, slippi, ready):
    _both(slippi)
    accounts.choose(FOX_ID)
    (play / 'accounts' / FOX_ID / 'user.json').unlink()
    assert _user_dir() == play / 'accounts' / 'launcher'
    seen = accounts.listing()
    assert seen['active']['id'] == FALCO_ID and seen['chosen'] is False


# --------------------------------------------------------------------------- forgetting

def _tree(folder):
    return {p.relative_to(folder).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in folder.rglob('*') if p.is_file()}


@pytest.mark.parametrize('duplicate', [False, True], ids=['one-file', 'two-files'])
def test_forgetting_deletes_plays_copy_only(play, slippi, duplicate):
    _both(slippi)
    if duplicate:
        own = accounts.game_user_file()
        own.parent.mkdir(parents=True)
        own.write_bytes(user_json('Falco Local', 'FALC#456', FALCO_UID))
        assert accounts.sync() == [FALCO_ID]
        assert accounts.sync() == []
    accounts.choose(FOX_ID)
    before = _tree(slippi.dir)
    after = accounts.forget(FALCO_ID)
    assert [a['id'] for a in after['accounts']] == [FOX_ID]
    assert not (play / 'accounts' / FALCO_ID).exists()
    assert _tree(slippi.dir) == before                   # the Launcher still holds Falco, untouched
    # It is not taken straight back from the Launcher's unchanged file...
    assert [a['id'] for a in accounts.listing()['accounts']] == [FOX_ID]
    # ...until the user asks to look again, or the Launcher writes the file anew.
    assert [a['id'] for a in accounts.listing(asked=True)['accounts']] == [FOX_ID, FALCO_ID]
    accounts.forget(FALCO_ID)
    slippi.hold(user_json('Falco Fixture', 'FALC#456', FALCO_UID, key=f'{SECRET}rotated'))
    assert [a['id'] for a in accounts.listing()['accounts']] == [FOX_ID, FALCO_ID]
    assert _tree(slippi.dir).keys() == before.keys()


def test_the_active_account_cannot_be_forgotten(play, slippi):
    _both(slippi)
    with pytest.raises(accounts.AccountError) as refused:      # active because the Launcher holds it
        accounts.forget(FALCO_ID)
    assert refused.value.status == 409
    accounts.choose(FOX_ID)
    with pytest.raises(accounts.AccountError):                 # active because it was chosen
        accounts.forget(FOX_ID)
    assert (play / 'accounts' / FOX_ID / 'user.json').is_file() and (play / 'accounts' / FALCO_ID).is_dir()


def test_forget_only_ever_names_a_remembered_account(play, slippi, tmp_path):
    _both(slippi)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'keep.txt').write_text('keep')
    for bad in ('..', '../outside', 'outside', 'nobody-here', '', 'a\\b', 'f' * 24):
        with pytest.raises(accounts.AccountError):
            accounts.forget(bad)
    assert (outside / 'keep.txt').is_file() and slippi.file.read_bytes() == FALCO


# --------------------------------------------------------------------------- the routes

def test_the_routes_answer_names_and_codes_only(web, play, slippi):
    _both(slippi)
    listed = web.get('/api/play/accounts')
    assert listed.status_code == 200 and SECRET.encode() not in listed.data
    data = listed.get_json()
    assert data['active'] == {'id': FALCO_ID, 'displayName': 'Falco Fixture', 'connectCode': 'FALC#456'}
    assert all(set(a) == {'id', 'displayName', 'connectCode', 'active'} for a in data['accounts'])
    switched = web.post('/api/play/accounts/active', json={'id': FOX_ID}, headers=WINDOW)
    assert switched.status_code == 200 and switched.get_json()['active']['connectCode'] == 'FOX#123'
    assert SECRET.encode() not in switched.data
    # The header's older route follows the choice.
    assert web.get('/api/play/account').get_json() == {
        'success': True, 'signedIn': True, 'displayName': 'Fox Fixture', 'connectCode': 'FOX#123'}
    checked = web.post('/api/play/accounts/check', headers=WINDOW)
    assert checked.status_code == 200 and SECRET.encode() not in checked.data
    removed = web.delete(f'/api/play/accounts/{FALCO_ID}', headers=WINDOW)
    assert removed.status_code == 200 and [a['id'] for a in removed.get_json()['accounts']] == [FOX_ID]
    assert SECRET.encode() not in removed.data


def test_changing_accounts_is_the_windows_alone(web, play, slippi):
    _both(slippi)
    assert web.post('/api/play/accounts/active', json={'id': FOX_ID}).status_code == 403
    assert web.post('/api/play/accounts/check').status_code == 403
    assert web.delete(f'/api/play/accounts/{FOX_ID}').status_code == 403
    assert accounts.CHOSEN not in shelf.read_settings() and (play / 'accounts' / FOX_ID).is_dir()


def test_the_routes_say_why_a_switch_is_refused(web, play, slippi, monkeypatch):
    _both(slippi)
    assert web.post('/api/play/accounts/active', json={'id': 'f' * 24}, headers=WINDOW).status_code == 404
    _running(monkeypatch)
    busy = web.post('/api/play/accounts/active', json={'id': FOX_ID}, headers=WINDOW)
    assert busy.status_code == 409 and busy.get_json()['error'] == 'Close the game to switch accounts.'
    assert web.get('/api/play/accounts').get_json()['busy'] is True


# --------------------------------------------------------------------------- the play key stays put

def _every_file(folder):
    return [p for p in Path(folder).rglob('*') if p.is_file()]


def test_the_play_key_is_only_ever_in_the_accounts_folder(play, slippi, ready, caplog, tmp_path):
    """Everything the feature does, then: no log line, no settings file and no file outside
    accounts/ (and the stand-in Launcher's own) holds a play key."""
    caplog.set_level(logging.DEBUG)
    _both(slippi)
    accounts.choose(FOX_ID)
    launch.plan(shelf.get('retail'))
    accounts.forget(FALCO_ID)
    accounts.listing(asked=True)
    slippi.hold(b'{"uid": "uidFoxFixture0001", "playKey": "' + SECRET.encode() + b'broken')   # unreadable file
    accounts.listing()
    assert SECRET not in caplog.text
    for record in caplog.records:
        assert SECRET not in str(record.args) and record.exc_info is None
    holders = [p for p in _every_file(tmp_path) if SECRET.encode() in p.read_bytes()]
    assert holders and all(
        p.parent.parent == play / 'accounts' or p == slippi.file for p in holders), holders
    assert all(p.name == 'user.json' for p in holders)   # no temporary file left behind either
    # Nor is a uid anywhere but inside those files: not in a folder name, not in settings.json.
    assert not [p for p in tmp_path.rglob('*') if FOX_UID in p.name or FALCO_UID in p.name]
    assert FOX_UID not in (play / 'settings.json').read_text(encoding='utf-8')


def test_no_report_or_logs_zip_can_carry_an_account_file(play, slippi, ready, monkeypatch, tmp_path):
    """The two bundles the app can send or save (the logs zip behind "Download logs" and the bug
    report, and a game's crash report), built with remembered accounts on disk and a chosen one in
    use: no member is an account file and none holds a play key."""
    from shared.diagnostics import bug_report
    _both(slippi)
    accounts.choose(FOX_ID)
    user_dir = _user_dir()
    assert user_dir == play / 'accounts' / FOX_ID

    # The accounts folder is not inside anything a bundle gathers from.
    logs = tmp_path / 'logs'
    logs.mkdir()
    (logs / 'mex_api.log').write_text('started\n', encoding='utf-8')
    monkeypatch.setattr(bug_report, 'LOGS_PATH', logs)
    root = accounts.accounts_root().resolve()
    for gathered in (logs, *(shelf.data_dir(e) for e in shelf.entries())):
        assert root not in gathered.resolve().parents and gathered.resolve() != root
        assert gathered.resolve() not in root.parents

    # The logs zip, also given the stand-in Slippi folder (it takes log files by suffix there).
    (slippi.dir.parent.parent / 'dolphin.log').write_text('dolphin started\n', encoding='utf-8')
    buffer, added, _slippi_added, _cut = bug_report._build_logs_zip(slippi_path=str(slippi.dir.parent.parent))
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        assert added == 1 and 'logs/mex_api.log' in archive.namelist()
        for name in archive.namelist():
            assert 'user.json' not in name and 'accounts' not in name.split('/')
            assert SECRET.encode() not in archive.read(name)

    # A crash report of a game that ran from the chosen account's folder.
    work = shelf.data_dir(shelf.get('retail'))

    def crash(job):
        work.mkdir(parents=True, exist_ok=True)
        (work / launch.CRASH_FILE).write_text('CRASH: exception C0000005\n', encoding='utf-8')
        (work / launch.LOG_FILE).write_text(f'user dir {user_dir}\nslippi: logged in as Fox Fixture (FOX#123)\n',
                                            encoding='utf-8')
        (work / launch.CONSOLE_FILE).write_text('dialogs: none in this run\n', encoding='utf-8')
        return {'outcome': 'crashed', 'exitCode': 0xC0000005, 'crashed': True, 'relaunched': 0,
                'detail': 'CRASH: exception C0000005', 'message': 'The game crashed.'}
    record = jobs.run_inline(launch.LAUNCH_KIND, crash, label='Play', params={'entryId': 'retail', 'target': 'mu'})
    bundle = crash_report.collect(record['id'])
    assert sorted(f['name'] for f in bundle['files']) == sorted(
        [launch.CRASH_FILE, launch.LOG_FILE, launch.CONSOLE_FILE])
    packed = crash_report.build_zip(bundle)
    assert SECRET.encode() not in packed
    with zipfile.ZipFile(io.BytesIO(packed)) as archive:
        for name in archive.namelist():
            assert 'user.json' not in name
            text = archive.read(name)
            assert SECRET.encode() not in text and b'FOX#123' not in text and b'Fox Fixture' not in text
