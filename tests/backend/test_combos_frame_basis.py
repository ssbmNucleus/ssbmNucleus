"""Row-frame basis on rollback replays (the misaligned-clip fix).

Rollback netplay re-emits corrected frames as EXTRA post-frame events, and the
derived bundle keeps every one as a row — so `true_frame - start_frame` lands a
viewer earlier and earlier as re-emissions accumulate. extract_combos() now
records, next to the TRUE Slippi frames Dolphin seeks by, the row-frame basis
(first_frame + the port's post-frame ordinal, last occurrence wins) that bundle
viewers index by. On a clean replay the two are identical; each re-emission
before a combo shifts its row basis forward by one.
"""
import struct

import pytest

from tracker.combos.combo_index import extract_combos
from tracker.store.slp_meta import HEADER, CMD_POST_FRAME

# Damage states per combos.py: _is_damaged = 0x4B..0x5B
DMG_STATE = 0x50
IDLE_STATE = 0x0E   # Wait


def _post_frame(frame, port, state, percent, last_attack, stocks, size,
                *, hitstun=False, hit_by=6):
    ev = bytearray(size)
    struct.pack_into(">i", ev, 0x0, frame)
    ev[0x4] = port
    ev[0x5] = 0  # leader
    struct.pack_into(">H", ev, 0x7, state)
    struct.pack_into(">f", ev, 0x15, percent)
    ev[0x1D] = last_attack
    ev[0x1F] = hit_by
    ev[0x20] = stocks
    if size > 0x28 and hitstun:
        ev[0x28] = 0x02
    return bytes([CMD_POST_FRAME]) + bytes(ev)


def _build_slp(events, pf_size=0x21):
    """Minimal .slp: header + Event Payloads declaring only post-frame."""
    payloads = bytes([0x35, 4, CMD_POST_FRAME]) + struct.pack(">H", pf_size)
    raw = payloads + b"".join(events)
    return HEADER + struct.pack(">i", len(raw)) + raw


def _game(tmp_path, frames_spec, pf_size=0x21):
    """frames_spec: list of (frame, p0_percent, p1_state, p1_percent).
    Emits one post-frame per port per entry, in order — a repeated frame id
    models a rollback re-emission."""
    events = []
    for frame, p0_pct, p1_state, p1_pct in frames_spec:
        events.append(_post_frame(frame, 0, IDLE_STATE, p0_pct, 1, 4, pf_size))
        events.append(_post_frame(frame, 1, p1_state, p1_pct, 0, 4, pf_size))
    path = tmp_path / "g.slp"
    path.write_bytes(_build_slp(events, pf_size))
    return str(path)


def _spec_with_combo(start=-123):
    """Quiet lead-in, then a 3-hit combo on port 2 at frames 10..14."""
    spec = [(f, 0.0, IDLE_STATE, 0.0) for f in range(start, 10)]
    spec += [
        (10, 0.0, DMG_STATE, 10.0),
        (11, 0.0, DMG_STATE, 10.0),
        (12, 0.0, DMG_STATE, 22.0),
        (13, 0.0, DMG_STATE, 22.0),
        (14, 0.0, DMG_STATE, 31.0),
    ]
    spec += [(f, 0.0, IDLE_STATE, 31.0) for f in range(15, 80)]
    return spec


def test_clean_replay_row_basis_equals_true_frames(tmp_path):
    path = _game(tmp_path, _spec_with_combo())
    out = extract_combos(path, [1, 2])
    assert len(out) == 1
    c = out[0]
    assert c["start_frame"] == 10
    assert c["start_rf"] == c["start_frame"]
    assert c["end_rf"] == c["end_frame"]


def test_rollback_reemissions_shift_row_basis_only(tmp_path):
    spec = _spec_with_combo()
    # three rollback re-emissions before the combo: frames 3,4,5 re-emitted
    # (corrected values, same content here) right after their originals
    for i, f in enumerate((3, 4, 5)):
        idx = spec.index((f, 0.0, IDLE_STATE, 0.0))
        spec.insert(idx + 1, (f, 0.0, IDLE_STATE, 0.0))
    path = _game(tmp_path, spec)
    out = extract_combos(path, [1, 2])
    assert len(out) == 1
    c = out[0]
    # TRUE frames are untouched — Dolphin seeking must not move
    assert c["start_frame"] == 10
    # the viewer basis absorbs the three extra rows
    assert c["start_rf"] == c["start_frame"] + 3
    assert c["end_rf"] == c["end_frame"] + 3


