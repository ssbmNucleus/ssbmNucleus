"""Synthetic HSD archives exercising the same importer and project writer as the UI."""
import io
import struct
import zipfile

import pytest
from flask import Flask

from shared.vanilla_extract import vanilla_refs
from vault.extras import effect_slots as slots, helpers
from vault.importing.unified import effects
from vault.routes.extras import extras_bp
from vault.routes.import_unified import import_bp


def archive(data, pointers, symbol):
    table = b''.join(struct.pack('>I', field) for field in sorted(pointers))
    payload = data + table + bytes(8) + symbol.encode() + bytes(1)
    return struct.pack('>5I12x', len(payload) + 32, len(data), len(pointers), 1, 0) + payload


def effect(index=3, scale=1, *, loose=False, particles=None, cycle=False):
    data = bytearray(20 + 64 if loose else 128 + 6 * 64)
    pointers = []
    for i in ([index] if loose else range(6)):
        base = 0 if loose else 8 + i * 20
        joint = 20 if loose else 128 + i * 64
        struct.pack_into('>fI', data, base, scale if i == index else 1, joint)
        pointers.append(base + 4)
        if cycle and i == index:
            struct.pack_into('>I', data, joint + 8, joint)
            pointers.append(joint + 8)
    if particles is not None:
        pointers.append(0)
        struct.pack_into('>I', data, 0, len(data))
        data.extend(struct.pack('>5I', 0, 0, 1, 16, particles))
    return archive(data, pointers, f'Models_{index}_(SBM_EffectModel[])' if loose else 'effFoxDataTable')


def fighter(script, color):
    data = bytearray(256)
    for field, target in [(72, 88), (92, 100), (116, 128), (128, 160)]:
        struct.pack_into('>I', data, field, target)
    struct.pack_into('>I', data, 4, script)
    struct.pack_into('>I', data, 180, color)
    return archive(data, [72, 92, 116, 128], 'ftDataPeach')


@pytest.fixture
def reference(monkeypatch, tmp_path):
    path = tmp_path / 'original.dat'
    path.write_bytes(effect())
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda name: path)
    return path


@pytest.fixture
def client(reference, vault, monkeypatch, tmp_path):
    project = tmp_path / 'project'
    project.mkdir()
    (project / slots.FOX).write_bytes(reference.read_bytes())
    monkeypatch.setattr(helpers, 'get_project_files_dir', lambda: project)
    for module in (helpers, effects):
        monkeypatch.setattr(module, 'STORAGE_PATH', vault.storage)
    app = Flask(__name__)
    app.register_blueprint(import_bp)
    app.register_blueprint(extras_bp)
    return app.test_client()


def upload(client, raw, name='renamed.dat', **fields):
    return client.post('/api/mex/import/file', data={'file': (io.BytesIO(raw), name), **fields}).get_json()


