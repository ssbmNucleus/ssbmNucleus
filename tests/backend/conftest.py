"""
Shared pytest fixtures for backend tests.

The headline fixture is `vault`, a temp-directory stand-in for the user's
`storage/` folder wired into the REAL `core.metadata` load/save path. Tests that
use it exercise actual metadata file IO (not monkeypatched lambdas), so the SAME
test will keep working when the storage backend swaps from metadata.json to
SQLite — that backend-agnostic property is the whole point of the Phase 0 safety
net for the vault-storage migration (see docs/VAULT_SQLITE_MIGRATION.md).

Usage:

    def test_something(vault):
        vault.write({'characters': {'Fox': {'skins': []}}})
        client = vault.client(storage_costumes, 'storage_costumes_bp')
        resp = client.post('/api/mex/storage/...', json={...})
        assert vault.read()['characters']['Fox']['skins'] == [...]
"""
import functools
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import uuid
from pathlib import Path, PurePath

import pytest
from flask import Flask


# SQLite in tests never waits for the disk. Every commit at the default
# synchronous=FULL flushes to the platter, and the assistant tests make a fresh
# chats.db and tasks.db per test and commit a dozen times a turn. In a checkout
# on a spinning disk (the randall-wt worktrees, under app/scratch, where
# core.config points tempfile) that was 65-230 ms a commit and about 5 s a
# download test, 138 s for four assistant files that take 4 s on an SSD; under
# load it ran into the tests' 5-second event timeouts. A flush only matters if
# the machine loses power mid-test. Patched before any app module is imported,
# so every connection the code under test opens gets it.
_sqlite_connect = sqlite3.connect


# The developer's real storage/nucleome.db holds credentials in its kv table
# (the Friends Discord session, the Patreon vault token). A test that forgets to
# point tracker.store.indexer.DB_PATH at tmp_path would read them, and a failing
# assert then prints a live token. Filled in below, once core.config is imported.
_REAL_CREDENTIAL_DBS = frozenset()


def _refuse_real_credential_db(database):
    if not _REAL_CREDENTIAL_DBS or not isinstance(database, (str, os.PathLike)):
        return
    name = os.fspath(database)
    if not isinstance(name, str) or name == ':memory:' or name.startswith('file:'):
        return
    if os.path.normcase(os.path.abspath(name)) in _REAL_CREDENTIAL_DBS:
        raise RuntimeError(
            f'Test opened the real {name}, which holds credentials. Point '
            'tracker.store.indexer.DB_PATH (or the path you connect to) at tmp_path.')


@functools.wraps(_sqlite_connect)
def _connect_without_flush(*args, **kwargs):
    _refuse_real_credential_db(args[0] if args else kwargs.get('database'))
    conn = _sqlite_connect(*args, **kwargs)
    try:
        conn.execute('PRAGMA synchronous=OFF')
    except sqlite3.DatabaseError:
        pass  # a corrupt or locked file reports itself at the caller's first statement, as before
    return conn


sqlite3.connect = _connect_without_flush

# Every test module historically inserts BACKEND_DIR itself; doing it here once
# (conftest imports before test collection) makes `import core.*` / `vault.*` / `shared.*`
# work without each test repeating the boilerplate.
# Path constants: defined once in tests/paths.py (repo/tests/backend/conftest.py is two levels
# below the repo root) and exposed here as module globals and as the `repo_paths` fixture.
from tests.paths import REPO, APP, BACKEND  # noqa: E402
BACKEND_DIR = BACKEND
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import core.metadata as core_metadata  # noqa: E402
import core.config as core_config      # noqa: E402

from tracker.store import indexer as tracker_indexer  # noqa: E402

_REAL_CREDENTIAL_DBS = frozenset(
    os.path.normcase(os.path.abspath(core_config.STORAGE_PATH / name)) for name in ('nucleome.db',))


