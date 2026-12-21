"""Find doors, windows and plain openings on one floor.

Plain code, no AI. Works on the walls already found (walls.py) plus the
lines and arcs of the door/window layers, all in metres. Picking those
layers is done by the caller (see floor.py).

How it works:
1. Gaps. Two wall pieces in one direction with a gap of MIN_OPENING_M to
   MAX_OPENING_M between them, on the same centre line or flush on one face
   (their thickness bands overlap): the gap may be an opening. A gap that
   another wall runs through or reaches into is not an opening and is dropped.
   A gap between pieces on different centre lines counts only if a door or
   window is drawn in it; it is never reported as a plain opening.
2. Doors. A door is drawn as a swing: an arc of about a quarter turn whose
   centre is the hinge and whose radius is the leaf width. Two swings that
   meet tip to tip are a double door. A swing that closes across a gap makes
   that gap a door; if the gap is wider than the door (a wall end or corner
   was not found), the door takes only its own width. A swing with a wall on
   one side only is placed on that wall's line. A swing with no wall at all
   is still reported, with low confidence.
   Swings on other layers (`other_arcs`) count only when they sit in a wall
   gap, with lower confidence and a note naming the layer: architects do
   put doors on the wrong layer, but a quarter arc elsewhere is not a door.
   If another swing of that layer close by runs through a wall, the layer's
   swings there are probably linework from another level or left over: the
   door is kept but marked doubtful.
   A door in a much wider gap that also has window lines (a glazed opening
   with a door in it) is reported as the door plus the window around it.
3. Windows. A remaining gap with door/window-layer lines running along it
   is a window. A remaining gap with nothing in it is a plain "opening",
   with low confidence: it may be a doorway without a door, or no opening
   at all.

A narrow single swing (under CASEMENT_MAX_M) is taken as a casement window:
plans draw those with a swing too. The architect confirms either way.

An opening is its span on the wall's centre line (start, end), its width
and the walls on either side. Sill and head heights are not in a plan;
defaults are applied later.
"""

import math
from dataclasses import dataclass, field

from .walls import Segment, Wall

Point = tuple[float, float]

MIN_OPENING_M = 0.4  # smaller gaps are wall junctions or columns
MAX_OPENING_M = 4.0
SHARED_BAND = 0.5  # two pieces bound one gap if their thickness bands share this much of the thinner
SAME_LINE_M = 0.03  # wall centre lines this close are the same line
TOUCH_M = 0.01  # a piece this close to a gap's band, reaching into it, closes the gap
SAME_ANGLE_RAD = math.radians(1.0)

MIN_SWING_DEG, MAX_SWING_DEG = 60.0, 120.0
MIN_LEAF_M, MAX_LEAF_M = 0.4, 1.3
CASEMENT_MAX_M = 0.65  # a single leaf narrower than this is taken as a window
REACH_M = 0.15  # how far a hinge or leaf tip may sit from where the gap says it should
FIT_M = 0.15  # leaf widths within this of the gap width: a clean match
GLAZED_REST_M = 0.5  # a gap this much wider than its door, with window lines: glazing around the door
OTHER_LAYER_CONFIDENCE = 0.6  # a door whose swing is not on a door/window layer
DOUBT_CONFIDENCE = 0.3  # ... and whose neighbour on that layer runs through a wall
DOUBT_REACH_M = 3.0  # how close that neighbour must be
THROUGH_M = 0.2  # a swing lying along a wall for at least this length runs through it
HOST_REACH_M = 0.3  # a wall this close to one side of a swing hosts the door
CORNER_M = 0.3  # this close to a gap's end, a crossing wall is a corner, not a blocker
HOST_ANGLE_COS = math.cos(math.radians(5.0))

WINDOW_LINE_SHARE = 0.5  # a window line covers at least this share of its gap


@dataclass
class Arc:
    centre: Point  # metres
    radius_m: float
    start: Point
    end: Point
    sweep_deg: float
    layer: str


