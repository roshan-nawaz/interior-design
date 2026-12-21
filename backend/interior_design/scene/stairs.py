"""Stairs between floors.

A plan shows only part of a stair: the flight going UP from that floor, and
the flight coming up from below (marked DN). So a stair between two floors is
the UP flight on the lower plan, a landing at its end, and the DN flight on
the upper plan, with all risers equal. Each tread line on the plan is one
riser.

A stair rising from the lowest floor is solid down to it (both flights and
the landing), so its sides are closed like walls and nothing hangs over the
room beside it; any other flight is a sloping band STEP_UNDERSIDE_M thick
under its steps, so there is room under it. The slab of the upper floor is cut open above the stair only where
someone climbing would have less than HEADROOM_M of room.

Railings (a glass panel with a handrail on top, RAILING_M high) go where a
flight or the landing has no wall beside it, and around the opening in the
upper floor except where the stair arrives. Walls are those of the lower
floor (the stair stands in its storey) and, for the upper opening, of the
upper floor.
"""

import math

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from interior_design.schema import house as h

from .geometry import Faces, Piece, Point, Rect, along_band, band, dot, prism, rect_of, solid, unit
from .placing import Placed

STEP_UNDERSIDE_M = 0.15  # thickness of a flight under its steps, and of a landing
HEADROOM_M = 2.1
RAILING_M = 0.9  # handrail height above the pitch line of a flight, or above a floor or landing
GLASS_M = 0.012  # railing glass thickness
RAIL_W_M = 0.05  # handrail width
RAIL_H_M = 0.04  # handrail depth
WALL_SIDE_M = 0.12  # a stair side this close to a wall needs no railing
MIN_RAILING_M = 0.3  # shorter open stretches get none


class StairBuilt:
    def __init__(self, pieces: list[Piece], holes: list[Rect], surfaces: list[tuple[list[Point], float]]):
        # surfaces: every tread and the landing (outline, top height): walls under them are cut down
        self.pieces, self.holes, self.surfaces = pieces, holes, surfaces


def stair_between(lower: Placed, upper: Placed, warnings: list[str], on_ground: bool) -> StairBuilt | None:
    """The stair from `lower` up to `upper`. `holes` are where `upper`'s slab
    must be open. `on_ground`: `lower` is the lowest floor."""
    up = _labelled_flight(lower, "up")
    if up is None:
        return None
    stair, up_flight, up_foot = up
    down = _labelled_flight(upper, "down")

    lines = up_flight.risers + (down[1].risers if down else 0)
    riser = (upper.z - lower.z) / lines
    holes: list[Rect] = []

    a_foot = lower.at(up_foot)
    a_head = lower.at(up_flight.end if up_foot == up_flight.start else up_flight.start)
    faces = Faces()
    surfaces: list[tuple[list[Point], float]] = []
    runs = []  # (foot, head, width, base, riser, going) of each flight, for railings
    _steps(faces, a_foot, a_head, up_flight, lower.z, riser, solid_from=lower.z if on_ground else None,
           surfaces=surfaces)
    runs.append((a_foot, a_head, up_flight.width_m, lower.z, riser, up_flight.going_m))
    # open the slab above only from the tread where headroom runs short
    limit = upper.z - upper.floor.slab_m - HEADROOM_M
    first = next((k for k in range(up_flight.risers) if lower.z + (k + 1) * riser > limit), up_flight.risers)
    ux, uy = unit(a_foot, a_head)
    t0 = first * up_flight.going_m
    if t0 < up_flight.length_m:
        start = (a_foot[0] + ux * t0, a_foot[1] + uy * t0)
        holes.append(rect_of(band(start, a_head, up_flight.width_m)))
    landing_z = lower.z + up_flight.risers * riser

    if down:
        _, down_flight, down_head = down
        b_head = upper.at(down_head)
        b_foot = upper.at(down_flight.end if down_head == down_flight.start else down_flight.start)
        # landing: past the end of the lower flight, wide enough to reach the upper one
        depth = up_flight.width_m
        side = [dot((q[0] - a_head[0], q[1] - a_head[1]), (-uy, ux))
                for q in [upper.at(c) for c in down_flight.outline] + [lower.at(c) for c in up_flight.outline]]
        corners = [
            (a_head[0] - uy * min(side), a_head[1] + ux * min(side)),
            (a_head[0] - uy * max(side), a_head[1] + ux * max(side)),
            (a_head[0] - uy * max(side) + ux * depth, a_head[1] + ux * max(side) + uy * depth),
            (a_head[0] - uy * min(side) + ux * depth, a_head[1] + ux * min(side) + uy * depth),
        ]
        faces.add(prism(corners, lower.z if on_ground else landing_z - STEP_UNDERSIDE_M, landing_z))
        surfaces.append((corners, landing_z))
        landing = corners
        holes.append(rect_of(corners))
        _steps(faces, b_foot, b_head, down_flight, landing_z, riser, solid_from=lower.z if on_ground else None,
               surfaces=surfaces)
        runs.append((b_foot, b_head, down_flight.width_m, landing_z, riser, down_flight.going_m))
        holes.append(rect_of([upper.at(q) for q in down_flight.outline]))
        arrival = (b_head, unit(b_foot, b_head), down_flight.width_m)
    else:
        landing = None
        arrival = (a_head, unit(a_foot, a_head), up_flight.width_m)
        warnings.append(
            f"Stair {stair.id}: no flight marked DN on floor {upper.floor.id}; "
            f"built as one straight flight with {lines} risers of {riser * 1000:.0f} mm."
        )
    pieces = [Piece(lower.level, "stair", stair.id, "house:stair", True, faces)]
    # flights on the upper plan other than the one arriving there go on up: no railing across them
    onward = [Polygon([upper.at(q) for q in f.outline]).buffer(0.05)
              for st in upper.floor.stairs for f in st.flights
              if len(f.outline) >= 3 and not (down and f is down[1])]
    pieces += _railings(lower, upper, stair.id, runs, landing, landing_z, holes, arrival, onward, surfaces)
    return StairBuilt(pieces, holes, surfaces)


