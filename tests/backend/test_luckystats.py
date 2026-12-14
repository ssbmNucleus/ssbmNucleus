from contextlib import closing
from email.utils import formatdate
from threading import Event
from time import asctime, gmtime, monotonic
from unittest.mock import Mock

import pytest
import requests
from urllib3.exceptions import TimeoutError as HTTPTimeout
from flask import Flask

from tests.luckystats_fixture import FIXTURE, KEY, fetch, large_rankings, raw_response, response
from tracker.luckystats import client
from tracker.routes import luckystats, nucleome
from tracker.store import indexer


ROOT = '/api/nucleome/luckystats'
WINDOW = {'X-Nucleus-UI-Key': 'fixture-window'}


@pytest.fixture(autouse=True)
def upstream(monkeypatch):
    mocked = Mock(side_effect=fetch)
    monkeypatch.setattr(client, 'http_get', mocked)
    return mocked


@pytest.fixture
def tracker(monkeypatch):
    monkeypatch.setattr(luckystats, '_client', client.LuckyStatsClient())
    monkeypatch.setattr(nucleome, 'NUCLEOME_ENABLED', True)
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', WINDOW['X-Nucleus-UI-Key'])
    app = Flask(__name__)
    app.register_blueprint(nucleome.nucleome_bp)
    return app.test_client()


def test_bearer_and_returned_rate_limits(upstream):
    service = client.LuckyStatsClient()
    assert service.player(KEY, '101') == FIXTURE['players'][0]
    url, = upstream.call_args.args
    assert url == 'https://luckystats.gg/api/v1/players/resolve'
    options = upstream.call_args.kwargs
    assert options['params'] == {'id': '101', 'source': 'luckystats'}
    assert options['headers'] == {'Authorization': f'Bearer {KEY}', 'Accept': 'application/json',
                                  'Accept-Encoding': 'identity'}
    rate = service.rate_limit()
    assert rate['tier'] == 'free'
    assert rate['hour']['remaining'] == 51 and rate['hour']['limit'] == 60
    assert rate['day']['remaining'] == 286 and rate['day']['limit'] == 300


def test_cache_expires_by_resource_and_checks_key_every_time(monkeypatch, upstream):
    now = [1_700_000_000]
    monkeypatch.setattr(client.time, 'time', lambda: now[0])
    service = client.LuckyStatsClient()
    for _ in range(2):
        service.player(KEY, '101')
        service.region(KEY, {'slug': 'nem'})
        service.search_players(KEY, 'Northstar', check=True)
    assert upstream.call_count == 4
    now[0] += client.REGION_TTL
    assert 'hour' not in service.rate_limit()
    service.player(KEY, '101')
    service.region(KEY, {'slug': 'nem'})
    assert upstream.call_count == 5
    now[0] += client.PLAYER_TTL - client.REGION_TTL
    service.player(KEY, '101')
    assert upstream.call_count == 6


@pytest.mark.parametrize(('status', 'message'), [
    (401, 'did not accept this API key'),
    (403, 'cannot access that Lucky Stats data'),
    (429, 'has reached its request limit'),
    (503, 'temporarily unavailable'),
])
def test_upstream_errors_are_plain_and_never_echo_the_response(status, message, tracker, upstream, caplog):
    upstream.side_effect = None
    upstream.return_value = response({'error': KEY}, status, {'Retry-After': '25', 'X-RateLimit-Remaining-Hour': '0'})
    attempted = tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    assert attempted.status_code == status
    assert message in attempted.json['error']
    assert KEY not in attempted.text and KEY not in caplog.text
    assert attempted.json['rate_limit']['hour']['remaining'] == 0
    assert attempted.json['rate_limit']['retry_after'] == (25 if status == 429 else 0)
    assert tracker.get(f'{ROOT}/connection').json['connected'] is False


