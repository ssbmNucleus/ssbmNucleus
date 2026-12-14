"""Offline HTTP fixtures adapted from the Lucky Stats API guide and OpenAPI 1.2.0.

Search summaries, fantasy leaderboards, and stream projections have no complete
sample bodies in the guide. Those fixtures add representative fields to exercise
the documented behaviors, including rows with and without artwork and a stream
sample without odds or deltas.
"""

import json
from io import BytesIO
from pathlib import Path

from urllib3.response import HTTPResponse


KEY = 'l7_fixture_no_live_credentials'
API = 'https://luckystats.gg/api/v1/'
FIXTURE = json.loads((Path(__file__).parent / 'fixtures' / 'luckystats.json').read_text(encoding='utf-8'))


def large_rankings(limit):
    rankings = FIXTURE['region']['rankings']
    names = ('Redwood Rivet Brook Flint Summit Spruce Coast Juniper Azure Quill Birch Slate Reed '
             'Dune Cedar Harbor Bayou Cairngorm Bronze Sable Thistle Fir Badger Fern Comet Moss '
             'Gale Lantern Torrent Zephyr Finch Wave Haven Sorrel Oak Tern Kestrel Dusk Pine Vale Prism Alder').split()
    extra = [{'rank': rank, 'playerId': str(800 + rank), 'gamerTag': name,
              'rating': 1740 - 6 * rank, 'mainCharacter': ('Falco', 'Peach', 'Fox', 'Marth')[rank % 4],
              'wins': 16 - rank // 5, 'losses': 4 + rank % 7, 'attendance': 3 + rank % 6}
             for rank, name in enumerate(names, len(rankings['rows']) + 1)]
    rows = (rankings['rows'] + extra)[:limit]
    return {**rankings, 'total': 181, 'returned': len(rows), 'rows': rows}


def response(payload, status=200, headers=None):
    return raw_response(json.dumps(payload).encode('utf-8'), status, headers)


def raw_response(body, status=200, headers=None):
    return HTTPResponse(body=BytesIO(body), status=status, preload_content=False, headers={
        'X-RateLimit-Tier': 'free',
        'X-RateLimit-Limit-Hour': '60',
        'X-RateLimit-Remaining-Hour': '51',
        'X-RateLimit-Limit-Day': '300',
        'X-RateLimit-Remaining-Day': '286',
        **(headers or {}),
    })


def fetch(url, *, params, headers, timeout):
    assert url.startswith(API) and KEY not in url and KEY not in str(params)
    assert headers == {'Authorization': f'Bearer {KEY}', 'Accept': 'application/json', 'Accept-Encoding': 'identity'}
    assert timeout
    path = url.removeprefix(API)
    players = FIXTURE['players']
    region = FIXTURE['region']
    if path == 'players/search':
        query = params['q'].casefold()
        summary_fields = ('id', 'gamerTag', 'aliases', 'url', 'externalIds', 'primaryRegion', 'mainCharacter', 'profileImageUrl')
        matches = [{field: player[field] for field in summary_fields if field in player} for player in players
                   if any(query in tag.casefold() for tag in [player['gamerTag'], *player['aliases']])]
        return response({'players': matches[:params['limit']]})
    if path == 'players/resolve':
        if 'ids' in params:
            assert params == {'ids': '101,204', 'source': 'startgg', 'id_type': 'id'}
            return response({'players': players[:2]}, headers={'X-RateLimit-Tier': 'premium'})
        assert params['source'] == 'luckystats'
        for player in players:
            if params['id'] == player['id']:
                return response({'player': player})
        return response({}, 404)
    if path == 'stream/players':
        assert params['ids'] == '101,204' and params['source'] == 'luckystats'
        return response(FIXTURE['streamOnline' if params.get('include_online') == 'true' else 'stream'])
    if path == 'regions/search':
        matches = [item for item in (region, FIXTURE['otherRegion'])
                   if params['q'].casefold() in (item['name'].casefold(), item['slug'])]
        return response({'regions': [{field: item[field] for field in ('id', 'name', 'slug', 'url')}
                                     for item in matches]})
    if path == 'regions/resolve':
        selector = {name: value for name, value in params.items() if name != 'season_id'}
        region = next((item for item in (region, FIXTURE['otherRegion'])
                       if selector in ({'slug': item['slug']}, {'id': item['id']})), None)
        if region is None:
            return response({}, 404)
        if 'season_id' in params:
            assert region['slug'] == 'nem' and params['season_id'] == '17'
            return response({'region': {**region, 'rankings': FIXTURE['pastRankings']}})
        return response({'region': region})
    if path == 'events/search':
        found = [event for event in FIXTURE['events']
                 if params['q'].casefold() in event['tournament']['name'].casefold()]
        return response({'events': [{field: event[field] for field in ('id', 'name', 'tournament', 'url')}
                                    for event in found[:params['limit']]]})
    if path == 'events/resolve':
        assert params['standings_limit'] == 32
        if params['id'] == '39102' and 'source' not in params:
            return response({'error': 'ambiguous_id', 'allowed_sources': ['startgg', 'luckystats']}, 409)
        event = next((item for item in FIXTURE['events'] if item['id'] == params['id']), None)
        if params['id'] == '39102' and params.get('source') == 'startgg':
            event = FIXTURE['events'][0]
        return response({'event': event}) if event else response({}, 404)
    if path == 'fantasy/contests':
        contests = [item for item in FIXTURE['contests'] if params.get('status', item['status']) == item['status']]
        return response({'contests': [{name: value for name, value in item.items() if name != 'pool'} for item in contests]})
    if path == 'fantasy/contests/resolve':
        contest = next((item for item in FIXTURE['contests'] if item['id'] == params.get('id', '2200')), None)
        if not contest:
            return response({}, 404)
        return response({'contest': contest, 'myDraft': FIXTURE['myDraft'] if contest['id'] == '2200' else None})
    if path == 'fantasy/leaderboard':
        league_id = params.get('league_id')
        if league_id not in (None, '42'):
            return response({'error': 'league_membership_required'}, 403)
        scale = 'leagueStandings' if league_id else 'globalStandings'
        standings = {scale: FIXTURE[scale]}
        if params.get('contest_id') == '2200':
            standings['eventStandings'] = FIXTURE['eventStandings']
        return response(standings)
    raise AssertionError(f'Unexpected fixture endpoint {path}')
