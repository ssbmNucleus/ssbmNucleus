"""
The stock icons and CSS portraits an ISO ships for each costume slot, read from
the disc itself: which stock frame each costume uses (from main.dol for vanilla
builds, from MxDt.dat for m-ex builds), exporting the icons and portraits with
HSDRawViewer / MexCLI, and mapping costume stems to the extracted PNGs.
"""

from __future__ import annotations

import json
import logging
import os
import struct
import subprocess
from bisect import bisect_right
from pathlib import Path
from typing import Optional
from core.config import RESOURCES_DIR, VANILLA_ASSETS_DIR, get_subprocess_args
from generate_csp import HSDRAW_EXE
from shared.rendering.datprobe import DatFile, decode_image
from shared.rendering.fobj import decode_fobj
from vault.importing.iso_costume_files import CHAR_CODE_TO_NAME, _character_from_filename, _split_costume_stem

logger = logging.getLogger(__name__)


_INTERNAL_TO_EXTERNAL = [
    0x08, 0x02, 0x00, 0x01, 0x04, 0x05, 0x06,
    0x13, 0x0B, 0x0C, 0x0E, 0x20, 0x0D, 0x10,
    0x11, 0x0F, 0x0A, 0x07, 0x09, 0x12, 0x15,
    0x16, 0x14, 0x18, 0x03, 0x19, 0x17, 0x1A,
    0x1E, 0x1B, 0x1C, 0x1D, 0x1F,
]


def _stock_lookup_key(costume_code: str) -> str:
    """Normalize a costume filename/code for stock lookup."""
    return os.path.splitext(os.path.basename(costume_code or ''))[0].lower()


def _slot_asset(asset_map: dict[str, str], path: str, costume_code: str) -> Optional[str]:
    """The ISO's stock icon / CSS portrait for the slot a costume file occupies.

    Keyed by the file's own stem first: an ADDED costume (PlSkNrMod.dat) has
    its own m-ex stock, and its content-derived code (PlSkNr) names the
    vanilla slot beside it, whose art is not this costume's. Only a plain
    slot file falls back to the content code.
    """
    stem = os.path.splitext(os.path.basename(path))[0]
    found = asset_map.get(stem.lower())
    parts = _split_costume_stem(stem)
    if found or (parts and parts[2]):
        return found
    return asset_map.get(_stock_lookup_key(costume_code))


def _to_external_id(internal_id: int, character_count: int = 0x21) -> int:
    """Port of mexLib.MexFighterIDConverter.ToExternalID for vanilla ids."""
    base_character_count = 0x21
    internal_special_count = 6
    external_special_count = 7
    added_chars = character_count - base_character_count
    is_special = internal_id >= character_count - internal_special_count

    if internal_id >= character_count - internal_special_count - added_chars and not is_special:
        return (base_character_count - external_special_count) + (
            internal_id - (base_character_count - internal_special_count)
        )

    external_id = internal_id + (-added_chars if is_special else 0)
    if external_id < len(_INTERNAL_TO_EXTERNAL):
        external_id = _INTERNAL_TO_EXTERNAL[external_id]
    if is_special:
        external_id += added_chars
    if internal_id == 11:  # Popo special case in mexLib; stock extractor skips Nana.
        external_id = character_count - 1
    return external_id


def _vanilla_stock_frame(internal_id: int, costume_index: int) -> Optional[int]:
    """Frame used by vanilla IfAll Stc_scemdls for a costume stock icon."""
    if internal_id > 26 or internal_id == 11:
        return None
    external_id = _to_external_id(internal_id, 0x21)
    if internal_id == 7:
        external_id = 25
    elif external_id == 26:
        pass
    elif external_id >= 19:
        external_id -= 1
    return external_id + costume_index * 30


