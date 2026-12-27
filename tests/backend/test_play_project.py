"""Project shelf export with a stand-in for the client's offline CLI."""
import json
import hashlib
from io import BytesIO
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import zipfile

import pytest
from PIL import Image

from tests.paths import BACKEND
from tests.backend.test_play_adding import _disc, _games, _wait, play
from tests.backend.test_vanilla_refs import build_mini_iso
from core import jobs, log_redaction
from play import crash_report, launch, managed, platforms, project, report, session_settings, shelf
from play.routes.play import play_bp
from core.stages import ALL_STAGES
from projects.install import melee_unlocked, mod_sources, unlocked_project
from projects.install.das import stadium_runtime_variant_name


CLI = r"""
import hashlib, io, json, sys, time, zipfile
from pathlib import Path
args = sys.argv[1:]
profile = Path(args[args.index('--settings-path') + 1]).parent
catalog = profile / 'CosmeticMods' / 'catalog.json'
mods = json.loads(catalog.read_text()) if catalog.is_file() else {}
if '--cosmetic-status' in args:
    failure = profile / 'startup-failure'
    if failure.is_file():
        print('startup: reading settings')
        if failure.read_text() == 'Timeout stage':
            time.sleep(30)
        sys.exit(1)
    print('timing: startup')
    print('profile enabled')
    if not Path(__file__).with_suffix('.old').is_file():
        print('project costumes 1')
    manifest = profile / 'CosmeticMods' / 'project-costumes.json'
    if manifest.is_file() and Path(__file__).with_suffix('.refuse-project-costume').is_file():
        assert 'PlFxOr.dat:1' in json.loads(manifest.read_text())['replacements']
        print('project costume refused plfxor.dat:1 | Its skeleton differs | retail will show.')
    for key, row in mods.items():
        mark = '*' if row['active'] else '-'
        print(f"{mark} {row['target']} | {row['name']} | {key} | {row['hash']}")
elif '--select-cosmetic' in args:
    key = args[args.index('--select-cosmetic') + 1]
    for other, row in mods.items():
        if row['target'] == mods[key]['target']:
            row['active'] = key == other
    catalog.write_text(json.dumps(mods))
elif '--approve-plugin' in args:
    pass
elif '--fighters-dir' in args:
    # The real client can exit successfully before entering the mode that publishes the roster.
    if int(args[args.index('--frames') + 1]) < 6:
        sys.exit(0)
    folder = Path(args[args.index('--fighters-dir') + 1])
    for fighter in folder.glob('*/fighter.json'):
        row = json.loads(fighter.read_text())
        ident = fighter.parent.name
        if row['name'] == 'Rejected fighter':
            print(f'roster: fighters/{ident}/fighter.json is not used (invalid animation table)')
        else:
            sound = fighter.parent / 'sound'
            if sound.is_dir():
                assert (sound / 'bank.ssm').read_bytes() == b'project sound'
                assert (sound / 'scripts.sem').read_bytes() == b'project scripts'
                assert json.loads((sound / 'sound.json').read_text())['groupFlags'] == 4
                print(f"sound: fighters/{ident}: its own bank is bank 64 (custom.ssm)")
                if row.get('announcerCall'):
                    assert (sound / 'namecall.wav').read_bytes() == b'project name call'
                    print(f"sound: fighters/{ident}: its name call is 510054 (custom name)")
            assert (fighter.parent / 'PlCcGr.dat').read_bytes() == b'project-added costume'
            print(f"roster: {row['name']} (fighters/{ident}): 3 files, 3 added to the disc")
            print(f"[plugin] {ident}.mufighter: {row['name']} (Cc) at 81000000, 0 bytes of variables, file 00000000")
else:
    source = Path(args[args.index('--import-cosmetic') + 1])
    stadium_base = None
    assert Path(args[args.index('--iso') + 1]).name == 'Melee.iso'
    assert '--no-dialogs' in args
    assert len(source.name) <= 44
    assert source.parent.parent.name == 'play', source
    with zipfile.ZipFile(source) as archive:
        if 'metadata.json' in archive.namelist():
            records = next(iter(json.loads(archive.read('metadata.json'))['characters'].values()))['skins']
            if len(records) == 2:
                assert records[0]['paired_nana_id'] == records[1]['id']
                assert records[1]['paired_popo_id'] == records[0]['id']
            entries = []
            for row in records:
                with zipfile.ZipFile(io.BytesIO(archive.read(row['filename']))) as nested:
                    target = nested.namelist()[0]
                    entries.append((target, nested.read(target), row['id'], row['color'], row['filename'][:-4]))
        elif source.name == 'v.zip':
            manifest = json.loads(archive.read('mod.json'))
            skin = next(row for row in mods.values() if row['active'] and row['target'] == manifest['slot'] + '.dat')
            skin['voice'] = archive.read(next(name for name in archive.namelist() if name.endswith('.ssm'))).decode()
            entries = []
        else:
            entries = [(name, archive.read(name), source.stem, source.stem, '')
                       for name in archive.namelist() if name.endswith(('.dat', '.usd', '.png'))
                       and name != 'screenshot_0.png']
            targets = {entry[0] for entry in entries}
            forms = {f'GrPs{i}.dat' for i in range(1, 5)}
            if targets & forms:
                base, = targets - forms
                assert base in {'GrPs.dat', 'GrPs.usd'} and forms <= targets
                stadium_base = base
        for target, data, ident, name, prefix in entries:
            if name == 'Refused skin':
                print('gecko: routine startup', file=sys.stderr)
                if Path(__file__).with_suffix('.noisy').is_file():
                    print('startup: reading settings')
                print('The skin has an invalid joint table.')
                sys.exit(1)
            if name in {'Unfinished stage', 'Timeout stage'}:
                assert mods, 'a previous import should have succeeded'
                (profile / 'startup-failure').write_text(name)
                print('startup: reading settings')
                sys.exit(1)
            if name in {'Slow skin', 'Second stage'}:
                assert mods, 'a previous import should have succeeded'
                (profile / 'import-running').write_text(str(__import__('os').getpid()))
                time.sleep(30)
            if name == 'Crash skin':
                sys.exit(70)
            digest = hashlib.sha256(data).hexdigest()
            key = hashlib.sha256(f'{ident}/{digest}'.encode()).hexdigest()
            active = not any(row['target'] == target for row in mods.values())
            pictures = {m: archive.read(m).hex() for m in archive.namelist()
                        if (m.startswith(prefix + '_') and m.endswith('.png')) or m == 'screenshot_0.png'}
            mods[key] = {'name': name, 'target': target, 'hash': digest, 'active': active, 'pictures': pictures}
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(json.dumps(mods))
    if stadium_base:
        stadium = {row['target']: key for key, row in mods.items() if row['name'] == source.stem}
        groups = {stadium[stadium_base]: [stadium[f'GrPs{i}.dat'] for i in range(1, 5)]}
        (catalog.parent / 'state.json').write_text(json.dumps({'profile': {'stadium_sets': groups}}))

"""


def _json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')


@pytest.fixture
def workspace(play, tmp_path, monkeypatch, request):
    from flask import Flask
    from core import config
    from projects.install import test_build

    folder = tmp_path / 'project'
    if request.node.name.endswith('deep_project_path'):
        folder = folder.joinpath(*(['deep folder with spaces'] * 7))
    project_file = folder / 'Test.mexproj'
    current = [project_file]
    files = project_file.parent / 'files'
    vault = tmp_path / 'vault'
    iso = _disc(tmp_path / 'Melee.iso')
    monkeypatch.setattr(config, 'STORAGE_PATH', vault)
    monkeypatch.setattr(config, 'CUSTOM_CHARACTERS_PATH', vault / 'custom_characters')
    monkeypatch.setattr(launch, 'retail_iso', lambda: iso)
    monkeypatch.setattr(launch, 'check_retail_iso', lambda _iso: None)
    monkeypatch.setattr(launch, 'ready_client', lambda **_kwargs: tmp_path)
    monkeypatch.setattr(project, 'get_current_project_path', lambda: current[0])
    monkeypatch.setattr(project, '_client_process_running', lambda: False)
    runner = tmp_path / 'standin.py'
    runner.write_text(CLI, encoding='utf-8')
    vanilla = tmp_path / 'vanilla/project.mexproj'
    monkeypatch.setattr(config, 'MEXCLI_PATH', tmp_path / 'mexcli')
    monkeypatch.setattr(test_build, 'PRISTINE_BASE_DIR', tmp_path / 'pristine-base')
    monkeypatch.setattr(project.pristine_base, '_run_create',
                        lambda _exe, _iso, dest, *_args: shutil.copytree(vanilla.parent, dest))
    monkeypatch.setattr(project.client, 'executable', lambda *_args, **_kwargs: runner)
    monkeypatch.setattr(project.client, 'mentions', lambda _exe, options: frozenset(options))
    monkeypatch.setattr(project, 'subprocess', SimpleNamespace(
        Popen=lambda args, **kwargs: subprocess.Popen([sys.executable, *args], **kwargs),
        DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired, SubprocessError=subprocess.SubprocessError))
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    web = app.test_client()

    def export(name='Test game'):
        return web.post('/api/play/shelf/add', json={'project': 'current', 'name': name},
                        headers={'X-Nucleus-UI-Key': 'window-only-key'})

    _json(project_file, {'fighterSaveMap': {'filePaths': []}})
    _json(vanilla, {'fighterSaveMap': {'filePaths': []}})
    return SimpleNamespace(project=project_file, files=files, vault=vault, iso=iso,
                           export=export, web=web, current=current, vanilla=vanilla, runner=runner)


