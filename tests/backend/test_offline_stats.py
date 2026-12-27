"""Stats over offline games (console replays: no connect codes) the user marked themselves in, and the tool
that marks many at once (mark_my_games).

Every game is a synthetic row in a test index; no Slippi Launcher file is read.
"""
import json
from datetime import date, datetime, timedelta

import pytest
from flask import Flask

from core import jobs
from randall.assistant import tools
from randall.mcp import randall_tools
from tracker.mcp import data_tools
from tracker.mcp.mark_games import mark_my_games
from tracker.stats import aggregate, deep_stats
from tracker.store import identity, indexer

FOX, MARTH, FALCO, PEACH, GNW = 2, 9, 20, 12, 3
BLUE = 2                       # Falco's third costume
ME = "ME#1"
HUMAN, CPU = 0, 1


class Library:
    def __init__(self):
        self.conn = indexer.connect()
        self.next = 1

    def add(self, *seats, at="2026-05-01T18:00:00", stage=31, winner=1, teams=False):
        """One game. seats: (character, costume[, type[, code]]) for ports 1, 2..."""
        gid, self.next = self.next, self.next + 1
        players = [{"port": i + 1, "character": s[0], "costume": s[1], "type": s[2] if len(s) > 2 else HUMAN,
                    "code": s[3] if len(s) > 3 else None, "name": None} for i, s in enumerate(seats)]
        with self.conn:
            self.conn.execute(
                "INSERT INTO games(id, path, mtime, size, parse_ok, start_at, stage, is_teams, last_frame, duration_s,"
                " end_method, placements, players, final_state) VALUES(?,?,1,1,1,?,?,?,900,180,2,?,?,'{}')",
                (gid, f"synthetic-{gid}.slp", at, stage, int(teams),
                 json.dumps([0 if p["port"] == winner else 1 for p in players]), json.dumps(players)))
            self.conn.executemany(
                "INSERT INTO game_players(game_id, port, type, character, costume, code, name) VALUES(?,?,?,?,?,?,?)",
                [(gid, p["port"], p["type"], p["character"], p["costume"], p["code"], None) for p in players])
        return gid

    def online(self, mine=FOX, theirs=MARTH, **kw):
        return self.add((mine, 0, HUMAN, ME), (theirs, 0, HUMAN, "OPP#1"), **kw)

    def mark(self, gid, port):
        with self.conn:
            indexer.set_me_port(self.conn, gid, port)

    def marks(self):
        return {r["id"]: r["me_port"] for r in self.conn.execute(
            "SELECT id, me_port FROM games WHERE me_port IS NOT NULL")}

    def stats(self, source="online", codes=(ME,), **kw):
        return aggregate.compute_stats(self.conn, codes, source=source, **kw)


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(identity, "login_code", lambda: None)
    monkeypatch.setattr(jobs, "_root_override", tmp_path / "jobs")
    monkeypatch.delenv("NUCLEUS_NUCLEOME", raising=False)
    lib = Library()
    lib.emitted = []
    monkeypatch.setattr("tracker.mcp.common.emit", lambda event, payload: lib.emitted.append((event, payload)))
    yield lib
    lib.conn.close()


@pytest.fixture
def client(library):
    with library.conn:
        indexer.kv_set(library.conn, "user_codes", [ME])
    from tracker.routes.nucleome import nucleome_bp
    app = Flask("offline-stats-test")
    app.register_blueprint(nucleome_bp)
    return app.test_client()


# ------------------------------------------------------------------ the numbers

def test_marked_offline_games_count_under_offline_and_all_and_never_under_online(library):
    library.online(winner=1)
    won = library.add((FALCO, BLUE), (MARTH, 0), winner=1, at="2026-05-02T18:00:00")
    lost = library.add((FOX, 0), (FALCO, BLUE), winner=1, at="2026-05-03T18:00:00")
    library.add((FALCO, BLUE), (FOX, 0))                       # nobody marked
    library.mark(won, 1)
    library.mark(lost, 2)
    before = library.stats()
    assert before["overview"]["games"] == 1 and before["overview"]["wins"] == 1
    offline = library.stats("offline")
    assert [offline["overview"][k] for k in ("games", "wins", "losses")] == [2, 1, 1]
    assert offline["my_characters"][0]["character"] == FALCO and offline["my_characters"][0]["games"] == 2
    assert {m["character"]: m["wins"] for m in offline["matchups"]} == {MARTH: 1, FOX: 0}
    both = library.stats("all")
    assert [both["overview"][k] for k in ("games", "wins", "losses")] == [3, 2, 1]
    assert both["overview"]["last_at"] == "2026-05-03T18:00:00"
    assert library.stats("offline", codes=())["overview"]["games"] == 2      # no connect code needed
    assert library.stats("all", start="2026-05-02", my_char=FALCO)["overview"]["games"] == 2
    assert indexer.offline_single_counts(library.conn) == {"marked": 2, "unmarked": 1}


