"""Find columns on one floor.

Plain code, no AI. A column is drawn as a small closed shape (a closed
polyline, usually a rectangle) or a circle on a column layer. Picking the
column layers is done by the caller (see floor.py); everything here is in
metres, in the drawing's own coordinate frame.

A column is its centre, its size (width = the longer side, depth = the
shorter; both the diameter for a round one), the direction of its width
side, and its outline. Closed shapes too small or too big to be a column
are left out and counted, so the caller can warn.

Columns drawn as four loose lines are not found yet.
"""

import math
from dataclasses import dataclass

Point = tuple[float, float]

MIN_SIDE_M = 0.08
MAX_SIDE_M = 1.5
SQUARE_TOL_M = 0.005  # sides and diagonals this close count as equal
SAME_PLACE_M = 0.01  # two shapes this close in place and size are one column drawn twice


@dataclass
class Column:
    id: str
    shape: str  # "rectangle" | "round" | "other"
    centre: Point  # metres
    width_m: float  # longer side, or diameter
    depth_m: float  # shorter side, or diameter
    angle_deg: float  # direction of the width side, 0 to 180; 0 for round
    outline: list[Point]  # corner points; empty for round
    layer: str
    confidence: float
    source: str = "rule"


def find_columns(
    outlines: list[tuple[list[Point], str]],
    circles: list[tuple[Point, float, str]],
    confidence: float = 0.9,
) -> tuple[list[Column], int]:
    """Return the columns in closed outlines and circles (each with its layer),
    and how many shapes were left out for their size."""
    columns: list[Column] = []
    skipped = 0
    for points, layer in outlines:
        column = _from_outline(points, layer, confidence)
        if column is None:
            skipped += 1
        else:
            columns.append(column)
    for centre, radius, layer in circles:
        diameter = 2 * radius
        if not MIN_SIDE_M <= diameter <= MAX_SIDE_M:
            skipped += 1
            continue
        columns.append(Column(
            "", "round", _r(centre), round(diameter, 3), round(diameter, 3), 0.0, [], layer, confidence,
        ))

    unique: list[Column] = []
    for c in columns:
        if not any(
            math.dist(c.centre, u.centre) <= SAME_PLACE_M
            and abs(c.width_m - u.width_m) <= SAME_PLACE_M
            and abs(c.depth_m - u.depth_m) <= SAME_PLACE_M
            for u in unique
        ):
            unique.append(c)

    unique.sort(key=lambda c: (round(c.centre[1], 2), round(c.centre[0], 2)))
    for i, c in enumerate(unique, start=1):
        c.id = f"C{i}"
    return unique, skipped


def _from_outline(points: list[Point], layer: str, confidence: float) -> Column | None:
    if len(points) > 1 and math.dist(points[0], points[-1]) <= 1e-6:
        points = points[:-1]  # closing point repeated
    if len(points) < 3:
        return None

    if _is_rectangle(points):
        a, b, c = points[0], points[1], points[2]
        side1, side2 = math.dist(a, b), math.dist(b, c)
        long_from, long_to = (a, b) if side1 >= side2 else (b, c)
        width, depth = max(side1, side2), min(side1, side2)
        angle = math.degrees(math.atan2(long_to[1] - long_from[1], long_to[0] - long_from[0])) % 180
        if abs(angle - 180) < 1e-6:
            angle = 0.0
        centre = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
        shape = "rectangle"
    else:  # L-shapes, chamfered or curved columns: size of the box around them
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        dx, dy = max(xs) - min(xs), max(ys) - min(ys)
        width, depth = max(dx, dy), min(dx, dy)
        angle = 0.0 if dx >= dy else 90.0
        centre = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
        shape = "other"
        confidence -= 0.2

    if depth < MIN_SIDE_M or width > MAX_SIDE_M:
        return None
    return Column(
        "", shape, _r(centre), round(width, 3), round(depth, 3), round(angle, 2),
        [_r(p) for p in points], layer, round(confidence, 2),
    )


def _is_rectangle(points: list[Point]) -> bool:
    """Four corners, opposite sides equal and both diagonals equal."""
    if len(points) != 4:
        return False
    a, b, c, d = points
    return (
        abs(math.dist(a, b) - math.dist(c, d)) <= SQUARE_TOL_M
        and abs(math.dist(b, c) - math.dist(d, a)) <= SQUARE_TOL_M
        and abs(math.dist(a, c) - math.dist(b, d)) <= SQUARE_TOL_M
    )


def _r(p: Point) -> Point:
    return (round(p[0], 4), round(p[1], 4))
