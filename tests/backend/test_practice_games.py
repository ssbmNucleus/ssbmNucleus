"""CPU and practice games are left out of Tracker's lists unless asked for.

They are still scanned, watchable and uploaded; only lists and their counts
change. The fixtures are what Nucleus Unlocked records (console_replays.py)."""
from contextlib import closing

import pytest

from tests.backend.console_replays import PRACTICE, STADIUM, TOGETHER, console_replay
from tests.backend.test_console_replays import API, FOX, console                    # noqa: F401
from tests.backend.test_slp_game_start_names import (NUCLEUS_PLAYERS, game_start,  # noqa: F401
                                                     library, metadata, replay)
from tests.backend.test_vault_raw_wiring import Transport
from tracker.cloud import vault_client
from tracker.combos import combo_index
from tracker.routes import combo_video, replays
from tracker.routes import combos as combos_routes
from tracker.stats.aggregate import compute_stats
from tracker.store import indexer

PLAYED = {"online", *TOGETHER}
EVERY = PLAYED | set(PRACTICE)


@pytest.fixture
def mixed(console, monkeypatch):                                      # noqa: F811
    """One online game, two offline games between people, and every kind of
    practice game, all in January 2026."""
    console.client.application.register_blueprint(combo_video.combo_video_bp)
    for name, data in {**PRACTICE, **STADIUM, **TOGETHER}.items():
        console.put(name + ".slp", data())
    console.put("online.slp", replay(game_start(NUCLEUS_PLAYERS), metadata()))
    assert console.scan()["added"] == len(EVERY) + len(STADIUM)
    console.id = lambda name: console.row(name + ".slp")["id"]
    names = {console.id(n): n for n in EVERY | set(STADIUM)}
    console.get = lambda path, **query: console.client.get(
        "/api/nucleome" + path, query_string=query).get_json()
    console.names = lambda rows: {names[r["id"]] for r in rows}
    return console


@pytest.mark.parametrize("codes", [["ONE#835"], []])
@pytest.mark.parametrize("practice,expected", [({}, PLAYED), ({"practice": 0}, PLAYED),
                                               ({"practice": 1}, EVERY)])
def test_the_list_and_its_counts_agree(mixed, monkeypatch, codes, practice, expected):
    """Target Test and Home-Run Contest have a stage or character no list can
    show, so they stay out either way, as before."""
    monkeypatch.setattr(replays, "_user_codes", lambda _conn: codes)
    got = mixed.get("/replays", **practice)
    assert mixed.names(got["games"]) == expected
    assert got["total"] == len(expected)
    assert mixed.get("/replays/months", **practice)["months"] == [
        {"ym": "2026-01", "count": len(expected)}]
    offline = mixed.get("/replays", result="offline", **practice)
    assert mixed.names(offline["games"]) == expected - {"online"}


def test_a_marked_practice_game_counts_only_where_it_is_listed(mixed):
    """Win and loss counts are worked out per game, on another path."""
    assert mixed.mark({mixed.id("cpu"): 1}).status_code == 200
    assert mixed.get("/replays/months", result="win")["months"] == [{"ym": "2026-01", "count": 1}]
    assert mixed.get("/replays/months", result="win", practice=1)["months"] == [{"ym": "2026-01", "count": 2}]


@pytest.mark.parametrize("scope", ["browser", "library", None])
def test_the_filter_menus_count_what_is_listed(mixed, scope):
    query = {"scope": scope} if scope else {}
    off, on = mixed.get("/replays/facets", **query), mixed.get("/replays/facets", practice=1, **query)
    stages = lambda f: {s["stage"]: s["games"] for s in f["stages"]}                 # noqa: E731
    fox = lambda f, side: {c["character"]: c["games"] for c in f[side]}.get(FOX, 0)  # noqa: E731
    assert stages(off) == {31: len(PLAYED)}
    assert stages(on) == {31: len(EVERY) - 1, 32: 1}              # Training was on 32
    if scope == "browser":
        assert fox(off, "my_characters") == len(TOGETHER)
        assert fox(on, "my_characters") == len(TOGETHER) + len(PRACTICE) + len(STADIUM)
    elif scope is None:                                           # your own games only
        assert off["my_characters"] == on["my_characters"]


def test_the_offer_to_mark_more_games_covers_only_listed_ones(mixed):
    mark = lambda **more: mixed.client.post(                                         # noqa: E731
        API + "/me", json={"marks": {mixed.id("versus"): 1}, **more}).get_json()["similar"]
    alike = lambda *names: {str(mixed.id(n)): 1 for n in names}                      # noqa: E731
    assert mark() == alike("four")
    assert mark(practice=True) == alike("four", "cpu", "two-and-cpu", "training", "solo")


def test_combo_video_pickers_and_combo_lists_leave_practice_out(mixed, monkeypatch):
    with closing(indexer.connect()) as conn:
        for name in ("online", "versus", "cpu", "training"):
            conn.execute("""INSERT INTO combos(game_id, port, opp_port, code, moves, start_frame, end_frame,
                                damage, moves_json) VALUES(?, 1, 2, ?, 5, 0, 60, 50, '[]')""",
                         (mixed.id(name), "ONE#835" if name == "online" else None))
        conn.commit()

    def combos(**query):
        got = mixed.get("/combos", **query)
        assert got["total"] == len(got["combos"])
        return mixed.names(c["game"] for c in got["combos"])
    assert combos(mine="clips") == {"online", "versus"}
    assert combos(mine="clips", practice=1) == {"online", "versus", "cpu", "training"}
    assert combos(mine="me") == combos(mine="me", practice=1) == {"online"}
    assert mixed.get("/combos/status")["counts"]["combos"] == 2
    assert mixed.get("/combos/status", practice=1)["counts"]["combos"] == 4
    assert mixed.names(mixed.get("/combo-video/replays")["games"]) == PLAYED
    assert mixed.names(mixed.get("/combo-video/replays", practice=1)["games"]) == EVERY
    monkeypatch.setattr(combos_routes, "_user_codes", lambda _conn: [])              # no codes yet
    assert combos(mine="me") == {"online", "versus"}


def test_hiding_changes_nothing_but_the_lists(mixed, monkeypatch):
    """Stats never counted them, combos are still extracted, and they are
    not uploaded (issue 198): only games between people go to the cloud."""
    monkeypatch.setattr(vault_client, "_codes_for_sync", lambda *_: {"ONE#835"})
    with closing(indexer.connect()) as conn:
        with_practice = compute_stats(conn, ["ONE#835"])
        assert {r["id"] for r in combo_index._candidates(conn)} >= {mixed.id("cpu"), mixed.id("training")}
        cloud = Transport(monkeypatch)
        assert vault_client.sync_raw("token", conn=conn)["pushed"] == len(PLAYED)
        assert len(cloud.games) == len(PLAYED)
        conn.execute(f"UPDATE games SET parse_ok = 0 WHERE id IN ({indexer.PRACTICE_GAME_IDS})")
        assert compute_stats(conn, ["ONE#835"]) == with_practice


def test_a_wii_game_between_two_people_is_listed_as_before(console):                 # noqa: F811
    console.put("game.slp", console_replay())
    console.scan()
    assert len(console.listed()) == len(console.listed("?practice=1")) == 1
