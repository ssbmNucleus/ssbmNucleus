"""Edit a Vault costume in bind pose and import the result as a new skin."""
import base64
import hashlib
import json
import math
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from core import config, gates
from core.costume_files import find_costume_archive_name
from core.metadata import load_metadata
from core.viewer_tools import VIEWER_CHAR_PREFIXES, find_fighter_data_file, find_vanilla_costume_file
from shared.rendering import part_identity
from shared.rendering.datprobe import DatFile, HEADER_SIZE, gx_image_size
from shared.rendering.lowpoly import hidden_objects
from shared.rendering.lowpoly_promote import _iter_dobjs, _share_joint_root, costume_slot_for_code
from shared.rendering.paint_pair import find_paint_partner
from vault.catalog.bundles import read_member
from vault.model_polygons import finish_model, texture_animations
from vault.importing.unified.characters import import_character_costume


def _run(args, cwd):
    result = subprocess.run(args, cwd=cwd, timeout=90, capture_output=True, **config.get_subprocess_args())
    if result.returncode:
        raise ValueError(f'{Path(args[0]).stem} could not process this model.')


def _blender():
    override = os.environ.get('RIGSWAP_BLENDER4')
    if override:
        if Path(override).is_file():
            return Path(override).resolve()
    elif gates.enabled('assistant'):
        from randall.model_import.tools import assemble, service
        entry = service.entry()
        if entry and assemble.blender_current(service.tools_root(), entry):
            return assemble.blender_exe(service.tools_root(), entry)
    raise ValueError('Blender 4.3.2 is missing. Install Model import tools in Settings → Nucleus → AI, then save again.')


def _transform(folder, edits):
    (folder / 'edits.json').write_text(json.dumps(edits))
    blender = _blender()
    try:
        _run([blender, '--background', '--factory-startup', '--disable-autoexec', '--threads', '2',
              '--python-exit-code', '1', '--python', Path(__file__).with_name('model_blender.py'), '--', folder], folder)
        if not (folder / 'edited.dae').is_file() or not (folder / 'edited.dae').stat().st_size:
            raise ValueError('Missing output')
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Blender timed out. No skin was saved. Try again.') from exc
    except (OSError, ValueError) as exc:
        raise ValueError('Blender could not edit this model. Check Model import tools in Settings. No skin was saved.') from exc


def _skins(character):
    if character not in VIEWER_CHAR_PREFIXES or character == 'Nana':
        raise ValueError('Choose a standard fighter. Open Nana through Ice Climbers.')
    return [s for s in load_metadata()['characters'].get(character, {}).get('skins', [])
            if not s.get('is_nana') and s.get('costume_code', '').startswith(VIEWER_CHAR_PREFIXES[character])]


def _part_textures(path, character, code):
    """Each part's texture as (width, height, name), or None, in the model's order."""
    # The recolor map counts animated textures too. Resolve through native
    # image descriptors, never by using a mesh number as a texture index.
    mapping = part_identity.build_map(path, dict(character=character, costume_code=code))
    names = {tid: name.capitalize() for name, part in part_identity.label_parts(mapping).items()
             for tid in part['texture_ids']}
    images = {row['descriptor']['image_offset']: (row['width'], row['height'], names.get(row['texture_id']))
              for row in mapping['textures']}
    dat = DatFile(str(path))
    rows = []
    for _, at in _iter_dobjs(dat, _share_joint_root(dat)[1]):
        for field in (8, 8, 0x4C):      # material, texture, image
            at = dat.ptr(at + field) if at is not None else None
        rows.append(images.get(at))
    return rows


def _labels(path, character, code):
    parts = _part_textures(path, character, code)
    if not any(part and part[2] for part in parts) and (vanilla := find_vanilla_costume_file(character, code)):
        # A part's own copy of a texture changes the texture list, but not the
        # parts. The vanilla names fit while every part's texture size does.
        known = _part_textures(vanilla, character, code)
        if [part and part[:2] for part in known] == [part and part[:2] for part in parts]:
            parts = known
    return [part and part[2] for part in parts]


