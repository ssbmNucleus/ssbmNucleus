"""Publish gives a zip or DAT added as a local file the website file rows the
site's upload page makes for it (ticket 77). Without a row the site makes no
card, and Nucleus Unlocked's Mods menu and the site's search never list the
costume. The site side is stubbed; synthetic DATs and pictures only."""
import io
import json
import struct
import zipfile

import flask
import pytest
from PIL import Image

import upload.routes.publish as publish_mod

FOLDER = 'posts/2026/11/post_1'


def dat(*symbols):
    """A synthetic DAT whose root nodes are named `symbols`."""
    data_block = b'\0' * 16
    strings, offsets = b'', []
    for s in symbols:
        offsets.append(len(strings))
        strings += s.encode('ascii') + b'\0'
    body = data_block + b''.join(struct.pack('>II', 0, o) for o in offsets) + strings
    return struct.pack('>5I', 0x20 + len(body), len(data_block), 0, len(symbols), 0) + b'\0' * 12 + body


def costume(code, color):
    return dat(f'Ply{code}5K{color}_Share_joint', f'Ply{code}5K{color}_Share_matanim_joint')


def png(width=136, height=188, fmt='PNG'):
    buf = io.BytesIO()
    Image.new('RGB', (width, height), (30, 90, 200)).save(buf, fmt)
    return buf.getvalue()


def make_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, data in files:
            zf.writestr(name, data)
    return buf.getvalue()


STAGE = dat('map_head', 'grGroundParam', 'coll_data')


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(publish_mod, 'load_metadata', lambda: {})
    monkeypatch.setattr(publish_mod, '_discord_session_token', lambda: None)
    app = flask.Flask(__name__)
    app.register_blueprint(publish_mod.publish_bp)
    return app.test_client()


def publish(client, local, *, dry_run=True, items=(), token=None):
    data = {'payload': json.dumps({'title': 'T', 'description': 'D', 'tags': [], 'items': list(items),
                                   'dryRun': dry_run, 'accessToken': token})}
    for i, (name, body) in enumerate(local):
        data[f'manual_{i}'] = (io.BytesIO(body), name)
    data['screenshot_0'] = (io.BytesIO(png(640, 360)), 'cover.png')
    r = client.post('/api/mex/publish', data=data, content_type='multipart/form-data')
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def rows(result):
    """The website fields of the dry-run's rows (the preview pictures aside)."""
    return [{k: v for k, v in row.items() if k not in ('csp_preview', 'stock_preview')}
            for row in result['fileRows']]


def row(filename, character, color, symbol, csp=None, stock=None, file_type='character_dat', preview=None):
    url = lambda path: path and f'/uploads/__FOLDER__/{path}'  # noqa: E731
    return {'filename': filename, 'file_type': file_type, 'character': character, 'color': color,
            'symbol': symbol, 'slippi_safe': None, 'csp_url': url(csp), 'stock_url': url(stock),
            'file_url': None, 'preview_url': preview, 'item_key': None}


def test_a_zip_of_costumes_gets_a_row_per_costume(client):
    pack = make_zip([
        ('PlFxRe.dat', costume('Fox', 'Re')),
        ('PlFxRe_csp.png', png()),
        ('PlFxRe_stc.png', png(24, 24)),
        ('Mario/PlMrBu.dat', costume('Mario', 'Bu')),
        ('Mario/csp_PlMrBu.png', png()),
        ('PlCaNr.dat', dat('PlyCaptain5K_Share_joint')),
        ('readme.txt', b'hi'),
    ])
    result = publish(client, [('Pack.zip', pack)])

    assert rows(result) == [
        row('Pack/PlFxRe.dat', 'Fox', 'Red', 'PlyFox5KRe_Share_joint',
            csp='Pack/PlFxRe_csp.png', stock='Pack/PlFxRe_stc.png'),
        row('Pack/Mario/PlMrBu.dat', 'Mario', 'Blue', 'PlyMario5KBu_Share_joint', csp='Pack/Mario/csp_PlMrBu.png'),
        row('Pack/PlCaNr.dat', 'Captain Falcon', 'Default', 'PlyCaptain5K_Share_joint'),
    ]
    # the dry-run preview shows the portrait and stock icon the post will have
    first = result['fileRows'][0]
    assert first['csp_preview'].startswith('data:image/webp;base64,')
    assert first['stock_preview'].startswith('data:image/webp;base64,')
    assert result['fileRows'][2]['csp_preview'] is None
    # its files are stored under its name, where the rows and the export point
    plan = {p['relPath'] for p in result['plan']}
    assert {'Pack/PlFxRe.dat', 'Pack/Mario/PlMrBu.dat', 'Pack/readme.txt', 'files.zip'} <= plan
    assert 'Pack.zip' not in plan
    assert result['zipStructure'] == {'nested_archives': [{
        'archive_name': 'Pack.zip', 'archive_path': 'Pack.zip', 'prefix': 'Pack',
        'files': ['PlFxRe.dat', 'PlFxRe_csp.png', 'PlFxRe_stc.png', 'Mario/PlMrBu.dat',
                  'Mario/csp_PlMrBu.png', 'PlCaNr.dat', 'readme.txt']}]}


