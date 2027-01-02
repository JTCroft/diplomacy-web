"""Game lifecycle: joining, submitting orders, resolving phases, draws."""

import json
import random
from dataclasses import dataclass, field

from . import clashes, engine, invites, setups
from .access import GameError, add_log, clean_name, hash_pin, player_named, remember_device
from .db import transaction

# Things a player must knowingly accept before orders are submitted.
CONFIRM_MISSING = "missing"
CONFIRM_CLASHES = "clashes"
CONFIRM_LAST = "last"
CONFIRMATIONS = (CONFIRM_MISSING, CONFIRM_CLASHES, CONFIRM_LAST)


@dataclass
class Submission:
    """Outcome of saving orders. `confirm` lists what still needs accepting."""

    confirm: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    clashes: list = field(default_factory=list)
    accepted: list = field(default_factory=list)  # Once these are, by submitting again.
    resolved: bool = False


def create_game(conn, base_url, setup=setups.DEFAULT):
    """Create a game for the host. Raises FileExistsError if there is one already."""
    with transaction(conn):
        return _create(conn, base_url, setup)


def start_game(conn, base_url, setup, raw_name, pin):
    """Create a game for a player, who takes the first seat; returns a device token."""
    name, pin_hash = clean_name(raw_name), hash_pin(pin)
    with transaction(conn):
        _create(conn, base_url, setup)
        player_id = _seat(conn, name, pin_hash)
        conn.execute("UPDATE game SET starter = ?", (player_id,))
        return remember_device(conn, player_id)


def _create(conn, base_url, setup):
    token, old = invites.new_code(), get_game(conn)
    if old is not None and old["status"] != "cancelled":
        raise FileExistsError
    conn.execute("DELETE FROM game")
    conn.execute("DELETE FROM log")
    conn.execute("INSERT INTO game (id, token, base_url, setup) VALUES (1, ?, ?, ?)",
                 (token, base_url.rstrip("/"), _known(setup)))
    add_log(conn, "Game created")
    return token


def get_game(conn):
    return conn.execute("SELECT * FROM game").fetchone()


def _known(setup):
    if setup not in setups.SETUPS:
        raise GameError("Choose one of the listed numbers of players.")
    return setup


def get_setup(game):
    return setups.SETUPS[game["setup"]]


def powers(player):
    """The countries a player controls, none before the game starts."""
    return (player["power"] or "").split()


def played(players):
    return [power for player in players for power in powers(player)]


def get_state(game):
    return json.loads(game["state"])


def get_players(conn):
    return conn.execute("SELECT * FROM players ORDER BY id").fetchall()


def get_phase(conn, seq):
    """A resolved phase, decoded, or None."""
    row = conn.execute("SELECT * FROM phases WHERE seq = ?", (seq,)).fetchone()
    if row is None:
        return None
    return {key: json.loads(row[key]) for key in ("state", "orders", "results")}


def mark_seen(conn, player_id, count):
    """Remember that a player has seen the results of the first `count` turns."""
    conn.execute("UPDATE players SET turns_seen = ? WHERE id = ? AND turns_seen < ?",
                 (count, player_id, count))


