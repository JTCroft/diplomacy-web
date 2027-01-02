"""Starting a game from the site: when there is none, or the last has finished."""

from contextlib import closing

import pytest

from diplomacy_web import access, backups, cli, db, play, practice
from diplomacy_web.app import create_app

NAMES = ["Ann", "Bo", "Cy", "Di", "Ed", "Flo", "Gus"]


@pytest.fixture
def path(tmp_path):
    return tmp_path / "game.db"


def start(app, name="Ann", pin="1234"):
    client = app.test_client()
    return client, client.post("/new-game", data={"name": name, "pin": pin})


def finished(path, names=NAMES, bot_names=()):
    """A finished game, as (app, connection, a client for each name)."""
    conn, clients = db.create(path), {}
    code = play.create_game(conn, "http://test")
    app = create_app(path, bot_names)
    for name in names:
        clients[name] = app.test_client()
        clients[name].post(f"/join/{code}", data={"name": name, "pin": "1234"})
    for player in play.get_players(conn):
        play.vote_draw(conn, player["id"], 0, True)
    assert play.get_game(conn)["status"] == "finished"
    return app, conn, clients


def test_first_visitor_starts_a_game(path):
    app = create_app(path)
    stranger = app.test_client()
    page = stranger.get("/").text
    assert "Start a game" in page and "Join a game" not in page
    for address in ("/status", "/turns/0", "/join/BCDF", "/setup/x"):
        assert stranger.get(address).headers["Location"] == "/"
    for address in ("/sign-in", "/sign-out", "/join", "/orders", "/draw"):
        assert stranger.post(address).headers["Location"] == "/"
    assert backups.backup_if_due(path) is None
    assert start(app, pin="12")[1].status_code == 400
    assert not list(path.parent.iterdir()), "looking around creates nothing"

    ann, response = start(app)
    assert response.headers["Location"] == "/"
    with closing(db.connect(path)) as conn:
        code = play.get_game(conn)["token"]
        assert f"http://localhost/join/{code}" in ann.get("/").text
        assert start(app, "Bo")[1].headers["Location"] == "/"
        assert [p["name"] for p in play.get_players(conn)] == ["Ann"], "only one can start it"
    assert code not in stranger.get("/").text
    assert stranger.post("/join", data={"code": code}).headers["Location"] == f"/join/{code}"


def test_a_player_follows_a_finished_game(path):
    app, conn, clients = finished(path)
    old = play.get_game(conn)["token"]
    assert "/new-game" in clients["Bo"].get("/").text
    stranger = app.test_client()
    assert "/new-game" not in stranger.get("/").text
    assert start(app, "Eve")[1].headers["Location"] == "/"
    assert play.get_game(conn)["status"] == "finished", "strangers can't"

    assert clients["Bo"].get("/new-game").status_code == 200
    assert play.get_game(conn)["status"] == "finished", "looking isn't starting"
    clients["Bo"].post("/new-game")
    game = play.get_game(conn)
    assert game["status"] == "lobby" and game["token"] != old
    assert [p["name"] for p in play.get_players(conn)] == ["Bo"]
    assert game["token"] in clients["Bo"].get("/").text
    [(_, saved)] = backups.list_backups(path)
    with closing(db.connect(saved)) as copy:
        assert play.get_game(copy)["status"] == "finished"

    assert "Sign in" in clients["Ann"].get("/").text
    for name in ("Ann", "Cy", "Di", "Ed", "Flo", "Hal"):
        play.join(conn, name, "1234")
    assert play.get_game(conn)["status"] == "active"
    assert "Bo, playing" in clients["Bo"].get("/").text


def test_a_game_in_progress_is_safe(path):
    _, conn, clients = finished(path)
    clients["Bo"].post("/new-game")
    before = play.get_game(conn)["token"]
    clients["Bo"].post("/new-game")
    for name in NAMES:
        if name != "Bo":
            play.join(conn, name, "1234")
    client = clients["Ann"]
    client.post("/sign-in", data={"name": "Ann", "pin": "1234"})
    assert client.get("/new-game").headers["Location"] == "/"
    client.post("/new-game")
    assert play.get_game(conn)["status"] == "active" and play.get_game(conn)["token"] == before
    with pytest.raises(access.GameError):
        play.follow_on(conn, 1, "7")


