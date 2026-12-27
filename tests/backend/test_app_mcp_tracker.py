"""The Tracker's tools on the app's MCP (docs/dev/APP_MCP.md "Tracker"): the replay data, Combo Video and the coach.

Every call goes through the real endpoint (POST /api/mcp) on a test Tracker index seeded here, with a made-up
player (ME#1): no Slippi Launcher file is read (identity.login_code is stubbed and APPDATA points at an empty
folder) and nothing is sent anywhere. The window's side of a quick export is played by the test through the
window's own route.
"""
import json
import os
import shutil
import subprocess
import sys
import time

import pytest
from flask import Flask

from tests.gated import needs
from tests.paths import BACKEND, REPO

from core import jobs
from randall.mcp import server, tracker_tools
from shared.routes import mcp as route
from tracker.store import identity, indexer
from tracker.video.combo_video import assemble, camera, mcp_light, mcp_tools, store, transitions

ME, RIVAL, OTHER = 'ME#1', 'OPP#1', 'RIV#2'
FOX, FALCO, MARTH = 2, 20, 9


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('APPDATA', str(tmp_path / 'appdata'))
    monkeypatch.setattr(identity, 'login_code', lambda: None)
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setattr(store, 'SONGS_DIR', tmp_path / 'songs')
    monkeypatch.setattr(store, 'CLIPS_DIR', tmp_path / 'clips')
    for name in ('NUCLEUS_ASSISTANT', 'NUCLEUS_NUCLEOME', 'NUCLEUS_COMBO_VIDEO', 'NUCLEUS_RANDALL'):
        monkeypatch.delenv(name, raising=False)
    from tracker.replays import recording
    monkeypatch.setattr(recording, 'recording_dir', lambda: str(tmp_path / 'recordings'))
    emitted = []
    monkeypatch.setattr('tracker.mcp.common.emit', lambda event, payload: emitted.append((event, payload)))
    monkeypatch.setattr(mcp_light, '_emit', lambda event, payload: emitted.append((event, payload)))
    seed()
    app = Flask('tracker-mcp-test')
    from tracker.routes.combo_video import combo_video_bp
    app.register_blueprint(route.mcp_bp)
    app.register_blueprint(combo_video_bp)
    test_client = app.test_client()
    test_client.emitted = emitted
    test_client.tmp = tmp_path
    return test_client


def seed():
    conn = indexer.connect()
    games = [
        (1, '2024-03-10T20:00:00Z', 31, FOX, FALCO, RIVAL, 'opp', '[0,1]', {'1': {'stocks': 2, 'percent': 40.0},
                                                                         '2': {'stocks': 0, 'percent': 0.0}}),
        (2, '2024-04-02T20:00:00Z', 32, FOX, MARTH, OTHER, 'rival', '[1,0]', {'1': {'stocks': 0, 'percent': 0.0},
                                                                            '2': {'stocks': 1, 'percent': 88.0}}),
        (3, '2024-04-03T21:00:00Z', 31, MARTH, FALCO, RIVAL, 'opp', '[0,1]', {'1': {'stocks': 1, 'percent': 60.0},
                                                                            '2': {'stocks': 0, 'percent': 0.0}}),
    ]
    with conn:
        for gid, at, stage, mine, theirs, code, name, placements, final in games:
            players = [{'port': 1, 'type': 0, 'character': mine, 'costume': 0, 'code': ME, 'name': 'me'},
                       {'port': 2, 'type': 0, 'character': theirs, 'costume': 1, 'code': code, 'name': name}]
            conn.execute('INSERT INTO games(id, path, mtime, size, parse_ok, start_at, stage, is_teams, last_frame, '
                         'duration_s, end_method, placements, players, final_state) '
                         'VALUES(?,?,?,?,1,?,?,0,900,180,2,?,?,?)',
                         (gid, f'synthetic-{gid}.slp', 1, 1, at, stage, placements, json.dumps(players),
                          json.dumps(final)))
            for p in players:
                conn.execute('INSERT INTO game_players(game_id, port, type, character, costume, code, name) '
                             'VALUES(?,?,?,?,?,?,?)', (gid, p['port'], 0, p['character'], p['costume'], p['code'],
                                                        p['name']))
        combos = [
            (11, 1, 1, 2, ME, RIVAL, FOX, FALCO, 31, '2024-03-10T20:00:00Z', 200, 290, 10, 78, 68, 5, 6, 1, 1),
            (12, 1, 1, 2, ME, RIVAL, FOX, FALCO, 31, '2024-03-10T20:00:00Z', 500, 540, 20, 44, 24, 3, 3, 0, 0),
            (13, 2, 2, 1, OTHER, ME, MARTH, FOX, 32, '2024-04-02T20:00:00Z', 100, 180, 0, 90, 90, 4, 5, 1, 1),
        ]
        for row in combos:
            moves = [{'frame': row[10] + 10 * i, 'move_id': 9 + i, 'hits': 1, 'damage': 10} for i in range(row[15])]
            conn.execute('INSERT INTO combos(id, game_id, port, opp_port, code, opp_code, character, opp_character, '
                         'stage, start_at, start_frame, end_frame, start_percent, end_percent, damage, moves, hits, '
                         'did_kill, true_combo, opening_move, ending_move, moves_json) '
                         'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,9,10,?)', (*row, json.dumps(moves)))
        indexer.kv_set(conn, 'user_codes', [ME])
    conn.close()