@dataclass
class Leaf:
    hinge: Point
    closed_tip: Point  # where the leaf's free edge is when shut
    open_tip: Point  # where it is drawn, open
    width_m: float


@dataclass
class Opening:
    id: str
    kind: str  # "door" | "window" | "opening"
    start: Point  # span on the wall centre line, metres
    end: Point
    width_m: float
    wall_ids: list[str]  # the wall pieces on either side; empty if no gap was found
    wall_thickness_m: float | None
    leaves: list[Leaf] = field(default_factory=list)
    layer: str | None = None
    confidence: float = 0.0
    note: str | None = None
    part_of: str | None = None  # for a door: the wider window (glazed opening) it sits in
    source: str = "rule"


@dataclass
class _Gap:
    ux: float  # wall direction
    uy: float
    offset: float  # centre line position across the direction
    t0: float  # extent along the direction
    t1: float
    thickness: float
    wall_ids: list[str]
    flush: bool = False  # bounded by pieces on different centre lines (flush on one face only)

    def point(self, t: float) -> Point:
        return (self.ux * t - self.uy * self.offset, self.uy * t + self.ux * self.offset)

    def along(self, p: Point) -> float:
        return p[0] * self.ux + p[1] * self.uy

    def across(self, p: Point) -> float:
        return -p[0] * self.uy + p[1] * self.ux - self.offset


