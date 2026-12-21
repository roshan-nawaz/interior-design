"""Find rooms on one floor: the space around each room label.

Plain code, no AI. Works on what was already found (walls, openings,
columns), the raw wall-layer lines and the floor's text labels, all in
metres, in the drawing's own coordinate frame.

How it works:
1. Room labels. A text with a size in it ("LIVING 5015x4360") or with a
   room word in it ("TOILET") is a room label; its name is the text without
   the size.
2. Barriers. The floor is laid on a fine grid (CELL_M). Walls (each end
   stretched a little so corners close), doors, windows and plain gaps,
   columns and the raw wall-layer lines are marked as blocked cells.
3. Fill. From each label the free space is filled outwards until it hits
   barriers: that is the room. Its box, width, depth and area are measured
   from the filled cells. The fill cannot squeeze through a gap narrower
   than CLOSE_GAPS_M[0], so small breaks in the barriers (an unfound wall
   end, an open corner) do not matter.
4. Checks. A fill that runs off the edge of the floor has leaked: it is
   tried again closing wider gaps (the next values of CLOSE_GAPS_M), and the
   room then says how wide a gap had to be closed. If it still leaks, the
   room is not enclosed and is reported without a size. A size close to the
   one written in the label raises the confidence. Two labels in one filled
   space (open plan) share it and say so.
5. Open areas. A labelled space that walls do not close (balcony, sit-out,
   verandah) is filled once more with every other drawn line as a barrier
   too (railings, slab edges, steps). If that closes it at a size in keeping
   with its label, it is reported as an open area: it has a box and a size
   but `enclosed` stays False. The same is done around furniture that lies
   in no room (a chair on an unlabelled balcony): that gives an open area
   with no name.
6. Enclosed spaces left over with no label (shafts, ducts, unnamed rooms)
   are reported without a name.

Sizes here are read off the grid, so they are good to about one cell
(CELL_M). They are for naming and checking; exact room outlines come from
geometry clean-up, once wall corners are joined.
"""

import math
import re
from dataclasses import dataclass, field

from .columns import Column
from .openings import Opening
from .walls import Segment, Wall

Point = tuple[float, float]

CELL_M = 0.025
MARGIN_M = 0.6  # free band around the floor box; a fill reaching its edge has leaked out
# The fill cannot pass gaps narrower than the first value. If it leaks, the
# next values are tried in turn.
CLOSE_GAPS_M = (0.4, 0.7, 1.0)
CORNER_STRETCH_M = 0.3  # walls are stretched at most this far at each end to close corners
SIZE_MATCH_M = 0.1  # measured and written sizes this close agree
LABEL_SEARCH_M = 0.5  # a label sitting on a wall looks this far for free space
OPEN_AREA_MAX_RATIO = 2.0  # an open area may be at most this many times its label's area
OPEN_AREA_MAX_M2 = 40.0  # and at most this big when its label has no size
MIN_UNNAMED_M2 = 1.0  # smaller unlabelled spaces are wall cavities, not rooms

SIZE_PATTERN = re.compile(r"(\d{3,5})\s*[xX×]\s*(\d{3,5})")
ROOM_WORDS = (
    "ROOM", "BED", "TOILET", "BATH", "WASH", "KITCHEN", "PANTRY", "LIVING", "DINING", "HALL", "FOYER",
    "LOBBY", "LOUNGE", "FAMILY", "BALCONY", "TERRACE", "UTILITY", "STORE", "POOJA", "PUJA", "STUDY",
    "OFFICE", "CLOSET", "WARDROBE", "DRESS", "PORCH", "SIT-OUT", "SITOUT", "VERANDAH", "VERANDA",
    "LIFT", "GARAGE", "PARKING", "PASSAGE", "CORRIDOR", "STAIR",
)


@dataclass
class Room:
    id: str
    name: str | None  # from the label; None for an unlabelled space
    label_at: Point | None
    label_size_m: tuple[float, float] | None  # the size written in the label
    enclosed: bool  # True: closed off by walls and openings. False with a box: an open area (see module text)
    box: tuple[float, float, float, float] | None  # xmin, ymin, xmax, ymax
    width_m: float | None  # along x
    depth_m: float | None  # along y
    area_m2: float | None
    shares_space_with: list[str] = field(default_factory=list)  # other rooms in the same open space
    confidence: float = 0.0
    note: str | None = None
    source: str = "rule"
    # the filled space as (x0, y0, x1, y1) strips, for the review drawing; not saved to JSON
    strips: list[tuple[float, float, float, float]] = field(default_factory=list, repr=False)


