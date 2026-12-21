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

A wall is its centre line (start, end) and thickness, in metres, in the
drawing's own coordinate frame.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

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
    walls.sort(key=lambda w: (round(w.start[1], 2), round(w.start[0], 2)))
    for i, w in enumerate(walls, start=1):
        w.id = f"W{i}"
    return walls, round(unmatched, 3)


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
