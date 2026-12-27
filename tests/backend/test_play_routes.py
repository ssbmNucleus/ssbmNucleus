"""Play's routes (play/routes/play.py): what the Play page reads, the window-only key on everything
that starts a program or changes the shelf, ids that are only looked up, covers, and the gate."""
from tests.paths import BACKEND
from concurrent.futures import ThreadPoolExecutor
import errno
from hashlib import sha256
import hmac
import io
import json
import os
import secrets
import socket
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

from core import jobs  # noqa: E402
from play import client, launch, session_settings, shelf  # noqa: E402
from play.routes import play as play_routes  # noqa: E402
from play.routes.play import play_bp  # noqa: E402
from tests.backend.test_play_shelf import fake_client, stub_release, use_installed_client  # noqa: E402

UI_KEY = 'window-only-key'
WINDOW = {'X-Nucleus-UI-Key': UI_KEY}


@pytest.fixture
def play(tmp_path, monkeypatch):
    root = tmp_path / 'play'
    monkeypatch.setattr(shelf, 'play_root', lambda: root)
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    monkeypatch.setattr(launch, 'retail_iso', lambda: None)
    monkeypatch.setattr(launch, 'recorded_iso', lambda: None)
    stub_release(monkeypatch)
    return root


@pytest.fixture
def web(play):
    from shared.routes.setup import setup_bp

    app = Flask(__name__)
    app.register_blueprint(play_bp)
    app.register_blueprint(setup_bp)
    return app.test_client()


def _entry(name='Test game', **fields):
    entry_id, _ = shelf.reserve()
    return shelf.add({'id': entry_id, 'name': name, 'disc': {'kind': 'retail'},
                      'origin': {'kind': 'project'}, 'projectKey': entry_id,
                      'targets': {'mu': {'available': True}}, **fields})


def test_the_shelf(web):
    data = web.get('/api/play/shelf').get_json()
    assert data['success'] is True
    assert [e['id'] for e in data['entries']] == ['retail', 'vanilla']
    assert data['client'] == {'set': False, 'source': None, 'valid': False, 'error': None, 'folder': ''}
    assert data['managed']['state'] == 'not_installed' and data['managed']['installed'] is None
    assert data['retailIso'] == {'set': False, 'path': None, 'missing': None}
    assert data['running'] is None
    expected_support = None if sys.platform == 'linux' else sys.platform == 'win32'
    assert data['platform']['supported'] is expected_support


def _portrait_png(color, size=(544, 752)):
    from PIL import Image

    data = io.BytesIO()
    Image.new('RGBA', size, color).save(data, format='PNG')
    return data.getvalue()


def _installed_skin(root, *, on_disc=None, legacy=False):
    dat = b'installed fox model'
    model = root / 'assets' / 'forest-fox' / 'costume.dat'
    model.parent.mkdir(parents=True)
    model.write_bytes(dat)
    before = _portrait_png('green', (136, 188))
    old = model.parent / 'companions/csp.png'
    old.parent.mkdir()
    old.write_bytes(before)
    row = {
        'id': 'forest-fox', 'name': 'Forest Fox', 'kind': 'character_costume',
        'target_path': 'PlFxGr.dat', 'costume': 'Green', 'sha256': sha256(dat).hexdigest(),
        'stored_path': model.relative_to(root).as_posix(), 'companions': [
            {'kind': 'csp', 'sha256': sha256(before).hexdigest(), 'stored_path': old.relative_to(root).as_posix()},
            {'kind': 'stock', 'stored_path': 'stock.png', 'sha256': '0' * 64},
        ],
    }
    if on_disc is not None:
        on_disc.write_bytes(b'header' + dat + b'end')
        row.update(source={'kind': 'disc'}, disc={'path': str(on_disc), 'offset': 6, 'length': len(dat)})
        model.unlink()
    state = {
        'schema_version': 1,
        'catalog': {'schema_version': 1, 'assets': [row, {'kind': 'stage_skin', 'id': 'stage'}]},
        'profile': {'schema_version': 1, 'enabled': True, 'selections': {'PlFxGr.dat': 'forest-fox'}, 'generation': 7},
        'disc_scans': [{'path': 'fixture.iso'}],
    }
    shelf.write_json(root / 'catalog.json', state['catalog'])
    shelf.write_json(root / 'profile.json', state['profile'])
    if not legacy:
        shelf.write_json(root / 'state.json', state)
    return state, before


def _portrait_auth(token, route):
    nonce = secrets.token_hex(32)
    signed = hmac.digest(token.encode(), f'request\n{nonce}\n{route}'.encode(), 'sha256').hex()
    return {'X-Nucleus-Portrait-Token': signed, 'X-Nucleus-Portrait-Nonce': nonce}


def test_game_portrait_link_is_scoped_to_one_loopback_launch(play, tmp_path, monkeypatch):
    from play import costume_portraits, portrait_link

    root = play / 'CosmeticMods'
    state, before = _installed_skin(root)
    library = tmp_path / 'poses'
    fox = library / 'Fox'
    fox.mkdir(parents=True)
    for pose in ('Standing', 'Dash', 'Dash__viewer'):
        (fox / f'{pose}.yml').write_text('frame: 1', encoding='utf-8')
    monkeypatch.setattr(costume_portraits, 'poses_root', lambda: library)
    vault = tmp_path / 'storage/Fox/original.png'
    vault.parent.mkdir(parents=True)
    vault.write_bytes(before)
    skin = state['catalog']['assets'][0]
    model_hash = skin['sha256']
    preview = _portrait_png('blue')
    rendered = []

    def render(model, character, pose, *, paired_dat, pose_path=None):
        assert model.read_bytes() == b'installed fox model'
        assert character == 'Fox'
        assert paired_dat is None
        if pose:
            assert pose_path != fox / 'Dash.yml' and pose_path.read_bytes() == b'frame: 1'
        rendered.append(pose)
        return preview, pose or 'Default'

    monkeypatch.setattr(costume_portraits, 'render_model_preview', render)
    token = 'a' * 64

    def auth(route):
        return _portrait_auth(token, route)

    web = portrait_link._application('retail', token, threading.Event()).test_client()
    listing, retake = '/poses/forest-fox', '/retake/forest-fox'
    local = {'base_url': 'http://127.0.0.1:5001'}
    payload = {'modelHash': model_hash, 'pose': 'Dash'}
    assert web.get(listing, **local).status_code == 401
    assert web.post(retake, json=payload, **local).status_code == 401
    assert web.get(listing, headers=auth(listing), **local,
                   environ_overrides={'REMOTE_ADDR': '192.0.2.1'}).status_code == 403
    assert web.post(retake, headers=auth(retake), json=payload, **local,
                    environ_overrides={'REMOTE_ADDR': '192.0.2.1'}).status_code == 403
    assert web.get(listing, headers=auth(listing), base_url='http://example.invalid').status_code == 403
    assert web.get(listing, headers={**auth(listing), 'Origin': 'https://example.invalid'}, **local).status_code == 403
    assert web.get('/api/play/shelf', headers=auth('/api/play/shelf'), **local).status_code == 404
    assert web.get('/poses/unknown', headers=auth('/poses/unknown'), **local).status_code == 404
    assert web.post('/retake/unknown', headers=auth('/retake/unknown'), json=payload, **local).status_code == 404
    headers = auth(listing)
    listed = web.get(listing, headers=headers, **local)
    nonce = headers['X-Nucleus-Portrait-Nonce']
    proof = hmac.digest(token.encode(), f'response\n{nonce}\n{listing}'.encode(), 'sha256').hex()
    assert listed.headers['X-Nucleus-Portrait-Proof'] == proof
    assert listed.headers['Cache-Control'] == 'no-store'
    assert web.get(listing, headers=auth(listing), **local).headers['X-Nucleus-Portrait-Proof'] != proof
    wrong_route = web.get('/poses/unknown', headers=headers, **local)
    assert wrong_route.status_code == 401 and 'X-Nucleus-Portrait-Proof' not in wrong_route.headers
    assert web.get(listing, headers={'X-Nucleus-Portrait-Token': token}, **local).status_code == 401
    assert listed.json == {
        'poses': [None, 'Dash', 'Standing'], 'modelHash': model_hash,
    }
    for pose in ('unknown', 'Dash__viewer', '../Dash'):
        assert web.post(retake, headers=auth(retake), json={**payload, 'pose': pose}, **local).status_code == 404
    assert web.post(retake, headers=auth(retake), json={**payload, 'modelHash': 'changed'}, **local).status_code == 409
    assert rendered == []
    response = web.post(retake, headers=auth(retake), json=payload, **local)
    assert response.status_code == 200 and response.mimetype == 'image/png'
    from PIL import Image

    with Image.open(io.BytesIO(response.data)) as image:
        assert image.size == (136, 188)
        assert image.getpixel((20, 20)) == (0, 0, 255, 255)
    assert web.post(retake, headers=auth(retake), json={**payload, 'pose': None}, **local).status_code == 200
    (fox / 'Dash.yml').unlink()
    assert web.post(retake, headers=auth(retake), json=payload, **local).status_code == 404
    assert rendered == ['Dash', None]
    assert vault.read_bytes() == before
    assert shelf.read_json(root / 'state.json', {}) == state  # The live game publishes the prepared PNG.


