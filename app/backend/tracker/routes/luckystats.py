"""Lucky Stats account and public data on the existing Tracker blueprint."""

import functools
import re
import threading
from contextlib import closing

from flask import jsonify, request

from core.log_redaction import LUCKY_STATS_KEY
from core.ui_channel import window_refusal
from tracker.luckystats.client import EVENT_SOURCES, PLAYER_BATCH_SIZE, PLAYER_SOURCES, LuckyStatsClient, LuckyStatsError
from tracker.routes.nucleome import nucleome_bp
from tracker.store import indexer


ACCOUNT_KEY = 'luckystats_account'
_PREFIX = '/luckystats'
_ID_PATTERN = re.compile(r'[0-9]{1,30}')
_SLUG_PATTERN = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}')
_EVENT_ID_PATTERN = re.compile(r"[\w./:%()' -]{1,240}")
_client = LuckyStatsClient()
_lock = threading.Lock()


def _route(view=None, *, window_only=False, private_query=None):
    if view is None:
        return functools.partial(_route, window_only=window_only, private_query=private_query)

    @functools.wraps(view)
    def wrapped():
        if window_only or private_query in request.args or request.method in ('POST', 'DELETE'):
            refusal = window_refusal(request.headers)
            if refusal:
                error, status = refusal
                return jsonify(error=error), status
        with _lock, _client.request_budget():
            try:
                result, status = view(), 200
            except LuckyStatsError as error:
                result, status = {'error': str(error)}, error.status
                if error.sources:
                    result['allowed_sources'] = error.sources
            rate = _client.rate_limit()
            if status == 429:
                result['error'] += f" Try again in {rate['retry_after']} s."
            response = jsonify(**result, rate_limit=rate)
            if status == 429:
                response.retry_after = rate['retry_after']
            response.cache_control.no_store = True
            return response, status
    return wrapped


def _body():
    value = request.get_json(silent=True)
    return value if isinstance(value, dict) else {}


def _account(*, require_profile=False):
    with closing(indexer.connect()) as conn:
        account = indexer.kv_get(conn, ACCOUNT_KEY)
    if not account:
        raise LuckyStatsError(400, 'Connect your Lucky Stats API key first.')
    if require_profile and not account['player']:
        raise LuckyStatsError(400, 'Choose your Lucky Stats profile first.')
    _client.use_key(account['api_key'])
    return account


def _search_query():
    query = request.args.get('q', '').strip()
    if LUCKY_STATS_KEY.search(query):
        raise LuckyStatsError(400, 'That looks like your API key — paste it in Settings, not search')
    if not 2 <= len(query) <= 100:
        raise LuckyStatsError(400, 'Enter 2 to 100 characters to search.')
    return query


def _id(value):
    if type(value) in (int, str) and _ID_PATTERN.fullmatch(str(value)):
        return str(value)
    return None


def _player_id(value):
    player_id = _id(value)
    if not player_id:
        raise LuckyStatsError(400, 'Choose a player from Lucky Stats search results.')
    return player_id


def _region_selector(region):
    slug = region.get('slug')
    if isinstance(slug, str) and _SLUG_PATTERN.fullmatch(slug):
        return {'slug': slug}
    if region_id := _id(region.get('id')):
        return {'id': region_id}
    return None


def _optional_id(name, pattern=_ID_PATTERN):
    value = request.args.get(name)
    if value is not None and not pattern.fullmatch(value):
        raise LuckyStatsError(400, 'Choose a valid Lucky Stats ID.')
    return value


def _source(allowed):
    source = request.args.get('source')
    if source is not None and source not in allowed:
        raise LuckyStatsError(400, 'Choose a valid source.')
    return source


