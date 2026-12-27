"""The Tracker's replay data as read-only tools for the user's own AI (docs/dev/APP_MCP.md "Tracker").

Every tool reads what the Tracker already computed, through the code its own pages use: the Stats tab's
``aggregate.compute_stats``, the Replays browser's ``indexer.query_games``, the Combos tab's
``combo_index.query_combos`` and the deep stats pack (``deep_stats.build_player_pack``). Nothing is written,
nothing is mined or scanned here, and nothing leaves this computer. Opponents' tags and connect codes come from
the user's own replays and are returned as the app shows them.

There is no raw SQL tool on purpose: the Tracker's database (nucleome.db) also keeps the cloud vault's sign-in
token and the replay files' paths, so a query tool could read them out; these tools never return either.

Who "the player" is: the connect codes the Tracker counts as the user (Settings > Replays), as on the Stats tab.
The index does not record whether a game was ranked or unranked, so that is not a filter.
"""
import json

from . import common
from .common import allowed, capped, char_id, char_name, choice, day, integer, number, stage_id, stage_name, text

#: kind -> (motion state names, the default shortest run in frames); taunts are per character (_states)
MOMENT_KINDS = {
    'taunt': ((), 15), 'respawn': (('Rebirth', 'RebirthWait'), 15), 'entrance': (('Entry', 'EntryStart', 'EntryEnd'), 15),
    'idle': (('Wait',), 30), 'ledge': (('CliffWait',), 30), 'shield': (('GuardOn', 'Guard', 'GuardOff'), 30),
    'crouch': (('Squat', 'SquatWait'), 30),
}
GAME_END_FRAMES = 180
MOMENT_SECONDS = 30.0
GROUPS = ('overview', 'character', 'matchup', 'stage', 'opponent', 'month', 'session', 'time_of_day', 'quits')
SORTS = ('recent', 'damage', 'moves', 'start_percent', 'duration', 'best')
METRIC_GLOSSARY = {
    'openings_per_min': 'neutral: openings won per minute', 'neutral_wins_pct': 'neutral: share of neutral exchanges won',
    'center_control': 'neutral: share of time nearer the centre', 'corner_pct': 'neutral: share of time cornered',
    'dmg_per_conv': 'punish: damage per opening', 'one_hit_pct': 'punish: openings that stayed one hit',
    'kill_conv_pct': 'punish: openings that took a stock', 'avg_death_pct': 'defence: percent at death',
    'deaths_per_min': 'defence: stocks lost per minute', 'dmg_taken_per_min': 'defence: damage taken per minute',
    'tech_rate': 'defence: techs made', 'lc_rate': 'tech skill: L-cancel rate', 'wd_per_min': 'wavedashes per minute',
    'apm': 'actions per minute',
}

_FILTERS = {
    'character': {'type': 'string', 'description': 'Only games where the player used this character ("Fox", '
                                                   '"Marth", "doc"...).'},
    'opponent_character': {'type': 'string', 'description': "Only games against this character."},
    'opponent': {'type': 'string', 'maxLength': 60, 'description': (
        "Only games against this opponent: part of their connect code or tag (e.g. 'ABCD#123' or 'abcd').")},
    'stage': {'type': 'string', 'description': 'Only games on this stage ("Battlefield", "FD", "Yoshis"...).'},
    'since': {'type': 'string', 'description': 'From this date on: YYYY, YYYY-MM or YYYY-MM-DD.'},
    'until': {'type': 'string', 'description': 'Up to this date, inclusive: YYYY, YYYY-MM or YYYY-MM-DD.'},
}
_SOURCE = {'source': {'type': 'string', 'enum': ['online', 'offline', 'all'], 'description': (
    'online (default): games under the player\'s connect codes. offline: games without connect codes (console and '
    'other local play) where the player marked who they were, on the Replays page or with mark_my_games. all: both.')}}
_RO = {'readOnlyHint': True, 'openWorldHint': False}


def _obj(properties, required=()):
    return {'type': 'object', 'additionalProperties': False, 'properties': properties,
            **({'required': list(required)} if required else {})}