class _DolReader:
    """Minimal big-endian DOL address reader for Melee's costume tables."""

    def __init__(self, source: Path | bytes):
        self.data = source if isinstance(source, bytes) else source.read_bytes()
        self.section_offsets = [self._u32_at(i * 4) for i in range(18)]
        self.section_addresses = [self._u32_at(0x48 + i * 4) for i in range(18)]
        self.section_lengths = [self._u32_at(0x90 + i * 4) for i in range(18)]

    def _u32_at(self, offset: int) -> int:
        if offset < 0 or offset + 4 > len(self.data):
            return 0
        return int.from_bytes(self.data[offset:offset + 4], 'big')

    def _to_file_offset(self, address: int) -> Optional[int]:
        if address & 0x80000000:
            for section_offset, section_address, section_length in zip(
                self.section_offsets, self.section_addresses, self.section_lengths
            ):
                if not section_address:
                    continue
                if section_address <= address < section_address + section_length:
                    return section_offset + (address - section_address)
            return None
        return address if 0 <= address < len(self.data) else None

    def read_u8(self, address: int) -> Optional[int]:
        offset = self._to_file_offset(address)
        if offset is None or offset >= len(self.data):
            return None
        return self.data[offset]

    def read_u32(self, address: int) -> Optional[int]:
        offset = self._to_file_offset(address)
        if offset is None or offset + 4 > len(self.data):
            return None
        return self._u32_at(offset)

    def read_string(self, address: int) -> str:
        offset = self._to_file_offset(address)
        if offset is None:
            return ''
        end = offset
        while end < len(self.data) and self.data[end] != 0:
            end += 1
        try:
            return self.data[offset:end].decode('ascii', errors='ignore')
        except Exception:
            return ''

    def read_string_pointer(self, address: int) -> str:
        pointer = self.read_u32(address)
        if not pointer:
            return ''
        return self.read_string(pointer)


def _dol_costumes(dol_path: Path):
    """Yield the actual file used by each retail fighter and costume index."""
    reader = _DolReader(dol_path)
    for internal_id in range(0x21):
        costume_count = reader.read_u8(0x803C0EC0 + 0x4 + internal_id * 8)
        costume_pointer = reader.read_u32(0x803C2360 + internal_id * 4)
        if not costume_count or not costume_pointer:
            continue

        for costume_index in range(costume_count):
            file_name = reader.read_string_pointer(costume_pointer + costume_index * 0x0C)
            if file_name:
                yield internal_id, costume_index, file_name


def _read_dol_costume_stock_frames(dol_path: Path) -> dict[str, int]:
    """Map costume stem -> vanilla stock animation frame using main.dol order."""
    return {_stock_lookup_key(name): frame
            for fighter, slot, name in _dol_costumes(dol_path)
            if (frame := _vanilla_stock_frame(fighter, slot)) is not None}


def retail_team_costumes(dol: bytes) -> dict[str, tuple[int, int, int]]:
    """Read the NTSC 1.02 team costumes as red, blue, green by fighter file prefix."""
    reader = _DolReader(dol)
    teams = {}
    for internal_id, external_id in enumerate(_INTERNAL_TO_EXTERNAL[:27]):
        if internal_id == 11:  # Nana uses Popo's team choice.
            external_id = _INTERNAL_TO_EXTERNAL[10]
        color_table = 0x803D51A0 + external_id * 4
        indices = tuple(reader.read_u8(color_table + i) for i in (1, 2, 3))
        costume = reader.read_u32(0x803C2360 + internal_id * 4)
        name = reader.read_string_pointer(costume) if costume else ''
        if name.startswith('Pl') and None not in indices:
            teams[name[2:4]] = indices
    return teams


def _find_disc_file(root: Path, preferred_names: tuple[str, ...]) -> Optional[Path]:
    """Find a file under an extracted ISO, preferring names in order."""
    matches: dict[str, Path] = {}
    wanted = {n.lower() for n in preferred_names}
    for path in root.rglob('*'):
        if path.is_file() and path.name.lower() in wanted:
            matches.setdefault(path.name.lower(), path)
    for name in preferred_names:
        match = matches.get(name.lower())
        if match:
            return match
    return None


