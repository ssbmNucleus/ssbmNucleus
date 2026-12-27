"""The Combos tab's Best sort: the highlight score (tracker/combos/highlight.py), the job that ranks combos stored
before it, and the sorted list. Everything here is made up; no replay or app data is read."""
import json
import struct

import pytest

from core import jobs
from tracker.combos import combo_index, highlight
from tracker.store import indexer
from tracker.store.slp_meta import CMD_POST_FRAME, HEADER

UTILT, FSMASH, NAIR, FAIR, BAIR, UAIR, DAIR, SHINE = 8, 10, 13, 14, 15, 16, 17, 21
JAB, PUMMEL, BTHROW, UTHROW, CARGO_UTHROW = 2, 52, 54, 55, 59
VARIED = [UTILT, UAIR, NAIR, FAIR, BAIR, DAIR]


def combo(moves, *, gap=30, start=0.0, damage=60.0, **fields):
    """A combo as the index stores it, one move every `gap` frames."""
    return {'moves_list': [{'frame': 1000 + gap * i, 'move_id': m, 'hits': 1, 'damage': 10.0}
                           for i, m in enumerate(moves)],
            'did_kill': False, 'true_combo': False, 'cpu': False, 'damage': damage,
            'start_percent': start, 'end_percent': start + damage, **fields}


def score(moves, **kw):
    return highlight.score_combo(combo(moves, **kw))[0]


def why(moves, **kw):
    return highlight.score_combo(combo(moves, **kw))[1]


# ------------------------------------------------------------------ what the owner calls a good combo

def test_a_zero_to_death_beats_a_throw_chain_that_did_more_damage():
    assert score(VARIED, did_kill=True) > score([BTHROW] * 8, damage=120.0, did_kill=True)
    assert why(VARIED, did_kill=True) == ['zero-to-death', '6 different moves', 'fast']
    assert why(VARIED, start=30.0, did_kill=True)[0] == 'kill at 90%'
    assert why([UTILT, NAIR, FAIR], start=30.0, damage=20.0, did_kill=True)[0] == 'early kill at 50%'


def test_a_tight_string_without_a_kill_is_good_and_two_hits_are_not():
    string = score(VARIED, true_combo=True)
    assert string > score([NAIR, FSMASH], did_kill=True, damage=40.0)
    assert string > score([UTILT, UAIR, NAIR, FAIR], did_kill=True, start=60.0)
    assert string < score(VARIED, true_combo=True, did_kill=True)
    assert string > score(VARIED, gap=150)                    # the same moves, slow and escapable


def test_throws_and_ground_moves_over_and_over_cost_and_aerials_do_not():
    nairs = score([NAIR] * 4)
    assert nairs > score([UTILT] * 4) > score([UTHROW] * 4)
    assert score([UTHROW] * 4) == score([CARGO_UTHROW] * 4)   # Donkey Kong's cargo throws are throws
    assert not any('same move' in reason for reason in why([UAIR] * 6))
    assert 'same move x4' in why([UTILT] * 4) and '4 throws' in why([UTHROW] * 4)
    # shine, dair, shine, dair, shine is a pillar combo, not one move over and over
    assert not any('same move' in reason for reason in why([SHINE, DAIR] * 4))
    # pummels are not moves
    assert score([PUMMEL, BTHROW, PUMMEL, UAIR]) == score([BTHROW, UAIR], gap=60)
    assert score([PUMMEL] * 9) < score([NAIR]) and why([PUMMEL] * 9) == ['only pummels']


def test_a_zero_to_death_on_a_cpu_is_worth_less_than_the_same_string_on_a_person():
    assert score(VARIED, did_kill=True, cpu=True) < score(VARIED)
    assert why(VARIED, did_kill=True, cpu=True)[-1] == 'CPU'


# ------------------------------------------------------------------ from the replay to the list

HIT, FALL, UP_B, DEAD, WAIT, SWING = 0x50, 0x1D, 0x160, 0x00, 0x0E, 0x41


