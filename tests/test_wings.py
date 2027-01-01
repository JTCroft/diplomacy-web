"""The map carries on past its left and right edges."""

import pytest

from diplomacy_web import board, wings


def _outline(loc):
    shape = next(p for p in board._geometry()["provinces"] if p["loc"] == loc)
    start, curves = wings._segments(shape["outline"].replace("L", "C"))
    return [start, *(point for curve in curves for point in curve)]


@pytest.mark.parametrize("loc", wings._ROUTES)
def test_cut_off_provinces_reach_far_out(loc):
    xs = [x - board.OUTLINE_OFFSET[0] for x, _ in _outline(loc)]
    if loc == "STP":  # Its border with Moscow runs off the top.
        assert 1900 < max(xs) < 2100
    else:
        assert min(xs) == -wings.WIDTH or max(xs) == board.SIZE[0] + wings.WIDTH


@pytest.mark.parametrize("side", [("STP", "MOS"), ("SYR", "MOS"), ("NAO", "MAO")])
def test_both_sides_of_a_border_run_together(side):
    a, b = (getattr(wings, f"_{x}_{y}") for x, y in (side, side[::-1]))
    assert len(a) == len(b)
    assert all(abs(p[0] - q[0]) < 5 and abs(p[1] - q[1]) < 5 for p, q in zip(a, b))


def test_nothing_stops_short_of_the_top_or_bottom():
    for shape in board._geometry()["provinces"]:
        start, curves = wings._segments(shape["outline"].replace("L", "C"))
        for _, y in [start, *(point for curve in curves for point in curve)]:
            y -= board.OUTLINE_OFFSET[1]
            assert y in (wings.TOP, wings.BOTTOM) or wings.NORTHMOST <= y <= wings.SOUTHMOST


def test_inland_provinces_are_untouched():
    assert wings.extend("PAR", "M1 20C1 20 3 40 5 60z", (0, 0)) == "M1 20C1 20 3 40 5 60z"
