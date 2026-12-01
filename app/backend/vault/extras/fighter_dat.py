"""Read the relocated structures shared by fighter articles and fighter Extras."""

import struct
from pathlib import Path

from shared.rendering.dat_colours import Dat, DatError


def read_fighter_dat(path):
    try:
        dat = Dat(Path(path).read_bytes())
        if (dat.file_size != len(dat.b) or not dat.roots or not dat.data_size
                or any(field % 4 or field + 4 > dat.data_size
                       or not dat.valid(dat.u32(field)) for field in dat.relocs)):
            raise DatError('Invalid archive header or relocation table')
        return dat
    except (ValueError, IndexError, struct.error) as error:
        raise DatError('Choose a readable Melee fighter DAT file.') from error


def fighter_root(dat, symbol):
    roots = [offset for name, offset in dat.roots if name == symbol]
    if len(roots) != 1 or not dat.valid(roots[0] + 0x5F):
        raise DatError(f'Expected one fighter root named {symbol}.')
    return roots[0]


def pointer(dat, field, size, *, optional=False):
    """Only relocation entries are pointers, including a pointer to offset zero."""
    if field in dat.relocs:
        offset = dat.ptr(field)
        if offset is not None and dat.valid(offset + size - 1):
            return offset
    elif optional and dat.valid(field + 3) and dat.u32(field) == 0:
        return None
    raise DatError('Missing or invalid fighter data pointer.')


def article_model(dat, root, index):
    # SBM_FighterData.Articles -> SBM_Article[] -> SBM_Article.Model.
    articles = pointer(dat, root + 0x48, 4 * (index + 1))
    if any(articles < dat.u32(field) <= articles + 4 * index for field in dat.relocs):
        raise DatError('Invalid fighter article table.')
    article = pointer(dat, articles + 4 * index, 0x18)
    return pointer(dat, article + 0x10, 0x10)


def article_joint_layout(dat, model_path):
    symbol, _, slot, _, _ = model_path.split('/')
    model = article_model(dat, fighter_root(dat, symbol), int(slot.removeprefix('Articles_')))
    root = pointer(dat, model, 0x40)
    pending = [(root, None)]
    parents, seen = [], set()
    while pending:
        node, parent = pending.pop()
        if node in seen or len(seen) >= 1024:
            raise DatError('Invalid fighter article joint tree.')
        seen.add(node)
        child = pointer(dat, node + 8, 0x40, optional=True)
        sibling = pointer(dat, node + 12, 0x40, optional=True)
        if sibling is not None:
            pending.append((sibling, parent))
        if child is not None:
            pending.append((child, len(parents)))
        parents.append(parent)
    return dat.u32(model + 4), tuple(parents)
