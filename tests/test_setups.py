"""Games for two to six players."""

import json
import random
import re
import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from diplomacy_web import bots, db, engine, play, setups
from diplomacy_web.app import create_app

NAMES = ["Ann", "Bo", "Cy", "Di", "Ed", "Flo", "Gus"]
SMALLER = [key for key in setups.SETUPS if key != "7"]
TURNS = 14


class Table:
    """A started game with a signed-in client for each player."""

    def __init__(self, path, setup):
        self.conn = db.create(path)
        code = play.create_game(self.conn, "http://test", setup)
        app = create_app(path)
        self.clients = {}
        for name in NAMES[:setups.SETUPS[setup].players]:
            self.clients[name] = app.test_client()
            self.clients[name].post(f"/join/{code}", data={"name": name, "pin": "1234"})

    @property
    def game(self):
        return play.get_game(self.conn)

    @property
    def state(self):
        return play.get_state(self.game)

    @property
    def players(self):
        return play.get_players(self.conn)

    def owner(self, power):
        return next((p for p in self.players if power in play.powers(p)), None)

    def slots(self, name):
        player = next(p for p in self.players if p["name"] == name)
        return play.order_slots(self.game, self.players, player)

    def set_state(self, **changes):
        self.conn.execute("UPDATE game SET state = ?", (json.dumps(self.state | changes),))

    def submit(self, name, orders=None):
        data = {f"order-{key}": order for key, order in (orders or {}).items()}
        return self.clients[name].post("/orders", data=data | {
            "action": "submit", "accepted": list(play.CONFIRMATIONS), "turn": self.game["turn"]})

    def everyone_submits(self, orders=None):
        """`orders` is {power: {slot key: order}}; anything else holds."""
        turn = self.game["turn"]
        for player in play.waiting_on(self.game, self.players):
            mine = {}
            for power in play.powers(player):
                mine |= (orders or {}).get(power, {})
            assert self.submit(player["name"], mine).status_code == 302
        assert self.game["turn"] == turn + 1


@pytest.fixture
def table(tmp_path):
    return lambda setup: Table(tmp_path / "game.db", setup)


def test_setups_match_the_source():
    seats = {key: {"/".join(seat) for seat in setup.seats}
             for key, setup in setups.SETUPS.items()}
    assert seats["4"] == {"ENGLAND", "AUSTRIA/FRANCE", "GERMANY/TURKEY", "ITALY/RUSSIA"}
    assert seats["3"] == {"AUSTRIA/ENGLAND/GERMANY", "ITALY/RUSSIA", "FRANCE/TURKEY"}
    assert seats["3-no-italy"] == {"AUSTRIA/ENGLAND", "FRANCE/RUSSIA", "GERMANY/TURKEY"}
    assert seats["3-lone-russia"] == {
        "RUSSIA", "ENGLAND/FRANCE/GERMANY", "AUSTRIA/ITALY/TURKEY"}
    assert seats["2"] == {"ENGLAND/FRANCE/RUSSIA", "AUSTRIA/GERMANY/TURKEY"}
    unplayed = {key: setup.unplayed for key, setup in setups.SETUPS.items() if setup.unplayed}
    assert unplayed == {"6": ["ITALY"], "5": ["GERMANY", "ITALY"], "3-no-italy": ["ITALY"],
                        "2": ["ITALY"]}


@pytest.mark.parametrize("setup", SMALLER)
def test_playing_each_setup(table, setup):
    """Bots choose for everyone, but the orders go through the site."""
    game, rng = table(setup), random.Random(4)
    assert game.game["status"] == "active"
    assert {tuple(play.powers(p)) for p in game.players} == set(setups.SETUPS[setup].seats)
    for _ in range(TURNS):
        state, players = game.state, game.players
        before = {p: state["units"][p] for p in engine.POWERS if p not in play.played(players)}
        for player in play.waiting_on(game.game, players):
            page = game.clients[player["name"]].get("/?latest=1", follow_redirects=True)
            assert page.status_code == 200
            orders = bots.choose_for_all(
                state, play.slots_by_power(game.game, players, player), play.powers(player),
                play.closed(game.game, players), "simple", rng)
            assert set(orders) == {slot["key"] for slot in game.slots(player["name"])}
            assert game.submit(player["name"], orders).status_code == 302
        for power, units in before.items():
            now = {u.lstrip("*") for u in game.state["units"][power]}
            assert now <= {u.lstrip("*") for u in units}, "unplayed units never move or grow"
        page = game.clients["Ann"].get(f"/turns/{game.game['turn'] - 1}")
        assert page.status_code == 200
        if game.game["status"] == "finished":
            break
    assert game.game["turn"] >= 5
    assert not any("*" in u for p in before for u in game.state["units"][p])


