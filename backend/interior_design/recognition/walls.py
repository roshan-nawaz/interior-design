"""Find walls in a set of line segments: two parallel lines = the two faces of one wall.

Plain code, no AI. Works on segments already in metres; picking which
layers hold walls is done by the caller (see floor.py).

How it works:
1. Group segments by direction (parallel within ANGLE_TOL).
2. In each direction, two lines MIN_THICKNESS_M to MAX_THICKNESS_M apart that
   run alongside each other are a candidate wall. Thinnest pairs are matched
   first, and each stretch of a line is used only once, so a face is never
   paired with a line further away when its real partner is close.
3. Pieces on the same centre line with the same thickness that touch are
   joined into one wall. Gaps (doors, windows) are left open: openings are
   recognised in a later step, and corners are joined in geometry clean-up.
4. Short pieces (a pier between two doors, a return at a door jamb, the
   square where two walls meet) give no face pair long enough for step 2.
   `drawn_pieces` finds them afterwards: the wall-layer lines, together with
   the outlines of the walls and columns found, close small areas; an area
   no wall covers, at most a wall thick, whose open sides are drawn on the
   wall layer, is cut into rectangles and each becomes a wall.

A wall is its centre line (start, end) and thickness, in metres, in the
drawing's own coordinate frame.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import polygonize, snap, split, unary_union

Segment = tuple[float, float, float, float]  # x1, y1, x2, y2 in metres

MIN_THICKNESS_M = 0.05
MAX_THICKNESS_M = 0.45
MIN_SEGMENT_M = 0.05  # shorter lines are hatch ticks or symbol bits, not wall faces
MIN_OVERLAP_M = 0.10  # faces must run alongside each other at least this far
ANGLE_TOL_RAD = math.radians(0.5)  # lines this close in direction count as parallel
SAME_LINE_M = 0.005  # centre lines (and thicknesses) this close count as the same
JOIN_GAP_M = 0.01  # pieces closer than this along one centre line are one wall
# a piece this many times thicker than the usual wall, and no longer than
# PILASTER_MAX_LENGTHS times its thickness, is a pilaster or pier on a wall
PILASTER_THICKER = 1.5
PILASTER_MAX_LENGTHS = 2.0
# step 4: an uncovered area must have at least this area
# and both sides at least MIN_THICKNESS_M; outlines wider than MAX_THICKNESS_M across are rooms or symbols
MIN_OUTLINE_AREA_M2 = 0.004
DRAWN_SHARE = 0.8  # this share of a found area's open sides must be wall-layer line
LINE_REACH_M = 4.0  # a found piece this close along a wall's centre line continues that wall
LINE_MIN_M = 0.5  # ... if that wall is at least this long (not a nib itself)
RECOVERED_CONFIDENCE = 0.7
SNAP_M = 0.002  # line ends this close are the same point when outlining short pieces
SLIT_M = 0.006  # a found piece's side this close to a wall is moved onto it
CONTACT_MIN_M = 0.03  # a found piece touches a wall or column along at least this length of an edge


@dataclass
class Wall:
    id: str
    start: tuple[float, float]  # centre line, metres
    end: tuple[float, float]
    thickness_m: float
    length_m: float
    layer: str
    confidence: float
    source: str = "rule"
    note: str | None = None


@dataclass
class _Line:
    x1: float
    y1: float
    x2: float
    y2: float
    layer: str
    angle: float  # direction in [0, pi)
    length: float


@dataclass
class _Piece:
    t0: float  # extent along the direction
    t1: float
    offset: float  # centre line position across the direction
    thickness: float
    start: tuple[float, float]
    end: tuple[float, float]
    layer: str


def find_walls(segments: list[tuple[Segment, str]], confidence: float = 0.9) -> tuple[list[Wall], float]:
    """Return the walls found in (segment, layer) pairs, and the length (m) of line left unmatched."""
    lines = [ln for ln in (_line(s, layer) for s, layer in segments) if ln.length >= MIN_SEGMENT_M]
    walls: list[Wall] = []
    unmatched = 0.0
    for angle, members in _direction_groups(lines):
        pieces, left = _pair(angle, members)
        unmatched += left
        walls += _join(pieces, confidence)
    if walls:
        by_thickness: dict[float, float] = defaultdict(float)
        for w in walls:
            by_thickness[w.thickness_m] += w.length_m
        usual = max(by_thickness, key=by_thickness.get)  # the thickness most wall length has
        for w in walls:
            if w.thickness_m >= PILASTER_THICKER * usual and w.length_m <= PILASTER_MAX_LENGTHS * w.thickness_m:
                w.note = (
                    f"short thick piece ({round(w.thickness_m * 1000)} mm against the usual "
                    f"{round(usual * 1000)} mm): a pilaster or pier on the wall"
                )
    number_walls(walls)
    return walls, round(unmatched, 3)


def number_walls(walls: list[Wall]) -> None:
    """Ids W1, W2 ... in reading order (bottom to top, left to right)."""
    walls.sort(key=lambda w: (round(w.start[1], 2), round(w.start[0], 2)))
    for i, w in enumerate(walls, start=1):
        w.id = f"W{i}"


# --------------------------------------------------------------------------- closed outlines


def drawn_pieces(segments: list[tuple[Segment, str]], walls: list[Wall], solids: list[list[tuple[float, float]]],
                 confidence: float = 0.9) -> list[Wall]:
    """Short wall pieces that pairing missed (step 4). `segments` are the wall-layer
    lines, `solids` the outlines of other solid items found (columns)."""
    lines = [ln for ln in (_line(seg, layer) for seg, layer in segments) if ln.length >= MIN_SEGMENT_M]
    if not lines:
        return []
    solid_polys = [Polygon(o) for o in solids if len(o) >= 3]
    bands = [_band(w.start, w.end, w.thickness_m) for w in walls] + solid_polys
    edges = [((ln.x1, ln.y1), (ln.x2, ln.y2)) for ln in lines]
    for band in bands:
        c = list(band.exterior.coords)
        edges += list(zip(c, c[1:]))
    taken = unary_union(bands) if bands else Polygon()
    covered = taken.buffer(0.003, join_style=2)
    against = taken.buffer(0.01, join_style=2)
    drawn = unary_union([LineString(e) for e in edges[:len(lines)]]).buffer(0.012)
    rects = []  # (rect, outline): every piece first, so each can see its neighbours
    mesh = unary_union(MultiLineString(edges))
    mesh = unary_union(snap(mesh, mesh, SNAP_M))  # close the hair gaps left by rounding
    for face in polygonize(mesh):
        if face.area < MIN_OUTLINE_AREA_M2 or _narrow_side(face) > MAX_THICKNESS_M + 0.01:
            continue
        left = face.difference(covered)
        for part in getattr(left, "geoms", [left]):
            if part.geom_type != "Polygon" or part.area < MIN_OUTLINE_AREA_M2:
                continue
            free = part.exterior.difference(against)  # sides not against a wall or column
            if free.length < MIN_THICKNESS_M or free.intersection(drawn).length < DRAWN_SHARE * free.length:
                continue  # an enclosed void (a duct), or a gap the drawing leaves open
            for piece in _split_at_faces(part, walls, solid_polys):
                rects += [(rect, _outline(rect)) for rect in _rectangles(piece)]
    # slivers (a few millimetres, from cutting round a wall end) are no wall and would sit in the slits
    rects = [(r, o) for r, o in rects if min(r[2] - r[0], r[3] - r[1]) >= MIN_THICKNESS_M]
    rects = _close_slits(rects, taken)
    out: list[Wall] = []
    for i, (rect, _) in enumerate(rects):
        others = solid_polys + [o for j, (_, o) in enumerate(rects) if j != i]
        wall = _rect_wall(rect, walls, others, lines[0].layer, confidence)
        if wall:
            out.append(wall)
    return out


def _close_slits(rects, taken: Polygon):
    """Areas were cut out a few millimetres clear of the walls around them (`covered`);
    push each side that stands within SLIT_M of a wall, column or other piece onto it,
    so the pieces meet with no slit."""
    out = []
    for i, (rect, outline) in enumerate(rects):
        near = [g for g in list(getattr(taken, "geoms", [taken])) + [o for j, (_, o) in enumerate(rects) if j != i]
                if g.distance(outline) <= SLIT_M]
        x0, y0, x1, y1, angle = rect
        c, s_ = math.cos(angle), math.sin(angle)
        world = lambda x, y: (x * c - y * s_, x * s_ + y * c)  # noqa: E731
        inset_x, inset_y = (x1 - x0) * 0.1, (y1 - y0) * 0.1
        sides = {
            "x0": LineString([world(x0, y0 + inset_y), world(x0, y1 - inset_y)]),
            "x1": LineString([world(x1, y0 + inset_y), world(x1, y1 - inset_y)]),
            "y0": LineString([world(x0 + inset_x, y0), world(x1 - inset_x, y0)]),
            "y1": LineString([world(x0 + inset_x, y1), world(x1 - inset_x, y1)]),
        }
        # the nearest thing each side does not yet touch (one touching at a corner does not count)
        gap = {k: min([d for d in (line.distance(g) for g in near) if d > 0] or [0.0]) for k, line in sides.items()}
        if 0 < gap["x0"] <= SLIT_M:
            x0 -= gap["x0"]
        if 0 < gap["x1"] <= SLIT_M:
            x1 += gap["x1"]
        if 0 < gap["y0"] <= SLIT_M:
            y0 -= gap["y0"]
        if 0 < gap["y1"] <= SLIT_M:
            y1 += gap["y1"]
        rect = (x0, y0, x1, y1, angle)
        out.append((rect, _outline(rect)))
    return out


def _outline(rect: tuple[float, float, float, float, float]) -> Polygon:
    x0, y0, x1, y1, angle = rect
    c, s_ = math.cos(angle), math.sin(angle)
    return Polygon([(x * c - y * s_, x * s_ + y * c) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])


def _split_at_faces(part: Polygon, walls: list[Wall], solids: list[Polygon]) -> list[Polygon]:
    """Cut an area along the face lines of the walls and columns it touches, so the bit
    that continues a wall comes out as its own piece, on that wall's centre line, and a
    nib standing out from a wall face comes out as another."""
    cuts = []
    for w in walls:
        if _band(w.start, w.end, w.thickness_m).distance(part) > 0.01:
            continue
        length = math.dist(w.start, w.end) or 1.0
        ux, uy = (w.end[0] - w.start[0]) / length, (w.end[1] - w.start[1]) / length
        for side in (-1, 1):
            ox, oy = -uy * side * w.thickness_m / 2, ux * side * w.thickness_m / 2
            cuts.append(((w.start[0] + ox, w.start[1] + oy), (ux, uy)))
    for solid in solids:
        if solid.distance(part) > 0.01:
            continue
        c = list(solid.exterior.coords)
        for a, b in zip(c, c[1:]):
            length = math.dist(a, b)
            if length > 1e-6:
                cuts.append((a, ((b[0] - a[0]) / length, (b[1] - a[1]) / length)))
    pieces = [part]
    for (px, py), (ux, uy) in cuts:
        cut = LineString([(px - ux * 50, py - uy * 50), (px + ux * 50, py + uy * 50)])
        nxt = []
        for pc in pieces:
            halves = split(pc, cut) if pc.intersects(cut) else [pc]
            nxt += [h for h in getattr(halves, "geoms", halves) if h.area >= 1e-6]
        pieces = nxt
    return [pc for pc in pieces if pc.area >= MIN_OUTLINE_AREA_M2 / 4]


def _rect_wall(rect: tuple[float, float, float, float, float], walls: list[Wall], solids: list[Polygon],
               layer: str, confidence: float) -> Wall | None:
    # `solids`: columns and the other pieces found
    """A rectangle (in a frame turned by its angle) as a wall. Its centre line:
    1. continues a wall whose centre line runs through it, if one does;
    2. else continues what it touches end-on: a piece that meets walls or columns
       only across its two ends in one direction runs that way (a jamb next to a
       column continues the column's wall; a nib on a wall face stands out from it);
    3. else, for a square, runs along the longest wall it touches;
    4. else runs along its longer side."""
    x0, y0, x1, y1, angle = rect
    if min(x1 - x0, y1 - y0) < MIN_THICKNESS_M:
        return None
    c, s_ = math.cos(angle), math.sin(angle)
    world = lambda x, y: (x * c - y * s_, x * s_ + y * c)  # noqa: E731
    centre = world((x0 + x1) / 2, (y0 + y1) / 2)
    outline = _outline(rect)
    along_x = (x1 - x0) >= (y1 - y0)
    on_line = {axis: _on_a_wall_line(centre, angle + (0 if axis else math.pi / 2), walls) for axis in (True, False)}
    touching = [b for b in [_band(w.start, w.end, w.thickness_m) for w in walls] + solids if b.distance(outline) < 0.01]
    ends_x = _contact([(world(x0, y0), world(x0, y1)), (world(x1, y0), world(x1, y1))], touching)
    ends_y = _contact([(world(x0, y0), world(x1, y0)), (world(x0, y1), world(x1, y1))], touching)
    if on_line[True] != on_line[False]:
        along_x = on_line[True]
    elif (ends_x > 0) != (ends_y > 0):
        along_x = ends_x > 0
    elif abs((x1 - x0) - (y1 - y0)) < 0.02:
        near = [w for w in walls if _band(w.start, w.end, w.thickness_m).distance(outline) < 0.01]
        if near:
            w = max(near, key=lambda w: w.length_m)
            wa = math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0]) % math.pi
            diff = abs(wa - angle % math.pi)
            along_x = min(diff, math.pi - diff) < math.pi / 4
    if along_x:
        half, thick = (x1 - x0) / 2, y1 - y0
        ux, uy = c, s_
    else:
        half, thick = (y1 - y0) / 2, x1 - x0
        ux, uy = -s_, c
    start, end = (centre[0] - ux * half, centre[1] - uy * half), (centre[0] + ux * half, centre[1] + uy * half)
    return Wall(
        id="", start=(round(start[0], 4), round(start[1], 4)), end=(round(end[0], 4), round(end[1], 4)),
        thickness_m=round(thick, 4), length_m=round(2 * half, 4), layer=layer,
        confidence=min(confidence, RECOVERED_CONFIDENCE),
        note="short piece drawn on the wall layer (pier, jamb return or wall junction); too short to pair its faces",
    )


def _contact(edges: list[tuple[tuple[float, float], tuple[float, float]]], touching: list[Polygon]) -> float:
    """Length of the given edges that lies against the touching walls or columns
    (bits shorter than CONTACT_MIN_M, such as a corner, do not count)."""
    if not touching:
        return 0.0
    near = unary_union(touching).buffer(0.01, join_style=2)
    total = 0.0
    for a, b in edges:
        bit = LineString([a, b]).intersection(near).length
        if bit >= CONTACT_MIN_M:
            total += bit
    return total


def _on_a_wall_line(p: tuple[float, float], angle: float, walls: list[Wall]) -> bool:
    """Whether a wall (LINE_MIN_M or longer) runs in direction `angle` on a centre line
    through p, within LINE_REACH_M."""
    for w in walls:
        wa = math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0]) % math.pi
        diff = abs(wa - angle % math.pi)
        if min(diff, math.pi - diff) > ANGLE_TOL_RAD * 4:
            continue
        ux, uy = math.cos(wa), math.sin(wa)
        across = -(p[0] - w.start[0]) * uy + (p[1] - w.start[1]) * ux
        along = (p[0] - w.start[0]) * ux + (p[1] - w.start[1]) * uy
        if w.length_m >= LINE_MIN_M and abs(across) <= 0.03 and -LINE_REACH_M <= along <= w.length_m + LINE_REACH_M:
            return True
    return False


def _band(a: tuple[float, float], b: tuple[float, float], thickness: float) -> Polygon:
    length = math.dist(a, b) or 1.0
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    nx, ny = -uy * thickness / 2, ux * thickness / 2
    return Polygon([(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny), (b[0] + nx, b[1] + ny), (a[0] + nx, a[1] + ny)])


def _narrow_side(poly: Polygon) -> float:
    c = list(poly.minimum_rotated_rectangle.exterior.coords)
    return min(math.dist(c[0], c[1]), math.dist(c[1], c[2]))


def _rectangles(poly: Polygon) -> list[tuple[float, float, float, float, float]]:
    """A polygon with square corners as rectangles (x0, y0, x1, y1) in a frame turned by `angle`
    (the direction of its longest edge): grid cells, merged into rows, rows merged when they match."""
    pts = list(poly.exterior.coords)
    longest = max(zip(pts, pts[1:]), key=lambda e: math.dist(*e))
    angle = math.atan2(longest[1][1] - longest[0][1], longest[1][0] - longest[0][0]) % math.pi
    c, s_ = math.cos(angle), math.sin(angle)
    turn = lambda p: (p[0] * c + p[1] * s_, -p[0] * s_ + p[1] * c)  # noqa: E731
    local = Polygon([turn(p) for p in pts], [[turn(p) for p in ring.coords] for ring in poly.interiors]).buffer(0)
    snap = lambda v: round(v, 3)  # noqa: E731
    xs = sorted({snap(x) for x, _ in local.exterior.coords})
    ys = sorted({snap(y) for _, y in local.exterior.coords})
    rows = []
    for y0, y1 in zip(ys, ys[1:]):
        run = None
        for x0, x1 in zip(xs, xs[1:]):
            inside = local.contains(Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]).centroid)
            if inside and run is not None and abs(run[2] - x0) < 1e-6:
                run[2] = x1
            elif inside:
                run = [x0, y0, x1, y1]
                rows.append(run)
            else:
                run = None
    merged: list[list[float]] = []
    for r in sorted(rows, key=lambda r: (r[0], r[2], r[1])):
        m = next((q for q in merged if abs(q[0] - r[0]) < 1e-6 and abs(q[2] - r[2]) < 1e-6 and abs(q[3] - r[1]) < 1e-6), None)
        if m:
            m[3] = r[3]
        else:
            merged.append(list(r))
    return [(r[0], r[1], r[2], r[3], angle) for r in merged]


# --------------------------------------------------------------------------- pairing


def _line(s: Segment, layer: str) -> _Line:
    x1, y1, x2, y2 = s
    return _Line(x1, y1, x2, y2, layer, math.atan2(y2 - y1, x2 - x1) % math.pi, math.hypot(x2 - x1, y2 - y1))


def _direction_groups(lines: list[_Line]) -> list[tuple[float, list[_Line]]]:
    """Group lines whose directions differ by at most ANGLE_TOL (0 and pi are the same direction)."""
    if not lines:
        return []
    ordered = sorted(lines, key=lambda ln: ln.angle)
    groups: list[list[_Line]] = [[ordered[0]]]
    for ln in ordered[1:]:
        if ln.angle - groups[-1][-1].angle <= ANGLE_TOL_RAD:
            groups[-1].append(ln)
        else:
            groups.append([ln])
    # wrap around: a direction just below pi is the same as one just above 0
    if len(groups) > 1 and (groups[0][0].angle + math.pi) - groups[-1][-1].angle <= ANGLE_TOL_RAD:
        groups[0] = groups.pop() + groups[0]
    out = []
    for g in groups:
        # length-weighted mean direction, unwrapped around the group's first line
        ref = g[0].angle
        # (a group that spans the 0/pi seam holds angles near both ends)
        unwrapped = [
            ln.angle - math.pi if ln.angle - ref > math.pi / 2
            else ln.angle + math.pi if ref - ln.angle > math.pi / 2
            else ln.angle
            for ln in g
        ]
        mean = sum(a * ln.length for a, ln in zip(unwrapped, g)) / sum(ln.length for ln in g)
        out.append((mean % math.pi, g))
    return out


def _pair(angle: float, lines: list[_Line]) -> tuple[list[_Piece], float]:
    """Match parallel faces in one direction. Returns wall pieces and unmatched length."""
    ux, uy = math.cos(angle), math.sin(angle)
    nx, ny = -uy, ux
    items = []  # (offset, t0, t1, line)
    for ln in lines:
        ta, tb = ln.x1 * ux + ln.y1 * uy, ln.x2 * ux + ln.y2 * uy
        offset = ((ln.x1 + ln.x2) / 2) * nx + ((ln.y1 + ln.y2) / 2) * ny
        items.append((offset, min(ta, tb), max(ta, tb), ln))
    items.sort(key=lambda it: it[0])

    slack = ANGLE_TOL_RAD * max((it[3].length for it in items), default=0.0)
    candidates = []  # (thickness, i, j, t0, t1)
    for i, (oi, ai, bi, li) in enumerate(items):
        for j in range(i + 1, len(items)):
            oj, aj, bj, lj = items[j]
            if oj - oi > MAX_THICKNESS_M + slack:
                break
            t0, t1 = max(ai, aj), min(bi, bj)
            if t1 - t0 < MIN_OVERLAP_M:
                continue
            tm = (t0 + t1) / 2
            pi, pj = _at(li, tm, ux, uy), _at(lj, tm, ux, uy)
            thickness = abs((pj[0] - pi[0]) * nx + (pj[1] - pi[1]) * ny)
            if MIN_THICKNESS_M <= thickness <= MAX_THICKNESS_M:
                candidates.append((thickness, i, j, t0, t1))
    candidates.sort()

    used: dict[int, list[tuple[float, float]]] = defaultdict(list)
    pieces: list[_Piece] = []
    for thickness, i, j, t0, t1 in candidates:
        for f0, f1 in _subtract((t0, t1), used[i] + used[j]):
            if f1 - f0 < max(MIN_OVERLAP_M, thickness):
                continue  # too short to be a wall of this thickness (e.g. two wall-end caps)
            used[i].append((f0, f1))
            used[j].append((f0, f1))
            li, lj = items[i][3], items[j][3]
            start = _mid(_at(li, f0, ux, uy), _at(lj, f0, ux, uy))
            end = _mid(_at(li, f1, ux, uy), _at(lj, f1, ux, uy))
            offset = ((start[0] + end[0]) / 2) * nx + ((start[1] + end[1]) / 2) * ny
            pieces.append(_Piece(f0, f1, offset, thickness, start, end, li.layer))

    unmatched = sum((b - a) - _covered(used[k]) for k, (_, a, b, _) in enumerate(items))
    return pieces, unmatched


def _at(ln: _Line, t: float, ux: float, uy: float) -> tuple[float, float]:
    """Point on the line through `ln` whose position along (ux, uy) is t."""
    dx, dy = ln.x2 - ln.x1, ln.y2 - ln.y1
    lam = (t - (ln.x1 * ux + ln.y1 * uy)) / (dx * ux + dy * uy)
    return ln.x1 + lam * dx, ln.y1 + lam * dy


def _mid(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def _subtract(span: tuple[float, float], taken: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Parts of `span` not covered by any interval in `taken`."""
    free = [span]
    for a, b in taken:
        nxt = []
        for f0, f1 in free:
            if b <= f0 or a >= f1:
                nxt.append((f0, f1))
                continue
            if a > f0:
                nxt.append((f0, a))
            if b < f1:
                nxt.append((b, f1))
        free = nxt
    return free


def _covered(intervals: list[tuple[float, float]]) -> float:
    total, end = 0.0, -math.inf
    for a, b in sorted(intervals):
        if b <= end:
            continue
        total += b - max(a, end)
        end = b
    return total


# --------------------------------------------------------------------------- joining


def _join(pieces: list[_Piece], confidence: float) -> list[Wall]:
    """Join touching pieces that share a centre line and thickness."""
    walls = []
    pieces = sorted(pieces, key=lambda p: p.offset)
    lines: list[list[_Piece]] = []
    for p in pieces:
        if lines and p.offset - lines[-1][-1].offset <= SAME_LINE_M:
            lines[-1].append(p)
        else:
            lines.append([p])
    for same_line in lines:
        runs: list[list[_Piece]] = []
        for p in sorted(same_line, key=lambda p: p.t0):
            run = next(
                (r for r in runs
                 if abs(r[0].thickness - p.thickness) <= SAME_LINE_M and p.t0 <= max(q.t1 for q in r) + JOIN_GAP_M),
                None,
            )
            if run is None:
                runs.append([p])
            else:
                run.append(p)
        walls += [_wall(run, confidence) for run in runs]
    return walls


def _wall(run: list[_Piece], confidence: float) -> Wall:
    first = min(run, key=lambda p: p.t0)
    last = max(run, key=lambda p: p.t1)
    total = sum(p.t1 - p.t0 for p in run)
    thickness = sum(p.thickness * (p.t1 - p.t0) for p in run) / total
    start, end = first.start, last.end
    return Wall(
        id="",
        start=(round(start[0], 4), round(start[1], 4)),
        end=(round(end[0], 4), round(end[1], 4)),
        thickness_m=round(thickness, 3),
        length_m=round(math.hypot(end[0] - start[0], end[1] - start[1]), 3),
        layer=Counter(p.layer for p in run).most_common(1)[0][0],
        confidence=confidence,
    )
