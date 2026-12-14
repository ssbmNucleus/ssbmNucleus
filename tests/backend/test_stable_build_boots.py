"""A packaged build boots without the unreleased features it leaves out.

Since 0.8.16 an installer does not carry the code of a closed gate at all
(tools/build/mex_backend.spec, RELEASE GATES). Since 0.9.0 a stable build
carries the assistant (Randall's chat, its tools and the app MCP). Combo Video
and the private Tracker coach ship in 0.11.0. Play ships on Windows, Linux, and
Apple silicon Macs on macOS 15 or later. A build can still hold the assistant
back (core/gates.py packaged_off) and leave out randall, nucleus_api,
shared.aiengine and shared.modellab. core/build_smoke.py names the packages per gate. This test
imports app.py with exactly those packages made unimportable and the packaged
policy in the environment (core.gates.policy_env, what electron/main.js hands
the backend), then checks which routes came up. A shipped module that still
imports a left-out package fails here instead of in an installed app that will
not start.
"""
import json
import subprocess
import sys

import pytest

from tests.backend.boot_env import backend_boot_env
from tests.paths import BACKEND

sys.path.insert(0, str(BACKEND))
from core import gates  # noqa: E402
from core.build_smoke import _GATED_PACKAGES  # noqa: E402


BOOT = r'''
import json, os, sys
BLOCKED = tuple(json.loads(sys.argv[1]))
for name in ('APPDATA', 'LOCALAPPDATA', 'USERPROFILE'):
    os.environ[name] = os.environ['NUCLEUS_DATA_ROOT']


class LeftOutOfTheBuild:
    def find_spec(self, name, path=None, target=None):
        if any(name == p or name.startswith(p + '.') for p in BLOCKED):
            raise ModuleNotFoundError(f'this build does not carry {name}', name=name)
        return None


sys.meta_path.insert(0, LeftOutOfTheBuild())
from tracker.video import anim_fetch
anim_fetch.ensure_anim_zips = lambda: None
mac = json.loads(sys.argv[2])
if mac:
    from types import SimpleNamespace
    from core import gates
    machine, version, translated = mac
    gates.sys = SimpleNamespace(platform='darwin')
    gates.system_platform = SimpleNamespace(machine=lambda: machine, mac_ver=lambda: (version, (), machine))
    gates._under_rosetta = lambda: translated
import app
rules = sorted(rule.rule for rule in app.app.url_map.iter_rules())
print('RULES ' + json.dumps({'rules': rules, 'blueprints': sorted(app.app.blueprints)}))
'''


#: What each packaged build carries, spelled out (not derived from gates.py).
STABLE_PACKAGES = {'assistant', 'combo_video'}
if (BACKEND / 'randall' / 'coach' / '__init__.py').is_file():
    STABLE_PACKAGES.add('randall')
BUILDS = {
    'stable-no-release-metadata': {'preview': False, 'ships': STABLE_PACKAGES},
    'stable-with-play': {'preview': False, 'ships': STABLE_PACKAGES | {'play'}, 'release': 'play'},
    'preview': {'preview': True, 'ships': STABLE_PACKAGES},
    # The assistant held back for a build: its code left out and its gate closed.
    'assistant-held': {'preview': False, 'ships': {'combo_video'}, 'env': {'NUCLEUS_ASSISTANT': '0'}},
}


def _boot(tmp_path, build, *, mac=None, overrides=None):
    shipped = BUILDS[build]['ships']
    blocked = [p for feature, packages in _GATED_PACKAGES.items()
               if feature not in shipped for p in packages]
    settings = gates.policy_env(preview=BUILDS[build]['preview'], release=BUILDS[build].get('release'))
    settings.update(BUILDS[build].get('env', {}))
    settings.update(overrides or {})
    env = backend_boot_env(tmp_path / 'data', **settings)
    result = subprocess.run([sys.executable, '-c', BOOT, json.dumps(blocked), json.dumps(mac)], cwd=BACKEND, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-4000:]
    line = next(line for line in result.stdout.splitlines() if line.startswith('RULES '))
    return json.loads(line[len('RULES '):])


def _has(rules, fragment):
    return [rule for rule in rules if fragment in rule]


@pytest.mark.parametrize('machine,version,translated,supported', [
    ('arm64', '15.0', False, True), ('arm64', '14.9', False, False),
    ('x86_64', '15.1', False, False), ('x86_64', '15.1', True, False),
])
def test_packaged_play_routes_follow_the_runtime_mac(tmp_path, machine, version, translated, supported):
    # This build carries Play and requests it in the packaged environment on every host.
    booted = _boot(tmp_path, 'stable-with-play', mac=(machine, version, translated))
    assert ('play' in booted['blueprints']) is supported
    assert bool(_has(booted['rules'], '/api/play/')) is supported
    assert ('/api/play/shelf/add' in booted['rules']) is supported
    assert '/api/nucleome/combo-video/export/start' in booted['rules']
    assert bool(_has(booted['rules'], '/api/nucleome/coach/')) == ('randall' in STABLE_PACKAGES)


def test_combo_video_kill_switch_closes_its_routes(tmp_path):
    booted = _boot(tmp_path, 'stable-with-play', overrides={'NUCLEUS_COMBO_VIDEO': '0'})
    assert 'combo_video' not in booted['blueprints']
    assert not _has(booted['rules'], '/api/nucleome/combo-video')


@pytest.mark.parametrize('build', list(BUILDS))
def test_packaged_backend_boots_without_the_left_out_packages(tmp_path, build):
    booted = _boot(tmp_path, build)
    rules, blueprints = booted['rules'], booted['blueprints']

    # The shipped surfaces are all there.
    for fragment in ('/api/mex/storage', '/api/nucleome', '/api/mex/codes', '/api/jobs'):
        assert _has(rules, fragment), f'{fragment} missing: the stable app lost a shipped route'
    assert _has(rules, '/api/mex/menus'), 'menus routes missing'
    # The MCP endpoint is always registered: without the assistant it answers with an error.
    assert '/api/mcp' in rules

    assert 'combo_video' in blueprints
    assert '/api/nucleome/combo-video/export/start' in rules
    assert bool(_has(rules, '/api/nucleome/coach/')) == ('randall' in BUILDS[build]['ships'])
    assert bool(_has(rules, '/api/play/')) == ('play' in BUILDS[build]['ships'])

    # The assistant and the build-change approval card it drives: every package since 0.9.0,
    # unless the build holds the assistant back.
    assistant_routes = _has(rules, '/api/assistant') + _has(rules, '/api/mex/builds/changes')
    if 'assistant' in BUILDS[build]['ships']:
        assert _has(rules, '/api/assistant') and _has(rules, '/api/mex/builds/changes')
        assert {'assistant', 'wishes', 'chat_reports'} <= set(blueprints)
    else:
        assert not assistant_routes, assistant_routes
        assert not {'assistant', 'wishes', 'chat_reports'} & set(blueprints)
