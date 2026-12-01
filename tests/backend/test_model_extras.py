"""Model extras: the HSDRawViewer `--model` runs, .dat upload, and
restore-vanilla. Bug report 76d9cf69d55a: a
skinned gun installed over Falco's blaster halted the game, the editor's .dat
upload failed with an empty "Model export failed: ", and the gun could not be
put back to vanilla.

The fast tests fake the subprocess. The slow ones run the pinned HSDRawViewer
on vanilla fighter DATs. `NUCLEUS_HSDRAW_EXE` can point to a local build of
the fork.
"""
import io
import json
import shutil
import struct
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from xml.dom import minidom
from xml.etree import ElementTree

import pytest
from PIL import Image

import core.config
from core.extra_lookup import get_extra_type
from vault.extras import helpers
from vault.extras import models
from vault.extras.color_read import read_current_colors
from vault.extras.fighter_dat import article_joint_layout, read_fighter_dat
from vault.extras.offsets import fighter_effect_offsets
from vault.routes.extras import models as model_routes
from projects.routes import extras as project_extras
from shared.vanilla_extract import vanilla_refs

GUN = get_extra_type('Falco', 'gun')


def _done(stdout, returncode=0, stderr=''):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


@pytest.fixture
def fake_tool(monkeypatch, tmp_path):
    """Replace the HSDRawViewer run; `calls` records each command line."""
    calls = []
    outcome = {'result': _done('SUCCESS: done\n'), 'write': None}

    def run(cmd, **_kwargs):
        calls.append([str(part) for part in cmd])
        if outcome['write']:
            outcome['write'](cmd)
        return outcome['result']

    monkeypatch.setattr(helpers, 'HSDRAW_VIEWER_PATH', tmp_path / 'HSDRawViewer.exe')
    monkeypatch.setattr(models.subprocess, 'run', run)
    return calls, outcome


# --------------------------------------------------------------------------
# the --model runs
# --------------------------------------------------------------------------

def test_failure_reason_comes_from_stdout(fake_tool, tmp_path):
    """HSDRawViewer prints its errors on stdout; the reported message was
    built from stderr only and came out empty."""
    _calls, outcome = fake_tool
    outcome['result'] = _done(
        'Exporting model from: x\nERROR: Model operation failed: Non-negative number required.\n'
        'Stack trace:    at HSDRaw.HSDRawFile.Open(Stream stream)\n', returncode=1)
    with pytest.raises(models.ModelToolError) as error:
        models.extract_model_from_dat(tmp_path / 'x.dat', GUN['model_path'], tmp_path / 'x.dae')
    assert str(error.value) == 'Model export failed: Model operation failed: Non-negative number required.'
    assert not isinstance(error.value, models.ModelNotInDat)


def test_a_file_without_the_model_is_model_not_in_dat(fake_tool, tmp_path):
    _calls, outcome = fake_tool
    outcome['result'] = _done(
        "Root 'ftDataFalco' not found. Available roots:\n  - PlyFalco5K_Share_joint\n"
        f"ERROR: Could not find JOBJ at path: {GUN['model_path']}\n", returncode=1)
    with pytest.raises(models.ModelNotInDat, match='Could not find JOBJ'):
        models.extract_model_from_dat(tmp_path / 'PlFcNr.dat', GUN['model_path'], tmp_path / 'x.dae')


def test_exit_zero_without_success_is_a_failure(fake_tool, tmp_path):
    """A build that does not know the operation prints a usage line and
    exits 0; that must not count as a done copy."""
    _calls, outcome = fake_tool
    outcome['result'] = _done("Unknown operation: copy\nUse 'export' or 'import'\n")
    with pytest.raises(models.ModelToolError, match="Use 'export' or 'import'"):
        models.copy_model_between_dats(tmp_path / 'a.dat', GUN['model_path'],
                                       tmp_path / 'b.dat', tmp_path / 'c.dat')


# --------------------------------------------------------------------------
# Gun Editor: .dat upload
# --------------------------------------------------------------------------

@pytest.fixture
def editor(vault, monkeypatch):
    monkeypatch.setattr(helpers, 'STORAGE_PATH', vault.storage)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda name, **kw: None)
    monkeypatch.setattr(model_routes, 'validate_dae_model', lambda *_args: None)
    vault.write({'characters': {}})
    return vault.client(model_routes, 'extras_bp')


def _fighter_dat(model_path, *, child=False, marker=b'', sword=None):
    symbol, _, slot, _, _ = model_path.split('/')
    index = int(slot.removeprefix('Articles_'))
    body = bytearray(0x240)
    fields = {4: 0x60, 0x48: 0x100, 0x100 + index * 4: 0x130,
              0x140: 0x150, 0x150: 0x160}
    if child:
        fields[0x168] = 0x1A0
    for field, target in fields.items():
        struct.pack_into('>I', body, field, target)
    if sword:
        body[0xCC:0xD5] = bytes.fromhex('FF00' + sword[0] + '00' + sword[1])
    body[0x1F0:0x1F0+len(marker)] = marker
    tables = struct.pack(f'>{len(fields)}I', *sorted(fields)) + bytes(8) + symbol.encode() + b'\0'
    return struct.pack('>5I12x', 32 + len(body) + len(tables), len(body), len(fields), 1, 0) + body + tables


