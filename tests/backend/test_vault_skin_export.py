import io
import os
import struct
import threading
import time
import zipfile
import zlib
from pathlib import Path

import pytest
from PIL import Image

from core import jobs
from projects.routes import mod_export
from shared.routes import jobs as job_routes
from vault import costume_export
from vault.importing.unified import characters, archive as unified_archive
from vault.importing.unified.helpers import compute_dat_hash
from vault.routes import import_unified, vault_backup


EXPORT = '/api/mex/storage/costumes/export-selection'


@pytest.fixture
def clients(vault, monkeypatch):
    monkeypatch.setattr(mod_export, 'OUTPUT_PATH', vault.project_root / 'output')
    monkeypatch.setattr(jobs, '_root_override', vault.project_root / 'jobs')
    monkeypatch.setattr(jobs, '_jobs', {})
    return (vault.client(vault_backup, 'vault_backup_bp'),
            vault.client(mod_export, 'mod_export_bp'))


def _dat(symbol):
    # A synthetic HSD header and root symbol, sufficient for the real detector.
    name = symbol.encode('ascii') + b'\0'
    return struct.pack('>8I', 72 + len(name), 32, 0, 1, 0, 0, 0, 0) + bytes(40) + name


def _png():
    image = io.BytesIO()
    Image.new('RGBA', (136, 188), (255, 20, 20, 255)).save(image, 'PNG')
    return image.getvalue()


def _skin(skin_id, color, **fields):
    return {'id': skin_id, 'color': color, 'filename': f'{skin_id}.zip', **fields}


def _write_skin(vault, character, row, dat_name, dat):
    with zipfile.ZipFile(vault.path(character, row['filename']), 'w') as archive:
        archive.writestr(dat_name, dat)
        archive.writestr('notes.txt', b'not included in a skin export')


def _select(character, skin_id):
    return {'character': character, 'skinId': skin_id}


def _start_export(client, payload):
    response = client.post(EXPORT, json=payload)
    assert response.status_code == 202, response.get_json()
    return response.get_json()['job_id']


