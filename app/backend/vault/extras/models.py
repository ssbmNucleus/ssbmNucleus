"""
Model extras engine: extract a model from a fighter DAT, import one back into
it, and copy the vanilla model back, with the HSDRawViewer CLI (gun and other
3D model replacements).
"""

import io
import logging
import shutil
import subprocess
from functools import partial
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from PIL import Image

import file_retry
from core.config import get_subprocess_args
from core.safe_extract import destination_key, member_parts, new_budget, preflight_zip
from shared.collada import element_children, external_images, parse_dae, set_image_path
from shared.rendering.dat_colours import DatError
from vault.catalog.bundles import read_member
from vault.extras import helpers
from vault.extras.fighter_dat import article_joint_layout, read_fighter_dat

logger = logging.getLogger(__name__)

# HSDRawViewer's model importer reads PNG and BMP diffuse maps.
MODEL_IMAGE_TYPES = {'.png': 'PNG', '.bmp': 'BMP'}
MODEL_FILE_MAX = 32 * 1024 ** 2
MODEL_UPLOAD_MAX = 128 * 1024 ** 2
MODEL_UPLOAD_FILES = 256
MODEL_IMAGE_PIXELS = 16 * 1024 ** 2


class ModelToolError(RuntimeError):
    """An HSDRawViewer model operation failed; the message is its reason."""


class ModelNotInDat(ModelToolError):
    """The DAT has no joint at the model path (e.g. a costume file was given
    where the fighter's PlXx.dat was expected)."""


class ModelLayoutError(ValueError):
    """The model cannot use the destination fighter's article animations."""


class MissingModelTextures(ValueError):
    def __init__(self, names):
        self.names = names
        super().__init__('This model is missing texture files. Parts of it may appear white.')


def _upload_basename(name):
    parts = member_parts(name)
    if len(parts) != 1 or parts[0] != name:
        raise ValueError('Upload file names must contain only the file name.')
    return name


def _read_model_file(upload):
    data = upload.stream.read(MODEL_FILE_MAX + 1)
    if len(data) > MODEL_FILE_MAX:
        raise ValueError(f'{upload.filename} is larger than 32 MB.')
    return data


def _texture_sources(files, read):
    sources = {}
    for name, source in files:
        name = _upload_basename(name)
        if Path(name).suffix.lower() not in MODEL_IMAGE_TYPES:
            raise ValueError(f'{name} is not a supported texture. Use PNG or BMP.')
        key = destination_key((name,))
        if key in sources:
            raise ValueError(f'More than one texture is named {name}. Give each texture a unique file name.')
        sources[key] = (name, partial(read, source))
    return sources


def _write_texture(path, data):
    image_type = MODEL_IMAGE_TYPES[path.suffix.lower()]
    try:
        with Image.open(io.BytesIO(data), formats=[image_type]) as image:
            if image.width * image.height > MODEL_IMAGE_PIXELS:
                raise ValueError(f'{path.name} exceeds 16 megapixels.')
            image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f'{path.name} must be a readable {image_type} image within 16 megapixels.') from error
    path.write_bytes(data)


def _require_mesh_faces(root):
    primitives = {'triangles', 'polylist', 'polygons', 'trifans', 'tristrips'}
    if not any(primitive.localName in primitives
               and any(index.firstChild and (index.firstChild.nodeValue or '').strip()
                       for index in element_children(primitive, 'p'))
               for library in element_children(root, 'library_geometries')
               for geometry in element_children(library, 'geometry')
               for mesh in element_children(geometry, 'mesh')
               for primitive in mesh.childNodes):
        raise ValueError('This COLLADA file has no mesh faces. Export the model with geometry and try again.')


def _save_dae(data, sources, dae_path, allow_missing):
    root = parse_dae(data)
    _require_mesh_faces(root)
    # HSDRawViewer can also look up a PNG by material name when there is no
    # diffuse map. Keep those lookups local to the uploaded model.
    for library in element_children(root, 'library_materials'):
        for material in element_children(library, 'material'):
            if any(c in material.getAttribute(attr) for attr in ('id', 'name') for c in '/\\:'):
                raise ValueError('COLLADA material names cannot contain file paths.')

    missing, used = {}, {}
    rewritten = False
    for node, path, name in external_images(root):
        _upload_basename(name)
        key = destination_key((name,))
        if key in sources:
            used[key] = sources[key]
            name = sources[key][0]
        else:
            missing.setdefault(key, name)
        if path != name:
            set_image_path(node, name)
            rewritten = True

    if missing and not allow_missing:
        raise MissingModelTextures(list(missing.values()))
    # The native importer looks up some COLLADA elements by their unprefixed
    # names. Keep the source's namespace declarations when writing references.
    dae_path.write_bytes(root.ownerDocument.toxml(encoding='utf-8') if rewritten else data)
    for name, read in used.values():
        _write_texture(dae_path.with_name(name), read())