def test_cooldown_leaves_cached_players_available_and_does_not_repeat_calls(monkeypatch, upstream):
    now = [120]
    monkeypatch.setattr(client.time, 'monotonic', lambda: now[0])
    upstream.side_effect = [fetch('https://luckystats.gg/api/v1/players/resolve',
                                  params={'id': '101', 'source': 'luckystats'},
                                  headers={'Authorization': f'Bearer {KEY}', 'Accept': 'application/json',
                                           'Accept-Encoding': 'identity'}, timeout=5),
                            response({}, 429, {'Retry-After': '10'}), response({'players': []})]
    service = client.LuckyStatsClient()
    service.player(KEY, '101')
    for _ in range(2):
        with pytest.raises(client.LuckyStatsError) as error:
            service.search_players(KEY, 'missing')
        assert error.value.status == 429
    assert upstream.call_count == 2
    assert service.player(KEY, '101')['gamerTag'] == 'Northstar'
    now[0] += 10
    assert service.search_players(KEY, 'missing') == []
    assert upstream.call_count == 3


def test_bad_document_and_unreachable_service_do_not_cache(upstream):
    upstream.side_effect = [HTTPTimeout(KEY), response({'error': KEY}), response({'player': {'id': '101'}})]
    service = client.LuckyStatsClient()
    for message in ('Could not reach Lucky Stats', 'data Tracker could not read'):
        with pytest.raises(client.LuckyStatsError, match=message) as error:
            service.player(KEY, '101')
        assert error.value.status == 502 and KEY not in str(error.value)
    assert service.player(KEY, '101') == {'id': '101'}


def test_connection_pick_profile_lookup_region_and_disconnect(tracker, upstream):
    assert tracker.get(f'{ROOT}/connection').json['connected'] is False
    assert tracker.get(f'{ROOT}/players?q=Northstar').status_code == 400
    connected = tracker.post(f'{ROOT}/connection', json={'api_key': f'  {KEY}\n'}, headers=WINDOW)
    assert connected.status_code == 200 and connected.json['connected'] is True and connected.json['player'] is None
    assert KEY not in connected.text and connected.cache_control.no_store
    assert tracker.get(f'{ROOT}/profile').status_code == 400

    results = tracker.get(f'{ROOT}/players?q=Northstar').json['players']
    assert [player['id'] for player in results] == ['101', '309']
    assert results[0]['profileImageUrl'] == FIXTURE['players'][0]['profileImageUrl']
    assert 'profileImageUrl' not in results[1]
    picked = tracker.post(f'{ROOT}/profile', json={'id': 101}, headers=WINDOW)
    assert picked.json['player'] == {'id': '101', 'gamerTag': 'Northstar'}
    with closing(indexer.connect()) as conn:
        saved = indexer.kv_get(conn, luckystats.ACCOUNT_KEY)
    assert saved == {'api_key': KEY, 'player': picked.json['player']}

    assert tracker.get(f'{ROOT}/profile').json['player'] == FIXTURE['players'][0]
    assert tracker.get(f'{ROOT}/profile?id=204').json['player'] == FIXTURE['players'][1]
    own_matchup = tracker.get(f'{ROOT}/matchup?id=101').json
    assert own_matchup['matchup'] is None and own_matchup['players'] == []
    matchup = tracker.get(f'{ROOT}/matchup?id=204').json
    assert matchup['matchup'] == FIXTURE['stream']['matchup']
    assert matchup['players'] == FIXTURE['stream']['players']
    assert tracker.get(f'{ROOT}/region').json['region'] == FIXTURE['region']
    assert tracker.get(f'{ROOT}/regions?q=nem').json['regions'][0]['selector'] == {'slug': 'nem'}
    assert tracker.get(f'{ROOT}/region?id=13').json['region'] == FIXTURE['region']
    assert upstream.call_count == 8

    disconnected = tracker.delete(f'{ROOT}/connection', headers=WINDOW)
    assert disconnected.json['connected'] is False and disconnected.json['player'] is None
    with closing(indexer.connect()) as conn:
        assert indexer.kv_get(conn, luckystats.ACCOUNT_KEY) is None
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.get(f'{ROOT}/players?q=Northstar')
    assert upstream.call_count == 10


