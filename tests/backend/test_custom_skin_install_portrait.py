"""A custom-character skin with no portrait installs with one (issue 71).

MexCLI saves a costume with no csp.png as `csp: null`, and the m-ex export then
shows Mario's first portrait for its slot. The skin gets the install rule
(core.active_portrait.install_portrait): a render of itself in the character's
default pose, else the character's default skin portrait."""
import json
import subprocess
import zipfile

import pytest
from flask import Flask

import core.config as core_config
import core.metadata as core_metadata
import projects.routes.custom_characters as route
from vault.catalog import custom_character_skins as skins


@pytest.fixture
def custom(tmp_path, monkeypatch):
    root = tmp_path / 'storage' / 'custom_characters'
    char_dir = root / 'wolf'
    (char_dir / 'skins').mkdir(parents=True)
    (char_dir / 'costumes').mkdir()
    (char_dir / 'fighter.json').write_text(json.dumps(
        {'name': 'Wolf', 'costumes': [{'file': {'fileName': 'PlWfNr.dat'}}]}), encoding='utf-8')
    (char_dir / 'costumes' / 'PlWfNr_csp.png').write_bytes(b'default-skin-portrait')
    with zipfile.ZipFile(char_dir / 'skins' / 'bare.zip', 'w') as z:
        z.writestr('PlWfBu.dat', b'wolf-costume')
    metadata = {'custom_characters': [{'slug': 'wolf', 'name': 'Wolf', 'default_pose': 'Stance',
                                       'added_skins': [{'id': 'bare', 'filename': 'bare.zip', 'has_csp': False}]}]}
    monkeypatch.setattr(core_metadata, 'METADATA_FILE', tmp_path / 'storage' / 'metadata.json')
    monkeypatch.setattr(core_config, 'VAULT_BACKEND', 'json', raising=False)
    core_metadata.save_metadata(metadata)
    monkeypatch.setattr(route, 'CUSTOM_CHARACTERS_PATH', root)
    monkeypatch.setattr(skins, 'CUSTOM_CHARACTERS_PATH', root)
    monkeypatch.setattr(route, 'get_current_project_path', lambda: tmp_path / 'project.mexproj')
    monkeypatch.setattr(route, 'reload_mex_manager', lambda: None)
    installed = []

    def run(cmd, **kwargs):
        with zipfile.ZipFile(cmd[-1]) as z:
            installed.append({name: z.read(name) for name in z.namelist()})
        return subprocess.CompletedProcess(cmd, 0, '{}', '')
    monkeypatch.setattr(route.subprocess, 'run', run)
    app = Flask(__name__)
    app.register_blueprint(route.custom_characters_bp)
    return app.test_client(), char_dir, installed


def _install(client):
    return client.post('/api/mex/custom-characters/install-skin',
                       json={'slug': 'wolf', 'skinId': 'bare', 'fighterName': 'Wolf'})


def test_a_skin_with_no_portrait_installs_with_a_render_and_files_it(custom, monkeypatch):
    client, char_dir, installed = custom
    poses = []

    def render(slug, dat_bytes, dat_filename, pose_name, scales=(1, 4)):
        poses.append((slug, dat_bytes, dat_filename, pose_name))
        return {1: b'pose-render'}
    monkeypatch.setattr(skins, '_custom_pose_render_bytes', render)
    response = _install(client)
    assert response.status_code == 200, response.get_json()
    assert installed == [{'PlWfBu.dat': b'wolf-costume', 'csp.png': b'pose-render'}]
    assert poses == [('wolf', b'wolf-costume', 'PlWfBu.dat', 'Stance')]
    # filed as the skin's main portrait; the skin zip itself is untouched
    assert (char_dir / 'skins' / 'bare_csp.png').read_bytes() == b'pose-render'
    skin = core_metadata.load_metadata()['custom_characters'][0]['added_skins'][0]
    assert (skin['has_csp'], skin['csp_source']) == (True, 'generated')
    assert zipfile.ZipFile(char_dir / 'skins' / 'bare.zip').namelist() == ['PlWfBu.dat']


def test_a_failed_render_falls_back_to_the_characters_default_skin_portrait(custom, monkeypatch):
    client, char_dir, installed = custom
    monkeypatch.setattr(skins, '_custom_pose_render_bytes', lambda *a, **kw: {})
    response = _install(client)
    assert response.status_code == 200, response.get_json()
    assert installed == [{'PlWfBu.dat': b'wolf-costume', 'csp.png': b'default-skin-portrait'}]
    assert not (char_dir / 'skins' / 'bare_csp.png').exists()


def test_a_skin_with_its_own_portrait_is_installed_as_it_is(custom, monkeypatch):
    client, char_dir, installed = custom
    with zipfile.ZipFile(char_dir / 'skins' / 'bare.zip', 'w') as z:
        z.writestr('PlWfBu.dat', b'wolf-costume')
        z.writestr('csp.png', b'own-portrait')
    monkeypatch.setattr(skins, '_custom_pose_render_bytes',
                        lambda *a, **kw: pytest.fail('a skin with a portrait is not rendered'))
    assert _install(client).status_code == 200
    assert installed == [{'PlWfBu.dat': b'wolf-costume', 'csp.png': b'own-portrait'}]
    assert not (char_dir / 'skins' / 'bare_csp.png').exists()