def save_dae_upload(upload, textures, dae_path, *, allow_missing=False):
    """Save a loose or zipped COLLADA model with its referenced images beside it."""
    loose = _texture_sources(((file.filename, file) for file in textures), _read_model_file)
    if Path(upload.filename).suffix.lower() == '.dae':
        _save_dae(_read_model_file(upload), loose, dae_path, allow_missing)
        return

    # Use the same whole-archive preflight and bounded reads as .ssbm bundles.
    budget = new_budget(max_bytes=MODEL_UPLOAD_MAX, max_members=MODEL_UPLOAD_FILES,
                        max_member_bytes=MODEL_FILE_MAX,
                        message='This model ZIP exceeds the size or file count limit.')
    try:
        with ZipFile(upload.stream) as archive:
            members = [member for member in preflight_zip(archive, budget=budget) if not member.is_dir]
            daes = [member.name for member in members if Path(member.parts[-1]).suffix.lower() == '.dae']
            if len(daes) != 1:
                raise ValueError('The ZIP must contain one .dae model.')
            read = partial(read_member, archive, cap=MODEL_FILE_MAX)
            images = ((member.parts[-1], member.name) for member in members
                      if Path(member.parts[-1]).suffix.lower() in MODEL_IMAGE_TYPES)
            sources = _texture_sources(images, read)
            _save_dae(read(daes[0]), sources | loose, dae_path, allow_missing)
    except (BadZipFile, NotImplementedError, RuntimeError) as error:
        raise ValueError('The model ZIP could not be read. Use a ZIP without a password.') from error


def _failure_reason(result):
    """Why a `--model` run failed, in HSDRawViewer's own words.

    HSDRawViewer prints its errors on stdout ("ERROR: ..."), not stderr, so a
    message built from stderr alone was empty ("Model export failed: ").
    """
    lines = [line.strip() for line in (result.stdout or '').splitlines() if line.strip()]
    errors = [line[len('ERROR:'):].strip() for line in lines if line.startswith('ERROR:')]
    if errors:
        return errors[0]
    if (result.stderr or '').strip():
        return result.stderr.strip()
    if lines:
        return lines[-1]
    return f'HSDRawViewer exited with code {result.returncode} and printed nothing'


