"""An import put right by eye, over MCP. rigswap's import is a draft; the user's own AI looks at it beside the original
and the fighter, changes what is wrong part by part, and has it built again (rigswap/bench: seconds a call, no Blender,
no game, no AI asked).

``port_guide`` is how to work and everything the bench can do, in rigswap's own words. ``port_wears`` shows the download's
files and the model's pieces, and which of them the draft left out; ``port_wear`` drafts it again with others (the same job
as a build). ``port_look`` draws the import;
``port_change`` adds steps, takes the last back or replaces one; both answer at once with a picture. What was changed is
kept in the import's folder (``<project>/rigswap/port/port.json``), so the work can go on another day. ``port_build``
starts the app job that builds the costume again with it and saves it to the vault as a new one (model_jobs.py: polled
with ``job_status``, stopped with ``cancel_import``, shown in the window's chip).
"""
import json
import threading
from pathlib import Path

from . import calls, content, model_jobs

VIEWS = ('side', 'front', 'face', 'back', 'other')
SHOWS = ('pieces', 'bones')
FRAMES = ('Wait1-1', 'AttackS4S-12', 'Run-6')       # standing, a smash, the run
FRAMES_MOST, VIEWS_MOST, STEPS_MOST, PLACES_MOST, PICTURES_MOST, TRIES_MOST = 5, 4, 20, 12, 4, 5
TILE, TILE_LEAST, TILE_MOST = 340, 160, 640
PICTURE = 'look.png'            # one name: a click in a step is a pixel of the last picture
WIDEST = 2600                   # pixels: a wider sheet reaches the AI too small to read
OUTPUT = 9000                   # characters of the bench's own words passed on

