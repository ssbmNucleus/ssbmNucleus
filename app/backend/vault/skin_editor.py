"""Replace only the painted costume and its generated previews in a Vault skin."""
import hashlib
import io
import json
import os
import tempfile
import zipfile
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path

from core import config, metadata
from core.atomic_archive import archive_lock
from core.costume_files import find_costume_archive_name
from core.path_safety import resolve_under_root, validate_path_segment
from core.safe_extract import new_budget, preflight_zip
from shared.rendering.dat_colours import Dat
from vault import creator_backup

# Undo owns just these fields. Folder membership, order, name, alternates and
# other user metadata always come from the live catalog.
DERIVED = ('dat_hash', 'slippi_safe', 'slippi_tested', 'slippi_test_date', 'slippi_manual_override',
           'has_csp', 'csp_source', 'csp_pose_name', 'has_stock', 'stock_source',
           'has_hd_csp', 'hd_csp_source', 'hd_csp_resolution', 'hd_csp_size')
CHANGED = 'This skin changed. Reopen Edit Textures before saving over it.'


def backup_path(character, skin_id):
    key = hashlib.sha256(f'{character}/{skin_id}'.encode()).hexdigest()
    return config.STORAGE_PATH / 'creator_backups' / 'skins' / (key + '.zip')


def _revision(files):
    digest = hashlib.sha256()
    for key, data in sorted(files.items()):
        digest.update(key.encode())
        digest.update(b'-' if data is None else hashlib.sha256(data).digest())
    return digest.hexdigest()


def _rows(catalog, character, skin_id):
    group = metadata.get_char_data(catalog, character) or {}
    skins = group.get('skins', [])

    def one(key):
        found = [s for s in skins if s.get('id') == key and s.get('type') != 'folder']
        if (len(found) != 1 or found[0].get('filename') != f'{key}.zip'
                or sum(s.get('filename') == f'{key}.zip' for s in skins) != 1):
            raise ValueError('This skin has no unique, editable Vault file.')
        skin = found[0]
        if any(skin.get(k) for k in ('builtin', 'is_builtin', 'is_vanilla', 'vanilla')):
            raise ValueError('Built-in and vanilla skins are read-only.')
        if any(owner.get(k) for owner in (skin, group) for k in ('read_only', 'readonly')):
            raise ValueError('This skin belongs to a read-only pack.')
        if skin.get('installed') or skin.get('in_use'):
            raise ValueError('An installation is using this skin. Save a copy to keep it intact.')
        return skin

    skin = one(skin_id)
    if character not in ('Ice Climbers', 'Nana'):
        return [skin]
    partner = skin.get('paired_nana_id')
    if not partner or partner == skin_id:
        raise ValueError('Saving over requires a Vault pair with its own Popo and Nana.')
    nana = one(validate_path_segment(partner))
    if nana.get('paired_popo_id') != skin_id or sum(s.get('paired_nana_id') == partner for s in skins) != 1:
        raise ValueError('Nana is shared or linked to another skin. Save both climbers as a new pair.')
    return [skin, nana]


def _catalog_bytes(rows):
    fields = (*DERIVED, 'id', 'date_added', 'costume_code')
    return json.dumps([{k: row[k] for k in fields if k in row} for row in rows], sort_keys=True).encode()


@contextmanager
def _open(character, skin_id, revision=None):
    validate_path_segment(skin_id, field='skin')
    slug = metadata.custom_character_slug(character)
    validate_path_segment(slug or character, field='character')
    if character.endswith('/costumes'):
        raise ValueError('This costume is part of the fighter package and is read-only.')
    folder = resolve_under_root(config.STORAGE_PATH, character)
    if folder != config.STORAGE_PATH.resolve() / character or not os.access(folder, os.W_OK):
        raise ValueError('This Vault folder is linked or read-only.')
    backup = backup_path(character, skin_id)
    with metadata.metadata_lock, ExitStack() as locks:
        skins = _rows(metadata.load_metadata(default={}), character, skin_id)
        paths = {}
        for i, row in enumerate(skins):
            for suffix in ('_csp.png', '_stc.png', '_csp_hd.png', '.zip'):
                name = row['id'] + suffix
                path = folder / name
                if path.is_symlink() or (path.exists() and path.stat().st_nlink > 1):
                    raise ValueError('This skin shares files with another location. Save a separate copy.')
                if path.exists() and not os.access(path, os.W_OK):
                    raise ValueError('This skin is read-only on disk.')
                if suffix == '.zip':
                    locks.enter_context(archive_lock(path))
                    if not path.is_file():
                        raise ValueError('The original Vault skin is missing.')
                paths[f'{i}{suffix}'] = path

        def snapshot():
            return {k: p.read_bytes() if p.exists() else None for k, p in paths.items()} | {
                'skin.json': _catalog_bytes(skins)}

        creator_backup.recover(backup, paths, snapshot, _revision)
        original = snapshot()
        if revision is not None and _revision(original) != revision:
            raise ValueError(CHANGED)
        yield skins, original, backup, paths, snapshot