def find_openings(
    walls: list[Wall],
    arcs: list[Arc],
    segments: list[tuple[Segment, str]],
    confidence: float = 0.9,
    other_arcs: list[Arc] = (),
) -> list[Opening]:
    """Return the doors, windows and plain openings. `confidence` is how sure
    the caller is that `arcs` and `segments` come from door/window layers.
    `other_arcs` are arcs from other layers: used only inside wall gaps."""
    gaps = _gaps(walls)
    swings = [a for a in arcs if _is_swing(a)]
    first_other = len(swings)  # swings from this index on are from other layers
    swings += [a for a in other_arcs if _is_swing(a)]
    in_glazing: list[tuple[list[Opening], Opening]] = []  # (doors, the window around them)
    other_doors: list[Opening] = []  # doors made from other-layer swings
    partner = {}  # swing index -> the other leaf of its double door
    for group in _pair_doubles(list(range(len(swings))), swings):
        if len(group) == 2:
            partner[group[0]], partner[group[1]] = group[1], group[0]

    openings: list[Opening] = []
    used_swings: set[int] = set()
    used_gaps: set[int] = set()

    # doors (and casement windows) sitting in a gap
    for gi, gap in enumerate(gaps):
        found = {}  # swing index -> leaf
        for si, swing in enumerate(swings):
            leaf = None if si in used_swings else _leaf_in_gap(swing, gap)
            if leaf:
                found[si] = leaf
        # a double door is in the gap only if both its leaves are
        found = {si: leaf for si, leaf in found.items() if partner.get(si, si) == si or partner[si] in found}
        if not found:
            continue
        used_gaps.add(gi)
        used_swings.update(found)
        width = gap.t1 - gap.t0
        groups = _pair_doubles(list(found), swings)
        whole = len(groups) == 1 and abs(sum(leaf.width_m for leaf in found.values()) - width) <= FIT_M
        doors = []
        for group in groups:
            leaves = [found[si] for si in group]
            sure, note = confidence, None
            if not whole:
                sure, note = confidence - 0.2, "the gap in the wall is wider than the door"
            if any(si >= first_other for si in group):
                layer_note = f"door swing found on layer {swings[group[0]].layer}, not a door/window layer"
                sure, note = min(sure, OTHER_LAYER_CONFIDENCE), "; ".join(filter(None, [layer_note, note]))
            if whole:
                t0, t1 = gap.t0, gap.t1
            else:  # the door's own extent along the wall: hinge to hinge, or hinge to closed tip
                ts = [gap.along(leaf.hinge) for leaf in leaves]
                if len(leaves) == 1:
                    ts.append(gap.along(leaves[0].closed_tip))
                t0, t1 = min(ts), max(ts)
            doors.append(_swing_opening(
                gap.point(t0), gap.point(t1), leaves, swings[group[0]].layer,
                sure, note, gap.wall_ids, gap.thickness,
            ))
            if any(si >= first_other for si in group):
                other_doors.append(doors[-1])
        openings += doors
        glazing = None if whole else _window_layer(gap, segments)
        if glazing and width - sum(d.width_m for d in doors) >= GLAZED_REST_M:
            window = Opening(
                id="", kind="window", start=_r(gap.point(gap.t0)), end=_r(gap.point(gap.t1)),
                width_m=round(width, 3), wall_ids=gap.wall_ids, wall_thickness_m=round(gap.thickness, 3),
                layer=glazing, confidence=round(confidence - 0.2, 2),
            )
            openings.append(window)
            in_glazing.append((doors, window))

    # swings outside any gap: on the line of a wall next to them, else on their own
    # (door/window layers only: a quarter arc on another layer needs a gap to be a door)
    loose = [i for i in range(first_other) if i not in used_swings]
    for group in _pair_doubles(loose, swings):
        a = swings[group[0]]
        if len(group) == 2:
            b = swings[group[1]]
            host = _host_wall(a.centre, [b.centre], walls)
            leaves = [_loose_leaf(a, b.centre), _loose_leaf(b, a.centre)]
            start, end = a.centre, b.centre
        else:
            host = _host_wall(a.centre, [a.start, a.end], walls)
            closed = host[1] if host else _closed_tip_by_wall(a, walls)
            leaves = [_loose_leaf(a, closed)]
            start, end = a.centre, closed
        if host:
            wall = host[0]
            openings.append(_swing_opening(
                _onto(start, wall), _onto(end, wall), leaves, a.layer, confidence - 0.2,
                "wall found on one side of the door only", [wall.id], wall.thickness_m,
            ))
        else:
            openings.append(_swing_opening(
                start, end, leaves, a.layer, confidence - 0.4,
                "no wall found next to this swing; position taken from the swing", [], None,
            ))

    # other-layer swings left over: one that runs through a wall casts doubt on its neighbours
    for group in _pair_doubles([i for i in range(first_other, len(swings)) if i not in used_swings], swings):
        a = swings[group[0]]
        spans = [(a.centre, swings[group[1]].centre)] if len(group) == 2 else [(a.centre, a.start), (a.centre, a.end)]
        through = next(
            (w for w in walls for p, q in spans if _runs_through(p, q, w)),
            None,
        )
        if through is None:
            continue
        for door in other_doors:
            if door.layer == a.layer and min(math.dist(a.centre, door.start), math.dist(a.centre, door.end)) <= DOUBT_REACH_M:
                door.confidence = min(door.confidence, DOUBT_CONFIDENCE)
                doubt = (
                    f"another swing of layer {a.layer} next to it runs through wall {through.id}: "
                    "these may be linework from another level, not doors here"
                )
                if doubt not in (door.note or ""):
                    door.note = "; ".join(filter(None, [door.note, doubt]))

    # windows and plain openings: the gaps left over
    for gi, gap in enumerate(gaps):
        if gi in used_gaps:
            continue
        width = gap.t1 - gap.t0
        layer = _window_layer(gap, segments)
        if gap.flush and not layer:
            continue  # pieces on different lines with nothing drawn between: too weak to call an opening
        openings.append(Opening(
            id="",
            kind="window" if layer else "opening",
            start=_r(gap.point(gap.t0)),
            end=_r(gap.point(gap.t1)),
            width_m=round(width, 3),
            wall_ids=gap.wall_ids,
            wall_thickness_m=round(gap.thickness, 3),
            layer=layer,
            confidence=round(confidence - 0.1, 2) if layer else 0.4,
            note=None if layer else "gap in a wall with no door or window drawn in it",
        ))

    openings.sort(key=lambda o: (o.kind, round(o.start[1], 2), round(o.start[0], 2)))
    counts: dict[str, int] = {}
    prefix = {"door": "D", "window": "WIN", "opening": "OP"}
    for o in openings:
        counts[o.kind] = counts.get(o.kind, 0) + 1
        o.id = f"{prefix[o.kind]}{counts[o.kind]}"
    for doors, window in in_glazing:
        for door in doors:
            door.part_of = window.id
        window.note = f"glazed opening with {', '.join(d.id for d in doors)} in it"
    return openings


