"""Native effect model imports. Copy only the selected model and its dependencies.

Model, animation and texture blocks can be anywhere in the data section. DAT
relocations identify pointer fields (including pointers to offset zero). Keep
the existing table in place so other Extras and the game's indices stay valid.
"""
from bisect import bisect_left, bisect_right
import hashlib
import math
from pathlib import Path
import re
import struct

from .effect_model import EffectDat, EffectModelError

# The same move owns both the charge and travel entries. The model number in
# a standalone HSDRaw export is local to a bank, not a fighter identifier.
FOX = 'EfFxData.dat'
SLOTS = {
    FOX: {'shine': (0, 1, 2), 'upb': (3, 4), 'laser_ring': (5,)},
    'EfCaData.dat': {'falcon_punch': (0, 1), 'falcon_kick': (2,), 'raptor_boost': (3, 4, 5)},
    'EfKpData.dat': {'koopa_klaw': (0,), 'whirling_fortress': (1, 2)},
    'EfKbData.dat': {'final_cutter': (0, 1, 2), 'kirby_dash': (3,)},
    'EfMtData.dat': {'teleport': (3,), 'mewtwo_fsmash': (2,)},
    'EfZdData.dat': {'nayru': (0, 1)},
    'EfSsData.dat': {'screw_attack': (0,), 'charge_shot': (1,)},
    'EfPkData.dat': {'bolt_model': (0,), 'pikachu_fsmash': (1, 2), 'pichu_fsmash': (3, 4)},
    'EfLgData.dat': {'luigi_fireball_model': (0,), 'luigi_cyclone': (1,)},
    'PlDr.dat': {'pill': (1,), 'doc_cape': (3,)},
    'PlMr.dat': {'mario_cape': (2,), 'fireball_model': (0,)},
    'PlLg.dat': {'luigi_fireball': (0,)},
    'PlMt.dat': {'shadow_ball': (1,)},
    'PlPe.dat': {'turnip': (1,)},
    'PlPc.dat': {'thunder': (0,)},
    'PlPk.dat': {'thunder': (0,)},
    'PlSk.dat': {'needles_chain': (0, 1, 3)},
    'PlSs.dat': {'charge_projectile': (1,)},
    'PlFx.dat': {'laser': (0,), 'gun': (1,), 'sideb': (2,)},
    'PlFc.dat': {'laser': (0,), 'gun': (1,), 'sideb': (3,)},
    'EfMsData.dat': {},
    'EfFeData.dat': {},
    'EfPrData.dat': {'sing_notes': (0,)},
    'EfLkData.dat': {'spin_attack_trail': (0, 1)},
    'EfMrData.dat': {'mario_tornado': (1,), 'fireball_flare': (0,)},
}
# The first two words of an effect table point to the generator and
# particle texture banks. They are shared by moves, unlike the model slots.
PARTICLES = (-1, -2)
for _target, _moves in SLOTS.items():
    if _target.startswith('Ef'):
        _moves['particles'] = PARTICLES

_RESOURCE = re.compile(r'(Particles|ParticleImages)_(\d{1,3})_\(HSD_(Particle|TexGraphic)\[\]\)(?: .*)?')
_LOOSE = re.compile(r'Models_(\d{1,3})_\(SBM_EffectModel\[\]\)(?: .*)?')
_MAGIC = b'NUCMOD01'
_RECORD = struct.Struct('>8sIIII20s32s')
_MAX_SIZE = 16 * 1024 * 1024


def loose_index(symbol):
    match = _LOOSE.fullmatch(symbol)
    return int(match[1]) if match else None


def loose_resource(symbol):
    return symbol == 'Particles' or bool(_RESOURCE.fullmatch(symbol))


class MissingArticle(ValueError):
    """A partial fighter archive needs the move-specific readers."""


