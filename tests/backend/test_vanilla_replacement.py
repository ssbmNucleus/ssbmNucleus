import json
import threading
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest
from flask import Flask
from core import active_portrait as ap
import core.metadata as core_metadata
from projects.routes import costumes as c
import projects.install.project_fighters as project_fighters
from projects.routes import project as p


@pytest.fixture(autouse=True)
def _scratch_metadata(tmp_path, monkeypatch):
    """Filing a render on the Vault costume writes metadata: keep it in tmp_path."""
    monkeypatch.setattr(core_metadata, 'METADATA_FILE', tmp_path / 'metadata.json')


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    fighter_json = tmp_path / 'fighter.json'
    fighter_json.write_text(json.dumps({'name': 'Fox', 'costumes': [
        {'file': {'fileName': 'PlFxOr.dat'}}, {'file': {'fileName': 'PlFxNr.dat'}}]}))
    vault = tmp_path / 'storage'
    vault.mkdir()
    archive = vault / 'skin.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('PlFxGrMod.dat', b'costume-payload')
        z.writestr('csp.png', b'portrait')
    monkeypatch.setattr(c, 'STORAGE_PATH', vault)
    monkeypatch.setattr(c, 'get_current_project_path', lambda: project)
    monkeypatch.setattr(c, 'load_metadata', lambda: {})
    monkeypatch.setattr(c, 'reload_mex_manager', lambda: None)
    monkeypatch.setattr(p, 'find_fighter_json_by_name', lambda name: (fighter_json, json.loads(fighter_json.read_text())))
    monkeypatch.setattr(project_fighters, 'find_fighter_json_by_name', lambda name: (fighter_json, json.loads(fighter_json.read_text())))
    calls = []
    def run(command, project_arg, manifest_path):
        manifest = json.loads(Path(manifest_path).read_text())
        with zipfile.ZipFile(manifest[0]['path']) as z:
            dat = next(n for n in z.namelist() if n.lower().endswith('.dat'))
            assert z.read(dat) == b'costume-payload'
            assert z.read('csp.png') == b'portrait'
        calls.append(manifest)
        return {'success': True}
    monkeypatch.setattr(c, 'get_mex_manager', lambda: SimpleNamespace(_run_command=run))
    app = Flask(__name__)
    app.register_blueprint(c.costumes_bp)
    return app.test_client(), archive, fighter_json, calls


def test_replacement_uses_original_identity_after_reorder_and_preserves_vault(fixture):
    client, archive, fighter_json, calls = fixture
    original = archive.read_bytes()
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    assert context['target']['color'] == 'Or'
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(archive)})
    assert response.status_code == 200, response.json
    assert calls[0][0]['index'] == 0
    assert calls[0][0]['expectedFile'] == 'PlFxOr.dat'
    assert calls[0][0]['visibilityIndex'] == 3  # source green visibility, not destination orange
    assert archive.read_bytes() == original


def test_stale_slot_does_not_replace_new_occupant(fixture):
    client, archive, fighter_json, calls = fixture
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    data = json.loads(fighter_json.read_text())
    data['costumes'].reverse()
    fighter_json.write_text(json.dumps(data))
    assert client.post(endpoint, json={'version': context['version'], 'costumePath': str(archive)}).status_code == 409
    assert not calls


def test_non_vault_path_is_rejected(fixture):
    client, archive, fighter_json, calls = fixture
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    assert client.post(endpoint, json={'version': context['version'], 'costumePath': str(fighter_json)}).status_code == 400
    assert not calls


def test_red_region_placeholder_and_replacement_identity():
    assert c.vanilla_replacement_target('C. Falcon', {'fileName': 'PlCaRe.'})['color'] == 'Re'
    assert c.vanilla_replacement_target('C. Falcon', {'fileName': 'PlCaBuMod_2.dat', 'replacesVanillaFile': 'PlCaRe.'})['color'] == 'Re'
    assert c.vanilla_replacement_target('C. Falcon', {'fileName': 'PlCaBuMod.dat'}) is None


