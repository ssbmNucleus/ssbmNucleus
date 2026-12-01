"""Nucleus-only shelf identity and source records for custom fighter code."""

import hashlib
import json
import logging
from pathlib import Path
import re
import secrets

from core.metadata import metadata_transaction
from core.path_safety import resolve_under_root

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


def card_key(project, legacy_id):
    with metadata_transaction(path=project.parent / RECORD, default={}) as data:
        if not re.fullmatch(r'[0-9a-f]{12}', str(data.get('cardId'))):
            data['cardId'] = legacy_id or secrets.token_hex(6)
    return data['cardId']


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
