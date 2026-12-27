"""Play's "Send crash report" (play/crash_report.py and its two routes): what a report gathers
from the game's working folder and what it never does, the scrub (user-profile paths, the Slippi
name and connect codes, tokens), the size caps, the zip and the meta the report server gets, once
per crash, retry after a failure, and the window-only key on the send.

All sends use a stand-in transport or a loopback server. Requests to any other address fail."""
from tests.paths import BACKEND
import io
import json
import os
import sys
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

import requests  # noqa: E402

from core import jobs  # noqa: E402
from core.log_redaction import redact_report_note  # noqa: E402
from play import client, crash_report, launch, managed, report, shelf  # noqa: E402
from play.routes.play import play_bp  # noqa: E402
from shared.diagnostics import bug_report, report_preview  # noqa: E402
from shared.routes import setup  # noqa: E402
from tests.backend.test_play_shelf import stub_info  # noqa: E402

UI_KEY = 'window-only-key'
WINDOW = {'X-Nucleus-UI-Key': UI_KEY}
HOME = 'C:\\Users\\Jo Example'
_request = requests.Session.request

CRASH_LINE = 'CRASH: exception C0000005 at 00000000829C67E5 (melee_game.dll+0x1C67E5)'
CRASH_TEXT = (f'{CRASH_LINE}, version 1.0.6\n'
              'stack  0: melee_game.dll+0x1C67E5\n'
              'stack  1: melee_source.exe+0x3A74F\n')
LOG_TEXT = ('Melee Unlocked 1.0.6, melee_source.exe\n'
            f'sysgen: built GameSetup_gui.dat into {HOME}\\AppData\\Local\\SSBM Nucleus\\play\\data\\retail\\SysGenerated\n'
            'textures: no pack folder; create C:\\Users\\other.person\\Packs and drop a pack in it\n'
            'slippi: logged in as Jo The Great (JOEX#123)\n'
            'slippi: profile refreshed from server: Jo The Great (JOEX#123)\n'
            'netplay: connected to RIVAL#7\n'
            'slippi http: GET example.invalid/user?token=abcdef0123456789 -> 200\n'
            'stack  3: melee_game.dll+0x33492F\n')

# From the redacted log and console in report c24f369919fa (Ticket App 60), with intervening lines omitted.
REPORT_LOG_TAIL = (
    'authored: captured 793943 sampled 5199465 | capture fails: | sample fails: s3=19116 s11=248838 '
    's14=316185 s23=540740 s24=1327551 | envelope captured 40326 sampled 180298 | posed draws 1397658 '
    '(envelope 44481, skinned draws 48917)\n'
    '[frame 5160] authored coverage: posed draws 1400828 (envelope 46521), skinned draws 50957\n'
    '[game] [codes] community codes 000000\n'
)
ACCESS_VIOLATION_MESSAGE = 'The game stopped unexpectedly (access violation, code 0xC0000005)'


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to reach the network')
    for name in ('post', 'put', 'get', 'request'):
        monkeypatch.setattr(requests, name, refuse)
    monkeypatch.setattr(requests.Session, 'request', refuse)


@pytest.fixture
def play(tmp_path, monkeypatch):
    root = tmp_path / 'play'
    monkeypatch.setattr(shelf, 'play_root', lambda: root)
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setattr(jobs, '_jobs', {})
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    monkeypatch.setenv('NUCLEUS_APP_VERSION', '0.10.0')
    monkeypatch.setattr(crash_report, '_sent', {})
    monkeypatch.setattr(crash_report, '_slots', {})
    monkeypatch.setattr(crash_report, '_sending', set())
    monkeypatch.setattr(crash_report, '_signed_in', lambda: False)
    monkeypatch.setattr(client, 'status', lambda: {'set': True, 'source': 'managed', 'valid': True, 'version': '1.0.6'})
    monkeypatch.setattr(managed, 'status', lambda: {'installed': {
        'version': '1.0.6', 'folder': str(tmp_path / 'nucleus-client' / 'versions' / '1.0.6-0a1b2c3d'),
        'commit': '81447d35'}})
    stub_info(monkeypatch)
    return root


def _session(entry_id='retail', outcome='crashed', write=True, **result):
    """An ended play_launch job for `entry_id`, with the files a crash leaves in its data folder."""
    work = shelf.data_dir(shelf.get(entry_id))

    def run(job):
        if write:
            work.mkdir(parents=True, exist_ok=True)
            (work / 'melee_port_crash.txt').write_text(CRASH_TEXT, encoding='utf-8')
            (work / 'melee_port.log').write_text(LOG_TEXT, encoding='utf-8')
            (work / 'melee_port_console.txt').write_text('dialogs: none in this run\n', encoding='utf-8')
        return {'outcome': outcome, 'exitCode': 0xC0000005, 'crashed': outcome == 'crashed', 'relaunched': 0,
                'detail': CRASH_LINE, 'message': f'{ACCESS_VIOLATION_MESSAGE}: {CRASH_LINE}.',
                **result}
    record = jobs.run_inline(launch.LAUNCH_KIND, run, label='Play', params={'entryId': entry_id, 'target': 'mu'})
    return record['id'], work


class Transport:
    """The report server's stand-in: keeps what it was sent."""

    def __init__(self, create_error=None, upload_errors=()):
        self.metas, self.uploads = [], []
        self.create_error, self.upload_errors = create_error, list(upload_errors)

    def create(self, meta):
        if self.create_error:
            raise self.create_error
        self.metas.append(meta)
        return f'{len(self.metas):032x}'

    def upload(self, report_id, zip_bytes):
        if self.upload_errors:
            raise self.upload_errors.pop(0)
        self.uploads.append((report_id, zip_bytes))
        return {'notified': True}


def _names(zip_bytes):
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        return sorted(archive.namelist())


def _read(zip_bytes, name):
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        return archive.read(name).decode('utf-8')


# --------------------------------------------------------------------------- the scrub

def test_user_profile_paths_become_userprofile():
    out = crash_report.scrub(LOG_TEXT, HOME)
    assert '%USERPROFILE%\\AppData\\Local\\SSBM Nucleus\\play\\data\\retail\\SysGenerated' in out
    assert '%USERPROFILE%\\Packs' in out                     # another account's folder too
    assert 'Jo Example' not in out and 'Example' not in out and 'other.person' not in out
    assert 'C:\\Users' not in out


