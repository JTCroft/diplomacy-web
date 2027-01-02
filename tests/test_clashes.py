"""Warnings about a player's own orders that can't work together."""

import pytest

from diplomacy_web import clashes, engine


def find(orders, others=None):
    """`orders` is {power: {unit: order or None}} for one player; `others` is {power: [unit]}."""
    state = engine.new_state()
    state["units"] = {power: [*orders.get(power, {}), *(others or {}).get(power, [])]
                      for power in engine.POWERS}
    slots = [slot | {"power": power} for power in orders
             for slot in engine.order_slots(state, power)]
    given = {unit[2:5]: f"{unit} {order}" for units in orders.values()
             for unit, order in units.items() if order}
    return clashes.find(state, slots, engine.check_orders(slots, given))


CONVOY = "C A LON - NWY"


@pytest.mark.parametrize("orders, found", [
    ({"FRANCE": {"F SPA/NC": "- POR", "F POR": "- SPA/SC"}},
     ["Fleet Portugal and Fleet Spain (North coast) can't swap places."]),
    ({"FRANCE": {"A PAR": "- BUR"}, "GERMANY": {"A BUR": "- PAR"}},
     ["Army Burgundy and Army Paris can't swap places."]),
    ({"FRANCE": {"A PAR": "- BUR", "A BUR": "H"}},
     ["Army Paris can't move to Burgundy, as Army Burgundy is staying there."]),
    ({"FRANCE": {"A PAR": "- BUR", "A BUR": None}},
     ["Army Paris can't move to Burgundy, as Army Burgundy is staying there."]),
    ({"FRANCE": {"A PAR": "- BUR"}, "GERMANY": {"A BUR": "H"}}, []),
    ({"FRANCE": {"A PAR": "- BUR", "A BUR": "- MUN"}}, []),
    ({"FRANCE": {"A PAR": "- BUR", "A MAR": "- BUR"}},
     ["Army Marseilles and Army Paris's orders conflict - they are both moving to Burgundy."]),
    ({"FRANCE": {"A PAR": "- BUR"}, "GERMANY": {"A MUN": "- BUR", "A RUH": "- BUR"}},
     ["Army Paris, Army Munich and Army Ruhr's orders conflict - "
      "they are all moving to Burgundy."]),
    # Different coasts are still one place.
    ({"FRANCE": {"F POR": "- SPA/SC", "F GAS": "- SPA/NC"}},
     ["Fleet Gascony and Fleet Portugal's orders conflict - they are both moving to Spain."]),
    # A swap is fine with one going by convoy.
    ({"ENGLAND": {"A LON": "- BEL VIA", "A BEL": "- LON VIA", "F NTH": "C A LON - BEL",
                  "F ENG": "C A BEL - LON"}}, []),
    ({"ENGLAND": {"A LON": "- NWY VIA", "F NTH": CONVOY}}, []),
    ({"ENGLAND": {"A LON": "- NWY VIA", "F NTH": "H"}},
     ["Army London is moving to Norway by convoy, but Fleet North Sea doesn't have "
      "the matching order."]),
    ({"ENGLAND": {"A LON": "H", "F NTH": CONVOY}},
     ["Fleet North Sea is convoying Army London to Norway, but Army London doesn't have "
      "the matching order."]),
    ({"ENGLAND": {"A LON": None, "F NTH": CONVOY}},
     ["Fleet North Sea is convoying Army London to Norway, but Army London doesn't have "
      "the matching order."]),
    # London to Spain takes both fleets.
    ({"ENGLAND": {"A LON": "- SPA VIA", "F ENG": "C A LON - SPA", "F MAO": "C A LON - SPA"}}, []),
    ({"ENGLAND": {"A LON": "- SPA VIA", "F ENG": "C A LON - SPA", "F MAO": "H"}},
     ["Army London is moving to Spain by convoy, but it needs more of your fleets to get there."]),
    ({"ENGLAND": {"A LON": "- SPA VIA", "F ENG": "H", "F MAO": "H"}},
     ["Army London is moving to Spain by convoy, but none of your fleets has "
      "the matching order."]),
])
def test_finding_clashes(orders, found):
    assert find(orders) == found


def test_nothing_is_said_of_other_players_orders():
    france = {"FRANCE": ["F MAO"]}
    assert find({"ENGLAND": {"A LON": "- SPA VIA", "F ENG": "C A LON - SPA"}}, france) == []
    assert find({"ENGLAND": {"A LON": "- NWY VIA"}}, {"FRANCE": ["F NTH"]}) == []
    assert find({"ENGLAND": {"F NTH": "C A YOR - NWY"}}, {"FRANCE": ["A YOR"]}) == []


@pytest.mark.parametrize("second, found", [
    ("A MAR R GAS", ["Army Marseilles and Army Paris's orders conflict - "
                     "they are both retreating to Gascony."]),
    ("A MAR D", []),
    (None, []),
])
def test_retreating_to_the_same_place(second, found):
    state = {"name": "S1901R"}
    slots = [{"key": "MAR", "label": "Army Marseilles"}, {"key": "PAR", "label": "Army Paris"}]
    orders = {"PAR": "A PAR R GAS"} | ({"MAR": second} if second else {})
    assert clashes.find(state, slots, orders) == found