TOOLS = [
    {'name': 'tracker_stats',
     'description': (
         "The player's record from their own Slippi replays, as the Tracker's Stats tab computes it (singles "
         'against people on legal and other vanilla stages; win/loss as the Tracker decides it, quits included). '
         'Always the overview (games, wins, losses, winrate, playtime, first and last game, opponents, active '
         'days, the codes counted as the player), plus one breakdown: group_by character (the characters the '
         'player used), matchup (opponent characters), stage, opponent (people played 5 or more times, with '
         'their tag, code and main), month, session (a session ends after 45 minutes without a game; winrate by '
         'game number in the session), time_of_day (weekday x hour, this computer\'s time) or quits (who quit '
         'on whom). Filters narrow every number: character, opponent_character, opponent, stage, since, until. '
         'Ranked and unranked are not told apart (replays do not record it in the index). Reads only; frame '
         'stats (punish, neutral, defence) are tracker_deep_stats.'),
     'inputSchema': _obj({'group_by': {'type': 'string', 'enum': list(GROUPS), 'description': 'Default overview.'},
                          **_FILTERS, **_SOURCE,
                          'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200,
                                    'description': 'Rows of the breakdown (default 50).'}}),
     'annotations': {'title': 'Tracker stats', **_RO}},
    {'name': 'tracker_games',
     'description': (
         "The player's games, newest first, as the Replays tab lists them: game_id, date, stage, length, result "
         '(win, loss or null when it cannot be decided), how it ended, the player and the opponent (character, '
         'tag, code) and the stocks and percent each had at the end. Filters: character, opponent_character, '
         'opponent, stage, since, until, result. Pages of at most 50 (offset for more; total says how many). '
         'tracker_game gives one game in full. source offline also lists the games nobody is marked in yet (they have '
         'no player and no result). Reads only.'),
     'inputSchema': _obj({**_FILTERS, **_SOURCE,
                          'result': {'type': 'string', 'enum': ['win', 'loss']},
                          'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50, 'description': 'Default 20.'},
                          'offset': {'type': 'integer', 'minimum': 0, 'maximum': 1000000}}),
     'annotations': {'title': 'Tracker games', **_RO}},
    {'name': 'tracker_game',
     'description': (
         'One game in full: when, stage, length, how it ended, both players (character, costume, tag, code), the '
         'result for the player, stocks and percent at the end, every combo either side did in it (start and '
         'end frame, damage, moves, kill) and, when the game is mined for deep stats, its frame stats (neutral, '
         'punish, defence, deaths with cause and percent). game_id from tracker_games, tracker_combos or a '
         'Combo Video clip. Frames are Slippi frames (the game starts at -123, GO is 0, 60 per second). Reads '
         'only.'),
     'inputSchema': _obj({'game_id': {'type': 'integer', 'minimum': 1}}, ['game_id']),
     'annotations': {'title': 'Tracker game', **_RO}},
    {'name': 'tracker_deep_stats',
     'description': (
         "The player's frame-mined stats for one character they play, over every mined game (or a window): "
         'medians and spread of neutral (openings_per_min, neutral_wins_pct, center_control, corner_pct), '
         'punish (dmg_per_conv, one_hit_pct, kill_conv_pct) and defence (avg_death_pct, deaths_per_min, '
         'dmg_taken_per_min, tech_rate) plus lc_rate, wd_per_min and apm; how they die and how they kill (cause, '
         'percent spread, moves); tech and recovery; and per matchup and per stage. A window: since, until '
         '(dates) and last_n (the newest N games). opponent_character or stage keep only that slice of the '
         'per-matchup and per-stage tables. Only mined games count: coverage says how many of the character\'s '
         'games are mined; mining runs from the Stats tab in Nucleus (it is not started from here). Reads only.'),
     'inputSchema': _obj({'character': _FILTERS['character'] | {'description': 'The character the player used.'},
                          'opponent_character': _FILTERS['opponent_character'], 'stage': _FILTERS['stage'],
                          'since': _FILTERS['since'], 'until': _FILTERS['until'], **_SOURCE,
                          'last_n': {'type': 'integer', 'minimum': 1, 'maximum': 100000},
                          'situations': {'type': 'boolean', 'description': (
                              'Also the option tables per matchup for out of shield, ledge, tech and knockdown '
                              '(longer).')}},
                         ['character']),
     'annotations': {'title': 'Tracker deep stats', **_RO}},
    {'name': 'tracker_combos',
     'description': (
         "Combos found in the player's replays, as the Combos tab lists them: role mine (the player's combos, "
         'default) or against_me (combos done to the player). Each has combo_id, game_id (the replay), date, '
         'stage, both sides (character, tag, code: the victim is the opponent in the player\'s own combos), start '
         'and end percent, damage, moves and hits, killed, true_combo, the opener, ender and every move, and its '
         'place in the replay: start_frame and end_frame are Slippi replay frames (60 a second; -123 is the '
         'first frame of a replay, 0 is GO), seconds its length. Filters: character (the player\'s own '
         'character), opponent_character, opponent, stage, since, until, min_moves, min_damage, killed (true: '
         'only combos that took a stock; false: only ones that did not), min_seconds / max_seconds (its length), '
         'kind (true: hitstun the whole way; string: the victim got out between hits), min_start_percent, '
         'max_start_percent. sort recent (default), damage, moves, start_percent, duration or best (largest '
         'first; ascending for smallest). best is the pick for a combo video, the Combos tab\'s highlight score: '
         'kills count most, then many different moves, speed, true combos and early kills; throw chains, two-hit '
         'combos and CPU games rank low; each combo then has score and why. Pages of at most 50 (offset; total). '
         'A combo_id or its game_id and frames '
         'make a Combo Video clip. Reads only.'),
     'inputSchema': _obj({'role': {'type': 'string', 'enum': ['mine', 'against_me']}, **_FILTERS,
                          'min_moves': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                          'min_damage': {'type': 'number', 'minimum': 0, 'maximum': 999,
                                         'description': 'Percent of damage.'},
                          'killed': {'type': 'boolean'},
                          'kills_only': {'type': 'boolean', 'description': 'The same as killed: true.'},
                          'min_seconds': {'type': 'number', 'minimum': 0, 'maximum': 600},
                          'max_seconds': {'type': 'number', 'minimum': 0, 'maximum': 600},
                          'kind': {'type': 'string', 'enum': ['true', 'string']},
                          'min_start_percent': {'type': 'number', 'minimum': 0, 'maximum': 999},
                          'max_start_percent': {'type': 'number', 'minimum': 0, 'maximum': 999},
                          'sort': {'type': 'string', 'enum': list(SORTS)},
                          'ascending': {'type': 'boolean', 'description': 'Smallest first (default largest/newest).'},
                          'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50, 'description': 'Default 20.'},
                          'offset': {'type': 'integer', 'minimum': 0, 'maximum': 1000000}}),
     'annotations': {'title': 'Tracker combos', **_RO}},
    {'name': 'tracker_moments',
     'description': (
         "Moments in the player's replays that are not combos, for filler between them in a montage: where the "
         'player\'s character is in the asked action states. kinds: taunt (the taunt, including character-'
         'specific taunts), respawn (back on the halo after losing a stock), entrance (the game-start entrance), '
         'idle (standing still), ledge (hanging on the ledge), shield, crouch, and game_end (the last 3 seconds of '
         'a game the player won, ending on the last hit). Each moment has game_id (the replay), kind, start_frame '
         'and end_frame (Slippi replay frames: 60 a second, -123 the replay\'s first frame, 0 GO), frames, '
         'seconds, stage, the opponent and the replay\'s last_frame (pad within it). character is the player\'s '
         'own character and is required; opponent_character, stage, since and until narrow the games, '
         'min_seconds drops short moments (default: 0.25 s, idle/ledge/shield/crouch 0.5 s). The Tracker keeps '
         'no index of action states, so this reads replays, newest first: at most max_games (default 40, up to '
         '200) and about 30 s per call; the answer says how many were read, skipped and left. Reads only.'),
     'inputSchema': _obj({'character': _FILTERS['character'] | {'description': "The player's character."},
                          'kinds': {'type': 'array', 'minItems': 1, 'maxItems': 8,
                                    'items': {'type': 'string', 'enum': list(MOMENT_KINDS) + ['game_end']}},
                          'opponent_character': _FILTERS['opponent_character'], 'stage': _FILTERS['stage'],
                          'since': _FILTERS['since'], 'until': _FILTERS['until'],
                          'min_seconds': {'type': 'number', 'minimum': 0, 'maximum': 60},
                          'max_games': {'type': 'integer', 'minimum': 1, 'maximum': 200},
                          'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100,
                                    'description': 'Moments to return (default 30).'}},
                         ['character', 'kinds']),
     'annotations': {'title': 'Tracker moments', **_RO}},
]
NAMES = frozenset(tool['name'] for tool in TOOLS)
INSTRUCTIONS = ('Tracker (the replay side of Nucleus): tracker_stats, tracker_games, tracker_game, tracker_deep_stats, '
                "tracker_combos and tracker_moments (taunts, respawns and other filler) read the player's own Slippi "
                'replays; they change nothing. mark_my_games says which player they were in offline games (no connect '
                'codes), which source offline or all then counts. Replay positions are Slippi frames (60 a second, '
                '-123 = first frame).')