def _project_fighter(vault, monkeypatch, character, config, data, *, filename=None):
    filename = filename or config['target_file']
    target = vault.touch('project', 'files', filename, data=data)
    project = vault.touch('project', 'fixture.mexproj', data=b'{}')
    manifest = {'name': character, 'files': {'fighterDataPath': filename,
                'fighterDataSymbol': config['model_path'].split('/')[0]}}
    vault.touch('project', 'data', 'fighters', '001.json', data=json.dumps(manifest).encode())
    monkeypatch.setattr('core.state.get_current_project_path', lambda: project)
    monkeypatch.setattr(helpers, 'get_project_files_dir', lambda: project.parent / 'files')
    return target


def _upload(client, filename, data=None):
    return client.post('/api/mex/storage/models/create', data={
        'file': (io.BytesIO(_fighter_dat(GUN['model_path']) if data is None else data), filename),
        'character': 'Falco', 'extraType': 'gun', 'name': 'Test gun'})


def _dae(*references):
    images = ''.join(f'<image><init_from>{ref}</init_from></image>' for ref in references)
    return (f'<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema">'
            f'<library_images>{images}</library_images>'
            '<library_geometries><geometry><mesh><triangles><p>0 1 2</p></triangles>'
            '</mesh></geometry></library_geometries></COLLADA>').encode()


def _image(format):
    output = io.BytesIO()
    Image.new('RGB', (4, 4), 'red').save(output, format)
    return output.getvalue()


def _zip(members):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return output.getvalue()


def _upload_dae(client, data, images=(), *, filename='gun.dae', **form):
    return client.post('/api/mex/storage/models/create', data={
        'file': (io.BytesIO(data), filename),
        'textures': [(io.BytesIO(image), name) for name, image in images],
        'character': 'Falco', 'extraType': 'gun', 'name': 'Test gun', **form})


@pytest.mark.parametrize('zipped', [False, True], ids=['loose', 'zip'])
def test_dae_textures_round_trip(zipped, editor, fake_tool, vault, monkeypatch):
    dae = _dae('images/Body%20Paint.png', r'file:///C:\source\Eyes.bmp')
    images = [('body paint.PNG', _image('PNG')), ('Eyes.bmp', _image('BMP'))]
    if zipped:
        package = {'model/gun.dae': dae, **{f'model/images/{name}': data for name, data in images},
                   'readme.txt': b'Not part of the model.'}
        response = _upload_dae(editor, _zip(package), filename='gun.zip')
    else:
        response = _upload_dae(editor, dae, images)
    assert response.status_code == 200, response.get_json()
    mod = response.get_json()['mod']
    stored = vault.storage / 'Falco' / mod['model_file']
    assert {p.name for p in stored.parent.iterdir()} == {stored.name, 'body paint.PNG', 'Eyes.bmp'}
    # IONET looks up sampler elements by their literal, unprefixed names.
    assert b'<library_images>' in stored.read_bytes()

    def import_from_vault(cmd):
        model_path = Path(cmd[-2])
        assert model_path == stored
        refs = ElementTree.parse(model_path).findall('.//{*}image/{*}init_from')
        assert [ref.text for ref in refs] == [name for name, _ in images]
        for name, image in images:
            assert model_path.with_name(name).read_bytes() == image
        Path(cmd[-1]).write_bytes(_fighter_dat(GUN['model_path'], marker=b'installed model'))

    _calls, outcome = fake_tool
    outcome['write'] = import_from_vault
    target = _project_fighter(vault, monkeypatch, 'Falco', GUN, _fighter_dat(GUN['model_path']))
    installed = editor.post('/api/mex/storage/models/install',
                            json={'character': 'Falco', 'extraType': 'gun', 'modId': mod['id']})
    assert installed.status_code == 200, installed.get_json()
    assert b'installed model' in target.read_bytes()


def test_dae_reports_missing_textures_until_user_supplies_or_accepts_them(editor, vault):
    dae = _dae('textures/Body%20Paint.png', 'Eyes.bmp', 'body%20paint.png')
    response = _upload_dae(editor, dae)
    assert response.status_code == 422
    assert response.get_json()['missingTextures'] == ['Body Paint.png', 'Eyes.bmp']
    assert vault.read()['characters'] == {}
    assert not list((vault.storage / 'Falco' / 'models').iterdir())

    eyes = _image('BMP')
    response = _upload_dae(editor, dae, [('Eyes.bmp', eyes)], allowMissingTextures='true')
    assert response.status_code == 200, response.get_json()
    stored = vault.storage / 'Falco' / response.get_json()['mod']['model_file']
    assert stored.with_name('Eyes.bmp').read_bytes() == eyes
    assert not stored.with_name('Body Paint.png').exists()
    assert all('/' not in ref.text for ref in ElementTree.parse(stored).findall('.//{*}init_from'))

    # Missing images can also be added alongside the same ZIP on retry.
    archive = _zip({'gun.dae': dae, 'img/Eyes.bmp': eyes})
    missing = _upload_dae(editor, archive, filename='gun.zip')
    assert missing.get_json()['missingTextures'] == ['Body Paint.png']
    added = _upload_dae(editor, archive, [('Body Paint.png', _image('PNG'))], filename='gun.zip')
    assert added.status_code == 200, added.get_json()


def test_dae_without_texture_references_uploads_directly(editor, vault):
    dae = _dae()
    response = _upload_dae(editor, dae)
    assert response.status_code == 200, response.get_json()
    stored = vault.storage / 'Falco' / response.get_json()['mod']['model_file']
    assert stored.read_bytes() == dae


