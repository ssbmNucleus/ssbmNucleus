"""Build a shelf entry from project assets using the Nucleus Unlocked client."""

from contextlib import contextmanager
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zipfile

import file_retry
from core import child_procs, jobs, narrator
from core.safe_extract import new_budget, preflight_zip
from core.state import get_current_project_path, mexcli_lock
import mexcli.commands
from play import adding, client, launch, managed, session_settings, shelf
from projects.install import melee_unlocked, mod_sources, pristine_base, unlocked_project
from projects.install.fighter_series import RETAIL_EMBLEMS, SMASH_BROS

logger = logging.getLogger(__name__)
CATALOG_DIR = 'CosmeticMods'    # relative to --settings-path, per the client contract
PROJECT_COSTUMES = 'project-costumes.json'
IMPORT = '--import-cosmetic'
STATUS = '--cosmetic-status'
SELECT = '--select-cosmetic'
ENABLE_EFFECTS = '--enable-project-effects'
APPROVE_PLUGIN = '--approve-plugin'
CLOSE_GAME = 'Close Nucleus Unlocked before exporting this project.'
SLOT_LINE = re.compile(r'^([*-]) (.+?) \| (.*?) \| ([^| ]+) \| ([a-f0-9]{64})(?: \||$)')
IMPORT_TIMEOUT = 180
# A client killed by a Cancel or IMPORT_TIMEOUT lets go of its files a moment after it dies.
# Its import folder's removal waits this long (seconds) for them, then leaves the folder for the
# next start's cleanup.
RELEASE_TIMEOUT = 3
COLOR_NAMES = dict(Nr='default', Re='red', Bu='blue', Gr='green', Wh='white', Bk='black',
                   Ye='yellow', Or='orange', La='lavender', Pi='pink', Aq='aqua', Gy='gray')


def importing():
    job = jobs.active_job(adding.ADD_KIND)
    return job is not None and job.params.get('from') == shelf.PROJECT_KIND


def _client_process_running():
    """Also catch clients started outside Play, from any install."""
    import psutil

    executable_name = os.path.normcase(Path(client.platform().source_exe).name)
    for process in psutil.process_iter(['name']):
        name = process.info.get('name')
        try:
            if name and os.path.normcase(name) == executable_name and process.status() != psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            continue
        except psutil.AccessDenied:
            return True
    return False


def ensure_closed(message=CLOSE_GAME):
    if jobs.active_job(launch.LAUNCH_KIND) is not None or _client_process_running():
        raise shelf.ShelfError(message, 409)


