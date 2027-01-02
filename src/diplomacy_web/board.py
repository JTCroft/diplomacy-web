"""Geometry of the board, and what a position puts on it.

Province outlines and coordinates come from the engine's map file; colours and
symbols are ours (see _board.html and style.css).
"""

from functools import lru_cache
from xml.dom import minidom

from . import engine, wings

SIZE = (1835, 1360)
OUTLINE_OFFSET = (195, 170)
# Offsets from the file's symbol corners to their centres.
UNIT_CENTRE = 20
CENTER_CENTRE = 10
# How near a label's middle may be to a unit or supply centre, across and down.
UNIT_CLEARANCE = (38, 26)
CENTER_CLEARANCE = (30, 17)
# Where to try moving a covered label, relative to the unit covering it.
LABEL_MOVES = ((0, 28), (0, -28), (42, 0), (-42, 0))
# From a label's middle down to its baseline.
LABEL_BASELINE = 6
# The file's names for some seas differ from the engine's.
_SEA_IDS = {"NAT": "NAO", "NRG": "NWG", "MID": "MAO", "GOL": "LYO", "TYN": "TYS"}
_KINDS = {"water": "sea", "nopower": "land"}


def _elements(document, tag):
    return document.getElementsByTagName(tag)


def _layer(document, name):
    layer = next(g for g in _elements(document, "g") if g.getAttribute("id") == name)
    return [node for node in layer.childNodes if node.nodeType == node.ELEMENT_NODE]


def _point(node, offset):
    return [float(node.getAttribute(axis)) + offset for axis in "xy"]


def _clear_label(label, units, centers):
    """Move a label out from under a unit, avoiding supply centres if possible."""
    if label["transform"]:
        return label

    def near(points, x, y, clearance):
        return next((p for p in points if abs(p[0] - x) < clearance[0]
                     and abs(p[1] - y) < clearance[1]), None)

    x, y = float(label["x"]), float(label["y"]) - LABEL_BASELINE
    cover = near(units, x, y, UNIT_CLEARANCE)
    if cover is None:
        return label
    spots = [(cover[0] + dx, cover[1] + dy) for dx, dy in LABEL_MOVES]
    x, y = next((spot for spot in spots if not near(centers, *spot, CENTER_CLEARANCE)
                 and not near(units, *spot, UNIT_CLEARANCE)), spots[0])
    return label | {"x": x, "y": y + LABEL_BASELINE}


@lru_cache(maxsize=1)
def _geometry():
    document = minidom.parse(str(engine.MAP_FILE))
    provinces = []
    for path in _layer(document, "MapLayer"):
        if path.tagName != "path":
            continue
        loc = path.getAttribute("id").lstrip("_").upper()
        loc = _SEA_IDS.get(loc, loc)
        known = loc in engine.PLACES
        provinces.append({
            "loc": loc if known else "", "name": engine.place(loc) if known else "",
            "kind": _KINDS.get(path.getAttribute("class"), "closed"),
            "outline": wings.extend(loc, path.getAttribute("d"), OUTLINE_OFFSET),
        })
    spots = {}
    for node in _elements(document, "jdipNS:PROVINCE"):
        loc = node.getAttribute("name").upper().replace("-", "/")
        spots[loc] = {
            "unit": _point(_elements(node, "jdipNS:UNIT")[0], UNIT_CENTRE),
            "dislodged": _point(_elements(node, "jdipNS:DISLODGED_UNIT")[0], UNIT_CENTRE),
        }
    centers = {
        node.getAttribute("id")[3:].upper(): _point(node, CENTER_CENTRE)
        for node in _layer(document, "SupplyCenterLayer")
    }
    labels = [
        {"text": node.firstChild.data.strip(), "x": node.getAttribute("x"),
         "y": node.getAttribute("y"), "transform": node.getAttribute("transform")}
        for node in _layer(document, "BriefLabelLayer")
    ]
    return {"provinces": provinces, "spots": spots, "centers": centers, "labels": labels}


def spots():
    """Where to draw a unit in each location."""
    return _geometry()["spots"]


def _owners(state):
    geometry, owners = _geometry(), {}
    for power in engine.POWERS:
        for loc in state["influence"][power]:
            if loc not in geometry["centers"]:
                owners[loc] = power
        for loc in state["centers"][power]:
            owners[loc] = power
    return owners


def land_owners(state):
    """{province: country} for the land coloured in on the map."""
    owners = _owners(state)
    return {p["loc"]: owners[p["loc"]] for p in _geometry()["provinces"]
            if p["kind"] == "land" and p["loc"] in owners}


def view(state):
    """Everything the board template needs to draw a position."""
    geometry, owners, units = _geometry(), _owners(state), []
    for power in engine.POWERS:
        for unit in state["units"][power]:
            dislodged = unit.startswith("*")
            unit = unit.lstrip("*")
            kind, loc = unit.split()
            x, y = geometry["spots"][loc]["dislodged" if dislodged else "unit"]
            units.append({"unit": unit, "kind": kind, "loc": loc[:3], "power": power,
                          "label": engine.unit_label(unit), "dislodged": dislodged,
                          "x": x, "y": y})
    # Dislodged units go on top of whatever displaced them.
    units.sort(key=lambda unit: unit["dislodged"])

    tokens = [(unit["x"], unit["y"]) for unit in units]
    centers = list(geometry["centers"].values())
    return {
        "size": SIZE, "wing": wings.WIDTH, "units": units,
        "shift": f"translate({-OUTLINE_OFFSET[0]} {-OUTLINE_OFFSET[1]})",
        "labels": [_clear_label(label, tokens, centers) for label in geometry["labels"]],
        "provinces": [p | {"owner": owners.get(p["loc"]) if p["kind"] == "land" else None}
                      for p in geometry["provinces"]],
        "centers": [{"x": x, "y": y, "owner": owners.get(loc)}
                    for loc, (x, y) in geometry["centers"].items()],
    }
