"""Staging, cleanup and labels for the project export shelf job, plus Vanilla cover art."""

import hashlib
import logging
import os
import re
import secrets
import shutil
import struct
import tempfile
import time
from pathlib import Path

import file_retry
from core import jobs
from play import shelf

logger = logging.getLogger(__name__)

ADD_KIND = 'shelf_add'

BANNER_FILE = 'opening.bnr'
BANNER_WIDTH, BANNER_HEIGHT, BANNER_PIXELS = 96, 32, 0x20     # RGB5A3 picture after the magic
BANNER_SCALE = 6                                                # 96x32 -> 576x192, nearest
WORK_PREFIX = 'i'                    # a project export's import folder, right in the Play root
_WORK_NAME = re.compile(r'i[a-z0-9_]{8}')       # WORK_PREFIX and the 8 characters mkdtemp adds
_DIR_NOT_EMPTY = 145                 # ERROR_DIR_NOT_EMPTY: a deleted file keeps its name while still open


def make_work():
    """A new, empty import folder in the Play root for a project export's staged files."""
    return Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=shelf.play_root()))


def remove_work(name, *, timeout=0.0):
    """Delete the import folder ``name`` that make_work made. On Windows, while another process
    still has a file in it open (or has it as its working folder), the delete is retried for up
    to ``timeout`` seconds. Raises OSError if the folder is still there."""
    if not (isinstance(name, str) and _WORK_NAME.fullmatch(name)):
        logger.warning('Play: %r is not an import folder; left alone', name)
        return
    folder = shelf.play_root() / name
    deadline = time.monotonic() + timeout
    delay = 0.02
    while True:
        try:
            shutil.rmtree(folder, onexc=_clear_read_only)
            return
        except OSError as e:
            if not os.path.lexists(folder):
                return
            held = file_retry.IS_WINDOWS and (file_retry.is_transient_lock(e)
                                              or getattr(e, 'winerror', None) == _DIR_NOT_EMPTY)
            remaining = deadline - time.monotonic()
            if not held or remaining <= 0:
                raise
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, 0.2)


def _clear_read_only(func, path, exc):
    """rmtree's onexc, as tempfile's own cleanup does it: a read-only file (copies keep the
    attribute) is made writable and deleted again. A link is changed itself, never what it points
    to outside the folder; where chmod can only follow links, a link is left as it is. Any other
    error stops the removal."""
    if not (isinstance(exc, PermissionError) and func in (os.unlink, os.rmdir)):
        raise exc
    follows = os.chmod not in os.supports_follow_symlinks
    if follows and os.path.islink(path):
        raise exc
    try:
        if follows:
            os.chmod(path, 0o666)
        else:
            os.chmod(path, 0o666, follow_symlinks=False)
    except OSError:
        raise exc from None
    func(path)


def _clean_add(name, value):
    """What an add still owned when it ended or Nucleus died: its reserved entry folder, and for
    a replace the folder the entry used before. shelf.discard removes either only while no
    entry uses it, so before the swap the old folder stays and after it the new one does.
    A project export also owns its import folder; one try here, and a folder still in use
    stays owned so the next start tries again."""
    if name in ('reserved', 'retired'):
        shelf.discard(value)
    elif name == 'work':
        remove_work(value)
    return None


jobs.register_kind(ADD_KIND, label='Add to shelf', cleanup=_clean_add)


def banner_picture(raw: bytes):
    """The 96x32 picture of an opening.bnr as RGBA pixels, or None for something else."""
    if len(raw) < BANNER_PIXELS + BANNER_WIDTH * BANNER_HEIGHT * 2 or raw[:3] != b'BNR':
        return None
    from shared.rendering.gx_texels import rgb5a3, tile_iter
    pixels = [(0, 0, 0, 0)] * (BANNER_WIDTH * BANNER_HEIGHT)
    for x, y, index in tile_iter(BANNER_WIDTH, BANNER_HEIGHT, 4, 4):
        value = struct.unpack_from('>H', raw, BANNER_PIXELS + index * 2)[0]
        pixels[y * BANNER_WIDTH + x] = rgb5a3(value)
    return pixels


def banner_cover(disc: Path, scratch: Path, scale=BANNER_SCALE):
    """The disc's banner as a cover PNG (scaled up `scale` times, nearest), or None when it has
    none. `scratch` is a file name the banner may be extracted to; it is removed afterwards."""
    from PIL import Image
    from shared.vanilla_extract.vanilla_refs import extract_file_from_iso
    try:
        if not extract_file_from_iso(disc, BANNER_FILE, scratch):
            return None
        pixels = banner_picture(scratch.read_bytes())
    except (OSError, ValueError, struct.error) as e:
        logger.info('Play: no banner read from %s: %s', disc.name, e)
        return None
    finally:
        try:
            scratch.unlink()
        except OSError:
            pass
    if pixels is None:
        return None
    image = Image.new('RGBA', (BANNER_WIDTH, BANNER_HEIGHT))
    image.putdata(pixels)
    if scale != 1:
        image = image.resize((BANNER_WIDTH * scale, BANNER_HEIGHT * scale), Image.NEAREST)
    import io
    out = io.BytesIO()
    image.save(out, format='PNG')
    return out.getvalue()


DISC_BANNER_GLOB = 'disc-banner-*.png'


def disc_banner():
    """The banner of the user's own Melee disc (launch.retail_iso) as a PNG in the Play folder, or
    None while Nucleus has no disc or the disc has no banner. It is the built-in Vanilla game's
    picture: the same 96x32 banner the Projects page shows for a project made from that disc, kept
    at its own size so the page can scale it by whole pixels (ShelfCard BannerArt). Made once per
    disc (the file name carries the disc's path, size and time, so choosing another disc makes it
    again) and read from the disc, never shipped."""
    from play import launch
    disc = launch.retail_iso()
    if not disc:
        return None
    disc = Path(disc)
    try:
        stat = disc.stat()
    except OSError:
        return None
    stamp = hashlib.sha1(f'{disc}|{stat.st_size}|{stat.st_mtime_ns}'.encode('utf-8')).hexdigest()[:12]
    folder = shelf.play_root()
    path = folder / DISC_BANNER_GLOB.replace('*', stamp)
    if path.is_file():
        return path
    folder.mkdir(parents=True, exist_ok=True)
    unique = secrets.token_hex(4)
    png = banner_cover(disc, folder / f'{path.name}.{unique}.bnr', scale=1)
    if png is None:
        return None
    temporary = folder / f'{path.name}.{unique}.tmp'
    try:
        temporary.write_bytes(png)
        file_retry.replace(temporary, path)
    except OSError as e:
        logger.info('Play: the disc banner was not kept: %s', e)
        try:
            temporary.unlink()
        except OSError:
            pass
        return None
    for old in folder.glob(DISC_BANNER_GLOB):
        if old != path:
            try:
                old.unlink()
            except OSError:
                pass
    return path


def _job_params(params, replace):
    return {**params, 'replace': replace} if replace is not None else params


def _label(name, replace):
    return f'Replace {name} on the shelf' if replace is not None else f'Add {name} to the shelf'