def _connect():
    from ..store import indexer
    return indexer.connect()


def _codes(conn):
    from ..store.identity import user_codes
    return [c.upper() for c in user_codes(conn) if c]


def _filters(arguments):
    """The shared filters, checked. -> (named, ids)."""
    ids = {'my_char': char_id(arguments.get('character'), 'character'),
           'opp_char': char_id(arguments.get('opponent_character'), 'opponent_character'),
           'opponent': text(arguments, 'opponent', limit=60),
           'stage': stage_id(arguments.get('stage')),
           'start': day(arguments, 'since'), 'end': day(arguments, 'until', end=True)}
    named = {key: value for key, value in (
        ('character', char_name(ids['my_char'])), ('opponent_character', char_name(ids['opp_char'])),
        ('opponent', ids['opponent']), ('stage', stage_name(ids['stage'])),
        ('since', ids['start']), ('until', ids['end'])) if value is not None}
    return named, ids


def _source(arguments):
    return choice(arguments, 'source', ('online', 'offline', 'all'), 'online')


def _needs_identity(codes, source='online'):
    if not codes and source == 'online':
        raise ValueError('The Tracker does not know which connect codes are the player yet. Open Nucleus > Tracker '
                         '> Settings > Replays and set your connect code (or sign in to Slippi Launcher), then ask '
                         'again.')