@pytest.mark.parametrize('text,want', [
    ('at C:/Users/Jo Example/x.log', 'at %USERPROFILE%/x.log'),
    ('"C:\\\\Users\\\\Jo Example\\\\x.log"', '"%USERPROFILE%\\\\x.log"'),
    ('at E:/Users/René Q. Example/folder"', 'at %USERPROFILE%/folder"'),
    (r'at F:\Users\Jo Example\folder', r'at %USERPROFILE%\folder'),
    ('c:\\users\\jo example\\x', '%USERPROFILE%\\x'),
    ('/home/Sam Example/.config/x', '%USERPROFILE%/.config/x'),
    ('/Users/Sam Example/Library/x', '%USERPROFILE%/Library/x'),
    ('E:\\Games\\Melee\\x.iso', 'E:\\Games\\Melee\\x.iso'),      # not a profile path: left alone
])
def test_the_profile_prefix_in_its_other_spellings(text, want):
    assert crash_report.scrub(text, HOME) == want


def test_the_slippi_name_and_connect_codes_are_masked():
    out = crash_report.scrub(LOG_TEXT, HOME)
    assert 'JOEX#123' not in out and 'RIVAL#7' not in out and 'Jo The Great' not in out
    assert 'slippi: logged in as <name> (<connect code>)' in out
    assert 'slippi: profile refreshed from server: <name> (<connect code>)' in out
    assert 'netplay: connected to <connect code>' in out


def test_tokens_are_blanked_and_the_stack_is_kept():
    out = crash_report.scrub(LOG_TEXT + CRASH_TEXT, HOME)
    assert 'abcdef0123456789' not in out and 'token=***' in out
    assert 'stack  0: melee_game.dll+0x1C67E5' in out
    assert 'CRASH: exception C0000005 at 00000000829C67E5 (melee_game.dll+0x1C67E5), version 1.0.6' in out


# --------------------------------------------------------------------------- what is gathered

def test_a_report_gathers_the_crash_file_the_log_and_the_facts(play):
    job_id, _work = _session(message=f'The game crashed while reading {HOME}\\play\\data.')
    bundle = crash_report.collect(job_id, home=HOME)
    assert [f['name'] for f in bundle['files']] == ['melee_port_crash.txt', 'melee_port.log',
                                                    'melee_port_console.txt']
    info = bundle['info']
    assert info['game'] == {'version': '1.0.6', 'build': '1.0.6-0a1b2c3d', 'commit': '81447d35', 'source': 'managed'}
    assert info['app_version'] == '0.10.0' and info['os']
    assert info['entry'] == {'id': 'retail', 'name': 'Nucleus Unlocked', 'builtin': True}
    assert info['exit_code'] == 0xC0000005
    assert info['crash_line'].startswith('CRASH: exception C0000005')
    assert 'Jo Example' not in json.dumps(info) and '%USERPROFILE%' in info['message']
    for item in bundle['files']:
        assert b'Jo Example' not in item['data'] and b'JOEX#123' not in item['data']


def test_only_the_three_named_files_ever_leave_the_folder(play):
    job_id, work = _session()
    (work / 'melee_port_crash.dmp').write_bytes(b'MDMP' + b'\0' * 100)
    (work / 'Replays').mkdir()
    (work / 'Replays' / 'Game.slp').write_bytes(b'replay')
    (work / 'User' / 'Slippi').mkdir(parents=True)
    (work / 'User' / 'Slippi' / 'user.json').write_text('{"playKey": "SECRET-PLAY-KEY"}', encoding='utf-8')
    (work / 'port-settings.ini').write_text('account=SECRET', encoding='utf-8')
    bundle = crash_report.collect(job_id, home=HOME)
    zip_bytes = crash_report.build_zip(bundle)
    assert _names(zip_bytes) == ['game/melee_port.log', 'game/melee_port_console.txt', 'game/melee_port_crash.txt',
                                 'report.json']
    assert b'SECRET' not in zip_bytes
    for name in _names(zip_bytes):
        assert 'SECRET' not in _read(zip_bytes, name)
    # The dump stays; the report only says there is one.
    assert bundle['info']['crash_dump'] == {'sent': False, 'size': 104}


def test_the_log_is_capped_to_its_last_lines(play, monkeypatch):
    monkeypatch.setattr(crash_report, 'LOG_TAIL_BYTES', 1000)
    job_id, work = _session()
    (work / 'melee_port.log').write_bytes(''.join(f'line {i:05d}\n' for i in range(2000)).encode())
    log = next(f for f in crash_report.collect(job_id, home=HOME)['files'] if f['name'] == 'melee_port.log')
    assert log['truncated'] is True and log['size'] <= 1000
    text = log['data'].decode()
    assert text.endswith('line 01999\n') and text.startswith('line ')      # whole lines, the newest ones


def test_a_crash_file_from_an_earlier_run_is_left_out(play):
    work = shelf.data_dir(shelf.get('retail'))
    work.mkdir(parents=True)
    stale = work / 'melee_port_crash.txt'
    stale.write_text('CRASH: an old one', encoding='utf-8')
    old = time.time() - 3600
    os.utime(stale, (old, old))
    job_id, _ = _session(write=False)
    (work / 'melee_port.log').write_text('the run that crashed without a crash file\n', encoding='utf-8')
    assert [f['name'] for f in crash_report.collect(job_id, home=HOME)['files']] == ['melee_port.log']


def test_only_a_crash_on_the_shelf_can_be_reported(play):
    with pytest.raises(crash_report.CrashReportError) as unknown:
        crash_report.collect('no-such-job')
    assert unknown.value.status == 404
    quit_id, _ = _session(outcome='quit')
    with pytest.raises(crash_report.CrashReportError) as fine:
        crash_report.collect(quit_id)
    assert fine.value.status == 409
    other = jobs.run_inline('some_other_kind', lambda job: {'outcome': 'crashed'}, params={'entryId': 'retail'})
    with pytest.raises(crash_report.CrashReportError):
        crash_report.collect(other['id'])


def test_a_crash_whose_game_ran_again_is_not_sent_with_the_newer_log(play):
    first, _ = _session()
    time.sleep(0.02)
    second, _ = _session()
    with pytest.raises(crash_report.CrashReportError) as stale:
        crash_report.collect(first)
    assert 'has run again' in str(stale.value)
    assert crash_report.collect(second, home=HOME)['files']


# --------------------------------------------------------------------------- sending