def rpc(client, method, params=None):
    response = client.post('/api/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}})
    assert response.status_code == 200
    return response.get_json()


def call(client, name, arguments=None, *, error=False):
    answer = rpc(client, 'tools/call', {'name': name, 'arguments': arguments or {}})
    assert 'error' not in answer, answer
    result = answer['result']
    assert result['isError'] is error, result['content'][0]['text']
    return result


def payload(result):
    return json.loads(result['content'][0]['text'])


def said(result):
    return result['content'][0]['text']


# ------------------------------------------------------------------ listing and gates

def names(client):
    return {tool['name'] for tool in rpc(client, 'tools/list')['result']['tools']}


DATA = {'tracker_stats', 'tracker_games', 'tracker_game', 'tracker_deep_stats', 'tracker_combos', 'tracker_moments'}
COMBO_VIDEO = {'combo_video_projects', 'combo_video_project', 'combo_video_edit', 'combo_video_add_song',
               'combo_video_render', 'combo_video_frames', 'combo_video_hits', 'combo_video_song',
               'combo_video_positions', 'combo_video_preview'}


def test_the_families_are_listed_with_valid_schemas_and_read_only_hints(client):
    import jsonschema
    tools = {tool['name']: tool for tool in rpc(client, 'tools/list')['result']['tools']}
    assert DATA | COMBO_VIDEO <= set(tools)
    for name in DATA | COMBO_VIDEO:
        jsonschema.Draft7Validator.check_schema(tools[name]['inputSchema'])
        assert tools[name]['annotations']['readOnlyHint'] is (name in DATA | {
            'combo_video_projects', 'combo_video_project', 'combo_video_frames', 'combo_video_hits',
            'combo_video_song', 'combo_video_positions', 'combo_video_preview'}), name
    init = rpc(client, 'initialize', {'protocolVersion': '2025-06-18'})['result']['instructions']
    assert 'tracker_stats' in init and 'combo_video_edit' in init


def test_a_closed_gate_lists_and_runs_none_of_its_tools(client, monkeypatch):
    monkeypatch.setenv('NUCLEUS_COMBO_VIDEO', '0')
    assert DATA <= names(client) and not COMBO_VIDEO & names(client)
    assert 'Unknown tool' in said(call(client, 'combo_video_projects', error=True))
    monkeypatch.setenv('NUCLEUS_COMBO_VIDEO', '1')
    monkeypatch.setenv('NUCLEUS_RANDALL', '0')
    assert 'tracker_analysis' not in names(client) and COMBO_VIDEO <= names(client)
    monkeypatch.setenv('NUCLEUS_NUCLEOME', '0')
    assert not (DATA | COMBO_VIDEO) & names(client)
    assert 'Unknown tool' in said(call(client, 'tracker_stats', error=True))


def test_code_left_out_of_a_build_reads_as_a_closed_gate(client, monkeypatch):
    from core import gates
    monkeypatch.setattr(gates, 'present', lambda name: name not in ('combo_video', 'randall'))
    listed = names(client)
    assert DATA <= listed and not COMBO_VIDEO & listed and 'tracker_analysis' not in listed


@pytest.mark.slow
def test_the_server_imports_and_answers_without_combo_video_or_the_coach(tmp_path):
    """A build that leaves both out: their packages cannot be imported at all."""
    script = r'''
import json, os, sys
BLOCKED = ('tracker.video.combo_video', 'tracker.routes.combo_video', 'randall.coach', 'randall.routes.coach')
class LeftOut:
    def find_spec(self, name, path=None, target=None):
        if any(name == p or name.startswith(p + '.') for p in BLOCKED):
            raise ModuleNotFoundError(name, name=name)
sys.meta_path.insert(0, LeftOut())
from randall.mcp import server
from tracker.store import identity, indexer
identity.login_code = lambda: None
indexer.DB_PATH = os.path.join(sys.argv[1], 'nucleome.db')
listed = [t['name'] for t in server.tool_list()]
answer = server.call_tool('tracker_stats', {}, app=None)
print(json.dumps({'listed': listed, 'stats': answer['content'][0]['text'][:120]}))
'''
    env = {k: v for k, v in os.environ.items() if not k.startswith('NUCLEUS_') and k != 'PYTHONPATH'}
    env.update(NUCLEUS_COMBO_VIDEO='0', NUCLEUS_RANDALL='0', APPDATA=str(tmp_path), LOCALAPPDATA=str(tmp_path))
    done = subprocess.run([sys.executable, '-c', script, str(tmp_path)], cwd=str(BACKEND), env=env,
                          capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr[-2000:]
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert 'tracker_stats' in out['listed'] and not [n for n in out['listed'] if n.startswith('combo_video')]
    assert 'tracker_analysis' not in out['listed'] and 'connect codes' in out['stats']


# ------------------------------------------------------------------ the replay data

def test_tracker_stats_overview_and_breakdowns_with_filters(client):
    stats = payload(call(client, 'tracker_stats', {'group_by': 'matchup'}))
    assert stats['player_codes'] == [ME]
    assert stats['overview']['games'] == 3 and stats['overview']['wins'] == 2 and stats['overview']['losses'] == 1
    assert {row['character']: row['games'] for row in stats['matchup']} == {'Falco': 2, 'Marth': 1}
    fox = payload(call(client, 'tracker_stats', {'group_by': 'stage', 'character': 'fox'}))
    assert fox['filters'] == {'character': 'Fox'} and fox['overview']['games'] == 2
    assert {row['stage'] for row in fox['stage']} == {'Battlefield', 'Final Destination'}
    narrowed = payload(call(client, 'tracker_stats', {'opponent': 'opp#1', 'stage': 'BF', 'since': '2024-04'}))
    assert narrowed['overview']['games'] == 1 and narrowed['filters']['since'] == '2024-04-01'
    months = payload(call(client, 'tracker_stats', {'group_by': 'month', 'opponent_character': 'Marth'}))
    assert months['month'] == [{'month': '2024-04', 'games': 1, 'wins': 0, 'losses': 1, 'winrate': 0.0}]
    assert 'not a Melee character' in said(call(client, 'tracker_stats', {'character': 'Goku'}, error=True))
    assert 'Unknown arguments' in said(call(client, 'tracker_stats', {'ranked': True}, error=True))
    capped = payload(call(client, 'tracker_stats', {'group_by': 'matchup', 'limit': 1}))
    assert len(capped['matchup']) == 1 and 'not shown' in capped['cut']


def test_tracker_stats_without_an_identity_says_how_to_set_one(client):
    conn = indexer.connect()
    indexer.kv_set(conn, 'user_codes', [])
    conn.close()
    assert 'connect code' in said(call(client, 'tracker_stats', error=True))


def test_tracker_games_pages_and_tracker_game_in_full(client):
    games = payload(call(client, 'tracker_games', {'limit': 2}))
    assert games['total'] == 3 and [g['game_id'] for g in games['games']] == [3, 2] and 'offset 2' in games['more']
    loss = payload(call(client, 'tracker_games', {'result': 'loss'}))['games']
    assert [g['game_id'] for g in loss] == [2] and loss[0]['opponent']['code'] == OTHER
    assert loss[0]['player']['at_end'] == {'stocks': 0, 'percent': 0.0} and loss[0]['ended'] == 'GAME!'
    dated = payload(call(client, 'tracker_games', {'since': '2024-04-03', 'until': '2024-04-03'}))
    assert [g['game_id'] for g in dated['games']] == [3]
    game = payload(call(client, 'tracker_game', {'game_id': 1}))
    assert game['result'] == 'win' and game['stage'] == 'Battlefield' and game['opponent']['tag'] == 'opp'
    assert [c['combo_id'] for c in game['combos']] == [11, 12] and game['deep_stats'] is None
    assert 'path' not in json.dumps(game) and 'synthetic-1.slp' not in json.dumps(game)
    assert 'No game 99' in said(call(client, 'tracker_game', {'game_id': 99}, error=True))


def test_tracker_combos_both_roles_and_filters(client):
    mine = payload(call(client, 'tracker_combos', {'sort': 'damage'}))
    assert [c['combo_id'] for c in mine['combos']] == [11, 12]
    best = mine['combos'][0]
    assert best['killed'] and best['attacker']['character'] == 'Fox' and best['victim']['code'] == RIVAL
    assert best['start_frame'] == 200 and best['end_frame'] == 290 and best['move_list'][0] == 'dtilt'
    against = payload(call(client, 'tracker_combos', {'role': 'against_me', 'character': 'Fox'}))
    assert [c['combo_id'] for c in against['combos']] == [13]
    assert payload(call(client, 'tracker_combos', {'kills_only': True, 'min_damage': 70}))['total'] == 0


def test_tracker_combos_best_sort(client):
    """sort best is in the tool's enum and orders by the Combos tab's highlight score, with its reasons."""
    from tracker.combos import combo_index
    tool = next(t for t in rpc(client, 'tools/list')['result']['tools'] if t['name'] == 'tracker_combos')
    assert tool['inputSchema']['properties']['sort']['enum'][-1] == 'best'
    assert 'best' in tool['description']
    unranked = payload(call(client, 'tracker_combos', {'sort': 'best'}))
    assert 'not ranked yet' in unranked['note'] and 'score' not in unranked['combos'][0]
    assert jobs.run_inline(combo_index.RANK_KIND, combo_index._rank)['status'] == 'done'
    best = payload(call(client, 'tracker_combos', {'sort': 'best'}))
    assert [c['combo_id'] for c in best['combos']] == [11, 12] and 'note' not in best
    top = best['combos'][0]
    assert top['score'] > best['combos'][1]['score']
    assert top['why'].startswith('kill at 78%, 5 different moves')


def test_tracker_deep_stats_says_what_is_mined(client):
    answer = payload(call(client, 'tracker_deep_stats', {'character': 'Fox'}))
    assert answer['mined'] is False and answer['coverage']['total'] == 2 and 'Stats tab' in answer['note']


# ------------------------------------------------------------------ Combo Video

def make_project(client):
    made = payload(call(client, 'combo_video_edit', {'name': 'Highlights', 'ops': [
        {'op': 'add', 'combo_id': 11, 'lead_in': 30},
        {'op': 'add', 'game_id': 2, 'start_frame': 100, 'end_frame': 219, 'transition': 'wipeleft'},
        {'op': 'add', 'combo_id': 12, 'kind': 'custom', 'expr': 'if(gt(X,W*P),B,A)', 'frames': 30},
        {'op': 'add', 'game_id': 3, 'start_frame': 0, 'end_frame': 59, 'to': 'bin'},
    ]}))
    return made


def test_combo_video_edit_builds_a_timeline_the_editor_can_open(client):
    made = make_project(client)
    assert made['saved'] and made['version'] == 1 and len(made['added_clip_ids']) == 4
    clips = made['clips']
    assert [(c['start_frame'], c['end_frame']) for c in clips] == [(170, 290), (100, 219), (500, 540)]
    assert clips[0]['name'] == 'Fox vs Falco' and clips[0]['stage'] == 'Battlefield'
    assert clips[1]['transition_in'] == {'kind': 'wipeleft', 'label': 'Wipe left', 'frames': 24}
    assert clips[2]['transition_in']['expr'] == 'if(gt(X,W*P),B,A)' and clips[2]['starts_at_frame'] == 241
    assert [t['kind'] for t in made['transitions']] == ['wipeleft', 'custom']
    assert made['bin'][0]['game_id'] == 3 and made['total_frames'] == 121 + 120 + 41
    assert client.emitted[-1] == ('mcp_combo_video_changed', {'timeline_id': made['project_id'], 'version': 1,
                                                               'name': 'Highlights'})
    # what the editor reads back is the same project (its own GET route)
    saved = client.get(f"/api/nucleome/combo-video/timelines/{made['project_id']}").get_json()
    entries = saved['timeline']['entries']
    assert [e['transition'] for e in entries] == ['cut', 'wipeleft', 'custom']
    assert entries[2]['transition_frames'] == 30 and entries[2]['transition_expr'] == 'if(gt(X,W*P),B,A)'


def test_combo_video_edit_reorders_trims_dresses_and_refuses_with_nothing_saved(client):
    made = make_project(client)
    pid, ids = made['project_id'], [c['clip_id'] for c in made['clips']]
    edited = payload(call(client, 'combo_video_edit', {'project_id': pid, 'base_version': 1, 'ops': [
        {'op': 'move', 'clip': ids[2], 'position': 1},
        {'op': 'trim', 'clip': 2, 'start_frame': 180},
        {'op': 'transition', 'clip': 3, 'kind': 'crossfade', 'frames': 10},
        {'op': 'look', 'clip': 1, 'characters': {'Fox': 'blue-fox'}, 'stage': ''},
        {'op': 'project_look', 'stages': {'Battlefield': 'night-bf'}},
        {'op': 'music', 'volume': 60, 'offset': 1.5},
        {'op': 'duplicate', 'clip': 3},
        {'op': 'remove', 'clip': 4},
        {'op': 'rename', 'name': 'Highlights v2'},
    ]}))
    assert edited['version'] == 2 and edited['name'] == 'Highlights v2'
    assert [c['clip_id'] for c in edited['clips']] == [ids[2], ids[0], ids[1]]
    assert edited['clips'][1]['start_frame'] == 180
    assert edited['clips'][2]['transition_in'] == {'kind': 'crossfade', 'label': 'Crossfade', 'frames': 10}
    assert edited['clips'][0]['look'] == {'characters': {'Fox': 'blue-fox'}, 'stage': ''}
    assert edited['look'] == {'stages': {'Battlefield': 'night-bf'}} and edited['music']['volume'] == 60
    assert any('skin cannot be found' in w for w in edited['warnings'])
    for ops, words in (
            ([{'op': 'trim', 'clip': 1, 'end_frame': 5000}], 'can run from frame'),
            ([{'op': 'transition', 'clip': 1, 'kind': 'wipeleft'}], 'first clip has no transition'),
            ([{'op': 'transition', 'clip': 2, 'kind': 'custom', 'expr': "movie='x.mp4'"}], 'only use letters'),
            ([{'op': 'transition', 'clip': 2, 'kind': 'spin'}], 'invalid transition'),
            ([{'op': 'add', 'combo_id': 999}], 'No combo 999'),
            ([{'op': 'remove', 'clip': 9}], 'no clip at position 9'),
            ([{'op': 'song', 'song_id': 77}], 'song_id must be'),
            ([{'op': 'explode'}], 'op must be one of')):
        assert words in said(call(client, 'combo_video_edit', {'project_id': pid, 'ops': ops}, error=True)), ops
    assert payload(call(client, 'combo_video_project', {'project_id': pid}))['version'] == 2
    stale = said(call(client, 'combo_video_edit', {'project_id': pid, 'base_version': 1, 'ops': []}, error=True))
    assert 'changed since version 1' in stale


def test_combo_video_projects_songs_and_add_song(client, tmp_path):
    make_project(client)
    song = tmp_path / 'Theme.mp3'
    song.write_bytes(b'ID3 not really audio')
    added = payload(call(client, 'combo_video_add_song', {'path': str(song)}))
    assert added['name'] == 'Theme'
    listing = payload(call(client, 'combo_video_projects'))
    assert listing['projects'][0]['clips'] == 3 and listing['songs'][0]['song_id'] == added['song_id']
    assert {'kind': 'custom', 'label': 'Custom'} in listing['transitions'] and listing['text_overlays'] is False
    pid = listing['projects'][0]['project_id']
    assert payload(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [
        {'op': 'song', 'song_id': added['song_id']}]}))['song']['name'] == 'Theme'
    bad = tmp_path / 'notes.txt'
    bad.write_text('x')
    assert 'Songs can be' in said(call(client, 'combo_video_add_song', {'path': str(bad)}, error=True))
    assert 'network path' in said(call(client, 'combo_video_add_song', {'path': r'\\host\share\a.mp3'}, error=True))


