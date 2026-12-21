"""Where each floor goes in the scene.

Floors are drawn side by side on the sheet. They are stacked by matching
points that repeat on every floor: column centres first, then wall ends. If
neither matches, the drawing box corners are lined up and the floor says so,
for someone to check.

Scene coordinates: metres, z up, origin at the lowest floor's drawing box corner.
"""

from collections import Counter

from interior_design.schema import house as h

from .geometry import Point

MIN_COLUMN_MATCHES = 3  # floors are lined up by columns only if at least this many agree
MIN_WALL_END_MATCHES = 5


class Placed:
    """A floor with where it goes in the scene."""

    def __init__(self, floor: h.Floor, origin: Point, shift: Point, how: str, z: float):
        self.floor, self.origin, self.shift, self.how, self.z = floor, origin, shift, how, z

    @property
    def level(self) -> int:
        return self.floor.level

    @property
    def top(self) -> float:
        """Height of this floor's ceiling."""
        return self.z + self.floor.height_m

    def at(self, p: Point) -> Point:
        """A plan point of this floor, in scene coordinates."""
        return (p[0] - self.origin[0] + self.shift[0], p[1] - self.origin[1] + self.shift[1])


def place_floors(house: h.House, warnings: list[str]) -> list[Placed]:
    """The house's floors, lowest first, each with its place in the scene.
    Floors with no level are left out, with a warning."""
    floors = sorted((f for f in house.architecture.floors if f.level is not None), key=lambda f: f.level)
    for f in house.architecture.floors:
        if f.level is None:
            warnings.append(f"Floor {f.id} has no level and is left out of the scene.")
    if not floors:
        raise ValueError("house.json has no floor with a level; nothing to build")

    origin = (floors[0].box[0], floors[0].box[1])
    placed: list[Placed] = []
    for f in floors:
        if not placed:
            shift, how = (0.0, 0.0), "lowest floor: the reference"
        else:
            shift, how = _line_up(placed[-1], f)
            if "check" in how:
                warnings.append(f"Floor {f.id}: {how}.")
        placed.append(Placed(f, origin, shift, how, f.elevation_m if f.elevation_m is not None else 0.0))
    return placed


def _line_up(below: Placed, floor: h.Floor) -> tuple[Point, str]:
    """The shift that puts `floor` over the placed floor below it."""
    for name, need, points in (
        ("column centres", MIN_COLUMN_MATCHES, lambda f: [c.centre for c in f.columns]),
        ("wall ends", MIN_WALL_END_MATCHES, lambda f: [p for w in f.walls for p in (w.start, w.end)]),
    ):
        a, b = points(below.floor), points(floor)
        votes = Counter((round(q[0] - p[0], 2), round(q[1] - p[1], 2)) for p in a for q in b)
        if not votes:
            continue
        (dx, dy), count = votes.most_common(1)[0]
        if count >= need:
            # exact mean of the pairs that voted for it
            pairs = [(p, q) for p in a for q in b if (round(q[0] - p[0], 2), round(q[1] - p[1], 2)) == (dx, dy)]
            dx = sum(q[0] - p[0] for p, q in pairs) / len(pairs)
            dy = sum(q[1] - p[1] for p, q in pairs) / len(pairs)
            return (below.shift[0] - dx, below.shift[1] - dy), f"{count} matching {name} with floor {below.floor.id}"
    dx, dy = floor.box[0] - below.floor.box[0], floor.box[1] - below.floor.box[1]
    return (below.shift[0] - dx, below.shift[1] - dy), "lined up by drawing box corner (no matching columns or wall ends): check"
