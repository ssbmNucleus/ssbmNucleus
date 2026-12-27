"""An import put right by eye over MCP (randall/mcp/port_tools.py): the bench is called as rigswap has it, a wrong call is
refused in words before anything runs, and a build goes through the import's own job."""
import json
import sys
import time
from pathlib import Path

import pytest

from core import jobs
from randall.mcp import model_jobs, port_tools, server
from randall.model_import.chat import import_job, studio_import

FAKE_BENCH = r'''
import json, os, sys
from pathlib import Path
from PIL import Image
verb, *rest = sys.argv[1:]
rest = [r for r in rest if r != '--first'] if verb == 'do' and '--first' in rest and not print('first') else rest
assert 'OPENROUTER_API_KEY' not in os.environ
if verb == 'guide':
    print('how to port')
    sys.exit()
where = Path(rest.pop(0))
work = where if where.name == 'port' else where / 'port'
file = work / 'port.json'
with open(Path(__file__).with_name('calls.jsonl'), 'a') as f:
    f.write(json.dumps([verb, *rest]) + '\n')
work.mkdir(exist_ok=True)
if not file.is_file():
    file.write_text(json.dumps({'draft': str(where), 'steps': []}))
port = json.loads(file.read_text())
if verb == 'do':
    if any('nothing' in s for s in rest):
        print('there is nothing there', file=sys.stderr)
        sys.exit(1)
    port['steps'] += [json.loads(s) for s in rest[:rest.index('--look')]]
if verb == 'undo':
    port['steps'].pop()
if verb == 'swap':
    port['steps'][int(rest[0]) - 1] = json.loads(rest[1])
if verb == 'where':
    print('that is the tail')
    sys.exit()
if verb == 'wears' and '99' in str(rest):
    print('there is no piece 99: 1 to 2', file=sys.stderr)
    sys.exit(1)
if verb == 'wears':
    for name in ('wears-1.png', 'wears-old.png'):
        Image.new('RGB', (20, 20)).save(work / name)
    print('file 1: neos.dae, THIS DRAFT\nits pieces, numbered as on wears-1.png:\n  1 Body\n  2 Eyes  LEFT OUT')
    sys.exit()
if '--look' in rest:
    Image.new('RGB', (40, 30)).save(work / rest[rest.index('--out') + 1])
file.write_text(json.dumps(port))
print(f'{len(port["steps"])} steps')
'''
FAKE_COSTUME = r'''
import json, sys
from pathlib import Path
assert sys.argv[1] in ('--port', '--wear'), sys.argv
out = Path(sys.argv[2])
if sys.argv[1] == '--wear':
    (out / 'worn.json').write_text(sys.argv[3])
print('building it again onto Marth', flush=True)
dat = out / f'2-swap-{sys.argv[1][2:]}1' / 'Marth.dat'
dat.parent.mkdir()
dat.write_bytes(b'HSD ' * 20)
result = dict(status='done', fighter='Marth', dat=str(dat), record='r', seconds=1.0, cost_usd=0.0, asks=0)
for name in ('done.json', 'result.json'):
    (out / name).write_text(json.dumps(result))
'''


@pytest.fixture
def home(vault, tmp_path, monkeypatch):
    """A finished import ``neos-1`` and a rigswap with the bench. -> its home"""
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setenv(studio_import.ROOT_ENV, str(tmp_path / 'imports'))
    home = tmp_path / 'rigswap-home'
    for name, text in (('rigswap/__init__.py', ''), ('rigswap/core/__init__.py', ''), ('rigswap/core/complaint.py', ''),
                       ('rigswap/bench/__init__.py', ''), ('rigswap/bench/porter.py', FAKE_BENCH), ('rigswap/bench/wear.py', ''),
                       ('rigswap/plugins/__init__.py', ''), ('rigswap/plugins/melee/__init__.py', ''),
                       ('rigswap/plugins/melee/costume.py', FAKE_COSTUME)):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text, encoding='utf-8')
    monkeypatch.setenv(import_job.PYTHON_ENV, sys.executable)
    monkeypatch.setenv(import_job.HOME_ENV, str(home))
    monkeypatch.setenv(import_job.FILES_ENV, str(tmp_path))
    monkeypatch.setenv('OPENROUTER_API_KEY', 'never-the-bench')
    project = studio_import.root() / 'neos-1'
    (project / 'workflow').mkdir(parents=True)
    (project / 'workflow' / import_job.JOB).write_text(json.dumps({'name': 'Neos', 'fighter': 'Marth'}), encoding='utf-8')
    (project / import_job.OUT).mkdir()
    (project / import_job.OUT / import_job.DONE).write_text(
        json.dumps({'status': 'done', 'fighter': 'Marth', 'record': 'r'}), encoding='utf-8')
    return home