def test_practice_doubles_and_unmarked_games_never_count(library):
    cpu = library.add((FALCO, BLUE), (MARTH, 0, CPU))
    four = library.add((FALCO, BLUE), (MARTH, 0), (FOX, 0), (PEACH, 0), teams=True)
    library.mark(cpu, 1)
    library.mark(four, 1)
    assert library.stats("offline")["overview"]["games"] == 0
    assert indexer.offline_single_counts(library.conn) == {"marked": 0, "unmarked": 0}


def test_the_stats_routes_take_a_source_and_refuse_a_bad_one(library, client):
    library.online()
    library.mark(library.add((FALCO, BLUE), (MARTH, 0)), 1)
    library.add((FALCO, 0), (MARTH, 0))
    base = "/api/nucleome"
    plain = client.get(f"{base}/stats").get_json()
    assert plain["overview"]["games"] == 1 and plain["filters"]["source"] == "online"
    assert plain["offline_games"] == {"marked": 1, "unmarked": 1}
    assert client.get(f"{base}/stats?source=all").get_json()["overview"]["games"] == 2
    facets = {source: {c["character"]: c["games"] for c in client.get(
        f"{base}/replays/facets?source={source}").get_json()["my_characters"]} for source in indexer.STATS_SOURCES}
    assert facets == {"online": {FOX: 1}, "offline": {FALCO: 1}, "all": {FOX: 1, FALCO: 1}}
    for path in ("stats?source=wii", "replays/facets?source=wii", "deep/status?source=wii",
                 "deep/pack?character=2&source=wii", "deep/baselines?character=2&source=wii"):
        assert client.get(f"{base}/{path}").status_code == 400, path
    assert client.post(f"{base}/deep/start", json={"character": 2, "source": "wii"}).status_code == 400


def test_console_and_dolphin_times_together_still_make_sessions(library):
    """A Wii writes local time with no zone, Dolphin writes UTC: both in one list must not break it."""
    library.online(at="2026-05-01T18:00:00Z")
    library.mark(library.add((FALCO, BLUE), (MARTH, 0), at="2026-05-01T18:00:00"), 1)
    library.mark(library.add((FALCO, BLUE), (MARTH, 0), at=None), 1)
    both = library.stats("all")
    assert both["overview"]["games"] == 3 and sum(h["games"] for h in both["time_heatmap"]) == 2


# ------------------------------------------------------------------ deep stats

def _mined(library, gid, code, character=FALCO):
    deep_stats.ensure_schema(library.conn)
    columns = {"game_id": gid, "analyzer_version": deep_stats.ANALYZER_VERSION, "character": character,
               "start_at": "2026-05-01", "row": "{\"minutes\": 3}", "status": "complete", "replay_mtime": 1, "replay_size": 1,
               "perspective_code": code}
    with library.conn:
        library.conn.execute(f"INSERT OR REPLACE INTO deep_rows({', '.join(columns)}) "
                             f"VALUES({', '.join('?' for _ in columns)})", list(columns.values()))


def test_deep_stats_keep_offline_apart_and_ask_again_when_the_mark_moves(library, client):
    gid = library.add((FALCO, BLUE), (FALCO, 0))
    library.mark(gid, 1)
    assert deep_stats.char_status(library.conn, FALCO)["total"] == 0
    assert deep_stats.char_status(library.conn, FALCO, "offline")["pending"] == 1
    _mined(library, gid, "port:1")
    assert deep_stats.char_status(library.conn, FALCO, "offline")["pending"] == 0
    assert len(deep_stats._load_char_rows(library.conn, FALCO, "offline")) == 1
    assert len(deep_stats._load_char_rows(library.conn, FALCO, "all")) == 1
    assert deep_stats._load_char_rows(library.conn, FALCO) == []
    library.mark(gid, 2)
    assert deep_stats.char_status(library.conn, FALCO, "offline")["pending"] == 1
    assert deep_stats._load_char_rows(library.conn, FALCO, "offline") == []
    library.mark(gid, None)
    assert deep_stats.char_status(library.conn, FALCO, "offline")["total"] == 0


# ------------------------------------------------------------------ marking many