def test_paired_nana_changes_invalidate_popo_selection(tmp_path, monkeypatch):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    popo, nana = tmp_path / 'popo.json', tmp_path / 'nana.json'
    popo.write_text(json.dumps({'costumes': [{'file': {'fileName': 'PlPpNr.dat'}}]}))
    nana.write_text(json.dumps({'costumes': [{'file': {'fileName': 'PlNnNr.dat'}}]}))
    monkeypatch.setattr(c, 'get_current_project_path', lambda: project)
    def find(name):
        path = popo if name == 'Ice Climbers' else nana
        return path, json.loads(path.read_text())
    monkeypatch.setattr(p, 'find_fighter_json_by_name', find)
    monkeypatch.setattr(project_fighters, 'find_fighter_json_by_name', find)
    before = c._replacement_context('Ice Climbers', 0)[3]
    nana.write_text(json.dumps({'costumes': [{'file': {'fileName': 'PlNnYe.dat'}}]}))
    assert c._replacement_context('Ice Climbers', 0)[3] != before


@pytest.mark.parametrize('dat_name, visibility', [
    ('PlFxGrMod.dat', 3),   # a vanilla colour keeps its own visibility lookup
    ('plfxgrmod.dat', 3),   # ... whatever casing the mod shipped its DAT in
    ('PlFxWh.dat', 1),      # Fox never shipped white: take the Or slot's lookup
])
def test_modded_colours_and_casings_are_accepted(fixture, dat_name, visibility):
    client, archive, _, calls = fixture
    other = archive.parent / 'other.zip'
    with zipfile.ZipFile(other, 'w') as z:
        z.writestr(dat_name, b'costume-payload')
        z.writestr('csp.png', b'portrait')
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(other)})
    assert response.status_code == 200, response.json
    assert calls[0][0]['visibilityIndex'] == visibility


def _shipped(monkeypatch):
    """Record every replacement ZIP handed to MexCLI, as {member: bytes}."""
    shipped = []

    def run(command, project_arg, manifest_path):
        for entry in json.loads(Path(manifest_path).read_text()):
            with zipfile.ZipFile(entry['path']) as z:
                shipped.append({n: z.read(n) for n in z.namelist()})
        return {'success': True}
    monkeypatch.setattr(c, 'get_mex_manager', lambda: SimpleNamespace(_run_command=run))
    return shipped


def _render(monkeypatch, csp):
    """Stand in for the Vault's render; `csp` is what it makes (None or an exception: it fails)."""
    from shared.rendering import costume_assets
    renders = []

    def build(character, costume_code, dat_data, **kwargs):
        renders.append((character, costume_code, dat_data, kwargs))
        if isinstance(csp, Exception):
            raise csp
        return {'csp': csp, 'csp_source': 'generated' if csp else 'missing',
                'stock': None, 'stock_source': 'missing'}
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', build)
    return renders


def _no_portrait_costume(archive):
    other = archive.parent / 'no-portrait.zip'
    with zipfile.ZipFile(other, 'w') as z:
        z.writestr('PlFxGrMod.dat', b'costume-payload')
        z.writestr('stc.png', b'stock')
    return other


def _vanilla_portraits(tmp_path, monkeypatch):
    vanilla = tmp_path / 'vanilla'
    (vanilla / 'Fox' / 'PlFxOr').mkdir(parents=True)
    (vanilla / 'Fox' / 'PlFxOr' / 'csp.png').write_bytes(b'vanilla-orange')
    monkeypatch.setattr(ap, 'VANILLA_ASSETS_DIR', vanilla)
    return vanilla


def test_costume_without_portrait_gets_a_render_of_itself(fixture, tmp_path, monkeypatch):
    # MexCLI saves a costume with no csp.png as `csp: null`, and the m-ex export
    # then shows Mario's first portrait for the slot (issue 71).
    client, archive, _, _ = fixture
    shipped = _shipped(monkeypatch)
    renders = _render(monkeypatch, b'rendered-portrait')
    _vanilla_portraits(tmp_path, monkeypatch)
    other = _no_portrait_costume(archive)
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(other)})
    assert response.status_code == 200, response.json
    assert shipped[0]['csp.png'] == b'rendered-portrait'
    assert shipped[0]['PlFxGrMod.dat'] == b'costume-payload'
    (character, code, dat, _), = renders
    assert (character, code, dat) == ('Fox', 'PlFxGr', b'costume-payload')
    assert zipfile.ZipFile(other).namelist() == ['PlFxGrMod.dat', 'stc.png']  # the vault copy is untouched


@pytest.mark.parametrize('render', [None, RuntimeError('HSDRawViewer crashed')], ids=['no-picture', 'crash'])
def test_failed_render_keeps_the_slots_vanilla_portrait(fixture, tmp_path, monkeypatch, render):
    client, archive, _, _ = fixture
    shipped = _shipped(monkeypatch)
    _render(monkeypatch, render)
    _vanilla_portraits(tmp_path, monkeypatch)
    other = _no_portrait_costume(archive)
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(other)})
    assert response.status_code == 200, response.json
    assert shipped[0]['csp.png'] == b'vanilla-orange'  # slot 0 is Fox's vanilla Orange