def test_input_validation_window_boundary_and_unranked_profile(tracker, upstream):
    assert tracker.post(f'{ROOT}/connection', json={'api_key': KEY}).status_code == 403
    assert tracker.post(f'{ROOT}/connection', json=['invalid input'], headers=WINDOW).status_code == 400
    assert tracker.post(f'{ROOT}/connection', json={'api_key': 'irrelevant'}, headers=WINDOW).status_code == 400
    upstream.assert_not_called()
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    assert tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW).status_code == 409
    assert tracker.get(f'{ROOT}/players?q=a').status_code == 400
    assert tracker.post(f'{ROOT}/profile', json={'id': '101,204'}, headers=WINDOW).status_code == 400
    assert tracker.post(f'{ROOT}/profile', json={'id': '309'}, headers=WINDOW).status_code == 200
    assert tracker.get(f'{ROOT}/region').json['region'] is None
    assert tracker.get(f'{ROOT}/region?slug=https://invalid.example').status_code == 400
    assert tracker.get(f'{ROOT}/region?slug=midwest').status_code == 404
    assert [call.kwargs['params'] for call in upstream.call_args_list if call.args[0].endswith('/regions/resolve')] == [
        {'slug': 'midwest'},
    ]
    assert tracker.delete(f'{ROOT}/connection').status_code == 403
    assert tracker.get(f'{ROOT}/connection').json['connected'] is True


@pytest.mark.parametrize(('label', 'region_name', 'lookups'), [
    (' MDVA ', 'otherRegion', [('regions/resolve', {'slug': 'mdva'})]),
    ('New England Melee', 'region', [
        ('regions/search', {'q': 'New England Melee', 'limit': 10}),
        ('regions/resolve', {'slug': 'nem'}),
    ]),
])
def test_home_region_resolves_from_profile_label_and_reuses_cache(tracker, upstream, label, region_name, lookups):
    def name_only(url, **options):
        if url.endswith('/players/resolve'):
            return response({'player': {'id': '101', 'gamerTag': 'Northstar', 'primaryRegion': label, 'regions': []}})
        return fetch(url, **options)

    upstream.side_effect = name_only
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.post(f'{ROOT}/profile', json={'id': '101'}, headers=WINDOW)
    upstream.reset_mock()

    for _ in range(2):
        assert tracker.get(f'{ROOT}/region').json['region'] == FIXTURE[region_name]
    assert [(call.args[0].removeprefix(client.API + '/'), call.kwargs['params'])
            for call in upstream.call_args_list] == lookups


def test_event_search_resolution_and_ambiguous_source(tracker, upstream):
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    search = tracker.get(f'{ROOT}/events?q=harborline')
    assert [event['id'] for event in search.json['events']] == ['48210', '48211']
    assert search.json['events'][0]['url'] == FIXTURE['events'][0]['url']
    conflict = tracker.get(f'{ROOT}/event?id=39102')
    assert conflict.status_code == 409
    assert 'Choose which source' in conflict.json['error']
    assert set(conflict.json['allowed_sources']) == {'luckystats', 'startgg'}
    resolved = tracker.get(f'{ROOT}/event?id=39102&source=startgg')
    assert resolved.json['event'] == FIXTURE['events'][0]
    assert tracker.get(f'{ROOT}/event?id=48211&source=luckystats').json['event'] == FIXTURE['events'][1]
    assert tracker.get(f'{ROOT}/event?id=39102&source=arbitrary').status_code == 400
    assert tracker.get(f'{ROOT}/event?id=48200').status_code == 404
    assert upstream.call_count == 6