# ---------------------------------------------------------------------------
# The data folder. core.config points STORAGE_PATH, SCRATCH_PATH (and
# tempfile and TMP/TEMP with it), OUTPUT_PATH and LOGS_PATH at the checkout's
# own app/storage, app/scratch, app/output and app/logs when it is first
# imported, and many modules copy those paths when they are imported
# (`from core.config import STORAGE_PATH`, `XDELTA_PATH = STORAGE_PATH /
# 'xdelta'`), some making the folder there and then. Patching core.config does
# not move the copies, so a test that set its own root still read and wrote
# the real one, and a full run left files in the checkout (issue 70). So:
#   - before collection imports the test modules, the run moves to a data
#     folder of its own under pytest's temp folder (pytest_sessionstart), and
#     the folders modules make at import are made there;
#   - each test gets its own storage, scratch, output and logs
#     (private_data_folders), and every app module's copy of a path inside one
#     of them follows it, as do tempfile and TMP/TEMP;
#   - the vault fixtures point the copies at their own storage the same way.
# The processor tools' log folder (NUCLEUS_LOGS_DIR) is the run's: their
# logger opens its file once per process, so it cannot follow each test.
# A few tests read real vanilla files from where the run started, read-only,
# through tests/backend/checkout_vanilla.py.
# Nothing should read nucleome.db while pytest collects, but if an import ever
# does, it gets the run's throwaway one; private_nucleome_db below gives each
# test its own.
# ---------------------------------------------------------------------------

#: The kinds of data folder, and the core.config path that names each.
_CONFIG_PATHS = {'storage': 'STORAGE_PATH', 'scratch': 'SCRATCH_PATH',
                 'output': 'OUTPUT_PATH', 'logs': 'LOGS_PATH'}


def _folder_key(*parts):
    return os.path.normcase(os.path.join(*parts))


class _DataFolders:
    def __init__(self, **folders):
        #: Every data folder so far (the checkout's own first): normcased path -> kind.
        self.roots = {}
        #: (module name, attribute) of every app module copy of a path inside one of them -> whether it
        #: named a folder when first seen (the module made it at import, so each test gets it made too).
        self.copies = {}
        self._scanned = {}          # module name -> id() of the module object last scanned
        self._app = _folder_key(str(APP), '')
        self.root = None            # this process's data folder, once the session starts
        for kind, folder in folders.items():
            self.learn(folder, kind)

    def learn(self, folder, kind):
        if not isinstance(folder, (str, os.PathLike)) or not os.path.isabs(folder):
            return
        key = _folder_key(str(Path(folder)))
        if not self._app.startswith(_folder_key(key, '')):   # never app/ itself or a folder above it
            self.roots[key] = kind

    def place(self, path):
        """(kind, parts below it) for a path inside a data folder, else None."""
        parts = path.parts
        for depth in range(len(parts), 0, -1):
            kind = self.roots.get(_folder_key(*parts[:depth]))
            if kind:
                return kind, parts[depth:]
        return None

    def scan(self):
        """Find the copies in app modules imported since the last scan."""
        for name, module in list(sys.modules.items()):
            if module is None or self._scanned.get(name) == id(module):
                continue
            if getattr(getattr(module, '__spec__', None), '_initializing', False):
                continue            # another thread is still importing it: next time
            self._scanned[name] = id(module)
            file = getattr(module, '__file__', None)
            if not isinstance(file, str) or not os.path.normcase(file).startswith(self._app):
                continue
            for attr, value in list(vars(module).items()):
                if isinstance(value, PurePath) and (name, attr) not in self.copies and self.place(value):
                    self.copies[(name, attr)] = Path(value).is_dir()

    def point(self, monkeypatch, **folders):
        """Point every copy inside a folder of a kind in `folders` at the same place in
        folders[kind]; a scratch also becomes tempfile's folder and TMP/TEMP/TMPDIR. With
        monkeypatch None it stays (the session's own folders), and the session's logs also
        become NUCLEUS_LOGS_DIR."""
        set_attr = setattr if monkeypatch is None else monkeypatch.setattr
        set_env = os.environ.__setitem__ if monkeypatch is None else monkeypatch.setenv
        for kind, folder in folders.items():
            self.learn(folder, kind)
        self.scan()
        for (name, attr), made in list(self.copies.items()):
            module = sys.modules.get(name)
            value = getattr(module, attr, None)
            place = self.place(value) if isinstance(value, PurePath) else None
            if place is None or place[0] not in folders:
                continue
            target = folders[place[0]].joinpath(*place[1])
            if made:
                target.mkdir(parents=True, exist_ok=True)
            if value != target:
                set_attr(module, attr, target)
        if 'scratch' in folders:
            set_attr(tempfile, 'tempdir', str(folders['scratch']))
            for key in ('TMP', 'TEMP', 'TMPDIR'):
                set_env(key, str(folders['scratch']))
        if 'logs' in folders and monkeypatch is None:
            os.environ['NUCLEUS_LOGS_DIR'] = str(folders['logs'])

    @staticmethod
    def make(folder):
        """A data folder of each kind inside `folder`: {kind: path}."""
        made = {kind: folder / kind for kind in _CONFIG_PATHS}
        for path in made.values():
            path.mkdir(parents=True, exist_ok=True)
        return made

    def start(self, root):
        """The session's data folder: what modules imported from now on (collection) copy."""
        self.root = Path(root)
        self.point(None, **self.make(self.root))

    def finish(self):
        """At a test's end, while its own patches still stand: learn the folders it set itself
        and the modules it imported."""
        for kind, attr in _CONFIG_PATHS.items():
            self.learn(getattr(core_config, attr, None), kind)
        self.learn(tempfile.tempdir, 'scratch')
        self.scan()

    @staticmethod
    def tidy(folder, test_id):
        """Once every fixture is torn down (a test may have patched shutil or os): a test's
        folder goes when no file was left in it; one that holds files says which test left them."""
        try:
            if any(path.is_file() for path in folder.rglob('*')):
                (folder / 'test.txt').write_text(test_id + '\n', encoding='utf-8')
                return
        except OSError:
            return
        shutil.rmtree(folder, ignore_errors=True)


