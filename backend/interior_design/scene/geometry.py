"""Shared geometry for the scene builder: flat-shaded faces, solids, plan helpers.

Everything here is in metres, in scene coordinates: house coordinates (z up)
after the floors have been lined up (see placing.py). The glTF writer turns
them into glTF's y-up axes once, at the end.
"""

import math
from dataclasses import dataclass

Point = tuple[float, float]
Point3 = tuple[float, float, float]
Rect = tuple[float, float, float, float]  # xmin, ymin, xmax, ymax


class Faces:
    """Flat-shaded faces: every polygon gets its own vertices."""

    def __init__(self):
        self.vertices: list[Point3] = []
        self.triangles: list[tuple[int, int, int]] = []

    def polygon(self, points: list[Point3]) -> None:
        """A flat polygon given counter-clockwise as seen from outside."""
        first = len(self.vertices)
        self.vertices += [(round(x, 4), round(y, 4), round(z, 4)) for x, y, z in points]
        for a, b, c in triangulate(_drop_axis(points)):
            self.triangles.append((first + a, first + b, first + c))

    def add(self, other: "Faces") -> None:
        first = len(self.vertices)
        self.vertices += other.vertices
        self.triangles += [(first + a, first + b, first + c) for a, b, c in other.triangles]


@dataclass
class Piece:
    """One named solid of the house, as it goes into house.glb."""

    level: int  # the floor it belongs to
    kind: str  # wall, lintel, sill, window_glass, door, column, glass, floor, slab, roof, stair
    id: str  # the house.json item it was made from, e.g. "R1.W17"; a floor id for slabs
    slot: str  # material slot, e.g. "level:0:wall"; a variant maps each slot to a material
    collide: bool  # a walking visitor bumps into it
    faces: Faces
    part: str = ""  # tells apart several pieces of one item of one kind, e.g. "1" and "2"

    @property
    def name(self) -> str:
        """Node name in house.glb: <floor>/<kind>/<id>, e.g. "L0/wall/W17", "L0/lintel/D2.1"."""
        short = self.id.split(".", 1)[1] if "." in self.id else self.id
        return f"L{self.level}/{self.kind}/{short}" + (f".{self.part}" if self.part else "")

    def extras(self) -> dict:
        """What an engine needs to know about the piece, stored on its glTF node."""
        extras = {"kind": self.kind, "id": self.id, "floor": self.level, "slot": self.slot,
                  "collide": self.collide, "room_ids": []}
        if self.kind in ("wall", "lintel", "sill"):
            # one slot for both sides until rooms have exact outlines (geometry clean-up)
            extras["surfaces"] = {"side_a": self.slot, "side_b": self.slot}
        return extras


def prism(outline: list[Point], z0: float, z1: float) -> Faces:
    """A solid with `outline` as its footprint, from z0 up to z1."""
    if area(outline) < 0:
        outline = outline[::-1]  # counter-clockwise seen from above
    faces = Faces()
    faces.polygon([(x, y, z1) for x, y in outline])
    faces.polygon([(x, y, z0) for x, y in reversed(outline)])
    for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
        faces.polygon([(ax, ay, z0), (bx, by, z0), (bx, by, z1), (ax, ay, z1)])
    return faces


def solid(bottom: list[Point3], top: list[Point3]) -> Faces:
    """A solid between two outlines of the same number of corners, given counter-clockwise
    seen from above: `bottom` and `top` may slope (a stair railing following the flight)."""
    faces = Faces()
    faces.polygon(list(top))
    faces.polygon(list(reversed(bottom)))
    n = len(bottom)
    for i in range(n):
        j = (i + 1) % n
        faces.polygon([bottom[i], bottom[j], top[j], top[i]])
    return faces


def along_band(a: Point, b: Point, t0: float, t1: float, offset: float, thickness: float) -> list[Point]:
    """The rectangle from t0 to t1 along a-b, `thickness` wide, its centre line `offset`
    to the left of a-b. Counter-clockwise."""
    ux, uy = unit(a, b)
    nx, ny = -uy, ux
    lo, hi = offset - thickness / 2, offset + thickness / 2
    pts = [(a[0] + ux * t0 + nx * lo, a[1] + uy * t0 + ny * lo), (a[0] + ux * t1 + nx * lo, a[1] + uy * t1 + ny * lo),
           (a[0] + ux * t1 + nx * hi, a[1] + uy * t1 + ny * hi), (a[0] + ux * t0 + nx * hi, a[1] + uy * t0 + ny * hi)]
    return pts if area(pts) >= 0 else pts[::-1]