def test_costume_with_a_portrait_is_not_rendered(fixture, monkeypatch):
    client, archive, _, _ = fixture
    shipped = _shipped(monkeypatch)
    renders = _render(monkeypatch, b'rendered-portrait')
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(archive)})
    assert response.status_code == 200, response.json
    assert shipped[0]['csp.png'] == b'portrait'
    assert not renders


def test_climbers_without_portraits_render_the_pair_and_nana_copies_popo(tmp_path, monkeypatch):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    popo, nana = tmp_path / 'popo.json', tmp_path / 'nana.json'
    popo.write_text(json.dumps({'costumes': [{'file': {'fileName': 'PlPpNr.dat'}}]}))
    nana.write_text(json.dumps({'costumes': [{'file': {'fileName': 'PlNnNr.dat'}}]}))
    vault = tmp_path / 'storage'
    vault.mkdir()
    popo_zip, nana_zip = vault / 'popo.zip', vault / 'nana.zip'
    with zipfile.ZipFile(popo_zip, 'w') as z:
        z.writestr('PlPpGrMod.dat', b'popo-payload')
    with zipfile.ZipFile(nana_zip, 'w') as z:
        z.writestr('PlNnAqMod.dat', b'nana-payload')

    def find(name):
        path = popo if name == 'Ice Climbers' else nana
        return path, json.loads(path.read_text())
    monkeypatch.setattr(project_fighters, 'find_fighter_json_by_name', find)
    monkeypatch.setattr(c, 'STORAGE_PATH', vault)
    monkeypatch.setattr(c, 'get_current_project_path', lambda: project)
    monkeypatch.setattr(c, 'load_metadata', lambda: {})
    monkeypatch.setattr(c, 'reload_mex_manager', lambda: None)
    shipped = _shipped(monkeypatch)
    from shared.rendering import costume_assets
    renders = []

    def build(character, costume_code, dat_data, **kwargs):
        renders.append((character, dat_data, kwargs))
        if kwargs.get('is_nana'):
            return {'csp': kwargs.get('popo_csp')}
        return {'csp': b'pair-render'}
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', build)
    app = Flask(__name__)
    app.register_blueprint(c.costumes_bp)
    client = app.test_client()

    endpoint = '/api/mex/replace-vanilla/Ice Climbers/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(popo_zip),
                                           'pairedCostumePath': str(nana_zip)})
    assert response.status_code == 200, response.json
    assert [s['csp.png'] for s in shipped] == [b'pair-render', b'pair-render']
    (popo_char, popo_dat, popo_kw), (nana_char, _, nana_kw) = renders
    assert (popo_char, popo_dat, popo_kw['paired_dat_data']) == ('Ice Climbers', b'popo-payload', b'nana-payload')
    assert nana_char == 'Nana' and nana_kw['is_nana'] and nana_kw['popo_csp'] == b'pair-render'


def test_another_fighters_costume_is_still_rejected(fixture):
    client, archive, _, calls = fixture
    other = archive.parent / 'marth.zip'
    with zipfile.ZipFile(other, 'w') as z:
        z.writestr('PlMsRe.dat', b'costume-payload')
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(other)})
    assert response.status_code == 400
    assert 'does not match Fox' in response.json['error']
    assert not calls


# ---- issue 71 round 2: render outside the lock, deadline, G&W, Vault save -------

def _lock_is_free():
    """Whether another thread could take mexcli_lock right now."""
    free = []

    def probe():
        got = c.mexcli_lock.acquire(timeout=0)
        if got:
            c.mexcli_lock.release()
        free.append(got)
    thread = threading.Thread(target=probe)
    thread.start()
    thread.join()
    return free[0]


def test_the_render_runs_before_the_lock_is_taken(fixture, tmp_path, monkeypatch):
    client, archive, _, _ = fixture
    shipped = _shipped(monkeypatch)
    _vanilla_portraits(tmp_path, monkeypatch)
    from shared.rendering import costume_assets
    seen = []

    def build(character, costume_code, dat_data, **kwargs):
        seen.append(_lock_is_free())
        return {'csp': b'rendered-portrait'}
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', build)
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'],
                                           'costumePath': str(_no_portrait_costume(archive))})
    assert response.status_code == 200, response.json
    assert seen == [True], 'the render must not hold mexcli_lock'
    assert shipped[0]['csp.png'] == b'rendered-portrait'


