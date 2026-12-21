"""Walls, columns and glass partitions, as solid pieces.

A wall is a box along its centre line, floor to ceiling. Door and window
gaps are already gaps between wall pieces in house.json, so nothing is cut
here; the pieces above and below each opening are made in openings.py.

Where a stair flight or landing passes over a wall (a plan draws the wall
under it), the wall stops just under the walking surface there, so the stair
can be climbed: the wall is built in pieces along its length, each with its
own top. Its length and thickness stay as drawn.
"""

import math

from shapely.geometry import Polygon

from .geometry import Faces, Piece, Point, along_band, band, dot, prism, unit
from .placing import Placed

GLASS_PARTITION_HEIGHT_M = 2.1
MIN_GLASS_THICKNESS_M = 0.02
ROUND_SIDES = 24
UNDER_STAIR_GAP_M = 0.02  # a wall under a stair stops this far below the tread top
STAIR_RISE_ABOVE_M = 0.3  # a stair surface this little above the floor stands on the wall: no cut
STAIR_BEARS_SHARE = 0.5  # the surface must cover this share of the wall's thickness to cut it


def wall_slot(level: int) -> str:
    return f"level:{level}:wall"


Surface = tuple[list[Point], float]  # a stair tread or landing: outline and top height


def wall_tops(p: Placed, w, surfaces: list[Surface]) -> list[tuple[float, float, float]]:
    """(from, to, top) along the wall's centre line: full height except under a stair."""
    a, b = p.at(w.start), p.at(w.end)
    length = math.dist(a, b)
    bottom, top = p.z, p.z + w.height_m
    if length == 0 or not surfaces:
        return [(0.0, length, top)]
    ux, uy = unit(a, b)
    footprint = Polygon(band(a, b, w.thickness_m))
    cuts = []
    for outline, z in surfaces:
        if not bottom + STAIR_RISE_ABOVE_M < z < top - 0.05:
            continue
        inter = footprint.intersection(Polygon(outline))
        if inter.is_empty or inter.area < 1e-4:
            continue
        pts = list(inter.exterior.coords) if inter.geom_type == "Polygon" else [c for g in inter.geoms for c in g.exterior.coords]
        along = [dot((x - a[0], y - a[1]), (ux, uy)) for x, y in pts]
        across = [dot((x - a[0], y - a[1]), (-uy, ux)) for x, y in pts]
        if max(across) - min(across) < STAIR_BEARS_SHARE * w.thickness_m:
            continue  # the stair only bears on the wall's face
        cuts.append((max(min(along), 0.0), min(max(along), length), z - UNDER_STAIR_GAP_M))
    if not cuts:
        return [(0.0, length, top)]
    marks = sorted({0.0, length, *[c[0] for c in cuts], *[c[1] for c in cuts]})
    out: list[list[float]] = []
    for t0, t1 in zip(marks, marks[1:]):
        if t1 - t0 < 1e-3:
            continue
        mid = (t0 + t1) / 2
        z = min([top] + [c[2] for c in cuts if c[0] - 1e-6 <= mid <= c[1] + 1e-6])
        if out and abs(out[-1][2] - z) < 1e-4:
            out[-1][1] = t1
        else:
            out.append([t0, t1, z])
    return [tuple(piece) for piece in out]


def walls(p: Placed, surfaces: list[Surface] = ()) -> list[Piece]:
    out = []
    for w in p.floor.walls:
        a, b = p.at(w.start), p.at(w.end)
        tops = wall_tops(p, w, list(surfaces))
        if len(tops) == 1 and tops[0][2] == p.z + w.height_m:
            faces = prism(band(a, b, w.thickness_m), p.z, p.z + w.height_m)
        else:
            faces = Faces()
            for t0, t1, z in tops:
                faces.add(prism(along_band(a, b, t0, t1, 0.0, w.thickness_m), p.z, z))
        out.append(Piece(p.level, "wall", w.id, wall_slot(p.level), True, faces))
    return out


def columns(p: Placed) -> list[Piece]:
    out = []
    for c in p.floor.columns:
        if c.outline:
            outline = [p.at(q) for q in c.outline]
        else:
            cx, cy = p.at(c.centre)
            r = c.width_m / 2
            outline = [(cx + r * math.cos(2 * math.pi * i / ROUND_SIDES), cy + r * math.sin(2 * math.pi * i / ROUND_SIDES))
                       for i in range(ROUND_SIDES)]
        out.append(Piece(p.level, "column", c.id, wall_slot(p.level), True, prism(outline, p.z, p.z + c.height_m)))
    return out


def glass_partitions(p: Placed) -> list[Piece]:
    return [
        Piece(p.level, "glass", g.id, "house:glass", True,
              prism(band(p.at(g.start), p.at(g.end), max(g.thickness_m, MIN_GLASS_THICKNESS_M)),
                    p.z, p.z + min(GLASS_PARTITION_HEIGHT_M, p.floor.height_m)))
        for g in p.floor.glass
    ]