def _run_stock_icon_export(ifall_path: Path, out_dir: Path) -> Optional[dict]:
    if not os.path.exists(HSDRAW_EXE):
        logger.warning(f"[iso-scan][stock] HSDRawViewer not found: {HSDRAW_EXE}")
        return None
    out_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [HSDRAW_EXE, '--stock-icons', 'export', str(ifall_path), str(out_dir)],
        capture_output=True, text=True, **get_subprocess_args(),
    )
    if result.returncode != 0:
        logger.warning(
            f"[iso-scan][stock] export failed for {ifall_path}: "
            f"{(result.stderr or result.stdout)[-500:]}"
        )
        return None
    manifest_path = out_dir / 'manifest.json'
    if not manifest_path.exists():
        logger.warning(f"[iso-scan][stock] no manifest written for {ifall_path}")
        return None
    try:
        return json.loads(manifest_path.read_text(encoding='utf-8'))
    except Exception as e:
        logger.warning(f"[iso-scan][stock] bad manifest for {ifall_path}: {e}")
        return None


def _run_mex_css_info(mxdt_path: Path, out_path: Path) -> Optional[dict]:
    """Dump an m-ex MxDt.dat's fighter + costume tables to JSON."""
    if not os.path.exists(HSDRAW_EXE):
        logger.warning(f"[iso-scan][stock] HSDRawViewer not found: {HSDRAW_EXE}")
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [HSDRAW_EXE, '--mex-css-info', 'export', str(mxdt_path), str(out_path)],
        capture_output=True, text=True, **get_subprocess_args(),
    )
    if result.returncode != 0 or not out_path.exists():
        logger.warning(
            f"[iso-scan][stock] MxDt read failed for {mxdt_path}: "
            f"{(result.stderr or result.stdout)[-500:]}"
        )
        return None
    try:
        return json.loads(out_path.read_text(encoding='utf-8'))
    except Exception as e:
        logger.warning(f"[iso-scan][stock] bad MxDt dump for {mxdt_path}: {e}")
        return None


def mex_costume_stock_frames(css_info: dict, reserved: int, stride: int) -> dict[str, int]:
    """Map costume stem -> m-ex stock frame.

    m-ex swaps the vanilla Stc_scemdls table for its own Stc_icns one, keyed
    `reserved + costumeId * stride + internalId` (mexLib MxDtImporter). The
    costume order costumeId indexes lives in MxDt, not main.dol -- which is why
    a modded disc's added costumes have no DOL frame to look up at all.
    """
    mapping: dict[str, int] = {}
    for fighter in css_info.get('fighter_costumes') or []:
        try:
            internal_id = int(fighter.get('internal_id'))
        except (TypeError, ValueError):
            continue
        for costume in fighter.get('costumes') or []:
            key = _stock_lookup_key(costume.get('file_name'))
            try:
                costume_id = int(costume.get('costume_id'))
            except (TypeError, ValueError):
                continue
            if key:
                mapping[key] = reserved + costume_id * stride + internal_id
    return mapping


def _costume_frames_for_manifest(iso_dir: Path, manifest: dict, out_dir: Path) -> dict[str, int]:
    """Costume stem -> stock frame, read from whichever table this ISO uses."""
    fmt = manifest.get('format')

    if fmt == 'vanilla':
        dol_path = _find_disc_file(iso_dir, ('main.dol',))
        if not dol_path:
            logger.info(f"[iso-scan][stock] {iso_dir.name}: missing main.dol")
            return {}
        try:
            return _read_dol_costume_stock_frames(dol_path)
        except Exception as e:
            logger.warning(f"[iso-scan][stock] {iso_dir.name}: DOL parse failed: {e}")
            return {}

    if fmt == 'mex':
        mxdt_path = _find_disc_file(iso_dir, ('MxDt.dat',))
        if not mxdt_path:
            logger.info(f"[iso-scan][stock] {iso_dir.name}: m-ex stocks but no MxDt.dat")
            return {}
        try:
            reserved = int(manifest['reserved'])
            stride = int(manifest['stride'])
        except (KeyError, TypeError, ValueError):
            logger.info(
                f"[iso-scan][stock] {iso_dir.name}: m-ex stock table without reserved/stride"
            )
            return {}
        css_info = _run_mex_css_info(mxdt_path, out_dir / 'mex_css_info.json')
        if not css_info:
            return {}
        return mex_costume_stock_frames(css_info, reserved, stride)

    logger.info(f"[iso-scan][stock] {iso_dir.name}: unknown stock table format {fmt!r}")
    return {}