def _replay(path, after):
    """Player 1 hits player 2 with four aerials, then `after`: player 2's (state, in hitstun, stocks) per frame."""
    rows = [(WAIT, False, 4)] * 10 + [(HIT, True, 4)] * 90 + after
    events = b''
    for f, (state, stunned, stocks) in enumerate(rows):
        hits = min(4, max(0, (f - 10) // 20 + 1))
        swinging = f in (10, 30, 50, 70)
        for port in (0, 1):
            ev = bytearray(0x2F)
            struct.pack_into('>iB', ev, 0, f, port)
            struct.pack_into('>H', ev, 0x7, state if port else SWING if swinging else WAIT)
            struct.pack_into('>f', ev, 0x15, 12.0 * hits if port else 0.0)
            ev[0x1D] = 0 if port else (NAIR, UAIR, FAIR, BAIR)[max(hits - 1, 0)]
            ev[0x1F], ev[0x20], ev[0x28] = 0 if port else 6, stocks if port else 4, 2 if port and stunned else 0
            events += bytes([CMD_POST_FRAME]) + bytes(ev)
    raw = bytes([0x35, 4, CMD_POST_FRAME]) + struct.pack('>H', 0x2F) + events
    path.write_bytes(HEADER + struct.pack('>i', len(raw)) + raw)
    return str(path)


def _game(conn, gid, *, cpu=False):
    players = [{'port': 1, 'type': 0, 'character': 2, 'code': 'ME#1'},
               {'port': 2, 'type': int(cpu), 'character': 20, 'code': None if cpu else 'OPP#1'}]
    conn.execute('INSERT INTO games(id, path, mtime, size, stage, is_teams, players) VALUES(?,?,1,1,31,0,?)',
                 (gid, f'synthetic-{gid}.slp', json.dumps(players)))
    for p in players:
        conn.execute('INSERT INTO game_players(game_id, port, type, character, code) VALUES(?,?,?,?,?)',
                     (gid, p['port'], p['type'], p['character'], p['code']))
    return conn.execute('SELECT * FROM games WHERE id = ?', (gid,)).fetchone()


def _best(conn, **kw):
    return combo_index.query_combos(conn, ['ME#1'], mine='me', sort='best', **kw)['combos']


@pytest.fixture
def conn():
    db = indexer.connect()
    yield db
    db.close()


def test_only_an_opponent_who_dies_from_the_hit_is_a_kill(conn, tmp_path):
    died = [(HIT, True, 4)] * 20 + [(DEAD, False, 3)] * 60
    failed_recovery = [(FALL, False, 4)] * 40 + [(UP_B, False, 4)] * 60 + [(DEAD, False, 3)] * 60
    lived = [(FALL, False, 4)] * 40 + [(WAIT, False, 4)] * 120
    for gid, after in enumerate((died, failed_recovery, lived), 1):
        combos = combo_index.extract_combos(_replay(tmp_path / f'{gid}.slp', after), [1, 2])
        combo_index._store_game_combos(conn, _game(conn, gid), combos)
    listed = {c['game']['id']: (c['score'], c['score_why']) for c in _best(conn)}
    assert listed[1][0] > listed[2][0] and listed[1][1].startswith('zero-to-death')
    assert listed[2] == listed[3] and 'kill' not in listed[2][1]


def _store(conn, game, moves, **fields):
    c = combo(moves, **fields)
    combo_index._store_game_combos(conn, game, [
        {**c, 'moves': c['moves_list'], 'port': 1, 'opp_port': 2, 'start_frame': 1000, 'end_frame': 2000}])


def _rank_now():
    record = jobs.run_inline(combo_index.RANK_KIND, combo_index._rank)
    assert record['status'] == 'done', record
    return record['result']['done']


def test_combos_stored_before_the_score_are_ranked_from_their_columns_once(conn, monkeypatch):
    for gid, (moves, cpu) in enumerate([(VARIED, False), ([NAIR, FAIR], False), (VARIED, True)], 1):
        _store(conn, _game(conn, gid, cpu=cpu), moves, did_kill=True)
    stored = [r[0] for r in conn.execute('SELECT score FROM combos ORDER BY id')]
    assert None not in stored
    conn.execute('ALTER TABLE combos DROP COLUMN score')            # the store an older version left
    indexer._init_schema(conn)
    assert [r[0] for r in conn.execute('SELECT combos_at FROM games')] == [1, 1, 1]     # no replay is read again
    assert [r[0] for r in conn.execute('SELECT score FROM combos')] == [None] * 3

    started = []
    monkeypatch.setattr(jobs, 'start', lambda kind, fn, **kw: started.append(kind))
    combo_index.ensure_ranked(conn)
    assert started == ['combo_rank'] and _rank_now() == 3
    assert [r[0] for r in conn.execute('SELECT score FROM combos ORDER BY id')] == stored
    combo_index.ensure_ranked(conn)
    assert len(started) == 1
    monkeypatch.setattr(highlight, 'SCORE_VERSION', highlight.SCORE_VERSION + 1)       # the weights changed
    combo_index.ensure_ranked(conn)
    assert len(started) == 2


def test_best_lists_unranked_combos_last_both_ways(conn):
    for gid, moves in enumerate(([UTILT] * 4, VARIED, [UTHROW] * 4, VARIED), 1):
        _store(conn, _game(conn, gid), moves)
    conn.execute('UPDATE combos SET score = NULL WHERE game_id = 4')
    assert [c['game']['id'] for c in _best(conn)] == [2, 1, 3, 4]
    assert [c['game']['id'] for c in _best(conn, direction='asc')] == [3, 1, 2, 4]
    assert _best(conn)[-1]['score'] is None
    recent = combo_index.query_combos(conn, ['ME#1'], mine='me')['combos']
    assert 'score' not in recent[0] and 'score_why' not in recent[0]
