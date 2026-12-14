"""Retake portraits in the Source Port's installed costume catalog."""

import base64
import binascii
import errno
from hashlib import sha256
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from PIL import Image

import file_retry
from core import config, viewer_tools
from core.constants import CHAR_PREFIXES
from core.path_safety import resolve_under_root, validate_path_segment
from play import launch, project, shelf
from shared.rendering.costume_preview import reject_blank_render, render_model_preview
from shared.rendering.csp_frame import CSP_HD_SIZE, derive_csp_versions
from shared.rendering.portrait import pose_character_key, poses_root

logger = logging.getLogger(__name__)
MAX_METADATA = 16 * 1024 * 1024
MAX_MODEL = 64 * 1024 * 1024
MAX_PREVIEW = 4 * 1024 * 1024
MAX_POSE = 1024 * 1024
PNG_URI = 'data:image/png;base64,'
POSE_SOURCE = 'Nucleus pose: '
CHARACTERS = {code.lower(): name for name, code in CHAR_PREFIXES.items() if name != 'G&W'}
ASSET_ID = re.compile(r'[a-zA-Z0-9_-]{1,128}')
SLOT = re.compile(r'Pl([a-z]{2})[a-z]{2}\.(?:dat|usd)', re.IGNORECASE)


class PoseUnavailable(ValueError):
    pass


def _open_pose_file(file):
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    if os.name == 'nt':
        return os.open(file, flags)
    # Walk the canonical path using directory handles. A folder swapped for a
    # symlink after validation cannot redirect a subsequent component lookup.
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(file.anchor, directory_flags)
    try:
        for part in file.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        return os.open(file.name, flags | os.O_NOFOLLOW, dir_fd=directory)
    finally:
        os.close(directory)


def _windows_pose_handle_matches(descriptor, file):
    import ctypes
    from ctypes import wintypes
    import msvcrt

    final_path = ctypes.windll.kernel32.GetFinalPathNameByHandleW
    final_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    final_path.restype = wintypes.DWORD
    handle = msvcrt.get_osfhandle(descriptor)
    size = final_path(handle, None, 0, 0)
    if not size:
        return False
    buffer = ctypes.create_unicode_buffer(size)
    length = final_path(handle, buffer, size, 0)
    if not 0 < length < len(buffer):
        return False
    path = buffer.value
    unc_prefix = '\\\\?\\UNC\\'
    if path.startswith(unc_prefix):
        path = '\\\\' + path[len(unc_prefix):]
    else:
        path = path.removeprefix('\\\\?\\')
    return Path(path) == file


def _catalog_root(entry_id):
    entry = shelf.get(entry_id)
    if entry_id == shelf.RETAIL_ID:
        profile = shelf.game_settings_file().parent
    elif entry.get('projectKey'):
        profile = shelf.project_profile(entry)
    else:
        raise shelf.ShelfError('This game has no Unlocked skin catalog of its own.', 404)
    relative = (profile / project.CATALOG_DIR).relative_to(shelf.play_root())
    return resolve_under_root(shelf.play_root(), relative.as_posix())


def _json(root, filename):
    try:
        with resolve_under_root(root, filename).open('rb') as stream:
            data = stream.read(MAX_METADATA + 1)
    except FileNotFoundError:
        return None
    if len(data) > MAX_METADATA:
        raise ValueError('The Unlocked Mods catalog is too large.')
    document = json.loads(data)
    if not isinstance(document, dict) or document.get('schema_version') != 1:
        raise ValueError('The Unlocked Mods catalog format is unsupported.')
    return document


def _character(asset):
    match = SLOT.fullmatch(asset.get('target_path', ''))
    return CHARACTERS.get(match[1].lower()) if match else None


def _disc_asset(asset):
    return (asset.get('source') or {}).get('kind') == 'disc'


def _portrait(asset):
    return next((item for item in asset.get('companions', [])
                 if item.get('kind') == 'csp' and not _disc_asset(item)), {})


