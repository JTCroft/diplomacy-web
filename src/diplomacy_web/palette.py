"""Which colour each country has, as style classes."""

from . import setups


def by_shade(powers, setup):
    """A player's countries, starting with the one whose colour they all take.

    Germany's orange is too near Austria's red to be shaded. A country that joins
    late goes last, so the others keep their shades.
    """
    return sorted(powers, key=lambda power: (power == setup.late, power == "GERMANY"))


def colours(setup, seats, early=False):
    """{country: classes}, with the countries in each seat in shades of one colour.

    `early` is before a country that joins late has done so.
    """
    found = {power: f"{power.lower()} unplayed" for power in setups.COUNTRIES}
    for seat in seats:
        mine = by_shade(seat, setup)
        found |= {power: f"{mine[0].lower()} shade-{number}" if number else mine[0].lower()
                  for number, power in enumerate(mine)}
    if setup.late and early:
        found[setup.late] = f"{setup.late.lower()} unplayed"
    return found
