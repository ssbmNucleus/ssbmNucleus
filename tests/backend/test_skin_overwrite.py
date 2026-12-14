"""Paint edits through the real Vault endpoints with tiny synthetic HSD archives."""
import hashlib
import io
import struct
import zipfile

import pytest

from core import metadata
from shared.routes import viewer
from shared.rendering import costume_assets
from vault import creator_backup, skin_editor
from vault.routes import storage_costumes

URL = '/api/mex/storage/costumes/textures'


def costume(value, fighter='Fox'):
    symbol = f'Ply{fighter}5K_Share_joint'.encode() + b'\0'
    return struct.pack('>5I12x', 104 + len(symbol), 64, 0, 1, 0) + bytes([value]) * 64 + bytes(8) + symbol


def add(vault, character='Fox', key='night', code='PlFxNr', fighter='Fox', **extra):
    path = vault.path(character, key + '.zip')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(f'files/{code}Mod.usd', costume(1, fighter))
        z.writestr('csp.png', b'portrait')
        z.writestr('voice.ssm', b'own voice')
        z.writestr('extras/notes.txt', b'my attachment')
    vault.touch(character, key + '_csp.png', data=b'portrait')
    return dict(id=key, filename=key + '.zip', color='Midnight', costume_code=code,
                has_csp=True, has_stock=False, slippi_safe=False, **extra)


@pytest.fixture
def painted(dual_backend, monkeypatch):
    vault = dual_backend
    row = add(vault, active_csp_id='fav', alternate_csps=[dict(id='fav', filename='alternate.png')])
    vault.touch('Fox', 'alternate.png', data=b'favorite')
    vault.write(dict(characters={'Fox': dict(skins=[dict(id='first'), row, dict(id='last')])}))
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', lambda char, code, data, **kwargs:
                        dict(csp=b'photo' + data[32:33], stock=b'stock', csp_source='generated', stock_source='generated'))
    return vault, vault.client(storage_costumes, 'storage_costumes_bp')


def post(client, revision, data=None, character='Fox', partner=None):
    form = dict(character=character, skinId='night', revision=revision, mode='undo' if data is None else 'overwrite')
    if data is not None:
        form['dat'] = (io.BytesIO(data), 'paint.dat')
    if partner:
        form['partner'] = (io.BytesIO(partner), 'partner.dat')
    return client.post(URL, data=form)


def files(vault, character='Fox'):
    return {p.name: p.read_bytes() for p in (vault.storage / character).iterdir() if p.is_file()}


def test_reopen_and_undo_preserves_order_attachments_and_previous_missing_stock(painted, monkeypatch):
    vault, client = painted
    for name in ('find_scene_file', 'find_aj_file', 'find_fighter_data_file'):
        monkeypatch.setattr(viewer, name, lambda _: None)
    monkeypatch.setattr(viewer, '_new_viewer_folder', lambda _: vault.project_root / 'preview')
    view = vault.client(viewer, 'viewer_bp')

    def open_editor():
        result = view.post('/api/mex/viewer/paths-vault', json=dict(character='Fox', costumeId='night', paintEdit=True))
        return result.json['skinEdit']

    before, catalog = files(vault), vault.read()
    original = open_editor()
    assert not original['can_undo']
    saved = post(client, original['revision'], costume(2))
    assert saved.status_code == 200, saved.json
    reopened = open_editor()
    assert reopened['revision'] == saved.json['revision'] and reopened['can_undo']
    rows = vault.read()['characters']['Fox']['skins']
    assert [row['id'] for row in rows] == ['first', 'night', 'last']
    assert rows[1]['color'] == 'Midnight' and rows[1]['active_csp_id'] == 'fav'
    assert rows[1]['dat_hash'] == hashlib.md5(costume(2)).hexdigest()
    assert rows[1]['slippi_tested'] and rows[1]['has_stock']
    changed = files(vault)
    assert changed['alternate.png'] == b'favorite'
    with zipfile.ZipFile(io.BytesIO(changed['night.zip'])) as z:
        assert z.read('files/PlFxNrMod.usd') == costume(2)
        assert z.read('voice.ssm') == b'own voice' and z.read('extras/notes.txt') == b'my attachment'
        assert z.read('csp.png') == changed['night_csp.png'] == b'photo\x02'
        assert z.read('stc.png') == changed['night_stc.png'] == b'stock'
    assert post(client, original['revision'], costume(3)).status_code == 400
    assert post(client, reopened['revision']).status_code == 200
    assert files(vault) == before and vault.read() == catalog
    assert open_editor() == original
    assert post(client, original['revision']).status_code == 400


