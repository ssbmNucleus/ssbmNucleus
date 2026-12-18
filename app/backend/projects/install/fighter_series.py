"""Resolve the icon and results model together for every fighter install."""

import json
import logging
import math
from pathlib import Path
import subprocess
import zipfile

from core.config import PROJECT_ROOT, get_subprocess_args
from core.state import mexcli_lock
from mexcli.commands import parse_json
from projects.install.mod_sources import project_file

logger = logging.getLogger(__name__)

SMASH_BROS = 11
# The last three vanilla rows (the Hands and Special Stages) have no model.
RETAIL_EMBLEMS = range(14)


def _complete(icon, model):
    """MexCLI will save even an empty OBJ. Require indexed triangles like m-ex exports."""
    from PIL import Image
    if not icon or not model:
        return False
    try:
        with Image.open(icon, formats=['PNG']) as image:
            image.verify()
        vertices = faces = 0
        with model.open(encoding='utf-8-sig') as stream:
            for line in stream:
                fields = line.partition('#')[0].split()
                if not fields:
                    continue
                if fields[0] == 'v':
                    if len(fields) < 4 or not all(math.isfinite(float(v)) for v in fields[1:4]):
                        return False
                    vertices += 1
                elif fields[0] == 'f':
                    indices = {int(v.split('/')[0]) for v in fields[1:]}
                    if len(fields) != 4 or len(indices) != 3 or min(indices) < 1 or max(indices) > vertices:
                        return False
                    faces += 1
        return faces > 0
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        return False


def _series(project):
    try:
        rows = json.loads((project / 'data/series.json').read_text(encoding='utf-8-sig'))
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _has_pair(project, rows, sid):
    if type(sid) is not int or not 0 <= sid < len(rows):
        return False
    row = rows[sid] or {}
    icon, model = row.get('icon'), row.get('model')
    if not icon or not model:
        return False
    assets = project / 'assets'
    return _complete(project_file(assets, f'{icon}.png'), project_file(assets, f'{model}.obj'))


def resolve_install_series(entry, char_dir, project_path, mexcli_path, zip_path=None):
    """Return (ID override or None, warnings). Never install a project-local ID without its assets."""
    project = Path(project_path).parent
    rows = _series(project)
    custom = entry.get('custom_series') or {}
    fallback = SMASH_BROS, ['The franchise icon or results model is missing or unusable. Using Smash Bros. for both.']
    if not custom.get('active'):
        sid = entry.get('series_id', 0)
        # The package is what add-fighter reads, even for old entries with stale metadata.
        if zip_path:
            with zipfile.ZipFile(zip_path) as package:
                for member in package.namelist():
                    if member.split('/')[-1].lower() == 'fighter.json':
                        sid = json.loads(package.read(member)).get('seriesID', sid)
                        break
        if (not rows and sid in RETAIL_EMBLEMS) or _has_pair(project, rows, sid):
            return None, []
        return fallback

    name = (custom.get('name') or '').strip() or f"Series {custom.get('source_id', '?')}"
    for sid, row in enumerate(rows):
        if ((row or {}).get('name') or '').strip().casefold() == name.casefold():
            return (sid, []) if _has_pair(project, rows, sid) else fallback

    icon, model = char_dir / 'series_icon.png', char_dir / 'series_emblem.obj'
    if not _complete(icon, model):
        return fallback
    with mexcli_lock:
        result = subprocess.run(
            [mexcli_path, 'add-series', str(project_path), name, str(icon), str(model)],
            capture_output=True, text=True, cwd=str(PROJECT_ROOT), **get_subprocess_args())
        out = parse_json(result.stdout)
        sid = out.get('seriesId')
        if not result.returncode and out.get('success') and _has_pair(project, _series(project), sid):
            return sid, []
    logger.warning("Could not add complete series %r: %s", name, result.stderr or result.stdout)
    return fallback