# --------------------------------------------------------------------------- gaps


def _gaps(walls: list[Wall]) -> list[_Gap]:
    """Gaps between neighbouring wall pieces in one direction whose thickness bands
    overlap across by at least half the thinner one: pieces on the same centre line,
    or a thinner piece flush with one face of a thicker one (a wall that steps down
    in thickness at a window). The gap lies on the band the two share."""
    groups: list[dict] = []  # each: ux, uy, angle, members [(t0, t1, c0, c1, wall)]
    for w in walls:
        angle = math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0]) % math.pi
        for group in groups:
            diff = abs(angle - group["angle"])
            if min(diff, math.pi - diff) <= SAME_ANGLE_RAD:
                break
        else:
            group = {"ux": math.cos(angle), "uy": math.sin(angle), "angle": angle, "members": []}
            groups.append(group)
        ux, uy = group["ux"], group["uy"]
        mid = ((w.start[0] + w.end[0]) / 2, (w.start[1] + w.end[1]) / 2)
        offset = -mid[0] * uy + mid[1] * ux
        ta = w.start[0] * ux + w.start[1] * uy
        tb = w.end[0] * ux + w.end[1] * uy
        half = w.thickness_m / 2
        group["members"].append((min(ta, tb), max(ta, tb), offset - half, offset + half, w))

    gaps = []
    for group in groups:
        members = group["members"]
        for t0, t1, c0, c1, wall in members:
            # the nearest piece ahead that shares enough of this one's band
            ahead = None
            for s0, s1, d0, d1, other in members:
                shared = min(c1, d1) - max(c0, d0)
                if other is wall or s0 < t1 - 1e-6 or shared < SHARED_BAND * min(c1 - c0, d1 - d0) - 1e-6:
                    continue
                if ahead is None or s0 < ahead[0]:
                    ahead = (s0, max(c0, d0), min(c1, d1), other)
            if ahead is None or not MIN_OPENING_M <= ahead[0] - t1 <= MAX_OPENING_M:
                continue
            s0, b0, b1, other = ahead
            # another piece in this direction that reaches into the span, on or against
            # the shared band, closes it (it is a wall, or the gap belongs to that piece)
            if any(
                m[4] is not wall and m[4] is not other
                and min(m[1], s0) - max(m[0], t1) > 0.01
                and min(m[3], b1) - max(m[2], b0) > -TOUCH_M
                for m in members
            ):
                continue
            off_other = next((m[2] + m[3]) / 2 for m in members if m[4] is other)
            gap = _Gap(group["ux"], group["uy"], (b0 + b1) / 2, t1, s0, b1 - b0, [wall.id, other.id],
                       flush=abs((c0 + c1) / 2 - off_other) > SAME_LINE_M)
            if not _blocked(gap, walls):
                gaps.append(gap)
    return gaps


def _blocked(gap: _Gap, walls: list[Wall]) -> bool:
    """True if another wall runs through or along the inside of the gap.

    The ends of the gap are left out: a wall meeting the gap's end at a
    corner does not block it.
    """
    inset = min(CORNER_M, (gap.t1 - gap.t0) / 2 - 0.01)
    a, b = gap.point(gap.t0 + inset), gap.point(gap.t1 - inset)
    return any(
        w.id not in gap.wall_ids
        and _segment_distance(a, b, w.start, w.end) < (gap.thickness + w.thickness_m) / 2 - 0.01
        for w in walls
    )


