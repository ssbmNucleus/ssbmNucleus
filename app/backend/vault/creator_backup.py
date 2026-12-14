"""One revision-bound Undo for a Creator edit. Callers hold the Vault lock."""
import json
import logging
import tempfile
import zipfile
from pathlib import Path

import file_retry


def can_undo(backup, revision):
    try:
        with zipfile.ZipFile(backup) as archive:
            return archive.comment == revision.encode()
    except (FileNotFoundError, zipfile.BadZipFile):
        return False


def read_backup(backup, revision, keys):
    if not can_undo(backup, revision):
        raise ValueError('No matching backup for this version.')
    with zipfile.ZipFile(backup) as archive:
        missing = json.loads(archive.read('missing')) if 'missing' in archive.namelist() else []
        return {key: None if key in missing else archive.read(key) for key in keys}


def remove_backup(backup):
    backup.unlink(missing_ok=True)
    backup.with_suffix('.pending').unlink(missing_ok=True)


def _replace(stage, paths, files, keys):
    for key in keys:
        if files[key] is not None:
            (stage / key).write_bytes(files[key])
    for key in keys:
        if files[key] is None:
            paths[key].unlink(missing_ok=True)
        else:
            file_retry.replace(stage / key, paths[key])


def recover(backup, paths, snapshot, revision):
    """Finish a committed edit or roll back only a known intermediate version."""
    pending = backup.with_suffix('.pending')
    if not pending.exists():
        return
    current = snapshot()
    with zipfile.ZipFile(pending) as journal:
        current_revision = revision(current)
        committed = current_revision == journal.comment.decode()
        undo = 'undo' in journal.namelist()
        if not committed:
            if 'partials' in journal.namelist():
                partials = json.loads(journal.read('partials'))
            else:  # Existing fighter journals have at most one loose recipe.
                partials = [journal.read('partial').decode()] if 'partial' in journal.namelist() else []
            if current_revision in partials:
                original = {k: journal.read(k) if k in journal.namelist() else None for k in paths}
                # Reverse publication order so an interrupted rollback is recoverable too.
                changed = [k for k in reversed(paths) if current.get(k) != original[k]]
                with tempfile.TemporaryDirectory(dir=backup.parent) as tmp:
                    _replace(Path(tmp), paths, original, changed)
    if committed and not undo:
        file_retry.replace(pending, backup)
    else:
        if committed:
            backup.unlink(missing_ok=True)
        pending.unlink()


def publish(backup, paths, snapshot, revision, original, files, *, undo, commit=None):
    """Keep the previous backup until all files and any catalog update succeed."""
    backup.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backup.parent) as tmp:
        stage = Path(tmp)
        changed = [k for k in paths if original.get(k) != files.get(k)]
        partial = original.copy()
        partials = []
        for key in changed:
            partial[key] = files[key]
            partials.append(revision(partial))
        with zipfile.ZipFile(stage / 'backup.zip', 'w') as archive:
            archive.comment = revision(files).encode()
            for key, data in original.items():
                if data is not None:
                    archive.writestr(key, data)
            archive.writestr('missing', json.dumps([k for k, v in original.items() if v is None]))
            if undo:
                archive.writestr('undo', b'')
            archive.writestr('partials', json.dumps(partials))
        if revision(snapshot()) != revision(original):
            raise ValueError('The original changed. Reopen it before editing.')
        file_retry.replace(stage / 'backup.zip', backup.with_suffix('.pending'))
        try:
            _replace(stage, paths, files, changed)
            if commit:
                commit()
        except BaseException:
            recover(backup, paths, snapshot, revision)
            raise
        # The edit is committed. A temporarily locked backup is still safe in
        # .pending. Reopening will finish the rename before the next edit.
        try:
            recover(backup, paths, snapshot, revision)
        except OSError:
            logging.getLogger(__name__).warning('Creator backup finalization deferred', exc_info=True)
