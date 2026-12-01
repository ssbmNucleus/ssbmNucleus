"""
Sending a game's crash to the developer, when the user asks (the card's "Send crash report").

A crash is one ended play_launch job whose outcome is 'crashed' (play/launch.py). For it this
module gathers, from the game's working folder (``shelf.data_dir``) and nowhere else:

  * ``melee_port_crash.txt``   the crash report the game wrote (when it is newer than the launch)
  * ``melee_port.log``         the game's log, its last LOG_TAIL_BYTES
  * ``melee_port_console.txt`` what the game printed, its last CONSOLE_TAIL_BYTES

and adds ``report.json``: the game's version and build (the installed client's state record), the
app's version, the OS, and how the session ended. Every text is scrubbed first (``scrub``): a
user-profile path prefix becomes ``%USERPROFILE%``, the Slippi name and connect codes the game logs
are masked, and core/log_redaction.py blanks anything token-shaped.

Never gathered: replays, the disc, the Slippi account files (``user.json``, play keys), settings
files, saves, and the crash dump (``melee_port_crash.dmp``: a copy of the game's memory, which
cannot be scrubbed; report.json only says that one exists).

The transport is the app's one report pipeline: the bug-report worker's two stages, with the URL,
bearer and platform channel of shared/diagnostics/bug_report.py (POST the meta for an id, PUT the
zip into it). The report is filed as a plain bug report whose description starts "Game crash", which
is what the worker accepts today. Nothing is sent unless ``send`` is called, and ``send`` is called
only by the window's own POST after the user confirmed what ``preview`` listed.

Which crashes were sent is kept in memory, like the play_launch jobs themselves.

Unlocked's problem and idea reports reuse ``collect_session`` to attach the last
session for a shelf card, including sessions that ended normally.
"""

import io
import json
import logging
import os
import platform
import re
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from core import jobs
from core.log_redaction import redact_home_paths, redact_log_text
from play import client, launch, managed, shelf
from shared.diagnostics.bug_report import GAME_REPORT_NOT_SENT as NOT_SENT

logger = logging.getLogger(__name__)

LOG_TAIL_BYTES = 2 * 1024 * 1024
CONSOLE_TAIL_BYTES = 256 * 1024
CRASH_TEXT_MAX_BYTES = 256 * 1024
DESCRIPTION_MAX = 1000              # well inside the worker's 4000
GAME_LOG_FILES = (launch.CRASH_FILE, launch.LOG_FILE, launch.CONSOLE_FILE)

PROFILE = '%USERPROFILE%'
CODE_MASK = '<connect code>'
NAME_MASK = '<name>'

# A Slippi connect code: ABCD#123.
_CODE_RE = re.compile(r'(?<![A-Za-z0-9#])[A-Z0-9]{2,8}#\d{1,4}(?![A-Za-z0-9])')
# The two lines the game logs its account on: "slippi: logged in as <name> (<code>)".
_ACCOUNT_LINE_RE = re.compile(r'^(\s*slippi: (?:logged in as|profile refreshed from server:)) .*$',
                              re.IGNORECASE | re.MULTILINE)


class CrashReportError(Exception):
    """Why a crash report cannot be shown or sent, in a sentence. `status` is the HTTP answer."""

    def __init__(self, message, status=400, **extra):
        super().__init__(message)
        self.status = status
        self.extra = extra


# --------------------------------------------------------------------------- scrubbing

def scrub(text: str, home=None) -> str:
    """Mask profile prefixes, logged Slippi names and codes, usernames and token-shaped values."""
    text = redact_home_paths(text, home, own=PROFILE, other=PROFILE)
    text = _ACCOUNT_LINE_RE.sub(lambda m: f'{m.group(1)} {NAME_MASK} ({CODE_MASK})', text)
    text = _CODE_RE.sub(CODE_MASK, text)
    return redact_log_text(text)


# --------------------------------------------------------------------------- which crash

def _crash_job(job_id):
    """The ended play_launch record `job_id` names, when it is a crash of a game on the shelf."""
    record = jobs.get(job_id) if isinstance(job_id, str) and job_id else None
    if not record or record.get('kind') != launch.LAUNCH_KIND:
        raise CrashReportError('That crash is not known any more. Its files are still in the game\'s data folder.', 404)
    result = record.get('result') if isinstance(record.get('result'), dict) else {}
    if record.get('status') != 'done' or result.get('outcome') != 'crashed':
        raise CrashReportError('That game did not crash.', 409)
    entry_id = (record.get('params') or {}).get('entryId')
    if not entry_id:
        raise CrashReportError('That crash has no game on the shelf.', 409)
    return record


