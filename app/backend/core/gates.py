"""Release gates — the one table.

A gate hides a feature that is BUILT but not publicly released. Except for opt-in
features (explicitly enabled with ``1``), a gate defaults on. Set its environment
variable to exactly ``'0'``; ``electron/main.js`` does that for the gates marked
``packaged_off`` when it spawns the backend for a packaged build.

This module is the authority for the backend half. The other halves:

  * ``electron/main.js``  — sets the variables for packaged builds.
    ``tests/backend/test_gates.py`` fails if its list drifts from this table.
  * ``frontend/src/shared/config/features.js`` — the viewer half for the gates the
    UI can decide on its own (Combo Video, Randall). The rest are
    discovered at runtime by probing a route, so the viewer needs no flag.
  * ``docs/dev/ARCHITECTURE.md`` §7 — the human-readable version of this table.

Not a release gate, despite the name: ``NUCLEUS_VAULT_DB`` (which vault storage
backend to use) and ``NUCLEUS_VAULT_DUAL_WRITE``. Those live in ``core.config``.

The ``packaged_off`` gates are the **preview policy**: ``policy_env(preview)``
is the exact environment a packaged build hands the backend,
``docs/dev/PREVIEW-0.9.0.md`` is the table in prose, and
``tests/backend/test_preview_policy.py`` fails if ``main.js`` drifts.

A gate is also closed when its code is not in the checkout: the public source
drop (``tools/public_drop.py``) leaves some features' packages out,
and a clone of it runs as a dev checkout. See ``present()``.
"""
import os
import platform as system_platform
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import NamedTuple


class Gate(NamedTuple):
    env: str            # environment variable that turns it off (value '0')
    packaged_off: bool  # electron/main.js forces it off in packaged builds
    covers: str         # what disappears when it is off
    ui: str             # how the viewer finds out
    opt_in: bool = False


GATES: dict[str, Gate] = {
    'assistant': Gate(
        env='NUCLEUS_ASSISTANT', packaged_off=False,
        covers='Randall, the Nucleus assistant: the chat and its vault tools '
               '(/api/assistant/*) and the app MCP (/api/mcp). SHIPPED in 0.9.0, '
               'so main.js no longer forces this off; the variable stays as the '
               'kill switch, and setting packaged_off back to True (plus the '
               'main.js list) leaves the code out of a build again',
        ui='ASSISTANT_ENABLED in config/features.js (VITE_ASSISTANT_PREVIEW, '
           'which the build scripts set exactly when ship_guard.gate_ships says so)'),
    'nucleome': Gate(
        env='NUCLEUS_NUCLEOME', packaged_off=False,
        covers='the whole Tracker surface — SHIPPED in 0.7.0, so main.js no '
               'longer forces this off; the variable stays as the kill switch',
        ui='NUCLEOME_ENABLED in config/features.js'),
    'combo_video': Gate(
        env='NUCLEUS_COMBO_VIDEO', packaged_off=False,
        covers='Combo Video replay editor (/api/nucleome/combo-video)',
        ui='COMBO_VIDEO_ENABLED in config/features.js'),
    'randall': Gate(
        env='NUCLEUS_RANDALL', packaged_off=False,
        covers='Randall / the Tracker AI tab (/api/nucleome/coach/*), shipped in 0.11.0',
        ui='RANDALL_ENABLED in config/features.js (requires the coach source and AI build flag)'),
    'unlocked_fighters': Gate(
        env='NUCLEUS_UNLOCKED_FIGHTERS', packaged_off=False, opt_in=True,
        covers='Installed fighters in Unlocked, project rosters and standalone plugin exports',
        ui='unlockedFighters from /setup/status controls Export and Settings'),
    'play': Gate(
        env='NUCLEUS_PLAY', packaged_off=True,
        covers='Unlocked, the mode for the Nucleus game client: its '
               'shelf of games, the client it installs from the signed client feed and the '
               'export page\'s "Add to shelf" (/api/play/*). Packaged into a Play test build '
               '(NUCLEUS_PREVIEW_FEATURES=play), into Windows stable builds since 0.10.0 and '
               'into Linux stable builds since 0.10.1 and supported macOS stable builds',
        ui='PLAY_ENABLED in config/features.js (DEV-only fold; VITE_PLAY_PREVIEW, which '
           'build.bat sets exactly when ship_guard.gate_ships("play") says so)'),
    'vault': Gate(
        env='NUCLEUS_VAULT', packaged_off=False,
        covers='cloud vault: phone pairing, replay push, AND the launch '
               'autorun in tracker/cloud/vault_jobs.py — SHIPPED in 0.7.2 '
               '(the Patreon offer), so main.js no longer forces this off; '
               'the variable stays as the kill switch',
        ui='VaultSection hides on HTTP 404 from /api/nucleome/vault/status'),
    'build_commit': Gate(
        env='NUCLEUS_BUILD_COMMIT', packaged_off=True,
        covers='writing a prepared menu + code change INTO a managed build '
               '(nucleus_api.builds.commit_change and the approval endpoint '
               '/api/mex/builds/changes/<id>/approve). With it closed a change can '
               'still be prepared and inspected; committing it is refused outright '
               'rather than half-applied',
        ui='the approval card is not offered; commit_change returns '
           'outcome=build_commit_disabled'),
    'delivery': Gate(
        env='NUCLEUS_DELIVERY', packaged_off=True,
        covers='delivering a finished change INTO the build someone boots '
               '(randall/delivery/deliver.py). Delivery rebuilds and OVERWRITES that '
               'file, so it stays closed until the path has been exercised on '
               'real builds. Closed means refused with a sentence, never a '
               'partial success that reads like one',
        ui='the assistant offers no "deliver to my game" action; the call '
           'refuses with a typed state'),
    'wish_submit': Gate(
        env='NUCLEUS_WISH_SUBMIT', packaged_off=True,
        covers='sending a recorded feature request to the developer '
               '(POST /api/mex/wishes/<key>/submit). Wishes are still '
               'classified, recorded and counted LOCALLY when this is off — '
               'what the gate stops is anything leaving the machine, and '
               'anything CLAIMING that something left it',
        ui='probes GET /api/mex/wishes/<key>/review -> can_send'),
    'any_mod_download': Gate(
        env='NUCLEUS_ANY_MOD_DOWNLOAD', packaged_off=True,
        covers='Randall downloading ANY published mod from ssbmnucleus.net '
               '(file_type "other": menu files, whole-mod archives with no '
               'per-file export). With it closed the assistant still browses '
               'and inspects every post, and still downloads the three '
               'published EXPORT types (character_dat, stage_dat, '
               'effects_dat) it has always handled; anything else says so and '
               'points at the website download button on the mod page. Held while the '
               'archive containment, nested-budget and destination-binding '
               'work from the 2026-09-22 security review is under review',
        ui='can_download=false on the card and on each file; the refusal '
           'sentence names the website download instead'),
}