def test_a_send_files_one_report_the_server_accepts(play):
    job_id, _ = _session()
    transport = Transport()
    sent = crash_report.send(job_id, transport=transport)
    assert sent['id'] == f'{1:032x}' and sent['alreadySent'] is False and sent['notified'] is True
    (meta,), ((report_id, zip_bytes),) = transport.metas, transport.uploads
    # Exactly the fields the bug-report worker's cleanMeta reads, inside its limits.
    assert set(meta) == {'app_version', 'platform', 'description', 'contact', 'zip_size', 'electron',
                         'renderer_errors', 'truncated'}
    assert meta['app_version'] == '0.10.0' and meta['platform'] in ('windows', 'mac', 'linux')
    assert meta['zip_size'] == len(zip_bytes) and zip_bytes[:2] == b'PK'
    assert meta['description'] == ('Game crash: Nucleus Unlocked, Nucleus Unlocked 1.0.6 (1.0.6-0a1b2c3d). '
                                   f'{ACCESS_VIOLATION_MESSAGE}: {CRASH_LINE}.')
    assert 0 < len(meta['description']) <= 4000 and meta['contact'] == ''
    report = json.loads(_read(zip_bytes, 'report.json'))
    assert report['kind'] == 'game_crash' and report['game']['build'] == '1.0.6-0a1b2c3d'
    assert report['description'] == meta['description']
    assert 'JOEX#123' not in _read(zip_bytes, 'game/melee_port.log')


@pytest.mark.parametrize('fatal,crash_text,crash_line', [
    ('', None, None),
    ('FATAL: the stage file is missing\n', None, 'the stage file is missing'),
    ('FATAL: the stage file is missing\n', CRASH_TEXT, CRASH_LINE),
], ids=['statistics-only', 'fatal-in-log', 'crash-file'])
def test_the_crashed_card_and_report_use_the_same_reason(play, monkeypatch, fatal, crash_text, crash_line):
    monkeypatch.setattr(managed, 'status', lambda: {'installed': {
        'version': '0.1.1', 'folder': '0.1.1-b9bfe7b7'}})
    work = shelf.data_dir(shelf.get('retail'))
    work.mkdir(parents=True)
    # The session began a moment before the game wrote these. Not time.time() itself: Windows
    # stamps a file from a coarser clock, so a file written right after it can carry an earlier
    # time, and the session would rightly ignore it as an older run's log.
    started = time.time() - 1.0
    files = {launch.LOG_FILE: fatal + REPORT_LOG_TAIL, launch.CONSOLE_FILE: REPORT_LOG_TAIL}
    if crash_text:
        files[launch.CRASH_FILE] = crash_text
    for name, contents in files.items():
        (work / name).write_bytes(contents.encode('utf-8'))
    command = launch.LaunchCommand(args=['game.exe', '--log-file', str(work / launch.LOG_FILE)],
                                   cwd=work, console=work / launch.CONSOLE_FILE)

    def run(job):
        ended = {'exitCode': 0xC0000005, 'relaunched': 0, 'crashFile': launch.crash_file(work, started)}
        return launch.session_result(command, ended, entry_id='retail', since=started)

    record = jobs.run_inline(launch.LAUNCH_KIND, run, label='Play', params={'entryId': 'retail'})
    suffix = f': {crash_line}.' if crash_line else '. Its log has no error line.'
    message = ACCESS_VIOLATION_MESSAGE + suffix
    assert record['result']['detail'] == crash_line
    assert record['result']['message'] == message
    assert crash_report.preview(record['id'])['crashLine'] == crash_line

    transport = Transport()
    crash_report.send(record['id'], transport=transport)
    (_, zip_bytes), = transport.uploads
    report = json.loads(_read(zip_bytes, 'report.json'))
    assert report['crash_line'] == crash_line and report['message'] == message
    assert report['description'] == ('Game crash: Nucleus Unlocked, Nucleus Unlocked 0.1.1 (0.1.1-b9bfe7b7). '
                                     + message)
    assert transport.metas[0]['description'] == report['description']
    assert _names(zip_bytes) == sorted(['report.json', *(f'game/{name}' for name in files)])
    for name, contents in files.items():
        assert _read(zip_bytes, f'game/{name}') == contents


def test_a_crash_is_sent_once(play):
    job_id, _ = _session()
    transport = Transport()
    first = crash_report.send(job_id, transport=transport)
    again = crash_report.send(job_id, transport=transport)
    assert again == {'id': first['id'], 'alreadySent': True}
    assert len(transport.metas) == 1 and len(transport.uploads) == 1
    assert crash_report.preview(job_id) == {'sent': True, 'id': first['id']}
    # A new crash is a new report.
    time.sleep(0.02)
    newer, _ = _session()
    assert crash_report.preview(newer)['sent'] is False
    assert crash_report.send(newer, transport=transport)['alreadySent'] is False
    assert len(transport.uploads) == 2


def test_a_failed_upload_is_retried_into_the_same_report(play):
    job_id, _ = _session()
    transport = Transport(upload_errors=[requests.ConnectionError('down')])
    with pytest.raises(crash_report.CrashReportError) as failed:
        crash_report.send(job_id, transport=transport)
    assert 'Could not reach the report server' in str(failed.value)
    assert crash_report.sent_id(job_id) is None
    sent = crash_report.send(job_id, transport=transport)
    assert len(transport.metas) == 1                       # not filed twice
    assert transport.uploads[0][0] == sent['id']


@pytest.mark.parametrize('status,detail,says,code', [
    (426, {'latest': '0.10.1'}, 'Update SSBM Nucleus first (version 0.10.1 is out), then send it again.', 426),
    (429, {}, 'Too many reports right now. Try again in a minute.', 429),
    (500, {}, 'The report server refused the report (HTTP 500).', 502),
])
def test_what_the_server_refuses_is_said_in_words(play, status, detail, says, code):
    job_id, _ = _session()
    with pytest.raises(crash_report.CrashReportError) as refused:
        crash_report.send(job_id, transport=Transport(create_error=crash_report.Refused(status, detail)))
    assert str(refused.value) == says and refused.value.status == code
    assert crash_report.sent_id(job_id) is None            # and it can be tried again
    assert crash_report.send(job_id, transport=Transport())['alreadySent'] is False


def test_no_app_version_no_send(play, monkeypatch):
    monkeypatch.delenv('NUCLEUS_APP_VERSION')
    job_id, _ = _session()
    transport = Transport()
    with pytest.raises(crash_report.CrashReportError):
        crash_report.send(job_id, transport=transport)
    assert transport.metas == []
    assert crash_report.send(job_id, given_app_version='0.10.0', transport=transport)['id']


