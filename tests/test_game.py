"""Whole-app tests through the web routes, plus engine wrapper checks."""

import json
import random
import re

import pytest

from diplomacy_web import access, board, db, engine, entry, invites, play
from diplomacy_web.app import create_app

NAMES = ["Ann", "Bo", "Cy", "Di", "Ed", "Flo", "Gus"]
MAX_PHASES = 40


@pytest.fixture
def site(tmp_path):
    path = tmp_path / "game.db"
    conn = db.create(path)
    token = play.create_game(conn, "http://test")
    return Site(create_app(path), conn, f"/join/{token}")


class Site:
    def __init__(self, app, conn, invite):
        self.app, self.conn, self.invite, self.clients = app, conn, invite, {}

    def join(self, name, pin="1234"):
        client = self.app.test_client()
        response = client.post(self.invite, data={"name": name, "pin": pin})
        if response.status_code == 302:
            self.clients[name] = client
        return response

    def fill(self):
        for name in NAMES:
            assert self.join(name).status_code == 302

    def player(self, name):
        return access.player_named(self.conn, name)

    @property
    def game(self):
        return play.get_game(self.conn)

    def order(self, name, orders=None, action="submit", accepted=play.CONFIRMATIONS, turn=None):
        data = {f"order-{k}": v for k, v in (orders or {}).items()}
        data |= {"action": action, "accepted": list(accepted),
                 "turn": self.game["turn"] if turn is None else turn}
        return self.clients[name].post("/orders", data=data)

    def set_state(self, state):
        self.conn.execute("UPDATE game SET state = ?", (json.dumps(state),))


def test_joining_starts_the_game_at_seven(site):
    for name in NAMES[:6]:
        site.join(name)
    assert site.game["status"] == "lobby"
    stranger = site.app.test_client()
    assert b"Join the game" in stranger.get(site.invite).data
    site.join(NAMES[6])
    assert site.game["status"] == "active"
    assert {p["power"] for p in play.get_players(site.conn)} == set(engine.POWERS)
    assert stranger.get(site.invite).headers["Location"] == "/", "the invite is used up"
    site.join("Late")
    assert site.player("Late") is None
    assert b"Spring 1901" in site.clients["Ann"].get("/").data


def test_strangers_learn_nothing(site):
    """The front page is public: no names, no code, no hint of who is playing."""
    site.join("Annabel")
    stranger = site.app.test_client()
    page = stranger.get("/").text
    assert "Sign in" in page and site.game["token"] not in page
    assert "Annabel" not in page and site.invite not in page
    assert stranger.get("/join/wrong").status_code == 404
    assert stranger.post("/join/wrong", data={"name": "Eve", "pin": "1234"}).status_code == 404
    refusals = {
        stranger.post("/sign-in", data={"name": name, "pin": "0000"}).text.replace(name, "")
        for name in ("Annabel", "Nobody") for _ in range(access.FREE_PIN_ATTEMPTS + 1)}
    assert len(refusals) == 1, "known, unknown and locked names look the same"


def test_joining_code(site, monkeypatch):
    code = site.invite.removeprefix("/join/")
    assert len(code) == 4 and set(code) <= set(invites.LETTERS)
    client, clock = site.app.test_client(), 1000
    monkeypatch.setattr(invites.time, "monotonic", lambda: clock)
    assert client.get(f"/join/{code.lower()}").status_code == 200
    for _ in range(invites.MAX_WRONG_CODES):
        assert client.get("/join/AAAA").status_code == 404
    assert client.get(site.invite).status_code == 429, "even the right code, or it would show"
    assert site.join("Ann").status_code == 429
    clock += invites.WINDOW_SECONDS + 1
    assert site.join("Ann").status_code == 302


