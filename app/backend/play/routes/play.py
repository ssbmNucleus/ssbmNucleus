"""
Play routes (the engines are play/shelf.py, play/client.py, play/launch.py).

GET    /api/play/shelf                 the shelf: every entry, plus what Play needs to know to start one
GET    /api/play/client/managed        the Nucleus client Play installs itself (play/managed.py status): not
                                       installed, installing (progress), installed (version), update
                                       available, failed (reason). Reads no network
POST   /api/play/client/managed/check  {force}: read the signed client feed now (at most every 30 minutes
                                       unless force) and answer the status
POST   /api/play/client/managed/install  install the newest Nucleus (a play_client_install job)
POST   /api/play/client/managed/update   update the installed Nucleus (the same job)
POST   /api/play/client/managed/cancel   stop the running install or update (what it downloaded is removed)
POST   /api/play/iso                   {path}: verify the Melee ISO (MD5) and record it as the disc games start
POST   /api/play/iso/detect            look for it where first-time setup looks (Slippi Dolphin's ISO folder)
                                       and record it when found; answers {found, retailIso, slippiPath}
GET    /api/play/account               the Slippi account the games sign in with (name and code only)
GET    /api/play/accounts              that account and every Slippi account Play remembers (play/accounts.py):
                                       {active, accounts, chosen, busy, busyReason}; names and codes only.
                                       Stores an account seen for the first time
POST   /api/play/accounts/check        look again for a new account (the Slippi Launcher's file), also one
                                       that was forgotten; answers the same
POST   /api/play/accounts/active       {id}: the remembered account games sign in with from now on; 409
                                       while a game runs
DELETE /api/play/accounts/<id>         forget a remembered account that is not the active one (Play's own
                                       copy only)
POST   /api/play/launch/<id>           {target, slippiPath}: start a play_launch job; 409 client_update_required
                                       with the verified offer if the managed client must be updated
GET    /api/play/audio                 the game's volume and music mute state
PATCH  /api/play/audio                 {volume?, music_muted?}: save audio preferences for the game
POST   /api/play/settings-window       open the game's own settings window (a play_launch job)
GET    /api/play/replay                replay availability and supported speed choices
POST   /api/play/replay                {path, speed?}: watch an indexed Tracker replay (same launch check)
POST   /api/play/reveal                open the games' data folder (one folder per game: saves, log, crash files)
GET    /api/play/crash-report/<job>    what a report of that crash (an ended play_launch job) would send,
                                       and whether it was sent already. Sends nothing
POST   /api/play/crash-report/<job>    {appVersion}: send it to the developer through the app's report
                                       pipeline (play/crash_report.py), once per crash
GET    /api/play/report                preview a card's last session, or the last game played
POST   /api/play/shelf/add             {project: "current", name, description, defaultName}: export the open
                                       project to the shelf (a shelf_add job), with an optional multipart cover.
                                       Exported before: what is left out stays as it is. defaultName: a new card's
POST   /api/play/shelf/<id>/project    {known: [project files]}: {projectPath} of the project the card was
                                       exported from, or null (project.source_project)
PATCH  /api/play/shelf/<id>            {name, description}: rename or describe an exported project
DELETE /api/play/shelf/<id>            remove an exported project game and its saves
GET    /api/play/shelf/<id>/cover      an added game's cover (PNG); for the built-in Vanilla, the banner of
                                       the user's own disc (adding.disc_banner)
POST   /api/play/shelf/<id>/cover      multipart `cover`: a new cover, decoded and kept as PNG

Every <id> is looked up on the shelf (shelf.get); no route makes a path from a request
string. Everything that changes what runs, starts a program, or changes the shelf is
the window's alone: it needs the window's own key (core/ui_channel.py), not only the
backend token.
"""

import logging
import os
import subprocess
import sys

from flask import Blueprint, jsonify, request, send_file
from io import BytesIO

from core import jobs, ui_channel
from core.child_env import child_environment
from play import accounts, adding, client, costume_portraits, crash_report, launch, managed, project, report, shelf

logger = logging.getLogger(__name__)

play_bp = Blueprint('play', __name__)


def _error(message, status=400, **extra):
    return jsonify({'success': False, 'error': message, **extra}), status


