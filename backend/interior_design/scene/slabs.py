"""Floor slabs and the roof.

Each floor gets one slab under it: its walkable top (the floor) and its body
(underside, which is the ceiling of the floor below, and edges). The slab is
the rectangle around the floor's walls and rooms and the walls of the floor
below, so it also roofs the parts of the floor below that this floor does
not cover (a terrace). It is cut open above the stair from the floor below
(see stairs.py). The top floor also gets a roof slab.

Until rooms have exact outlines (geometry clean-up) the slab is one piece per
floor, not one per room.
"""

from .geometry import Faces, Piece, Rect, cut, prism
from .placing import Placed


def floor_slot(level: int) -> str:
    return f"level:{level}:floor"


def ceiling_slot(level: int) -> str:
    return f"level:{level}:ceiling"


def wall_rect(p: Placed) -> Rect | None:
    """The rectangle around a floor's walls. Columns are left out: free-standing
    ones (gate posts in the compound) would stretch the slab over the garden."""
    pts = [p.at(q) for w in p.floor.walls for q in (w.start, w.end)]
    if not pts:
        return None
    pad = max((w.thickness_m for w in p.floor.walls), default=0.0) / 2
    return (min(q[0] for q in pts) - pad, min(q[1] for q in pts) - pad,
            max(q[0] for q in pts) + pad, max(q[1] for q in pts) + pad)


def slab_rect(p: Placed, below: Placed | None) -> Rect:
    rects = [r for r in (wall_rect(p), wall_rect(below) if below else None) if r]
    for room in p.floor.rooms:
        if room.box:
            (x0, y0), (x1, y1) = p.at(room.box[:2]), p.at(room.box[2:])
            rects.append((x0, y0, x1, y1))
    if not rects:
        (x0, y0), (x1, y1) = p.at(p.floor.box[:2]), p.at(p.floor.box[2:])
        rects = [(x0, y0, x1, y1)]
    return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))


def slab(p: Placed, below: Placed | None, holes: list[Rect]) -> list[Piece]:
    """The floor (top faces) and the slab body (underside and edges), with holes cut out."""
    top, body = Faces(), Faces()
    z1, z0 = p.z, p.z - p.floor.slab_m
    for x0, y0, x1, y1 in cut(slab_rect(p, below), holes):
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        top.polygon([(x, y, z1) for x, y in corners])
        body.polygon([(x, y, z0) for x, y in reversed(corners)])
        for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
            body.polygon([(ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1)])
    fid = p.floor.id
    return [
        Piece(p.level, "floor", fid, floor_slot(p.level), True, top),
        Piece(p.level, "slab", fid, ceiling_slot(p.level), True, body),
    ]


def roof(p: Placed) -> Piece:
    x0, y0, x1, y1 = wall_rect(p) or slab_rect(p, None)
    faces = prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], p.top, p.top + p.floor.slab_m)
    return Piece(p.level, "roof", p.floor.id, "house:roof", True, faces)