_DATA = _DataFolders(**{kind: getattr(core_config, attr) for kind, attr in _CONFIG_PATHS.items()})
_TEST_FOLDER = pytest.StashKey[Path]()

# Notes the storage the run starts with before the session moves core.config away from it.
from tests.backend import checkout_vanilla  # noqa: E402


def pytest_sessionstart(session):
    """Before collection imports the test modules, which import most of the app."""
    factory = getattr(session.config, '_tmp_path_factory', None)
    if factory is not None:
        _DATA.start(factory.getbasetemp() / 'nucleus-data')


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    try:
        return (yield)
    finally:
        folder = item.stash.get(_TEST_FOLDER, None)
        if folder is not None:
            del item.stash[_TEST_FOLDER]
            _DATA.tidy(folder, item.nodeid)


@pytest.fixture(scope='session')
def repo_paths():
    """REPO / APP / BACKEND as a namespace (same values as the module globals)."""
    from types import SimpleNamespace
    return SimpleNamespace(REPO=REPO, APP=APP, BACKEND=BACKEND)


@pytest.fixture(autouse=True)
def disable_live_fast_routing(monkeypatch):
    """Existing provider fakes must never fall through to a real Gemini or Jev
    request. A turn now opens with a decision call, so the decision endpoint
    needs the same default-off treatment as the fast lane.

    Routing integration tests explicitly enable them and fake the HTTP boundary.
    """
    monkeypatch.setenv('NUCLEUS_FAST_ROUTING', '0')
    monkeypatch.setenv('NUCLEUS_JEV_ROUTING', '0')


@pytest.fixture(autouse=True)
def no_live_mod_website(monkeypatch):
    """Randall's website tests fake the public mods API (tests/backend/website_site.py).
    One that forgets must fail at once, not search the live ssbmnucleus.net. The
    opt-in live test puts back `website_site.REAL_API`."""
    posts = sys.modules.get('randall.website.website_posts')
    if posts is not None:
        def refuse(path, params=None):
            raise AssertionError(f'test reached the live mod website: GET {path}')
        monkeypatch.setattr(posts, '_api', refuse)

        def refuse_rpc(name, *args, **kwargs):
            raise AssertionError(f'test reached the live website RPC {name}')
        for module in (posts, sys.modules.get('randall.website.website')):
            if module is not None:
                monkeypatch.setattr(module, '_rpc', refuse_rpc)


