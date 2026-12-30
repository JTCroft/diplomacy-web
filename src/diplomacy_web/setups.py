"""Who plays what, for two to seven players.

The smaller games follow "Alternative way to play" in Wikipedia's article on Diplomacy.
"""

from dataclasses import dataclass

COUNTRIES = ("AUSTRIA", "ENGLAND", "FRANCE", "GERMANY", "ITALY", "RUSSIA", "TURKEY")
TARGET = 18
DEFAULT = "7"
ITALIAN_TERRITORY = ("APU", "NAP", "PIE", "ROM", "TUS", "VEN")


def names(powers):
    """'England, France and Russia'."""
    *first, last = [power.title() for power in powers]
    return f"{', '.join(first)} and {last}" if first else last


@dataclass(frozen=True)
class Setup:
    label: str
    seats: tuple  # The countries each player gets.
    year: int = 1901
    joint_target: int | None = None  # Centres to win across all of a player's countries.
    # A country closed to everyone until it joins a random player after the first autumn.
    late: str | None = None
    closed: tuple = ()  # Its territory.

    @property
    def players(self):
        return len(self.seats)

    @property
    def unplayed(self):
        used = {power for seat in self.seats for power in seat}
        return [power for power in COUNTRIES if power not in used]

    @property
    def summary(self):
        """Who plays what, in full sentences."""
        if all(len(seat) == 1 for seat in self.seats):
            parts = ["Each player has one country."]
        else:
            parts = [f"The players get {'; '.join(names(seat) for seat in self.seats)}."]
        if self.late:
            parts.append(
                f"{self.late.title()} starts out neutral and can't be entered. After autumn"
                f" {self.year}, a coin toss decides which player gets it from spring"
                f" {self.year + 1}.")
        elif self.unplayed:
            many = len(self.unplayed) > 1
            parts.append(
                f"{names(self.unplayed)} {'are' if many else 'is'} not played:"
                f" {'their' if many else 'its'} units hold, can be supported, and are"
                " disbanded if dislodged.")
        return " ".join(parts)

    @property
    def goal(self):
        if self.joint_target:
            return f"The first player to hold {self.joint_target} centres in total wins the game."
        return f"{TARGET} centres wins the game."


def _seats(text):
    codes = {country[0]: country for country in COUNTRIES}
    return tuple(tuple(codes[letter] for letter in sorted(seat)) for seat in text.split())


SETUPS = {
    "7": Setup("7 players", _seats("A E F G I R T")),
    "6": Setup("6 players", _seats("A E F G R T")),
    "5": Setup("5 players", _seats("A E F R T")),
    "4": Setup("4 players", _seats("E AF GT IR"), joint_target=TARGET),
    "3": Setup("3 players, all countries", _seats("EGA RI FT"), joint_target=TARGET),
    "3-no-italy": Setup("3 players, without Italy", _seats("EA FR GT"), joint_target=TARGET),
    "3-lone-russia": Setup("3 players, Russia alone", _seats("R EFG AIT"), joint_target=TARGET),
    "2": Setup("2 players, World War I", _seats("EFR AGT"), year=1914, joint_target=24,
               late="ITALY", closed=ITALIAN_TERRITORY),
}