@pytest.mark.parametrize('unsafe', ['../../escape.png', 'assets/D:escape.png', 'assets/escape.bmp:hidden.png'])
def test_dae_zip_refuses_unsafe_members_even_if_unreferenced(editor, vault, unsafe):
    archive = _zip({'gun.dae': _dae('eyes.png'), 'eyes.png': _image('PNG'), unsafe: b'unsafe'})
    response = _upload_dae(editor, archive, filename='gun.zip', allowMissingTextures='true')
    assert response.status_code == 400, response.get_json()
    assert 'escape' in response.get_json()['error']
    assert not list((vault.storage / 'Falco' / 'models').iterdir())
    assert vault.read()['characters'] == {}


def test_dae_zip_rejects_images_that_would_collide_after_flattening(editor):
    archive = _zip({'gun.dae': _dae('eyes.png'), 'a/eyes.png': b'one', 'b/Eyes.png': b'two'})
    response = _upload_dae(editor, archive, filename='gun.zip')
    assert response.status_code == 400, response.get_json()
    assert 'More than one texture' in response.get_json()['error']


@pytest.mark.parametrize('zipped', [False, True], ids=['loose', 'zip'])
def test_dae_upload_enforces_member_size_limit(editor, monkeypatch, zipped):
    monkeypatch.setattr(models, 'MODEL_FILE_MAX', 1024)
    dae = _dae() + b' ' * 1024
    if zipped:
        response = _upload_dae(editor, _zip({'gun.dae': dae}), filename='gun.zip')
    else:
        response = _upload_dae(editor, dae)
    assert response.status_code == 400, response.get_json()


def test_dae_upload_refuses_non_image_bytes(editor, vault):
    response = _upload_dae(editor, _dae('eyes.png'), [('eyes.png', b'not an image')])
    assert response.status_code == 400, response.get_json()
    assert 'eyes.png must be a readable PNG' in response.get_json()['error']
    assert not list((vault.storage / 'Falco' / 'models').iterdir())


def test_costume_dat_upload_names_the_file_to_use(editor, fake_tool, vault):
    _calls, outcome = fake_tool
    outcome['result'] = _done(f"ERROR: Could not find JOBJ at path: {GUN['model_path']}\n", returncode=1)
    response = _upload(editor, 'PlFcNr.dat', _fighter_dat(GUN['model_path'].replace('ftDataFalco', 'PlyFalco5K_Share_joint')))
    assert response.status_code == 400
    error = response.get_json()['error']
    assert error.startswith('PlFcNr.dat has no Gun Model in it. Upload the PlFc.dat')
    assert not list((vault.storage / 'Falco' / 'models').iterdir())
    assert vault.read()['characters'] == {}


def test_plain_text_named_dat_is_refused_at_import(editor, fake_tool):
    calls, _outcome = fake_tool
    response = _upload(editor, 'PlFc.dat', b'not a DAT')
    assert response.status_code == 400
    assert 'Choose a readable Melee fighter DAT' in response.get_json()['error']
    assert not calls
    assert not list((helpers.STORAGE_PATH / 'Falco' / 'models').iterdir())


@pytest.mark.parametrize('name,data,images,error', [
    ('empty.dae', b'<COLLADA/>', (), 'no mesh faces'),
    ('gun.dae', _dae('eyes.bmp'), [('eyes.bmp', _image('BMP')[:54])], 'readable BMP'),
])
def test_unusable_uploads_are_refused(editor, vault, name, data, images, error):
    response = _upload_dae(editor, data, images, filename=name)
    assert response.status_code == 400
    assert error in response.get_json()['error']
    assert not list((vault.storage / 'Falco' / 'models').iterdir())


def _export_writes_textures(cmd):
    """What `--model export` leaves: the .dae, its textures beside it under
    fixed names, and a .textures.json sidecar."""
    dae = Path(cmd[-1])
    dae.write_bytes(_dae())
    (dae.parent / 'Texture_0_CMP.png').write_text(dae.stem)
    (dae.parent / (dae.name + '.textures.json')).write_text('{}')


def test_each_gun_keeps_its_own_textures(editor, fake_tool, vault, monkeypatch):
    """Two guns uploaded from .dat files. Both used to export into Falco/models/,
    and the second one's Texture_0_CMP.png overwrote the first's."""
    _calls, outcome = fake_tool
    outcome['write'] = _export_writes_textures
    _project_fighter(vault, monkeypatch, 'Falco', GUN, _fighter_dat(GUN['model_path']))
    mods = [_upload(editor, 'PlFc.dat').get_json()['mod'] for _ in range(2)]
    assert mods[0]['id'] != mods[1]['id']
    for mod in mods:
        assert mod['model_file'] == f"models/{mod['id']}/{mod['id']}.dae"
        dae = vault.storage / 'Falco' / mod['model_file']
        assert dae.read_bytes() == _dae()
        assert (dae.parent / 'Texture_0_CMP.png').read_text() == mod['id']
        assert not list(dae.parent.glob('*.dat'))