# --------------------------------------------------------------------------- the routes

@pytest.fixture
def web(play):
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    return app.test_client()


def test_the_preview_lists_what_would_be_sent_and_sends_nothing(web, monkeypatch):
    job_id, _ = _session()
    monkeypatch.setattr(crash_report, 'WorkerTransport', lambda: pytest.fail('the preview must not send'))
    data = web.get(f'/api/play/crash-report/{job_id}').get_json()
    assert data['success'] is True and data['sent'] is False
    assert [f['name'] for f in data['files']] == ['melee_port_crash.txt', 'melee_port.log', 'melee_port_console.txt']
    assert all(isinstance(f['size'], int) and 'data' not in f for f in data['files'])
    assert data['game']['version'] == '1.0.6' and data['appVersion'] == '0.10.0' and data['os']
    assert data['signedIn'] is False and 'replays' in data['notSent']
    assert web.get('/api/play/crash-report/nope').status_code == 404


def test_only_the_window_sends_a_crash_report(web, monkeypatch):
    job_id, _ = _session()
    transport = Transport()
    monkeypatch.setattr(crash_report, 'WorkerTransport', lambda: transport)
    url = f'/api/play/crash-report/{job_id}'
    assert web.post(url, json={}).status_code == 403
    assert web.post(url, json={}, headers={**WINDOW, 'X-Nucleus-Agent': 'mcp'}).status_code == 403
    assert transport.metas == []
    sent = web.post(url, json={}, headers=WINDOW).get_json()
    assert sent['success'] is True and sent['id'] == transport.uploads[0][0]
    assert web.get(url).get_json()['sent'] is True


def test_a_refused_send_answers_its_status_and_the_card_can_retry(web, monkeypatch):
    job_id, _ = _session()
    monkeypatch.setattr(crash_report, 'WorkerTransport',
                        lambda: Transport(create_error=crash_report.Refused(429, {})))
    answer = web.post(f'/api/play/crash-report/{job_id}', json={}, headers=WINDOW)
    assert answer.status_code == 429
    assert answer.get_json() == {'success': False, 'error': 'Too many reports right now. Try again in a minute.',
                                 'code': 'rate_limited'}
    assert web.get(f'/api/play/crash-report/{job_id}').get_json()['sent'] is False


@pytest.fixture
def report_server(monkeypatch):
    calls = []
    report_id = 'a' * 32

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self, data):
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_POST(self):
            assert self.path == '/bugreport'
            meta = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            calls.append((self.command, self.headers, meta))
            self.answer({'id': report_id})

        def do_PUT(self):
            assert self.path == f'/bugreport/{report_id}/zip'
            calls.append((self.command, self.headers, self.rfile.read(int(self.headers['Content-Length']))))
            self.answer({'ok': True, 'notified': True})

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker_url = f'http://127.0.0.1:{server.server_port}/bugreport'

        def loopback(session, method, url, **kwargs):
            assert url in (worker_url, f'{worker_url}/{report_id}/zip'), f'Unexpected request to {url}'
            session.trust_env = False
            return _request(session, method, url, allow_redirects=False, **kwargs)

        monkeypatch.setattr(requests.Session, 'request', loopback)
        monkeypatch.setattr(requests, 'post', requests.api.post)
        monkeypatch.setattr(requests, 'put', requests.api.put)
        monkeypatch.setattr(bug_report, '_BUGREPORT_URL', worker_url)
        monkeypatch.setattr(setup, '_BUGREPORT_URL', worker_url)
        for module in (bug_report, setup):
            monkeypatch.setattr(module, '_bugreport_auth_headers', lambda: {'Authorization': 'Bearer test'})
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        try:
            yield calls
        finally:
            server.shutdown()
            thread.join()


def test_the_real_transport_uses_the_bug_report_pipeline(play, report_server):
    job_id, _ = _session()
    sent = crash_report.send(job_id)
    assert sent['id'] == 'a' * 32 and sent['notified'] is True
    (post, post_headers, meta), (put, put_headers, zip_bytes) = report_server
    assert post == 'POST' and post_headers['Authorization'] == 'Bearer test'
    assert put == 'PUT' and put_headers['Content-Type'] == 'application/zip'
    assert len(zip_bytes) == meta['zip_size']


@pytest.fixture
def reports_web(play, monkeypatch):
    monkeypatch.setenv('NUCLEUS_PLAY', '1')
    logs = play.parent / 'logs'
    logs.mkdir()
    (logs / 'mex_api.log').write_text('App started\n', encoding='utf-8')
    monkeypatch.setattr(bug_report, 'LOGS_PATH', logs)
    scratch = play.parent / 'scratch'
    scratch.mkdir()
    monkeypatch.setattr(report_preview, 'SCRATCH_PATH', scratch)
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    app.register_blueprint(setup.setup_bp)
    yield app.test_client()
    for preview_id, snapshot in list(report_preview._previews.items()):
        report_preview.discard(snapshot.owner, preview_id)


def _watched_session(monkeypatch, entry_id='retail', *, write=True):
    """Use the real watcher handoff with a synthetic game that closes cleanly."""
    from types import SimpleNamespace
    work = shelf.data_dir(shelf.get(entry_id))
    command = launch.LaunchCommand(args=['melee_source.exe'], cwd=work, console=work / launch.CONSOLE_FILE)

    def watch(*args, **kwargs):
        if write:
            work.mkdir(parents=True, exist_ok=True)
            (work / launch.LOG_FILE).write_text(LOG_TEXT, encoding='utf-8')
            (work / launch.CONSOLE_FILE).write_text('Game closed\n', encoding='utf-8')
        return {'exitCode': 0, 'crashFile': None, 'stoppedWatching': False, 'relaunched': 0}

    monkeypatch.setattr(launch, 'watch', watch)
    monkeypatch.setattr(launch, 'remember_running', lambda *args: None)
    jobs.run_inline(launch.LAUNCH_KIND, lambda job: launch.follow_session(
        job, SimpleNamespace(pid=1), command, entry_id=entry_id, since=time.time()),
        params={'entryId': entry_id, 'target': shelf.TARGET_MU})
    return work


def _selection(web, entry_id=None):
    options = {'query_string': {'entryId': entry_id}} if entry_id else {}
    preview = web.get('/api/play/report', **options).get_json()
    assert preview['success'] is True
    return preview, {'entryId': entry_id}