def test_the_starter_can_cancel(path):
    app = create_app(path)
    ann, _ = start(app)
    with closing(db.connect(path)) as conn:
        old = play.get_game(conn)["token"]
        bo = app.test_client()
        bo.post(f"/join/{old}", data={"name": "Bo", "pin": "1234"})
        assert "Cancel game" not in bo.get("/").text
        for post in (bo.post, app.test_client().post):
            assert post("/cancel-game").headers["Location"] == "/"
        ann.post("/leave")
        assert len(play.get_players(conn)) == 2, "the starter cancels instead"

        assert "/cancel-game" in ann.get("/").text
        assert "1 other player has" in ann.get("/cancel-game").text
        assert play.get_game(conn)["status"] == "lobby", "looking isn't cancelling"
        ann.post("/cancel-game")
        for client in (ann, bo, app.test_client()):
            assert "There is no game yet" in client.get("/").text
            assert client.get("/status").headers["Location"] == "/"
            assert client.get(f"/join/{old}").headers["Location"] == "/"
        assert backups.backup_if_due(path) is None

        assert start(app, "Bo", pin="12")[1].status_code == 400
        assert play.get_game(conn)["status"] == "cancelled"
        bo, _ = start(app, "Bo")
        assert "Cancel game" in bo.get("/").text
        assert play.get_game(conn)["token"] != old
        assert start(app, "Cy")[1].headers["Location"] == "/"
        assert [p["name"] for p in play.get_players(conn)] == ["Bo"]


def test_others_can_leave_until_it_starts(path):
    app = create_app(path)
    start(app)
    with closing(db.connect(path)) as conn:
        code, clients = play.get_game(conn)["token"], {}

        def join(name):
            clients[name] = app.test_client()
            clients[name].post(f"/join/{code}", data={"name": name, "pin": "1234"})

        join("Bo")
        assert "Leave game" in clients["Bo"].get("/").text
        clients["Bo"].post("/leave")
        assert "Join a game" in clients["Bo"].get("/").text
        assert [p["name"] for p in play.get_players(conn)] == ["Ann"]
        for name in NAMES[1:]:
            join(name)
        clients["Bo"].post("/leave")
        assert len(play.get_players(conn)) == 7 and "Bo, playing" in clients["Bo"].get("/").text


def test_practice_while_waiting(path):
    ann, _ = start(create_app(path))
    assert "/practice/start" in ann.get("/").text
    ann.post("/practice/start", data={"name": "Ann", "pin": "1234"})
    assert "Ann, playing" in ann.get("/practice/").text
    assert "Cancel game" in ann.get("/").text


def test_host_commands_after_cancelling(path, monkeypatch, capsys):
    def run(*args):
        monkeypatch.setattr("sys.argv", ["diplomacy-web", "--db", str(path), *args])
        cli.main()

    run("create-game")
    with closing(db.connect(path)) as conn:
        assert play.get_game(conn)["starter"] is None, "the host's game isn't a player's to cancel"
        conn.execute("UPDATE game SET status = 'cancelled'")
    for command in (["status"], ["restart-game", "--yes"]):
        with pytest.raises(SystemExit, match="cancelled"):
            run(*command)
    run("backup")  # Updating the server does this first.
    run("create-game", "--players", "3")
    run("status")
    assert "0 of 3" in capsys.readouterr().out


def test_waiting_games_from_before_can_be_cancelled(path):
    ann, _ = start(create_app(path))
    with closing(db.connect(path)) as conn:
        conn.execute("ALTER TABLE game DROP COLUMN starter")
    assert "Cancel game" in ann.get("/").text


def test_bots_stay_for_the_next_practice_game(path):
    names = [*practice.BOT_NAMES, "Ann"]
    _, conn, clients = finished(path, names, practice.BOT_NAMES)
    clients["Ann"].post("/new-game")
    assert play.get_game(conn)["status"] == "active" and play.get_game(conn)["turn"] == 0
    assert sorted(p["name"] for p in play.get_players(conn)) == sorted(names)
    assert not backups.list_backups(path)
