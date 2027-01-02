"""Practice games started from the homepage."""

import os
import random
from contextlib import closing

import pytest

from diplomacy_web import access, bots, db, engine, play, practice, setups, solo
from diplomacy_web.app import create_app

PHASES = 12


@pytest.fixture
def real(tmp_path):
    path = tmp_path / "game.db"
    with closing(db.create(path)) as conn:
        play.create_game(conn, "http://test")
    return path


@pytest.fixture
def app(real):
    return create_app(real)


def visitor(app, name="Ann", page="start", pin="1234"):
    client = app.test_client()
    response = client.post(f"/practice/{page}", data={"name": name, "pin": pin})
    assert response.headers["Location"] == "/practice/"
    return client


def path_for(real, name="Ann"):
    return solo._path(real, solo._game_id(name))


def person(conn, name="Ann"):
    return access.player_named(conn, name)


def submit(conn, client, orders):
    data = {f"order-{slot}": order for slot, order in orders.items()}
    return client.post("/practice/orders", data=data | {
        "action": "submit", "accepted": ["missing", "clashes"],
        "turn": play.get_game(conn)["turn"]})


def test_playing_from_the_homepage(app, real):
    before = real.read_bytes()
    client, rng = visitor(app), random.Random(1)
    assert "Ann, playing" in client.get("/practice/").text
    with closing(db.connect(path_for(real))) as conn:
        for _ in range(PHASES):
            client.get("/practice/")
            game, me = play.get_game(conn), person(conn)
            state = play.get_state(game)
            if game["status"] != "active":
                break
            assert me["power"] in engine.powers_to_act(state), "never left waiting for bots"
            orders = bots.choose_orders(state, me["power"], "simple", rng)
            shown = submit(conn, client, orders).headers["Location"]
            assert shown == f"/practice/turns/{game['turn']}?new=1"
            page = client.get(shown).text
            assert 'href="/turns' not in page and 'href="/practice/"' in page
        client.post("/practice/draw", data={"turn": play.get_game(conn)["turn"], "vote": "yes"})
        assert "The game is over" in client.get("/practice/?latest=1", follow_redirects=True).text
    assert real.read_bytes() == before


def test_orders_only_open_by_themselves_when_needed(app, real):
    def opens(page):
        return "data-open" in page.split('id="orders-panel"')[1].split(">")[0]

    client = visitor(app)
    assert not opens(client.get("/practice/").text)
    with closing(db.connect(path_for(real))) as conn:
        unsure = client.post("/practice/orders", data={"action": "submit", "turn": 0})
        assert opens(unsure.text), "orders are missing, so it asks"
        submit(conn, client, {})
    assert opens(client.get("/practice/turns/0?new=1").text), "how it resolved"
    assert not opens(client.get("/practice/turns/0").text), "an old turn"
    assert not opens(client.get("/practice/?latest=1", follow_redirects=True).text)


def test_signing_in_on_another_device(app, real):
    laptop = visitor(app)
    phone = visitor(app, " aNN ", page="sign-in")
    with closing(db.connect(path_for(real))) as conn:
        submit(conn, laptop, {})
        assert play.get_game(conn)["turn"] == 1
    assert "turns/0?new=1" in phone.get("/practice/").headers["Location"], "not seen yet"
    now = phone.get("/practice/?latest=1", follow_redirects=True).text
    assert "Autumn 1901" in now or "Fall 1901" in now
    phone.post("/practice/sign-out")
    assert phone.get("/practice/").headers["Location"] == "/practice/sign-in"
    assert laptop.get("/practice/").status_code == 200


def test_signing_in_is_refused(app, real):
    visitor(app)
    client = app.test_client()

    def attempt(name, pin):
        return client.post("/practice/sign-in", data={"name": name, "pin": pin}).status_code

    assert attempt("Bo", "1234") == attempt(practice.BOT_NAMES[0], practice.BOT_PIN) == 400
    for _ in range(access.FREE_PIN_ATTEMPTS):
        assert attempt("Ann", "0000") == 400
    assert attempt("Ann", "1234") == 400, "locked"


