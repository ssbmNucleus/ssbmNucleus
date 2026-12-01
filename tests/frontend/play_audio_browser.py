"""Check the built Unlocked header against a stubbed backend.

Build with VITE_PLAY_PREVIEW=1, then run:
    python tests/frontend/play_audio_browser.py <bundle-directory> [--picture <header.png>]
"""
import argparse
import functools
from pathlib import Path
import threading
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from settings_browser import FixtureServer, QuietFiles


AUDIO = '/api/play/audio'
DEFAULT_WIDTH = 1400  # Electron's default on a display with enough room


def run(browser, origin, picture):
    context = browser.new_context(viewport={'width': 1024, 'height': 700}, reduced_motion='reduce')
    context.add_init_script("""(() => {
      localStorage.setItem('nucleus_app_mode', 'play')
      localStorage.setItem('settings_master_volume', '0')
      document.addEventListener('DOMContentLoaded', () => { document.documentElement.dataset.titlebar = 'overlay' })
      window.electron = {
        backendPort: location.port, uiApprovalKey: 'fixture-key',
        getAppVersion: async () => '0.10.1', getUpdateStatus: async () => ({ update: null }),
      }
    })()""")
    audio = {'volume': 6, 'music': 100, 'music_muted': 0}
    reads = []
    writes = []
    refusals = []
    client = {'set': True, 'source': 'managed', 'valid': True}
    bodies = {
        '/api/jobs': {'jobs': []},
        '/api/account/discord': {'account': None, 'auth': {}},
        '/api/mex/setup/status': {'complete': True},
        '/api/mex/setup/health': {'problems': []},
        '/api/mex/storage/metadata': {'characters': {}, 'stages': {}},
        '/api/nucleome/combos': {'total': 0, 'combos': []},
        '/api/play/shelf': {
            'entries': [], 'platform': {'supported': True}, 'client': client,
            'managed': {'installed': {'version': '0.1.2'}},
            'retailIso': {'set': True, 'path': 'C:/Example/Melee.iso'},
        },
        '/api/play/client/managed': {'managed': {'installed': {'version': '0.1.2'}}},
    }

    def route_request(route):
        request = route.request
        url = urlsplit(request.url)
        if f'{url.scheme}://{url.netloc}' != origin:
            route.abort()
        elif url.path == AUDIO:
            if request.method == 'PATCH':
                assert request.headers['x-nucleus-ui-key'] == 'fixture-key'
                changes = request.post_data_json
                writes.append(changes)
                if refusals:
                    route.fulfill(status=refusals.pop(0), json={'success': False, 'error': 'The game is saving. Try again.'})
                    return
                audio.update(changes)
            else:
                reads.append(audio.copy())
            route.fulfill(json={'success': True, **audio})
        elif url.path.startswith('/api/'):
            route.fulfill(json={'success': True, **bodies.get(url.path, {})})
        else:
            route.continue_()

    context.route('**/*', route_request)
    context.route_web_socket('**/*', lambda socket: socket.close())
    page = context.new_page()
    page.set_default_timeout(7000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(origin)
    header = page.locator('.app-header')
    slider = header.get_by_role('slider', name='Volume', exact=True)
    music = header.get_by_role('switch', name='Music', exact=True)
    tabs = header.locator('.app-tabs')
    games = tabs.get_by_role('button', name='Games')
    settings = tabs.get_by_role('button', name='Settings')
    modes = page.get_by_role('navigation', name='App mode')

    expect(slider).to_have_value('6')
    expect(music).to_be_checked()
    page.evaluate('document.fonts.ready')

    def bounds(selector):
        return header.locator(selector).bounding_box()

    for width in (1024, 800, DEFAULT_WIDTH):
        page.set_viewport_size({'width': width, 'height': 700})
        identity = bounds('.header-identity')
        controls = bounds('.play-header-audio')
        tab_bar = tabs.bounding_box()
        tab_end = tab_bar['x'] + tab_bar['width']
        right_padding = header.evaluate('(header) => parseFloat(getComputedStyle(header).paddingRight)')
        content_end = width - right_padding
        assert tab_end <= content_end + 0.1, (
            f'Tabs end at x={tab_end:.1f} in the {width}px window; title-bar inset starts at x={content_end:.1f}'
        )
        if width == DEFAULT_WIDTH:
            assert identity['x'] + identity['width'] <= controls['x']
        else:
            assert identity['y'] + identity['height'] <= controls['y'], f'The header did not wrap at {width}px'
        assert controls['x'] + controls['width'] <= tab_bar['x']
        assert games.bounding_box()['y'] == settings.bounding_box()['y']
    page.set_viewport_size({'width': 1024, 'height': 700})

    def saved(response):
        return response.url.endswith(AUDIO) and response.request.method == 'PATCH' and response.ok

    with page.expect_response(saved):
        slider.press('ArrowRight')
        page.keyboard.press('ArrowRight')
        page.keyboard.press('ArrowRight')
    assert writes == [{'volume': 9}]
    expect(slider).to_have_attribute('aria-valuetext', '9%')

    # A drag changes the number before writes begin, then saves the settled value once.
    track = slider.bounding_box()
    y = track['y'] + track['height'] / 2
    page.mouse.move(track['x'] + track['width'] * 0.4, y)
    page.mouse.down()
    page.mouse.move(track['x'] + track['width'] * 0.6, y, steps=4)
    value = int(slider.input_value())
    assert value > 9 and len(writes) == 1
    with page.expect_response(saved):
        page.mouse.up()
    assert writes == [{'volume': 9}, {'volume': value}]

    # Focus while the pointer is still held must wait even after the debounce has saved.
    with page.expect_response(saved):
        page.mouse.move(track['x'] + track['width'] * 0.7, y)
        page.mouse.down()
        page.mouse.move(track['x'] + track['width'] * 0.9, y, steps=4)
    held = slider.input_value()
    assert int(held) == audio['volume']
    audio['volume'] = 23
    read_count = len(reads)
    page.evaluate("""async () => {
      window.dispatchEvent(new Event('focus'))
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    }""")
    assert len(reads) == read_count
    expect(slider).to_have_value(held)
    page.mouse.up()
    expect(slider).to_have_value('23')
    assert len(reads) == read_count + 1

    refusals.extend([409, 409])
    attempts = len(writes)
    music.click()
    expect(header.get_by_role('status')).to_have_text('The game is saving. Try again.')
    expect(music).to_be_checked()
    assert writes[attempts:] == [{'music_muted': 1}, {'music_muted': 1}]
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(header.get_by_role('status')).to_have_text('The game is saving. Try again.')

    with page.expect_response(saved):
        music.press('Space')
    expect(music).not_to_be_checked()
    assert writes[-1] == {'music_muted': 1}
    expect(header.get_by_role('status')).to_have_count(0)
    with page.expect_response(saved):
        music.click()
    expect(music).to_be_checked()
    assert writes[-1] == {'music_muted': 0}

    audio.update(volume=23, music_muted=1)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(slider).to_have_value('23')
    expect(music).not_to_be_checked()
    settings.click()
    expect(slider).to_be_visible()
    expect(music).to_be_visible()
    for name, mode in [('Nucleus', 'nucleus'), ('Tracker', 'nucleome')]:
        modes.get_by_role('button', name=name, exact=True).click()
        expect(page.locator('html')).to_have_attribute('data-mode', mode)
        assert not errors, errors
        expect(header).to_be_visible()
        expect(slider).to_have_count(0)
        expect(music).to_have_count(0)
    audio.update(volume=6, music_muted=0)
    modes.get_by_role('button', name='Unlocked', exact=True).click()
    games.click()
    expect(slider).to_have_value('6')
    expect(music).to_be_checked()

    assert not errors, errors
    if picture:
        expect(page.locator('html')).to_have_attribute('data-mode', 'play')
        # Keep the simulated title-bar inset at both widths.
        picture.parent.mkdir(parents=True, exist_ok=True)
        header.screenshot(path=picture, animations='disabled')
        page.set_viewport_size({'width': DEFAULT_WIDTH, 'height': 900})
        header.screenshot(path=picture.with_stem(picture.stem + '-default'), animations='disabled')
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--picture', type=Path)
    parser.add_argument('--channel', default='chrome')
    args = parser.parse_args()
    assert (args.bundle / 'index.html').is_file(), 'Build the renderer first.'
    handler = functools.partial(QuietFiles, directory=args.bundle)
    with FixtureServer(('127.0.0.1', 0), handler) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel=args.channel, args=['--disable-background-networking'])
        try:
            run(browser, f'http://127.0.0.1:{server.server_port}', args.picture)
        finally:
            browser.close()
            server.shutdown()
    print('Unlocked audio header checks passed.')


if __name__ == '__main__':
    main()
