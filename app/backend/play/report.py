"""Preview and attach the last session of a game on the Unlocked shelf."""

import hashlib
import json

from core import jobs
from play import crash_report, launch, shelf


def collect(entry_id=None, *, app_version=None):
    """Return the preview and the sampled game bundle, if one can be attached."""
    with shelf.locked():
        entries = shelf.entries() if entry_id is None else [shelf.get(entry_id)]
        active = {job['params'].get('entryId') for job in jobs.list_jobs(kind=launch.LAUNCH_KIND, active=True)}
        candidates = []
        for entry in entries:
            work = launch.card_work(entry['id'])
            record = launch.last_session(work) if work is not None else None
            candidates.append((entry, record))
        entry, record = max(candidates, key=lambda pair: (pair[1] or {}).get('started_at', 0),
                            default=(None, None))
        if record is None and entry_id is None:
            entry = next((item for item, _ in candidates if item['id'] in active), None)

        bundle = None
        if entry is None:
            state = 'none'
        elif entry['id'] in active:
            state = 'running'
        elif record is None:
            state = 'never_played'
        elif record.get('target') == shelf.TARGET_DOLPHIN:
            state = 'dolphin'
        elif launch.session_is_running(entry['id'], record):
            state = 'running'
        else:
            state = 'session'
            bundle = crash_report.collect_session(entry, record, given_app_version=app_version, last_session=True)

    info = bundle['info'] if bundle else {}
    game = {'id': entry['id'], 'name': entry['name']} if entry else None
    revision = hashlib.sha256(json.dumps([game, state, record, info], sort_keys=True).encode())
    for item in bundle['files'] if bundle else ():
        revision.update(hashlib.sha256(item['data']).digest())
    preview = {
        'entry': game, 'state': state, 'revision': revision.hexdigest(),
        'outcome': info.get('outcome'), 'message': info.get('message'),
        'files': info.get('files', []), 'game': info.get('game'), 'appVersion': info.get('app_version'),
        'os': info.get('os'), 'notSent': list(crash_report.NOT_SENT),
    }
    return preview, bundle


def attachment(entry_id, *, app_version):
    """Return the selected session's preview, ZIP members and truncation flag."""
    preview, bundle = collect(entry_id, app_version=app_version)
    if bundle is None:
        return preview, {}, False
    files = {f"game/{item['name']}": item['data'] for item in bundle['files']}
    files['game/report.json'] = json.dumps(bundle['info'], indent=2).encode()
    return preview, files, any(item['truncated'] for item in bundle['files'])