def test_entering_a_code_on_the_homepage(site):
    client, code = site.app.test_client(), site.game["token"]
    entered = client.post("/join", data={"code": f" {code.lower()} "})
    assert entered.headers["Location"] == site.invite
    wrong = client.post("/join", data={"code": "AAAA"})
    assert wrong.status_code == 404 and entry.NO_SUCH_CODE.split("'")[0] in wrong.text
    for _ in range(invites.MAX_WRONG_CODES - 1):
        client.post("/join", data={"code": "AAAA"})
    assert client.post("/join", data={"code": code}).status_code == 429, "one shared limit"
    assert client.get(site.invite).status_code == 429
    site.app.extensions["guesses"] = invites.Guesses()
    site.fill()
    late = [client.post("/join", data={"code": c}) for c in (code, "AAAA")]
    assert [r.status_code for r in late] == [400, 400] and late[0].text == late[1].text
    assert site.clients["Ann"].post("/join", data={"code": code}).headers["Location"] == "/"


def test_players_can_share_a_pin(site):
    site.fill()
    for name in ("Ann", "Bo"):
        client = site.app.test_client()
        assert client.post("/sign-in", data={"name": name, "pin": "1234"}).status_code == 302
        assert f"{name}, playing" in client.get("/").text


def test_name_is_remembered(site):
    site.fill()
    client = site.clients["Ann"]
    client.post("/sign-out")
    assert 'value="Ann"' in client.get("/").text and "Not Ann?" in client.get("/").text
    client.post("/forget-name")
    assert "Ann" not in client.get("/").text


@pytest.mark.parametrize("name, pin", [
    ("", "1234"), ("x" * 25, "1234"), ("Ann", "123"), ("Ann", "12345"), ("Ann", "12a4"),
    ("Ann", "１２３４"), (" bO ", "1234"), ("José", "1234"), ("Ann2", "1234"), ("- -", "1234"),
    ("Ann\u200b", "1234"), ("<b>", "1234"),
])
def test_join_rejects_bad_details(site, name, pin):
    site.join("Bo")
    assert site.join(name, pin).status_code == 400
    assert len(play.get_players(site.conn)) == 1


def test_names_can_have_spaces_and_hyphens(site):
    site.join(" Mary-Jane  van Dyke ")
    assert site.player("mary-jane VAN dyke")["name"] == "Mary-Jane van Dyke"


def test_signed_out_requests(site):
    site.fill()
    stranger = site.app.test_client()
    for path in ("status", "turns/0"):
        assert stranger.get(f"/{path}").status_code == 302
    assert stranger.post("/orders").status_code == 302
    assert stranger.post("/draw").status_code == 302


def test_pin_sign_in_and_lock(site, monkeypatch):
    site.fill()
    clock = access.now()
    monkeypatch.setattr(access, "now", lambda: clock)
    client = site.app.test_client()

    def attempt(pin):
        return client.post("/sign-in", data={"name": " ann ", "pin": pin}).status_code

    for _ in range(access.FREE_PIN_ATTEMPTS):
        assert attempt("0000") == 400
    # A remembered device is unaffected.
    assert b"Your orders" in site.clients["Ann"].get("/").data
    for hours in (1, 2, 4, 8, 16, 24, 24):
        clock += hours * 3600 - 1
        assert attempt("1234") == 400, "locked, even for the right PIN"
        clock += 2
        assert attempt("0000") == 400, "one more guess, which locks it again"
    clock += access.MAX_LOCK_SECONDS + 1
    assert attempt("1234") == 302
    assert b"Your orders" in client.get("/").data
    assert site.player("Ann")["failed_pins"] == 0


def test_devices_expire(site, monkeypatch):
    site.fill()
    later = access.now() + access.DEVICE_SECONDS + 1
    monkeypatch.setattr(access, "now", lambda: later)
    assert b"Sign in" in site.clients["Ann"].get("/").data


