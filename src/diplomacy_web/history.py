"""How each player fared over a whole game, for its ending screen."""

from . import board, engine, play

END = "End"


def season(state):
    """'Autumn 1907'."""
    return " ".join(engine.phase_label(state).split()[:2])


def _counts(state, powers):
    owners = board.land_owners(state).values()
    return {
        "centres": sum(len(state["centers"][p]) for p in powers),
        "units": sum(not u.startswith("*") for p in powers for u in state["units"][p]),
        "territory": sum(owner in powers for owner in owners),
    }


def chart(states, final, setup, seats):
    """{when: [label], series: [{key, gone, out, centres, units, territory}]}.

    `states` are the positions each past turn started from, and `seats` is
    {key: countries}. There is a point for the start of every spring and autumn, and
    one for the end. Someone who lost everything has `gone` by that point, and was `out`
    in the season before it.
    """
    points = [(season(s), s) for s in states if s["name"][-1] == "M"] + [(END, final)]
    series = []
    for key, powers in seats.items():
        counts = [
            _counts(state, [p for p in powers if p != setup.late
                            or state is final or play.first_year_over(setup, state)])
            for _, state in points]
        gone = next((i for i, c in enumerate(counts) if not c["centres"] and not c["units"]), None)
        series.append({"key": key, "gone": gone,
                       "out": points[gone - 1][0] if gone else None}
                      | {name: [c[name] for c in counts] for name in counts[0]})
    return {"when": [label for label, _ in points], "series": series}