def test_fantasy_contests_draft_and_league_membership(tracker, upstream):
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    assert [row['status'] for row in tracker.get(f'{ROOT}/fantasy/contests').json['contests']] == ['open', 'locked', 'settled', 'open']
    assert [row['id'] for row in tracker.get(f'{ROOT}/fantasy/contests?status=locked').json['contests']] == ['2199']
    assert tracker.get(f'{ROOT}/fantasy/contest?id=2200').status_code == 403
    assert tracker.get(f'{ROOT}/fantasy/leaderboard?league_id=42').status_code == 403
    assert tracker.head(f'{ROOT}/fantasy/contest?id=2200').status_code == 403
    assert upstream.call_count == 3
    current = tracker.get(f'{ROOT}/fantasy/contest?id=2200', headers=WINDOW)
    assert current.json['contest'] == FIXTURE['contests'][0] and current.json['myDraft'] == FIXTURE['myDraft']
    assert current.cache_control.no_store
    assert tracker.get(f'{ROOT}/fantasy/contest?id=2199', headers=WINDOW).json['myDraft'] is None
    assert tracker.get(f'{ROOT}/fantasy/leaderboard?contest_id=2200').json['leaderboard'] == {
        'globalStandings': FIXTURE['globalStandings'], 'eventStandings': FIXTURE['eventStandings'],
    }
    assert tracker.get(f'{ROOT}/fantasy/leaderboard?league_id=42', headers=WINDOW).json['leaderboard']['leagueStandings'] == FIXTURE['leagueStandings']
    assert tracker.get(f'{ROOT}/fantasy/leaderboard?league_id=43', headers=WINDOW).status_code == 403
    assert tracker.get(f'{ROOT}/fantasy/leaderboard?league_id=not%20an%20id', headers=WINDOW).status_code == 400
    assert tracker.get(f'{ROOT}/fantasy/contests?status=all').status_code == 400
    assert upstream.call_count == 8


def test_region_seasons_and_online_matchup_have_separate_cache_entries(tracker, upstream):
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.post(f'{ROOT}/profile', json={'id': '101'}, headers=WINDOW)
    for _ in range(2):
        past = tracker.get(f'{ROOT}/region?slug=nem&season_id=17')
        assert past.json['region']['rankings'] == FIXTURE['pastRankings']
        assert tracker.get(f'{ROOT}/region?slug=nem').json['region'] == FIXTURE['region']
        online = tracker.get(f'{ROOT}/matchup?id=204&include_online=true')
        assert online.json['matchup'] == FIXTURE['streamOnline']['matchup']
        assert tracker.get(f'{ROOT}/matchup?id=204&include_online=false').json['matchup'] == FIXTURE['stream']['matchup']
    assert upstream.call_count == 6


def test_region_expansion_uses_one_cached_lookup_for_the_resolved_region(tracker, upstream):
    def fixture(url, **options):
        if url.endswith('/regions/resolve'):
            params = options['params']
            if params['slug'] == 'mdva':
                return response({}, 404)
            assert params['slug'] == 'nem'
            return response({'region': {**FIXTURE['region'], 'rankings': large_rankings(params.get('limit', 25))}})
        if url.endswith('/players/resolve'):
            return response({'player': {'id': '101', 'gamerTag': 'Northstar', 'primaryRegion': 'MDVA'}})
        if url.endswith('/regions/search'):
            return response({'regions': [FIXTURE['region']]})
        return fetch(url, **options)

    upstream.side_effect = fixture
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.post(f'{ROOT}/profile', json={'id': '101'}, headers=WINDOW)
    initial = tracker.get(f'{ROOT}/region').json
    assert initial['selector'] == {'slug': 'nem'}
    assert len(initial['region']['rankings']['rows']) == 25

    upstream.reset_mock()
    for _ in range(2):
        expanded = tracker.get(f'{ROOT}/region', query_string={**initial['selector'], 'limit': 50}).json
        rankings = expanded['region']['rankings']
        assert len(rankings['rows']) == 50 and rankings['total'] == 181
        assert rankings['rows'][:25] == initial['region']['rankings']['rows']
    assert tracker.get(f'{ROOT}/region?slug=nem&limit=25').json['region'] == initial['region']
    for invalid in ('0', '51', '', '1.0'):
        assert tracker.get(f'{ROOT}/region?slug=nem&limit={invalid}').status_code == 400
    upstream.assert_called_once()
    assert upstream.call_args.args[0].endswith('/regions/resolve')
    assert upstream.call_args.kwargs['params'] == {'slug': 'nem', 'limit': 50}