class Bank(EffectDat):
    def __init__(self, raw):
        if len(raw) > _MAX_SIZE:
            raise ValueError('This effect file is too large to read.')
        try:
            super().__init__(raw)
        except EffectModelError as exc:
            raise ValueError('The effect DAT is damaged or incomplete.') from exc
        if (len(self.roots) != 1 or not self.root_name()
                or (self.refs and self.root_name() != 'ftDataSamus')
                or self.roots[0][0] >= self.data_size
                or self.reloc_count != len(self.relocs)
                or any(f % 4 or f + 4 > self.data_size or self.u32(f) >= self.data_size
                       for f in self.relocs)):
            raise ValueError('The effect DAT has invalid pointers or unsupported roots.')
        self.fields = sorted(self.relocs)
        markers = {m.start() for m in re.finditer(_MAGIC, self.data)}
        self.starts = sorted({self.u32(f) for f in self.fields} | {self.roots[0][0], self.data_size} | markers)

    @property
    def width(self):
        return 4 if self.root_name().startswith('ftData') else 20

    def pointer(self, field, size):
        if field not in self.relocs or self.u32(field) + size > self.data_size:
            if self.width == 4:
                raise MissingArticle('Missing or incomplete fighter article.')
            raise ValueError('Missing or incomplete effect resource.')
        return self.u32(field)

    def entry(self, index):
        if index in PARTICLES:
            return self.roots[0][0] + (4 if index == -2 else 0)
        if self.width == 4:
            # Fighter -> Articles -> Article -> Model. Only the final pointer
            # is replaced. Attributes, action scripts and hitboxes stay put.
            table = self.pointer(self.roots[0][0] + 0x48, (index + 1) * 4)
            field = self.pointer(table + 4 * index, 0x18) + 0x10
            model = self.pointer(field, 0x10)
            self.check_joints(self.pointer(model, 0x40))
            return field
        loose = loose_index(self.root_name())
        if loose is None:
            entries = self.model_entries()
            if index >= len(entries):
                raise ValueError(f'Missing effect model {index}.')
            offset = entries[index]
        else:
            if loose != index:
                raise ValueError('The model number does not match this effect.')
            offset = self.roots[0][0]
        if (offset % 4 or offset + 20 > self.data_size or offset + 4 not in self.relocs
                or not math.isfinite(self.f32(offset))
                or any(self.u32(f) and f not in self.relocs for f in range(offset+4, offset+20, 4))):
            raise ValueError('The effect model table is damaged.')
        self.check_joints(self.u32(offset + 4))
        return offset

    def check_joints(self, root):
        pending, seen = [root], set()
        while pending:
            joint = pending.pop()
            if joint in seen or len(seen) >= 1024 or joint % 4 or joint + 64 > self.data_size:
                raise ValueError('Invalid effect model joint tree.')
            seen.add(joint)
            if any(not math.isfinite(self.f32(joint + off)) for off in range(0x14, 0x38, 4)):
                raise ValueError('Invalid effect model transform.')
            for field in (joint + 8, joint + 12):
                if field in self.relocs:
                    pending.append(self.u32(field))
                elif self.u32(field):
                    raise ValueError('Invalid effect model joint pointer.')

    def graph(self, offset, size):
        """Blocks in pointer traversal order. The first is the inline entry."""
        ids = {offset: 0}
        blocks = [(offset, offset + size)]
        for start, end in blocks:
            fields = self.fields[bisect_left(self.fields, start):bisect_left(self.fields, end)]
            links = {}
            for field in fields:
                dest = self.u32(field)
                if field + 4 > end or offset <= dest < offset + size:
                    raise ValueError('Invalid model dependency.')
                if dest not in ids:
                    ids[dest] = len(ids)
                    blocks.append((dest, self.starts[bisect_right(self.starts, dest)]))
                links[field-start] = ids[dest]
            yield start, self.data[start:end], links

    def signature(self, offset, width=None):
        # Ignore inter-block alignment and address changes after an HSD re-save.
        digest = hashlib.sha256()
        for _, blob, links in self.graph(offset, width or self.width):
            for pos in links:
                blob[pos:pos+4] = bytes(4)
            blob = blob.rstrip(b'\0')
            digest.update(struct.pack('>II', len(blob), len(links)))
            digest.update(blob)
            for pos, index in links.items():
                digest.update(struct.pack('>II', pos, index))
        return digest.digest()


def _resource_bounds(data, textures):
    """Particle subfiles use internal offsets, not HSD relocations."""
    start = 4 if textures else 12
    count = int.from_bytes(data[start-4:start], 'big')
    if not 0 < count <= 4096 or start + count * 4 > len(data):
        raise ValueError('Damaged particle table.')
    offsets = list(struct.unpack_from(f'>{count}I', data, start)) + [len(data)]
    if offsets[0] < start + count * 4 or any(a >= b for a, b in zip(offsets, offsets[1:])):
        raise ValueError('Invalid particle resource offsets.')
    return offsets


