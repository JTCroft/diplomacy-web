"""Says in plain words how a turn's orders turned out, and why.

The engine only gives a word or two for each unit, such as "bounce" or "cut".
The rest is worked out here from the position and everyone's orders.
"""

from dataclasses import dataclass, field

from .engine import WAIVE, describe, place, unit_label

FAILED = {"bounce", "no convoy", "void", "maybe"}  # A move with any of these stayed put.
WASTED = {"cut", "void", "no convoy"}  # A support with any of these didn't count.


@dataclass
class _Unit:
    unit: str
    power: str
    action: str = "H"
    to: str | None = None  # Where it, or the unit it helps, is going.
    helps: str | None = None  # The province of the unit it supports or convoys.
    convoyed: bool = False
    codes: set = field(default_factory=set)

    @property
    def at(self):
        return self.unit[2:5]

    @property
    def name(self):
        return unit_label(self.unit)

    @property
    def moves(self):
        return self.action == "-"

    @property
    def moved(self):
        return self.moves and not self.codes & (FAILED | {"dislodged"})


def _read(order, unit):
    words = order.split()
    unit.action = words[2]
    unit.convoyed = words[-1] == "VIA"
    if unit.action in "-R":
        unit.to = words[3][:3]
    elif unit.action in "SC":
        unit.helps = words[4][:3]
        unit.to = words[6][:3] if len(words) > 6 else None


def _join(units):
    names = [unit.name for unit in units]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