def window(client, job_id, body):
    return client.post(f'/api/nucleome/combo-video/mcp-light/{job_id}', json=body)


def wait_claimable(job_id):
    for _ in range(100):
        if job_id in mcp_light._runs:
            return
        time.sleep(0.02)
    raise AssertionError('the export never waited for a window')


def test_a_light_render_is_drawn_by_the_window_and_followed_with_job_status(client):
    pid = make_project(client)['project_id']
    started = payload(call(client, 'combo_video_render', {'project_id': pid}))
    job_id = started['job_id']
    assert started['mode'] == 'light' and started['frames'] == 282
    wait_claimable(job_id)
    asked = [p for e, p in client.emitted if e == mcp_light.EVENT][-1]
    assert asked == {'job_id': job_id, 'timeline_id': pid, 'version': 1, 'frames': 282}
    assert window(client, job_id, {'state': 'progress', 'pct': 5, 'phase': 'encode'}).status_code == 409
    assert window(client, job_id, {'state': 'claim'}).get_json() == {'ok': True, 'stop': False}
    assert window(client, job_id, {'state': 'claim'}).status_code == 409          # one window draws it
    assert window(client, job_id, {'state': 'progress', 'pct': 40, 'phase': 'encode'}).status_code == 200
    out = client.tmp / 'recordings' / 'Highlights_light_1.mp4'
    assert window(client, job_id, {'state': 'done', 'path': str(client.tmp / 'elsewhere.mp4')}).status_code == 400
    out.parent.mkdir(parents=True)
    out.write_bytes(b'mp4')
    assert window(client, job_id, {'state': 'done', 'path': str(out)}).status_code == 200
    status = payload(call(client, 'job_status', {'job_id': job_id, 'wait_seconds': 10}))
    assert status['status'] == 'done' and status['output'] == str(out) and status['mode'] == 'light'