def test_zips_inside_the_zip_are_opened_one_level_deep(client):
    red = make_zip([('PlFxRe.dat', costume('Fox', 'Re')), ('csp.png', png())])
    blue = make_zip([('PlFxBu.dat', costume('Fox', 'Bu')), ('csp.png', png())])
    deepest = make_zip([('PlFxGr.dat', costume('Fox', 'Gr'))])
    deeper = make_zip([('Deepest.zip', deepest), ('PlFxYe.dat', costume('Fox', 'Ye'))])
    skins = make_zip([('Red.zip', red), ('Blue.zip', blue), ('Deeper.zip', deeper)])
    result = publish(client, [('Skins.zip', skins)])

    assert rows(result) == [
        row('Skins/Red/PlFxRe.dat', 'Fox', 'Red', 'PlyFox5KRe_Share_joint', csp='Skins/Red/csp.png'),
        row('Skins/Blue/PlFxBu.dat', 'Fox', 'Blue', 'PlyFox5KBu_Share_joint', csp='Skins/Blue/csp.png'),
        row('Skins/Deeper/PlFxYe.dat', 'Fox', 'Yellow', 'PlyFox5KYe_Share_joint'),
    ]
    assert [(a['archive_path'], a['prefix']) for a in result['zipStructure']['nested_archives']] == [
        ('Skins.zip', 'Skins'), ('Skins/Red.zip', 'Skins/Red'), ('Skins/Blue.zip', 'Skins/Blue'),
        ('Skins/Deeper.zip', 'Skins/Deeper')]
    plan = {p['relPath'] for p in result['plan']}
    assert 'Skins/Deeper/Deepest.zip' in plan and 'Skins/Red.zip' not in plan


def test_an_ice_climbers_pair_gets_a_row_for_popo_and_for_nana(client):
    pair = make_zip([
        ('PlPpWh.dat', dat('PlyPopo5KWh_Share_joint')),
        ('PlNnWh.dat', dat('PlyNana5KWh_Share_joint')),
        ('csp.png', png()),
        ('stc.png', png(24, 24)),
    ])
    result = publish(client, [('Climbers.zip', pair)])
    assert rows(result) == [
        row('Climbers/PlPpWh.dat', 'Ice Climbers', 'White', 'PlyPopo5KWh_Share_joint',
            csp='Climbers/csp.png', stock='Climbers/stc.png'),
        row('Climbers/PlNnWh.dat', 'Ice Climbers (Nana)', 'White', 'PlyNana5KWh_Share_joint'),
    ]


def test_a_stage_gets_a_stage_row_with_the_cover_as_its_preview(client):
    battlefield = make_zip([('GrNBa.dat', STAGE), ('preview.png', png(640, 360))])
    stadium = make_zip([('Minecraft.dat', STAGE)] + [(f'Minecraft/GrPs{i}.dat', STAGE) for i in range(1, 5)])
    result = publish(client, [('Battlefield.zip', battlefield), ('Stadium.zip', stadium)])
    cover = '/uploads/__FOLDER__/screenshot_0.png'
    assert rows(result) == [
        row('Battlefield/GrNBa.dat', None, None, None, file_type='stage_dat', preview=cover),
        # Stadium's transformation forms ride along with the base stage
        row('Stadium/Minecraft.dat', None, None, None, file_type='stage_dat', preview=cover),
    ]
    assert 'Stadium/Minecraft/GrPs1.dat' in {p['relPath'] for p in result['plan']}


def test_a_loose_dat_gets_its_row(client):
    result = publish(client, [('PlFxGr.dat', costume('Fox', 'Gr')), ('PlFxGr_csp.png', png())])
    assert rows(result) == [row('PlFxGr.dat', 'Fox', 'Green', 'PlyFox5KGr_Share_joint', csp='PlFxGr_csp.png')]
    assert result['zipStructure'] is None


def test_a_zip_with_no_costume_or_stage_stays_a_plain_file(client):
    extras = make_zip([
        ('readme.txt', b'notes'),
        ('showcase.png', png(1280, 720)),
        ('PlFx.dat', dat('ftDataFox')),               # a fighter data file, not a costume
        ('EfFxData.dat', dat('effFoxDataTable')),     # an effect bank
    ])
    result = publish(client, [('Extras.zip', extras), ('PlFxGr.dat', costume('Fox', 'Gr'))])
    assert rows(result) == [row('PlFxGr.dat', 'Fox', 'Green', 'PlyFox5KGr_Share_joint')]
    plan = {p['relPath'] for p in result['plan']}
    assert {'Extras.zip', 'PlFxGr.dat'} <= plan and not any(p.startswith('Extras/') for p in plan)
    assert result['zipStructure'] is None


