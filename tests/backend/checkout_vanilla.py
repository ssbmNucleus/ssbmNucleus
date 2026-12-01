"""The vanilla files a few tests read from the storage the run started with (issue 70).

Every test has a storage of its own (conftest's private_data_folders), so
`ensure_vanilla_ref` and `known_vanilla_iso` look in an empty one. On main the
tests that need real vanilla DATs found them in the checkout's storage:
<storage>/test-base/files, or extracted from the vanilla ISO recorded in
<storage>/vanilla_iso.json. A test that needs them asks for the
`checkout_vanilla_refs` fixture, which routes it back:

    pytestmark = pytest.mark.usefixtures('checkout_vanilla_refs')

A reference file already in that storage is used where it is. One that is not
is extracted from the ISO recorded there into the test's own storage, as the
app would extract it into its own. Nothing here writes to the run's storage.

STORAGE is noted when conftest imports this module, before the session moves
core.config to a folder of its own.
"""
from pathlib import Path

import core.config as core_config

#: The storage the run started with: the checkout's app/storage, or NUCLEUS_STORAGE_DIR.
STORAGE = Path(core_config.STORAGE_PATH)


def ref_files(storage):
    """Where a storage keeps its vanilla reference files (vanilla_refs._refs_dir)."""
    return Path(storage) / 'test-base' / 'files'


def recorded_iso(storage):
    """The vanilla ISO recorded in that storage, if it is there."""
    from shared.game_path_record import read_record
    path = read_record(Path(storage) / 'vanilla_iso.json').get('path')
    try:
        return Path(path) if path and Path(path).is_file() else None
    except (OSError, ValueError):
        return None


def route(monkeypatch, storage=STORAGE):
    """For one test, `vanilla_refs.ensure_vanilla_ref` and `known_vanilla_iso` also find what
    `storage` holds, read-only, after what the test's own storage holds."""
    from shared.vanilla_extract import vanilla_refs

    own_ensure, own_known = vanilla_refs.ensure_vanilla_ref, vanilla_refs.known_vanilla_iso
    refs = ref_files(storage)

    def known_vanilla_iso():
        return own_known() or recorded_iso(storage)

    def ensure_vanilla_ref(target_file, storage_path=None):
        name = str(target_file)
        if (storage_path is None and Path(name).name == name
                and not (vanilla_refs._refs_dir() / name).exists()
                and (refs / name).is_file()):
            return refs / name
        # Not there: the app's own lookup, which extracts from known_vanilla_iso (above) into the
        # test's storage.
        return own_ensure(target_file, storage_path)

    monkeypatch.setattr(vanilla_refs, 'known_vanilla_iso', known_vanilla_iso)
    monkeypatch.setattr(vanilla_refs, 'ensure_vanilla_ref', ensure_vanilla_ref)