def test_a_slot_changed_during_the_render_is_not_replaced(fixture, tmp_path, monkeypatch):
    client, archive, fighter_json, _ = fixture
    shipped = _shipped(monkeypatch)
    _vanilla_portraits(tmp_path, monkeypatch)
    from shared.rendering import costume_assets

    def build(character, costume_code, dat_data, **kwargs):
        data = json.loads(fighter_json.read_text())
        data['costumes'].reverse()          # a reorder lands while the portrait renders
        fighter_json.write_text(json.dumps(data))
        return {'csp': b'rendered-portrait'}
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', build)
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'],
                                           'costumePath': str(_no_portrait_costume(archive))})
    assert response.status_code == 409
    assert not shipped


def test_a_render_past_the_time_limit_is_killed_and_the_slot_keeps_its_portrait(fixture, tmp_path, monkeypatch):
    import sys
    import time
    import generate_csp
    client, archive, _, _ = fixture
    shipped = _shipped(monkeypatch)
    _vanilla_portraits(tmp_path, monkeypatch)
    monkeypatch.setattr(ap, 'RENDER_LIMIT_S', 0.5)
    from shared.rendering import costume_assets

    def build(character, costume_code, dat_data, **kwargs):
        # A renderer that hangs: a real child process that would sleep for a minute.
        generate_csp._spawn_renderer([sys.executable, '-c', 'import time; time.sleep(60)'], str(tmp_path))
        return {'csp': b'never'}
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', build)
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    started = time.monotonic()
    response = client.post(endpoint, json={'version': context['version'],
                                           'costumePath': str(_no_portrait_costume(archive))})
    assert response.status_code == 200, response.json
    assert time.monotonic() - started < 20, 'the hung renderer must be killed at the limit'
    assert shipped[0]['csp.png'] == b'vanilla-orange'


def _gaw_fixture(tmp_path, monkeypatch):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    fighter_json = tmp_path / 'gw.json'
    fighter_json.write_text(json.dumps({'name': 'Mr. Game & Watch', 'costumes': [
        {'file': {'fileName': 'PlGwNr.dat'}} for _ in range(4)]}))
    monkeypatch.setattr(project_fighters, 'find_fighter_json_by_name',
                        lambda name: (fighter_json, json.loads(fighter_json.read_text())))
    vault = tmp_path / 'storage'
    vault.mkdir()
    archive = vault / 'green.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('PlGwNr.dat', b'gw-costume')
        z.writestr('gaw.json', json.dumps({'fill': '#FF00FF00', 'outline': '#80FFFFFF'}))
    vanilla = tmp_path / 'vanilla' / 'Mr. Game & Watch' / 'PlGwNr'
    vanilla.mkdir(parents=True)
    (vanilla / 'PlGwNr.dat').write_bytes(b'vanilla-gw')
    (vanilla / 'csp.png').write_bytes(b'vanilla-black')
    monkeypatch.setattr(ap, 'VANILLA_ASSETS_DIR', tmp_path / 'vanilla')
    monkeypatch.setattr(c, 'STORAGE_PATH', vault)
    monkeypatch.setattr(c, 'get_current_project_path', lambda: project)
    monkeypatch.setattr(c, 'load_metadata', lambda: {})
    monkeypatch.setattr(c, 'reload_mex_manager', lambda: None)
    app = Flask(__name__)
    app.register_blueprint(c.costumes_bp)
    return app.test_client(), archive


@pytest.mark.parametrize('vanilla_render, expected', [
    (b'vanilla-green', b'vanilla-green'),   # the vanilla model in the slot's colours
    (None, b'vanilla-black'),               # and only when that fails too, the black one
])
def test_game_and_watch_falls_back_to_his_vanilla_portrait_in_the_slots_colours(
        tmp_path, monkeypatch, vanilla_render, expected):
    client, archive = _gaw_fixture(tmp_path, monkeypatch)
    shipped = _shipped(monkeypatch)
    from shared.rendering import costume_assets
    renders = []

    def build(character, costume_code, dat_data, **kwargs):
        renders.append((character, costume_code, dat_data, kwargs.get('gw_colors')))
        return {'csp': None if dat_data == b'gw-costume' else vanilla_render}
    monkeypatch.setattr(costume_assets, 'build_csp_and_stock', build)
    endpoint = '/api/mex/replace-vanilla/Mr. Game & Watch/2'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(archive)})
    assert response.status_code == 200, response.json
    assert shipped[0]['csp.png'] == expected
    green = {'fill': (0, 255, 0), 'outline': (255, 255, 255, 128)}
    # The slot plays in the costume's gaw.json colours (MexCLI writes its GawColors row
    # from that file), so the costume render and the vanilla fallback both use them.
    assert renders == [('Mr. Game & Watch', 'PlGwNr', b'gw-costume', green),
                       ('Mr. Game & Watch', 'PlGwNr', b'vanilla-gw', green)]