@pytest.fixture
def site(monkeypatch):
    """The website, stubbed: the two RPCs, the presign function and R2."""
    seen = {'uploaded': {}}

    class Response:
        ok, status_code = True, 200

        def __init__(self, body=None):
            self.body = body

        def json(self):
            return self.body

    def rpc(name, token, payload):
        seen[name] = payload
        if name == 'api_create_pending_post':
            return {'post_id': 1, 'folder': FOLDER}
        return {'post_id': 1, 'status': 'pending'}

    def presign(url, headers=None, json=None, timeout=None):
        seen['presign'] = json
        return Response({'urls': {f['name']: f'https://r2.invalid/{f["name"]}' for f in json['files']}})

    def put(url, data=None, headers=None, timeout=None):
        seen['uploaded'][url.removeprefix('https://r2.invalid/')] = data
        return Response()

    monkeypatch.setattr(publish_mod, '_rpc', rpc)
    monkeypatch.setattr(publish_mod.requests, 'post', presign)
    monkeypatch.setattr(publish_mod.requests, 'put', put)
    return seen


@pytest.fixture
def vault(tmp_path, monkeypatch):
    """One vault costume, Fox Red, shown on the Upload page as "Red"."""
    (tmp_path / 'Fox').mkdir()
    (tmp_path / 'Fox' / 'fox-red.zip').write_bytes(make_zip([
        ('PlFxRe.dat', costume('Fox', 'Re')), ('csp.png', png()), ('stc.png', png(24, 24))]))
    monkeypatch.setattr(publish_mod, 'STORAGE_PATH', tmp_path)
    monkeypatch.setattr(publish_mod, 'load_metadata', lambda: {'characters': {'Fox': {'skins': [{
        'id': 'fox-red', 'filename': 'fox-red.zip', 'color': 'Red', 'costume_code': 'PlFxRe',
        'slippi_safe': True}]}}})
    return [{'key': 'costume:Fox:fox-red', 'kind': 'costume', 'name': 'Red', 'character': 'Fox'}]


def test_publishing_sends_the_rows_and_the_files_they_point_at(client, site, vault):
    # A local zip named like the vault costume's archive (Red.zip) beside it.
    local = make_zip([('PlFxBu.dat', costume('Fox', 'Bu')), ('PlFxBu_csp.png', png()),
                      ('art.png', png(640, 480)), ('art.jpg', png(640, 480, 'JPEG'))])
    result = publish(client, [('Red.zip', local)], dry_run=False, items=vault, token='site-jwt')
    assert result['success'] and result['postId'] == 1

    prefix = f'/uploads/{FOLDER}/'
    sent = site['api_finalize_pending_post']['p_files']
    assert sent == [
        {'filename': 'Red/PlFxRe.dat', 'file_type': 'character_dat', 'character': 'Fox', 'color': 'Red',
         'symbol': 'PlyFox5KRe_Share_joint', 'slippi_safe': True, 'csp_url': prefix + 'Fox_Red_csp.png',
         'stock_url': prefix + 'Fox_Red_stock.png', 'file_url': None, 'preview_url': None},
        {'filename': 'Red_2/PlFxBu.dat', 'file_type': 'character_dat', 'character': 'Fox', 'color': 'Blue',
         'symbol': 'PlyFox5KBu_Share_joint', 'slippi_safe': None, 'csp_url': prefix + 'Red_2/PlFxBu_csp.png',
         'stock_url': None, 'file_url': None, 'preview_url': None},
    ]
    # the site's finalize: every card's file is in the manifest
    manifest = {m['filename'] for m in site['api_finalize_pending_post']['p_files_manifest']}
    assert {r['filename'] for r in sent} <= manifest
    # every object the rows point at was uploaded, once
    names = [f['name'] for f in site['presign']['files']]
    assert len(names) == len(set(names))
    for r in sent:
        assert r['filename'] in site['uploaded']
        assert r['csp_url'].removeprefix(prefix) in site['uploaded']
    # files.zip holds the local zip exactly as it was added, beside the vault's
    # (whose portrait copies it has always carried)
    with zipfile.ZipFile(io.BytesIO(site['uploaded']['files.zip'])) as zf:
        assert sorted(zf.namelist()) == ['Fox_Red_csp.png', 'Fox_Red_stock.png', 'Red.zip', 'Red_2.zip',
                                         'screenshot_0.png']
        assert zf.read('Red_2.zip') == local
    assert [a['archive_path'] for a in site['api_create_pending_post']['p_zip_structure']['nested_archives']] == [
        'Red.zip', 'Red_2.zip']