def test_a_light_render_with_no_window_fails_saying_so_and_a_cancel_stops_the_window(client, monkeypatch):
    pid = make_project(client)['project_id']
    monkeypatch.setattr(mcp_light, 'CLAIM_SECONDS', 0.3)
    job_id = payload(call(client, 'combo_video_render', {'project_id': pid, 'mode': 'light'}))['job_id']
    status = payload(call(client, 'job_status', {'job_id': job_id, 'wait_seconds': 10}))
    assert status['status'] == 'failed' and 'No Nucleus window took the quick export' in status['error']
    monkeypatch.setattr(mcp_light, 'CLAIM_SECONDS', 20)
    job_id = payload(call(client, 'combo_video_render', {'project_id': pid}))['job_id']
    wait_claimable(job_id)
    window(client, job_id, {'state': 'claim'})
    assert jobs.cancel(job_id)
    assert window(client, job_id, {'state': 'progress', 'pct': 50, 'phase': 'encode'}).get_json()['stop'] is True
    assert payload(call(client, 'job_status', {'job_id': job_id, 'wait_seconds': 10}))['status'] == 'cancelled'
    assert (mcp_light.CANCEL_EVENT, {'job_id': job_id}) in client.emitted
    status = payload(call(client, 'combo_video_render', {'project_id': pid, 'mode': 'light'}))
    wait_claimable(status['job_id'])
    window(client, status['job_id'], {'state': 'claim'})
    window(client, status['job_id'], {'state': 'error', 'error': 'No supported video codec'})
    failed = payload(call(client, 'job_status', {'job_id': status['job_id'], 'wait_seconds': 10}))
    assert failed['status'] == 'failed' and 'No supported video codec' in failed['error']


def test_a_real_render_runs_the_editors_export_and_a_clip_render_the_editors_clip_render(client, monkeypatch, tmp_path):
    pid = make_project(client)['project_id']
    started = []

    def fake_export(timeline_id, *, stored=None):
        started.append((timeline_id, stored['version']))
        return jobs.start(assemble.RENDER_KIND, lambda job: {'output': str(tmp_path / 'final.mp4')},
                          params={'timeline_id': timeline_id, 'clip_total': 3}), None
    monkeypatch.setattr(assemble, 'start_export', fake_export)
    job_id = payload(call(client, 'combo_video_render', {'project_id': pid, 'mode': 'real'}))['job_id']
    assert started == [(pid, 1)]
    status = payload(call(client, 'job_status', {'job_id': job_id, 'wait_seconds': 10}))
    assert status['mode'] == 'real' and status['status'] == 'done' and status['output'].endswith('final.mp4')
    asked = []
    monkeypatch.setattr(assemble, 'start_clip_render',
                        lambda timeline_id, entry, look, style=None: asked.append(entry['id']) or {'rendered': 'k' * 40})
    clip_id = payload(call(client, 'combo_video_project', {'project_id': pid}))['clips'][1]['clip_id']
    done = payload(call(client, 'combo_video_render', {'project_id': pid, 'mode': 'clip', 'clip': 2}))
    assert asked == [clip_id] and done['status'] == 'done' and done['job_id'].startswith('rendered-')
    assert payload(call(client, 'job_status', {'job_id': done['job_id']}))['status'] == 'done'
    assert 'no clips' in said(call(client, 'combo_video_render', {'project_id': payload(call(
        client, 'combo_video_edit', {'name': 'Empty'}))['project_id']}, error=True))


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg on PATH')
def test_frames_of_a_render_come_back_as_pictures_around_each_transition(client, monkeypatch, tmp_path):
    pid = make_project(client)['project_id']
    video = tmp_path / 'final.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=320x180:r=60', '-frames:v', '282',
                    '-pix_fmt', 'yuv420p', str(video)], check=True, timeout=120)
    monkeypatch.setattr(assemble, 'start_export', lambda timeline_id, *, stored=None: (jobs.start(
        assemble.RENDER_KIND, lambda job: {'output': str(video)}, params={'timeline_id': timeline_id}), None))
    job_id = payload(call(client, 'combo_video_render', {'project_id': pid, 'mode': 'real'}))['job_id']
    payload(call(client, 'job_status', {'job_id': job_id, 'wait_seconds': 10}))
    result = call(client, 'combo_video_frames', {'job_id': job_id, 'width': 320})
    shown = payload(result)
    images = [block for block in result['content'] if block['type'] == 'image']
    assert [p['frame'] for p in shown['pictures']] == [109, 121, 132, 226, 241, 255]
    assert len(images) == 6 and all(i['mimeType'] == 'image/jpeg' and i['data'] for i in images)
    asked = call(client, 'combo_video_frames', {'job_id': job_id, 'frames': [0, 281]})
    assert len([b for b in asked['content'] if b['type'] == 'image']) == 2
    assert 'from 0 to 281' in said(call(client, 'combo_video_frames', {'job_id': job_id, 'frames': [999]},
                                        error=True))


# ------------------------------------------------------------------ the coach's analyses

