"""The ending screen, and the history it graphs."""

import json
import re

from diplomacy_web import db, engine, history, play, setups
from diplomacy_web.app import create_app


def position(name, **powers):
    """A position where each of `powers` has (centres, units)."""
    state = engine.new_state() | {"name": name}
    for power in engine.POWERS:
        centers, units = powers.get(power, ([], []))
        state["centers"][power] = state["influence"][power] = list(centers)
        state["units"][power] = list(units)
    return state


def test_history_of_a_game():
    start = position("S1901M", FRANCE=(["PAR", "BRE"], ["A PAR", "F BRE"]),
                     GERMANY=(["MUN"], ["A MUN"]))
    later = position("F1901M", FRANCE=(["PAR", "BRE"], ["A BUR", "F BRE"]),
                     GERMANY=(["MUN"], ["A MUN"]))
    retreat = position("F1901R", FRANCE=(["PAR"], ["A MUN", "F BRE"]))
    final = position("COMPLETED", FRANCE=(["PAR", "BRE", "MUN"], ["A MUN", "*F BRE"]))
    chart = history.chart([start, later, retreat], final, setups.SETUPS["7"],
                          {1: ["FRANCE"], 2: ["GERMANY"]})
    assert chart["when"] == ["Spring 1901", "Autumn 1901", "End"], "retreats aren't points"
    france, germany = chart["series"]
    assert france == {"key": 1, "gone": None, "out": None,
                      "centres": [2, 2, 3], "units": [2, 2, 1], "territory": [2, 2, 3]}
    assert germany["centres"] == [1, 1, 0]
    assert (germany["gone"], germany["out"]) == (2, "Autumn 1901")


def test_a_country_that_joins_late_only_counts_from_then():
    setup = setups.SETUPS["2"]
    states = [position(name, ITALY=(["ROM"], ["A ROM"]), FRANCE=(["PAR"], ["A PAR"]))
              for name in ("S1914M", "F1914M", "S1915M", "COMPLETED")]
    chart = history.chart(states[:3], states[3], setup, {1: ["FRANCE", "ITALY"]})
    assert chart["series"][0]["centres"] == [1, 1, 2, 2]


def test_the_ending_screen(tmp_path):
    path = tmp_path / "game.db"
    conn = db.create(path)
    invite = f"/join/{play.create_game(conn, 'http://test')}"
    app, clients = create_app(path), {}
    for name in ("Ann", "Bo", "Cy", "Di", "Ed", "Flo", "Gus"):
        clients[name] = app.test_client()
        clients[name].post(invite, data={"name": name, "pin": "1234"})
    assert 'id="ending"' not in clients["Ann"].get("/").text
    for player in play.get_players(conn):
        play.save_orders(conn, player["id"], 0, {}, True, play.CONFIRMATIONS)
    for player in play.get_players(conn):
        play.vote_draw(conn, player["id"], 1, True)
    assert 'id="ending"' not in clients["Ann"].get("/turns/0").text, "only on the final position"
    page = clients["Ann"].get("/").text
    assert "A draw between" in page and "Autumn 1901, after 1 turn<" in page
    chart = json.loads(re.search(r'id="history">(.*?)</script>', page)[1])
    assert chart["target"] == 18 and len(chart["series"]) == 7
    assert sorted(line["units"][-1] for line in chart["series"]) == [3, 3, 3, 3, 3, 3, 4]
