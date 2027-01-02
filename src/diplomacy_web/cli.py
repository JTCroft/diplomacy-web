"""Host commands. None of them reveals anyone's orders."""

import argparse
import os
import sys
from contextlib import closing
from pathlib import Path

from . import access, backups, bots, db, engine, network, offsite, play, practice, setups

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5050
URL_VARIABLE = "DIPLOMACY_URL"
PRACTICE_PORT = 5051


def _open(path, even_cancelled=False):
    if not Path(path).exists():
        raise access.GameError(f"No game at {path}. Run create-game first.")
    conn = db.connect(path)
    if not even_cancelled and play.get_game(conn)["status"] == "cancelled":
        conn.close()
        raise access.GameError("The last game was cancelled or wiped."
                               " Start another on the site, or run create-game.")
    return conn


def _site(conn, path=""):
    return f"{play.get_game(conn)['base_url']}/{path}"


def _invite(conn):
    return _site(conn, f"join/{play.get_game(conn)['token']}")


def _print_links(conn):
    print(f"Site: {_site(conn)}")
    if play.get_game(conn)["status"] == "lobby":
        print(f"Private link for joining: {_invite(conn)}")


def create_game(args):
    try:
        with db.draft_or_open(args.db) as conn:
            play.create_game(conn, args.url, args.players)
    except FileExistsError:
        raise access.GameError(f"{args.db} already holds a game. Use --db with another path"
                               " for a new one.") from None
    conn = db.connect(args.db)
    setup = setups.SETUPS[args.players]
    print(f"{setup.label}. {setup.summary}")
    print(f"Send this private link to all {setup.players} players:\n{_invite(conn)}\n"
          f"Once they have joined, the game is at {_site(conn)}")


def show_status(args):
    conn = _open(args.db)
    game, players = play.get_game(conn), play.get_players(conn)
    _print_links(conn)
    if game["status"] == "lobby":
        print(f"Waiting for players: {len(players)} of {play.get_setup(game).players} have joined")
    else:
        print(engine.phase_label(play.get_state(game)))
    waiting = {p["id"] for p in play.waiting_on(game, players)}
    for player in players:
        power = f" ({setups.names(play.powers(player))})" if player["power"] else ""
        note = " - waiting for orders" if player["id"] in waiting else ""
        print(f"  {player['name']}{power}{note}")


def set_url(args):
    conn = _open(args.db)
    conn.execute("UPDATE game SET base_url = ?", (args.url.rstrip("/"),))
    _print_links(conn)


def reset_pin(args):
    conn = _open(args.db)
    token = access.issue_setup_link(conn, args.name, "reset")
    print(f"Send this single-use link to {args.name}:\n{_site(conn, f'setup/{token}')}")


def replace_player(args):
    conn = _open(args.db)
    if play.get_game(conn)["status"] == "lobby":
        raise access.GameError("The game hasn't started. Use remove-player instead.")
    token = access.issue_setup_link(conn, args.name, "replace")
    print(f"Send this single-use link to the new player:\n{_site(conn, f'setup/{token}')}")


def remove_player(args):
    play.remove_player(_open(args.db), args.name)
    print(f"Removed {args.name}")


def backup(args):
    _open(args.db, even_cancelled=True).close()
    print(f"Saved {backups.make_backup(args.db)}")
    for name in backups.send_offsite(args.db):
        print(f"Sent {name} to S3")


def _summary(path):
    """One line on where a game file has got to."""
    try:
        backups.check_backup(path)
    except access.GameError:
        return "missing or damaged"
    with closing(db.connect(path)) as conn:
        game, players = play.get_game(conn), play.get_players(conn)
        if game["status"] == "cancelled":
            return "cancelled or wiped"
        if game["status"] == "lobby":
            return f"not started, {len(players)} of {play.get_setup(game).players} joined"
        submitted = sum(p["submitted"] for p in players)
        return f"{engine.phase_label(play.get_state(game))}, {submitted} submitted"


def restore(args):
    if args.file is None:
        found = [(at, path.name, _summary(path)) for at, path in backups.list_backups(args.db)]
        try:
            found += [(at, name, "only in S3") for at, name in backups.list_offsite(args.db)]
        except offsite.OffsiteError as error:
            print(f"Couldn't list the backups in S3. {error}\n", file=sys.stderr)
        if not found:
            raise access.GameError("There are no backups yet.")
        for saved_at, name, summary in sorted(found):
            print(f"{saved_at:%d %b %Y %H:%M}  {name}  {summary}")
        print("\nTo go back to one of these: diplomacy-web restore NAME")
        return
    source = backups.find_backup(args.db, args.file)
    backups.check_backup(source)
    print(f"Now:    {_summary(args.db)}\nBackup: {_summary(source)}")
    if not args.yes and input("Replace the game with this backup? [y/N] ").lower() != "y":
        raise access.GameError("Nothing was changed.")
    aside = backups.restore(args.db, source)
    print("Restored." + (f" The replaced game was kept at {aside}" if aside else ""))


