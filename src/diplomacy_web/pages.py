"""Playing: the current position, orders, draws and past turns.

The same pages serve the real game at / and a person's practice game at /practice/.
"""

import json

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

from . import access, board, engine, entry, history, play, report, setups, solo, solo_entry

PRACTICE = "practice"

bp = Blueprint("game", __name__)


@bp.before_request
def load_game():
    if request.blueprint != PRACTICE:
        return entry.open_game()
    if not solo_entry.open_game():
        return redirect(url_for("solo.sign_in"))
    solo.catch_up(g.conn)
    g.game = play.get_game(g.conn)


@bp.after_request
def renew_cookie(response):
    if request.blueprint == PRACTICE:
        return solo_entry.renew_cookie(response)
    return entry.renew_cookie(response)


def _require_player():
    if g.me is None:
        abort(redirect(url_for("game.home")))
    return g.me


@bp.get("/")
def home():
    if g.me is None:
        return entry.homepage()
    if g.game["status"] == "lobby":
        code = g.game["token"]
        return render_template("lobby.html", code=code,
                               link=url_for("entry.join", invite=code, _external=True),
                               players=play.get_players(g.conn),
                               starter=g.game["starter"] == g.me["id"],
                               setup=play.get_setup(g.game), version=_version())
    if "latest" in request.args:
        play.mark_seen(g.conn, g.me["id"], g.game["turn"])
        return redirect(url_for(".home"))
    if g.me["turns_seen"] < g.game["turn"]:
        return redirect(_results_url(g.me["turns_seen"]))
    return _play_page()


def _results_url(seq):
    """A turn that has just resolved, as its players first see it."""
    return url_for(".turn", seq=seq, new=1)


@bp.get("/<any(orders, draw):_page>")
def reopened_form(_page):
    """A form's address reopened from history or a restored tab."""
    return redirect(url_for(".home"))


def _version():
    """Changes whenever something the page shows about other players does."""
    game, players = play.get_game(g.conn), play.get_players(g.conn)
    ready = ",".join(str(p["id"]) for p in players if p["submitted"])
    names = ",".join(p["name"] for p in players)
    return f"{game['status']}|{game['turn']}|{ready}|{names}"


@bp.get("/status")
def status():
    _require_player()
    return jsonify(version=_version())


def _board_data(colours, orders, results=None):
    """What the browser needs to draw orders. Only pass orders the viewer may see."""
    return {"spots": board.spots(), "colours": colours, "orders": orders,
            "results": results or {}}


def _turn_list(count):
    """Past turns, latest first."""
    phases = [play.get_phase(g.conn, seq) for seq in range(count)]
    return [(seq, engine.phase_label(phase["state"])) for seq, phase in enumerate(phases)][::-1]


def _standings(state, players, waiting=()):
    owners = {power: p["name"] for p in players for power in play.powers(p)}
    acting = engine.powers_to_act(state)
    rows = [
        {"power": power, "name": owners.get(power), "centers": len(state["centers"][power]),
         "units": sum(not u.startswith("*") for u in state["units"][power]),
         "waiting": owners.get(power) in waiting and power in acting}
        for power in engine.POWERS
    ]
    return sorted(rows, key=lambda row: -row["centers"])


def _totals(state, players):
    """[(player, centres)] when it's the total that wins, most first."""
    if not play.get_setup(g.game).joint_target:
        return []
    return sorted(((p["name"], sum(len(state["centers"][power]) for power in play.powers(p)))
                   for p in players), key=lambda row: -row[1])


def _by_shade(powers):
    """A player's countries, starting with the one whose colour they all take.

    Germany's orange is too near Austria's red to be shaded. A country that joins
    late goes last, so the others keep their shades.
    """
    late = play.get_setup(g.game).late
    return sorted(powers, key=lambda power: (power == late, power == "GERMANY"))


def _colours(state, players):
    """{country: style classes}, with each player's countries in shades of one colour."""
    setup = play.get_setup(g.game)
    colours = {power: f"{power.lower()} unplayed" for power in engine.POWERS}
    for player in players:
        mine = _by_shade(play.powers(player))
        colours |= {power: f"{mine[0].lower()} shade-{number}" if number else mine[0].lower()
                    for number, power in enumerate(mine)}
    if setup.late and not play.first_year_over(setup, state):
        colours[setup.late] = f"{setup.late.lower()} unplayed"
    return colours


