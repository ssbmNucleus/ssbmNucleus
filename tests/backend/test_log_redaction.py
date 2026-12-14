"""Secret query-string values never reach the backend's log (core/log_redaction.py ``SecretQueryFilter``).

0.9.0 smoke test (2026-11-19): every request line werkzeug wrote to mex_api_<date>.log carried the session token
(``?preview=1&_nucleus_token=...``, which media URLs hold), and the same lines went to stdout, which Electron echoes.
"""
import io
import logging
import re
import zipfile
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

import pytest

from tests.paths import BACKEND

from core.log_redaction import SecretQueryFilter, redact_log_text, redact_query_secrets, redact_report_note
from shared.diagnostics import bug_report

LINE = ('127.0.0.1 - - [19/Nov/2026 15:23:18] "GET /api/assistant/files/45e43432?preview=1&_nucleus_token='
        'Zk3-9_qPw HTTP/1.1" 200 -')


@pytest.mark.parametrize('prefix,separator', [
    (r'F:\Users', '\\'), ('z:/users', '/'), ('/home', '/'), ('/Users', '/'),
])
def test_profile_paths_scrub_the_whole_username_and_handle_a_trailing_quote(prefix, separator):
    home = f'{prefix}{separator}Élodie Q. Example'
    path = f'{home}{separator}Private Folder'
    assert redact_report_note(f'Open {path}"') == 'Open <file path>"'
    assert redact_report_note(f'Open {path}{separator}"') == 'Open <file path>"'
    assert redact_report_note(f'Open {path}') == 'Open <file path>'
    assert redact_report_note(f'Open {home}"') == 'Open <file path>"'
    assert redact_log_text(f'Open {path}"') == f'Open {prefix}{separator}<user>{separator}Private Folder"'
    assert redact_log_text(f'Open {home}"') == f'Open {prefix}{separator}<user>"'


def test_current_home_is_matched_literally_and_case_insensitively(monkeypatch):
    monkeypatch.setattr(Path, 'home', lambda: PureWindowsPath(r'R:\Custom Homes\Élodie + Co.'))
    path = 'r:/custom homes/ÉLODIE + CO./My Private Folder'
    assert redact_report_note(f'Open {path}"') == 'Open <file path>"'
    assert redact_log_text(f'Open {path}"') == 'Open ~/My Private Folder"'
    assert redact_report_note('Open r:/custom homes/ÉLODIE + CO. and ask Jane.') == (
        'Open <file path> and ask Jane.')
    assert redact_log_text('Different r:/custom homes/ÉLODIE + CO.x/private') == (
        'Different r:/custom homes/ÉLODIE + CO.x/private')


def test_literal_home_does_not_leave_part_of_another_username(monkeypatch):
    monkeypatch.setattr(Path, 'home', lambda: PureWindowsPath(r'C:\Users\Jo'))
    assert redact_log_text(r'From C:\Users\Jo Example\file.log') == r'From C:\Users\<user>\file.log'
    assert redact_log_text(r'From c:\users\jo\file.log') == r'From ~\file.log'


def test_secret_query_values_are_blanked_and_the_rest_kept():
    assert redact_query_secrets(LINE) == ('127.0.0.1 - - [19/Nov/2026 15:23:18] "GET /api/assistant/files/45e43432'
                                          '?preview=1&_nucleus_token=*** HTTP/1.1" 200 -')
    for name in ('_nucleus_token', 'access_token', 'api_key', 'apikey', 'X-Amz-Signature', 'sig', 'client_secret',
                 'password', 'auth', 'jwt', 'code', 'credentials'):
        said = redact_query_secrets(f'GET /x?page=2&{name}=VALUE123&size=10 HTTP/1.1')
        assert said == f'GET /x?page=2&{name}=***&size=10 HTTP/1.1', name
    for kept in ('GET /x?preview=1&fighter=Marth HTTP/1.1', 'GET /x?skin_id=abc&offset=4', 'token=abc in prose'):
        assert redact_query_secrets(kept) == kept
    assert 'Zk3-9_qPw' not in redact_log_text(LINE), 'what leaves the machine is blanked the same way'


def test_the_filter_blanks_a_request_line_a_child_logger_writes_through_the_handler():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter('%(name)s - %(levelname)s - %(message)s'))
    handler.addFilter(SecretQueryFilter())
    parent, child = logging.getLogger('redaction-test'), logging.getLogger('redaction-test.werkzeug')
    parent.addHandler(handler)
    parent.setLevel(logging.INFO)
    try:
        # werkzeug's shape: the request line is one of the record's args
        child.info('%s - - [%s] "%s" %s -', '127.0.0.1', '19/Nov/2026 15:23:18',
                   'GET /api/assistant/files/45e43432?preview=1&_nucleus_token=Zk3-9_qPw HTTP/1.1', 200)
        child.info('no %s here', 'secret')
    finally:
        parent.removeHandler(handler)
    written = stream.getvalue()
    assert 'Zk3-9_qPw' not in written
    assert 'redaction-test.werkzeug - INFO - 127.0.0.1 - - [19/Nov/2026 15:23:18] "GET /api/assistant/files/45e43432' \
           '?preview=1&_nucleus_token=*** HTTP/1.1" 200 -' in written
    assert 'no secret here' in written


def test_app_puts_the_filter_on_both_of_its_log_handlers():
    source = (BACKEND / 'app.py').read_text(encoding='utf-8')
    assert re.search(r'for _handler in LOG_HANDLERS:\s+_handler\.addFilter\(SecretQueryFilter\(\)\)', source)
    assert re.search(r'basicConfig\(.*?handlers=LOG_HANDLERS\s*\)', source, re.S)


def test_lucky_stats_keys_are_redacted_in_live_logs_and_bug_report_zip(tmp_path, monkeypatch):
    key = 'l7_fake._~+/-fixture=='
    line = f'GET /api/nucleome/luckystats/players?q={quote(key, safe="")} HTTP/1.1'
    record = logging.LogRecord('werkzeug', logging.INFO, '', 1, '%s', (line,), None)
    assert SecretQueryFilter().filter(record)
    assert record.getMessage() == 'GET /api/nucleome/luckystats/players?q=l7_*** HTTP/1.1'
    assert redact_log_text(f'Copied {key}') == 'Copied l7_***'
    assert redact_report_note(f'Pasted {key}') == 'Pasted l7_***'

    (tmp_path / 'mex_api_test.log').write_text(f'Copied {key}\n{line}\n', encoding='utf-8')
    monkeypatch.setattr(bug_report, 'LOGS_PATH', tmp_path)
    bundle, added, _, _ = bug_report._build_logs_zip(budget_bytes=65536, submitted='2026-12-01T00:00:00Z')
    assert added == 1
    with zipfile.ZipFile(bundle) as archive:
        text = archive.read('logs/mex_api_test.log').decode('utf-8')
    assert text == f'Copied l7_***\n{record.getMessage()}\n'


def test_portrait_credentials_are_redacted_in_text_and_json():
    secret = 'a' * 64
    assert redact_log_text(f'X-Nucleus-Portrait-Token: {secret}') == 'X-Nucleus-Portrait-Token: ***'
    assert redact_log_text(f'{{"X-Nucleus-Portrait-Proof": "{secret}"}}') == '{"X-Nucleus-Portrait-Proof": "***"}'
    assert redact_log_text(f'NUCLEUS_PORTRAIT_TOKEN={secret}') == 'NUCLEUS_PORTRAIT_TOKEN=***'