def enabled(name: str) -> bool:
    """Whether a gate is open, read from the environment at call time.

    Opt-in gates require exactly '1'. Other gates default on.
    """
    gate = GATES[name]
    value = os.environ.get(gate.env)
    return ((value == '1' if gate.opt_in else value != '0')
            and (name != 'randall' or enabled('assistant'))
            and present(name)
            and (name != 'play' or sys.platform != 'darwin' or mac_play_error() is None))


#: app/backend, where a source checkout keeps every package a gate can leave out.
_BACKEND = Path(__file__).resolve().parents[1]


def _on_disk(module: str) -> bool:
    """Whether backend module or package `module` has its source in this checkout.

    os.path, not pathlib: tests stub Path.is_file to prove a request opens no file,
    and a gate check must neither count as one nor read as "not there".
    """
    path = os.path.join(str(_BACKEND), *module.split('.'))
    return os.path.isfile(os.path.join(path, '__init__.py')) or os.path.isfile(path + '.py')


def present(name: str) -> bool:
    """Whether gate `name`'s code is in this checkout.

    The public source drop leaves some feature code out
    (core/build_smoke.py ``_GATED_PACKAGES``, excluded in tools/public_drop.py),
    and a clone of it is a dev checkout, where most gates default open. A gate
    whose packages are not on disk therefore reads closed, as in a stable
    build, and every call site skips it the same way. Only a missing package
    counts: an ImportError inside a package that is there still surfaces.

    Electron closes gated packages in frozen builds. The coach also checks for
    its package, since builds made from the public source drop omit it.
    """
    if getattr(sys, 'frozen', False):
        return name != 'randall' or (find_spec('randall') is not None
                                     and find_spec('randall.coach') is not None)
    from core.build_smoke import _GATED_PACKAGES
    return all(_on_disk(package) for package in _GATED_PACKAGES.get(name, ()))


#: The build scripts and mex_backend.spec use ship_guard.gate_ships('play') to include
#: the frontend and backend. The scripts write releaseFeatures=play into the packaged
#: manifest when the stable check passes, and Electron opens NUCLEUS_PLAY from it.
PLAY_IN_STABLE = True
PLAY_PLATFORMS = ('win32', 'linux', 'darwin')


def _under_rosetta():
    """Ask Darwin whether this x86_64 process is translated. Intel lacks this sysctl."""
    if sys.platform != 'darwin':
        return False
    import ctypes

    value = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(value))
    try:
        sysctl = ctypes.CDLL(None).sysctlbyname
    except AttributeError:
        return False
    sysctl.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                       ctypes.c_void_p, ctypes.c_size_t)
    return sysctl(b'sysctl.proc_translated', ctypes.byref(value), ctypes.byref(size), None, 0) == 0 and value.value == 1


