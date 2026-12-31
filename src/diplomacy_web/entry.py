"""The front door: the homepage's forms, joining and signing in."""

from pathlib import Path

from flask import (
    Blueprint, abort, current_app, g, redirect, render_template, request, url_for,
)

from . import access, backups, db, invites, play, setups

COOKIE = "device"
NAME_COOKIE = "name"
NAME_SECONDS = 400 * 24 * 60 * 60  # The longest browsers allow.

NO_SUCH_CODE = "That code doesn't match a game. Check it with the host."
NOT_JOINABLE = "No game is waiting for players. If you have already joined, sign in instead."
TOO_MANY_CODES = ("Joining is paused after too many wrong codes."
                  f" Try again in {invites.WINDOW_SECONDS // 60} minutes.")

# All there is to do while there is no game.
WITHOUT_A_GAME = {"game.home", "entry.new_game", "entry.forget_name"}

bp = Blueprint("entry", __name__)


@bp.before_request
def open_game():
    """Open the database and identify the device before each request."""
    g.conn = g.game = g.me = None
    if Path(current_app.config["DB_PATH"]).exists():
        g.conn = db.connect(current_app.config["DB_PATH"])
        g.game = play.get_game(g.conn)
        if g.game is None:
            abort(404)
        if g.game["status"] == "cancelled":
            g.game = None
    if g.game is None:
        return None if request.endpoint in WITHOUT_A_GAME else redirect(url_for("game.home"))
    g.me, g.renew = access.player_for_device(g.conn, request.cookies.get(COOKIE))


@bp.after_request
def renew_cookie(response):
    if g.get("renew"):
        _remember(response, request.cookies[COOKIE], g.me["name"])
    return response


def set_cookie(response, name, value, max_age):
    response.set_cookie(name, value, max_age=max_age, httponly=True, samesite="Lax",
                        secure=request.is_secure)


def _remember(response, device_token, player_name):
    """Keep the device signed in, and its name for when that lapses."""
    set_cookie(response, COOKIE, device_token, access.DEVICE_SECONDS)
    set_cookie(response, NAME_COOKIE, player_name, NAME_SECONDS)


def _signed_in(device_token):
    response = redirect(url_for("game.home"))
    player, _ = access.player_for_device(g.conn, device_token)
    _remember(response, device_token, player["name"])
    return response


def message(title, text):
    return render_template("message.html", title=title, text=text)


# The homepage

def homepage(status=200, name=None, **errors):
    """For visitors who aren't signed in. `errors` are `sign_in_error` and `code_error`."""
    remembered = request.cookies.get(NAME_COOKIE, "")
    return render_template(
        "home.html", name=remembered if name is None else name, remembered=remembered,
        name_length=access.MAX_NAME_LENGTH, code_length=invites.CODE_LENGTH,
        **errors,
    ), status


# Starting a game, when there isn't one or the last has finished

def chosen_setup(default=setups.DEFAULT):
    """The number of players picked in a form."""
    return request.form.get("setup", default)


@bp.route("/new-game", methods=["GET", "POST"])
def new_game():
    if g.game is None:
        return _first_game()
    if g.me is None or g.game["status"] != "finished":
        return redirect(url_for("game.home"))
    if request.method == "GET":
        return render_template("follow_on.html", setups=setups.SETUPS,
                               setup_key=g.game["setup"])
    bot_names = current_app.config["BOT_NAMES"]
    try:
        if not bot_names:  # Practice games aren't worth a backup.
            backups.make_backup(current_app.config["DB_PATH"])
        play.follow_on(g.conn, g.me["id"], chosen_setup(g.game["setup"]), bot_names)
    except access.GameError:
        pass  # Someone else started one at the same moment.
    return redirect(url_for("game.home"))


def _first_game():
    """Whoever starts the game also takes the first seat."""
    error, name = None, request.cookies.get(NAME_COOKIE, "")
    if request.method == "POST":
        name, path = request.form.get("name", ""), current_app.config["DB_PATH"]
        try:
            with db.draft_or_open(path) as conn:
                device = play.start_game(conn, request.url_root, chosen_setup(), name,
                                         request.form.get("pin"))
            g.conn = g.conn or db.connect(path)
            return _signed_in(device)
        except access.GameError as problem:
            error = str(problem)
        except FileExistsError:  # Someone else started one at the same moment.
            return redirect(url_for("game.home"))
    return render_template("new_game.html", error=error, name=name, setups=setups.SETUPS,
                           setup_key=chosen_setup(),
                           name_length=access.MAX_NAME_LENGTH), 400 if error else 200


