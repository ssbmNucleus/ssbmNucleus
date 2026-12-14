"""A manual edit must survive the same full export and restore as any other fighter."""
import io
import json
import zipfile

import pytest

from tests.backend.test_echo_package import _synthetic_donor_zip
from vault.echo import editor, package
from vault.importing import custom_character_zip
from vault.routes import custom_characters


@pytest.fixture
def fighter(vault, monkeypatch):
    root = vault.storage / 'custom_characters'
    monkeypatch.setattr(custom_characters, 'CUSTOM_CHARACTERS_PATH', root)
    monkeypatch.setattr(custom_character_zip, 'CUSTOM_CHARACTERS_PATH', root)
    donor = _synthetic_donor_zip()
    source, _ = package.materialize(donor, {'name': 'Example', 'ops': []})
    entry = custom_character_zip.import_custom_character_zip_bytes(source, 'Example')
    folder = root / entry['slug']
    (folder / 'echo.json').write_text(json.dumps(package.read_echo(source)))
    (folder / 'css_icon.png').write_bytes(b'original icon')
    return folder, donor


def test_manual_copy_preserves_assets_and_replays_recipe(fighter):
    folder, donor = fighter
    original = (folder / 'fighter.zip').read_bytes()
    view = editor.inspect_fighter(folder / 'fighter.zip')
    tilt = view['moves'][0]['parts'][0]
    assert [hit['damage'] for hit in tilt['hits']] == [9, 9]
    files = editor.edited_files(folder, 'Remix', view['revision'], [
        dict(action=tilt['action'], hitbox=1, field='damage', value=17),
        dict(action=tilt['action'], hitbox=1, field='x_offset', value=-40),
    ])
    exported = custom_characters._build_full_vault_export_bytes(
        folder.name, replacements=files, entry_override={'name': 'Remix'})
    entry = custom_character_zip.import_custom_character_zip_bytes(exported, 'Remix')
    restored = folder.parent / entry['slug']
    assert restored != folder and (folder / 'fighter.zip').read_bytes() == original
    assert (restored / 'css_icon.png').read_bytes() == b'original icon'
    hits = editor.inspect_fighter(restored / 'fighter.zip')['moves'][0]['parts'][0]['hits']
    assert [(h['damage'], h['x_offset']) for h in hits] == [(9, 0), (17, -40)]
    saved = (restored / 'fighter.zip').read_bytes()
    with zipfile.ZipFile(io.BytesIO(saved)) as archive:
        assert json.loads(archive.read('fighter.json'))['name'] == 'Remix'
        assert archive.read('PlTeNr.zip') == b'PK'
    recipe = json.loads((restored / 'echo.json').read_bytes())
    assert recipe == package.read_echo(saved)
    replayed, _ = package.materialize(donor, recipe)
    assert package.donor_dat_bytes(replayed) == package.donor_dat_bytes(saved)


@pytest.mark.parametrize('invalid', [
    {'value': 1024}, {'value': 1.5}, {'action': -1}, {'hitbox': 2}, {'field': 'bone'},
])
def test_invalid_batch_leaves_original_alone(fighter, invalid):
    folder, _ = fighter
    path = folder / 'fighter.zip'
    original = path.read_bytes()
    edit = dict(action=0, hitbox=0, field='damage', value=8)
    with pytest.raises(ValueError):
        editor.edited_files(folder, 'Remix', editor.inspect_fighter(path)['revision'], [edit, edit | invalid])
    assert path.read_bytes() == original


def test_stale_edit_refused(fighter):
    folder, _ = fighter
    with pytest.raises(ValueError, match='changed'):
        editor.edited_files(folder, 'Remix', 'old', [dict(action=0, hitbox=0, field='angle', value=42)])


EDIT = dict(action=0, hitbox=0, field='damage', value=14)


@pytest.mark.parametrize('clone', [False, True])
def test_overwrite_and_reopen_then_undo(fighter, clone):
    folder, donor = fighter
    if not clone:
        entry = custom_character_zip.import_custom_character_zip_bytes(donor, 'Test')
        folder = folder.parent / entry['slug']
    path = folder / 'fighter.zip'
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    original = editor.inspect_fighter(path)
    editor.update_fighter(folder, original['revision'], [EDIT])
    reopened = editor.inspect_fighter(path)
    assert reopened['can_undo'] and not original['can_undo']
    assert [h['damage'] for h in reopened['moves'][0]['parts'][0]['hits']] == [14, 9]
    assert (folder / 'fighter.json').read_bytes() == before['fighter.json']
    with zipfile.ZipFile(path) as saved, zipfile.ZipFile(io.BytesIO(before['fighter.zip'])) as old:
        assert saved.namelist() == old.namelist()
        changed = {name for name in old.namelist() if old.read(name) != saved.read(name)}
        assert changed == ({'PlTe.dat', 'echo.json'} if clone else {'PlTe.dat'})
    if clone:
        recipe = json.loads((folder / 'echo.json').read_bytes())
        assert recipe == package.read_echo(path.read_bytes())
        assert recipe['name'] == 'Example' and recipe['ops'][0]['value'] == 14
    export = custom_characters._build_full_vault_export_bytes(folder.name)
    with zipfile.ZipFile(io.BytesIO(export)) as archive:
        assert set(archive.namelist()) == set(before) | {'nucleus_export.json'}
    with pytest.raises(ValueError, match='changed'):
        editor.update_fighter(folder, original['revision'], [EDIT])
    editor.update_fighter(folder, reopened['revision'], undo=True)
    assert editor.inspect_fighter(path) == original
    assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == before


