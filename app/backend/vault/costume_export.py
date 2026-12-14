"""The ZIP shared by the Vault's single-skin and Settings exports."""

import logging
import os
import shutil
import tempfile
import unicodedata
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from core.costume_files import is_costume_archive_filename
from core.path_safety import portable_path_parts, resolve_local, validate_path_segment
from core.safe_extract import member_parts
from vault.catalog.costume_folders import order_skins_like_vault
from vault.catalog.custom_character_skins import SPECIAL_FIGHTER_NAMES
from vault.importing import skin_sounds

logger = logging.getLogger(__name__)


class SkinSourceError(Exception):
    """An individual Vault file could not be read into the export."""


def costume_export_members(names):
    """Return shareable costume members, including engine-side G&W colors."""
    return [name for name in names if is_costume_archive_filename(name)
            or Path(name).name.lower() == 'gaw.json'
            or name == skin_sounds.MEMBER]


def costume_file(storage, character, filename):
    parts = portable_path_parts(character, field='character')
    if not isinstance(filename, str) or Path(filename).name != filename or filename in ('', '.', '..'):
        raise ValueError('Costume file must be a filename')
    if os.name == 'nt':
        validate_path_segment(filename, field='costume file')
    root = resolve_local(storage)
    path = resolve_local(root.joinpath(*parts, filename))
    if not path.is_relative_to(root):
        raise ValueError('Costume file is outside the Vault')
    return path


def _read_source(operation, *args):
    # ZIP readers can raise errors from the filesystem, archive parser or any
    # of its decompressors. Keep this boundary on reads, so write errors fail
    # the export instead of being reported as bad skins.
    try:
        return operation(*args)
    except Exception as exc:
        raise SkinSourceError(str(exc)) from exc


@contextmanager
def _source_reader(reader):
    try:
        yield reader
    except BaseException:
        try:
            reader.close()
        except Exception:
            logger.debug('Could not close source after export error', exc_info=True)
        raise
    else:
        _read_source(reader.close)


def _copy_source(contents, destination, expected_size):
    copied = 0
    while chunk := _read_source(contents.read, 64 * 1024):
        destination.write(chunk)
        copied += len(chunk)
    if copied != expected_size:
        raise SkinSourceError('A source file was truncated during export')


def _copy_costume_members(target, path, *, strict, allow_missing=False):
    try:
        source = _read_source(zipfile.ZipFile, path)
    except SkinSourceError as exc:
        if allow_missing and isinstance(exc.__cause__, FileNotFoundError):
            return False
        raise
    with _source_reader(source):
        names = costume_export_members(source.namelist())
        if strict and not any(is_costume_archive_filename(name) for name in names):
            raise SkinSourceError('Costume archive has no costume file')
        for name in names:
            # Use the stored date so exporting the same skin produces the same ZIP.
            member = source.getinfo(name)
            export_name = '/'.join(_read_source(member_parts, name)) if strict else name
            info = zipfile.ZipInfo(export_name, member.date_time)
            if name == skin_sounds.MEMBER:
                info.comment = member.comment
            info.compress_type = zipfile.ZIP_DEFLATED
            info.file_size = member.file_size
            with _source_reader(_read_source(source.open, member)) as contents, target.open(info, 'w') as out:
                _copy_source(contents, out, member.file_size)
    return True


def costume_artwork(skin):
    """The recorded artwork, with conventional filenames for older Vault entries."""
    return (
        ('csp.png', skin.get('csp_filename') or f"{skin['id']}_csp.png", bool(skin.get('csp_filename'))),
        ('stc.png', skin.get('stock_filename') or f"{skin['id']}_stc.png", bool(skin.get('stock_filename'))),
    )