def _labelled_flight(p: Placed, kind: str) -> tuple[h.Stair, h.Flight, Point] | None:
    """The flight on this floor whose end is nearest the UP (or DN) label, with that end."""
    best = None
    for stair in p.floor.stairs:
        at = stair.up_at if kind == "up" else stair.down_at
        if at is None:
            continue
        for flight in stair.flights:
            for end in (flight.start, flight.end):
                d = math.dist(end, at)
                if best is None or d < best[0]:
                    best = (d, stair, flight, end)
    return (best[1], best[2], best[3]) if best else None


def _steps(faces: Faces, foot: Point, head: Point, flight: h.Flight, base: float, riser: float,
           solid_from: float | None, surfaces: list) -> None:
    """One flight rising from `foot` to `head`: the tread after line k is (k + 1) risers above `base`."""
    ux, uy = unit(foot, head)
    half = flight.width_m / 2
    for k in range(flight.risers - 1):  # the last tread is the landing or the floor above
        t0, t1 = k * flight.going_m, (k + 1) * flight.going_m
        corners = [
            (foot[0] + ux * t0 + uy * half, foot[1] + uy * t0 - ux * half),
            (foot[0] + ux * t1 + uy * half, foot[1] + uy * t1 - ux * half),
            (foot[0] + ux * t1 - uy * half, foot[1] + uy * t1 + ux * half),
            (foot[0] + ux * t0 - uy * half, foot[1] + uy * t0 + ux * half),
        ]
        top = base + (k + 1) * riser
        bottom = solid_from if solid_from is not None else top - riser - STEP_UNDERSIDE_M
        faces.add(prism(corners, bottom, top))
        surfaces.append((corners, top))


# --------------------------------------------------------------------------- railings


def _solids(p: Placed, under: Polygon | None = None) -> Polygon:
    """Walls and columns of a floor, in plan. Walls the stair passes over (`under`: the
    stair's treads and landing) are left out: they stop under the steps and guard nothing."""
    shapes = [Polygon(band(p.at(w.start), p.at(w.end), w.thickness_m)) for w in p.floor.walls]
    if under is not None and not under.is_empty:
        shapes = [g for g in shapes if g.intersection(under).area < 1e-3]
    shapes += [Polygon([p.at(q) for q in c.outline]) for c in p.floor.columns if c.outline and len(c.outline) >= 3]
    return unary_union([g.buffer(0) for g in shapes]) if shapes else Polygon()


def _open_stretches(a: Point, b: Point, near: Polygon) -> list[tuple[float, float]]:
    """Stretches (from, to) along a-b with no wall within WALL_SIDE_M."""
    length = math.dist(a, b)
    free = LineString([a, b]).difference(near) if not near.is_empty else LineString([a, b])
    out = []
    ux, uy = unit(a, b)
    for g in getattr(free, "geoms", [free]):
        if g.is_empty or g.length < MIN_RAILING_M:
            continue
        ts = sorted(dot((x - a[0], y - a[1]), (ux, uy)) for x, y in g.coords)
        out.append((max(ts[0], 0.0), min(ts[-1], length)))
    return out