def add_mod(ws, folder, name, member, content):
    archive = ws.vault / folder / (name + '.zip')
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, 'w') as zf:
        zf.writestr(member, content)


def _costume(character, color, marker):
    root = f'Ply{character}5K{color if color != "Nr" else ""}_Share_joint'.encode() + b'\0'
    body = marker.ljust(8, b' ')
    table = struct.pack('>2I', 0, 0)
    size = 32 + len(body) + len(table) + len(root)
    return struct.pack('>5I12x', size, len(body), 0, 1, 0) + body + table + root


def setup_mods(ws, monkeypatch):
    _json(ws.project, {'fighterSaveMap': {'filePaths': ['fox.json', 'popo.json', 'nana.json']},
                       'menuPlaylist': {'entries': [{'musicID': 1, 'chanceToPlay': 75},
                                                    {'musicID': 0, 'chanceToPlay': 25}]}})
    for key, fighter, costumes in (
        ('fox', 'Fox', [
            ('Green skin', 'PlFxOr.dat', _costume('Fox', 'Gr', b'fox 1')),
            ('Green variant', 'PlFxGr1.dat', _costume('Fox', 'Gr', b'fox 1')),
            ('Refused skin', 'PlFxLa.dat', _costume('Fox', 'La', b'fox 3')),
            ('Missing skin', 'PlFxNr.dat', None),
        ]),
        ('popo', 'Ice Climbers', [('Popo skin', 'PlPpNr.dat', _costume('Popo', 'Nr', b'popo'))]),
        ('nana', 'Nana', [('Nana skin', 'PlNnNr.dat', _costume('Nana', 'Nr', b'nana'))]),
    ):
        rows = []
        ws.files.mkdir(exist_ok=True)
        for index, (name, filename, content) in enumerate(costumes):
            row = {'name': name, 'file': {'fileName': filename}}
            if key == 'fox' and index < 2:
                row['csp'] = f'csp/fox{index}'
                row['icon'] = f'stock/fox{index}'
                row['voiceBank'] = f'voice{index}.ssm'
                for directory in ('csp', 'stock'):
                    pic = ws.project.parent / f'assets/{directory}/fox{index}.png'
                    pic.parent.mkdir(parents=True, exist_ok=True)
                    pic.write_bytes(f'{directory} project {index}'.encode())
                (ws.files / f'voice{index}.ssm').write_text(f'voice project {index}')
            rows.append(row)
            if content is not None:
                (ws.files / filename).write_bytes(content)
        _json(ws.project.parent / f'data/fighters/{key}.json', {'name': fighter, 'costumes': rows})
    (ws.files / 'GrOp').mkdir()
    (ws.files / 'GrOp' / 'Stage skin.dat').write_bytes(b'stage')
    (ws.files / 'GrPs/Stadium with forms').mkdir(parents=True)
    (ws.files / 'GrPs/Stadium with forms.usd').write_bytes(b'base')
    for i in range(1, 5):
        (ws.files / f'GrPs/Stadium with forms/GrPs{i}.dat').write_bytes(f'form {i}'.encode())
    (ws.files / 'IfAll.usd').write_bytes(b'modified HUD')
    (ws.files / 'codes.ini').write_text('$!A camera patch [Tester]\n04000000 60000000\n', encoding='utf-8')
    (ws.files / 'audio').mkdir()
    (ws.files / 'audio/a.hps').write_bytes(b'new song')
    _json(ws.project.parent / 'data/music.json', [
        {'name': 'Menu'}, {'name': 'Menu (Alternate)'}, {'name': 'Menu song', 'fileName': 'a.hps'}])
    shutil.copytree(ws.project.parent / 'data', ws.vanilla.parent / 'data')
    shutil.copyfile(ws.project, ws.vanilla)
    clean = json.loads(ws.vanilla.read_text())
    clean['menuPlaylist']['entries'] = [{'musicID': 0, 'chanceToPlay': 75}, {'musicID': 1, 'chanceToPlay': 25}]
    _json(ws.vanilla, clean)
    _json(ws.project.parent / 'nucleus_menus.json', {'installed': {'css:background': {'name': 'Blue menus'}}})
    add_mod(ws, 'Fox', 'Green skin', 'PlFxGr.dat', b'this Vault revision changed')
    monkeypatch.setattr(unlocked_project, 'load_metadata', lambda **_: {
        'characters': {'Fox': {'skins': [
            {'id': 'Green skin', 'color': 'Vault revision', 'costume_code': 'PlFxGr'},
        ]}}})


def export_result(ws, name='Test game'):
    answer = ws.export(name)
    assert answer.status_code == 200, answer.json
    job = _wait(answer.json['job_id'])
    assert job['status'] == 'done', job
    return job['result']


def _client_calls(monkeypatch):
    calls = []
    popen = project.subprocess.Popen

    def record(args, **kwargs):
        calls.append(list(args))
        return popen(args, **kwargs)

    monkeypatch.setattr(project.subprocess, 'Popen', record)
    return calls


@pytest.mark.parametrize('explicit_replacement', [False, True])
def test_export_imports_costumes_pairs_and_stages_and_lists_every_omission(workspace, monkeypatch, explicit_replacement):
    setup_mods(workspace, monkeypatch)
    if explicit_replacement:
        record = workspace.project.parent / 'data/fighters/fox.json'
        fighter = json.loads(record.read_text())
        row = fighter['costumes'][0]
        row['replacesVanillaFile'] = row['file']['fileName']
        row['file']['fileName'] = 'PlFxOr_001.dat'
        (workspace.files / row['replacesVanillaFile']).rename(workspace.files / row['file']['fileName'])
        _json(record, fighter)
        workspace.runner.with_suffix('.noisy').touch()
    calls = _client_calls(monkeypatch)
    result = export_result(workspace)
    assert result['imported'] == 5
    entry = shelf.get(result['entryId'])
    profile = shelf.project_profile(entry)
    catalog = json.loads((profile / 'CosmeticMods/catalog.json').read_text())
    assert len(catalog) == 10
    rows = {row['name']: row for row in catalog.values()}
    assert rows['Green skin']['active'] and not rows['Green variant']['active']
    assert rows['Green skin']['hash'] == rows['Green variant']['hash']
    for i, name in enumerate(('Green skin', 'Green variant')):
        assert bytes.fromhex(rows[name]['pictures']['s0_csp.png']) == f'csp project {i}'.encode()
        assert bytes.fromhex(rows[name]['pictures']['s0_stc.png']) == f'stock project {i}'.encode()
        assert rows[name]['voice'] == f'voice project {i}'
    assert result['changed'] == []
    manifest = json.loads((profile / 'CosmeticMods' / project.PROJECT_COSTUMES).read_text())
    ids = {row['name']: key for key, row in catalog.items()}
    assert manifest == {'version': 1, 'removed': {}, 'replacements': {
        'PlFxOr.dat:1': ids['Green skin'], 'PlPpNr.dat:0': ids['Popo skin'], 'PlNnNr.dat:0': ids['Nana skin']}}
    assert shelf.public(entry)['changed'] == result['changed']
    assert entry['disc'] == {'kind': 'retail'}
    omitted = {row['name']: row['reason'] for row in result['leftOut']}
    assert set(omitted) == {'A camera patch', 'Refused skin', 'Menu song', 'Blue menus',
                            'Menu playlist', 'IfAll.usd', 'Fox — Missing skin'}
    assert {row['target'] for row in catalog.values() if row['name'] == 'Stadium with forms'} == {
        'GrPs.usd', *(f'GrPs{i}.dat' for i in range(1, 5))}
    assert omitted['Refused skin'] == 'The skin has an invalid joint table.'
    flags = calls[0][:-1]
    # Initial catalog, five successful imports, one refusal probe, final selection, and manifest validation.
    checks = [args for args in calls if project.STATUS in args]
    assert checks == [[*flags, project.STATUS]] * 9
    assert shelf.public(entry)['leftOut'] == result['leftOut']
    command = launch.plan(entry, check_update=True)
    assert command.args[command.args.index('--iso') + 1] == str(workspace.iso)
    assert command.args[command.args.index('--settings-path') + 1] == str(shelf.project_profile(entry) / shelf.GAME_SETTINGS_FILE)
    assert not any(arg.startswith('--mod-') for arg in command.args)