def _shared(state, players):
    """What the current position and past turns both show."""
    mine = play.powers(next(p for p in players if p["id"] == g.me["id"]))
    return {
        "game_id": f"{g.me['id']}-{g.game['token']}",
        "board": board.view(state), "setup": play.get_setup(g.game),
        "mine": mine, "my_colour": _by_shade(mine)[0].lower(),
        "colours": _colours(state, players),
        "totals": _totals(state, players), "turn_list": _turn_list(g.game["turn"]),
        "phase": engine.phase_label(state), "log": play.get_log(g.conn),
    }


def _ending(state, players):
    """What the ending screen shows, or None while the game goes on."""
    winners = json.loads(g.game["winners"])
    if not winners:
        return None
    setup, colours = play.get_setup(g.game), _colours(state, players)
    past = [play.get_phase(g.conn, seq)["state"] for seq in range(g.game["turn"])]
    chart = history.chart(past, state, setup, {p["id"]: play.powers(p) for p in players})
    people = {p["id"]: p for p in players}
    for line in chart["series"]:
        player = people[line.pop("key")]
        mine = _by_shade(play.powers(player))
        alone = len(mine) == 1
        line |= {"name": player["name"], "countries": setups.names(play.powers(player)),
                 "short": mine[0].title() if alone else player["name"],
                 "colour": colours[mine[0]], "won": bool(set(mine) & set(winners))}
    chart["target"] = setup.joint_target or setups.TARGET
    return {
        "chart": chart,
        "season": history.season(past[-1] if state["name"] == "COMPLETED" else state),
        "standings": sorted(chart["series"], key=lambda line: (
            not line["won"], -line["centres"][-1], -(line["gone"] or 0))),
    }


def _play_page(error=None, chosen=None, submission=None):
    g.game = play.get_game(g.conn)
    state, players = play.get_state(g.game), play.get_players(g.conn)
    me = next(p for p in players if p["id"] == g.me["id"])
    active = g.game["status"] == "active"
    slots = play.order_slots(g.game, players, me) if active else []
    waiting = [p["name"] for p in play.waiting_on(g.game, players)]
    chosen = json.loads(me["orders"]) if chosen is None else chosen
    return render_template(
        "play.html", **_shared(state, players),
        board_data=_board_data(_colours(state, players), {
            power: [chosen[s["key"]] for s in slots if s["power"] == power and s["key"] in chosen]
            for power in play.powers(me)}),
        me=me, state=state, active=active, turn=g.game["turn"], slots=slots,
        error=error, submission=submission,
        chosen=chosen, waiting=waiting, deciding=len(play.deciding(g.game, players)),
        standings=_standings(state, players, waiting),
        panel=request.args.get("panel"),
        alive=me in play.surviving(state, players),
        winners=play.victors(json.loads(g.game["winners"]), players),
        ending=_ending(state, players),
        version=_version(),
    ), 400 if error else 200


@bp.post("/orders")
def orders():
    _require_player()
    chosen = {key[6:]: value for key, value in request.form.items() if key.startswith("order-")}
    accepted = request.form.getlist("accepted")
    if request.blueprint == PRACTICE:
        accepted.append(play.CONFIRM_LAST)  # The bots always submit first.
    try:
        submission = play.save_orders(
            g.conn, g.me["id"], request.form.get("turn", type=int), chosen,
            submit=request.form.get("action") == "submit",
            accepted=accepted,
        )
    except access.GameError as error:
        stale = request.form.get("turn", type=int) != play.get_game(g.conn)["turn"]
        return _play_page(str(error), chosen=None if stale else chosen)
    if submission.confirm:
        return _play_page(submission=submission)
    if submission.resolved:
        return redirect(_results_url(request.form.get("turn", type=int)))
    return redirect(url_for(".home"))


@bp.post("/draw")
def draw():
    _require_player()
    try:
        play.vote_draw(g.conn, g.me["id"], request.form.get("turn", type=int),
                       request.form.get("vote") == "yes")
    except access.GameError as error:
        return _play_page(str(error))
    return redirect(url_for(".home", panel="game"))


@bp.get("/turns/<int:seq>")
def turn(seq):
    _require_player()
    phase = play.get_phase(g.conn, seq)
    if phase is None:
        abort(404)
    play.mark_seen(g.conn, g.me["id"], seq + 1)
    players = play.get_players(g.conn)
    names = {power: p["name"] for p in players for power in play.powers(p)}
    lines = report.lines(phase["state"], phase["orders"], phase["results"], names)
    rows = [{"power": power, "name": names[power], "orders": orders}
            for power, orders in lines.items()]
    return render_template(
        "turn.html", seq=seq, new="new" in request.args, rows=rows, turn=g.game["turn"], me=g.me,
        **_shared(phase["state"], players),
        board_data=_board_data(
            _colours(phase["state"], players), phase["orders"], phase["results"]),
        standings=_standings(phase["state"], players),
    )