_PROJECT = {'type': 'string', 'description': "The finished import's project id (import_model's result.project)."}
_LOOK = {
    'frames': {'type': 'array', 'maxItems': FRAMES_MOST, 'items': {'type': 'string'}, 'description': (
        'Animation frames to pose it in, by name; the answer lists them all. Default: standing, a smash, the run.')},
    'views': {'type': 'array', 'maxItems': VIEWS_MOST, 'items': {'type': 'string', 'enum': list(VIEWS)},
              'description': "Where it is seen from (default side, front, back). other: the side view's far side."},
    'show': {'description': '"bones": each of the fighter\'s bones in a colour, where most faults show. "pieces": each '
                            'connected piece in a colour. Or a PART (an object, see port_guide): lights that part up.'},
    'on': {'type': 'object', 'description': 'A PART to look at up close, e.g. {"bone": ["left hand"]}.'},
    'tile': {'type': 'integer', 'minimum': TILE_LEAST, 'maximum': TILE_MOST,
             'description': f'Pixels a tile (default {TILE}, enough for a whole body); larger only with `on` a part: a picture is '
                            'what a look costs, and the answer says how much.'},
}
TOOLS = [
    {'name': 'port_guide',
     'description': (
         'How to put a finished 3D model import right by eye, and every part selector and step port_change takes. Read it '
         'once before the first port_look or port_change of a session. Use these tools when an import (import_model) looks '
         'wrong in a way that takes more than the one change fix_import makes: a limb on the wrong bone, backwards '
         'hands, a torn dress, a stretched body. You look, change, look again, then port_build. No Randall usage is '
         'spent: you are the porter.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'properties': {}},
     'annotations': {'title': 'Porting guide', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'port_wears',
     'description': (
         "See what a finished import wears: the download's files (it may hold several forms of the character, or finer and "
         'coarser copies) and the one it was made from, and the model\'s pieces, each numbered on a picture, with those left '
         'out. One quick look decided this before anybody saw a result, and it is wrong at times: eyes, hands or a whole '
         'other form. Call it before the first port_look.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['project'],
                     'properties': {'project': _PROJECT}},
     'annotations': {'title': 'What an import wears', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'port_wear',
     'description': (
         'Draft a finished import again with other pieces, or from another file of the download (port_wears numbers both), and '
         "save it to the user's vault as a new costume; the ones before stay. It starts a job of a few minutes: poll "
         'job_status, and answer its questions as for import_model. Steps made with port_change were on the old draft and '
         'are not the new one\'s, so do this first.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['project'], 'properties': {
         'project': _PROJECT,
         'on': {'type': 'array', 'minItems': 1, 'items': {'type': 'integer', 'minimum': 1},
                'description': 'Pieces to bring back, by number.'},
         'off': {'type': 'array', 'minItems': 1, 'items': {'type': 'integer', 'minimum': 1},
                 'description': 'Pieces to leave out, by number.'},
         'file': {'type': 'integer', 'minimum': 1, 'description': (
             "Another file of the download, by number. Alone: its pieces are numbered once it has been drafted.")},
         'fitted': {'type': 'boolean', 'description': (
             'true: only for a file with no bones, cut in pieces, whose arms or neck are one surface with its body: its '
             'skeleton is fitted inside it.')},
         'name': {'type': 'string', 'description': "The new costume's name (default: the import's name and a number)."}}},
     'annotations': {'title': 'Change what an import wears', 'readOnlyHint': False, 'destructiveHint': False,
                     'openWorldHint': False}},
    {'name': 'port_look',
     'description': (
         'Look at a finished import: one picture with a row for each view. First the original model, then the fighter in '
         'each pose with the import (PORT) beside him in the same one. The text lists its pieces, bones, frames and the '
         'steps made so far. It takes a few seconds and changes nothing. Check large pictures before you call something '
         'right: hands, feet and every joint, beside the fighter.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['project'],
                     'properties': {'project': _PROJECT, **_LOOK, 'where': {
                         'type': 'array', 'minItems': 1, 'maxItems': PLACES_MOST, 'description': (
                             'Places to be told of, read off the LAST picture: a click on the original or on PORT ("what is '
                             'this flap?"), a PART, a bone\'s name or [x, y, z]. Says the coordinates, the piece and the '
                             'bones it rides. The new picture is drawn after.')}}},
     'annotations': {'title': 'Look at import', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'port_change',
     'description': (
         'Change a finished import with steps from port_guide (limb, trunk, give, move, ...), and see it. steps are added '
         'in order; undo takes the last step back; replace puts one step in place of step number n (port_look numbers '
         'them); try draws several versions of a step beside the import as it is, in one picture, and keeps none of them: use it '
         'whenever a number or a bone is a guess. Exactly one of the four. A step that cannot be done is refused with the reason and changes nothing. The '
         'steps are kept with the import; no costume is made until port_build. A click in a step is a pixel of the last '
         f'picture, given as {{"click": "{PICTURE}", "at": [x, y]}} in the picture\'s own size, which the answer says.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['project'], 'properties': {
         'project': _PROJECT,
         'steps': {'type': 'array', 'minItems': 1, 'maxItems': STEPS_MOST, 'items': {'type': 'object'}},
         'first': {'type': 'boolean', 'description': 'true: steps go before all the others (a gown must).'},
         'try': {'type': 'array', 'minItems': 1, 'maxItems': TRIES_MOST, 'items': {'type': 'object'},
                 'description': 'Steps, each a try of its own. Look at one or two frames.'},
         'at': {'type': 'integer', 'minimum': 1, 'description': 'With try: in place of step number n, not after the last.'},
         'undo': {'type': 'boolean', 'description': 'true: take the last step back.'},
         'replace': {'type': 'object', 'additionalProperties': False, 'required': ['n', 'step'], 'properties': {
             'n': {'type': 'integer', 'minimum': 1}, 'step': {'type': 'object'}}},
         **_LOOK}},
     'annotations': {'title': 'Change import', 'readOnlyHint': False, 'destructiveHint': False, 'openWorldHint': False}},
    {'name': 'port_build',
     'description': (
         "Build the costume again as port_change left it, and save it to the user's vault as a new costume; the ones before "
         'stay. It starts a job that takes a few minutes: poll job_status. The pictures here draw a gown or a tail made '
         'by a step stiff, so afterwards look at it in the game (test_in_game) or ask the user to.'),
     'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['project'], 'properties': {
         'project': _PROJECT,
         'name': {'type': 'string', 'description': "The new costume's name (default: the import's name and a number)."}}},
     'annotations': {'title': 'Build changed import', 'readOnlyHint': False, 'destructiveHint': False,
                     'openWorldHint': False}},
]
NAMES = tuple(tool['name'] for tool in TOOLS)
NO_BENCH = ('The model importer in this copy of Nucleus cannot be worked on by eye yet. fix_import changes one thing '
            'about a finished import.')
_lock = threading.Lock()        # one call at a time: the bench writes one port.json and one picture


def available():
    """Whether this app's rigswap has the bench (one shipped before it has not)."""
    from randall.model_import.chat import import_job
    home = import_job._setting(import_job.HOME_ENV)
    return bool(home) and import_job.can_port(home)


def listed():
    return TOOLS if available() else []


class _Refused(Exception):
    """The answer to give instead (an MCP result)."""


def _ready(tool):
    """(python, home, vanilla files) for the bench, or ``_Refused`` with what is missing."""
    from randall.model_import.chat import import_job
    need = import_job.tools_needed()
    if need:
        raise _Refused(content.tool_result(tool, import_job.tools_reply(need, mcp=True), is_error=False))
    problem = model_jobs._setup_error()
    if problem:
        raise _Refused(content.error(problem))
    python, home = import_job.setup()
    if not import_job.can_port(home):
        raise _Refused(content.error(NO_BENCH))
    files = None if import_job._setting(import_job.FILES_ENV) else import_job.vanilla_files()
    if isinstance(files, str):
        raise _Refused(content.error(f'{files[:1].upper()}{files[1:]}.'))
    return python, home, files