def test_export_lists_replacement_refused_by_client(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    workspace.runner.with_suffix('.refuse-project-costume').touch()

    result = export_result(workspace)
    entry = shelf.get(result['entryId'])
    assert {'name': 'plfxor.dat:1', 'reason': 'Its skeleton differs | retail will show.'} in result['leftOut']
    assert shelf.public(entry)['leftOut'] == result['leftOut']


@pytest.mark.parametrize('identified', [True, False])
def test_shared_costume_model_needs_original_slot_to_export_removal(workspace, identified):
    ws = workspace
    filename = 'PlGwNr.dat'
    retail = _costume('Gamewatch', 'Nr', b'retail')
    build_mini_iso(ws.iso, {filename: retail})
    image = bytearray(ws.iso.read_bytes())
    struct.pack_into('>I', image, 0x1000 + 12 + 8, 2)
    ws.iso.write_bytes(image)
    for save, indices in ((ws.vanilla, range(4)), (ws.project, [0, 2, 3])):
        rows = [{'name': 'Costume', 'file': {'fileName': filename}} for _ in indices]
        if identified or save == ws.vanilla:
            for row, slot in zip(rows, indices):
                row['file']['visibilityIndex'] = slot
        _json(save, {'fighterSaveMap': {'filePaths': ['watch.json']}})
        _json(save.parent / 'data/fighters/watch.json', {'name': 'Mr. Game & Watch', 'costumes': rows})
        dat = save.parent / 'files' / filename
        dat.parent.mkdir(exist_ok=True)
        dat.write_bytes(retail)

    result = export_result(ws)
    if identified:
        manifest = shelf.project_profile(shelf.get(result['entryId'])) / 'CosmeticMods' / project.PROJECT_COSTUMES
        assert json.loads(manifest.read_text())['removed'] == {'PlGwNr.dat': 2}
        assert result['leftOut'] == []
    else:
        assert 'entryId' not in result
        assert result['leftOut'] == [{
            'name': 'Mr. Game & Watch — costume order and removals',
            'reason': 'The original retail color cannot be identified for a shared costume file.',
        }]


def test_costume_removals_export_without_importing_a_skin(workspace):
    ws = workspace
    rows = {
        'fox.json': ('Fox', ['PlFxNr.dat', 'PlFxOr.dat', 'PlFxLa.dat', 'PlFxGr.dat'], [3, 0, 1]),
        'popo.json': ('Ice Climbers', ['PlPpNr.dat', 'PlPpGr.dat'], [1]),
        'nana.json': ('Nana', ['PlNnNr.dat', 'PlNnYe.dat'], [1]),
        'marth.json': ('Marth', ['PlMsNr.dat'], []),
    }
    files = {file: b'retail ' + file.encode() for _, lineup, _ in rows.values() for file in lineup}
    build_mini_iso(ws.iso, files)
    image = bytearray(ws.iso.read_bytes())
    struct.pack_into('>I', image, 0x1000 + 12 + 8, 2)  # All costumes live at the FST root.
    ws.iso.write_bytes(image)
    for save in (ws.project, ws.vanilla):
        _json(save, {'fighterSaveMap': {'filePaths': list(rows)}})
        for key, (name, lineup, kept) in rows.items():
            costs = [{'file': {'fileName': lineup[i]}}
                     for i in (kept if save == ws.project else range(len(lineup)))]
            _json(save.parent / 'data/fighters' / key, {'name': name, 'costumes': costs})
            for cost in costs:
                filename = cost['file']['fileName']
                path = save.parent / 'files' / filename
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(files[filename])

    result = export_result(ws)
    profile = shelf.project_profile(shelf.get(result['entryId']))
    manifest = json.loads((profile / 'CosmeticMods' / project.PROJECT_COSTUMES).read_text())
    assert manifest == {'version': 1, 'removed': {'PlFxNr.dat': 4, 'PlPpNr.dat': 1, 'PlMsNr.dat': 1},
                        'replacements': {}}
    assert not (profile / 'CosmeticMods/catalog.json').exists()
    # Reordering the surviving rows is still outside the retail numbering contract.
    assert {item['name'] for item in result['leftOut']} == {'data/fighters/fox.json'}

    ws.runner.with_suffix('.old').touch()
    reply = ws.export()
    job = _wait(reply.json['job_id'])
    assert job['status'] == 'failed'
    assert 'Update Nucleus Unlocked' in job['error']
    assert (profile / 'CosmeticMods' / project.PROJECT_COSTUMES).is_file()


def test_export_packages_each_stage_skin_with_its_base_preview(workspace, monkeypatch):
    ws = workspace
    stadium_name = 'A Stadium skin with a shortened filename'
    stadium_stem = stadium_runtime_variant_name(f'{stadium_name}(R)')
    (ws.files / 'GrPs' / stadium_stem).mkdir(parents=True)
    (ws.files / 'GrPs' / f'{stadium_stem}.dat').write_bytes(b'stadium base')
    for index in range(1, 5):
        (ws.files / 'GrPs' / stadium_stem / f'GrPs{index}.dat').write_bytes(f'form {index}'.encode())
    (ws.files / 'GrOp').mkdir()
    (ws.files / 'GrOp/Local Stage.dat').write_bytes(b'local stage')
    (ws.files / 'GrOp/Vault Stage.dat').write_bytes(b'vault stage')
    (ws.files / 'GrCn.dat').write_bytes(b'root slot stage')

    stadium, dreamland, corneria = [ALL_STAGES[code]['folder'] for code in ('GrPs', 'GrOp', 'GrCn')]
    monkeypatch.setattr(unlocked_project, 'load_metadata', lambda **_: {'stages': {
        stadium: {'variants': [{'id': 'stadium-base', 'name': stadium_name}]},
        dreamland: {'variants': [{'id': 'vault-stage', 'name': 'Vault Stage'}]},
    }})
    for folder in (stadium, dreamland, corneria):
        (ws.vault / 'das' / folder).mkdir(parents=True)
    Image.new('RGB', (64, 32), (255, 0, 0)).save(ws.vault / 'das' / stadium / 'stadium-base_screenshot.png')
    Image.new('RGB', (64, 32), (0, 0, 0)).save(ws.files / 'GrPs' / stadium_stem / 'GrPs1_screenshot.png')
    Image.new('RGB', (64, 32), (0, 255, 0)).save(ws.files / 'GrOp/Local Stage_screenshot.png')
    vault_shot = ws.vault / 'das' / dreamland / 'vault-stage_screenshot.jpg'
    Image.new('RGB', (2048, 1024), (0, 0, 255)).save(vault_shot)
    with Image.open(vault_shot) as image:
        vault_pixel = image.getpixel((0, 0))
    archived_shot = BytesIO()
    Image.new('RGB', (64, 32), (255, 255, 0)).save(archived_shot, format='PNG')
    with zipfile.ZipFile(ws.vault / 'das' / corneria / 'other-stage.zip', 'w') as archive:
        archive.writestr('GrCn.dat', b'different skin!')
    with zipfile.ZipFile(ws.vault / 'das' / corneria / 'slot-replacement.zip', 'w') as archive:
        archive.writestr('GrCn.dat', b'root slot stage')
        archive.writestr('screenshot_0.png', archived_shot.getvalue())
    Image.new('RGB', (64, 32), (0, 0, 0)).save(ws.vault / 'das' / corneria / 'other-stage_screenshot.png')

    result = export_result(ws)
    assert result['imported'] == 4
    assert 'files/GrOp/Local Stage_screenshot.png' not in {row['name'] for row in result['leftOut']}
    profile = shelf.project_profile(shelf.get(result['entryId']))
    catalog = json.loads((profile / 'CosmeticMods/catalog.json').read_text())
    expected = {
        'GrPs.dat': ((64, 32), (255, 0, 0)),
        **{f'GrPs{i}.dat': ((64, 32), (255, 0, 0)) for i in range(1, 5)},
        'GrOp.dat': ((64, 32), (0, 255, 0)),
        'GrCn.dat': ((64, 32), (255, 255, 0)),
    }
    assert len(catalog) == 8
    for row in catalog.values():
        size, pixel = ((1024, 512), vault_pixel) if row['name'] == 'Vault Stage' else expected[row['target']]
        picture = bytes.fromhex(row['pictures']['screenshot_0.png'])
        with Image.open(BytesIO(picture)) as image:
            assert image.format == 'PNG'
            assert image.size == size
            assert image.getpixel((0, 0)) == (*pixel, 255)


@pytest.mark.parametrize('edit', ['none', 'menu mod', 'Nana team', 'other menu', 'Falcon Japanese', 'shared model art'])
def test_carried_mods_only_list_changes_that_could_not_be_carried(workspace, monkeypatch, edit):
    ws = workspace
    generated = ('GmRst.usd', 'IfAll.usd', 'mexSelectChr.dat', 'MnSlChr.usd', 'MnSlMap.usd')
    original = {
        'old_kb.hps': b'retail track',
        'PlCaRe.dat': _costume('Captain', 'Re', b'JP red'),
        'PlCaRe.usd': _costume('Captain', 'Re', b'US red'),
        'PlFxNr.dat': _costume('Fox', 'Nr', b'fox'),
        'PlGwNr.dat': _costume('Gamewatch', 'Nr', b'watch'),
        'MnMain.usd': b'retail menu',
    }
    build_mini_iso(ws.iso, original)
    image = bytearray(ws.iso.read_bytes())
    # End the synthetic FST's audio directory after its first (music) entry.
    struct.pack_into('>I', image, 0x1000 + 12 + 8, 3)
    ws.iso.write_bytes(image)

    fox = {'name': 'Fox', 'costumes': [{'name': 'Normal', 'file': {'fileName': 'PlFxNr.dat'}}]}
    nana = {'name': 'Nana', 'redCostumeIndex': 1, 'blueCostumeIndex': 2, 'greenCostumeIndex': 3}
    falcon = {'name': 'C. Falcon', 'costumes': [{'name': 'Red', 'file': {'fileName': 'PlCaRe.'}}]}
    watch = {'name': 'Mr. Game & Watch', 'costumes': [
        {'name': 'Normal', 'file': {'fileName': 'PlGwNr.dat', 'visibilityIndex': index}}
        for index in range(4)
    ]}
    rows = {'fox.json': fox, 'nana.json': nana, 'falcon.json': falcon, 'watch.json': watch}
    for project_file in (ws.vanilla, ws.project):
        root = project_file.parent
        _json(project_file, {'fighterSaveMap': {'filePaths': list(rows)}, 'stageSaveMap': {'filePaths': ['028.json']}})
        for filename, row in rows.items():
            _json(root / 'data/fighters' / filename, row)
        _json(root / 'data/stages/028.json', {'name': 'Dream Land', 'fileName': 'GrOp.dat', 'playlist': {'entries': []}})
        _json(root / 'data/music.json', [{'name': 'Dream Land', 'fileName': 'old_kb.hps'}])
        (root / 'files/audio').mkdir(parents=True)
        for filename, contents in original.items():
            path = root / 'files' / ('audio' if filename.endswith('.hps') else '') / filename
            path.write_bytes(contents)
        for filename in generated:
            (root / 'files' / filename).write_bytes(b'generated by clean m-ex')

    costume = {'name': 'Green Fox', 'file': {'fileName': 'PlFxGr1.dat'}, 'csp': 'csp/new'}
    _json(ws.project.parent / 'data/fighters/fox.json', {**fox, 'costumes': [*fox['costumes'], costume]})
    picture = ws.project.parent / 'assets/csp/new.png'
    picture.parent.mkdir(parents=True)
    picture.write_bytes(b'installed portrait')
    (ws.files / 'PlFxGr1.dat').write_bytes(_costume('Fox', 'Gr', b'new fox'))
    (ws.files / 'GrOp').mkdir()
    (ws.files / 'GrOp' / 'Stage skin.dat').write_bytes(b'stage skin')
    for filename in generated:
        (ws.files / filename).write_bytes(b'regenerated after installing the costume and stage')

    expected = []
    if edit == 'menu mod':
        from core import state
        from vault.menus.installed import record_installed_menu_mod

        (ws.files / 'IfAll.usd').write_bytes(b'installed custom HUD')
        monkeypatch.setattr(state, 'get_current_project_path', lambda: ws.project)
        assert record_installed_menu_mod('hud:percent_font', 'percent_font', {'name': 'Custom HUD'})
        expected = ['Custom HUD']
    elif edit == 'Nana team':
        _json(ws.project.parent / 'data/fighters/nana.json', {**nana, 'redCostumeIndex': 0})
        expected = ['Nana — red team costume']
    elif edit == 'other menu':
        (ws.files / 'MnMain.usd').write_bytes(b'edited main menu')
        expected = ['MnMain.usd']
    elif edit == 'Falcon Japanese':
        (ws.files / 'PlCaRe.dat').write_bytes(_costume('Captain', 'Re', b'new red'))
    elif edit == 'shared model art':
        watch['costumes'][0]['csp'] = 'csp/watch-new'
        _json(ws.project.parent / 'data/fighters/watch.json', watch)
        picture.with_name('watch-new.png').write_bytes(b'custom Game & Watch portrait')

    result = export_result(ws)
    assert [row['name'] for row in result['leftOut']] == expected
    assert result['changed'] == []
    assert result['imported'] == (3 if edit in {'Falcon Japanese', 'shared model art'} else 2)
    entry = shelf.get(result['entryId'])
    assert shelf.public(entry)['leftOut'] == result['leftOut']
    catalog = json.loads((shelf.project_profile(entry) / 'CosmeticMods/catalog.json').read_text())
    expected_mods = {'Green Fox', 'Stage skin'}
    if edit == 'Falcon Japanese':
        expected_mods.add('Red')
    elif edit == 'shared model art':
        expected_mods.add('m')  # The test client names standalone portrait ZIPs by archive stem.
    assert {row['name'] for row in catalog.values()} == expected_mods


def test_every_inventory_item_is_imported_or_listed(workspace, monkeypatch):
    build_mini_iso(workspace.iso, {'fox.ssm': b'vanilla', 'kept.dat': b'original'})
    ws = workspace
    _json(ws.project, {'fighterSaveMap': {'filePaths': ['fox.json']},
                       'menuPlaylist': {'entries': []}})
    fox = ws.project.parent / 'data/fighters/fox.json'
    _json(fox, {'name': 'Fox', 'redCostumeIndex': 2, 'blueCostumeIndex': 2, 'greenCostumeIndex': 3})
    _json(ws.vanilla, {'fighterSaveMap': {'filePaths': ['fox.json']},
                       'menuPlaylist': {'entries': [{'musicID': 0, 'chanceToPlay': 75}]}})
    _json(ws.vanilla.parent / 'data/fighters/fox.json', {**json.loads(fox.read_text()), 'redCostumeIndex': 1})
    stage = 'data/stages/002.json'
    for mexproj, filename in ((ws.vanilla, 'GrOp.dat'), (ws.project, 'GrNew.dat')):
        _json(mexproj.parent / stage, {'name': 'Dream Land', 'fileName': filename})
        generated = mexproj.parent / 'assets/generated.tex'
        generated.parent.mkdir()
        generated.write_bytes(b'same generated vanilla asset')
    payloads = {
        'GrOp/A.dat': b'stage',
        'GrOp/B (X).dat': b'stage',
        'audio/fox.ssm': b'changed',
        'audio/kept.dat': b'original',
        'new-format/content.new': b'new game content',
    }
    for name, body in payloads.items():
        path = ws.files / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    checked = []

    class CheckedInventory(unlocked_project.Inventory):
        def __init__(self, project, disc):
            super().__init__(project, disc)
            checked.append(self)

    monkeypatch.setattr(unlocked_project, 'Inventory', CheckedInventory)
    result = export_result(ws)
    inventory, = checked
    entry = shelf.get(result['entryId'])
    catalog = json.loads((shelf.project_profile(entry) / 'CosmeticMods/catalog.json').read_text())
    hashes = {row['hash'] for row in catalog.values()}
    imported = {f'files/{name}' for name, body in payloads.items()
                if hashlib.sha256(body).hexdigest() in hashes}
    listed = {row['name'] for row in result['leftOut'] + result['changed']}
    assert set(inventory.entries) == {
        'files/GrOp/A.dat', 'files/GrOp/B (X).dat', 'files/GrOp/B (X).dat#button',
        'files/audio/fox.ssm', 'files/new-format/content.new', 'data/fighters/fox.json#red',
        'menu#playlist', stage,
    }
    assert set(inventory.entries) == imported | {key for key, label in inventory.entries.items() if label in listed}
    assert listed == {'B stage button (X)', 'files/audio/fox.ssm', 'files/new-format/content.new',
                      'Fox — red team costume', 'Menu playlist', stage}


def test_metadata_only_export_lists_changed_added_and_removed_records(workspace, monkeypatch):
    ws = workspace
    stage = {'name': 'Dream Land N64', 'fileName': 'GrOp.dat', 'playlist': {'entries': []}}
    for mexproj in (ws.project, ws.vanilla):
        _json(mexproj, {'build': {'name': mexproj.stem}, 'stageSaveMap': {'filePaths': ['002.json']}})
        _json(mexproj.parent / 'data/stages/002.json', stage)
        _json(mexproj.parent / 'data/stages/003.json', {'name': 'Yoshi’s Story', 'fileName': 'GrSt.dat'})
        _json(mexproj.parent / 'data/css.json', {'layout': [1, 2, 3]})
    _json(ws.project.parent / 'data/stages/002.json', {**stage, 'fileName': 'GrNew.dat'})
    _json(ws.project.parent / 'data/css.json', {'layout': [2, 1, 3]})
    _json(ws.project.parent / 'data/custom.json', {'type': 'unhandled'})
    _json(ws.vanilla.parent / 'data/sounds/001.json', {'name': 'removed'})

    def no_client(**_kwargs):
        pytest.fail('Metadata-only export must not open the client')

    monkeypatch.setattr(launch, 'ready_client', no_client)
    result = export_result(ws)
    assert result['empty']
    assert {row['name'] for row in result['leftOut']} == {
        'data/stages/002.json', 'data/css.json', 'data/custom.json', 'data/sounds/001.json',
    }


def test_reexport_rebuilds_the_catalog_and_keeps_saves_replays_and_settings(workspace, monkeypatch, play):
    setup_mods(workspace, monkeypatch)
    first = export_result(workspace)
    entry = shelf.get(first['entryId'])
    assert json.loads((workspace.project.parent / mod_sources.RECORD).read_text())['cardId'] == entry['id']
    data = shelf.data_dir(entry)
    for filename in ('User/GC/CardA/save', 'Replays/match.slp'):
        path = data / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'player data')
    shared = shelf.game_settings_file()
    shared.write_text('fullscreen 1\n')
    launch._session_settings(entry['id'], starting=True)
    local = shelf.project_profile(entry) / shelf.GAME_SETTINGS_FILE
    assert local.read_text() == 'fullscreen 1\n'
    local.write_text('fullscreen 0\n')
    launch._session_settings(entry['id'])
    assert shared.read_text() == 'fullscreen 0\n'
    moved = workspace.project.parent.with_name('renamed folder')
    workspace.project.parent.rename(moved)
    workspace.current[0] = moved / 'Renamed.mexproj'
    (moved / workspace.project.name).rename(workspace.current[0])
    (moved / 'files/GrOp/Stage skin.dat').unlink()
    second = export_result(workspace, 'New name')
    assert second['entryId'] == first['entryId']
    assert second['replaced'] and second['name'] == 'New name'
    assert len(_games(play)) == 1
    new = shelf.get(first['entryId'])
    assert shared.read_text() == 'fullscreen 0\n'
    assert all((data / filename).read_bytes() == b'player data'
               for filename in ('User/GC/CardA/save', 'Replays/match.slp'))
    assert 'Stage skin' not in (shelf.project_profile(new) / 'CosmeticMods/catalog.json').read_text()
    assert shelf.project_entry(new['projectKey'])['name'] == 'New name'


