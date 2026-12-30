"""Practice games started from the homepage: one person against bots.

Each is a file of its own, named after a hash of the player's name, so a name and
PIN are enough to find it again. The bots move as pages are opened.
"""

import hashlib
import re
import time
from contextlib import closing
from pathlib import Path

from . import access, bots, db, play, practice, setups

FOLDER = "practice"
KEEP_SECONDS = 30 * 24 * 60 * 60
MAX_GAMES = 50  # Anyone can start one, so the least recently played make way.
NAME_TAKEN = "That name already has a practice game. Sign in to it, or choose another name."

_KEY_RE = re.compile(r"([0-9a-f]{64})\.(.+)")


def _path(db_path, game_id):
    return Path(db_path).with_name(FOLDER) / f"{game_id}.db"


def _game_id(name):
    return hashlib.sha256(" ".join(name.split()).casefold().encode()).hexdigest()


def _make_room(folder):
    games = sorted(folder.glob("*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for number, path in enumerate(games, start=1):
        if number >= MAX_GAMES or path.stat().st_mtime < time.time() - KEEP_SECONDS:
            db.delete(path)


def start(db_path, raw_name, pin, setup=setups.DEFAULT):
    """Start a game for a new name; returns the key that keeps a device signed in."""
    name = access.clean_name(raw_name)
    access.hash_pin(pin)  # Refuses a bad PIN before anything is created.
    game_id = _game_id(name)
    path = _path(db_path, game_id)
    if path.exists():
        raise access.GameError(NAME_TAKEN)
    _make_room(path.parent)
    try:
        with db.draft(path) as conn:
            practice.set_up(conn, "", setup)
            device = play.join(conn, name, pin)
    except FileExistsError:
        raise access.GameError(NAME_TAKEN) from None
    return f"{game_id}.{device}"


def sign_in(db_path, name, pin):
    """Returns a key for this device, or None if refused."""
    game_id = _game_id(name)
    path = _path(db_path, game_id)
    if not path.exists():
        return None
    with closing(db.connect(path)) as conn:
        device = access.sign_in(conn, name, pin)
    return device and f"{game_id}.{device}"


def open_game(db_path, key):
    """The game a device is signed in to, as (conn, player, whether to renew), or None."""
    match = _KEY_RE.fullmatch(key or "")
    if match is None or not (path := _path(db_path, match[1])).exists():
        return None
    conn = db.connect(path)
    player, renew = access.player_for_device(conn, match[2])
    if player is None:
        conn.close()
        return None
    return conn, player, renew


def sign_out(conn, key):
    access.forget_device(conn, key.partition(".")[2])


def catch_up(conn):
    """Play the bots' turns until the person has something to decide."""
    turn = None
    while turn != (turn := play.get_game(conn)["turn"]):
        practice.take_turns(conn, bots.STYLES[0])
