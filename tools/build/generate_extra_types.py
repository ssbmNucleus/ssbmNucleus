"""Generate the frontend Extras metadata from the backend registry."""

import argparse
import runpy
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "app/backend/core/extra_types.py"
OUTPUT = ROOT / "app/frontend/src/shared/data/extraTypes.generated.js"

# Object iteration controls which shared extras and upload entries appear first.
CHARACTER_ORDER = ('C. Falcon',
 'Marth',
 'Roy',
 'Link',
 'Peach',
 'Young Link',
 'Pikachu',
 'Pichu',
 'Mewtwo',
 'Falco',
 'Fox',
 'Samus',
 'Luigi',
 'Mario',
 'Dr. Mario',
 'Ness',
 'Zelda',
 'Bowser',
 'Jigglypuff',
 'Ganondorf',
 'Kirby',
 'Ice Climbers')

# Card icons are frontend presentation metadata.
ICONS = {'downb': ('kirby_stone', 'ness_psi_magnet', 'zelda_transform'),
 'effect': ('common_shield',),
 'fireball': ('bowser_fire_breath',
              'breath_texture',
              'charge_flames',
              'common_fire',
              'kirby_copy_bowser',
              'kirby_copy_luigi',
              'kirby_copy_mario',
              'luigi_fireball',
              'luigi_fireball_smoke',
              'mario_fireball',
              'mario_fireball_aura',
              'upb_charge_fire'),
 'fsmash': ('pikachu_fsmash',),
 'laser': ('laser',),
 'laser_ring': ('laser_ring',),
 'neutralb': ('ice_shot',
              'kirby_copy_iceclimbers',
              'pikachu_thunder_jolt_air',
              'pikachu_thunder_jolt_ground'),
 'punch': ('falcon_kick',
           'falcon_punch',
           'kirby_copy_ganon',
           'missile',
           'raptor_boost',
           'warlock_punch',
           'wizards_foot'),
 'shadowball': ('charge_ball', 'charge_shot', 'shadow_ball', 'upsmash'),
 'shine': ('shine',),
 'sideb': ('cape_sparkles', 'doc_cape', 'gerudo_dragon', 'mario_cape', 'ness_pk_fire', 'sideb'),
 'spark': ('luigi_hitspark',),
 'spin_attack_trail': ('spin_attack_trail',),
 'sword': ('sword',),
 'thunder': ('common_electric',
             'common_flash',
             'jab_finisher_spark',
             'luigi_cyclone',
             'mario_tornado',
             'screw_attack',
             'thunder',
             'thunder_jolt_spark'),
 'upb': ('mario_coins', 'ness_pk_thunder', 'sing_notes', 'upb', 'zelda_farore')}

# Preserve existing editor presentations where they differ from patching metadata.
EDITOR_OVERRIDES = {'sword': {'offsets': {'inner': {'size': 3, 'format': 'RGB'},
                       'outer': {'size': 3, 'format': 'RGB'},
                       'alpha_blade': {'size': 1, 'format': 'BYTE'},
                       'alpha_tail': {'size': 1, 'format': 'BYTE'}}},
 'laser': {'offsets': {'wide': {},
                       'thin': {},
                       'outline': {},
                       'tip': {'format': 'RGB'},
                       'center': {'format': 'RGB'}},
           'vanilla': None},
 'sideb': {'offsets': {'primary': {'size': 4}, 'secondary': {'size': 4}, 'tertiary': {'size': 4}}},
 'upb': {'offsets': {'tip': {'vanilla': None}, 'body': {'vanilla': None}},
         'properties': [{'id': 'tip',
                         'name': 'Flame Tip',
                         'description': 'Fire effect at the tip',
                         'format': 'RGBY'},
                        {'id': 'body',
                         'name': 'Body Glow',
                         'description': 'Firefox body when charging',
                         'format': 'RGB'},
                        {'id': 'trail',
                         'name': 'Trail Fire',
                         'description': 'Trailing fire particles',
                         'format': 'RGB'},
                        {'id': 'small_trail',
                         'name': 'Small Trail Fire',
                         'description': 'Small trailing fire particles',
                         'format': 'RGB'},
                        {'id': 'dots',
                         'name': 'Travel Dots',
                         'description': 'Square dot particles',
                         'format': 'RGB'},
                        {'id': 'charge_lines',
                         'name': 'Charge Lines',
                         'description': 'Lines coming off the charge',
                         'format': 'RGB'},
                        {'id': 'flare',
                         'name': 'Motion Flare',
                         'description': 'Lens flare while flying',
                         'format': 'RGB'},
                        {'id': 'rings',
                         'name': 'Fire Rings',
                         'description': 'Circular fire rings',
                         'format': 'RGB'}]},
 'shine': {'description': 'Reflector shield colors',
           'properties': [{'id': 'hex',
                           'name': 'Hexagon',
                           'description': 'Main shield shape',
                           'format': 'RGBY'},
                          {'id': 'inner',
                           'name': 'Inner Glow',
                           'description': 'Inner glow effect',
                           'format': 'RGBY'},
                          {'id': 'outer',
                           'name': 'Outer Glow',
                           'description': 'Outer flash effect',
                           'format': 'RGBY'},
                          {'id': 'bubble',
                           'name': 'Bubble',
                           'description': 'Transparent bubble overlay',
                           'format': '42_48'},
                          {'id': 'sparkles',
                           'name': 'Sparkles',
                           'description': 'Sparkle particles around the shield',
                           'format': 'RGB'}],
           'format': None},
 'common_shield': {'textureRegion': {'offset': 1065760, 'size': 32768}},
 'kirby_copy_mario': {'description': 'Copied fireball smoke, trail, particle, and dust colors (twins '
                                     'the donor Mario mario_fireball extra, 30 of 33 copy records '
                                     'matching shipped donor layers -- the 3 misses are the 0x11Axx '
                                     "hand-ring model-region blocks a ptcl copy can't carry). NOTE the "
                                     "copy's script 0 clones the donor's script 1."}}