def find_rooms(
    box: tuple[float, float, float, float],
    walls: list[Wall],
    openings: list[Opening],
    columns: list[Column],
    wall_lines: list[Segment],
    labels: list[tuple[str, Point]],
    unit_to_m: float,
    other_lines: list[Segment] = (),
    furniture_at: list[Point] = (),
) -> list[Room]:
    """Return the rooms inside the floor `box`. `unit_to_m` converts the sizes
    written in labels (drawing units) to metres. `other_lines` are the floor's
    other drawn lines, used only to bound open areas that walls do not close.
    `furniture_at` are the centres of furniture and fixtures: one lying in no
    room gets an open area looked for around it."""
    grid = _Grid(box)
    for w in walls:
        stretch = min(w.thickness_m, CORNER_STRETCH_M)
        grid.block_band(w.start, w.end, w.thickness_m, stretch)
    for o in openings:
        grid.block_band(o.start, o.end, o.wall_thickness_m or 0.1, 0.0)
    for c in columns:
        if c.outline:
            grid.block_polygon(c.outline)
        else:
            grid.block_circle(c.centre, c.width_m / 2)
    for x1, y1, x2, y2 in wall_lines:
        grid.block_line((x1, y1), (x2, y2))

    grid.measure_clearance()

    blocked = bytearray(grid.cells)  # the barriers alone, for the open-area pass
    rooms: list[Room] = []
    not_closed: list[Room] = []
    fill_of_room: dict[int, int] = {}  # id(room) -> number of the fill it sits in
    for text, at in labels:
        parsed = _room_label(text, unit_to_m)
        if parsed is None or not grid.inside(at):
            continue
        name, label_size = parsed
        room = Room("", name, (round(at[0], 4), round(at[1], 4)), label_size, False, None, None, None, None)
        rooms.append(room)
        fill = closed_gap = None
        for gap in CLOSE_GAPS_M:
            fill = grid.fill_from(at, gap)
            if fill is not None and not fill.leaked:
                closed_gap = gap
                break
        if fill is None or fill.leaked:
            room.confidence = 0.3
            room.note = (
                f"not enclosed: the space runs off the floor even with gaps up to {CLOSE_GAPS_M[-1]} m closed; "
                "a wall or opening is missing, or it is an outdoor space"
            )
            not_closed.append(room)
            continue
        if any(
            fill_of_room.get(id(o)) == fill.number and o.name == name and o.label_size_m == label_size
            for o in rooms
        ):
            rooms.remove(room)  # the same label written twice in one room
            continue
        _measure(room, fill)
        fill_of_room[id(room)] = fill.number
        if closed_gap != CLOSE_GAPS_M[0]:
            room.confidence = round(room.confidence - 0.2, 2)
            room.note = "; ".join(filter(None, [
                room.note, f"a gap up to {closed_gap} m wide with no door or window found had to be closed",
            ]))

    if other_lines:
        stray = [p for p in furniture_at if grid.inside(p) and not grid.filled(p)]
        if not_closed or stray:
            rooms += _open_areas(not_closed, stray, box, blocked, other_lines, fill_of_room)

    for fill in grid.fill_rest():
        if fill.leaked or fill.cells * CELL_M * CELL_M < MIN_UNNAMED_M2:
            continue
        room = Room("", None, None, None, False, None, None, None, None)
        _measure(room, fill)
        room.confidence, room.note = 0.5, "enclosed space with no label (shaft, duct or unnamed room)"
        rooms.append(room)

    rooms.sort(key=lambda r: (r.name is None, -(r.box[3] if r.box else 0), r.box[0] if r.box else 0))
    for i, r in enumerate(rooms, start=1):
        r.id = f"RM{i}"
    for r in rooms:
        number = fill_of_room.get(id(r))
        r.shares_space_with = [
            o.id for o in rooms if o is not r and number is not None and fill_of_room.get(id(o)) == number
        ]
        if r.shares_space_with and r.enclosed:
            r.confidence = min(r.confidence, 0.6)
            r.note = "; ".join(filter(None, [r.note, "open plan: the space is shared, so the size is of the whole space"]))
    return rooms