def test_game_portrait_session_closes_and_rotates_credentials(play):
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, ProxyHandler, build_opener

    from play import portrait_link

    opener = build_opener(ProxyHandler({}))
    with portrait_link.open_session('retail') as first:
        url = f"http://127.0.0.1:{first[portrait_link.PORT_ENV]}/poses/unknown"
        request = Request(url, headers=_portrait_auth(first[portrait_link.TOKEN_ENV], '/poses/unknown'))
        with pytest.raises(HTTPError) as error:
            opener.open(request, timeout=2)
        assert error.value.code == 404
    with pytest.raises(URLError):
        opener.open(request, timeout=2)
    with portrait_link.open_session('retail') as second:
        assert second[portrait_link.TOKEN_ENV] != first[portrait_link.TOKEN_ENV]


def test_game_portrait_listener_caps_workers_and_times_out_slow_headers(play, monkeypatch):
    from contextlib import ExitStack
    from play import portrait_link

    released_slot = threading.Event()
    handle = portrait_link._PortraitServer.process_request_thread

    def handle_and_signal(server, connection, address):
        handle(server, connection, address)
        released_slot.set()

    monkeypatch.setattr(portrait_link, 'READ_DEADLINE', 0.7)
    monkeypatch.setattr(portrait_link._PortraitServer, 'process_request_thread', handle_and_signal)
    with portrait_link.open_session('retail') as credentials, ExitStack() as sockets:
        address = ('127.0.0.1', int(credentials[portrait_link.PORT_ENV]))
        held = [sockets.enter_context(socket.create_connection(address, timeout=2))
                for _ in range(portrait_link.MAX_CONNECTIONS)]
        for connection in held:
            connection.sendall(b'GET /poses/unknown HTTP/1.1\r\n')
        overflow = sockets.enter_context(socket.create_connection(address, timeout=0.4))
        try:
            assert overflow.recv(1) == b''
        except ConnectionResetError:
            pass
        stop = threading.Event()

        def trickle():
            while not stop.wait(0.08):
                try:
                    held[0].sendall(b'X')
                except OSError:
                    return

        # Continuous input keeps an idle timeout from expiring.
        sender = threading.Thread(target=trickle)
        sender.start()
        try:
            held[0].settimeout(3)
            with held[0].makefile('rb') as response:
                response.read()
        finally:
            stop.set()
            sender.join()
        assert released_slot.wait(timeout=2)
        with socket.create_connection(address, timeout=2) as released:
            released.sendall(b'GET /poses/unknown HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
            assert b' 401 ' in released.recv(1024)


def test_game_portrait_connection_accepted_before_revocation_is_refused(play, monkeypatch):
    from play import portrait_link

    accepted = threading.Event()
    handler = portrait_link._PortraitServer.process_request_thread

    def signal_accept(server, connection, address):
        accepted.set()
        handler(server, connection, address)

    monkeypatch.setattr(portrait_link._PortraitServer, 'process_request_thread', signal_accept)
    with portrait_link.open_session('retail') as credentials:
        port = int(credentials[portrait_link.PORT_ENV])
        connection = socket.create_connection(('127.0.0.1', port), timeout=2)
        assert accepted.wait(timeout=1)
    with connection:
        route = '/poses/unknown'
        headers = _portrait_auth(credentials[portrait_link.TOKEN_ENV], route)
        lines = [f'GET {route} HTTP/1.1', f'Host: 127.0.0.1:{port}']
        connection.sendall(('\r\n'.join(lines + [f'{k}: {v}' for k, v in headers.items()]) +
                            '\r\n\r\n').encode())
        with connection.makefile('rb') as stream:
            response = stream.read()
        assert b' 401 ' in response and b'X-Nucleus-Portrait-Proof:' not in response


@pytest.mark.parametrize('swap_before_open', [True, False])
def test_game_portrait_uses_one_safe_pose_read(play, tmp_path, monkeypatch, swap_before_open):
    from play import costume_portraits, portrait_link

    state, _ = _installed_skin(play / 'CosmeticMods')
    library = tmp_path / 'library'
    fox = library / 'Fox'
    fox.mkdir(parents=True)
    original = fox / 'Dash.yml'
    original.write_bytes(b'frame: 1')
    outside = tmp_path / 'outside.yml'
    outside.write_bytes(b'frame: 999')
    link = fox / 'swap'
    try:
        link.symlink_to(outside)
    except OSError as error:
        pytest.skip(f'Symlinks unavailable: {error}')
    monkeypatch.setattr(costume_portraits, 'poses_root', lambda: library)

    if swap_before_open:
        open_file = os.open

        def swap_then_open(path, *args, **kwargs):
            if path == original or path == original.name:
                link.replace(original)
            return open_file(path, *args, **kwargs)

        monkeypatch.setattr(os, 'open', swap_then_open)

    def render(model, character, pose, *, paired_dat, pose_path):
        assert not swap_before_open, 'the swapped file must never reach the renderer'
        link.replace(original)
        assert pose_path.read_bytes() == b'frame: 1'
        return _portrait_png('blue'), pose

    monkeypatch.setattr(costume_portraits, 'render_model_preview', render)
    token = 'd' * 64
    web = portrait_link._application('retail', token, threading.Event()).test_client()
    route = '/retake/forest-fox'
    response = web.post(route, base_url='http://127.0.0.1:5001', headers=_portrait_auth(token, route),
                        json={'pose': 'Dash', 'modelHash': state['catalog']['assets'][0]['sha256']})
    assert response.status_code == (404 if swap_before_open else 200)


def test_game_portrait_checks_pose_directory_during_open(play, tmp_path, monkeypatch):
    from play import costume_portraits

    state, _ = _installed_skin(play / 'CosmeticMods')
    library = tmp_path / 'library'
    fox = library / 'Fox'
    fox.mkdir(parents=True)
    original = fox / 'Dash.yml'
    original.write_bytes(b'frame: 1')
    outside = tmp_path / 'other'
    outside.mkdir()
    (outside / original.name).write_bytes(b'frame: 999')
    link = library / 'swap'
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f'Symlinks unavailable: {error}')
    monkeypatch.setattr(costume_portraits, 'poses_root', lambda: library)
    before = Path.lstat
    open_file = os.open
    saved = library / 'saved'

    def swap_then_stat(path):
        if path == original:
            fox.rename(saved)
            link.rename(fox)
        return before(path)

    def open_then_restore(path, *args, **kwargs):
        descriptor = open_file(path, *args, **kwargs)
        if path == original:
            # Windows can follow the link. Restore the directory before
            # validation, so only inspecting the opened handle can reject it.
            fox.rename(link)
            saved.rename(fox)
        return descriptor

    catalog = costume_portraits.Catalog('retail')
    monkeypatch.setattr(Path, 'lstat', swap_then_stat)
    monkeypatch.setattr(os, 'open', open_then_restore)
    with pytest.raises(FileNotFoundError):
        catalog._read_pose(state['catalog']['assets'][0], 'Dash')


def test_game_portrait_paired_climbers_offer_only_default(play, tmp_path, monkeypatch):
    from play import costume_portraits, portrait_link

    root = play / 'CosmeticMods'
    state, _ = _installed_skin(root)
    popo = state['catalog']['assets'][0]
    popo.update(target_path='PlPpNr.dat', partner='nana')
    state['catalog']['assets'].append({**popo, 'id': 'nana', 'target_path': 'PlNnNr.dat', 'partner': popo['id']})
    shelf.write_json(root / 'state.json', state)
    library = tmp_path / 'library'
    folder = library / costume_portraits.pose_character_key('Ice Climbers')
    folder.mkdir(parents=True)
    (folder / 'Dash.yml').write_bytes(b'frame: 1')
    monkeypatch.setattr(costume_portraits, 'poses_root', lambda: library)
    token = 'c' * 64
    web = portrait_link._application('retail', token, threading.Event()).test_client()
    listing, retake = '/poses/forest-fox', '/retake/forest-fox'
    local = {'base_url': 'http://127.0.0.1:5001'}
    assert web.get(listing, headers=_portrait_auth(token, listing), **local).json['poses'] == [None]
    assert web.post(retake, headers=_portrait_auth(token, retake), **local,
                    json={'modelHash': popo['sha256'], 'pose': 'Dash'}).status_code == 404


