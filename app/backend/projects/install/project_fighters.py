"""
The open project's fighters on disk: a fighter's JSON found by name in
data/fighters (no MexCLI call, which can lock the files), and which vanilla
costume file a project costume row replaces.

No routes. Used by the project routes (projects/routes/project.py) and the
project costume routes (projects/routes/costumes.py).
"""

import json
from pathlib import Path

from core.constants import CHAR_PREFIXES, VANILLA_CSS_COLOR_ORDER
from core.safe_extract import member_parts
from core.state import get_current_project_path
from mexcli.project import fighter_files


def find_fighter_json_by_name(fighter_name, *, project_path=None, unique=False):
    """Find fighter JSON file by scanning data/fighters/ directory.
    Returns (path, data) tuple or (None, None) if not found.
    This avoids calling MexCLI which can cause file locking issues."""
    current_project_path = project_path or get_current_project_path()
    if current_project_path is None:
        return None, None

    fighters_dir = current_project_path.parent / "data" / "fighters"
    if not fighters_dir.exists():
        return None, None

    # Scan the project's fighter JSON files to find matching name
    match = (None, None)
    for json_file in fighter_files(current_project_path):
        try:
            with open(json_file, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
                if isinstance(data, dict) and str(data.get('name', '')).casefold() == fighter_name.casefold():
                    if not unique:
                        return json_file, data
                    if match[0] is not None:
                        raise ValueError(f'More than one fighter is named {fighter_name}. Give each fighter a unique name first.')
                    match = (json_file, data)
        except (json.JSONDecodeError, IOError):
            continue

    return match


def fighter_extra_dat(character, type_config, project_path, fighter_id=None):
    """Use the exact fighter data path the selected fighter registers with m-ex."""
    if fighter_id is None:
        _, fighter = find_fighter_json_by_name(character, project_path=project_path, unique=True)
    else:
        slots = fighter_files(project_path)
        slot = str(fighter_id)
        if not slot.isascii() or not slot.isdecimal() or len(slot) > 8 or int(slot) >= len(slots):
            raise ValueError('Choose a fighter slot from the open project and try again.')
        fighter = json.loads(slots[int(slot)].read_text(encoding='utf-8-sig'))
        if not isinstance(fighter, dict) or str(fighter.get('name')).casefold() != character.casefold():
            raise ValueError('The selected fighter slot changed. Select the fighter again and retry.')
    files = (fighter or {}).get('files') or {}
    filename = files.get('fighterDataPath')
    if not filename:
        raise FileNotFoundError(f'The project has no fighter data file registered for {character}.')
    symbol = (type_config.get('model_path') or '').split('/')[0]
    if symbol and files.get('fighterDataSymbol') != symbol:
        raise ValueError(f'This Extra needs the original {character} article layout. Choose a compatible fighter in the project.')
    files_dir = (Path(project_path).parent / 'files').resolve()
    dat_path = files_dir.joinpath(*member_parts(filename)).resolve()
    if not dat_path.is_relative_to(files_dir) or not dat_path.is_file():
        raise FileNotFoundError(f'The project is missing the fighter data file registered for {character}.')
    return dat_path


def vanilla_replacement_target(fighter, costume):
    """Use the original DAT identity, not the current/reorderable row number."""
    name = costume.get('replacesVanillaFile') or costume.get('fileName') or ''
    prefix = CHAR_PREFIXES.get(fighter)
    colors = VANILLA_CSS_COLOR_ORDER.get(fighter, [])
    stem = Path(name.rstrip('.')).stem
    if not prefix or len(stem) != 6 or stem[:4] != f'Pl{prefix}' or stem[4:] not in colors:
        return None
    return {'file': name, 'color': stem[4:], 'visibilityIndex': colors.index(stem[4:])}