class Importer:
    def __init__(self, folder, iso, settings, work, job, *, cosmetics=True):
        self.exe = client.executable(folder)
        required = (IMPORT, STATUS, SELECT, '--no-dialogs', '--quiet') if cosmetics else ('--no-dialogs',)
        options = client.mentions(self.exe, (*required, '--quiet', '--no-remember-iso', ENABLE_EFFECTS,
                                            APPROVE_PLUGIN, '--hidden', '--frames', '--fighters-dir'))
        if not all(flag in options for flag in required):
            raise shelf.ShelfError('Update Nucleus Unlocked before exporting project mods.', 409)
        self.flags = ['--settings-path', str(settings), '--iso', str(iso), '--no-dialogs']
        if '--no-remember-iso' in options:
            self.flags.append('--no-remember-iso')
        if '--quiet' in options:
            self.flags.append('--quiet')
        self.work = work
        self.options = options
        self.job = job
        self.folder = folder
        self.catalog_root = settings.parent / CATALOG_DIR

    def _run(self, *args, env=None):
        self.job.check_stop()
        flags = [flag for flag in self.flags if flag != '--quiet'] if env else self.flags
        cmd = launch.LaunchCommand([str(self.exe), *flags, *map(str, args)], cwd=self.work,
                                   env_set=env or {})
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        with tempfile.TemporaryFile(dir=self.work) as stdout, tempfile.TemporaryFile(dir=self.work) as stderr:
            try:
                with child_procs.own(subprocess.Popen(
                    cmd.args, cwd=cmd.cwd, env=cmd.environment(), stdin=subprocess.DEVNULL,
                    stdout=stdout, stderr=stderr, creationflags=flags, **child_procs.own_group(),
                )) as proc:
                    deadline = time.monotonic() + IMPORT_TIMEOUT
                    try:
                        while proc.poll() is None:
                            if self.job.stop_event.wait(0.05):
                                raise jobs.Cancelled()
                            if time.monotonic() >= deadline:
                                raise shelf.ShelfError('Nucleus Unlocked did not finish in time.')
                    except (jobs.Cancelled, shelf.ShelfError):
                        child_procs.stop_tree(proc)
                        raise
                    code = proc.returncode
            except OSError as e:
                logger.warning('Could not run the Nucleus Unlocked import command', exc_info=True)
                raise shelf.ShelfError('Nucleus Unlocked could not start to add the project mods.') from e
            self.job.check_stop()
            for stream in stdout, stderr:
                stream.seek(0)
            limit = 2 * 1024 * 1024 if code == 0 else 8192
            output = stdout.read(limit).decode('utf-8', 'replace').strip()
            errors = stderr.read(limit).decode('utf-8', 'replace').strip()
            return code, output, errors

    def call(self, *args, env=None):
        code, output, errors = self._run(*args, env=env)
        if code == 0:
            return 'ok', f'{output}\n{errors}'.strip() if env else output
        # Probe once with the same settings and disc. The probe's exit code
        # is authoritative, even when either command prints startup messages.
        if code == 1 and args[0] != STATUS:
            status, _, _ = self._run(STATUS, env=env)
            if status == 0:
                message = output or errors
                if args[0] == IMPORT and output:
                    # cosmetics_cli.cpp prints the import result after startup logs.
                    message = output.rsplit('\n', 1)[-1].strip()
                elif args[0] in (SELECT, ENABLE_EFFECTS) and errors:
                    message = errors
                elif args[0] == APPROVE_PLUGIN:
                    try:
                        reply = json.loads(output)
                    except ValueError:
                        reply = None
                    if isinstance(reply, dict) and isinstance(reply.get('error'), str):
                        message = reply['error']
                return 'refused', message or 'Nucleus Unlocked declined this export step.'
        raise shelf.ShelfError(f'Nucleus Unlocked did not finish the export step (exit {code}).')

    def catalog(self):
        outcome, message = self.call(STATUS)
        lines = message.splitlines()
        if outcome != 'ok':
            raise shelf.ShelfError(message)
        if not any(line in ('profile enabled', 'profile disabled') for line in lines):
            raise shelf.ShelfError('Nucleus Unlocked did not report its Mods catalog.')
        self.project_costumes = 'project costumes 1' in lines
        self.refused_replacements = dict(line.removeprefix('project costume refused ').split(' | ', 1)
                                         for line in lines if line.startswith('project costume refused ') and ' | ' in line)
        return {match[4]: (match[1] == '*', match[2], match[5])
                for line in lines if (match := SLOT_LINE.match(line))}

    def check_stadium_set(self, mod, current):
        """Require the game to have saved the group, including on older builds."""
        state = shelf.read_json(self.catalog_root / 'state.json', {})
        sets = state.get('profile', {}).get('stadium_sets', {})
        base_hash = mod_sources.digest(mod.archive)
        form_hashes = [mod_sources.digest(mod.forms[i]) for i in range(1, 5)]
        for base_id, form_ids in sets.items():
            _, target, digest = current.get(base_id, (None, '', ''))
            if (Path(target).stem.lower() == 'grps' and digest == base_hash
                    and [current.get(ident, (None, '', ''))[2] for ident in form_ids] == form_hashes):
                return
        raise shelf.ShelfError('Unlocked did not keep the Stadium skin with its transformations. Update Unlocked and try again.')


