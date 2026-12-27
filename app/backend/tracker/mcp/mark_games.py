"""Mark which player the user was in many offline games at once: `mark_my_games`, for Randall and the user's
own AI (registered in randall/assistant/tools.py, which the app's MCP lists too).

Each game is marked by ``indexer.set_me_port``, the one the Replays rows use; this module only decides which
port. A game where the description fits no player or more than one is left alone and reported, never guessed.
"""
import json
from collections import Counter
from contextlib import closing
from datetime import date as calendar_day, timedelta

from core.constants import VANILLA_CSS_COLOR_ORDER, VANILLA_TEAM_SLOTS

from . import common
from .common import char_id, char_name, integer, stage_id, stage_name

HUMAN = 0
MAX_IDS = 5000
SHOWN = 25      # games listed one by one in the answer; the counts cover all
_COLORS = {'default': 'Nr', 'red': 'Re', 'blue': 'Bu', 'green': 'Gr', 'yellow': 'Ye', 'black': 'Bk', 'white': 'Wh',
           'pink': 'Pi', 'orange': 'Or', 'purple': 'La', 'lavender': 'La', 'aqua': 'Aq', 'gray': 'Gy', 'grey': 'Gy'}
_TEAMS = ('red', 'blue', 'green')
_APP_NAMES = {'Captain Falcon': 'C. Falcon', 'Donkey Kong': 'DK'}
_GAME_AND_WATCH = ['Bk', 'Re', 'Bu', 'Gr']     # one costume file, four colors in the game


def _costume(color, character):
    """The costume number (as the replay stores it) of a color name for one character. A character with no costume
    of that name gets their team color: a "red" Fox is the orange one."""
    if color is None:
        return None
    if type(color) is int or (isinstance(color, str) and color.strip().isdigit()):
        return int(color)
    name = color.strip().lower() if isinstance(color, str) else ''
    if name not in _COLORS:
        raise ValueError(f"color: {color!r} is not a costume color. Use one of: {', '.join(_COLORS)}; or the costume "
                         'number tracker_game shows.')
    if character is None:
        raise ValueError('A color needs a character: costumes are numbered per character.')
    known = _APP_NAMES.get(char_name(character), char_name(character))
    order = _GAME_AND_WATCH if known == 'Mr. Game & Watch' else VANILLA_CSS_COLOR_ORDER[known]
    if _COLORS[name] in order:
        return order.index(_COLORS[name])
    if name in _TEAMS and known in VANILLA_TEAM_SLOTS:
        return VANILLA_TEAM_SLOTS[known][_TEAMS.index(name)]
    has = [key for key, suffix in _COLORS.items() if suffix in order and key not in ('grey', 'lavender')]
    raise ValueError(f"{char_name(character)} has no {name} costume. Theirs: {', '.join(has)}.")


def _days(date, since, until):
    """(first, last) day, inclusive, on this computer's calendar."""
    if date is not None and (since is not None or until is not None):
        raise ValueError('Give either date or since/until, not both.')
    today = calendar_day.today()
    words = {'today': today.isoformat(), 'yesterday': (today - timedelta(days=1)).isoformat()}
    given = {key: words.get(value.strip().lower(), value) if isinstance(value, str) else value
             for key, value in (('date', date), ('since', since), ('until', until))}
    if date is not None:
        return common.day(given, 'date'), common.day(given, 'date', end=True)
    return common.day(given, 'since'), common.day(given, 'until', end=True)


def _game_ids(value):
    if value is None:
        return None
    if (not isinstance(value, list) or not 0 < len(value) <= MAX_IDS
            or any(type(item) is not int for item in value)):
        raise ValueError(f'game_ids must be a list of 1 to {MAX_IDS} game ids (whole numbers).')
    return set(value)


def _offline_games(conn, ids):
    """The offline games the Replays page lists, newest first, each with its players."""
    from ..store import indexer
    games = {}
    for row in conn.execute(
            f"""SELECT g.id, g.start_at, g.stage, g.me_port, g.is_teams, p.port, p.type, p.character, p.costume,
                       g.id IN ({indexer.PRACTICE_GAME_IDS}) AS practice
                  FROM games g JOIN game_players p ON p.game_id = g.id
                 WHERE g.parse_ok = 1 AND g.stage IN ({indexer._STAGE_MARKS}) AND {indexer._NO_MODDED_CHARS}
                   AND g.id IN ({indexer.OFFLINE_GAME_IDS})
                 ORDER BY g.start_at DESC, g.id DESC, p.port"""):
        if ids is None or row['id'] in ids:
            games.setdefault(row['id'], {**dict(row), 'players': []})['players'].append(dict(row))
    return games.values()


