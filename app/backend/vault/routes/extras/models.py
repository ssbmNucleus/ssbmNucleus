"""
Model extras - for 3D model replacements (gun, etc.).

The /api/mex/storage/models/* routes; the model extract/import through the
HSDRawViewer CLI is vault/extras/models.py. Putting the vanilla model back is
the shared /api/mex/storage/extras/restore-vanilla (projects/routes/extras.py).
"""

import uuid
import logging
import shutil
from datetime import datetime
from pathlib import Path
from xml.parsers.expat import ExpatError

from flask import request, jsonify
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

import file_retry
from core.extra_lookup import get_extra_type, get_storage_character
from core.file_lock import LockBusy
from core.metadata import load_metadata, metadata_transaction, save_metadata
from core.safe_extract import assert_trusted_root, staged_directory

from . import extras_bp
from vault.extras import helpers
from vault.extras.models import (MODEL_UPLOAD_FILES, MODEL_UPLOAD_MAX, MissingModelTextures,
                                 ModelNotInDat, ModelToolError,
                                 check_model_layout, copy_model_between_dats,
                                 import_model_to_dat, model_extra_location, remove_model_files,
                                 save_dae_upload, save_dat_model, validate_dae_model)

logger = logging.getLogger(__name__)


@extras_bp.route('/api/mex/storage/models/create', methods=['POST'])
def create_model_extra():
    """Create a model extra from a .dae with images, a model ZIP, or a fighter .dat.

    For .dat files, extracts the model as .dae. Extras that preserve native
    materials also keep the uploaded DAT in the same folder for installation.
    Stores the .dae and its textures in a folder
    of its own: storage/[Character]/models/[mod_id]/[mod_id].dae

    Request: multipart/form-data with:
        - character: Character name (e.g., "Falco")
        - extraType: Extra type ID (e.g., "gun")
        - name: Display name for the mod
        - file: The .dae, .zip or .dat file
        - textures: Optional PNG or BMP uploads (repeated)
        - allowMissingTextures: "true" to import without missing images
    """
    try:
        request.max_content_length = MODEL_UPLOAD_MAX
        character = request.form.get('character')
        extra_type = request.form.get('extraType')
        name = request.form.get('name', 'Custom Model')

        if not character or not extra_type:
            return jsonify({
                'success': False,
                'error': 'Missing character or extraType parameter'
            }), 400

        files = request.files.getlist('file')
        if not files or not files[0].filename:
            return jsonify({
                'success': False,
                'error': 'Select a model file.'
            }), 400

        textures = request.files.getlist('textures')
        if len(files) != 1 or len(textures) >= MODEL_UPLOAD_FILES:
            return jsonify({
                'success': False,
                'error': 'Upload one model and up to 255 texture files.'
            }), 400
        file = files[0]

        # Verify this extra type exists and is a model type
        type_config = get_extra_type(character, extra_type)
        if not type_config:
            return jsonify({
                'success': False,
                'error': f'Extra type "{extra_type}" not defined for {character}'
            }), 400

        if type_config.get('type') != 'model':
            return jsonify({
                'success': False,
                'error': f'Extra type "{extra_type}" is not a model type'
            }), 400

        # Get storage character
        storage_char = get_storage_character(character, extra_type)

        filename = secure_filename(file.filename)
        file_ext = Path(file.filename).suffix.lower()
        if file_ext not in ('.dae', '.dat', '.zip'):
            return jsonify({
                'success': False,
                'error': 'Choose a .dae, .zip or .dat file.'
            }), 400
        if file_ext == '.dat' and textures:
            return jsonify({'success': False, 'error': 'Upload the fighter .dat by itself.'}), 400
        jobj_path = type_config.get('model_path')
        if file_ext == '.dat' and not jobj_path:
            return jsonify({
                'success': False,
                'error': 'Model path not configured for this extra type'
            }), 400

        mod_id = f"{extra_type}_{uuid.uuid4().hex[:8]}"
        try:
            storage_dir = assert_trusted_root(helpers.STORAGE_PATH / storage_char)
            models_dir, model_file = model_extra_location(storage_dir, mod_id)
            with staged_directory(models_dir) as staging:
                dae_path = staging / f"{mod_id}.dae"
                if file_ext == '.dat':
                    save_dat_model(file.stream, type_config, dae_path, character)
                else:
                    save_dae_upload(file, textures, dae_path,
                                    allow_missing=request.form.get('allowMissingTextures') == 'true')
                    validate_dae_model(character, type_config, dae_path)
        except ModelNotInDat:
            # A costume or other file with no such model: say which file the
            # editor needs instead of HSDRawViewer's path.
            return jsonify({
                'success': False,
                'error': (f"{filename} has no {type_config.get('name', 'model')} in it. "
                          f"Upload the {type_config['target_file']} that has the custom "
                          "model inside; a costume .dat does not carry one.")
            }), 400
        except MissingModelTextures as error:
            return jsonify({'success': False, 'error': str(error), 'missingTextures': error.names}), 422
        except ExpatError:
            return jsonify({'success': False, 'error': 'The .dae file could not be read as COLLADA.'}), 400
        except ValueError as error:
            return jsonify({'success': False, 'error': str(error)}), 400
        except ModelToolError as error:
            logger.info('Model upload could not be read: %s', error)
            return jsonify({'success': False, 'error': 'The model could not be read. Re-export it with mesh geometry and try again.'}), 400

        new_mod = {
            'id': mod_id,
            'name': name,
            'type': 'model',
            'date_added': datetime.now().isoformat(),
            'source': 'uploaded',
            'model_file': model_file
        }

        try:
            with metadata_transaction(default={'characters': {}}) as metadata:
                char_data = metadata.setdefault('characters', {}).setdefault(storage_char, {'skins': []})
                char_data.setdefault('extras', {}).setdefault(extra_type, []).append(new_mod)
        except Exception:
            shutil.rmtree(models_dir, ignore_errors=True)
            raise

        logger.info(f"[OK] Created model extra '{name}' ({extra_type}) for {storage_char}")

        return jsonify({
            'success': True,
            'mod': new_mod
        })

    except RequestEntityTooLarge:
        return jsonify({'success': False, 'error': 'The upload exceeds 128 MB or has too many files.'}), 413
    except Exception as e:
        logger.error(f"Create model extra error: {str(e)}", exc_info=True)
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@extras_bp.route('/api/mex/storage/models/install', methods=['POST'])
def install_model_extra():
    """Install a model extra into the target fighter DAT.

    Request body:
    {
        "character": "Falco",
        "extraType": "gun",
        "modId": "gun_abc123"
    }
    """
    try:
        data = request.json
        character = data.get('character')
        extra_type = data.get('extraType')
        mod_id = data.get('modId')

        if not character or not extra_type or not mod_id:
            return jsonify({
                'success': False,
                'error': 'Missing character, extraType, or modId parameter'
            }), 400

        # Get extra type config
        type_config = get_extra_type(character, extra_type)
        if not type_config:
            return jsonify({
                'success': False,
                'error': f'Extra type "{extra_type}" not defined for {character}'
            }), 400

        if type_config.get('type') != 'model':
            return jsonify({
                'success': False,
                'error': f'Extra type "{extra_type}" is not a model type'
            }), 400

        # Get storage character
        storage_char = get_storage_character(character, extra_type)

        # Find the .dat file in MEX project
        try:
            files_dir = helpers.get_project_files_dir()
        except Exception as e:
            return jsonify({
                'success': False,
                'error': str(e)
            }), 400

        target_file = type_config['target_file']
        jobj_path = type_config.get('model_path')

        if not jobj_path:
            return jsonify({
                'success': False,
                'error': 'Model path not configured for this extra type'
            }), 400

        dat_path = helpers.project_extra_dat(files_dir, character, type_config, data.get('fighterId'))

        # Load metadata to find the mod (via the core.metadata DAL)
        metadata = load_metadata()
        if metadata is None:
            return jsonify({
                'success': False,
                'error': 'Metadata file not found'
            }), 404

        # Find the mod
        char_data = metadata.get('characters', {}).get(storage_char, {})
        extras = char_data.get('extras', {})
        mods = extras.get(extra_type, [])

        found_mod = None
        for mod in mods:
            if mod.get('id') == mod_id:
                found_mod = mod
                break

        if not found_mod:
            return jsonify({
                'success': False,
                'error': f'Mod {mod_id} not found'
            }), 404

        # Get the .dae file path
        model_file = found_mod.get('model_file')
        if not model_file:
            return jsonify({
                'success': False,
                'error': 'Model file not found in mod metadata'
            }), 400

        dae_path = helpers.STORAGE_PATH / storage_char / model_file
        if not dae_path.exists():
            return jsonify({
                'success': False,
                'error': f'Model file not found: {dae_path}'
            }), 404

        from vault.extras import effect_slots
        if effect_slots.supports(type_config) and (found_mod.get('modifications') or {}).get('effect_slots'):
            with helpers.project_dat_lock(dat_path, files_dir):
                effect_slots.install(dat_path, helpers.STORAGE_PATH / storage_char, found_mod, type_config)
            return jsonify(success=True)

        # Stage the result before replacing the fighter file. Older Vault
        # entries and COLLADA uploads have only the DAE.
        source_dat = dae_path.with_suffix('.dat')
        with helpers.project_dat_lock(dat_path, files_dir), helpers.temporary_dat(dat_path, files_dir.parent) as temp_output:
            if effect_slots.has_records(dat_path.read_bytes()):
                return jsonify(success=False, error='Restore the imported effects before installing a DAE model.'), 409
            if type_config.get('preserve_dat_model') and source_dat.is_file():
                check_model_layout(dat_path, source_dat, jobj_path)
                copy_model_between_dats(dat_path, jobj_path, source_dat, temp_output)
            else:
                import_model_to_dat(dat_path, jobj_path, dae_path, temp_output)
                if type_config.get('preserve_dat_model'):
                    check_model_layout(dat_path, temp_output, jobj_path)

            # Replace original with modified
            file_retry.replace(str(temp_output), str(dat_path))
            logger.info(f"[OK] Installed model '{found_mod['name']}' to {target_file}")

        return jsonify({
            'success': True
        })

    except FileNotFoundError as error:
        return jsonify({'success': False, 'error': str(error)}), 404
    except (ValueError, ModelToolError, LockBusy) as error:
        return jsonify({'success': False, 'error': str(error)}), 409
    except Exception as e:
        logger.error(f"Install model extra error: {str(e)}", exc_info=True)
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@extras_bp.route('/api/mex/storage/models/delete', methods=['POST'])
def delete_model_extra():
    """Delete a model extra and its .dae file.

    Request body:
    {
        "character": "Falco",
        "extraType": "gun",
        "modId": "gun_abc123"
    }
    """
    try:
        data = request.json
        character = data.get('character')
        extra_type = data.get('extraType')
        mod_id = data.get('modId')

        if not character or not extra_type or not mod_id:
            return jsonify({
                'success': False,
                'error': 'Missing character, extraType, or modId parameter'
            }), 400

        # Get storage character
        storage_char = get_storage_character(character, extra_type)

        # Load metadata (via the core.metadata DAL)
        metadata = load_metadata()
        if metadata is None:
            return jsonify({
                'success': False,
                'error': 'Metadata file not found'
            }), 404

        # Find the mod
        char_data = metadata.get('characters', {}).get(storage_char, {})
        extras = char_data.get('extras', {})
        mods = extras.get(extra_type, [])

        # Find and remove the mod
        found_mod = None
        new_mods = []
        for mod in mods:
            if mod.get('id') == mod_id:
                found_mod = mod
            else:
                new_mods.append(mod)

        if not found_mod:
            return jsonify({
                'success': False,
                'error': f'Mod {mod_id} not found'
            }), 404

        # Delete the model and what its export wrote with it
        model_file = found_mod.get('model_file')
        if model_file:
            remove_model_files(helpers.STORAGE_PATH / storage_char, model_file, mod_id)

        # Update metadata
        extras[extra_type] = new_mods

        # Save metadata (atomic, via the DAL)
        save_metadata(metadata)

        logger.info(f"[OK] Deleted model extra {mod_id} from {storage_char}")

        return jsonify({
            'success': True
        })

    except Exception as e:
        logger.error(f"Delete model extra error: {str(e)}", exc_info=True)
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500