def test_reset_pin(site):
    site.fill()
    link = f"/setup/{access.issue_setup_link(site.conn, 'ann', 'reset')}"
    assert b"Sign in" in site.clients["Ann"].get("/").data
    client = site.app.test_client()
    client.get(link)  # A chat app's link preview must not use it up.
    assert client.post(link, data={"pin": "9876"}).status_code == 302
    assert b"Your orders" in client.get("/").data
    assert client.post(link, data={"pin": "1111"}).status_code == 404
    assert access.sign_in(site.conn, "Ann", "1234") is None
    assert access.sign_in(site.conn, "Ann", "9876")


def test_replace_player_keeps_the_power(site):
    site.fill()
    power = site.player("Ann")["power"]
    link = f"/setup/{access.issue_setup_link(site.conn, 'Ann', 'replace')}"
    client = site.app.test_client()
    assert client.post(link, data={"pin": "9876", "name": "Bo"}).status_code == 400
    assert client.post(link, data={"pin": "9876", "name": "Zed"}).status_code == 302
    assert site.player("Ann") is None
    assert site.player("Zed")["power"] == power


def test_remove_player_only_before_the_start(site):
    site.join("Ann")
    play.remove_player(site.conn, "Ann")
    assert b"Join the game" in site.clients["Ann"].get(site.invite).data
    site.fill()
    with pytest.raises(access.GameError):
        play.remove_player(site.conn, "Ann")


def test_icons(site):
    client = site.app.test_client()
    page = client.get("/").text
    links = re.findall(r'<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"', page)
    assert len(links) == 3
    for link in links:
        response = client.get(link)
        assert response.status_code == 200 and response.mimetype.startswith("image/")


def test_players_can_see_who_they_are(site):
    site.fill()
    power = site.player("Ann")["power"]
    page = site.clients["Ann"].get("/").text
    assert f'You are </span><span class="you {power.lower()}"' in page
    assert "You are playing" in page
    mine = re.findall(r'<g class="unit (\w+) mine"', page)
    assert mine == [power.lower()] * len(engine.new_state()["units"][power])
    site.order("Ann")
    assert "You are playing" not in site.clients["Ann"].get("/").text


def test_restart_from_scratch(site):
    site.fill()
    for name in NAMES:
        site.order(name)
    play.restart(site.conn)
    assert play.get_phase(site.conn, 0) is None and not play.get_players(site.conn)
    with pytest.raises(access.GameError):
        play.restart(site.conn, keep_players=True)
    old = site.game["token"]
    assert "There is no game yet" in site.clients["Ann"].get("/").text
    form = {"name": "Bo", "pin": "4321", "setup": "4"}
    page = site.clients["Bo"].post("/new-game", data=form, follow_redirects=True).text
    assert site.game["token"] != old and site.game["token"] in page
    assert site.game["status"] == "lobby" and "all 4 players" in page


def test_restart_with_the_same_players(site):
    site.fill()
    for name in NAMES:
        site.order(name)
    site.order("Ann")
    play.restart(site.conn, keep_players=True)
    assert site.game["turn"] == 0 and play.get_phase(site.conn, 0) is None
    players = play.get_players(site.conn)
    assert {p["power"] for p in players} == set(engine.POWERS)
    assert not any(p["submitted"] for p in players)
    assert b"Spring 1901" in site.clients["Ann"].get("/").data


def test_orders_stay_secret_until_resolved(site):
    site.fill()
    france = next(p["name"] for p in play.get_players(site.conn) if p["power"] == "FRANCE")
    other = next(n for n in NAMES if n != france)
    pages = []
    for order in ("A PAR - BUR", "A PAR - PIC"):
        site.order(france, {"PAR": order})
        assert drawn(site, france) == {"FRANCE": [order]}
        assert set(drawn(site, other)) == {site.player(other)["power"]}
        pages.append(site.clients[other].get("/").data)
    assert pages[0] == pages[1], "nothing on the page may depend on another player's orders"
    assert site.clients[other].get("/turns/0").status_code == 404
    for name in NAMES:
        site.order(name) if name != france else None
    page = site.clients[other].get("/turns/0").data.decode()
    assert "Army Paris: Move to Picardy" in page


