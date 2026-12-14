"""Drive the built Tracker against the real local backend with offline Lucky Stats responses."""

import argparse
import functools
import json
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from io import BytesIO
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
from PIL import Image, ImageDraw
from werkzeug.serving import WSGIRequestHandler, make_server

from settings_browser import FixtureServer, QuietFiles


REPO = Path(__file__).resolve().parents[2]
ROOT = '/api/nucleome/luckystats'
BACKEND_TOKEN = 'browser-fixture-backend-token'
WINDOW_KEY = 'browser-fixture-window-key'
SETTINGS_URL = 'https://luckystats.gg/account?tab=api#api-keys'
NEARBY_LOGO = 'https://images.start.gg/images/tournament/8201/logo-fixture.svg'
ROW_PHOTOS = {'504': 'https://images.start.gg/images/user/504/avatar-fixture.png',
              '505': 'https://images.start.gg/images/user/505/avatar-fixture.png',
              '850': 'https://images.start.gg/images/user/850/avatar-fixture.png'}


def stock_fixture(folder):
    # Private checkouts have reference art for the screenshots. A public clone
    # can check the same image routing with a generated fixture.
    art = REPO / 'app/utility/tools/processor/csp_data' / folder / 'stock.png'
    if art.is_file():
        return art.read_bytes()
    with BytesIO() as png:
        Image.new('RGBA', (24, 24), '#74a7d6').save(png, format='PNG')
        return png.getvalue()


def seed_local_stocks(data_root):
    vanilla = Path(data_root) / 'utility/assets/vanilla'
    for folder, code in (('Falco', 'Fc'), ('Fox', 'Fx'), ('Marth', 'Ms'), ('Peach', 'Pe'), ('C. Falcon', 'Ca')):
        stock = vanilla / folder / f'Pl{code}Nr' / 'stock.png'
        stock.parent.mkdir(parents=True, exist_ok=True)
        stock.write_bytes(stock_fixture(folder))
    for costume in ('PlSkNr', 'PlSkBu'):
        relative = Path('Sheik') / costume / 'stock.png'
        stock = vanilla / relative
        stock.parent.mkdir(parents=True, exist_ok=True)
        stock.write_bytes((REPO / 'app/utility/assets/vanilla' / relative).read_bytes())


class QuietRequests(WSGIRequestHandler):
    def log(self, *_):
        pass


def local_network_only(event, args):
    if event == 'socket.getaddrinfo' and args[0] not in (None, '127.0.0.1', 'localhost', '::1'):
        raise OSError('The Lucky Stats browser check is offline.')
    if event == 'socket.connect' and isinstance(args[1], tuple) and args[1][0] not in ('127.0.0.1', '::1'):
        raise OSError('The Lucky Stats browser check is offline.')
    if event == 'open' and isinstance(args[0], (str, bytes)) and Path(os.fsdecode(args[0])).name.lower() == 'user.json':
        raise OSError('Use the fixture Slippi identity.')


def serve_backend(data_root, ready, stop):
    sys.addaudithook(local_network_only)
    sys.path.insert(0, str(REPO))
    sys.path.insert(0, str(REPO / 'app' / 'backend'))
    os.environ.update(NUCLEUS_ALLOW_DEV_DATA_ROOT='1', NUCLEUS_DATA_ROOT=data_root,
                      NUCLEUS_BACKEND_TOKEN=BACKEND_TOKEN, NUCLEUS_UI_APPROVAL_KEY=WINDOW_KEY,
                      NUCLEUS_WORKER='1', NUCLEUS_NUCLEOME='1', NUCLEUS_VAULT='0', NUCLEUS_ASSISTANT='0')

    from tests.luckystats_fixture import FIXTURE, fetch, large_rankings, response
    from play import accounts
    from tracker.luckystats import client
    from tracker.store import identity
    from tracker.video import anim_fetch

    accounts.launcher_user_file = lambda: None
    identity.get_netplay_identity = lambda: {'connectCode': 'NORTH#1', 'displayName': 'Northstar'}

    def fixture_get(url, **options):
        params = options['params']
        if params.get('q') == 'quota check':
            return response({'players': []}, headers={'X-RateLimit-Remaining-Hour': '3'})
        if params.get('q') == 'premium check':
            return response({'players': []}, headers={'X-RateLimit-Tier': 'premium'})
        if params.get('q') == 'blocked request':
            return response({}, 429, {'Retry-After': '30', 'X-RateLimit-Remaining-Hour': '0'})
        if params.get('q') == 'malformed alias':
            return response({'players': [{'id': '309', 'gamerTag': 'Northstar Jr.', 'aliases': {'bad': True}}]})
        if url.endswith('/players/resolve') and params.get('id') in ('204', '309'):
            player = FIXTURE['players'][1 if params['id'] == '204' else 2]
            avatar = ('https://unexpected.example/avatar.png' if params['id'] == '204'
                      else 'https://luckystats.gg/avatar-redirect.png')
            artwork = {'mainCharacterColorIndex': 2} if params['id'] == '309' else {}
            return response({'player': {**player, **artwork, 'profileImageUrl': avatar}})
        if url.endswith('/stream/players') and params['ids'] == '101,309':
            return response({'players': [], 'matchup': {'ok': True, 'winProbability': {'player1': True, 'player2': '0.4'}}})
        if url.endswith('/stream/players') and params.get('include_online') == 'true':
            stream = FIXTURE['streamOnline']
            matchup = {name: value for name, value in stream['matchup'].items() if name != 'player1WinProbability'}
            matchup['winProbability'] = {'player1': None, 'player2': 0.404}
            return response({**stream, 'matchup': matchup})
        if url.endswith('/events/resolve') and params.get('source') == 'startgg':
            event = FIXTURE['events'][0]
            if params['id'] == event['externalIds']['startggEventId']:
                return response({'event': event})
            if params['id'] != '39102':
                return response({}, 404)
            siblings = [{**sibling, 'url': 'https://start.gg.unexpected.example/event'} for sibling in event['otherEvents']]
            return response({'event': {**event, 'url': 'https://www.start.gg/tournament/harborline', 'otherEvents': siblings}})
        if url.endswith('/regions/resolve') and params.get('season_id') == '17':
            rankings = FIXTURE['pastRankings']
            rows = [{**row, 'playerUrl': 'https://unexpected.example/player'} if row['playerId'] == '101' else row
                    for row in rankings['rows']]
            return response({'region': {**FIXTURE['region'], 'rankings': {**rankings, 'rows': rows}}})
        if url.endswith('/regions/resolve') and params.get('slug') == 'nem':
            region = FIXTURE['region']
            rankings = large_rankings(params.get('limit', 25))
            rows = [{name: value for name, value in row.items() if name != 'profileImageUrl'} for row in rankings['rows']]
            return response({'region': {**region, 'rankings': {**rankings, 'rows': rows}}},
                            headers={'X-RateLimit-Tier': 'premium'})
        if url.endswith('/players/resolve') and 'ids' in params and params['source'] == 'luckystats':
            photos = {**ROW_PHOTOS, '204': FIXTURE['stream']['players'][1]['profileImageUrl']}
            ids = params['ids'].split(',')
            if '850' in ids:
                assert ids == list(map(str, range(826, 851))), 'Only the additional 25 rows need a picture lookup.'
            return response({'players': [{'id': i, 'profileImageUrl': photos[i]} for i in ids if i in photos]},
                            headers={'X-RateLimit-Tier': 'premium', 'X-RateLimit-Remaining-Hour': '50'})
        return fetch(url, **options)

    client.http_get = fixture_get
    anim_fetch.ensure_anim_zips = lambda: None
    from app import app
    with make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietRequests) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        ready.send(server.server_port)
        ready.close()
        stop.wait()
        server.shutdown()
        thread.join()


@contextmanager
def fixture_backend(data_root):
    spawn = multiprocessing.get_context('spawn')
    port, ready = spawn.Pipe(duplex=False)
    stop = spawn.Event()
    server = spawn.Process(target=serve_backend, args=(data_root, ready, stop))
    server.start()
    ready.close()
    try:
        assert port.poll(25), 'The fixture backend did not start.'
        yield f'http://127.0.0.1:{port.recv()}'
    finally:
        port.close()
        stop.set()
        server.join(10)
        if server.is_alive():
            server.terminate()
            server.join()
        assert server.exitcode == 0, 'The fixture backend did not shut down cleanly.'