def test_unplayed_units_hold_and_disband(table):
    game = table("6")
    units = game.state["units"] | {"AUSTRIA": ["A TYR", "A TRI"], "FRANCE": ["A PIE"]}
    game.set_state(units=units)
    support = {"TYR": "A TYR S A TRI - VEN", "TRI": "A TRI - VEN"}
    assert "A PIE S A VEN" in [o["order"] for s in game.slots(game.owner("FRANCE")["name"])
                               for o in s["options"]], "anyone can support them"
    game.everyone_submits({"AUSTRIA": support, "FRANCE": {"PIE": "A PIE S A VEN"}})
    assert "A VEN" in game.state["units"]["ITALY"], "supported from outside, it holds"
    game.everyone_submits({"AUSTRIA": support})
    assert sorted(game.state["units"]["ITALY"]) == ["A ROM", "F NAP"]
    assert "A VEN" in game.state["units"]["AUSTRIA"]
    assert "Not played" in game.clients["Ann"].get("/?latest=1", follow_redirects=True).text


def test_one_player_orders_all_their_countries(table):
    game = table("3-lone-russia")
    west = game.owner("FRANCE")["name"]
    assert {slot["power"] for slot in game.slots(west)} == {"ENGLAND", "FRANCE", "GERMANY"}
    page = game.clients[west].get("/").text
    assert "You are playing England, France and Germany" in page
    assert Counter(re.findall(r'<g class="unit ([\w -]+) mine"', page)) == {
        "england": 3, "england shade-1": 3, "england shade-2": 3}
    # Their countries can help each other.
    game.everyone_submits({
        "FRANCE": {"PAR": "A PAR - BUR"}, "GERMANY": {"MUN": "A MUN S A PAR - BUR"}})
    assert "A BUR" in game.state["units"]["FRANCE"]


def test_builds_belong_to_each_country(table):
    game = table("4")
    state = game.state
    state["centers"]["FRANCE"] += ["SPA", "POR"]
    builds = state["builds"] | {"FRANCE": {"count": 2, "homes": ["BRE", "MAR", "PAR"]},
                                "AUSTRIA": {"count": -1, "homes": []}}
    units = state["units"] | {"FRANCE": ["A SPA", "F POR", "A BUR"]}
    state["centers"]["AUSTRIA"].remove("TRI")
    game.set_state(name="W1901A", builds=builds, units=units, centers=state["centers"])
    owner = game.owner("FRANCE")["name"]
    slots = {slot["key"]: slot["label"] for slot in game.slots(owner)}
    assert slots == {"AUSTRIA-0": "Disband 1 (Austria)", "FRANCE-0": "Build 1 (France)",
                     "FRANCE-1": "Build 2 (France)"}
    page = game.clients[owner].get("/").text
    assert page.count('class="slot builds"') == 1, "a country's builds are chosen together"
    assert all(f'name="order-{key}"' in page for key in slots)
    assert game.submit(owner, {"AUSTRIA-0": "A VIE D", "FRANCE-0": "A PAR B",
                               "FRANCE-1": "F PAR B"}).status_code == 400
    assert game.submit(owner, {"AUSTRIA-0": "A VIE D", "FRANCE-0": "A PAR B",
                               "FRANCE-1": "A PAR B"}).status_code == 400, "one unit per place"
    game.submit(owner, {"AUSTRIA-0": "A VIE D", "FRANCE-0": "A PAR B", "FRANCE-1": "F BRE B"})
    assert game.game["turn"] == 1
    assert {"A PAR", "F BRE"} <= set(game.state["units"]["FRANCE"])
    assert "A VIE" not in game.state["units"]["AUSTRIA"]


def test_italy_is_closed_then_joins_a_side(table):
    game = table("2")
    assert game.state["name"] == "S1914M"
    game.set_state(units=game.state["units"] | {
        "AUSTRIA": ["A TYR", "A TRI", "F ADR"], "FRANCE": ["A MAR", "F TYS"]})
    for name in game.clients:
        for slot in game.slots(name):
            for option in slot["options"]:
                into = engine._destination(option["order"])
                assert into not in setups.ITALIAN_TERRITORY, option["order"]
    austria = game.owner("AUSTRIA")["name"]
    assert game.submit(austria, {"TRI": "A TRI - VEN"}).status_code == 400
    game.everyone_submits()
    assert game.state["name"] == "F1914M" and game.owner("ITALY") is None
    game.everyone_submits()
    joined = game.owner("ITALY")
    assert joined is not None and game.state["name"][1:5] in ("1914", "1915")
    assert sum("coin toss" in entry["text"] for entry in play.get_log(game.conn)) == 1
    while game.state["name"] != "S1915M":
        game.everyone_submits()
    assert {"VEN", "ROM", "NAP"} <= {slot["key"] for slot in game.slots(joined["name"])}
    assert any(option["order"] == "A TYR - VEN" for slot in game.slots(austria)
               for option in slot["options"]), "and its territory opens"