def _sheet(faces: Faces, a: Point, b: Point, t0: float, t1: float, offset: float, thickness: float,
           z0: float, z1: float, height: float) -> None:
    """A vertical sheet from t0 to t1 along a-b whose bottom rises from z0 (at a) to z1 (at b)."""
    length = math.dist(a, b) or 1.0
    outline = along_band(a, b, t0, t1, offset, thickness)
    ux, uy = unit(a, b)
    z = lambda q: z0 + (z1 - z0) * dot((q[0] - a[0], q[1] - a[1]), (ux, uy)) / length  # noqa: E731
    faces.add(solid([(x, y, z((x, y))) for x, y in outline], [(x, y, z((x, y)) + height) for x, y in outline]))


def _railing(glass: Faces, rail: Faces, a: Point, b: Point, t0: float, t1: float, offset: float,
             z0: float, z1: float, from_below: float) -> None:
    """Glass from `from_below` under the line z0-z1 up to RAILING_M above it, with a handrail on top."""
    _sheet(glass, a, b, t0, t1, offset, GLASS_M, z0 - from_below, z1 - from_below, RAILING_M - RAIL_H_M + from_below)
    _sheet(rail, a, b, t0, t1, offset, RAIL_W_M, z0 + RAILING_M - RAIL_H_M, z1 + RAILING_M - RAIL_H_M, RAIL_H_M)


def _railings(lower: Placed, upper: Placed, stair_id: str, runs, landing, landing_z: float,
              holes: list[Rect], arrival, onward: list[Polygon], surfaces) -> list[Piece]:
    under = unary_union([Polygon(o).buffer(-0.005) for o, _ in surfaces]) if surfaces else None
    below, above = _solids(lower, under).buffer(WALL_SIDE_M), _solids(upper).buffer(WALL_SIDE_M)
    glass, rail = Faces(), Faces()
    flights = []
    for foot, head, width, base, riser, going in runs:
        ux, uy = unit(foot, head)
        length = math.dist(foot, head)
        flights.append(Polygon(band(foot, head, width)))
        # the pitch line runs through the nosings: one riser above the base at the foot
        z0, z1 = base + riser, base + riser + length * riser / max(going, 1e-6)
        for side in (-1, 1):
            off = side * (width / 2 + GLASS_M / 2)
            a = (foot[0] - uy * off, foot[1] + ux * off)
            b = (head[0] - uy * off, head[1] + ux * off)
            for t0, t1 in _open_stretches(a, b, below):
                _railing(glass, rail, foot, head, t0, t1, off, z0, z1, 0.2)
    if landing:
        ring = list(landing) + [landing[0]]
        taken = unary_union(flights).buffer(0.02) if flights else Polygon()
        for p, q in zip(ring, ring[1:]):
            for t0, t1 in _open_stretches(p, q, unary_union([below, taken])):
                inward = _inward(p, q, landing)
                _railing(glass, rail, p, q, t0, t1, inward * GLASS_M / 2, landing_z, landing_z, 0.0)
    # around the opening in the upper floor, except where the stair arrives
    head, (ux, uy), width = arrival
    keep_open = Polygon(band((head[0] - ux * 0.3, head[1] - uy * 0.3), (head[0] + ux * 0.3, head[1] + uy * 0.3),
                             width + 0.1))
    opening = unary_union([Polygon([(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]) for r in holes])
    for poly in getattr(opening, "geoms", [opening]):
        ring = list(poly.exterior.coords)
        for p, q in zip(ring, ring[1:]):
            if math.dist(p, q) < MIN_RAILING_M:
                continue
            for t0, t1 in _open_stretches(p, q, unary_union([above, keep_open, *onward])):
                inward = _inward(p, q, list(poly.exterior.coords)[:-1])
                _railing(glass, rail, p, q, t0, t1, -inward * GLASS_M / 2, upper.z, upper.z, 0.0)
    out = []
    if glass.vertices:
        out.append(Piece(lower.level, "railing", stair_id, "house:glass", True, glass))
        out.append(Piece(lower.level, "handrail", stair_id, "house:metal", True, rail))
    return out


def _inward(p: Point, q: Point, outline: list[Point]) -> int:
    """+1 if the outline lies to the left of p-q, else -1."""
    ux, uy = unit(p, q)
    mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
    cx = sum(x for x, _ in outline) / len(outline)
    cy = sum(y for _, y in outline) / len(outline)
    return 1 if dot((cx - mid[0], cy - mid[1]), (-uy, ux)) >= 0 else -1
