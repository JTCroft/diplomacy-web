"""How a turn's orders are explained afterwards."""

import pytest

from diplomacy_web import engine, report

RETREATS = {  # Two units dislodged beside Gascony.
    "GERMANY": ["A MUN - BUR", "A RUH S A MUN - BUR"], "FRANCE": ["A BUR H"],
    "ITALY": ["A PIE - MAR", "F LYO S A PIE - MAR"], "AUSTRIA": ["A MAR H"],
}


def position(orders):
    """The position with just the units that were given these orders."""
    state = engine.new_state()
    state["units"] = {power: [" ".join(o.split()[:2]) for o in orders.get(power, [])]
                      for power in engine.POWERS}
    return state


def tell(orders, state=None, players=None):
    """({unit: what happened to it}, {unit: its order in words})."""
    state = state or position(orders)
    results, _, _ = engine.resolve(state, orders)
    said = report.lines(state, orders, results, players or {p: p for p in engine.POWERS})
    both = [(order[:5], line) for power in orders
            for order, line in zip(orders[power], said[power])]
    return ({unit: [words for words, _ in line["outcome"]] for unit, line in both},
            {unit: line["text"] for unit, line in both})


@pytest.mark.parametrize("orders, unit, said", [
    ({"FRANCE": ["A PAR - BUR"], "GERMANY": ["A MUN - BUR"]},
     "A PAR", ["Bounced with Army Munich"]),
    ({"FRANCE": ["A PAR - BUR"], "GERMANY": ["A BUR - PAR"]},
     "A PAR", ["Couldn't swap places with Army Burgundy"]),
    ({"FRANCE": ["F SPA/NC - POR", "F POR - SPA/SC"]},
     "F POR", ["Couldn't swap places with Fleet Spain (North coast)"]),
    ({"FRANCE": ["A PAR - BUR"], "GERMANY": ["A MUN - BUR", "A RUH S A MUN - BUR"]},
     "A PAR", ["Failed as Army Munich took Burgundy with support from Army Ruhr"]),
    ({"FRANCE": ["A PAR - BUR"], "GERMANY": ["A BUR H"]},
     "A PAR", ["Failed as Army Burgundy held"]),
    ({"FRANCE": ["A PAR - BUR", "A GAS S A PAR - BUR"],
      "GERMANY": ["A BUR H", "A MUN S A BUR"]},
     "A PAR", ["Failed as Army Burgundy held with support from Army Munich"]),
    ({"FRANCE": ["A PAR - BUR", "A BUR H"]}, "A PAR", ["Failed as Army Burgundy didn't leave"]),
    ({"FRANCE": ["A PAR - BUR"], "GERMANY": ["A BUR H", "A MUN S A PAR - BUR"]},
     "A PAR", ["Failed as Army Munich can't help dislodge its own country's unit"]),
    ({"TURKEY": ["F BLA - RUM", "A UKR S F BLA - RUM"],
      "AUSTRIA": ["A RUM H", "A BUD S F BLA - RUM"],
      "RUSSIA": ["F SEV - RUM", "A BUL S F SEV - RUM"]},
     "F BLA", ["Bounced with Fleet Sevastopol"]),
    ({"AUSTRIA": ["F TRI - VEN", "F ADR S F TRI - VEN"], "ITALY": ["A VEN H", "F ION - ADR"]},
     "F TRI", ["Failed as support from Fleet Adriatic Sea was cut by Fleet Ionian Sea"]),
    ({"AUSTRIA": ["F TRI - VEN", "F ADR S F TRI - VEN"], "ITALY": ["A VEN H", "F ION - ADR"]},
     "F ADR", ["Cut by Fleet Ionian Sea"]),
    ({"FRANCE": ["A PAR S A GAS - BUR", "A GAS H"]},
     "A PAR", ["No effect as Army Gascony had a different order"]),
    ({"ENGLAND": ["A LON - BRE VIA", "F ENG C A LON - BRE"],
      "FRANCE": ["F MAO - ENG", "F IRI S F MAO - ENG"]},
     "A LON", ["Failed as Fleet English Channel was dislodged by Fleet Mid-Atlantic Ocean"]),
    ({"ENGLAND": ["A LON - BEL VIA", "F NTH H"]}, "A LON", ["Failed as it had no convoy"]),
    (RETREATS, "A MUN", ["Dislodged Army Burgundy"]),
    (RETREATS, "A BUR", ["Dislodged by Army Munich with support from Army Ruhr"]),
])
def test_reasons(orders, unit, said):
    assert tell(orders)[0][unit] == said


def test_retreating_to_the_same_place():
    _, state, _ = engine.resolve(position(RETREATS), RETREATS)
    outcomes, _ = tell({"FRANCE": ["A BUR R GAS"], "AUSTRIA": ["A MAR R GAS"]}, state)
    assert outcomes == {"A BUR": ["Disbanded as Army Marseilles retreated there too"],
                        "A MAR": ["Disbanded as Army Burgundy retreated there too"]}
    outcomes, _ = tell({"FRANCE": ["A BUR R GAS"], "AUSTRIA": ["A MAR D"]}, state)
    assert not any(outcomes.values())


def test_moving_where_another_player_is_counts_as_an_attack():
    orders = {"FRANCE": ["A PAR - BUR", "A GAS - SPA"], "GERMANY": ["A BUR - MUN"]}
    assert tell(orders)[1] == {"A PAR": "Army Paris: Attack Burgundy",
                               "A GAS": "Army Gascony: Move to Spain",
                               "A BUR": "Army Burgundy: Move to Munich"}
    together = {"FRANCE": "Ann", "GERMANY": "Ann"}
    assert tell(orders, players=together)[1]["A PAR"] == "Army Paris: Move to Burgundy"