def _open_areas(
    rooms: list[Room], stray: list[Point], box, blocked: bytearray, other_lines: list[Segment],
    fill_of_room: dict[int, int],
) -> list[Room]:
    """Give each room that walls do not close a box, if the other drawn lines
    close it. Returns new, unnamed open areas found around `stray` furniture."""
    grid = _Grid(box)
    grid.cells = bytearray(blocked)
    for x1, y1, x2, y2 in other_lines:
        grid.block_line((x1, y1), (x2, y2))
    grid.measure_clearance()
    for room in rooms:
        fill = grid.fill_from(room.label_at, CLOSE_GAPS_M[0])
        if fill is None or fill.leaked:
            continue
        area = fill.cells * CELL_M * CELL_M
        limit = (
            OPEN_AREA_MAX_RATIO * room.label_size_m[0] * room.label_size_m[1]
            if room.label_size_m else OPEN_AREA_MAX_M2
        )
        if area > limit:
            continue  # closed only by far-away lines: not this area's own edge
        room.strips = fill.strips
        room.box = tuple(round(v, 3) for v in fill.box)
        room.width_m = round(fill.box[2] - fill.box[0], 3)
        room.depth_m = round(fill.box[3] - fill.box[1], 3)
        room.area_m2 = round(area, 2)
        room.confidence = 0.5
        room.note = "open area: bounded by other drawn lines (railing, slab edge, step), not by walls"
        fill_of_room[id(room)] = -fill.number  # negative: a fill of the open-area pass

    found = []
    for p in stray:
        if grid.filled(p):
            continue  # already inside an open area
        fill = grid.fill_from(p, CLOSE_GAPS_M[0])
        if fill is None or fill.leaked or grid.filled_by(p) != fill.number:
            continue
        area = fill.cells * CELL_M * CELL_M
        if not MIN_UNNAMED_M2 <= area <= OPEN_AREA_MAX_M2:
            continue
        room = Room("", None, None, None, False, None, None, None, None)
        room.strips = fill.strips
        room.box = tuple(round(v, 3) for v in fill.box)
        room.width_m = round(fill.box[2] - fill.box[0], 3)
        room.depth_m = round(fill.box[3] - fill.box[1], 3)
        room.area_m2 = round(area, 2)
        room.confidence = 0.4
        room.note = "open area with no label, found around furniture drawn outside the rooms"
        found.append(room)
    return found


def _room_label(text: str, unit_to_m: float) -> tuple[str | None, tuple[float, float] | None] | None:
    """(name, written size in metres) if the text is a room label, else None."""
    size = SIZE_PATTERN.search(text)
    name = " ".join(SIZE_PATTERN.sub(" ", text).split()) or None
    if size:
        return name, (round(int(size.group(1)) * unit_to_m, 3), round(int(size.group(2)) * unit_to_m, 3))
    if name and len(name) <= 40 and any(word in name.upper() for word in ROOM_WORDS):
        return name, None
    return None


def _measure(room: Room, fill: "_Fill") -> None:
    room.strips = fill.strips
    room.enclosed = True
    room.box = tuple(round(v, 3) for v in fill.box)
    room.width_m = round(fill.box[2] - fill.box[0], 3)
    room.depth_m = round(fill.box[3] - fill.box[1], 3)
    room.area_m2 = round(fill.cells * CELL_M * CELL_M, 2)
    if room.label_size_m is None:
        room.confidence = 0.7
        return
    measured, written = sorted((room.width_m, room.depth_m)), sorted(room.label_size_m)
    if all(abs(m - w) <= SIZE_MATCH_M for m, w in zip(measured, written)):
        room.confidence = 0.9
    else:
        room.confidence = 0.6
        room.note = "measured size differs from the size written in the label"


# --------------------------------------------------------------------------- grid


@dataclass
class _Fill:
    number: int
    cells: int
    leaked: bool
    box: tuple[float, float, float, float]
    strips: list[tuple[float, float, float, float]]


