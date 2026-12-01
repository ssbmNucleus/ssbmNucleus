"""The read-only route to vanilla files for the tests that need them (tests/backend/checkout_vanilla.py).

Each test has a storage of its own, so the tests that read real vanilla DATs ask for
`checkout_vanilla_refs`, which also looks in the storage the run started with. Here that storage
is a stand-in: reference files in place, a recorded vanilla ISO elsewhere. The route reads them
and never writes there; what it extracts goes to the test's own storage.
"""
import json
import os
from pathlib import Path

import pytest

from core import config
from tests.backend import checkout_vanilla
from tests.backend.test_vanilla_refs import build_mini_iso
from tests.paths import APP

IN_PLACE = b'PlNs.dat in the starting storage'
ON_THE_DISC = b'PlKp.dat only on the recorded disc'


@pytest.fixture
def stand_in(tmp_path):
    """A starting storage that holds one reference file and records a vanilla ISO kept elsewhere,
    as on the dev machine."""
    storage = tmp_path / 'starting-storage'
    refs = checkout_vanilla.ref_files(storage)
    refs.mkdir(parents=True)
    (refs / 'PlNs.dat').write_bytes(IN_PLACE)
    disc = tmp_path / 'discs' / 'vanilla.iso'
    disc.parent.mkdir()
    build_mini_iso(disc, {'PlKp.dat': ON_THE_DISC, 'PlNs.dat': b'the disc copy, not used'})
    (storage / 'vanilla_iso.json').write_text(json.dumps({'path': str(disc)}), encoding='utf-8')
    return storage, disc


@pytest.fixture
def checkout_storage(stand_in):
    """The route's starting storage is the stand-in (conftest's fixture names the real one)."""
    return stand_in[0]


def _listing(*folders):
    """Every file under the folders: path -> (size, modified, bytes)."""
    return {path: (path.stat().st_size, path.stat().st_mtime_ns, path.read_bytes())
            for folder in folders for path in sorted(Path(folder).rglob('*')) if path.is_file()}


@pytest.mark.usefixtures('checkout_vanilla_refs')
def test_the_route_reads_the_starting_storage_in_place_and_extracts_into_the_tests_own(stand_in):
    storage, disc = stand_in
    before = _listing(storage, disc.parent)
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref, known_vanilla_iso

    found = ensure_vanilla_ref('PlNs.dat')
    assert found == checkout_vanilla.ref_files(storage) / 'PlNs.dat'
    assert found.read_bytes() == IN_PLACE

    assert known_vanilla_iso() == disc
    extracted = ensure_vanilla_ref('PlKp.dat')
    assert extracted == Path(config.STORAGE_PATH) / 'test-base' / 'files' / 'PlKp.dat'
    assert extracted.read_bytes() == ON_THE_DISC
    assert not extracted.is_relative_to(storage)

    assert ensure_vanilla_ref('PlMr.dat') is None                  # on neither
    assert ensure_vanilla_ref('../vanilla_iso.json') is None       # names only, as the app's own

    assert _listing(storage, disc.parent) == before


@pytest.mark.usefixtures('checkout_vanilla_refs')
def test_the_tests_own_reference_file_comes_first(stand_in):
    own = Path(config.STORAGE_PATH) / 'test-base' / 'files' / 'PlNs.dat'
    own.parent.mkdir(parents=True, exist_ok=True)       # another test in this worker may have made it
    made = not own.exists()
    if made:
        own.write_bytes(b'the test made its own')
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref
    try:
        assert ensure_vanilla_ref('PlNs.dat') == own
    finally:
        if made:
            own.unlink()


def test_without_the_route_a_test_finds_no_vanilla_files(stand_in):
    from shared.vanilla_extract.vanilla_refs import ensure_vanilla_ref, known_vanilla_iso
    assert ensure_vanilla_ref('PlNs.dat') is None
    assert known_vanilla_iso() is None


def test_the_real_menu_file_tests_look_in_the_starting_storage(stand_in, monkeypatch):
    from tests.backend.test_build_commit_transaction import _real_menu_files
    storage, _ = stand_in
    menu = storage / 'test-base' / 'files' / 'MnSlMap.usd'
    menu.write_bytes(b'a stand-in menu file')
    own = Path(config.STORAGE_PATH) / 'other' / 'files' / 'MnSlMap.usd'
    own.parent.mkdir(parents=True)
    own.write_bytes(b'in the test storage')
    monkeypatch.setattr(checkout_vanilla, 'STORAGE', storage)
    found = _real_menu_files('MnSlMap')
    assert menu in found and own not in found


def test_the_route_starts_from_the_storage_the_run_started_with(tmp_path_factory):
    assert checkout_vanilla.STORAGE != Path(config.STORAGE_PATH)
    assert not checkout_vanilla.STORAGE.is_relative_to(tmp_path_factory.getbasetemp())
    if not (os.environ.get('NUCLEUS_DATA_ROOT') or os.environ.get('NUCLEUS_STORAGE_DIR')):
        assert checkout_vanilla.STORAGE == APP / 'storage'