# --------------------------------------------------------------------------- swings


def _is_swing(a: Arc) -> bool:
    return MIN_SWING_DEG <= a.sweep_deg <= MAX_SWING_DEG and MIN_LEAF_M <= a.radius_m <= MAX_LEAF_M


def _leaf_in_gap(swing: Arc, gap: _Gap) -> Leaf | None:
    """The swing as a door leaf of this gap: hinge in the gap, closing along it."""
    band = gap.thickness / 2 + REACH_M
    lo, hi = gap.t0 - REACH_M, gap.t1 + REACH_M
    if abs(gap.across(swing.centre)) > band or not lo <= gap.along(swing.centre) <= hi:
        return None
    for closed, opened in ((swing.start, swing.end), (swing.end, swing.start)):
        if abs(gap.across(closed)) <= band and lo <= gap.along(closed) <= hi:
            return Leaf(_r(swing.centre), _r(closed), _r(opened), round(swing.radius_m, 3))
    return None


def _pair_doubles(indices: list[int], swings: list[Arc]) -> list[list[int]]:
    """Group swings (by index): two that meet tip to tip are one double door."""
    groups, taken = [], set()
    for n, i in enumerate(indices):
        if i in taken:
            continue
        taken.add(i)
        a = swings[i]
        for j in indices[n + 1:]:
            b = swings[j]
            if j in taken or abs(math.dist(a.centre, b.centre) - (a.radius_m + b.radius_m)) > REACH_M:
                continue
            if min(math.dist(p, q) for p in (a.start, a.end) for q in (b.start, b.end)) <= REACH_M:
                taken.add(j)
                groups.append([i, j])
                break
        else:
            groups.append([i])
    return groups


def _host_wall(hinge: Point, tips: list[Point], walls: list[Wall]) -> tuple[Wall, Point] | None:
    """A wall that the door continues: on the line hinge -> tip, ending just
    before the hinge or starting just after the tip. Returns (wall, tip).

    When both arc ends would do, the one whose far side also touches a wall
    wins (a door between a wall end and a corner), then the closer wall.
    A host that would put the door inside another wall is skipped.
    """
    best = None
    for tip in tips:
        span = math.dist(hinge, tip)
        if span == 0:
            continue
        dx, dy = (tip[0] - hinge[0]) / span, (tip[1] - hinge[1]) / span
        for w in walls:
            wx, wy = w.end[0] - w.start[0], w.end[1] - w.start[1]
            length = math.hypot(wx, wy)
            if length == 0 or abs(dx * wx + dy * wy) / length < HOST_ANGLE_COS:
                continue
            across = abs(-(hinge[0] - w.start[0]) * wy + (hinge[1] - w.start[1]) * wx) / length
            if across > w.thickness_m / 2 + REACH_M:
                continue
            ta, tb = sorted(
                (p[0] - hinge[0]) * dx + (p[1] - hinge[1]) * dy for p in (w.start, w.end)
            )
            if tb <= REACH_M:  # wall ends at the hinge side
                away = -tb
            elif ta >= span - REACH_M:  # wall starts at the tip side
                away = ta - span
            else:
                continue  # wall runs alongside the door: not its host
            if away > HOST_REACH_M:
                continue
            placed = (_onto(hinge, w), _onto(tip, w))
            if any(v is not w and _runs_through(*placed, v) for v in walls):
                continue  # the door would lie inside another wall
            ends_touching = sum(
                any(_point_segment_distance(p, v.start, v.end) <= v.thickness_m / 2 + REACH_M for v in walls)
                for p in (hinge, tip)
            )
            key = (-ends_touching, away)
            if best is None or key < best[0]:
                best = (key, w, tip)
    return (best[1], best[2]) if best else None