# ------------------------------------------------------------------ tracker_stats

def _named_table(rows, key, namer):
    return [{key: namer(row[key]), **{k: v for k, v in row.items() if k != key}} for row in rows]


def tracker_stats(arguments):
    allowed(arguments, ('group_by', 'limit', 'source', *_FILTERS))
    source = _source(arguments)
    group = choice(arguments, 'group_by', GROUPS, 'overview')
    limit = integer(arguments, 'limit', low=1, high=200, default=50)
    named, ids = _filters(arguments)
    from ..stats import aggregate
    from ..store import indexer
    conn = _connect()
    try:
        codes = _codes(conn)
        _needs_identity(codes, source)
        stats = aggregate.compute_stats(conn, codes, my_char=ids['my_char'], start=ids['start'], end=ids['end'],
                                        opp_char=ids['opp_char'], opponent=ids['opponent'], stage=ids['stage'], source=source)
        offline = indexer.offline_single_counts(conn) if source != 'online' else None
    finally:
        conn.close()
    out = {'player_codes': codes, 'filters': named, 'overview': stats['overview']}
    if offline is not None:
        out['source'] = source
        out['offline_games'] = offline      # unmarked: not counted until the player says which one they were
    rows, note = None, None
    if group == 'character':
        rows = _named_table(stats['my_characters'], 'character', char_name)
    elif group == 'matchup':
        rows = _named_table(stats['matchups'], 'character', char_name)
    elif group == 'stage':
        rows = _named_table(stats['stages'], 'stage', stage_name)
    elif group == 'opponent':
        rows = [{'code': r['code'], 'tag': r.get('name'), 'main': char_name(r.get('top_char')),
                 'games': r['games'], 'wins': r['wins'], 'losses': r['losses'], 'winrate': r.get('winrate'),
                 'last_game': r.get('last_at'), 'they_quit': r.get('opp_quits'), 'player_quit': r.get('my_quits')}
                for r in stats['rivals']]
        out['note'] = 'Opponents with 5 or more games (the Stats tab\'s rule); use opponent to see anyone else.'
    elif group == 'month':
        rows = list(reversed(stats['months']))
    elif group == 'session':
        sessions = dict(stats['sessions'])
        sessions['by_position'], note = capped(sessions['by_position'], limit, 'positions')
        out['sessions'] = sessions
    elif group == 'time_of_day':
        days = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
        rows = [{'weekday': days[r['d']], 'hour': r['h'], **{k: v for k, v in r.items() if k not in ('d', 'h')}}
                for r in stats['time_heatmap']]
    elif group == 'quits':
        salt = stats['salt']
        out['quits'] = {'player_quit': salt['my_quits'], 'opponents_quit': salt['opp_quits'],
                        'quit_on_the_player_most': salt['saltiest'][:limit],
                        'the_player_quit_on_most': salt['ragebaiters'][:limit]}
        for key in ('quit_on_the_player_most', 'the_player_quit_on_most'):
            out['quits'][key] = [dict(r, top_char=char_name(r.get('top_char'))) for r in out['quits'][key]]
    if rows is not None:
        out[group], note = capped(rows, limit, 'rows')
    if note:
        out['cut'] = note
    return out


# ------------------------------------------------------------------ tracker_games / tracker_game

def _player(p):
    return {'port': p.get('port'), 'character': char_name(p.get('character')), 'costume': p.get('costume'),
            'tag': p.get('name'), 'code': p.get('code'), 'cpu': p.get('type') == 1 or None}


def _end_state(final_state, port):
    state = (final_state or {}).get(str(port)) if port is not None else None
    return {'stocks': state.get('stocks'), 'percent': state.get('percent')} if isinstance(state, dict) else None


def _game_summary(game, final_state=None):
    players = game.get('players') or []
    mine = next((p for p in players if p.get('port') == game.get('user_port')), None)
    others = [p for p in players if p is not mine]
    out = {'game_id': game['id'], 'date': game.get('start_at'), 'stage': stage_name(game.get('stage')),
           'seconds': round(game['duration_s'], 1) if game.get('duration_s') else None,
           'result': game.get('result'), 'last_frame': game.get('last_frame'),
           'player': _player(mine) if mine else None,
           'opponents': [_player(p) for p in others] if len(others) != 1 else None,
           'opponent': _player(others[0]) if len(others) == 1 else None}
    if final_state is not None:
        if mine:
            out['player']['at_end'] = _end_state(final_state, mine.get('port'))
        for p, shown in ((others[0], out['opponent']),) if len(others) == 1 else ():
            shown['at_end'] = _end_state(final_state, p.get('port'))
    return {k: v for k, v in out.items() if v is not None}


