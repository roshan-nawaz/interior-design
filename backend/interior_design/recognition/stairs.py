"""Find stairs on one floor.

Plain code, no AI. In a plan a stair flight is a row of tread lines:
parallel lines of the same length, lined up end to end, at one regular
spacing (the going). Stairs are often not on a layer of their own, so they
are found from this pattern; which lines to look at is decided by the
caller (see floor.py). Everything here is in metres, in the drawing's own
coordinate frame.

How it works:
1. Lines TREAD_MIN_M to TREAD_MAX_M long are possible treads.
2. Treads with the same direction and the same two ends (within ALIGN_M)
   are one stack.
3. In a stack, the going is the most common spacing between neighbours
   that lies in GOING_MIN_M to GOING_MAX_M. A run of lines spaced at the
   going (or 2 or 3 goings, where a tread line is missing or cut by a break
   mark) with at least MIN_TREAD_LINES lines is a flight.
4. Flights close to each other are one stair (two flights with a landing,
   or a U-shaped stair). An "UP" or "DN" label next to it is recorded.

A flight is a rectangle: its width (tread length), its going, its number of
risers along the plan and its walking line from first to last tread line.
Which end is the bottom is not worked out yet, and landings are not drawn
as items. Riser height is not in a plan.
"""

import math
from collections import Counter
from dataclasses import dataclass, field

from .walls import Segment

Point = tuple[float, float]

TREAD_MIN_M = 0.6
TREAD_MAX_M = 2.5
GOING_MIN_M = 0.2
GOING_MAX_M = 0.35
ALIGN_M = 0.02  # tread ends this close are lined up
SAME_ANGLE_RAD = math.radians(1.0)
GOING_TOL_M = 0.015
MAX_SKIPPED = 3  # a gap of up to this many goings still continues the flight
MIN_TREAD_LINES = 4
SAME_STAIR_M = 0.6  # flights this close belong to one stair
LABEL_REACH_M = 1.5  # an UP / DN label this close belongs to the stair

UP_WORDS = {"UP"}
DOWN_WORDS = {"DN", "DOWN"}


@dataclass
class Flight:
    start: Point  # walking line: middle of the first tread line
    end: Point  # middle of the last tread line
    width_m: float  # tread length
    going_m: float  # tread depth
    risers: int  # steps along the flight, counting cut or missing tread lines
    length_m: float
    outline: list[Point]  # the four corners


@dataclass
class Stair:
    id: str
    flights: list[Flight]
    box: tuple[float, float, float, float]  # xmin, ymin, xmax, ymax
    label: str | None  # "up" | "down" | "up and down", from text next to it
    up_at: Point | None  # where the UP text is: the foot of the flight going up from this floor
    down_at: Point | None  # where the DN text is: the head of the flight coming up from below
    layer: str
    confidence: float
    note: str | None = None
    source: str = "rule"
    labels_seen: list[str] = field(default_factory=list)


def find_stairs(
    segments: list[tuple[Segment, str]],
    labels: list[tuple[str, Point]],
    confidence: float = 0.6,
) -> list[Stair]:
    """Return the stairs in (segment, layer) pairs. `labels` are the floor's
    texts with their positions; `confidence` is how sure the caller is that
    the segments come from stair layers."""
    flights = _flights(segments)

    # flights near each other are one stair
    groups: list[list[tuple[Flight, str]]] = []
    for item in flights:
        near = [g for g in groups if any(_box_gap(_box(item[0]), _box(f)) <= SAME_STAIR_M for f, _ in g)]
        if near:
            near[0].append(item)
            for g in near[1:]:
                near[0].extend(g)
                groups.remove(g)
        else:
            groups.append([item])

    stairs = []
    for group in groups:
        boxes = [_box(f) for f, _ in group]
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        at_of: dict[str, Point] = {}  # the nearest label of each kind
        for text, at in labels:
            kind = _direction_word(text)
            gap = _box_gap(box, (*at, *at))
            if kind and gap <= LABEL_REACH_M and (kind not in at_of or gap < _box_gap(box, (*at_of[kind], *at_of[kind]))):
                at_of[kind] = (round(at[0], 4), round(at[1], 4))
        seen = sorted(at_of)
        layers = [layer for _, layer in group]
        stairs.append(Stair(
            id="",
            flights=[f for f, _ in group],
            box=tuple(round(v, 4) for v in box),
            label=" and ".join(seen) or None,
            up_at=at_of.get("up"),
            down_at=at_of.get("down"),
            layer=max(set(layers), key=layers.count),
            # an UP / DN label next to the pattern makes it much more likely a stair
            confidence=round(min(confidence + 0.2, 0.95) if seen else confidence, 2),
            note=None if seen else "regular tread-like lines with no UP / DN label nearby",
            labels_seen=seen,
        ))

    stairs.sort(key=lambda s: (round(s.box[1], 2), round(s.box[0], 2)))
    for i, s in enumerate(stairs, start=1):
        s.id = f"S{i}"
    return stairs


