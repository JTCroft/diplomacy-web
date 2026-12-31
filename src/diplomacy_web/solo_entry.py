"""Starting a practice game, and signing in and out of it."""

from flask import Blueprint, current_app, g, redirect, render_template, request, url_for

from . import access, entry, play, practice, setups, solo

COOKIE = "practice"
SIGN_IN_ERROR = (
    f"That name and PIN don't match a practice game. After {access.FREE_PIN_ATTEMPTS} wrong"
    " PINs a name is locked for an hour or more, even with the right PIN. Games are removed"
    f" after {solo.KEEP_SECONDS // 86400} days without a move.")

bp = Blueprint("solo", __name__, url_prefix="/practice")


def open_game():
    """Set up the request with this device's game; returns whether it has one."""
    found = solo.open_game(current_app.config["DB_PATH"], request.cookies.get(COOKIE))
    if found is None:
        return False
    g.conn, g.me, g.renew = found
    return True


def renew_cookie(response):
    if g.get("renew"):
        entry.set_cookie(response, COOKIE, request.cookies[COOKIE], access.DEVICE_SECONDS)
    return response


def _signed_in(key):
    response = redirect(url_for("practice.home"))
    entry.set_cookie(response, COOKIE, key, access.DEVICE_SECONDS)
    return response


def _page(template, action):
    """Show a name and PIN form, or act on it. Signed-in devices go to their game."""
    if open_game():
        return redirect(url_for("practice.home"))
    error, name = None, request.cookies.get(entry.NAME_COOKIE, "")
    if request.method == "POST":
        name = request.form.get("name", "")
        try:
            return _signed_in(action(name, request.form.get("pin")))
        except access.GameError as problem:
            error = str(problem)
    return render_template(template, error=error, name=name,
                           name_length=access.MAX_NAME_LENGTH, setups=setups.SETUPS,
                           setup_key=entry.chosen_setup()), 400 if error else 200


@bp.route("/start", methods=["GET", "POST"])
def start():
    return _page("practice_start.html",
                 lambda name, pin: solo.start(
                     current_app.config["DB_PATH"], name, pin, entry.chosen_setup()))


def _sign_in(name, pin):
    key = solo.sign_in(current_app.config["DB_PATH"], name, pin)
    if key is None:
        raise access.GameError(SIGN_IN_ERROR)
    return key


@bp.route("/sign-in", methods=["GET", "POST"])
def sign_in():
    return _page("practice_sign_in.html", _sign_in)


@bp.post("/sign-out")
def sign_out():
    if open_game():
        solo.sign_out(g.conn, request.cookies[COOKIE])
        g.renew = False
    response = redirect(url_for("game.home"))
    response.delete_cookie(COOKIE)
    return response


@bp.route("/restart", methods=["GET", "POST"])
def restart():
    """Choose and start another game, keeping the name, PIN and devices."""
    if not open_game():
        return redirect(url_for("solo.sign_in"))
    current = play.get_game(g.conn)["setup"]
    if request.method == "GET":
        return render_template("practice_restart.html", setups=setups.SETUPS, setup_key=current)
    try:
        play.replay(g.conn, g.me["id"], entry.chosen_setup(current),
                    practice.BOT_NAMES, practice.BOT_PIN)
    except access.GameError:
        pass  # Not a number of players the form offers.
    return redirect(url_for("practice.home"))


@bp.get("/<any('sign-out'):_page>")
def reopened_form(_page):
    """A form's address reopened from history or a restored tab."""
    return redirect(url_for("practice.home"))