def drawn(site, name):
    """The orders sent to a player's map."""
    page = site.clients[name].get("/").data.decode()
    return json.loads(re.search(r'id="board-data">(.*?)</script>', page).group(1))["orders"]


def test_everyone_sees_how_a_turn_resolved_once(site):
    site.fill()
    for _ in range(2):
        for name in NAMES:
            site.clients[name].get("/?latest=1") if name != "Ann" else None
            site.order(name)
    ann = site.clients["Ann"]
    for turn in range(2):
        response = ann.get("/")
        assert response.headers["Location"] == f"/turns/{turn}?new=1", "the first she missed"
        page = ann.get(response.headers["Location"]).text
        assert "Continue</a>" in page and "Current turn" not in page
    assert ann.get("/").status_code == 200, "she has seen them all"
    page = ann.get("/turns/0").text
    assert "Continue</a>" not in page and "Current turn" in page
    assert "Spring 1901 moves resolved" in page, "the log is on every page"

    for name in NAMES:
        site.order(name)
    assert ann.get("/?latest=1").headers["Location"] == "/"
    assert ann.get("/").status_code == 200, "skipped"


def test_games_from_before_results_were_remembered(site):
    site.fill()
    for name in NAMES:
        site.order(name)
    site.conn.execute("ALTER TABLE players DROP COLUMN turns_seen")
    assert site.clients["Ann"].get("/").status_code == 200, "old turns count as seen"


def test_every_place_can_be_drawn():
    spots = board.spots()
    assert set(engine.PLACES) - {"SWI"} <= set(spots)
    view = board.view(engine.new_state())
    assert len(view["units"]) == 22 and len(view["centers"]) == 34
    provinces = {loc for loc in engine.PLACES if "/" not in loc}
    assert provinces <= {p["loc"] for p in view["provinces"]}
    assert sum(p["owner"] is not None for p in view["provinces"]) == 22


def test_confirming_orders_that_clash(site):
    site.fill()
    state = engine.new_state()
    state["units"]["FRANCE"] = ["F SPA/NC", "F POR"]
    site.set_state(engine._load(state).get_state())
    france = next(n for n in NAMES if site.player(n)["power"] == "FRANCE")
    swap = {"SPA": "F SPA/NC - POR", "POR": "F POR - SPA/SC"}
    page = site.order(france, swap, accepted=()).get_data(as_text=True)
    assert "can&#39;t swap places" in page and "Submit anyway" in page
    assert not site.player(france)["submitted"]
    # What was accepted still counts if something else then needs confirming.
    for name in NAMES:
        if name != france:
            site.order(name)
    page = site.order(france, swap, accepted=("clashes",)).get_data(as_text=True)
    assert "resolve immediately" in page and "can&#39;t swap places" not in page
    accepted = re.findall(r'name="accepted" value="(\w+)"', page)
    assert accepted == ["clashes", "last"]
    assert site.order(france, swap, accepted=accepted).status_code == 302
    assert site.game["turn"] == 1


def test_changing_withdrawing_and_confirming(site):
    site.fill()
    ann = {s["key"]: s["options"][0]["order"]
           for s in engine.order_slots(play.get_state(site.game), site.player("Ann")["power"])}
    assert b"Not submitted yet" in site.order("Ann", {}, accepted=()).data
    assert not site.player("Ann")["submitted"]
    site.order("Ann", ann, accepted=())
    assert site.player("Ann")["submitted"]
    site.order("Ann", ann, action="draft")
    assert not site.player("Ann")["submitted"]
    for name in NAMES[1:]:
        site.order(name)
    assert site.game["turn"] == 0
    assert b"resolve immediately" in site.order("Ann", ann, accepted=()).data
    assert site.game["turn"] == 0
    assert site.order("Ann", ann, accepted=("last",)).headers["Location"].endswith("/turns/0?new=1")
    assert site.game["turn"] == 1
    # Orders for the resolved turn must not leak into the new one.
    assert site.order("Ann", ann, turn=0).status_code == 400
    assert not site.player("Ann")["submitted"]