@pytest.fixture(scope='session')
def _test_shots_base(tmp_path_factory):
    return tmp_path_factory.mktemp('test-shots')


@pytest.fixture(autouse=True)
def test_shots_stay_in_tmp(monkeypatch, _test_shots_base):
    """An in-game test or capture writes its screenshots under output/test-shots
    (projects.routes.test_in_game.SHOTS_ROOT). A test that drives one writes
    them to its own temp folder, never into the dev app's output."""
    tig = sys.modules.get('projects.routes.test_in_game')
    if tig is not None:
        monkeypatch.setattr(tig, 'SHOTS_ROOT', _test_shots_base / uuid.uuid4().hex)


# ---------------------------------------------------------------------------
# Process-wide state a test must not hand to the next one. pytest-xdist runs
# many files in one worker process, and which files share a worker changes
# from run to run, so a leak here shows up as a different test failing in
# different runs.
# ---------------------------------------------------------------------------

def _menu_ref_derivations():
    return {t for t in threading.enumerate() if t.name == 'menu-refs-derive'}


@pytest.fixture
def isolated_viewer_folders():
    """Both viewer creation and cleanup must see the same folder registry."""
    from core.viewer_tools import viewer_folders, viewer_folders_lock

    with viewer_folders_lock:
        previous = viewer_folders.copy()
        viewer_folders.clear()
    try:
        yield
    finally:
        with viewer_folders_lock:
            viewer_folders.clear()
            viewer_folders.update(previous)


@pytest.fixture(autouse=True)
def open_project_is_per_test(monkeypatch):
    """The open project (core.state) is a module global. Tests that opened one
    and never closed it left it open for every later test in the worker, and a
    route that writes the build (costumes' import, restore-vanilla) then tried
    to lock a project directory pytest had already deleted ("No such build
    directory: ...test_remove_route_deletes_vari0/project").

    Opening a project through set_project_path also starts the menu-ref
    derivation thread, which runs HSDRawViewer on that project and publishes
    into utility/assets/menu_refs with os.replace. A test must not leave that
    thread running into the next one, so it is waited for here.
    """
    from core import state
    monkeypatch.setattr(state, '_current_project_path', state._current_project_path)
    monkeypatch.setattr(state, '_mex_manager', state._mex_manager)
    before = _menu_ref_derivations()
    yield
    for thread in _menu_ref_derivations() - before:
        thread.join(timeout=120)


@pytest.fixture
def open_project(monkeypatch):
    """Open a project for one test without set_project_path's side effect.

    set_project_path also starts the menu-ref derivation thread, which exports
    the test project's GmPause / IfAll with HSDRawViewer and publishes the
    result over the developer's real utility/assets/menu_refs. Setting the
    state directly is what opening a project means for these tests; it is
    undone when the test ends.
    """
    from core import state

    def open_(project_path):
        monkeypatch.setattr(state, '_current_project_path', Path(project_path))
        monkeypatch.setattr(state, '_mex_manager', None)
    return open_


@pytest.fixture(autouse=True)
def nucleus_api_workspace_is_per_test():
    """nucleus_api caches its workspace root keyed by the NUCLEUS_API_WORKSPACE
    string, together with the directory's identity. Tests point that variable
    at tmp_path, and pytest hands a deleted tmp_path's name to the next test
    with the same 30-character prefix (test_a_stale_approval_is_rejected_when_
    the_build_moved and ..._the_artifact_moved both get
    test_a_stale_approval_is_rejec0). The cache then answered with the identity
    of the deleted directory and refused the new one as "replaced". A test
    starts and ends with nothing installed.
    """
    def forget():
        workspace = sys.modules.get('nucleus_api._workspace')
        if workspace is not None:
            workspace.reset_workspace()
    forget()
    yield
    forget()