def test_unlocked_retake_publishes_the_reviewed_portrait_in_the_client_catalog(web, play, tmp_path, monkeypatch):
    root = play / 'CosmeticMods'
    state, before = _installed_skin(root)
    base = '/api/play/shelf/retail/skins'
    reply = web.get(base)
    assert reply.status_code == 200
    assert reply.json['skins'] == [{
        'id': 'forest-fox', 'name': 'Forest Fox', 'character': 'Fox', 'slot': 'Green',
        'active': True, 'portrait': sha256(before).hexdigest(), 'poseName': None,
    }]
    from PIL import Image
    from play import costume_portraits, project

    monkeypatch.setattr(project, '_client_process_running', lambda: False)
    library = tmp_path / 'poses'
    (library / 'Fox').mkdir(parents=True)
    (library / 'Fox/Turn.yml').write_bytes(b'frame: 2')
    monkeypatch.setattr(costume_portraits, 'poses_root', lambda: library)
    rendered = _portrait_png('orange')

    def render(path, character, pose, **options):
        assert path.name == 'PlFxGr.dat' and path.read_bytes() == b'installed fox model'
        assert character == 'Fox' and pose == 'Turn'
        return rendered, pose

    monkeypatch.setattr(costume_portraits, 'render_model_preview', render)
    path = base + '/forest-fox/portrait'
    assert web.get(path).data == before
    assert web.post(path, json={'poseName': 'Turn'}).status_code == 403
    preview = web.post(path, json={'poseName': 'Turn'}, headers=WINDOW)
    assert preview.status_code == 200 and preview.json['poseName'] == 'Turn'
    assert json.loads((root / 'state.json').read_text()) == state
    keep = {'action': 'apply', 'poseName': 'Turn', 'imageData': preview.json['dataUri'],
            'revision': preview.json['revision']}

    def locked_catalog(*args, **kwargs):
        raise PermissionError('fixture state.json is locked')

    with monkeypatch.context() as failed_write:
        failed_write.setattr(shelf, 'write_json', locked_catalog)
        assert web.post(path, json=keep, headers=WINDOW).status_code == 500
        assert web.get(path).data == before
        assert json.loads((root / 'state.json').read_text()) == state

    kept = web.post(path, json=keep, headers=WINDOW)
    assert kept.status_code == 200
    written = json.loads((root / 'state.json').read_text())
    assert written['profile'] == {**state['profile'], 'generation': 8}
    assert written['disc_scans'] == state['disc_scans']
    row = written['catalog']['assets'][0]
    old_row = state['catalog']['assets'][0]
    assert {**row, 'companions': old_row['companions']} == old_row
    assert row['companions'][1:] == old_row['companions'][1:]
    portrait = row['companions'][0]
    png = (root / portrait['stored_path']).read_bytes()
    assert sha256(png).hexdigest() == portrait['sha256'] == kept.json['portrait']
    assert portrait['stored_path'].endswith(f"csp-{portrait['sha256'][:16]}.png")
    with Image.open(io.BytesIO(png)) as image:
        assert image.size == (136, 188) and image.getpixel((25, 25)) == (255, 165, 0, 255)
    assert web.get(path).data == png
    assert web.get(base).json['skins'][0]['poseName'] == 'Turn'
    assert web.post(path, json=keep, headers=WINDOW).status_code == 409
    assert json.loads((root / 'catalog.json').read_text()) == written['catalog']


def test_retired_disc_cards_and_skins_are_hidden_and_preserved(web, play):
    active = _entry(name='Exported project')
    disc_rows = []
    for origin, how in (('export', 'linked'), ('export', 'copied'), ('patch', 'built'), ('bundle', 'built')):
        entry_id, folder = shelf.reserve()
        (folder / 'disc.iso').write_bytes(b'fixture disc')
        disc_rows.append({'id': entry_id, 'name': f'{origin} {how}', 'origin': {'kind': origin},
                          'disc': {'kind': 'owned', 'how': how}, 'engine': 'compat',
                          'targets': {'mu': {'available': True}, 'dolphin': {'available': True}}})
    manifest = play / shelf.SHELF_FILE
    stored = json.loads(manifest.read_text(encoding='utf-8'))
    stored['entries'].extend(disc_rows)
    shelf.write_json(manifest, stored)
    manifest_before = manifest.read_bytes()

    root = shelf.project_profile(active) / 'CosmeticMods'
    source = play / 'old-costume-pack.iso'
    state, portrait = _installed_skin(root)
    state['catalog']['assets'].append({
        'id': 'disc-fox', 'name': 'Disc Fox', 'kind': 'character_costume', 'target_path': 'PlFxNr.dat',
        'source': {'kind': 'disc'}, 'disc': {'path': str(source), 'offset': 6, 'length': 4},
    })
    source.write_bytes(b'fixture disc skin')
    shelf.write_json(root / 'state.json', state)
    catalog_before = (root / 'state.json').read_bytes()

    reply = web.get('/api/play/shelf')
    assert reply.status_code == 200
    assert [row['id'] for row in reply.json['entries']] == ['retail', 'vanilla', active['id']]
    assert manifest.read_bytes() == manifest_before
    for row in disc_rows:
        entry_id = row['id']
        assert web.post(f'/api/play/launch/{entry_id}', headers=WINDOW).status_code == 404
        assert web.delete(f'/api/play/shelf/{entry_id}', headers=WINDOW).status_code == 404
        shelf.discard(entry_id)  # Interrupted job cleanup also leaves the old files alone.
        assert (play / 'games' / entry_id / 'disc.iso').read_bytes() == b'fixture disc'

    base = f"/api/play/shelf/{active['id']}/skins"
    assert [row['id'] for row in web.get(base).json['skins']] == ['forest-fox']
    assert web.get(base + '/forest-fox/portrait').data == portrait
    path = base + '/disc-fox/portrait'
    assert web.get(path).status_code == 404
    assert web.post(path, json={'action': 'model'}, headers=WINDOW).status_code == 404
    assert (root / 'state.json').read_bytes() == catalog_before
    assert source.read_bytes() == b'fixture disc skin'

    assert web.patch(f"/api/play/shelf/{active['id']}", json={'name': 'Renamed'}, headers=WINDOW).status_code == 200
    assert json.loads(manifest.read_text(encoding='utf-8'))['entries'][1:] == disc_rows


@pytest.mark.parametrize('source', ['artifactId', 'patchId', 'bundleId'])
def test_shelf_add_refuses_retired_disc_sources_in_json_and_multipart(web, play, source):
    url = '/api/play/shelf/add'
    assert web.post(url, json={source: 'test'}, headers=WINDOW).status_code == 400
    assert web.post(url, json={'project': 'current', source: 'test'}, headers=WINDOW).status_code == 400
    assert web.post(url, data={'project': 'current', source: 'test'},
                    content_type='multipart/form-data', headers=WINDOW).status_code == 400
    assert not (play / shelf.SHELF_FILE).exists()


def test_project_export_route_accepts_a_chosen_cover(web, monkeypatch):
    from PIL import Image
    from play import project

    calls = []
    monkeypatch.setattr(project, 'start', lambda **fields: calls.append(fields) or 'export-job')
    png = _portrait_png('green', (64, 32))
    reply = web.post('/api/play/shelf/add', headers=WINDOW, content_type='multipart/form-data',
                     data={'project': 'current', 'name': 'Project', 'cover': (io.BytesIO(png), 'cover.png')})
    assert reply.json == {'success': True, 'job_id': 'export-job'}
    assert calls[0]['name'] == 'Project'
    with Image.open(io.BytesIO(calls[0]['cover'])) as image:
        assert image.format == 'PNG' and image.size == (64, 32)


def test_the_shelf_names_a_recorded_disc_that_is_gone(web, monkeypatch, tmp_path):
    gone = tmp_path / 'moved' / 'Melee.iso'
    monkeypatch.setattr(launch, 'recorded_iso', lambda: gone)
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': False, 'path': None, 'missing': str(gone)}
    # Still there (only retail_iso's own check failed to find it): nothing is named.
    gone.parent.mkdir()
    gone.write_bytes(b'')
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': False, 'path': None, 'missing': None}
    # In use: nothing is missing.
    monkeypatch.setattr(launch, 'retail_iso', lambda: gone)
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': True, 'path': str(gone), 'missing': None}


