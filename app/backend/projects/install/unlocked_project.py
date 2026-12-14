"""Inventory the installed assets and unsupported changes in an m-ex project."""

from collections import defaultdict
from dataclasses import dataclass, field
import filecmp
from hashlib import file_digest
from io import BytesIO
import json
from pathlib import Path
import re
import zipfile

from PIL import Image, ImageOps

from core import config, gates
from core.constants import CHAR_PREFIXES, vanilla_costume_specs
from core.extra_types import EXTRA_TYPES
from core.gecko import parse_ini
from core.metadata import load_metadata
from core.stages import ALL_STAGES, STAGES_BY_CODE, root_filenames
from mexcli.project import fighter_files
from projects.install import melee_unlocked, mod_sources
from projects.install.das import (
    STAGE_SCREENSHOT_EXTENSIONS, extract_button_indicator, find_stage_screenshot, installed_variant_id,
    stadium_transformation_members, strip_button_indicator,
)
from projects.install.das_loaders import PATCHED_LOADERS, loader_name
from projects.install.project_fighters import vanilla_replacement_target
from shared.mod_files import dat_roots
from shared.vanilla_extract.vanilla_refs import iso_system_files, list_files_in_iso
from vault.importing.custom_character_scan import _is_vanilla_fighter
from vault.importing.sound_banks import INSTALL_RECORD as INSTALLED_SOUNDS_FILE
from vault.importing.stage_previews import stage_member_in_archive
from vault.menus.installed import INSTALLED_MENUS_FILE

CLIMBERS = {'Ice Climbers', 'Nana'}
ARCHIVE_ERRORS = (OSError, ValueError, RuntimeError, zipfile.BadZipFile)
MUSIC_REASON = "Project music can't be added to an Unlocked game yet."
CODE_REASON = "Code patches can't be added to an Unlocked game yet."
MENU_REASON = "Project menu and HUD edits can't be added to an Unlocked game yet."
SOUND_REASON = "Whole-fighter sound edits can't be added to an Unlocked game yet."
# m-ex rebuilds these archives on Save. Their bytes can't establish whether a
# player changed the menus. Use the project's installed-menu records for them.
GENERATED_MENUS = {'gmrst', 'ifall', 'mexselectchr', 'mnslchr', 'mnslmap'}
UNKNOWN_COSTUME_SLOT = 'The original retail color cannot be identified for a shared costume file.'


@dataclass
class Mod:
    name: str
    archive: Path
    kind: str
    code: str = ''
    group: str = ''
    slot: str = ''
    companions: dict = field(default_factory=dict)
    voice: Path | None = None
    partner: 'Mod | None' = None
    preferred: bool = False
    forms: dict = field(default_factory=dict)
    preview: bytes | None = None
    replacement: str = ''


def omission(name, reason):
    return {'name': name, 'reason': reason}


def read_json(path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding='utf-8-sig'))


class Disc:
    """Compare only the project resources being inventoried to the clean ISO."""
    def __init__(self, iso, project):
        self.project = project.parent
        self.files = {'files/' + entry['name'].casefold(): (entry['offset'], entry['size'])
                      for entry in list_files_in_iso(iso, relative_paths=True)}
        self.stream = iso.open('rb')
        self.files.update({f'sys/{name}': region for name, region in iso_system_files(self.stream).items()})
        self.checked = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stream.close()

    def unchanged(self, path, name=None):
        key = ('files/' + name if name else path.relative_to(self.project).as_posix()).casefold()
        if (path, key) not in self.checked:
            self.checked[path, key] = self._unchanged(path, key)
        return self.checked[path, key]

    def _unchanged(self, path, key):
        original = self.files.get(key)
        if original is None or original[1] != path.stat().st_size:
            return False
        self.stream.seek(original[0])
        with path.open('rb') as file:
            while chunk := file.read(1024 * 1024):
                if chunk != self.stream.read(len(chunk)):
                    return False
        return True