def call(name, **arguments):
    return server.call_tool(name, arguments, app=None)


def said(result):
    return result['content'][0]['text']


def bench_calls(home):
    path = home / 'rigswap' / 'bench' / 'calls.jsonl'
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def test_the_tools_are_listed_and_the_guide_is_rigswaps_own(home):
    assert set(port_tools.NAMES) <= {tool['name'] for tool in server.tool_list()}
    assert said(call('port_guide')).strip() == 'how to port'


def test_a_look_answers_with_the_picture_and_what_the_import_is(home):
    result = call('port_look', project='neos-1', views=['face'], frames=['Wait1-1'], show='bones',
                  on={'bone': ['left hand']})
    assert result['isError'] is False, said(result)
    answer = json.loads(said(result))
    assert answer['picture_size'] == [40, 30] and answer['import'].strip() == '0 steps'
    assert [c['type'] for c in result['content']] == ['text', 'image']
    look, = bench_calls(home)
    assert look[:7] == ['look', '--look', '--parts', '--frames', 'Wait1-1', '--views', 'face']
    assert '--show=bones' in look and '--on={"bone": ["left hand"]}' in look


def test_a_wide_look_is_drawn_no_wider_than_an_ai_sees(home):
    call('port_look', project='neos-1', tile=640)
    look, = bench_calls(home)
    assert int(look[look.index('--tile') + 1]) * 7 <= port_tools.WIDEST


def test_steps_are_added_replaced_and_taken_back_and_a_refused_one_says_why(home):
    port = studio_import.root() / 'neos-1' / import_job.OUT / 'port' / 'port.json'
    steps = lambda: json.loads(port.read_text())['steps']                                       # noqa: E731
    assert call('port_change', project='neos-1', steps=[{'do': 'hide'}, {'do': 'still'}])['isError'] is False
    assert steps() == [{'do': 'hide'}, {'do': 'still'}]
    call('port_change', project='neos-1', replace={'n': 1, 'step': {'do': 'smooth'}})
    call('port_change', project='neos-1', undo=True)
    assert steps() == [{'do': 'smooth'}]
    refused = call('port_change', project='neos-1', steps=[{'do': 'give', 'part': 'nothing'}])
    assert refused['isError'] is True and 'there is nothing there' in said(refused)
    assert steps() == [{'do': 'smooth'}]


def test_versions_of_a_step_are_drawn_and_none_is_kept(home):
    step = {'do': 'move', 'part': {'piece': [1]}, 'by': [0, 0, 1]}
    call('port_change', project='neos-1', steps=[step])
    result = call('port_change', project='neos-1', **{'try': [step, dict(step, by=[0, 0, 2])], 'at': 1}, frames=['Wait1-1'])
    assert not result['isError'] and any(c['type'] == 'image' for c in result['content'])
    made = bench_calls(home)[-1]
    assert made[0] == 'try' and [json.loads(v)['by'][2] for v in made[1:3]] == [1, 2] and made[3:5] == ['--at', '1']
    port = studio_import.root() / 'neos-1' / import_job.OUT / 'port' / 'port.json'
    assert json.loads(port.read_text())['steps'] == [step]


@pytest.mark.parametrize('name, arguments, words', [
    ('port_look', {'project': 'nope'}, 'There is no import'),
    ('port_look', {'project': '../neos-1'}, 'project must be'),
    ('port_look', {'project': 'neos-1', 'views': ['top']}, 'views: no top'),
    ('port_look', {'project': 'neos-1', 'frames': ['--out=x']}, 'frames: no --out=x'),
    ('port_look', {'project': 'neos-1', 'tile': 5000}, 'tile must be'),
    ('port_look', {'project': 'neos-1', 'show': 'skin'}, 'show must be a JSON object'),
    ('port_change', {'project': 'neos-1'}, 'exactly one of'),
    ('port_change', {'project': 'neos-1', 'steps': [{'do': 'hide'}], 'at': 1}, 'at goes with try'),
    ('port_change', {'project': 'neos-1', 'undo': True, 'steps': [{'do': 'hide'}]}, 'exactly one of'),
    ('port_change', {'project': 'neos-1', 'replace': {'n': 0, 'step': {'do': 'hide'}}}, 'replace.n'),
    ('port_build', {'project': 'neos-1'}, 'Nothing was changed'),
    ('port_wear', {'project': 'neos-1'}, 'Say what it wears'),
    ('port_wear', {'project': 'neos-1', 'on': [0]}, 'on must be'),
    ('port_wear', {'project': 'neos-1', 'off': 'eyes'}, 'off must be'),
    ('port_wear', {'project': 'neos-1', 'file': 2, 'on': [1]}, 'Take the file first'),
    ('port_wear', {'project': 'neos-1', 'fitted': 'yes'}, 'fitted must be'),
    ('port_look', {'project': 'neos-1', 'where': []}, 'where must be'),
])
def test_a_wrong_call_is_refused_in_words_and_runs_nothing(home, name, arguments, words):
    result = call(name, **arguments)
    assert result['isError'] is True and words in said(result), said(result)
    assert bench_calls(home) == []