def _resource(bank, index):
    start = bank.pointer(bank.entry(index), 4)
    end = bank.starts[bisect_right(bank.starts, start)]
    if any(start <= f < end for f in bank.fields):
        raise ValueError('Unexpected external pointers in this particle bank.')
    return start, bank.data[start:end]


def _inflate_resource(source, stock):
    """Place an isolated HSDRaw resource in its slot of the reference bank."""
    symbol = source.root_name()
    match = _RESOURCE.fullmatch(symbol)
    textures = bool(match and match[1] == 'ParticleImages')
    if source.relocs or source.roots[0][0] or (match and textures != (match[3] == 'TexGraphic')):
        raise ValueError('Invalid loose particle resource.')
    start, data = _resource(stock, -2 if textures else -1)
    if match:
        offsets = _resource_bounds(data, textures)
        index = int(match[2])
        if index + 1 >= len(offsets):
            raise ValueError('This particle slot is missing from the original game.')
        start += offsets[index]
        data = data[offsets[index]:offsets[index+1]]
    if len(data) != len(source.data) or (textures and len(data) < 32):
        raise ValueError('This particle resource has a different size from the original.')
    payload = source.data
    if textures:
        # The exporter rebases the texture data offset relative to the loose
        # header. Preserve the original bank-relative offset and padding.
        if (data[:24] != payload[:24] or source.u32(24) != 32
                or int.from_bytes(data[24:28], 'big') != offsets[index] + 32):
            raise ValueError('This particle image has a different layout from the original.')
        payload = data[:32] + payload[32:]
    result = Bank(stock.to_bytes())
    result.data[start:start+len(data)] = payload
    return result


def changed_slots(raw, target, *, move=None):
    """Return the source and the models which differ from the original game."""
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref
    path = ensure_vanilla_ref(target)
    if not path:
        raise ValueError('Set your vanilla Melee ISO in Settings to compare effect models.')
    source, stock = Bank(raw), Bank(path.read_bytes())
    if target == FOX and loose_resource(source.root_name()):
        source = _inflate_resource(source, stock)
    loose = loose_index(source.root_name())
    if (loose is not None and target != FOX) or (loose is None and source.root_name() != stock.root_name()):
        raise ValueError(f'This effect does not belong to {target}.')
    slots = {}
    for key, indices in SLOTS[target].items():
        if move and key != move:
            continue
        for index in indices:
            if loose is not None and loose != index:
                continue
            if index in PARTICLES:
                if stock.entry(index) not in stock.relocs:
                    continue
                _, a = _resource(stock, index)
                _, b = _resource(source, index)
                if a != b:
                    if _resource_bounds(a, index == -2) != _resource_bounds(b, index == -2):
                        raise ValueError('The particle table has a different layout from the original game.')
                    slots.setdefault(key, []).append(index)
                continue
            if source.width == 4:
                a, b = source.u32(source.entry(index)), stock.u32(stock.entry(index))
                if source.data[a+4:a+16] != stock.data[b+4:b+16]:
                    raise ValueError('This model changes the attachment layout of the fighter article.')
            if stock.signature(stock.entry(index)) != source.signature(source.entry(index)):
                slots.setdefault(key, []).append(index)
    return source, slots


def _chain_links(bank, field):
    # Sheik's chain draws its links through five direct joint references,
    # independent of the usual article -> model -> joint path.
    if bank.root_name() != 'ftDataSeak':
        return ()
    articles = bank.pointer(bank.roots[0][0] + 0x48, 16)
    chain = bank.pointer(articles + 12, 0x14)
    if field != chain + 0x10:
        return ()
    links = bank.pointer(articles + 8, 0x24)
    attributes = bank.pointer(chain + 4, 0x6c)
    fields = (links + 0x18, links + 0x1c, links + 0x20, attributes + 0x64, attributes + 0x68)
    joint = bank.u32(bank.u32(field))
    if any(bank.pointer(pos, 64) != joint for pos in fields):
        raise ValueError('This chain uses a different joint layout.')
    return fields


