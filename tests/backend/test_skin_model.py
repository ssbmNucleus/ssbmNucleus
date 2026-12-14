"""The Model tab only edits compatible copies and leaves its inputs alone."""
import zipfile
from xml.etree import ElementTree as ET

import pytest

from vault import model_editor as editor
from vault.routes import model_editor as routes


def test_rejects_changed_skin_and_cross_fighter_id(vault):
    vault.write({'characters': {'Mario': {'skins': [{'id': 'red', 'costume_code': 'PlMrNr'}]}}})
    folder = editor.config.STORAGE_PATH / 'Mario'
    folder.mkdir(exist_ok=True)
    with zipfile.ZipFile(folder / 'red.zip', 'w') as z:
        z.writestr('PlMrNrMod.dat', b'replacement')
    client = vault.client(routes, 'model_editor_bp')
    data = dict(character='Mario', skinId='red', revision='outdated')
    response = client.post('/api/mex/model-editor/save', json=data)
    assert response.status_code == 400 and 'changed' in response.json['error']
    for fighter in ('Fox', '../Mario'):
        response = client.post('/api/mex/model-editor/open', json={**data, 'character': fighter})
        assert response.status_code == 400
    assert list(folder.iterdir()) == [folder / 'red.zip']


@pytest.mark.parametrize('bad', [dict(scale=0), dict(index=-1), dict(move=[0, 0, float('nan')]),
                                 dict(swap='false'), dict(move=[1, 2]), dict(index=2)])
def test_bad_part_edits_never_reach_blender(bad):
    edit = dict(index=1, scale=1.5, move=[0, 1, 0])
    with pytest.raises(ValueError):
        editor._validate([{**edit, **bad}], 2)


def test_swap_takes_donor_mesh_weights_and_image_but_keeps_target_binding(tmp_path, monkeypatch):
    from types import SimpleNamespace

    def costume(name):
        c = editor.Costume.__new__(editor.Costume)
        c.scene = ET.ElementTree(ET.fromstring(f"""
            <COLLADA><node type="JOINT" id="head"><matrix>1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1</matrix></node>
              <library_geometries><geometry id="hat"><mesh>{name}</mesh>
                <triangles material="{name}"/></geometry></library_geometries>
              <library_controllers><controller id="hat-rig"><skin source="#hat"><weights>{name}</weights></skin></controller></library_controllers>
            </COLLADA>"""))
        c.objects = {0: 0}
        c.meshes = c.scene.findall('.//geometry')
        c.dat = tmp_path / (name + '.dat')
        c.dae = tmp_path / (name + '.dae')
        c.native = SimpleNamespace(raw=name.encode() * 3)
        c.dat.write_bytes(c.native.raw)
        c.texture = lambda index: ((14, 8, 8), slice(1, 2))
        return c

    base, donor = costume('A'), costume('B')
    # A hidden slot in the target is absent from its controller list.
    donor.scene.find('.//library_controllers').insert(0, ET.fromstring(
        '<controller id="other"><skin source="#other"><weights>wrong</weights></skin></controller>'))
    matrix = donor.scene.find('.//matrix')
    matrix.text = '1 0 0 0.1 0 1 0 0 0 0 1 0 0 0 0 1'
    with pytest.raises(ValueError, match='different skeletons'):
        base.swap(donor, {0})
    matrix.text = '1 0 0 0.00001 0 1 0 0 0 0 1 0 0 0 0 1'
    monkeypatch.setattr(editor, '_texture_users', lambda path: ([], {0: {0, 1}}))
    with pytest.raises(ValueError, match='shares'):
        base.swap(donor, {0})
    assert base.dat.read_bytes() == b'AAA'
    monkeypatch.setattr(editor, '_texture_users', lambda path: ([], {0: {0}}))
    base.swap(donor, {0})
    result = ET.parse(base.dae)
    assert result.findtext('.//mesh') == result.findtext('.//weights') == 'B'
    assert result.find('.//triangles').get('material') == 'A'
    assert base.dat.read_bytes() == b'ABA'
    assert donor.dat.read_bytes() == b'BBB'


def test_low_detail_follows_the_same_side_but_not_an_emblem_or_an_alternate():
    left = [(-3, -1), (0, 2), (0, 1)]
    right = [(1, 3), (0, 2), (0, 1)]
    bounds = {0: left, 1: right, 2: right, 3: left, 4: left,
              5: [(0, 1)] * 3, 6: [(-2, 3)] * 3}
    hidden = {2: 'low-poly', 3: 'low-poly', 4: 'alternate', 6: 'low-poly'}
    users = {0: [0, 1, 2, 3, 4], 1: [5, 6]}
    assert editor._link_copies(bounds, users, hidden) == {0: [3], 1: [2]}