def _build_stock_map_for_iso(iso_dir: Path, out_dir: Path) -> dict[str, str]:
    """Extract actual ISO stock icons and map costume stem -> PNG path."""
    ifall_path = _find_disc_file(iso_dir, ('IfAll.usd', 'IfAll.dat'))
    if not ifall_path:
        logger.info(f"[iso-scan][stock] {iso_dir.name}: missing IfAll, stock extraction skipped")
        return {}

    manifest = _run_stock_icon_export(ifall_path, out_dir)
    if not manifest:
        return {}

    costume_frames = _costume_frames_for_manifest(iso_dir, manifest, out_dir)
    if not costume_frames:
        logger.info(f"[iso-scan][stock] {iso_dir.name}: no costume frames found")
        return {}

    frame_to_png: dict[int, str] = {}
    for entry in manifest.get('entries', []):
        try:
            frame = int(entry.get('frame'))
            width = int(entry.get('width', 0))
            height = int(entry.get('height', 0))
        except (TypeError, ValueError):
            continue
        # Costume stock icons are 24x24; skip timer digits and cursor fragments
        # that live in the same Stc_scemdls animation bank.
        if width != 24 or height != 24:
            continue
        filename = entry.get('filename')
        if not filename:
            continue
        png_path = out_dir / filename
        if png_path.exists():
            frame_to_png[frame] = str(png_path)

    stock_map = {
        key: frame_to_png[frame]
        for key, frame in costume_frames.items()
        if frame in frame_to_png
    }
    logger.info(
        f"[iso-scan][stock] {iso_dir.name}: mapped {len(stock_map)} stocks "
        f"from {manifest.get('format')} IfAll ({len(costume_frames)} costumes)"
    )
    return stock_map


def _build_stock_maps(extract_root: Path, stocks_root: Path) -> dict[str, dict[str, str]]:
    maps: dict[str, dict[str, str]] = {}
    for iso_dir in extract_root.iterdir():
        if not iso_dir.is_dir():
            continue
        stock_map = _build_stock_map_for_iso(iso_dir, stocks_root / iso_dir.name)
        if stock_map:
            maps[iso_dir.name] = stock_map
    return maps


def _retail_csp_frames(dol_path: Path):
    for fighter, slot, name in _dol_costumes(dol_path):
        if fighter >= 27 or fighter in (7, 11):  # Sheik and Nana have no separate CSS art
            continue
        external_id = _to_external_id(fighter)
        # Retail's animation packs the external slots without Sheik, with
        # a stride of 30 frames between successive costume indices.
        yield name, slot * 30 + external_id - (external_id > 19)


def _mex_csp_slots(info: dict, stride: int):
    """(internal id, costume id, file name, frame) for each m-ex costume slot."""
    # m-ex keys a portrait at costume id * stride + the fighter's external id,
    # as mexLib's MxDtImporter reads it back. The CSS icons' csp_lookup_index
    # is not a column: m-ex exports leave it at 0, and reading it as one gave
    # every fighter C. Falcon's portraits.
    count = info.get('fighter_count', 0)
    if count < 0x21:
        return
    for fighter in info.get('fighter_costumes', []):
        internal_id = fighter['internal_id']
        column = _to_external_id(internal_id, count)
        if 0 <= column < stride:
            for costume in fighter['costumes']:
                costume_id = costume['costume_id']
                yield internal_id, costume_id, costume['file_name'], costume_id * stride + column


def _mex_csp_frames(info: dict, stride: int):
    for _, _, name, frame in _mex_csp_slots(info, stride):
        yield name, frame


