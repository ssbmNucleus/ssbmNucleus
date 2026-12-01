"""
Locate effect colors through fighter structures or the effect bank layout.
"""

import os
import logging

from shared.rendering.dat_colours import HEADER, DatError
from vault.extras.fighter_dat import article_model, fighter_root, pointer, read_fighter_dat

logger = logging.getLogger(__name__)


# =============================================================================
# DYNAMIC OFFSET DETECTION
# =============================================================================

# Cache for dynamic offsets: (file_path, mtime) -> offsets dict
_dynamic_offset_cache = {}


FIGHTER_EFFECT_NAMES = {'sword': 'Sword Trail', 'laser': 'Laser Color', 'sideb': 'Side-B Color'}
SWORD_ATTRIBUTES = {'ftDataLink': 0x64, 'ftDataClink': 0x64,
                    'ftDataMars': 0x78, 'ftDataEmblem': 0x78}


class FighterEffectError(ValueError):
    pass


def _sword_offsets(dat):
    symbols = [name for name, _ in dat.roots if name in SWORD_ATTRIBUTES]
    if len(symbols) != 1:
        raise DatError('Expected one sword fighter root.')
    symbol = symbols[0]
    field = SWORD_ATTRIBUTES[symbol] + 8  # ftafterimage: skip the two floats
    attrs = pointer(dat, fighter_root(dat, symbol) + 4, field + 9)
    start = HEADER + attrs + field
    return {
        'alpha_blade': {'start': start, 'size': 1, 'format': 'BYTE'},
        'alpha_tail': {'start': start + 1, 'size': 1, 'format': 'BYTE'},
        'inner': {'start': start + 2, 'size': 3, 'format': 'RGB'},
        'outer': {'start': start + 6, 'size': 3, 'format': 'RGB'},
    }


def _laser_offsets(dat):
    symbols = [name for name, _ in dat.roots if name in ('ftDataFox', 'ftDataFalco')]
    if len(symbols) != 1:
        raise DatError('Expected one Fox or Falco fighter root.')
    model = article_model(dat, fighter_root(dat, symbols[0]), 0)  # blaster beam
    joint = pointer(dat, model, 0x40)
    dobj = pointer(dat, joint + 0x10, 0x10)
    offsets = {}

    def matrix(pobj, relative, layer, header, length, fmt):
        display_size = dat.u16(pobj + 0x0E) * 32
        display = pointer(dat, pobj + 0x10, display_size)
        if relative + length > display_size or dat.raw(display + relative, 3) != header:
            raise DatError('Unexpected blaster beam display list.')
        start = HEADER + display + relative
        offsets[layer] = {'start': start, 'end': start + length, 'format': fmt}

    seen = set()
    for layer in ('wide', 'thin', 'outline', 'tip'):
        if dobj is None or dobj in seen:
            raise DatError('Unexpected blaster beam mesh layout.')
        seen.add(dobj)
        pobj = pointer(dat, dobj + 0x0C, 0x18)
        if pointer(dat, pobj + 4, 0x18, optional=True) is not None:
            raise DatError('Unexpected blaster beam mesh layout.')
        if layer == 'tip':
            matrix(pobj, 0, 'tip', b'\x80\x00\x08', 0x23, 'RGB')
            matrix(pobj, 0x23, 'center', b'\x98\x00\x12', 0x4B, 'RGB')
        else:
            matrix(pobj, 0, layer, b'\x98\x00\x17', 0x60, 'RGBY')
        dobj = pointer(dat, dobj + 4, 0x10, optional=True)
    if dobj is not None:
        raise DatError('Unexpected blaster beam mesh layout.')
    return offsets


def _sideb_offsets(dat):
    if any(name == 'ftDataFalco' for name, _ in dat.roots):
        from vault.extras import sideb_model
        try:
            afterimage = sideb_model.read_model(dat.data())
        except sideb_model.SideBModelError as error:
            raise DatError(str(error)) from error
        if afterimage.color_layout_signature() != sideb_model.COLOR_MODEL_SIGNATURE:
            raise DatError('This Phantasm contains a replacement model.')
        colors = HEADER + afterimage.material
    else:
        model = article_model(dat, fighter_root(dat, 'ftDataFox'), 2)
        joint = pointer(dat, model, 0x40)
        dobj = pointer(dat, joint + 0x10, 0x10)
        if pointer(dat, dobj + 4, 0x10, optional=True) is not None:
            raise DatError('Unexpected Illusion mesh layout.')
        material = pointer(dat, dobj + 8, 0x18)
        colors = HEADER + pointer(dat, material + 0x0C, 0x14)
    return {layer: {'start': colors + index * 4, 'size': 4, 'format': 'RGBA'}
            for index, layer in enumerate(('primary', 'secondary', 'tertiary'))}


