"""Wrapper around the `diplomacy` package: positions in, positions out.

A position is the JSON-safe dict from `Game.get_state()`. Nothing else in the
app touches the engine directly.
"""

import re
from functools import lru_cache
from pathlib import Path

import diplomacy
from diplomacy import Game

from . import setups

POWERS = setups.COUNTRIES
NEVER = 99  # More supply centres than there are.
WAIVE = "WAIVE"
MAP_FILE = Path(diplomacy.__file__).parent / "maps" / "svg" / "standard.svg"

_SEASONS = {"S": "Spring", "F": "Autumn", "W": "Winter"}
_PHASE_TYPES = {"M": "moves", "R": "retreats", "A": "builds and disbands"}
_UNIT_TYPES = {"A": "Army", "F": "Fleet"}
# Order in which actions are offered.
_ACTIONS = ("Hold", "Move", "Support", "Move by convoy", "Convoy", "Retreat", "Disband",
            "Build army", "Build fleet", "Skip")


_MAP = Game().map


def _place_names():
    names = {}
    for full, short in _MAP.loc_name.items():
        name = re.sub(r"\bOf\b", "of", full.title()).replace("Coast)", "coast)")
        names.setdefault(short, name)
    return names


PLACES = _place_names()
CENTERS = tuple(sorted(_MAP.scs))
UNREACHABLE = 99


@lru_cache(maxsize=None)
def _steps_from(kind, loc):
    """{province: moves needed} for an army or fleet, ignoring other units."""
    steps, frontier, seen = {loc[:3]: 0}, [loc], {loc}
    while frontier:
        reached = []
        for start in frontier:
            for end in _neighbours(kind, start) - seen:
                seen.add(end)
                reached.append(end)
                steps.setdefault(end[:3], steps[start[:3]] + 1)
        frontier = reached
    return steps


@lru_cache(maxsize=None)
def _neighbours(kind, loc):
    places = {place.upper() for place in _MAP.locs}
    if kind == "A":
        places = {place for place in places if "/" not in place}
    return {place for place in places
            if _MAP.is_valid_unit(f"{kind} {place}")
            and _MAP.abuts(kind, loc, "-", place)}


def distance(kind, loc, province):
    """Moves an army ("A") or fleet ("F") needs from `loc`, without convoys."""
    return _steps_from(kind, loc).get(province, UNREACHABLE)


def _load(state):
    game = Game()
    game.set_state(state)
    return game


def new_state(year=1901):
    return Game().get_state() | {"name": f"S{year}M"}


def phase_label(state):
    """'S1901M' -> 'Spring 1901 moves'."""
    name = state["name"]
    if name == "COMPLETED":
        return "Final position"
    return f"{_SEASONS[name[0]]} {name[1:5]} {_PHASE_TYPES[name[5]]}"


def place(loc):
    return PLACES.get(loc, loc)


def unit_label(unit):
    kind, loc = unit.lstrip("*").split()
    return f"{_UNIT_TYPES[kind]} {place(loc)}"


def survivors(state):
    return [p for p in POWERS if state["units"][p] or state["centers"][p]]


def order_path(order):
    """Split an order into the successive choices that lead to it."""
    words = order.split()
    if order == WAIVE:
        return ["Skip"]
    action = words[2]
    if action == "H":
        return ["Hold"]
    if action == "D":
        return ["Disband"]
    if action == "B":
        return [f"Build {_UNIT_TYPES[words[0]].lower()}", place(words[1])]
    if action == "R":
        return ["Retreat", place(words[3])]
    if action == "-":
        return ["Move by convoy" if words[-1] == "VIA" else "Move", place(words[3])]
    other = unit_label(" ".join(words[3:5]))
    if action == "C":
        return ["Convoy", other, f"to {place(words[6])}"]
    return ["Support", other, f"to {place(words[6])}" if len(words) > 5 else "to hold"]


def describe(order):
    """Readable form of an order, without repeating the unit for builds."""
    path = order_path(order)
    if order == WAIVE:
        return "Build skipped"
    if path[0].startswith("Build"):
        return " in ".join(path)
    text = " ".join(path)
    if path[0].startswith(("Move", "Retreat")):
        text = " to ".join(path)
    return f"{unit_label(' '.join(order.split()[:2]))}: {text}"


def _option(order, path=None):
    return {"order": order, "path": path or order_path(order)}


def _names_supported_coast(order):
    """Support counts for the whole province, so naming a coast adds nothing."""
    words = order.split()
    return len(words) > 6 and words[2] == "S" and "/" in words[6]


def _sorted_options(orders):
    options = [_option(order) for order in orders if not _names_supported_coast(order)]
    return sorted(options, key=lambda o: (_ACTIONS.index(o["path"][0]), o["path"][1:]))