def test_all_the_blue_falco_games_today_as_me(library):
    today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    day = today.isoformat()
    first = library.add((FALCO, BLUE), (MARTH, 0), at=day)
    second = library.add((FOX, 0), (FALCO, BLUE), at=today.astimezone().isoformat())
    ditto = library.add((FALCO, BLUE), (FALCO, BLUE), at=day)
    red = library.add((FALCO, 1), (MARTH, 0), at=day)
    earlier = library.add((FALCO, BLUE), (MARTH, 0), at=(today - timedelta(days=3)).isoformat())
    undated = library.add((FALCO, BLUE), (MARTH, 0), at=None)
    practice = library.add((FALCO, BLUE), (MARTH, 0, CPU), at=day)
    online = library.add((FALCO, BLUE, HUMAN, ME), (MARTH, 0, HUMAN, "OPP#1"), at=day)
    ask = {"character": "Falco", "color": "blue", "date": "today"}

    dry = mark_my_games(**ask, dry_run=True)
    assert dry["dry_run"] and dry["would_be_marked"] == 2 and library.marks() == {} and library.emitted == []
    done = mark_my_games(**ask)
    assert done["marked"] == 2 and library.marks() == {first: 1, second: 2}
    assert {g["game_id"]: g["port"] for g in done["games"]} == {first: 1, second: 2}
    assert done["characters"] == {"Falco": 2}
    assert done["left_alone"] == {"more_than_one_player_fits": {"count": 1, "game_ids": [ditto]},
                                  "no_player_fits": {"count": 1, "game_ids": [red]},
                                  "no_date": {"count": 1, "game_ids": [undated]},
                                  "practice": {"count": 1, "game_ids": [practice]}}
    assert library.emitted == [("tracker_games_marked", {"count": 2})]
    assert library.stats("offline")["overview"]["games"] == 2
    again = mark_my_games(**ask)
    assert again["marked"] == 0 and again["left_alone"]["already_marked"]["count"] == 2
    assert earlier not in library.marks() and online not in library.marks()

    # the ditto is settled by the port
    assert mark_my_games(game_ids=[ditto], port=2)["marked"] == 1 and library.marks()[ditto] == 2
    gone = mark_my_games(**ask, unmark=True)
    assert gone["unmarked"] == 3 and library.marks() == {}


def test_a_mark_the_user_made_stays_unless_told_to_replace(library):
    gid = library.add((FALCO, BLUE), (MARTH, 0))
    library.mark(gid, 2)
    kept = mark_my_games(character="Falco")
    assert kept["marked"] == 0 and kept["left_alone"]["marked_as_another_player"]["game_ids"] == [gid]
    assert library.marks() == {gid: 2}
    assert mark_my_games(character="Falco", unmark=True)["unmarked"] == 0       # marked as the Marth
    assert mark_my_games(character="Falco", replace=True)["marked"] == 1 and library.marks() == {gid: 1}


def test_game_ids_never_reach_online_or_unknown_games(library):
    online, offline = library.online(), library.add((FALCO, BLUE), (MARTH, 0))
    done = mark_my_games(game_ids=[online, offline, 999], port=1)
    assert done["marked"] == 1 and library.marks() == {offline: 1}
    assert done["left_alone"]["not_an_offline_game"] == {"count": 2, "game_ids": [online, 999]}
    assert mark_my_games(game_ids=[online], unmark=True)["unmarked"] == 0


def test_stage_dates_and_doubles(library):
    bf = library.add((FALCO, 0), (MARTH, 0), stage=31, at="2026-04-30T23:30:00")
    fd = library.add((FALCO, 0), (MARTH, 0), stage=32, at="2026-05-01T00:30:00")
    four = library.add((FALCO, 0), (MARTH, 0), (FOX, 0), (PEACH, 0), teams=True, at="2026-05-09T12:00:00")
    assert mark_my_games(character="Falco", stage="FD", dry_run=True)["games"][0]["game_id"] == fd
    april = mark_my_games(character="Falco", date="2026-04")
    assert april["marked"] == 1 and library.marks() == {bf: 1}
    may = mark_my_games(character="Falco", since="2026-05-01", until="2026-05-31")
    assert may["marked"] == 2 and set(library.marks()) == {bf, fd, four} and may["not_in_stats"].startswith("1 of")
    assert library.stats("offline")["overview"]["games"] == 2