class Inventory:
    """An independent file census, with explicit dispositions for project changes."""
    def __init__(self, project, disc):
        self.root = project.parent
        self.fighter_records = [self.key(path) for path in fighter_files(project)]
        self.entries = {}
        self.accounted = set()
        self.reported_fields = defaultdict(set)
        self.carried_costumes = defaultdict(set)
        self.retail_costumes = {}
        self.removed_costumes = {}
        self.skipped_effects = set()
        self.metadata = self._metadata(project)
        for folder in ('files', 'sys', 'assets'):
            for path in sorted((self.root / folder).rglob('*')):
                if path.is_file() and not disc.unchanged(path):
                    self.entries[self.key(path)] = path.relative_to(self.root).as_posix()

    def key(self, path):
        return path.relative_to(self.root).as_posix()

    def claim(self, *paths):
        for path in paths:
            if path is not None and path.is_relative_to(self.root):
                self.accounted.add(self.key(path))

    @staticmethod
    def _metadata(project):
        root = project.parent
        records = {}
        for path in (root / 'data').rglob('*'):
            if not path.is_file():
                continue
            data = path.read_bytes()
            if path.suffix.lower() == '.json':
                try:
                    data = json.loads(data.decode('utf-8-sig'))
                except ValueError:
                    pass  # Compare unfamiliar or malformed records by their bytes.
            records[path.relative_to(root).as_posix()] = data
        settings = read_json(project, {})
        build = settings.get('build')
        if isinstance(build, dict):
            build.pop('name', None)
            if not build:
                settings.pop('build')
        records['project.mexproj'] = settings
        return records

    def claim_metadata_field(self, path, *field):
        self.reported_fields[path].add(field)

    def _unreported_metadata(self, record, path):
        for *parents, key in self.reported_fields.get(path, ()):
            section = record
            for parent in parents:
                section = section.get(parent) if isinstance(section, dict) else None
            if isinstance(section, dict):
                section.pop(key, None)
        return json.dumps(record, sort_keys=True) if not isinstance(record, bytes) else record

    def _report_teams(self, vanilla, baseline, left_out):
        clean_fighters = {}
        for path in fighter_files(vanilla):
            row = baseline.get(path.relative_to(vanilla.parent).as_posix())
            if isinstance(row, dict) and _retail_fighter(row):
                clean_fighters[row.get('name')] = row
        for path in self.fighter_records:
            row = self.metadata.get(path)
            if path in self.accounted or not isinstance(row, dict) or not _retail_fighter(row):
                continue
            name = row.get('name')
            clean = clean_fighters.get(name)
            if clean is None:
                continue
            for color in ('red', 'blue', 'green'):
                field = f'{color}CostumeIndex'
                if row.get(field) != clean.get(field):
                    self.report(f'{path}#{color}', f'{name} — {color} team costume',
                                "Retail fighters use Unlocked's team colors.", left_out)
                self.claim_metadata_field(path, field)

    def _without_carried_costumes(self, path, clean):
        current = self.metadata[path]
        # Compare the retail rows in their current order. For an exported slot
        # replacement, restore the clean row. Omit exported additions.
        clean_rows = defaultdict(list)
        for row in clean.get('costumes', []):
            filename = mod_sources.costume_path(row)
            if filename:
                clean_rows[filename.casefold()].append(row)
        costumes = []
        for index, row in enumerate(current.get('costumes', [])):
            if index in self.carried_costumes[path]:
                original = row.get('replacesVanillaFile') or mod_sources.costume_path(row)
                matches = clean_rows.get(original.casefold())
                if not matches:
                    continue
                if len(matches) == 1:
                    row = matches[0]
                elif row not in matches:
                    # Several retail slots can share one model file.
                    visibility = (row.get('file') or {}).get('visibilityIndex')
                    same_slot = [candidate for candidate in matches
                                 if (candidate.get('file') or {}).get('visibilityIndex') == visibility]
                    if len(same_slot) == 1:
                        row = same_slot[0]
            costumes.append(row)
        if costumes or 'costumes' in clean:
            return {**current, 'costumes': costumes}
        return {key: value for key, value in current.items() if key != 'costumes'}

    def _record_removed_costumes(self, clean_fighters, left_out):
        for path, name in self.retail_costumes.items():
            clean = clean_fighters.get(CHAR_PREFIXES[name], {})
            original = clean.get('costumes', [])
            current = self.metadata[path].get('costumes', [])
            remaining = {_retail_costume(name, row) for row in current}
            if original != current and (any(key is None for key in remaining)
                                        or any(_retail_costume(name, row) is None for row in original)):
                left_out.append(omission(f'{name} — costume order and removals', UNKNOWN_COSTUME_SLOT))
                self.claim_metadata_field(path, 'costumes')
                continue
            missing = {i: int(key.rsplit(':', 1)[1]) for i, row in enumerate(original)
                       if (key := _retail_costume(name, row)) and key not in remaining}
            if not missing:
                continue
            # A removed color is represented by its original slot, even after a reorder.
            prefix = CHAR_PREFIXES['Ice Climbers' if name in CLIMBERS else name]
            neutral = f'Pl{prefix}Nr.dat'
            for color in missing.values():
                self.removed_costumes[neutral] = self.removed_costumes.get(neutral, 0) | (1 << color)
            represented = [row for i, row in enumerate(original) if i not in missing]
            clean['costumes'] = represented

    def report_metadata_changes(self, vanilla, left_out):
        baseline = self._metadata(vanilla)
        self._report_teams(vanilla, baseline, left_out)
        clean_fighters = {CHAR_PREFIXES[row['name']]: row for path in fighter_files(vanilla)
                          if isinstance(row := baseline.get(path.relative_to(vanilla.parent).as_posix()), dict)
                          and row.get('name') in CHAR_PREFIXES and _retail_fighter(row)}
        self._record_removed_costumes(clean_fighters, left_out)
        for path in sorted(self.metadata.keys() | baseline.keys()):
            if path in self.accounted:
                continue
            current, clean = self.metadata.get(path), baseline.get(path)
            if path in self.carried_costumes and isinstance(current, dict) and isinstance(clean, dict):
                current = self._without_carried_costumes(path, clean)
            if (path not in self.metadata or path not in baseline
                    or self._unreported_metadata(current, path) != self._unreported_metadata(clean, path)):
                label = 'Project settings' if path == 'project.mexproj' else path
                self.report(path, label, 'This project record differs from a clean project and cannot be carried over.',
                            left_out)

    def report(self, key, label, reason, left_out):
        self.entries[key] = label
        left_out.append(omission(label, reason))
        self.accounted.add(key)

    def unhandled(self):
        return self.entries.keys() - self.accounted

    def report_unhandled(self, vanilla_root, left_out):
        for key in sorted(self.unhandled()):
            baseline, current = vanilla_root / key, self.root / key
            menu = (current.parent == self.root / 'files'
                    and current.name.casefold().startswith(('mn', 'gm', 'ifall', 'mexselect'))
                    and current.suffix.casefold() in {'.dat', '.usd'})
            # m-ex generates assets and engine files absent from the retail ISO.
            regenerated = menu and current.stem.casefold() in GENERATED_MENUS
            if baseline.is_file() and (regenerated or (current.is_file() and filecmp.cmp(baseline, current, shallow=False))):
                del self.entries[key]
                continue
            if menu:
                reason = MENU_REASON
            elif current.suffix.casefold() in {'.ssm', '.sem'}:
                reason = SOUND_REASON
            elif current.suffix.casefold() in {'.thp', '.mth'}:
                reason = "Project videos can't be added to an Unlocked game yet."
            else:
                reason = "This project file can't be added to an Unlocked game yet."
            label = current.name if menu else self.entries[key]
            self.report(key, label, reason, left_out)


