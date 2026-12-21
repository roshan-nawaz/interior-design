"""Find glass partitions (shower screens, glazed room dividers) on one floor.

Plain code, no AI. A glass partition is drawn as a thin straight strip: two
faces a few millimetres apart, often broken into panels with small fittings
between them. Picking the glass layers is done by the caller (see floor.py);
everything here is in metres, in the drawing's own coordinate frame.

How it works:
1. Lines of the glass layers that lie on (nearly) the same straight line,
   within SAME_STRIP_M across, are one strip. Tiny lines (fittings, end
   caps) are ignored.
2. Along a strip, pieces closer than JOIN_GAP_M are joined into one run
   (panel joints and hinges leave small breaks).
3. A run at least MIN_LENGTH_M long is a glass partition.

A partition is its centre line (start, end), its length and its drawn
thickness. It is one item even when it has a door panel in it; glass doors
are not told apart yet.
"""

import math
from dataclasses import dataclass

from .walls import Segment

Point = tuple[float, float]

MIN_PIECE_M = 0.03  # shorter lines are fittings or end caps
SAME_STRIP_M = 0.03  # lines this close across are faces of the same strip
SAME_ANGLE_RAD = math.radians(1.0)
JOIN_GAP_M = 0.1  # breaks this small along a strip are panel joints
MIN_LENGTH_M = 0.3


@dataclass
class GlassPartition:
    id: str
    start: Point  # centre line, metres
    end: Point
    length_m: float
    thickness_m: float  # as drawn: distance between the outer faces
    layer: str
    confidence: float
    source: str = "rule"


def find_glass(segments: list[tuple[Segment, str]], confidence: float = 0.9) -> list[GlassPartition]:
    """Return the glass partitions in (segment, layer) pairs from the glass layers."""
    strips: list[dict] = []  # each: angle, ux, uy, offset, pieces [(t0, t1, offset, layer)]
    for (x1, y1, x2, y2), layer in segments:
        if math.hypot(x2 - x1, y2 - y1) < MIN_PIECE_M:
            continue
        angle = math.atan2(y2 - y1, x2 - x1) % math.pi
        mid = ((x1 + x2) / 2, (y1 + y2) / 2)
        for strip in strips:
            diff = abs(angle - strip["angle"])
            if min(diff, math.pi - diff) > SAME_ANGLE_RAD:
                continue
            if abs(-mid[0] * strip["uy"] + mid[1] * strip["ux"] - strip["offset"]) <= SAME_STRIP_M:
                break
        else:
            ux, uy = math.cos(angle), math.sin(angle)
            strip = {"angle": angle, "ux": ux, "uy": uy, "offset": -mid[0] * uy + mid[1] * ux, "pieces": []}
            strips.append(strip)
        ux, uy = strip["ux"], strip["uy"]
        ta, tb = sorted((x1 * ux + y1 * uy, x2 * ux + y2 * uy))
        strip["pieces"].append((ta, tb, -mid[0] * uy + mid[1] * ux, layer))

    found: list[GlassPartition] = []
    for strip in strips:
        run: list[tuple] = []
        for piece in sorted(strip["pieces"]) + [None]:
            if piece is not None and (not run or piece[0] <= max(p[1] for p in run) + JOIN_GAP_M):
                run.append(piece)
                continue
            partition = _partition(run, strip["ux"], strip["uy"], confidence)
            if partition:
                found.append(partition)
            run = [piece] if piece is not None else []

    found.sort(key=lambda g: (round(g.start[1], 2), round(g.start[0], 2)))
    for i, g in enumerate(found, start=1):
        g.id = f"G{i}"
    return found


def _partition(run: list[tuple], ux: float, uy: float, confidence: float) -> GlassPartition | None:
    if not run:
        return None
    t0, t1 = min(p[0] for p in run), max(p[1] for p in run)
    if t1 - t0 < MIN_LENGTH_M:
        return None
    offsets = [p[2] for p in run]
    offset = (min(offsets) + max(offsets)) / 2
    layers = [p[3] for p in run]
    return GlassPartition(
        id="",
        start=(round(ux * t0 - uy * offset, 4), round(uy * t0 + ux * offset, 4)),
        end=(round(ux * t1 - uy * offset, 4), round(uy * t1 + ux * offset, 4)),
        length_m=round(t1 - t0, 3),
        thickness_m=round(max(offsets) - min(offsets), 3),
        layer=max(set(layers), key=layers.count),
        confidence=confidence,
    )