@pytest.fixture(autouse=True)
def private_data_folders(request, tmp_path_factory, monkeypatch):
    """Each test has a storage, scratch, output and logs of its own, never the checkout's app/storage,
    app/scratch, app/output and app/logs (see _DataFolders): core.config's STORAGE_PATH, SCRATCH_PATH,
    OUTPUT_PATH and LOGS_PATH, every app module's import-time copy of a path inside them, tempfile's
    folder and TMP/TEMP/TMPDIR.

    The scratch is shared by every xdist worker otherwise. The website quarantine reads it at
    call time, and each process empties its quarantine folder on first use, so one worker
    deleted the objects another worker was reading (PermissionError on a delete-pending .bin).
    Both sit beside the test's tmp_path, on its drive: a temp file the app moves into the
    Vault stays on one drive, as it does in the app's own data folder. A test's folder is
    removed afterwards unless it left a file there.
    """
    if _DATA.root is None:      # this conftest was not loaded before the session started
        _DATA.start(tmp_path_factory.getbasetemp() / 'nucleus-data')
    folder = _DATA.root / 'tests' / uuid.uuid4().hex[:12]
    request.node.stash[_TEST_FOLDER] = folder       # tidied by pytest_runtest_teardown
    _DATA.point(monkeypatch, **_DATA.make(folder))
    yield
    _DATA.finish()


@pytest.fixture
def checkout_storage():
    """The storage the run started with (checkout_vanilla.STORAGE). A test of the route itself
    overrides it with a stand-in."""
    return checkout_vanilla.STORAGE


@pytest.fixture
def checkout_vanilla_refs(monkeypatch, checkout_storage):
    """For a test that needs real vanilla files: vanilla_refs also finds the reference files and
    the recorded vanilla ISO of the storage the run started with, read-only, as the test did
    before each test had a storage of its own (tests/backend/checkout_vanilla.py)."""
    checkout_vanilla.route(monkeypatch, checkout_storage)


@pytest.fixture(autouse=True)
def private_nucleome_db(tmp_path_factory, monkeypatch):
    """tracker.store.indexer.DB_PATH is the real storage/nucleome.db, whose kv
    table holds the developer's Friends Discord session and Patreon vault token.
    Every test starts on its own empty database (created only if something
    connects); tests that seed one still monkeypatch DB_PATH themselves.
    """
    root = tmp_path_factory.getbasetemp() / 'nucleome'
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(tracker_indexer, 'DB_PATH', root / f'{uuid.uuid4().hex}.db')


@pytest.fixture(autouse=True)
def no_real_slippi_account(monkeypatch):
    """play.accounts looks for the Slippi Launcher's user.json, which on a developer's machine is
    their real account file and holds its play key. No test reads it or copies it into a temp
    folder: every test starts with no Slippi Launcher file, and one that needs an account points
    `launcher_user_files` at made-up files of its own.
    """
    from play import accounts
    launcher_user_files = accounts.launcher_user_files
    monkeypatch.setattr(accounts, 'launcher_user_files', lambda: [])
    return launcher_user_files


@pytest.fixture(autouse=True)
def no_real_unlocked_settings(tmp_path_factory, monkeypatch):
    """Tracker lists the replay folder chosen in a Nucleus Unlocked started outside Nucleus, from that
    game's settings file under LOCALAPPDATA (XDG_DATA_HOME on Linux and macOS;
    tracker/store/unlocked_replay_folder.py standalone_settings_file). On a developer's machine that is
    their real game's file. Every test starts with a LOCALAPPDATA, XDG_DATA_HOME and home (HOME,
    USERPROFILE: the fallback when XDG_DATA_HOME is unset) of its own that hold nothing; a test that needs
    the file writes it there. The folder is never created here.
    """
    root = tmp_path_factory.getbasetemp() / 'unlocked-settings' / uuid.uuid4().hex
    monkeypatch.setenv('LOCALAPPDATA', str(root / 'Local'))
    monkeypatch.setenv('XDG_DATA_HOME', str(root / 'share'))
    monkeypatch.setenv('HOME', str(root / 'home'))
    monkeypatch.setenv('USERPROFILE', str(root / 'home'))


