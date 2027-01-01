"""Carries the map on past its edges, for windows wider than it is.

The provinces cut off at the left and right are drawn further out, divided by
borders that carry on from where the map's own stop. At the top and bottom they
only reach past the frame, to hide where they end.
"""

import re

WIDTH = 2000  # How far to go on each side.
LEFT, RIGHT = 9, 1826  # Points beyond these are on an edge.
NORTHMOST, SOUTHMOST = 6, 1356  # So are these, which move to the two below.
TOP, BOTTOM = -10, 1370
_FAR_LEFT, _FAR_RIGHT = -WIDTH, 1835 + WIDTH
# Provinces with an end that turns aside near the edge, and where to cut it off.
_CUTS = {"STP": 1812}

# Bezier curves heading outwards: a start, then two controls and an end for each.
# Each pair follows the two sides of a border, as the map leaves a gap between them.
_NAO_MAO = [(7, 689), (-60, 707), (-140, 727), (-300, 731),
            (-700, 741), (-1200, 696), (_FAR_LEFT, 716)]
_MAO_NAO = [(8, 693.5), (-60, 711.5), (-140, 731.5), (-300, 735.5),
            (-700, 745.5), (-1200, 700.5), (_FAR_LEFT, 720.5)]
_STP_MOS = [(1828, 144), (1872, 103), (1930, 52), (2002, TOP)]
_MOS_STP = [(1828, 148), (1872, 107), (1932, 54), (2006.5, TOP)]
# These two aren't neighbours: the Caspian parts them, up to the edge. The blur
# starts early enough on that side (see board.js) to hide that they meet past it.
_MOS_SYR = [(1831, 1059), (1880, 1046), (1990, 1084), (2150, 1080),
            (2500, 1071), (2900, 1030), (_FAR_RIGHT, 1060)]
_SYR_MOS = [(1831, 1063.5), (1880, 1050.5), (1990, 1088.5), (2150, 1084.5),
            (2500, 1075.5), (2900, 1034.5), (_FAR_RIGHT, 1064.5)]

# What replaces each province's stretch of edge, in the direction it is drawn.
_ROUTES = {
    "NAO": [[(_FAR_LEFT, TOP)], _NAO_MAO[::-1]],
    "MAO": [_MAO_NAO, [(_FAR_LEFT, BOTTOM)]],
    "STP": [_STP_MOS],
    "MOS": [_MOS_SYR, [(_FAR_RIGHT, TOP)], _MOS_STP[::-1]],
    "SYR": [[(_FAR_RIGHT, BOTTOM)], _SYR_MOS[::-1]],
}


def _segments(outline):
    """The curves of a one-piece outline, as [(control, control, end)], and its start."""
    numbers = [float(n) for n in re.findall(r"-?\d*\.?\d+", outline)]
    points = list(zip(numbers[::2], numbers[1::2]))
    return points[0], [points[i:i + 3] for i in range(1, len(points), 3)]


def _write(points, offset):
    return " ".join(f"{x + offset[0]:g} {y + offset[1]:g}" for x, y in points)


def _stretch(outline, offset):
    """Move whatever stops at the top or bottom of the map past the frame."""
    def move(match):
        y = float(match[2]) - offset[1]
        y = TOP if y < NORTHMOST else BOTTOM if y > SOUTHMOST else y
        return f"{match[1]} {y + offset[1]:g}"

    return re.sub(r"(-?[\d.]+)[ ,]+(-?[\d.]+)", move, outline)


def extend(loc, outline, offset):
    """The outline carried outwards, where the province meets an edge.

    `offset` is what the outline's coordinates are ahead of the map's.
    """
    outline = _stretch(outline, offset)
    if loc not in _ROUTES:
        return outline

    def on_edge(point):
        x = point[0] - offset[0]
        return x < LEFT or x > _CUTS.get(loc, RIGHT)

    at, curves = _segments(outline)
    drawn, extended = [f"M{_write([at], (0, 0))}"], False
    for curve in curves:
        if on_edge(at) and on_edge(curve[-1]):
            if not extended:
                for start, *rest in _ROUTES[loc]:
                    drawn.append(f"L{_write([start], offset)}")
                    if rest:
                        drawn.append(f"C{_write(rest, offset)}")
                extended = True
        else:
            if on_edge(at):
                drawn.append(f"L{_write([at], (0, 0))}")
            drawn.append(f"C{_write(curve, (0, 0))}")
        at = curve[-1]
    return "".join([*drawn, f"L{_write([at], (0, 0))}z"])