@needs('randall')
def test_tracker_analysis_runs_the_coachs_read_only_queries(client):
    tools = {tool['name']: tool for tool in rpc(client, 'tools/list')['result']['tools']}
    query = tools['tracker_analysis']['inputSchema']['properties']['query']['enum']
    assert 'punish_structure' in query and 'start_deep_analysis' not in query and 'queue_clips' not in query
    answer = payload(call(client, 'tracker_analysis', {'query': 'find_games', 'arguments': {'result': 'loss'}}))
    assert answer['query'] == 'find_games' and json.dumps(answer['result']).count('"game_id"') >= 1
    helped = payload(call(client, 'tracker_analysis', {'query': 'punish_structure', 'help': True}))
    assert 'opener' in helped['description'].lower()
    assert 'not bogus' in said(call(client, 'tracker_analysis', {
        'query': 'find_games', 'arguments': {'bogus': 1}}, error=True))
    assert 'needs matchup' in said(call(client, 'tracker_analysis', {'query': 'matchup_stats'}, error=True))


# ------------------------------------------------------------------ for a music-synced montage

def test_tracker_combos_by_kill_and_length(client):
    no_kill = payload(call(client, 'tracker_combos', {'killed': False}))
    assert [c['combo_id'] for c in no_kill['combos']] == [12] and 'Slippi replay frames' in no_kill['units']
    long_ones = payload(call(client, 'tracker_combos', {'min_seconds': 1.0, 'sort': 'duration'}))
    assert [c['combo_id'] for c in long_ones['combos']] == [11]          # 91 frames; combo 12 is 41
    short = payload(call(client, 'tracker_combos', {'max_seconds': 1.0}))
    assert [c['combo_id'] for c in short['combos']] == [12]
    assert payload(call(client, 'tracker_combos', {'kills_only': True}))['total'] == 1


def slippi_codes(monkeypatch):
    """Make the in-repo replay builder write connect codes the way Slippi does: Shift-JIS with a FULL-WIDTH hash
    ('ME\uff031'). peppi hands that back as written; the index folds it to 'ME#1'. A builder that wrote an ASCII
    '#' hid that tracker_moments matched no real replay (12-03)."""
    from tests.backend import test_game_trace as g
    plain = g._game_start

    def game_start(version, players, size, stage=31, teams=False):
        ev = bytearray(plain(version, players, size, stage, teams))
        for i, p in enumerate(players):
            off = 0x221 + 0xA * i
            ev[off:off + 10] = p['code'].replace('#', '\uff03').encode('shift_jis').ljust(10, bytes(1))
        return bytes(ev)
    monkeypatch.setattr(g, '_game_start', game_start)
    return g


def fixture_replay(tmp_path):
    """A real (synthetic) replay where the player taunts for 40 frames and respawns once."""
    from tests.backend.test_game_trace import INT_FALCO, INT_FOX, build_slp
    frames = []
    for f in range(-123, 600):
        mine = 264 if 100 <= f < 140 else 12 if 300 <= f < 330 else 14
        frames.append((f, {0: {'state': mine, 'internal': INT_FOX, 'x': float(f % 50)},
                           1: {'state': 14, 'internal': INT_FALCO, 'x': -10.0}}))
    path = tmp_path / 'taunts.slp'
    path.write_bytes(build_slp(frames, players=[{'char': FOX, 'code': ME, 'name': 'me'},
                                               {'char': FALCO, 'code': RIVAL, 'name': 'opp'}]))
    conn = indexer.connect()
    with conn:
        conn.execute('UPDATE games SET path=?, last_frame=599 WHERE id=1', (str(path),))
    conn.close()


def test_tracker_moments_finds_taunts_and_respawns_in_the_replays(client, tmp_path, monkeypatch):
    slippi_codes(monkeypatch)
    fixture_replay(tmp_path)
    found = payload(call(client, 'tracker_moments', {'character': 'Fox', 'kinds': ['taunt', 'respawn', 'game_end']}))
    by_kind = {(m['kind'], m['game_id']): m for m in found['moments']}
    assert by_kind[('taunt', 1)]['start_frame'] == 100 and by_kind[('taunt', 1)]['end_frame'] == 139
    assert by_kind[('taunt', 1)]['seconds'] == 0.67 and by_kind[('taunt', 1)]['opponent']['code'] == RIVAL
    assert (by_kind[('respawn', 1)]['start_frame'], by_kind[('respawn', 1)]['end_frame']) == (300, 329)
    assert by_kind[('game_end', 1)]['end_frame'] == 599                  # game 1 was a win
    # game 2 (also Fox) has no replay file here: it is said, not hidden
    assert found['games_read'] == 1 and found['games_skipped'][0]['game_id'] == 2
    assert 'Slippi replay frames' in found['units']
    shorter = payload(call(client, 'tracker_moments', {'character': 'Fox', 'kinds': ['taunt'], 'min_seconds': 1}))
    assert not [m for m in shorter['moments'] if m['kind'] == 'taunt']
    assert 'kinds must be' in said(call(client, 'tracker_moments', {'character': 'Fox', 'kinds': ['dance']},
                                        error=True))


def test_camera_song_by_path_and_exact_timing(client, tmp_path):
    song = tmp_path / 'wouldnt get far.mp3'
    song.write_bytes(b'not really audio')
    made = payload(call(client, 'combo_video_edit', {'name': 'Synced', 'ops': [
        {'op': 'add', 'game_id': 1, 'start_frame': 0, 'end_frame': 89,
         'camera': {'mode': 'fixed', 'start': {'zoom': 0.6, 'pan_y': 10}}},
        {'op': 'add', 'game_id': 2, 'start_frame': 100, 'end_frame': 159, 'kind': 'crossfade', 'frames': 20},
        {'op': 'camera', 'clip': 2, 'mode': 'move', 'start': {'zoom': 1.5}, 'end': {'zoom': 0.5, 'yaw': 30}},
        {'op': 'song', 'path': str(song)},
        {'op': 'music', 'offset': 12.5}]}))
    first, second = made['clips']
    assert first['camera'] == {'mode': 'fixed', 'start': {'zoom': 0.6, 'yaw': 0.0, 'pan_x': 0.0, 'pan_y': 10.0,
                                                          'lift': 0.0},
                               'end': {'zoom': 0.6, 'yaw': 0.0, 'pan_x': 0.0, 'pan_y': 10.0, 'lift': 0.0}}
    assert second['camera']['mode'] == 'move' and second['camera']['end']['yaw'] == 30.0
    assert (first['starts_at_frame'], first['ends_at_frame'], first['ends_at_seconds']) == (0, 89, 1.5)
    assert (second['starts_at_seconds'], second['ends_at_seconds']) == (1.5, 2.5) and made['seconds'] == 2.5
    cut, = made['transitions']
    assert (cut['cut_frame'], cut['blend_from_frame'], cut['blend_to_frame']) == (90, 80, 99)
    assert (cut['blend_from_seconds'], cut['blend_to_seconds']) == (1.333, 1.667)
    assert made['song']['name'] == 'wouldnt get far' and made['music']['offset'] == 12.5
    assert '12.5 s at video time 0' in made['timing']
    # the editor reads the camera back as it stores it
    entries = client.get(f"/api/nucleome/combo-video/timelines/{made['project_id']}").get_json()['timeline']['entries']
    assert entries[0]['camera']['mode'] == 'fixed' and entries[1]['camera']['start']['zoom'] == 1.5
    pid = made['project_id']
    for op, words in (({'op': 'camera', 'clip': 1, 'mode': 'fixed', 'start': {'zoom': 5}}, 'zoom must be a number from 0.3 to 3.0'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'fixed', 'start': {}, 'end': {'zoom': 2}}, 'only start'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'orbit'}, 'mode must be'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'move', 'start': {'roll': 3}}, 'unknown roll'),
                      ({'op': 'song', 'path': str(tmp_path / 'missing.mp3')}, 'No file'),
                      ({'op': 'song', 'path': str(song), 'song_id': 1}, 'not both')):
        assert words in said(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [op]}, error=True)), op
    back = payload(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [{'op': 'camera', 'clip': 1,
                                                                                  'mode': 'game'}]}))
    assert back['clips'][0]['camera'] == {'mode': 'game'}