def _final_states(conn, ids):
    if not ids:
        return {}
    marks = ','.join('?' for _ in ids)
    rows = conn.execute(f'SELECT id, final_state, end_method FROM games WHERE id IN ({marks})', list(ids))
    return {r['id']: (json.loads(r['final_state']) if r['final_state'] else {}, r['end_method']) for r in rows}


def tracker_games(arguments):
    allowed(arguments, ('result', 'limit', 'offset', 'source', *_FILTERS))
    source = _source(arguments)
    named, ids = _filters(arguments)
    result = choice(arguments, 'result', ('win', 'loss'))
    limit = integer(arguments, 'limit', low=1, high=50, default=20)
    offset = integer(arguments, 'offset', low=0, high=1000000, default=0)
    from ..store import indexer
    conn = _connect()
    try:
        codes = _codes(conn)
        _needs_identity(codes, source)
        found = indexer.query_games(conn, codes, my_char=ids['my_char'], opp_char=ids['opp_char'],
                                    stage=ids['stage'], opponent=ids['opponent'], result=result, teams=0,
                                    limit=limit, offset=offset, start=ids['start'], end=ids['end'],
                                    scope=('personal' if source == 'online' else
                                           'browser' if source == 'all' and codes else 'offline'))
        states = _final_states(conn, [g['id'] for g in found['games']])
    finally:
        conn.close()
    games = []
    for game in found['games']:
        final_state, end_method = states.get(game['id'], ({}, None))
        summary = _game_summary(game, final_state)
        summary['ended'] = common.END_METHODS.get(end_method)
        games.append(summary)
    out = {'filters': dict(named, **({'result': result} if result else {})), 'total': found['total'],
           'offset': offset, 'games': games}
    if offset + len(games) < found['total']:
        out['more'] = f"{found['total'] - offset - len(games)} more: call again with offset {offset + len(games)}."
    return out


def _combo(c):
    moves = [common.move_name(m.get('move_id') if isinstance(m, dict) else m) for m in (c.get('moves_list') or [])]
    moves, more = capped(moves, 16, 'moves')
    out = {'combo_id': c['id'], 'game_id': c['game']['id'] if 'game' in c else c.get('game_id'),
           'date': c.get('start_at'), 'stage': stage_name(c.get('stage')),
           'attacker': {'character': char_name(c.get('character')), 'tag': c.get('name'), 'code': c.get('code')},
           'victim': {'character': char_name(c.get('opp_character')), 'tag': c.get('opp_name'),
                      'code': c.get('opp_code')},
           'start_percent': c.get('start_percent'), 'end_percent': c.get('end_percent'),
           'damage': round(c['damage'], 1) if c.get('damage') is not None else None,
           'moves': c.get('moves'), 'hits': c.get('hits'), 'killed': bool(c.get('did_kill')),
           'true_combo': c.get('true_combo'), 'opener': common.move_name(c.get('opening_move')),
           'ender': common.move_name(c.get('ending_move')), 'move_list': moves,
           'start_frame': c.get('start_frame'), 'end_frame': c.get('end_frame'),
           'seconds': round((c['end_frame'] - c['start_frame'] + 1) / 60, 2)
           if c.get('start_frame') is not None and c.get('end_frame') is not None else None}
    if more:
        out['move_list_cut'] = more
    if c.get('score_why') and c['score'] is not None:      # sort best, and ranked
        out['score'], out['why'] = c['score'], c['score_why']
    return out