def _project_asset(assets, ref):
    if not isinstance(ref, str) or not ref:
        return None
    name = ref.replace(chr(92), '/')
    if not name.lower().endswith('.png'):
        name += '.png'
    path = mod_sources.project_file(assets, name)
    return path if path is not None and path.is_file() else None


def _same_picture(path, baseline):
    if not baseline.is_file():
        return False
    if path.read_bytes() == baseline.read_bytes():
        return True
    # The workspace and first-run extractor may encode an identical PNG differently.
    try:
        with Image.open(path) as installed, Image.open(baseline) as retail:
            return (installed.size == retail.size
                    and installed.convert('RGBA').tobytes() == retail.convert('RGBA').tobytes())
    except OSError:
        return False


def _costume_code(path, character):
    # The client validates the DAT independently. Root names tell us what
    # costume_code to put in its Vault-format package for per-row identities.
    try:
        roots = dat_roots(path)
    except ValueError:
        return ''
    colors = {match[1] or 'Nr' for root in roots
              if (match := re.fullmatch(r'Ply.+?5K([A-Z][a-z])?_Share_joint', root))}
    if len(colors) == 1:
        return f'Pl{CHAR_PREFIXES[character]}{colors.pop()}'
    return ''


def _retail_fighter(row):
    if row.get('name') == 'G&W':
        row = {**row, 'name': 'Mr. Game & Watch'}
    return _is_vanilla_fighter(row)


