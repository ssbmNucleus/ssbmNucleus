"""Synthetic fighter banks for the per-costume sound editor."""
import io
import json
import struct
import wave
import zipfile

import pytest

from projects.install import mod_sources, unlocked_project
from vault.costume_export import write_costume_export
from vault.importing import skin_sounds
from vault.importing.unified import characters
from vault.routes import character_sounds, vault_backup

URL = '/api/mex/storage/costumes/sound-pack?character=Ness&skinId=one'


def bank(base=893, rate=16000, channels=1, size=32):
    channel = struct.pack('>HHIII', 0, 0, 2, 63, 2) + bytes(48)
    table = struct.pack('>II', channels, rate) + channel * channels
    data = struct.pack('>4I', len(table), size, 1, base) + table
    return data + bytes(-len(data) % 32) + bytes([0, 0x1f]) + bytes(30)


def package(**files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()


@pytest.fixture
def editor(vault, monkeypatch):
    monkeypatch.setattr(skin_sounds, 'known_vanilla_iso', lambda: None)
    monkeypatch.setattr(skin_sounds, 'sounds_dir', lambda c: vault.path(c, 'sounds'))
    vault.touch('Ness', 'sounds', 'original.ssm', data=bank())
    vault.write({'characters': {'Ness': {'skins': [{'id': 'one', 'filename': 'skin.zip'}]}}})
    vault.touch('Ness', 'skin.zip', data=package(**{'PlNsNrMod.dat': b'model', 'csp.png': b'art'}))
    return vault.client(character_sounds, 'character_sounds_bp')


def upload(client, data, name='deep.ssm'):
    return client.post(URL, data={'file': (io.BytesIO(data), name)})


def test_replace_compare_and_remove(editor, vault):
    assert editor.get(URL).json['pack'] is None
    assert upload(editor, bank()).json['pack']['name'] == 'deep.ssm'
    deep = bank(rate=12000)
    payload = package(**{'sub/renamed.ssm': deep, 'scripts.sem': b'ignored'})
    assert upload(editor, payload, 'mod.zip').status_code == 200
    assert editor.get(URL).json['pack']['name'] == 'renamed.ssm'
    for source, rate in [('pack', 12000), ('vanilla', 16000)]:
        data = editor.get(URL + '&clip=0&source=' + source)
        assert data.mimetype == 'audio/wav'
        with wave.open(io.BytesIO(data.data)) as wav:
            assert wav.getframerate() == rate
            assert wav.readframes(2) == struct.pack('<hh', 1, -1)
    assert editor.get(URL + '&clip=1').status_code == 400
    assert editor.delete(URL).json['pack'] is None
    with zipfile.ZipFile(vault.path('Ness', 'skin.zip')) as archive:
        assert archive.namelist() == ['PlNsNrMod.dat', 'csp.png']
        assert archive.read('PlNsNrMod.dat') == b'model'


@pytest.mark.parametrize('data,name,reason', [
    (bank(base=516), 'ness.ssm', 'match Ness'),
    (bank(channels=2), 'stereo.ssm', 'channels'),
    (bank(size=655361), 'huge.ssm', '640 KiB'),
    (bank(rate=50000), 'broken.ssm', 'Unreadable'),
    (b'bad', 'broken.zip', 'Could not read'),
    (b'bad', 'broken.ssm', 'Unreadable'),
    (package(**{'first.ssm': bank(), 'second.ssm': bank()}), 'two.zip', 'exactly one'),
], ids=['wrong-bank', 'stereo', 'too-large', 'bad-rate', 'invalid-zip', 'invalid-ssm', 'multiple-banks'])
def test_refusal_keeps_existing_pack(editor, vault, data, name, reason):
    assert upload(editor, bank()).status_code == 200
    path = vault.path('Ness', 'skin.zip')
    before = path.read_bytes()
    response = upload(editor, data, name)
    assert response.status_code == 400 and reason in response.json['error']
    assert path.read_bytes() == before


def test_skin_zip_reimport_and_backup(editor, vault, monkeypatch):
    deep = bank(rate=12000)
    vault.touch('Ness', 'sounds', 'packs', 'low', 'pack.json', data=b'{"name":"Low"}')
    vault.touch('Ness', 'sounds', 'packs', 'low', 'bank.ssm', data=deep)
    assert editor.post(URL, data={'pack': 'low'}).json['pack']['name'] == 'Low'
    backup = vault.client(vault_backup, 'vault_backup_bp').post('/api/mex/storage/backup', json={})
    with zipfile.ZipFile(backup.json['path']) as outer:
        with zipfile.ZipFile(io.BytesIO(outer.read('Ness/skin.zip'))) as saved:
            assert saved.read('voice.ssm') == deep
    out = vault.project_root / 'shared.zip'
    write_costume_export(out, vault.path('Ness', 'skin.zip'), [], strict=True)
    monkeypatch.setattr(characters, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(characters, 'validate_for_slippi', lambda *a, **kw: {'slippi_safe': True})
    monkeypatch.setattr(characters, '_maybe_diet_fix', lambda data, *a, **kw: (data, False))
    monkeypatch.setattr(characters, 'build_csp_and_stock', lambda *a, **kw: dict(
        csp=None, csp_source='missing', stock=None, stock_source='missing'))
    info = dict(character='Ness', costume_code='PlNsNr', color='Default', dat_file='PlNsNrMod.dat',
                csp_file=None, stock_file=None)
    result = characters.import_character_costume(str(out), info, out.name)
    assert result['success'], result
    with zipfile.ZipFile(vault.path('Ness', result['skin_id'] + '.zip')) as skin:
        assert skin.read('voice.ssm') == deep


def test_project_tracks_model_through_reorder_and_excludes_iso(editor, vault, tmp_path):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    files = tmp_path / 'files'
    files.mkdir()
    fighter = tmp_path / 'data/fighters/011.json'
    fighter.parent.mkdir(parents=True)
    rows = [{'file': {'fileName': f'custom{i}.dat'}, 'name': str(i)} for i in range(2)]
    for row in rows:
        (files / mod_sources.costume_path(row)).write_bytes(b'model')
    fighter.write_text(json.dumps(dict(name='Ness', costumes=rows)))
    deep = bank(rate=12000)
    assert upload(editor, deep).status_code == 200
    source = vault.path('Ness', 'skin.zip')
    saved = mod_sources.costume_voices({'Ness': [source]})
    mod_sources.install_skin_voices(project, saved)
    assert editor.delete(URL).status_code == 200
    fighter.write_text(json.dumps(dict(name='Ness', costumes=rows[::-1])))

    def voices():
        class Disc:
            def unchanged(self, path):
                return False
        inventory = unlocked_project.Inventory(project, Disc())
        mods = unlocked_project._costume_mods(project, files, Disc(), inventory, [], {})
        return {m.name: m.voice.read_bytes() for m in mods if m.voice}

    assert voices() == {'1': deep}
    assert sorted(f.name for f in files.iterdir()) == ['custom0.dat', 'custom1.dat']
    mod_sources.install_skin_voices(project, mod_sources.costume_voices({'Ness': [source]}), index=0)
    assert voices() == {}
    mod_sources.install_skin_voices(project, saved, index=0)
    assert voices() == {'1': deep}
    mod_sources.reset_skin_voices(project, ['Ness'])
    assert voices() == {}


def test_named_clip_and_numbered_fallback(editor, vault):
    assert upload(editor, bank()).json['pack']['clips'][0]['name'] == 'Sound 1'
    vault.touch('Ness', 'sounds', 'names.json', data=b'["v_test_yarare"]')
    clip = editor.get(URL).json['pack']['clips'][0]
    assert (clip['name'], clip['id'], clip['group'], clip['sample']) == ('Hurt', 'v_test_yarare', 'Voices', 893)


@pytest.mark.parametrize('motion,expected', [
    ('SpecialNStart', 'Neutral B'), ('SpecialAirS', 'Side B'), ('SpecialHi', 'Up B'),
    ('SpecialLwLoop', 'Down B'), ('AppealL', 'Taunt'), ('JumpF', 'Jump'),
])
def test_animation_sound_script_resolves_to_sample(editor, vault, tmp_path, monkeypatch, motion, expected):
    from vault.echo.datroot import build
    from vault.importing import sound_labels

    # One action points to sound script 10000. Its play command names sample 893.
    dat = bytearray(80)
    struct.pack_into('>I', dat, 12, 32)
    struct.pack_into('>4I', dat, 32, 72, 0, 0, 56)
    struct.pack_into('>4I', dat, 56, 17 << 26, 10000, 0, 0)
    dat[72:] = f'PlyTest5K_Share_ACTION_{motion}_figatree\0'.encode()
    fighter = build(bytes(dat), [12, 32, 44], [(0, 'ftDataTest')], [])
    sem = struct.pack('>9I', 0, 0, 2, 0, 0, 1, 32, 36, (1 << 24) | 893)
    disc = tmp_path / 'disc'
    disc.write_bytes(fighter + sem)
    files = [dict(name='PlNs.dat', offset=0, size=len(fighter)),
             dict(name='audio/us/smash2.sem', offset=len(fighter), size=len(sem))]
    monkeypatch.setattr(skin_sounds, 'known_vanilla_iso', lambda: disc)
    monkeypatch.setattr(sound_labels, 'list_files_in_iso', lambda *a, **kw: files)
    monkeypatch.setattr(skin_sounds, 'originals', lambda c: [('English', bank())])
    vault.touch('Ness', 'sounds', 'names.json', data=b'["se_test_demo1"]')
    clip = upload(editor, bank()).json['pack']['clips'][0]
    assert (clip['name'], clip['group'], clip['scripts']) == (expected, 'Effects', [10000])


def test_vault_tail_padding_does_not_repair_unreadable_uploads(editor, vault):
    short = bank()[:-8]
    vault.touch('Ness', 'sounds', 'packs', 'short', 'pack.json', data=b'{}')
    path = vault.path('Ness', 'sounds', 'packs', 'short', 'bank.ssm')
    path.write_bytes(short)
    assert editor.post(URL, data={'pack': 'short'}).status_code == 200
    assert path.read_bytes() == short
    assert upload(editor, short).status_code == 400
    corrupt = bytearray(bank())
    corrupt[-32] = 0xf0
    assert upload(editor, corrupt).status_code == 400
    assert editor.get(URL + '&clip=0&source=pack').mimetype == 'audio/wav'


def test_partial_batch_matches_only_successful_model_and_color(editor, vault, tmp_path):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    model = tmp_path / 'files/shared.dat'
    model.parent.mkdir()
    model.write_bytes(b'model')
    fighter = tmp_path / 'data/fighters/011.json'
    fighter.parent.mkdir(parents=True)
    rows = [{'file': {'fileName': 'shared.dat', 'visibilityIndex': i}, 'name': str(i)} for i in range(2)]
    fighter.write_text(json.dumps(dict(name='Ness', costumes=rows)))
    assert upload(editor, bank()).status_code == 200
    failed = tmp_path / 'failed.zip'
    failed.write_bytes(package(**{'PlNsYeMod.dat': b'failed'}))
    sources = mod_sources.costume_voices({'Ness': [failed, vault.path('Ness', 'skin.zip')]})
    mod_sources.install_skin_voices(project, sources, counts={'Ness': {'imported': 1, 'totalCostumes': 2}})

    class Disc:
        def unchanged(self, path):
            return False
    mods = unlocked_project._costume_mods(project, tmp_path / 'files', Disc(),
                                          unlocked_project.Inventory(project, Disc()), [], {})
    assert [(mod.name, mod.voice.read_bytes()) for mod in mods if mod.voice] == [('1', bank())]


@pytest.mark.parametrize('damaged, reason', [(False, 'match Ness'), (True, 'damaged audio')])
def test_wrong_bank_in_shared_skin_returns_refusal_before_publishing(editor, vault, monkeypatch, damaged, reason):
    from vault.importing.unified import archive
    from vault.routes.import_unified import import_bp
    from flask import Flask

    monkeypatch.setattr(characters, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(archive, 'validate_for_slippi', lambda *a, **kw: {'slippi_safe': True})
    monkeypatch.setattr(archive, 'detect_character_from_zip', lambda path: [
        dict(character='Ness', costume_code='PlNsNr', color='Default', dat_file='PlNsNr.dat')])
    data = package(**{'PlNsNr.dat': b'model', 'voice.ssm': bank(base=516)})
    if damaged:
        # The costume is intact, but the audio has an invalid DEFLATE block.
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as shared:
            shared.writestr('PlNsNr.dat', b'model')
            shared.writestr('voice.ssm', bank(), compress_type=zipfile.ZIP_DEFLATED)
        data = output.getvalue()
        start = data.index(b'voice.ssm') + len(b'voice.ssm')
        data = data[:start] + b'\xff' + data[start + 1:]
    app = Flask(__name__)
    app.register_blueprint(import_bp)
    result = app.test_client().post('/api/mex/import/file', data={
        'file': (io.BytesIO(data), 'shared.zip'), 'duplicate_action': 'import_anyway'})
    assert result.status_code == 400 and reason in result.json['error']
    assert not result.json['success']
    assert [row['id'] for row in vault.read()['characters']['Ness']['skins']] == ['one']