@pytest.fixture
def disc_record(monkeypatch, tmp_path):
    """The real record of the user's disc (vanilla_refs), kept in a temp file; every check_vanilla_iso
    answer comes from `verdicts` (path -> verdict), so no test hashes a disc."""
    from shared.routes import setup
    from shared.vanilla_extract import vanilla_refs
    monkeypatch.setattr(vanilla_refs, 'ISO_RECORD_PATH', tmp_path / 'record' / 'vanilla_iso.json')
    monkeypatch.setattr(launch, 'retail_iso', vanilla_refs.known_vanilla_iso)
    monkeypatch.setattr(launch, 'recorded_iso', vanilla_refs.recorded_vanilla_iso)
    verdicts = {}
    monkeypatch.setattr(setup, 'check_vanilla_iso',
                        lambda path: verdicts.get(str(path), {'valid': False, 'message': 'ISO file not found'}))
    return verdicts


def _disc(tmp_path, name='Melee.iso'):
    iso = tmp_path / name
    iso.write_bytes(b'GALE01' + bytes(64))
    return iso


def test_choosing_the_iso_verifies_it_and_records_only_its_path(web, disc_record, tmp_path):
    iso = _disc(tmp_path)
    modded = _disc(tmp_path, 'Modded.iso')
    disc_record[str(modded)] = {'valid': False, 'message': 'This is a modded build.'}
    refused = web.post('/api/play/iso', json={'path': str(modded)}, headers=WINDOW)
    assert refused.status_code == 400
    assert refused.get_json()['error'] == "That file can't be used: This is a modded build."
    assert web.post('/api/play/iso', json={}, headers=WINDOW).status_code == 400
    assert web.get('/api/play/shelf').get_json()['retailIso']['set'] is False
    disc_record[str(iso)] = {'valid': True}
    done = web.post('/api/play/iso', json={'path': str(iso)}, headers=WINDOW)
    assert done.status_code == 200
    assert done.get_json()['retailIso'] == {'set': True, 'path': str(iso), 'missing': None}
    assert web.get('/api/play/shelf').get_json()['retailIso'] == {'set': True, 'path': str(iso), 'missing': None}
    assert web.get('/api/mex/settings/vanilla-iso').json['path'] == str(iso)


def test_looking_for_the_iso_records_the_one_slippi_dolphin_points_at(web, disc_record, monkeypatch, tmp_path):
    from shared.routes import setup
    seen = {'slippiPath': 'C:/Slippi/netplay', 'isoPath': None, 'isoFolderPath': None, 'isoProblem': None}
    monkeypatch.setattr(setup, 'detect_paths', lambda: dict(seen))
    nothing = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert nothing['found'] is False and nothing['retailIso']['set'] is False
    assert nothing['slippiPath'] == 'C:/Slippi/netplay'
    iso = _disc(tmp_path)
    seen['isoPath'] = str(iso)
    rejected = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert rejected['found'] is False and rejected['slippiPath'] == seen['slippiPath']
    assert web.get('/api/mex/settings/vanilla-iso').json['path'] is None
    disc_record[str(iso)] = {'valid': True}
    found = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert found['found'] is True
    assert found['retailIso'] == {'set': True, 'path': str(iso), 'missing': None}
    assert web.get('/api/mex/settings/vanilla-iso').json['path'] == str(iso)
    # A disc already in use is kept: nothing is looked for again.
    monkeypatch.setattr(setup, 'detect_paths', lambda: pytest.fail('looked again'))
    again = web.post('/api/play/iso/detect', json={}, headers=WINDOW).get_json()
    assert again['found'] is True and again['retailIso']['path'] == str(iso)


def test_looking_for_the_iso_never_fails_the_page(web, disc_record, monkeypatch):
    from shared.routes import setup

    def broken():
        raise OSError('no such drive')
    monkeypatch.setattr(setup, 'detect_paths', broken)
    answer = web.post('/api/play/iso/detect', json={}, headers=WINDOW)
    assert answer.status_code == 200 and answer.get_json()['found'] is False


def test_audio_changes_only_the_requested_keys_in_one_file_replace(web, play, monkeypatch):
    path = shelf.game_settings_file()
    path.parent.mkdir()
    prefix = b'\xef\xbb\xbf# volume in a comment\r\nfullscreen\t1 \n'
    middle = b'\r\nmusic 37\r\nunknown \xff\toption  \n; another comment\r\n'
    suffix = b'last option without a newline'
    original = prefix + b'volume 81\r\n' + middle + b'music_muted 1\n' + suffix
    expected = prefix + b'volume 6\r\n' + middle + b'music_muted 0\n' + suffix
    path.write_bytes(original)
    before = web.get('/api/play/audio')
    assert before.json == {'success': True, 'volume': 81, 'music_muted': 1, 'music': 37}

    replace = session_settings.file_retry.replace
    swaps = []

    def check_replace(source, target, *, timeout):
        assert target == path and source.parent == path.parent
        assert path.read_bytes() == original
        assert source.read_bytes() == expected
        swaps.append(source)
        return replace(source, target, timeout=timeout)

    monkeypatch.setattr(session_settings.file_retry, 'replace', check_replace)
    answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 0}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 6, 'music_muted': 0, 'music': 37}
    assert path.read_bytes() == expected
    assert len(swaps) == 1 and not swaps[0].exists()


def test_audio_defaults_and_creates_a_missing_file(web):
    path = shelf.game_settings_file()
    assert web.get('/api/play/audio').json == {'success': True, 'volume': 70, 'music_muted': 0, 'music': 100}
    assert not path.exists()
    answer = web.patch('/api/play/audio', json={'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 70, 'music_muted': 1, 'music': 100}
    assert path.read_bytes() == b'volume 70\nmusic_muted 1\n'


def test_audio_before_first_launch_imports_the_client_settings(web, tmp_path, monkeypatch):
    folder = fake_client(tmp_path / 'MU')
    use_installed_client(monkeypatch, folder)
    monkeypatch.setattr(launch, 'retail_iso', lambda: tmp_path / 'Melee.iso')
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)
    original = b'fullscreen 1\ncontroller_0 4\nmusic 43\nvolume 80\n'
    source = folder / shelf.GAME_SETTINGS_FILE
    source.write_bytes(original)
    shared = shelf.game_settings_file()
    assert not shared.exists()

    write_settings = shelf.write_settings

    def record_import(**changes):
        # Recording the import can retry. The game may save its INI during that wait.
        with session_settings.settings_write_lock(shared.resolve()):
            assert shared.read_bytes() == original
        return write_settings(**changes)

    monkeypatch.setattr(shelf, 'write_settings', record_import)
    answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 6, 'music_muted': 1, 'music': 43}
    command = launch.plan(shelf.get('vanilla'))
    assert command.args[command.args.index('--settings-path') + 1] == str(shared)
    assert shared.read_bytes() == b'fullscreen 1\ncontroller_0 4\nmusic 43\nvolume 6\nmusic_muted 1\n'
    assert source.read_bytes() == original
    assert shelf.read_settings()[shelf.SETTINGS_SEEDED]['at'] > 0


def test_audio_does_not_read_or_write_while_the_game_holds_its_settings_lock(web, play, monkeypatch):
    play.mkdir()
    path = shelf.game_settings_file()
    lock = path.with_name(path.name + '.lock')
    original = b'volume 80\nmusic_muted 0\n# game settings\n'
    path.write_bytes(original)

    with session_settings.settings_write_lock(path), monkeypatch.context() as patch:
        if os.name == 'nt':
            with pytest.raises(PermissionError):
                lock.read_bytes()
        patch.setattr(session_settings, '_settings_bytes', lambda path: pytest.fail('read without the lock'))
        began = time.monotonic()
        answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
        assert time.monotonic() - began >= 0.3
        assert answer.status_code == 409
        assert answer.json['error'] == 'The game is saving. Try again.'
        assert path.read_bytes() == original

    assert lock.exists() is (os.name != 'nt')
    assert web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW).status_code == 200
    assert path.read_bytes() == original.replace(b'volume 80', b'volume 6')