@pytest.mark.parametrize(('character', 'extra_type', 'filename'), [
    ('Peach', 'toad', 'PlPe.dat'),
    ('Young Link', 'milk', 'PlCl.dat'),
])
def test_article_dat_installs_from_the_saved_native_model(
        character, extra_type, filename, editor, fake_tool, vault, monkeypatch):
    calls, outcome = fake_tool
    outcome['write'] = _export_writes_textures
    selection = {'character': character, 'extraType': extra_type}
    config = get_extra_type(character, extra_type)
    donor = _fighter_dat(config['model_path'], marker=b'custom article materials')
    target = _project_fighter(vault, monkeypatch, character, config, _fighter_dat(config['model_path']),
                              filename=f'fighter/{filename}')
    decoy = vault.touch('project', 'files', filename, data=b'decoy with the canonical name')
    created = editor.post('/api/mex/storage/models/create', data={
        **selection, 'file': (io.BytesIO(donor), filename), 'name': 'Native article',
    })
    assert created.status_code == 200, created.get_json()
    mod = created.get_json()['mod']
    dae = vault.storage / character / mod['model_file']
    native = dae.with_suffix('.dat')
    assert native.read_bytes() == donor

    result = _fighter_dat(config['model_path'], marker=b'project with copied article')
    outcome['write'] = lambda cmd: Path(cmd[-1]).write_bytes(result)
    # A second active slot can share the display name and the canonical DAT
    # basename. The selected slot's own path wins over both ambiguities.
    vault.touch('project', 'data', 'fighters', '000.json', data=json.dumps({
        'name': character, 'files': {'fighterDataPath': filename,
                                    'fighterDataSymbol': config['model_path'].split('/')[0]},
    }).encode())
    selected = {**selection, 'modId': mod['id'], 'fighterId': 1}
    response = editor.post('/api/mex/storage/models/install', json=selected)
    assert response.status_code == 200, response.get_json()
    assert calls[-1][1:6] == ['--model', 'copy', str(target),
                             get_extra_type(character, extra_type)['model_path'], str(native)]
    assert target.read_bytes() == result
    assert decoy.read_bytes() == b'decoy with the canonical name'

    # An entry created before the original DAT was kept still installs from COLLADA.
    native.unlink()
    response = editor.post('/api/mex/storage/models/install', json=selected)
    assert response.status_code == 200, response.get_json()
    assert calls[-1][1:6] == ['--model', 'import', str(target),
                             get_extra_type(character, extra_type)['model_path'], str(dae)]


def test_deleting_a_gun_removes_its_folder(editor, fake_tool, vault, monkeypatch):
    _calls, outcome = fake_tool
    outcome['write'] = _export_writes_textures
    _project_fighter(vault, monkeypatch, 'Falco', GUN, _fighter_dat(GUN['model_path']))
    keep, gone = (_upload(editor, 'PlFc.dat').get_json()['mod'] for _ in range(2))
    response = editor.post('/api/mex/storage/models/delete',
                           json={'character': 'Falco', 'extraType': 'gun', 'modId': gone['id']})
    assert response.status_code == 200, response.get_json()
    assert sorted(p.name for p in (vault.storage / 'Falco' / 'models').iterdir()) == [keep['id']]
    assert [m['id'] for m in vault.read()['characters']['Falco']['extras']['gun']] == [keep['id']]


def test_deleting_an_older_flat_gun_keeps_the_shared_textures(tmp_path):
    """A gun stored before the per-gun folders loses its .dae and sidecar; the
    textures stay, since another gun of that time may use the same names."""
    flat = tmp_path / 'models'
    flat.mkdir()
    for name in ('gun_old.dae', 'gun_old.dae.textures.json', 'Texture_0_CMP.png', 'gun_other.dae'):
        (flat / name).write_text('x')
    models.remove_model_files(tmp_path, 'models/gun_old.dae', 'gun_old')
    assert sorted(p.name for p in flat.iterdir()) == ['Texture_0_CMP.png', 'gun_other.dae']


# --------------------------------------------------------------------------
# restore-vanilla for a model extra
# --------------------------------------------------------------------------

@pytest.fixture
def project(vault, monkeypatch):
    target = _project_fighter(vault, monkeypatch, 'Falco', GUN, _fighter_dat(GUN['model_path'], marker=b'custom gun'))
    reference = vault.touch('test-base', 'files', 'PlFc.dat', data=_fighter_dat(GUN['model_path']))
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda name, **kw: reference)
    return vault.client(project_extras, 'extras_bp'), target, reference


def _restore(client):
    return client.post('/api/mex/storage/extras/restore-vanilla',
                       json={'character': 'Falco', 'extraType': 'gun'})


def test_restore_vanilla_copies_the_model_from_the_reference(project, fake_tool):
    client, target, reference = project
    calls, outcome = fake_tool
    # the copy writes its output DAT, which then replaces the project's
    outcome['write'] = lambda cmd: Path(cmd[-1]).write_bytes(b'project with the vanilla gun')
    response = _restore(client)
    assert response.status_code == 200, response.get_json()
    assert calls == [[str(helpers.HSDRAW_VIEWER_PATH), '--model', 'copy', str(target),
                      GUN['model_path'], str(reference), calls[0][-1]]]
    assert Path(calls[0][-1]).name == target.name
    assert not Path(calls[0][-1]).parent.exists()
    assert target.read_bytes() == b'project with the vanilla gun'
    assert not target.with_name('PlFc_temp.dat').exists()


