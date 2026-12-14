"""Exercise the built desktop renderer with a fake Electron bridge and loopback fixtures.

Run against a build with VITE_PLAY_PREVIEW=1 and VITE_ASSISTANT_PREVIEW=1:
    python tests/frontend/settings_browser.py <bundle-directory> [--picture <output.png>] [--ai-picture <output.png>]
"""
import argparse
import functools
import io
import json
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from collections import Counter
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ISO = 'C:/Temp/Example Games/Melee 1.02.iso'
CHOSEN_ISO = 'C:/Temp/Example Games/Selected Melee.iso'
SLIPPI = 'C:/Temp/Example Slippi/netplay'
OLD_SLIPPI = 'C:/Temp/Example Old Slippi/netplay'
MOVED_ISO = 'C:/Temp/Example Games/Moved Melee.iso'
REPLAY = 'C:/Temp/Example Replays/Practice'
GAME_WINDOW = '/api/play/settings-window'
CLIENT_API = '/api/play/client/managed'
CLIENT_VERSION = '0.1.1'
CLIENT_UPDATE = '0.1.2'
STAGED_UPDATE = f'Update to {CLIENT_UPDATE} ready, used from the next game.'
CANCELLED_UPDATE = 'The Nucleus Unlocked update was canceled.'
GAME_START_ERROR = 'The Melee disc could not be read.'
SETTINGS_START_ERROR = 'The game executable could not start.'
CHECK_ERROR = 'Could not check for updates. The server did not respond.'
DEV_FOLDER = 'C:/Temp/Example Games/Development Client'
TEST_FEED = 'Development: this backend reads a local test feed, signed with a test key.'
TABS = {
    'general': ('General', None),
    'setup': ('Files & setup', None),
    'patreon': ('Account', None),
    'account': ('Account', None),
    'storage': ('Storage & backups', None),
    'nucleus': ('Nucleus', 'Tools & Vault'),
    'ai': ('Nucleus', 'AI'),
    'tracker': ('Tracker', 'Replays'),
    'replays': ('Tracker', 'Replays'),
    'tournaments': ('Account', None),
    'cloud': ('Tracker', 'Cloud'),
    'unlocked': ('Unlocked', None),
}
CARDS = {
    'general': ['Sound', 'Updates', 'Community', 'Bug Report', 'Credits'],
    'setup': ['Vanilla ISO', 'Slippi Dolphin', 'First-Time Setup'],
    'account': ['Account', 'Tournament profile'],
    'storage': ['Data location', 'Vault Backup & Restore'],
    'nucleus': ['Melee Unlocked', 'Skin export', 'Texture Pack', 'Storage Statistics', 'Clear Storage'],
    'ai': ['Connect your own AI', 'Model import tools', 'Creation toolkit'],
    'replays': ['Replay folders'],
    'cloud': ['Cloud library'],
}


ACTIONS = {
    'Updates': ['Check for Updates'],
    'Community': ['Join Discord'],
    'Bug Report': ['Report a Bug'],
    'Credits': ['View credits'],
    'Account': ['Sign In', 'Create an account', 'Forgot password?', 'Sign in with Discord', 'Link Patreon', 'View tiers'],
    'Data location': ['Choose drive or parent folder…'],
    'Vault Backup & Restore': ['Export Vault', 'Import Vault'],
    'First-Time Setup': ['Run Setup Again'],
    'Melee Unlocked': ['Browse', 'Browse'],
    'Skin export': ['Export skins'],
    'Texture Pack': ['Clear'],
    'Clear Storage': ['Clear Storage'],
    'Connect your own AI': ['Copy'],
    'Creation toolkit': ['Setup guide ↗'],
    'Replay folders': [f'Remove {REPLAY}', 'Add folder…', 'Scan replays'],
    'Tournament profile': ['Connect start.gg'],
}