def _retail_costume(name, row):
    # Empty means a new costume; None means a shared retail DAT with an unknown slot.
    target = vanilla_replacement_target(name, {**row, 'fileName': mod_sources.costume_path(row)})
    if not target:
        return ''
    slots = [slot for color, slot in vanilla_costume_specs(name) if color == target['color']]
    if len(slots) > 1:
        # Multiple retail colors may share the same model file.
        visible = (row.get('file') or {}).get('visibilityIndex')
        if type(visible) is not int or visible not in slots:
            return None
        slot = visible
    else:
        slot = target['visibilityIndex']
    return f"{Path(target['file'].rstrip('.')).stem}.dat:{slot}" if 0 <= slot < 8 else ''


def _costume_mods(project, files, disc, inventory, left_out, recorded):
    climbers = defaultdict(dict)
    for fighter_json in fighter_files(project):
        fighter = read_json(fighter_json, {})
        name = fighter.get('name')
        if name == 'G&W':
            name = 'Mr. Game & Watch'
        data_path = (fighter.get('files') or {}).get('fighterDataPath') or ''
        if (name not in CHAR_PREFIXES or not _retail_fighter(fighter)
                or data_path.casefold() in recorded.get('fighters', {})):
            continue
        inventory.retail_costumes[inventory.key(fighter_json)] = name
        for slot_index, costume in enumerate(fighter.get('costumes', [])):
            filename = mod_sources.costume_path(costume)
            label = costume.get('name') or filename or f'Costume {slot_index + 1}'
            candidates = mod_sources.costume_files(files, filename)
            if not candidates:
                left_out.append(omission(f'{name} — {label}', 'Its costume file is missing from the project.'))
                continue
            edited = [path for path in candidates if not disc.unchanged(path)]
            path = (edited or candidates)[0]
            for other in edited[1:]:
                if filecmp.cmp(path, other, shallow=False):
                    inventory.claim(other)
                else:
                    inventory.report(inventory.key(other), f'{name} — {label} ({other.name})',
                                     'Unlocked uses one costume file for both languages.', left_out)
            assets = project.parent / 'assets'
            target = vanilla_replacement_target(name, {**costume, 'fileName': filename})
            slot = Path(target['file'].rstrip('.')).stem if target else ''
            # Some projects give a color to a slot the retail lineup does not have.
            destination = Path((costume.get('replacesVanillaFile') or filename).rstrip('.')).stem
            if not slot and re.fullmatch(rf'Pl{CHAR_PREFIXES[name]}[A-Z][a-z]', destination, re.IGNORECASE):
                slot = destination
            pictures = {}
            unchanged = not edited
            for key, kind, member, baseline_name in (
                ('csp', 'portrait', 'csp.png', 'csp.png'), ('icon', 'stock icon', 'stc.png', 'stock.png'),
            ):
                ref = costume.get(key)
                picture = _project_asset(assets, ref)
                if ref and picture is None:
                    left_out.append(omission(f'{name} — {label} {kind}', 'Its picture file is missing from the project.'))
                if picture is not None:
                    baseline = config.VANILLA_ASSETS_DIR / name / (slot or path.stem) / baseline_name
                    if not unchanged or not _same_picture(picture, baseline):
                        pictures[member] = picture
                    else:
                        inventory.claim(picture)
            voice_ref = costume.get('voiceBank') or costume.get('voice') or (costume.get('file') or {}).get('voiceBank')
            if isinstance(voice_ref, dict):
                voice_ref = voice_ref.get('fileName')
            voice = None
            if voice_ref:
                for root in (files, files / 'audio' / 'us', files / 'audio', assets):
                    candidate = mod_sources.project_file(root, voice_ref)
                    if candidate is not None and candidate.is_file():
                        voice = candidate
                        break
                if voice is None:
                    left_out.append(omission(f'{name} — {label} voice', 'Its voice bank is missing from the project.'))
            else:
                voice = next((p for p in (path.with_suffix('.ssm'), files / 'audio' / (path.stem + '.ssm'))
                              if p.is_file()), None)
            if (project.parent / 'nucleus_skin_sounds').is_dir():
                attached = mod_sources.skin_voice(project, costume, path)
                if attached.is_file():
                    voice = attached
            if unchanged and not pictures and voice is None:
                continue
            replacement = _retail_costume(name, costume)
            if replacement is None:
                left_out.append(omission(f'{name} — {label}', UNKNOWN_COSTUME_SLOT))
                inventory.claim(path, voice, *pictures.values())
                continue
            inventory.carried_costumes[inventory.key(fighter_json)].add(slot_index)
            if unchanged and voice is None and slot:
                for member, picture in pictures.items():
                    kind = 'stock icon' if member == 'stc.png' else 'portrait'
                    yield Mod(f'{name} — {label} {kind}', path, 'portrait', group=name, slot=slot,
                              companions={member: picture})
                continue
            code = _costume_code(path, name)
            if not edited and not costume.get('replacesVanillaFile'):
                replacement = ''
            mod = Mod(label, path, 'costume', code, name, slot, pictures, voice, preferred=bool(slot),
                      replacement=replacement)
            if name in CLIMBERS:
                pair = ('retail', replacement.rsplit(':', 1)[1]) if replacement else ('added', slot_index)
                climbers[pair][name] = mod
            else:
                yield mod
    for parts in climbers.values():
        popo, nana = parts.get('Ice Climbers'), parts.get('Nana')
        if len(parts) == 1:
            single = next(iter(parts.values()))
            if single.replacement and single.code:
                yield single   # The unedited partner keeps its own retail file.
                continue
        if not popo or not nana or not popo.code or not nana.code:
            left_out.extend(omission(mod.name, 'Unlocked needs both Popo and Nana costumes to add the pair.')
                            for mod in parts.values())
            for mod in parts.values():
                inventory.claim(mod.archive, mod.voice, *mod.companions.values())
            continue
        popo.partner = nana
        yield popo


