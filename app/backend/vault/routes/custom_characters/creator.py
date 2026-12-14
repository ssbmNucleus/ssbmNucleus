"""Inspect, edit and restore a custom fighter in the Vault."""
import json
import struct
import zipfile

from flask import jsonify, request

from core.config import CUSTOM_CHARACTERS_PATH
from core.metadata import metadata_write_transaction
from core.path_safety import resolve_under_root, validate_path_segment
from vault.catalog.custom_characters import _find_entry, _read_metadata
from vault.echo.editor import edited_files, inspect_fighter, update_fighter
from vault.importing.custom_character_zip import import_custom_character_zip_bytes
from . import _build_full_vault_export_bytes, custom_characters_bp


@custom_characters_bp.route('/api/mex/custom-characters/<slug>/creator', methods=['GET', 'POST'])
@metadata_write_transaction
def character_creator(slug):
    try:
        folder = resolve_under_root(CUSTOM_CHARACTERS_PATH, validate_path_segment(slug))
        entry = _find_entry(_read_metadata(), slug)
        if entry and entry.get('climbers'):
            return jsonify(success=False, error='Climbers pairs are rebuilt during installation and cannot keep edits.'), 400
        if not entry or not all((folder / f).is_file() for f in ('fighter.zip', 'fighter.json')):
            return jsonify(success=False, error='This character needs a full fighter ZIP. Skins alone have no moves to edit.'), 404
        if request.method == 'GET':
            fighter = json.loads((folder / 'fighter.json').read_bytes())
            lookup = (fighter.get('boneDefinitions') or {}).get('lookup') or {}
            return jsonify(success=True, bones=lookup, **inspect_fighter(folder / 'fighter.zip'))

        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError('Expected a fighter edit.')
        mode = body.get('mode', 'copy')
        if mode in ('overwrite', 'undo'):
            update_fighter(folder, body.get('revision'), body.get('changes'), undo=mode == 'undo')
            return jsonify(success=True, character=entry)
        if mode != 'copy':
            raise ValueError('Choose copy, overwrite or undo.')
        name = body.get('name')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or name.strip() == entry['name']:
            raise ValueError('Give the copy a different name of up to 48 characters.')
        name = name.strip()
        files = edited_files(folder, name, body.get('revision'), body.get('changes'))
        copy = dict(entry, name=name, source='zip')
        # A new variation must not answer a future retry of the original clone job.
        for key in ('clone_recipe', 'builtin', 'randall_source_file'):
            copy.pop(key, None)
        data = _build_full_vault_export_bytes(slug, replacements=files, entry_override=copy)
        saved = import_custom_character_zip_bytes(data, name)
        return jsonify(success=True, character=saved)
    except (ValueError, KeyError, zipfile.BadZipFile, struct.error, IndexError, TypeError,
            AttributeError, OverflowError, RuntimeError) as exc:
        if request.method == 'POST' and isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
            return jsonify(success=False, error=str(exc)), 400
        return jsonify(success=False, error='Cannot read the fighter data. Try a complete fighter ZIP with moves.'), 400
    except OSError:
        return jsonify(success=False, error='Could not read or save the fighter. Check disk space and file access.'), 500