def test_audio_releases_the_game_lock_between_replace_attempts(web, play, monkeypatch):
    play.mkdir()
    path = shelf.game_settings_file().resolve()
    path.write_bytes(b'volume 80\nfullscreen 0\n')
    blocked = threading.Event()
    game_wrote = threading.Event()
    attempts = []
    replace = os.replace

    def blocked_replace(source, target):
        if target == path:
            attempts.append(source.read_bytes())
            blocked.set()
            if not game_wrote.is_set():
                raise PermissionError(errno.EACCES, 'fixture: destination is held')
        return replace(source, target)

    def game_save():
        assert blocked.wait(2)
        began = time.monotonic()
        with session_settings.settings_write_lock(path):
            assert time.monotonic() - began < 0.35
            path.write_bytes(b'volume 80\nfullscreen 1\n')
            game_wrote.set()

    monkeypatch.setattr(os, 'replace', blocked_replace)
    with ThreadPoolExecutor(max_workers=1) as thread:
        writer = thread.submit(game_save)
        answer = web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW)
        writer.result()
    assert answer.status_code == 200
    assert 2 <= len(attempts) <= 3
    assert attempts[0] == b'volume 6\nfullscreen 0\n'
    assert path.read_bytes() == b'volume 6\nfullscreen 1\n'


def test_audio_uses_the_lock_for_a_linked_settings_files_target(web, play):
    play.mkdir()
    path = shelf.game_settings_file()
    target = play / 'actual-settings.ini'
    target.write_bytes(b'volume 80\n')
    try:
        path.symlink_to(target)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f'Could not create a settings symlink: {exc}')

    with session_settings.settings_write_lock(target.resolve()):
        answer = web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW)
        assert answer.status_code == 409
        assert path.is_symlink() and target.read_bytes() == b'volume 80\n'

    assert web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW).status_code == 200
    assert path.is_symlink() and target.read_bytes() == b'volume 6\n'