def _preview_png(source):
    """Normalize Nucleus artwork to a PNG within the client's 4 MiB local picture limit."""
    limit = 16 * 1024 * 1024
    try:
        data = source.read(limit + 1)
        if len(data) > limit:
            return None
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 32_000_000:
                return None
            picture = ImageOps.exif_transpose(image).convert('RGBA')
            picture.thumbnail((1024, 768), Image.Resampling.LANCZOS)
            output = BytesIO()
            picture.save(output, format='PNG')
            return output.getvalue()
    except ARCHIVE_ERRORS + (Image.DecompressionBombError, SyntaxError):
        return None


def _stage_screenshot(folder, stem):
    if mod_sources.project_file(folder, stem) is None:
        return None, None
    _, shot, _ = find_stage_screenshot(folder, stem)
    shot = mod_sources.project_file(folder, shot.name) if shot is not None else None
    if shot is not None:
        try:
            with shot.open('rb') as file:
                return _preview_png(file), shot
        except OSError:
            pass
    return None, None


def _vault_stage_preview(folder, code, variant_id, size, digest):
    if variant_id:
        # DAS installs keep the Vault display name in the filename. Use the
        # same screenshot as the Install panel, including newer recaptures.
        preview, _ = _stage_screenshot(folder, variant_id)
        if preview is not None:
            return preview
    # A replaced slot has a fixed filename. Match the installed base DAT to
    # its Vault ZIP, which also covers older installs without a matching name.
    paths = sorted(folder.glob('*.zip'), key=lambda path: (path.stem != variant_id, path.name))
    for path in paths:
        archive_path = mod_sources.project_file(folder, path.name)
        if archive_path is None:
            continue
        try:
            with zipfile.ZipFile(archive_path) as archive:
                member = stage_member_in_archive(archive.namelist(), code)
                if member is None or archive.getinfo(member).file_size != size:
                    continue
                with archive.open(member) as source:
                    if file_digest(source, 'sha256').hexdigest() != digest:
                        continue
                preview, _ = _stage_screenshot(folder, path.stem)
                if preview is not None:
                    return preview
                shots = [name for name in archive.namelist()
                         if Path(name).suffix.lower() in STAGE_SCREENSHOT_EXTENSIONS and Path(name).name == name]
                for shot in sorted(shots, key=lambda name: not Path(name).stem.lower().startswith('screenshot_0')):
                    with archive.open(shot) as source:
                        preview = _preview_png(source)
                    if preview is not None:
                        return preview
        except ARCHIVE_ERRORS:
            continue
    return None