@pytest.mark.parametrize('failure', ['zip', 'catalog', 'invalid', 'wrong_model'])
def test_failure_keeps_original_and_undo(painted, monkeypatch, failure):
    vault, client = painted
    original = files(vault)
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    revision = post(client, revision, costume(2)).json['revision']
    before, catalog = files(vault), vault.read()
    replace = creator_backup.file_retry.replace

    def locked(src, dest):
        if dest == vault.path('Fox', 'night.zip'):
            raise PermissionError('locked')
        replace(src, dest)

    with monkeypatch.context() as patch:
        if failure == 'zip':
            patch.setattr(creator_backup.file_retry, 'replace', locked)
        if failure == 'catalog':
            def fail(*args, **kwargs):
                raise OSError('disk full')
            patch.setattr(metadata, 'save_metadata', fail)
        data = {'invalid': b'broken', 'wrong_model': costume(3, 'Falco')}.get(failure, costume(3))
        assert post(client, revision, data).status_code >= 400
    assert files(vault) == before and vault.read() == catalog
    assert post(client, revision).status_code == 200
    assert files(vault) == original


def test_only_latest_save_and_never_undo_over_a_later_attachment(painted):
    vault, client = painted
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    revision = post(client, revision, costume(2)).json['revision']
    first = files(vault)
    latest = post(client, revision, costume(3)).json['revision']
    assert post(client, latest).status_code == 200 and files(vault) == first
    assert not skin_editor.inspect_skin('Fox', 'night')['can_undo']
    latest = post(client, revision, costume(4)).json['revision']
    with zipfile.ZipFile(vault.path('Fox', 'night.zip'), 'a') as archive:
        archive.writestr('later.png', b'new artwork')
    assert not skin_editor.inspect_skin('Fox', 'night')['can_undo']
    assert post(client, latest).status_code == 400
    assert post(client, latest, costume(5)).status_code == 400


@pytest.mark.parametrize('flag', ['is_vanilla', 'builtin', 'read_only', 'installed'])
def test_protected_even_if_changed_since_open(painted, flag):
    vault, client = painted
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    with metadata.metadata_transaction() as catalog:
        catalog['characters']['Fox']['skins'][1][flag] = True
    before = files(vault)
    assert skin_editor.inspect_skin('Fox', 'night')['reason']
    assert post(client, revision, costume(2)).status_code == 400
    assert files(vault) == before


def test_custom_added_skin_and_bundled_costume(painted, monkeypatch):
    vault, client = painted
    from vault.catalog import custom_character_skins
    char = 'custom_characters/frost/skins'
    skin = add(vault, char)
    vault.write(dict(custom_characters=[dict(slug='frost', name='Frost', added_skins=[skin], default_pose='First')]))
    monkeypatch.setattr(custom_character_skins, '_custom_pose_render_bytes',
                        lambda slug, data, name, pose: {1: pose.encode(), 4: b'new HD'})
    assert 'package' in skin_editor.inspect_skin('custom_characters/frost/costumes', 'night')['reason']
    before = files(vault, char)
    revision = skin_editor.inspect_skin(char, 'night')['revision']
    result = post(client, revision, costume(2), char)
    assert result.status_code == 200, result.json
    assert files(vault, char)['night_csp.png'] == b'First'
    assert files(vault, char)['night_csp_hd.png'] == b'new HD'
    assert post(client, result.json['revision'], character=char).status_code == 200
    assert files(vault, char) == before