BRACKET_EVENTS = {
    # fixture name -> (event id, tournament, entrants, start)
    'local16': (2001, 'Harborline Weekly 23', 16, 1793465000),
    'regional128': (2002, 'Bayside Regional 4', 128, 1793200000),
    'major1024': (2003, 'Northern Lights 2026', 1024, 1792900000),
    'single1024': (2004, 'Online Open 12', 1024, 1792600000),
    'roundRobin': (2005, 'Harborline Ladder 9', 12, 1792300000),
}


def bracket_fixtures():
    """The generated start.gg brackets (tests/frontend/bracketFixtures.mjs)."""
    node = shutil.which('node')
    assert node, 'node is needed to build the bracket fixtures.'
    out = subprocess.run([node, str(REPO / 'tests' / 'frontend' / 'bracketFixtures.mjs')],
                         capture_output=True, text=True, check=True, cwd=REPO)
    fixtures = json.loads(out.stdout)
    for name, (event_id, tournament, entrants, start) in BRACKET_EVENTS.items():
        fixture = fixtures[name]
        assert fixture['event_id'] == event_id
        fixture['event'] = {'id': event_id, 'game': 1, 'name': fixture['name'], 'tournament': tournament,
                            'slug': f'tournament/{tournament.lower().replace(" ", "-")}/event/melee-singles',
                            'entrants': entrants, 'start_at': start, 'city': 'Providence'}
        for own in fixture['run']:
            own['event'] = fixture['event']
    return fixtures