def _copy(bank, field, source, src, digest, size=20):
    """Append one self-contained graph with a reversible record. Keep each
    block's original alignment (GX texture and vertex buffers need 32 bytes)."""
    base = len(bank.data)
    links_to_joint = _chain_links(bank, field)
    old = bank.data[field:field+size]
    mask = sum(1 << i for i in range(0, size, 4) if field+i in bank.relocs)
    bank.append(bytes(_RECORD.size))
    graph = list(source.graph(src, size))
    if any(_MAGIC in blob for _, blob, _ in graph):
        raise ValueError('This model includes an invalid restore record.')
    offsets = [field]
    for start, blob, _ in graph[1:]:
        bank.data.extend(bytes((start-len(bank.data)) % 32))
        offsets.append(bank.append(blob, align=1))
    bank.data.extend(bytes((base-len(bank.data)) % 32))
    bank.data_size = len(bank.data)
    if bank.data_size > _MAX_SIZE:
        raise ValueError('This model would make the effect file too large.')
    bank.data[field:field+size] = graph[0][1]
    bank.relocs.difference_update(range(field, field+size, 4))
    for dest, (_, _, links) in zip(offsets, graph):
        for pos, index in links.items():
            bank.set_ptr(dest + pos, offsets[index])
    for pos in links_to_joint:
        bank.set_ptr(pos, bank.u32(bank.u32(field)))
    _RECORD.pack_into(bank.data, base, _MAGIC, len(bank.data)-base, field, size, mask, old, digest)


def _records(bank, fields):
    pos = bank.data.find(_MAGIC)
    while pos != -1:
        if pos + _RECORD.size > len(bank.data):
            raise ValueError('Incomplete effect restore record.')
        _, length, field, size, mask, old, digest = _RECORD.unpack_from(bank.data, pos)
        if field in fields:
            end = pos + length
            if (size != fields[field] or field + size > pos or length < _RECORD.size or length % 32
                    or end > len(bank.data) or not pos + _RECORD.size <= bank.u32(field + (4 if size == 20 else 0)) < end):
                raise ValueError('The installed effect changed. Cannot safely remove it.')
            yield pos, end, field, size, mask, old, digest
        pos = bank.data.find(_MAGIC, pos + 1)


def _fields(bank, cfg):
    return {bank.entry(i): (4 if i in PARTICLES else bank.width)
            for i in SLOTS[cfg['target_file']][cfg['id']]}


def supports(cfg):
    return cfg.get('id') in SLOTS.get(cfg.get('target_file'), {})


def has_records(raw):
    return _MAGIC in raw


def installed(raw, cfg):
    if not has_records(raw) or not supports(cfg):
        return None
    bank = Bank(raw)
    return next((digest.hex() for *_, digest in _records(bank, _fields(bank, cfg))), None)


def _remove(bank, fields):
    # An independent model installed later moves by a multiple of 32 bytes.
    for start, end, field, size, mask, old, _ in reversed(list(_records(bank, fields))):
        links_to_joint = _chain_links(bank, field)
        bank.data[field:field+size] = old[:size]
        for pos in links_to_joint:
            bank.set_ptr(pos, bank.u32(bank.u32(field)))
        bank.relocs.difference_update(range(field, field+size, 4))
        bank.relocs.update(field+i for i in range(0, size, 4) if mask & (1 << i))
        pointers = [(f, bank.u32(f)) for f in bank.relocs if not start <= f < end]
        if (any(start <= dest < end for _, dest in pointers)
                or any(root >= start for root, _ in bank.roots + bank.refs)):
            raise ValueError('Another effect depends on this model. Nothing was removed.')
        del bank.data[start:end]
        bank.data_size = len(bank.data)
        bank.relocs.clear()
        for f, dest in pointers:
            bank.set_ptr(f if f < start else f-(end-start), dest if dest < start else dest-(end-start))


def update(raw, cfg, source_bytes=None):
    bank = Bank(raw)
    _remove(bank, _fields(bank, cfg))
    if source_bytes is not None:
        if b'NUCSHINE' in bank.data or b'NUCSIDEB' in bank.data:
            raise ValueError('Restore the image shine or afterimage in this file before installing a model.')
        source, changes = changed_slots(source_bytes, cfg['target_file'], move=cfg['id'])
        indices = changes.get(cfg['id'])
        if not indices:
            raise ValueError('The file has no changed model for this move.')
        from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref
        ref = Bank(ensure_vanilla_ref(cfg['target_file']).read_bytes())
        if bank.root_name() != ref.root_name():
            raise ValueError('This project uses a different effect bank.')
        digest = hashlib.sha256(source_bytes).digest()
        for i in indices:
            _copy(bank, bank.entry(i), source, source.entry(i), digest, 4 if i in PARTICLES else bank.width)
    result = bank.to_bytes()
    return result[:20] + raw[20:32] + result[32:]