def test_failed_restore_leaves_the_project_dat_alone(project, fake_tool):
    client, target, _reference = project
    _calls, outcome = fake_tool
    outcome['write'] = lambda cmd: Path(cmd[-1]).write_bytes(b'half written')
    outcome['result'] = _done('ERROR: Could not find JOBJ at path in the source DAT: x\n', returncode=1)
    response = _restore(client)
    assert response.status_code == 409
    assert 'Could not find JOBJ' in response.get_json()['error']
    assert b'custom gun' in target.read_bytes()
    assert not target.with_name('PlFc_temp.dat').exists()


def test_restore_without_a_vanilla_reference_says_so(project, fake_tool, monkeypatch):
    client, target, _reference = project
    calls, _outcome = fake_tool
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda name, **kw: None)
    response = _restore(client)
    assert response.status_code == 409
    assert 'No vanilla PlFc.dat' in response.get_json()['error']
    assert calls == []
    assert b'custom gun' in target.read_bytes()


# --------------------------------------------------------------------------
# slow: the real HSDRawViewer on vanilla fighter DATs
# --------------------------------------------------------------------------

SKELETON, SKELETON_ROOT = 1, 2
POBJ_ENVELOPE = 1 << 13


def _article_joints(path):
    """[(joint flags, parent index, [PObj flags of each DObj's PObjs])] of
    Falco's gun article, depth first."""
    d = Path(path).read_bytes()
    _size, data_size, relocs, roots, refs = struct.unpack_from('>5I', d, 0)
    table = 0x20 + data_size + relocs * 4
    strings = table + (roots + refs) * 8
    named = {}
    for i in range(roots):
        offset, name = struct.unpack_from('>2I', d, table + i * 8)
        named[d[strings + name:d.index(b'\0', strings + name)].decode()] = offset

    def u32(offset):
        return struct.unpack_from('>I', d, 0x20 + offset)[0]

    articles = u32(named['ftDataFalco'] + 0x48)
    root = u32(u32(u32(articles + 4) + 0x10))      # Articles_1 -> Model_ -> RootModelJoint
    out = []

    def walk(joint, parent):
        while joint:
            index = len(out)
            pobjs = []
            dobj = u32(joint + 0x10)
            while dobj:
                pobj = u32(dobj + 0x0C)
                while pobj:
                    pobjs.append(struct.unpack_from('>H', d, 0x20 + pobj + 0x0C)[0])
                    pobj = u32(pobj + 0x04)
                dobj = u32(dobj + 0x04)
            out.append((u32(joint + 0x04), parent, pobjs))
            walk(u32(joint + 0x08), index)
            joint = u32(joint + 0x0C)
    walk(root, None)
    return out


def _unskinned_envelopes(joints):
    """Envelope PObjs the game cannot draw: no SKELETON / SKELETON_ROOT joint
    at or above theirs (displayfunc.c line 422, HSD_JObjFindSkeleton)."""
    bad = 0
    for flags, parent, pobjs in joints:
        skeleton = flags & (SKELETON | SKELETON_ROOT)
        walk = parent
        while not skeleton and walk is not None:
            skeleton = joints[walk][0] & (SKELETON | SKELETON_ROOT)
            walk = joints[walk][1]
        if not skeleton:
            bad += sum(1 for pobj in pobjs if pobj & POBJ_ENVELOPE)
    return bad


@pytest.fixture
def real_tool(request, tmp_path, monkeypatch):
    exe = Path(core.config.HSDRAW_EXE)
    if not exe.is_file():
        pytest.skip(f'HSDRawViewer is not fetched here ({exe})')
    filename = getattr(request, 'param', 'PlFc.dat')
    reference = vanilla_refs.ensure_vanilla_ref(filename)
    if reference is None:
        pytest.skip(f'No vanilla {filename} (record a vanilla ISO first)')
    monkeypatch.setattr(helpers, 'HSDRAW_VIEWER_PATH', exe)
    vanilla = tmp_path / 'vanilla' / filename
    vanilla.parent.mkdir()
    shutil.copyfile(reference, vanilla)
    return vanilla


def _skinned_gun(work, vanilla):
    """The vanilla gun as a skinned model: exported, with the `_SINGLE` mesh
    names that make the import bind each mesh rigidly taken off, so every
    mesh imports as envelope-weighted geometry on the article's root joint --
    the shape of a gun modelled on the root (the reported one)."""
    export = work / 'export'
    export.mkdir()
    models.extract_model_from_dat(vanilla, GUN['model_path'], export / 'gun.dae')
    skinned = work / 'skinned'
    shutil.copytree(export, skinned)
    dae = skinned / 'gun.dae'
    dae.write_text(dae.read_text(encoding='utf-8').replace('_SINGLE', ''), encoding='utf-8')
    return dae


@pytest.mark.slow
def test_skinned_gun_import_keeps_a_skeleton_over_its_envelopes(real_tool, tmp_path):
    vanilla = real_tool
    assert all(not flags & (SKELETON | SKELETON_ROOT) for flags, _p, _d in _article_joints(vanilla))
    dae = _skinned_gun(tmp_path, vanilla)
    installed = tmp_path / 'PlFc_skinned.dat'
    models.import_model_to_dat(vanilla, GUN['model_path'], dae, installed)
    models.check_model_layout(vanilla, installed, GUN['model_path'])
    joints = _article_joints(installed)
    assert sum(1 for _f, _p, pobjs in joints for pobj in pobjs if pobj & POBJ_ENVELOPE) > 0
    assert _unskinned_envelopes(joints) == 0