@pytest.mark.parametrize(('method', 'args', 'ttl'), [
    ('search_events', ('harborline',), client.EVENT_TTL),
    ('event', ({'id': '48210', 'source': 'luckystats'},), client.EVENT_TTL),
    ('contests', ('open',), client.FANTASY_TTL),
    ('contest', ('2200',), client.FANTASY_TTL),
    ('leaderboard', ({'contest_id': '2200'},), client.FANTASY_TTL),
])
def test_new_call_parsing_and_cache_expiration(method, args, ttl, monkeypatch, upstream):
    time = [1_700_000_000]
    monkeypatch.setattr(client.time, 'time', lambda: time[0])
    service = client.LuckyStatsClient()
    lookup = getattr(service, method)
    upstream.side_effect = [response('invalid payload')]
    with pytest.raises(client.LuckyStatsError, match='data Tracker could not read'):
        lookup(KEY, *args)
    upstream.side_effect = fetch
    body = lookup(KEY, *args)
    time[0] += ttl - 1
    assert lookup(KEY, *args) == body
    assert upstream.call_count == 2
    time[0] += 1
    assert lookup(KEY, *args) == body
    assert upstream.call_count == 3


def test_batch_is_gated_by_reported_tier_and_caches(tracker, upstream):
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    url = f'{ROOT}/players/batch?ids=101,204&source=startgg'
    blocked = tracker.get(url)
    assert blocked.status_code == 403 and 'requires Lucky Stats Premium or Power User' in blocked.json['error']
    assert not blocked.json['rate_limit']['can_batch']
    assert upstream.call_count == 1
    upstream.side_effect = [response({'players': []}, headers={'X-RateLimit-Tier': 'power_user'})]
    tracker.get(f'{ROOT}/players?q=refresh-tier')
    upstream.side_effect = fetch
    assert tracker.get(url).json['players'] == FIXTURE['players'][:2]
    assert tracker.get(url).json['rate_limit']['can_batch'] is True
    assert upstream.call_count == 3
    assert tracker.get(f'{ROOT}/players/batch?ids=northstar').status_code == 400


@pytest.mark.parametrize('tier', ['free', 'premium', 'power_user'])
def test_row_pictures_use_cached_profiles_and_batch_only_on_paid_tiers(tier, tracker, upstream, monkeypatch):
    now = 1_700_000_000
    monkeypatch.setattr(client.time, 'time', lambda: now)
    photo = '/player-photo.png'
    headers = {'X-RateLimit-Tier': tier, 'X-RateLimit-Remaining-Hour': '49'}
    ids = [str(i) for i in range(101, 133)]
    upstream.side_effect = [response({'players': []}, headers=headers),
                            response({'player': {'id': '101', 'profileImageUrl': photo}}, headers=headers),
                            response({'players': [{'id': '102', 'profileImageUrl': photo}]}, headers=headers),
                            response({'players': [{'id': '132', 'profileImageUrl': photo}]}, headers=headers)]
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.post(f'{ROOT}/profile', json={'id': '101'}, headers=WINDOW)

    def pictures(ids):
        return tracker.get(f'{ROOT}/players/pictures', query_string={'ids': ','.join(ids)}).json

    result = pictures(ids)
    if tier == 'free':
        assert result['pictures'] == {'101': photo} and result['remaining'] == []
        assert upstream.call_count == 2
        return
    assert result['pictures'] == {'101': photo, '102': photo}
    assert result['remaining'] == ids[26:]
    assert result['rate_limit']['hour']['remaining'] == 49
    assert upstream.call_args.kwargs['params'] == {'ids': ','.join(ids[1:26]), 'source': 'luckystats', 'id_type': 'id'}
    assert pictures(result['remaining'])['pictures'] == {'132': photo}
    assert upstream.call_args.kwargs['params']['ids'] == ','.join(ids[26:])
    expected = {'101': photo, '102': photo, '132': photo}
    now += client.PLAYER_TTL - 1
    assert pictures(ids)['pictures'] == expected
    assert upstream.call_count == 4
    now += 1
    upstream.side_effect = [response({'players': []}, headers=headers)]
    assert pictures(['101', '102', '132'])['pictures'] == {}
    assert upstream.call_args.kwargs['params']['ids'] == '101,102,132'