@pytest.mark.parametrize('failure', ['missing', 'failed', 'timeout', 'no-output'])
def test_blender_failure_never_publishes_a_skin(vault, monkeypatch, tmp_path, failure):
    from types import SimpleNamespace

    vault.write({'characters': {'Mario': {'skins': [{'id': 'original'}]}}})
    folder = editor.config.STORAGE_PATH / 'Mario'
    folder.mkdir(exist_ok=True)
    original = folder / 'original.zip'
    original.write_bytes(b'unchanged')
    before = vault.read()
    monkeypatch.setattr(editor, 'Costume', lambda *a, **kw: SimpleNamespace(meshes=[1], copies={}))
    blender = tmp_path / 'blender.exe'
    monkeypatch.setenv('RIGSWAP_BLENDER4', str(blender))
    if failure != 'missing':
        blender.touch()

    def run(args, **kwargs):
        assert args[0] == blender
        if failure == 'timeout':
            raise editor.subprocess.TimeoutExpired(args, 90)
        return SimpleNamespace(returncode=1 if failure == 'failed' else 0)

    monkeypatch.setattr(editor.subprocess, 'run', run)
    client = vault.client(routes, 'model_editor_bp')
    response = client.post('/api/mex/model-editor/save', json=dict(
        character='Mario', skinId='original', revision='current', name='Changed',
        edits=[dict(index=0, scale=2, move=[0, 0, 0])]))
    assert response.status_code == 400
    assert 'Blender' in response.json['error']
    assert vault.read() == before
    assert list(folder.iterdir()) == [original]
    assert original.read_bytes() == b'unchanged'


def test_cannot_hide_the_last_visible_part_even_with_empty_and_low_detail_slots(monkeypatch):
    from types import SimpleNamespace

    visible = ET.fromstring('<geometry><triangles><p>0 1 2</p></triangles></geometry>')
    empty = ET.fromstring('<geometry><triangles><p/></triangles></geometry>')
    model = SimpleNamespace(meshes=[visible, empty, visible], copies={}, hidden={2: 'low-poly'})
    monkeypatch.setattr(editor, 'Costume', lambda *args, **kwargs: model)
    with pytest.raises(ValueError, match='main part visible'):
        editor.edit(dict(character='Mario', skinId='one', revision='current', name='Copy',
                         edits=[dict(index=0, hidden=True, scale=1, move=[0, 0, 0])]), save=True)


def test_untextured_parts_get_locations_and_empty_slots_stay_addressable():
    parts = [dict(label=None, variant=None, positions=[-1, 0, 0, -1, 1, 0]),
             dict(label='Head', variant=None, positions=[0, 5, 0]),
             dict(label=None, variant='alternate', positions=[2, 4, 0]),
             dict(label=None, variant=None, positions=[])]
    editor._name_unmapped(parts)
    assert [p['label'] for p in parts] == ['Lower left', 'Head', 'Upper right', 'Empty slot']


def test_only_edited_geometry_is_replaced_and_unused_vertices_are_not_copied(tmp_path):
    """Two draws share a position array. The second draw keeps its own bytes."""
    import struct

    from shared.rendering.dat_colours import Dat

    def costume(name, position):
        # One root joint, two DObjs and polygons, one indexed XYZ descriptor.
        data = bytearray(4096)
        pointers = {16: 64, 68: 80, 76: 96, 92: 120, 104: 144, 112: 224, 128: 144, 136: 256, 164: 288}
        for offset, target in pointers.items():
            struct.pack_into('>I', data, offset, target)
        struct.pack_into('>IIII', data, 144, 9, 3, 1, 3)
        struct.pack_into('>H', data, 162, 6)
        struct.pack_into('>I', data, 168, 255)
        for polygon, display in [(96, 224), (120, 256)]:
            struct.pack_into('>H', data, polygon + 14, 1)
            struct.pack_into('>BHHHH', data, display, 0x90, 3, 200, 1, 200)
        struct.pack_into('>hhh', data, 288 + 6 * 200, position, 2, 3)
        table = struct.pack('>9I', *sorted(pointers)) + bytes(8) + b'PlySample_Share_joint\0'
        header = struct.pack('>5I12x', 32 + len(data) + len(table), len(data), len(pointers), 1, 0)
        path = tmp_path / name
        path.write_bytes(header + data + table)
        return path

    original, converted = costume('source.dat', 4), costume('converted.dat', 15)
    output = editor.finish_model(original, converted, [dict(index=0)])
    saved = Dat(output)
    assert len(output) < len(original.read_bytes()) + 512
    assert saved.ptr(92) == 120
    assert saved.raw(256, 32) == Dat(original.read_bytes()).raw(256, 32)
    assert saved.u16(288 + 6 * 200) == 4
    polygon = saved.ptr(76)
    display = saved.ptr(polygon + 16)
    assert saved.raw(display, 9) == struct.pack('>BHHHH', 0x90, 3, 0, 1, 0)
    assert saved.u16(saved.ptr(saved.ptr(polygon + 8) + 20)) == 15
    hidden = Dat(editor.finish_model(original, converted, [dict(index=0, hidden=True)]))
    assert hidden.raw(224, 32) == bytes(32)
    assert hidden.raw(256, 32) == saved.raw(256, 32)