# --------------------------------------------------------------------------- flights


def _flights(segments: list[tuple[Segment, str]]) -> list[tuple[Flight, str]]:
    stacks: list[dict] = []  # each: angle, ux, uy, t0, t1, lines [(offset, layer)]
    for (x1, y1, x2, y2), layer in segments:
        length = math.hypot(x2 - x1, y2 - y1)
        if not TREAD_MIN_M <= length <= TREAD_MAX_M:
            continue
        angle = math.atan2(y2 - y1, x2 - x1) % math.pi
        for stack in stacks:
            diff = abs(angle - stack["angle"])
            if min(diff, math.pi - diff) > SAME_ANGLE_RAD:
                continue
            ux, uy = stack["ux"], stack["uy"]
            ta, tb = sorted((x1 * ux + y1 * uy, x2 * ux + y2 * uy))
            if abs(ta - stack["t0"]) <= ALIGN_M and abs(tb - stack["t1"]) <= ALIGN_M:
                break
        else:
            ux, uy = math.cos(angle), math.sin(angle)
            ta, tb = sorted((x1 * ux + y1 * uy, x2 * ux + y2 * uy))
            stack = {"angle": angle, "ux": ux, "uy": uy, "t0": ta, "t1": tb, "lines": []}
            stacks.append(stack)
        mid = ((x1 + x2) / 2, (y1 + y2) / 2)
        stack["lines"].append((-mid[0] * stack["uy"] + mid[1] * stack["ux"], layer))

    found = []
    for stack in stacks:
        lines: list[tuple[float, str]] = []
        for offset, layer in sorted(stack["lines"]):
            if not lines or offset - lines[-1][0] > 0.005:  # the same line drawn twice counts once
                lines.append((offset, layer))
        gaps = [b[0] - a[0] for a, b in zip(lines, lines[1:])]
        common = Counter(round(g / 0.005) for g in gaps if GOING_MIN_M <= g <= GOING_MAX_M).most_common(1)
        if not common:
            continue
        going = common[0][0] * 0.005

        run = [lines[0]]
        for line, gap in zip(lines[1:], gaps):
            steps = round(gap / going)
            if 1 <= steps <= MAX_SKIPPED and abs(gap - steps * going) <= GOING_TOL_M:
                run.append(line)
                continue
            found += _flight(run, stack, going)
            run = [line]
        found += _flight(run, stack, going)
    return found


def _flight(run: list[tuple[float, str]], stack: dict, going: float) -> list[tuple[Flight, str]]:
    if len(run) < MIN_TREAD_LINES:
        return []
    ux, uy, t0, t1 = stack["ux"], stack["uy"], stack["t0"], stack["t1"]
    first, last = run[0][0], run[-1][0]

    def at(t: float, offset: float) -> Point:
        return (round(ux * t - uy * offset, 4), round(uy * t + ux * offset, 4))

    tm = (t0 + t1) / 2
    layers = [layer for _, layer in run]
    flight = Flight(
        start=at(tm, first),
        end=at(tm, last),
        width_m=round(t1 - t0, 3),
        going_m=round(going, 3),
        risers=round((last - first) / going) + 1,
        length_m=round(last - first, 3),
        outline=[at(t0, first), at(t1, first), at(t1, last), at(t0, last)],
    )
    return [(flight, max(set(layers), key=layers.count))]


# --------------------------------------------------------------------------- helpers


def _direction_word(text: str) -> str | None:
    words = {w.strip(".,:;()") for w in text.upper().split()}
    if len(words) > 3:
        return None  # a sentence that happens to contain "up", not a stair label
    if words & UP_WORDS:
        return "up"
    if words & DOWN_WORDS:
        return "down"
    return None


def _box(f: Flight) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in f.outline], [p[1] for p in f.outline]
    return (min(xs), min(ys), max(xs), max(ys))


def _box_gap(a, b) -> float:
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy)