def _onto(p: Point, wall: Wall) -> Point:
    """`p` moved straight onto the wall's centre line."""
    wx, wy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
    t = ((p[0] - wall.start[0]) * wx + (p[1] - wall.start[1]) * wy) / (wx * wx + wy * wy)
    return (wall.start[0] + t * wx, wall.start[1] + t * wy)


def _loose_leaf(swing: Arc, towards: Point) -> Leaf:
    """A leaf whose closed tip is the arc end nearer to `towards`."""
    closed, opened = sorted((swing.start, swing.end), key=lambda p: math.dist(p, towards))
    return Leaf(_r(swing.centre), _r(closed), _r(opened), round(swing.radius_m, 3))


def _closed_tip_by_wall(swing: Arc, walls: list[Wall]) -> Point:
    """Which arc end is the shut position: the one lying along the nearest wall."""
    if not walls:
        return swing.end
    wall = min(walls, key=lambda w: _point_segment_distance(swing.centre, w.start, w.end))
    wx, wy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
    length = math.hypot(wx, wy) or 1.0

    def along_wall(p: Point) -> float:
        return abs((p[0] - swing.centre[0]) * wx + (p[1] - swing.centre[1]) * wy) / length

    return max((swing.start, swing.end), key=along_wall)


def _swing_opening(start, end, leaves, layer, confidence, note, wall_ids, thickness) -> Opening:
    casement = len(leaves) == 1 and leaves[0].width_m < CASEMENT_MAX_M
    if casement:
        confidence -= 0.2
        note = "; ".join(filter(None, ["narrow swing, taken as a casement window", note]))
    return Opening(
        id="",
        kind="window" if casement else "door",
        start=_r(start),
        end=_r(end),
        width_m=round(math.dist(start, end), 3),
        wall_ids=wall_ids,
        wall_thickness_m=round(thickness, 3) if thickness else None,
        leaves=leaves,
        layer=layer,
        confidence=round(max(confidence, 0.1), 2),
        note=note,
    )


# --------------------------------------------------------------------------- windows


def _window_layer(gap: _Gap, segments: list[tuple[Segment, str]]) -> str | None:
    """Layer of a door/window-layer line that runs along the gap, if any."""
    width = gap.t1 - gap.t0
    band = gap.thickness / 2 + 0.05
    for (x1, y1, x2, y2), layer in segments:
        a, b = (x1, y1), (x2, y2)
        if abs(gap.across(a)) > band or abs(gap.across(b)) > band:
            continue
        ta, tb = sorted((gap.along(a), gap.along(b)))
        if min(tb, gap.t1) - max(ta, gap.t0) >= WINDOW_LINE_SHARE * width:
            return layer
    return None


# --------------------------------------------------------------------------- helpers


def _runs_through(p: Point, q: Point, wall: Wall) -> bool:
    """True if the span p-q lies inside the wall's thickness for THROUGH_M or more."""
    wx, wy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
    length = math.hypot(wx, wy)
    if length == 0:
        return False
    ux, uy = wx / length, wy / length
    along, across = [], []
    for point in (p, q):
        dx, dy = point[0] - wall.start[0], point[1] - wall.start[1]
        along.append(dx * ux + dy * uy)
        across.append(abs(-dx * uy + dy * ux))
    if max(across) > wall.thickness_m / 2:
        return False
    return min(max(along), length) - max(min(along), 0.0) >= THROUGH_M


def _point_segment_distance(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


def _segment_distance(a: Point, b: Point, c: Point, d: Point) -> float:
    """Shortest distance between segments ab and cd (0 if they cross)."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
        return 0.0
    return min(
        _point_segment_distance(a, c, d), _point_segment_distance(b, c, d),
        _point_segment_distance(c, a, b), _point_segment_distance(d, a, b),
    )


def _r(p: Point) -> Point:
    return (round(p[0], 4), round(p[1], 4))