class _Grid:
    """The floor as cells: free or blocked, and which fill took each free cell."""

    def __init__(self, box: tuple[float, float, float, float]):
        self.x0, self.y0 = box[0] - MARGIN_M, box[1] - MARGIN_M
        self.cols = math.ceil((box[2] - box[0] + 2 * MARGIN_M) / CELL_M)
        self.rows = math.ceil((box[3] - box[1] + 2 * MARGIN_M) / CELL_M)
        self.cells = bytearray(self.cols * self.rows)
        self.fill_of = [0] * (self.cols * self.rows)  # fill number of each filled cell
        self.done: dict[int, _Fill] = {}

    def inside(self, p: Point) -> bool:
        c, r = self._cell(p)
        return 0 <= c < self.cols and 0 <= r < self.rows

    def filled_by(self, p: Point) -> int:
        """Number of the fill that took the cell at `p` (0 if none)."""
        c, r = self._cell(p)
        return self.fill_of[r * self.cols + c] if 0 <= c < self.cols and 0 <= r < self.rows else 0

    def filled(self, p: Point) -> bool:
        return self.filled_by(p) != 0

    def _cell(self, p: Point) -> tuple[int, int]:
        return int((p[0] - self.x0) / CELL_M), int((p[1] - self.y0) / CELL_M)

    # ---- barriers

    def block_band(self, a: Point, b: Point, thickness: float, stretch: float) -> None:
        length = math.dist(a, b)
        if length == 0:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        half = thickness / 2 + CELL_M / 2  # half a cell wider, so thin seams do not leak
        a = (a[0] - ux * stretch, a[1] - uy * stretch)
        b = (b[0] + ux * stretch, b[1] + uy * stretch)
        nx, ny = -uy * half, ux * half
        self.block_polygon([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])

    def block_polygon(self, points: list[Point]) -> None:
        c0, r0 = self._cell((min(p[0] for p in points), min(p[1] for p in points)))
        c1, r1 = self._cell((max(p[0] for p in points), max(p[1] for p in points)))
        edges = list(zip(points, points[1:] + points[:1]))
        for r in range(max(r0, 0), min(r1, self.rows - 1) + 1):
            y = self.y0 + (r + 0.5) * CELL_M
            crossings = sorted(
                x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                for (x1, y1), (x2, y2) in edges
                if (y1 <= y < y2) or (y2 <= y < y1)
            )
            for xa, xb in zip(crossings[::2], crossings[1::2]):
                ca = max(math.ceil((xa - self.x0) / CELL_M - 0.5), max(c0, 0))
                cb = min(math.floor((xb - self.x0) / CELL_M - 0.5), min(c1, self.cols - 1))
                if cb >= ca:
                    start = r * self.cols + ca
                    self.cells[start:start + cb - ca + 1] = b"\x01" * (cb - ca + 1)

    def block_circle(self, centre: Point, radius: float) -> None:
        steps = 24
        self.block_polygon([
            (centre[0] + radius * math.cos(2 * math.pi * i / steps), centre[1] + radius * math.sin(2 * math.pi * i / steps))
            for i in range(steps)
        ])

    def block_line(self, a: Point, b: Point) -> None:
        steps = max(1, math.ceil(math.dist(a, b) / (CELL_M / 2)))
        for i in range(steps + 1):
            c, r = self._cell((a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps))
            if 0 <= c < self.cols and 0 <= r < self.rows:
                self.cells[r * self.cols + c] = 1

    # ---- filling

    def measure_clearance(self) -> None:
        """For every cell, how many cells away the nearest blocked cell is
        (counting diagonal steps as one), up to 255. Call after all blocking."""
        cols, rows = self.cols, self.rows
        d = bytearray(b"\xff" * (cols * rows))
        for i, v in enumerate(self.cells):
            if v:
                d[i] = 0
        for r in range(rows):  # top-left to bottom-right
            base = r * cols
            for c in range(cols):
                i = base + c
                v = d[i]
                if v == 0:
                    continue
                if c and d[i - 1] + 1 < v:
                    v = d[i - 1] + 1
                if r:
                    up = i - cols
                    if d[up] + 1 < v:
                        v = d[up] + 1
                    if c and d[up - 1] + 1 < v:
                        v = d[up - 1] + 1
                    if c < cols - 1 and d[up + 1] + 1 < v:
                        v = d[up + 1] + 1
                d[i] = v
        for r in range(rows - 1, -1, -1):  # and back
            base = r * cols
            for c in range(cols - 1, -1, -1):
                i = base + c
                v = d[i]
                if v == 0:
                    continue
                if c < cols - 1 and d[i + 1] + 1 < v:
                    v = d[i + 1] + 1
                if r < rows - 1:
                    down = i + cols
                    if d[down] + 1 < v:
                        v = d[down] + 1
                    if c < cols - 1 and d[down + 1] + 1 < v:
                        v = d[down + 1] + 1
                    if c and d[down - 1] + 1 < v:
                        v = d[down - 1] + 1
                d[i] = v
        self.clearance = d
        self.leaks: dict[int, bytearray] = {}  # reach -> cells known to leak at that reach

    def fill_from(self, p: Point, gap: float) -> _Fill | None:
        """The fill of the free space at `p` (or next to it), not passing gaps
        narrower than `gap`. None if there is no such space near `p`."""
        reach = max(1, round(gap / 2 / CELL_M))
        c, r = self._cell(p)
        search = int(LABEL_SEARCH_M / CELL_M) + reach
        for d in range(search + 1):  # rings of growing size around the label
            for dc in range(-d, d + 1):
                for dr in range(-d, d + 1):
                    if max(abs(dc), abs(dr)) != d:
                        continue
                    cc, rr = c + dc, r + dr
                    if 0 <= cc < self.cols and 0 <= rr < self.rows and self.clearance[rr * self.cols + cc] > reach:
                        return self._fill(rr * self.cols + cc, reach)
        return None

    def fill_rest(self) -> list[_Fill]:
        """Fills of every free space no fill has taken yet."""
        reach = max(1, round(CLOSE_GAPS_M[0] / 2 / CELL_M))
        leaks = self.leaks.setdefault(reach, bytearray(len(self.cells)))
        out = []
        for i in range(len(self.cells)):
            if self.clearance[i] > reach and self.fill_of[i] == 0 and not leaks[i]:
                out.append(self._fill(i, reach))
        return out

    def _fill(self, start: int, reach: int) -> _Fill:
        cols, rows, clearance, fill_of = self.cols, self.rows, self.clearance, self.fill_of
        leaks = self.leaks.setdefault(reach, bytearray(len(self.cells)))
        if fill_of[start]:
            return self.done[fill_of[start]]
        if leaks[start]:
            return _Fill(0, 0, True, (0, 0, 0, 0), [])

        # 1. flood the cells that are more than `reach` away from any barrier
        number = len(self.done) + 1
        stack = [start]
        fill_of[start] = number
        taken = []
        leaked = False
        while stack:
            i = stack.pop()
            taken.append(i)
            r, c = divmod(i, cols)
            if r == 0 or c == 0 or r == rows - 1 or c == cols - 1:
                leaked = True
                continue
            for j in (i - 1, i + 1, i - cols, i + cols):
                if fill_of[j] == 0 and clearance[j] > reach:
                    fill_of[j] = number
                    stack.append(j)
        if leaked:
            for i in taken:
                fill_of[i] = 0
                leaks[i] = 1
            return _Fill(0, 0, True, (0, 0, 0, 0), [])

        # 2. grow back by `reach` cells, up to the barriers
        edge = taken
        for _ in range(reach):
            grown = []
            for i in edge:
                for j in (i - 1, i + 1, i - cols, i + cols, i - cols - 1, i - cols + 1, i + cols - 1, i + cols + 1):
                    if fill_of[j] == 0 and clearance[j] > 0:
                        fill_of[j] = number
                        grown.append(j)
            taken += grown
            edge = grown

        taken.sort()
        strips = []
        run_start = prev = taken[0]
        for i in taken[1:] + [-1]:
            if i == prev + 1 and i // cols == prev // cols:
                prev = i
                continue
            r, c0 = divmod(run_start, cols)
            c1 = prev % cols
            strips.append((
                self.x0 + c0 * CELL_M, self.y0 + r * CELL_M,
                self.x0 + (c1 + 1) * CELL_M, self.y0 + (r + 1) * CELL_M,
            ))
            run_start = prev = i
        box = (
            min(s[0] for s in strips), min(s[1] for s in strips),
            max(s[2] for s in strips), max(s[3] for s in strips),
        )
        fill = _Fill(number, len(taken), False, box, strips)
        self.done[number] = fill
        return fill