def _window_only():
    """Refuse a request that is not the app's own window (core/ui_channel.py), else None."""
    refusal = ui_channel.window_refusal(request.headers)
    if refusal is None:
        return None
    code, status = refusal
    if code == 'automation_caller':
        return _error('Games are started and changed from the Nucleus window, not by an agent.', status, code=code)
    if code == 'ui_approval_channel_unavailable':
        return _error('This Nucleus has no window channel to check, so Unlocked cannot start or change anything here.',
                      status, code=code)
    return _error('Only the Nucleus window can do that.', status, code=code)


def _body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _retail_iso():
    """The user's Melee disc as the page shows it: in use (`path`), or recorded but gone (`missing`)."""
    disc = launch.retail_iso()
    gone = None if disc is not None else launch.missing_iso()   # a recorded disc whose file is no longer there
    return {'set': disc is not None, 'path': str(disc) if disc is not None else None,
            'missing': str(gone) if gone is not None else None}


@play_bp.route('/api/play/shelf', methods=['GET'])
def get_shelf():
    try:
        entries = [shelf.public(entry) for entry in shelf.entries()]
    except shelf.ShelfError as e:
        return _error(str(e), e.status)
    for entry in entries:
        if entry['id'] == shelf.VANILLA_ID:
            entry['hasCover'] = launch.retail_iso() is not None   # the disc's banner, read when it is first asked for
    status = managed.status(with_platform=True)
    return jsonify({'success': True, 'entries': entries, 'platform': status.pop('platform'),
                    'client': client.status(), 'managed': status,
                    'retailIso': _retail_iso(),
                    'running': launch.running_entry()})


@play_bp.route('/api/play/iso', methods=['POST'])
def set_iso():
    refused = _window_only()
    if refused:
        return refused
    try:
        launch.set_retail_iso(_body().get('path'))
    except launch.PlayError as e:
        return _error(str(e), e.status)
    return jsonify({'success': True, 'retailIso': _retail_iso()})


@play_bp.route('/api/play/iso/detect', methods=['POST'])
def detect_iso():
    refused = _window_only()
    if refused:
        return refused
    try:
        seen = launch.detect_retail_iso()
    except Exception:  # noqa: BLE001 - nothing found: the card's button opens the file picker instead
        logger.warning('Play: looking for the Melee ISO failed', exc_info=True)
        seen = {'found': False, 'slippiPath': None, 'problem': None}
    return jsonify({'success': True, 'found': seen['found'], 'slippiPath': seen.get('slippiPath'),
                    'problem': seen.get('problem'), 'retailIso': _retail_iso()})


@play_bp.route('/api/play/client/managed', methods=['GET'])
def managed_status():
    return jsonify({'success': True, 'managed': managed.status()})


@play_bp.route('/api/play/client/managed/check', methods=['POST'])
def managed_check():
    refused = _window_only()
    if refused:
        return refused
    return jsonify({'success': True, 'managed': managed.check(force=_body().get('force') is True)})


def _managed_start(action):
    refused = _window_only()
    if refused:
        return refused
    try:
        return jsonify({'success': True, 'job_id': managed.start(action)})
    except jobs.JobBusy as busy:
        return _error('Nucleus Unlocked is already being installed. Wait for it to finish.', 409, job_id=busy.job_id)
    except managed.InstallError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/client/managed/install', methods=['POST'])
def managed_install():
    return _managed_start('install')


@play_bp.route('/api/play/client/managed/update', methods=['POST'])
def managed_update():
    return _managed_start('update')


@play_bp.route('/api/play/client/managed/cancel', methods=['POST'])
def managed_cancel():
    refused = _window_only()
    if refused:
        return refused
    return jsonify({'success': True, 'cancelled': managed.cancel()})


def _accounts(**how):
    """accounts.listing for an answer. A store that cannot be read is an empty one (and the reason is
    not logged with a traceback: it could carry a line of an account file)."""
    try:
        return accounts.listing(**how)
    except Exception as e:  # noqa: BLE001
        logger.warning('Play: the remembered Slippi accounts could not be read (%s)', type(e).__name__)
        return {'active': None, 'accounts': [], 'chosen': False, 'busy': False, 'busyReason': None}


@play_bp.route('/api/play/accounts', methods=['GET'])
def get_accounts():
    return jsonify({'success': True, **_accounts()})


@play_bp.route('/api/play/accounts/check', methods=['POST'])
def check_accounts():
    refused = _window_only()
    if refused:
        return refused
    return jsonify({'success': True, **_accounts(asked=True)})