@pytest.mark.slow
def test_model_copy_puts_the_vanilla_gun_back(real_tool, tmp_path):
    vanilla = real_tool
    dae = _skinned_gun(tmp_path, vanilla)
    project = tmp_path / 'PlFc.dat'
    models.import_model_to_dat(vanilla, GUN['model_path'], dae, project)
    assert _article_joints(project) != _article_joints(vanilla)
    restored = tmp_path / 'PlFc_restored.dat'
    models.copy_model_between_dats(project, GUN['model_path'], vanilla, restored)
    assert _article_joints(restored) == _article_joints(vanilla)


@pytest.mark.slow
@pytest.mark.parametrize(('character', 'extra_type', 'real_tool'), [
    ('Peach', 'toad', 'PlPe.dat'),
    ('Young Link', 'milk', 'PlCl.dat'),
], indirect=['real_tool'])
def test_article_model_round_trip(character, extra_type, real_tool, editor, vault, monkeypatch, tmp_path):
    vanilla = real_tool
    config = get_extra_type(character, extra_type)
    assert config['type'] == 'model'
    assert config['target_file'] == vanilla.name
    target = _project_fighter(vault, monkeypatch, character, config, vanilla.read_bytes())
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda _name, **kw: vanilla)

    base = '/api/mex/storage'
    selection = {'character': character, 'extraType': extra_type}
    created = editor.post(f'{base}/models/create', data={
        **selection, 'file': (io.BytesIO(vanilla.read_bytes()), vanilla.name), 'name': 'Vanilla model',
    })
    assert created.status_code == 200, created.get_json()
    mod = created.get_json()['mod']
    listed = editor.get(f'{base}/extras/list/{character}')
    assert listed.status_code == 200, listed.get_json()
    assert listed.get_json()['extras'][extra_type] == [mod]

    original = vault.storage / character / mod['model_file']
    geometry = ElementTree.parse(original).findall('.//{*}geometry')
    assert geometry
    installed = editor.post(f'{base}/models/install', json={**selection, 'modId': mod['id']})
    assert installed.status_code == 200, installed.get_json()
    assert target.read_bytes() != vanilla.read_bytes()
    reexported = tmp_path / 'installed.dae'
    models.extract_model_from_dat(target, config['model_path'], reexported)
    assert len(ElementTree.parse(reexported).findall('.//{*}geometry')) == len(geometry)

    response = editor.post(f'{base}/extras/restore-vanilla', json=selection)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['restored_components'] == ['model']
    restored = tmp_path / original.name
    models.extract_model_from_dat(target, config['model_path'], restored)
    # Ignore COLLADA's export timestamps. The restored model and its textures
    # should export identically to the original vanilla article.
    original_xml, restored_xml = (ElementTree.parse(path).getroot() for path in (original, restored))
    for root in (original_xml, restored_xml):
        root.remove(root.find('{*}asset'))
    assert ElementTree.tostring(restored_xml) == ElementTree.tostring(original_xml)
    for texture in original.parent.glob('*.png'):
        with Image.open(texture) as before, Image.open(restored.with_name(texture.name)) as after:
            assert after.size == before.size
            assert after.convert('RGBA').tobytes() == before.convert('RGBA').tobytes(), texture.name


def test_article_with_different_joints_is_refused_at_import(editor, fake_tool, vault, monkeypatch):
    config = get_extra_type('Young Link', 'milk')
    jobj = config['model_path']
    original = _fighter_dat(jobj)
    project = _project_fighter(vault, monkeypatch, 'Young Link', config, original)
    response = editor.post('/api/mex/storage/models/create', data={
        'character': 'Young Link', 'extraType': 'milk',
        'file': (io.BytesIO(_fighter_dat(jobj, child=True)), 'PlCl.dat'),
    })
    assert response.status_code == 400 and 'different joint layout' in response.get_json()['error']
    assert fake_tool[0] == [] and project.read_bytes() == original
    assert vault.read()['characters'] == {}


def test_dae_layout_is_checked_by_the_model_tool_at_import(editor, fake_tool, vault, monkeypatch):
    monkeypatch.setattr(model_routes, 'validate_dae_model', models.validate_dae_model)
    config = get_extra_type('Young Link', 'milk')
    joint = config['model_path']
    original = _fighter_dat(joint)
    project = _project_fighter(vault, monkeypatch, 'Young Link', config, original)
    calls, current = fake_tool
    current['write'] = lambda cmd: Path(cmd[-1]).write_bytes(_fighter_dat(joint, child=True))
    response = editor.post('/api/mex/storage/models/create', data={
        'character': 'Young Link', 'extraType': 'milk',
        'file': (io.BytesIO(_dae()), 'bottle.dae'),
    })
    assert response.status_code == 400 and 'different joint layout' in response.get_json()['error']
    assert calls[0][2:5] == ['import', str(project), joint]
    assert project.read_bytes() == original and vault.read()['characters'] == {}