def restart_game(args):
    _open(args.db).close()
    print(f"Now: {_summary(args.db)}")
    if not args.yes and input("Wipe this game and start again? [y/N] ").lower() != "y":
        raise access.GameError("Nothing was changed.")
    backup(args)  # Raises, leaving the game alone, if it can't be saved or sent.
    play.restart(_open(args.db), args.keep_players)
    print("Restarted with the same players and new powers." if args.keep_players
          else "Wiped. Anyone can now start a game from the homepage.")


def serve(args):
    from .server import Server

    if not Path(args.db).exists():
        print(f"No game at {args.db} yet. The first person to open the site can start one.")
    if offsite.bucket():
        print(f"Sending backups to S3 bucket {offsite.bucket()}")
    else:
        print(f"Backups are only kept on this computer; set {offsite.BUCKET_VARIABLE} to use S3")
    sys.stdout.flush()
    Server(args.db, args.host, args.port, lambda: backups.start_schedule(args.db)).run()


def practise(args):
    from .server import Server

    path = practice.path_beside(args.db)
    if args.restart:
        if not path.exists():
            raise access.GameError("There is no practice game yet. Run practice to start one.")
        with closing(db.connect(path)) as conn:
            play.restart(conn, keep_players=True)
        print("Practice game restarted with the same players and new powers.")
        return
    port = args.port or network.free_port(PRACTICE_PORT)
    url = f"http://{network.address()}:{port}"
    if args.new:
        db.delete(path)
    if not path.exists():
        setup = args.players or setups.DEFAULT
        most = setups.SETUPS[setup].players - 1
        practice.create(path, url, setup, min(args.bots or most, most))
    elif args.players:
        raise access.GameError("There is already a practice game. Add --new to replace it.")
    with closing(db.connect(path)) as conn:
        conn.execute("UPDATE game SET base_url = ?", (url,))
        seats = play.get_setup(play.get_game(conn)).players
        seats -= len(play.get_players(conn))
        link = _invite(conn) if seats else _site(conn)
        print(f"Practice game in {path}. Your real game isn't touched.\n"
              f"Open this link here or on any device on your network: {link}\n"
              f"To see a bot's side, sign in as {practice.BOT_NAMES[0]} (or another) with PIN"
              f" {practice.BOT_PIN}. Ctrl-C stops.")
        if seats:
            print(f"Waiting for {seats} to join before it starts.")
    sys.stdout.flush()
    Server(path, network.EVERYWHERE, port, lambda: practice.start_bots(path, args.style),
           practice.BOT_NAMES).run()


def _add_players(command, default=None):
    command.add_argument("--players", choices=setups.SETUPS, default=default,
                         help="number of players, and who plays what (default: 7)")


def _parser():
    parser = argparse.ArgumentParser(prog="diplomacy-web")
    parser.add_argument("--db", default=db.default_path(), help="game file (default: %(default)s)")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    def add(name, function, help_text):
        command = commands.add_parser(name, help=help_text)
        command.set_defaults(function=function)
        return command

    command = add("create-game", create_game, "start a game and print the link for joining")
    command.add_argument("--url", default=os.environ.get(URL_VARIABLE)
                         or f"http://{DEFAULT_HOST}:{DEFAULT_PORT}",
                         help="address players will use (default: %(default)s)")
    _add_players(command, setups.DEFAULT)
    command = add("serve", serve, "run the website")
    command.add_argument("--host", default=DEFAULT_HOST)
    command.add_argument("--port", type=int, default=DEFAULT_PORT)
    command = add("practice", practise, "play a throwaway game against bots")
    again = command.add_mutually_exclusive_group()
    again.add_argument("--restart", action="store_true",
                       help="restart the practice game, even while it's running, and exit")
    again.add_argument("--new", action="store_true", help="discard the last practice game")
    command.add_argument("--style", choices=bots.STYLES, default=bots.STYLES[0],
                         help="how the bots play (default: %(default)s)")
    command.add_argument("--bots", type=int, choices=range(1, len(engine.POWERS)),
                         help="seats to fill in a new game (default: all but one)")
    _add_players(command)
    command.add_argument("--port", type=int,
                         help=f"default: {PRACTICE_PORT}, or any free port if that's taken")
    add("status", show_status, "show the links, the players and who is being waited for")
    add("set-url", set_url, "change the address used in links").add_argument("url")
    for name, function, help_text in (
        ("reset-pin", reset_pin, "print a link for a player to choose a new PIN"),
        ("remove-player", remove_player, "free a place before the game starts"),
        ("replace-player", replace_player, "print a link for someone to take over a power"),
    ):
        add(name, function, help_text).add_argument("name")
    add("backup", backup, "save a copy of the game now")
    command = add("restart-game", restart_game, "back up and wipe, so anyone can start a new game")
    command.add_argument("--keep-players", action="store_true",
                         help="keep names and PINs, and deal new powers straight away")
    command.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    command = add("restore", restore, "list backups, or go back to one")
    command.add_argument("file", nargs="?", metavar="NAME", help="a listed backup, or a path")
    command.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    return parser


def main():
    args = _parser().parse_args()
    try:
        args.function(args)
    except (access.GameError, offsite.OffsiteError) as error:
        sys.exit(str(error))