@play_bp.route('/api/play/accounts/active', methods=['POST'])
def choose_account():
    refused = _window_only()
    if refused:
        return refused
    try:
        return jsonify({'success': True, **accounts.choose(_body().get('id'))})
    except accounts.AccountError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/accounts/<account_id>', methods=['DELETE'])
def forget_account(account_id):
    refused = _window_only()
    if refused:
        return refused
    try:
        return jsonify({'success': True, **accounts.forget(account_id)})
    except accounts.AccountError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/account', methods=['GET'])
def account():
    active = _accounts(check=False)['active']
    if active:
        return jsonify({'success': True, 'signedIn': True, 'displayName': active['displayName'],
                        'connectCode': active['connectCode']})
    from tracker.store.identity import get_netplay_identity
    try:
        identity = get_netplay_identity()
    except Exception:  # noqa: BLE001 - no Slippi setup reads as "not signed in"
        logger.debug('Play: Slippi identity not read', exc_info=True)
        identity = {}
    name, code = identity.get('displayName'), identity.get('connectCode')
    return jsonify({'success': True, 'signedIn': bool(name or code), 'displayName': name or None,
                    'connectCode': code or None})


@play_bp.route('/api/play/launch/<entry_id>', methods=['POST'])
def launch_entry(entry_id):
    refused = _window_only()
    if refused:
        return refused
    body = _body()
    target = body.get('target')
    if target is not None and target not in shelf.TARGETS:
        return _error('That game cannot be played there.')
    try:
        job_id = launch.launch(entry_id, target=target, slippi_path=body.get('slippiPath'))
        return jsonify({'success': True, 'job_id': job_id})
    except managed.UpdateRequired as e:
        return _error(str(e), 409, code='client_update_required', offer=e.offer,
                      verifiedAt=e.verified_at, verdictAt=e.at)
    except jobs.JobBusy as busy:
        return _error('A game is already running. Close it first.', 409, job_id=busy.job_id)
    except (launch.PlayError, shelf.ShelfError) as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/audio', methods=['GET', 'PATCH'])
def game_audio():
    changes = None
    if request.method == 'PATCH':
        refused = _window_only()
        if refused:
            return refused
        changes = _body()
        if not changes or changes.keys() - {'volume', 'music_muted'}:
            return _error('Send volume or music_muted to change game audio.')
        if 'volume' in changes and (type(changes['volume']) is not int or not 0 <= changes['volume'] <= 100):
            return _error('Volume must be a whole number from 0 to 100.')
        if 'music_muted' in changes and (type(changes['music_muted']) is not int or changes['music_muted'] not in (0, 1)):
            return _error('Music mute must be 0 for on or 1 for off.')
    try:
        return jsonify({'success': True, **launch.game_audio(changes)})
    except (launch.PlayError, shelf.ShelfError) as e:
        return _error(str(e), e.status)
    except OSError:
        logger.exception('Play: could not access the game audio settings')
        return _error('Could not save game audio.' if changes else 'Could not read game audio.', 500)


@play_bp.route('/api/play/settings-window', methods=['POST'])
def settings_window():
    refused = _window_only()
    if refused:
        return refused
    try:
        return jsonify({'success': True, 'job_id': launch.open_settings_window()})
    except jobs.JobBusy as busy:
        running = jobs.active_job(launch.LAUNCH_KIND)
        if running is not None and running.params.get('settingsWindow'):
            return _error('The game settings window is already open. Look for it in the taskbar.', 409,
                          job_id=busy.job_id)
        return _error("A game is running. Close it to change its settings.", 409, job_id=busy.job_id)
    except launch.PlayError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/replay', methods=['GET'])
def replay_status():
    if not client.supported():
        return jsonify({'success': True, 'available': False, 'reason': client.unsupported_reason()})
    return jsonify({'success': True, **launch.replay_status()})