def _import(arguments):
    """The import's folder: a finished one."""
    from randall.model_import.chat import import_job, studio_import
    project = model_jobs._text(arguments, 'project', required=True)
    folder = studio_import._folder(project)
    if not folder.is_dir():
        raise ValueError(f"There is no import {project!r} here. project is the one an import_model job's result gave.")
    if not (folder / import_job.OUT / import_job.DONE).is_file():
        raise ValueError(f'The import {project!r} has no finished costume to work on.')
    return project, folder


def _names(arguments, key, most, allowed=None):
    value = arguments.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f'{key} must be a nonempty list of names.')
    if len(value) > most:
        raise ValueError(f'{key}: at most {most} at a time.')
    # a name goes to the bench as an argument of its own: never one that reads as an option
    wrong = [v for v in value if v.startswith('-') or (allowed and v not in allowed)]
    if wrong:
        raise ValueError(f"{key}: no {', '.join(wrong)}." + (f" There are {', '.join(allowed)}." if allowed else ''))
    return value


def _object(value, key):
    """An object argument, which some clients send as its JSON text."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if not isinstance(value, dict) or not value:
        raise ValueError(f'{key} must be a JSON object.')
    return value


def _looking(arguments):
    """The bench's ``look`` options for the call's."""
    frames = _names(arguments, 'frames', FRAMES_MOST) or list(FRAMES)
    views = _names(arguments, 'views', VIEWS_MOST, VIEWS) or ['side', 'front', 'back']
    tile = arguments.get('tile')
    if tile is not None and (type(tile) is not int or not TILE_LEAST <= tile <= TILE_MOST):
        raise ValueError(f'tile must be a whole number from {TILE_LEAST} to {TILE_MOST}.')
    across = 1 + (2 * len(frames) if len(frames) <= 3 else len(frames) + 1)     # as the bench lays its rows out
    tile = min(tile or TILE, WIDEST // across)
    options = ['--frames', *frames, '--views', *views, '--tile', str(tile), '--out', PICTURE]
    if arguments.get('on') is not None:
        options += [f"--on={json.dumps(_object(arguments['on'], 'on'))}"]
    show = arguments.get('show')
    if show is not None:
        options += [f'--show={show if show in SHOWS else json.dumps(_object(show, "show"))}']
    return options


def _call(tool, folder, setup, arguments):
    from randall.model_import.chat import import_job
    python, home, files = setup
    ok, said = import_job.bench(folder, arguments, python=python, home=home, files=files)
    if not ok:
        raise _Refused(content.error(f'{tool}: {said}'))
    return said


def _seen(tool, arguments, change, options):
    """One call of the bench: ``change`` made (``look``: nothing), the picture drawn, and what the import then is."""
    from randall.model_import.chat import import_job
    from PIL import Image
    project, folder = _import(arguments)
    said = _call(tool, folder, _ready(tool), [*change, '--look', '--parts', *options])
    path = folder / import_job.OUT / import_job.BENCH_WORK / PICTURE
    with Image.open(path) as image:
        size = list(image.size)
    result = content.tool_result(tool, {
        'project': project, 'picture': PICTURE, 'picture_size': size, 'import': said[:OUTPUT]})
    image = content._file_image(path)
    if image:
        result['content'].append(image)
    return result


def port_guide(arguments):
    model_jobs._unknown(arguments, ())
    from randall.model_import.chat import studio_import
    return {'content': [content.text(_call('port_guide', studio_import.root(), _ready('port_guide'), ['guide']))],
            'isError': False}


def port_wears(arguments):
    model_jobs._unknown(arguments, ('project',))
    from randall.model_import.chat import import_job
    project, folder = _import(arguments)
    said = _call('port_wears', folder, _ready('port_wears'), ['wears'])
    result = content.tool_result('port_wears', {'project': project, 'wears': said[:OUTPUT]})
    pictures = sorted((folder / import_job.OUT / import_job.BENCH_WORK).glob('wears-*.png'))
    for path in pictures[:PICTURES_MOST]:
        image = content._file_image(path)
        if image and path.name in said:         # the pictures of this draft, not of one before it
            result['content'].append(image)
    return result


def port_wear(arguments):
    model_jobs._unknown(arguments, ('project', 'on', 'off', 'file', 'fitted', 'name'))
    project, folder = _import(arguments)
    choice = {k: arguments[k] for k in ('on', 'off', 'file', 'fitted') if arguments.get(k) is not None}
    if not choice:
        raise ValueError('Say what it wears: on, off, file or fitted.')
    for key in ('on', 'off'):
        if key in choice and not (isinstance(choice[key], list) and choice[key]
                                  and all(type(n) is int and n > 0 for n in choice[key])):
            raise ValueError(f'{key} must be a nonempty list of piece numbers (port_wears has them).')
    if 'file' in choice and (type(choice['file']) is not int or choice['file'] < 1):
        raise ValueError('file must be the number of a file (port_wears has them).')
    if 'fitted' in choice and not isinstance(choice['fitted'], bool):
        raise ValueError('fitted must be true or false.')
    if 'file' in choice and {'on', 'off'} & set(choice):
        raise ValueError("Take the file first: its pieces are numbered once it has been drafted.")
    name = model_jobs._text(arguments, 'name')
    with _lock:         # a piece or a file that is not there is said now, not by a job
        _call('port_wear', folder, _ready('port_wear'), ['wears', '--choice', json.dumps(choice)])
    args = {'project': project, 'wear': choice, **({'name': name} if name else {})}
    return model_jobs._start(args, f'Model import change: {project}')


def port_look(arguments):
    model_jobs._unknown(arguments, ('project', 'where', *_LOOK))
    options = _looking(arguments)
    where = arguments.get('where')
    if where is None:
        return _seen('port_look', arguments, ['look'], options)
    if not isinstance(where, list) or not 1 <= len(where) <= PLACES_MOST:
        raise ValueError(f'where must be a list of 1 to {PLACES_MOST} places.')
    places = [w if isinstance(w, str) and not w.startswith('-') else json.dumps(w) for w in where]
    _, folder = _import(arguments)
    told = _call('port_look', folder, _ready('port_look'), ['where', *places])
    result = _seen('port_look', arguments, ['look'], options)
    result['content'].insert(1, content.text(told[:OUTPUT]))
    return result


def port_change(arguments):
    model_jobs._unknown(arguments, ('project', 'steps', 'first', 'undo', 'replace', 'try', 'at', *_LOOK))
    options = _looking(arguments)
    undo = arguments.get('undo')
    if undo is not None and not isinstance(undo, bool):
        raise ValueError('undo must be true or false.')
    if sum(arguments.get(k) is not None for k in ('steps', 'replace', 'try')) + (undo is True) != 1:
        raise ValueError('Give exactly one of steps, undo, replace and try.')
    if arguments.get('at') is not None and (arguments.get('try') is None or type(arguments['at']) is not int or arguments['at'] < 1):
        raise ValueError('at goes with try: the number of a step, from 1.')
    if undo:
        change = ['undo']
    elif arguments.get('try') is not None:
        tries = arguments['try']
        if not isinstance(tries, list) or not 1 <= len(tries) <= TRIES_MOST:
            raise ValueError(f'try must be a list of 1 to {TRIES_MOST} steps.')
        change = ['try', *(json.dumps(_object(step, 'a step to try')) for step in tries),
                  *(['--at', str(arguments['at'])] if arguments.get('at') else [])]
    elif arguments.get('steps') is not None:
        steps = arguments['steps']
        if not isinstance(steps, list) or not 1 <= len(steps) <= STEPS_MOST:
            raise ValueError(f'steps must be a list of 1 to {STEPS_MOST} steps.')
        change = ['do', *(json.dumps(_object(step, 'a step')) for step in steps),
                  *(['--first'] if arguments.get('first') is True else [])]
    else:
        replace = _object(arguments['replace'], 'replace')
        if type(replace.get('n')) is not int or replace['n'] < 1:
            raise ValueError('replace.n must be the number of a step, from 1.')
        change = ['swap', str(replace['n']), json.dumps(_object(replace.get('step'), 'replace.step'))]
    return _seen('port_change', arguments, change, options)


def port_build(arguments):
    model_jobs._unknown(arguments, ('project', 'name'))
    project, folder = _import(arguments)
    from randall.model_import.chat import import_job
    name = model_jobs._text(arguments, 'name')
    work = folder / import_job.OUT / import_job.BENCH_WORK / 'port.json'
    port = model_jobs._read(work)
    if not isinstance(port, dict) or not port.get('steps'):
        raise ValueError('Nothing was changed on this import yet: port_look, then port_change.')
    _ready('port_build')
    args = {'project': project, 'port': True, **({'name': name} if name else {})}
    return model_jobs._start(args, f'Model import change: {project}')


def call(name, arguments):
    if name in ('port_build', 'port_wear'):         # only start their job
        return _answered({'port_build': port_build, 'port_wear': port_wear}[name], arguments)
    return calls.run(name, lambda: _answered(
        {'port_guide': port_guide, 'port_wears': port_wears, 'port_look': port_look, 'port_change': port_change}[name],
        arguments, _lock))


def _answered(work, arguments, lock=None):
    try:
        if lock is None:
            return work(arguments)
        with lock:
            return work(arguments)
    except _Refused as refused:
        return refused.args[0]
    except ValueError as exc:
        return content.error(str(exc))