def _fight(tmp_path, frames, *, old=False):
    """Encode (attacker, defender) frame rows, then use the shipped extractor."""
    size = 0x21 if old else 0x2F
    events = [
        _post_frame(frame, port, state, pct, move, stocks, size,
                    hitstun=stunned, hit_by=hit_by)
        for frame, fighters in frames
        for port, (state, pct, move, stocks, stunned, hit_by) in enumerate(fighters)
    ]
    path = tmp_path / "fight.slp"
    path.write_bytes(_build_slp(events, size))
    return [c for c in extract_combos(path, [1, 2]) if c["port"] == 1]


def _follow_up(tmp_path, gap, *, old=False, counterhit=False):
    quiet = (IDLE_STATE, 0, 0, 4, False, 6)
    attack = (0x45, 0, 17, 4, False, 6)
    frames = [(0, (quiet, quiet)), (1, (attack, (DMG_STATE, 10, 0, 4, True, 0)))]
    for f, (state, stunned) in enumerate(gap, 2):
        struck = counterhit and f >= 3
        attacker = (DMG_STATE, 7, 17, 4, True, 1) if struck else quiet
        frames.append((f, (attacker, (state, 10, 0, 4, stunned, 0))))
    frames.append((len(gap) + 2, (attack, (DMG_STATE, 20, 0, 4, True, 0))))
    return _fight(tmp_path, frames, old=old)


@pytest.mark.parametrize(("state", "stunned", "old"), [
    (0x4F, True, False),   # grounded hitstun
    (0x1D, True, False),   # hitstun flag even outside damage animations
    (0x4F, False, True),   # pre-2.0 damage-state fallback
    (0x5A, False, False),  # tumble after hitstun
    (0x26, False, False),  # DamageFall
    (0xB8, False, False),  # missed tech, lying down
    (0xBB, False, False),  # get-up attack
    (0xCA, False, False),  # wall tech
    (0xB5, False, False),  # shield stun
    (0xE0, False, False),  # held in a grab
    (0xF0, False, False),  # thrown
    (0x12F, False, False), # command thrown
])
def test_forced_states_keep_the_opener(tmp_path, state, stunned, old):
    (combo,) = _follow_up(tmp_path, [(state, stunned)] * 60, old=old)
    assert (combo["start_percent"], combo["end_percent"]) == (0, 20)
    assert [m["frame"] for m in combo["moves"]] == [1, 62]
    assert combo["true_combo"]


@pytest.mark.parametrize("state", [0x0E, 0x1D, 0xB3, 0x41, 0x4F])
def test_ground_air_shield_attacks_and_recovered_damage_spend_grace(tmp_path, state):
    (linked,) = _follow_up(tmp_path, [(state, False)] * 20)
    assert not linked["true_combo"]
    split = _follow_up(tmp_path, [(state, False)] * 21)
    assert [(c["start_percent"], c["end_percent"]) for c in split] == [(0, 10), (10, 20)]


def test_shield_stun_cannot_refresh_spent_actionable_frames(tmp_path):
    gap = [(0xB3, False)] * 11 + [(0xB5, False)] * 20 + [(0xB3, False)] * 10
    assert [c["start_frame"] for c in _follow_up(tmp_path, gap)] == [1, 43]


def test_counterhit_ends_the_exchange_inside_the_grace(tmp_path):
    assert [c["start_frame"] for c in _follow_up(
        tmp_path, [(0x41, False)] * 4, counterhit=True)] == [1, 6]


