"""Exercise the built Vault ISO scan UI with a loopback job fixture."""
import argparse
import functools
import io
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

from settings_browser import QuietFiles


def portrait(color):
    image = Image.new('RGBA', (136, 188))
    draw = ImageDraw.Draw(image)
    draw.ellipse((43, 26, 93, 81), fill=color)
    draw.rounded_rectangle((27, 76, 109, 166), 18, fill=color)
    out = io.BytesIO()
    image.save(out, format='PNG')
    return out.getvalue()


def run(browser, origin, picture):
    context = browser.new_context(viewport={'width': 1240, 'height': 850}, reduced_motion='reduce')
    context.add_init_script("""
        localStorage.setItem('nucleus_app_mode', 'nucleus')
        localStorage.setItem('settings_master_volume', '0')
        window.electron = {
          backendPort: location.port,
          getPathForFile: file => 'C:/ISO Fixtures/' + file.name,
          getAppVersion: async () => '0.10.0',
          getUpdateStatus: async () => ({ update: null }),
        }
    """)
    skins = [
        {'key': 'red', 'costume_code': 'PlFxNr', 'source_filename': 'PlFxNrMod.dat', 'csp_url': '/test/red.png'},
        {'key': 'blue', 'costume_code': 'PlFxNr', 'source_filename': 'PlFxNrMod_001.dat', 'csp_url': '/test/blue.png'},
        {'key': 'missing', 'costume_code': 'PlFxNr', 'source_filename': 'PlFxNr.lat', 'csp_url': None},
    ]
    result = {'characters': {'Fox': [{**skin, 'source_iso': 'm-ex.iso'} for skin in skins]},
              'stats': {'dupes': 1, 'preview_failed': 1}, 'total_new': 3}
    record = {'id': 'scan', 'kind': 'iso_scan', 'status': 'done', 'seq': 1,
              'progress': 1, 'result': result}
    pictures = {'/test/red.png': portrait('#dc663c'), '/test/blue.png': portrait('#4ba9e8')}
    imports = []
    started = False

    def respond(route):
        nonlocal started
        request = route.request
        url = urlsplit(request.url)
        if not request.url.startswith(origin + '/'):
            return route.abort()
        if url.path in pictures:
            return route.fulfill(content_type='image/png', body=pictures[url.path])
        if not url.path.startswith(('/api/', '/socket.io/')):
            return route.continue_()
        if url.path == '/api/mex/iso-scan/start':
            assert request.post_data_json == {'iso_paths': ['C:/ISO Fixtures/m-ex.iso']}
            started = True
            return route.fulfill(json={'success': True, 'job_id': 'scan'})
        if url.path == '/api/mex/iso-scan/scan/import':
            imports.append(request.post_data_json)
            count = len(imports[-1]['keys'])
            return route.fulfill(json={'success': True, 'imported': count, 'total_selected': count, 'errors': []})
        bodies = {'/api/jobs': {'jobs': [record] if started else []},
                  '/api/jobs/scan': {'job': record},
                  '/api/mex/setup/status': {'complete': True},
                  '/api/mex/setup/health': {'problems': []},
                  '/api/mex/storage/metadata': {'characters': {}, 'stages': {}}}
        route.fulfill(json={'success': True, **bodies.get(url.path, {})})

    context.route('**/*', respond)
    context.route_web_socket('**/*', lambda socket: socket.close())
    page = context.new_page()
    page.goto(origin)
    page.locator('.import-fab input').set_input_files({
        'name': 'm-ex.iso', 'mimeType': 'application/octet-stream', 'buffer': b'fixture',
    })
    page.get_by_role('button', name='Start scan (1)', exact=True).click()
    results = page.locator('[data-scan-complete]')
    expect(results).to_be_visible()
    page.wait_for_function("""() => {
        const images = [...document.querySelectorAll('.iso-skin-card img')]
        return images.length === 2 && images.every(image => image.complete && image.naturalWidth)
    }""")
    if picture:
        page.screenshot(path=picture, animations='disabled')

    expect(results.locator('.iso-skin-card')).to_have_count(3)
    expect(results.get_by_text('3 of 3 selected', exact=True)).to_be_visible()
    missing = results.get_by_role('button', name='Fox PlFxNr.lat, no portrait')
    expect(missing.get_by_text('No portrait')).to_be_visible()
    expect(missing).to_have_attribute('aria-pressed', 'true')
    results.get_by_role('button', name='Fox PlFxNrMod.dat', exact=True).click()
    expect(results.get_by_text('2 of 3 selected', exact=True)).to_be_visible()
    results.get_by_role('button', name='Import & finish').click()
    expect(results).not_to_be_visible()
    assert imports == [{'keys': ['blue', 'missing'], 'auto_fix': True}]
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--picture', type=Path)
    args = parser.parse_args()
    handler = functools.partial(QuietFiles, directory=args.bundle)
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as playwright:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = playwright.chromium.launch(channel='chrome', args=['--disable-background-networking'])
        try:
            run(browser, f'http://127.0.0.1:{server.server_port}', args.picture)
        finally:
            browser.close()
            server.shutdown()
    print('ISO scan browser checks passed.')


if __name__ == '__main__':
    main()