def fighter_effect_offsets(dat_path, extra_type_id):
    """Resolve the entire writable layout for this DAT, with no offset fallback."""
    try:
        dat = read_fighter_dat(dat_path)
        return {'sword': _sword_offsets, 'laser': _laser_offsets,
                'sideb': _sideb_offsets}[extra_type_id](dat)
    except (DatError, OSError) as error:
        name = FIGHTER_EFFECT_NAMES[extra_type_id]
        raise FighterEffectError(f'Could not find {name} in this fighter file. '
                                 'Use a fighter file with its original effect layout.') from error


def find_upb_offsets(dat_path):
    """Dynamically find Up-B (Firefox/Firebird) color offsets in EfFxData.dat.

    Searches for unique patterns to locate:
    - tip: 98 00 20 (32 entries, unique count)
    - body: cluster of 98 00 0A (10-entry matrices)
    - rings: 07 07 07 04 markers (after tip region)
    - trail: kept hardcoded (CF format, complex, early in file)

    Args:
        dat_path: Path to EfFxData.dat

    Returns:
        Dict with detected offsets, or None if not found
    """
    try:
        with open(dat_path, 'rb') as f:
            data = f.read()
    except Exception as e:
        logger.error(f"Failed to read {dat_path} for Up-B detection: {e}")
        return None

    result = {}

    # Find tip: unique 98 00 20 pattern (32 entries)
    tip_pattern = bytes([0x98, 0x00, 0x20])
    tip_pos = data.find(tip_pattern)
    if tip_pos != -1:
        # Tip matrix is 0x80 bytes (128 bytes): 3 header + 32 * 4 entries - 3 = 128
        result['tip'] = {
            'start': tip_pos,
            'end': tip_pos + 0x80,
            'format': 'RGBY',
            'vanilla': 'FE60'
        }
        logger.debug(f"Found Up-B tip at 0x{tip_pos:X}")
    else:
        logger.warning("Could not find Up-B tip pattern (98 00 20)")
        return None

    # Find body: cluster of 98 00 0A matrices (10 entries each)
    # Look for multiple 98 00 0A patterns close together, before the tip
    body_pattern = bytes([0x98, 0x00, 0x0A])
    body_candidates = []
    pos = 0
    while pos < tip_pos:  # Body is before tip
        pos = data.find(body_pattern, pos)
        if pos == -1 or pos >= tip_pos:
            break
        body_candidates.append(pos)
        pos += 1

    # Find a cluster of 98 00 0A matrices (RGB format, close together)
    # Body region spans multiple matrices with consistent spacing
    if len(body_candidates) >= 3:
        # Calculate actual spacing between matrices
        matrix_spacing = body_candidates[1] - body_candidates[0]

        # Find the cluster where matrices have consistent spacing
        cluster_start = None
        cluster_end = None
        for i in range(len(body_candidates) - 2):
            # Check if matrices have consistent spacing (within tolerance)
            spacing1 = body_candidates[i + 1] - body_candidates[i]
            spacing2 = body_candidates[i + 2] - body_candidates[i + 1]
            if abs(spacing1 - spacing2) < 5:  # Consistent spacing
                cluster_start = body_candidates[i]
                # Find the end of the cluster
                last_in_cluster = i
                for j in range(i + 1, len(body_candidates)):
                    if j + 1 < len(body_candidates):
                        next_spacing = body_candidates[j + 1] - body_candidates[j]
                        if abs(next_spacing - matrix_spacing) > 5:
                            break
                    last_in_cluster = j

                # End is last matrix + 0x28 (40 bytes = 10 RGB entries)
                # This matches the hardcoded value which excludes trailing padding
                cluster_end = body_candidates[last_in_cluster] + 0x28
                break

        if cluster_start is not None:
            result['body'] = {
                'start': cluster_start,
                'end': cluster_end,
                'format': 'RGB',
                'vanilla': 'FFFFFF'
            }
            logger.debug(f"Found Up-B body cluster at 0x{cluster_start:X}-0x{cluster_end:X}")

    # Find rings: 07 07 07 04 markers (after tip region)
    rings_pattern = bytes([0x07, 0x07, 0x07, 0x04])
    rings_offsets = []
    pos = tip_pos  # Rings are after tip
    while True:
        pos = data.find(rings_pattern, pos)
        if pos == -1:
            break
        rings_offsets.append(pos)
        pos += 1

    if len(rings_offsets) >= 2:
        # Use first two 07 07 07 04 markers after tip
        result['rings'] = {
            'format': '070707',
            'offsets': rings_offsets[:2]
        }
        logger.debug(f"Found Up-B rings at {[hex(o) for o in rings_offsets[:2]]}")

    # Trail: keep hardcoded (CF format early in file, complex structure)
    # These offsets are stable because they're at the beginning of the file
    result['trail'] = {
        'format': 'CF',
        'offsets': [0x2EE, 0x2F4, 0x324, 0x32B, 0x52E, 0x534]
    }

    if 'tip' in result:
        logger.info(f"Found Up-B offsets: tip=0x{result['tip']['start']:X}")
        return result

    return None