def _preview(web, body):
    response = web.post('/api/mex/bugreport/preview', json=body, headers=WINDOW)
    assert response.status_code == 200, response.get_json()
    preview = response.get_json()
    return preview, {'previewId': preview['previewId']}


def _stored_zip(preview):
    return report_preview.SCRATCH_PATH / f"bug-report-preview-{preview['previewId']}.zip"


def test_note_redacts_profile_paths_with_spaces_without_removing_the_adjacent_name_or_code():
    note = r'Open C:\Users\Some Name\Saved Games\match log.txt and ask Jane (RIVAL#7).'
    assert redact_report_note(note) == 'Open <file path> and ask Jane (RIVAL#7).'


@pytest.mark.parametrize(('exit_code', 'outcome', 'crash_text', 'message'), [
    (None, 'crashed', 'Unhandled exception\n', 'The game crashed'),
    (139, 'crashed', None, 'The game crashed'),
    (None, 'fatal', None, 'The game stopped on an error'),
    (0, 'quit', None, 'Closed.'),
], ids=['crash-with-file', 'crash-without-file', 'client-error', 'closed'])
def test_last_game_report_zip_matches_the_dialog(reports_web, exit_code, outcome, crash_text, message):
    entry = shelf.get('retail')
    work = shelf.data_dir(entry)
    work.mkdir(parents=True)
    started = time.time() - 2
    if crash_text is not None:
        (work / launch.CRASH_FILE).write_text(crash_text, encoding='utf-8')
    launch.remember_session(work, {'started_at': started, 'ended_at': time.time(), 'target': shelf.TARGET_MU,
                                   'result': {'exitCode': exit_code, 'outcome': outcome}})

    preview, _ = _preview(reports_web, {'description': 'Game session', 'playReport': 'problem',
                                       'gameSession': {'entryId': entry['id']}})
    session = preview['gameSession']
    assert session['outcome'] == outcome and session['message'].startswith(message)
    with zipfile.ZipFile(_stored_zip(preview)) as archive:
        info = json.loads(archive.read('game/report.json'))
        assert (f'game/{launch.CRASH_FILE}' in archive.namelist()) is (crash_text is not None)
    assert (info['outcome'], info['message'], info['exit_code']) == (outcome, session['message'], exit_code)


def test_last_session_survives_restart_and_newer_card_is_default(reports_web, monkeypatch):
    first = _watched_session(monkeypatch)
    _watched_session(monkeypatch, 'vanilla', write=False)
    monkeypatch.setattr(jobs, '_jobs', {})
    monkeypatch.setattr(client, 'status', lambda: {'version': '2.0.0'})
    newest, _ = _selection(reports_web)
    assert newest['entry']['id'] == 'vanilla' and newest['state'] == 'session' and not newest['files']

    old_crash = first / launch.CRASH_FILE
    old_crash.write_text('a crash from an earlier run', encoding='utf-8')
    then = launch.last_session(first)['started_at'] - 0.5
    os.utime(old_crash, (then, then))
    preview, bundle = report.collect('retail')
    assert preview['game']['version'] == '1.0.6'
    assert [file['name'] for file in preview['files']] == [launch.LOG_FILE, launch.CONSOLE_FILE]
    assert bundle['info']['outcome'] == 'quit' and bundle['info']['exit_code'] == 0


def test_pre_update_log_without_a_record_is_ignored(reports_web):
    assert _selection(reports_web)[0]['state'] == 'none'
    assert _selection(reports_web, 'vanilla')[0]['state'] == 'never_played'
    work = shelf.data_dir(shelf.get('vanilla'))
    work.mkdir(parents=True)
    (work / launch.LOG_FILE).write_text('Earlier game session\n', encoding='utf-8')
    preview, bundle = report.collect('vanilla')
    assert preview['state'] == 'never_played' and bundle is None
    preview, _ = report.collect()
    assert preview['state'] == 'none'


def test_a_later_dolphin_session_does_not_use_older_unlocked_logs(reports_web, monkeypatch):
    work = _watched_session(monkeypatch)
    launch.remember_session(work, {'started_at': time.time(), 'target': shelf.TARGET_DOLPHIN})
    preview, bundle = report.collect()
    assert preview['entry']['id'] == 'retail' and preview['state'] == 'dolphin'
    assert preview['files'] == [] and bundle is None


@pytest.mark.parametrize('kind,attach,expected', [
    ('problem', True, 'bug'), ('idea', False, 'suggestion'), ('idea', True, 'suggestion'),
    (None, True, None), (None, False, None),
])
@pytest.mark.parametrize('dolphin', [False, True])
def test_preview_matches_the_uploaded_fields_and_files(reports_web, report_server, monkeypatch, tmp_path,
                                                      kind, attach, expected, dolphin):
    work = _watched_session(monkeypatch)
    (work / launch.CRASH_DUMP).write_bytes(b'UNLOCKED SECRET')
    (work / 'user.json').write_text('SECRET', encoding='utf-8')
    (work / 'game.iso').write_bytes(b'SECRET')
    (work / 'save.dat').write_bytes(b'SECRET')
    folder = tmp_path / 'dolphin'
    folder.mkdir()
    (folder / 'slippi.dmp').write_bytes(b'\x00Dolphin dump')
    (folder / 'slippi.log').write_text('Dolphin troubleshooting\n', encoding='utf-8')
    note = r'slippi: logged in as Jo The Great (RIVAL#7), token=abcdefghijkl at E:\Users\René Q. Example\secret file"'
    contact = r' token=keep-this RIVAL#7 C:\Users\Name\file '
    body = {'description': note, 'contact': contact, 'slippiPath': str(folder) if dolphin else '',
            'electron': {'platform': 'win32'}, 'renderer_errors': [{'message': 'Test renderer error'}]}
    if kind:
        body['playReport'] = kind
    if attach:
        _, body['gameSession'] = _selection(reports_web)
    preview, confirmed = _preview(reports_web, body)
    stored = _stored_zip(preview)
    original_bytes = stored.read_bytes()
    manifest = stored.with_suffix('.json')
    assert json.loads(manifest.read_bytes()) == {key: value for key, value in preview.items() if key != 'success'}
    assert report_server == []
    result = reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW)
    assert result.status_code == 200, result.get_json()
    (_, _, meta), (_, _, zip_bytes) = report_server
    assert zip_bytes == original_bytes
    assert not stored.exists()
    assert not manifest.exists()
    assert meta.get('kind') == expected
    assert meta['description'] == 'slippi: logged in as Jo The Great (RIVAL#7), token=*** at <file path>"'
    assert meta['contact'] == contact
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        assert {item.filename: item.file_size for item in archive.infolist()} == {
            item['name']: item['size'] for item in preview['files']
        }
    assert preview['fields'] == {**meta, 'description': True, 'contact': True,
                                 'electron': bool(meta['electron']), 'renderer_errors': len(meta['renderer_errors'])}
    info = json.loads(_read(zip_bytes, 'report.json'))
    assert info == {**{key: meta[key] for key in info if key != 'submitted'}, 'submitted': preview['submitted']}
    names = _names(zip_bytes)
    assert ('logs/mex_api.log' in names) is (kind is None)
    assert ('diagnostics.txt' in names) is (kind is None)
    assert ('slippi-dolphin/netplay/slippi.dmp' in names) is (dolphin and kind is None)
    assert ('the crash dump (.dmp)' in preview['notSent']) is not (dolphin and kind is None)
    if attach:
        assert set(name for name in names if name.startswith('game/')) == {
            f'game/{launch.LOG_FILE}', f'game/{launch.CONSOLE_FILE}', 'game/report.json',
        }
        log = _read(zip_bytes, f'game/{launch.LOG_FILE}')
        assert '%USERPROFILE%' in log and 'token=***' in log
        assert 'Jo The Great' not in log and 'RIVAL#7' not in log
        info = json.loads(_read(zip_bytes, 'game/report.json'))
        assert info['outcome'] == 'quit' and info['session_app_version'] == '0.10.0'
    elif kind == 'idea':
        assert names == ['report.json']
    else:
        assert not any(name.startswith('game/') for name in names)