def mac_play_error(*, machine=None, mac_version=None):
    """Why Play cannot run on this Mac. Shared by the build gate and the backend."""
    machine = system_platform.machine() if machine is None else machine
    if machine.lower() != 'arm64':
        if _under_rosetta():
            return 'Nucleus Unlocked is unavailable under Rosetta. Run the Apple silicon app and arm64 Python natively.'
        return 'Nucleus Unlocked requires an Apple silicon Mac.'
    version = system_platform.mac_ver()[0] if mac_version is None else mac_version
    major = version.partition('.')[0]
    if not major.isdecimal() or int(major) < 15:
        return 'Nucleus Unlocked requires macOS 15 or later.'
    return None


def release_features(platform=None, *, machine=None, mac_version=None) -> set[str]:
    """The packaged-off features a stable build opens for its build host."""
    platform = sys.platform if platform is None else platform
    if not PLAY_IN_STABLE or platform not in PLAY_PLATFORMS:
        return set()
    if platform == 'darwin' and mac_play_error(machine=machine, mac_version=mac_version):
        return set()
    return {'play'}


def packaged_off_env() -> list[str]:
    """The variables a packaged build sets to '0'. Mirrored by electron/main.js."""
    return [g.env for g in GATES.values() if g.packaged_off]


def delivery_enabled() -> bool:
    """Whether a finished change may be delivered into the build someone boots."""
    return enabled('delivery')


#: The gates a preview package may leave OPEN, each with the preview feature
#: that opens it (`NUCLEUS_PREVIEW_FEATURES=<feature>,...`, the build.bat
#: selector, written into the packaged manifest as `previewFeatures`).
#: Everything else marked `packaged_off` stays '0' in every package, preview
#: included — a preview opens a surface, not the write paths behind it.
#: Since 0.9.0 the assistant is not packaged_off, so its entry changes nothing
#: until it is held back again; then `assistant` opens it as before.
#: `play` opens Play (the Melee Unlocked launcher) for a local test build;
#: build.bat refuses it unless the build's version carries a prerelease tag,
#: so it cannot ride into a release (docs/dev/PREVIEW-0.9.0.md, "Play test builds").
PREVIEW_OPENS = {
    'NUCLEUS_ASSISTANT': 'assistant',
    'NUCLEUS_PLAY': 'play',
}
PREVIEW_OPEN_GATES = tuple(PREVIEW_OPENS)


def preview_features(value) -> set[str]:
    """The feature names in a packaged manifest's `previewFeatures` (build.bat writes
    a comma-separated string; a list is accepted too). Mirrors electron/main.js."""
    if isinstance(value, str):
        value = value.split(',')
    if not isinstance(value, (list, tuple, set, frozenset)):
        return set()
    return {f.strip().lower() for f in value if isinstance(f, str) and f.strip()}


def policy_env(preview: bool = False, features=None, release=None) -> dict[str, str]:
    """Exactly what a PACKAGED build puts in the backend's environment.

    `features` is the packaged manifest's `previewFeatures` — what build.bat
    writes there from `NUCLEUS_PREVIEW_FEATURES`. `preview=True` with no
    `features` is the 0.9.0 assistant preview (`previewFeatures=assistant`).
    `release` is its `releaseFeatures` — what build.bat writes there from
    `release_features()` (nothing while PLAY_IN_STABLE is False).
    The result is the whole contract: electron/main.js must produce this
    mapping and nothing else, and `tests/backend/test_preview_policy.py`
    asserts both halves agree.
    """
    if features is None:
        features = ('assistant',) if preview else ()
    wanted = preview_features(features) | preview_features(release or ())
    return {env: ('1' if PREVIEW_OPENS.get(env) in wanted else '0')
            for env in packaged_off_env()}


def preview_policy_env() -> dict[str, str]:
    """The packaged preview policy keeps the write paths shut."""
    return policy_env(preview=True)


def policy_summary() -> dict[str, str]:
    """Every gate as it stands in THIS process, right now."""
    return {g.env: ('1' if enabled(name) else '0') for name, g in GATES.items()}


def policy_log_line() -> str:
    """One line for the startup log, so a bug report names the live policy.

    Only the switches a preview build moves are listed: the whole table would
    be forty characters of noise per launch and is already in ARCHITECTURE §7.
    """
    interesting = [GATES['assistant'].env, GATES['randall'].env,
                   GATES['build_commit'].env, GATES['delivery'].env,
                   GATES['wish_submit'].env, GATES['play'].env]
    live = policy_summary()
    return ' '.join(f'{env}={live[env]}' for env in interesting)
