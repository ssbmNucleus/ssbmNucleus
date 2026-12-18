"""Situation events carry a damage swing over the next 3 seconds. A stock
resets percent to 0, so a kill inside the window used to read as the
opponent's percent FALLING: the best outcome scored as a large negative swing
(Master Falcos' ledge roll averaged -54 in the shipped tier table)."""
import pytest

from tests.backend.test_game_trace import INT_FALCO, INT_FOX, build_slp
from tracker.stats import analyzer
from tracker.stats.pack_math import oos_table

_WAIT, _CLIFF_WAIT, _CLIFF_ROLL = 14, 253, 258
_GRAB, _ROLL = 100, 120          # Falco hangs on the ledge, then rolls up


def _game(tmp_path, fox_dies=None, falco_dies=None, fox_hit=None, falco_hit=None):
    """Falco (port 1) grabs the ledge at 100 and ledge-rolls at 120. Inside
    the 3 seconds after the roll, either player can lose a stock (percent back
    to 0) or take one hit, at the frame given."""
    def stocks(f, dies):
        return 3 if dies is not None and f >= dies else 4

    def pct(f, start, dies, hit, dmg):
        if dies is not None and f >= dies:
            return 0.0
        return start + (dmg if hit is not None and f >= hit else 0.0)

    frames = []
    for f in range(-123, 700):
        falco_state = (_CLIFF_WAIT if _GRAB <= f < _ROLL
                       else _CLIFF_ROLL if _ROLL <= f < _ROLL + 30 else _WAIT)
        frames.append((f, {
            0: {"internal": INT_FOX, "x": 0.0, "stocks": stocks(f, fox_dies),
                "pct": pct(f, 90.0, fox_dies, fox_hit, 12.0)},
            1: {"internal": INT_FALCO, "x": 60.0, "state": falco_state,
                "stocks": stocks(f, falco_dies),
                "pct": pct(f, 40.0, falco_dies, falco_hit, 5.0)},
        }))
    path = tmp_path / "ledge.slp"
    path.write_bytes(build_slp(frames))
    return str(path)


def _ledge_event(path):
    _fox, falco = analyzer.analyze_game(path, min_frames=1)
    assert [e[0] for e in falco["ledge"]] == ["ledge roll"]
    assert falco["swing_rule"] == analyzer.SWING_RULE == 2
    return falco["ledge"][0]


def test_a_stock_taken_in_the_window_is_a_gain_not_a_loss(tmp_path):
    # Fox was at 90%: read as percent, his death is 0 - 90 = a -90 swing
    assert _ledge_event(_game(tmp_path, fox_dies=200)) == ("ledge roll", 150.0, False)


def test_a_stock_lost_in_the_window_is_still_the_full_loss(tmp_path):
    assert _ledge_event(_game(tmp_path, falco_dies=200)) == ("ledge roll", -150.0, True)


def test_a_stock_each_is_even(tmp_path):
    assert _ledge_event(_game(tmp_path, fox_dies=180, falco_dies=220)) == ("ledge roll", 0.0, True)


def test_without_a_stock_the_swing_is_damage_dealt_minus_taken(tmp_path):
    assert _ledge_event(_game(tmp_path, fox_hit=150, falco_hit=160)) == ("ledge roll", 7.0, False)


def test_a_stock_after_the_window_does_not_count(tmp_path):
    late = _ROLL + analyzer.OOS_HORIZON + 1
    assert _ledge_event(_game(tmp_path, fox_dies=late, fox_hit=150)) == ("ledge roll", 12.0, False)


def test_an_option_that_takes_stocks_now_averages_positive():
    kills = [("ledge roll", 150.0, False)] * 3 + [("ledge roll", -4.0, False)]
    assert oos_table(kills)["options"]["ledge roll"]["avg_swing"] == pytest.approx(111.5)