def _name_unmapped(parts):
    """Give untextured pieces a location in the front view, without guessing anatomy."""
    heights = [y for part in parts if not part['variant'] for y in part['positions'][1::3]]
    if not heights:
        raise ValueError('This costume has no visible model parts.')
    bottom, top = min(heights), max(heights)
    height = max(top - bottom, .001)
    for part in parts:
        if not part['positions']:
            part['label'] = 'Empty slot'
        elif not part['label']:
            x, y = [(min(axis) + max(axis)) / 2 for axis in (part['positions'][::3], part['positions'][1::3])]
            level = 'Upper' if y > top - height / 3 else 'Lower' if y < bottom + height / 3 else 'Middle'
            side = 'right' if x > height * .12 else 'left' if x < -height * .12 else 'center'
            part['label'] = f'{level} {side}'


def _link_copies(bounds, users, hidden):
    """Match only nearby copies sharing image data. Keep merged pieces independent."""
    copies = {}
    for group in users.values():
        mains = [i for i in group if i in bounds and i not in hidden]
        for i in group:
            if i not in bounds or hidden.get(i) != 'low-poly':
                continue
            matches = []
            for j in mains:
                axes = list(zip(bounds[i], bounds[j]))
                # A small emblem can supply the entire low-detail hat's
                # image. Moving the emblem must not move the hat.
                if any(a > d or c > b for (a, b), (c, d) in axes):
                    continue
                if sum(b - a > 2 * (d - c) for (a, b), (c, d) in axes) >= 2:
                    continue
                matches.append((sum((a + b - c - d)**2 for (a, b), (c, d) in axes), j))
            matches.sort()
            if matches and (len(matches) == 1 or matches[0][0] < matches[1][0]):
                copies.setdefault(matches[0][1], []).append(i)
    return copies