def _vault_costume(folder_root, monkeypatch, *, members, skin=None):
    """storage/Fox/fox-mod.zip and its metadata entry, as the Vault keeps them."""
    folder = folder_root / 'Fox'
    folder.mkdir(exist_ok=True)
    archive = folder / 'fox-mod.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        for name, data in members.items():
            z.writestr(name, data)
    metadata = {'characters': {'Fox': {'skins': [dict({'id': 'fox-mod', 'has_csp': False}, **(skin or {}))]}}}
    core_metadata.save_metadata(metadata)
    monkeypatch.setattr(c, 'load_metadata', lambda: core_metadata.load_metadata())
    return archive


def test_a_successful_render_is_filed_on_the_vault_costume(fixture, tmp_path, monkeypatch):
    client, archive, _, _ = fixture
    _shipped(monkeypatch)
    _render(monkeypatch, b'rendered-portrait')
    _vanilla_portraits(tmp_path, monkeypatch)
    costume = _vault_costume(archive.parent, monkeypatch, members={'PlFxGrMod.dat': b'costume-payload'})
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    response = client.post(endpoint, json={'version': context['version'], 'costumePath': str(costume)})
    assert response.status_code == 200, response.json
    assert (costume.parent / 'fox-mod_csp.png').read_bytes() == b'rendered-portrait'
    skin = core_metadata.load_metadata()['characters']['Fox']['skins'][0]
    assert (skin['has_csp'], skin['csp_source'], skin['csp_filename']) == (True, 'generated', 'fox-mod_csp.png')
    assert zipfile.ZipFile(costume).namelist() == ['PlFxGrMod.dat']   # the vault zip itself is untouched


def test_a_fallback_portrait_is_not_filed_on_the_vault_costume(fixture, tmp_path, monkeypatch):
    client, archive, _, _ = fixture
    _shipped(monkeypatch)
    _render(monkeypatch, None)
    _vanilla_portraits(tmp_path, monkeypatch)
    costume = _vault_costume(archive.parent, monkeypatch, members={'PlFxGrMod.dat': b'costume-payload'})
    endpoint = '/api/mex/replace-vanilla/Fox/0'
    context = client.get(endpoint).json
    assert client.post(endpoint, json={'version': context['version'], 'costumePath': str(costume)}).status_code == 200
    assert not (costume.parent / 'fox-mod_csp.png').exists()
    assert core_metadata.load_metadata()['characters']['Fox']['skins'][0]['has_csp'] is False


@pytest.mark.parametrize('held', ['zip', 'standalone', 'alternate'])
def test_a_costume_that_has_a_portrait_is_never_changed(tmp_path, monkeypatch, held):
    vault = tmp_path / 'storage'
    vault.mkdir()
    members = {'PlFxGrMod.dat': b'costume-payload'}
    skin = {}
    if held == 'zip':
        members['csp.png'] = b'own-portrait'
    elif held == 'alternate':
        skin = {'active_csp_id': 'a1', 'alternate_csps': [
            {'id': 'a1', 'filename': 'fox-mod_csp_alt_1.png', 'pose_name': 'jump', 'is_hd': False}]}
    costume = _vault_costume(vault, monkeypatch, members=members, skin=skin)
    if held == 'standalone':
        (costume.parent / 'fox-mod_csp.png').write_bytes(b'own-portrait')
    elif held == 'alternate':
        (costume.parent / 'fox-mod_csp_alt_1.png').write_bytes(b'alt-portrait')
    before = core_metadata.load_metadata()
    assert ap.keep_rendered_portrait(costume, b'rendered-portrait') is False
    assert core_metadata.load_metadata() == before
    standalone = costume.parent / 'fox-mod_csp.png'
    assert (standalone.read_bytes() == b'own-portrait') if held == 'standalone' else not standalone.exists()
    assert zipfile.ZipFile(costume).namelist() == list(members)