def test_the_coin_toss_can_go_either_way(tmp_path):
    winners = set()
    for number in range(40):
        game = Table(tmp_path / f"{number}.db", "2")
        with db.transaction(game.conn):
            play._toss_for(game.conn, setups.SETUPS["2"], game.players)
        winners.add(play.powers(game.owner("ITALY"))[0])
        if len(winners) == 2:
            return
    pytest.fail("one side always won")


def _hand_over(game, centers):
    """Autumn, with `centers` {power: count} already held and nobody contesting them."""
    free, held = list(engine.CENTERS), {}
    for power, count in centers.items():
        held[power] = [free.pop(0) for _ in range(count)]
    everyone = {power: held.get(power, []) for power in engine.POWERS}
    game.set_state(name="F1920M", centers=everyone, influence=everyone,
                   units={p: [f"A {c}" for c in everyone[p][:1]] for p in engine.POWERS})


def test_two_players_need_24_in_total(table):
    game = table("2")
    with db.transaction(game.conn):
        play._toss_for(game.conn, setups.SETUPS["2"], game.players)
    _hand_over(game, {"FRANCE": 19, "ENGLAND": 4, "TURKEY": 5})
    game.everyone_submits()
    assert game.game["status"] == "active", "19 for one country, or 23 in all, isn't enough"
    _hand_over(game, {"FRANCE": 19, "ENGLAND": 5, "TURKEY": 5})
    game.everyone_submits()
    assert game.game["status"] == "finished"
    winner = game.owner("FRANCE")
    page = game.clients["Ann"].get("/?latest=1", follow_redirects=True).text
    assert f"{winner['name']} (" in page
    assert set(json.loads(game.game["winners"])) == set(play.powers(winner))
    assert game.state["name"] == "COMPLETED"


@pytest.mark.parametrize("england, won", [(7, False), (8, True)])
def test_shared_countries_win_with_18_in_total(table, england, won):
    game = table("3")
    _hand_over(game, {"AUSTRIA": 10, "ENGLAND": england, "RUSSIA": 5})
    game.everyone_submits()
    assert (game.game["status"] == "finished") == won
    if won:
        assert set(json.loads(game.game["winners"])) == {"AUSTRIA", "ENGLAND", "GERMANY"}


def test_last_player_left_wins(table):
    game = table("6")
    _hand_over(game, {"RUSSIA": 9, "ITALY": 3})
    game.everyone_submits()
    assert json.loads(game.game["winners"]) == ["RUSSIA"], "unplayed Italy doesn't count"


def test_draw_leaves_out_unplayed_countries(table):
    game = table("5")
    for client in game.clients.values():
        client.post("/draw", data={"turn": 0, "vote": "yes"})
    assert set(json.loads(game.game["winners"])) == {
        "AUSTRIA", "ENGLAND", "FRANCE", "RUSSIA", "TURKEY"}


def test_choosing_players_on_the_site(tmp_path):
    path = tmp_path / "game.db"
    client = create_app(path).test_client()
    form = {"name": "Ann", "pin": "1234"}
    assert client.post("/new-game", data=form | {"setup": "8"}).status_code == 400
    assert not path.exists()
    client.post("/new-game", data=form | {"setup": "2"})
    assert "all 2 players" in client.get("/").text
    with closing(db.connect(path)) as conn:
        play.join(conn, "Bo", "1234")
        assert play.get_game(conn)["status"] == "active"
        for player in play.get_players(conn):
            play.vote_draw(conn, player["id"], 0, True)
        assert 'value="2" selected' in client.get("/new-game").text
        client.post("/new-game", data={"setup": "5"})
        assert play.get_setup(play.get_game(conn)).players == 5


def test_games_from_before_setups_still_open(tmp_path):
    path = tmp_path / "game.db"
    Table(path, "7").conn.close()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("ALTER TABLE game DROP COLUMN setup")
        conn.commit()
    with closing(db.connect(path)) as conn:
        assert play.get_setup(play.get_game(conn)).players == 7
    db.connect(path).close()