def _costume_archive(output, mod, index):
    skins = [mod, mod.partner] if mod.partner is not None else [mod]
    if not mod.code and mod.partner is None:
        # Let the client explain why an unknown DAT cannot be imported.
        output.write(mod.archive, 'skin.dat')
        for name, path in mod.companions.items():
            output.write(path, name)
        output.writestr('mod.json', json.dumps({'name': _label(mod.name)}))
        return
    records = []
    for i, skin in enumerate(skins):
        stem = f's{i}'
        nested = BytesIO()
        with zipfile.ZipFile(nested, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.write(skin.archive, skin.code + skin.archive.suffix.lower())
        output.writestr(stem + '.zip', nested.getvalue())
        for name, picture in skin.companions.items():
            output.write(picture, f'{stem}_{name}')
        row = {'id': f'p{index}-{i}', 'color': _label(skin.name), 'filename': stem + '.zip',
               'costume_code': skin.code}
        if mod.partner is not None:
            link = 'paired_nana_id' if i == 0 else 'paired_popo_id'
            row[link] = f'p{index}-{1-i}'
        records.append(row)
    output.writestr('metadata.json', json.dumps({'characters': {mod.group: {'skins': records}}}))


def _label(name, limit=80):
    return re.sub(r'[^\w .()-]', '_', name).strip(' .')[:limit] or 'Mod'


@contextmanager
def _package(mod, work, index):
    # Keep the archive close to the Play root. Standalone stage and pause
    # imports use the basename as a display name.
    archive = work / (_label(mod.name, 40) + '.zip' if mod.kind in ('stage', 'pause') else 'm.zip')
    try:
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
            if mod.kind == 'costume':
                _costume_archive(output, mod, index)
            elif mod.kind == 'pause':
                output.write(mod.archive, 'GmPause.usd')
            elif mod.kind == 'effect':
                model = mod.archive.name
                output.write(mod.archive, f'{mod.group}/{model}')
                row = {'id': f'e{index}', 'name': mod.name, 'model_file': model}
                output.writestr('metadata.json', json.dumps({
                    'characters': {mod.group: {'extras': {mod.code: [row]}}}
                }))
            elif mod.kind == 'portrait':
                for name, path in mod.companions.items():
                    output.write(path, f'{mod.slot} {name}')
            else:
                output.write(mod.archive, mod.code + mod.archive.suffix.lower())
                for index, form in sorted(mod.forms.items()):
                    output.write(form, f'GrPs{index}.dat')
                if mod.preview is not None:
                    output.writestr('screenshot_0.png', mod.preview)
        yield archive
    except BaseException:
        # The import is ending, maybe because a Cancel or the deadline killed the client, which
        # can hold the archive a moment longer. One try: the import folder's removal waits for it.
        _remove_staged(archive, timeout=0)
        raise
    else:
        _remove_staged(archive, timeout=file_retry.DEFAULT_TIMEOUT)


def _remove_staged(archive, *, timeout):
    """Delete a staged archive. Never raises, so a held file cannot replace why the import ended;
    one still there goes with the import folder."""
    try:
        file_retry.retry_locked(archive.unlink, missing_ok=True, timeout=timeout)
    except OSError as e:
        logger.info('Play: %s goes with the import folder: %s', archive.name, e)


def _remove_work(job, work):
    """Delete the import folder, waiting up to RELEASE_TIMEOUT for a killed client to let go of
    its files. Never raises, so why the import ended stays the job's reason. A folder still in
    use stays owned by the job, and the next start's cleanup removes it."""
    try:
        adding.remove_work(work.name, timeout=RELEASE_TIMEOUT)
    except OSError as e:
        logger.warning('Play: the import folder %s is still in use; it is left for the next start: %s', work, e)
        return
    job.release('work')


def _import_voice(importer, skin, identity, target, left_out):
    outcome, message = importer.call(SELECT, identity)
    label = f'{skin.name} voice'
    if outcome == 'refused':
        left_out.append(unlocked_project.omission(label, message))
        return
    archive = importer.work / 'v.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
        output.write(skin.voice, skin.voice.name)
        output.writestr('mod.json', json.dumps({'slot': Path(target).stem}))
    outcome, message = importer.call(IMPORT, archive)
    if outcome == 'refused':
        left_out.append(unlocked_project.omission(label, message))


def _costume_changes(mod, added, importer, selected, left_out, changed, replacements):
    for skin in (mod, mod.partner) if mod.partner else (mod,):
        expected = skin.code.casefold()
        match = next(((identity, target) for identity, (_, target, _) in added.items()
                      if not expected or Path(target).stem.casefold() == expected), None)
        if match is None:
            left_out.append(unlocked_project.omission(skin.name, 'Unlocked did not add a separate entry for this costume.'))
            continue
        identity, target = match
        live_slot = Path(target).stem
        if skin.replacement:
            replacements[skin.replacement] = identity
        elif skin.slot and live_slot.casefold() != skin.slot.casefold():
            actual = COLOR_NAMES.get(live_slot[-2:], live_slot)
            original = COLOR_NAMES.get(skin.slot[-2:], skin.slot)
            changed.append(unlocked_project.omission(f'{skin.group}: {skin.name}',
                                                     f'On {actual} in Unlocked ({original} in the project).'))
        if skin.voice:
            _import_voice(importer, skin, identity, target, left_out)
        # Selecting Popo also selects the paired Nana.
        if skin is mod:
            previous = selected.get(target)
            rank = 2 if skin.slot and live_slot.casefold() == skin.slot.casefold() else int(skin.preferred)
            if previous is None or rank > previous[2]:
                selected[target] = (identity, skin.name, rank)


def _import_mods(job, importer, mods, left_out, changed, replacements):
    count = 0
    seen = importer.catalog() if mods else {}
    selected = {}
    effects = []
    for index, mod in enumerate(sorted(mods, key=lambda item: item.preferred)):
        job.check_stop()
        job.progress(0.1 + 0.62 * index / len(mods), f'Importing {mod.name}…')
        if mod.kind == 'effect' and ENABLE_EFFECTS not in importer.options:
            left_out.append(unlocked_project.omission(mod.name, 'Update Unlocked to add project effects.'))
            continue
        try:
            with _package(mod, importer.work, index) as archive:
                outcome, message = importer.call(IMPORT, archive)
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            raise shelf.ShelfError(f"Could not read the project files for {mod.name}.") from e
        if outcome == 'refused':
            left_out.extend(unlocked_project.omission(skin.name, message)
                            for skin in (mod, mod.partner) if skin is not None)
            continue
        current = importer.catalog()
        if mod.forms:
            importer.check_stadium_set(mod, current)
        added = {key: value for key, value in current.items() if key not in seen}
        seen = current
        if not added and (mod.kind == 'costume' or re.search(r'\b[1-9]\d* structurally unsupported', message)):
            left_out.append(unlocked_project.omission(mod.name, message))
            continue
        count += 1
        if mod.kind == 'costume':
            _costume_changes(mod, added, importer, selected, left_out, changed, replacements)
        elif mod.kind == 'effect':
            effects.append(mod)
    if selected:
        seen = importer.catalog()
        for identity, name, _ in selected.values():
            if not seen[identity][0]:
                outcome, message = importer.call(SELECT, identity)
                if outcome == 'refused':
                    changed.append(unlocked_project.omission(name, message))
    if effects:
        outcome, message = importer.call(ENABLE_EFFECTS)
        if outcome == 'refused':
            left_out.extend(unlocked_project.omission(mod.name, message) for mod in effects)
            count -= len(effects)
    return count


def _copy_fighter_files(archive, destination, budget, pictures=None):
    game_files = {'.dat', '.usd', '.ssm', '.hps', '.thp', '.mth'}
    package_files = {'fighter.json', 'icon.png', 'big_banner.png', 'small_banner.png'}
    for member in preflight_zip(archive, budget=budget):
        if member.is_dir:
            continue
        name = member.parts[-1]
        suffix = Path(name).suffix.lower()
        if pictures is not None and name.lower() in pictures:
            name = pictures[name.lower()]
        elif suffix not in game_files and name.lower() not in package_files:
            continue
        if len(name.encode('utf-8')) > 31:
            raise ValueError(f'The file {name} has a name too long for the game.')
        with archive.open(member.name) as source, (destination / name).open('xb') as target:
            shutil.copyfileobj(source, target)


def _prepare_fighter_sound(archive, member, destination, budget):
    with zipfile.ZipFile(BytesIO(archive.read(member))) as sound:
        members = {item.name.casefold(): item.name for item in preflight_zip(sound, budget=budget) if not item.is_dir}
        group = json.loads(sound.read(members['group.json']))
        filename = group['fileName']
        flags = group['groupFlags']
        if not isinstance(filename, str) or type(flags) is not int:
            raise ValueError('The sound pack has no bank name or fighter sound group.')
        names = {'bank.ssm': members[filename.casefold()], 'scripts.sem': members['scripts.sem']}
        destination.mkdir()
        for name, source_name in names.items():
            with sound.open(source_name) as source, (destination / name).open('xb') as target:
                shutil.copyfileobj(source, target)
        (destination / 'sound.json').write_text(json.dumps({'groupFlags': flags, 'from': 'sound.zip'}), encoding='utf-8')


def _prepare_fighter_name_call(project, installed, destination):
    """Decode the installed project's call. Raw m-ex script IDs only apply to that project."""
    call = installed.get('announcerCall')
    if type(call) is not int or call in (0, narrator.DEFAULT_CALL):
        return
    bank = narrator.narrator_bank(project)
    script_bank, script = divmod(call, 10000)
    index = narrator.narrator_scripts(project).get(script) if bank and bank[0] == script_bank else None
    if index is None:
        raise ValueError('The project name call does not resolve to its narrator bank.')
    wav = destination / 'sound' / 'namecall.wav'
    wav.parent.mkdir(exist_ok=True)
    try:
        result = mexcli.commands.run(['ssm-to-wav', bank[2], index, wav], check=False, timeout=30)
        if result.returncode or not wav.is_file():
            raise ValueError('MexCLI could not decode the project name call.')
    except (OSError, ValueError, subprocess.SubprocessError):
        wav.unlink(missing_ok=True)
        raise


def _fighter_roster(fighter, destination, work, left_out):
    """Export the installed m-ex fighter, then unpack the client's loose roster layout."""
    package = work / 'f.zip'
    package.unlink(missing_ok=True)
    try:
        with mexcli_lock:
            result = mexcli.commands.run(['export-fighter', fighter['project'], fighter['index'], package],
                                         check=False, timeout=120)
    except subprocess.TimeoutExpired as e:
        raise shelf.ShelfError(f"Exporting {fighter['name']} took too long.") from e
    except (OSError, subprocess.SubprocessError, UnicodeError) as e:
        raise shelf.ShelfError(f"Could not start the export for {fighter['name']}.") from e
    if result.returncode or not package.is_file():
        logger.warning('Fighter export failed for %s: %s', fighter['name'], (result.stderr or result.stdout).strip())
        raise shelf.ShelfError(f"Could not export {fighter['name']} from the project.")
    budget = new_budget(max_bytes=512 * 1024 * 1024, max_members=4096)
    with zipfile.ZipFile(package) as archive:
        _copy_fighter_files(archive, destination, budget)
        data = json.loads((destination / 'fighter.json').read_text(encoding='utf-8-sig'))
        # Loose rosters don't ship the project's series table, PNGs or models.
        if data.get('seriesID', SMASH_BROS) not in RETAIL_EMBLEMS:
            data['seriesID'] = SMASH_BROS
            (destination / 'fighter.json').write_text(json.dumps(data), encoding='utf-8')
        installed = fighter['row']
        data_files = data.get('files') or {}
        if data_files.get('fighterDataPath') != fighter['dat']:
            raise ValueError('The project fighter changed during export.')
        packages = {Path(name).stem.casefold(): name for name in archive.namelist()
                    if Path(name).suffix.lower() == '.zip'}
        if 'sound' in packages:
            sound = destination / 'sound'
            try:
                _prepare_fighter_sound(archive, packages['sound'], sound, budget)
            except unlocked_project.ARCHIVE_ERRORS + (KeyError, TypeError):
                shutil.rmtree(sound, ignore_errors=True)
                left_out.append(unlocked_project.omission(f"{fighter['name']} sounds",
                                                          "The fighter's sound pack could not be prepared."))
        try:
            with mexcli_lock:
                _prepare_fighter_name_call(fighter['project'].parent, installed, destination)
        except (OSError, ValueError, KeyError, TypeError, struct.error, subprocess.SubprocessError) as e:
            logger.warning('Could not prepare the name call for %s: %s', fighter['name'], e)
            left_out.append(unlocked_project.omission(f"{fighter['name']} name call",
                                                      'The project name call could not be prepared.'))
        for i, costume in enumerate(data.get('costumes', [])):
            filename = mod_sources.costume_path(costume)
            if not filename:
                raise ValueError(f'The project does not name costume {i + 1}’s file.')
            member = packages.get(Path(filename).stem.casefold())
            if member:
                with zipfile.ZipFile(BytesIO(archive.read(member))) as nested:
                    _copy_fighter_files(nested, destination, budget,
                                        {'csp.png': f'csp_{i}.png', 'stc.png': f'stc_{i}.png',
                                         'stock.png': f'stc_{i}.png'})
            if not (destination / Path(filename).name).is_file():
                raise ValueError(f'The project is missing costume {filename}.')
        if len(data.get('costumes', [])) != len(installed.get('costumes', [])):
            raise ValueError('The project costume list changed during export.')


def _validate_fighters(importer, destination, sources, left_out, changed):
    if not sources:
        return 0
    work = importer.work
    log = work / 'r.log'
    # The game publishes its roster when it enters the first mode, after the boot retraces.
    outcome, message = importer.call(
        '--hidden', '--frames', '60', '--fighters-dir', destination,
        '--sys-dir', client.sys_directory(importer.folder), '--user-dir', work / 'u',
        '--card-dir', work / 'gc', '--sysgen-data-dir', work,
        '--replay-dir', work / 'r', '--log-file', log,
        env={'MELEE_AGENT_COPY': '1'})
    if outcome == 'refused':
        raise shelf.ShelfError(f'Nucleus Unlocked could not start its fighter validation. {message}')
    if log.is_file():
        message += '\n' + log.read_text(encoding='utf-8', errors='replace')
    count = 0
    for ident, (source, roster, plugin) in sources.items():
        name = source['name']
        where = re.escape(ident)
        rejection = re.search(rf'roster: fighters[\\/]{where}[\\/]fighter\.json is not used \((.*)\)', message)
        accepted = re.search(rf'roster: [^\r\n]+ \(fighters[\\/]{where}\): \d+ files', message)
        plugin_name = re.escape(plugin.name)
        plugin_result = re.search(rf'\[plugin\] {plugin_name}: ([^\r\n]+)', message)
        linked = plugin_result and ' bytes of variables, file ' in plugin_result[1]
        if accepted and not rejection and linked:
            sound_report = re.findall(rf'sound: fighters[\\/]{where}: ([^\r\n]+)', message)
            if (roster / 'sound' / 'bank.ssm').is_file():
                if not any(line.startswith('its own bank is bank ') for line in sound_report):
                    reason = next((line for line in sound_report if "keeps its base fighter's sounds" in line),
                                  "Unlocked did not load the fighter's sound pack.")
                    left_out.append(unlocked_project.omission(f'{name} sounds', reason))
            if (roster / 'sound' / 'namecall.wav').is_file() and not any(
                    line.startswith('its name call is ') for line in sound_report):
                left_out.append(unlocked_project.omission(f'{name} name call',
                                                          'Unlocked did not load the project name call.'))
            if source['legacy_source']:
                changed.append(unlocked_project.omission(name, "Built from the Vault's current source."))
            count += 1
            continue
        disabled = next((line.strip() for line in message.splitlines()
                         if 'installed fighters and their plugins are not loaded' in line
                         or '[plugin] no fighter plugin is loaded:' in line), '')
        reason = rejection[1] if rejection else disabled or (
            plugin_result[1] if plugin_result and not linked else
            'Unlocked could not load the fighter.')
        left_out.append(unlocked_project.omission(name, reason))
        shutil.rmtree(roster)
        plugin.unlink(missing_ok=True)
    return count


def _build_fighters(job, fighters, folder, importer, kit, gcc, left_out, changed):
    if not fighters:
        return 0
    if not {APPROVE_PLUGIN, '--hidden', '--frames', '--fighters-dir'} <= importer.options:
        left_out.extend(unlocked_project.omission(row['name'], 'Update Unlocked to add custom fighters.')
                        for row in fighters)
        return 0
    destination = folder / shelf.FIGHTERS_DIR
    result = melee_unlocked.build_plugins(
        fighters, kit, gcc, destination, importer.work, job=job,
        progress=lambda fraction, text: job.progress(0.74 + fraction * 0.18, text))
    for row in result['failed']:
        logger.warning('Could not build %s: %s', row['name'], row['error'])
        reason = (mod_sources.CHANGED_SOURCE if row['error'] == mod_sources.CHANGED_SOURCE else
                  'The fighter could not be built from its C source.')
        left_out.append(unlocked_project.omission(row['name'], reason))
    left_out.extend(unlocked_project.omission(row['name'], row['reason']) for row in result['unconfirmed'])
    sources = {row['ident']: row for row in fighters}
    built_rosters = {}
    for built in result['built']:
        job.check_stop()
        ident = Path(built['file']).stem
        source = sources[ident]
        plugin = destination / built['file']
        roster = destination / ident
        try:
            roster.mkdir()
            _fighter_roster(source, roster, importer.work, left_out)
            outcome, message = importer.call(APPROVE_PLUGIN, plugin)
            if outcome == 'refused':
                raise ValueError(message)
        except unlocked_project.ARCHIVE_ERRORS as e:
            left_out.append(unlocked_project.omission(built['name'], str(e)))
            shutil.rmtree(roster, ignore_errors=True)
            plugin.unlink(missing_ok=True)
        else:
            built_rosters[ident] = (source, roster, plugin)
    kept = {row['file'] for row in result['built']}
    for plugin in destination.glob(f'*{melee_unlocked.PLUGIN_EXTENSION}'):
        if plugin.name not in kept:
            plugin.unlink()
    return _validate_fighters(importer, destination, built_rosters, left_out, changed)


def _settings(old, target):
    """Keep card data such as plugin approvals beside an empty catalog."""
    if old is None:
        return
    previous = shelf.project_profile(old)
    for path in previous.iterdir():
        if (path.name in {CATALOG_DIR, shelf.GAME_SETTINGS_FILE, shelf.SETTINGS_SESSION_FILE,
                          shelf.CONSUMED_SETTINGS_SESSION_FILE,
                          *session_settings.SHARED_FILES, *session_settings.SHARED_FOLDERS}
                or path.is_symlink() or path.is_junction()):
            continue
        if path.is_dir():
            shutil.copytree(path, target / path.name, symlinks=True)
        else:
            shutil.copyfile(path, target / path.name)


def _card_for(project):
    legacy = shelf.project_entry(os.path.normcase(str(project)))
    key = mod_sources.card_key(project, legacy['id'] if legacy else None)
    old = shelf.project_entry(key)
    if old is None:
        previous = shelf.find(key)
        if previous is not None and previous.get('origin', {}).get('kind') == shelf.PROJECT_KIND:
            old = previous
    return key, old


def source_project(entry, known=()):
    """The project file a card was exported from, or None. ``known`` is what the project picker lists.

    A project is recognized by the card id in its own folder, so a moved or renamed one is still found
    and a different project now at the saved location is not. The listed projects come before the saved
    location because moving the Nucleus data folder leaves a copy of the old one behind.
    """
    saved, project_key = entry.get('projectPath'), entry.get('projectKey')
    ids = [value for value in (entry['id'], project_key) if value]

    def matches(path):
        try:
            project = Path(path)
            return (project.suffix == '.mexproj' and project.is_absolute() and project.is_file()
                    and (mod_sources.card_id(project) in ids
                         or os.path.normcase(str(project.resolve())) == project_key))    # a card from before card ids
        except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
            return False

    listed = [saved, *known] if saved in known else known
    return next((path for path in (*listed, saved) if matches(path)), None)


def _run(job, *, project, location, project_key, old, mods, fighters, left_out, inventory, client_folder, iso,
         name, description, cover, kit, gcc):
    from core.config import MEXCLI_PATH
    from projects.install.test_build import PRISTINE_BASE_DIR

    ensure_closed()
    job.progress(0.0, 'Checking records against a clean project…')
    try:
        with pristine_base.open_base(
            iso, root=PRISTINE_BASE_DIR, mexcli=MEXCLI_PATH, should_stop=job.should_stop,
            progress=lambda _step, fraction, message: job.progress(0.09 * fraction, message),
        ) as (base, _):
            job.check_stop()
            inventory.report_metadata_changes(base / 'project.mexproj', left_out)
            inventory.report_unhandled(base, left_out)
    except pristine_base.BuildStopped as e:
        raise jobs.Cancelled() from e
    except (OSError, ValueError, RuntimeError) as e:
        logger.warning('Could not compare project metadata against a clean project', exc_info=True)
        raise shelf.ShelfError('Could not compare the project records with a clean Melee project.') from e
    job.check_stop()
    removed = inventory.removed_costumes
    if not (mods or fighters or removed):
        return {'name': name, 'leftOut': left_out, 'changed': [], 'empty': True}
    if client_folder is None:
        with managed.reserve_client():
            managed.settle()
            try:
                client_folder = launch.ready_client()
            except launch.PlayError as e:
                raise shelf.ShelfError(str(e), e.status) from e
        project_key, old = _card_for(project)
    ensure_closed()
    entry_id, folder = shelf.reserve(project_key if old is None else None)
    job.own('reserved', entry_id)
    profile = folder / shelf.PROJECT_PROFILE_DIR
    profile.mkdir()
    _settings(old, profile)
    changed = []
    work = adding.make_work()
    job.own('work', work.name)
    try:
        importer = Importer(client_folder, iso, profile / shelf.GAME_SETTINGS_FILE, work, job, cosmetics=bool(mods))
        replacements = {}
        count = _import_mods(job, importer, mods, left_out, changed, replacements)
        if removed or replacements:
            importer.catalog_root.mkdir(exist_ok=True)
            (importer.catalog_root / PROJECT_COSTUMES).write_text(
                json.dumps({'version': 1, 'removed': removed, 'replacements': replacements}), encoding='utf-8')
            importer.catalog()
            if not importer.project_costumes:
                raise shelf.ShelfError('Update Nucleus Unlocked before exporting costume replacements or removals.')
            left_out.extend(unlocked_project.omission(slot, reason)
                            for slot, reason in importer.refused_replacements.items())
            count += len(removed)
        count += _build_fighters(job, fighters, folder, importer, kit, gcc, left_out, changed)
        (profile / shelf.GAME_SETTINGS_FILE).unlink(missing_ok=True)
        if old is not None:
            session_settings.retain_card_settings(shelf.project_profile(old) / shelf.GAME_SETTINGS_FILE,
                                                  profile / shelf.GAME_SETTINGS_FILE)
    finally:
        _remove_work(job, work)
    job.check_stop()
    if count == 0:
        return {'name': name, 'leftOut': left_out, 'changed': changed, 'empty': True}
    entry = {'id': entry_id, 'name': name, 'description': description,
             'origin': {'kind': shelf.PROJECT_KIND}, 'projectKey': project_key, 'projectPath': location,
             'leftOut': left_out, 'changed': changed, 'disc': {'kind': 'retail'}, 'defaultTarget': shelf.TARGET_MU,
             'targets': {shelf.TARGET_MU: {'available': True}}}
    if cover is not None:
        shelf.write_cover(entry, cover)
        entry['cover'] = True
    if old is None:
        stored = shelf.add(entry, before_replace=job.begin_completion)
    else:
        job.own('retired', shelf.files_folder(old))
        stored, _ = shelf.replace(
            old['id'], entry, files=entry_id, description=description, name=name,
            keep_cover=cover is None, busy=ensure_closed, before_replace=job.begin_completion)
    job.release('reserved')
    job.progress(1.0, 'On your Unlocked shelf')
    return {'entryId': stored['id'], 'name': stored['name'], 'replaced': old is not None,
            'imported': count, 'leftOut': left_out, 'changed': changed}


def start(*, name=None, default_name=None, description=None, cover=None, kit=None, gcc=None):
    """Export the open project to its card. A card that exists keeps its name, description and cover unless a
    new one is given; ``default_name`` names a new card."""
    project = get_current_project_path()
    if project is None:
        raise shelf.ShelfError('Open a project first.')
    location = str(project)         # as the picker opened it: a mapped drive resolves to its network name
    project = Path(project).resolve()
    iso = launch.retail_iso()
    if iso is None:
        raise shelf.ShelfError(launch.no_iso_message())
    name = shelf.clean_text(name, shelf.MAX_NAME, field='name')
    default_name = shelf.clean_text(default_name, shelf.MAX_NAME, field='name') or project.stem[:shelf.MAX_NAME]
    keep_description = description is None
    description = shelf.clean_text(description, shelf.MAX_DESCRIPTION, field='description')
    ensure_closed()
    try:
        launch.check_retail_iso(iso)
        with mexcli_lock:
            mods, fighters, left_out, inventory = unlocked_project.collect(project, iso)
    except launch.PlayError as e:
        raise shelf.ShelfError(str(e), e.status) from e
    except (OSError, ValueError) as e:
        raise shelf.ShelfError('Could not read the installed project files.') from e
    with launch.exclusive_start(), managed.reserve_client():
        ensure_closed()
        # A downloaded managed version may have finished while the workspace
        # was being read. Pin the verified folder only after it settles.
        folder = None
        if mods or fighters:
            managed.settle()
            try:
                folder = launch.ready_client()
            except launch.PlayError as e:
                raise shelf.ShelfError(str(e), e.status) from e
        if fighters:
            try:
                if not client.platform().fighter_plugins:
                    raise melee_unlocked.MeleeUnlockedError("Unlocked can't load custom fighters on this platform.")
                kit_info = melee_unlocked.read_kit(kit)
                gcc = melee_unlocked.check_compiler(gcc)
                abi = (client.known_facts(folder) or {}).get('plugin_abi')
                if abi and abi != kit_info['abi']:
                    raise melee_unlocked.MeleeUnlockedError('The fighter kit does not match this version of Unlocked.')
            except melee_unlocked.MeleeUnlockedError as e:
                left_out.extend(unlocked_project.omission(row['name'], str(e)) for row in fighters)
                fighters = []
        project_key, old = None, None
        if mods or fighters:
            project_key, old = _card_for(project)
        replace = old['id'] if old else None
        name = name or (old['name'] if old else default_name)
        if old and keep_description:
            description = old.get('description', '')
        return jobs.start(adding.ADD_KIND, lambda job: _run(
            job, project=project, location=location, project_key=project_key, old=old, mods=mods, fighters=fighters,
            left_out=left_out, inventory=inventory,
            client_folder=folder, iso=iso, name=name, description=description, cover=cover, kit=kit, gcc=gcc),
            label=adding._label(name, replace),
            params=adding._job_params({'name': name, 'from': shelf.PROJECT_KIND}, replace), single=True)