class Costume:
    def __init__(self, folder, character, skin_id, revision=None, *, nana=False):
        self.skin = next((s for s in _skins(character) if s['id'] == skin_id), None)
        if not self.skin or Path(skin_id).name != skin_id:
            raise ValueError('Choose a skin from this fighter’s Vault.')
        self.code = self.skin['costume_code']
        if not self.code.isalnum() or (nana and character != 'Ice Climbers'):
            raise ValueError('Choose a costume for this fighter.')
        folder.mkdir()
        self.dat = folder / 'skin.dat'
        filename = self.skin.get('filename') or f'{skin_id}.zip'
        if Path(filename).name != filename:
            raise ValueError('Invalid skin filename.')
        self.partner = self.colors = None
        with zipfile.ZipFile(config.STORAGE_PATH / character / filename) as z:
            member = find_costume_archive_name(z.namelist(), self.code)
            if not member:
                raise ValueError('No costume in this archive.')
            self.extension = Path(member).suffix
            data = read_member(z, member, 16 * 1024**2)
            if self.code.startswith('PlGw') and 'gaw.json' in z.namelist():
                self.colors = read_member(z, 'gaw.json', 4096)
        if character == 'Ice Climbers':
            # As in Paint, resolve the linked partner before trying a vanilla slot.
            partner = find_paint_partner(
                folder / (self.code + self.extension), costume_id=skin_id,
                storage_root=config.STORAGE_PATH, metadata=load_metadata(),
                output_dir=folder, find_vanilla=find_vanilla_costume_file)
            partner_code = partner.stem[:6]
            partner_data = partner.read_bytes()
            if nana:
                character = 'Nana'
                self.code, partner_code = partner_code, self.code
                data, partner_data = partner_data, data
            self.partner = (partner_code + '.dat', partner_data)
        digest = hashlib.sha256(data)
        if self.partner:
            digest.update(self.partner[1])
        elif self.colors:
            digest.update(self.colors)
        self.revision = digest.hexdigest()
        if revision is not None and revision != self.revision:
            raise ValueError('The skin changed. Reopen Model before saving.')
        self.dat.write_bytes(data)
        self.native = DatFile(str(self.dat))
        self.symbol, root = _share_joint_root(self.native)
        if root is None:
            raise ValueError('This costume has no standard model.')
        self.objects = dict(_iter_dobjs(self.native, root))
        self.animations = texture_animations(self.native, root)
        self.dae = folder / 'model.dae'
        _run([config.HSDRAW_EXE, '--model', 'export', self.dat, self.symbol, self.dae], folder)
        self.scene = ET.parse(self.dae)
        self.meshes = self.scene.findall('.//{*}geometry')
        if not self.meshes or len(self.meshes) != len(self.objects):
            raise ValueError('Cannot match meshes to costume objects on this skin.')

        fighter = find_fighter_data_file(character)
        self.hidden = hidden_objects(fighter, costume_slot_for_code(character, self.code[-2:])) if fighter else None
        self.textures = {}
        bounds, users = {}, {}
        for i, mesh in enumerate(self.meshes):
            material = self.native.ptr(self.objects[i] + 8)
            texture = self.native.ptr(material + 8) if material is not None else None
            self.textures[i] = texture
            image = self.native.ptr(texture + 0x4C) if texture is not None else None
            if self.hidden and image is not None and self.native.ptr(image) is not None:
                users.setdefault(self.native.ptr(image), []).append(i)
                xyz = list(map(float, mesh.findtext('.//{*}source/{*}float_array').split()))
                if xyz:
                    bounds[i] = [(min(xyz[k::3]), max(xyz[k::3])) for k in range(3)]
        self.copies = _link_copies(bounds, users, self.hidden)

    def preview(self, character):
        images = {}
        for image in self.scene.findall('.//{*}image'):
            name = Path(image.findtext('{*}init_from')).name
            if name.lower().endswith('.png'):
                images[image.get('id')] = base64.b64encode((self.dae.parent / name).read_bytes()).decode()
        effects = {e.get('name'): e.findtext('.//{*}surface/{*}init_from')
                   for e in self.scene.findall('.//{*}effect')}
        labels = _labels(self.dat, 'Nana' if self.code.startswith('PlNn') else character, self.code)
        parts = []
        for i, mesh in enumerate(self.meshes):
            tri = mesh.find('.//{*}triangles')
            inputs = tri.findall('{*}input')
            stride = 1 + max(int(x.get('offset')) for x in inputs)
            indices = list(map(int, tri.findtext('{*}p').split()))
            arrays = {s.get('id'): list(map(float, s.findtext('{*}float_array').split()))
                      for s in mesh.findall('.//{*}source')}
            # A texture seam can split a position into several corners. Resolve
            # each index stream separately for the preview, keeping the DAT intact.
            def corners(semantic, width):
                item = next((x for x in inputs if x.get('semantic') == semantic), None)
                if item is None:
                    return []
                source = next(iter(arrays.values())) if semantic == 'VERTEX' else arrays[item.get('source')[1:]]
                return [v for j in indices[int(item.get('offset'))::stride] for v in source[j*width:(j+1)*width]]

            texture = self.textures[i]
            wrap = [self.native.u32(texture + n) for n in (0x34, 0x38)] if texture is not None else [0, 0]
            image = self.native.ptr(texture + 0x4C) if texture is not None else None
            parts.append(dict(index=i, name=mesh.get('name'), label=labels[i],
                              texture=self.native.ptr(image) if image is not None else None,
                              positions=corners('VERTEX', 3), wrap=wrap,
                              uv=corners('TEXCOORD', 2), normals=corners('NORMAL', 3),
                              image=effects.get(tri.get('material')),
                              variant=(self.hidden or {}).get(i), copies=self.copies.get(i)))
        _name_unmapped(parts)
        return dict(parts=parts, images=images, revision=self.revision, name=self.skin['color'],
                    visibilityKnown=self.hidden is not None,
                    donors=[dict(id=s['id'], name=s['color']) for s in _skins(character)
                            if s['id'] != self.skin['id']])

    def pictures(self, index):
        """Each texture the part draws, then each frame of its blink, as ((format, width, height), where)."""
        d = self.native
        images = []
        texture = self.textures[index]
        while texture is not None:
            images.append(d.ptr(texture + 0x4C))
            texture = d.ptr(texture + 4)
        for animation in self.animations.get(self.objects[index], ()):
            images += [d.ptr(d.ptr(animation + 0xC) + 4 * i) for i in range(d.u16(animation + 0x14))]
        found = []
        for image in images:
            if image is not None:
                shape = d.u32(image + 8), d.u16(image + 4), d.u16(image + 6)
                start = HEADER_SIZE + d.u32(image)
                found.append((shape, slice(start, start + gx_image_size(*shape))))
        return found

    def layered(self, index):
        texture = self.textures[index]
        return texture is not None and any(self.native.ptr(texture + at) is not None for at in (4, 0x50))

    def swap(self, donor, indices):
        def skeleton(scene):
            return [(n.get('id'), list(map(float, n.findtext('{*}matrix').split())))
                    for n in scene.findall('.//{*}node[@type="JOINT"]')]

        def controllers(scene):
            # Reopening a hidden part retains its geometry slot but drops
            # its controller. Later weights no longer share the mesh index.
            return {skin.get('source'): (i, controller)
                    for i, controller in enumerate(scene.find('.//{*}library_controllers'))
                    if (skin := controller.find('{*}skin')) is not None}

        # The native import/export round trip rounds the same joint matrices.
        # Keep joint order exact and tolerate only small numeric drift.
        left, right = skeleton(self.scene), skeleton(donor.scene)
        if len(self.meshes) != len(donor.meshes):
            raise ValueError('These costumes have different part layouts. Choose another skin.')
        if not left or len(left) != len(right) or any(
                name != other_name or len(a) != 16 or len(b) != 16 or
                any(not math.isclose(x, y, rel_tol=0, abs_tol=2e-5) for x, y in zip(a, b))
                for (name, a), (other_name, b) in zip(left, right)):
            raise ValueError('These costumes have different skeletons.')
        targets, sources = controllers(self.scene), controllers(donor.scene)
        data = bytearray(self.native.raw)
        textures = {}
        for i in indices:
            if i not in donor.objects or self.meshes[i].get('id') != donor.meshes[i].get('id'):
                raise ValueError('These objects occupy different slots.')
            if self.layered(i) or donor.layered(i):
                raise ValueError('Swap needs one texture without a palette.')
            old = [(shape, self.native.raw[at]) for shape, at in self.pictures(i)]
            new = [(shape, donor.native.raw[at]) for shape, at in donor.pictures(i)]
            if bool(old) != bool(new):
                raise ValueError('Only one of these parts has a texture.')
            if any(len(pixels) != gx_image_size(*shape) for shape, pixels in old + new):
                raise ValueError('Incomplete texture data. Choose another skin.')
            if len(old) != len(new):
                # A blink of another length. Keep this one, with the new open eye.
                new = [new[0] if picture == old[0] else picture for picture in old]
            if old != new:
                textures[i] = [b if a != b else None for a, b in zip(old, new)]
            # Substitute the whole geometry AND its weights. Preserve the target material
            # binding so --preserve-materials reads the transplanted native texture.
            replacement = donor.meshes[i]
            key = '#' + replacement.get('id')
            if key not in targets or key not in sources:
                raise ValueError('Swap needs a drawable part in both costumes.')
            slot, target = targets[key]
            controller = sources[key][1]
            if controller.get('id') != target.get('id'):
                raise ValueError('These objects have different skin bindings.')
            replacement.find('.//{*}triangles').set('material', self.meshes[i].find('.//{*}triangles').get('material'))
            self.scene.find('.//{*}library_geometries')[i] = replacement
            self.scene.find('.//{*}library_controllers')[slot] = controller
        # An image that every part drawing it replaces alike is replaced where it is.
        # finish_model gives any other swapped part its own, so the rest keep theirs.
        uses = {}
        for i in self.objects:
            for k, (shape, at) in enumerate(self.pictures(i)):
                uses.setdefault(at.start, []).append((i, k, shape, at, textures[i][k] if i in textures else None))
        for users in uses.values():
            _, _, shape, at, picture = users[0]
            if picture and picture[0] == shape and all(user[2:] == users[0][2:] for user in users):
                data[at] = picture[1]
                for i, k, *_ in users:
                    textures[i][k] = None
        self.dat.write_bytes(data)
        ET.register_namespace('', 'http://www.collada.org/2005/11/COLLADASchema')
        self.scene.write(self.dae, encoding='utf-8', xml_declaration=True)
        return {i: pictures for i, pictures in textures.items() if any(pictures)}