@pytest.mark.parametrize('kind', ['problem', 'idea'])
def test_without_a_record_a_request_for_game_logs_sends_app_logs_only(reports_web, report_server, monkeypatch, kind):
    _watched_session(monkeypatch)
    work = shelf.data_dir(shelf.get('vanilla'))
    work.mkdir(parents=True)
    (work / launch.LOG_FILE).write_text('Unrecorded log from an earlier app version', encoding='utf-8')
    (bug_report.LOGS_PATH / 'mex_api.log').write_text(LOG_TEXT, encoding='utf-8')
    (bug_report.LOGS_PATH / 'crash.dmp').write_bytes(b'private')
    (bug_report.LOGS_PATH / 'settings.ini').write_text('private', encoding='utf-8')
    preview, selection = _selection(reports_web, 'vanilla')
    assert preview['state'] == 'never_played' and preview['entry']['id'] == 'vanilla'
    body = {'playReport': kind, 'description': 'It does not start', 'gameSession': selection}
    manifest, confirmed = _preview(reports_web, body)
    assert manifest['gameSession']['state'] == 'never_played'
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 200
    zip_bytes = report_server[1][2]
    assert _names(zip_bytes) == ['diagnostics.txt', 'logs/mex_api.log', 'report.json']
    assert 'Jo The Great' not in _read(zip_bytes, 'logs/mex_api.log')


def test_without_a_record_only_the_newest_part_of_nucleus_log_is_sent(reports_web, report_server, monkeypatch):
    _watched_session(monkeypatch)
    for name in ('viewer_2026-11-24.log', 'build_20261123.log', 'csp_generation.log'):
        (bug_report.LOGS_PATH / name).write_text('other tool log\n', encoding='utf-8')
    older = bug_report.LOGS_PATH / 'mex_api_20261124.log'
    older.write_text('yesterday\n', encoding='utf-8')
    stamp = time.time()
    os.utime(older, (stamp - 60, stamp - 60))
    newest = bug_report.LOGS_PATH / 'mex_api.log'
    newest.write_text('old line\n' * 100 + 'Play could not start the game\n', encoding='utf-8')
    monkeypatch.setattr(setup, 'GAME_REPORT_APP_LOG_TAIL', 200)
    _, selection = _selection(reports_web, 'vanilla')
    body = {'playReport': 'problem', 'description': 'It does not start', 'gameSession': selection}
    manifest, confirmed = _preview(reports_web, body)
    assert [item['name'] for item in manifest['files'] if item['name'].startswith('logs/')] == ['logs/mex_api.log']
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 200
    sent = _read(report_server[1][2], 'logs/mex_api.log')
    assert sent.startswith('...[older lines left out]\nold line\n') and sent.endswith('Play could not start the game\n')
    assert len(sent.encode()) <= 200


def test_a_preview_is_owned_by_its_window(reports_web, report_server, monkeypatch):
    work = _watched_session(monkeypatch)
    _, selection = _selection(reports_web)
    body = {'playReport': 'problem', 'description': 'Note', 'gameSession': selection}
    preview, confirmed = _preview(reports_web, body)
    assert reports_web.post('/api/mex/bugreport', json=confirmed).status_code == 403
    assert reports_web.delete('/api/mex/bugreport/preview', json=confirmed).status_code == 403
    other = {'X-Nucleus-UI-Key': 'other-window'}
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', 'other-window')
    foreign = reports_web.post('/api/mex/bugreport', json=confirmed, headers=other)
    assert foreign.status_code == 409 and foreign.get_json()['code'] == 'report_preview_expired'
    assert reports_web.delete('/api/mex/bugreport/preview', json=confirmed, headers=other).status_code == 204
    assert _stored_zip(preview).is_file()
    assert report_server == []
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    log = work / launch.LOG_FILE
    log.write_text(LOG_TEXT.replace('Melee', 'Other'), encoding='utf-8')
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 200
    assert 'Melee Unlocked' in _read(report_server[1][2], f'game/{launch.LOG_FILE}')


