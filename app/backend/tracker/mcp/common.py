"""What the Tracker's MCP tools share: names for ids, argument checks, and the app's handlers run in-process.

The tool families (data_tools.py here, combo_video/mcp_tools.py, the coach's mcp_tools.py) return plain dicts and
raise ValueError with words for the AI; randall/mcp/tracker_tools.py turns them into MCP results. Nothing here
sends anything off this computer.
"""
import re
from pathlib import Path

from core.stages import STAGES_BY_SLIPPI_ID

#: external (.slp) character id -> name, as players say them
CHARACTERS = {
    0: 'Captain Falcon', 1: 'Donkey Kong', 2: 'Fox', 3: 'Mr. Game & Watch', 4: 'Kirby', 5: 'Bowser',
    6: 'Link', 7: 'Luigi', 8: 'Mario', 9: 'Marth', 10: 'Mewtwo', 11: 'Ness', 12: 'Peach', 13: 'Pikachu',
    14: 'Ice Climbers', 15: 'Jigglypuff', 16: 'Samus', 17: 'Yoshi', 18: 'Zelda', 19: 'Sheik', 20: 'Falco',
    21: 'Young Link', 22: 'Dr. Mario', 23: 'Roy', 24: 'Pichu', 25: 'Ganondorf',
}
_CHAR_ALIASES = {
    'falcon': 0, 'cf': 0, 'captainfalcon': 0, 'dk': 1, 'gw': 3, 'gameandwatch': 3, 'gnw': 3, 'mrgameandwatch': 3,
    'ics': 14, 'ic': 14, 'icies': 14, 'climbers': 14, 'puff': 15, 'jiggs': 15, 'yl': 21, 'ylink': 21,
    'doc': 22, 'drmario': 22, 'ganon': 25,
}
#: slippi stage id -> name (core/stages.py, the one registry)
STAGES = {sid: stage['name'] for sid, stage in STAGES_BY_SLIPPI_ID.items()}
_STAGE_ALIASES = {'bf': 31, 'fd': 32, 'ys': 8, 'yoshis': 8, 'dl': 28, 'dreamland': 28, 'ps': 3, 'stadium': 3,
                  'fod': 2, 'fountain': 2}
END_METHODS = {1: 'TIME!', 2: 'GAME!', 3: 'GAME!', 7: 'No contest (quit)'}
_DAY = re.compile(r'^\d{4}(-\d{2}(-\d{2})?)?$')


def _key(text):
    return re.sub(r'[^a-z0-9]', '', text.lower().replace('&', 'and'))


_CHAR_KEYS = {**{_key(name): cid for cid, name in CHARACTERS.items()}, **_CHAR_ALIASES}
_STAGE_KEYS = {**{_key(name): sid for sid, name in STAGES.items()}, **_STAGE_ALIASES}


def char_name(cid):
    return CHARACTERS.get(cid, f'Character {cid}') if cid is not None else None


def stage_name(sid):
    return STAGES.get(sid, f'Stage {sid}') if sid is not None else None


def char_id(value, key='character'):
    """A character named the way a player says it ("Fox", "doc", "ICs") or its external id. -> the id."""
    if value is None:
        return None
    if type(value) is int and value in CHARACTERS:
        return value
    if isinstance(value, str) and value.strip():
        if value.strip().isdigit() and int(value) in CHARACTERS:
            return int(value)
        found = _CHAR_KEYS.get(_key(value))
        if found is not None:
            return found
    raise ValueError(f'{key}: {value!r} is not a Melee character. Use a name such as '
                     f"{', '.join(list(CHARACTERS.values())[:6])}...")


def stage_id(value, key='stage'):
    if value is None:
        return None
    if type(value) is int and value in STAGES:
        return value
    if isinstance(value, str) and value.strip():
        if value.strip().isdigit() and int(value) in STAGES:
            return int(value)
        found = _STAGE_KEYS.get(_key(value))
        if found is not None:
            return found
    raise ValueError(f'{key}: {value!r} is not a stage. Use a name such as Battlefield, Final Destination, '
                     "Yoshi's Story, Dreamland, Pokemon Stadium, Fountain of Dreams.")