@pytest.fixture(autouse=True)
def private_dolphin_pool(tmp_path_factory, monkeypatch):
    """shared.ingame.dolphin_lock.LOCK_PATH is this machine's real harness lock
    under %LOCALAPPDATA%, and the file beside it (harness-dolphin.json) says how
    many harness Dolphins the machine runs and which copies of Dolphin they
    are. On a dev machine set to several slots a boot neither waits for other
    Dolphins nor runs the stock one, and a test that assumed one slot failed
    there (2026-11-10). Every test starts on a machine of its own: no lock
    files, no machine file, no pool settings in the environment. The folder is
    created only if something takes a lock.
    """
    from shared.ingame import dolphin_lock
    root = tmp_path_factory.getbasetemp() / 'harness-lock' / uuid.uuid4().hex
    monkeypatch.setattr(dolphin_lock, 'LOCK_PATH', root / dolphin_lock.LOCK_PATH.name)
    monkeypatch.delenv('NUCLEUS_DOLPHIN_SLOTS', raising=False)
    monkeypatch.delenv('NUCLEUS_DOLPHIN_SLOT_DIR', raising=False)


@pytest.fixture(autouse=True)
def close_lab_sessions_left_open():
    """Skin/Stage Lab sessions deliberately outlive a turn (follow-up edits use
    them) and are capped at two. A test that runs a real turn -- a recolor
    workflow opens a private skin copy -- would otherwise leave a live viewer
    process behind, and every later open in this process fails with "Close an
    existing Skin Lab session first". Close only what this test opened."""
    labs = [sys.modules.get(name) for name in ('randall.recolor.skin_lab', 'randall.recolor.stage_lab')]
    before = {id(lab): set(lab._sessions) for lab in labs if lab is not None}
    yield
    for name in ('randall.recolor.skin_lab', 'randall.recolor.stage_lab'):
        lab = sys.modules.get(name)
        if lab is None:
            continue
        with lab._lock:
            for session_id in set(lab._sessions) - before.get(id(lab), set()):
                item = lab._sessions.pop(session_id, None)
                if item is None:
                    continue
                # Test doubles carry only some of these; a failed close must not
                # fail the test that already passed.
                for release in (lambda: item['timer'].cancel(), lambda: item['viewer'].close(),
                                lambda: item['scratch'].cleanup()):
                    try:
                        release()
                    except Exception:
                        pass


class VaultHarness:
    """A temp vault: real metadata IO + filesystem helpers + a wired Flask client."""

    def __init__(self, storage: Path, monkeypatch):
        self.storage = storage
        self.project_root = storage.parent
        self._mp = monkeypatch

    # ---- metadata IO (goes through the real core.metadata, redirected to tmp) ----
    def write(self, metadata: dict) -> dict:
        core_metadata.save_metadata(metadata)
        return metadata

    def read(self):
        return core_metadata.load_metadata()

    # ---- filesystem helpers ----
    def path(self, *parts) -> Path:
        p = self.storage.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def touch(self, *parts, data: bytes = b'x') -> Path:
        p = self.path(*parts)
        p.write_bytes(data)
        return p

    def add_costume_files(self, character, skin_id, *, csp=False, stock=False, hd=False):
        """Create the on-disk footprint that list_storage_costumes checks for."""
        self.touch(character, f'{skin_id}.zip')
        if csp:
            self.touch(character, f'{skin_id}_csp.png')
        if stock:
            self.touch(character, f'{skin_id}_stc.png')
        if hd:
            self.touch(character, f'{skin_id}_csp_hd.png')

    def add_stage_variant_zip(self, stage, variant_id):
        """Stage variant zips live at storage/das/<stage>/<id>.zip."""
        self.touch('das', stage, f'{variant_id}.zip')

    # ---- Flask client wired to this vault ----
    def client(self, module, bp_attr: str):
        """Build a test client for one blueprint, repointing its module-level
        STORAGE_PATH / PROJECT_ROOT at this temp vault. (Blueprints bind those
        names at import time, so patching core.config alone is not enough.)
        A blueprint package (vault/routes/storage_costumes/) splits its routes
        over submodules, each with its own binding: those are repointed too."""
        modules = [module]
        if hasattr(module, '__path__'):
            prefix = module.__name__ + '.'
            modules += [m for name, m in sorted(sys.modules.items())
                        if name.startswith(prefix) and m is not None]
        for mod in modules:
            if hasattr(mod, 'STORAGE_PATH'):
                self._mp.setattr(mod, 'STORAGE_PATH', self.storage)
            if hasattr(mod, 'PROJECT_ROOT'):
                self._mp.setattr(mod, 'PROJECT_ROOT', self.project_root)
        app = Flask(__name__)
        app.register_blueprint(getattr(module, bp_attr))
        return app.test_client()