def test_reopening_a_form_address(site):
    site.fill()
    for path in ("orders", "draw", "sign-in"):
        response = site.clients["Ann"].get(f"/{path}")
        assert response.headers["Location"] == "/"


def test_illegal_orders_are_refused(site):
    site.fill()
    france = next(p["name"] for p in play.get_players(site.conn) if p["power"] == "FRANCE")
    assert site.order(france, {"PAR": "A PAR - MOS"}).status_code == 400
    assert site.order(france, {"PAR": "A MAR H"}).status_code == 400
    assert not site.player(france)["submitted"]


def test_unanimous_draw_of_survivors(site):
    site.fill()
    state = play.get_state(site.game)
    dead = site.player("Gus")["power"]
    state["units"][dead], state["centers"][dead] = [], []
    site.set_state(state)
    vote = lambda name: site.clients[name].post(
        "/draw", data={"turn": 0, "vote": "yes"})
    assert vote("Gus").status_code == 400
    for name in NAMES[:5]:
        vote(name)
    assert site.game["status"] == "active"
    vote("Flo")
    assert site.game["status"] == "finished"
    assert dead not in json.loads(site.game["winners"])
    assert b"A draw between" in site.clients["Ann"].get("/").data
    assert site.order("Ann").status_code == 400


def adjustment(units, centers):
    """A winter position in which only France differs from the start."""
    state = engine.new_state()
    state["name"] = "W1901A"
    state["units"]["FRANCE"], state["centers"]["FRANCE"] = units, centers
    return engine._load(state).get_state()


def test_builds_and_disbands():
    state = adjustment(["A BUR"], ["PAR", "BRE", "MAR"])
    slots = engine.order_slots(state, "FRANCE")
    assert len(slots) == 2
    with pytest.raises(ValueError):
        engine.check_orders(slots, {"0": "A BRE B", "1": "F BRE B"})
    filled = engine.fill_defaults(state, slots, {"1": "F BRE B"})
    assert filled == ["WAIVE", "F BRE B"]
    _, after, _ = engine.resolve(state, {"FRANCE": filled})
    assert sorted(after["units"]["FRANCE"]) == ["A BUR", "F BRE"]

    state = adjustment(["A BUR", "A PAR", "F MAO"], ["PAR"])
    slots = engine.order_slots(state, "FRANCE")
    assert [s["label"] for s in slots] == ["Disband 1", "Disband 2"]
    with pytest.raises(ValueError):
        engine.fill_defaults(state, slots, {"0": "A BUR D"})
    with pytest.raises(ValueError):
        engine.check_orders(slots, {"0": "A BUR D", "1": "A BUR D"})
    _, after, _ = engine.resolve(state, {"FRANCE": ["A BUR D", "F MAO D"]})
    assert after["units"]["FRANCE"] == ["A PAR"]


def test_solo_victory():
    state = engine.new_state()
    state["name"] = "F1905M"
    others = [c for p in ("GERMANY", "AUSTRIA", "ITALY", "ENGLAND") for c in state["centers"][p]]
    state["centers"]["FRANCE"] += others + ["SPA", "POR"]
    for power in ("GERMANY", "AUSTRIA", "ITALY", "ENGLAND"):
        state["centers"][power], state["units"][power] = [], []
    state["units"]["FRANCE"] = ["A BUR"]
    assert len(state["centers"]["FRANCE"]) == 17
    _, after, winners = engine.resolve(state, {"FRANCE": ["A BUR - BEL"]})
    assert winners == ["FRANCE"]
    assert board.view(after)