def test_tracked_presets_a_freeze_and_the_project_style(client):
    made = payload(call(client, 'combo_video_edit', {'name': 'Tracked', 'ops': [
        {'op': 'add', 'game_id': 1, 'start_frame': 0, 'end_frame': 89,
         'camera': {'mode': 'follow', 'freeze': True}},
        {'op': 'add', 'game_id': 2, 'start_frame': 100, 'end_frame': 159},
        {'op': 'camera', 'clip': 2, 'mode': 'close', 'port': 2},
        {'op': 'camera_style', 'style': 'sweep'}]}))
    first, second = made['clips']
    frozen = camera.FREEZE_FRAMES
    assert first['camera'] == {'mode': 'follow', 'freeze': True, 'freeze_frames': frozen}
    assert second['camera'] == {'mode': 'close', 'port': 2}
    assert made['camera_style'] == 'sweep'
    # the freeze is part of the video's timing
    assert first['frames'] == 90 + frozen and second['starts_at_frame'] == 90 + frozen
    assert made['total_frames'] == 90 + frozen + 60
    stored = client.get(f"/api/nucleome/combo-video/timelines/{made['project_id']}").get_json()['timeline']
    assert stored['camera_style'] == 'sweep' and stored['entries'][0]['camera'] == {'mode': 'follow', 'freeze': True}
    pid = made['project_id']
    back = payload(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [{'op': 'camera', 'clip': 2}]}))
    assert back['clips'][1]['camera'] == {'mode': 'default', 'renders_with': 'sweep'}
    for op, words in (({'op': 'camera', 'clip': 1, 'mode': 'fixed', 'start': {'zoom': 0.5}, 'freeze': True},
                       'freeze go with a tracked preset'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'follow', 'start': {'zoom': 0.5}}, 'takes no start'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'follow', 'port': 7}, 'port'),
                      ({'op': 'camera_style', 'style': 'orbit'}, 'style must be one of')):
        assert words in said(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [op]}, error=True)), op


def test_a_camera_path_by_keyframes(client):
    keys = [{'frame': 60, 'x': 30, 'distance': 90, 'yaw': 20}, {'frame': 0, 'x': -30, 'y': 25, 'fov': 40},
            {'frame': 89, 'pitch': 30}]
    made = payload(call(client, 'combo_video_edit', {'name': 'Path', 'ops': [
        {'op': 'add', 'game_id': 1, 'start_frame': 0, 'end_frame': 89, 'camera': {'mode': 'path', 'keyframes': keys}},
        {'op': 'add', 'game_id': 2, 'start_frame': 100, 'end_frame': 159},
        {'op': 'camera', 'clip': 2, 'mode': 'path', 'keyframes': [{'frame': 120}]}]}))
    first, second = made['clips']
    assert first['camera']['mode'] == 'path' and first['frames'] == 90        # no freeze: same length
    assert [k['frame'] for k in first['camera']['keyframes']] == [0, 60, 89]   # sorted, omitted keys default
    assert first['camera']['keyframes'][0] == {'frame': 0, 'x': -30.0, 'y': 25.0, 'distance': 140.0, 'yaw': 0.0,
                                               'pitch': 8.0, 'fov': 40.0}
    assert second['camera'] == {'mode': 'path', 'keyframes': [
        {'frame': 120, 'x': 0.0, 'y': 20.0, 'distance': 140.0, 'yaw': 0.0, 'pitch': 8.0, 'fov': 34.0}]}
    stored = client.get(f"/api/nucleome/combo-video/timelines/{made['project_id']}").get_json()['timeline']
    assert stored['entries'][0]['camera'] == first['camera']                # the editor opens what the AI set
    pid = made['project_id']
    for op, words in (({'op': 'camera', 'clip': 1, 'mode': 'path'}, 'list of 1 to 64'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5, 'fov': 120}]},
                       'fov must be a number from 10.0 to 90.0'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'x': 3}]}, 'whole replay frame'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5}, {'frame': 5}]},
                       'two keyframes at frame 5'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5, 'roll': 1}]},
                       'unknown roll'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5}], 'start': {}},
                       'takes no start'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'move', 'keyframes': [{'frame': 5}]},
                       'keyframes go with mode "path"')):
        assert words in said(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [op]}, error=True)), op


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg on PATH')
def test_frames_at_given_video_times(client, monkeypatch, tmp_path):
    pid = make_project(client)['project_id']
    video = tmp_path / 'final.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=320x180:r=60', '-frames:v', '282',
                    '-pix_fmt', 'yuv420p', str(video)], check=True, timeout=120)
    monkeypatch.setattr(assemble, 'start_export', lambda timeline_id, *, stored=None: (jobs.start(
        assemble.RENDER_KIND, lambda job: {'output': str(video)}, params={'timeline_id': timeline_id}), None))
    job_id = payload(call(client, 'combo_video_render', {'project_id': pid, 'mode': 'real'}))['job_id']
    payload(call(client, 'job_status', {'job_id': job_id, 'wait_seconds': 10}))
    result = call(client, 'combo_video_frames', {'job_id': job_id, 'seconds': [0, 2.0, 4.6]})
    assert [(p['frame'], p['seconds']) for p in payload(result)['pictures']] == [(0, 0.0), (120, 2.0), (276, 4.6)]
    assert len([b for b in result['content'] if b['type'] == 'image']) == 3
    assert '4.700 s' in said(call(client, 'combo_video_frames', {'job_id': job_id, 'seconds': [9]}, error=True))