@pytest.fixture
def vault(tmp_path, monkeypatch):
    storage = tmp_path / 'storage'
    storage.mkdir()
    # Redirect the canonical metadata file at the temp vault. core.metadata
    # resolves METADATA_FILE at call time, and every blueprint's load_metadata/
    # save_metadata is the same function object, so this one patch covers them all.
    monkeypatch.setattr(core_metadata, 'METADATA_FILE', storage / 'metadata.json')
    monkeypatch.setattr(core_config, 'STORAGE_PATH', storage, raising=False)
    # Default to the JSON backend (existing tests assert JSON-specific behavior).
    monkeypatch.setattr(core_config, 'VAULT_BACKEND', 'json', raising=False)
    monkeypatch.setattr(core_config, 'VAULT_DB_PATH', storage / 'vault.db', raising=False)
    monkeypatch.setattr(core_config, 'VAULT_DUAL_WRITE', False, raising=False)
    # And every module's import-time copy of the storage path (_DataFolders).
    _DATA.point(monkeypatch, storage=storage)
    return VaultHarness(storage, monkeypatch)


@pytest.fixture(params=['json', 'db'])
def dual_backend(request, tmp_path, monkeypatch):
    """Like `vault`, but parametrized over BOTH storage backends so a single
    test asserts identical behavior on JSON and SQLite — the equivalence proof
    for the metadata.json -> DB migration."""
    storage = tmp_path / 'storage'
    storage.mkdir()
    monkeypatch.setattr(core_metadata, 'METADATA_FILE', storage / 'metadata.json')
    monkeypatch.setattr(core_config, 'STORAGE_PATH', storage, raising=False)
    monkeypatch.setattr(core_config, 'VAULT_DB_PATH', storage / 'vault.db', raising=False)
    monkeypatch.setattr(core_config, 'VAULT_BACKEND', request.param, raising=False)
    # Test each backend in isolation; dual-write is covered by its own test.
    monkeypatch.setattr(core_config, 'VAULT_DUAL_WRITE', False, raising=False)
    _DATA.point(monkeypatch, storage=storage)
    harness = VaultHarness(storage, monkeypatch)
    harness.backend = request.param
    return harness


#: The Play test files written with the Windows stand-in client (melee_source.exe, the Windows feed).
#: test_play_linux.py hands each rule its platform instead, and is not one of them.
_WINDOWS_CLIENT_TESTS = frozenset({
    'test_play_adding', 'test_play_client_feed', 'test_play_launch', 'test_play_managed', 'test_play_routes',
    'test_play_shelf',
})


@pytest.fixture(autouse=True)
def _windows_client_tests_run_on_any_host(request, monkeypatch):
    """Those files check the Windows client's rules, so the platform is Windows for them whatever
    computer runs the tests (play/platforms.py host(); on Windows this changes nothing). What a test
    asks about the running computer itself (client.supported, paths) is not touched."""
    if request.module.__name__.rsplit('.', 1)[-1] in _WINDOWS_CLIENT_TESTS:
        from play import platforms
        monkeypatch.setattr(platforms, 'host', lambda: platforms.WINDOWS)
    yield
