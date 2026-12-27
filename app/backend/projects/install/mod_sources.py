"""Nucleus-only shelf identity and source records for costumes and custom fighter code."""

import hashlib
import json
import logging
from pathlib import Path
from typing import NamedTuple
import re
import secrets
import tempfile
import zipfile

import file_retry
from core.costume_files import list_costume_archive_names
from core.metadata import load_metadata, metadata_transaction
from core.path_safety import resolve_under_root
from vault.importing import skin_sounds

RECORD = 'nucleus_mod_sources.json'
CHANGED_SOURCE = 'changed in the Vault since it was installed'
logger = logging.getLogger(__name__)


def digest(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data, 'sha256').hexdigest()


def project_file(files, filename):
    try:
        return resolve_under_root(files, filename, field='project file')
    except (TypeError, ValueError, OSError, RuntimeError):
        return None


def costume_path(costume):
    return (costume.get('file') or {}).get('fileName') or costume.get('fileName')


def costume_files(files, filename):
    # A trailing dot is m-ex's language-dependent extension marker. Unlocked
    # imports one model for both languages, so prefer the English file if edited.
    names = (filename + 'usd', filename + 'dat') if isinstance(filename, str) and filename.endswith('.') else (filename,)
    return [path for name in names if (path := project_file(files, name)) is not None and path.is_file()]


def skin_voice(project, row, model):
    """Use stable model identity through reorder, including shared DAT colors."""
    identity = [costume_path(row).casefold(), row.get('replacesVanillaFile'),
                (row.get('file') or {}).get('visibilityIndex'), digest(model)]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return resolve_under_root(project.parent, f'nucleus_skin_sounds/{key}.ssm', field='skin sound')


class _VoiceSource(NamedTuple):
    archive: str | Path
    member: str
    data: bytes | None


def costume_voices(manifest):
    """Read companions before MexCLI saves. Count models, not ZIPs. A package
    without a model adds no costume, even if MexCLI reports no failed files."""
    result = {}
    for character, sources in manifest.items():
        if not skin_sounds.resolve_character(character)[0]:
            continue
        entries = []
        for source in sources:
            with zipfile.ZipFile(source) as archive:
                models = list_costume_archive_names(archive.namelist())
                pack = skin_sounds.companion(archive)
                if pack:
                    if len(models) != 1:
                        raise ValueError('A skin sound pack needs exactly one costume.')
                    skin_sounds.match(character, pack[0])
                entries.extend(_VoiceSource(source, model, pack[0] if pack else None) for model in models)
        if entries:
            result[character] = entries
    return result


def _installed_costumes(project, character):
    from projects.install.project_fighters import find_fighter_json_by_name

    _, fighter = find_fighter_json_by_name(character, project_path=project)
    if not fighter and character == 'Mr. Game & Watch':
        _, fighter = find_fighter_json_by_name('G&W', project_path=project)
    return (fighter or {}).get('costumes', [])


def reset_skin_voices(project, characters):
    """A vanilla reset replaces every slot, including paired fighters."""
    if project is None or not (project.parent / 'nucleus_skin_sounds').is_dir():
        return
    for character in characters:
        for row in _installed_costumes(project, character):
            for model in costume_files(project.parent / 'files', costume_path(row)):
                skin_voice(project, row, model).unlink(missing_ok=True)


def install_skin_voices(project, voices, *, index=None, counts=None):
    """Snapshot only the rows just written. Files outside files/ never enter
    the disc. A new install without a pack clears any previous binding."""
    if project is None:
        return
    for character, entries in voices.items():
        if not any(entry.data for entry in entries) and not (project.parent / 'nucleus_skin_sounds').is_dir():
            continue
        stats = (counts or {}).get(character, {})
        count = stats.get('imported', len(entries))
        if not count:
            continue
        rows = _installed_costumes(project, character)
        end = stats.get('totalCostumes', len(rows))
        installed = rows[end - count:end] if index is None else rows[index:index + 1]
        if len(installed) != count:
            raise ValueError(f'Could not identify the installed {character} costumes.')
        # A partial batch has no per-file success list. Only bind a sound
        # when the installed bytes identify its source unambiguously.
        by_hash = {}
        if count != len(entries):
            for source, member, pack in entries:
                with zipfile.ZipFile(source) as archive, archive.open(member) as data:
                    key = hashlib.file_digest(data, 'sha256').hexdigest()
                by_hash[key] = pack if by_hash.get(key, pack) == pack else None
        for i, row in enumerate(installed):
            for model in costume_files(project.parent / 'files', costume_path(row)):
                pack = by_hash.get(digest(model)) if by_hash else entries[i].data
                path = skin_voice(project, row, model)
                if pack:
                    path.parent.mkdir(exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                        staged = Path(tmp) / 'voice.ssm'
                        staged.write_bytes(pack)
                        file_retry.replace(staged, path)
                else:
                    path.unlink(missing_ok=True)


def card_key(project, legacy_id):
    with metadata_transaction(path=project.parent / RECORD, default={}) as data:
        if not re.fullmatch(r'[0-9a-f]{12}', str(data.get('cardId'))):
            data['cardId'] = legacy_id or secrets.token_hex(6)
    return data['cardId']


def card_id(project):
    """The shelf card this project exports to, or None. Unlike card_key it never writes one."""
    return load_metadata(default={}, path=Path(project).parent / RECORD).get('cardId')


def record_fighters(project, root, installs):
    """Bind each imported fighter's registered data filename to its Vault slug and C revision."""
    from mexcli.project import fighter_files
    from projects.install import melee_unlocked

    try:
        files = fighter_files(project)
        records = {}
        for internal_id, slug in installs:
            if not isinstance(internal_id, int) or not 0 <= internal_id < len(files):
                continue
            row = json.loads(files[internal_id].read_text(encoding='utf-8-sig'))
            dat = (row.get('files') or {}).get('fighterDataPath')
            folder = project_file(root, slug)
            if dat and folder is not None:
                code = melee_unlocked.source_files(folder / melee_unlocked.CODE_DIR)
                records[dat.casefold()] = {'slug': slug, 'sha256': melee_unlocked.source_digest(code) if code else None}
        if records:
            with metadata_transaction(path=Path(project).parent / RECORD, default={}) as data:
                data.setdefault('fighters', {}).update(records)
    except (OSError, ValueError, RuntimeError):
        logger.warning('Could not record installed fighter sources', exc_info=True)