@pytest.mark.parametrize("seed", range(3))
def test_random_games_play_through(site, seed):
    """Every offered order must read, submit, resolve and render."""
    rng = random.Random(seed)
    site.fill()
    for _ in range(MAX_PHASES):
        if site.game["status"] == "finished":
            break
        turn, state = site.game["turn"], play.get_state(site.game)
        waiting = play.waiting_on(site.game, play.get_players(site.conn))
        for player in sorted(waiting, key=lambda p: p["power"]):
            slots = engine.order_slots(state, player["power"])
            used, chosen = set(), {}
            for slot in slots:
                for option in slot["options"]:
                    assert engine.describe(option["order"])
                free = [o["order"] for o in slot["options"]
                        if o["order"] == engine.WAIVE or o["order"].split()[1][:3] not in used]
                order = rng.choice(free)
                chosen[slot["key"]] = order
                if order != engine.WAIVE:
                    used.add(order.split()[1][:3])
            assert site.order(player["name"], chosen).status_code == 302
        assert site.game["turn"] == turn + 1
        for path in (f"turns/{turn}", ""):
            assert site.clients["Ann"].get(f"/{path}").status_code == 200


def test_retreats():
    state = engine.new_state()
    state["units"]["FRANCE"] = ["A BUR", "A GAS"]
    state["units"]["GERMANY"] = ["A MUN", "A RUH"]
    results, state, _ = engine.resolve(
        state, {"GERMANY": ["A MUN - BUR", "A RUH S A MUN - BUR"]})
    assert results["A BUR"] == ["dislodged"]
    assert engine.phase_label(state) == "Spring 1901 retreats"
    assert engine.powers_to_act(state) == ["FRANCE"]
    assert [(u["unit"], u["power"]) for u in board.view(state)["units"] if u["dislodged"]] \
        == [("A BUR", "FRANCE")]
    (slot,) = engine.order_slots(state, "FRANCE")
    orders = {o["order"] for o in slot["options"]}
    assert "A BUR R PAR" in orders and "A BUR D" in orders
    assert not orders & {"A BUR R MUN", "A BUR R GAS"}, "attacker's origin and occupied"
    assert engine.fill_defaults(state, [slot], {}) == ["A BUR D"]
    _, after, _ = engine.resolve(state, {"FRANCE": ["A BUR R PAR"]})
    assert sorted(after["units"]["FRANCE"]) == ["A GAS", "A PAR"]


@pytest.mark.parametrize("coast", ["SPA/NC", "SPA/SC"])
def test_only_moves_choose_a_coast(coast):
    state = engine.new_state()
    state["units"]["FRANCE"], state["units"]["ITALY"] = ["F MAO", "F WES"], ["A SPA"]
    state = engine._load(state).get_state()
    options = {slot["key"]: [o["order"] for o in slot["options"]]
               for slot in engine.order_slots(state, "FRANCE")}
    assert [o for o in options["WES"] if "S F MAO - SPA" in o] == ["F WES S F MAO - SPA"]
    assert [o for o in options["MAO"] if o.startswith("F MAO - SPA")] == [
        "F MAO - SPA/NC", "F MAO - SPA/SC"]
    _, after, _ = engine.resolve(
        state, {"FRANCE": [f"F MAO - {coast}", "F WES S F MAO - SPA"], "ITALY": ["A SPA H"]})
    assert f"F {coast}" in after["units"]["FRANCE"]


def test_option_paths_are_unique():
    """Two orders sharing a path would make one of them impossible to choose."""
    state = engine.new_state()
    state["units"]["FRANCE"] = ["F MAO", "A MAR", "A GAS", "F WES", "F ENG", "F SPA/SC"]
    for slot in engine.order_slots(state, "FRANCE"):
        paths = [tuple(o["path"]) for o in slot["options"]]
        assert len(paths) == len(set(paths))