def test_dying_defender_keeps_kill_credit_until_stock_loss(tmp_path):
    idle = (IDLE_STATE, 0, 0, 4, False, 6)
    blow = (DMG_STATE, 15, 0, 4, True, 0)
    dying = (0x04, 15, 0, 4, False, 0)  # star KO before stock loss
    dead = (0x04, 0, 0, 3, False, 0)
    attacker = (0x45, 0, 17, 4, False, 6)
    frames = [(0, (idle, idle)), (1, (attacker, blow))]
    frames += [(f, (idle, dying)) for f in range(2, 62)]
    frames.append((62, (idle, dead)))
    (combo,) = _fight(tmp_path, frames)
    assert (combo["end_frame"], combo["end_percent"], combo["did_kill"]) == (62, 15, True)


@pytest.mark.parametrize("continuous_pressure", [False, True])
def test_falco_fox_kill_with_and_without_the_replay_control_gaps(tmp_path, continuous_pressure):
    # The reported timing and percents. In the continuous-pressure variant,
    # Fox remains forced between the early hits instead of resuming neutral.
    hits = {3919: (11.4, 17), 4001: (21.84, 17), 4137: (28.96, 21),
            4216: (38.92, 17), 4242: (45.72, 21), 4290: (52.04, 21),
            4303: (62.12, 17)}
    pct, move = 0, 0
    frames = []
    for f in range(3918, 4351):
        if f in hits:
            pct, move = hits[f]
        state, stunned = 0x5A, True
        if (f == 3918 or 4281 <= f <= 4289 or (not continuous_pressure
                and (3940 <= f < 4001 or 4009 <= f < 4137))):
            state, stunned = 0x1D, False
        elif 4141 <= f < 4216:
            state, stunned = 0xBB, False
        dead = f >= 4345
        frames.append((f, (
            (move if f in hits else IDLE_STATE, 81.56, move, 4, False, 6),
            (0 if dead else state, pct, 0, 2 if dead else 3, stunned and not dead, 0),
        )))
    rows = _fight(tmp_path, frames)
    assert [c["start_frame"] for c in rows] == ([3919] if continuous_pressure else [3919, 4001, 4137])
    kill = rows[-1]
    assert (kill["start_percent"], round(kill["end_percent"]), kill["end_frame"]) == (
        0 if continuous_pressure else 21.8, 62, 4345)
    assert kill["did_kill"] and not kill["true_combo"]
    assert [m["frame"] for m in kill["moves"]] == list(hits)[0 if continuous_pressure else 2:]


def test_upload_prefers_row_basis(tmp_path):
    """_combos_for ships start_rf/end_rf as the wire start/end_frame."""
    import sqlite3
    from tracker.cloud import vault_client

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE combos (
        game_id INTEGER, port INTEGER, character INTEGER, code TEXT,
        opp_character INTEGER, opp_code TEXT, start_frame INTEGER,
        end_frame INTEGER, hits INTEGER, damage REAL, did_kill INTEGER,
        moves_json TEXT, start_percent REAL, end_percent REAL,
        true_combo INTEGER, name TEXT, opp_name TEXT,
        start_rf INTEGER, end_rf INTEGER)""")
    # four moves: passes _worth_uploading's >= MIN_UPLOAD_MOVES(4) floor
    moves = ('[{"frame": 10, "move_id": 1, "hits": 1, "damage": 8.0},'
             ' {"frame": 20, "move_id": 2, "hits": 1, "damage": 8.0},'
             ' {"frame": 30, "move_id": 3, "hits": 1, "damage": 7.0},'
             ' {"frame": 40, "move_id": 4, "hits": 1, "damage": 7.0}]')
    conn.execute(
        "INSERT INTO combos VALUES (1,1,2,'A#1',9,'B#2',10,60,4,30.0,1,?,"
        "0.0,30.0,1,'a','b',13,63)", (moves,))
    conn.execute(
        "INSERT INTO combos VALUES (1,1,2,'A#1',9,'B#2',100,160,4,30.0,1,?,"
        "0.0,30.0,1,'a','b',NULL,NULL)", (moves,))
    out = vault_client._combos_for(conn, 1)
    assert [(c["start_frame"], c["end_frame"]) for c in out] == [
        (13, 63),      # row basis preferred
        (100, 160),    # pre-migration row falls back to true frames
    ]