_POPO, _NANA = 10, 11


def _borrowed_csp_frames(slots, texture_keys: dict[int, int]) -> set[int]:
    """m-ex slot frames that show another fighter's portrait.

    m-ex keys a costume with no portrait of its own at texture 0, which is
    Mario's first portrait. So a texture belongs to the first fighter, in
    internal id order, whose slot uses it. Nana shares Popo's CSS slot, so
    the climbers count as one fighter.
    """
    def fighter(internal_id):
        return _POPO if internal_id == _NANA else internal_id

    owners: dict[int, int] = {}
    for internal_id, _, _, frame in sorted(slots, key=lambda slot: slot[:2]):
        if frame in texture_keys:
            owners.setdefault(texture_keys[frame], fighter(internal_id))
    return {frame for internal_id, _, _, frame in slots
            if frame in texture_keys and owners[texture_keys[frame]] != fighter(internal_id)}


def _css_texanim(dat: DatFile, mex: bool) -> tuple[Optional[int], int]:
    roots = dict(dat.roots)
    if mex:
        root = roots.get('mexSelectChr')
        if root is None:
            return None, 0
        material = dat.ptr(root + 0x0C)
        stride = dat.u32(root + 0x10)
    else:
        root = roots.get('MnSelectChrDataTable')
        if root is None:
            return None, 0
        tree = dat._iter_tree(dat.ptr(root + 0x98), 0, 4)
        material = dat.ptr(tree[6] + 8) if len(tree) > 6 else None
        stride = 30
    return (dat.ptr(material + 8) if material is not None else None), stride


def _csp_texture_keys(dat: DatFile, texanim: int) -> dict[int, dict]:
    animation = dat.ptr(texanim + 8)
    track = dat.ptr(animation + 8) if animation is not None else None
    tracks: dict[int, dict] = {}
    seen = set()
    while track is not None and track not in seen:
        seen.add(track)
        track_type, keys = decode_fobj(dat, track)
        if track_type in (1, 10):  # image index / palette index
            start_frame = struct.unpack_from('>f', dat.raw, 0x20 + track + 8)[0]
            tracks[track_type] = {
                key['frame'] - start_frame: int(key['value']) for key in keys
            }
        track = dat.ptr(track)
    return tracks


def _decode_csp(dat: DatFile, texanim: int, image_index: int, palette_index: int):
    from PIL import Image

    image_table = dat.ptr(texanim + 0x0C)
    if image_table is None or not 0 <= image_index < dat.u16(texanim + 0x14):
        return None
    image_offset = dat.ptr(image_table + image_index * 4)
    if image_offset is None:
        return None
    width, height = dat.u16(image_offset + 4), dat.u16(image_offset + 6)
    # Tiny textures include the encoded markers in Nucleus HD texture exports.
    if not (24 <= width <= 2048 and 24 <= height <= 2048):
        return None
    palette = None
    palette_table = dat.ptr(texanim + 0x10)
    if palette_table is not None and 0 <= palette_index < dat.u16(texanim + 0x16):
        palette_offset = dat.ptr(palette_table + palette_index * 4)
        if palette_offset is not None:
            palette = dat.tlut_at(palette_offset)
    image = Image.new('RGBA', (width, height))
    image.putdata([pixel for row in decode_image(dat.image_at(image_offset), palette) for pixel in row])
    return image


# Retail internal fighter ids 0-26 and their costume file codes. m-ex keeps
# these ids and puts added fighters after Roy, before the six specials.
_INTERNAL_CODES = ('Mr', 'Fx', 'Ca', 'Dk', 'Kb', 'Kp', 'Lk', 'Sk', 'Ns', 'Pe', 'Pp', 'Nn', 'Pk', 'Ss',
                   'Ys', 'Pr', 'Mt', 'Lg', 'Ms', 'Zd', 'Cl', 'Dr', 'Fc', 'Pc', 'Gw', 'Gn', 'Fe')