def test_dates_follow_this_computers_calendar(library):
    late = datetime(2026, 5, 1, 23, 30).astimezone()
    gid = library.add((FALCO, 0), (MARTH, 0),
                      at=(late - late.utcoffset()).replace(tzinfo=None).isoformat() + "Z")
    assert mark_my_games(character="Falco", date="2026-05-02", dry_run=True)["would_be_marked"] == 0
    assert mark_my_games(character="Falco", date="2026-05-01")["games"][0]["game_id"] == gid


@pytest.mark.parametrize("character, color, costume", [
    ("Falco", "blue", 2), ("Fox", "blue", 2), ("Fox", "red", 1), ("Fox", "orange", 1), ("Marth", "blue", 0),
    ("Mario", "red", 0), ("Captain Falcon", "blue", 5), ("DK", "black", 1), ("Game & Watch", "blue", 2),
    ("Peach", "white", 2), ("Samus", "purple", 4), ("Fox", 3, 3), ("Fox", "3", 3)])
def test_color_names_are_what_players_call_them(library, character, color, costume):
    from tracker.mcp.common import char_id
    who = char_id(character)
    gid = library.add((who, costume), (PEACH if who != PEACH else FOX, 0))
    library.add((who, costume + 1), (PEACH if who != PEACH else FOX, 0))
    assert [g["game_id"] for g in mark_my_games(character=character, color=color)["games"]] == [gid]


@pytest.mark.parametrize("arguments, words", [
    ({}, "Say which player"), ({"date": "today"}, "Say which player"), ({"unmark": True}, "which games to unmark"),
    ({"color": "blue"}, "needs a character"), ({"character": "Fox", "color": "beige"}, "not a costume color"),
    ({"character": "Fox", "color": "yellow"}, "no yellow costume"), ({"character": "Goku"}, "not a Melee character"),
    ({"character": "Fox", "date": "today", "since": "2026"}, "not both"), ({"port": 5}, "port must be"),
    ({"character": "Fox", "date": "last week"}, "must be a date"), ({"port": 1, "game_ids": []}, "game_ids must be"),
    ({"port": 1, "game_ids": ["1"]}, "game_ids must be"), ({"port": 1, "dry_run": "yes"}, "dry_run must be")])
def test_a_vague_or_wrong_request_changes_nothing(library, arguments, words):
    library.add((FOX, 0), (MARTH, 0))
    with pytest.raises(ValueError, match=words):
        mark_my_games(**arguments)
    assert library.marks() == {}


# ------------------------------------------------------------------ where the AIs find it

def test_randall_and_the_mcp_run_the_same_tool(library, monkeypatch):
    gid = library.add((FALCO, BLUE), (MARTH, 0))
    call = tools.prepare("mark_my_games", {"character": "Falco", "color": "blue", "dry_run": True})
    assert call.policy == "automatic" and tools.execute(call)["would_be_marked"] == 1
    listed = {tool["name"]: tool for tool in randall_tools.listed()}
    assert listed["mark_my_games"]["annotations"] == {
        "title": "Mark my games", "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
    result = randall_tools.call("mark_my_games", {"character": "Falco"}, app=None)
    assert not result["isError"] and library.marks() == {gid: 1}
    monkeypatch.setenv("NUCLEUS_NUCLEOME", "0")
    assert "mark_my_games" not in randall_tools.names()
    assert "mark_my_games" not in [tool["name"] for tool in randall_tools.listed()]
    with pytest.raises(tools.DisabledOperation):
        tools.prepare("mark_my_games", {"character": "Falco"})


def test_the_read_tools_take_a_source_without_a_connect_code(library):
    marked, bare = library.add((FALCO, BLUE), (MARTH, 0)), library.add((FOX, 0), (MARTH, 0), at="2026-04-01T18:00:00")
    library.mark(marked, 1)
    stats = data_tools.tracker_stats({"source": "offline", "group_by": "matchup"})
    assert stats["overview"]["games"] == 1 and stats["offline_games"] == {"marked": 1, "unmarked": 1}
    for source in ("offline", "all"):
        games = data_tools.tracker_games({"source": source})
        assert [g["game_id"] for g in games["games"]] == [marked, bare]
        assert games["games"][0]["result"] == "win" and "player" not in games["games"][1]
    assert data_tools.tracker_deep_stats({"character": "Falco", "source": "offline"})["coverage"]["total"] == 1
    with pytest.raises(ValueError, match="connect code"):
        data_tools.tracker_stats({})


def test_today_is_this_computers_day():
    from tracker.mcp.mark_games import _days
    today = date.today()
    assert _days("Today", None, None) == (today.isoformat(),) * 2
    assert _days(None, "yesterday", None) == ((today - timedelta(days=1)).isoformat(), None)