def get_log(conn, limit=30):
    return conn.execute("SELECT * FROM log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def join(conn, raw_name, pin):
    """Take a seat, starting the game if it was the last; returns a device token."""
    name, pin_hash = clean_name(raw_name), hash_pin(pin)
    with transaction(conn):
        if get_game(conn)["status"] != "lobby":
            raise GameError("The game has already started.")
        if player_named(conn, name) is not None:
            raise GameError("Someone has already joined with that name.")
        player_id = _seat(conn, name, pin_hash)
        if len(get_players(conn)) == get_setup(get_game(conn)).players:
            _start(conn)
        return remember_device(conn, player_id)


def _seat(conn, name, pin_hash):
    add_log(conn, f"{name} joined")
    return conn.execute("INSERT INTO players (name, name_key, pin_hash) VALUES (?, ?, ?)",
                        (name, name.casefold(), pin_hash)).lastrowid


def _start(conn):
    setup = get_setup(get_game(conn))
    seats = list(setup.seats)
    random.SystemRandom().shuffle(seats)
    for player, seat in zip(get_players(conn), seats, strict=True):
        conn.execute("UPDATE players SET power = ? WHERE id = ?", (" ".join(seat), player["id"]))
    conn.execute("UPDATE game SET status = 'active', state = ?",
                 (json.dumps(engine.new_state(setup.year)),))
    add_log(conn, "Everyone is in, and the game has started")


def _clear(conn):
    """Back to an empty board. The players stay, without their powers or orders."""
    conn.execute("DELETE FROM phases")
    conn.execute("DELETE FROM log")
    conn.execute("UPDATE game SET status = 'lobby', turn = 0, state = NULL, winners = '[]'")
    conn.execute("UPDATE players SET power = NULL, orders = '{}', submitted = 0, draw_vote = 0,"
                 " turns_seen = 0")


def restart(conn, keep_players=False):
    """Wipe the game, so that anyone can start another from the homepage.

    If the players are kept, they keep their names, PINs and devices instead,
    and a new game starts with new powers.
    """
    with transaction(conn):
        if keep_players and get_game(conn)["status"] in ("lobby", "cancelled"):
            raise GameError("The game hasn't started, so there are no players to keep.")
        _clear(conn)
        add_log(conn, "The game was restarted")
        if keep_players:
            _start(conn)
        else:
            conn.execute("DELETE FROM players")
            conn.execute("UPDATE game SET status = 'cancelled', starter = NULL")


def replay(conn, player_id, setup, bot_names, bot_pin):
    """Start one person's practice again, with as many of the bots as the setup needs."""
    pin_hash = hash_pin(bot_pin)
    with transaction(conn):
        _clear(conn)
        conn.execute("UPDATE game SET setup = ?", (_known(setup),))
        needed = bot_names[:setups.SETUPS[setup].players - 1]
        for player in get_players(conn):
            if player["id"] != player_id and player["name"] not in needed:
                conn.execute("DELETE FROM players WHERE id = ?", (player["id"],))
        for name in needed:
            if player_named(conn, name) is None:
                _seat(conn, name, pin_hash)
        _start(conn)


def follow_on(conn, player_id, setup, bot_names=()):
    """Replace a finished game with a new one, under a new code.

    Only the player starting it, and any bots, keep their seats.
    """
    with transaction(conn):
        if get_game(conn)["status"] != "finished":
            raise GameError("The game hasn't finished.")
        _clear(conn)
        conn.execute("UPDATE game SET token = ?, setup = ?, starter = ?",
                     (invites.new_code(), _known(setup), player_id))
        for player in get_players(conn):
            if player["id"] == player_id:
                add_log(conn, f"{player['name']} started a new game")
            elif player["name"] not in bot_names:
                conn.execute("DELETE FROM players WHERE id = ?", (player["id"],))
        if len(get_players(conn)) == get_setup(get_game(conn)).players:
            _start(conn)


def remove_player(conn, name):
    with transaction(conn):
        if get_game(conn)["status"] != "lobby":
            raise GameError("The game has started. Use replace-player instead.")
        player = player_named(conn, name)
        if player is None:
            raise GameError(f"There is no player called {name}.")
        conn.execute("DELETE FROM players WHERE id = ?", (player["id"],))
        conn.execute("UPDATE game SET starter = NULL WHERE starter = ?", (player["id"],))
        add_log(conn, f"{player['name']} was removed by the host")


def leave(conn, player):
    """Give up a seat before the game starts."""
    with transaction(conn):
        game = get_game(conn)
        if game["status"] != "lobby" or game["starter"] == player["id"]:
            raise GameError("You can't leave this game.")
        conn.execute("DELETE FROM players WHERE id = ?", (player["id"],))
        add_log(conn, f"{player['name']} left")


def cancel(conn, player):
    """End a game that hasn't started, for everyone, so another can be started."""
    with transaction(conn):
        game = get_game(conn)
        if game["status"] != "lobby" or game["starter"] != player["id"]:
            raise GameError("You can't cancel this game.")
        conn.execute("DELETE FROM players")
        conn.execute("UPDATE game SET status = 'cancelled', starter = NULL")
        add_log(conn, f"{player['name']} cancelled the game")


def deciding(game, players):
    """Players with something to decide this turn."""
    if game["status"] != "active":
        return []
    acting = engine.powers_to_act(get_state(game), played(players))
    return [p for p in players if set(powers(p)) & set(acting)]


def waiting_on(game, players):
    """Players whose orders are still needed."""
    return [p for p in deciding(game, players) if not p["submitted"]]


def closed(game, players):
    """Provinces nobody may enter yet."""
    setup = get_setup(game)
    return () if setup.late in played(players) else setup.closed


def slots_by_power(game, players, player):
    """{power: slots} for each of a player's countries with something to decide."""
    state, mine = get_state(game), powers(player)
    found = {}
    for power in engine.powers_to_act(state, mine):
        slots = engine.order_slots(state, power, closed(game, players))
        for slot in slots:
            slot["power"] = power
            if len(mine) > 1 and engine.is_numbered(slot["key"]):
                slot["key"] = f"{power}-{slot['key']}"
                slot["label"] += f" ({power.title()})"
        found[power] = slots
    return found


def order_slots(game, players, player):
    return [slot for slots in slots_by_power(game, players, player).values() for slot in slots]


def save_orders(conn, player_id, turn, chosen, submit=False, accepted=()):
    """Save a draft, or submit it. The last submission resolves the phase.

    A submission needing confirmation is saved as a draft instead.
    """
    with transaction(conn):
        game = get_game(conn)
        if game["status"] != "active" or game["turn"] != turn:
            raise GameError("That turn has already been resolved. Here is the current one.")
        state = get_state(game)
        players = get_players(conn)
        player = next((p for p in players if p["id"] == player_id), None)
        if player is None:
            raise GameError("You are no longer in this game.")
        slots = order_slots(game, players, player)
        if not slots:
            raise GameError("You have no orders to give this turn.")
        try:
            orders = engine.check_orders(slots, chosen)
            if submit:
                engine.fill_defaults(state, slots, orders)
        except ValueError as error:
            raise GameError(str(error)) from None

        outcome = Submission()
        if submit:
            outcome.missing = engine.missing_orders(slots, orders)
            last = all(p["id"] == player_id for p in waiting_on(game, players))
            last = last and not player["submitted"]
            outcome.clashes = clashes.find(state, slots, orders)
            needed = {CONFIRM_MISSING: outcome.missing, CONFIRM_CLASHES: outcome.clashes,
                      CONFIRM_LAST: last}
            outcome.confirm = [c for c in CONFIRMATIONS if needed[c] and c not in accepted]
            outcome.accepted = [c for c in CONFIRMATIONS if c in accepted or c in outcome.confirm]
        ready = submit and not outcome.confirm
        conn.execute("UPDATE players SET orders = ?, submitted = ? WHERE id = ?",
                     (json.dumps(orders), int(ready), player_id))
        if ready and not waiting_on(game, get_players(conn)):
            _resolve(conn, game, state)
            outcome.resolved = True
        return outcome


def _resolve(conn, game, state):
    orders, players, setup = {}, get_players(conn), get_setup(game)
    for player in players:
        for power, slots in slots_by_power(game, players, player).items():
            orders[power] = engine.fill_defaults(state, slots, json.loads(player["orders"]))
    results, next_state, winners = engine.resolve(
        state, orders, played(players), one_country_wins=not setup.joint_target)
    add_log(conn, f"{engine.phase_label(state)} resolved")
    if setup.late and setup.late not in played(players) and first_year_over(setup, next_state):
        _toss_for(conn, setup, players)
        players = get_players(conn)
    winners = _winners(setup, next_state, players, winners)
    if winners:
        next_state["name"] = "COMPLETED"
    conn.execute("INSERT INTO phases VALUES (?, ?, ?, ?)",
                 (game["turn"], json.dumps(state), json.dumps(orders), json.dumps(results)))
    conn.execute("UPDATE game SET turn = turn + 1, state = ?", (json.dumps(next_state),))
    conn.execute("UPDATE players SET orders = '{}', submitted = 0, draw_vote = 0")
    if winners:
        _finish(conn, winners)


def first_year_over(setup, state):
    """Whether the first autumn's moves and retreats are done."""
    return not state["name"].startswith((f"S{setup.year}", f"F{setup.year}"))


def _toss_for(conn, setup, players):
    """Give the country that joins late to a random player."""
    lucky = random.SystemRandom().choice(players)
    conn.execute("UPDATE players SET power = ? WHERE id = ?",
                 (" ".join(sorted([*powers(lucky), setup.late])), lucky["id"]))
    add_log(conn, f"{setup.late.title()} joined {lucky['name']}'s side on a coin toss")


def _winners(setup, state, players, champions):
    """All the countries of whoever has won, or none.

    `champions` are countries that won by themselves. Being the last player left also wins.
    """
    alive = surviving(state, players)
    for player in players:
        mine = powers(player)
        total = sum(len(state["centers"][power]) for power in mine)
        if (set(mine) & set(champions) or alive == [player]
                or setup.joint_target and total >= setup.joint_target):
            return mine
    return []


def surviving(state, players):
    """Players with any unit or supply centre left."""
    return [p for p in players if set(powers(p)) & set(engine.survivors(state))]


def victors(winners, players):
    """The winners in words: by country, or by name for players with several."""
    found = [p for p in players if set(powers(p)) & set(winners)]
    return [f"{p['name']} ({setups.names(powers(p))})" if len(powers(p)) > 1
            else setups.names(powers(p)) for p in found]


def _finish(conn, winners):
    conn.execute("UPDATE game SET status = 'finished', winners = ?", (json.dumps(winners),))
    sides = victors(winners, get_players(conn))
    add_log(conn, f"{sides[0]} won the game" if len(sides) == 1
            else f"Draw between {' and '.join(sides)}")


def vote_draw(conn, player_id, turn, vote):
    """Record a draw vote; the game ends once every survivor has voted for it."""
    with transaction(conn):
        game = get_game(conn)
        if game["status"] != "active" or game["turn"] != turn:
            raise GameError("That turn has already been resolved, which cleared all draw votes.")
        alive = surviving(get_state(game), get_players(conn))
        if player_id not in [p["id"] for p in alive]:
            raise GameError("Only surviving players can vote for a draw.")
        conn.execute("UPDATE players SET draw_vote = ? WHERE id = ?", (int(vote), player_id))
        alive = surviving(get_state(game), get_players(conn))
        if all(p["draw_vote"] for p in alive):
            left = engine.survivors(get_state(game))
            _finish(conn, [power for power in played(alive) if power in left])