def test_undo_wont_erase_a_later_art_change(fighter):
    folder, _ = fighter
    path = folder / 'fighter.zip'
    editor.update_fighter(folder, editor.inspect_fighter(path)['revision'], [EDIT])
    with zipfile.ZipFile(path, 'a') as archive:
        archive.writestr('icon.png', b'new artwork')
    later = editor.inspect_fighter(path)
    assert not later['can_undo']
    with pytest.raises(ValueError, match='backup'):
        editor.update_fighter(folder, later['revision'], undo=True)
    with zipfile.ZipFile(path) as archive:
        assert archive.read('icon.png') == b'new artwork'


def test_failed_package_write_rolls_back_recipe_and_preserves_undo(fighter, monkeypatch):
    folder, _ = fighter
    path = folder / 'fighter.zip'
    first = editor.inspect_fighter(path)
    editor.update_fighter(folder, first['revision'], [EDIT])
    original = editor.inspect_fighter(path)
    replace = editor.file_retry.replace

    def locked(src, dst):
        if dst == path:
            raise PermissionError('locked')
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(editor.file_retry, 'replace', locked)
        with pytest.raises(PermissionError):
            editor.update_fighter(folder, original['revision'], [EDIT | {'value': 12}])
    assert editor.inspect_fighter(path) == original
    editor.update_fighter(folder, original['revision'], undo=True)
    assert editor.inspect_fighter(path) == first

def test_creator_edits_all_fields_and_removes_history_on_delete(fighter, vault):
    folder, _ = fighter
    client = vault.client(custom_characters, 'custom_characters_bp')
    base = f'/api/mex/custom-characters/{folder.name}'
    url = base + '/creator'
    original = client.get(url).get_json()
    values = dict(damage=15, angle=55, knockback_growth=89, base_knockback=23,
                  weight_set_knockback=12, size=940, x_offset=-51, y_offset=76,
                  z_offset=-87, shield_damage=2)
    changes = [EDIT | dict(field=k, value=v) for k, v in values.items()]
    body = dict(mode='overwrite', revision=original['revision'], changes=changes)
    assert client.post(url, json=body).status_code == 200
    saved = client.get(url).get_json()
    hit = saved['moves'][0]['parts'][0]['hits'][0]
    assert {k: hit[k] for k in values} == values
    assert saved['can_undo']
    assert client.post(url, json=body).status_code == 400
    assert client.post(base + '/delete').status_code == 200
    assert not folder.exists()
    assert not any((vault.storage / 'creator_backups').iterdir())


@pytest.mark.parametrize('broken', ['missing', 'skin', 'truncated'])
def test_creator_explains_unreadable_fighters(fighter, vault, broken):
    folder, _ = fighter
    path = folder / 'fighter.zip'
    path.unlink()
    if broken != 'missing':
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('PlTeNr.dat', b'costume')
            if broken == 'truncated':
                z.writestr('fighter.json', json.dumps({'files': {'dataFile': 'PlTe.dat'}}))
                z.writestr('PlTe.dat', b'bad')
    client = vault.client(custom_characters, 'custom_characters_bp')
    result = client.get(f'/api/mex/custom-characters/{folder.name}/creator')
    assert result.status_code in (400, 404)
    assert 'fighter ZIP' in result.get_json()['error']


def test_creator_import_rejects_costume_before_import(vault):
    from vault.routes import import_unified
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('PlFxNr.dat', b'costume')
    buf.seek(0)
    before = vault.read()
    client = vault.client(import_unified, 'import_bp')
    result = client.post('/api/mex/import/file',
                         data={'file': (buf, 'skin.zip'), 'mod_type': 'fighter_zip'})
    assert result.status_code == 400
    assert 'Skins alone' in result.get_json()['error']
    assert vault.read() == before


def test_reopening_recovers_after_both_publish_and_rollback_failed(fighter, monkeypatch):
    folder, _ = fighter
    path = folder / 'fighter.zip'
    first = editor.inspect_fighter(path)
    editor.update_fighter(folder, first['revision'], [EDIT])
    before = editor.inspect_fighter(path)
    recipe = (folder / 'echo.json').read_bytes()
    replace = editor.file_retry.replace
    locked = False

    def unavailable(src, dst):
        nonlocal locked
        if dst == path:
            locked = True
        if locked:
            raise PermissionError('unavailable')
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(editor.file_retry, 'replace', unavailable)
        with pytest.raises(PermissionError):
            editor.update_fighter(folder, before['revision'], undo=True)
    assert editor.inspect_fighter(path) == before
    assert (folder / 'echo.json').read_bytes() == recipe
    editor.update_fighter(folder, before['revision'], undo=True)
    assert editor.inspect_fighter(path) == first
