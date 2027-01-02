"""SQLite storage. One database file holds one game."""

import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

DEFAULT_PATH = "data/game.db"
BUSY_TIMEOUT_SECONDS = 15

SCHEMA = """
CREATE TABLE game (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    token TEXT NOT NULL,
    base_url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'lobby',   -- lobby, active, finished, cancelled
    turn INTEGER NOT NULL DEFAULT 0,        -- seq of the phase being played
    state TEXT,                             -- current position
    starter INTEGER,                        -- player who may cancel it, if not the host
    winners TEXT NOT NULL DEFAULT '[]',     -- powers
    setup TEXT NOT NULL DEFAULT '7'         -- who plays what, see setups.py
);
CREATE TABLE players (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    name_key TEXT NOT NULL UNIQUE,          -- case-folded name
    pin_hash TEXT,                          -- NULL while a setup link is out
    power TEXT UNIQUE,                      -- one or more, separated by spaces
    failed_pins INTEGER NOT NULL DEFAULT 0,
    locked_until INTEGER NOT NULL DEFAULT 0,
    setup_hash TEXT,                        -- single-use link, hashed
    setup_kind TEXT,                        -- reset, replace
    draw_vote INTEGER NOT NULL DEFAULT 0,
    orders TEXT NOT NULL DEFAULT '{}',      -- this phase's orders by slot
    submitted INTEGER NOT NULL DEFAULT 0,
    turns_seen INTEGER NOT NULL DEFAULT 0   -- how many turns they've seen the results of
);
CREATE TABLE devices (
    token_hash TEXT PRIMARY KEY,
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    last_seen INTEGER NOT NULL
);
CREATE TABLE phases (
    seq INTEGER PRIMARY KEY,
    state TEXT NOT NULL,                    -- position before the orders
    orders TEXT NOT NULL,
    results TEXT NOT NULL
);
CREATE TABLE log (
    id INTEGER PRIMARY KEY,
    at INTEGER NOT NULL,
    text TEXT NOT NULL
);
"""


def default_path():
    return os.environ.get("DIPLOMACY_DB", DEFAULT_PATH)


def connect(path):
    conn = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _update_schema(conn)
    return conn


def _update_schema(conn):
    """Add what games made by earlier versions lack."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(game)")}
    if columns and "setup" not in columns:
        _add_column(conn, "setup TEXT NOT NULL DEFAULT '7'")
    if columns and "starter" not in columns and _add_column(conn, "starter INTEGER"):
        conn.execute("UPDATE game SET starter = (SELECT min(id) FROM players)"
                     " WHERE status = 'lobby'")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(players)")}
    if columns and "turns_seen" not in columns and _add_column(
            conn, "turns_seen INTEGER NOT NULL DEFAULT 0", "players"):
        conn.execute("UPDATE players SET turns_seen = (SELECT turn FROM game)")


def _add_column(conn, column, table="game"):
    """Returns whether it was added, rather than already there."""
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    except sqlite3.OperationalError as error:
        if "duplicate column" not in str(error):  # Another visit just added it.
            raise
        return False
    return True


def create(path):
    """Create an empty database readable only by its owner."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    conn = connect(path)
    conn.executescript("PRAGMA journal_mode = WAL;" + SCHEMA)
    return conn


def delete(path):
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


@contextmanager
def draft(path):
    """A new database that only appears at `path` once it is filled in.

    Raises FileExistsError rather than replace another.
    """
    hidden = Path(path).with_name(f"{secrets.token_hex(8)}.new")
    try:
        with closing(create(hidden)) as conn:
            yield conn
        os.link(hidden, path)
    finally:
        delete(hidden)


def draft_or_open(path):
    """For starting a game: a new database, or the one a cancelled game left."""
    return closing(connect(path)) if Path(path).exists() else draft(path)


@contextmanager
def transaction(conn):
    """Exclusive write transaction, so simultaneous submissions queue up."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