# The Shine editor still presents the legacy five-channel recipe.
SHINE_OFFSETS = {'hex': {'start': 115360, 'end': 115536, 'format': 'RGBY'},
 'inner': {'start': 116832, 'end': 116944, 'format': 'RGBY'},
 'outer': {'format': '98_multi',
           'ranges': [{'start': 116960, 'end': 117024},
                      {'start': 117023, 'end': 117088},
                      {'start': 117086, 'end': 117152}]},
 'bubble': {'start': 111812, 'format': '42_48', 'size': 12},
 'sparkles': {'format': 'CF-multi',
              'records': [{'marker': 293, 'color': 295, 'secondary': 302},
                          {'marker': 321, 'color': 323, 'secondary': 330}]}}
SHINE_VANILLA = {'hex': '621F',
 'inner': '63FF',
 'outer': '63FF',
 'bubble': '808080FFFFFFFFFFFFFFFFFF',
 'sparkles': 'FFFFFF'}


def camel(name):
    first, *rest = name.split("_")
    return first + "".join(word.title() for word in rest)


def apply_overrides(original, overrides):
    result = dict(original)
    for key, value in overrides.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = apply_overrides(result[key], value)
        else:
            result[key] = value
    return result


def editor_extra(extra, icons):
    row = {camel(key): value for key, value in extra.items()
           if key not in {"flash_offsets", "preserve_dat_model"}}
    for key in ("texture", "textureRegion", "imageModel"):
        if key in row:
            row[key] = {camel(field): value for field, value in row[key].items()}
    ident = row["id"]
    if ident in icons:
        row["icon"] = icons[ident]
    row = apply_overrides(row, EDITOR_OVERRIDES.get(ident, {}))
    if ident == "shine":
        row["offsets"] = SHINE_OFFSETS
        row["vanilla"] = SHINE_VANILLA
    return row


def render():
    registry = runpy.run_path(str(BACKEND))
    extras = registry["EXTRA_TYPES"]
    icons = {ident: icon for icon, ids in ICONS.items() for ident in ids}
    lines = ["// Generated by tools/build/generate_extra_types.py. Edit the Python sources.", "",
             "export const EXTRA_TYPES = {"]
    for character in dict.fromkeys((*CHARACTER_ORDER, *extras)):
        if character not in extras:
            continue
        lines.append(f"  {json.dumps(character)}: [")
        for extra in extras[character]:
            row = editor_extra(extra, icons)
            lines.append("    {")
            lines.extend(f"      {json.dumps(key)}: {json.dumps(value, separators=(',', ':'))},"
                         for key, value in row.items())
            lines.append("    },")
        lines.append("  ],")
    lines.extend(["}", "", "export const UNIT_PARTS = " + json.dumps(registry["UNIT_PARTS"], indent=2), ""])
    return "\n".join(lines)


def check():
    if not OUTPUT.is_file() or OUTPUT.read_bytes() != render().encode('utf-8'):
        raise ValueError('extraTypes.generated.js is stale or not LF. Run '
                         'python tools/build/generate_extra_types.py and commit any changes')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='fail on stale or non-LF output without writing')
    if parser.parse_args().check:
        try:
            check()
        except ValueError as exc:
            parser.error(str(exc))
    else:
        OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