def _listed(rows):
    return {'count': len(rows), 'game_ids': [row['id'] for row in rows[:SHOWN]]}


def mark_my_games(character=None, color=None, port=None, stage=None, date=None, since=None, until=None,
                  game_ids=None, unmark=False, replace=False, dry_run=False):
    """Mark (or unmark) every offline game that fits. -> what was done and what was left alone, with counts."""
    from ..stats.aggregate import _parse_dt
    from ..store import indexer
    for key, value in (('unmark', unmark), ('replace', replace), ('dry_run', dry_run)):
        if type(value) is not bool:
            raise ValueError(f'{key} must be true or false.')
    who = char_id(character)
    costume = _costume(color, who)
    seat = integer({'port': port}, 'port', low=1, high=4)
    where = stage_id(stage)
    first, last = _days(date, since, until)
    ids = _game_ids(game_ids)
    if (who, costume, seat) == (None, None, None) and not unmark:
        raise ValueError('Say which player the user was: a character, a color with it, or a port.')
    if unmark and (who, costume, seat, where, first, last, ids) == (None,) * 7:
        raise ValueError('Say which games to unmark: a date, character, color, port, stage or game_ids.')

    def fits(player):
        return (player['type'] == HUMAN and who in (None, player['character'])
                and costume in (None, player['costume']) and seat in (None, player['port']))

    marks, found = {}, {key: [] for key in ('changed', 'already_marked', 'marked_as_another_player',
                                            'more_than_one_player_fits', 'no_player_fits', 'no_date', 'practice')}
    with closing(indexer.connect()) as conn:
        with conn:
            seen = set()
            for game in _offline_games(conn, ids):
                seen.add(game['id'])
                if where not in (None, game['stage']):
                    continue
                matching = [p for p in game['players'] if fits(p)]
                if first or last:
                    played = _parse_dt(game['start_at'])
                    if played is None:
                        if matching:
                            found['no_date'].append(game)
                        continue
                    played = played.astimezone().date().isoformat()
                    if (first and played < first) or (last and played > last):
                        continue
                if game['practice']:
                    if ids or matching:
                        found['practice'].append(game)
                    continue
                if unmark:
                    if game['me_port'] is not None and any(p['port'] == game['me_port'] for p in matching):
                        marks[game['id']] = None
                        found['changed'].append(game)
                    continue
                if len(matching) != 1:
                    found['more_than_one_player_fits' if matching else 'no_player_fits'].append(game)
                elif game['me_port'] == matching[0]['port']:
                    found['already_marked'].append(game)
                elif game['me_port'] is not None and not replace:
                    found['marked_as_another_player'].append(game)
                else:
                    marks[game['id']] = matching[0]['port']
                    found['changed'].append(game)
            if not dry_run:
                for game_id, mine in marks.items():
                    indexer.set_me_port(conn, game_id, mine)
    if marks and not dry_run:
        common.emit('tracker_games_marked', {'count': len(marks)})

    def shown(game):
        mine = marks[game['id']] or game['me_port']
        return {'game_id': game['id'], 'date': game['start_at'], 'stage': stage_name(game['stage']), 'port': mine,
                'players': [f"P{p['port']} {char_name(p['character'])}" for p in game['players']]}

    changed = found.pop('changed')
    verb = 'unmarked' if unmark else 'marked'
    out = {'dry_run': dry_run, f'would_be_{verb}' if dry_run else verb: len(changed),
           'games': [shown(game) for game in changed[:SHOWN]]}
    if len(changed) > SHOWN:
        out['games_cut'] = f'{len(changed) - SHOWN} more games not listed one by one.'
    if changed:
        out['characters'] = dict(Counter(
            char_name(p['character']) for game in changed for p in game['players']
            if p['port'] == (marks[game['id']] or game['me_port'])))
    left = {key: _listed(rows) for key, rows in found.items() if rows}
    if ids and ids - seen:
        missing = sorted(ids - seen)
        left['not_an_offline_game'] = {'count': len(missing), 'game_ids': missing[:SHOWN]}
    if left:
        out['left_alone'] = left
    others = sum(1 for game in changed if game['is_teams'] or len(game['players']) != 2)
    if others and not unmark:
        out['not_in_stats'] = f'{others} of these are doubles or free-for-alls; Stats counts 1v1s only.'
    return json.loads(json.dumps(out))