def test_audio_adds_mute_without_changing_an_unterminated_line(web, play):
    play.mkdir()
    path = shelf.game_settings_file()
    path.write_bytes(b'volume 3\r\nmusic 42')
    assert web.get('/api/play/audio').json == {'success': True, 'volume': 3, 'music_muted': 0, 'music': 42}
    answer = web.patch('/api/play/audio', json={'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 3, 'music_muted': 1, 'music': 42}
    assert path.read_bytes() == b'volume 3\r\nmusic_muted 1\r\nmusic 42'


@pytest.mark.parametrize('body', [{}, {'music': 40}, {'volume': True}, {'volume': 101},
                                  {'volume': -1}, {'volume': 6.5}, {'music_muted': '1'}, {'music_muted': 2}])
def test_audio_rejects_invalid_settings(web, body):
    assert web.patch('/api/play/audio', json=body, headers=WINDOW).status_code == 400
    assert not shelf.game_settings_file().exists()


@pytest.mark.parametrize('state', ['running', 'orphaned', 'built-in'])
def test_audio_saves_shared_and_the_recorded_project_even_without_a_launch_job(web, monkeypatch, state):
    entry = _entry(projectKey='fixture-project')
    profile = shelf.project_profile(entry)
    local = profile / shelf.GAME_SETTINGS_FILE
    marker = profile / shelf.SETTINGS_SESSION_FILE
    shared = shelf.game_settings_file()
    shared_original = b'volume 80\nmusic 43\nmusic_muted 0\n# shared\n'
    shared.write_bytes(shared_original)
    launch._session_settings(entry['id'], starting=True)
    local_original = b'mod_profile card\nvolume 30\nmusic_muted 0\n'
    local.write_bytes(local_original)
    initial_marker = shelf.read_json(marker, {})
    job = None if state == 'orphaned' else SimpleNamespace(params={
        'entryId': 'retail' if state == 'built-in' else entry['id'], 'target': shelf.TARGET_MU,
    })
    monkeypatch.setattr(jobs, 'active_job', lambda kind: job if kind == launch.LAUNCH_KIND else None)
    pid = os.getpid()
    created, exe = launch.process_facts(pid)
    shelf.write_json(launch.running_file(), {
        'entryId': 'retail' if state == 'built-in' else entry['id'],
        'pid': pid, 'created': created, 'exe': exe,
    })

    project_live = state in ('running', 'orphaned')
    assert web.get('/api/play/audio').json['volume'] == (30 if project_live else 80)
    answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
    assert answer.json == {'success': True, 'volume': 6, 'music_muted': 1, 'music': 100 if project_live else 43}
    if project_live:
        initial_marker['settings'].update(volume=['6'], music_muted=['1'])
    assert shelf.read_json(marker, {}) == initial_marker
    assert local.read_bytes() == (
        b'mod_profile card\nvolume 6\nmusic_muted 1\n' if project_live else local_original)
    assert shared.read_bytes() == b'volume 6\nmusic 43\nmusic_muted 1\n# shared\n'


@pytest.fixture
def audio_session(monkeypatch, play):
    entry = _entry(projectKey='fixture-project')
    profile = shelf.project_profile(entry)
    local = profile / shelf.GAME_SETTINGS_FILE
    marker = profile / shelf.SETTINGS_SESSION_FILE
    shared = shelf.game_settings_file()
    shared.write_bytes(b'volume 80\nmusic 43\n# shared\n')
    profile.mkdir()
    local.write_bytes(b'mod_profile card\n')
    work = shelf.data_dir(entry)
    work.mkdir(parents=True)
    command = launch.LaunchCommand(args=['fixture', '--settings-path', str(local)], cwd=work)
    job = SimpleNamespace(params={'entryId': entry['id'], 'target': shelf.TARGET_MU},
                          progress=lambda *args, **kwargs: None, should_stop=lambda: False)
    monkeypatch.setattr(launch, 'start', lambda command: SimpleNamespace(pid=os.getpid()))
    return SimpleNamespace(job=job, command=command, entry_id=entry['id'], local=local,
                           shared=shared, marker=marker)


@pytest.fixture
def staged_session(audio_session, monkeypatch):
    session = audio_session
    launch._session_settings(session.entry_id, starting=True)
    monkeypatch.setattr(jobs, 'active_job', lambda kind: session.job if kind == launch.LAUNCH_KIND else None)
    return session


def test_audio_returns_to_shared_after_project_writeback_before_the_job_ends(web, staged_session):
    session = staged_session
    session.local.write_text('volume 30\n')
    assert web.get('/api/play/audio').json['volume'] == 30
    assert session_settings.read_audio(session.shared)['volume'] == 80

    updated = web.patch('/api/play/audio', json={'volume': 62}, headers=WINDOW)
    assert updated.json['volume'] == 62
    assert session_settings.read_audio(session.local)['volume'] == 62
    assert shelf.read_json(session.marker, {})['settings']['volume'] == ['62']

    launch._session_settings(session.entry_id)
    assert session_settings.read_audio(session.shared)['volume'] == 62
    session.local.write_text('volume 30\n')
    assert web.get('/api/play/audio').json['volume'] == 62


def test_game_fps_save_during_a_top_bar_volume_edit_survives_exit(web, audio_session, monkeypatch):
    session = audio_session
    session.shared.write_bytes(b'volume 80\nmusic 43\nfps 60\n')
    launch._session_settings(session.entry_id, starting=True)
    monkeypatch.setattr(jobs, 'active_job', lambda kind: session.job if kind == launch.LAUNCH_KIND else None)
    write_audio = session_settings.write_audio

    def write_with_in_game_save(path, changes):
        if path == session.local.resolve():
            with session_settings.settings_write_lock(path):
                path.write_bytes(path.read_bytes().replace(b'fps 60', b'fps 75'))
        return write_audio(path, changes)

    monkeypatch.setattr(session_settings, 'write_audio', write_with_in_game_save)
    assert web.patch('/api/play/audio', json={'volume': 62}, headers=WINDOW).json['volume'] == 62
    baseline = shelf.read_json(session.marker, {})['settings']
    launch._session_settings(session.entry_id)
    assert session_settings.settings_values(session.shared)['fps'] == ['75']
    assert baseline == {'volume': ['62'], 'music': ['43'], 'fps': ['60']}


def test_shared_volume_save_just_after_a_top_bar_edit_survives_exit(web, staged_session, monkeypatch):
    session = staged_session
    write_audio = session_settings.write_audio

    def write_with_newer_shared_save(path, changes):
        saved = write_audio(path, changes)
        if path == session.shared.resolve():
            write_audio(path, {'volume': 31})
        return saved

    monkeypatch.setattr(session_settings, 'write_audio', write_with_newer_shared_save)
    assert web.patch('/api/play/audio', json={'volume': 62}, headers=WINDOW).json['volume'] == 62
    assert session_settings.read_audio(session.shared)['volume'] == 31
    baseline = shelf.read_json(session.marker, {})['settings']
    launch._session_settings(session.entry_id)
    assert session_settings.read_audio(session.shared)['volume'] == 31
    assert baseline == {'volume': ['62'], 'music': ['43']}


SAVED_WARNING = "Your change was saved. Closing the project's game may restore the earlier value."


@pytest.mark.parametrize('starts', [True, False])
def test_audio_after_staging_and_before_the_process_record(web, audio_session, monkeypatch, starts):
    session = audio_session

    def start(command):
        assert session.marker.is_file() and not launch.running_file().exists()
        answer = web.patch('/api/play/audio', json={'volume': 6, 'music_muted': 1}, headers=WINDOW)
        assert answer.json == {'success': True, 'volume': 6, 'music_muted': 1, 'music': 43}
        game_settings = command.args[command.args.index('--settings-path') + 1]
        assert session_settings.read_audio(Path(game_settings)) == {'volume': 6, 'music_muted': 1, 'music': 43}
        assert session_settings.read_audio(session.shared) == {'volume': 6, 'music_muted': 1, 'music': 43}
        if not starts:
            raise OSError('the game did not launch')
        return SimpleNamespace(pid=os.getpid())

    monkeypatch.setattr(launch, 'start', start)
    monkeypatch.setattr(launch, 'watch', lambda *a, **kw: {
        'exitCode': 0, 'relaunched': 0, 'crashFile': None, 'stoppedWatching': False,
    })
    with monkeypatch.context() as active:
        active.setattr(jobs, 'active_job', lambda kind: session.job if kind == launch.LAUNCH_KIND else None)
        if starts:
            assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
        else:
            with pytest.raises(OSError, match='did not launch'):
                launch.run_session(session.job, session.command, entry_id=session.entry_id)
    assert not session.marker.exists() and not launch.running_file().exists()

    if not starts:
        # The abandoned launch copy can keep the bar edit. The next launch stages from shared again.
        assert web.patch('/api/play/audio', json={'volume': 23, 'music_muted': 0}, headers=WINDOW).status_code == 200
        assert session_settings.read_audio(session.local) == {'volume': 6, 'music_muted': 1, 'music': 43}
        launch._session_settings(session.entry_id, starting=True)
        assert session_settings.read_audio(session.local) == {'volume': 23, 'music_muted': 0, 'music': 43}


def test_audio_during_exit_grace_survives_the_project_writeback(web, audio_session, monkeypatch):
    session = audio_session
    monkeypatch.setattr(launch, 'start', lambda command: SimpleNamespace(pid=os.getpid(), poll=lambda: 0))
    monkeypatch.setattr(launch, 'same_process', lambda **identity: None)
    calls = []

    def successor(*args, **kwargs):
        if not calls:
            assert launch.running_file().is_file()
            exiting = b'volume 6\nmusic 18\nmusic_muted 1\nfullscreen 1\nmod_profile card\n'
            session.local.write_bytes(exiting)
            answer = web.patch('/api/play/audio', json={'volume': 23, 'music_muted': 0}, headers=WINDOW)
            assert answer.json == {'success': True, 'volume': 23, 'music_muted': 0, 'music': 18}
            assert session_settings.read_audio(session.local) == {'volume': 23, 'music_muted': 0, 'music': 18}
        calls.append(True)
        return None

    monkeypatch.setattr(launch, 'find_successor', successor)
    assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
    assert calls and not session.marker.exists() and not launch.running_file().exists()
    assert session.shared.read_bytes() == b'volume 23\n# shared\nmusic_muted 0\nmusic 18\nfullscreen 1\n'


def test_project_music_save_after_bar_edit_wins_on_exit(web, audio_session, monkeypatch):
    session = audio_session
    session.shared.write_bytes(session.shared.read_bytes() + b'music_muted 0\n')
    monkeypatch.setattr(launch, 'start', lambda command: SimpleNamespace(pid=os.getpid(), poll=lambda: 0))
    monkeypatch.setattr(launch, 'same_process', lambda **identity: None)
    saved = False

    def successor(*args, **kwargs):
        nonlocal saved
        if not saved:
            assert session_settings.read_audio(session.local)['music_muted'] == 0
            for mute in (1, 0):
                answer = web.patch('/api/play/audio', json={'music_muted': mute}, headers=WINDOW)
                assert answer.status_code == 200
                assert all(session_settings.read_audio(path)['music_muted'] == mute
                           for path in (session.local, session.shared))
            with session_settings.settings_write_lock(session.local.resolve()):
                session.local.write_bytes(session.local.read_bytes().replace(b'music_muted 0', b'music_muted 1'))
            saved = True
        return None

    monkeypatch.setattr(launch, 'find_successor', successor)
    assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
    assert saved and session_settings.read_audio(session.shared)['music_muted'] == 1


@pytest.mark.parametrize('failed_file', ['local', 'shared', 'marker'])
def test_project_audio_replace_failure_preserves_write_order_and_exit_recovery(
        web, audio_session, monkeypatch, failed_file):
    session = audio_session
    replace = session_settings.file_retry.replace

    def watch(*args, **kwargs):
        assert session_settings.read_audio(session.local)['volume'] == 80
        answer = web.patch('/api/play/audio', json={'volume': 23}, headers=WINDOW)
        assert answer.status_code == 200
        assert all(session_settings.read_audio(path)['volume'] == 23 for path in (session.local, session.shared))
        attempts = []
        blocked = getattr(session, failed_file).resolve()
        local, shared, marker = (path.read_bytes() for path in (session.local, session.shared, session.marker))

        def fail_replace(source, target, **kwargs):
            attempts.append(target)
            if target == blocked:
                raise PermissionError(errno.EACCES, 'fixture: destination is held')
            return replace(source, target, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(session_settings.file_retry, 'replace', fail_replace)
            answer = web.patch('/api/play/audio', json={'volume': 6}, headers=WINDOW)
        assert session.marker.read_bytes() == marker
        if failed_file == 'marker':
            assert answer.status_code == 200
            assert answer.json == {'success': True, 'volume': 6, 'music': 43, 'music_muted': 0,
                                   'warning': SAVED_WARNING}
            assert attempts == [session.local.resolve(), session.shared.resolve(), session.marker]
            assert session_settings.read_audio(session.shared)['volume'] == 6
        else:
            assert answer.status_code == 500
            assert answer.json['error'].startswith('Saved to the project.' if failed_file == 'shared'
                                                   else 'Could not save the game settings.')
            assert session.shared.read_bytes() == shared
        if failed_file == 'local':
            assert attempts == [session.local.resolve()] * 3
            assert session.local.read_bytes() == local
        else:
            assert session_settings.read_audio(session.local)['volume'] == 6
        if failed_file == 'shared':
            assert attempts == [session.local.resolve()] + [session.shared.resolve()] * 3
        return {'exitCode': 0, 'relaunched': 0, 'crashFile': None, 'stoppedWatching': False}

    monkeypatch.setattr(launch, 'watch', watch)
    assert launch.run_session(session.job, session.command, entry_id=session.entry_id)['outcome'] == 'quit'
    assert not session.marker.exists() and not launch.running_file().exists()
    assert session_settings.read_audio(session.shared)['volume'] == (23 if failed_file == 'local' else 6)


WINDOW_ONLY = [
    ('post', '/api/play/launch/retail', {}),
    ('patch', '/api/play/audio', {'volume': 6}),
    ('post', '/api/play/settings-window', {}),
    ('post', '/api/play/iso', {'path': 'C:\\Games\\Melee.iso'}),
    ('post', '/api/play/iso/detect', {}),
    ('post', '/api/play/replay', {'path': 'C:\\Replays\\Game.slp'}),
    ('post', '/api/play/reveal', {}),
    ('patch', '/api/play/shelf/retail', {'name': 'x'}),
    ('delete', '/api/play/shelf/retail', None),
    ('post', '/api/play/shelf/retail/cover', None),
    ('post', '/api/play/shelf/retail/project', {'known': []}),
    ('post', '/api/play/client/managed/check', {'force': True}),
    ('post', '/api/play/client/managed/install', {}),
    ('post', '/api/play/client/managed/update', {}),
    ('post', '/api/play/client/managed/cancel', {}),
]


@pytest.mark.parametrize('method,url,body', WINDOW_ONLY)
def test_only_the_window_starts_or_changes_anything(web, monkeypatch, method, url, body):
    started = []
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command))
    monkeypatch.setattr('subprocess.Popen', lambda *a, **k: started.append(a))
    call = getattr(web, method)
    assert call(url, json=body).status_code == 403                                     # the token alone
    assert call(url, json=body, headers={'X-Nucleus-UI-Key': 'wrong'}).status_code == 403
    agent = call(url, json=body, headers={**WINDOW, 'X-Nucleus-Agent': 'mcp'})
    assert agent.status_code == 403 and agent.get_json()['code'] == 'automation_caller'
    monkeypatch.delenv('NUCLEUS_UI_APPROVAL_KEY')
    assert call(url, json=body, headers=WINDOW).status_code == 503                    # no key: fail closed
    assert started == []
    assert shelf.read_settings() == {}


def test_launching_says_what_is_missing(web, monkeypatch, tmp_path):
    monkeypatch.setattr(client, 'supported', lambda: True)
    reply = web.post('/api/play/launch/retail', json={}, headers=WINDOW)
    assert reply.status_code == 400 and reply.get_json()['error'] == client.NOT_INSTALLED
    assert web.post('/api/play/launch/nope', json={}, headers=WINDOW).status_code == 404
    assert web.post('/api/play/launch/retail', json={'target': 'wii'}, headers=WINDOW).status_code == 400
    monkeypatch.setattr(client, 'supported', lambda: False)
    reply = web.post('/api/play/launch/retail', json={}, headers=WINDOW)
    assert reply.status_code == 400 and reply.get_json()['error'] == client.UNSUPPORTED


def test_launching_starts_the_verified_game(web, monkeypatch, tmp_path):
    monkeypatch.setattr(client, 'supported', lambda: True)
    folder = fake_client(tmp_path / 'MU').resolve()
    use_installed_client(monkeypatch, folder)
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    monkeypatch.setattr(launch, 'check_retail_iso', lambda iso: None)
    monkeypatch.setattr(launch, 'slippi_folders', lambda: (None, None))
    monkeypatch.setattr(launch, 'tracker_replay_folder', lambda: None)
    started = []

    class Done:
        pid = 4242

        def poll(self):
            return 0
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command) or Done())
    monkeypatch.setattr(launch, 'find_successor', lambda *a: None)
    reply = web.post('/api/play/launch/vanilla', json={'target': 'mu', 'exe': 'C:\\evil.exe'}, headers=WINDOW)
    assert reply.status_code == 200
    job_id = reply.get_json()['job_id']
    deadline = time.time() + 10
    while jobs.get(job_id)['status'] not in ('done', 'failed') and time.time() < deadline:
        time.sleep(0.05)
    record = jobs.get(job_id)
    assert record['status'] == 'done' and record['params'] == {'entryId': 'vanilla', 'target': 'mu'}
    assert started[0].args[0] == str(folder / 'melee_source.exe')
    assert 'C:\\evil.exe' not in started[0].args