def test_a_preview_keeps_its_budgeted_files_and_note(reports_web, report_server, monkeypatch, tmp_path):
    folder = tmp_path / 'dolphin'
    folder.mkdir()
    (folder / 'latest.dmp').write_bytes(b'x' * 40)
    (folder / 'large.dmp').write_bytes(b'y' * 60)
    old = bug_report.LOGS_PATH / 'mex_api.log'
    old.write_text('x' * 60, encoding='utf-8')
    new = bug_report.LOGS_PATH / 'new.log'
    new.write_text('x' * 30, encoding='utf-8')
    stamp = time.time()
    os.utime(old, (stamp - 1, stamp - 1))
    monkeypatch.setattr(setup, '_BUGREPORT_ZIP_BUDGET', 80)
    body = {'description': 'A settings report', 'slippiPath': str(folder)}
    manifest, confirmed = _preview(reports_web, body)
    assert manifest['fields']['truncated'] is True
    assert [item['name'] for item in manifest['files']] == [
        'logs/new.log', 'slippi-dolphin/netplay/latest.dmp', 'report.json', 'diagnostics.txt',
    ]
    new.write_text('y' * 30, encoding='utf-8')
    changed = {**confirmed, 'description': 'Changed note', 'slippiPath': ''}
    assert reports_web.post('/api/mex/bugreport', json=changed, headers=WINDOW).status_code == 200
    assert report_server[0][2]['description'] == body['description']
    assert _read(report_server[1][2], 'logs/new.log') == 'x' * 30
    assert 'slippi-dolphin/netplay/latest.dmp' in _names(report_server[1][2])


@pytest.mark.parametrize('include_dolphin', [True, False])
def test_settings_report_sends_the_original_logs_and_diagnostics(
        reports_web, report_server, monkeypatch, tmp_path, include_dolphin):
    _watched_session(monkeypatch)
    folder = tmp_path / 'dolphin'
    folder.mkdir()
    (folder / 'Dolphin.dmp').write_bytes(b'Dolphin dump')
    (folder / 'Dolphin.log').write_text('Dolphin log\n', encoding='utf-8')
    body = {'description': ' The app closed ', 'contact': ' player@example.invalid ',
            'slippiPath': str(folder) if include_dolphin else '', 'app_version': '0.10.1',
            'electron': {'platform': 'win32'}, 'renderer_errors': [{'message': 'Renderer stopped'}]}
    result = reports_web.post('/api/mex/bugreport', json=body)
    assert result.status_code == 200, result.get_json()
    (_, _, meta), (_, _, zip_bytes) = report_server
    names = ['diagnostics.txt', 'electron-diagnostics.json', 'logs/mex_api.log', 'renderer-errors.json', 'report.json']
    if include_dolphin:
        names.extend(['slippi-dolphin/netplay/Dolphin.dmp', 'slippi-dolphin/netplay/Dolphin.log'])
    assert _names(zip_bytes) == names
    assert _read(zip_bytes, 'logs/mex_api.log') == 'App started\n'
    assert json.loads(_read(zip_bytes, 'electron-diagnostics.json')) == body['electron']
    assert json.loads(_read(zip_bytes, 'renderer-errors.json')) == body['renderer_errors']
    report = json.loads(_read(zip_bytes, 'report.json'))
    assert report.pop('submitted')
    assert report == {'description': 'The app closed', 'contact': 'player@example.invalid',
                      'app_version': meta['app_version'], 'platform': meta['platform']}
    assert 'kind' not in meta


def test_settings_report_carries_the_startup_log_as_its_own_scrubbed_file(reports_web, report_server):
    log = 'Start 1: blocked\n[stderr] C:\\Users\\Denzel\\x.dll token=abc123\n'
    result = reports_web.post('/api/mex/bugreport', json={
        'description': 'It took ages to open', 'app_version': '0.11.1',
        'electron': {'backend': {'alive': True, 'startupLog': log}}})
    assert result.status_code == 200, result.get_json()
    (_, _, meta), (_, _, zip_bytes) = report_server
    sent = _read(zip_bytes, 'backend-startup.log')
    assert 'Start 1: blocked' in sent and 'Denzel' not in sent and 'abc123' not in sent
    assert json.loads(_read(zip_bytes, 'electron-diagnostics.json')) == {'backend': {'alive': True}}
    assert meta['electron'] == {'backend': {'alive': True}}


def test_a_games_project_location_is_masked_in_every_part_of_a_settings_report(reports_web, report_server, tmp_path):
    entry_id, _ = shelf.reserve()
    folder = tmp_path / 'Büro & Co' / 'My build'
    shelf.add({'id': entry_id, 'name': 'Game', 'projectKey': entry_id, 'projectPath': str(folder / 'project.mexproj')})
    line = f'Running MexCLI command: mexcli.exe info {folder}\\project.mexproj'
    tool_output = json.dumps({'projectPath': str(folder)}).replace('&', '\\u0026')
    result = reports_web.post('/api/mex/bugreport', json={
        'description': 'It broke', 'app_version': '0.11.1', 'renderer_errors': [{'message': f'Failed: {folder}'}],
        'electron': {'backend': {'alive': True, 'output': [line], 'startupLog': tool_output}}})
    assert result.status_code == 200, result.get_json()
    (_, _, meta), (_, _, zip_bytes) = report_server
    assert meta['electron']['backend'] == {
        'alive': True, 'output': ['Running MexCLI command: mexcli.exe info <project folder>\\project.mexproj']}
    assert meta['renderer_errors'] == [{'message': 'Failed: <project folder>'}]
    for name in ('electron-diagnostics.json', 'renderer-errors.json', 'backend-startup.log'):
        assert 'My build' not in _read(zip_bytes, name)


def test_missing_card_refuses_to_build_a_preview(reports_web, report_server, monkeypatch):
    body = {'playReport': 'problem', 'description': 'Note', 'gameSession': {'entryId': 'retail'}}

    def removed(_):
        raise shelf.ShelfError('That game is not on the shelf.', 404)

    monkeypatch.setattr(shelf, 'get', removed)
    stale = reports_web.post('/api/mex/bugreport/preview', json=body, headers=WINDOW)
    assert stale.status_code == 404 and stale.get_json()['code'] == 'game_card_missing'
    assert report_server == []


def test_preview_traffic_can_grow_the_log_past_budget_without_affecting_send(reports_web, report_server, monkeypatch):
    log = bug_report.LOGS_PATH / 'mex_api.log'
    budget = log.stat().st_size
    monkeypatch.setattr(setup, '_BUGREPORT_ZIP_BUDGET', budget)
    preview, confirmed = _preview(reports_web, {'description': 'A report'})
    stored = _stored_zip(preview)
    original_bytes = stored.read_bytes()
    with log.open('a', encoding='utf-8') as stream:
        for method, path in (('POST', '/api/mex/bugreport/preview'), ('OPTIONS', '/api/mex/bugreport')):
            stream.write(f'2026-11-28 18:47:05,602 - werkzeug - INFO - local "{method} {path} HTTP/1.1" 200 -\n')
    assert log.stat().st_size > budget
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 200
    assert not stored.exists()
    assert report_server[1][2] == original_bytes
    assert _read(report_server[1][2], 'logs/mex_api.log') == 'App started\n'
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 409
    assert len(report_server) == 2


