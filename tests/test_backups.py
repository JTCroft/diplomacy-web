"""Weekly backups and restoring."""

import sqlite3
from datetime import datetime, timedelta

import boto3
import pytest
from moto import mock_aws

from diplomacy_web import access, backups, cli, db, offsite, play


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "game.db"
    conn = db.create(path)
    play.create_game(conn, "http://test")
    for name in ("Ann", "Bo", "Cy", "Di", "Ed", "Flo", "Gus"):
        play.join(conn, name, "1234")
    conn.close()
    return path


@pytest.fixture
def clock(monkeypatch):
    """Lets a test move the backup clock forward."""
    class Clock(datetime):
        moment = datetime(2030, 1, 1, 12)

        @classmethod
        def now(cls):
            return cls.moment

    monkeypatch.setattr(backups, "datetime", Clock)
    return Clock


@pytest.fixture
def s3(monkeypatch):
    """A simulated S3 bucket."""
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.setenv(offsite.BUCKET_VARIABLE, "backups-test")
    offsite._client.cache_clear()
    with mock_aws():
        client = boto3.client("s3")
        client.create_bucket(Bucket="backups-test")
        yield client
    offsite._client.cache_clear()


def change(path, text="something happened"):
    conn = db.connect(path)
    access.add_log(conn, text)
    conn.close()


def logged(path):
    conn = db.connect(path)
    texts = [row["text"] for row in play.get_log(conn)]
    conn.close()
    return texts


def test_weekly_and_only_when_changed(path, clock):
    assert backups.backup_if_due(path)
    change(path)
    clock.moment += timedelta(days=6, hours=23)
    assert backups.backup_if_due(path) is None, "changed, but within the week"
    clock.moment += timedelta(hours=1)
    assert backups.backup_if_due(path)
    clock.moment += timedelta(days=30)
    assert backups.backup_if_due(path) is None, "a month on, but unchanged"
    conn = db.connect(path)
    conn.execute("UPDATE devices SET last_seen = last_seen + 1")
    assert backups.backup_if_due(path) is None, "a visit isn't a change"
    conn.execute("UPDATE players SET submitted = 1 WHERE name = 'Ann'")
    conn.close()
    assert backups.backup_if_due(path)
    assert len(backups.list_backups(path)) == 3


def test_no_automatic_backup_before_the_start(tmp_path):
    conn = db.create(tmp_path / "game.db")
    play.create_game(conn, "http://test")
    assert backups.backup_if_due(tmp_path / "game.db") is None


def test_backup_is_private_and_self_contained(path):
    copy = backups.make_backup(path)
    assert copy.stat().st_mode & 0o777 == 0o600
    backups.check_backup(copy)
    assert [p.name for p in copy.parent.iterdir()] == [copy.name]


def test_restore_while_the_site_is_open(path):
    change(path, "before")
    copy = backups.make_backup(path)
    change(path, "after")
    site = db.connect(path)
    site.execute("SELECT * FROM log").fetchall()
    aside = backups.restore(path, copy)
    texts = [row["text"] for row in play.get_log(site)]
    assert "before" in texts and "after" not in texts
    assert "restored from a backup" in texts[0]
    assert "after" in logged(aside)
    assert aside not in [p for _, p in backups.list_backups(path)]
    # The site can still write, and joins the same file.
    access.add_log(site, "carrying on")
    assert "carrying on" in logged(path)


@pytest.mark.parametrize("damage", ["missing", "garbage"])
def test_restore_over_a_lost_game(path, damage):
    change(path, "before")
    copy = backups.make_backup(path)
    path.unlink()
    if damage == "garbage":
        path.write_bytes(b"not a database" * 1000)
    aside = backups.restore(path, copy)
    assert "before" in logged(path)
    assert (aside is None) == (damage == "missing")
    if aside:
        assert aside.read_bytes().startswith(b"not a database")


def test_bad_backups_leave_the_game_alone(path, tmp_path):
    change(path, "current")
    garbage = tmp_path / "garbage.db"
    garbage.write_bytes(b"not a database" * 1000)
    other = tmp_path / "other.db"
    sqlite3.connect(other).execute("CREATE TABLE game (status TEXT)").connection.close()
    for bad in (garbage, other, tmp_path / "absent.db", path):
        with pytest.raises(access.GameError):
            backups.restore(path, bad)
    assert "current" in logged(path)
    assert not (tmp_path / "absent.db").exists()


def test_nothing_is_sent_without_a_bucket(path, monkeypatch):
    monkeypatch.delenv(offsite.BUCKET_VARIABLE, raising=False)
    backups.make_backup(path)
    assert backups.send_offsite(path) == [] and backups.list_offsite(path) == []


def test_each_backup_is_sent_once(path, clock, s3):
    first = backups.make_backup(path)
    assert backups.send_offsite(path) == [first.name]
    assert backups.send_offsite(path) == []
    stored = s3.get_object(Bucket="backups-test", Key=f"game/{first.name}")["Body"].read()
    assert stored == first.read_bytes()
    clock.moment += timedelta(days=8)
    second = backups.make_backup(path)
    backups.restore(path, first)  # Its set-aside copy stays on this machine.
    assert backups.send_offsite(path) == [second.name]


def test_failed_uploads_are_sent_later(path, s3, monkeypatch):
    copy = backups.make_backup(path)
    monkeypatch.setenv(offsite.BUCKET_VARIABLE, "no-such-bucket")
    with pytest.raises(offsite.OffsiteError):
        backups.send_offsite(path)
    monkeypatch.setenv(offsite.BUCKET_VARIABLE, "backups-test")
    assert backups.send_offsite(path) == [copy.name]


def test_recovering_on_a_new_machine(path, s3, tmp_path):
    change(path, "before the disk died")
    copy = backups.make_backup(path)
    backups.send_offsite(path)
    fresh = tmp_path / "elsewhere" / "game.db"
    assert [name for _, name in backups.list_offsite(fresh)] == [copy.name]
    found = backups.find_backup(fresh, copy.name)
    assert found.stat().st_mode & 0o777 == 0o600
    backups.restore(fresh, found)
    assert "before the disk died" in logged(fresh)
    assert backups.list_offsite(fresh) == []
    with pytest.raises(access.GameError):
        backups.find_backup(fresh, "game-20000101-000000.db")


def test_restart_needs_a_sent_backup(path, s3, monkeypatch):
    def run():
        monkeypatch.setattr(
            "sys.argv", ["diplomacy-web", "--db", str(path), "restart-game", "--yes"])
        cli.main()

    change(path, "the old game")
    monkeypatch.setenv(offsite.BUCKET_VARIABLE, "no-such-bucket")
    with pytest.raises(SystemExit):
        run()
    assert "the old game" in logged(path)
    for _, copy in backups.list_backups(path):
        copy.unlink()
    monkeypatch.setenv(offsite.BUCKET_VARIABLE, "backups-test")
    run()
    assert "the old game" not in logged(path)
    ((_, copy),) = backups.list_backups(path)
    assert "the old game" in logged(copy) and copy.name in offsite.names(path)