def move_name(move):
    from ..stats.analyzer import ATTACK_NAMES
    return ATTACK_NAMES.get(move, f'move {move}') if move is not None else None


# ------------------------------------------------------------------ arguments

def allowed(arguments, names):
    extra = sorted(set(arguments) - set(names))
    if extra:
        raise ValueError(f"Unknown arguments: {', '.join(extra)}. Accepted: {', '.join(sorted(names))}.")


def text(arguments, key, *, required=False, limit=200):
    value = arguments.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{key} must be a nonempty string.')
    if len(value.strip()) > limit:
        raise ValueError(f'{key} is too long (at most {limit} characters).')
    return value.strip()


def integer(arguments, key, *, low, high, default=None):
    value = arguments.get(key, default)
    if value is None:
        return None
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{key} must be a whole number from {low} to {high}.')
    return value


def number(arguments, key, *, low, high):
    value = arguments.get(key)
    if value is None:
        return None
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{key} must be a number from {low} to {high}.')
    return value


def choice(arguments, key, options, default=None):
    value = arguments.get(key, default)
    if value is None:
        return None
    if value not in options:
        raise ValueError(f"{key} must be one of: {', '.join(options)}.")
    return value


def day(arguments, key, *, end=False):
    """A date as the Tracker compares it: 'YYYY', 'YYYY-MM' or 'YYYY-MM-DD'. -> an inclusive YYYY-MM-DD."""
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not _DAY.match(value.strip()):
        raise ValueError(f'{key} must be a date: YYYY, YYYY-MM or YYYY-MM-DD.')
    value = value.strip()
    if len(value) == 10:
        return value
    if len(value) == 7:
        if not end:
            return value + '-01'
        import calendar
        year, month = int(value[:4]), int(value[5:])
        if not 1 <= month <= 12:
            raise ValueError(f'{key}: {value} is not a month.')
        return f'{value}-{calendar.monthrange(year, month)[1]:02d}'
    return value + ('-12-31' if end else '-01-01')


def capped(rows, limit, what):
    """At most ``limit`` rows, and a note when some were left out."""
    rows = list(rows)
    if len(rows) <= limit:
        return rows, None
    return rows[:limit], f'{len(rows) - limit} more {what} not shown (limit {limit}).'


# ------------------------------------------------------------------ the app's handlers, in-process

def route(app, view, *, method='POST', body=None, files=None, form=None, args=None):
    """Run one of the app's route handlers in this process, as the window's request would. -> (status, json).
    ``files`` is [(stream, filename)], sent as the multipart ``file`` field the way the window uploads."""
    options = {'method': method}
    if files is not None:
        data = dict(form or {})
        data['file'] = list(files)
        options['data'] = data
        options['content_type'] = 'multipart/form-data'
    elif method not in ('GET', 'DELETE'):
        options['json'] = body if body is not None else {}
    with app.test_request_context('/', **options):
        response = app.make_response(view(**(args or {})))
        data = response.get_json(silent=True)
        return response.status_code, data if isinstance(data, dict) else {}


def checked(status, data, what):
    if status >= 400 or data.get('success') is False:
        raise ValueError(str(data.get('error') or f'{what} failed (HTTP {status}).')[:1000])
    return data


def local_file(value, key='path'):
    """An absolute path to a file on this computer (the request-path gate: no network share)."""
    from core.path_safety import NotLocalPath, local_path
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{key} must be an absolute file path.')
    try:
        path = Path(local_path(value, field=key))
    except NotLocalPath as refused:
        if refused.reason == 'network':
            raise ValueError(f'{key} is a network path. Copy the file to this computer first.') from None
        raise ValueError(f'{key} must be an absolute path: {value.strip()}') from None
    if not path.is_absolute():
        raise ValueError(f'{key} must be an absolute path: {path}')
    if not path.is_file():
        raise ValueError(f'No file at {path}.')
    return path


def emit(event, payload):
    """Tell the window (Socket.IO); a window that misses it reads the change on its next load."""
    try:
        from core.state import get_socketio
        socketio = get_socketio()
        if socketio is not None:
            socketio.emit(event, payload)
    except Exception:  # noqa: BLE001
        pass
