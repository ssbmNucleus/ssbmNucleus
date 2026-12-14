"""Read and edit packaged fighters, including those without an Echo recipe."""
import hashlib
import io
import json
import zipfile
from pathlib import PurePosixPath

import file_retry
from core.safe_extract import new_budget, preflight_zip
from vault import creator_backup
from vault.catalog.custom_characters import _rewrite_zip_fighter_json
from . import ops, package
from .commands import COMMANDS, CREATE_HITBOX
from .moves import MoveTable
from .subactions import FighterDat


FIELDS = ('damage', 'angle', 'knockback_growth', 'base_knockback', 'weight_set_knockback',
          'size', 'x_offset', 'y_offset', 'z_offset', 'shield_damage')


def _read(archive):
    preflight_zip(archive, budget=new_budget())
    member = package.find_data_dat(archive)
    data = archive.read(member)
    return member, data


def _snapshot(path):
    files = {'fighter.zip': path.read_bytes()}
    loose = path.with_name(package.ECHO_JSON)
    if loose.is_file():
        files[package.ECHO_JSON] = loose.read_bytes()
    return files


def _revision(files):
    # Undo restores the whole package, so even an artwork-only change matters.
    digest = hashlib.sha256(files['fighter.zip'])
    if package.ECHO_JSON in files:
        digest.update(hashlib.sha256(files[package.ECHO_JSON]).digest())
    return digest.hexdigest()


def _backup(folder):
    # Outside the fighter folder so a full Vault export cannot include history.
    return folder.parent.parent / 'creator_backups' / (folder.name + '.zip')


def _paths(folder):
    return {key: folder / key for key in (package.ECHO_JSON, 'fighter.zip')}


def remove_backup(folder):
    creator_backup.remove_backup(_backup(folder))


def recover(folder):
    creator_backup.recover(_backup(folder), _paths(folder), lambda: _snapshot(folder / 'fighter.zip'), _revision)


def inspect_fighter(path):
    recover(path.parent)
    snapshot = _snapshot(path)
    revision = _revision(snapshot)
    with zipfile.ZipFile(io.BytesIO(snapshot['fighter.zip'])) as archive:
        member, data = _read(archive)
        animation = package.find_aj_dat(archive, member)
        files = [{'name': info.filename, 'size': info.file_size} for info in archive.infolist()]
    fighter = FighterDat(data)
    moves = MoveTable(fighter).listing()
    # Shared scripts reuse the same hitbox fields. Present one editable value
    # per command, even when several moves reference the same bytes.
    for move in moves:
        for part in move['parts']:
            action = part['action']
            part['hits'] = [dict(hit, key=f"{fighter.actions[action].script_offset}-{hit['ordinal']}")
                            for hit in fighter.hitboxes(action)]
    motions, cues = [], []
    for action in fighter.actions:
        if action.motion:
            motions.append(dict(name=action.motion, action=action.index, size=action.anim_size))
        script = fighter.script(action.index)
        if not script:
            continue
        for cmd in script.commands:
            if cmd.after_end:
                break
            if cmd.key in ('graphic_effect', 'sound_effect'):
                cues.append(dict(motion=action.motion or f'Action {action.index}', frame=cmd.frame + 1,
                                 type=cmd.name, id=cmd.fields.get('gfx_id', cmd.fields.get('sfx_id')),
                                 bone=cmd.fields.get('bone_id')))
    spec = COMMANDS[CREATE_HITBOX]
    return dict(revision=revision, can_undo=creator_backup.can_undo(_backup(path.parent), revision),
                member=member, animation=animation, files=files,
                root=fighter.ft_root_name, moves=moves, motions=motions, cues=cues,
                fields=[dict(key=k, label=spec.param(k).name, min=spec.param(k).min,
                             max=spec.param(k).max) for k in FIELDS])


def _edit_echo(recipe, name, edits):
    if name:
        recipe['name'] = name
    recipe['ops'] = [*recipe.get('ops', []), *edits]
    return json.dumps(recipe, indent=2).encode()


def edited_files(folder, name, revision, changes, *, original=None):
    """A name makes a copy. In place, leave both fighter.json files byte-identical."""
    if not isinstance(changes, list) or not 1 <= len(changes) <= 256:
        raise ValueError('Choose between 1 and 256 hitbox changes.')
    edits = []
    for change in changes:
        if (not isinstance(change, dict) or change.get('field') not in FIELDS
                or any(type(change.get(k)) is not int for k in ('action', 'hitbox', 'value'))
                or change['action'] < 0 or change['hitbox'] < 0):
            raise ValueError('Expected a hitbox number, an action and a whole-number field value.')
        edits.append(dict(op='set_hitbox', move=f"action{change['action']}", hitbox=change['hitbox'],
                          field=change['field'], value=change['value']))

    if original is None:
        recover(folder)
        original = _snapshot(folder / 'fighter.zip')
    if _revision(original) != revision:
        raise ValueError('The fighter changed. Reopen it before editing.')
    path = io.BytesIO(original['fighter.zip'])
    with zipfile.ZipFile(path) as archive:
        member, data = _read(archive)
        basename = PurePosixPath(member).name
        if sum(PurePosixPath(n).name.lower() == basename.lower() for n in archive.namelist()) != 1:
            raise ValueError('Multiple fighter files have the same name.')
        result = ops.apply(data, edits)
        replacements = {basename: result.data}
        if package.ECHO_JSON in archive.namelist():
            if sum(PurePosixPath(n).name.lower() == package.ECHO_JSON for n in archive.namelist()) != 1:
                raise ValueError('Multiple Echo recipes have the same name.')
            replacements[package.ECHO_JSON] = _edit_echo(json.loads(archive.read(package.ECHO_JSON)), name, edits)

    output = io.BytesIO()
    rename = (lambda meta: dict(meta, name=name)) if name else None
    _rewrite_zip_fighter_json(path, output, mutate_json=rename,
                              replace_entries=replacements)
    files = {'fighter.zip': output.getvalue()}
    if name:
        meta = json.loads((folder / 'fighter.json').read_bytes())
        files['fighter.json'] = json.dumps(dict(meta, name=name), indent=2).encode()
    if package.ECHO_JSON in original:
        files[package.ECHO_JSON] = _edit_echo(json.loads(original[package.ECHO_JSON]), name, edits)
    return files


def update_fighter(folder, revision, changes=None, *, undo=False):
    """One persistent undo per fighter. Caller serializes saves with the Vault lock."""
    recover(folder)
    original = _snapshot(folder / 'fighter.zip')
    if _revision(original) != revision:
        raise ValueError('The fighter changed. Reopen it before editing.')
    backup = _backup(folder)
    if undo:
        files = creator_backup.read_backup(backup, revision, original)
    else:
        files = edited_files(folder, None, revision, changes, original=original)

    creator_backup.publish(backup, _paths(folder), lambda: _snapshot(folder / 'fighter.zip'),
                           _revision, original, files, undo=undo)