def band(a: Point, b: Point, thickness: float) -> list[Point]:
    """The rectangle `thickness` wide around the line a-b."""
    ux, uy = unit(a, b)
    nx, ny = -uy * thickness / 2, ux * thickness / 2
    return [(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny), (b[0] + nx, b[1] + ny), (a[0] + nx, a[1] + ny)]


def without(a: Point, b: Point, taken: list[tuple[Point, Point]]) -> list[tuple[Point, Point]]:
    """The parts of the span a-b not covered by the spans in `taken`."""
    length = math.dist(a, b)
    if length == 0:
        return []
    ux, uy = unit(a, b)
    free = [(0.0, length)]
    for p, q in taken:
        t0, t1 = sorted((dot((p[0] - a[0], p[1] - a[1]), (ux, uy)), dot((q[0] - a[0], q[1] - a[1]), (ux, uy))))
        free = [piece for f0, f1 in free for piece in ((f0, min(f1, t0)), (max(f0, t1), f1)) if piece[1] - piece[0] > 0.01]
    return [((a[0] + ux * f0, a[1] + uy * f0), (a[0] + ux * f1, a[1] + uy * f1)) for f0, f1 in free]


def cut(rect: Rect, holes: list[Rect]) -> list[Rect]:
    """`rect` minus the holes, as a list of smaller rectangles."""
    xs = sorted({rect[0], rect[2], *(min(max(v, rect[0]), rect[2]) for hole in holes for v in (hole[0], hole[2]))})
    ys = sorted({rect[1], rect[3], *(min(max(v, rect[1]), rect[3]) for hole in holes for v in (hole[1], hole[3]))})
    cells = []
    for x0, x1 in zip(xs, xs[1:]):
        for y0, y1 in zip(ys, ys[1:]):
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if not any(hole[0] < cx < hole[2] and hole[1] < cy < hole[3] for hole in holes):
                cells.append((x0, y0, x1, y1))
    return cells


def triangulate(points: list[Point]) -> list[tuple[int, int, int]]:
    """Triangles of a simple polygon (ear clipping), keeping its winding."""
    order = list(range(len(points)))
    sign = 1.0 if area(points) >= 0 else -1.0
    triangles = []
    guard = 0
    while len(order) > 3 and guard < 10000:
        guard += 1
        for n in range(len(order)):
            i, j, k = order[n - 1], order[n], order[(n + 1) % len(order)]
            a, b, c = points[i], points[j], points[k]
            if sign * _cross(a, b, c) <= 1e-12:
                continue  # a reflex corner is not an ear
            if any(_inside(points[m], a, b, c, sign) for m in order if m not in (i, j, k)):
                continue
            triangles.append((i, j, k))
            order.pop(n)
            break
        else:
            break  # a degenerate outline: fan what is left
    for n in range(1, len(order) - 1):
        triangles.append((order[0], order[n], order[n + 1]))
    return triangles


def ray_hit(origin: Point, direction: Point, edge: tuple[Point, Point]) -> float | None:
    """Distance along the ray to the segment, or None if it misses."""
    (ax, ay), (bx, by) = edge
    ex, ey = bx - ax, by - ay
    denom = direction[0] * ey - direction[1] * ex
    if abs(denom) < 1e-12:
        return None
    ox, oy = ax - origin[0], ay - origin[1]
    t = (ox * ey - oy * ex) / denom  # along the ray
    u = (ox * direction[1] - oy * direction[0]) / denom  # along the segment
    return t if t > 0 and 0 <= u <= 1 else None


def area(points: list[Point]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1])) / 2


def unit(a: Point, b: Point) -> Point:
    length = math.dist(a, b) or 1.0
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)


def dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


def rect_of(points: list[Point]) -> Rect:
    return (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points))


def _drop_axis(points: list[Point3]) -> list[Point]:
    """A flat 3D polygon as 2D points, dropping the axis its normal points along
    most, in an order that keeps counter-clockwise as counter-clockwise."""
    nx = ny = nz = 0.0
    for (x0, y0, z0), (x1, y1, z1) in zip(points, points[1:] + points[:1]):
        nx += (y0 - y1) * (z0 + z1)
        ny += (z0 - z1) * (x0 + x1)
        nz += (x0 - x1) * (y0 + y1)
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    if az >= ax and az >= ay:
        return [(x, y) if nz >= 0 else (y, x) for x, y, _ in points]
    if ax >= ay:
        return [(y, z) if nx >= 0 else (z, y) for _, y, z in points]
    return [(z, x) if ny >= 0 else (x, z) for x, _, z in points]


def _cross(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _inside(p: Point, a: Point, b: Point, c: Point, sign: float) -> bool:
    return sign * _cross(a, b, p) > 0 and sign * _cross(b, c, p) > 0 and sign * _cross(c, a, p) > 0
