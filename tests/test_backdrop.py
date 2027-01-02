"""The starting map behind the pages outside a game."""

import json
import re

import pytest

from diplomacy_web import backdrop, db, play, setups
from diplomacy_web.app import create_app


def shown(page):
    """{country: style classes} for the units on a page's map."""
    picture = page.split('class="backdrop"')[1].split("</svg>")[0]
    units = re.findall(r'<g class="unit ([^"]*)"[^>]* data-power="(\w+)"', picture)
    assert len(units) == 22
    return {power: classes for classes, power in units}


@pytest.fixture
def visit(tmp_path):
    return create_app(tmp_path / "game.db").test_client()


def test_shows_seven_players_by_default(visit):
    for address in ("/", "/practice/start", "/practice/sign-in", "/nowhere"):
        assert shown(visit.get(address).text) == {
            power: power.lower() for power in setups.COUNTRIES}


@pytest.mark.parametrize("key", setups.SETUPS)
def test_matches_the_game_being_joined(tmp_path, visit, key):
    conn = db.create(tmp_path / "game.db")
    invite = f"/join/{play.create_game(conn, 'http://test', key)}"
    expected = backdrop.colours(setups.SETUPS[key])
    assert shown(visit.get(invite).text) == expected
    visit.post(invite, data={"name": "Ann", "pin": "1234"})
    assert shown(visit.get("/").text) == expected, "in the lobby"
    for power in (*setups.SETUPS[key].unplayed, setups.SETUPS[key].late):
        assert power is None or expected[power].endswith("unplayed")


def test_choosing_the_number_of_players(visit):
    page = visit.get("/practice/start").text
    colours = json.loads(re.search(r'id="setup-colours">(.*?)</script>', page)[1])
    assert colours == backdrop.all_colours()
    page = visit.post("/practice/start", data={"name": "", "pin": "", "setup": "3"}).text
    assert shown(page) == colours["3"], "after a mistake in the form"