@pytest.mark.parametrize("name, pin", [
    ("ANN", "5678"), ("Bo", "12"), ("../Bo", "1234"), ("", "1234"),
    (practice.BOT_NAMES[0], "1234"),
])
def test_starting_is_refused(app, real, name, pin):
    visitor(app)
    before = path_for(real).read_bytes()
    response = app.test_client().post("/practice/start", data={"name": name, "pin": pin})
    assert response.status_code == 400
    assert list(path_for(real).parent.iterdir()) == [path_for(real)], "nothing left behind"
    assert path_for(real).read_bytes() == before


def test_practice_and_the_real_game_are_separate(app, real):
    ann = visitor(app)
    assert ann.get("/status").headers["Location"] == "/", "practice doesn't sign anyone in"
    assert ann.post("/sign-in", data={"name": "Ann", "pin": "1234"}).status_code == 400
    stranger = app.test_client()
    for page in ("", "status", "turns/0"):
        assert stranger.get(f"/practice/{page}").headers["Location"] == "/practice/sign-in"
    for key in ("x", "../game.x", f"{solo._game_id('Ann')}.x", f"{solo._game_id('Bo')}.x"):
        stranger.set_cookie("practice", key)
        assert stranger.get("/practice/").status_code == 302


def test_new_game_keeps_the_sign_in(app, real):
    client = visitor(app)
    with closing(db.connect(path_for(real))) as conn:
        submit(conn, client, {})
        assert play.get_game(conn)["turn"] == 1
        client.post("/practice/restart")
        assert play.get_game(conn)["turn"] == 0
    assert "Ann, playing" in client.get("/practice/").text
    visitor(app, page="sign-in")


def test_new_game_can_change_the_players(app, real):
    client = visitor(app)
    assert 'href="/practice/restart"' in client.get("/practice/").text
    with closing(db.connect(path_for(real))) as conn:
        me = person(conn)["id"]
        submit(conn, client, {})
        assert '<option value="7" selected' in client.get("/practice/restart").text
        assert play.get_game(conn)["turn"] == 1, "looking isn't starting"
        client.post("/practice/restart", data={"setup": "9"})
        assert play.get_game(conn)["turn"] == 1
        for setup in ("2", "3-lone-russia", "3", "7"):
            client.post("/practice/restart", data={"setup": setup})
            game, players = play.get_game(conn), play.get_players(conn)
            assert (game["setup"], game["status"], game["turn"]) == (setup, "active", 0)
            assert len(players) == setups.SETUPS[setup].players
            assert person(conn)["id"] == me
            submit(conn, client, {})
            assert play.get_game(conn)["turn"] == 1, "the bots play on"
            assert f'<option value="{setup}" selected' in client.get("/practice/restart").text
    stranger = app.test_client()
    assert stranger.get("/practice/restart").headers["Location"] == "/practice/sign-in"


def test_cookie_is_renewed(app, real):
    client = visitor(app)
    assert "Set-Cookie" not in client.get("/practice/").headers
    with closing(db.connect(path_for(real))) as conn:
        conn.execute("UPDATE devices SET last_seen = last_seen - ?",
                     (access.DEVICE_REFRESH_SECONDS + 1,))
    assert "practice=" in client.get("/practice/").headers["Set-Cookie"]


def test_old_games_make_way(app, real, monkeypatch):
    monkeypatch.setattr(solo, "MAX_GAMES", 2)
    first = visitor(app)
    visitor(app, "Bo")
    os.utime(path_for(real), (1, 1))
    visitor(app, "Cy")
    assert [path_for(real, name).exists() for name in ("Ann", "Bo", "Cy")] == [False, True, True]
    assert first.get("/practice/").headers["Location"] == "/practice/sign-in"
