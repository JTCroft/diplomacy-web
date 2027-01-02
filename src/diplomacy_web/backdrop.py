"""The starting position, shown behind the pages outside a game."""

from functools import lru_cache

from . import board, engine, palette, setups


@lru_cache(maxsize=1)
def start():
    """Every version of the game starts from the same position."""
    return board.view(engine.new_state())


def colours(setup=None):
    """{country: style classes} before anyone has moved, for seven players by default."""
    setup = setup or setups.SETUPS[setups.DEFAULT]
    return palette.colours(setup, setup.seats, early=True)


def all_colours():
    """The colours for each number of players that can be picked."""
    return {key: colours(setup) for key, setup in setups.SETUPS.items()}