def _stage_mods(files, metadata, disc, inventory, left_out):
    for code, stage in ALL_STAGES.items():
        folder = files / code
        vault = config.STORAGE_PATH / 'das' / stage['folder']
        variants = {row['id']: row for row in metadata.get('stages', {}).get(stage['folder'], {}).get('variants', [])
                    if row.get('id') and row.get('type') != 'folder'}
        paths = [p for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in {'.dat', '.usd'}] \
            if folder.is_dir() else []
        retail_paths = [files / name for name in root_filenames(code)]
        loader = PATCHED_LOADERS.get(loader_name(code), {}).get('target_sha256')
        available_roots = []
        for path in retail_paths:
            if not path.is_file():
                continue
            if loader is not None and not disc.unchanged(path) and mod_sources.digest(path) == loader:
                inventory.report(inventory.key(path), f"{stage['name']} stage loader",
                                 'Unlocked uses its own stage selection.', left_out)
            else:
                available_roots.append(path)
        roots = [path for path in available_roots if not disc.unchanged(path)]
        root_forms = ({i: files / f'GrPs{i}.dat' for i in range(1, 5)
                       if (files / f'GrPs{i}.dat').is_file()} if code == 'GrPs' else {})
        root_has_forms = any(not disc.unchanged(form) for form in root_forms.values())
        if root_has_forms and not roots and available_roots:
            roots.append(available_roots[0])
        seen = set()
        for path in [*roots, *paths]:
            stem = strip_button_indicator(path.stem)
            variant_id = installed_variant_id(code, path.stem, variants) if path in paths else None
            label = stage['name'] if path in roots else stem
            if code == 'GrPs':
                label = variants.get(variant_id, {}).get('name') or label
            button = extract_button_indicator(path.stem) if path in paths else None
            if button:
                inventory.report(f'{inventory.key(path)}#button', f'{label} stage button ({button})',
                                 'Unlocked uses its own stage selection.', left_out)
            form_dir = folder / path.stem
            forms = root_forms if path in roots and root_has_forms else {}
            if code == 'GrPs' and path in paths and form_dir.is_dir():
                names = {p.name: p for p in form_dir.iterdir() if p.is_file()}
                forms = {i: names[name] for i, name in stadium_transformation_members(names).items()}
                forms = {**root_forms, **forms}
            if forms and len(forms) < 4:
                for form in forms.values():
                    inventory.report(inventory.key(form), f'{label} — {form.name}',
                                     'Its Stadium set is missing one or more transformations.', left_out)
                forms = {}
            if path in paths and not forms and stem.casefold() == 'vanilla' and any(
                    disc.unchanged(path, root) for root in root_filenames(code)):
                inventory.claim(path)
                continue
            key = (mod_sources.digest(path), tuple(mod_sources.digest(form) for _, form in sorted(forms.items())))
            if key in seen:
                inventory.claim(path, *forms.values())
                continue
            seen.add(key)
            preview, shot = _stage_screenshot(path.parent, path.stem)
            if preview is None and stem != path.stem:
                preview, shot = _stage_screenshot(path.parent, stem)
            if preview is not None:
                inventory.claim(shot)
            else:
                preview = _vault_stage_preview(vault, code, variant_id, path.stat().st_size, key[0])
            yield Mod(label, path, 'stage', code, preferred=path in roots or not button, forms=forms, preview=preview)
        if root_has_forms and not roots:
            for form in root_forms.values():
                if not disc.unchanged(form):
                    inventory.report(inventory.key(form), form.name,
                                     'Its Stadium base skin is missing from the project.', left_out)
        if code == 'GrPs' and folder.is_dir():
            for form_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
                if all(p.stem != form_dir.name for p in paths):
                    left_out.append(omission(form_dir.name, 'Its Stadium base skin is missing from the project.'))
                    inventory.claim(*(p for p in form_dir.iterdir() if p.is_file()))


def _effect_mods(files, disc):
    targets = {entry['target_file'].casefold(): character for character, entries in EXTRA_TYPES.items()
               for entry in entries if entry.get('target_file')}
    for path in sorted(files.iterdir()) if files.is_dir() else ():
        lower = path.name.casefold()
        if (path.is_file() and (lower in targets or re.fullmatch(r'ef\w+\.(dat|usd)', lower))
                and not disc.unchanged(path)):
            # The complete archive may contain edits from several scopes.
            # The client validates the named disc archive as a whole.
            yield Mod(path.name, path, 'effect', 'project_effect', targets.get(lower, 'Global'))


def _menu_changes(project, files, disc, left_out):
    menus = read_json(project.parent / INSTALLED_MENUS_FILE, {}).get('installed', {})
    pause = next((files / name for name in ('GmPause.usd', 'GmPause.dat')
                  if (files / name).is_file() and not disc.unchanged(files / name)), None)
    pause_name = next((mod.get('name') for mod in menus.values() if mod.get('kind') == 'pause_screen'), None)
    if pause is not None:
        yield Mod(pause_name or 'Pause screen', pause, 'pause')
    for slot, mod in menus.items():
        if mod.get('kind') == 'pause_screen':
            if pause is None:
                left_out.append(omission(mod.get('name') or slot, 'Its installed pause archive is missing or unmodified.'))
        else:
            left_out.append(omission(mod.get('name') or slot, MENU_REASON))


