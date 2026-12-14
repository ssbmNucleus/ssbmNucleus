"""Tracker #79: an m-ex export crashed on a console running Slippi Nintendont
with its Tournament mods, at the stage select (DSI, store to 0x38).

Nintendont's Stage Striking hooks 80259C40 and writes through the vanilla SSS
icon table, which m-ex leaves empty. Every export carries a default code that
puts the original instruction back at that hook; these tests pin what it is."""
import struct

from core.gecko import _compiled_bytes, parse_ini, validate_source
from projects.install import export_job
from projects.install.required_codes import (
    NINTENDONT_SSS_GUARD_HEADER,
    NINTENDONT_SSS_GUARD_SOURCE,
    REQUIRED_CODE_NOTES,
    REQUIRED_GECKO_CODES,
)

HOOK = 0x80259C40          # Slippi's External/Stage Striking/Stage_Striking.asm "Address:"
CMPLWI_R0_0 = (10 << 26)   # cmplwi cr0, r0, 0: primary opcode 10, all fields zero


def _writes(source):
    """[(address, word)] of the 04 writes a Gecko source compiles to."""
    data, err, _ = _compiled_bytes(source)
    assert err is None
    out = []
    for i in range(0, len(data), 8):
        head, word = struct.unpack('>II', data[i:i + 8])
        assert head >> 24 == 0x04, 'the guard must be plain 32-bit writes'
        out.append((0x80000000 | (head & 0x01FFFFFF), word))
    return out


def test_every_export_carries_the_guard_as_a_default_code():
    assert (NINTENDONT_SSS_GUARD_HEADER, NINTENDONT_SSS_GUARD_SOURCE) in REQUIRED_GECKO_CODES
    assert validate_source(NINTENDONT_SSS_GUARD_SOURCE)['ok'] is True
    assert REQUIRED_CODE_NOTES[NINTENDONT_SSS_GUARD_HEADER.lower()] == \
        'Needed for Slippi Nintendont (console)'


def test_guard_restores_the_original_instruction_at_the_stage_striking_hook():
    assert _writes(NINTENDONT_SSS_GUARD_SOURCE) == [(HOOK, CMPLWI_R0_0)]


def test_guard_runs_after_skip_slippi_sss_and_touches_nothing_else():
    """It is the last default code, and no other default code writes the hook."""
    assert REQUIRED_GECKO_CODES[-1][0] == NINTENDONT_SSS_GUARD_HEADER
    for header, source in REQUIRED_GECKO_CODES[:-1]:
        data, err, _ = _compiled_bytes(source)
        assert err is None
        assert struct.pack('>I', 0x04000000 | (HOOK & 0x01FFFFFF)) not in data
        assert struct.pack('>I', 0xC2000000 | (HOOK & 0x01FFFFFF)) not in data


def test_export_adds_the_guard_with_mexcli(tmp_path, monkeypatch):
    cli = tmp_path / 'mexcli.exe'
    cli.write_bytes(b'placeholder')
    monkeypatch.setattr(export_job, 'MEXCLI_PATH', cli)
    calls = []

    class Done:
        returncode, stdout, stderr = 0, '{"success": true}', ''

    monkeypatch.setattr(export_job.subprocess, 'run',
                        lambda cmd, **kw: calls.append(cmd) or Done())
    export_job.ensure_required_gecko_codes(tmp_path / 'project.mexproj')

    added = [(cmd[3], cmd[4]) for cmd in calls if cmd[1] == 'add-code']
    assert added[-1] == (NINTENDONT_SSS_GUARD_HEADER, NINTENDONT_SSS_GUARD_SOURCE)


def test_guard_round_trips_through_codes_ini():
    ini = f"$!{NINTENDONT_SSS_GUARD_HEADER}\n{NINTENDONT_SSS_GUARD_SOURCE}\n"
    (code,) = parse_ini(ini)
    assert (code['name'], code['creator'], code['enabled']) == (
        'Slippi Nintendont Stage Select Fix', 'SSBM Nucleus', True)
    assert _writes(code['source']) == [(HOOK, CMPLWI_R0_0)]