def test_an_importer_without_the_bench_says_so(home):
    (home / 'rigswap' / 'bench' / 'porter.py').unlink()
    result = call('port_look', project='neos-1')
    assert result['isError'] is True and 'fix_import' in said(result)
    assert set(port_tools.NAMES).isdisjoint(tool['name'] for tool in server.tool_list())


def test_what_it_wears_is_told_with_its_own_pictures(home):
    result = call('port_wears', project='neos-1')
    assert result['isError'] is False and '2 Eyes  LEFT OUT' in json.loads(said(result))['wears']
    assert [c['type'] for c in result['content']] == ['text', 'image']          # never one left by another draft


def test_a_piece_that_is_not_there_is_said_at_once_and_starts_nothing(home):
    result = call('port_wear', project='neos-1', on=[99])
    assert result['isError'] is True and 'there is no piece 99' in said(result)
    assert not (studio_import.root() / 'neos-1' / import_job.OUT / 'worn.json').exists()


def test_a_place_is_told_before_the_next_picture_is_drawn(home):
    result = call('port_look', project='neos-1', where=[{'click': 'look.png', 'at': [5, 6]}, 'left hand'])
    assert [c['type'] for c in result['content']] == ['text', 'text', 'image']
    assert result['content'][1]['text'].strip() == 'that is the tail'
    assert bench_calls(home)[0] == ['where', '{"click": "look.png", "at": [5, 6]}', 'left hand']


def test_other_pieces_are_drafted_through_the_imports_job(home, monkeypatch):
    monkeypatch.setattr(import_job, '_save', lambda folder, dat, fighter, name, receipts: {
        'name': name, 'vault': {'name': name, 'character': fighter, 'skin_id': 's1'}})
    monkeypatch.setattr(import_job, '_saved', lambda receipt: receipt['vault'])
    job = json.loads(said(call('port_wear', project='neos-1', on=[2], off=[1])))
    for _ in range(200):
        status = json.loads(said(call('job_status', job_id=job['job_id'], wait_seconds=0)))
        if status['status'] not in ('queued', 'running'):
            break
        time.sleep(.05)
    assert status['status'] == 'done' and 'It is a new draft' in status['result']['next'], status
    out = studio_import.root() / 'neos-1' / import_job.OUT
    assert json.loads((out / 'worn.json').read_text()) == {'on': [2], 'off': [1]}
    assert jobs.get(job['job_id'])['extra']['change'] == 'what it wears'


def test_a_build_goes_through_the_imports_job_and_saves_a_new_costume(home, monkeypatch):
    saved = []

    def finish(folder, dat, fighter, name, **more):
        saved.append((Path(dat).parent.name, name))
        return {'name': name, 'vault': {'name': name, 'character': fighter, 'skin_id': 's1'}}
    monkeypatch.setattr(import_job, '_save', lambda folder, dat, fighter, name, receipts: finish(folder, dat, fighter, name))
    monkeypatch.setattr(import_job, '_saved', lambda receipt: receipt['vault'])
    call('port_change', project='neos-1', steps=[{'do': 'hide'}])
    job = json.loads(said(call('port_build', project='neos-1')))
    assert job['status'] == 'running'
    for _ in range(200):
        status = json.loads(said(call('job_status', job_id=job['job_id'], wait_seconds=0)))
        if status['status'] not in ('queued', 'running'):
            break
        time.sleep(.05)
    assert status['status'] == 'done', status
    assert saved == [('2-swap-port1', 'Neos 2')]
    assert 'port_look' in status['result']['next']
    assert 'Built again with your changes' in status['result']['next'] and 'card above' not in status['result']['next']
    record = jobs.get(job['job_id'])
    assert record['kind'] == model_jobs.KIND and record['extra']['change'] == 'your changes'
    kept = json.loads((studio_import.root() / 'neos-1' / 'workflow' / import_job.JOB).read_text(encoding='utf-8'))
    assert kept['changes'][0]['port'] is True and kept['changes'][0]['saved'] is True