def test_variants_and_independent_moves_round_trip(client, tmp_path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('Blue/EfFxData.dat', effect(3, 2))
        z.writestr('Green/EfFxData.dat', effect(3, 3))
        z.writestr('Other/flash.dat', effect(5, 4))
    result = upload(client, stream.getvalue(), 'Pack.zip')
    assert result['success'] and result['imported_count'] == 3, result
    assert upload(client, stream.getvalue(), 'Pack.zip')['type'] == 'duplicate_dialog'
    listed = client.get('/api/mex/storage/extras/list/Falco').get_json()['extras']
    assert len(listed['upb']) == 2
    blue, = [m for m in listed['upb'] if 'Blue' in m['name']]
    flash, = listed['laser_ring']
    path = tmp_path / 'project' / slots.FOX

    def change(action, key, mod):
        response = client.post('/api/mex/storage/extras/' + action, json={
            'character': 'Falco', 'extraType': key, 'modId': mod['id']})
        assert response.get_json()['success'], response.get_json()

    change('install', 'upb', blue)
    once = path.read_bytes()
    change('install', 'upb', blue)
    assert path.read_bytes() == once
    current = client.get('/api/mex/storage/extras/current/Falco/upb').get_json()
    assert current['status'] == 'custom'
    assert current['effectModel']['sha256'] == blue['modifications']['effect_slots']['sha256']
    change('install', 'laser_ring', flash)
    bank = slots.Bank(path.read_bytes())
    assert [bank.f32(bank.entry(i)) for i in [3, 5]] == [2, 4]
    change('restore-vanilla', 'upb', blue)
    bank = slots.Bank(path.read_bytes())
    assert [bank.f32(bank.entry(i)) for i in [3, 5]] == [1, 4]
    change('restore-vanilla', 'laser_ring', flash)
    assert path.read_bytes() == effect()


def test_standalone_model_asks_which_bank_and_rejects_stock(client):
    raw = effect(3, 5, loose=True)
    prompt = upload(client, raw)
    assert prompt['type'] == 'choice_dialog'
    assert 'Fox / Falco' in prompt['options'][0]['label']
    assert upload(client, raw, **prompt['options'][0]['hints'])['effects'][0]['effect_type'] == 'upb'
    assert 'nothing to import' in upload(client, effect(3, loose=True))['error'].lower()


def test_no_change_and_broken_links_are_not_color_mods(client):
    assert 'identical' in upload(client, effect())['error']
    assert 'joint' in upload(client, effect(cycle=True))['error']
    assert not upload(client, effect(3, 2), 'Peach_Default.zip.dat',
                      mod_type='effect', character='Peach', effect_type='turnip')['success']


def test_only_fighter_visual_is_imported(reference):
    original = fighter(123, 1)
    reference.write_bytes(original)
    cfg = {'target_file': 'PlPe.dat', 'id': 'turnip'}
    assert not slots.changed_slots(fighter(456, 1), 'PlPe.dat')[1]
    result = slots.update(original, cfg, fighter(456, 7))
    bank = slots.Bank(result)
    assert bank.u32(4) == 123
    assert bank.u32(bank.u32(bank.u32(bank.entry(1))) + 20) == 7
    assert slots.update(result, cfg) == original


def test_resource_is_reversible_and_layout_checked(reference):
    original = effect(particles=1)
    reference.write_bytes(original)
    cfg = {'target_file': slots.FOX, 'id': 'particles'}
    raw = archive(struct.pack('>I', 9), [], 'Particles_0_(HSD_Particle[])')
    result = slots.update(original, cfg, raw)
    bank = slots.Bank(result)
    assert bank.u32(bank.u32(0) + 16) == 9
    assert slots.update(result, cfg) == original
    with pytest.raises(ValueError, match='size'):
        slots.update(original, cfg, archive(bytes(8), [], 'Particles_0_(HSD_Particle[])'))


def test_loose_models_in_a_zip_confirm_once_and_keep_their_own_payloads(client):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('flame.dat', effect(3, 2, loose=True))
        z.writestr('flash.dat', effect(5, 3, loose=True))
    prompt = upload(client, stream.getvalue(), 'Loose.zip')
    assert prompt['type'] == 'choice_dialog' and len(prompt['options']) == 1
    result = upload(client, stream.getvalue(), 'Loose.zip', **prompt['options'][0]['hints'])
    assert {item['effect_type'] for item in result['effects']} == {'upb', 'laser_ring'}


def test_tampered_source_fails_before_any_project_write(client, vault, tmp_path):
    result = upload(client, effect(3, 2), 'Falco_Default.zip.dat', mod_type='effect', effect_type='Up-B')
    assert result['success']
    mod = vault.read()['characters']['Fox']['extras']['upb'][0]
    path = tmp_path / 'project' / slots.FOX
    (vault.storage / 'Fox' / mod['model_file']).write_bytes(effect(3, 7))
    response = client.post('/api/mex/storage/extras/install', json={
        'character': 'Fox', 'extraType': 'upb', 'modId': mod['id']})
    assert response.status_code == 409 and 'changed' in response.get_json()['error']
    assert path.read_bytes() == effect()


def test_model_and_generator_keep_their_own_restore_boundaries(reference):
    original = effect(particles=1)
    reference.write_bytes(original)
    raw = effect(3, 2, particles=3)
    fire = {'target_file': slots.FOX, 'id': 'upb'}
    particles = {'target_file': slots.FOX, 'id': 'particles'}
    result = slots.update(slots.update(original, particles, raw), fire, raw)
    result = slots.update(result, particles)
    bank = slots.Bank(result)
    assert bank.u32(bank.u32(0) + 16) == 1
    assert bank.f32(bank.entry(3)) == 2
    assert slots.update(result, fire) == original


def test_missing_particle_bank_and_non_finite_transform_are_rejected(reference):
    reference.write_bytes(effect(particles=1))
    with pytest.raises(ValueError, match='incomplete effect resource'):
        slots.changed_slots(effect(3, 2), slots.FOX)
    raw = bytearray(effect(3, 2))
    struct.pack_into('>f', raw, 32 + 128 + 3 * 64 + 20, float('nan'))
    with pytest.raises(ValueError, match='transform'):
        slots.changed_slots(raw, slots.FOX)


def test_chain_segments_follow_the_installed_joint_and_restore(reference):
    def chain(color):
        data = bytearray(640)
        links = {72: 96, 96: 128, 100: 160, 104: 192, 108: 240,
                 144: 272, 176: 288, 244: 304, 256: 448,
                 272: 464, 288: 464, 448: 544,
                 216: 544, 220: 544, 224: 544, 404: 544, 408: 544}
        for field, dest in links.items():
            struct.pack_into('>I', data, field, dest)
        struct.pack_into('>I', data, 544 + 20, color)
        return archive(data, links, 'ftDataSeak')

    original = chain(1)
    reference.write_bytes(original)
    cfg = {'target_file': 'PlSk.dat', 'id': 'needles_chain'}
    result = slots.update(original, cfg, chain(7))
    bank = slots.Bank(result)
    joint = bank.u32(bank.u32(bank.entry(3)))
    assert bank.u32(joint + 20) == 7
    assert all(bank.u32(field) == joint for field in (216, 220, 224, 404, 408))
    assert slots.update(result, cfg) == original