def test_row_picture_rate_limit_keeps_cache_and_leaves_missing_rows_empty(tracker, upstream):
    photo = '/player-photo.png'
    headers = {'X-RateLimit-Tier': 'premium'}
    upstream.side_effect = [response({'players': []}, headers=headers),
                            response({'player': {'id': '101', 'profileImageUrl': photo}}, headers=headers),
                            response({}, 429, {**headers, 'Retry-After': '30', 'X-RateLimit-Remaining-Hour': '0'})]
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.post(f'{ROOT}/profile', json={'id': '101'}, headers=WINDOW)
    for _ in range(2):
        result = tracker.get(f'{ROOT}/players/pictures?ids=101,204')
        assert result.status_code == 200
        assert result.json['pictures'] == {'101': photo} and result.json['remaining'] == []
        assert result.json['rate_limit']['retry_after'] > 0
        assert result.json['rate_limit']['hour']['remaining'] == 0
    assert upstream.call_count == 3


@pytest.mark.parametrize(('resource', 'field'), [('region', 'rankings'), ('event', 'standings')])
def test_standings_parse_picture_aliases_and_only_log_row_keys(resource, field, upstream, caplog):
    rows = [{'profileImageUrl': '/first.png', 'gamerTag': 'Never logged'}, {'avatarUrl': '/second.png'},
            {'imageUrl': '/third.png'}, {'profileImageUrl': 'https://untrusted.example',
                                        'player': {'profileImageUrl': '/fourth.png'}}]
    upstream.side_effect = [response({resource: {field: {'rows': rows}}})]
    with caplog.at_level('DEBUG', logger=client.__name__):
        data = getattr(client.LuckyStatsClient(), resource)(KEY, {'id': '101'})
    assert [row['profileImageUrl'] for row in data[field]['rows']] == ['/first.png', '/second.png', '/third.png', '/fourth.png']
    messages = [record.getMessage() for record in caplog.records if record.name == client.__name__]
    assert messages == [f"Lucky Stats {field} row keys: ['avatarUrl', 'gamerTag', 'imageUrl', 'player', 'profileImageUrl']"]


def test_fantasy_draft_cache_is_scoped_to_the_key(upstream):
    upstream.side_effect = [response({'contest': {}, 'myDraft': FIXTURE['myDraft']}),
                            response({'contest': {}, 'myDraft': None})]
    service = client.LuckyStatsClient()
    assert service.contest(KEY, '2200')['myDraft'] == FIXTURE['myDraft']
    assert service.contest('l7_another_fixture', '2200')['myDraft'] is None
    assert upstream.call_count == 2