def _superseded(record):
    """True when the same game has run again since `record` ended: its log is that run's now."""
    entry_id = record['params']['entryId']
    for other in jobs.list_jobs(kind=launch.LAUNCH_KIND):
        if other.get('id') == record['id'] or (other.get('params') or {}).get('entryId') != entry_id:
            continue
        if (other.get('created_at') or 0) > (record.get('created_at') or 0):
            return True
    return False


def _tail(path: Path, limit: int):
    """(bytes, truncated) of the last `limit` bytes of a file, cut at a line start; (None, False)
    when it cannot be read or is empty."""
    try:
        with open(path, 'rb') as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            if size <= 0:
                return None, False
            stream.seek(max(0, size - limit))
            data = stream.read(limit)
    except OSError:
        return None, False
    truncated = size > limit
    if truncated:
        cut = data.find(b'\n')
        if 0 <= cut < len(data) - 1:
            data = data[cut + 1:]
    return data, truncated


def game_facts() -> dict:
    """The game client as it is installed now: {version, build, commit, source}. `build` is the
    installed client's own folder name (<version>-<8 hex>, play/managed.py)."""
    facts = {'version': None, 'build': None, 'commit': None, 'source': None}
    try:
        status = client.status()
        facts['source'] = status.get('source')
        facts['version'] = status.get('version')
        if status.get('source') == 'managed':
            installed = managed.status().get('installed') or {}
            facts['version'] = installed.get('version') or facts['version']
            facts['commit'] = installed.get('commit')
            if installed.get('folder'):
                facts['build'] = Path(installed['folder']).name
    except Exception:  # noqa: BLE001 - the report goes without what could not be read
        logger.debug('Play: the client facts could not be read for a crash report', exc_info=True)
    return facts


def app_version(given=None):
    """This SSBM Nucleus's version: what electron handed the backend, else what the window says."""
    value = os.environ.get('NUCLEUS_APP_VERSION') or (given.strip() if isinstance(given, str) else '')
    return value or None


def collect(job_id, *, given_app_version=None, home=None) -> dict:
    """Everything a report for the crash `job_id` would carry, scrubbed: {job, entry, files, info}.
    `files` is [{name, data (bytes), size, truncated}]; `info` is report.json's content.
    Raises CrashReportError."""
    record = _crash_job(job_id)
    if _superseded(record):
        raise CrashReportError('This game has run again since that crash, so its log is from the newer run.', 409)
    entry_id = record['params']['entryId']
    try:
        entry = shelf.get(entry_id)
    except shelf.ShelfError:
        raise CrashReportError('That game is not on the shelf any more.', 404)
    return {'job': record, **collect_session(entry, record, given_app_version=given_app_version, home=home)}