def tracker_game(arguments):
    allowed(arguments, ('game_id',))
    game_id = integer(arguments, 'game_id', low=1, high=2**53)
    if game_id is None:
        raise ValueError('game_id is required.')
    from ..stats import deep_stats
    from ..store import indexer
    conn = _connect()
    try:
        row = conn.execute('SELECT * FROM games WHERE id=? AND parse_ok=1', (game_id,)).fetchone()
        if row is None:
            raise ValueError(f'No game {game_id} in the Tracker. tracker_games lists the games.')
        codes = set(_codes(conn))
        players = json.loads(row['players']) if row['players'] else []
        user_port = indexer.user_port_of(row, players, codes)
        game = {'id': row['id'], 'start_at': row['start_at'], 'stage': row['stage'], 'duration_s': row['duration_s'],
                'last_frame': row['last_frame'], 'players': players, 'user_port': user_port,
                'result': indexer._result_for(row, user_port) if len(players) == 2 else None}
        final_state = json.loads(row['final_state']) if row['final_state'] else {}
        combos = [dict(r) for r in conn.execute(
            'SELECT * FROM combos WHERE game_id=? ORDER BY start_frame, id', (game_id,))]
        deep_stats.ensure_schema(conn)
        # mined for another port than the one marked now: not this player's numbers
        deep = conn.execute("SELECT row FROM deep_rows WHERE game_id=? AND analyzer_version=? AND status='complete' "
                            "AND (perspective_code NOT LIKE 'port:%' OR perspective_code = ?)",
                            (game_id, deep_stats.ANALYZER_VERSION, f'port:{user_port}')).fetchone()
    finally:
        conn.close()
    out = _game_summary(game, final_state)
    out['ended'] = common.END_METHODS.get(row['end_method'])
    out['teams'] = bool(row['is_teams']) or None
    for c in combos:
        c['moves_list'] = json.loads(c.pop('moves_json') or '[]')
    shown, note = capped([_combo(c) for c in combos], 40, 'combos')
    out['combos'] = shown
    if note:
        out['combos_cut'] = note
    if deep is not None:
        try:
            mined = json.loads(deep['row']) or {}
        except ValueError:
            mined = {}
        from ..stats.pack_math import METRICS
        out['deep_stats'] = {k: mined[k] for k in METRICS if mined.get(k) is not None}
        for key in ('deaths', 'kills'):
            if isinstance(mined.get(key), list):
                out['deep_stats'][key] = mined[key][:12]
        if mined.get('recovery'):
            out['deep_stats']['recovery'] = mined['recovery']
    else:
        out['deep_stats'] = None
        out['deep_stats_note'] = 'Not mined for deep stats (Stats tab in Nucleus).'
    return {k: v for k, v in out.items() if v is not None or k == 'deep_stats'}


# ------------------------------------------------------------------ tracker_deep_stats

def tracker_deep_stats(arguments):
    allowed(arguments, ('character', 'opponent_character', 'stage', 'since', 'until', 'last_n', 'situations',
                        'source'))
    source = _source(arguments)
    character = char_id(arguments.get('character'), 'character')
    if character is None:
        raise ValueError('character is required: the character the player used.')
    opp = char_id(arguments.get('opponent_character'), 'opponent_character')
    stage = stage_id(arguments.get('stage'))
    since, until = day(arguments, 'since'), day(arguments, 'until', end=True)
    last_n = integer(arguments, 'last_n', low=1, high=100000)
    from ..stats import analyzer, deep_stats
    pack = deep_stats.build_player_pack(character, since=since, until=until, last_n=last_n, source=source)
    if pack is None:
        conn = _connect()
        try:
            coverage = deep_stats.char_status(conn, character, source)
        finally:
            conn.close()
        return {'character': char_name(character), 'mined': False, 'coverage': coverage,
                'note': (f'No mined games as {char_name(character)}'
                         + (' in that window' if since or until or last_n else '') + '. Deep stats are mined from '
                         'the Stats tab in Nucleus (about 0.2 s a game); then ask again.')}
    out = {'character': char_name(character), 'mined': True, 'games': pack.get('n_games'),
           'minutes': pack.get('minutes'), 'coverage': pack.get('coverage'), 'window': pack.get('window'),
           'metrics': pack.get('metrics'), 'metric_meaning': METRIC_GLOSSARY, 'deaths': pack.get('deaths'),
           'kills': pack.get('kills'), 'tech': pack.get('tech'), 'recovery': pack.get('recovery')}
    per_mu = pack.get('per_matchup') or {}
    per_stage = pack.get('per_stage') or {}
    if opp is not None:
        key = analyzer.CHAR_NAMES.get(opp)
        per_mu = {key: per_mu[key]} if key in per_mu else {}
        if not per_mu:
            out['matchup_note'] = f'Too few mined games against {char_name(opp)} for a matchup table.'
    if stage is not None:
        key = analyzer.STAGE_NAMES.get(stage, stage_name(stage))
        per_stage = {key: per_stage[key]} if key in per_stage else {}
        if not per_stage:
            out['stage_note'] = f'Too few mined games on {stage_name(stage)} for a stage table.'
    out['per_matchup'] = per_mu
    out['per_stage'] = per_stage
    if arguments.get('situations') is True:
        situations = pack.get('situations') or {}
        if opp is not None:
            key = analyzer.CHAR_NAMES.get(opp)
            situations = {sit: {mu: t for mu, t in tables.items() if mu == key} for sit, tables in situations.items()}
        out['situations'] = situations
    return {k: v for k, v in out.items() if v is not None}


# ------------------------------------------------------------------ tracker_combos