def _profile_region_selectors(key, player):
    name = (player.get('primaryRegion') or '').strip()
    memberships = [region for region in (player.get('regions') or [])
                   if isinstance(region, dict) and _region_selector(region)]
    for region in memberships:
        if region.get('isPrimary') or (name and _matches_region(region, name)):
            yield _region_selector(region)
            return
    if memberships:
        yield _region_selector(memberships[0])
        return
    if not 2 <= len(name) <= 100:
        return

    # A profile can carry only a region label such as MDVA, which is also its public slug.
    slug_selector = {'slug': name.lower()} if _SLUG_PATTERN.fullmatch(name) else None
    if slug_selector:
        yield slug_selector
    # The label is often not the slug or the full name ("MDVA" for "Maryland / Virginia"): take an exact
    # match, then one that agrees once punctuation and spaces are dropped, then the only result.
    found = [region for region in _client.search_regions(key, name)
             if isinstance(region, dict) and _region_selector(region)]
    wanted = _plain(name)
    choice = (next((r for r in found if _matches_region(r, name)), None)
              or next((r for r in found if wanted and wanted in {_plain(r.get(f)) for f in _REGION_LABELS}), None)
              or (found[0] if len(found) == 1 else None))
    if choice and _region_selector(choice) != slug_selector:
        yield _region_selector(choice)


_REGION_LABELS = ('name', 'slug', 'shortName', 'abbreviation', 'tag', 'code')


def _plain(text):
    return ''.join(ch for ch in str(text or '').casefold() if ch.isalnum())


def _matches_region(region, name):
    return any((region.get(field) or '').casefold() == name.casefold() for field in ('name', 'slug'))


@nucleome_bp.get(f'{_PREFIX}/connection')
@_route
def luckystats_connection():
    with closing(indexer.connect()) as conn:
        account = indexer.kv_get(conn, ACCOUNT_KEY)
    player = account['player'] if account else None
    if player and not isinstance(player.get('gamerTag'), str):
        player = {**player, 'gamerTag': None}
    return {'connected': bool(account), 'player': player}


@nucleome_bp.post(f'{_PREFIX}/connection')
@_route
def luckystats_connect():
    key = _body().get('api_key')
    if not isinstance(key, str) or not LUCKY_STATS_KEY.fullmatch(key.strip()):
        raise LuckyStatsError(400, 'Paste an API key from Lucky Stats Account Settings.')
    key = key.strip()
    with closing(indexer.connect()) as conn:
        if indexer.kv_get(conn, ACCOUNT_KEY):
            raise LuckyStatsError(409, 'Disconnect Lucky Stats before connecting another key.')
        _client.search_players(key, 'Lucky', check=True)
        indexer.kv_set(conn, ACCOUNT_KEY, {'api_key': key, 'player': None})
    return {'connected': True, 'player': None}


@nucleome_bp.delete(f'{_PREFIX}/connection')
@_route
def luckystats_disconnect():
    with closing(indexer.connect()) as conn:
        indexer.kv_del(conn, ACCOUNT_KEY)
    _client.clear()
    return {'connected': False, 'player': None}


@nucleome_bp.get(f'{_PREFIX}/players')
@_route
def luckystats_players():
    account = _account()
    players = _client.search_players(account['api_key'], _search_query())
    return {'players': [player for player in players if isinstance(player, dict) and _id(player.get('id'))]}


@nucleome_bp.get(f'{_PREFIX}/players/batch')
@_route
def luckystats_players_batch():
    key = _account()['api_key']
    ids = list(dict.fromkeys(value.strip() for value in request.args.get('ids', '').split(',')))
    if not 1 <= len(ids) <= PLAYER_BATCH_SIZE or not all(map(_id, ids)):
        raise LuckyStatsError(400, 'Enter up to 25 numeric player IDs, separated by commas.')
    players = _client.batch_players(key, ids, _source(PLAYER_SOURCES) or 'luckystats')
    return {'players': [player for player in players if isinstance(player, dict) and _id(player.get('id'))]}


@nucleome_bp.get(f'{_PREFIX}/players/pictures')
@_route
def luckystats_player_pictures():
    key = _account()['api_key']
    ids = list(dict.fromkeys(request.args.get('ids', '').split(',')))
    if not 1 <= len(ids) <= 50 or not all(map(_id, ids)):
        raise LuckyStatsError(400, 'Choose up to 50 Lucky Stats player IDs.')
    pictures, remaining = _client.player_pictures(key, ids)
    return {'pictures': pictures, 'remaining': remaining}


@nucleome_bp.post(f'{_PREFIX}/profile')
@_route
def luckystats_select_profile():
    account = _account()
    player_id = _player_id(_body().get('id'))
    player = _client.player(account['api_key'], player_id)
    account['player'] = {'id': _player_id(player.get('id')), 'gamerTag': player.get('gamerTag')}
    with closing(indexer.connect()) as conn:
        indexer.kv_set(conn, ACCOUNT_KEY, account)
    return {'connected': True, 'player': account['player']}