def _other_changes(project, files, disc, inventory, left_out):
    from projects.routes.music_playlists import VANILLA_STAGE_BGM
    from vault.importing.sound_banks import CHAR_BANKS

    codes = files / 'codes.ini'
    if codes.is_file():
        for index, code in enumerate(parse_ini(codes.read_text(encoding='utf-8-sig'))):
            if code.get('enabled'):
                inventory.report(f'files/codes.ini#{index}', code['name'], CODE_REASON, left_out)
        inventory.claim(codes)
    project_data = read_json(project, {})
    music = read_json(project.parent / 'data' / 'music.json', [])
    changed_tracks = set()
    for index, track in enumerate(music):
        filename = track.get('fileName')
        path = mod_sources.project_file(files / 'audio', filename)
        if filename and (path is None or not path.is_file() or not disc.unchanged(path)):
            changed_tracks.add(index)
            label = track.get('name') or filename
            key = inventory.key(path) if path is not None else f'music#{index}'
            inventory.report(key, label, MUSIC_REASON, left_out)

    def playlist(entries, baseline, key, label, record, field):
        order = [(row.get('musicID'), row.get('chanceToPlay')) for row in entries]
        if order != baseline or any(index in changed_tracks for index, _ in order):
            names = [music[index].get('name') or f'Track {index}' if isinstance(index, int) and 0 <= index < len(music)
                     else f'Track {index}' for index, _ in order]
            detail = ' It contains ' + ', '.join(names) + '.' if names else ' All tracks were removed.'
            inventory.report(key, label, MUSIC_REASON + detail, left_out)
            inventory.claim_metadata_field(record, field, 'entries')

    # MexManager seeds Menu and Menu (Alternate) at 75/25. Use their
    # identities from the project's pool so a reordered track is detected.
    menu_ids = {row.get('name'): i for i, row in enumerate(music)}
    menu = (project_data.get('menuPlaylist') or {}).get('entries')
    if menu is not None:
        playlist(menu, [(menu_ids.get('Menu'), 75), (menu_ids.get('Menu (Alternate)'), 25)],
                 'menu#playlist', 'Menu playlist', 'project.mexproj', 'menuPlaylist')

    sounds = read_json(project.parent / INSTALLED_SOUNDS_FILE, {})
    for sound in sounds.values():
        character, pack = sound.get('character'), sound.get('pack')
        metadata = mod_sources.project_file(config.STORAGE_PATH, f'{character}/sounds/packs/{pack}/pack.json')
        label = read_json(metadata, {}).get('name') if metadata is not None else None
        bank = sound.get('bank') or CHAR_BANKS.get(character)
        path = mod_sources.project_file(files / 'audio' / 'us', bank)
        key = inventory.key(path) if path is not None else f'sound#{character}'
        inventory.report(key, label or pack or character or 'Sound pack', SOUND_REASON, left_out)
    paths = (project_data.get('stageSaveMap') or {}).get('filePaths') or []
    for index, filename in enumerate(paths):
        path = mod_sources.project_file(project.parent / 'data' / 'stages', filename)
        if path is None or not path.is_file():
            continue
        stage = read_json(path, {})
        name = stage.get('name') or f'Stage {index}'
        if index >= 71:
            inventory.report(f'stage#{index}', name, "New stage slots can't be added to an Unlocked game yet.", left_out)
        entries = (stage.get('playlist') or {}).get('entries')
        # An empty m-ex stage playlist plays the built-in music.
        if entries:
            code = next((code for code, row in STAGES_BY_CODE.items() if row['project_name'] == name), None)
            playlist(entries, VANILLA_STAGE_BGM.get(code, []), f'stage#{index}#playlist', f'{name} playlist',
                     inventory.key(path), 'playlist')


def _legacy_fighter_slug(root, project, dat):
    """Recognize a legacy install by its fighter DAT, with an unambiguous Vault match."""
    installed = mod_sources.project_file(project.parent / 'files', dat)
    if installed is None or not installed.is_file() or not root.is_dir():
        return None
    choices = []
    for folder in sorted(root.iterdir()):
        try:
            fighter = read_json(folder / 'fighter.json', {})
            name = (fighter.get('files') or {}).get('fighterDataPath')
            if not name:
                continue
            with zipfile.ZipFile(folder / 'fighter.zip') as archive:
                member = next((item for item in archive.infolist() if Path(item.filename).name == name), None)
                if member and member.file_size == installed.stat().st_size:
                    with archive.open(member) as source:
                        if source.read() == installed.read_bytes():
                            choices.append(folder.name)
        except ARCHIVE_ERRORS:
            continue
    return choices[0] if len(choices) == 1 else None


