"""PINs, remembered devices and single-use setup links."""

import hashlib
import re
import secrets
import time

from werkzeug.security import check_password_hash, generate_password_hash

from .db import transaction

MAX_NAME_LENGTH = 24
FREE_PIN_ATTEMPTS = 5
LOCK_SECONDS = 60 * 60
MAX_LOCK_SECONDS = 24 * 60 * 60
DEVICE_SECONDS = 90 * 24 * 60 * 60
DEVICE_REFRESH_SECONDS = 24 * 60 * 60

# Says the same whatever the reason, so strangers can't learn who is playing.
SIGN_IN_ERROR = (
    f"That name and PIN don't match. After {FREE_PIN_ATTEMPTS} wrong PINs a name is locked for"
    " an hour or more, even with the right PIN. If the host has reset your PIN, use the link"
    " they sent you.")

_PIN_RE = re.compile(r"[0-9]{4}")
_NAME_RE = re.compile(r"[A-Za-z -]*[A-Za-z][A-Za-z -]*")
# Checked for unknown names, so they take as long to refuse as real ones.
_NO_PIN_HASH = generate_password_hash(secrets.token_urlsafe())


class GameError(Exception):
    """A problem to show to the player."""


def now():
    return int(time.time())


def add_log(conn, text):
    conn.execute("INSERT INTO log (at, text) VALUES (?, ?)", (now(), text))


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def clean_name(raw):
    name = " ".join((raw or "").split())
    if len(name) > MAX_NAME_LENGTH or not _NAME_RE.fullmatch(name):
        raise GameError(f"Choose a name of up to {MAX_NAME_LENGTH} characters,"
                        " using only the letters A to Z, spaces and hyphens.")
    return name


def hash_pin(raw):
    if not _PIN_RE.fullmatch(raw or ""):
        raise GameError("The PIN must be exactly four digits.")
    return generate_password_hash(raw)


def player_named(conn, name):
    return conn.execute(
        "SELECT * FROM players WHERE name_key = ?", (" ".join(name.split()).casefold(),)
    ).fetchone()


# Remembered devices

def remember_device(conn, player_id):
    """Returns the cookie value for a newly signed-in device."""
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO devices VALUES (?, ?, ?)", (_digest(token), player_id, now()))
    return token


def player_for_device(conn, token):
    """Returns (player, whether the cookie is due a renewal)."""
    if not token:
        return None, False
    row = conn.execute(
        "SELECT p.*, d.last_seen FROM devices d JOIN players p ON p.id = d.player_id"
        " WHERE d.token_hash = ? AND d.last_seen > ?",
        (_digest(token), now() - DEVICE_SECONDS),
    ).fetchone()
    if row is None:
        return None, False
    renew = row["last_seen"] < now() - DEVICE_REFRESH_SECONDS
    if renew:
        conn.execute("UPDATE devices SET last_seen = ? WHERE token_hash = ?",
                     (now(), _digest(token)))
    return row, renew


def forget_device(conn, token):
    conn.execute("DELETE FROM devices WHERE token_hash = ?", (_digest(token or ""),))


# Signing in

def _lock_seconds(failed):
    """An hour once the free attempts are used, then doubling up to a day."""
    extra = failed - FREE_PIN_ATTEMPTS
    if extra < 0:
        return 0
    return min(LOCK_SECONDS * 2 ** min(extra, 10), MAX_LOCK_SECONDS)


def sign_in(conn, name, pin):
    """Returns a device token, or None if the sign-in is refused for any reason."""
    player = player_named(conn, name)
    checked = player["pin_hash"] if player else None
    matches = check_password_hash(checked or _NO_PIN_HASH, pin or "")
    if checked is None:
        return None
    with transaction(conn):
        player = conn.execute("SELECT * FROM players WHERE id = ? AND pin_hash = ?",
                              (player["id"], checked)).fetchone()
        if player is None or player["locked_until"] > now():
            return None
        if matches:
            conn.execute("UPDATE players SET failed_pins = 0, locked_until = 0 WHERE id = ?",
                         (player["id"],))
            return remember_device(conn, player["id"])
        failed = player["failed_pins"] + 1
        lock = _lock_seconds(failed)
        conn.execute("UPDATE players SET failed_pins = ?, locked_until = ? WHERE id = ?",
                     (failed, now() + lock if lock else 0, player["id"]))
        if failed == FREE_PIN_ATTEMPTS:
            add_log(conn, f"Sign-in for {player['name']} was locked after repeated wrong PINs")
        return None


# Setup links, for a forgotten PIN or a replacement player

def issue_setup_link(conn, name, kind):
    """Invalidate a player's PIN and devices; returns the link's token."""
    token = secrets.token_urlsafe(24)
    with transaction(conn):
        player = player_named(conn, name)
        if player is None:
            raise GameError(f"There is no player called {name}.")
        conn.execute(
            "UPDATE players SET pin_hash = NULL, failed_pins = 0, locked_until = 0,"
            " setup_hash = ?, setup_kind = ? WHERE id = ?",
            (_digest(token), kind, player["id"]),
        )
        conn.execute("DELETE FROM devices WHERE player_id = ?", (player["id"],))
        if kind == "replace":
            conn.execute("UPDATE players SET draw_vote = 0 WHERE id = ?", (player["id"],))
        what = "PIN was reset" if kind == "reset" else "place is being handed over"
        add_log(conn, f"{player['name']}'s {what} by the host")
    return token


def player_for_setup(conn, token):
    return conn.execute(
        "SELECT * FROM players WHERE setup_hash = ?", (_digest(token),)
    ).fetchone()


def use_setup_link(conn, token, pin, name=None):
    """Set the new PIN (and name, for a replacement); returns a device token."""
    pin_hash = hash_pin(pin)
    with transaction(conn):
        player = player_for_setup(conn, token)
        if player is None:
            raise GameError("This link has already been used.")
        new_name = player["name"]
        if player["setup_kind"] == "replace":
            new_name = clean_name(name)
            clash = player_named(conn, new_name)
            if clash is not None and clash["id"] != player["id"]:
                raise GameError("Someone is already using that name.")
            add_log(conn, f"{new_name} took over from {player['name']}")
        conn.execute(
            "UPDATE players SET name = ?, name_key = ?, pin_hash = ?, setup_hash = NULL,"
            " setup_kind = NULL WHERE id = ?",
            (new_name, new_name.casefold(), pin_hash, player["id"]),
        )
        return remember_device(conn, player["id"])
