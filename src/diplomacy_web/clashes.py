"""Finds a player's own orders that can't work together.

Only looks at that player's orders. Anything relying on someone else's is left
alone, as warning about it would give away what they have ordered.
"""

from . import engine


def find(state, slots, orders):
    """Sentences on what is wrong with a player's {slot key: order}."""
    units = {slot["key"]: slot for slot in slots}
    going = {key: _destination(orders.get(key)) for key in units}
    if state["name"][-1] == "R":
        return _meeting(units, going, "retreating")
    if state["name"][-1] != "M":
        return []
    return [*_blocked(units, orders, going), *_meeting(units, going, "moving"),
            *_unmatched(state, units, orders)]


def _destination(order):
    words = (order or "").split()
    return words[3][:3] if words[2:3] in (["-"], ["R"]) else None


def _by_convoy(order):
    return (order or "").endswith(" VIA")


def _blocked(units, orders, going):
    """Units in each other's way. Those without an order will hold."""
    found = []
    for key, to in going.items():
        if to not in units:
            continue
        unit, other = units[key], units[to]
        if going[to] == key:
            if key < to and not (_by_convoy(orders[key]) or _by_convoy(orders[to])):
                found.append(f"{unit['label']} and {other['label']} can't swap places.")
        elif not going[to] and unit["power"] == other["power"]:
            found.append(f"{unit['label']} can't move to {engine.place(to)}, "
                         f"as {other['label']} is staying there.")
    return found


def _meeting(units, going, doing):
    """Units all going to the same place."""
    found = []
    for to in dict.fromkeys(going.values()):
        *most, last = [units[key]["label"] for key in units if going[key] == to]
        if to and most:
            found.append(f"{', '.join(most)} and {last}'s orders conflict - they are "
                         f"{'all' if most[1:] else 'both'} {doing} to {engine.place(to)}.")
    return found


def _unmatched(state, units, orders):
    """Convoys where the army or the fleets lack the order to go with it."""
    found = []
    for key, order in orders.items():
        label, words = units[key]["label"], order.split()
        if words[2] == "C" and words[4] in units:
            if orders.get(words[4]) != f"{' '.join(words[3:])} VIA":
                army = units[words[4]]["label"]
                found.append(f"{label} is convoying {army} to {engine.place(words[6])}, "
                             f"but {army} doesn't have the matching order.")
        elif _by_convoy(order):
            convoy = f" C {order.removesuffix(' VIA')}"
            able = [unit for unit in units.values()
                    if any(o["order"].endswith(convoy) for o in unit["options"])]
            given = {unit["key"]: orders[unit["key"]] for unit in able
                     if orders.get(unit["key"], "").endswith(convoy)}
            trip = f"{label} is moving to {engine.place(words[3])} by convoy, but "
            if able and not given:
                lacking = (f"{able[0]['label']} doesn't have" if len(able) == 1
                           else "none of your fleets has")
                found.append(f"{trip}{lacking} the matching order.")
            elif able and not engine.convoy_could_work(state, order, given.values(), units):
                found.append(f"{trip}it needs more of your fleets to get there.")
    return found