def collect_session(entry, record, *, given_app_version=None, home=None, last_session=False) -> dict:
    """Collect the same scrubbed files and facts for a crash or a recorded last game session."""
    work = launch.card_work(entry['id'])
    since = record.get('started_at') or record.get('created_at')
    result = record.get('result') or {}
    after = since if last_session else since - 1.0 if since is not None else None
    if last_session and work is not None:
        # Exit text from old records may have been read before the card was checked.
        # Rebuild it from confined, current-session files, using only typed facts from disk.
        command = launch.LaunchCommand(
            args=['', '--log-file', str(work / launch.LOG_FILE)], cwd=work, console=work / launch.CONSOLE_FILE)
        crash = None
        if result.get('outcome') in (None, 'crashed', 'fatal'):
            crash = next((path for name in (launch.CRASH_FILE, launch.CRASH_DUMP)
                          if (path := launch.card_file(work, work / name, since=since))), None)
        result = launch.session_result(command, {'exitCode': result.get('exitCode'),
                                                'relaunched': result.get('relaunched'), 'crashFile': crash,
                                                'outcome': result.get('outcome')},
                                       entry_id=entry['id'], since=since, for_report=True)

    files = []
    limits = (CRASH_TEXT_MAX_BYTES, LOG_TAIL_BYTES, CONSOLE_TAIL_BYTES)
    for name, limit in zip(GAME_LOG_FILES, limits, strict=True):
        path = launch.card_file(work, work / name if work else None,
                                since=after if name == launch.CRASH_FILE or last_session else None)
        if path is None:
            continue
        raw, truncated = _tail(path, limit)
        if raw is None:
            continue
        data = scrub(raw.decode('utf-8', 'replace'), home).encode('utf-8')
        files.append({'name': name, 'data': data, 'size': len(data), 'truncated': truncated})

    dump = launch.card_file(work, work / launch.CRASH_DUMP if work else None, since=after)
    dump_size = None
    if dump is not None:
        try:
            dump_size = dump.stat().st_size
        except OSError:
            dump_size = None

    game = record.get('game') if last_session else game_facts()
    if last_session and game:
        game = {key: scrub(value, home) if value is not None else None for key, value in game.items()}
    info = {
        'kind': 'game_session' if last_session else 'game_crash',
        'entry': {'id': entry['id'], 'name': scrub(str(entry.get('name') or ''), home),
                  'builtin': bool(entry.get('builtin'))},
        'game': game,
        'app_version': app_version(given_app_version),
        'os': platform.platform(),
        'exit_code': result.get('exitCode'),
        'crash_line': scrub(str(result.get('detail') or ''), home) or None,
        'message': scrub(str(result.get('message') or ''), home),
        'relaunched': result.get('relaunched'),
        'ended': datetime.fromtimestamp(record['ended_at']).isoformat(timespec='seconds')
        if record.get('ended_at') else None,
        'files': [{'name': f['name'], 'size': f['size'], 'truncated': f['truncated']} for f in files],
        'crash_dump': {'sent': False, 'size': dump_size} if dump_size is not None else None,
        'redaction': 'user-profile paths replaced with %USERPROFILE%; Slippi name and connect codes masked; '
                     'token-shaped values blanked',
    }
    if last_session:
        info.update(outcome=result.get('outcome'),
                    session_app_version=scrub(record.get('app_version') or '', home) or None)
    return {'entry': entry, 'files': files, 'info': info}


def description(info) -> str:
    """Use the card's crash message in the report and the developer's notification."""
    game = info.get('game') or {}
    version = ' '.join(part for part in (game.get('version'), f"({game['build']})" if game.get('build') else None)
                       if part)
    text = f"Game crash: {info['entry']['name'] or info['entry']['id']}"
    if version:
        text += f', Nucleus Unlocked {version}'
    text += f". {info['message']}"
    return text[:DESCRIPTION_MAX]