def _source(ws, entry_id, *known):
    answer = ws.web.post(f'/api/play/shelf/{entry_id}/project', json={'known': [str(path) for path in known]},
                         headers={'X-Nucleus-UI-Key': 'window-only-key'})
    assert answer.status_code == 200, answer.json
    return answer.json['projectPath']


def _copy_project(ws, name):
    folder = ws.project.parent.with_name(name)
    shutil.copytree(ws.project.parent, folder)
    return folder / ws.project.name


def _change_card(entry_id, **fields):
    data = shelf.read_json(shelf.play_root() / shelf.SHELF_FILE, {})
    row = next(row for row in data['entries'] if row['id'] == entry_id)
    for key, value in fields.items():
        row.pop(key, None)
        if value is not None:
            row[key] = value
    shelf.write_json(shelf.play_root() / shelf.SHELF_FILE, data)


def test_a_card_finds_the_project_it_was_exported_from(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    other = _copy_project(workspace, 'another project')
    card = export_result(workspace)['entryId']
    assert _source(workspace, card) == str(workspace.project)
    assert _source(workspace, 'retail', other, workspace.project) is None

    # A card from before the location was saved is found among the projects the picker lists.
    _change_card(card, projectPath=None)
    assert _source(workspace, card) is None
    assert _source(workspace, card, other, workspace.project) == str(workspace.project)

    # Moved and renamed, with another project now at the saved location.
    _change_card(card, projectPath=str(workspace.project))
    moved = workspace.project.parent.with_name('moved') / 'Renamed.mexproj'
    workspace.project.parent.rename(moved.parent)
    (moved.parent / workspace.project.name).rename(moved)
    shutil.copytree(other.parent, workspace.project.parent)
    assert _source(workspace, card, other, workspace.project) is None
    assert _source(workspace, card, other, moved) == str(moved)

    # The next export records where it is now.
    workspace.current[0] = moved
    assert export_result(workspace)['entryId'] == card
    assert _source(workspace, card) == str(moved)
    shutil.rmtree(moved.parent)
    assert _source(workspace, card, other, moved) is None


def test_moving_the_data_folder_does_not_send_a_card_to_the_old_copy(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    card = export_result(workspace)['entryId']
    copy = _copy_project(workspace, 'new data folder')
    assert _source(workspace, card, copy) == str(copy)
    assert _source(workspace, card, copy, workspace.project) == str(workspace.project)


def test_a_card_from_before_card_ids_finds_its_project_by_location(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    card = export_result(workspace)['entryId']
    (workspace.project.parent / mod_sources.RECORD).unlink()
    _change_card(card, projectPath=None, projectKey=os.path.normcase(str(workspace.project)))
    assert _source(workspace, card, workspace.project) == str(workspace.project)
    assert not (workspace.project.parent / mod_sources.RECORD).exists()


def test_the_project_location_is_in_nothing_a_player_sends(workspace, monkeypatch, caplog):
    setup_mods(workspace, monkeypatch)
    private = workspace.project.parent.with_name('Private place')
    workspace.project.parent.rename(private)
    workspace.current[0] = private / workspace.project.name
    caplog.set_level('DEBUG')
    result = export_result(workspace)
    entry = shelf.get(result['entryId'])
    assert _source(workspace, entry['id']) == str(workspace.current[0])
    work = shelf.data_dir(entry)
    work.mkdir(parents=True)
    (work / launch.LOG_FILE).write_text('started\n')
    session = crash_report.collect_session(entry, {'started_at': 0, 'result': {'outcome': 'crashed'}})
    sent = [workspace.web.get('/api/play/shelf').get_data(as_text=True), json.dumps(jobs.list_jobs()),
            json.dumps(report.collect(entry['id'])[0]), json.dumps(session['info']), caplog.text,
            *(item['data'].decode() for item in session['files'])]
    with zipfile.ZipFile(BytesIO(crash_report.build_zip(session))) as archive:
        sent += [archive.read(name).decode() for name in archive.namelist()]
    assert not [text for text in sent if 'Private place' in text]

    # The app's log names every project that is opened. What is sent of it does not.
    name, place = workspace.current[0].name, str(private)
    for line in (f'Running MexCLI command: mexcli.exe info {private / name}', json.dumps({'projectPath': str(private / name)}),
                 f'{private.as_posix().upper()}/{name}', f'Project Dir: {place}'):
        clean = log_redaction.redact_log_text(line)
        assert 'private place' not in clean.casefold() and log_redaction.PRIVATE_FOLDER in clean
        assert name.casefold() in clean.casefold() or 'Project Dir' in clean
    assert 'Private places' in log_redaction.redact_log_text(place + 's')


@pytest.mark.parametrize('crashed', [False, True])
def test_project_session_merges_saved_settings_with_current_shared_settings(workspace, monkeypatch, crashed):
    setup_mods(workspace, monkeypatch)
    entry_id = export_result(workspace)['entryId']
    profile = shelf.project_profile(shelf.get(entry_id))
    shared = shelf.game_settings_file()
    local = profile / shelf.GAME_SETTINGS_FILE
    codes = '[Gecko]\n$First code\n$Second code\n'
    side_files = {
        'GeckoCodes.ini': codes,
        'LagTestGeckoCodes.ini': 'lag test codes',
        'ControllerProfiles/control.profile': 'controller',
        'PhobGCC/Setups/choice.ini': 'stick',
    }
    for name, body in side_files.items():
        path = shared.parent / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    initial = 'fullscreen 1\nvolume 80\nmusic 43\nmusic_muted 0\ngeckochosen 1\ngeckocode First code\ngeckocode Second code\n'
    shared.write_text(initial + 'mod_profile built-in\nmod_enabled abc 1\n')
    local.write_text('volume 19\nmod_profile this card\nmod_enabled def 1\n')

    launch._session_settings(entry_id, starting=True)
    assert local.read_text() == initial + 'mod_profile this card\nmod_enabled def 1\n'
    for name, body in side_files.items():
        assert (profile / name).read_text() == body
    shared.write_text(shared.read_text().replace('fullscreen 1', 'fullscreen 0').replace('music 43', 'music 17')
                      + 'aspect 16:9\n')
    local.write_text(local.read_text().replace('volume 80', 'volume 40').replace('music 43', 'music 29')
                     .replace('music_muted 0', 'music_muted 1').replace('this card', 'new card look'))
    (profile / 'PhobGCC/Setups/choice.ini').write_text('new stick setup')
    if crashed:
        shelf.write_json(launch.running_file(), {'entryId': entry_id})
        monkeypatch.setattr(launch, '_found_again', lambda record: None)
        assert launch.reattach() is None
        assert not launch.running_file().exists()
    else:
        launch._session_settings(entry_id)
    result = shared.read_text().splitlines()
    assert set(result) == {'fullscreen 0', 'volume 40', 'music 17', 'music_muted 1', 'geckochosen 1', 'geckocode First code',
                           'geckocode Second code', 'mod_profile built-in', 'mod_enabled abc 1', 'aspect 16:9'}
    assert (shared.parent / 'PhobGCC/Setups/choice.ini').read_text() == 'new stick setup'
    assert (shared.parent / 'GeckoCodes.ini').read_text() == codes
    launch._session_settings(entry_id, starting=True)
    assert 'fullscreen 0' in local.read_text()
    assert 'mod_profile new card look' in local.read_text()
    assert 'mod_profile built-in' not in local.read_text()


def test_mod_folder_keys_stay_on_the_card(tmp_path):
    # Fixed copy of port/runtime/host/mod_scan.cpp:1215-1221 (choice_lines),
    # plus port/runtime/gx/settings_file.cpp:737-739 and an example of a new mod_* key.
    keys = ('mod_te_enabled', 'mod_tmce_enabled', 'mod_enabled', 'mod_profile', 'mods_in_direct', 'mod_future')
    profile = tmp_path / 'card'
    shared = tmp_path / 'shared' / shelf.GAME_SETTINGS_FILE
    local = profile / shelf.GAME_SETTINGS_FILE
    shared.parent.mkdir()
    profile.mkdir()
    builtin = ''.join(f'{key} builtin\n' for key in keys)
    card = ''.join(f'{key} card\n' for key in keys)
    shared.write_text('volume 50\n' + builtin)
    local.write_text(card)
    session_settings.sync(profile, shared, starting=True)
    assert local.read_text() == 'volume 50\n' + card
    saved = card.replace(' card\n', ' updated\n')
    local.write_text('volume 30\n' + saved)
    # An older snapshot could have recorded a Mods-folder key as shared.
    marker = profile / shelf.SETTINGS_SESSION_FILE
    initial = shelf.read_json(marker, {})
    initial['settings'].update({key: ['builtin'] for key in keys})
    shelf.write_json(marker, initial)
    session_settings.sync(profile, shared, starting=False)
    assert shared.read_text() == builtin + 'volume 30\n'
    target = tmp_path / 'reexport' / shelf.GAME_SETTINGS_FILE
    session_settings.retain_card_settings(local, target)
    assert target.read_text() == saved


@pytest.mark.parametrize('interruption', ['rename', 'read', 'write', 'delete', 'after_delete'])
def test_session_writeback_consumes_marker_before_it_can_replay(tmp_path, monkeypatch, interruption):
    profile = tmp_path / 'card'
    shared = tmp_path / 'shared' / shelf.GAME_SETTINGS_FILE
    shared.parent.mkdir()
    shared.write_text('volume 50\n')
    session_settings.sync(profile, shared, starting=True)
    (profile / shelf.GAME_SETTINGS_FILE).write_text('volume 30\n')
    marker = profile / shelf.SETTINGS_SESSION_FILE
    consumed = profile / shelf.CONSUMED_SETTINGS_SESSION_FILE

    class Interrupted(BaseException):
        pass

    def interrupt(*_args, **_kwargs):
        raise Interrupted

    unlink = Path.unlink

    def interrupt_unlink(path, *args, **kwargs):
        if path != consumed:
            return unlink(path, *args, **kwargs)
        if interruption == 'after_delete':
            unlink(path, *args, **kwargs)
        raise Interrupted

    with monkeypatch.context() as patch:
        if interruption == 'rename':
            patch.setattr(session_settings.file_retry, 'replace', interrupt)
        elif interruption == 'read':
            patch.setattr(shelf, 'read_json', interrupt)
        elif interruption == 'write':
            patch.setattr(session_settings, '_write_lines', interrupt)
        else:
            patch.setattr(Path, 'unlink', interrupt_unlink)
        with pytest.raises(Interrupted):
            session_settings.sync(profile, shared, starting=False)

    applied = interruption in {'delete', 'after_delete'}
    assert shared.read_text() == ('volume 30\n' if applied else 'volume 50\n')
    assert marker.is_file() == (interruption == 'rename')
    assert consumed.is_file() == (interruption in {'read', 'write', 'delete'})
    if interruption == 'rename':
        session_settings.sync(profile, shared, starting=False)
        assert shared.read_text() == 'volume 30\n'
    shared.write_text('volume 90\n')
    session_settings.sync(profile, shared, starting=False)
    assert shared.read_text() == 'volume 90\n'
    assert not marker.exists() and not consumed.exists()


def test_when_the_client_refuses_every_mod_the_existing_game_survives(workspace, monkeypatch, play):
    setup_mods(workspace, monkeypatch)
    first = export_result(workspace)
    entry = shelf.get(first['entryId'])
    for path in ('PlFxOr.dat', 'PlFxGr1.dat', 'PlPpNr.dat', 'PlNnNr.dat', 'GrOp/Stage skin.dat',
                 'GrPs/Stadium with forms.usd'):
        (workspace.files / path).unlink()
    second = export_result(workspace)
    assert second['empty']
    assert 'entryId' not in second
    assert any(row['name'] == 'Refused skin' for row in second['leftOut'])
    assert shelf.get(entry['id']) == entry
    assert _games(play) == [entry['id']]


def test_no_supported_mods_and_running_client_are_refused_before_reserving(workspace, monkeypatch, play):
    assert export_result(workspace)['empty']
    assert _games(play) == []
    setup_mods(workspace, monkeypatch)
    monkeypatch.setattr(project, '_client_process_running', lambda: True)
    response = workspace.export()
    assert response.status_code == 409
    assert response.json['error'] == project.CLOSE_GAME
    assert _games(play) == []


def test_project_cards_use_the_regular_must_update_launch_check(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    entry = export_result(workspace)['entryId']

    def ready_client(*, check_update=False):
        assert check_update
        offer = SimpleNamespace(public=lambda _version: {'appTooOld': False, 'version': '9.0.0'})
        raise managed.UpdateRequired(offer, verified_at=42)

    monkeypatch.setattr(launch, 'ready_client', ready_client)
    response = workspace.web.post(f'/api/play/launch/{entry}', json={},
                                  headers={'X-Nucleus-UI-Key': 'window-only-key'})
    assert response.status_code == 409
    assert response.json['code'] == 'client_update_required'


def _second_stage(ws, name='Second stage'):
    (ws.files / 'GrOp' / f'{name}.dat').write_bytes(b'new stage')


@pytest.mark.parametrize(('stage', 'message'), [
    ('Second stage', 'did not finish in time'),
    ('Unfinished stage', 'did not finish the export step (exit 1)'),
    ('Timeout stage', 'did not finish in time'),
])
def test_unfinished_import_after_success_keeps_existing_catalog_and_fighters(workspace, monkeypatch, stage, message):
    setup_mods(workspace, monkeypatch)
    first = export_result(workspace)
    entry = shelf.get(first['entryId'])
    game = shelf.game_dir(entry)
    record = shelf.play_root() / 'shelf.json'
    fighters = game / 'fighters'
    fighters.mkdir()
    (fighters / 'old.mufighter').write_bytes(b'old plugin')
    (shelf.project_profile(entry) / shelf.GAME_SETTINGS_FILE).write_bytes(b'volume 40\n')

    def card_bytes():
        return {path: path.read_bytes() for path in [record, *game.rglob('*')] if path.is_file()}

    before = card_bytes()
    _second_stage(workspace, stage)
    calls = _client_calls(monkeypatch)
    # Each client call gets 5 s, room for a busy machine to start the stand-in and finish the quick
    # ones. The stand-ins that hang sleep 30 s, so 'did not finish in time' is still the limit's doing.
    monkeypatch.setattr(project, 'IMPORT_TIMEOUT', 5)
    response = workspace.export()
    assert response.status_code == 200
    job = _wait(response.json['job_id'])
    assert job['status'] == 'failed' and message in job['error'], job
    assert shelf.get(entry['id']) == entry
    assert card_bytes() == before
    if stage != 'Second stage':
        assert calls[-2][-2] == project.IMPORT
        assert calls[-1] == [*calls[-2][:-2], project.STATUS]


def test_cancel_kills_only_the_active_importer(workspace, monkeypatch, play):
    import psutil

    setup_mods(workspace, monkeypatch)
    _second_stage(workspace)
    response = workspace.export()
    ident = response.json['job_id']
    deadline = time.monotonic() + 20        # the stand-in then sleeps 30 s: room for a busy machine
    while time.monotonic() < deadline:
        running = next(shelf.play_root().glob('games/*/profile/import-running'), None)
        if running and running.stat().st_size:
            break
        time.sleep(0.05)
    else:
        pytest.fail(jobs.get(ident))
    pid = int(running.read_text())
    assert psutil.pid_exists(pid)
    assert jobs.cancel(ident)
    assert _wait(ident)['status'] == 'cancelled'
    # Windows ends a killed process a moment after the kill returns. The stand-in would sleep
    # for 30 s, so gone within a few seconds is the kill's doing.
    gone = time.monotonic() + 5
    while psutil.pid_exists(pid) and time.monotonic() < gone:
        time.sleep(0.05)
    assert not psutil.pid_exists(pid)
    assert _games(play) == []


def _staged_while_importing(ident):
    """The archive the stand-in holds open while it hangs on Second stage."""
    deadline = time.monotonic() + 20        # room for a busy machine to reach Second stage
    while time.monotonic() < deadline:
        running = next(shelf.play_root().glob('games/*/profile/import-running'), None)
        if running and running.stat().st_size:
            return next(shelf.play_root().glob('i*/Second stage.zip'))
        time.sleep(0.05)
    pytest.fail(jobs.get(ident))


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to delete a file that is still open')
@pytest.mark.parametrize(('ending', 'status', 'error'), [
    ('cancel', 'cancelled', None),
    ('deadline', 'failed', 'did not finish in time'),
])
def test_a_killed_import_keeps_its_reason_while_windows_still_holds_its_files(
        workspace, monkeypatch, play, ending, status, error):
    setup_mods(workspace, monkeypatch)
    _second_stage(workspace)
    killed = threading.Event()
    stop_tree = project.child_procs.stop_tree

    def stop_and_tell(proc):
        stop_tree(proc)
        killed.set()

    monkeypatch.setattr(project.child_procs, 'stop_tree', stop_and_tell)
    if ending == 'deadline':
        monkeypatch.setattr(project, 'IMPORT_TIMEOUT', 5)   # room for the quick calls; Second stage hangs 30 s
    # The file is let go of 1 s after the kill. The wait gets 10 s here so a busy machine cannot
    # outlast it; the next test holds the file past the app's own wait.
    monkeypatch.setattr(project, 'RELEASE_TIMEOUT', 10)
    ident = workspace.export().json['job_id']
    staged = _staged_while_importing(ident)
    # Opened without delete sharing, like the dying client's own handle: Windows refuses to
    # delete the archive, and then its folder, until this is closed.
    with open(staged, 'rb'):
        if ending == 'cancel':
            assert jobs.cancel(ident)
        assert killed.wait(20), jobs.get(ident)
        time.sleep(1)
    record = _wait(ident)
    assert record['status'] == status, record
    if error is None:
        assert record['error'] is None, record
    else:
        assert error in record['error'], record
    assert record['owned'] == {}
    assert not staged.parent.exists()
    assert _games(play) == []


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to delete a file that is still open')
def test_import_files_still_held_after_the_wait_are_left_for_the_next_start(workspace, monkeypatch, play):
    setup_mods(workspace, monkeypatch)
    _second_stage(workspace)
    ident = workspace.export().json['job_id']
    staged = _staged_while_importing(ident)
    work = staged.parent
    with open(staged, 'rb'):
        assert jobs.cancel(ident)
        record = _wait(ident)               # it stops waiting for the file while it is still open
    assert (record['status'], record['error']) == ('cancelled', None), record
    assert record['owned'] == {'work': work.name}
    assert staged.is_file()
    assert _games(play) == []
    # The next start. This process still owns the record, so recovery is told its owner is gone.
    monkeypatch.setattr(jobs, '_owner_alive', lambda _owner: False)
    jobs.recover_interrupted()
    assert not work.exists()
    assert json.loads((jobs._root() / f'{ident}.json').read_text(encoding='utf-8'))['owned'] == {}


def test_cancel_in_cover_handling_never_swaps(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    first = export_result(workspace)
    entry = shelf.get(first['entryId'])
    ready = threading.Event()
    resume = threading.Event()

    def cover(*args):
        ready.set()
        assert resume.wait(8)

    monkeypatch.setattr(shelf, 'write_cover', cover)
    ident = project.start(cover=b'test cover')
    try:
        assert ready.wait(30), jobs.get(ident)
        assert jobs.cancel(ident)
    finally:
        resume.set()
        record = _wait(ident)
    assert record['status'] == 'cancelled'
    assert shelf.get(first['entryId']) == entry


@pytest.mark.parametrize('write_fails', [False, True])
def test_cancel_is_declined_during_the_shelf_swap(workspace, monkeypatch, write_fails):
    stages = workspace.files / 'GrOp'
    stages.mkdir(parents=True)
    (stages / 'Stage skin.dat').write_bytes(b'stage')
    first = export_result(workspace)
    entry = shelf.get(first['entryId'])
    old_game = shelf.game_dir(entry)
    shelf_file = shelf.play_root() / shelf.SHELF_FILE
    original = shelf_file.read_bytes()
    ready, resume = threading.Event(), threading.Event()
    replace = shelf.file_retry.replace

    def pause_shelf_swap(source, target):
        if target == shelf_file:
            ready.set()
            assert resume.wait(8)
            if write_fails:
                raise OSError('Could not replace the shelf')
        return replace(source, target)

    monkeypatch.setattr(shelf.file_retry, 'replace', pause_shelf_swap)
    ident = project.start(name='Updated game')
    try:
        assert ready.wait(30), jobs.get(ident)
        assert not jobs.cancel(ident)
    finally:
        resume.set()
        record = _wait(ident)
    assert record['owned'] == {}
    assert not list(shelf_file.parent.glob(f'{shelf_file.name}.*.tmp'))
    if write_fails:
        assert record['status'] == 'failed' and record['error'] == 'Could not replace the shelf', record
        assert shelf_file.read_bytes() == original
        assert list(old_game.parent.iterdir()) == [old_game]
    else:
        assert record['status'] == 'done' and record['result']['entryId'] == entry['id'], record
        updated = shelf.get(entry['id'])
        assert updated['name'] == 'Updated game'
        assert list(old_game.parent.iterdir()) == [shelf.game_dir(updated)]


def test_exporting_again_keeps_the_games_name_and_description(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)

    def export(**fields):
        record = _wait(project.start(**fields))
        assert record['status'] == 'done', record
        card = shelf.get(record['result']['entryId'])
        assert record['result']['name'] == card['name']
        return card['id'], card['name'], card['description']

    ident, name, description = export(default_name='Project folder')
    assert (name, description) == ('Project folder', '')
    shelf.update(ident, name='Friday build', description='For the locals')
    assert export(default_name='Project folder') == (ident, 'Friday build', 'For the locals')
    assert export(name='New name', default_name='Project folder') == (ident, 'New name', 'For the locals')
    assert export(description='') == (ident, 'New name', '')


def test_export_from_deep_project_path(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    assert len(str(workspace.project)) > 240
    assert export_result(workspace)['imported'] == 5


def test_default_export_keeps_an_effect_shared_with_a_retail_fighter(workspace, monkeypatch):
    monkeypatch.delenv('NUCLEUS_UNLOCKED_FIGHTERS', raising=False)
    ws = workspace
    ws.files.mkdir(exist_ok=True)
    _json(ws.project, {'fighterSaveMap': {'filePaths': ['clone.json', 'fox.json']}})
    for key, name in [('clone', 'Clone'), ('fox', 'Fox')]:
        _json(ws.project.parent / f'data/fighters/{key}.json', {'name': name, 'files': {'effectFile': 'EfFx.'}})
    (ws.files / 'EfFx.dat').write_bytes(b'edited Fox effect')
    mods, fighters, left_out, _ = unlocked_project.collect(ws.project, ws.iso)
    assert not fighters and [row['name'] for row in left_out] == ['1 custom fighter']
    assert [mod.archive.name for mod in mods] == ['EfFx.dat']


@pytest.mark.parametrize('mixed', [False, True])
def test_default_export_counts_custom_fighters_once_and_keeps_retail_mods(workspace, monkeypatch, mixed):
    monkeypatch.delenv('NUCLEUS_UNLOCKED_FIGHTERS', raising=False)
    if mixed:
        setup_mods(workspace, monkeypatch)
    else:
        workspace.files.mkdir(exist_ok=True)
    data = json.loads(workspace.project.read_text())
    roster = data['fighterSaveMap']['filePaths']
    for key in (['Cc', 'Dd'] if mixed else ['Cc']):
        roster.append(key + '.json')
        _json(workspace.project.parent / f'data/fighters/{key}.json', {
            'name': key, 'files': {'fighterDataPath': f'Pl{key}.dat', 'effectFile': f'Ef{key}.dat'},
            'announcerCall': 510054, 'costumes': [{'file': {'fileName': f'Pl{key}Gr.dat'}}]})
        (workspace.files / f'Ef{key}.dat').write_bytes(b'custom effect')
    _json(workspace.project, data)
    # A recorded install and a legacy one must both count, even without a Vault or kit.
    _json(workspace.project.parent / mod_sources.RECORD, {'fighters': {'plcc.dat': {'slug': 'test'}}})
    monkeypatch.setattr(melee_unlocked, 'read_kit', lambda _: pytest.fail('checked kit'))
    monkeypatch.setattr(project, '_prepare_fighter_name_call', lambda *a: pytest.fail('exported name call'))
    calls = _client_calls(monkeypatch)
    result = export_result(workspace)
    assert not any('--fighters-dir' in call or '--approve-plugin' in call for call in calls)
    omitted = [row['name'] for row in result['leftOut']]
    if mixed:
        assert omitted.count('2 custom fighters') == 1
        assert set(omitted) == {'2 custom fighters', 'A camera patch', 'Refused skin', 'Menu song',
                                'Blue menus', 'Menu playlist', 'IfAll.usd', 'Fox — Missing skin'}
        entry = shelf.get(result['entryId'])
        assert result['imported'] == 5 and not (shelf.game_dir(entry) / 'fighters').exists()
        profile = shelf.project_profile(entry)
        catalog = json.loads((profile / 'CosmeticMods/catalog.json').read_text())
        assert {'Green skin', 'Stadium with forms'} <= {row['name'] for row in catalog.values()}
        manifest = json.loads((profile / 'CosmeticMods' / project.PROJECT_COSTUMES).read_text())
        assert 'PlFxOr.dat:1' in manifest['replacements']
    else:
        assert result['empty'] and omitted == ['1 custom fighter']


@pytest.mark.parametrize('unfinished', [None, 'timeout', 'failure'])
def test_fighter_source_matches_installed_slug_and_uses_game_roster_validation(workspace, monkeypatch, unfinished):
    monkeypatch.setenv('NUCLEUS_UNLOCKED_FIGHTERS', '1')
    from projects.install import fighter_source
    from io import BytesIO

    setup_mods(workspace, monkeypatch)
    first = export_result(workspace)
    entry = shelf.get(first['entryId'])
    record_path = shelf.play_root() / 'shelf.json'
    catalog_path = shelf.project_profile(entry) / 'CosmeticMods/catalog.json'
    old_plugin = shelf.game_dir(entry) / 'fighters/old.mufighter'
    old_plugin.parent.mkdir()
    old_plugin.write_bytes(b'old plugin')
    before = {path: path.read_bytes() for path in (record_path, catalog_path, old_plugin)}
    root = workspace.vault / 'custom_characters'
    files = ['fox.json', 'popo.json', 'nana.json', 'custom.json', 'rejected.json', 'changed.json']
    _json(workspace.project, {'fighterSaveMap': {'filePaths': files}})
    installs = []
    for key, name, ident, slug in (('custom', 'Same name', 'PlCc.dat', 'right'),
                                  ('rejected', 'Rejected fighter', 'PlRe.dat', 'other'),
                                  ('changed', 'Changed fighter', 'PlCh.dat', 'changed')):
        _json(workspace.project.parent / f'data/fighters/{key}.json',
              {'name': name, 'files': {'fighterDataPath': ident}, 'seriesID': 17,
               'announcerCall': 510054 if key == 'custom' else 540000,
               'costumes': [{'file': {'fileName': 'PlCcGr.dat'}}]})
        sources = {'main.c': slug.encode()}
        code = root / slug / 'code'
        code.mkdir(parents=True)
        (code / 'main.c').write_bytes(sources['main.c'])
        digest = melee_unlocked.source_digest(sources)
        installs.append((files.index(key + '.json'), slug))
        fighter_source.record(root, slug, fighter_source.ATTACHED, origin='test', digest=digest)
    _json(root / 'wrong/fighter.json', {'name': 'Same name'})
    mod_sources.record_fighters(workspace.project, root, installs)
    record = workspace.project.parent / mod_sources.RECORD
    saved = json.loads(record.read_text())
    saved['fighters']['plcc.dat']['sha256'] = None
    _json(record, saved)
    (root / 'changed/code/main.c').write_bytes(b'new revision')
    monkeypatch.setattr(melee_unlocked, 'read_kit', lambda _: {'abi': 'test'})
    monkeypatch.setattr(melee_unlocked, 'check_compiler', lambda _: 'gcc')
    monkeypatch.setattr(project.client, 'known_facts', lambda _: {'plugin_abi': 'test'})
    monkeypatch.setattr(project.client, 'platform', lambda: platforms.WINDOWS)

    def build(fighters, kit, gcc, destination, work, **kwargs):
        assert [row['slug'] for row in fighters] == ['right', 'other']
        destination.mkdir()
        built = []
        for row in fighters:
            file = row['ident'] + '.mufighter'
            (destination / file).write_bytes(b'plugin')
            built.append({'name': row['name'], 'file': file})
        return {'built': built, 'failed': [], 'unconfirmed': []}

    narrator_bank = workspace.files / 'audio/us/nr_name.ssm'
    monkeypatch.setattr(project.narrator, 'narrator_bank', lambda _: (51, 1476, narrator_bank))
    monkeypatch.setattr(project.narrator, 'narrator_scripts', lambda _: {54: 52})

    def mex(args, **kwargs):
        if args[0] == 'ssm-to-wav':
            assert args[1:3] == [narrator_bank, 52]
            args[3].write_bytes(b'project name call')
            return SimpleNamespace(returncode=0)
        _, project_file, index, destination = args
        assert project_file == workspace.project
        staged = list(shelf.play_root().glob('games/*/profile/CosmeticMods/catalog.json'))
        assert any(path != catalog_path and json.loads(path.read_text()) for path in staged)
        if unfinished == 'timeout':
            raise subprocess.TimeoutExpired(args, kwargs['timeout'])
        if unfinished == 'failure':
            return SimpleNamespace(returncode=1, stderr='MexCLI failed', stdout='')
        installed = workspace.project.parent / 'data/fighters' / files[index]
        sound = BytesIO()
        with zipfile.ZipFile(sound, 'w') as archive:
            archive.writestr('group.json', '{"fileName":"custom.ssm","groupFlags":4}')
            archive.writestr('custom.ssm', b'project sound')
            archive.writestr('scripts.sem', b'project scripts')
        with zipfile.ZipFile(destination, 'w') as archive:
            archive.write(installed, 'fighter.json')
            archive.writestr('sound.zip', sound.getvalue())
            archive.writestr('PlCcGr.dat', b'project-added costume')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(melee_unlocked, 'build_plugins', build)
    monkeypatch.setattr(project.mexcli.commands, 'run', mex)
    if unfinished:
        job = _wait(workspace.export().json['job_id'])
        assert job['status'] == 'failed', job
        assert ('took too long' if unfinished == 'timeout' else 'Could not export') in job['error']
        assert {path: path.read_bytes() for path in before} == before
        return
    result = export_result(workspace)
    assert result['imported'] == 6
    assert not any(row['name'] == 'Same name name call' for row in result['leftOut'])
    assert {row['name']: row['reason'] for row in result['leftOut']}['Rejected fighter'] == 'invalid animation table'
    assert {row['name']: row['reason'] for row in result['leftOut']}['Changed fighter'] == mod_sources.CHANGED_SOURCE
    assert {'name': 'Same name', 'reason': "Built from the Vault's current source."} in result['changed']
    fighters = shelf.game_dir(shelf.get(result['entryId'])) / 'fighters'
    assert {path.name for path in fighters.iterdir()} == {'f003', 'f003.mufighter'}
    # The loose roster carries no project series table or custom emblem.
    assert json.loads((fighters / 'f003/fighter.json').read_text())['seriesID'] == 11

def test_update_waits_during_client_pick_and_import(workspace, monkeypatch):
    import threading

    setup_mods(workspace, monkeypatch)
    _second_stage(workspace)
    picking = threading.Event()
    resume = threading.Event()
    activate = threading.Event()
    activated = threading.Event()
    result = {}

    def ready(*, check_update=False):
        picking.set()
        assert resume.wait(8)
        return workspace.project.parent

    def update():
        activate.set()
        result['activation'] = managed._activate({'version': '9.0.0'})
        activated.set()

    monkeypatch.setattr(launch, 'ready_client', ready)
    requester = threading.Thread(target=lambda: result.update(response=workspace.export()))
    updater = threading.Thread(target=update)
    requester.start()
    assert picking.wait(8)
    updater.start()
    try:
        assert activate.wait(8)
        assert not activated.wait(0.1)
    finally:
        resume.set()
        requester.join(8)
        updater.join(8)
    assert activated.is_set()
    assert result['activation'] == 'pending'
    ident = result['response'].json['job_id']
    assert jobs.cancel(ident)
    assert _wait(ident)['status'] == 'cancelled'


def test_standalone_portrait_and_stock_on_unchanged_costume(workspace, monkeypatch):
    setup_mods(workspace, monkeypatch)
    unchanged = unlocked_project.Disc.unchanged
    monkeypatch.setattr(unlocked_project.Disc, 'unchanged',
                        lambda disc, path, name=None: path.name == 'PlFxOr.dat' or unchanged(disc, path, name))
    fox = workspace.project.parent / 'data/fighters/fox.json'
    rows = json.loads(fox.read_text())
    del rows['costumes'][0]['voiceBank']
    _json(fox, rows)
    result = export_result(workspace)
    assert result['imported'] == 6
    assert result['changed'] == []
    entry = shelf.get(result['entryId'])
    catalog = (shelf.project_profile(entry) / 'CosmeticMods/catalog.json').read_text()
    assert 'PlFxOr csp.png' in catalog
    assert 'PlFxOr stc.png' in catalog


def test_crash_and_launch_failure_abort_without_publishing(workspace, monkeypatch, play):
    setup_mods(workspace, monkeypatch)
    _second_stage(workspace, 'Crash skin')
    response = workspace.export()
    crashed = _wait(response.json['job_id'])
    assert crashed['status'] == 'failed' and 'exit 70' in crashed['error']
    assert _games(play) == []

    def no_client(*args, **kwargs):
        raise FileNotFoundError('executable missing')

    monkeypatch.setattr(project.subprocess, 'Popen', no_client)
    response = workspace.export()
    missing = _wait(response.json['job_id'])
    assert missing['status'] == 'failed' and 'could not start to add the project mods' in missing['error']
    assert _games(play) == []
