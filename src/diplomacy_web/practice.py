"""Throwaway games against bots, kept apart from the real game and its backups."""

import logging
import random
import threading
from contextlib import closing
from pathlib import Path

from . import access, bots, db, play, setups

FILE_NAME = "practice.db"
BOT_NAMES = [f"Bot {name}" for name in ("Ada", "Ben", "Cleo", "Dot", "Eli", "Fay")]
BOT_PIN = "0000"
PAUSE_SECONDS = 1

log = logging.getLogger(__name__)


def path_beside(db_path):
    return Path(db_path).with_name(FILE_NAME)


def set_up(conn, url, setup, bot_count=None):
    """Create the game with the bots already seated, leaving one place by default."""
    play.create_game(conn, url, setup)
    if bot_count is None:
        bot_count = setups.SETUPS[setup].players - 1
    for name in BOT_NAMES[:bot_count]:
        play.join(conn, name, BOT_PIN)


def create(path, url, setup=setups.DEFAULT, bot_count=None):
    with db.draft(path) as conn:
        set_up(conn, url, setup, bot_count)


def take_turns(conn, style, rng=random):
    """Submit orders for every bot that owes them, and join in agreed draws."""
    game, players = play.get_game(conn), play.get_players(conn)
    if game["status"] != "active":
        return
    state = play.get_state(game)
    try:
        if _vote(conn, game, state):
            return
        for player in play.waiting_on(game, players):
            if player["name"] in BOT_NAMES:
                orders = bots.choose_for_all(
                    state, play.slots_by_power(game, players, player), play.powers(player),
                    play.closed(game, players), style, rng)
                play.save_orders(conn, player["id"], game["turn"], orders, submit=True,
                                 accepted=(play.CONFIRM_MISSING, play.CONFIRM_LAST))
    except access.GameError:
        pass  # The turn resolved meanwhile; the next round sees the new one.


def _vote(conn, game, state):
    """Bots agree to a draw once every surviving person has voted for one.

    So the game also ends when no people are left in it. Returns whether it did.
    """
    alive = play.surviving(state, play.get_players(conn))
    if all(p["draw_vote"] for p in alive if p["name"] not in BOT_NAMES):
        for player in alive:
            if player["name"] in BOT_NAMES:
                play.vote_draw(conn, player["id"], game["turn"], True)
        return play.get_game(conn)["status"] != "active"
    return False


def start_bots(path, style):
    """Play the bots' turns in the background for as long as the site runs."""
    def run():
        while True:
            try:
                with closing(db.connect(path)) as conn:
                    take_turns(conn, style)
            except Exception:
                log.exception("The bots hit a problem")
            threading.Event().wait(PAUSE_SECONDS)

    threading.Thread(target=run, name="bots", daemon=True).start()
