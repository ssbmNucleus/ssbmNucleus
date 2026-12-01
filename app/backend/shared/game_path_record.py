"""Persist the two machine-local game paths and reconcile older browser settings."""

import json

import file_retry
from core.path_safety import NotLocalPath, local_path


def read_record(record_path):
    try:
        record = json.loads(record_path.read_text(encoding='utf-8'))
        if record['path'] is None or isinstance(record['path'], str):
            return record
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def write_record(record_path, record):
    record_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = record_path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(record), encoding='utf-8')
    file_retry.replace(tmp, record_path)


def snapshot(record):
    return {
        'path': record.get('path'),
        'configured': 'path' in record,
        **({'alternatePath': record['alternatePath']} if record.get('alternatePath') else {}),
    }


def migrate_record(record_path, legacy_path, exists):
    """Called under the same lock as normal writes. Select by existence, keeping both paths."""
    record = read_record(record_path)
    if 'alternatePath' in record or ('path' in record and not record['path']):
        return record

    def on_disk(path):
        try:
            return bool(path) and exists(local_path(path))
        except NotLocalPath:
            return False

    current = record.get('path')
    if not current or (legacy_path and not on_disk(current) and on_disk(legacy_path)):
        current, alternate = legacy_path, current
    else:
        alternate = legacy_path
    # The key also marks a completed migration, so a later move or clear cannot
    # make us import the old browser value again.
    record = {'path': current, 'alternatePath': alternate if alternate != current else None}
    write_record(record_path, record)
    return record