def _vanilla_csps(character: str) -> dict[str, Path]:
    """Costume stem (lower case) -> that costume's vanilla portrait.

    The data root's copy comes first, then the art bundled with the app. The
    disc has no Sheik portraits, so the app ships them, and a data root can
    lack them: first-run setup copies them only in the installed app.
    """
    found: dict[str, Path] = {}
    for root in (VANILLA_ASSETS_DIR, RESOURCES_DIR / 'utility' / 'assets' / 'vanilla'):
        for csp in sorted((root / character).glob('Pl*/csp.png')):
            found.setdefault(csp.parent.name.lower(), csp)
    return found


def _csp_is_vanilla(image, name: str, fighter: Optional[int] = None) -> bool:
    """Ignore unchanged slot art so a replaced costume is rendered from its DAT.

    `fighter` is an m-ex slot's internal fighter id. The app's Replace renames
    the file in an m-ex slot (PlMsNrMod_002.dat for Marth's Red), so that art
    counts as vanilla when it matches any vanilla portrait of the slot's own
    fighter. An older-style disc keeps each file in its slot: its art is
    compared with the portrait of the file's own name.
    """
    if fighter is not None:
        code = _INTERNAL_CODES[fighter] if 0 <= fighter < len(_INTERNAL_CODES) else None
        character = CHAR_CODE_TO_NAME.get(code)
        refs = list(_vanilla_csps(character).values()) if character else []
    else:
        character = _character_from_filename(name)
        refs = [_vanilla_csps(character).get(Path(name).stem.lower())] if character else []
    return any(ref is not None and _csp_matches(image, ref, mex=fighter is not None) for ref in refs)


def _csp_matches(image, ref: Path, mex: bool = False) -> bool:
    from PIL import Image, ImageChops

    try:
        with Image.open(ref) as opened:
            vanilla = opened.convert('RGBA')
    except OSError:
        return False
    if image.size != vanilla.size:
        return _resized_csp_matches(image, vanilla)
    # Decoders can round the same GX texel to slightly different
    # channels. Premultiply before comparing transparent pixels.
    difference = ImageChops.difference(image.convert('RGBa'), vanilla.convert('RGBa'))
    if all(high <= 8 for _, high in difference.getextrema()):
        return True
    # Full-size m-ex art is not always the vanilla pixels: the app's Install
    # and Replace store a slightly changed copy (Marth Red: 0.07% of the
    # pixels off by more than 8), and m-ex's own Sheik portraits are not the
    # app's bundled ones (20-30% off, by at most 56). Both match after the
    # shrunk-portrait blur. Older-style discs keep the exact rule.
    return mex and _resized_csp_matches(image, vanilla)


# An m-ex export shrinks every portrait to fit the CSS in memory (0.90x at 136
# costumes). Scaled back up, an untouched portrait differs from the vanilla one
# only along its edges, while a recolor moves whole regions. On a real 0.90x
# m-ex export, every untouched portrait scored 0% here. Shrinking the five
# vanilla Sheik portraits 0.6x to 0.95x with five filters, with and without
# 256-colour requantising, gave at most 0.9%, apart from a nearest-neighbour
# shrink to 0.95x (1.4%). Another vanilla colour gave 43% or more; a 20 degree
# hue turn, or recolouring 5% of the portrait, gave 5.6% or more. Counted:
# visible pixels that differ by more than 24 in a channel after a 1.5 px blur.
# Full-size m-ex art that fails the exact check is judged the same way: the
# app's stored Marth Red scored 0.01% or less, m-ex's Sheik art 0%.
_RESIZED_CSP_BLUR = 1.5
_RESIZED_CSP_CHANNEL = 24
_RESIZED_CSP_SHARE = 0.01