def run(browser, origin, picture, ai_picture=None):
    context = browser.new_context(viewport={'width': 1240, 'height': 1060}, reduced_motion='reduce')
    context.add_init_script("""(() => {
      localStorage.setItem('nucleus_app_mode', localStorage.getItem('nucleus_app_mode') || 'nucleus')
      localStorage.setItem('settings_master_volume', '0')
      localStorage.setItem('vanilla_iso_path', 'C:/Temp/Example Games/Melee 1.02.iso')
      localStorage.setItem('slippi_dolphin_path', 'C:/Temp/Example Old Slippi/netplay')
      const updateListeners = new Set()
      window.offerFixtureUpdate = update => updateListeners.forEach(listener => listener(update))
      window.electron = {
        backendPort: location.port, uiApprovalKey: 'fixture-key',
        getAppVersion: async () => '0.10.0',
        onUpdateAvailable: callback => {
          updateListeners.add(callback)
          return () => updateListeners.delete(callback)
        },
        checkForUpdate: async () => ({ success: true, update: null }),
        getMcpLaunch: async () => ({ command: 'C:/Temp/Example/Nucleus.exe', args: ['--mcp'] }),
        getUpdateStatus: async () => ({ update: null }),
        getStorageLocation: async () => ({ success: true, currentRoot: 'C:/Temp/Example Data', scratchRoot: 'C:/Temp/Example Data/Temp' }),
        openExternal: async url => { window.fixtureExternalUrl = url },
        openIsoDialog: async () => 'C:/Temp/Example Games/Selected Melee.iso',
        selectDirectory: async () => 'C:/Temp/Example Slippi/netplay',
        onNucleusPatreon: callback => { window.fixturePatreonLink = callback; return () => {} },
      }
    })()""")
    managed = {'state': 'installed', 'installed': {'version': CLIENT_VERSION}, 'checkedAt': 1795540000}
    state = {'iso': None, 'iso_missing': True, 'detected_iso': None, 'slippi': None, 'slippi_missing': True,
             'detected_slippi': None, 'broken': False, 'no_client': False, 'dev_client': False,
             'cpu_supported': True, 'game_job': None, 'job_socket_connected': False,
             'job_socket_enabled': True,
             'setup_complete': True,
             'entitlement': None, 'pledge_active': False,
             'devices': [], 'delay_slippi': False, 'sync_job': None}
    calls = Counter()
    pending_verification = []
    job_polls = []
    job_events = []

    def publish_game_job(job):
        job.setdefault('created_at', time.time())
        state['game_job'] = job if job['status'] == 'running' else None
        event = '42' + json.dumps(['job', job])
        if job_polls:
            job_polls.pop(0).fulfill(content_type='text/plain', body=event)
        else:
            job_events.append(event)

    def finish_game_job(**result):
        job = state['game_job']
        publish_game_job({**job, 'status': 'done', 'seq': job['seq'] + 1, 'ended_at': time.time(), **result})

    def route_request(route):
        request = route.request
        url = urlsplit(request.url)
        if url.path == '/functions/v1/ai-entitlement' and state['entitlement'] is not None:
            calls['entitlement'] += request.method == 'POST'
            route.fulfill(json=state['entitlement'], headers={'Access-Control-Allow-Origin': origin,
                          'Access-Control-Allow-Headers': '*', 'Access-Control-Allow-Methods': 'POST, OPTIONS'})
            return
        if f'{url.scheme}://{url.netloc}' != origin:
            route.abort()
            return
        if url.path == '/socket.io/':
            if not state['job_socket_enabled']:
                route.abort()
                return
            # Keep the polling transport open to deliver the same job events as the desktop backend.
            if request.method == 'POST':
                route.fulfill(content_type='text/plain', body='ok')
            elif 'sid=' not in url.query:
                state['job_socket_connected'] = False
                job_polls.clear()
                job_events.clear()
                route.fulfill(content_type='text/plain', body=(
                    '0{"sid":"fixture","upgrades":[],"pingInterval":120000,"pingTimeout":20000,"maxPayload":1000000}'
                ))
            elif not state['job_socket_connected']:
                state['job_socket_connected'] = True
                route.fulfill(content_type='text/plain', body='40{"sid":"fixture-socket"}')
            elif job_events:
                route.fulfill(content_type='text/plain', body=job_events.pop(0))
            else:
                job_polls.append(route)
            return
        if not url.path.startswith('/api/'):
            route.continue_()
            return
        calls[request.method, url.path] += 1

        iso_setting = '/api/mex/settings/vanilla-iso'
        slippi_setting = '/api/mex/settings/slippi-path'
        if url.path == iso_setting and request.method == 'POST':
            assert request.headers['x-nucleus-ui-key'] == 'fixture-key'
            body = request.post_data_json
            if 'legacyPath' in body:
                state['iso'] = state['iso'] or body['legacyPath']
            else:
                state['iso'] = body['isoPath']
                state['iso_missing'] = False
        if url.path == iso_setting and request.method == 'DELETE':
            assert request.headers['x-nucleus-ui-key'] == 'fixture-key'
            state['iso'] = None
        if url.path == '/api/mex/verify-iso' and state['iso_missing']:
            route.fulfill(status=404, json={'success': False, 'error': 'ISO file not found', 'reason': 'missing'})
            return
        if url.path == slippi_setting and request.method in ('POST', 'DELETE'):
            assert request.headers['x-nucleus-ui-key'] == 'fixture-key'
            body = request.post_data_json if request.method == 'POST' else {}
            if 'legacyPath' in body:
                state['slippi'] = state['slippi'] or body['legacyPath']
            else:
                state['slippi'] = body.get('slippiPath')
                state['slippi_missing'] = False
        if url.path == slippi_setting + '/verify' and state['delay_slippi']:
            pending_verification.append(route)
            return
        if url.path == slippi_setting + '/verify' and state['slippi_missing']:
            route.fulfill(json={'success': False, 'error': 'Slippi Dolphin folder not found', 'missing': True})
            return
        if url.path == GAME_WINDOW:
            assert request.method == 'POST' and request.headers['x-nucleus-ui-key'] == 'fixture-key'
            job_id = f"fixture-settings-window-{calls['POST', GAME_WINDOW]}"
            publish_game_job({'id': job_id, 'kind': 'play_launch', 'status': 'running', 'seq': 1,
                              'params': {'settingsWindow': True}, 'extra': {'phase': 'launching'},
                              'started_at': time.time()})
            route.fulfill(json={'success': True, 'job_id': job_id})
            return
        if url.path == '/api/play/launch/retail':
            assert request.method == 'POST'
            route.fulfill(status=400, json={'success': False, 'error': GAME_START_ERROR})
            return
        if url.path == CLIENT_API + '/check' and request.post_data_json['force']:
            managed['checkedAt'] = time.time()
            if not managed.get('checkError'):
                managed['verifiedAt'] = managed['checkedAt']
        if request.method == 'POST' and url.path in (CLIENT_API + '/install', CLIENT_API + '/update', CLIENT_API + '/cancel'):
            assert request.headers['x-nucleus-ui-key'] == 'fixture-key'
            action = url.path.rsplit('/', 1)[-1]
            if action == 'cancel':
                assert managed['job']
                if managed['job']['action'] == 'update':
                    managed.update(error=CANCELLED_UPDATE, errorAction='update', updateErrorAt=time.time(), retryPlay=True)
                managed['job'] = None
            else:
                assert not managed.get('job')
                managed.update(error=None, errorAction=None, updateErrorAt=None, retryPlay=False)
                managed['job'] = {'id': 'fixture-client-job', 'action': action, 'progress': 0.42,
                                  'detail': 'Downloading 131 of 312 MB', 'phase': 'downloading'}
        if url.path == '/api/nucleome/vault/token':
            state['pledge_active'] = request.post_data_json.get('active', state['pledge_active'])
        if url.path == '/api/nucleome/vault/pair':
            state['devices'] = [{'id': 'fixture-phone', 'label': request.post_data_json['label']}]
        if url.path == '/api/nucleome/vault/sync':
            state['sync_job'] = {'id': 'fixture-sync', 'kind': 'cloud_sync', 'status': 'running',
                                 'created_at': time.time(), 'started_at': time.time(), 'extra': {'done': 2, 'total': 5}}
        client = {'set': not state['no_client'], 'source': 'managed' if not state['no_client'] else None,
                  'valid': not (state['broken'] or state['no_client']), 'cpuBaseline': 'AVX2', 'playback': True,
                  'cpuSupported': state['cpu_supported'], 'error': 'Client needs repair.' if state['broken'] else None}
        if state['dev_client']:
            client.update(source='dev', folder=DEV_FOLDER, version='1.0.9')
        entries = [{'id': 'retail', 'name': 'Nucleus Unlocked', 'builtin': True, 'defaultTarget': 'mu',
                    'description': 'Mods, online lobbies and training, built in.',
                    'targets': {'mu': {'available': True}}}]
        bodies = {
            '/api/jobs': {'jobs': [job for job in (state['sync_job'], state['game_job']) if job]},
            '/api/jobs/fixture-sync': {'job': state['sync_job']},
            '/api/account/discord': {'account': None, 'auth': {}},
            '/api/mex/setup/status': {'complete': state['setup_complete']},
            '/api/mex/setup/health': {'problems': []},
            '/api/mex/setup/auto-detect': {'isoPath': state['detected_iso'], 'slippiPath': state['detected_slippi']},
            '/api/mex/verify-iso': {'valid': True},
            iso_setting: {'path': state['iso'], 'configured': True, 'valid': True},
            slippi_setting: {'path': state['slippi'], 'configured': True, 'valid': True},
            slippi_setting + '/verify': {'valid': True},
            '/api/mex/texture-pack/stats': {'stats': {'exists': True, 'fileCount': 2, 'size': 256}},
            '/api/mex/project/create': {'projectPath': 'Fixture.mexproj'},
            '/api/mex/project/open': {'project': {'name': 'Settings fixture project'}, 'generation': 1},
            '/api/mex/storage/metadata': {'characters': {}, 'stages': {}},
            '/api/mex/storage/stats': {'stats': {'storage': 0, 'projects': 0}},
            '/api/nucleome/replays': {'games': [], 'replays': [], 'total': 0, 'months': []},
            '/api/nucleome/replays/months': {'months': []},
            '/api/nucleome/replays/folders': {'folders': [
                {'name': 'Slippi Launcher', 'path': 'C:/Temp/Example Replays/Online', 'source': 'slippi', 'available': True},
                {'name': 'Nucleus Unlocked', 'path': 'C:/Temp/Example Replays/Unlocked', 'source': 'unlocked', 'available': True},
                {'name': 'Practice', 'path': REPLAY, 'source': 'added', 'available': True},
            ]},
            '/api/nucleome/vault/status': {'configured': state['entitlement'] is not None, 'auto_scan': True,
                                          'pledge_active': state['pledge_active']},
            '/api/nucleome/vault/devices': {'devices': state['devices']},
            '/api/nucleome/vault/pair': {'pair_url': 'https://example.test/fixture-pair', 'label': 'Fixture phone'},
            '/api/nucleome/vault/sync': {'job_id': 'fixture-sync'},
            '/api/nucleome/vault/activity': {'upload_history': [], 'shared_links': []},
            '/api/play/audio': {'volume': 70, 'music': 100, 'music_muted': 0},
            CLIENT_API + '/check': {'managed': managed},
            '/api/play/shelf': {
                'entries': entries, 'platform': {'supported': True}, 'client': client,
                'managed': managed,
                'retailIso': {'set': bool(state['iso']) and not state['iso_missing'],
                              'path': None if state['iso_missing'] else state['iso'],
                              'missing': state['iso'] if state['iso_missing'] else None},
            },
        }
        route.fulfill(json={'success': True, **bodies.get(url.path, {})})

    context.route('**/*', route_request)
    context.route_web_socket('**/*', lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(7000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('dialog', lambda dialog: dialog.accept())
    page.goto(origin)
    header = page.locator('.app-header .app-tabs')
    mode_menu = page.get_by_role('navigation', name='App mode')
    settings = page.locator('.settings-container')
    categories = settings.get_by_role('tablist', name='Settings categories')
    frames = {}

    def capture(shelf=False):
        page.locator('.brand-logo-image').first.evaluate('(image) => image.decode()')
        if shelf:
            page.locator('.play-art-nucleus-logo').evaluate('(image) => image.decode()')
        return page.screenshot(animations='disabled')

    def tab(name):
        return categories.get_by_role('tab', name=name, exact=True)

    def assert_destination(section):
        category, subtab = TABS[section]
        expect(tab(category)).to_have_attribute('aria-selected', 'true')
        if subtab:
            expect(settings.get_by_role('tablist', name=category + ' settings').get_by_role(
                'tab', name=subtab, exact=True,
            )).to_have_attribute('aria-selected', 'true')

    def open_link(section):
        page.evaluate("(section) => window.dispatchEvent(new CustomEvent('nucleus:open-settings', { detail: { section } }))", section)
        assert_destination(section)

    for mode, default, label, heading in [
        ('Nucleus', 'nucleus', 'nucleus', 'Melee Unlocked'),
        ('Tracker', 'tracker', 'nucleome', 'Replay folders'),
        ('Unlocked', 'unlocked', 'play', None),
    ]:
        mode_menu.get_by_role('button', name=mode, exact=True).click()
        header.get_by_role('button', name='Settings', exact=True).click()
        assert_destination(default)
        if heading:
            expect(settings.get_by_role('heading', name=heading, exact=True)).to_be_visible()
        expect(page.locator('html')).to_have_attribute('data-mode', label)
        expect(settings).to_have_count(1)
        if label == 'play':
            expect(settings.get_by_role('button', name='Game settings', exact=True)).to_be_enabled()
            expect(settings.get_by_text(f'Nucleus Unlocked {CLIENT_VERSION}', exact=True)).to_be_visible()
        if picture and label != 'nucleome':
            if label == 'nucleus':
                open_link('setup')
                expect(settings.get_by_role('button', name='Find ISO')).to_be_visible()
                expect(settings.get_by_role('button', name='Find Slippi Dolphin')).to_be_visible()
            frames[label] = capture()
        for section in TABS:
            open_link(section)

    # With every card mounted, check its owning panel and the absence of copies.
    for section, headings in CARDS.items():
        open_link(section)
        for heading in headings:
            card = settings.get_by_role('heading', name=heading, exact=True)
            expect(card).to_be_visible()
            expect(settings.get_by_role('heading', name=heading, exact=True, include_hidden=True)).to_have_count(1)
            owner = card.locator("xpath=ancestor::section[contains(@class,'settings-section')][1]")
            for name, count in Counter(ACTIONS.get(heading, [])).items():
                expect(owner.get_by_role('button', name=name, exact=True)).to_have_count(count)
    open_link('unlocked')
    expect(settings.get_by_role('slider', include_hidden=True)).to_have_count(1)
    game_settings = settings.locator('.play-settings')
    expect(game_settings.get_by_role('button')).to_have_count(1)
    expect(game_settings.locator('p')).to_have_count(1)
    expect(game_settings.get_by_role('status')).to_have_text(f'Nucleus Unlocked {CLIENT_VERSION}')
    expect(settings.get_by_role('heading', name='Nucleus Unlocked', exact=True)).to_have_count(0)
    expect(settings.get_by_role('button', name='Check for updates', exact=True)).to_have_count(0)

    def launch_settings(button):
        with page.expect_response(lambda response: response.url.endswith(GAME_WINDOW)) as opened:
            button.click()
        assert opened.value.ok

    launch_settings(game_settings.get_by_role('button', name='Game settings', exact=True))
    expect(game_settings.get_by_role('button', name='Settings window open', exact=True)).to_be_disabled()
    assert calls['POST', GAME_WINDOW] == 1
    finish_game_job(status='failed', error=SETTINGS_START_ERROR)
    expect(game_settings.get_by_role('button', name='Game settings', exact=True)).to_be_enabled()
    expect(game_settings.get_by_role('alert')).to_have_text(SETTINGS_START_ERROR)
    header.get_by_role('button', name='Games', exact=True).click()
    play_page = page.locator('.play-app')
    games_settings = play_page.locator('.play-header')
    expect(play_page.get_by_role('alert').filter(has_text=SETTINGS_START_ERROR)).to_be_visible()
    launch_settings(games_settings.get_by_role('button', name='Game settings', exact=True))
    assert calls['POST', GAME_WINDOW] == 2
    expect(settings).not_to_be_visible()
    expect(games_settings.get_by_role('button', name='Settings window open', exact=True)).to_be_disabled()
    expect(play_page.get_by_role('alert').filter(has_text=SETTINGS_START_ERROR)).to_have_count(0)
    finish_game_job()
    expect(games_settings.get_by_role('button', name='Game settings', exact=True)).to_be_enabled()
    header.get_by_role('button', name='Settings', exact=True).click()
    expect(game_settings.get_by_role('alert')).to_have_count(0)

    open_link('setup')
    disc = settings.locator('section.settings-section').filter(has=page.get_by_role('heading', name='Vanilla ISO'))
    dolphin = settings.locator('section.settings-section').filter(has=page.get_by_role('heading', name='Slippi Dolphin'))
    expect(disc.get_by_text(ISO, exact=True)).to_be_visible()
    expect(disc.get_by_role('button', name='Browse', exact=True)).to_be_enabled()
    expect(dolphin.get_by_text(OLD_SLIPPI, exact=True)).to_be_visible()
    expect(dolphin.get_by_role('button', name='Find Slippi Dolphin')).to_be_enabled()
    dolphin.get_by_role('button', name='Browse', exact=True).click()
    expect(dolphin.get_by_text(SLIPPI, exact=True)).to_be_visible()
    assert state['slippi'] == SLIPPI

    state['detected_iso'] = ISO
    disc.get_by_role('button', name='Find ISO').click()
    expect(settings.get_by_text('Valid vanilla Melee 1.02 ISO!')).to_be_visible()
    assert state['iso'] == ISO and not state['iso_missing']

    # Changes made outside the renderer arrive in the mounted sections on focus.
    state.update(iso=MOVED_ISO, iso_missing=True, slippi=OLD_SLIPPI, slippi_missing=True)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(disc.get_by_text(MOVED_ISO, exact=True)).to_be_visible()
    expect(dolphin.get_by_text(OLD_SLIPPI, exact=True)).to_be_visible()
    disc.get_by_role('button', name='Browse', exact=True).click()
    expect(disc.get_by_text(CHOSEN_ISO, exact=True)).to_be_visible()
    assert state['iso'] == CHOSEN_ISO
    state['detected_slippi'] = SLIPPI
    dolphin.get_by_role('button', name='Find Slippi Dolphin').click()
    expect(dolphin.get_by_text(SLIPPI, exact=True)).to_be_visible()
    assert state['slippi'] == SLIPPI
    state['detected_slippi'] = None

    # A reply for a folder cleared during verification cannot strand Browse.
    open_link('general')
    state['delay_slippi'] = True
    open_link('setup')
    expect(dolphin.get_by_role('button', name='Verifying...')).to_be_disabled()
    dolphin.get_by_title('Clear Slippi path').click()
    expect(dolphin.get_by_role('button', name='Browse')).to_be_enabled()
    assert state['slippi'] is None and len(pending_verification) == 1
    pending_verification.pop().fulfill(json={'success': True, 'valid': True})
    state['delay_slippi'] = False
    dolphin.get_by_role('button', name='Browse').click()
    expect(dolphin.get_by_text(SLIPPI, exact=True)).to_be_visible()
    assert state['slippi'] == SLIPPI

    settings.get_by_title('Clear ISO path').click()
    expect(settings.get_by_text('No ISO path set')).to_be_visible()
    assert state['iso'] is None
    mode_menu.get_by_role('button', name='Nucleus', exact=True).click()
    header.get_by_role('button', name='Install', exact=True).click()
    page.get_by_role('button', name='Create Project', exact=True).click()
    project_name = page.get_by_placeholder('Project name')
    project_name.fill('Settings fixture project')
    with page.expect_response(lambda response: response.url.endswith('/api/mex/project/open')):
        project_name.press('Enter')
    expect(page.get_by_text('Creating Workspace', exact=True)).not_to_be_visible()
    open_link('setup')
    expect(settings.get_by_text('Valid vanilla Melee 1.02 ISO!')).to_be_visible()
    expect(settings.get_by_text(CHOSEN_ISO, exact=True)).to_be_visible()
    assert state['iso'] == CHOSEN_ISO

    # A broken installed client can be reinstalled from its game card.
    state['broken'] = True
    mode_menu.get_by_role('button', name='Unlocked', exact=True).click()
    header.get_by_role('button', name='Games', exact=True).click()
    game = page.locator('.play-card[data-entry="retail"]')
    expect(game.get_by_text('Client needs repair.', exact=True)).to_be_visible()
    expect(game.get_by_role('button', name='Install', exact=True)).to_be_enabled()
    header.get_by_role('button', name='Settings', exact=True).click()
    assert_destination('unlocked')
    expect(settings.get_by_role('button', name='Game settings', exact=True)).to_be_disabled()

    def open_games():
        header.get_by_role('button', name='Games', exact=True).click()

    def open_game_settings():
        header.get_by_role('button', name='Settings', exact=True).click()
        assert_destination('unlocked')

    def refresh_games():
        open_game_settings()
        open_link('general')
        with page.expect_response(lambda response: response.url.endswith('/api/play/shelf')):
            open_games()

    def cancel_client_job():
        with page.expect_response(lambda response: response.url.endswith(CLIENT_API + '/cancel')) as response:
            game.get_by_role('button', name='Cancel', exact=True).click()
        assert response.value.ok

    def check_client():
        game.get_by_role('button', name='More for Nucleus Unlocked').click()
        with page.expect_request(lambda request: request.url.endswith(CLIENT_API + '/check')
                                 and request.post_data_json == {'force': True}):
            game.get_by_role('menuitem', name='Check for updates', exact=True).click()

    state.update(broken=False, no_client=True)
    managed.update(state='not_installed', installed=None)
    open_games()
    refresh_games()
    expect(game.get_by_text('Nucleus Unlocked is not installed yet.', exact=False)).to_be_visible()
    game.get_by_role('button', name='Install', exact=True).click()
    expect(game.get_by_role('button', name='Installing 42%', exact=True)).to_be_disabled()
    expect(game.get_by_role('progressbar', name='Installing Nucleus Unlocked')).to_have_attribute('aria-valuenow', '42')
    expect(game.get_by_text('Downloading 131 of 312 MB', exact=True)).to_be_visible()
    if picture:
        frames['client-installing'] = capture(shelf=True)
    cancel_client_job()
    refresh_games()
    expect(game.get_by_role('button', name='Install', exact=True)).to_be_enabled()

    state['no_client'] = False
    installed_client = {'version': CLIENT_VERSION}
    offer = {'version': CLIENT_UPDATE, 'size': 312 * 1024 * 1024, 'minAppVersion': '0.10.0', 'appTooOld': False}
    managed.update(state='installed', installed=installed_client, available=offer, updateAvailable=True,
                   verifiedAt=time.time())
    refresh_games()
    expect(game.get_by_text(f'Nucleus Unlocked {CLIENT_UPDATE} is available (312 MB).', exact=True)).to_be_visible()
    expect(game.get_by_role('button', name='Update', exact=True)).to_be_enabled()
    if picture:
        frames['client-update-offered'] = capture(shelf=True)
    game.get_by_role('button', name='Update', exact=True).click()
    expect(game.get_by_role('button', name='Updating 42%', exact=True)).to_be_disabled()
    expect(game.get_by_role('progressbar', name='Updating Nucleus Unlocked')).to_have_attribute('aria-valuenow', '42')
    cancel_client_job()
    refresh_games()
    expect(game.get_by_text(CANCELLED_UPDATE, exact=True)).to_be_visible()
    expect(game.get_by_role('button', name='Play', exact=True)).to_be_enabled()
    check_client()
    expect(game.get_by_role('button', name='Update', exact=True)).to_be_enabled()
    expect(game.get_by_text(CANCELLED_UPDATE, exact=False)).to_be_visible()
    if picture:
        frames['client-update-retry'] = capture(shelf=True)

    # The Nucleus card can update while the game runs, and the result is used from the next game.
    publish_game_job({'id': 'fixture-game', 'kind': 'play_launch', 'status': 'running', 'seq': 1,
                      'params': {'entryId': 'retail'}, 'extra': {'phase': 'running'}, 'started_at': time.time()})
    expect(game.get_by_role('button', name='Playing', exact=True)).to_be_disabled()
    game.get_by_role('button', name='Update', exact=True).click()
    expect(game.get_by_role('progressbar', name='Updating Nucleus Unlocked')).to_be_visible()
    expect(game.get_by_role('button', name='Cancel', exact=True)).to_be_enabled()
    expect(game.get_by_text(CANCELLED_UPDATE, exact=False)).to_have_count(0)
    managed.update(job=None, updateAvailable=False, pending={'version': CLIENT_UPDATE})
    refresh_games()
    expect(game.get_by_role('button', name='Playing', exact=True)).to_be_disabled()
    expect(game.get_by_text(STAGED_UPDATE, exact=True)).to_be_visible()
    expect(game.get_by_role('button', name='Update', exact=True)).to_have_count(0)
    if picture:
        frames['client-update-staged'] = capture(shelf=True)
    open_game_settings()
    expect(settings.get_by_text(f'Nucleus Unlocked {CLIENT_VERSION} · {STAGED_UPDATE}', exact=True)).to_be_visible()

    managed.update(pending=None, installed={'version': CLIENT_UPDATE, 'installedAt': '2026-11-29T13:00:00Z'},
                   available=None)
    finish_game_job()
    expect(settings.get_by_text(f'Nucleus Unlocked {CLIENT_UPDATE}', exact=True)).to_be_visible()
    expect(settings.get_by_text(STAGED_UPDATE, exact=False)).to_have_count(0)
    open_games()

    game.get_by_role('button', name='Play', exact=True).click()
    launch_error = game.get_by_role('alert').filter(has_text=GAME_START_ERROR)
    expect(launch_error).to_have_text(GAME_START_ERROR)
    game.get_by_role('button', name='More for Nucleus Unlocked').click()
    game.get_by_role('menuitem', name='Client details', exact=True).click()
    details = page.get_by_role('dialog', name='Client details')
    expect(details).to_contain_text('Installed')
    expect(details).to_contain_text('Needs a processor with AVX2.')
    expect(details).to_contain_text('Replays can be watched from Tracker.')
    expect(launch_error).to_have_text(GAME_START_ERROR)
    details.get_by_role('button', name='OK', exact=True).click()
    expect(details).to_have_count(0)
    expect(launch_error).to_have_text(GAME_START_ERROR)

    check_client()
    expect(game.get_by_text('Up to date (checked', exact=False)).to_be_visible()
    managed.update(checkError=CHECK_ERROR)
    check_client()
    expect(game.get_by_text(CHECK_ERROR, exact=True)).to_be_visible()
    expect(game.get_by_role('button', name='Play', exact=True)).to_be_enabled()
    managed.update(checkError=None, available={**offer, 'appTooOld': True, 'minAppVersion': '0.11.0'}, updateAvailable=True)
    refresh_games()
    expect(game.get_by_text('Update the app first.', exact=False)).to_be_visible()
    expect(game.get_by_role('button', name='Update', exact=True)).to_be_disabled()

    state['cpu_supported'] = False
    managed.update(available=None, updateAvailable=False)
    refresh_games()
    expect(game.get_by_text('it needs a processor with AVX2', exact=False)).to_be_visible()
    expect(game.get_by_role('button', name='Play', exact=True)).to_be_disabled()

    state.update(cpu_supported=True, dev_client=True)
    managed.update(testFeed=True)
    open_game_settings()
    open_link('general')
    open_link('unlocked')
    expect(settings.get_by_text('Nucleus Unlocked 1.0.9', exact=True)).to_be_visible()
    expect(settings.get_by_text(DEV_FOLDER, exact=False)).to_be_visible()
    expect(settings.get_by_text(TEST_FEED, exact=True)).to_be_visible()
    open_games()
    expect(game.get_by_text(DEV_FOLDER, exact=False)).to_have_count(0)
    expect(game.get_by_text(TEST_FEED, exact=True)).to_have_count(0)
    state['dev_client'] = False
    managed.update(testFeed=False)
    open_game_settings()

    # Real jump controls still resolve inside Settings.
    page.evaluate("window.offerFixtureUpdate({version: '0.10.1'})")
    page.get_by_role('button', name='Open Settings', exact=True).click()
    assert_destination('general')

    mode_menu.get_by_role('button', name='Tracker', exact=True).click()
    expect(header.get_by_role('button', name='Combo Video', exact=True)).to_be_visible()
    header.get_by_role('button', name='AI', exact=True).click()
    expect(page.get_by_role('heading', name='Ask about your replays and stats')).to_be_visible()
    expect(page.get_by_role('button', name='Link Patreon', exact=True)).to_be_visible()
    if ai_picture:
        page.screenshot(path=str(ai_picture), animations='disabled')
    header.get_by_role('button', name='Lucky Stats', exact=True).click()
    page.get_by_role('button', name='Link start.gg', exact=True).click()
    assert_destination('tournaments')
    header.get_by_role('button', name='Replays', exact=True).click()
    page.get_by_role('button', name='Replay folders', exact=True).click()
    assert_destination('replays')
    open_link('cloud')
    settings.get_by_role('button', name='Open Account settings', exact=True).click()
    assert_destination('account')

    mode_menu.get_by_role('button', name='Nucleus', exact=True).click()
    # The upload tab is aria-disabled before sign-in but intentionally opens its popover.
    header.get_by_role('button', name='Upload', exact=True).click(force=True)
    header.get_by_role('button', name='Sign in', exact=True).click()
    assert_destination('account')
    open_link('setup')
    settings.get_by_role('button', name='Run Setup Again').click()
    page.get_by_role('button', name='Run Setup', exact=True).click()
    expect(page.locator('.first-run-overlay')).to_be_visible()
    page.get_by_role('button', name='Back to Settings', exact=True).click()
    assert_destination('setup')

    # Patreon OAuth, pledge, renewal and phone pairing use fixtures exclusively.
    open_link('account')
    # One sign-in for Upload: Discord is the other way in, under the form. Both
    # Patreon buttons sit on the right, and Link Patreon stands out from its card.
    expect(settings.get_by_role('separator').filter(has_text='or')).to_be_visible()
    patreon = settings.locator('.account-patreon-provider .account-provider-body')
    card = patreon.bounding_box()
    for name in ('Link Patreon', 'View tiers'):
        box = patreon.get_by_role('button', name=name, exact=True).bounding_box()
        assert box['x'] > card['x'] + card['width'] / 2, name
    link = patreon.get_by_role('button', name='Link Patreon', exact=True)
    background = 'e => getComputedStyle(e).backgroundColor'
    assert link.evaluate(background) != patreon.evaluate(background)
    if picture:
        frames['account'] = settings.locator('.account-section').first.screenshot(animations='disabled')
    settings.get_by_role('button', name='Link Patreon', exact=True).click()
    free = {'linked': True, 'active': False, 'membership_class': 'free', 'patreon_name': 'Fixture member'}
    paid = {**free, 'active': True, 'source': 'patreon', 'membership_class': 'paid', 'tier_multiplier': 2.4}
    state['entitlement'] = free
    page.evaluate("window.fixturePatreonLink({token: 'fixture-member', state: new URL(window.fixtureExternalUrl).searchParams.get('state')})")
    expect(settings.get_by_text('Free member', exact=True)).to_be_visible()
    open_link('cloud')
    expect(settings.get_by_role('button', name='Already pledged? Check again')).to_be_visible()
    open_link('account')
    cloud_reads = calls['GET', '/api/nucleome/vault/status']
    settings.get_by_role('button', name='View tiers', exact=True).click()
    state['entitlement'] = paid
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(settings.get_by_text('Nucleotide ($10/month)', exact=True)).to_be_visible()
    assert calls['GET', '/api/nucleome/vault/status'] == cloud_reads
    open_link('cloud')
    expect(settings.get_by_role('heading', name='You’re on Nucleotide ($10/month)')).to_be_visible()
    expect(settings.get_by_role('heading', name='Cloud activity')).to_be_visible()
    settings.get_by_role('button', name='Sync now', exact=True).click()
    expect(settings.get_by_text('Syncing to your cloud library', exact=True)).to_be_visible()
    settings.get_by_role('textbox', name='Phone name').fill('Fixture phone')
    open_link('nucleus')
    expect(settings.get_by_text('256 B', exact=False)).to_be_visible()
    open_link('cloud')
    expect(settings.get_by_text('Syncing to your cloud library', exact=True)).to_be_visible()
    expect(settings.get_by_role('textbox', name='Phone name')).to_have_value('Fixture phone')
    settings.get_by_role('button', name='Pair your phone', exact=True).click()
    expect(settings.get_by_role('img', name='Pairing QR code')).to_be_visible()
    texture_requests = calls['GET', '/api/mex/texture-pack/stats']
    page.wait_for_timeout(5200)
    assert calls['GET', '/api/mex/texture-pack/stats'] == texture_requests

    state['entitlement'] = {**paid, 'grace': True, 'paid_through': '2030-06-15T12:00:00'}
    open_link('account')
    settings.get_by_role('button', name='Manage', exact=True).click()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(settings.get_by_text('Paid up until', exact=False)).to_be_visible()
    open_link('cloud')
    if picture:
        expect(settings.get_by_role('button', name='Renew on Patreon', exact=True)).to_be_visible()
        settings.get_by_role('button', name='Hide', exact=True).click()
        frames['nucleome'] = page.screenshot(animations='disabled')
    settings.get_by_role('button', name='Renew on Patreon', exact=True).click()
    state['entitlement'] = {**free, 'patron_status': 'former_patron'}
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(settings.get_by_role('heading', name='Your membership ended')).to_be_visible()
    open_link('account')
    expect(settings.get_by_text('Membership ended', exact=True)).to_be_visible()
    settings.get_by_role('button', name='Renew', exact=True).click()
    state['entitlement'] = paid
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(settings.get_by_text('Nucleotide ($10/month)', exact=True)).to_be_visible()
    open_link('cloud')
    expect(settings.get_by_role('heading', name='You’re on Nucleotide ($10/month)')).to_be_visible()

    if picture:
        from PIL import Image

        images = [Image.open(io.BytesIO(frames[mode])).convert('RGB') for mode in ('nucleus', 'nucleome', 'play')]
        composite = Image.new('RGB', (sum(image.width for image in images), images[0].height))
        offset = 0
        for image in images:
            composite.paste(image, (offset, 0))
            offset += image.width
        picture.parent.mkdir(parents=True, exist_ok=True)
        composite.save(picture)
        picture.with_name(picture.stem + '-account.png').write_bytes(frames['account'])
        picture.with_name(picture.stem + '-unlocked.png').write_bytes(frames['play'])
        for name in ('client-installing', 'client-update-offered', 'client-update-retry', 'client-update-staged'):
            picture.with_name(picture.stem + '-' + name + '.png').write_bytes(frames[name])

    state.update(setup_complete=False, job_socket_enabled=False)
    for poll in job_polls:
        poll.fulfill(content_type='text/plain', body='1')
    job_polls.clear()
    first_run = context.new_page()
    first_run.on('pageerror', lambda error: errors.append(str(error)))
    with first_run.expect_response(lambda response: response.url.endswith('/api/mex/setup/status')) as response:
        first_run.goto(origin)
    assert response.value.json()['complete'] is False
    expect(first_run.locator('html')).to_have_attribute('data-mode', 'nucleus')
    first_run.locator('.setup-health-banner').get_by_role('button', name='Run Setup', exact=True).click(timeout=15000)
    first_run.get_by_role('button', name='Cancel setup', exact=True).click()
    expect(first_run.locator('.first-run-overlay')).not_to_be_visible()
    expect(first_run.locator('.settings-container')).not_to_be_visible()

    assert not calls['GET', '/api/play/settings'] and not calls['PATCH', '/api/play/settings']
    assert not errors, errors
    context.close()


def run_play_compatibility(browser, origin, games_picture, crash_picture):
    context = browser.new_context(viewport={'width': 1240, 'height': 1060}, reduced_motion='reduce')
    context.add_init_script("""(() => {
      localStorage.setItem('nucleus_app_mode', 'play')
      localStorage.setItem('settings_master_volume', '0')
      window.electron = {
        backendPort: location.port, uiApprovalKey: 'fixture-key',
        getAppVersion: async () => '0.10.1',
        getUpdateStatus: async () => ({ update: null }),
      }
    })()""")
    entries = [
        {'id': 'retail', 'name': 'Nucleus Unlocked', 'builtin': True, 'targets': {'mu': {'available': True}}},
        {'id': 'vanilla', 'name': 'Vanilla', 'builtin': True, 'targets': {'mu': {'available': True}}},
        {'id': 'fixture-game', 'name': 'Fixture game', 'targets': {
            'mu': {'available': True}, 'dolphin': {'available': True},
        }},
    ]
    requirement = 'Nucleus Unlocked needs Ubuntu 24.04 or newer, or another Linux with glibc 2.38 or newer. This PC has glibc 2.35.'
    platform = {'supported': None, 'message': None}
    pending = []
    launches = []

    def fixture(route):
        url = urlsplit(route.request.url)
        if f'{url.scheme}://{url.netloc}' != origin:
            route.abort()
            return
        if not url.path.startswith('/api/'):
            route.continue_()
            return
        if url.path == '/api/play/client/managed/check':
            pending.append(route)
            return
        if url.path == '/api/play/launch/fixture-game':
            launches.append(route.request.post_data_json['target'])
        responses = {
            '/api/jobs': {'jobs': []},
            '/api/account/discord': {'account': None, 'auth': {}},
            '/api/mex/setup/status': {'complete': True},
            '/api/mex/setup/health': {'problems': []},
            '/api/mex/settings/vanilla-iso': {'path': ISO, 'configured': True, 'valid': True},
            '/api/mex/settings/slippi-path': {'path': SLIPPI, 'configured': True, 'valid': True},
            '/api/play/audio': {'volume': 70, 'music': 100, 'music_muted': 0},
            '/api/play/shelf': {'entries': entries, 'platform': platform,
                                'client': {'set': False, 'valid': False}, 'managed': {'state': 'not_installed'},
                                'retailIso': {'set': True, 'path': ISO}},
            '/api/mex/bugreport/preview': {
                'previewId': 'fixture-crash', 'submitted': '2026-11-29T12:00:00Z',
                'fields': {'app_version': '0.10.1', 'platform': 'linux', 'zip_size': 692},
                'notSent': [],
                'files': [{'name': 'game/report.json', 'size': 341}, {'name': 'game/melee_port.log', 'size': 278}],
                'gameSession': {'state': 'session', 'entry': entries[0], 'outcome': 'crashed',
                                'message': 'The game stopped unexpectedly (signal 15). Its log has no error line.'},
            },
        }
        route.fulfill(json={'success': True, **responses.get(url.path, {})})

    context.route('**/*', fixture)
    context.route_web_socket('**/*', lambda socket: socket.close())
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    cards = page.locator('.play-card')
    banner = page.get_by_text(requirement, exact=True)
    install = cards.get_by_role('button', name='Install', exact=True)
    for supported in (True, False):
        platform.update(supported=None, message=None)
        page.goto(origin)
        expect(cards.get_by_text('Checking...', exact=True)).to_have_count(3)
        expect(install).to_have_count(0)
        expect(banner).to_have_count(0)
        platform.update(supported=supported, message=None if supported else requirement)
        with page.expect_response(lambda response: response.url.endswith('/api/play/client/managed/check')):
            assert len(pending) == 1
            pending.pop().fulfill(json={'success': True})
        if supported:
            expect(install).to_have_count(3)

    expect(banner).to_have_count(1)
    expect(cards.get_by_text("Can't run on this PC, see above", exact=True)).to_have_count(3)
    expect(cards.locator('.btn-primary')).to_have_count(0)
    page.get_by_role('combobox', name='Where to play Fixture game').select_option('dolphin')
    play = cards.get_by_role('button', name='Play', exact=True)
    expect(play).to_be_enabled()
    expect(cards.get_by_text("Can't run on this PC, see above", exact=True)).to_have_count(2)
    if games_picture:
        games_picture.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(games_picture), animations='disabled')
    with page.expect_response(lambda response: response.url.endswith('/api/play/launch/fixture-game')):
        play.click()
    assert launches == ['dolphin']

    page.get_by_role('button', name='Report a problem or idea').click()
    dialog = page.get_by_role('dialog', name='Report a problem or idea')
    expect(dialog.get_by_text('Last session for Nucleus Unlocked. Crashed.', exact=False)).to_be_visible()
    expect(dialog.get_by_text('game/melee_port.log', exact=True)).to_be_visible()
    expect(dialog.get_by_text('game/melee_port_crash.txt', exact=True)).to_have_count(0)
    if crash_picture:
        crash_picture.parent.mkdir(parents=True, exist_ok=True)
        dialog.screenshot(path=str(crash_picture), animations='disabled')
    assert not errors, errors
    context.close()


class QuietFiles(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def copyfile(self, source, outputfile):
        try:
            super().copyfile(source, outputfile)
        except ConnectionError:
            # Chromium can cancel a pending preload when navigating or closing.
            pass


class FixtureServer(ThreadingHTTPServer):
    # Several Vite chunks and stylesheets can open loopback connections at once.
    request_queue_size = 128


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--picture', type=Path)
    parser.add_argument('--ai-picture', type=Path)
    parser.add_argument('--games-picture', type=Path)
    parser.add_argument('--crash-picture', type=Path)
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    assert (args.bundle / 'index.html').is_file(), 'Build the renderer first.'
    handler = functools.partial(QuietFiles, directory=args.bundle)
    with FixtureServer(('127.0.0.1', 0), handler) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel=args.channel, args=['--disable-background-networking'])
        try:
            run(browser, f'http://127.0.0.1:{server.server_port}', args.picture, args.ai_picture)
            run_play_compatibility(browser, f'http://127.0.0.1:{server.server_port}',
                                   args.games_picture, args.crash_picture)
        finally:
            browser.close()
            server.shutdown()
    print('Settings browser checks passed.')


if __name__ == '__main__':
    main()