def test_renaming_and_removing(web):
    entry = _entry()
    reply = web.patch(f"/api/play/shelf/{entry['id']}", json={'name': 'New name', 'description': 'About it'},
                      headers=WINDOW)
    assert reply.get_json()['entry']['name'] == 'New name'
    assert web.patch('/api/play/shelf/retail', json={'name': 'x'}, headers=WINDOW).status_code == 400
    assert web.patch('/api/play/shelf/..%2F..%2Fx', json={'name': 'x'}, headers=WINDOW).status_code == 404
    assert web.delete('/api/play/shelf/vanilla', headers=WINDOW).status_code == 400
    assert web.delete(f"/api/play/shelf/{entry['id']}", headers=WINDOW).get_json()['success'] is True
    assert web.delete(f"/api/play/shelf/{entry['id']}", headers=WINDOW).status_code == 404


def test_a_running_game_is_not_removed(web, monkeypatch):
    entry = _entry()
    monkeypatch.setattr(launch, 'running_entry', lambda: entry['id'])
    assert web.delete(f"/api/play/shelf/{entry['id']}", headers=WINDOW).status_code == 409
    assert shelf.find(entry['id']) is not None


@pytest.mark.parametrize('params, message', [
    ({'entryId': None, 'settingsWindow': True}, 'The game settings window is already open'),
    ({'entryId': 'some-game'}, 'A game is running'),
])
def test_game_settings_says_what_is_already_open(web, monkeypatch, params, message):
    class Running:
        id = 'running-job'

    Running.params = params

    def busy():
        raise jobs.JobBusy(launch.LAUNCH_KIND, Running.id)

    monkeypatch.setattr(launch, 'open_settings_window', busy)
    monkeypatch.setattr(jobs, 'active_job', lambda kind: Running if kind == launch.LAUNCH_KIND else None)
    answer = web.post('/api/play/settings-window', headers=WINDOW)
    assert answer.status_code == 409
    assert answer.get_json()['error'].startswith(message)


def test_covers(web):
    from PIL import Image
    entry = _entry()
    assert web.get(f"/api/play/shelf/{entry['id']}/cover").status_code == 404
    picture = io.BytesIO()
    Image.new('RGB', (64, 32), (1, 2, 3)).save(picture, format='GIF')
    reply = web.post(f"/api/play/shelf/{entry['id']}/cover", headers=WINDOW,
                     data={'cover': (io.BytesIO(picture.getvalue()), 'cover.gif')}, content_type='multipart/form-data')
    assert reply.get_json()['entry']['hasCover'] is True
    served = web.get(f"/api/play/shelf/{entry['id']}/cover")
    assert served.status_code == 200 and served.mimetype == 'image/png'
    assert served.data.startswith(b'\x89PNG')
    bad = web.post(f"/api/play/shelf/{entry['id']}/cover", headers=WINDOW,
                   data={'cover': (io.BytesIO(b'<html>'), 'x.html')}, content_type='multipart/form-data')
    assert bad.status_code == 400
    assert web.get('/api/play/shelf/retail/cover').status_code == 404


def test_account_line_has_name_and_code_only(web, monkeypatch):
    import tracker.store.identity as identity
    monkeypatch.setattr(identity, 'get_netplay_identity',
                        lambda: {'displayName': 'Fox', 'connectCode': 'FOX#123', 'uid': 'u'})
    data = web.get('/api/play/account').get_json()
    assert data == {'success': True, 'signedIn': True, 'displayName': 'Fox', 'connectCode': 'FOX#123'}
    monkeypatch.setattr(identity, 'get_netplay_identity', lambda: {})
    assert web.get('/api/play/account').get_json()['signedIn'] is False


def test_reveal_opens_the_games_data_folder(web, monkeypatch):
    opened = []

    def open_folder(args, **kwargs):
        opened.append(args)
        return SimpleNamespace(wait=lambda timeout: 0)

    monkeypatch.setattr('subprocess.Popen', open_folder)
    assert web.post('/api/play/reveal', headers=WINDOW).status_code == 200
    folder = shelf.play_root() / shelf.DATA_DIR
    assert opened[0][-1] == os.path.normpath(str(folder)) and folder.is_dir()
    assert web.post('/api/play/reveal/retail', headers=WINDOW).status_code == 404


@pytest.mark.parametrize('fails', [False, True], ids=['success', 'launch-error'])
def test_reveal_uses_explorer_and_reports_its_launch_failure(web, monkeypatch, fails):
    environment = {'NUCLEUS_TEST': 'explorer'}
    calls = []

    def open_folder(args, *, env):
        calls.append((args, env))
        if fails:
            raise OSError('Explorer could not start')
        return SimpleNamespace()

    monkeypatch.setattr(play_routes, 'sys', SimpleNamespace(platform='win32'))
    monkeypatch.setattr(play_routes, 'child_environment', lambda: environment)
    monkeypatch.setattr(play_routes.subprocess, 'Popen', open_folder)
    response = web.post('/api/play/reveal', headers=WINDOW)
    folder = shelf.play_root() / shelf.DATA_DIR
    path = os.path.normpath(str(folder))
    assert calls == [(['explorer', path], environment)] and folder.is_dir()
    if fails:
        assert response.status_code == 500
        assert response.get_json() == {
            'success': False, 'error': f'Could not open the data folder. You can open it here: {path}',
        }
    else:
        assert response.status_code == 200
        assert response.get_json() == {'success': True}


@pytest.mark.parametrize('available', [True, False])
@pytest.mark.skipif(sys.platform != 'linux', reason='runs the actual Linux folder-opening command')
def test_reveal_reports_the_path_when_the_linux_opener_fails(web, tmp_path, monkeypatch, available):
    monkeypatch.setenv('PATH', str(tmp_path))
    if available:
        opener = tmp_path / 'xdg-open'
        opener.write_text('#!/bin/sh\nexit 41\n', encoding='ascii')
        opener.chmod(0o700)
    response = web.post('/api/play/reveal', headers=WINDOW)
    assert response.status_code == 500
    result = response.get_json()
    assert result['success'] is False and str(shelf.play_root() / shelf.DATA_DIR) in result['error']


def test_the_gate_closes_play(monkeypatch):
    from core import gates
    monkeypatch.setenv('NUCLEUS_PLAY', '0')
    assert gates.enabled('play') is False
    monkeypatch.setenv('NUCLEUS_PLAY', '1')
    assert gates.enabled('play') is True
    assert 'NUCLEUS_PLAY' in gates.packaged_off_env()