@pytest.mark.parametrize(('header', 'delay'), [
    ('0', 5), ('35', 35), ('http-date', 90), ('asctime', 90), ('expired', 5), ('broken', 60),
])
def test_cooldown_survives_reconnect_and_only_applies_to_same_key(header, delay, monkeypatch, tracker, upstream):
    wall = 1_700_000_000
    timer = [120]
    monkeypatch.setattr(client.time, 'time', lambda: wall)
    monkeypatch.setattr(client.time, 'monotonic', lambda: timer[0])
    if header == 'http-date':
        header = formatdate(wall + 90, usegmt=True)
    elif header == 'asctime':
        header = asctime(gmtime(wall + 90))
    elif header == 'expired':
        header = formatdate(wall - 1, usegmt=True)
    upstream.side_effect = [response({'players': []}), response({}, 429, {'Retry-After': header}),
                            response({'players': []}), response({'players': []})]

    def connect(key=KEY):
        return tracker.post(f'{ROOT}/connection', json={'api_key': key}, headers=WINDOW)

    assert connect().status_code == 200
    assert tracker.get(f'{ROOT}/players?q=Northstar').headers['Retry-After'] == str(delay)
    tracker.delete(f'{ROOT}/connection', headers=WINDOW)
    assert connect().headers['Retry-After'] == str(delay)
    assert upstream.call_count == 2
    assert connect('l7_other_fixture').status_code == 200
    tracker.delete(f'{ROOT}/connection', headers=WINDOW)
    timer[0] += delay - 1
    assert connect().headers['Retry-After'] == '1'
    assert upstream.call_count == 3
    timer[0] += 1
    assert connect().status_code == 200
    assert upstream.call_count == 4


def test_key_shaped_search_is_rejected_before_upstream(tracker, upstream):
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    for path in ('players', 'events'):
        result = tracker.get(f'{ROOT}/{path}', query_string={'q': f' pasted {KEY} '})
        assert result.status_code == 400 and 'That looks like your API key' in result.json['error']
        assert KEY not in result.text
    assert upstream.call_count == 1


def test_streaming_http_rejects_redirects_without_reading_their_body(upstream, monkeypatch):
    reply = requests.Response()
    reply.status_code = 302
    reply.headers['Location'] = 'https://example.test/'
    reply.raw = raw_response(b'ignored', 302)
    reply.raw.stream = Mock(side_effect=AssertionError('Redirect body was read'))
    send = Mock(return_value=reply)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, 'send', send)
    upstream.side_effect = _real_http_get
    with pytest.raises(client.LuckyStatsError) as error:
        client.LuckyStatsClient().player(KEY, '101')
    assert error.value.status == 502
    assert send.call_args.kwargs['stream'] is True
    send.assert_called_once()


_real_http_get = client.http_get


@pytest.mark.parametrize('content_length', [True, False])
def test_response_limit_applies_with_or_without_length_header(upstream, content_length):
    size = client._RESPONSE_LIMIT + 1
    too_big = raw_response(b' ' * size, headers={'Content-Length': str(size)} if content_length else {})
    exact = b'{"player":{"id":"101"}}'.ljust(size - 1)
    upstream.side_effect = [too_big, raw_response(exact)]
    service = client.LuckyStatsClient()
    with pytest.raises(client.LuckyStatsError, match='data Tracker could not read'):
        service.player(KEY, '101')
    assert too_big.closed
    assert service.player(KEY, '101') == {'id': '101'}


def test_total_deadline_bounds_a_stalled_response_and_releases_disconnect(tracker, upstream, monkeypatch):
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    stalled = Event()
    release = Event()
    reply = raw_response(b'')

    def read(_size, *, decode_content):
        stalled.set()
        release.wait(5)
        return b''

    reply.read1 = read
    upstream.side_effect = [reply]
    monkeypatch.setattr(client, '_TIME_LIMIT', 0.12)
    try:
        start = monotonic()
        assert tracker.get(f'{ROOT}/players?q=timed-out').status_code == 502
        assert monotonic() - start < 1 and stalled.is_set()
        assert tracker.delete(f'{ROOT}/connection', headers=WINDOW).status_code == 200
        assert tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW).status_code == 502
        assert upstream.call_count == 2
    finally:
        pending = luckystats._client._pending
        release.set()
        if pending:
            with pytest.raises(TimeoutError):
                pending.result(timeout=2)
    assert reply.closed


