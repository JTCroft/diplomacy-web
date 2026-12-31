"""Copies of the game file: weekly while the site runs, on demand, and restoring.

Backups sit in a `backups` folder beside the game and are named by local time.
Each is also sent to S3 if a bucket is set (see offsite.py).
"""

import hashlib
import logging
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from . import access, db, offsite

MIN_INTERVAL = timedelta(days=7)
CHECK_SECONDS = 60 * 60
STAMP = "%Y%m%d-%H%M%S"
# Remembered devices are renewed by visits alone, which isn't a change to the game.
IGNORED_TABLES = {"devices"}

log = logging.getLogger(__name__)


def _folder(db_path):
    return Path(db_path).parent / "backups"


def _saved_at(db_path, name):
    """When a backup was made, or None for any other file."""
    match = re.fullmatch(re.escape(Path(db_path).stem) + r"-(\d{8}-\d{6})\.db", name)
    return datetime.strptime(match.group(1), STAMP) if match else None


def list_backups(db_path):
    """[(time, path)], oldest first. Leaves out copies set aside by a restore."""
    paths = _folder(db_path).glob("*.db")
    return sorted((_saved_at(db_path, p.name), p) for p in paths if _saved_at(db_path, p.name))


def list_offsite(db_path):
    """[(time, name)] of backups that are only in S3, oldest first."""
    if not offsite.bucket():
        return []
    here = {path.name for _, path in list_backups(db_path)}
    return sorted((_saved_at(db_path, name), name) for name in offsite.names(db_path) - here
                  if _saved_at(db_path, name))


def send_offsite(db_path):
    """Upload every backup S3 doesn't have yet; returns their names."""
    if not offsite.bucket():
        return []
    there = offsite.names(db_path)
    unsent = [path for _, path in list_backups(db_path) if path.name not in there]
    for path in unsent:
        offsite.upload(db_path, path)
    return [path.name for path in unsent]


def find_backup(db_path, file):
    """Path of a backup given as a path or bare name, fetching it from S3 if need be."""
    local = _folder(db_path) / Path(file).name
    for path in (Path(file), local):
        if path.is_file():
            return path
    if offsite.bucket() and Path(file).name in offsite.names(db_path):
        local.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        partial = local.with_suffix(".partial")
        partial.unlink(missing_ok=True)
        partial.touch(mode=0o600)
        try:
            offsite.download(db_path, local.name, partial)
            partial.chmod(0o600)
            partial.rename(local)
        finally:
            partial.unlink(missing_ok=True)
        return local
    raise access.GameError(f"There is no backup called {file}.")


def make_backup(db_path, label=""):
    """Copy the game, which may be in use. The copy only appears once complete."""
    folder = _folder(db_path)
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"{Path(db_path).stem}-{label}{datetime.now().strftime(STAMP)}.db"
    if path.exists():
        raise access.GameError(f"{path} already exists.")
    partial = path.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    partial.touch(mode=0o600)
    try:
        with closing(db.connect(db_path)) as source, closing(sqlite3.connect(partial)) as copy:
            source.backup(copy)
            # Keeps the backup to a single file.
            copy.execute("PRAGMA journal_mode = DELETE")
        partial.rename(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def _fingerprint(path):
    digest = hashlib.sha256()
    with closing(db.connect(path)) as conn:
        conn.execute("BEGIN")
        tables = [row["name"] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        for table in tables:
            if table in IGNORED_TABLES:
                continue
            digest.update(table.encode())
            for row in conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid'):
                digest.update(repr(tuple(row)).encode())
    return digest.digest()


def backup_if_due(db_path):
    """Back up a started game that has changed, at most once per MIN_INTERVAL."""
    if not Path(db_path).exists():
        return None
    with closing(db.connect(db_path)) as conn:
        if conn.execute("SELECT status FROM game").fetchone()["status"] in ("lobby", "cancelled"):
            return None
    existing = list_backups(db_path)
    if existing:
        saved_at, latest = existing[-1]
        if datetime.now() - saved_at < MIN_INTERVAL:
            return None
        if _fingerprint(latest) == _fingerprint(db_path):
            return None
    return make_backup(db_path)


def start_schedule(db_path):
    """Check hourly in the background for as long as the site runs."""
    def run():
        while True:
            try:
                path = backup_if_due(db_path)
                if path:
                    log.warning("Backed up the game to %s", path)
            except Exception:
                log.exception("Backing up the game failed; will try again in an hour")
            try:
                for name in send_offsite(db_path):
                    log.warning("Sent %s to S3", name)
            except Exception as error:
                log.error("Sending backups to S3 failed; will try again in an hour. %s", error)
            threading.Event().wait(CHECK_SECONDS)

    threading.Thread(target=run, name="backups", daemon=True).start()


def check_backup(path):
    """Raise GameError unless `path` is an intact game file."""
    if not Path(path).is_file():
        raise access.GameError(f"There is no backup at {path}.")
    try:
        with closing(db.connect(path)) as conn:
            sound = conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            sound = sound and conn.execute("SELECT status FROM game").fetchone() is not None
    except sqlite3.DatabaseError:
        sound = False
    if not sound:
        raise access.GameError(f"{path} is damaged or isn't a game file.")


def _set_aside(db_path):
    """Keep whatever is being replaced; returns where it went, or None."""
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    try:
        check_backup(db_path)
        return make_backup(db_path, "before-restore-")
    except (access.GameError, sqlite3.DatabaseError):
        # Too damaged to copy, so move it out of the way as it is.
        aside = f"{db_path}.damaged-{datetime.now().strftime(STAMP)}"
        for suffix in ("", "-wal", "-shm"):
            part = Path(f"{db_path}{suffix}")
            if part.exists():
                part.rename(f"{aside}{suffix}")
        return Path(aside)


def restore(db_path, backup_path):
    """Replace the game with a backup; returns where the replaced game was kept."""
    if Path(backup_path).resolve() == Path(db_path).resolve():
        raise access.GameError("That is the game file itself, not a backup.")
    check_backup(backup_path)
    aside = _set_aside(db_path)
    if not Path(db_path).exists():
        db.create(db_path).close()
    with closing(db.connect(backup_path)) as source, closing(db.connect(db_path)) as target:
        source.backup(target)
        access.add_log(target, "The game was restored from a backup by the host")
    return aside
