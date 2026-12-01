from tests.paths import APP
import io
from pathlib import Path
from urllib.parse import urlencode
import zipfile

import pytest
from PIL import Image

from vault.importing.unified import effects
from vault.routes.import_unified import routes, import_bp
import vault.importing.unified.archive as unified_archive
from vault.extras import derive, effect_model, helpers, sideb_model
from core.extra_lookup import get_extra_type
from randall.website.website_protocol import effect_handoff
from vault.extras import models
from vault.importing.unified.protocol import parse_import_link
from vault.importing.unified import website_safety
from shared.vanilla_extract import vanilla_refs
from tests.backend.test_model_extras import _dae, _fighter_dat


def archive(tmp_path, files):
    path = tmp_path / 'effect.zip'
    with zipfile.ZipFile(path, 'w') as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def png():
    output = io.BytesIO()
    Image.new('RGBA', (16, 16), (0, 255, 100, 128)).save(output, 'PNG')
    return output.getvalue()


def test_image_protocol_import_and_duplicate_skip(vault, monkeypatch, tmp_path):
    monkeypatch.setattr(helpers, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(effects, 'STORAGE_PATH', vault.storage)
    path = archive(tmp_path, {'nested/shine.png': png(), 'preview.png': b'not the payload'})
    first, status = unified_archive._import_single_archive(path, 'Falco_Default.zip',
        mod_type='effect', effect_type='Shine Color', custom_title='My shine')
    assert status == 200 and first['imported_count'] == 1
    cfg = get_extra_type('Falco', 'shine')
    mod = vault.read()['characters'][first['character']]['extras']['shine'][0]
    assert mod['name'] == 'My shine' and mod['format'] == 'effect_model'
    assert (vault.storage / first['character'] / mod['image_file']).exists()
    assert effect_model.png_from_mod(vault.storage / first['character'], mod, cfg).startswith(b'\x89PNG')
    second, status = unified_archive._import_single_archive(path, 'Falco_Default.zip',
        mod_type='effect', effect_type='Shine Color', duplicate_action='skip')
    assert status == 200 and second['skipped_count'] == 1
    assert len(vault.read()['characters'][first['character']]['extras']['shine']) == 1


def test_duplicate_uses_selected_dat_and_normalized_type(tmp_path):
    path = archive(tmp_path, {'PlFx.dat': b'fighter', 'EfFxData custom.dat': b'other', 'EfFxData.dat': b'effect'})
    with zipfile.ZipFile(path) as zf:
        character, key, _, member, digest = effects.select_effect_payload(zf, 'Fox_Default.zip', 'Shine Color')
    assert (character, key, member) == ('Fox', 'shine', 'EfFxData.dat')
    assert digest == effects.compute_dat_hash(b'effect')


@pytest.mark.parametrize('character,tag,extra,filename,preserve_dat', [
    ('Peach', 'Toad', 'toad', 'PlPe - Example.dat', True),
    ('Young Link', 'Taunt', 'milk', 'PlCl-Example.dat', True),
    ('Fox', 'Gun Model', 'gun', 'PlFx - Example.dat', False),
])
def test_site_model_category_and_export_import(vault, monkeypatch, tmp_path,
                                               character, tag, extra, filename, preserve_dat):
    monkeypatch.setattr(effects, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(unified_archive, 'STORAGE_PATH', vault.storage)
    config = get_extra_type(character, extra)
    raw = _fighter_dat(config['model_path'])
    reference = tmp_path / config['target_file']
    reference.write_bytes(raw)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda *_: reference)

    def extract(source_dat, model_path, dae_path):
        assert source_dat.read_bytes() == raw
        assert model_path == config['model_path']
        dae_path.write_bytes(_dae())

    monkeypatch.setattr(models, 'extract_model_from_dat', extract)
    file = {'id': 42, 'file_type': 'effects_dat', 'filename': filename, 'character': character}
    post = {'id': 123, 'title': 'Example model', 'tags': ['Effects', character, tag], 'files': [file]}

    def rpc(name, args):
        assert (name, args) == ('api_get_effect_types', {})
        return {'effect_types': [{'tag_name': tag, 'display_name': tag, 'characters': [character]}]}

    assert effect_handoff(post, file, rpc) == {'file': file, 'character': character, 'effect_type': extra}

    # The site's Add to Nucleus link passes the public tag and a fighter name.
    # Its export ZIP contains the publisher's DAT and the optional preview.
    link = 'nucleus://import?' + urlencode({
        'url': 'https://ssbmnucleus.net/api/posts/123/export-nucleus/42',
        'name': f'{character}_Default', 'title': post['title'], 'type': 'effect', 'effect_type': tag,
    })
    handoff = parse_import_link(link)
    preview = png()
    package = archive(tmp_path, {filename: raw, 'preview.png': preview}).read_bytes()
    client = vault.client(routes, 'import_bp')

    def send(**fields):
        return client.post('/api/mex/import/file', data={
            'file': (io.BytesIO(package), handoff['filename']),
            **{key: handoff[key] for key in ('custom_title', 'mod_type', 'effect_type')},
            **fields,
        })

    response = send()
    assert response.status_code == 200, response.get_json()
    receipt = response.get_json()
    assert (receipt['character'], receipt['effect_type']) == (character, extra)
    entry, = vault.read()['characters'][character]['extras'][extra]
    assert entry['name'] == post['title']
    model = vault.path(character, entry['model_file'])
    assert model.is_file()
    assert vault.path(character, entry['screenshot']).read_bytes() == preview
    if preserve_dat:
        assert model.with_suffix('.dat').read_bytes() == raw
    else:
        assert not model.with_suffix('.dat').exists()
    retry = send(duplicate_action='skip')
    assert retry.status_code == 200 and retry.get_json()['skipped_count'] == 1


@pytest.mark.parametrize('files,type_id', [
    ({'one.png': b'a', 'two.png': b'b'}, 'shine'),
    ({'shine.png': b'a'}, 'laser'),
    ({'preview.png': b'a'}, 'shine'),
    ({'PlFx.dat': b'a', 'PlFc.dat': b'b'}, 'shine'),
])
def test_ambiguous_or_unsupported_payload_rejected(tmp_path, files, type_id):
    with zipfile.ZipFile(archive(tmp_path, files)) as zf:
        with pytest.raises(ValueError):
            effects.select_effect_payload(zf, 'Fox_Default.zip', type_id)


def test_wrong_bank_shine_never_creates_vault_entry(vault, monkeypatch, tmp_path):
    monkeypatch.setattr(effects, 'STORAGE_PATH', vault.storage)
    result = effects._import_effect_mod(archive(tmp_path, {'EfFxData.dat': b'bad DAT'}),
                                        'Fox_Default.zip', 'shine')
    assert not result['success']
    assert not list(vault.storage.rglob('*.dat'))


def test_local_gradient_dat_import_uses_shared_pipeline(vault, monkeypatch):
    from vault.routes.extras import extras_bp
    from flask import Flask
    source = APP / 'storage/test-base/files/EfFxData.dat'
    if not source.exists():
        source = vanilla_refs.ensure_vanilla_ref('EfFxData.dat')
        if source is None:
            pytest.skip('vanilla effect fixture unavailable')
        source = Path(source)
    monkeypatch.setattr(effects, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(helpers, 'STORAGE_PATH', vault.storage)
    app = Flask(__name__)
    app.register_blueprint(extras_bp)
    response = app.test_client().post('/api/mex/storage/extras/import', data={
        'file': (io.BytesIO(source.read_bytes()), 'EfFxData.dat'),
        'character': 'Fox', 'extraType': 'shine', 'name': 'Gradient',
    })
    assert response.status_code == 200, response.get_json()
    assert 'primary' in response.get_json()['mod']['modifications']


def test_exact_fighter_dat_beats_costume_and_duplicate_exact_names_ask(tmp_path):
    path = archive(tmp_path, {'PlClNr.dat': b'costume', 'export/plcl.dat': b'fighter'})
    with zipfile.ZipFile(path) as zf:
        _, _, _, chosen, digest = effects.select_effect_payload(zf, 'Young Link_Default.zip', 'Taunt')
    assert chosen == 'export/plcl.dat'
    assert digest == effects.compute_dat_hash(b'fighter')
    with zipfile.ZipFile(path, 'a') as zf:
        zf.writestr('another/PlCl.dat', b'another fighter')
    with zipfile.ZipFile(path) as zf:
        with pytest.raises(ValueError, match='import that file by itself'):
            effects.select_effect_payload(zf, 'Young Link_Default.zip', 'Taunt')


@pytest.mark.parametrize('case', ['size', 'expansion', 'unsafe-name', 'valid', 'raw', '7z'])
def test_desktop_website_import_checks_bytes_before_releasing_them(vault, monkeypatch, tmp_path, case):
    raw = b'x' * 500
    if case == 'raw':
        wire = raw
    elif case == '7z':
        py7zr = pytest.importorskip('py7zr')
        buffer = io.BytesIO()
        with py7zr.SevenZipFile(buffer, 'w') as seven:
            seven.writestr(raw, 'PlCl.dat')
        wire = buffer.getvalue()
    else:
        path = archive(tmp_path, {'../PlCl.dat' if case == 'unsafe-name' else 'PlCl.dat': raw})
        wire = path.read_bytes()

    class Response:
        status_code = 200
        headers = {'Content-Length': str(website_safety.MAX_DOWNLOAD + 1 if case == 'size' else len(wire))}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def iter_content(self, _):
            if case == 'size':
                pytest.fail('An oversized response must be refused before buffering bytes')
            yield wire

    def get(url, *, stream, timeout, allow_redirects, headers):
        assert url == 'https://ssbmnucleus.net/api/posts/12/export-nucleus/34'
        assert stream and not allow_redirects
        return Response()

    monkeypatch.setattr(website_safety.requests, 'get', get)
    if case == 'expansion':
        monkeypatch.setattr(website_safety, 'MAX_EXPANDED', 100)
    client = vault.client(routes, 'import_bp')
    response = client.get('/api/mex/import/website-archive', query_string={
        'url': 'https://ssbmnucleus.net/api/posts/12/export-nucleus/34', 'type': 'effect', 'filename': 'PlCl.zip',
    })
    try:
        if case == 'valid':
            assert response.status_code == 200 and response.data == wire
        elif case in ('raw', '7z'):
            assert response.status_code == 200, response.get_json()
            with zipfile.ZipFile(io.BytesIO(response.data)) as converted:
                assert converted.namelist() == ['PlCl.dat']
                assert converted.read('PlCl.dat') == raw
        else:
            error = {'size': '256 MB', 'expansion': 'safety limit', 'unsafe-name': 'destination'}[case]
            assert response.status_code == 400 and error in response.get_json()['error']
    finally:
        response.close()


def test_explicit_effect_upload_preflights_before_reading_members(vault, monkeypatch, tmp_path):
    path = archive(tmp_path, {'PlCl.dat': b'x' * 500, 'preview.png': b'x' * 500})
    monkeypatch.setattr(website_safety, 'MAX_EXPANDED', 600)
    client = vault.client(routes, 'import_bp')
    response = client.post('/api/mex/import/file', data={
        'file': (io.BytesIO(path.read_bytes()), 'Young Link_Default.zip'),
        'mod_type': 'effect', 'effect_type': 'Taunt',
    })
    assert response.status_code == 400 and 'safety limit' in response.get_json()['error']


def test_untagged_young_link_offers_the_trail_and_model_separately(vault, monkeypatch, tmp_path):
    config = get_extra_type('Young Link', 'milk')
    reference = tmp_path / 'PlCl.dat'
    reference.write_bytes(_fighter_dat(config['model_path'], sword=('00FFFF', 'FFFFFF')))
    donor = _fighter_dat(config['model_path'], marker=b'bottle', sword=('FF2080', '2080FF'))
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda *_: reference)
    monkeypatch.setattr(effects, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(models, 'extract_model_from_dat', lambda _dat, _path, dae: dae.write_bytes(_dae()))
    client = vault.client(routes, 'import_bp')

    def send(**hints):
        return client.post('/api/mex/import/file', data={'file': (io.BytesIO(donor), 'PlCl.dat'), **hints})

    prompt = send().get_json()
    assert prompt['type'] == 'choice_dialog' and 'could not tell whether' in prompt['question']
    assert 'no vanilla ISO' not in prompt['question']
    choices = {option['label']: option['hints'] for option in prompt['options']}
    assert set(choices) == {'Sword Trail (Young Link)', 'Taunt (Young Link)'}
    for label, kind in [('Sword Trail (Young Link)', 'sword'), ('Taunt (Young Link)', 'milk')]:
        result = send(**choices[label])
        assert result.status_code == 200, result.get_json()
        assert result.get_json()['effect_type'] == kind


@pytest.mark.parametrize('character', ['Fox', 'Falco'])
def test_untagged_blaster_file_offers_both_colors_without_the_gun(vault, monkeypatch, tmp_path, character):
    config = get_extra_type(character, 'gun')
    filename = config['target_file']
    reference = tmp_path / filename
    reference.write_bytes(_fighter_dat(config['model_path']))
    donor = _fighter_dat(config['model_path'], marker=b'changed colors')
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda *_: reference)
    monkeypatch.setattr(effects, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(sideb_model, 'read_model', lambda _data: None)
    monkeypatch.setattr(models, 'extract_model_from_dat', lambda *_: pytest.fail('gun was not selected'))

    def read_colors(path, kind, _config):
        layer = {'laser': 'wide', 'sideb': 'primary'}[kind]
        color = 'FF00' if b'changed colors' in Path(path).read_bytes() else '00FF'
        return {layer: {'color': color}}

    monkeypatch.setattr(derive, 'derive_modifications_from_dat', read_colors)
    monkeypatch.setattr(effects, 'derive_modifications_from_dat', read_colors)
    client = vault.client(routes, 'import_bp')

    def send(**hints):
        return client.post('/api/mex/import/file', data={'file': (io.BytesIO(donor), filename), **hints})

    prompt = send().get_json()
    assert prompt['type'] == 'choice_dialog', prompt
    choices = {option['label']: option for option in prompt['options']}
    colors = choices['Laser Color and Side-B Color']
    assert set(choices) == {f'Laser Color ({character})', f'Side-B Color ({character})',
                            f'Gun Model ({character})', colors['label']}
    assert prompt['default'] == colors['key']

    # Own the second color first. The group can ask how to handle that copy
    # before saving the first color, and skipping it still saves the other one.
    single = send(**choices[f'Side-B Color ({character})']['hints']).get_json()
    assert single['effect_type'] == 'sideb'
    assert send(**colors['hints']).get_json()['type'] == 'duplicate_dialog'
    assert set(vault.read()['characters'][character]['extras']) == {'sideb'}
    result = send(**colors['hints'], duplicate_action='skip').get_json()
    assert result['success'] and result['skipped_count'] == 1
    assert set(vault.read()['characters'][character]['extras']) == {'laser', 'sideb'}
    result = send(**colors['hints'], duplicate_action='import_anyway').get_json()
    assert {entry['effect_type'] for entry in result['effects']} == {'laser', 'sideb'}