def _run_model_tool(cmd, action, timeout):
    """Run one `HSDRawViewer --model ...` command. It succeeded only when it
    exits 0 AND prints its SUCCESS line: older builds exit 0 on an operation
    they do not know."""
    if not helpers.HSDRAW_VIEWER_PATH:
        raise ModelToolError("HSDRawViewer path not configured")
    cmd = [str(helpers.HSDRAW_VIEWER_PATH), '--model', *[str(part) for part in cmd]]
    logger.info(f"Running model {action}: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                            **get_subprocess_args())
    if result.returncode != 0 or 'SUCCESS:' not in (result.stdout or ''):
        reason = _failure_reason(result)
        logger.error(f"Model {action} failed: {reason}\n{result.stdout}")
        error = ModelNotInDat if 'Could not find JOBJ at path' in reason else ModelToolError
        raise error(f"Model {action} failed: {reason}")
    logger.info(f"Model {action} output: {result.stdout}")
    return True


def model_extra_location(storage_char_dir, mod_id):
    """(folder, model_file) for a new model extra's exported model.

    Each model gets a folder of its own, ``models/<mod_id>/<mod_id>.dae``. The
    export writes the model's textures beside the .dae under fixed names
    (``Texture_0_CMP.png``...), so when every gun of a character shared
    ``models/``, exporting a second one overwrote the first one's textures.
    ``model_file`` is relative to the storage character's folder, as metadata
    stores it.
    """
    folder = Path(storage_char_dir) / 'models' / mod_id
    return folder, f"models/{mod_id}/{mod_id}.dae"


def remove_model_files(storage_char_dir, model_file, mod_id):
    """Delete a model extra's stored .dae and what its export wrote with it.

    A model in its own folder (model_extra_location) goes with that folder.
    One from before that layout (``models/<mod_id>.dae``) loses its .dae and
    ``.textures.json``; its textures stay, because another model of that era
    may be using the same file names.
    """
    path = Path(storage_char_dir) / model_file
    if path.parent.name == mod_id and path.parent.parent.name == 'models':
        if path.parent.is_dir():
            shutil.rmtree(path.parent)
            logger.info(f"Deleted model folder: {path.parent}")
        return
    for p in (path, path.with_name(path.name + '.textures.json')):
        if p.exists():
            p.unlink()
            logger.info(f"Deleted model file: {p}")


def extract_model_from_dat(dat_path, jobj_path, output_dae_path):
    """Extract a model from a DAT file using HSDRawViewer CLI.

    Args:
        dat_path: Path to the source .dat file
        jobj_path: Path within the DAT to the JOBJ (e.g., "ftDataFalco/Articles/Articles_1/Model_/RootModelJoint")
        output_dae_path: Path to save the exported .dae file

    Returns:
        True if successful; raises ModelToolError (ModelNotInDat when the DAT
        has no joint at jobj_path) on failure
    """
    return _run_model_tool(['export', dat_path, jobj_path, output_dae_path], 'export', 60)


def model_import_target(character, type_config):
    """Use the local retail reference or a compatible fighter in an open project."""
    from core.state import get_current_project_path
    from projects.install.project_fighters import fighter_extra_dat
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref

    reference = ensure_vanilla_ref(type_config['target_file'])
    if reference is not None:
        return reference
    project = get_current_project_path()
    if project is not None:
        try:
            return fighter_extra_dat(character, type_config, project)
        except (FileNotFoundError, ValueError):
            pass
    if type_config.get('preserve_dat_model'):
        raise ModelLayoutError('Open a project with this fighter or set your vanilla Melee ISO in Settings, then import again.')
    return None


def check_model_layout(reference, candidate, jobj_path):
    """Check the shared animation layout for Toad and Taunt model swaps."""
    message = ('This model has a different joint layout from the fighter’s article. '
               'Use a model made for this fighter and game revision.')
    try:
        expected = article_joint_layout(read_fighter_dat(reference), jobj_path)
        actual = article_joint_layout(read_fighter_dat(candidate), jobj_path)
    except DatError as error:
        raise ModelLayoutError(message) from error
    if actual != expected:
        raise ModelLayoutError(message)


def validate_dae_model(character, type_config, dae_path):
    reference = model_import_target(character, type_config)
    if reference is None:
        return  # A gun can be saved before a fighter DAT is available for a trial import.
    joint = type_config['model_path']
    with helpers.temporary_dat(reference, dae_path.parent) as preview:
        import_model_to_dat(reference, joint, dae_path, preview)
        if type_config.get('preserve_dat_model'):
            check_model_layout(reference, preview, joint)


def save_dat_model(stream, type_config, dae_path, character):
    """Save a model preview and, where required, its native DAT for installation."""
    source_dat = dae_path.with_suffix('.dat')
    with source_dat.open('wb') as output:
        shutil.copyfileobj(stream, output)
    source = read_fighter_dat(source_dat)
    try:
        article_joint_layout(source, type_config['model_path'])
    except DatError as error:
        raise ModelNotInDat(f'Use the {type_config["target_file"]} fighter DAT that contains this model.') from error
    preserve_dat = type_config.get('preserve_dat_model')
    if preserve_dat:
        reference = model_import_target(character, type_config)
        check_model_layout(reference, source_dat, type_config['model_path'])
    extract_model_from_dat(source_dat, type_config['model_path'], dae_path)
    _require_mesh_faces(parse_dae(dae_path.read_bytes()))
    if not preserve_dat:
        source_dat.unlink()


def import_model_to_dat(dat_path, jobj_path, model_dae_path, output_dat_path):
    """Import a model into a DAT file using HSDRawViewer CLI.

    Args:
        dat_path: Path to the source .dat file
        jobj_path: Path within the DAT to the JOBJ
        model_dae_path: Path to the .dae model file to import
        output_dat_path: Path to save the modified .dat file

    Returns:
        True if successful, raises ModelToolError on failure
    """
    return _run_model_tool(['import', dat_path, jobj_path, model_dae_path, output_dat_path],
                           'import', 120)


def copy_model_between_dats(dat_path, jobj_path, source_dat_path, output_dat_path):
    """Put the model at jobj_path in source_dat_path, exactly as that file
    stores it, in place of dat_path's and save to output_dat_path
    (`HSDRawViewer --model copy`). With the vanilla reference as the source
    this is restore-vanilla: no model-format round trip, nothing re-encoded.

    Raises ModelToolError on failure.
    """
    return _run_model_tool(['copy', dat_path, jobj_path, source_dat_path, output_dat_path],
                           'copy', 60)


def restore_vanilla_model(dat_path, type_config, *, directory=None):
    """Put the vanilla model back into the project's DAT (restore-vanilla for
    a model extra), copied from the vanilla reference of the same file. The
    rest of the DAT, other extras included, is kept.

    Raises ModelToolError when there is no vanilla reference or the copy fails;
    the project's DAT is then untouched.
    """
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref
    target_file = type_config['target_file']
    jobj_path = type_config.get('model_path')
    if not jobj_path:
        raise ModelToolError('Model path not configured for this extra type')
    reference = ensure_vanilla_ref(target_file)
    if reference is None:
        raise ModelToolError(f'No vanilla {target_file} to copy the model from '
                             '(set your vanilla Melee ISO in Settings first)')
    dat_path = Path(dat_path)
    if type_config.get('preserve_dat_model'):
        check_model_layout(dat_path, reference, jobj_path)
    with helpers.temporary_dat(dat_path, directory) as temp_output:
        copy_model_between_dats(dat_path, jobj_path, reference, temp_output)
        file_retry.replace(str(temp_output), str(dat_path))