def inspect_skin(character, skin_id):
    try:
        with _open(character, skin_id) as (skins, original, backup, _, _):
            revision = _revision(original)
            return dict(name=skins[0].get('color') or skin_id, revision=revision,
                        can_undo=creator_backup.can_undo(backup, revision))
    except ValueError as exc:
        return dict(reason=str(exc), can_undo=False)
    except OSError:
        return dict(reason='The original skin files are unavailable or read-only.', can_undo=False)


def _model(data):
    dat = Dat(data)
    roots = {name for name, offset in dat.roots if name.endswith('_joint') and dat.valid(offset)}
    if not roots or dat.file_size > len(data):
        raise ValueError('The exported costume is incomplete.')
    return roots


def _edited(character, skins, original, exports, pose):
    from dat_processor import validate_for_slippi
    from shared.rendering.costume_assets import build_csp_and_stock
    from vault.catalog.custom_character_skins import _custom_pose_render_bytes
    from vault.importing.unified.helpers import compute_dat_hash

    if len(exports) != len(skins) or not all(exports):
        raise ValueError('The viewer did not export the complete costume.')
    slug = metadata.custom_character_slug(character)
    files = original.copy()
    assets = {}
    for i, (skin, data) in enumerate(zip(skins, exports)):
        key = f'{i}.zip'
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original[key])) as source, zipfile.ZipFile(output, 'w') as dest:
            preflight_zip(source, budget=new_budget())
            member = find_costume_archive_name(source.namelist())
            if not member or _model(data) != _model(source.read(member)):
                raise ValueError('The exported model does not match this skin.')
            changes = {member: data}
            with tempfile.TemporaryDirectory() as tmp:
                dat = Path(tmp) / 'skin.dat'
                dat.write_bytes(data)
                result = validate_for_slippi(str(dat))
            skin.update(dat_hash=compute_dat_hash(data), slippi_safe=result['slippi_safe'],
                        slippi_tested=True, slippi_test_date=datetime.now().isoformat(),
                        slippi_manual_override=None)
            if slug:
                rendered = _custom_pose_render_bytes(slug, data, Path(member).name, pose)
                if rendered.get(1):
                    skin['csp_pose_name'] = pose
                    assets = dict(csp=rendered[1], csp_source='generated')
                    if rendered.get(4):
                        files[f'{i}_csp_hd.png'] = rendered[4]
                        skin.update(has_hd_csp=True, hd_csp_source='generated',
                                    hd_csp_resolution='4x', hd_csp_size='544x752')
            elif i == 0:
                code = validate_path_segment(skin.get('costume_code') or Path(member).stem[:6])
                colors = skin.get('gaw_colors')
                if colors:
                    from core.gaw_colors import gw_colors_from_hex
                    colors = gw_colors_from_hex(colors.get('fill'), colors.get('outline'))
                assets = build_csp_and_stock(character, code, data, gw_colors=colors,
                                             paired_dat_data=exports[1] if len(skins) == 2 else None)
            # Both climbers use the same composite portrait and stock.
            for kind, name in (('csp', 'csp.png'), ('stock', 'stc.png')):
                if assets.get(kind):
                    changes[name] = files[f'{i}_{name}'] = assets[kind]
                    skin['has_' + kind] = True
                    skin[kind + '_source'] = assets[kind + '_source']
            dest.comment = source.comment
            for entry in source.infolist():
                name = entry.filename
                dest.writestr(entry, changes.pop(name) if name in changes else source.read(entry))
            for name, content in changes.items():
                dest.writestr(name, content)
        files[key] = output.getvalue()
    files['skin.json'] = _catalog_bytes(skins)
    return files


def update_skin(character, skin_id, revision, *, undo=False, exports=(), pose=''):
    if not revision:
        raise ValueError(CHANGED)
    if not undo:
        # Rendering can take seconds. Release both locks, then recheck the
        # exact source revision before publishing anything.
        with _open(character, skin_id, revision) as (skins, original, *_):
            slug = metadata.custom_character_slug(character)
            if slug and not pose:
                entry = next(c for c in metadata.load_metadata()['custom_characters'] if c['slug'] == slug)
                pose = entry.get('default_pose')
        files = _edited(character, skins, original, exports, pose)

    with _open(character, skin_id, revision) as (skins, original, backup, paths, snapshot):
        if undo:
            files = creator_backup.read_backup(backup, revision, original)

        def commit():
            with metadata.metadata_transaction() as catalog:
                live = _rows(catalog, character, skin_id)
                for row, saved in zip(live, json.loads(files['skin.json']), strict=True):
                    if row['id'] != saved['id']:
                        raise ValueError(CHANGED)
                    for field in DERIVED:
                        if field in saved:
                            row[field] = saved[field]
                        else:
                            row.pop(field, None)
            # Only advance the in-memory snapshot after the catalog has committed.
            skins[:] = live

        creator_backup.publish(backup, paths, snapshot, _revision, original, files, undo=undo, commit=commit)
        return dict(name=skins[0].get('color') or skin_id, revision=_revision(files), can_undo=not undo)
