"""Bots and practice games."""

import json
import random
import socket

import pytest

from diplomacy_web import bots, cli, db, engine, network, play, practice

MAX_PHASES = 60


def play_out(styles, seed, phases=MAX_PHASES):
    """Bots alone: {power: style} until someone wins or time runs out."""
    rng, state = random.Random(seed), engine.new_state()
    for _ in range(phases):
        if state["name"] == "COMPLETED":
            break
        orders = {}
        for power in engine.powers_to_act(state):
            slots = engine.order_slots(state, power)
            chosen = bots.choose_orders(state, power, styles[power], rng)
            assert engine.check_orders(slots, chosen) == chosen, "every order is legal"
            assert not engine.missing_orders(slots, chosen)
            orders[power] = engine.fill_defaults(state, slots, chosen)
        _, state, _ = engine.resolve(state, orders)
    return {p: len(state["centers"][p]) for p in engine.POWERS}


@pytest.mark.parametrize("power", ["ENGLAND", "FRANCE", "TURKEY"])
def test_simple_bots_beat_random_ones(power):
    styles = dict.fromkeys(engine.POWERS, "random") | {power: "simple"}
    games = [play_out(styles, seed, phases=30) for seed in range(4)]
    average = {p: sum(game[p] for game in games) / len(games) for p in engine.POWERS}
    assert average[power] > 1.5 * max(n for p, n in average.items() if p != power)


def test_bots_are_repeatable():
    styles = dict.fromkeys(engine.POWERS, "simple")
    assert play_out(styles, seed=3, phases=20) == play_out(styles, seed=3, phases=20)


@pytest.fixture
def game(tmp_path):
    path = tmp_path / practice.FILE_NAME
    practice.create(path, "http://test")
    conn = db.connect(path)
    play.join(conn, "Ann", "1234")
    return conn


def person(conn):
    return next(p for p in play.get_players(conn) if p["name"] == "Ann")


@pytest.mark.parametrize("style", bots.STYLES)
def test_playing_against_bots(game, style):
    rng = random.Random(2)
    for _ in range(12):
        turn, state = play.get_game(game)["turn"], play.get_state(play.get_game(game))
        practice.take_turns(game, style, rng)
        waiting = play.waiting_on(play.get_game(game), play.get_players(game))
        if person(game)["power"] in engine.powers_to_act(state):
            assert [p["name"] for p in waiting] == ["Ann"], "bots never go for a person"
            assert play.get_game(game)["turn"] == turn
            orders = bots.choose_orders(state, person(game)["power"], style, rng)
            play.save_orders(game, person(game)["id"], turn, orders, True, ("missing", "last"))
        assert play.get_game(game)["turn"] == turn + 1


def test_bots_agree_to_a_draw(game):
    practice.take_turns(game, "simple")
    assert play.get_game(game)["status"] == "active"
    play.vote_draw(game, person(game)["id"], 0, True)
    practice.take_turns(game, "simple")
    assert play.get_game(game)["status"] == "finished"


def test_bots_finish_once_the_people_are_out(game):
    power, state = person(game)["power"], play.get_state(play.get_game(game))
    state["units"][power], state["centers"][power] = [], []
    game.execute("UPDATE game SET state = ?", (json.dumps(state),))
    practice.take_turns(game, "simple")
    practice.take_turns(game, "simple")
    assert play.get_game(game)["status"] == "finished"


def test_restart_only_touches_the_practice_game(game, tmp_path, monkeypatch):
    real = tmp_path / "game.db"
    conn = db.create(real)
    play.create_game(conn, "http://test")
    conn.close()
    before = real.read_bytes()
    practice.take_turns(game, "simple")
    play.save_orders(game, person(game)["id"], 0, {}, True, ("missing", "last"))
    assert play.get_game(game)["turn"] == 1
    names = [p["name"] for p in play.get_players(game)]
    monkeypatch.setattr("sys.argv", ["diplomacy-web", "--db", str(real), "practice", "--restart"])
    cli.main()
    assert play.get_game(game)["turn"] == 0 and play.get_game(game)["status"] == "active"
    assert [p["name"] for p in play.get_players(game)] == names
    assert real.read_bytes() == before and not (tmp_path / "backups").exists()


def test_free_port_avoids_one_in_use():
    with socket.create_server((network.LOOPBACK, 0)) as busy:
        port = busy.getsockname()[1]
        assert network.free_port(port) != port
    assert network.free_port(port) == port