def event_sets_page(fixture, page, phase_group_ids):
    """One proxy page of an event's sets (40 per page, optional pool filter)."""
    sets = fixture['sets']
    if phase_group_ids:
        wanted = {str(i) for i in phase_group_ids}
        sets = [s for s in sets if str(s['pg']['id']) in wanted]
    pages = max(1, -(-len(sets) // 40))
    return {'event_id': fixture['event_id'], 'name': fixture['name'], 'total': len(sets),
            'total_pages': pages, 'sets': sets[(page - 1) * 40:page * 40]}


def event_phases_page(fixture, phase_id=None, page=1):
    """The proxy's event-phases answer: every phase with its first 16 pools,
    or one phase with 64 pools a page (bracketFixtures.mjs eventPhasesPage)."""
    per = 16 if phase_id is None else 64
    phases = [p for p in fixture['phases'] if phase_id is None or p['id'] == phase_id]
    return {'event_id': fixture['event_id'], 'name': fixture['name'], 'entrants': len(fixture['entrants']),
            'phases': [{**{k: v for k, v in p.items() if k != 'groups'}, 'groups_page': page,
                        'groups_total': len(p['groups']),
                        'groups_total_pages': min(20, max(1, -(-len(p['groups']) // per))),
                        'groups': p['groups'][(page - 1) * per:page * per]} for p in phases]}


def tournament_fixture():
    event = {'id': 1049210, 'game': 1, 'name': 'Melee Singles', 'tournament': 'Harborline Open 8',
             'slug': 'tournament/harborline-open-8/event/melee-singles', 'entrants': 192,
             'start_at': 1794679200, 'city': 'Providence'}
    slots = [
        {'entrant_id': 5, 'player_ids': [2501], 'name': 'Northstar', 'score': 2, 'seed': 9, 'placement': 2},
        {'entrant_id': 8, 'player_ids': [2502], 'name': 'Switchback', 'score': 1, 'seed': 4, 'placement': 3},
    ]
    own_set = {'id': 70001, 'round': 1, 'round_text': 'Winners Semifinal', 'winner_id': 5, 'slots': slots,
               'identifier': 'A', 'pg_id': 301, 'pg': {'id': 301, 'phase': 'Final bracket', 'label': '1'},
               'completed_at': 1794680400, 'event': event}
    final = {**own_set, 'id': 70002, 'round': 2, 'round_text': 'Grand Final', 'winner_id': 9,
             'slots': [{**slots[0], 'score': 1}, {'entrant_id': 9, 'name': 'Hightide', 'score': 3, 'seed': 2}]}
    losers = {**own_set, 'id': 70003, 'round': -2, 'round_text': 'Losers Final', 'winner_id': 9,
              'slots': [{**slots[1], 'score': 0}, {'entrant_id': 9, 'name': 'Hightide', 'score': 3, 'seed': 2}]}
    older = {**event, 'id': 1049209, 'tournament': 'Harborline Weekly 22',
             'slug': 'tournament/harborline-weekly-22/event/melee-singles', 'start_at': 1794070800}
    brackets = bracket_fixtures()
    runs = [own for fixture in brackets.values() for own in fixture['run']]
    placements = [{'event': fixture['event'], 'placement': fixture['placement']}
                  for fixture in brackets.values() if 'event' in fixture]
    return {
        'profile': {'gamer_tag': 'Northstar', 'prefix': 'NE'},
        'sets': {'player_id': 2501, 'gamer_tag': 'Northstar', 'total_pages': 1, 'total': 1 + len(runs),
                 'sets': [own_set, *runs]},
        'standings': {'standings': [{'event': event, 'placement': 2}, {'event': older, 'placement': 5}, *placements]},
        'event-sets': {'name': event['name'], 'total_pages': 1, 'total': 3, 'sets': [own_set, final, losers]},
        'brackets': {fixture['event_id']: fixture for fixture in brackets.values()},
        # the invitational's third pool fails once, so the view's Try again is exercised
        'flaky_pools': {brackets['invitational160']['phases'][0]['groups'][2]['id']},
        'phase_calls': [],
    }


def check_brackets(page, startgg, me_tab, history, startgg_requests, pictures, shots):
    """The start.gg bracket view on generated events: a 16-entrant local, a
    128-entrant regional (pools -> top 32), a 1,024-entrant major (pools ->
    top 64 -> top 8: your pools first, any other pool on demand), a 2,047-set
    single bracket for render/scroll timing, round-robin pools, and an event
    under way opened by id (phase list first, a flaky pool, a top bracket
    that hasn't started)."""
    brackets = startgg['brackets']
    view = page.locator('.tg-event-view')
    tgb = view.locator('.tgb')
    timings = {}

    def picture(name):
        if pictures and (not shots or name in shots):
            pictures.mkdir(parents=True, exist_ok=True)
            page.mouse.move(5, 5)
            view.evaluate("node => node.scrollIntoView({ block: 'start' })")
            page.screenshot(path=pictures / f'{name}.png', animations='disabled')

    def open_event(name):
        me_tab.click()
        history.locator('.tg-event').filter(has_text=name).click()
        expect(view.get_by_role('heading', name='start.gg bracket')).to_be_visible()
        expect(view.get_by_text('Pulling the bracket from start.gg')).to_have_count(0, timeout=20000)
        expect(tgb).to_be_visible()

    def requests_for(event_id):
        return sum(1 for request in startgg_requests if request == ('event-sets', event_id))

    # a local: one double-elimination bracket, every set on screen
    open_event('Harborline Weekly 23')
    expect(tgb.get_by_role('tablist')).to_have_count(0)
    expect(tgb.locator('.tgb-set')).to_have_count(30)
    expect(tgb.locator('.tgb-set--mine')).to_have_count(len(brackets[2001]['run']))
    for title in ('Winners Round 1', 'Winners Final', 'Grand Final', 'Losers Round 1', 'Losers Final'):
        expect(tgb.locator('.tgb-col-head strong', has_text=re.compile(f'^{title}$'))).to_have_count(1)
    expect(tgb.locator('.tgb-col-head small').first).to_have_text('Bo3')
    tgb.locator('.tgb-set--mine .tgb-slot').filter(has_text='Northstar').first.hover()
    expect(tgb.locator('.tgb-wire--hot').first).to_be_attached()
    page.mouse.move(5, 5)
    expect(tgb.locator('.tgb-wire--hot')).to_have_count(0)
    tgb.get_by_role('button', name=re.compile(r'^Winners Round 1 A:')).click()
    detail = page.get_by_role('dialog', name='Winners Round 1')
    expect(detail).to_contain_text('Winner goes toWinners Quarter-Final (I)')
    expect(detail).to_contain_text('Loser goes toLosers Round 1 (Q)')
    page.keyboard.press('Escape')
    picture('bracket-local')
    assert requests_for(2001) == 1

    # a regional: every pool loads; it opens on the player's deepest phase
    open_event('Bayside Regional 4')
    phases = tgb.get_by_role('tablist', name='Phases')
    expect(phases.get_by_role('tab')).to_have_count(2)
    expect(phases.get_by_role('tab', name='Top 32')).to_have_attribute('aria-selected', 'true')
    phases.get_by_role('tab', name='Pools').click()
    pools = tgb.get_by_role('group', name='Pools in Pools')
    expect(pools.get_by_role('button')).to_have_count(8)
    expect(pools.get_by_role('button').first).to_contain_text('You')
    expect(pools.get_by_role('button').first).to_have_attribute('aria-pressed', 'true')
    expect(tgb.locator('.tgb-exit').first).to_have_text('Top 32')
    assert requests_for(2002) == 7  # 270 sets, 40 a page

    # small events load all their sets and never ask for the phase list
    assert not [call for call in startgg['phase_calls'] if call[0] in (2001, 2002)]

    # a major: the player's pools load first; the phase list names every phase and pool
    open_event('Northern Lights 2026')
    expect(phases.get_by_role('tab')).to_have_count(3)
    expect(phases.get_by_role('tab', name='Top 64')).to_have_attribute('aria-selected', 'true')
    expect(tgb.locator('.tgb-set--flash')).to_have_count(1)
    expect(tgb.locator('.tgb-set--mine').first).to_be_visible()
    picture('bracket-top64')
    phases.get_by_role('tab', name='R1 Pools').click()
    expect(tgb.get_by_text('your pool', exact=False)).to_be_visible()
    tgb.get_by_role('button', name='Find me').click()
    expect(tgb.locator('.tgb-set--flash.tgb-set--mine')).to_have_count(1)
    expect(tgb.locator('.tgb-set--flash')).to_be_in_viewport()
    picture('bracket-pool-findme')
    assert requests_for(2003) == 5  # 177 sets in the player's two pools
    assert [call for call in startgg['phase_calls'] if call[0] == 2003] == [(2003, None)]

    # any other pool: the rest of the pool list when asked, then just that pool's sets
    major = brackets[2003]
    r1 = major['phases'][0]
    pools = tgb.get_by_role('group', name='Pools in R1 Pools')
    expect(pools.get_by_role('button').first).to_contain_text('You')
    pools.get_by_role('button', name='All 32 pools').click()
    expect(pools.get_by_role('button')).to_have_count(32)
    assert [call for call in startgg['phase_calls'] if call[0] == 2003] == [(2003, None), (2003, r1['id'])]
    pools.get_by_role('button', name='A1', exact=True).click()
    expect(tgb.locator('.tgb-where strong')).to_have_text('R1 Pools · Pool A1')
    expect(tgb.locator('.tgb-set').first).to_be_visible()
    assert requests_for(2003) == 7  # + Pool A1's 61 sets, two pages
    pools.get_by_role('button', name=re.compile('^D2')).click()
    pools.get_by_role('button', name='A1', exact=True).click()
    expect(tgb.locator('.tgb-set').first).to_be_visible()
    assert requests_for(2003) == 7  # loaded pools don't refetch
    tgb.get_by_label('Find a player in this event').fill(major['sets'][0]['slots'][0]['name'])
    tgb.get_by_role('button', name='Go').click()
    expect(tgb.get_by_role('button', name=re.compile('^Tracing'))).to_be_visible()
    picture('bracket-picker-1024')

    # 2,047 sets in one bracket (more than the proxy's 10-page cap, so it is
    # seeded into the bracket cache): mount time, mounted cards, scroll frames
    single = brackets[2004]
    pg_id = single['run'][0]['pg_id']
    page.evaluate('([k, v]) => sessionStorage.setItem(k, v)', [f'nucleus.startgg.eventsets.2004.{pg_id}', json.dumps(
        {'event_id': 2004, 'name': single['name'], 'total': len(single['sets']), 'sets': single['sets'], 'partial': False})])
    me_tab.click()
    started = time.perf_counter()
    history.locator('.tg-event').filter(has_text='Online Open 12').click()
    expect(tgb.locator('.tgb-set--flash')).to_have_count(1, timeout=20000)
    timings['open_ms'] = round((time.perf_counter() - started) * 1000)
    timings['sets'] = len(single['sets'])
    timings['mounted'] = tgb.locator('.tgb-set').count()
    assert timings['mounted'] < 300, timings
    sweep = """async steps => {
      const el = document.querySelector('.tgb-viewport')
      const gaps = []
      let last = performance.now()
      for (let i = 1; i <= steps; i += 1) {
        el.scrollTop = (el.scrollHeight - el.clientHeight) * i / steps
        el.scrollLeft = (el.scrollWidth - el.clientWidth) * ((i * 7) % steps) / steps
        await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))
        const now = performance.now()
        gaps.push((now - last) / 2)
        last = now
      }
      gaps.sort((a, b) => a - b)
      const avg = gaps.reduce((a, b) => a + b, 0) / gaps.length
      return { avg: +avg.toFixed(1), p95: +gaps[Math.floor(gaps.length * 0.95)].toFixed(1),
               max: +gaps[gaps.length - 1].toFixed(1), mounted: document.querySelectorAll('.tgb-set').length }
    }"""
    timings['scroll_100'] = page.evaluate(sweep, 240)
    tgb.get_by_role('button', name='Fit').click()
    expect(tgb.get_by_role('button', name='Reset zoom')).not_to_have_text('100%')
    timings['fit_zoom'] = tgb.get_by_role('button', name='Reset zoom').inner_text()
    timings['scroll_fit'] = page.evaluate(sweep, 240)
    tgb.get_by_role('button', name='Reset zoom').click()
    viewport_box = tgb.locator('.tgb-viewport').bounding_box()
    before = tgb.locator('.tgb-viewport').evaluate('el => [el.scrollLeft, el.scrollTop]')
    page.mouse.move(viewport_box['x'] + 400, viewport_box['y'] + 300)
    page.mouse.down()
    page.mouse.move(viewport_box['x'] + 250, viewport_box['y'] + 180, steps=8)
    page.mouse.up()
    after = tgb.locator('.tgb-viewport').evaluate('el => [el.scrollLeft, el.scrollTop]')
    assert after[0] > before[0] and after[1] > before[1], (before, after)
    expect(page.get_by_role('dialog')).to_have_count(0)
    for sweep_name in ('scroll_100', 'scroll_fit'):
        assert timings[sweep_name]['p95'] < 50, timings
    print('Bracket timings (2,047-set bracket):', json.dumps(timings))
    if pictures:
        pictures.mkdir(parents=True, exist_ok=True)
        (pictures / 'bracket-timings.json').write_text(json.dumps(timings, indent=2))

    # round-robin pools: a results grid instead of a bracket
    open_event('Harborline Ladder 9')
    grid = tgb.get_by_role('table', name='Pool A1 round robin results')
    expect(grid).to_be_visible()
    expect(grid.locator('tbody tr')).to_have_count(6)
    expect(grid.locator('tr.tgr-row--mine')).to_contain_text('Northstar')
    grid.locator('tr.tgr-row--mine .tgr-cell').first.click()
    expect(page.get_by_role('dialog', name=re.compile(r'^Round \d+ vs '))).to_be_visible()
    page.keyboard.press('Escape')
    picture('bracket-round-robin')

    # an event under way, opened by id: size unknown, no player, so the phase
    # list comes first and the deepest started phase opens on one pool
    invitational = brackets[2006]
    before = len(startgg_requests)
    page.get_by_role('button', name='Search events', exact=True).click()
    page.get_by_label('start.gg event ID or URL').fill('2006')
    page.get_by_role('button', name='Open start.gg bracket').click()
    expect(tgb.locator('.tgb-where strong')).to_have_text('Pools · Pool A1', timeout=20000)
    expect(tgb.locator('.tgb-set').first).to_be_visible()
    assert startgg_requests[before:] == [('event-phases', 2006), ('event-sets', 2006)]
    expect(phases.get_by_role('tab', name='Top 40')).to_contain_text('not started')
    pools = tgb.get_by_role('group', name='Pools in Pools')
    expect(pools.get_by_role('button')).to_have_count(10)
    pools.get_by_role('button', name='A3', exact=True).click()
    expect(tgb.get_by_role('alert')).to_have_text("Couldn't load Pool A3 from start.gg. Try again")
    tgb.get_by_role('alert').get_by_role('button', name='Try again').click()
    expect(tgb.locator('.tgb-where strong')).to_have_text('Pools · Pool A3')
    expect(tgb.locator('.tgb-set').first).to_be_visible()
    phases.get_by_role('tab', name='Top 40').click()
    expect(tgb.locator('.tgb-empty')).to_have_text("Top 40 hasn't started yet.")
    picture('bracket-not-started')
    assert startgg_requests[before:].count(('event-sets', 2006)) == 4  # A1, A3 twice, Top 40
    assert len(invitational['phases']) == 2


def nearby_fixture(payload):
    page = payload['page']

    def tournament(id_, name, slug, date, city, state, attendees, *events, logo=None):
        start = int(datetime.fromisoformat(date).timestamp())
        return {
            'id': id_, 'name': name, 'slug': f'tournament/{slug}', 'start_at': start, 'end_at': start + 86400,
            'city': city, 'addr_state': state, 'country_code': 'US', 'num_attendees': attendees,
            'online': False, 'has_online_events': False, 'images': [{'url': logo}] if logo else [],
            'events': [{'id': event_id, 'name': title, 'slug': f'tournament/{slug}/event/{event_slug}',
                        'num_entrants': entrants, 'start_at': start}
                       for event_id, title, event_slug, entrants in events],
        }

    harborline = tournament(8201, 'Harborline Open 8', 'harborline-open-8', '2026-12-12T18:00:00+00:00',
                            'Baltimore', 'MD', 96, (1049210, 'Melee Singles', 'melee-singles', 88),
                            (82102, 'Melee Doubles', 'melee-doubles', 24),
                            (82103, 'Ultimate Singles', 'ultimate-singles', 10), logo=NEARBY_LOGO)
    capital = tournament(8202, 'Capital Clashes', 'capital-clashes', '2026-12-19T17:00:00+00:00',
                         'College Park', 'MD', 38, (82201, 'Melee Singles', 'melee-singles', 38))
    ridge = tournament(8203, 'Blue Ridge Monthly', 'blue-ridge-monthly', '2027-01-09T18:00:00+00:00',
                       'Fairfax', 'VA', 57, (82301, 'Melee Singles', 'melee-singles', 52))
    state, when, online = payload['addrState'], payload['when'], payload['online']
    tournaments, total, pages = [], 0, 0
    if online == 'in-person':
        if state == 'MD' and when == 'upcoming':
            tournaments, total, pages = ([capital, harborline] if page == 1 else [ridge]), 3, 2
        elif state == 'VA' and when == 'upcoming':
            tournaments, total, pages = [capital], 1, 1
        elif state == 'MD':
            tournaments = [{**row, 'start_at': row['start_at'] - 30 * 86400} for row in (harborline, capital)]
            total, pages = 2, 1
    return {'page': page, 'per_page': 25, 'total': total, 'total_pages': pages, 'tournaments': tournaments}


def run(browser, origin, restart_backend, key, pictures, shots):
    backend_origin = restart_backend()
    viewport = {'width': 1440, 'height': 1400}
    context = browser.new_context(viewport=viewport, reduced_motion='reduce', locale='en-US', timezone_id='America/New_York')
    context.add_init_script(f"""(() => {{
      localStorage.setItem('nucleus_app_mode', 'nucleome')
      if (!sessionStorage.getItem('fixture-initialized')) {{
        localStorage.setItem('nucleome_active_tab', 'tournaments')
        localStorage.setItem('nucleus.startgg.slug', 'northstar-fixture')
        sessionStorage.setItem('fixture-initialized', '1')
      }}
      localStorage.setItem('settings_master_volume', '0')
      localStorage.setItem('vanilla_iso_path', 'C:/Temp/Example Games/Melee 1.02.iso')
      localStorage.setItem('slippi_dolphin_path', 'C:/Temp/Example Slippi/netplay')
      window.electron = {{
        backendPort: location.port,
        backendToken: {json.dumps(BACKEND_TOKEN)},
        uiApprovalKey: {json.dumps(WINDOW_KEY)},
        getAppVersion: async () => '0.10.2',
        openExternal: async url => {{ window.externalUrl = url }},
      }}
    }})()""")
    shell_responses = {
        '/api/jobs': {'jobs': []},
        '/api/account/discord': {'account': None, 'auth': {}},
        '/api/mex/setup/status': {'complete': True},
        '/api/mex/setup/health': {'problems': []},
        '/api/mex/settings/vanilla-iso': {'path': 'C:/Temp/Example Games/Melee 1.02.iso', 'configured': True, 'valid': True},
        '/api/mex/settings/slippi-path': {'path': 'C:/Temp/Example Slippi/netplay', 'configured': True, 'valid': True},
        '/api/mex/storage/metadata': {'characters': {}, 'stages': {}},
        '/api/nucleome/combos': {'combos': [], 'total': 0},
        '/api/nucleome/replays/status': {'index': {'count': 3}},
        '/api/nucleome/identity': {'user_codes': ['NORTH#1']},
        '/api/nucleome/replays': {'total': 3, 'games': [
            {'id': i, 'start_at': f'2026-11-14T18:{minute}:00Z', 'duration_s': 121,
             'stage': 31, 'user_port': 1, 'result': result}
            for i, (minute, result) in enumerate((('02', 'win'), ('07', 'loss'), ('13', 'win')), 1)
        ]},
    }
    startgg = tournament_fixture()
    startgg_requests = []
    nearby_requests = []
    posts_with_key = []
    lucky_requests = []
    check_region_before_pictures = False
    avatar_images = {}
    for url, background, shirt, skin, hair in (
        ('https://images.start.gg/images/user/101/avatar-fixture.png', '#2b6581', '#d3ab64', '#e7b588', '#352825'),
        ('https://d2lrv3m6ddtz3p.cloudfront.net/uploads/profiles/204/avatar-fixture.png', '#754d7f', '#70aa98', '#a66c4b', '#251d2e'),
        (ROW_PHOTOS['504'], '#3b6654', '#d58f63', '#dba77b', '#38271e'),
        (ROW_PHOTOS['505'], '#664858', '#92a0d8', '#c58760', '#271e26'),
        (ROW_PHOTOS['850'], '#6e543e', '#9dbd94', '#dcaf86', '#282832'),
    ):
        avatar = Image.new('RGB', (64, 64), background)
        draw = ImageDraw.Draw(avatar)
        draw.ellipse((8, 42, 56, 85), fill=shirt)
        draw.ellipse((17, 9, 47, 46), fill=skin)
        draw.pieslice((16, 6, 48, 37), 180, 360, fill=hair)
        draw.ellipse((24, 26, 27, 29), fill=hair)
        draw.ellipse((37, 26, 40, 29), fill=hair)
        draw.arc((26, 29, 38, 37), 10, 160, fill=hair, width=2)
        avatar_bytes = BytesIO()
        avatar.save(avatar_bytes, format='PNG')
        avatar_images[url] = avatar_bytes.getvalue()
    fixture_images = {
        '/class-world-fixture.svg': '<path fill="#f2ca78" d="M5 13l12 8 15-16 15 16 12-8-5 35H10z"/><path fill="#8f6432" d="M19 52h26v5H19z"/>',
        '/class-major-fixture.svg': '<path fill="#c7a7fc" d="M32 5l25 15v24L32 59 7 44V20z"/><path fill="#543f83" d="M32 15l14 9v16l-14 9-14-9V24z"/>',
        '/region-fixture.svg': '<rect width="64" height="64" rx="12" fill="#203f57"/><path fill="#8dd4dc" d="M9 46l15-25 11 15 7-12 14 22z"/><circle cx="42" cy="16" r="5" fill="#f2ca78"/>',
    }

    def route_request(route):
        nonlocal check_region_before_pictures
        url = urlsplit(route.request.url)
        assert key not in route.request.url
        if url.path == '/functions/v1/startgg-proxy':
            cors = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Methods': 'POST',
                    'Access-Control-Allow-Headers': 'authorization, apikey, x-client-info, content-type, x-region'}
            if route.request.method == 'OPTIONS':
                route.fulfill(status=204, headers=cors)
                return
            payload = route.request.post_data_json
            operation = payload.get('op', 'profile')
            startgg_requests.append((operation, payload.get('eventId')))
            if operation == 'tournaments':
                headers = route.request.all_headers()
                assert headers['authorization'] == 'Bearer ' + headers['apikey']
                assert set(payload) == {'op', 'countryCode', 'addrState', 'when', 'online', 'perPage', 'page'}
                assert payload['countryCode'] == 'US' and payload['perPage'] == 25
                request_key = (payload['addrState'], payload['when'], payload['online'], payload['page'])
                nearby_requests.append(request_key)
                if request_key == ('MD', 'recent', 'online', 1) and nearby_requests.count(request_key) == 1:
                    route.fulfill(status=503, json={'error': 'Fixture outage'}, headers=cors)
                else:
                    route.fulfill(json=nearby_fixture(payload), headers=cors)
            elif operation == 'event-sets' and payload['eventId'] == 82102:
                route.fulfill(json={'name': 'Melee Doubles', 'total_pages': 0, 'total': 0, 'sets': []}, headers=cors)
            elif operation == 'event-sets' and payload['eventId'] in startgg['brackets']:
                bracket = startgg['brackets'][payload['eventId']]
                pools = payload.get('phaseGroupIds')
                if pools and pools[0] in startgg['flaky_pools']:
                    startgg['flaky_pools'].discard(pools[0])
                    route.fulfill(status=503, json={'error': 'Fixture outage'}, headers=cors)
                else:
                    route.fulfill(json=event_sets_page(bracket, payload.get('page', 1), pools), headers=cors)
            elif operation == 'event-phases':
                assert set(payload) <= {'op', 'eventId', 'phaseId', 'page'}
                startgg['phase_calls'].append((payload['eventId'], payload.get('phaseId')))
                assert ('page' in payload) == ('phaseId' in payload)
                bracket = startgg['brackets'].get(payload['eventId'])
                if bracket is None:  # Harborline Open 8: the pool list is down, the view falls back
                    route.fulfill(status=503, json={'error': 'start.gg error 503'}, headers=cors)
                else:
                    route.fulfill(json=event_phases_page(bracket, payload.get('phaseId'), payload.get('page', 1)),
                                  headers=cors)
            else:
                route.fulfill(json=startgg[operation], headers=cors)
        elif url.geturl() in avatar_images:
            assert not any(name in route.request.headers for name in ('authorization', 'cookie', 'referer'))
            route.fulfill(content_type='image/png', body=avatar_images[url.geturl()], headers={'Access-Control-Allow-Origin': '*'})
        elif url.geturl() == 'https://luckystats.gg/stockicons/13.png':
            route.fulfill(content_type='image/png', body=stock_fixture('Pikachu'), headers={'Access-Control-Allow-Origin': '*'})
        elif url.geturl() == NEARBY_LOGO:
            route.fulfill(content_type='image/svg+xml', headers={'Access-Control-Allow-Origin': '*'}, body=
                          '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
                          '<rect width="64" height="64" fill="#254841"/><path d="M7 43h50M14 43V30q18-21 36 0v13" '
                          'fill="none" stroke="#a4efd4" stroke-width="4"/><circle cx="32" cy="17" r="5" fill="#f0c982"/></svg>')
        elif (url.hostname == 'luckystats.gg' and url.path in fixture_images
              or url.geturl() == 'https://d2lrv3m6ddtz3p.cloudfront.net/uploads/regions/13/banner-fixture.svg'):
            route.fulfill(content_type='image/svg+xml', headers={'Access-Control-Allow-Origin': '*'}, body=
                          f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
                          f'{fixture_images.get(url.path, fixture_images["/region-fixture.svg"])}</svg>')
        elif url.hostname == 'luckystats.gg' and url.path in ('/avatar-redirect.png', '/class-redirect.svg'):
            route.fulfill(status=302, headers={'Location': 'https://unexpected.example/redirected-avatar.png',
                                               'Access-Control-Allow-Origin': '*'})
        elif f'{url.scheme}://{url.netloc}' != origin:
            route.abort()
        elif url.path.startswith((ROOT + '/', '/api/nucleome/stock/')):
            if url.path.startswith(ROOT + '/'):
                lucky_requests.append(route.request.url)
            if check_region_before_pictures and url.path == f'{ROOT}/players/pictures':
                stock = standings.get_by_role('row', name='Cinderline').locator('.lucky-avatar-stock')
                expect(stock).to_have_attribute('src', re.compile('/stock/12/0$'))
                check_region_before_pictures = False
            if key in (route.request.post_data or ''):
                assert url.path == f'{ROOT}/connection' and route.request.method == 'POST'
                posts_with_key.append(url.path)
            tail = url.path + (f'?{url.query}' if url.query else '')
            actual = route.fetch(url=backend_origin + tail, max_redirects=0)
            if url.path.startswith(ROOT + '/'):
                assert key not in actual.text()
            route.fulfill(response=actual)
        elif url.path.startswith('/api/'):
            route.fulfill(json={'success': True, **shell_responses.get(url.path, {})})
        elif url.path.startswith('/socket.io/'):
            route.abort()
        else:
            route.continue_()

    context.route('**/*', route_request)
    context.route_web_socket('**/*', lambda sock: sock.close())
    page = context.new_page()
    errors = []
    remote_requests = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda request: remote_requests.append(request.url) if request.url.startswith('https:') else None)

    def shot(name, element=None):
        page.locator('.lucky-page').evaluate("page => { page.closest('.app-panel--scroll').scrollTop = 0 }")
        page.mouse.move(10, 90)
        if pictures and (not shots or name in shots):
            pictures.mkdir(parents=True, exist_ok=True)
            target = element if element is not None else page
            target.screenshot(path=pictures / f'{name}.png', animations='disabled')
        page.set_viewport_size({'width': 1024, 'height': 720})
        assert page.locator('.lucky-page, .lucky-table-scroll').evaluate_all(
            'elements => elements.every(el => el.scrollWidth <= el.clientWidth + 1)'
        ), f'{name} overflows at the minimum window width'
        page.set_viewport_size(viewport)

    def check_image(locator):
        expect(locator).to_be_visible()
        expect(locator).to_have_js_property('complete', True)
        assert locator.evaluate('img => img.complete && img.naturalWidth > 0')

    def check_stock(container, character, costume=0):
        image = container.locator('.lucky-avatar-stock')
        expect(image).to_have_attribute('src', re.compile(f'/stock/{character}/{costume}$'))
        check_image(image)

    header_tools = page.locator('.lucky-page-header .lucky-page-tools')
    disconnect = header_tools.get_by_role('button', name='Disconnect', exact=True)

    def check_credit():
        expect(page.get_by_role('link', name='LuckyStats.gg', exact=True)).to_have_count(1)
        credit = header_tools.get_by_role('link', name='LuckyStats.gg', exact=True)
        check_image(credit.locator('img'))
        expect(credit).to_have_attribute('href', 'https://luckystats.gg/')
        return credit

    def search(text):
        page.get_by_label('Player tag').fill(text)
        page.get_by_role('button', name='Search', exact=True).click()

    page.goto(origin)
    tab = page.get_by_role('button', name='Lucky Stats', exact=True)
    expect(tab).to_have_class('tab active')
    check_image(tab.locator('img'))
    expect(page.get_by_role('button', name='Tournaments', exact=True)).to_have_count(0)
    me_tab = page.get_by_role('button', name='Me', exact=True)
    expect(me_tab).to_have_attribute('aria-pressed', 'true')
    expect(page.get_by_role('heading', name='Connect Lucky Stats')).to_be_visible()
    history = page.get_by_role('region', name='My tournaments')
    history_event = history.locator('.tg-event').filter(has_text='Harborline Open 8')
    expect(history_event).to_contain_text('2nd')
    expect(history.get_by_text('Tournament data provided by start.gg — your results, always free.', exact=True)).to_be_visible()
    expect(disconnect).to_have_count(0)
    check_credit().click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/'
    assert [urlsplit(url).path for url in lucky_requests] == [f'{ROOT}/connection']
    shot('me-no-key')
    for name in ('Players', 'Region', 'Fantasy'):
        page.get_by_role('button', name=name, exact=True).click()
        expect(page.get_by_role('heading', name='Connect Lucky Stats')).to_be_visible()
        expect(history).to_be_hidden()
    me_tab.click()
    history_event.click()
    expect(page.get_by_role('button', name='Events', exact=True)).to_have_attribute('aria-pressed', 'true')
    bracket_view = page.locator('.tg-event-view')
    expect(bracket_view.get_by_role('heading', name='start.gg bracket')).to_be_visible()
    bracket_set = bracket_view.locator('.tgb').get_by_role('button', name='Northstar', exact=False).first
    expect(bracket_set).to_have_class('tgb-set tgb-set--watch tgb-set--mine')
    # the pool list is down for this event: the player's own pools still show, said plainly
    expect(bracket_view.get_by_text("start.gg's pool list didn't load, so only the pools you played in are shown.",
                                    exact=False)).to_be_visible()
    bracket_set.click()
    detail = page.get_by_role('dialog', name='Winners Semifinal vs Switchback')
    expect(detail.get_by_role('button', name='▶ G1', exact=True)).to_be_visible()
    shot('set-detail')
    detail.get_by_role('button', name='Close').click()
    bracket_view.locator('.tgb').get_by_role('button', name='Switchback', exact=False).last.click()
    expect(page.get_by_role('dialog', name='Losers Final')).to_contain_text('Hightide')
    page.keyboard.press('Escape')
    assert [urlsplit(url).path for url in lucky_requests] == [f'{ROOT}/connection']
    assert ('event-sets', 1049210) in startgg_requests
    check_brackets(page, startgg, me_tab, history, startgg_requests, pictures, shots)

    page.evaluate("localStorage.removeItem('nucleus.startgg.slug')")
    page.reload()
    expect(history.get_by_role('button', name='Link start.gg')).to_be_visible()
    events_tab = page.get_by_role('button', name='Events', exact=True)
    events_tab.click()
    near = page.get_by_role('region', name='Near me')
    expect(near.get_by_label('Country')).to_have_value('US')
    expect(near.get_by_label('State', exact=True)).to_have_value('')
    expect(near.get_by_role('button', name='Save location')).to_be_disabled()
    assert not nearby_requests
    shot('nearby-picker', near)
    near.get_by_label('Country').select_option('CA')
    expect(near.get_by_label('Province or territory', exact=True)).to_have_value('')
    near.get_by_label('Country').select_option('JP')
    expect(near.get_by_label('State', exact=True)).to_have_count(0)
    expect(near.get_by_role('button', name='Save location')).to_be_enabled()
    near.get_by_label('Country').select_option('US')
    near.get_by_label('State', exact=True).select_option('MD')
    near.get_by_text('Also nearby states', exact=True).click()
    near.get_by_role('checkbox', name='Virginia', exact=True).check()
    requests_before = len(lucky_requests)
    brackets_before = startgg_requests.count(('event-sets', 82102))
    near.get_by_role('button', name='Save location').click()
    rows = near.get_by_role('list', name='Nearby tournaments').get_by_role('listitem')
    expect(rows).to_have_count(2)
    expect(rows.first).to_contain_text('Harborline Open 8')
    expect(rows.first).to_contain_text('Sat, Dec 12, 2026, 1:00 PM')
    expect(rows.first).to_contain_text('Baltimore, MD · 96 attendees')
    expect(rows.first).to_contain_text('88 entrants')
    expect(rows.first).to_contain_text('24 entrants')
    expect(near.get_by_role('button', name=re.compile('Ultimate'))).to_have_count(0)
    check_image(rows.first.locator('.lucky-near-logo img'))
    assert nearby_requests == [('MD', 'upcoming', 'in-person', 1), ('VA', 'upcoming', 'in-person', 1)]
    assert len(lucky_requests) == requests_before
    assert startgg_requests.count(('event-sets', 82102)) == brackets_before
    shot('nearby-results', near)
    near.get_by_role('button', name='Load more').click()
    expect(rows).to_have_count(3)
    expect(rows.last).to_contain_text('Blue Ridge Monthly')
    expect(near.get_by_role('button', name='Load more')).to_have_count(0)
    assert nearby_requests[-1] == ('MD', 'upcoming', 'in-person', 2)
    near.get_by_role('button', name='Recent', exact=True).click()
    expect(rows.first).to_contain_text('Capital Clashes')
    near.get_by_role('button', name='Online', exact=True).click()
    expect(near.get_by_role('alert')).to_contain_text('could not be loaded')
    near.get_by_role('button', name='Try again').click()
    expect(near.get_by_role('status')).to_have_text('No Melee tournaments found for this location and filters.')
    assert nearby_requests.count(('VA', 'recent', 'online', 1)) == 1
    near.get_by_role('button', name='In person', exact=True).click()
    near.get_by_role('button', name='Upcoming', exact=True).click()
    expect(rows).to_have_count(3)
    nearby_before = len(nearby_requests)
    me_tab.click()
    events_tab.click()
    expect(rows).to_have_count(3)
    page.reload()
    events_tab.click()
    expect(rows).to_have_count(3)
    expect(near.get_by_text('Maryland, United States · Also looking in Virginia', exact=True)).to_be_visible()
    assert len(nearby_requests) == nearby_before
    requests_before = len(lucky_requests)
    near.get_by_role('button', name='Open Melee Doubles at Harborline Open 8').click()
    expect(bracket_view.get_by_role('status')).to_have_text('Bracket not published yet.')
    bracket_view.get_by_role('link', name='View on start.gg').click()
    assert page.evaluate('window.externalUrl') == 'https://www.start.gg/tournament/harborline-open-8/event/melee-doubles'
    assert startgg_requests.count(('event-sets', 82102)) == brackets_before + 1
    assert len(lucky_requests) == requests_before
    near.get_by_role('button', name='Open Melee Singles at Harborline Open 8').click()
    expect(bracket_view.locator('.tgb .tgb-set')).to_have_count(3)
    expect(bracket_view.locator('.tgb-where strong')).to_have_text('Final bracket')
    expect(bracket_view.get_by_role('status')).to_have_count(0)
    page.evaluate("localStorage.setItem('nucleus.startgg.slug', 'northstar-fixture')")
    page.reload()
    me_tab.click()
    page.get_by_role('link', name='Account Settings').click()
    assert page.evaluate('window.externalUrl') == SETTINGS_URL
    page.get_by_label('API key').fill(key)
    page.get_by_role('button', name='Check key').click()

    expect(page.get_by_role('heading', name='Find your player profile')).to_be_visible()
    region_tab = page.get_by_role('button', name='Region', exact=True)
    requests_before = len(lucky_requests)
    region_tab.click()
    expect(page.get_by_role('heading', name='Find your region')).to_be_visible()
    expect(page.get_by_label('Region name')).to_have_value('')
    assert len(lucky_requests) == requests_before
    page.get_by_label('Region name').fill('nem')
    page.get_by_role('button', name='Search', exact=True).click()
    page.get_by_role('button', name='Show standings: New England Melee').click()
    standings = page.get_by_role('table', name='PR standings')
    expect(standings.get_by_role('row', name='Northstar', exact=False)).to_be_visible()
    expect(standings.locator('.lucky-own-row')).to_have_count(0)
    expect(page.get_by_text('Back to my region')).to_have_count(0)
    me_tab.click()

    expect(page.get_by_label('Player tag')).to_have_value('')
    requests_before = len(lucky_requests)
    search(key)
    expect(page.get_by_role('alert')).to_have_text('That looks like your API key — paste it in Settings, not search')
    expect(page.get_by_label('Player tag')).to_have_value('')
    assert len(lucky_requests) == requests_before
    search('Northstar')
    expect(page.get_by_role('button', name='This is me: Northstar Jr.')).to_be_visible()
    results = page.get_by_role('list', name='Player tag search results')
    check_image(results.get_by_role('listitem').filter(has_text='NStar').locator('.lucky-avatar img'))
    check_stock(results.get_by_role('listitem').filter(has_text='Northstar Jr.'), 19)
    picked = page.get_by_role('button', name='This is me: Northstar', exact=True)
    expect(picked).to_be_visible()
    picked.click()

    own = page.get_by_role('region', name='Northstar player card')
    expect(own.get_by_text('World rank #72 · RD 54.2')).to_be_visible()
    expect(own.get_by_text('Also known as NStar')).to_be_visible()
    expect(own.get_by_text('Fox 84.2% / Falco 15.8%', exact=False)).to_be_visible()
    expect(own.get_by_text('1,836.2', exact=True)).to_be_visible()
    expect(own.get_by_text('Catch me at the Harborline weeklies', exact=False)).to_be_visible()
    check_credit()
    expect(disconnect).to_be_visible()
    check_image(own.locator('.lucky-avatar img'))
    check_image(own.locator('img.lucky-class-icon'))
    check_image(own.locator('img.lucky-region-icon'))
    expect(own.get_by_text('Platinum', exact=True)).to_be_visible()
    expect(own.get_by_text('World Class', exact=True)).to_be_visible()
    expect(own.get_by_text('Class rank #19', exact=True)).to_be_visible()
    expect(own.get_by_text('1,003–417', exact=True)).to_be_visible()
    expect(own.get_by_text('Top 12.4%', exact=True)).to_be_visible()
    expect(own.get_by_text('Top 21%', exact=True)).to_be_visible()
    expect(own.get_by_text('Twitch · northstarmelee', exact=True)).to_be_visible()
    expect(own.locator('[aria-label="Player socials"] a')).to_have_count(0)
    expect(page.get_by_role('table', name='Character ratings').get_by_text('Falco')).to_be_visible()
    expect(page.get_by_text('OVR+', exact=True)).to_be_visible()
    page.get_by_role('link', name='View Lucky Stats profile').click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/player/101'
    for section in ('Elo history', 'Tournament history', 'Head-to-head history', 'Premium analytics'):
        page.get_by_role('link', name=f'View on Lucky Stats — {section}', exact=True).click()
        assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/player/101'
    shot('me')

    page.evaluate("localStorage.removeItem('nucleus.startgg.slug')")
    page.reload()
    expect(own).to_be_visible()
    expect(history.get_by_role('button', name='Link start.gg')).to_be_visible()
    own.get_by_role('button', name='Find an event', exact=True).click()
    expect(near.get_by_role('button', name='Open Melee Singles at Harborline Open 8')).to_be_visible()
    requests_before = len(lucky_requests)
    near.get_by_role('button', name='Open Melee Singles at Harborline Open 8').click()
    expect(page.get_by_role('table', name='Event standings')).to_be_visible()
    expect(bracket_set).to_be_visible()
    resolved = list(map(urlsplit, lucky_requests[requests_before:]))
    assert resolved[0].path == f'{ROOT}/event'
    assert parse_qs(resolved[0].query) == {'id': ['1049210'], 'source': ['startgg']}
    page.get_by_role('button', name='Search events', exact=True).click()
    page.get_by_label('Tournament or bracket name').fill('harborline')
    page.get_by_role('button', name='Search', exact=True).click()
    page.get_by_role('button', name='Open event: Harborline Open 8 · Melee Singles').click()
    expect(page.get_by_role('table', name='Event standings')).to_be_visible()
    expect(bracket_set).to_be_visible()
    page.evaluate("localStorage.setItem('nucleus.startgg.slug', 'northstar-fixture')")

    backend_origin = restart_backend()
    requests_before = len(lucky_requests)
    page.reload()
    expect(own.get_by_text('World rank #72 · RD 54.2')).to_be_visible()
    assert [urlsplit(url).path for url in lucky_requests[requests_before:]] == [f'{ROOT}/connection', f'{ROOT}/profile']
    history_event.click()
    expect(page.get_by_role('table', name='Event standings')).to_be_visible()
    expect(bracket_set).to_be_visible()
    me_tab.click()
    page.get_by_role('button', name='Find an event').click()
    page.get_by_label('Tournament or bracket name').fill('harborline')
    page.get_by_role('button', name='Search', exact=True).click()
    page.get_by_role('button', name='Open event: Harborline Open 8 · Melee Singles').click()
    event = page.get_by_role('region', name='Event details')
    expect(event.get_by_role('heading', name='Harborline Open 8')).to_be_visible()
    expect(event.get_by_text('Providence, RI, US', exact=False)).to_be_visible()
    expect(event.get_by_text('Nov 14, 2026', exact=False)).to_be_visible()
    expect(event.get_by_text('National', exact=True)).to_be_visible()
    expect(event.get_by_text('363', exact=True)).to_be_visible()
    expect(event.get_by_text('21', exact=True)).to_be_visible()
    event.get_by_role('link', name='View Lucky Stats event').click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/event/48210'
    event_table = event.get_by_role('table', name='Event standings')
    event_own = event_table.get_by_role('row', name='Northstar', exact=False)
    expect(event_own).to_contain_text('2,046.7')
    expect(event_own).to_contain_text('(you)')
    check_credit()
    expect(bracket_set).to_be_visible()
    check_image(event_own.locator('img.lucky-class-icon'))
    check_image(event_own.locator('.lucky-avatar img'))
    check_stock(event_table.get_by_role('row', name='Hightide'), 19)
    shot('event-standings')
    event.get_by_role('button', name='Open bracket').click()
    expect(event.get_by_text('Melee Doubles', exact=False)).to_be_visible()
    page.get_by_role('button', name='Search events', exact=True).click()
    page.get_by_text('Look up by ID or slug').click()
    page.get_by_label('Event ID or tournament slug').fill('39102')
    page.get_by_role('button', name='Look up event').click()
    expect(page.get_by_role('alert')).to_contain_text('Choose which source')
    page.get_by_role('button', name='Start.gg', exact=True).click()
    expect(event_table).to_be_visible()
    event.get_by_role('link', name='View on Start.gg').click()
    assert page.evaluate('window.externalUrl') == 'https://www.start.gg/tournament/harborline'
    expect(event.get_by_text('Melee Doubles')).to_be_visible()
    expect(event.get_by_role('link', name='View on Lucky Stats', exact=True)).to_have_count(0)
    event_table.get_by_role('button', name='Switchback', exact=True).click()
    opponent = page.get_by_role('region', name='Switchback player card')
    expect(opponent).to_be_visible()

    search('Switchback')
    page.get_by_role('button', name='Compare: Switchback').click()
    head_to_head = page.get_by_role('region', name='Head-to-head')
    expect(head_to_head.get_by_text('14 wins', exact=True)).to_be_visible()
    expect(head_to_head.get_by_text('11 wins', exact=True)).to_be_visible()
    expect(head_to_head.get_by_text('Win probability · rating estimate', exact=True)).to_be_visible()
    expect(head_to_head.get_by_role('table', name='Projected Elo change').get_by_text('Rating estimate', exact=False)).to_be_visible()
    online = head_to_head.get_by_role('checkbox', name='Include online sets')
    online.check()
    expect(head_to_head.get_by_text('22 wins', exact=True)).to_be_visible()
    expect(head_to_head.get_by_text('59.6%', exact=True)).to_be_visible()
    expect(head_to_head.get_by_text('+6.1', exact=True)).to_be_visible()
    check_credit()
    for tag in ('Northstar', 'Switchback'):
        compared = head_to_head.locator('.lucky-matchup-player').filter(has_text=tag)
        check_image(compared.locator('.lucky-avatar--compare img'))
    expect(head_to_head.locator('img.lucky-class-icon')).to_have_count(2)
    expect(head_to_head.locator('img.lucky-region-icon')).to_have_count(2)
    check_image(opponent.locator('img.lucky-class-icon'))
    check_image(opponent.locator('img.lucky-region-icon'))
    head_to_head.get_by_role('link', name='View on Lucky Stats — Head-to-head history', exact=True).click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/player/204'
    shot('compare')
    online.uncheck()
    expect(head_to_head.get_by_text('14 wins', exact=True)).to_be_visible()
    expect(page.get_by_text('Batch player lookup')).to_have_count(0)

    requests_before = len(lucky_requests)
    check_region_before_pictures = True
    region_tab.click()
    expect(page.get_by_text('Fall 2026 · Provisional standings')).to_be_visible()
    for tag in ('Cinderline', 'Cairn'):
        photo = standings.get_by_role('row', name=tag).locator('.lucky-avatar--row img')
        expect(photo).to_have_attribute('src', re.compile('^blob:'))
        check_image(photo)
    assert not check_region_before_pictures
    assert [urlsplit(url).path for url in lucky_requests[requests_before:]] == [f'{ROOT}/region', f'{ROOT}/players/pictures']
    expect(page.get_by_label('Lucky Stats request quota')).to_contain_text('50/60 left this hour')
    regional_own = standings.get_by_role('row', name='Northstar', exact=False)
    expect(regional_own).to_contain_text('1,882.7')
    expect(regional_own).to_contain_text('19–6')
    expect(regional_own).to_contain_text('(you)')
    expect(regional_own).to_have_class('lucky-own-row')
    check_image(regional_own.locator('img.lucky-class-icon'))
    check_image(regional_own.locator('.lucky-avatar--row img'))
    check_image(standings.get_by_role('row', name='Switchback').locator('.lucky-avatar--row img'))
    check_stock(standings.get_by_role('row', name='Hightide'), 19)
    check_stock(standings.get_by_role('row', name='Driftwood'), 2)
    hosted_stock = standings.get_by_role('row', name='Papertrail').locator('.lucky-avatar-stock')
    expect(hosted_stock).to_have_attribute('src', re.compile('^blob:'))
    check_image(hosted_stock)
    region = page.get_by_role('region', name='Regional power rankings')
    expect(region.get_by_role('heading', name='New England Melee')).to_be_visible()
    check_image(region.locator('img.lucky-region-emblem'))
    check_credit()
    expect(page.get_by_text('412 members · 184 tournaments')).to_be_visible()
    expect(page.get_by_label('Region name')).to_have_count(0)
    shot('region-table')
    expect(region.get_by_text('Showing 25 of 181 players')).to_be_visible()
    requests_before = len(lucky_requests)
    region.get_by_role('button', name='Show 50').click()
    expect(region.get_by_text('Showing 50 of 181 players')).to_be_visible()
    expect(region.get_by_text("Lucky Stats' API returns the top 50")).to_be_visible()
    expect(region.get_by_role('button', name='Show 50')).to_have_count(0)
    expect(standings.locator('tbody tr')).to_have_count(50)
    last = standings.get_by_role('row', name='Alder')
    last.scroll_into_view_if_needed()
    picture = last.locator('.lucky-avatar--row img')
    expect(picture).to_have_js_property('complete', True)
    check_image(picture)
    expanded_requests = list(map(urlsplit, lucky_requests[requests_before:]))
    assert [request.path for request in expanded_requests] == [f'{ROOT}/region', f'{ROOT}/players/pictures']
    assert parse_qs(expanded_requests[0].query) == {'slug': ['nem'], 'limit': ['50']}
    shot('region-table-50')
    requests_before = len(lucky_requests)
    me_tab.click()
    expect(standings).to_be_hidden()
    region_tab.click()
    expect(regional_own).to_be_visible()
    assert len(lucky_requests) == requests_before

    season = page.get_by_label('PR season')
    season.select_option('17')
    expect(page.get_by_text('Summer 2026 · Published PR', exact=True)).to_be_visible()
    expect(region.get_by_text("Lucky Stats' API returns the top 50")).to_have_count(0)
    expect(standings.get_by_role('row', name='Northstar', exact=False)).to_contain_text('33–10')
    expect(standings.get_by_role('rowheader', name='Northstar', exact=False)).to_be_visible()
    expect(standings.get_by_role('link', name='Northstar')).to_have_count(0)
    check_image(regional_own.locator('.lucky-avatar--row img'))
    page.get_by_role('link', name='View Lucky Stats region').click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/crews/nem'
    page.get_by_role('button', name='View another region').click()
    expect(page.get_by_label('Region name')).to_have_value('')
    page.get_by_label('Region name').fill('mdva')
    page.get_by_role('button', name='Search', exact=True).click()
    page.get_by_role('button', name='Show standings: Mid-Atlantic Melee').click()
    expect(region.get_by_role('heading', name='Mid-Atlantic Melee')).to_be_visible()
    expect(standings.get_by_text('Ridgeline')).to_be_visible()
    expect(page.get_by_label('Region name')).to_have_count(0)
    requests_before = len(lucky_requests)
    page.get_by_role('button', name='Back to my region').click()
    expect(region.get_by_role('heading', name='New England Melee')).to_be_visible()
    expect(regional_own).to_contain_text('33–10')
    expect(season).to_have_value('17')
    assert all(urlsplit(url).path == f'{ROOT}/players/pictures' for url in lucky_requests[requests_before:])
    season.select_option('')
    expect(page.get_by_text('Fall 2026 · Provisional standings')).to_be_visible()

    page.get_by_role('button', name='Fantasy', exact=True).click()
    fantasy_status = page.get_by_label('Contest status')
    fantasy_contest = page.get_by_role('region', name='Fantasy contest')
    fantasy_status.select_option('locked')
    expect(page.get_by_role('button', name='Open contest: Midwest Melee Open')).to_be_visible()
    expect(page.get_by_role('button', name='Open contest: Harborline Finals')).to_have_count(0)
    page.get_by_role('button', name='Open contest: Midwest Melee Open').click()
    expect(fantasy_contest.get_by_role('link', name='View contest on Lucky Stats')).to_be_visible()
    expect(fantasy_contest.get_by_role('link', name='Enter on Lucky Stats')).to_have_count(0)
    expect(fantasy_contest.get_by_role('link', name='Edit my draft on Lucky Stats')).to_have_count(0)
    fantasy_status.select_option('settled')
    expect(page.get_by_role('button', name='Open contest: Harborline Open 8')).to_be_visible()
    fantasy_status.select_option('open')
    page.get_by_role('button', name='Open contest: Harborline Doubles Cup').click()
    fantasy_contest.get_by_role('link', name='Enter on Lucky Stats').click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/fantasymelee?contest=2201'
    page.get_by_role('button', name='Open contest: Harborline Finals').click()
    expect(page.get_by_text('Champion pick · Northstar')).to_be_visible()
    expect(page.get_by_role('table', name='Fantasy draft pool').get_by_role('row', name='Northstar', exact=False)).to_contain_text('39')
    fantasy_contest.get_by_role('link', name='Edit my draft on Lucky Stats').click()
    assert page.evaluate('window.externalUrl') == 'https://luckystats.gg/fantasymelee?contest=2200'
    page.get_by_role('button', name='Load global').click()
    expect(page.get_by_role('table', name='Global standings').get_by_text('The Bracket Breakers')).to_be_visible()
    check_credit()
    page.get_by_label('Your league ID').fill('43')
    page.get_by_role('button', name='Load league').click()
    expect(page.get_by_role('alert')).to_contain_text('league membership')
    page.get_by_label('Your league ID').fill('42')
    page.get_by_role('button', name='Load league').click()
    league = page.get_by_role('table', name='League standings')
    expect(league.get_by_text('Ocean State')).to_be_visible()
    league.scroll_into_view_if_needed()
    request_count = len(lucky_requests)
    page.get_by_role('button', name='Players', exact=True).hover()
    page.mouse.wheel(0, -600)
    expect(league.get_by_text('Ocean State')).to_be_visible()
    assert len(lucky_requests) == request_count

    page.get_by_role('button', name='Players', exact=True).click()
    search('premium check')
    expect(page.get_by_role('heading', name='Batch player lookup')).to_be_visible()
    page.get_by_label('Player IDs', exact=True).fill('101,204')
    page.get_by_label('Player ID source').select_option('startgg')
    page.get_by_role('button', name='Look up players').click()
    expect(page.get_by_role('button', name='Open player', exact=True)).to_have_count(2)
    check_credit()
    search('malformed alias')
    expect(page.get_by_role('list', name='Player tag search results').locator('.lucky-avatar--initials')).to_have_text('NJ')
    with (page.expect_request('https://luckystats.gg/avatar-redirect.png'),
          page.expect_request('https://luckystats.gg/class-redirect.svg')):
        page.get_by_role('button', name='Compare: Northstar Jr.').click()
    redirected = page.get_by_role('region', name='Northstar Jr. player card')
    check_stock(redirected, 19, 2)
    check_stock(head_to_head.locator('.lucky-matchup-player').filter(has_text='Northstar Jr.'), 19, 2)
    shot('default-avatar', redirected)
    expect(redirected.get_by_text('Ranked', exact=True)).to_be_visible()
    expect(redirected.locator('img.lucky-class-icon')).to_have_count(0)
    expect(head_to_head.locator('.lucky-odds-label')).to_have_text('—Win probability—')
    expect(head_to_head.locator('.lucky-odds-track')).to_have_count(0)
    assert 'https://luckystats.gg/avatar-redirect.png' in remote_requests
    assert avatar_images.keys() <= set(remote_requests)
    assert all(not urlsplit(url).hostname.endswith('unexpected.example') for url in remote_requests)
    search('quota check')
    expect(page.get_by_text('3/60 left this hour · 286/300 left this day')).to_be_visible()
    search('blocked request')
    expect(page.get_by_role('alert')).to_contain_text('Lucky Stats has reached its request limit.')
    expect(page.get_by_role('status').filter(has_text='Try again in')).to_be_visible()
    disconnect.click()
    expect(page.get_by_role('heading', name='Connect Lucky Stats')).to_be_visible()
    check_credit()
    expect(disconnect).to_have_count(0)
    assert posts_with_key == [f'{ROOT}/connection']
    assert key not in page.evaluate('JSON.stringify(localStorage)')
    assert not errors, errors
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--pictures', type=Path)
    parser.add_argument('--picture', action='append',
                        choices=('me', 'me-no-key', 'compare', 'event-standings', 'region-table', 'region-table-50',
                                 'set-detail', 'default-avatar', 'nearby-picker', 'nearby-results',
                                 'bracket-local', 'bracket-top64', 'bracket-pool-findme', 'bracket-picker-1024',
                                 'bracket-round-robin', 'bracket-not-started'))
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    assert (args.bundle / 'index.html').is_file(), 'Build the renderer first.'
    sys.path.insert(0, str(REPO))
    from tests.luckystats_fixture import KEY
    scratch = REPO / 'app' / 'scratch'
    scratch.mkdir(parents=True, exist_ok=True)
    files = functools.partial(QuietFiles, directory=args.bundle.resolve())
    with (tempfile.TemporaryDirectory(prefix='luckystats-browser-', dir=scratch) as data_root,
          FixtureServer(('127.0.0.1', 0), files) as renderer,
          ExitStack() as backends,
          sync_playwright() as playwright):
        seed_local_stocks(data_root)
        threading.Thread(target=renderer.serve_forever, daemon=True).start()

        def restart_backend():
            backends.close()
            return backends.enter_context(fixture_backend(data_root))

        browser = playwright.chromium.launch(channel=args.channel, args=[
            '--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
        ])
        try:
            run(browser, f'http://127.0.0.1:{renderer.server_port}', restart_backend, KEY, args.pictures, args.picture)
        finally:
            browser.close()
            renderer.shutdown()
    print('Lucky Stats browser checks passed.')


if __name__ == '__main__':
    main()