def test_tracker_moments_reads_a_replay_written_the_way_slippi_writes_it(client, tmp_path, monkeypatch):
    """Indexed by the real indexer, the player on port 2 and the codes in Shift-JIS with Slippi's full-width hash:
    the entrance every game opens with, the taunt and the respawn are all found, and no game is skipped for its
    code. Before 12-03 GameTrace.port_of_code compared peppi's raw 'ME\uff031' with the index's 'ME#1', so every
    real replay was skipped and only game_end (no parse) ever came back."""
    g = slippi_codes(monkeypatch)
    ENTRY, ENTRY_END, WAIT, TAUNT, REBIRTH = 322, 324, 14, 264, 12

    def mine(f):
        return (ENTRY if f < -90 else ENTRY_END if f < -60 else TAUNT if 100 <= f < 140
                else REBIRTH if 300 <= f < 330 else WAIT)
    frames = [(f, {0: {'state': ENTRY if f < -60 else 20, 'internal': g.INT_MARTH, 'x': 5.0},
                   1: {'state': mine(f), 'internal': g.INT_FOX, 'x': -5.0}}) for f in range(-123, 400)]
    path = tmp_path / 'Game_slippi_encoded.slp'
    path.write_bytes(g.build_slp(frames, players=[{'char': MARTH, 'code': RIVAL, 'name': 'opp'},
                                                  {'char': FOX, 'code': ME, 'name': 'me'}]))
    parsed, error = indexer.parse_for_index(str(path))
    assert error is None and [p['code'] for p in parsed['players']] == [RIVAL, ME]     # folded by the index
    conn = indexer.connect()
    with conn:
        parsed['start_at'] = '2026-12-01T20:00:00Z'      # the builder writes no metadata; a date keeps it apart
        indexer._upsert_game(conn, str(path), path.stat().st_mtime, path.stat().st_size, parsed)
    conn.close()
    from tracker.store.game_trace import load_trace
    trace = load_trace(str(path))
    assert trace.players[1].netplay.code == 'ME\uff031'                            # peppi keeps Slippi's hash
    assert trace.port_of_code({ME}) == 1 and trace.index_of_port(2) == 1

    found = payload(call(client, 'tracker_moments', {'character': 'Fox', 'since': '2026-12',
                                                     'kinds': ['entrance', 'taunt', 'respawn', 'idle']}))
    spans = {(m['kind'], m['start_frame'], m['end_frame']) for m in found['moments']}
    assert {('entrance', -123, -61), ('taunt', 100, 139), ('respawn', 300, 329)} <= spans
    assert ('idle', -60, 99) in spans and found['games_read'] == 1
    assert found['games_skipped_count'] == 0 and found['games_skipped'] == []


def test_speed_cut_after_the_last_hit_effects_beats_and_sync_over_mcp(client, monkeypatch, tmp_path):
    from tracker.video.combo_video import hits
    conn = indexer.connect()
    with conn:
        for gid in (1, 2, 3):
            (tmp_path / f'game{gid}.slp').write_bytes(b'slp')
            conn.execute('UPDATE games SET path=? WHERE id=?', (str(tmp_path / f'game{gid}.slp'), gid))
    conn.close()
    hit = {'player': 1, 'opponent': 2, 'hits': [{'frame': 220, 'damage': 9.0}, {'frame': 260, 'damage': 14.0}],
           'last_hit': 260, 'killed': True, 'death_frame': 300,
           'impacts': [{'frame': 220, 'strength': 0.71}, {'frame': 260, 'strength': 1.0}]}
    none = {'player': 1, 'opponent': 2, 'hits': [], 'last_hit': None, 'killed': False, 'death_frame': None,
            'impacts': []}
    monkeypatch.setattr(hits, 'of_clip', lambda _r, entry, _p: hit if entry['game_id'] == 1 else none)
    made = payload(call(client, 'combo_video_edit', {'name': 'Round two', 'ops': [
        {'op': 'add', 'game_id': 1, 'start_frame': 200, 'end_frame': 400},
        {'op': 'add', 'game_id': 2, 'start_frame': 100, 'end_frame': 219},
        {'op': 'speed', 'clip': 1, 'speed': 0.5},
        {'op': 'cut_after_hit', 'clip': 1},
        {'op': 'effects', 'clip': 1, 'intensity': 'strong'},
        {'op': 'effects', 'intensity': 'subtle'}]}))
    first, second = made['clips']
    assert (first['end_frame'], first['cut_after_hit'], first['speed']) == (294, 34, 0.5)
    assert first['frames'] == 190 and second['starts_at_frame'] == 190      # 95 replay frames at half speed
    assert first['effects'] == 'strong' and second['effects'] == {'mode': 'default', 'renders_with': 'subtle'}
    assert made['effects'] == 'subtle' and made['beat_sync'] is False
    pid = made['project_id']
    every = payload(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [{'op': 'cut_after_hit', 'after': 20}]}))
    assert every['clips'][0]['end_frame'] == 280 and any('no hit to cut after' in w for w in every['warnings'])
    found = payload(call(client, 'combo_video_hits', {'project_id': pid, 'clip': 1}))['clips'][0]
    assert found['last_hit'] == 260 and found['killed'] and found['death_frame'] == 300
    assert found['last_hit_at'] == {'video_frame': 120, 'seconds': 2.0} and found['frames_after_last_hit'] == 20
    assert found['opponent']['character'] == 'Falco' and found['impacts'][0]['video_frame'] == 40

    # a song with beats every half second from 0.1 s: the sync puts both hits on beats
    analysis = {'v': 1, 'seconds': 30.0, 'tempo': 120.0, 'beats': [0.1 + i * 0.5 for i in range(60)]}
    monkeypatch.setattr(store, 'song_analysis', lambda _song, compute=True: analysis)
    track = tmp_path / 'Beat.mp3'
    track.write_bytes(b'ID3 not really audio')
    synced = payload(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [
        {'op': 'song', 'path': str(track)}, {'op': 'beat_sync', 'on': True}]}))
    assert synced['beat_sync'] is True and synced['song']['tempo'] == 120.0 and synced['song']['beats'] == 60
    assert synced['clips'][0]['beat_sync_warp'] == [[200, 1.111], [220, 0.889], [260, 1.0]]
    landed = payload(call(client, 'combo_video_hits', {'project_id': pid, 'clip': 1}))['clips'][0]
    assert [h['video_frame'] for h in landed['impacts']] == [36, 126]          # 0.6 s and 2.1 s: beats
    beats = payload(call(client, 'combo_video_song', {'song_id': synced['song']['song_id'], 'project_id': pid,
                                                      'to_seconds': 2.0}))
    assert beats['beats'] == [0.1, 0.6, 1.1, 1.6] and beats['video']['beat_frames'][:2] == [6, 36]
    for op, words in (({'op': 'speed', 'clip': 1, 'speed': 3}, 'speed must be'),
                      ({'op': 'cut_after_hit', 'clip': 2}, 'no hit on the opponent'),
                      ({'op': 'effects', 'intensity': 'default'}, 'for the project'),
                      ({'op': 'beat_sync'}, 'on: true or false')):
        assert words in said(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [op]}, error=True)), op