def test_close_discards_the_stored_zip(reports_web, report_server):
    preview, confirmed = _preview(reports_web, {'description': 'A report'})
    stored = _stored_zip(preview)
    assert stored.is_file()
    assert reports_web.delete('/api/mex/bugreport/preview', json=confirmed, headers=WINDOW).status_code == 204
    assert not stored.exists()
    assert not stored.with_suffix('.json').exists()
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 409
    assert report_server == []


def test_upload_failure_still_cleans_up_the_preview(reports_web, monkeypatch):
    def offline(*args, **kwargs):
        raise requests.ConnectionError('Synthetic offline worker')

    monkeypatch.setattr(setup, '_bugreport_auth_headers', lambda: {})
    monkeypatch.setattr(requests, 'post', offline)
    preview, confirmed = _preview(reports_web, {'description': 'A report'})
    assert reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW).status_code == 502
    assert not _stored_zip(preview).exists()


def test_send_refuses_and_deletes_a_preview_at_15_minutes(reports_web, report_server, monkeypatch):
    now = 1000
    monkeypatch.setattr(report_preview, 'monotonic', lambda: now)
    preview, confirmed = _preview(reports_web, {'description': 'A report'})
    assert _stored_zip(preview).is_file()
    now += 15 * 60
    expired = reports_web.post('/api/mex/bugreport', json=confirmed, headers=WINDOW)
    assert expired.status_code == 409 and expired.get_json()['code'] == 'report_preview_expired'
    assert not _stored_zip(preview).exists()
    assert report_server == []


def test_expiry_deletes_the_zip_without_another_request(reports_web, monkeypatch):
    deleted = Event()
    delete_files = report_preview._delete_files

    def record_deletion(path):
        delete_files(path)
        deleted.set()

    monkeypatch.setattr(report_preview, '_delete_files', record_deletion)
    monkeypatch.setattr(report_preview, 'PREVIEW_TTL', 0.1)
    preview, _ = _preview(reports_web, {'description': 'A report'})
    assert deleted.wait(2)
    assert not _stored_zip(preview).exists()
    assert not _stored_zip(preview).with_suffix('.json').exists()


def test_startup_sweep_removes_previews_left_by_an_earlier_run(reports_web):
    leftover = _stored_zip({'previewId': 'leftover'})
    leftover.write_bytes(b'a preview from an earlier run')
    manifest = leftover.with_name('bug-report-preview-orphan.json')
    manifest.write_text('{}', encoding='utf-8')
    unrelated = leftover.with_name('another.zip')
    unrelated.write_bytes(b'unrelated scratch file')
    report_preview.sweep()
    assert not leftover.exists()
    assert not manifest.exists()
    assert unrelated.read_bytes() == b'unrelated scratch file'


def test_an_unwatched_process_must_be_gone_before_its_session_is_attachable(reports_web, monkeypatch):
    from types import SimpleNamespace
    import psutil

    work = shelf.data_dir(shelf.get('retail'))
    work.mkdir(parents=True)
    started = time.time() - 1
    identity = {'pid': 4321, 'created': started, 'exe': str(work.parent / 'game.exe')}
    launch.remember_session(work, {'started_at': started, 'target': shelf.TARGET_MU, 'process': identity})
    (work / launch.CRASH_FILE).write_text('FATAL: results scene failed to load\n', encoding='utf-8')
    process = SimpleNamespace(create_time=lambda: started, exe=lambda: identity['exe'], is_running=lambda: True)

    def lookup(pid):
        assert pid == identity['pid']
        return process

    monkeypatch.setattr(psutil, 'Process', lookup)
    preview, bundle = report.collect('retail')
    assert preview['state'] == 'running' and bundle is None
    # A replacement process that picked up this PID is not this game.
    process.create_time = lambda: started + 1
    preview, bundle = report.collect('retail')
    assert preview['state'] == 'session' and bundle['info']['exit_code'] is None
    assert bundle['info']['outcome'] == 'fatal'
    assert bundle['info']['crash_line'] == 'results scene failed to load'
    assert 'results scene failed to load' in bundle['info']['message']
    process.create_time = lambda: started
    process.exe = lambda: str(work.parent / 'other.exe')
    assert report.collect('retail')[0]['state'] == 'session'


def test_exit_detail_and_report_reject_linked_files_and_tampered_session_text(reports_web, tmp_path):
    work = shelf.data_dir(shelf.get('retail'))
    work.mkdir(parents=True)
    started = time.time() - 1
    outside = tmp_path / 'outside.log'
    outside.write_text('fatal: OUTSIDE_SENTINEL\n', encoding='utf-8')
    crash = work / launch.CRASH_FILE
    log = work / launch.LOG_FILE
    os.link(outside, crash)
    os.link(outside, log)
    command = launch.LaunchCommand(args=['game.exe', '--log-file', str(outside)], cwd=work, console=log)
    result = launch.session_result(command, {'exitCode': 70, 'relaunched': 0, 'crashFile': crash}, entry_id='retail')
    assert result['detail'] is None and 'OUTSIDE_SENTINEL' not in result['message']

    shelf.write_json(work / launch.LAST_SESSION_FILE, {
        'started_at': started, 'ended_at': time.time(), 'target': shelf.TARGET_MU,
        'game': {'version': {'x': 'UNEXPECTED'}, 'source': 'UNEXPECTED', 'build': '1' * 128,
                 'commit': '81447d35', 'extra': 'UNEXPECTED'},
        'app_version': r'C:\Users\Somebody\UNEXPECTED',
        'result': {'outcome': 'UNEXPECTED', 'exitCode': True, 'relaunched': 1 << 40,
                   'detail': 'UNEXPECTED', 'message': 'UNEXPECTED'},
        'extra': 'UNEXPECTED',
    })
    preview, bundle = report.collect('retail')
    assert preview['files'] == [] and bundle['info']['crash_line'] is None
    assert 'UNEXPECTED' not in json.dumps(bundle['info'])
    assert 'OUTSIDE_SENTINEL' not in json.dumps(bundle['info'])
    assert bundle['info']['game'] == {'version': None, 'source': None, 'build': None, 'commit': '81447d35'}