# Joining

def _code_problem(code):
    """Why a joining code can't be used, as (text, status), or None."""
    guesses = current_app.extensions["guesses"]
    if g.game["status"] != "lobby":
        return NOT_JOINABLE, 400
    if guesses.blocked():
        return TOO_MANY_CODES, 429
    if code.strip().upper() != g.game["token"].upper():
        guesses.add_wrong()
        return NO_SUCH_CODE, 404
    return None


@bp.post("/join")
def enter_code():
    if g.me is not None:
        return redirect(url_for("game.home"))
    problem = _code_problem(request.form.get("code", ""))
    if problem:
        return homepage(problem[1], code_error=problem[0])
    return redirect(url_for("entry.join", invite=g.game["token"]))


@bp.route("/join/<invite>", methods=["GET", "POST"])
def join(invite):
    """The private link for taking a seat. Afterwards it just leads to the game."""
    if g.me is not None or g.game["status"] != "lobby":
        return redirect(url_for("game.home"))
    problem = _code_problem(invite)
    if problem:
        return homepage(problem[1], code_error=problem[0])
    error, name = None, request.cookies.get(NAME_COOKIE, "")
    if request.method == "POST":
        name = request.form.get("name", "")
        try:
            return _signed_in(play.join(g.conn, name, request.form.get("pin")))
        except access.GameError as problem:
            error = str(problem)
    return render_template(
        "join.html", error=error, name=name, joined=len(play.get_players(g.conn)),
        setup=play.get_setup(g.game), name_length=access.MAX_NAME_LENGTH,
    ), 400 if error else 200


# Backing out before the game starts

def _signed_out():
    response = redirect(url_for("game.home"))
    response.delete_cookie(COOKIE)
    g.renew = False
    return response


@bp.post("/leave")
def leave():
    if g.me is not None:
        try:
            play.leave(g.conn, g.me)
        except access.GameError:  # The game has just started.
            return redirect(url_for("game.home"))
    return _signed_out()


@bp.route("/cancel-game", methods=["GET", "POST"])
def cancel_game():
    if g.me is None or g.game["status"] != "lobby" or g.game["starter"] != g.me["id"]:
        return redirect(url_for("game.home"))
    if request.method == "GET":
        return render_template("cancel_game.html", others=len(play.get_players(g.conn)) - 1)
    try:
        play.cancel(g.conn, g.me)
    except access.GameError:  # The last player has just joined.
        return redirect(url_for("game.home"))
    return _signed_out()


# Signing in

@bp.post("/sign-in")
def sign_in():
    name = request.form.get("name", "")
    device = access.sign_in(g.conn, name, request.form.get("pin"))
    if device is None:
        return homepage(400, name, sign_in_error=access.SIGN_IN_ERROR)
    return _signed_in(device)


@bp.post("/forget-name")
def forget_name():
    response = redirect(url_for("game.home"))
    response.delete_cookie(NAME_COOKIE)
    return response


@bp.post("/sign-out")
def sign_out():
    access.forget_device(g.conn, request.cookies.get(COOKIE))
    return _signed_out()


@bp.route("/setup/<setup>", methods=["GET", "POST"])
def setup(setup):
    player = access.player_for_setup(g.conn, setup)
    if player is None:
        return message("Link already used", "Ask the host for a new one if you need it."), 404
    error = None
    if request.method == "POST":
        try:
            return _signed_in(access.use_setup_link(
                g.conn, setup, request.form.get("pin"), request.form.get("name")))
        except access.GameError as problem:
            error = str(problem)
    return render_template("setup.html", player=player, error=error,
                           name_length=access.MAX_NAME_LENGTH), 400 if error else 200


@bp.get("/<any('sign-in', 'sign-out', 'forget-name', join, leave):_page>")
def reopened_form(_page):
    """A form's address reopened from history or a restored tab."""
    return redirect(url_for("game.home"))