@pytest.mark.parametrize('duplicate', [False, True], ids=['fighter-missing', 'fighter-ambiguous'])
def test_vault_gun_import_uses_vanilla_with_an_unusable_project(editor, fake_tool, vault, monkeypatch, duplicate):
    monkeypatch.setattr(model_routes, 'validate_dae_model', models.validate_dae_model)
    joint = GUN['model_path']
    original = _fighter_dat(joint)
    reference = vault.touch('vanilla', 'PlFc.dat', data=original)
    project = vault.touch('project', 'fixture.mexproj', data=b'{}')
    monkeypatch.setattr('core.state.get_current_project_path', lambda: project)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda _name: reference)
    if duplicate:
        fighter = {'name': 'Falco', 'files': {'fighterDataPath': 'PlFc.dat', 'fighterDataSymbol': 'ftDataFalco'}}
        for slot in ('001.json', '002.json'):
            vault.touch('project', 'data', 'fighters', slot, data=json.dumps(fighter).encode())
        vault.touch('project', 'files', 'PlFc.dat', data=original)

    calls, current = fake_tool
    current['write'] = lambda cmd: Path(cmd[-1]).write_bytes(original)
    response = _upload_dae(editor, _dae())
    assert response.status_code == 200, response.get_json()
    assert calls[0][2:5] == ['import', str(reference), joint]
    assert reference.read_bytes() == original


@pytest.mark.slow
@pytest.mark.parametrize(('character', 'real_tool'), [('Fox', 'PlFx.dat'), ('Falco', 'PlFc.dat')],
                         indirect=['real_tool'])
def test_legacy_gun_with_an_extra_joint_imports_installs_and_restores(
        character, real_tool, editor, vault, monkeypatch, tmp_path):
    config = get_extra_type(character, 'gun')
    joint = config['model_path']
    vanilla = real_tool
    original = vanilla.read_bytes()
    target = _project_fighter(vault, monkeypatch, character, config, original)
    monkeypatch.setattr(model_routes, 'validate_dae_model', models.validate_dae_model)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda _name: vanilla)

    dae = tmp_path / 'gun.dae'
    models.extract_model_from_dat(vanilla, joint, dae)
    with minidom.parse(str(dae)) as document:
        last = [node for node in document.getElementsByTagName('node')
                if node.getAttribute('type') == 'JOINT'][-1]
        extra = document.createElement('node')
        for attribute in ('id', 'sid', 'name'):
            extra.setAttribute(attribute, 'ExtraJoint')
        extra.setAttribute('type', 'JOINT')
        extra.appendChild(last.getElementsByTagName('matrix')[0].cloneNode(deep=True))
        last.appendChild(extra)
        dae.write_bytes(document.toxml(encoding='utf-8'))

    selection = {'character': character, 'extraType': 'gun'}
    before = article_joint_layout(read_fighter_dat(vanilla), joint)
    # The same legacy native command can build a gun before or after the Vault
    # round trip. Save it as a fighter DAT to exercise the export path as well.
    donor = tmp_path / 'custom.dat'
    models.import_model_to_dat(vanilla, joint, dae, donor)
    changed = article_joint_layout(read_fighter_dat(donor), joint)
    assert changed == (before[0], (*before[1], len(before[1]) - 1))
    for file, textures in ((dae, sorted(tmp_path.glob('*.png'))), (donor, [])):
        created = editor.post('/api/mex/storage/models/create', data={
            **selection, 'file': (io.BytesIO(file.read_bytes()), file.name),
            'textures': [(io.BytesIO(path.read_bytes()), path.name) for path in textures],
        })
        assert created.status_code == 200, created.get_json()
        mod_id = created.get_json()['mod']['id']
        installed = editor.post('/api/mex/storage/models/install', json={**selection, 'modId': mod_id})
        assert installed.status_code == 200, installed.get_json()
        assert article_joint_layout(read_fighter_dat(target), joint) == changed

        restored = editor.post('/api/mex/storage/extras/restore-vanilla', json=selection)
        assert restored.status_code == 200, restored.get_json()
        assert article_joint_layout(read_fighter_dat(target), joint) == before


def _sword_bytes(path):
    # ftCo_800C2600 resolves the fighter's special attributes and reads the two edges.
    from shared.rendering.dat_colours import Dat
    dat = Dat(path.read_bytes())
    attrs = dat.ptr(dict(dat.roots)['ftDataClink'] + 4)
    return dat.raw(attrs + 0x6E, 3), dat.raw(attrs + 0x72, 3)


def _install(client, kind, mod_id):
    route = 'models' if kind == 'milk' else 'extras'
    return client.post(f'/api/mex/storage/{route}/install',
                       json={'character': 'Young Link', 'extraType': kind, 'modId': mod_id})


TRAIL = (bytes.fromhex('FF2090'), bytes.fromhex('13ECB0'))


def _trail_mod(client):
    colors = {key: {'color': value.hex()} for key, value in zip(('inner', 'outer'), TRAIL)}
    response = client.post('/api/mex/storage/extras/create', json={
        'character': 'Young Link', 'extraType': 'sword', 'name': 'Trail', 'modifications': colors,
    })
    assert response.status_code == 200, response.get_json()
    return response.get_json()['mod']['id']


def _bottle_mod(client, raw):
    response = client.post('/api/mex/storage/models/create', data={
        'character': 'Young Link', 'extraType': 'milk', 'file': (io.BytesIO(raw), 'PlCl.dat'),
    })
    assert response.status_code == 200, response.get_json()
    return response.get_json()['mod']['id']


def _restore_bottle(client):
    return client.post('/api/mex/storage/extras/restore-vanilla',
                       json={'character': 'Young Link', 'extraType': 'milk'})