def find_shine_offsets(dat_path):
    """Dynamically find Shine (Reflector) color offsets in EfFxData.dat.

    Searches for unique patterns to locate:
    - hex: 98 00 2B (43 entries, unique count)
    - inner: 98 00 1B (27 entries, unique count)
    - outer: 3 consecutive 98 00 0F (15-entry matrices)
    - bubble: 12 bytes before 3E99999A42480000 marker

    Args:
        dat_path: Path to EfFxData.dat

    Returns:
        Dict with detected offsets, or None if not found
    """
    try:
        with open(dat_path, 'rb') as f:
            data = f.read()
    except Exception as e:
        logger.error(f"Failed to read {dat_path} for Shine detection: {e}")
        return None

    result = {}

    # Find hex: unique 98 00 2B pattern (43 entries)
    hex_pattern = bytes([0x98, 0x00, 0x2B])
    hex_pos = data.find(hex_pattern)
    if hex_pos != -1:
        # 43 entries * 4 bytes each + 3 header = 175 bytes, round to 0xB0
        result['hex'] = {
            'start': hex_pos,
            'end': hex_pos + 0xB0,
            'format': 'RGBY'
        }
        logger.debug(f"Found Shine hex at 0x{hex_pos:X}")
    else:
        logger.warning("Could not find Shine hex pattern (98 00 2B)")
        return None

    # Find inner: 98 00 1B pattern (27 entries) - search AFTER hex
    # There are multiple 98 00 1B in the file, inner is the one after hex
    inner_pattern = bytes([0x98, 0x00, 0x1B])
    inner_pos = data.find(inner_pattern, hex_pos + 0xB0)  # Start after hex region
    if inner_pos != -1:
        # 27 entries * 4 bytes + 3 header = 111 bytes, round to 0x70
        result['inner'] = {
            'start': inner_pos,
            'end': inner_pos + 0x70,
            'format': 'RGBY'
        }
        logger.debug(f"Found Shine inner at 0x{inner_pos:X}")

    # Find outer: 3 consecutive 98 00 0F matrices (15 entries each)
    outer_pattern = bytes([0x98, 0x00, 0x0F])
    outer_candidates = []
    pos = hex_pos if hex_pos != -1 else 0  # Search after hex
    while True:
        pos = data.find(outer_pattern, pos)
        if pos == -1:
            break
        outer_candidates.append(pos)
        pos += 1

    # Look for 3 consecutive 98 00 0F matrices close together
    for i in range(len(outer_candidates) - 2):
        first = outer_candidates[i]
        second = outer_candidates[i + 1]
        third = outer_candidates[i + 2]
        # Each 15-entry matrix is about 0x3F bytes (63), with overlapping ends
        # Hardcoded uses 0x40, 0x41, 0x42 for the three ranges respectively
        if second - first < 0x50 and third - second < 0x50:
            result['outer'] = {
                'format': '98_multi',
                'ranges': [
                    {'start': first, 'end': first + 0x40},
                    {'start': second, 'end': second + 0x41},
                    {'start': third, 'end': third + 0x42}
                ]
            }
            logger.debug(f"Found Shine outer at 0x{first:X}, 0x{second:X}, 0x{third:X}")
            break

    # Find bubble: 12 bytes before 3E99999A42480000 marker (same as side-B)
    bubble_marker = bytes.fromhex('3E99999A42480000')
    bubble_pos = data.find(bubble_marker)
    if bubble_pos > 12:
        # The bubble colors are 12 bytes before the marker
        bubble_start = bubble_pos - 12
        result['bubble'] = {
            'start': bubble_start,
            'format': '42_48',
            'size': 12
        }
        logger.debug(f"Found Shine bubble at 0x{bubble_start:X}")

    if 'hex' in result:
        logger.info(f"Found Shine offsets: hex=0x{result['hex']['start']:X}")
        return result

    return None