def test_hits_of_a_bad_replay_and_bad_arguments_are_said_for_what_they_are(client, monkeypatch, tmp_path):
    from tracker.video.combo_video import hits
    conn = indexer.connect()
    with conn:
        for gid in (1, 2):
            (tmp_path / f'game{gid}.slp').write_bytes(b'slp')
            conn.execute('UPDATE games SET path=? WHERE id=?', (str(tmp_path / f'game{gid}.slp'), gid))
    conn.close()
    good = {'player': 1, 'opponent': 2, 'hits': [{'frame': 220, 'damage': 9.0}], 'last_hit': 220, 'killed': False,
            'death_frame': None, 'impacts': [{'frame': 220, 'strength': 0.9}]}

    def of_clip(_replay, entry, _port):
        if entry['game_id'] == 2:
            raise ValueError('not a Slippi replay')
        return good

    monkeypatch.setattr(hits, 'of_clip', of_clip)
    pid = payload(call(client, 'combo_video_edit', {'name': 'Bad replay', 'ops': [
        {'op': 'add', 'game_id': 1, 'start_frame': 200, 'end_frame': 300},
        {'op': 'add', 'game_id': 2, 'start_frame': 100, 'end_frame': 219}]}))['project_id']
    first, second = payload(call(client, 'combo_video_hits', {'project_id': pid}))['clips']
    assert first['last_hit'] == 220 and 'error' not in first
    assert 'could not be read' in second['error'] and 'last_hit' not in second
    assert 'after must be a whole number' in said(call(client, 'combo_video_edit', {'project_id': pid, 'ops': [
        {'op': 'cut_after_hit', 'clip': 1, 'after': None}]}, error=True))
    monkeypatch.setattr(store, 'song_analysis', lambda _song, compute=True: {'v': 1, 'beats': [0.5, 1.0],
                                                                             'tempo': 120.0, 'seconds': 2.0})
    track = tmp_path / 'Beat.mp3'
    track.write_bytes(b'ID3 not really audio')
    song_id = payload(call(client, 'combo_video_add_song', {'path': str(track)}))['song_id']
    assert 'before from_seconds' in said(call(client, 'combo_video_song', {
        'song_id': song_id, 'from_seconds': 5, 'to_seconds': 2}, error=True))
    # JSON has no infinity, but Python's reader takes one: refused, not compared
    assert 'number of seconds' in said(call(client, 'combo_video_song', {
        'song_id': song_id, 'to_seconds': float('inf')}, error=True))


def chase_replay(tmp_path):
    """A synthetic replay (game 1, Battlefield): Fox runs right a unit a frame from x -60, Falco stands at x 20
    until Fox's fair (attack id 14) hits it at frame 120 (12%) and its up-B (20) at 160 (15%); Falco is dead from
    frame 200 off the right side (DeadRight)."""
    from tests.backend.test_game_trace import INT_FALCO, INT_FOX, build_slp
    frames = []
    for f in range(-123, 400):
        pct = 0 if f < 120 else 12 if f < 160 else 27
        attack = 14 if 120 <= f < 160 else 20 if f >= 160 else 0
        frames.append((f, {0: {'state': 14, 'internal': INT_FOX, 'x': -60.0 + max(0, f), 'lastatk': attack},
                           1: {'state': 2 if f >= 200 else 14, 'internal': INT_FALCO, 'x': 20.0, 'pct': pct,
                               'facing': -1.0}}))
    path = tmp_path / 'chase.slp'
    path.write_bytes(build_slp(frames, players=[{'char': FOX, 'code': ME, 'name': 'me'},
                                               {'char': FALCO, 'code': RIVAL, 'name': 'opp'}]))
    conn = indexer.connect()
    with conn:
        conn.execute('UPDATE games SET path=?, last_frame=399 WHERE id=1', (str(path),))
    conn.close()


def test_aiming_a_path_camera_with_positions_fits_follows_warnings_and_a_preview(client, tmp_path):
    import base64
    chase_replay(tmp_path)
    seen = payload(call(client, 'combo_video_positions', {'game_id': 1, 'start_frame': 100, 'end_frame': 130,
                                                          'step': 10}))
    assert seen['frames'] == [100, 110, 120, 130] and seen['stage']['name'] == 'Battlefield'
    assert {'kind': 'platform', 'from': [-18.8, 54.4], 'to': [18.8, 54.4]} in seen['stage']['lines']
    assert seen['stage']['blast_zones'] == {'left': -224.0, 'right': 224.0, 'top': 200.0, 'bottom': -108.8}
    fox, falco = seen['fighters']
    assert fox['character'] == 'Fox' and fox['x'] == [40.0, 50.0, 60.0, 70.0] and fox['action'][0] == 'Wait'
    assert falco['facing'] == [-1] * 4 and falco['alive'] == [True] * 4 and falco['percent'][2] == 12.0
    assert 'not inside the replay' in said(call(client, 'combo_video_positions', {'game_id': 1, 'start_frame': 300,
                                                                                  'end_frame': 450}, error=True))
    every = payload(call(client, 'combo_video_positions', {'game_id': 1, 'start_frame': -123, 'end_frame': 399}))
    assert len(every['frames']) == 523 and every['me'] == 1 and every['opponent'] == 2

    made = payload(call(client, 'combo_video_edit', {'name': 'Aimed', 'ops': [
        {'op': 'add', 'game_id': 1, 'start_frame': 90, 'end_frame': 210, 'camera': {'mode': 'path', 'keyframes': [
            {'frame': 90, 'fit': 'both', 'fill': 0.7, 'yaw': -15, 'pitch': 10},
            {'frame': 150, 'x': 'me', 'y': 'me', 'distance': 60, 'pitch': 5},
            {'frame': 210, 'x': 300, 'y': 20, 'distance': 40}]}}]}))
    framed = made['framing'][0]
    assert framed['position'] == 1 and (framed['me'], framed['opponent']) == (1, 2)
    solved = framed['solved'][0]
    assert solved['frame'] == 90 and solved['reached'] == pytest.approx(0.7, abs=0.01)
    stored = made['clips'][0]['camera']['keyframes']
    assert stored[0]['fit'] == 'both' and stored[0]['x'] == solved['x'] and stored[1]['x'] == 'me'
    # the last keyframe looks far right, close: both fighters leave the picture there (warned, not refused)
    outside = [w for w in framed['warnings'] if w['kind'] == 'outside']
    assert outside and all(w['to'] <= 210 for w in outside) and made['saved']

    shown = call(client, 'combo_video_preview', {'project_id': made['project_id'], 'clip': 1, 'count': 3,
                                                 'width': 240})
    picture = [part for part in shown['content'] if part['type'] == 'image'][0]
    assert base64.b64decode(picture['data'])[:4] == b'\x89PNG' and picture['mimeType'] == 'image/png'
    told = payload(shown)
    assert [f['frame'] for f in told['frames']] == [90, 150, 210] and told['warnings'] == framed['warnings']
    me_box = told['frames'][1]['fighter_boxes']['P1']                 # x follows Fox's middle: centred on it
    assert (me_box[0] + me_box[2]) / 2 == pytest.approx(0, abs=0.05)
    trial = payload(call(client, 'combo_video_preview', {'project_id': made['project_id'], 'clip': 1, 'frames': [120],
                                                         'camera': {'mode': 'path', 'keyframes': [
                                                             {'frame': 120, 'fit': 'opponent', 'fill': 0.4}]}}))
    assert trial['solved'][0]['fit'] == 'opponent' and trial['keyframes'][0]['fit'] == 'opponent'
    for op, words in (({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5, 'fit': 'both', 'x': 3}]},
                       'leave out x'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5, 'x': 'everyone'}]},
                       '"me" or "opponent" or "both"'),
                      ({'op': 'camera', 'clip': 1, 'mode': 'path', 'keyframes': [{'frame': 5, 'fill': 0.5}]},
                       'fill go with fit')):
        assert words in said(call(client, 'combo_video_edit', {'project_id': made['project_id'], 'ops': [op]},
                                  error=True)), op

    hit_list = payload(call(client, 'combo_video_hits', {'project_id': made['project_id'], 'clip': 1}))['clips'][0]
    assert [(h['frame'], h['move']) for h in hit_list['hits']] == [(120, 'fair'), (160, 'up-B')]
    assert hit_list['kill'] == {'direction': 'right', 'blast_frame': 200, 'move': 'up-B'}