def _pose(asset):
    source = _portrait(asset).get('source_member', '')
    return source[len(POSE_SOURCE):] if source.startswith(POSE_SOURCE) else None


class Catalog:
    """The catalog beside the game's settings. state.json takes precedence over the mirrors."""

    def __init__(self, entry_id):
        self.root = _catalog_root(entry_id)
        self.state = _json(self.root, 'state.json')
        self.catalog = self.state['catalog'] if self.state is not None else _json(self.root, 'catalog.json')
        self.profile = self.state['profile'] if self.state is not None else _json(self.root, 'profile.json')
        if self.state is not None and (self.catalog.get('schema_version') != 1
                                       or self.profile.get('schema_version') != 1):
            raise ValueError('The Unlocked Mods catalog format is unsupported.')
        self.assets = self.catalog['assets'] if self.catalog is not None else []
        if not isinstance(self.assets, list) or any(not isinstance(row, dict) for row in self.assets):
            raise ValueError('The Unlocked Mods catalog has an invalid list of assets.')
        self.skins = {row['id']: row for row in self.assets
                      if row.get('kind') == 'character_costume' and not _disc_asset(row) and _character(row)
                      and ASSET_ID.fullmatch(row.get('id', ''))}

    def skin(self, skin_id):
        asset = self.skins.get(skin_id)
        if asset is None:
            raise shelf.ShelfError('That installed skin could not be found.', 404)
        # Nana and Popo share a portrait. The Popo row is the one with a CSS slot.
        if _character(asset) == 'Nana' and asset.get('partner') in self.skins:
            raise shelf.ShelfError('Retake this pair from its Ice Climbers skin.', 409)
        return asset

    def list_skins(self):
        profile = self.profile or {}
        selections = profile.get('selections', {}) if profile.get('enabled', True) else {}
        return [dict(id=ident, name=row['name'], character=_character(row),
                     slot=row.get('costume', ''), active=selections.get(row['target_path']) == ident,
                     portrait=_portrait(row).get('sha256'), poseName=_pose(row))
                for ident, row in self.skins.items()
                if _character(row) != 'Nana' or row.get('partner') not in self.skins]

    def revision(self, asset):
        partner = self.skins.get(asset.get('partner'), {})
        return sha256(json.dumps([str(self.root), asset, partner], sort_keys=True).encode()).hexdigest()

    def portrait_bytes(self, asset):
        portrait = _portrait(asset)
        if not portrait:
            raise shelf.ShelfError('This skin has no portrait yet.', 404)
        return self._read_asset(portrait, MAX_METADATA)

    def _read_asset(self, asset, limit):
        with resolve_under_root(self.root, asset['stored_path']).open('rb') as stream:
            data = stream.read(limit + 1)
        if not data or len(data) > limit or sha256(data).hexdigest() != asset.get('sha256'):
            raise ValueError('The installed skin file or portrait no longer matches the Unlocked catalog.')
        return data

    def _stage_models(self, asset, folder):
        def copy_model(row):
            target = folder / row['target_path']  # verified by _character
            target.write_bytes(self._read_asset(row, MAX_MODEL))
            return target

        partner = self._paired_climber(asset)
        return copy_model(asset), copy_model(partner) if partner else None

    def _paired_climber(self, asset):
        partner = self.skins.get(asset.get('partner')) if _character(asset) == 'Ice Climbers' else None
        return partner if partner and _character(partner) == 'Nana' else None

    def _pose_folder(self, asset):
        return resolve_under_root(poses_root(), pose_character_key(_character(asset)))

    def _read_pose(self, asset, pose):
        validate_path_segment(pose, field='Pose')
        file = self._pose_folder(asset) / f'{pose}.yml'
        before = file.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise FileNotFoundError('That saved pose is unavailable.')
        try:
            descriptor = _open_pose_file(file)
        except OSError as error:
            if error.errno in (errno.ELOOP, errno.ENOTDIR):
                raise FileNotFoundError('That saved pose changed while opening it.') from error
            raise
        with os.fdopen(descriptor, 'rb') as stream:
            # Windows can follow a symlink when opening. Check the path of the
            # actual handle, even if the link has already been swapped back.
            if (not os.path.samestat(before, os.fstat(descriptor))
                    or (os.name == 'nt' and not _windows_pose_handle_matches(descriptor, file))):
                raise FileNotFoundError('That saved pose changed while opening it.')
            data = stream.read(MAX_POSE + 1)
        if len(data) > MAX_POSE:
            raise ValueError('The saved pose is too large.')
        return data

    def preview(self, asset, pose):
        with tempfile.TemporaryDirectory(prefix='unlocked-retake-') as temporary:
            folder = Path(temporary)
            options = {}
            if pose:
                try:
                    data = self._read_pose(asset, pose)
                except FileNotFoundError as error:
                    raise PoseUnavailable(f'The saved pose “{pose}” is unavailable.') from error
                staged = folder / 'pose.yml'
                staged.write_bytes(data)
                options['pose_path'] = staged
            dat, nana = self._stage_models(asset, folder)
            return render_model_preview(dat, _character(asset), pose, paired_dat=nana, **options)

    def saved_poses(self, asset):
        if self._paired_climber(asset):
            return []
        folder = self._pose_folder(asset)
        names = []
        for file in folder.glob('*.yml'):
            pose = file.stem
            if pose.endswith('__viewer') or file.is_symlink() or not file.is_file():
                continue
            try:
                _requested_pose({'poseName': pose}, asset)
            except ValueError:
                continue
            names.append(pose)
        return sorted(names, key=lambda name: (name.casefold(), name))

    def viewer_paths(self, asset):
        folder = viewer_tools.new_viewer_folder('viewer_')
        try:
            dat, nana = self._stage_models(asset, folder)
            character = _character(asset)

            def paths(model, name):
                return {'datFile': str(model), 'logsPath': str(config.LOGS_PATH),
                        'sceneFile': _path(viewer_tools.find_scene_file(name)),
                        'ajFile': _path(viewer_tools.find_aj_file(name)),
                        'dataFile': _path(viewer_tools.find_fighter_data_file(name))}

            result = paths(dat, character)
            if nana:
                result['members'] = [
                    {**result, 'memberId': 'popo', 'name': 'Popo', 'datName': dat.name},
                    {**paths(nana, 'Nana'), 'memberId': 'nana', 'name': 'Nana', 'datName': nana.name}]
            return result
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def save_portrait(self, asset, png, pose):
        digest = sha256(png).hexdigest()
        # Use the game's player-assigned picture convention for retaken portraits.
        relative = f"assets/{asset['id']}/companions/csp-{digest[:16]}.png"
        path = resolve_under_root(self.root, relative)
        old = _portrait(asset)
        source = POSE_SOURCE + pose if pose else 'Nucleus portrait'
        asset['companions'] = [
            {'kind': 'csp', 'stored_path': relative, 'sha256': digest,
             'source_member': source, 'status': 'native_texture_override'},
            *(item for item in asset.get('companions', []) if item.get('kind') != 'csp'),
        ]
        if self.state is not None and digest != old.get('sha256'):
            self.profile['generation'] = max(1, self.profile.get('generation', 1)) + 1
        filename, document = ('catalog.json', self.catalog) if self.state is None else ('state.json', self.state)
        manifest = resolve_under_root(self.root, filename)
        if len(json.dumps(document, indent=2)) > MAX_METADATA:
            raise shelf.ShelfError('The Unlocked Mods catalog is full. Remove a mod before retaking a portrait.', 409)
        # Publish the new file before publishing the pointer. The old portrait
        # remains readable if the catalog swap fails or the process stops.
        _write_picture(path, png)
        try:
            shelf.write_json(manifest, document)
        except OSError:
            if old.get('stored_path') != relative:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    logger.info('Could not remove the staged Unlocked portrait', exc_info=True)
            raise
        if self.state is not None:
            for filename, document in [('catalog.json', self.catalog), ('profile.json', self.profile)]:
                try:
                    shelf.write_json(resolve_under_root(self.root, filename), document)
                except (OSError, ValueError):
                    logger.warning('Could not refresh Unlocked’s %s mirror', filename, exc_info=True)
        old_path = old.get('stored_path', '')
        # Only reap an older retake of this same skin, never a pack's source art.
        if old_path != relative and re.fullmatch(
                rf"assets/{re.escape(asset['id'])}/companions/csp-[a-f0-9]{{16}}\.png", old_path):
            try:
                resolve_under_root(self.root, old_path).unlink(missing_ok=True)
            except (OSError, ValueError):
                logger.info('Could not remove the previous Unlocked portrait', exc_info=True)
        return digest


