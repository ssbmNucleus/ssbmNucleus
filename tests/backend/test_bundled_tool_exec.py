"""Bundled non-Windows tool binaries can run (issue 63).

0.10.0's Linux AppImage shipped utility/xdelta-linux/xdelta3 without its execute bit: git stored it
as 100644 (committed from Windows), and build-linux.sh set the bit on a hand-kept list that only
named unrar. Every Vault patch Play failed with "Permission denied", and an AppImage is read-only,
so the app could not fix it at run time. These tests hold the three layers of the fix.
"""
import os
import stat
import subprocess

import pytest

from tests.paths import REPO

ELF = b'\x7fELF'
MACHO = {b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xfe\xed\xfa\xcf', b'\xfe\xed\xfa\xce'}


def _tracked_tool_binaries():
    """(git mode, path) of every tracked ELF or Mach-O file in utility/<tool>-linux|mac/."""
    out = subprocess.run(['git', 'ls-files', '-s', '--', 'app/utility'], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout
    found = []
    for line in out.splitlines():
        meta, path = line.split('\t', 1)
        parts = path.split('/')
        if len(parts) != 4 or not (parts[2].endswith('-linux') or parts[2].endswith('-mac')):
            continue
        with open(REPO / path, 'rb') as f:
            magic = f.read(4)
        if magic == ELF or magic in MACHO:
            found.append((meta.split()[0], path))
    return found


def test_git_stores_every_bundled_tool_binary_as_executable():
    binaries = _tracked_tool_binaries()
    names = {p for _, p in binaries}
    assert 'app/utility/xdelta-linux/xdelta3' in names and 'app/utility/unrar-linux/unrar' in names
    assert [p for mode, p in binaries if mode != '100755'] == []


@pytest.mark.parametrize('script, folder', [('build-linux.sh', '*-linux'), ('build-macos.sh', '*-mac')])
def test_build_scripts_set_the_bit_on_every_tool_folder_not_a_list(script, folder):
    text = (REPO / 'tools' / 'build' / script).read_text(encoding='utf-8')
    assert f'for f in utility/{folder}/*; do' in text
    assert 'chmod +x "$f"' in text
    # The old hand-kept line is gone; a new tool folder is covered without editing the script.
    assert 'chmod +x utility/unrar-' not in text


@pytest.mark.skipif(os.name == 'nt', reason='execute bits are POSIX')
def test_runnable_uses_a_private_copy_when_the_bundled_file_cannot_be_fixed(tmp_path, monkeypatch):
    from core import bundled_tools
    bundled = tmp_path / 'ro' / 'xdelta-linux' / 'xdelta3'
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b'#!/bin/sh\necho ok\n')
    bundled.chmod(0o644)
    bundled.parent.chmod(0o555)                       # a read-only mount, as in an AppImage
    real_chmod = os.chmod
    monkeypatch.setattr(type(bundled), 'chmod', lambda self, mode: (_ for _ in ()).throw(PermissionError(self)))
    monkeypatch.setattr(bundled_tools.tempfile, 'gettempdir', lambda: str(tmp_path / 'tmp'))
    try:
        runnable = bundled_tools.runnable(bundled)
        assert runnable != bundled and os.access(runnable, os.X_OK)
        assert subprocess.run([str(runnable)], capture_output=True, text=True).stdout == 'ok\n'
        assert bundled_tools.runnable(bundled) == runnable   # the copy is reused, not rewritten
    finally:
        real_chmod(bundled.parent, 0o755)


@pytest.mark.skipif(os.name == 'nt', reason='execute bits are POSIX')
def test_runnable_sets_the_bit_in_place_where_it_can(tmp_path):
    from core import bundled_tools
    tool = tmp_path / 'unrar-linux' / 'unrar'
    tool.parent.mkdir()
    tool.write_bytes(b'#!/bin/sh\n')
    tool.chmod(0o644)
    assert bundled_tools.runnable(tool) == tool and tool.stat().st_mode & stat.S_IXUSR


def test_frontend_has_no_mojibake():
    """UTF-8 read as Latin-1 ("âœ•" for "✕") showed in the Play error card of 0.10.0."""
    out = subprocess.run(['git', 'ls-files', '--', 'app/frontend/src'], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout.split()
    bad = []
    for path in out:
        if not path.endswith(('.js', '.jsx', '.css', '.html')):
            continue
        text = (REPO / path).read_text(encoding='utf-8', errors='replace')
        if 'âœ' in text or 'â€' in text:
            bad.append(path)
    assert bad == []