def find_laser_ring_offsets(dat_path):
    """Dynamically find laser ring color offsets in EfFxData.dat.

    Searches for unique pattern 85 80 08 0f 07 07 07 07 which precedes the colors.
    Then calculates hue byte offsets relative to the color position.

    Structure at pattern:
    - 85 80 08 0f: prefix (4 bytes)
    - 07 07 07 07: marker (4 bytes)
    - RR GG BB 00: color1 (4 bytes) at prefix+8
    - RR GG BB 00: color2 (4 bytes) at prefix+12

    Hue bytes are at fixed offsets from color1:
    - hue1: color1 + 0x678
    - hue2: color1 + 0x68C
    - hue3: color1 + 0x6A0
    - hue4: color1 + 0x6B4
    - hue5: color1 + 0x6C8
    - hue6: color1 + 0x6DC

    Args:
        dat_path: Path to EfFxData.dat

    Returns:
        Dict with detected offsets, or None if not found
    """
    try:
        with open(dat_path, 'rb') as f:
            data = f.read()
    except Exception as e:
        logger.error(f"Failed to read {dat_path} for laser ring detection: {e}")
        return None

    # Search for unique prefix pattern 85 80 08 0f 07 07 07 07
    prefix = bytes([0x85, 0x80, 0x08, 0x0f, 0x07, 0x07, 0x07, 0x07])
    prefix_pos = data.find(prefix)

    if prefix_pos == -1:
        logger.warning("Could not find laser ring pattern (85 80 08 0f 07 07 07 07)")
        return None

    # Color positions relative to prefix
    color1_pos = prefix_pos + 8   # After 85 80 08 0f 07 07 07 07
    color2_pos = prefix_pos + 12  # After color1 + separator

    logger.info(f"Found laser ring: color1=0x{color1_pos:X}, color2=0x{color2_pos:X}")

    # Hue byte offsets relative to color1
    hue_offsets = [0x678, 0x68C, 0x6A0, 0x6B4, 0x6C8, 0x6DC]

    result = {
        'color1': {'start': color1_pos, 'size': 3, 'format': 'RGB'},
        'color2': {'start': color2_pos, 'size': 3, 'format': 'RGB'},
    }

    for i, offset in enumerate(hue_offsets, 1):
        result[f'hue{i}'] = {'start': color1_pos + offset, 'size': 1, 'format': 'BYTE'}

    logger.info(f"Laser ring hue1 at 0x{color1_pos + 0x678:X}")

    return result


def get_dynamic_offsets(dat_path, extra_type_id, fallback_offsets):
    """Get offsets for an extra type, using dynamic detection if applicable.

    Fighter effects require a structural match. Effect banks can fall back to
    their configured offsets when detection fails.

    Results are cached by (file_path, mtime) to avoid re-scanning.

    Args:
        dat_path: Path to the .dat file
        extra_type_id: The extra type ID (e.g., 'laser', 'sideb', 'upb', 'shine', 'laser_ring')
        fallback_offsets: Hardcoded offsets to use if detection fails

    Returns:
        Dict of offset info for each layer
    """
    if extra_type_id in FIGHTER_EFFECT_NAMES:
        try:
            return fighter_effect_offsets(dat_path, extra_type_id)
        except FighterEffectError:
            return {}
    if extra_type_id not in ('upb', 'shine', 'laser_ring'):
        return fallback_offsets

    # Check cache
    try:
        mtime = os.path.getmtime(dat_path)
        cache_key = (str(dat_path), mtime, extra_type_id)
        if cache_key in _dynamic_offset_cache:
            logger.debug(f"Using cached offsets for {extra_type_id} in {dat_path}")
            return _dynamic_offset_cache[cache_key]
    except Exception:
        pass

    # Attempt dynamic detection
    detected = None
    if extra_type_id == 'upb':
        detected = find_upb_offsets(dat_path)
    elif extra_type_id == 'shine':
        detected = find_shine_offsets(dat_path)
    elif extra_type_id == 'laser_ring':
        detected = find_laser_ring_offsets(dat_path)

    if detected:
        logger.info(f"Using dynamically detected offsets for {extra_type_id}")
        # MERGE detected over the config offsets instead of replacing them:
        # layers that only exist in the config (e.g. upb small_trail/dots/
        # charge_lines/flare) must survive detection, or
        # saved mods silently skip them (audit 2026-07: the driver patches
        # from config and verified those layers, but this path dropped them).
        merged = {**(fallback_offsets or {}), **detected}
        try:
            _dynamic_offset_cache[cache_key] = merged
        except Exception:
            pass
        return merged
    else:
        logger.info(f"Dynamic detection failed for {extra_type_id}, using hardcoded offsets")
        return fallback_offsets