@play_bp.route('/api/play/replay', methods=['POST'])
def watch_replay():
    refused = _window_only()
    if refused:
        return refused
    body = _body()
    extra_args = ()
    if 'speed' in body:
        speed = body['speed']
        choice = None if isinstance(speed, bool) else next(
            (value for value in launch.REPLAY_SPEEDS if speed in (value, float(value))), None)
        if choice is None:
            return _error('Choose a supported replay speed.')
        extra_args = (client.REPLAY_SPEED_OPTION, choice)
    try:
        return jsonify({'success': True, 'job_id': launch.watch_replay(body.get('path'), extra_args=extra_args)})
    except managed.UpdateRequired as e:
        return _error(f'{e} Open Unlocked, then Games, to update the client.',
                      409, code='client_update_required', offer=e.offer, verifiedAt=e.verified_at, verdictAt=e.at)
    except jobs.JobBusy as busy:
        return _error('A game is running. Close it first.', 409, job_id=busy.job_id)
    except launch.PlayError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/reveal', methods=['POST'])
def reveal():
    refused = _window_only()
    if refused:
        return refused
    folder = shelf.play_root() / shelf.DATA_DIR
    path = os.path.normpath(str(folder))
    error = f'Could not open the data folder. You can open it here: {path}'
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == 'win32':
            # Explorer can return a nonzero status even when it hands the folder to the shell.
            subprocess.Popen(['explorer', path], env=child_environment())
        else:
            opener = 'open' if sys.platform == 'darwin' else 'xdg-open'
            process = subprocess.Popen([opener, path], env=client.program_environment(),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if process.wait(timeout=10) != 0:
                return _error(error, 500)
    except OSError:
        return _error(error, 500)
    except subprocess.TimeoutExpired:
        return _error(f'Could not confirm the data folder opened. You can open it here: {path}', 500)
    return jsonify({'success': True})


@play_bp.route('/api/play/crash-report/<job_id>', methods=['GET'])
def crash_report_preview(job_id):
    try:
        return jsonify({'success': True, **crash_report.preview(job_id, given_app_version=request.args.get('appVersion'))})
    except crash_report.CrashReportError as e:
        return _error(str(e), e.status, **e.extra)


@play_bp.route('/api/play/crash-report/<job_id>', methods=['POST'])
def crash_report_send(job_id):
    refused = _window_only()
    if refused:
        return refused
    try:
        return jsonify({'success': True, **crash_report.send(job_id, given_app_version=_body().get('appVersion'))})
    except crash_report.CrashReportError as e:
        return _error(str(e), e.status, **e.extra)
    except Exception:  # noqa: BLE001 - the card says it failed and offers to try again
        logger.error('Play: the crash report could not be sent', exc_info=True)
        return _error('The crash report could not be sent.', 500)


@play_bp.route('/api/play/report', methods=['GET'])
def game_report_preview():
    try:
        preview, _bundle = report.collect(request.args.get('entryId'))
        return jsonify({'success': True, **preview})
    except shelf.ShelfError as e:
        return _error(str(e), e.status)


_ADD_FIELDS = {'project', 'name', 'defaultName', 'description', 'kitPath', 'gccBin'}
_TOO_LARGE = f'That picture is too large. The limit is {shelf.MAX_COVER_BYTES // (1024 * 1024)} MB.'


def _add_request():
    """(fields, cover) of an add: JSON, or multipart when a cover picture was chosen. The cover
    comes back decoded and re-encoded as PNG (shelf.encode_cover) or None; it is bytes, never a
    path. Raises ShelfError for a picture that is too large or not one."""
    if request.mimetype != 'multipart/form-data':
        return _body(), None
    if (request.content_length or 0) > shelf.MAX_COVER_BYTES + 64 * 1024:
        raise shelf.ShelfError(_TOO_LARGE, 413)
    fields = request.form.to_dict()
    upload = request.files.get('cover')
    if upload is None:
        return fields, None
    return fields, shelf.encode_cover(upload.stream.read(shelf.MAX_COVER_BYTES + 1))


@play_bp.route('/api/play/shelf/add', methods=['POST'])
def add_entry():
    refused = _window_only()
    if refused:
        return refused
    try:
        body, cover = _add_request()
    except shelf.ShelfError as e:
        return _error(str(e), e.status)
    if body.get('project') != 'current' or body.keys() - _ADD_FIELDS:
        return _error('Choose the open project from its Export screen.')
    try:
        job_id = project.start(name=body.get('name'), default_name=body.get('defaultName'),
                               description=body.get('description'), cover=cover, kit=body.get('kitPath'), gcc=body.get('gccBin'))
        return jsonify({'success': True, 'job_id': job_id})
    except jobs.JobBusy as busy:
        return _error('A game is already being added to the shelf. Wait for it to finish.', 409, job_id=busy.job_id)
    except launch.PlayError as e:
        return _error(str(e), e.status)
    except shelf.ShelfError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/shelf/<entry_id>/project', methods=['POST'])
def find_project(entry_id):
    refused = _window_only()
    if refused:
        return refused
    known = _body().get('known')
    if not isinstance(known, list):
        return _error('Send the project files to look through.')
    try:
        return jsonify({'success': True, 'projectPath': project.source_project(shelf.get(entry_id), known)})
    except shelf.ShelfError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/shelf/<entry_id>', methods=['PATCH'])
def change_entry(entry_id):
    refused = _window_only()
    if refused:
        return refused
    body = _body()
    if body.keys() - {'name', 'description'}:
        return _error('Send a name or description to change this game.')
    try:
        entry = shelf.update(entry_id, name=body.get('name'), description=body.get('description'))
        return jsonify({'success': True, 'entry': shelf.public(entry)})
    except shelf.ShelfError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/shelf/<entry_id>', methods=['DELETE'])
def remove_entry(entry_id):
    refused = _window_only()
    if refused:
        return refused
    if entry_id and entry_id == launch.running_entry():
        return _error('That game is running. Close it first.', 409)
    try:
        shelf.remove(entry_id)
        return jsonify({'success': True})
    except shelf.ShelfError as e:
        return _error(str(e), e.status)


@play_bp.route('/api/play/shelf/<entry_id>/cover', methods=['GET'])
def get_cover(entry_id):
    entry = shelf.find(entry_id)
    if entry is not None and entry['id'] == shelf.VANILLA_ID:
        path = adding.disc_banner()
    else:
        path = shelf.cover_path(entry) if entry is not None else None
    if path is None:
        return _error('No cover.', 404)
    response = send_file(path, mimetype='image/png', max_age=0)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@play_bp.route('/api/play/shelf/<entry_id>/skins', methods=['GET'])
def installed_skins(entry_id):
    try:
        return jsonify(success=True, skins=costume_portraits.Catalog(entry_id).list_skins())
    except shelf.ShelfError as exc:
        return _error(str(exc), exc.status)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning('Could not read the Unlocked skin catalog', exc_info=True)
        return _error('Could not read the Unlocked Mods catalog.', 422)


@play_bp.route('/api/play/shelf/<entry_id>/skins/<skin_id>/portrait', methods=['GET', 'POST'])
def installed_skin_portrait(entry_id, skin_id):
    if request.method == 'POST':
        refused = _window_only()
        if refused:
            return refused
        if (request.content_length or 0) > costume_portraits.MAX_PREVIEW + 4096:
            return _error('The portrait preview is too large.', 413)
    try:
        if request.method == 'POST':
            return jsonify(success=True, **costume_portraits.retake(entry_id, skin_id, _body()))
        catalog = costume_portraits.Catalog(entry_id)
        png = catalog.portrait_bytes(catalog.skin(skin_id))
        response = send_file(BytesIO(png), mimetype='image/png', max_age=0)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response
    except (shelf.ShelfError, launch.PlayError) as exc:
        return _error(str(exc), exc.status)
    except FileNotFoundError:
        return _error('The installed skin file or portrait is missing.', 404)
    except ValueError as exc:
        return _error(str(exc), 422)
    except RuntimeError as exc:
        return _error(str(exc), 500)
    except (OSError, KeyError, TypeError, AttributeError):
        logger.warning('Unlocked portrait operation failed', exc_info=True)
        return _error('Could not read or save this Unlocked skin’s portrait.', 500)


@play_bp.route('/api/play/shelf/<entry_id>/cover', methods=['POST'])
def set_cover(entry_id):
    refused = _window_only()
    if refused:
        return refused
    if (request.content_length or 0) > shelf.MAX_COVER_BYTES + 64 * 1024:
        return _error(_TOO_LARGE, 413)
    upload = request.files.get('cover')
    if upload is None:
        return _error('No picture was sent.')
    raw = upload.stream.read(shelf.MAX_COVER_BYTES + 1)
    try:
        entry = shelf.set_cover(entry_id, raw)
        return jsonify({'success': True, 'entry': shelf.public(entry)})
    except shelf.ShelfError as e:
        return _error(str(e), e.status)