def test_project_file_writes_serialize_and_use_private_outputs(editor, fake_tool, vault, monkeypatch):
    config = get_extra_type('Young Link', 'milk')
    raw = _fighter_dat(config['model_path'], sword=('00FFFF', 'FFFFFF'))
    target = _project_fighter(vault, monkeypatch, 'Young Link', config, raw)
    reference = vault.touch('test-base', 'files', 'PlCl.dat', data=raw)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda *_: reference)
    calls, current = fake_tool
    current['write'] = _export_writes_textures
    milk, sword = _bottle_mod(editor, raw), _trail_mod(editor)
    entering, read_target, finish = Event(), Event(), Event()
    staging_paths = []

    def copy(cmd):
        old = Path(cmd[3]).read_bytes()
        stage = Path(cmd[-1])
        staging_paths.append(stage)
        stage.write_bytes(old)
        if len(staging_paths) == 1:
            read_target.set()
            assert finish.wait(5)

    lock = helpers.project_dat_lock

    def mark_color_lock(*args):
        if not entering.is_set() and read_target.is_set():
            entering.set()
        return lock(*args)

    monkeypatch.setattr(helpers, 'project_dat_lock', mark_color_lock)
    current['write'] = copy
    with ThreadPoolExecutor(max_workers=2) as executor:
        installing = executor.submit(_install, editor, 'milk', milk)
        assert read_target.wait(5)
        coloring = executor.submit(_install, editor, 'sword', sword)
        try:
            assert entering.wait(5)
            # Wait briefly for the real color request, which would have finished
            # if it took no lock. The model has already read the old DAT.
            from concurrent.futures import TimeoutError
            with pytest.raises(TimeoutError):
                coloring.result(timeout=0.2)
            assert target.read_bytes() == raw
        finally:
            finish.set()
        assert installing.result().status_code == coloring.result().status_code == 200
    restored = _restore_bottle(editor)
    assert restored.status_code == 200, restored.get_json()
    assert _sword_bytes(target) == TRAIL
    assert len(set(staging_paths)) == 2 and all(not p.parent.exists() for p in staging_paths)
    assert [cmd[2] for cmd in calls] == ['export', 'copy', 'copy']


def test_missing_effect_pointer_refuses_install_and_restore(editor, vault, monkeypatch):
    config = get_extra_type('Young Link', 'milk')
    raw = bytearray(_fighter_dat(config['model_path'], sword=('00FFFF', 'FFFFFF')))
    # Remove the attributes relocation while leaving the old color bytes.
    struct.pack_into('>I', raw, 32 + 0x240, 0x0C)
    struct.pack_into('>I', raw, 32 + 0x0C, 0x60)
    target = _project_fighter(vault, monkeypatch, 'Young Link', config, raw)
    sword = _trail_mod(editor)
    response = _install(editor, 'sword', sword)
    assert response.status_code == 409 and 'Could not find Sword Trail' in response.get_json()['error']
    response = editor.post('/api/mex/storage/extras/restore-vanilla',
                           json={'character': 'Young Link', 'extraType': 'sword'})
    assert response.status_code == 409 and 'Could not find Sword Trail' in response.get_json()['error']
    assert target.read_bytes() == raw


@pytest.mark.slow
@pytest.mark.parametrize('real_tool', ['PlCl.dat'], indirect=True)
def test_native_bottle_and_trail_install_in_both_orders(real_tool, editor, vault, monkeypatch):
    config = get_extra_type('Young Link', 'milk')
    original = real_tool.read_bytes()
    target = _project_fighter(vault, monkeypatch, 'Young Link', config, original)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', lambda _name: real_tool)
    milk, sword = _bottle_mod(editor, original), _trail_mod(editor)
    vanilla_offset = fighter_effect_offsets(target, 'sword')['inner']['start']
    for order in [('milk', 'sword'), ('sword', 'milk')]:
        target.write_bytes(original)
        for kind in order:
            response = _install(editor, kind, {'milk': milk, 'sword': sword}[kind])
            assert response.status_code == 200, response.get_json()
        assert fighter_effect_offsets(target, 'sword')['inner']['start'] != vanilla_offset
        assert _sword_bytes(target) == TRAIL
        response = _restore_bottle(editor)
        assert response.status_code == 200, response.get_json()
        assert _sword_bytes(target) == TRAIL


@pytest.mark.slow
@pytest.mark.parametrize('character,real_tool', [('Fox', 'PlFx.dat'), ('Falco', 'PlFc.dat')], indirect=['real_tool'])
def test_gun_rewrite_moves_sibling_effects(character, real_tool, tmp_path):
    from vault.extras import sideb_model
    target = tmp_path / 'rewritten.dat'
    cfg = get_extra_type(character, 'gun')
    gun = tmp_path / 'gun.dae'
    models.extract_model_from_dat(real_tool, cfg['model_path'], gun)
    models.import_model_to_dat(real_tool, cfg['model_path'], gun, target)
    for extra in ('laser', 'sideb'):
        if character == 'Falco' and extra == 'sideb':
            assert sideb_model.colors(target.read_bytes()) == sideb_model.colors(real_tool.read_bytes())
            continue
        before = fighter_effect_offsets(real_tool, extra)
        after = fighter_effect_offsets(target, extra)
        assert before != after
        assert read_current_colors(real_tool, before) == read_current_colors(target, after)