def build_zip(bundle) -> bytes:
    """The report zip: report.json and the scrubbed files under game/."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as archive:
        report = {**bundle['info'], 'description': description(bundle['info']),
                  'submitted': datetime.now().isoformat(timespec='seconds')}
        archive.writestr('report.json', json.dumps(report, indent=2))
        for item in bundle['files']:
            archive.writestr(f"game/{item['name']}", item['data'])
    return buf.getvalue()


# --------------------------------------------------------------------------- what the card reads

_lock = threading.Lock()
_sent = {}          # job id -> the report id it was filed under
_sending = set()    # job ids being sent now
_slots = {}         # job id -> (report id, zip bytes): created, upload not acknowledged yet


def sent_id(job_id):
    with _lock:
        return _sent.get(job_id)


def _signed_in() -> bool:
    from shared.diagnostics import bug_report
    return bool(bug_report._bugreport_auth_headers())


def preview(job_id, *, given_app_version=None) -> dict:
    """What the confirmation lists for the crash `job_id`, and whether it was sent already. Reads
    files; sends nothing."""
    already = sent_id(job_id)
    if already:
        return {'sent': True, 'id': already}
    bundle = collect(job_id, given_app_version=given_app_version)
    info = bundle['info']
    return {
        'sent': False, 'id': None,
        'files': info['files'],
        'game': info['game'],
        'appVersion': info['app_version'],
        'os': info['os'],
        'crashLine': info['crash_line'],
        'signedIn': _signed_in(),
        'notSent': list(NOT_SENT),
        'logLimitBytes': LOG_TAIL_BYTES,
    }


# --------------------------------------------------------------------------- sending

class Refused(Exception):
    """The report server answered no. `status` is its HTTP status, `detail` its JSON answer."""

    def __init__(self, status, detail=None):
        super().__init__(f'report server refused (HTTP {status})')
        self.status = status
        self.detail = detail if isinstance(detail, dict) else {}


class WorkerTransport:
    """The bug-report worker's two stages, with shared/diagnostics/bug_report.py's URL and bearer."""

    def create(self, meta) -> str:
        import requests
        from shared.diagnostics import bug_report
        response = requests.post(bug_report._BUGREPORT_URL, json=meta,
                                 headers=bug_report._bugreport_auth_headers(), timeout=15)
        if not response.ok:
            raise Refused(response.status_code, _json(response))
        return (_json(response) or {}).get('id')

    def upload(self, report_id, zip_bytes) -> dict:
        import requests
        from shared.diagnostics import bug_report
        response = requests.put(f'{bug_report._BUGREPORT_URL}/{report_id}/zip', data=zip_bytes,
                                headers={'Content-Type': 'application/zip'}, timeout=120)
        if not response.ok:
            raise Refused(response.status_code, _json(response))
        return {'notified': bool((_json(response) or {}).get('notified'))}


def _json(response):
    try:
        return response.json() or {}
    except ValueError:
        return {}


def _refusal(refused: Refused) -> CrashReportError:
    detail = refused.detail
    if refused.status == 426:
        latest = detail.get('latest')
        return CrashReportError(
            f"Update SSBM Nucleus first{f' (version {latest} is out)' if latest else ''}, then send it again.",
            426, code='update_required', latest=latest)
    if refused.status == 429:
        return CrashReportError('Too many reports right now. Try again in a minute.', 429, code='rate_limited')
    return CrashReportError(f'The report server refused the report (HTTP {refused.status}).', 502)


def send(job_id, *, given_app_version=None, transport=None) -> dict:
    """Send the crash `job_id` to the developer: {id, size, files, notified}. Once per crash: a
    second call answers the first one's id without sending. Raises CrashReportError; a failed send
    can be tried again (an id the server already gave is used again, so a retry never files twice)."""
    from core.config import bugreport_channel
    import requests
    transport = transport or WorkerTransport()
    with _lock:
        if job_id in _sent:
            return {'id': _sent[job_id], 'alreadySent': True}
        if job_id in _sending:
            raise CrashReportError('This crash report is being sent.', 409)
        _sending.add(job_id)
    try:
        slot = _slots.get(job_id)
        if slot is None:
            bundle = collect(job_id, given_app_version=given_app_version)
            info = bundle['info']
            if not info['app_version']:
                raise CrashReportError('This SSBM Nucleus does not know its own version, so the report server '
                                       'would not take the report.')
            zip_bytes = build_zip(bundle)
            meta = {
                'app_version': info['app_version'],
                'platform': bugreport_channel(),
                'description': description(info),
                'contact': '',
                'zip_size': len(zip_bytes),
                'electron': None,
                'renderer_errors': [],
                'truncated': any(f['truncated'] for f in info['files']),
            }
            report_id = transport.create(meta)
            if not report_id:
                raise CrashReportError('The report server returned no id.', 502)
            slot = _slots[job_id] = (report_id, zip_bytes)
        report_id, zip_bytes = slot
        try:
            answer = transport.upload(report_id, zip_bytes)
        except Refused as refused:
            if refused.status in (400, 404, 410):       # the slot is gone or does not fit: start over next time
                _slots.pop(job_id, None)
            raise
        _slots.pop(job_id, None)
        with _lock:
            _sent[job_id] = report_id
        logger.info('Play: crash report %s sent for job %s (%d bytes)', report_id, job_id, len(zip_bytes))
        return {'id': report_id, 'size': len(zip_bytes), 'notified': bool((answer or {}).get('notified')),
                'alreadySent': False}
    except Refused as refused:
        logger.warning('Play: the crash report was refused (HTTP %s)', refused.status)
        raise _refusal(refused)
    except requests.RequestException as e:
        logger.warning('Play: the crash report could not be sent: %s', type(e).__name__)
        raise CrashReportError('Could not reach the report server. Check your connection and try again.', 502)
    finally:
        with _lock:
            _sending.discard(job_id)