class _Turn:
    def __init__(self, state, orders, results):
        group = "retreats" if state["name"][-1] == "R" else "units"
        self.units = {}
        for power, units in state[group].items():
            for name in units:
                unit = _Unit(name.lstrip("*"), power)
                unit.codes = set(results.get(unit.unit, []))
                self.units[unit.at] = unit
        for order in (order for given in orders.values() for order in given):
            if order != WAIVE and (unit := self.units.get(order.split()[1][:3])):
                _read(order, unit)

    def _into(self, province):
        return [u for u in self.units.values() if u.moves and u.to == province]

    def _matches(self, helper):
        """Whether the unit being supported or convoyed had the order to go with it."""
        helped = self.units.get(helper.helps)
        return helped and (helped.to if helped.moves else None) == helper.to

    def _supporters(self, unit):
        return [u for u in self.units.values()
                if u.action == "S" and u.helps == unit.at and self._matches(u)]

    def _backing(self, unit, against=None):
        """Support that counted. A country's own units can't help to dislodge it."""
        return [u for u in self._supporters(unit)
                if not u.codes & (WASTED - {"void"}) and u.power != against]

    def _dislodger(self, unit):
        return next((u for u in self._into(unit.at) if u.moved), None)

    def _with_support(self, unit, against=None):
        backing = self._backing(unit, against)
        return f" with support from {_join(backing)}" if backing else ""

    def _cutters(self, support):
        """An attack from where the support is aimed only cuts it by dislodging the unit."""
        aim = support.to or support.helps
        return [u for u in self._into(support.at)
                if u.power != support.power and "no convoy" not in u.codes
                and (u.at != aim or u.moved)]

    def _why_not_moved(self, unit):
        if "no convoy" in unit.codes:
            fleets = [u for u in self.units.values()
                      if u.action == "C" and u.helps == unit.at and self._matches(u)]
            for fleet in fleets:
                if "dislodged" in fleet.codes and (attacker := self._dislodger(fleet)):
                    return f"Failed as {fleet.name} was dislodged by {attacker.name}"
            return "Failed as the convoy was incomplete" if fleets else "Failed as it had no convoy"

        there = self.units.get(unit.to)
        staying = there and not there.moved
        head_on = (staying and there.moves and there.to == unit.at
                   and not (there.convoyed or unit.convoyed))
        if staying and there.power == unit.power:
            if head_on:
                return f"Couldn't swap places with {there.name}"
            return f"Failed as {there.name} didn't leave"

        rivals = [u for u in self._into(unit.to) if u is not unit and "no convoy" not in u.codes]
        # Each thing in the way, and by how much this move falls short of it.
        strength = len(self._backing(unit, there.power if staying else None))
        gaps = [(rival, len(self._backing(rival)) - strength) for rival in rivals]
        if staying:
            defence = len(self._backing(there)) if head_on or not there.moves else 0
            gaps.append((there, defence - strength))
        blocking = [(other, gap) for other, gap in gaps if gap >= 0]
        if not blocking:
            return "Failed"

        cut = [u for u in self._supporters(unit) if "cut" in u.codes and self._cutters(u)
               and not (staying and u.power == there.power)]
        if len(cut) > max(gap for _, gap in blocking):
            reasons = [f"support from {u.name} was cut by {_join(self._cutters(u))}" for u in cut]
            return f"Failed as {' and '.join(reasons)}"
        for other, _ in blocking:
            if other.moved:
                return f"Failed as {other.name} took {place(unit.to)}{self._with_support(other)}"
        if staying and blocking[-1][0] is there and not head_on:
            if there.moves:
                return f"Failed as {there.name} didn't leave"
            if backing := self._with_support(there):
                return f"Failed as {there.name} held{backing}"
            unhelpful = [u for u in self._backing(unit) if u.power == there.power]
            if unhelpful:
                return f"Failed as {_join(unhelpful)} can't help dislodge its own country's unit"
            if len(blocking) == 1:
                return f"Failed as {there.name} held"
        if head_on and len(blocking) == 1 and blocking[0][0] is there:
            return f"Couldn't swap places with {there.name}"
        return f"Bounced with {_join([other for other, _ in blocking])}"

    def _why_wasted(self, unit):
        """For a support or convoy, leaving aside whether the unit was dislodged."""
        helped = self.units.get(unit.helps)
        if helped and not self._matches(unit):
            return f"No effect as {helped.name} had a different order"
        if "cut" in unit.codes:
            return f"Cut by {_join(self._cutters(unit))}" if self._cutters(unit) else "Cut"
        if "no convoy" in unit.codes or unit.action == "C" and unit.codes & {"void", "disrupted"}:
            return "No effect as the convoy failed"
        if "void" in unit.codes:
            return "Can't help dislodge its own country's unit"
        return None

    def outcome(self, unit):
        """(what happened, whether it went wrong) for each thing worth saying of a move."""
        lines = []
        attacker = self._dislodger(unit) if "dislodged" in unit.codes else None
        if unit.moves and unit.codes & FAILED:
            # Losing to the unit it attacked is told by being dislodged.
            if not (attacker and attacker.at == unit.to):
                lines.append((self._why_not_moved(unit), True))
        elif unit.moved:
            there = self.units.get(unit.to)
            if there and "dislodged" in there.codes:
                lines.append((f"Dislodged {there.name}", False))
        elif unit.action in "SC" and (why := self._why_wasted(unit)):
            lines.append((why, True))
        if attacker:
            lines.append((f"Dislodged by {attacker.name}"
                          f"{self._with_support(attacker, unit.power)}", True))
        elif "dislodged" in unit.codes:
            lines.append(("Dislodged", True))
        return lines

    def retreat(self, unit):
        others = [u for u in self.units.values()
                  if u is not unit and u.action == "R" and u.to == unit.to]
        if unit.action == "R" and unit.codes and others:
            return [(f"Disbanded as {_join(others)} retreated there too", True)]
        return []


def _text(order, unit, turn, players):
    """A move into a place where another player has a unit is an attack."""
    there = turn.units.get(unit.to) if unit and unit.moves else None
    if not there or players.get(there.power) == players.get(unit.power):
        return describe(order)
    return f"{unit.name}: Attack {place(order.split()[3])}{' by convoy' * unit.convoyed}"


def lines(state, orders, results, players):
    """{power: [{text, outcome}]} for a past turn, with an outcome as (words, whether bad).

    `players` is who plays each power.
    """
    turn = _Turn(state, orders, results)
    phase = state["name"][-1]
    said = {}
    for power, given in orders.items():
        said[power] = []
        for order in given:
            unit = None if phase == "A" else turn.units.get(order.split()[1][:3])
            tell = turn.outcome if phase == "M" else turn.retreat
            said[power].append({
                "text": _text(order, unit, turn, players),
                "outcome": tell(unit) if unit else [],
            })
    return said