def tracker_combos(arguments):
    allowed(arguments, ('role', 'min_moves', 'min_damage', 'kills_only', 'killed', 'min_seconds', 'max_seconds',
                        'kind', 'min_start_percent', 'max_start_percent', 'sort', 'ascending', 'limit', 'offset',
                        *_FILTERS))
    named, ids = _filters(arguments)
    role = choice(arguments, 'role', ('mine', 'against_me'), 'mine')
    kind = choice(arguments, 'kind', ('true', 'string'))
    sort = choice(arguments, 'sort', SORTS, 'recent')
    limit = integer(arguments, 'limit', low=1, high=50, default=20)
    offset = integer(arguments, 'offset', low=0, high=1000000, default=0)
    min_moves = integer(arguments, 'min_moves', low=1, high=100)
    min_damage = number(arguments, 'min_damage', low=0, high=999)
    low = number(arguments, 'min_start_percent', low=0, high=999)
    high = number(arguments, 'max_start_percent', low=0, high=999)
    for key in ('kills_only', 'killed', 'ascending'):
        if key in arguments and not isinstance(arguments[key], bool):
            raise ValueError(f'{key} must be true or false.')
    killed = True if arguments.get('kills_only') is True else arguments.get('killed')
    shortest, longest = (number(arguments, key, low=0, high=600) for key in ('min_seconds', 'max_seconds'))
    from ..combos import combo_index
    conn = _connect()
    try:
        codes = _codes(conn)
        _needs_identity(codes)
        # The Combos tab's char/opp_char are the attacker's and the victim's; "the player's character" is the
        # attacker's in their own combos and the victim's in combos against them.
        mine = role == 'mine'
        found = combo_index.query_combos(
            conn, user_codes=codes, mine='me' if mine else 'vs',
            char=ids['my_char'] if mine else ids['opp_char'],
            opp_char=ids['opp_char'] if mine else ids['my_char'],
            stage=ids['stage'], opponent=ids['opponent'], min_moves=min_moves, min_damage=min_damage,
            min_start=low, max_start=high, kind=kind,
            date_from=ids['start'], date_to=ids['end'], sort=sort,
            direction='asc' if arguments.get('ascending') is True else None, limit=limit, offset=offset,
            killed=killed, min_frames=round(shortest * 60) if shortest is not None else None,
            max_frames=round(longest * 60) if longest is not None else None)
        counts = combo_index.counts(conn)
        unranked = sort == 'best' and combo_index.rank_pending(conn)
    finally:
        conn.close()
    combos = [_combo(c) for c in found['combos']]
    out = {'filters': dict(named, role=role), 'units': 'start_frame/end_frame: Slippi replay frames (60 a second)',
           'total': found['total'], 'offset': offset, 'combos': combos}
    if offset + len(combos) < found['total']:
        out['more'] = f"{found['total'] - offset - len(combos)} more: call again with offset {offset + len(combos)}."
    if not found['total']:
        out['note'] = ("No combos match. Combos are found by the Combos tab's scan in Nucleus: "
                       f"{counts.get('games_scanned')} games scanned, {counts.get('games_pending')} waiting.")
    elif unranked:
        out['note'] = ('Some older combos are not ranked yet and sort last; opening the Combos tab in Nucleus '
                       'ranks them (about a minute).')
    return out


# ------------------------------------------------------------------ tracker_moments

def _states(kind, ext_char):
    from shared.ingame.gamestate import MOTION_STATES, attack_states
    if kind == 'taunt':
        from ..video.viz_export import _ext2int
        return frozenset(attack_states('taunt', _ext2int(ext_char)) or ())
    names = set(MOMENT_KINDS[kind][0])
    return frozenset(i for i, name in MOTION_STATES.items() if name in names)


def _settled_states(trace, port):
    """A fighter's action state on each Slippi frame (one row per frame, the
    last recording of each: a netplay replay records frames again on rollback,
    and a run of rows would count those, and states that were rolled back),
    and the first frame. -> (states, first Slippi frame)"""
    from tracker.store.game_trace import settled_rows
    states = trace.data[port]['state']
    ids = trace.frame_ids
    if not ids:
        return states, trace.start_frame
    rows = settled_rows(ids[:len(states)])
    return [states[r] for r in rows], ids[0]


def _runs(states, wanted, shortest):
    """(first index, last index) of every run of rows whose state is in ``wanted``, at least ``shortest`` long."""
    out, start = [], None
    for i, state in enumerate(states + [None]):
        if state in wanted:
            if start is None:
                start = i
        elif start is not None:
            if i - start >= shortest:
                out.append((start, i - 1))
            start = None
    return out