def install(path, storage, mod, cfg):
    from .helpers import write_dat
    path_in_vault = Path(mod['model_file'])
    if cfg.get('type') == 'model':
        path_in_vault = path_in_vault.with_suffix('.dat')
    source = (Path(storage) / path_in_vault).resolve()
    if not source.is_relative_to(Path(storage).resolve()) or source.suffix.lower() != '.dat':
        raise ValueError('Invalid stored effect file.')
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != mod['modifications']['effect_slots']['sha256']:
        raise ValueError('The stored effect has changed. Import it again.')
    write_dat(path, update(path.read_bytes(), cfg, data), path.parent.parent)


def _palette(colors):
    from .effect_model import _png_bytes
    unique = list(dict.fromkeys(colors))[:8]
    if unique:
        row = [(*rgb, 255) for rgb in unique for _ in range(32)]
        return _png_bytes(row * 48, len(row), 48)


def _particle_preview(bank, indices, target):
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref
    from shared.rendering import ptcl_parse
    from . import effect_model as em

    stock = Bank(ensure_vanilla_ref(target).read_bytes())
    if -2 in indices:
        base, images = _resource(bank, -2)
        _, original = _resource(stock, -2)
        offsets = _resource_bounds(images, True)
        for start, end in zip(offsets, offsets[1:]):
            if images[start:end] == original[start:end]:
                continue
            # The bank stores per-frame offsets followed by palette offsets.
            frames, fmt, flags, w, h, _, pixels = struct.unpack_from('>7I', images, start)
            if not 0 < frames <= 256 or not start <= pixels < end:
                continue
            info = dict(image_desc=base + start, data_offset=base + pixels, width=w, height=h, gx_format=fmt)
            if fmt == 9:
                palette = bank.u32(base + start + 24 + frames * 4)
                if not start <= palette <= end - 512:
                    continue
                info.update(tlut=base + start, tlut_data_offset=base + palette,
                            tlut_count=256, tlut_format=flags & 3)
            w, h, px = em.texture_rgba(bank, info)
            return em._png_bytes(px, w, h)
    if -1 in indices:
        # Compare within the bank, even when the source file was repacked.
        base, changed = _resource(bank, -1)
        _, original = _resource(stock, -1)
        colors = []
        for script in ptcl_parse.parse_bank(bank.to_bytes())[1]:
            for color in script.colors:
                pos = color['file_off'] - base - em.DAT_HEADER
                if (color['channels'].startswith('RGB') and 0 <= pos <= len(changed) - 3
                        and changed[pos:pos+3] != original[pos:pos+3]):
                    colors.append(bytes(changed[pos:pos+3]))
        return _palette(colors)


def preview(raw, cfg):
    """Decode an actual texture from the changed model when one is available."""
    from . import effect_model as em
    bank, changes = changed_slots(raw, cfg['target_file'], move=cfg['id'])
    if cfg['id'] == 'particles':
        return _particle_preview(bank, changes['particles'], cfg['target_file'])
    textures = {}
    colors = []
    for i in changes[cfg['id']]:
        field = bank.entry(i)
        joint = bank.u32(bank.u32(field)) if bank.width == 4 else bank.u32(field + 4)
        for node in em.jobj_nodes(bank, joint):
            if bank.u32(node+4) & ((1 << 14) | (1 << 5)):
                continue
            try:
                display = bank.ptr(node + 16)
                material = bank.ptr(display + 8) if display is not None else None
                color = bank.ptr(material + 12) if material is not None else None
                if color is not None and color + 12 <= len(bank.data):
                    colors.extend(bytes(bank.data[color+x:color+x+3]) for x in (4, 0, 8))
                texture = em.joint_texture(bank, node)
                if texture:
                    textures[texture['image_desc']] = texture
            except (EffectModelError, struct.error, ValueError, IndexError):
                continue
    for texture in sorted(textures.values(), key=lambda t: t['width'] * t['height'], reverse=True):
        try:
            w, h, pixels = em.texture_rgba(bank, texture)
            return em._png_bytes(pixels, w, h)
        except (EffectModelError, struct.error, ValueError, IndexError):
            continue
    return _palette(colors)