def test_unique_pair_saved_and_restored_together_shared_nana_refused(painted):
    vault, client = painted
    char = 'Ice Climbers'
    popo = add(vault, char, code='PlPpNr', fighter='Popo', paired_nana_id='partner')
    nana = add(vault, char, 'partner', 'PlNnNr', 'Nana', paired_popo_id='night')
    vault.write(dict(characters={char: dict(skins=[popo, nana])}))
    before = files(vault, char)
    revision = skin_editor.inspect_skin(char, 'night')['revision']
    assert post(client, revision, costume(2, 'Popo'), char).status_code == 400
    assert files(vault, char) == before
    result = post(client, revision, costume(2, 'Popo'), char, costume(3, 'Nana'))
    assert result.status_code == 200, result.json
    with zipfile.ZipFile(vault.path(char, 'partner.zip')) as archive:
        assert archive.read('files/PlNnNrMod.usd') == costume(3, 'Nana')
    assert post(client, result.json['revision'], character=char).status_code == 200
    assert files(vault, char) == before
    with metadata.metadata_transaction() as catalog:
        catalog['characters'][char]['skins'].append(dict(id='other', paired_nana_id='partner'))
    assert 'shared' in skin_editor.inspect_skin(char, 'night')['reason']


def test_concurrent_sound_change_during_render_wins(painted, monkeypatch):
    vault, client = painted
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    render = costume_assets.build_csp_and_stock

    def change_attachment(*args, **kwargs):
        with zipfile.ZipFile(vault.path('Fox', 'night.zip'), 'a') as z:
            z.writestr('pack.json', b'new sound description')
        return render(*args, **kwargs)

    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', change_attachment)
    assert post(client, revision, costume(2)).status_code == 400
    with zipfile.ZipFile(vault.path('Fox', 'night.zip')) as z:
        assert z.read('pack.json') == b'new sound description'
        assert z.read('files/PlFxNrMod.usd') == costume(1)


def test_reopen_after_interrupted_rollback(painted, monkeypatch):
    vault, client = painted
    before = files(vault)
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    replace = creator_backup.file_retry.replace
    locked = False

    def unavailable(src, dst):
        nonlocal locked
        if dst == vault.path('Fox', 'night.zip'):
            locked = True
        if locked:
            raise PermissionError('unavailable')
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(creator_backup.file_retry, 'replace', unavailable)
        assert post(client, revision, costume(2)).status_code == 500
    assert skin_editor.inspect_skin('Fox', 'night')['revision'] == revision
    assert files(vault) == before


def test_delete_removes_undo(painted):
    vault, client = painted
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    assert post(client, revision, costume(2)).json['can_undo']
    result = client.post('/api/mex/storage/costumes/delete', json=dict(character='Fox', skinId='night'))
    assert result.status_code == 200
    assert not skin_editor.backup_path('Fox', 'night').exists()


def test_locked_backup_finalizes_on_reopen_without_reporting_a_failed_save(painted, monkeypatch):
    vault, client = painted
    before = files(vault)
    revision = skin_editor.inspect_skin('Fox', 'night')['revision']
    replace = creator_backup.file_retry.replace

    def locked_backup(src, dst):
        if dst == skin_editor.backup_path('Fox', 'night'):
            raise PermissionError('temporarily locked')
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(creator_backup.file_retry, 'replace', locked_backup)
        saved = post(client, revision, costume(2))
        assert saved.status_code == 200
    reopened = skin_editor.inspect_skin('Fox', 'night')
    assert reopened['can_undo'] and reopened['revision'] == saved.json['revision']
    assert post(client, reopened['revision']).status_code == 200
    assert files(vault) == before
