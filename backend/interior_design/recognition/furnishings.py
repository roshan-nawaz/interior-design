"""Find the furniture and fixtures drawn on one floor.

Plain code, no AI. Furniture (sofas, beds, tables) and fixtures (toilets,
basins, kitchen appliances) are what the architect drew on the furniture
and fixture layers. This step only says where each piece is and how big;
it does not say what an unnamed piece is (that is for the interpreter
agent or a person).

The caller (floor.py) turns the drawing's entities into `Piece`s: one box
per entity, with its layer's kind and the block it was drawn in. Here:
1. Pieces drawn inside the same small block are one item, named after the
   block when the block has a real name ("king size bed"; not AutoCAD's
   automatic names like "A$C8e3fc5f5").
2. Pieces drawn loose (straight in the plan) are grouped when their boxes
   touch: each group is one item with no name.
3. Each item gets the room its centre lies in.

An item is its box (xmin, ymin, xmax, ymax), width along x and depth along
y, in metres, in the drawing's own coordinate frame. A block that holds
other blocks (a bed with pillow blocks) comes out as several items.
"""

import re
from collections import Counter
from dataclasses import dataclass

from .rooms import Room

Box = tuple[float, float, float, float]

TOUCH_M = 0.02  # loose pieces this close are one item
MIN_SIDE_M = 0.15  # a loose group smaller than this on both sides is a stray mark
MIN_THIN_SIDE_M = 0.05  # a loose group thinner than this is a single line, not a piece
MAX_SIDE_M = 6.0  # a block bigger than this is a plan, not a piece of furniture
AUTO_NAME = re.compile(r"^(A\$C[0-9A-Fa-f]+|\*.*)$")  # AutoCAD's automatic block names

NAMED_CONFIDENCE = 0.9
BLOCK_CONFIDENCE = 0.8
LOOSE_CONFIDENCE = 0.6


@dataclass
class Piece:
    box: Box  # metres
    kind: str  # "furniture" | "fixture"
    layer: str
    block: int | None  # which block reference it was drawn in; None if loose
    block_name: str | None


@dataclass
class Furnishing:
    id: str
    kind: str  # "furniture" | "fixture"
    name: str | None  # block name, if it has a real one
    box: Box
    centre: tuple[float, float]
    width_m: float  # along x
    depth_m: float  # along y
    room_id: str | None
    layer: str
    drawn_as: str  # "block" | "loose lines"
    confidence: float
    source: str = "rule"


def find_furnishings(pieces: list[Piece]) -> list[Furnishing]:
    """Return the furniture and fixture items made of `pieces`. Their rooms
    are filled in afterwards by `assign_rooms`, once the rooms are known."""
    by_block: dict[int, list[Piece]] = {}
    loose: list[Piece] = []
    for p in pieces:
        if p.block is None:
            loose.append(p)
        else:
            by_block.setdefault(p.block, []).append(p)

    items: list[Furnishing] = []
    for group in by_block.values():
        box = _union([p.box for p in group])
        if max(box[2] - box[0], box[3] - box[1]) > MAX_SIDE_M:
            loose += group  # a plan-sized block: its pieces are as good as loose
            continue
        name = group[0].block_name
        name = None if name is None or AUTO_NAME.match(name) else name
        items.append(_item(group, box, name, "block", NAMED_CONFIDENCE if name else BLOCK_CONFIDENCE))

    for kind in ("furniture", "fixture"):  # furniture never merges with a fixture
        for group in _touching([p for p in loose if p.kind == kind]):
            box = _union([p.box for p in group])
            width, depth = box[2] - box[0], box[3] - box[1]
            if max(width, depth) < MIN_SIDE_M or max(width, depth) > MAX_SIDE_M or min(width, depth) < MIN_THIN_SIDE_M:
                continue
            items.append(_item(group, box, None, "loose lines", LOOSE_CONFIDENCE))

    items.sort(key=lambda i: (i.kind, round(-i.centre[1], 1), round(i.centre[0], 1)))
    counts: dict[str, int] = {}
    for item in items:
        counts[item.kind] = counts.get(item.kind, 0) + 1
        item.id = f"{'FUR' if item.kind == 'furniture' else 'FIX'}{counts[item.kind]}"
    return items


def assign_rooms(items: list[Furnishing], rooms: list[Room]) -> None:
    """Set each item's room: the room its centre lies in."""
    for item in items:
        item.room_id = _room_of(item.centre, rooms)


def _item(group: list[Piece], box: Box, name: str | None, drawn_as: str, confidence: float) -> Furnishing:
    kinds = Counter(p.kind for p in group)
    layers = Counter(p.layer for p in group)
    return Furnishing(
        id="",
        kind=kinds.most_common(1)[0][0],
        name=name,
        box=tuple(round(v, 4) for v in box),
        centre=(round((box[0] + box[2]) / 2, 4), round((box[1] + box[3]) / 2, 4)),
        width_m=round(box[2] - box[0], 3),
        depth_m=round(box[3] - box[1], 3),
        room_id=None,
        layer=layers.most_common(1)[0][0],
        drawn_as=drawn_as,
        confidence=confidence,
    )


def _touching(pieces: list[Piece]) -> list[list[Piece]]:
    """Group pieces whose boxes touch or overlap (within TOUCH_M), chains included."""
    parent = list(range(len(pieces)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(pieces)), key=lambda i: pieces[i].box[0])
    for n, i in enumerate(order):
        a = pieces[i].box
        for j in order[n + 1:]:
            b = pieces[j].box
            if b[0] > a[2] + TOUCH_M:
                break  # sorted by left edge: nothing further right can touch
            if a[1] - TOUCH_M <= b[3] and b[1] - TOUCH_M <= a[3]:
                parent[root(i)] = root(j)
    groups: dict[int, list[Piece]] = {}
    for i, p in enumerate(pieces):
        groups.setdefault(root(i), []).append(p)
    return list(groups.values())


def _room_of(point: tuple[float, float], rooms: list[Room]) -> str | None:
    """The room whose box holds the point (the smallest, if several). In an
    open-plan space shared by several labels, the one whose label is nearest."""
    holding = [
        r for r in rooms
        if r.box and r.box[0] <= point[0] <= r.box[2] and r.box[1] <= point[1] <= r.box[3]
    ]
    if not holding:
        return None
    inside = [r for r in holding if _in_strips(point, r)] or holding  # the box of an L-shaped room holds more than the room
    area = min(r.area_m2 for r in inside)
    nearest = min(
        (r for r in inside if r.area_m2 == area),
        key=lambda r: (r.label_at[0] - point[0]) ** 2 + (r.label_at[1] - point[1]) ** 2 if r.label_at else 0.0,
    )
    return nearest.id


def _in_strips(point: tuple[float, float], room: Room) -> bool:
    return any(x0 <= point[0] <= x1 and y0 <= point[1] <= y1 for x0, y0, x1, y1 in room.strips)


def _union(boxes: list[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