def _path(path):
    return str(path) if path is not None else None


def _write_picture(path, png):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(png)
            stream.flush()
            os.fsync(stream.fileno())
        file_retry.replace(filename, path)
    finally:
        Path(filename).unlink(missing_ok=True)


def _preview_bytes(uri):
    if not isinstance(uri, str) or not uri.startswith(PNG_URI) or len(uri) > MAX_PREVIEW:
        raise ValueError('Preview a portrait before saving it.')
    try:
        data = base64.b64decode(uri[len(PNG_URI):], validate=True)
        with Image.open(BytesIO(data), formats=['PNG']) as image:
            if any(size > limit for size, limit in zip(image.size, CSP_HD_SIZE)):
                raise ValueError('Portrait preview is too large.')
            image.verify()
    except (binascii.Error, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('The portrait preview is not a usable PNG.') from exc
    reject_blank_render(data)
    return data


def retake(entry_id, skin_id, body):
    action = body.get('action', 'preview')
    if action not in ('preview', 'apply', 'model'):
        raise ValueError('Choose preview, apply or model.')
    if action == 'apply':
        png = installed_png(_preview_bytes(body.get('imageData')))
        # Use the same launch reservation as the project importer, and stop
        # against running clients that also write this catalog.
        with launch.exclusive_start(), shelf.locked():
            project.ensure_closed('Close Nucleus Unlocked before saving the portrait.')
            if project.importing():
                raise shelf.ShelfError('Wait for the project export before saving the portrait.', 409)
            catalog = Catalog(entry_id)
            asset = catalog.skin(skin_id)
            if body.get('revision') != catalog.revision(asset):
                raise shelf.ShelfError('This skin or its portrait changed. Take a new preview.', 409)
            pose = _requested_pose(body, asset)
            digest = catalog.save_portrait(asset, png, pose)
        return {'portrait': digest, 'poseName': pose}

    catalog = Catalog(entry_id)
    asset = catalog.skin(skin_id)
    if action == 'model':
        return catalog.viewer_paths(asset)
    pose = _requested_pose(body, asset)
    png, rendered = render_preview(catalog, asset, pose)
    return {'dataUri': PNG_URI + base64.b64encode(png).decode('ascii'), 'poseName': rendered,
            'revision': catalog.revision(asset)}


def render_preview(catalog, asset, pose):
    png, rendered = catalog.preview(asset, pose)
    if pose and rendered != pose:
        raise ValueError(f'Could not render pose “{pose}” for this costume.')
    return png, rendered


def installed_png(preview):
    png, _ = derive_csp_versions(preview)
    return png


def _requested_pose(body, asset):
    pose = body.get('poseName', _pose(asset))
    if pose is not None and (not isinstance(pose, str) or not pose.isprintable() or len(pose) > 128):
        raise ValueError('Choose a pose from this fighter’s pose library.')
    if pose is not None:
        validate_path_segment(pose, field='Pose')
    return pose
