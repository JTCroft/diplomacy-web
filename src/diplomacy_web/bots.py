"""Computer players for practice games. Each sees only the position."""

import random
import re

from . import engine

STYLES = ("simple", "random")
FAR = 99
# A threatened centre of our own matters slightly less than one to capture.
DEFENCE_PENALTY = 1
ARMIES_PER_FLEET = 2


def choose_orders(state, power, style="simple", rng=random, slots=None, friends=(), avoid=()):
    """{slot key: order} for everything `power` owes this phase.

    `friends` are the same player's other countries; `avoid` are provinces to leave alone.
    """
    slots = engine.order_slots(state, power) if slots is None else slots
    if style == "simple":
        phase, goals = state["name"][-1], _goals(state, power, friends, avoid)
        if phase == "M":
            return _Moves(goals, slots, rng, avoid).orders
        if phase == "R":
            return _retreats(goals, slots, rng)
        return _adjustments(goals, state["units"][power], slots, rng)
    return _distinct(slots, lambda orders: rng.choice(orders))


def choose_for_all(state, slots_by_power, powers, closed, style, rng):
    """Orders for one player's countries, which keep out of each other's way."""
    chosen, targets = {}, set()
    for power, slots in slots_by_power.items():
        friends = [other for other in powers if other != power]
        held = {_province(unit) for other in friends for unit in state["units"][other]}
        centers = {center for other in friends for center in state["centers"][other]}
        orders = choose_orders(state, power, style, rng, slots, friends,
                               held | centers | targets | set(closed))
        targets |= {order.split()[3][:3] for order in orders.values()
                    if order.split()[2:3] == ["-"]}
        chosen |= orders
    return chosen


def _province(order):
    """Where a unit is, given it or its order."""
    return order.split()[1][:3]


def _distinct(slots, pick):
    """Fill slots one at a time, using each province once for builds and disbands."""
    chosen, used = {}, set()
    for slot in slots:
        orders = [o["order"] for o in slot["options"]]
        if engine.is_numbered(slot["key"]):
            orders = [o for o in orders if o == engine.WAIVE or _province(o) not in used]
        order = chosen[slot["key"]] = pick(orders)
        if order != engine.WAIVE:
            used.add(_province(order))
    return chosen


def _goals(state, power, friends, avoid):
    """{centre: penalty} for centres worth heading to."""
    goals = {c: 0 for c in engine.CENTERS
             if c not in state["centers"][power] and c not in avoid}
    enemies = [u.split() for p in engine.POWERS if p != power and p not in friends
               for u in state["units"][p] if not u.startswith("*")]
    for center in state["centers"][power]:
        if any(engine.distance(kind, loc, center) <= 1 for kind, loc in enemies):
            goals[center] = DEFENCE_PENALTY
    return goals


def _nearest(goals, kind, loc):
    return min((engine.distance(kind, loc, c) + extra for c, extra in goals.items()),
               default=FAR)


class _Moves:
    """Send each unit towards its own goal; spare units support a neighbour."""

    def __init__(self, goals, slots, rng, avoid):
        self.rng, self.goals, self.avoid = rng, goals, avoid
        self.legal = {s["key"]: [o["order"] for o in s["options"]] for s in slots}
        self.units = {key: orders[0].split()[:2] for key, orders in self.legal.items()}
        self.orders, self.targets = {}, {}
        self._convoy()
        self._advance()
        for key in self._idle():
            self._support(key)

    def _idle(self):
        return [key for key in self.legal if key not in self.orders]

    def _free(self, move):
        province = move.split()[3][:3]
        return province not in self.targets.values() and province not in self.avoid

    def _convoy(self):
        """Ship armies that can't walk to any goal, one fleet to each."""
        for key, (kind, loc) in self.units.items():
            if kind != "A" or _nearest(self.goals, kind, loc) < FAR:
                continue
            crossings = [
                (_nearest(self.goals, "A", order.split()[3]), self.rng.random(), order, fleet)
                for order in self.legal[key] if order.endswith(" VIA")
                for fleet in self._idle()
                if f"{' '.join(self.units[fleet])} C {order[:-4]}" in self.legal[fleet]
                and self._free(order)
            ]
            if crossings:
                _, _, order, fleet = min(crossings)
                self.orders[key] = order
                self.orders[fleet] = f"{' '.join(self.units[fleet])} C {order[:-4]}"
                self.targets[key] = order.split()[3]

    def _advance(self):
        """Pair units with goals, closest first, and step towards them."""
        pairs = sorted(
            (engine.distance(kind, loc, goal) + extra, self.rng.random(), key, goal)
            for key, (kind, loc) in self.units.items() if key not in self.orders
            for goal, extra in self.goals.items())
        taken = set()
        for total, _, key, goal in pairs:
            if key in self.orders or goal in taken or total >= FAR:
                continue
            kind, loc = self.units[key]
            if loc[:3] == goal:
                taken.add(goal)
                self.orders[key] = f"{kind} {loc} H"
                self.targets[key] = goal
                continue
            steps = [
                (engine.distance(kind, order.split()[3], goal), self.rng.random(), order)
                for order in self.legal[key] if " - " in order and order.split()[2] == "-"
                and not order.endswith(" VIA")
                and self._free(order)
            ]
            if steps and min(steps)[0] < engine.distance(kind, loc, goal):
                taken.add(goal)
                self.orders[key] = min(steps)[2]
                self.targets[key] = min(steps)[2].split()[3][:3]

    def _support(self, key):
        """Back a neighbour's move, else its hold, else stay put."""
        kind, loc = self.units[key]
        # Support names the province a fleet is moving to, not the coast.
        backed = [f"{kind} {loc} S {re.sub('/..$', '', order)}"
                  for other, order in self.orders.items()
                  if other != key and order.split()[2] == "-"]
        holding = [f"{kind} {loc} S {' '.join(self.units[other])}"
                   for other, order in self.orders.items() if order.endswith(" H")]
        for wanted in (backed, holding):
            possible = [o for o in wanted if o in self.legal[key]]
            if possible:
                self.orders[key] = self.rng.choice(possible)
                return
        self.orders[key] = f"{kind} {loc} H"


def _retreats(goals, slots, rng):
    used = set()

    def pick(orders):
        kind = orders[0].split()[0]
        ways = [(_nearest(goals, kind, o.split()[3]), rng.random(), o) for o in orders
                if o.split()[2] == "R" and o.split()[3][:3] not in used]
        if not ways:
            return next(o for o in orders if o.endswith(" D"))
        used.add(min(ways)[2].split()[3][:3])
        return min(ways)[2]

    return _distinct(slots, pick)


def _adjustments(goals, units, slots, rng):
    kinds = [u.split()[0] for u in units]

    def pick(orders):
        orders = [o for o in orders if o != engine.WAIVE]
        if not orders:
            return engine.WAIVE
        ranked = sorted((_nearest(goals, *o.split()[:2]), rng.random(), o) for o in orders)
        if orders[0].endswith(" D"):
            return ranked[-1][2]
        wanted = "F" if kinds.count("F") * ARMIES_PER_FLEET < kinds.count("A") else "A"
        order = next((o for *_, o in ranked if o[0] == wanted), ranked[0][2])
        kinds.append(order[0])
        return order

    return _distinct(slots, pick)
