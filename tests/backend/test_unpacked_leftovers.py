"""Unpacked program folders a killed backend left in the data scratch (core/unpacked_leftovers.py)."""
import os
import shutil
import subprocess
import sys
import time

import pytest

from core import unpacked_leftovers

windows = pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to delete a loaded DLL')
HOURS_AGO = time.time() - 5 * 3600


def _folder(scratch, name, mtime=HOURS_AGO):
    folder = scratch / name
    folder.mkdir()
    (folder / 'python313.dll').write_bytes(b'x')
    os.utime(folder, (mtime, mtime))
    return folder


@windows
def test_the_sweep_removes_old_leftovers_and_keeps_everything_else(tmp_path):
    _folder(tmp_path, '_MEI41202')
    (_folder(tmp_path, '_MEI999') / 'python313.dll').unlink()       # a sweep that did not finish
    os.utime(tmp_path / '_MEI999', (HOURS_AGO, HOURS_AGO))
    keep = {'_MEI777', '_MEInotes', 'viewer_abcdefgh'}
    _folder(tmp_path, '_MEI777', time.time())           # may still be unpacking
    _folder(tmp_path, '_MEInotes')
    _folder(tmp_path, 'viewer_abcdefgh')
    assert unpacked_leftovers.sweep(tmp_path) == 2
    assert {entry.name for entry in tmp_path.iterdir()} == keep


@windows
def test_a_folder_a_running_backend_uses_is_kept_whole_until_it_ends(tmp_path):
    folder = _folder(tmp_path, '_MEI5555')
    dll = folder / 'python313.dll'
    shutil.copy(os.path.join(os.environ['SystemRoot'], 'System32', 'version.dll'), dll)     # any DLL that loads
    (folder / 'base_library.zip').write_bytes(b'x')
    os.utime(folder, (HOURS_AGO, HOURS_AGO))
    running = subprocess.Popen([sys.executable, '-c', 'import ctypes, sys; ctypes.WinDLL(sys.argv[1]); print("up", flush=True); input()',
                                str(dll)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert running.stdout.readline().strip() == b'up'
        assert unpacked_leftovers.sweep(tmp_path) == 0
        assert {entry.name for entry in folder.iterdir()} == {'python313.dll', 'base_library.zip'}
    finally:
        running.communicate(b'\n')
    assert unpacked_leftovers.sweep(tmp_path) == 1


@windows
def test_the_backends_own_folder_is_kept(tmp_path, monkeypatch):
    own = _folder(tmp_path, '_MEI1234')
    monkeypatch.setattr(sys, '_MEIPASS', str(own), raising=False)
    assert unpacked_leftovers.sweep(tmp_path) == 0 and own.is_dir()