def _card_replace(monkeypatch, on_card):
    """Send os.replace onto a Vault card (*_csp.png) through `on_card(real, src, dst)`;
    every other os.replace (the metadata save) is the real one."""
    import os
    real = os.replace

    def replace(src, dst):
        return on_card(real, src, dst) if str(dst).endswith('_csp.png') else real(src, dst)
    monkeypatch.setattr(os, 'replace', replace)


def test_the_vault_card_is_written_whole_under_the_metadata_lock(tmp_path, monkeypatch):
    (tmp_path / 'storage').mkdir()
    costume = _vault_costume(tmp_path / 'storage', monkeypatch, members={'PlFxGrMod.dat': b'costume-payload'})
    seen = []

    def on_card(real, src, dst):
        other_thread = []

        def probe():
            got = core_metadata.metadata_lock.acquire(blocking=False)
            other_thread.append(got)
            if got:
                core_metadata.metadata_lock.release()
        thread = threading.Thread(target=probe)
        thread.start()
        thread.join()
        seen.append({'beside it': Path(src).parent == Path(dst).parent, 'card yet': Path(dst).exists(),
                     'whole': Path(src).read_bytes() == b'rendered-portrait',
                     'lock free': other_thread[0]})
        return real(src, dst)
    _card_replace(monkeypatch, on_card)
    assert ap.keep_rendered_portrait(costume, b'rendered-portrait') is True
    assert seen == [{'beside it': True, 'card yet': False, 'whole': True, 'lock free': False}]
    assert (costume.parent / 'fox-mod_csp.png').read_bytes() == b'rendered-portrait'
    assert sorted(p.name for p in costume.parent.iterdir()) == ['fox-mod.zip', 'fox-mod_csp.png']


def test_a_card_write_cut_short_leaves_no_card_and_no_metadata_change(tmp_path, monkeypatch):
    (tmp_path / 'storage').mkdir()
    costume = _vault_costume(tmp_path / 'storage', monkeypatch, members={'PlFxGrMod.dat': b'costume-payload'})

    def crash(real, src, dst):
        raise OSError('the disk filled up mid-save')
    _card_replace(monkeypatch, crash)
    assert ap.keep_rendered_portrait(costume, b'rendered-portrait') is False
    assert sorted(p.name for p in costume.parent.iterdir()) == ['fox-mod.zip']   # no card, no temp
    skin = core_metadata.load_metadata()['characters']['Fox']['skins'][0]
    assert skin['has_csp'] is False and 'csp_filename' not in skin


@pytest.mark.parametrize('held', ['none', 'zip', 'standalone', 'alternate'])
def test_the_bar_asks_the_installs_own_check(fixture, monkeypatch, held):
    """Replace's "Making a portrait" text follows GET /install-portrait, which answers
    exactly as the install decides: it renders only for a costume with no portrait."""
    client, archive, _, _ = fixture
    members = {'PlFxGrMod.dat': b'costume-payload'}
    skin = {}
    if held == 'zip':
        members['csp.png'] = b'own-portrait'
    elif held == 'alternate':
        skin = {'active_csp_id': 'a1', 'alternate_csps': [
            {'id': 'a1', 'filename': 'fox-mod_csp_alt_1.png', 'pose_name': 'jump', 'is_hd': False}]}
    costume = _vault_costume(archive.parent, monkeypatch, members=members, skin=skin)
    if held == 'standalone':
        (costume.parent / 'fox-mod_csp.png').write_bytes(b'own-portrait')
    elif held == 'alternate':
        (costume.parent / 'fox-mod_csp_alt_1.png').write_bytes(b'alt-portrait')

    response = client.get('/api/mex/install-portrait', query_string={'costumePath': str(costume)})
    assert response.status_code == 200, response.json
    assert response.json == {'success': True, 'renders': held == 'none'}

    renders = _render(monkeypatch, b'rendered-portrait')
    temp = ap.prepare_install_zip(costume, core_metadata.load_metadata(), character='Fox', keep=[])
    if temp is not None:
        temp.unlink()
    assert bool(renders) == response.json['renders']   # the install agrees with the bar


def test_the_install_check_stays_inside_the_vault(fixture, tmp_path):
    client, _, _, _ = fixture
    outside = tmp_path / 'elsewhere.zip'
    with zipfile.ZipFile(outside, 'w') as z:
        z.writestr('PlFxGrMod.dat', b'costume-payload')
    response = client.get('/api/mex/install-portrait', query_string={'costumePath': str(outside)})
    assert response.status_code == 400