def test_malformed_nested_fields_are_normalized(upstream):
    upstream.side_effect = [
        response({'players': [False, {'id': '101', 'gamerTag': 'Northstar', 'aliases': {'unexpected': 'shape'}}]}),
        response({'player': {'id': '101', 'aliases': ['NS', {}], 'playerClass': {'name': []},
                             'regions': 123, 'characterRatings': [None, {'character': 'Fox'}],
                             'mainCharacter': 'Falco', 'mainCharacterColorIndex': 2}}),
        response({'region': {'seasons': {'id': '17'}, 'rankings': {'rows': [
            None, {'gamerTag': 'Northstar', 'profileImageUrl': {'unexpected': 'shape'}, 'mainCharacterColorIndex': True},
        ]}}}),
        response({'event': {'tournament': {'name': {}, 'slug': [], 'source': 123}, 'otherEvents': 'malformed',
                            'externalIds': {'startggEventId': True, 'startggEventSlug': {}},
                            'standings': {'rows': 'malformed'}}}),
        response({'contest': {'pool': [None, {'gamerTag': 'Northstar'}]}, 'myDraft': {'playerIds': {'id': '101'}}}),
        response({'leagueStandings': {'entries': [None, {'teamName': {'broken': True}, 'points': 10}]}}),
        raw_response(b'{"player":{"elo": Infinity}}'),
    ]
    service = client.LuckyStatsClient()
    assert service.search_players(KEY, 'Northstar') == [{'id': '101', 'gamerTag': 'Northstar', 'aliases': []}]
    assert service.player(KEY, '101') == {'id': '101', 'aliases': ['NS'], 'playerClass': {'name': None},
                                         'regions': [], 'characterRatings': [{'character': 'Fox'}],
                                         'mainCharacter': 'Falco', 'mainCharacterColorIndex': 2}
    assert service.region(KEY, {'slug': 'nem'}) == {'seasons': [], 'rankings': {'rows': [
        {'gamerTag': 'Northstar', 'profileImageUrl': None, 'mainCharacterColorIndex': None},
    ]}}
    assert service.event(KEY, {'id': '48210'}) == {
        'tournament': {'name': None, 'slug': None, 'source': None},
        'externalIds': {'startggEventId': None, 'startggEventSlug': None},
        'otherEvents': [], 'standings': {'rows': []},
    }
    assert service.contest(KEY, '2200') == {'contest': {'pool': [{'gamerTag': 'Northstar'}]}, 'myDraft': {'playerIds': []}}
    assert service.leaderboard(KEY, {'league_id': '42'}) == {'leagueStandings': {'entries': [{'teamName': None, 'points': 10}]}}
    with pytest.raises(client.LuckyStatsError, match='data Tracker could not read'):
        service.player(KEY, '204')


@pytest.mark.parametrize('found', [
    [{'id': '7', 'slug': 'md-va', 'name': 'MD/VA'}, {'id': '8', 'slug': 'mdva-doubles', 'name': 'MDVA Doubles'}],
    [{'id': '7', 'slug': 'maryland-virginia', 'name': 'Maryland and Virginia'}],
])
def test_home_region_label_that_is_not_the_slug_or_exact_name(tracker, upstream, found):
    # The real case: the profile carries only "MDVA", regions/resolve?slug=mdva is 404, and the search
    # result's name and slug differ from the label by punctuation, or it is the only result.
    def reply(url, **options):
        params = options.get('params') or {}
        if url.endswith('/players/resolve'):
            return response({'player': {'id': '101', 'gamerTag': 'Northstar', 'primaryRegion': 'MDVA', 'regions': []}})
        if url.endswith('/regions/search'):
            return response({'regions': found})
        if url.endswith('/regions/resolve'):
            if params.get('slug') == 'mdva':
                return response({'error': 'Not found'}, status=404)
            assert params == {'slug': found[0]['slug']}
            return response({'region': FIXTURE['region']})
        return fetch(url, **options)

    upstream.side_effect = reply
    tracker.post(f'{ROOT}/connection', json={'api_key': KEY}, headers=WINDOW)
    tracker.post(f'{ROOT}/profile', json={'id': '101'}, headers=WINDOW)
    assert tracker.get(f'{ROOT}/region').json['region'] == FIXTURE['region']