def tracker_moments(arguments):
    allowed(arguments, ('character', 'kinds', 'opponent_character', 'stage', 'since', 'until', 'min_seconds',
                        'max_games', 'limit'))
    character = char_id(arguments.get('character'), 'character')
    if character is None:
        raise ValueError("character is required: the player's character.")
    kinds = arguments.get('kinds')
    allowed_kinds = tuple(MOMENT_KINDS) + ('game_end',)
    if not isinstance(kinds, list) or not kinds or any(k not in allowed_kinds for k in kinds):
        raise ValueError(f"kinds must be a list of: {', '.join(allowed_kinds)}.")
    kinds = list(dict.fromkeys(kinds))
    _named, ids = _filters({k: arguments.get(k) for k in ('opponent_character', 'stage', 'since', 'until')
                            if arguments.get(k) is not None})
    shortest_s = number(arguments, 'min_seconds', low=0, high=60)
    max_games = integer(arguments, 'max_games', low=1, high=200, default=40)
    limit = integer(arguments, 'limit', low=1, high=100, default=30)
    import time
    from ..store import indexer
    from ..store.game_trace import load_trace
    conn = _connect()
    try:
        codes = _codes(conn)
        _needs_identity(codes)
        found = indexer.query_games(conn, codes, my_char=character, opp_char=ids['opp_char'], stage=ids['stage'],
                                    teams=0, limit=max_games, offset=0, start=ids['start'], end=ids['end'])
        paths = {r['id']: r['path'] for r in conn.execute(
            f"SELECT id, path FROM games WHERE id IN ({','.join('?' for _ in found['games']) or 'NULL'})",
            [g['id'] for g in found['games']])}
    finally:
        conn.close()
    wanted = {kind: _states(kind, character) for kind in kinds if kind != 'game_end'}
    moments, read, skipped, deadline = [], 0, [], time.monotonic() + MOMENT_SECONDS
    games = found['games']
    for n, game in enumerate(games):
        if len(moments) >= limit or time.monotonic() > deadline:
            break
        summary = _game_summary(game)
        base = {'game_id': game['id'], 'date': game.get('start_at'), 'stage': summary.get('stage'),
                'opponent': summary.get('opponent'), 'last_frame': game.get('last_frame')}
        if 'game_end' in kinds and game.get('result') == 'win' and game.get('last_frame') is not None:
            end = game['last_frame']
            moments.append({**base, 'kind': 'game_end', 'start_frame': max(-123, end - GAME_END_FRAMES + 1),
                            'end_frame': end})
        if not wanted:
            read += 1
            continue
        trace = load_trace(paths.get(game['id']))
        if trace is None:
            skipped.append({'game_id': game['id'], 'why': 'the replay file is missing or cannot be read'})
            continue
        # The player's port as the index found it (game_players.port, the Combos tab's and deep stats' own
        # identity), else by code; never peppi's raw code alone (it keeps Slippi's full-width hash).
        port = trace.index_of_port(game.get('user_port')) if game.get('user_port') else None
        if port is None:
            port = trace.port_of_code(set(codes))
        if port is None:
            skipped.append({'game_id': game['id'], 'why': 'the player is not in it under a known code'})
            continue
        read += 1
        states, first_frame = _settled_states(trace, port)
        for kind, states_wanted in wanted.items():
            least = round(shortest_s * 60) if shortest_s is not None else MOMENT_KINDS[kind][1]
            for first, last in _runs(states, states_wanted, max(1, least)):
                start, end = first_frame + first, first_frame + last
                moments.append({**base, 'kind': kind, 'start_frame': start, 'end_frame': end})
    for m in moments:
        m['frames'] = m['end_frame'] - m['start_frame'] + 1
        m['seconds'] = round(m['frames'] / 60, 2)
    shown, note = capped(moments, limit, 'moments')
    left = max(0, len(games) - read - len(skipped))
    out = {'character': char_name(character), 'kinds': kinds,
           'units': 'start_frame/end_frame: Slippi replay frames (60 a second, -123 = the first frame)',
           'moments': [{k: v for k, v in m.items() if v is not None} for m in shown],
           'games_read': read, 'games_skipped_count': len(skipped), 'games_skipped': skipped[:20],
           'games_left': left,
           'games_matching': found['total']}
    if note:
        out['cut'] = note
    if left or found['total'] > len(games):
        out['more'] = (f'{left + max(0, found["total"] - len(games))} matching games were not read (time, '
                       'max_games or limit); narrow with since/until, opponent_character or stage, or raise '
                       'max_games.')
    return out


_RUN = {'tracker_stats': tracker_stats, 'tracker_games': tracker_games, 'tracker_game': tracker_game,
        'tracker_deep_stats': tracker_deep_stats, 'tracker_combos': tracker_combos,
        'tracker_moments': tracker_moments}


def call(name, arguments, *, app=None):
    return _RUN[name](arguments)