@nucleome_bp.get(f'{_PREFIX}/profile')
@_route
def luckystats_profile():
    account = _account(require_profile=True)
    player_id = _player_id(request.args.get('id', account['player']['id']))
    return {'player': _client.player(account['api_key'], player_id)}


@nucleome_bp.get(f'{_PREFIX}/matchup')
@_route
def luckystats_matchup():
    account = _account(require_profile=True)
    own_id = account['player']['id']
    other_id = _player_id(request.args.get('id'))
    include_online = request.args.get('include_online', 'false')
    if include_online not in ('true', 'false'):
        raise LuckyStatsError(400, 'Choose whether to include online sets.')
    if own_id == other_id:
        return {'matchup': None, 'players': []}
    return _client.matchup(account['api_key'], own_id, other_id, include_online == 'true')


@nucleome_bp.get(f'{_PREFIX}/regions')
@_route
def luckystats_regions():
    regions = _client.search_regions(_account()['api_key'], _search_query())
    return {'regions': [{**region, 'selector': _region_selector(region)} for region in regions
                        if isinstance(region, dict) and _region_selector(region)]}


@nucleome_bp.get(f'{_PREFIX}/region')
@_route
def luckystats_region():
    explicit = 'id' in request.args or 'slug' in request.args
    account = _account(require_profile=not explicit)
    key = account['api_key']
    season = _optional_id('season_id')
    options = {'season_id': season} if season else {}
    limit = request.args.get('limit')
    if limit is not None:
        if not re.fullmatch(r'[1-9]|[1-4][0-9]|50', limit):
            raise LuckyStatsError(400, 'Choose a standings limit from 1 to 50.')
        if limit != '25':
            options['limit'] = int(limit)
    if explicit:
        selector = _region_selector(request.args)
        if not selector:
            raise LuckyStatsError(400, 'Choose a region from Lucky Stats search results.')
        return {'region': _client.region(key, {**selector, **options}), 'selector': selector}

    player = _client.player(key, account['player']['id'])
    missing = None
    for selector in _profile_region_selectors(key, player):
        try:
            return {'region': _client.region(key, {**selector, **options}), 'selector': selector}
        except LuckyStatsError as error:
            if error.status != 404:
                raise
            missing = error
    if missing and season:
        raise missing
    return {'region': None}


@nucleome_bp.get(f'{_PREFIX}/events')
@_route
def luckystats_events():
    events = _client.search_events(_account()['api_key'], _search_query())
    return {'events': [{**event, 'id': event_id} for event in events if isinstance(event, dict)
                       and (event_id := _id(event.get('id') or event.get('eventId') or event.get('tournamentId')))]}


@nucleome_bp.get(f'{_PREFIX}/event')
@_route
def luckystats_event():
    key = _account()['api_key']
    event_id = request.args.get('id', '').strip()
    if not _EVENT_ID_PATTERN.fullmatch(event_id):
        raise LuckyStatsError(400, 'Enter an event ID or tournament slug.')
    selector = {'id': event_id}
    if source := _source(EVENT_SOURCES):
        selector['source'] = source
    return {'event': _client.event(key, selector)}


@nucleome_bp.get(f'{_PREFIX}/fantasy/contests')
@_route
def luckystats_contests():
    key = _account()['api_key']
    status = request.args.get('status')
    if status is not None and status not in ('open', 'locked', 'settled'):
        raise LuckyStatsError(400, 'Choose Open, Locked, Settled, or All contests.')
    return {'contests': _client.contests(key, status)}


@nucleome_bp.get(f'{_PREFIX}/fantasy/contest')
@_route(window_only=True)
def luckystats_contest():
    return _client.contest(_account()['api_key'], _optional_id('id', _SLUG_PATTERN))


@nucleome_bp.get(f'{_PREFIX}/fantasy/leaderboard')
@_route(private_query='league_id')
def luckystats_leaderboard():
    key = _account()['api_key']
    selector = {name: value for name in ('contest_id', 'league_id') if (value := _optional_id(name, _SLUG_PATTERN))}
    return {'leaderboard': _client.leaderboard(key, selector)}