def _fighters(project, records, inventory, left_out):
    from projects.install import fighter_source

    enabled = gates.enabled('unlocked_fighters')
    skipped = []
    retail_effects = set()
    root = config.CUSTOM_CHARACTERS_PATH
    for index, path in enumerate(fighter_files(project)):
        row = read_json(path, {})
        name = row.get('name') or f'Fighter {index}'
        files = row.get('files') or {}
        # Effects use the same trailing-dot language variants as costumes.
        effects = (mod_sources.costume_files(project.parent / 'files', files['effectFile'])
                   if not enabled and files.get('effectFile') else ())
        dat = files.get('fighterDataPath') or ''
        saved = records.get(dat.casefold())
        if saved is None and (not row or _retail_fighter(row)):
            retail_effects.update(effects)
            continue
        references = list(files.values()) + [
            mod_sources.costume_path(costume) for costume in row.get('costumes', [])]
        inventory.claim(*(mod_sources.project_file(project.parent / 'files', ref)
                          for ref in references if isinstance(ref, str)))
        inventory.claim(*(_project_asset(project.parent / 'assets', costume.get(key))
                          for costume in row.get('costumes', []) for key in ('csp', 'icon')))
        inventory.claim(path)
        if not enabled:
            skipped.append(path)
            inventory.skipped_effects.update(effects)
            inventory.claim(*effects)
            continue
        if saved is None:
            slug = _legacy_fighter_slug(root, project, dat)
            saved = {'slug': slug} if slug else None
        if saved is None:
            left_out.append(omission(name, 'The installed fighter could not be matched to one Vault fighter.'))
            continue
        slug = saved['slug']
        folder = mod_sources.project_file(root, slug)
        sources = melee_unlocked.source_files(folder / melee_unlocked.CODE_DIR) if folder is not None else {}
        if not any(filename.lower().endswith('.c') for filename in sources):
            left_out.append(omission(name, 'Its C source is missing from the Vault.'))
            continue
        sha = melee_unlocked.source_digest(sources)
        if saved.get('sha256') and saved['sha256'] != sha:
            left_out.append(omission(name, mod_sources.CHANGED_SOURCE))
            continue
        trust = fighter_source.status(root, slug, sha)
        fighter = {'name': name, 'slug': slug, 'ident': f'f{index:03d}', 'dat': dat,
                   'dir': folder, 'trust': trust, 'source_sha256': sha, 'project': project, 'index': index,
                   'row': row, 'legacy_source': not saved.get('sha256')}
        if trust.get('trusted'):
            yield fighter
        else:
            left_out.append(omission(name, melee_unlocked.unconfirmed_row(fighter)['reason']))

    if skipped:
        # The loose effects scan must not reinstall a skipped fighter's archive.
        inventory.skipped_effects.difference_update(retail_effects)
        count = len(skipped)
        label = '1 custom fighter' if count == 1 else f'{count} custom fighters'
        left_out.append(omission(label, 'This version of Nucleus Unlocked skips custom fighters and their sounds.'))
        # Compare the remaining roster normally, without reporting the skipped
        # additions a second time as a change to Project settings.
        roster = inventory.metadata['project.mexproj'].get('fighterSaveMap') or {}
        if isinstance(roster.get('filePaths'), list):
            folder = project.parent / 'data' / 'fighters'
            roster['filePaths'] = [ref for ref in roster['filePaths'] if folder / ref not in skipped]


def collect(project, iso):
    metadata = load_metadata(default={}) or {}
    recorded = read_json(project.parent / mod_sources.RECORD, {})
    left_out = []
    with Disc(iso, project) as disc:
        inventory = Inventory(project, disc)
        files = project.parent / 'files'
        fighters = list(_fighters(project, recorded.get('fighters', {}), inventory, left_out))
        mods = list(_costume_mods(project, files, disc, inventory, left_out, recorded))
        mods.extend(_stage_mods(files, metadata, disc, inventory, left_out))
        mods.extend(mod for mod in _effect_mods(files, disc) if mod.archive not in inventory.skipped_effects)
        mods.extend(_menu_changes(project, files, disc, left_out))
        for mod in mods:
            for skin in (mod, mod.partner) if mod.partner else (mod,):
                inventory.claim(skin.archive, skin.voice, *skin.companions.values(), *skin.forms.values())
        _other_changes(project, files, disc, inventory, left_out)
    return mods, fighters, left_out, inventory