# --------------------------------------------------------------------------- replays from Tracker

class _Index:
    """tracker.store.indexer.connect's stand-in: knows the replays in `paths`."""
    def __init__(self, paths):
        self.paths, self.closed = set(paths), 0

    def close(self):
        self.closed += 1


@pytest.fixture
def indexed(monkeypatch, tmp_path):
    from tracker.store import games, indexer, slp_meta
    index = _Index([])
    monkeypatch.setattr(indexer, 'connect', lambda: index)
    monkeypatch.setattr(games, '_validate_indexed_path',
                        lambda conn, path: path if path in conn.paths else None)
    checked = []
    monkeypatch.setattr(slp_meta, 'peppi_refusal', lambda path: checked.append(path) or None)
    index.checked = checked
    return index


def _replay(tmp_path, name='Game_20261122T235023.slp'):
    path = tmp_path / 'Slippi' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'{U\x03raw')
    return path


@pytest.mark.parametrize('supports_speed, speed, expected_speed', [
    (True, '0.2', '0.2'),
    (True, 1.0, '1'),
    (True, None, None),
    (False, '0.2', None),
], ids=['selected-speed', 'numeric-speed', 'default-speed', 'older-client'])
def test_watching_a_tracker_replay_in_melee_unlocked(web, monkeypatch, tmp_path, indexed,
                                                   supports_speed, speed, expected_speed):
    monkeypatch.setattr(client, 'supported', lambda: True)
    folder = fake_client(tmp_path / 'MU').resolve()
    if not supports_speed:
        exe = client.executable(folder)
        exe.write_bytes(exe.read_bytes().replace(b'--replay-speed', b''))
    use_installed_client(monkeypatch, folder)
    status = web.get('/api/play/replay').get_json()
    assert status['available'] is False and 'SysPlayback' in status['reason']
    (folder / client.SYS_PLAYBACK_DIR).mkdir()
    assert 'Melee ISO' in web.get('/api/play/replay').get_json()['reason']
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    monkeypatch.setattr(launch, 'check_retail_iso', lambda iso: None)
    assert web.get('/api/play/replay').get_json() == {
        'success': True, 'available': True, 'reason': None,
        'replay_speeds': ['1', '0.5', '0.25', '0.2', '0.1'] if supports_speed else [],
    }

    replay = _replay(tmp_path)
    indexed.paths.add(str(replay))
    work = shelf.play_root() / shelf.DATA_DIR / launch.REPLAY_WORK_DIR
    (work / 'Replays').mkdir(parents=True)
    (work / 'Replays' / 'Game_old.slp').write_bytes(b'an earlier recording')
    (work / 'Replays' / 'notes.txt').write_text('kept')
    started = []

    class Done:
        pid = 4343

        def poll(self):
            return 4                         # the viewer was closed
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command) or Done())
    monkeypatch.setattr(launch, 'find_successor', lambda *a: None)
    body = {'path': str(replay)}
    if speed is not None:
        body['speed'] = speed
    reply = web.post('/api/play/replay', json=body, headers=WINDOW)
    assert reply.status_code == 200, reply.get_json()
    job_id = reply.get_json()['job_id']
    deadline = time.time() + 10
    while jobs.get(job_id)['status'] not in ('done', 'failed') and time.time() < deadline:
        time.sleep(0.05)
    record = jobs.get(job_id)
    assert record['status'] == 'done', record.get('error')
    assert record['params'] == {'entryId': None, 'replay': True, 'file': replay.name}
    assert record['result']['outcome'] == 'quit'
    [command] = started
    args = command.args
    assert args[0] == str(folder / 'melee_source.exe') and command.replay is True
    assert args[args.index('--replay') + 1] == str(replay)
    assert args[args.index('--iso') + 1] == str(iso)
    assert not any(arg.startswith('--mod-') for arg in args)
    assert args[args.index('--sys-dir') + 1] == str(folder / 'SysPlayback')
    assert args[args.index('--replay-dir') + 1] == str(work / 'Replays')
    assert args[args.index('--fighters-dir') + 1] == 'none' and '--no-dialogs' in args
    if expected_speed is None:
        assert '--replay-speed' not in args
    else:
        assert args[args.index('--replay-speed') + 1] == expected_speed
    assert indexed.checked == [str(replay)] and indexed.closed == 1
    assert sorted(p.name for p in (work / 'Replays').iterdir()) == ['notes.txt']    # old recordings cleared
    assert launch.running_entry() is None


@pytest.mark.parametrize('speed', [0, 0.3, 2, '0.2x', '--hidden', True, None, ['0.2']])
def test_invalid_replay_speed_is_refused_before_launch(web, monkeypatch, speed):
    def unexpected_launch(*args, **kwargs):
        pytest.fail('Invalid speed reached the launcher')

    monkeypatch.setattr(launch, 'watch_replay', unexpected_launch)
    reply = web.post('/api/play/replay', json={'path': 'Game.slp', 'speed': speed}, headers=WINDOW)
    assert reply.status_code == 400
    assert reply.get_json()['error'] == 'Choose a supported replay speed.'


def test_only_an_indexed_local_replay_is_watched(web, monkeypatch, tmp_path, indexed):
    from tracker.store import slp_meta
    monkeypatch.setattr(client, 'supported', lambda: True)
    folder = fake_client(tmp_path / 'MU').resolve()
    (folder / client.SYS_PLAYBACK_DIR).mkdir()
    use_installed_client(monkeypatch, folder)
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    started = []
    monkeypatch.setattr(launch, 'start', lambda command: started.append(command))
    replay = _replay(tmp_path)

    def refused(body):
        reply = web.post('/api/play/replay', json=body, headers=WINDOW)
        return reply.status_code, reply.get_json()['error']

    assert refused({}) == (400, 'Say which replay to watch.')
    assert refused({'path': str(replay)}) == (404, 'That replay is not in Tracker.')       # not indexed
    share = '\\\\host\\share\\Game.slp'
    indexed.paths.update({share, str(tmp_path / 'Slippi' / 'notes.txt')})
    status, error = refused({'path': share})
    assert status == 400 and 'not on this computer' in error
    (tmp_path / 'Slippi' / 'notes.txt').write_text('x')
    assert refused({'path': str(tmp_path / 'Slippi' / 'notes.txt')}) == (400, 'That is not a replay file.')
    indexed.paths.add(str(replay))
    monkeypatch.setattr(slp_meta, 'peppi_refusal', lambda path: 'the raw event length is negative')
    assert refused({'path': str(replay)}) == (400, 'That replay cannot be played: the raw event length is negative.')
    assert started == []


def test_a_compressed_replay_plays_as_the_slp_it_holds(web, monkeypatch, tmp_path, indexed):
    """The viewer gets a .slp in the app's folder; the watch keeps the replay's own name."""
    from tests.backend.slpz_encoder import encode
    from tests.backend.test_slp_bounds import build
    from tracker.store import scan_pool
    monkeypatch.setattr(scan_pool, 'QUARANTINE_PATH', tmp_path / 'data' / 'scan_quarantine.json')
    folder = fake_client(tmp_path / 'MU').resolve()
    use_installed_client(monkeypatch, folder)
    (folder / client.SYS_PLAYBACK_DIR).mkdir()
    iso = tmp_path / 'melee.iso'
    iso.write_bytes(b'')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    commands = []
    monkeypatch.setattr(launch, 'run_session', lambda job, command, **_kw: commands.append(command) or {})
    replay = _replay(tmp_path, 'Game.slpz')
    replay.write_bytes(encode(build()))
    indexed.paths.add(str(replay))
    job_id = launch.watch_replay(str(replay))
    deadline = time.time() + 10
    while jobs.get(job_id)['status'] not in ('done', 'failed') and time.time() < deadline:
        time.sleep(0.05)
    assert jobs.get(job_id)['params']['file'] == 'Game.slpz'
    played = Path(commands[0].args[commands[0].args.index('--replay') + 1])
    assert played.parent == tmp_path / 'data' / 'slpz_cache' and played.read_bytes() == build()
    assert indexed.checked == [str(replay)]

    replay.write_bytes(encode(build())[:-5])
    with pytest.raises(launch.PlayError, match='cannot be played'):
        launch.watch_replay(str(replay))
    assert len(commands) == 1


def test_replay_shape_checks_are_slp_metas(tmp_path):
    """The real slp_meta checks (not the fixture's stand-in) refuse a file that is not a replay."""
    from tracker.store import slp_meta
    junk = tmp_path / 'junk.slp'
    junk.write_bytes(b'not a replay at all' * 4)
    assert slp_meta.peppi_refusal(str(junk)) == 'the file is not a Slippi replay'