def _validate(edits, count):
    if not isinstance(edits, list) or not 0 < len(edits) <= count:
        raise ValueError('Choose at least one part.')
    seen = set()
    for e in edits:
        if (not isinstance(e, dict) or type(e.get('index')) is not int or e['index'] not in range(count)
                or e['index'] in seen or type(e.get('scale')) not in (int, float) or not .1 <= e['scale'] <= 3
                or not isinstance(e.get('move'), list) or len(e['move']) != 3
                or not all(type(v) in (int, float) and -10 <= v <= 10 for v in e['move'])
                or any(type(e.get(k, False)) is not bool for k in ('hidden', 'swap'))):
            raise ValueError('Invalid part or transform.')
        seen.add(e['index'])


def edit(body, save=False):
    character = body['character']
    if save and not body.get('revision'):
        raise ValueError('Reopen Model before saving.')
    nana = body.get('member') == 'Nana'
    with tempfile.TemporaryDirectory(prefix='skin-model-') as tmp:
        folder = Path(tmp)
        base = Costume(folder / 'base', character, body['skinId'], body['revision'] if save else None, nana=nana)
        if not save:
            return base.preview(character)
        edits = body['edits']
        _validate(edits, len(base.meshes))
        edits = [dict(e, index=i, pivot=e['index']) for e in edits
                 for i in [e['index'], *base.copies.get(e['index'], [])]]
        _validate(edits, len(base.meshes))
        hidden = {e['index'] for e in edits if e.get('hidden')}
        if hidden and not any(i not in hidden and i not in (base.hidden or {})
                              and mesh.findtext('.//{*}triangles/{*}p', '').strip()
                              for i, mesh in enumerate(base.meshes)):
            raise ValueError('Keep at least one main part visible.')
        name = body['name'].strip()
        if not 1 <= len(name) <= 64:
            raise ValueError('Name the new skin.')
        swaps = {e['index'] for e in edits if e.get('swap')}
        textures = {}
        if swaps:
            if body['donorId'] == body['skinId'] or not body.get('donorRevision'):
                raise ValueError('Choose another Vault skin for the swap.')
            donor = Costume(folder / 'donor', character, body['donorId'], body['donorRevision'], nana=nana)
            textures = base.swap(donor, swaps)
        _transform(folder, edits)
        out = folder / 'copy.dat'
        _run([config.HSDRAW_EXE, '--model', 'import', base.dat, base.symbol, folder / 'edited.dae', out,
              '--preserve-materials'], folder)
        data = finish_model(base.dat, out, edits, textures)
        member = base.code + base.extension
        archive = folder / 'copy.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr(member, data)
            if base.colors:
                z.writestr('gaw.json', base.colors)
            if base.partner:
                z.writestr(*base.partner)
        if base.partner:
            # Use the paired ZIP import just like Paint. Both files are ready
            # before the Vault sees either one. Popo is always imported first.
            from vault.importing.unified.archive import _import_single_archive
            result, _ = _import_single_archive(str(archive), archive.name, custom_title=name,
                                               duplicate_action='import_anyway', slippi_action='keep')
            if not result.get('pairing_complete') or result.get('imported_count') != 2:
                raise ValueError('Could not import both Ice Climbers. Check the pair in the Vault.')
            popo = result['costumes'][0]
            return dict(result, skin_id=popo['id'], csp_source=popo['csp_source'])
        info = dict(character=character, costume_code=base.code, dat_file=member, csp_file=None, stock_file=None)
        return import_character_costume(archive, info, archive.name, custom_name=name)