def _write_artwork(archive, name, path, *, required):
    try:
        contents = _read_source(path.open, 'rb')
    except SkinSourceError as exc:
        if not required and isinstance(exc.__cause__, FileNotFoundError):
            return
        raise
    with _source_reader(contents):
        before = _read_source(os.fstat, contents.fileno())
        if required and before.st_size == 0:
            raise SkinSourceError('Recorded artwork is empty')
        info = _read_source(zipfile.ZipInfo.from_file, path, name)
        info.compress_type = zipfile.ZIP_DEFLATED
        with archive.open(info, 'w') as out:
            _copy_source(contents, out, info.file_size)
        after = _read_source(os.fstat, contents.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise SkinSourceError('Artwork changed during export')


def write_costume_export(target, source, artwork, pair=None, *, strict=False):
    """Write one skin ZIP and return whether its recorded Nana was missing."""
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        _copy_costume_members(archive, source, strict=strict)
        for name, portrait, recorded in artwork:
            # The importer discovers these canonical names and reads the bytes
            # by signature, including GIFs carried as csp.png by the Vault.
            _write_artwork(archive, name, portrait, required=strict and recorded)
        if pair is not None:
            return not _copy_costume_members(archive, pair, strict=strict, allow_missing=True)
    return False


def export_skin_groups(metadata):
    """Catalog groups with standalone skins. Nana travels in her Popo ZIP."""
    for character, entry in (metadata.get('characters') or {}).items():
        if character not in SPECIAL_FIGHTER_NAMES:
            yield character, character, skin_export_rows(entry.get('skins'))


def skin_export_rows(skins):
    rows = {}
    for skin in order_skins_like_vault(skins or []):
        skin_id = skin.get('id')
        if isinstance(skin_id, str) and skin_id:
            rows.setdefault(skin_id, skin)
    return rows


def skin_export_name(skin):
    return skin.get('color') or skin.get('name') or skin['id']


def skin_export_portrait(character, skin):
    csp, stock = costume_artwork(skin)
    for (_, filename, recorded), flag in ((csp, 'has_csp'), (stock, 'has_stock')):
        if recorded or skin.get(flag):
            return f'/storage/{quote(character)}/{quote(filename, safe="")}'
    return None


def unique_zip_name(label, used, *, fallback, extension=''):
    """Allocate a portable ZIP path component, including on case-insensitive volumes."""
    normalized = unicodedata.normalize('NFKC', label)
    cleaned = ''.join(c if c.isalnum() or c in ' -_' else '_' for c in normalized)
    # Leave room for nesting, the suffix and a collision counter.
    stem = cleaned.encode('utf-8')[:96].decode('utf-8', errors='ignore').strip(' -_') or fallback
    try:
        member_parts(stem)
    except ValueError:
        stem = f'_{stem}'  # Windows device name.
    name = stem + extension
    index = 1
    while name.casefold() in used:
        index += 1
        name = f'{stem} ({index}){extension}'
    used.add(name.casefold())
    return name


def snapshot_skin_selection(metadata, selections):
    """Resolve exact catalog IDs and copy the rows needed by the writer."""
    groups = {key: rows for key, _, rows in export_skin_groups(metadata)}
    snapshot = []
    for character, skin_id in selections:
        rows = groups.get(character, {})
        skin = rows.get(skin_id)
        pair = rows.get(skin.get('paired_nana_id')) if skin and skin.get('is_popo') else None
        snapshot.append((character, skin_id, dict(skin) if skin else None, dict(pair) if pair else None))
    return snapshot


def _write_selected_costume(package, storage, character, skin, pair):
    def file(filename):
        return _read_source(costume_file, storage, character, filename)

    source = file(skin.get('filename') or f"{skin['id']}.zip")
    artwork = []
    for name, filename, recorded in costume_artwork(skin):
        try:
            portrait = file(filename)
        except SkinSourceError as exc:
            # An opaque ID may have no valid legacy sidecar filename.
            if recorded or not isinstance(exc.__cause__, ValueError):
                raise
            continue
        artwork.append((name, portrait, recorded))
    pair_file = file(pair.get('filename') or f"{pair['id']}.zip") if pair else None
    return write_costume_export(package, source, artwork, pair_file, strict=True)


def write_skin_selection(archive, storage, selections, job):
    """Build the collection a skin at a time and report unavailable selections."""
    used_folders = set()
    folders = {}
    used_names = {}
    skipped = []
    exported = 0
    for index, (character, skin_id, skin, pair) in enumerate(selections):
        _skin_export_progress(job, index, len(selections))
        name = skin_export_name(skin) if skin else skin_id
        report = {'character': character, 'characterName': character, 'id': skin_id, 'name': name}
        if not skin or skin.get('is_nana'):
            skipped.append({**report, 'reason': 'Skin is no longer available in the Vault.'})
            continue
        # Finish each inner ZIP before adding it. Missing source files leave no partial member.
        with tempfile.TemporaryFile() as package:
            pair_id = skin.get('paired_nana_id') if skin.get('is_popo') else None
            try:
                missing_nana = _write_selected_costume(
                    package, storage, character, skin, pair or ({'id': pair_id} if pair_id else None))
            except SkinSourceError as exc:
                logger.warning('Skipping skin export for %s / %s: %s', character, skin_id, exc)
                skipped.append({**report, 'reason': 'Costume files are missing or unreadable.'})
                continue
            if missing_nana:
                pair_name = skin_export_name(pair) if pair else pair_id
                skipped.append({**report, 'id': pair_id, 'name': f'{pair_name} (Nana)',
                                'reason': f'Nana costume file is missing. Exported {name} (Popo).'})
            if character not in folders:
                folders[character] = unique_zip_name(character, used_folders, fallback='Character')
                used_names[character] = set()
            filename = unique_zip_name(name, used_names[character], fallback='Skin', extension='.zip')
            member = zipfile.ZipInfo(f'{folders[character]}/{filename}')
            member.file_size = package.tell()
            package.seek(0)
            # The individual ZIP is already compressed. Copy it in chunks.
            with archive.open(member, 'w') as out:
                shutil.copyfileobj(package, out)
            exported += 1
    _skin_export_progress(job, len(selections), len(selections))
    return exported, skipped


def _skin_export_progress(job, done, total):
    job.check_stop()
    job.progress(done / total, f'Exporting skins… {done} of {total}')