def _resized_csp_matches(image, vanilla) -> bool:
    """A portrait counts as vanilla when it matches the vanilla one after
    resizing to its size (a no-op for full-size m-ex art) and blurring."""
    from PIL import Image, ImageChops, ImageFilter

    scaled = image.convert('RGBA').resize(vanilla.size, Image.BILINEAR)
    blur = ImageFilter.GaussianBlur(_RESIZED_CSP_BLUR)
    channels = ImageChops.difference(
        scaled.convert('RGBa').filter(blur), vanilla.convert('RGBa').filter(blur)).split()
    worst = channels[0]
    for channel in channels[1:]:
        worst = ImageChops.lighter(worst, channel)
    changed = sum(worst.histogram()[_RESIZED_CSP_CHANNEL + 1:])
    visible = sum(ImageChops.lighter(scaled.getchannel('A'), vanilla.getchannel('A')).histogram()[1:])
    return visible > 0 and changed <= visible * _RESIZED_CSP_SHARE


def _build_csp_map_for_iso(iso_dir: Path, out_dir: Path, wanted: set[str]) -> dict[str, str]:
    """Associate portraits with exact disc filenames through the game's slot tables."""
    mxdt_path = _find_disc_file(iso_dir, ('MxDt.dat',))
    if mxdt_path:
        css_path = _find_disc_file(iso_dir, ('mexSelectChr.dat', 'MnSlChr.usd', 'MnSlChr.dat'))
    else:
        css_path = _find_disc_file(iso_dir, ('MnSlChr.usd', 'MnSlChr.dat'))
    if not css_path:
        return {}

    try:
        dat = DatFile(css_path)
        texanim, stride = _css_texanim(dat, mex=bool(mxdt_path))
        if texanim is None or stride <= 0:
            return {}
        mex_slots = []
        if mxdt_path:
            info = _run_mex_css_info(mxdt_path, out_dir / 'mex_css_info.json')
            mex_slots = list(_mex_csp_slots(info or {}, stride))
            slots = [(name, frame) for _, _, name, frame in mex_slots]
        else:
            dol_path = _find_disc_file(iso_dir, ('main.dol',))
            if not dol_path:
                return {}
            slots = _retail_csp_frames(dol_path)

        # An archive referenced by different slots can have conflicting art.
        # A filename alone cannot attribute either of those portraits.
        frames_by_name: dict[str, set[int]] = {}
        for name, frame in slots:
            key = name.lower()
            if key.endswith('.'):
                # Red Falcon's 'PlCaRe.' takes the region extension: the US game loads the .usd.
                key += 'usd'
            if key in wanted:
                frames_by_name.setdefault(key, set()).add(frame)

        tracks = _csp_texture_keys(dat, texanim)
        texture_keys = tracks.get(1, {})
        palette_keys = tracks.get(10, {})
        palette_frames = sorted(palette_keys)
        # A costume showing another fighter's portrait has none of its own.
        borrowed = _borrowed_csp_frames(mex_slots, texture_keys)
        fighter_at = {frame: internal_id for internal_id, _, _, frame in mex_slots}
        decoded = {}
        csp_map = {}
        out_dir.mkdir(parents=True, exist_ok=True)
        for name, frames in frames_by_name.items():
            if len(frames) != 1 or (frame := next(iter(frames))) not in texture_keys or frame in borrowed:
                continue
            image_index = texture_keys[frame]
            palette_frame = bisect_right(palette_frames, frame) - 1
            palette_index = palette_keys[palette_frames[palette_frame]] if palette_frame >= 0 else image_index
            pair = image_index, palette_index
            if pair not in decoded:
                try:
                    decoded[pair] = _decode_csp(dat, texanim, *pair)
                except (IndexError, TypeError, ValueError, struct.error) as exc:
                    logger.info('[iso-scan][csp-map] Unreadable texture in %s: %s', css_path, exc)
                    decoded[pair] = None
            image = decoded[pair]
            if image is not None and not _csp_is_vanilla(image, name, fighter_at.get(frame)):
                png = out_dir / f'{image_index}_{palette_index}.png'
                if not png.exists():
                    image.save(png)
                csp_map[name] = str(png)
        return csp_map
    except Exception as exc:
        logger.warning('[iso-scan][csp-map] %s: %s', iso_dir.name, exc)
        return {}