def _wait_for_export(job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = jobs.get(job_id)
        if job['status'] in jobs.FINAL:
            return job
        time.sleep(0.01)
    pytest.fail(f'Skin export did not finish: {job}')


def _export(client, payload):
    job = _wait_for_export(_start_export(client, payload))
    assert job['status'] == 'done', job
    return job['result']


@pytest.fixture
def importer(vault, monkeypatch):
    # Keep detection, nesting, the importer, and storage real.
    for module in (unified_archive, characters):
        monkeypatch.setattr(module, 'STORAGE_PATH', vault.storage)
        monkeypatch.setattr(module, 'validate_for_slippi', lambda *args, **kwargs: {'slippi_safe': True})
    monkeypatch.setattr(characters, '_maybe_diet_fix', lambda data, *args, **kwargs: (data, False))
    monkeypatch.setattr(characters, 'build_csp_and_stock', lambda *args, **kwargs: {
        'csp': kwargs['existing_csp'], 'stock': None, 'csp_source': 'imported', 'stock_source': None,
    })
    return vault.client(import_unified, 'import_bp')


def test_selection_reuses_single_skin_bytes_and_imports_through_vault(vault, clients, importer):
    client, single = clients
    fox = _skin('dusk', 'Dusk', has_csp=True)
    falco = _skin('sapphire', 'Sapphire')
    vault.write({'characters': {'Fox': {'skins': [fox]}, 'Falco': {'skins': [falco]}}})
    fox_dat, falco_dat = _dat('PlyFox5KRe_Share_joint'), _dat('PlyFalco5KBu_Share_joint')
    _write_skin(vault, 'Fox', fox, 'PlFxRe.dat', fox_dat)
    _write_skin(vault, 'Falco', falco, 'PlFcBu.dat', falco_dat)
    portrait = _png()
    vault.touch('Fox', 'dusk_csp.png', data=portrait)

    response = single.post('/api/mex/storage/costumes/export', json=_select('Fox', 'dusk'))
    assert response.status_code == 200, response.get_json()
    filename = response.get_json()['filename']
    with single.get(f'/api/mex/export/mod/{filename}', buffered=True) as download:
        single_bytes = download.data

    destination = vault.project_root / 'collection.zip'
    result = _export(client, {
        'destination': str(destination), 'skins': [_select('Fox', 'dusk'), _select('Falco', 'sapphire')],
    })
    assert result == {
        'success': True, 'path': str(destination), 'filename': destination.name, 'exported': 2, 'skipped': [],
    }
    with zipfile.ZipFile(destination) as collection:
        assert collection.namelist() == ['Fox/Dusk.zip', 'Falco/Sapphire.zip']
        assert collection.read('Fox/Dusk.zip') == single_bytes
        with zipfile.ZipFile(io.BytesIO(single_bytes)) as inner:
            assert inner.namelist() == ['PlFxRe.dat', 'csp.png']

    for file, count in ((destination, 2), (io.BytesIO(single_bytes), 1)):
        vault.write({'characters': {}, 'stages': {}})
        upload = file.open('rb') if file == destination else file
        with upload:
            imported = importer.post('/api/mex/import/file', data={'file': (upload, 'Dusk.zip')})
        body = imported.get_json()
        assert imported.status_code == 200, body
        assert body['success'] and body['imported_count'] == count, body
        saved = vault.read()['characters']
        with zipfile.ZipFile(vault.path('Fox', saved['Fox']['skins'][0]['filename'])) as archive:
            assert archive.read('PlFxReMod.dat') == fox_dat
            assert archive.read('csp.png') == portrait
        if count == 2:
            with zipfile.ZipFile(vault.path('Falco', saved['Falco']['skins'][0]['filename'])) as archive:
                assert archive.read('PlFcBuMod.dat') == falco_dat


def test_missing_skin_is_named_and_does_not_prevent_export(vault, clients):
    client, _ = clients
    lost = _skin('missing', 'Lost costume')
    found = _skin('found', 'Good costume')
    vault.write({'characters': {'Fox': {'skins': [lost, found]}}})
    _write_skin(vault, 'Fox', found, 'PlFxNr.dat', b'synthetic')
    listing = client.get(EXPORT).get_json()['characters']
    assert [skin['name'] for skin in listing[0]['skins']] == ['Lost costume', 'Good costume']

    result = _export(client, {'skins': [_select('Fox', 'missing'), _select('Fox', 'found')]})
    assert result['success'] and result['exported'] == 1
    assert [(row['name'], row['reason']) for row in result['skipped']] == [
        ('Lost costume', 'Costume files are missing or unreadable.'),
    ]
    with client.get(f"/api/mex/storage/backup/download/{result['filename']}", buffered=True) as response:
        with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
            assert archive.namelist() == ['Fox/Good costume.zip']

    destination = vault.project_root / 'existing.zip'
    destination.write_bytes(b'existing destination')
    result = _export(client, {
        'destination': str(destination), 'skins': [_select('Fox', 'missing')],
    })
    assert result['exported'] == 0 and 'filename' not in result
    assert destination.read_bytes() == b'existing destination'
    assert not list(destination.parent.glob('.nucleus-skins-*.part'))


def test_portable_names_and_collisions_with_catalog_only_sources(vault, clients):
    client, _ = clients
    custom = 'custom_characters/example/skins'
    rows = [_skin('accent', 'COM\u00b9'), _skin('same1', 'A/B?'), _skin('same2', 'a\\b*')]
    vault.write({'characters': {'Fox': {'skins': [{'type': 'folder', 'id': 'folder'}, *rows]}},
                 'custom_characters': [{'slug': 'example', 'name': 'NUL',
                                        'added_skins': [_skin('custom', 'Custom', dat_name='NewStyle.dat')]}]})
    for row in rows:
        _write_skin(vault, 'Fox', row, 'PlFxNr.dat', row['id'].encode())
    _write_skin(vault, custom, _skin('custom', 'Custom'), 'NewStyle.dat', b'custom costume')
    _write_skin(vault, 'Fox', _skin('unlisted', 'Unlisted'), 'PlFxNr.dat', b'not in the catalog')
    destination = vault.project_root / 'collection.zip'
    choices = [_select('Fox', row['id']) for row in rows] + [
        _select('Fox', 'same1'), _select('Fox', 'folder'), _select('Fox', 'unlisted'), _select(custom, 'custom'),
    ]
    choices[0]['filename'] = 'unlisted.zip'
    choices[0]['name'] = 'Unlisted'
    assert [group['key'] for group in client.get(EXPORT).get_json()['characters']] == ['Fox']
    result = _export(client, {'destination': str(destination), 'skins': choices})
    assert result['exported'] == 3
    assert [row['id'] for row in result['skipped']] == ['folder', 'unlisted', 'custom']
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ['Fox/_COM1.zip', 'Fox/A_B.zip', 'Fox/a_b (2).zip']
        for name, row in zip(archive.namelist(), rows):
            with zipfile.ZipFile(io.BytesIO(archive.read(name))) as skin:
                assert skin.read('PlFxNr.dat') == row['id'].encode()


def test_ice_climbers_export_as_one_selection(vault, clients):
    client, _ = clients
    popo = _skin('popo', 'Winter', is_popo=True, paired_nana_id='nana')
    nana = _skin('nana', 'Winter', is_nana=True)
    vault.write({'characters': {'Ice Climbers': {'skins': [popo, nana]}}})
    _write_skin(vault, 'Ice Climbers', popo, 'PlPpNr.dat', b'popo')
    _write_skin(vault, 'Ice Climbers', nana, 'PlNnNr.dat', b'nana')
    listing = client.get(EXPORT).get_json()['characters'][0]
    assert [skin['id'] for skin in listing['skins']] == ['popo']
    destination = vault.project_root / 'climbers.zip'
    result = _export(client, {
        'destination': str(destination), 'skins': [_select('Ice Climbers', 'popo')],
    })
    assert result['exported'] == 1
    with zipfile.ZipFile(destination) as collection:
        with zipfile.ZipFile(io.BytesIO(collection.read('Ice Climbers/Winter.zip'))) as skin:
            assert skin.namelist() == ['PlPpNr.dat', 'PlNnNr.dat']


def test_missing_nana_exports_popo_from_both_entry_points(vault, clients):
    batch, single = clients
    character = 'Ice Climbers'
    popo = _skin('popo', 'Winter', is_popo=True, paired_nana_id='nana')
    nana = _skin('nana', 'Snowfall', is_nana=True)
    vault.write({'characters': {character: {'skins': [popo, nana]}}})
    _write_skin(vault, character, popo, 'PlPpNr.dat', b'popo')
    choice = _select(character, popo['id'])
    response = single.post('/api/mex/storage/costumes/export', json=choice)
    assert response.status_code == 200, response.get_json()
    with single.get(f"/api/mex/export/mod/{response.get_json()['filename']}", buffered=True) as download:
        single_bytes = download.data
    with zipfile.ZipFile(io.BytesIO(single_bytes)) as archive:
        assert archive.namelist() == ['PlPpNr.dat']

    destination = vault.project_root / 'climbers.zip'
    result = _export(batch, {'destination': str(destination), 'skins': [choice]})
    assert result['exported'] == 1
    assert [(row['id'], row['name']) for row in result['skipped']] == [('nana', 'Snowfall (Nana)')]
    with zipfile.ZipFile(destination) as collection:
        assert collection.read('Ice Climbers/Winter.zip') == single_bytes


def test_selection_continues_after_locked_corrupt_and_truncated_sources(vault, clients, monkeypatch):
    client, _ = clients
    rows = [_skin(name.lower(), name) for name in ('Locked', 'Corrupt', 'Truncated', 'Survivor')]
    vault.write({'characters': {'Fox': {'skins': rows}}})
    for row in rows:
        _write_skin(vault, 'Fox', row, 'PlFxNr.dat', b'synthetic')
    truncated = vault.path('Fox', 'truncated.zip')
    truncated.write_bytes(truncated.read_bytes()[:-20])
    corrupt = vault.path('Fox', 'corrupt.zip')
    with zipfile.ZipFile(corrupt, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('PlFxNr.dat', b'original data')
    bits = bytearray(corrupt.read_bytes())
    bits[30 + len('PlFxNr.dat')] = 0b111  # Invalid DEFLATE block type.
    corrupt.write_bytes(bits)
    with zipfile.ZipFile(corrupt) as archive, pytest.raises(zlib.error):
        archive.read('PlFxNr.dat')

    source_open = zipfile.ZipFile.open

    def open_member(archive, *args, **kwargs):
        if archive.filename == str(vault.path('Fox', 'locked.zip')):
            raise PermissionError('sharing violation')
        return source_open(archive, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, 'open', open_member)
    destination = vault.project_root / 'survivor.zip'
    result = _export(client, {'destination': str(destination), 'skins': [_select('Fox', row['id']) for row in rows]})
    assert result['exported'] == 1
    assert [row['name'] for row in result['skipped']] == ['Locked', 'Corrupt', 'Truncated']
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ['Fox/Survivor.zip']


@pytest.mark.parametrize('source_reader', ['archive', 'member', 'portrait'])
def test_selection_skips_a_skin_when_its_source_reader_fails_to_close(vault, clients, monkeypatch, source_reader):
    client, _ = clients
    rows = [_skin('first', 'First'), _skin('bad', 'Bad', csp_filename='bad.png'), _skin('last', 'Last')]
    vault.write({'characters': {'Fox': {'skins': rows}}})
    for row in rows:
        _write_skin(vault, 'Fox', row, 'PlFxNr.dat', b'synthetic')
    source = vault.path('Fox', 'bad.zip')
    portrait = vault.touch('Fox', 'bad.png', data=_png())

    def fail_on_close(reader):
        close = reader.close

        def close_with_error():
            reader.close = close
            close()
            raise OSError('Could not close source')

        reader.close = close_with_error
        return reader

    if source_reader == 'portrait':
        open_path = Path.open

        def open_portrait(path, *args, **kwargs):
            reader = open_path(path, *args, **kwargs)
            return fail_on_close(reader) if path == portrait else reader

        monkeypatch.setattr(Path, 'open', open_portrait)
    else:
        open_zip = zipfile.ZipFile.open

        def open_member(archive, *args, **kwargs):
            reader = open_zip(archive, *args, **kwargs)
            if archive.filename == str(source):
                fail_on_close(archive if source_reader == 'archive' else reader)
            return reader

        monkeypatch.setattr(zipfile.ZipFile, 'open', open_member)

    destination = vault.project_root / 'survivors.zip'
    result = _export(client, {'destination': str(destination), 'skins': [_select('Fox', row['id']) for row in rows]})
    assert result['exported'] == 2
    assert [row['name'] for row in result['skipped']] == ['Bad']
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ['Fox/First.zip', 'Fox/Last.zip']


def test_selection_resolves_ids_exactly_including_reserved_and_opaque_ids(vault, clients):
    client, _ = clients
    character = 'Mr. Game & Watch'
    con = _skin('con', 'CON')
    if os.name == 'nt':
        con['filename'] = 'game-and-watch.zip'  # con.zip can only exist on Unix.
    opaque = _skin('../Opaque', 'Other shade')
    opaque['filename'] = 'other.zip'
    vault.write({'characters': {character: {'skins': [con, opaque]}}})
    for row in (con, opaque):
        _write_skin(vault, character, row, 'PlGwNr.dat', row['id'].encode())
    destination = vault.project_root / 'colors.zip'
    result = _export(client, {
        'destination': str(destination),
        'skins': [_select(character, skin_id) for skin_id in ('con', '../Opaque', 'CON', '../opaque')],
    })
    assert result['exported'] == 2
    assert [row['id'] for row in result['skipped']] == ['CON', '../opaque']
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ['Mr_ Game _ Watch/_CON.zip', 'Mr_ Game _ Watch/Other shade.zip']


def test_recorded_gif_portrait_takes_precedence_in_listing_and_both_exports(vault, clients):
    batch, single = clients
    recorded = 'Current portrait.gif'
    skin = _skin('blue', 'Blue', has_csp=True, csp_filename=recorded)
    vault.write({'characters': {'Fox': {'skins': [skin]}}})
    _write_skin(vault, 'Fox', skin, 'PlFxBu.dat', b'fox')
    vault.touch('Fox', 'blue_csp.png', data=_png())
    gif = io.BytesIO()
    Image.new('RGB', (136, 188), 'blue').save(gif, 'GIF')
    vault.touch('Fox', recorded, data=gif.getvalue())
    assert batch.get(EXPORT).get_json()['characters'][0]['skins'][0]['portrait'] == '/storage/Fox/Current%20portrait.gif'

    choice = _select('Fox', 'blue')
    response = single.post('/api/mex/storage/costumes/export', json=choice)
    assert response.status_code == 200, response.get_json()
    with single.get(f"/api/mex/export/mod/{response.get_json()['filename']}", buffered=True) as download:
        single_bytes = download.data
    with zipfile.ZipFile(io.BytesIO(single_bytes)) as archive:
        assert archive.read('csp.png') == gif.getvalue()
    destination = vault.project_root / 'with-portrait.zip'
    _export(batch, {'destination': str(destination), 'skins': [choice]})
    with zipfile.ZipFile(destination) as collection:
        assert collection.read('Fox/Blue.zip') == single_bytes


def test_single_export_uses_legacy_png_when_recorded_portrait_is_missing(vault, clients):
    _, single = clients
    skin = _skin('blue', 'Blue', csp_filename='missing.gif')
    vault.write({'characters': {'Fox': {'skins': [skin]}}})
    _write_skin(vault, 'Fox', skin, 'PlFxBu.dat', b'fox')
    portrait = _png()
    vault.touch('Fox', 'blue_csp.png', data=portrait)

    response = single.post('/api/mex/storage/costumes/export', json=_select('Fox', 'blue'))
    assert response.status_code == 200, response.get_json()
    with single.get(f"/api/mex/export/mod/{response.get_json()['filename']}", buffered=True) as download:
        with zipfile.ZipFile(io.BytesIO(download.data)) as archive:
            assert archive.read('csp.png') == portrait


def test_two_exported_popo_pairs_reimport_with_the_shared_nana(vault, clients, importer):
    client, _ = clients
    character = 'Ice Climbers'
    pairs = [('Winter', 'popo-1', 'nana-1'), ('Blizzard', 'popo-2', 'nana-2')]
    rows = []
    for index, (name, popo_id, nana_id) in enumerate(pairs):
        popo = _skin(popo_id, name, is_popo=True, paired_nana_id=nana_id)
        nana = _skin(nana_id, name, is_nana=True, paired_popo_id=popo_id)
        _write_skin(vault, character, popo, 'PlPpRe.dat', _dat('PlyPopo5KRe_Share_joint') + bytes([index]))
        _write_skin(vault, character, nana, 'PlNnWh.dat', _dat('PlyNana5KWh_Share_joint'))
        rows.extend((popo, nana))
    vault.write({'characters': {character: {'skins': rows}}})
    destination = vault.project_root / 'pairs.zip'
    result = _export(client, {
        'destination': str(destination),
        'skins': [_select(character, popo_id) for _, popo_id, _ in pairs],
    })
    assert result['exported'] == 2 and result['skipped'] == []
    vault.write({'characters': {}, 'stages': {}})
    with destination.open('rb') as upload:
        response = importer.post('/api/mex/import/file', data={'file': (upload, destination.name)})
    result = response.get_json()
    assert response.status_code == 200, result
    assert result['imported_count'] == 3 and result['skipped_count'] == 1, result
    skins = vault.read()['characters'][character]['skins']
    popos = [skin for skin in skins if skin.get('is_popo')]
    nanas = [skin for skin in skins if skin.get('is_nana')]
    assert len(popos) == 2 and len(nanas) == 1
    assert [popo['paired_nana_id'] for popo in popos] == [nanas[0]['id']] * 2
    assert nanas[0]['paired_popo_id'] == popos[0]['id']


@pytest.mark.parametrize('layout', ['collection', 'flat_archive'])
@pytest.mark.parametrize('first_nana_changed', [False, True])
def test_exported_pairs_reuse_their_exact_nana_with_a_shared_costume_code(
        vault, clients, importer, layout, first_nana_changed):
    client, _ = clients
    character = 'Ice Climbers'
    pairs = [('Winter', 'popo-1', 'nana-1'), ('Blizzard', 'popo-2', 'nana-2')]
    rows, stored_nanas, popo_hashes = [], [], []
    for index, (name, popo_id, nana_id) in enumerate(pairs):
        popo_dat = _dat('PlyPopo5KRe_Share_joint') + bytes([index])
        nana_dat = _dat('PlyNana5KWh_Share_joint') + bytes([index])
        popo = _skin(popo_id, name, is_popo=True, paired_nana_id=nana_id)
        nana = _skin(nana_id, name, is_nana=True, costume_code='PlNnWh', dat_hash=compute_dat_hash(nana_dat))
        _write_skin(vault, character, popo, 'PlPpRe.dat', popo_dat)
        _write_skin(vault, character, nana, 'PlNnWh.dat', nana_dat)
        rows.extend((popo, nana))
        stored_nanas.append(nana)
        popo_hashes.append(compute_dat_hash(popo_dat))
    vault.write({'characters': {character: {'skins': rows}}})
    destination = vault.project_root / 'pairs.zip'
    result = _export(client, {
        'destination': str(destination),
        'skins': [_select(character, popo_id) for _, popo_id, _ in pairs],
    })
    assert result['exported'] == 2 and result['skipped'] == []

    vault.write({'characters': {character: {'skins': stored_nanas}}})
    if first_nana_changed:
        # The cached original hash still triggers duplicate detection, but it
        # cannot establish that the actual stored file matches the incoming DAT.
        _write_skin(vault, character, stored_nanas[0], 'PlNnWh.dat', b'changed Nana')
    if layout == 'flat_archive':
        flat = vault.project_root / 'flat.zip'
        with zipfile.ZipFile(destination) as collection, zipfile.ZipFile(flat, 'w') as archive:
            for package in collection.namelist():
                with zipfile.ZipFile(io.BytesIO(collection.read(package))) as skin_zip:
                    for name in skin_zip.namelist():
                        archive.writestr(f'{Path(package).stem}/{name}', skin_zip.read(name))
        destination = flat
    with destination.open('rb') as upload:
        response = importer.post('/api/mex/import/file', data={
            'file': (upload, destination.name), 'duplicate_action': 'skip',
        })
    result = response.get_json()
    assert response.status_code == 200, result
    assert result['imported_count'] == 2 and result['skipped_count'] == 2, result
    skins = vault.read()['characters'][character]['skins']
    popos = {skin['dat_hash']: skin for skin in skins if skin.get('is_popo')}
    assert [popos[dat_hash]['paired_nana_id'] for dat_hash in popo_hashes] == [
        None if first_nana_changed else 'nana-1', 'nana-2',
    ]
    nanas = {skin['id']: skin for skin in skins if skin.get('is_nana')}
    assert nanas['nana-1'].get('paired_popo_id') == (None if first_nana_changed else popos[popo_hashes[0]]['id'])
    assert nanas['nana-2']['paired_popo_id'] == popos[popo_hashes[1]]['id']


@pytest.mark.parametrize('cancel', [False, True])
def test_export_releases_catalog_lock_and_handles_deletion_or_cancel(vault, clients, monkeypatch, cancel):
    client, _ = clients
    status_client = vault.client(job_routes, 'jobs_bp')
    rows = [_skin('one', 'First'), _skin('two', 'Second')]
    vault.write({'characters': {'Fox': {'skins': rows}}})
    for row in rows:
        _write_skin(vault, 'Fox', row, 'PlFxNr.dat', b'fox')
    entered, resume = threading.Event(), threading.Event()
    write = costume_export._write_selected_costume

    def pause_on_second(package, storage, character, skin, pair):
        if skin['id'] == 'two':
            entered.set()
            assert resume.wait(5)
        return write(package, storage, character, skin, pair)

    monkeypatch.setattr(costume_export, '_write_selected_costume', pause_on_second)
    destination = vault.project_root / 'existing.zip'
    destination.write_bytes(b'previous')
    job_id = _start_export(client, {
        'destination': str(destination), 'skins': [_select('Fox', row['id']) for row in rows],
    })
    try:
        assert entered.wait(5)
        record = status_client.get(f'/api/jobs/{job_id}').get_json()['job']
        assert record['detail'] == 'Exporting skins… 1 of 2'
        assert vault_backup.metadata_lock.acquire(blocking=False)
        vault_backup.metadata_lock.release()
        if cancel:
            assert status_client.post(f'/api/jobs/{job_id}/cancel').get_json()['stopping']
        else:
            vault.path('Fox', 'two.zip').unlink()
    finally:
        resume.set()
    record = _wait_for_export(job_id)
    if cancel:
        assert record['status'] == 'cancelled'
        assert destination.read_bytes() == b'previous'
    else:
        assert record['status'] == 'done', record
        assert record['result']['exported'] == 1
        assert [row['name'] for row in record['result']['skipped']] == ['Second']
        with zipfile.ZipFile(destination) as archive:
            assert archive.namelist() == ['Fox/First.zip']
    assert not list(destination.parent.glob('.nucleus-skins-*.part'))


def test_startup_cleans_interrupted_skin_export_before_saving_elsewhere(vault, clients):
    client, _ = clients
    previous = vault.project_root / 'saved.zip'
    previous.write_bytes(b'finished')
    partial = previous.with_name('.nucleus-skins-oldjob.part')
    partial.write_bytes(b'partial')
    jobs._write({'id': 'oldjob', 'kind': vault_backup.SKIN_EXPORT_KIND, 'status': 'running',
                 'owned': {'staging': str(partial)}})
    jobs.recover_interrupted()
    skin = _skin('one', 'First')
    vault.write({'characters': {'Fox': {'skins': [skin]}}})
    _write_skin(vault, 'Fox', skin, 'PlFxNr.dat', b'fox')
    assert _export(client, {'skins': [_select('Fox', 'one')]})['exported'] == 1
    assert jobs.get('oldjob')['status'] == 'interrupted'
    assert previous.read_bytes() == b'finished'
    assert not partial.exists()


def test_export_never_claims_or_removes_a_preexisting_staging_file(vault, clients):
    destination = vault.project_root / 'existing.zip'
    destination.write_bytes(b'previous export')
    partial = destination.with_name('.nucleus-skins-collision.part')
    partial.write_bytes(b'unrelated file')
    record = jobs.run_inline(vault_backup.SKIN_EXPORT_KIND, lambda job: vault_backup._run_skin_export(
        job, [('Fox', 'one')], destination), job_id='collision')
    assert record['status'] == 'failed'
    assert record['owned'] == {}
    assert partial.read_bytes() == b'unrelated file'
    assert destination.read_bytes() == b'previous export'


@pytest.mark.parametrize('fails_after_create', [False, True])
def test_export_requires_its_recovery_record_before_writing_a_zip(vault, clients, monkeypatch, fails_after_create):
    client, _ = clients
    destination = vault.project_root / 'output' / 'vault_backups'
    skin = _skin('one', 'First')
    vault.write({'characters': {'Fox': {'skins': [skin]}}})
    _write_skin(vault, 'Fox', skin, 'PlFxNr.dat', b'fox')
    write_record = jobs._write
    attempts = []

    def reject_record(record):
        if record['status'] == 'running' and (record['owned'] or not fails_after_create):
            path = destination / f".nucleus-skins-{record['id']}.part"
            attempts.append(path.stat().st_size if path.exists() else None)
            raise OSError('Cannot write recovery record')
        write_record(record)

    monkeypatch.setattr(jobs, '_write', reject_record)
    record = _wait_for_export(_start_export(client, {'skins': [_select('Fox', 'one')]}))
    assert record['status'] == 'failed'
    assert record['error'] == 'Cannot write recovery record'
    if fails_after_create:
        assert attempts == [0]
        assert list(destination.iterdir()) == []
    else:
        assert attempts == [None, None]
        assert not destination.exists()


def test_stop_is_declined_while_the_finished_zip_is_moved(vault, clients, monkeypatch):
    client, _ = clients
    status_client = vault.client(job_routes, 'jobs_bp')
    skin = _skin('one', 'First')
    vault.write({'characters': {'Fox': {'skins': [skin]}}})
    _write_skin(vault, 'Fox', skin, 'PlFxNr.dat', b'fox')
    destination = vault.project_root / 'existing.zip'
    destination.write_bytes(b'previous export')
    moving, resume = threading.Event(), threading.Event()
    replace = vault_backup.file_retry.replace

    def pause_before_replace(source, target):
        if target == destination:
            with zipfile.ZipFile(source) as archive:
                assert archive.namelist() == ['Fox/First.zip']
            moving.set()
            assert resume.wait(5)
        return replace(source, target)

    monkeypatch.setattr(vault_backup.file_retry, 'replace', pause_before_replace)
    job_id = _start_export(client, {'destination': str(destination), 'skins': [_select('Fox', 'one')]})
    try:
        assert moving.wait(5)
        assert destination.read_bytes() == b'previous export'
        assert not status_client.post(f'/api/jobs/{job_id}/cancel').get_json()['stopping']
        assert jobs.get(job_id)['detail'] == 'Saving ZIP…'
    finally:
        resume.set()
    record = _wait_for_export(job_id)
    assert record['status'] == 'done', record
    assert record['result']['path'] == str(destination)
    assert record['owned'] == {}
    with zipfile.ZipFile(destination) as archive:
        assert archive.namelist() == ['Fox/First.zip']
    assert not list(destination.parent.glob('.nucleus-skins-*.part'))


def test_selection_refuses_invalid_request_shapes_and_destinations(vault, clients):
    client, _ = clients
    for payload in (
        {'skins': [_select('Fox', None)]},
        {'skins': []},
        {'skins': [_select('Fox', 'skin')], 'destination': str(vault.storage / 'internal.zip')},
        {'skins': [_select('Fox', 'skin')], 'destination': str(vault.project_root / 'wrong.txt')},
    ):
        assert client.post(EXPORT, json=payload).status_code == 400