def _destination(order):
    """The province an order moves a unit into, its own or another's, or None."""
    words = order.split()
    for mark in ("-", "R"):
        if mark in words:
            return words[words.index(mark) + 1][:3]
    return None


def is_numbered(key):
    """Whether a slot is one of several builds or disbands, not a unit's own."""
    return key[-1].isdigit()


def order_slots(state, power, closed=()):
    """The decisions `power` owes this phase: [{key, label, options}].

    Nothing can be sent into the `closed` provinces.
    """
    if state["name"] == "COMPLETED":
        return []
    game = _load(state)
    legal = {loc: [o for o in orders if _destination(o) not in closed]
             for loc, orders in game.get_all_possible_orders().items()}
    locs = game.get_orderable_locations(power)

    if state["name"][-1] in "MR":
        units = {u.lstrip("*")[2:5]: u.lstrip("*") for u in _units_to_order(state, power)}
        return [
            {"key": loc, "label": unit_label(units[loc]), "options": _sorted_options(legal[loc])}
            for loc in locs
        ]

    count = state["builds"][power]["count"]
    orders = {order for loc in locs for order in legal[loc]}
    if count > 0:
        options = _sorted_options(orders)
        return [{"key": str(i), "label": f"Build {i + 1}", "options": options}
                for i in range(count)]
    options = sorted((_option(o, [unit_label(o[:-2])]) for o in orders), key=lambda o: o["path"])
    return [{"key": str(i), "label": f"Disband {i + 1}", "options": options}
            for i in range(-count)]


def _units_to_order(state, power):
    if state["name"][-1] == "R":
        return state["retreats"][power]
    return state["units"][power]


def powers_to_act(state, played=POWERS):
    """Of the powers being played, those with a decision to make this phase."""
    if state["name"] == "COMPLETED":
        return []
    if state["name"][-1] == "A":
        return [p for p in played if state["builds"][p]["count"]]
    return [p for p in played if _units_to_order(state, p)]


def check_orders(slots, chosen):
    """Validate {slot key: order}, dropping blanks. Raises ValueError."""
    orders = {}
    for slot in slots:
        order = chosen.get(slot["key"])
        if not order:
            continue
        if order not in {option["order"] for option in slot["options"]}:
            raise ValueError(f"That isn't a legal order for {slot['label']}.")
        orders[slot["key"]] = order
    used = set()
    for key, order in orders.items():
        if not is_numbered(key) or order == WAIVE:
            continue
        province = order.split()[1][:3]
        if province in used:
            raise ValueError(f"You have chosen {place(province)} twice.")
        used.add(province)
    return orders


def missing_orders(slots, orders):
    return [slot["label"] for slot in slots if slot["key"] not in orders]


def fill_defaults(state, slots, orders):
    """Complete a set of orders: hold, disband a retreat, or skip a build."""
    phase = state["name"][-1]
    filled = []
    for slot in slots:
        order = orders.get(slot["key"])
        if order is None:
            if phase == "A":
                if slot["label"].startswith("Disband"):
                    raise ValueError("Choose every unit to disband.")
                order = WAIVE
            else:
                suffix = " H" if phase == "M" else " D"
                order = next(o["order"] for o in slot["options"] if o["order"].endswith(suffix))
        filled.append(order)
    return filled


def convoy_could_work(state, order, helpers, own):
    """Whether an army's convoy has a route, given the player's own `helpers`.

    Fleets outside the player's `own` provinces are taken to help wherever they can.
    """
    convoy = f" C {order.removesuffix(' VIA')}"
    others = [o for loc, orders in _load(state).get_all_possible_orders().items()
              if loc[:3] not in own for o in orders if o.endswith(convoy)]
    owners = {unit: power for power, units in state["units"].items() for unit in units}
    given = {}
    for each in (order, *helpers, *others):
        given.setdefault(owners[" ".join(each.split()[:2])], []).append(each)
    results, _, _ = resolve(state, given)
    return "no convoy" not in results[" ".join(order.split()[:2])]


def resolve(state, orders, played=POWERS, one_country_wins=True):
    """Adjudicate {power: [order]}. Returns (results, next state, winners).

    `results` maps each unit to its outcome words; `winners` is empty unless
    the game has ended. Powers that aren't played hold, and disband if dislodged.
    """
    game = _load(state)
    if not one_country_wins:
        game.win = NEVER
    for power, power_orders in orders.items():
        game.set_orders(power, power_orders)
    game.process()
    results = {
        unit: [str(code) for code in codes if str(code)]
        for unit, codes in game.get_phase_history()[-1].results.items()
    }
    while not game.is_game_done and not powers_to_act(game.get_state(), played):
        game.process()
    winners = list(game.outcome[1:]) if game.is_game_done else []
    return results, game.get_state(), winners
