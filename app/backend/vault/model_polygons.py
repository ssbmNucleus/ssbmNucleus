"""Keep untouched parts in their original compact GX encoding.

A whole-model reimport expands strips and widens normals even on unedited
parts. That alone can exhaust the game's costume memory at match load. Copy
only the changed polygon chains, pointing weights back at the original bones.
"""
import struct
from bisect import bisect_left, bisect_right

from shared.rendering.dat_colours import (
    Dat, HEADER, GX_NONE, GX_DIRECT, GX_INDEX8, GX_INDEX16, _attributes,
    _direct_width, _PRIMITIVES, chain, tree,
)
from shared.rendering.datprobe import DatFile
from shared.rendering.lowpoly_promote import _iter_dobjs, _share_joint_root


def _compact_display(dat, polygon, buffers):
    """Renumber just the indices used by these draws in the model-wide arrays."""
    attrs = _attributes(dat, dat.ptr(polygon + 8))
    display = dat.ptr(polygon + 16)
    commands = bytearray(dat.raw(display, 32 * dat.u16(polygon + 14)))
    stride = 0
    indexed = []
    for attr in attrs:
        kind = attr['type']
        if kind == GX_NONE:
            continue
        if kind == GX_DIRECT:
            stride += _direct_width(attr)
            continue
        if kind not in (GX_INDEX8, GX_INDEX16) or not attr['stride'] or attr['data'] is None:
            raise ValueError('Unsupported model vertex format.')
        width = 1 if kind == GX_INDEX8 else 2
        indexed.append((stride, width, attr['data'], attr['stride']))
        stride += width

    cursor = 0
    while cursor < len(commands) and commands[cursor]:
        if commands[cursor] & 0xf8 not in _PRIMITIVES or not stride:
            raise ValueError('Unsupported drawing command.')
        count = struct.unpack_from('>H', commands, cursor + 1)[0]
        cursor += 3
        end = cursor + stride * count
        if end > len(commands):
            raise ValueError('Incomplete model display list.')
        for offset, width, start, step in indexed:
            indices, compact = buffers.setdefault(start, ({}, bytearray()))
            for pos in range(cursor + offset, end, stride):
                index = int.from_bytes(commands[pos:pos+width], 'big')
                if index not in indices:
                    indices[index] = len(indices)
                    compact.extend(dat.raw(start + index * step, step))
                if indices[index] >= 1 << (8 * width):
                    raise ValueError('Too many vertices for this part.')
                commands[pos:pos+width] = indices[index].to_bytes(width, 'big')
        cursor = end
    return display, commands


def finish_model(original, imported, edits):
    """Splice native polygons after Blender and HSDRaw have finished in scratch."""
    old, new = DatFile(original), DatFile(imported)
    before, after = _share_joint_root(old)[1], _share_joint_root(new)[1]
    if before is None or after is None:
        raise ValueError('Missing costume model.')
    target, source = Dat(old.raw), Dat(new.raw)
    original_objects = dict(_iter_dobjs(old, before))
    objects = dict(_iter_dobjs(new, after))
    original_joints, joints = tree(target, before), tree(source, after)
    if len(original_objects) != len(objects) or len(original_joints) != len(joints):
        raise ValueError('Import changed the model layout. No copy saved.')

    buffers, blocks, replacements = {}, {}, {}
    for edit in edits:
        i = edit['index']
        field = original_objects[i] + 12
        if edit.get('hidden'):
            # GX zero bytes are no-ops. Keep the slot for animation.
            for poly in chain(target, target.ptr(field), 4):
                target.put(target.ptr(poly + 16), bytes(32 * target.u16(poly + 14)))
            continue
        head = source.ptr(objects[i] + 12)
        if head is None or target.ptr(field) is None:
            raise ValueError('This part has no drawable geometry.')
        replacements[field] = head
        for poly in chain(source, head, 4):
            display, commands = _compact_display(source, poly, buffers)
            blocks[display] = commands
    blocks.update({start: buf for start, (_, buf) in buffers.items()})

    # Each relocated target starts a block. Follow only the polygon subgraph,
    # stopping at joints and replacing the big vertex arrays with compact ones.
    mapped = dict(zip(joints, original_joints))
    fields = sorted(source.relocs)
    starts = sorted({source.u32(f) for f in fields} | {source.data_size})
    pointers = {}
    pending = list(replacements.values())
    while pending:
        start = pending.pop()
        if start in mapped:
            continue
        if start in blocks:
            mapped[start] = target.append(blocks[start])
            continue
        end = starts[bisect_right(starts, start)]
        dest = target.append(source.raw(start, end - start), align=4)
        mapped[start] = dest
        for field in fields[bisect_left(fields, start):bisect_left(fields, end)]:
            address = source.u32(field)
            pointers[dest + field - start] = address
            pending.append(address)

    target.relocs.update(pointers)
    for field, address in (pointers | replacements).items():
        target.repoint(field, mapped[address])
    # Insert the new relocation entries before the unchanged root/name tables.
    table = HEADER + target.data_size
    count = len(target.relocs)
    target.b[table:table + 4 * target.reloc_count] = struct.pack(f'>{count}I', *sorted(target.relocs))
    struct.pack_into('>III', target.b, 0, len(target.b), target.data_size, count)
    return target.data()
