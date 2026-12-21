"""Split a drawing into separate regions (floor plans, title blocks, notes)
and guess which floor each plan is.

Generic: nothing here depends on one drawing's layer or block names.
Regions are found from geometry only (what touches what). Floor levels
are only *guessed* from text ("ground floor", "level 2", "FF", ...) and
must be confirmed by the architect on the confirm screen.

How it works:
1. Group modelspace items that touch or overlap -> sheets.
2. In each sheet, set aside the frame (border rectangles, long border
   lines) and group again -> regions (plans, title blocks, notes, logos).
3. A region with enough real geometry is a "plan"; the rest are "other".
4. Guess each plan's level from its block name, text inside or near it,
   or the sheet title.

A block reference (INSERT) is kept as one item, unless the block itself
holds several separate plans; then it is opened up and split too.
"""

import re
from collections import Counter
from dataclasses import dataclass, field

from ezdxf import bbox, disassemble

Box = tuple[float, float, float, float]  # xmin, ymin, xmax, ymax (drawing units)

# Thresholds in metres; converted to drawing units with the drawing's scale.
SHEET_GAP_M = 0.1  # items closer than this belong to the same sheet
REGION_GAP_M = 0.3  # items closer than this belong to the same region
MIN_PLAN_SIDE_M = 2.0  # a plan is at least this big on both sides
NEAR_TEXT_M = 3.0  # titles up to this far outside a plan still count for it
MIN_PLAN_SHARE = 0.05  # a plan has at least 5% of the geometry of the biggest one
FRAME_AREA_SHARE = 0.5  # a shape covering half the sheet or more may be a frame
FRAME_LINE_SHARE = 0.7  # a line this long relative to the sheet may be a border

TEXT_TYPES = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"}
NON_GEOMETRY = TEXT_TYPES | {"IMAGE", "DIMENSION", "LEADER", "MULTILEADER", "POINT", "VIEWPORT"}
FRAME_TYPES = {"LWPOLYLINE", "POLYLINE", "HATCH", "SOLID", "LINE"}


@dataclass
class Region:
    id: str
    kind: str  # "plan" | "other"
    sheet: int  # which sheet (group of touching items) it is on
    box_min: tuple[float, float]  # drawing units
    box_max: tuple[float, float]
    size_m: tuple[float, float]
    geometry_count: int  # lines, arcs, polylines, ... after opening blocks
    layer_counts: dict[str, int]
    block_names: list[str]  # blocks placed directly in this region
    texts: list[str]
    level: int | None = None  # guessed floor: 0 = ground, 1 = first, -1 = basement
    level_label: str | None = None  # e.g. "ground floor", "terrace"
    level_source: str | None = None  # where the guess came from, for the architect

    def contains(self, x: float, y: float) -> bool:
        return self.box_min[0] <= x <= self.box_max[0] and self.box_min[1] <= y <= self.box_max[1]


@dataclass
class _Group:
    box: Box
    items: list = field(default_factory=list)  # (entity, box)


# --------------------------------------------------------------------------- public


def split_regions(msp, to_metres: float | None) -> tuple[list[Region], list[str]]:
    """Return the regions of a modelspace and any warnings."""
    warnings: list[str] = []
    if to_metres is None:
        to_metres = 0.001
        warnings.append("Units unknown; region splitting assumed millimetres.")
    unit = 1.0 / to_metres  # drawing units per metre

    items = _items(list(msp), unit)
    if not items:
        return [], warnings

    sheets = sorted(_cluster(items, SHEET_GAP_M * unit), key=lambda g: (g.box[0], -g.box[3]))
    regions: list[Region] = []
    for sheet_no, sheet in enumerate(sheets, start=1):
        regions += _regions_in_sheet(sheet, sheet_no, unit, to_metres)

    _mark_plans(regions)
    regions.sort(key=lambda r: (r.sheet, r.kind != "plan", r.box_min[0], -r.box_max[1]))
    for i, r in enumerate(regions, start=1):
        r.id = f"R{i}"
    _guess_levels(regions, unit)

    warnings += _level_warnings(regions)
    return regions, warnings


def entities_in(msp, region: Region):
    """Yield the (block-expanded) entities whose centre lies inside `region`.

    For later steps: pick out one floor's geometry using the region box.
    """
    cache = bbox.Cache()
    for e in disassemble.recursive_decompose(msp):
        b = bbox.extents([e], fast=True, cache=cache)
        if b.has_data and region.contains(b.center.x, b.center.y):
            yield e


# --------------------------------------------------------------------------- grouping


def _items(entities, unit: float) -> list:
    """Entities with their boxes; opens blocks that contain several plans."""
    out = []
    for e, box in _with_boxes(entities):
        if e.dxftype() == "INSERT" and _is_container(e, box, unit):
            out += _items(list(e.virtual_entities()), unit)
        else:
            out.append((e, box))
    return out


def _with_boxes(entities):
    cache = bbox.Cache()
    for e in entities:
        b = bbox.extents([e], fast=True, cache=cache)
        if b.has_data:
            yield e, (b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y)


def _is_container(insert, box: Box, unit: float) -> bool:
    """True if a block reference holds two or more separate plans."""
    if min(box[2] - box[0], box[3] - box[1]) < 2 * MIN_PLAN_SIDE_M * unit:
        return False
    groups = _cluster(list(_with_boxes(insert.virtual_entities())), REGION_GAP_M * unit)
    counts = [_geometry_count(g.items) for g in groups if _big_enough(g.box, unit)]
    if len(counts) < 2:
        return False
    biggest = max(counts)
    return sum(c >= MIN_PLAN_SHARE * biggest for c in counts) >= 2


def _cluster(items, gap: float) -> list[_Group]:
    """Group items whose boxes touch or overlap (within `gap`).

    Compares group boxes, not single items, so things inside a room join
    the walls around them. Repeats until no more groups merge.
    """
    groups = [_Group(box, [(e, box)]) for e, box in items]
    while True:
        merged: list[_Group] = []
        for g in sorted(groups, key=lambda g: g.box[0]):
            hits = [m for m in merged if _near(m.box, g.box, gap)]
            if not hits:
                merged.append(g)
                continue
            first = hits[0]
            first.box = _union(first.box, g.box)
            first.items += g.items
            for m in hits[1:]:
                first.box = _union(first.box, m.box)
                first.items += m.items
                merged.remove(m)
        if len(merged) == len(groups):
            return merged
        groups = merged


def _regions_in_sheet(sheet: _Group, sheet_no: int, unit: float, to_metres: float) -> list[Region]:
    """Split one sheet into regions, setting its frame aside.

    A big rectangle or long line could be a sheet border or a plan's own
    outer wall. Each candidate is removed (largest first) only if that does
    not break a plan apart: removing a real border leaves the plans whole,
    removing an outer wall scatters the plan into small pieces.
    """
    gap = REGION_GAP_M * unit
    candidates = [it for it in sheet.items if _is_frame_part(it, sheet.box)]
    candidates.sort(key=lambda it: (it[1][2] - it[1][0]) * (it[1][3] - it[1][1]), reverse=True)

    inside = list(sheet.items)
    groups = [sheet]
    frame = []
    for cand in candidates:
        trial = [it for it in inside if it is not cand]
        trial_groups = _cluster(trial, gap)
        if _count_big(trial_groups, unit) >= _count_big(groups, unit):
            inside, groups = trial, trial_groups
            frame.append(cand)

    # A removed shape that touches exactly one region belongs to it
    # (e.g. one outer wall line of a plan with no sheet border). Give it back.
    for it in frame:
        touching = [g for g in groups if _near(g.box, it[1], 0)]
        if len(touching) == 1:
            touching[0].items.append(it)
            touching[0].box = _union(touching[0].box, it[1])

    return [_region(g, sheet_no, to_metres) for g in groups]


def _is_frame_part(item, sheet_box: Box) -> bool:
    e, box = item
    if e.dxftype() not in FRAME_TYPES:
        return False
    sw, sh = sheet_box[2] - sheet_box[0], sheet_box[3] - sheet_box[1]
    w, h = box[2] - box[0], box[3] - box[1]
    if sw <= 0 or sh <= 0:
        return False
    if e.dxftype() == "LINE":
        return w >= FRAME_LINE_SHARE * sw or h >= FRAME_LINE_SHARE * sh
    return (w * h) >= FRAME_AREA_SHARE * (sw * sh)


def _region(group: _Group, sheet_no: int, to_metres: float) -> Region:
    entities = list(disassemble.recursive_decompose(e for e, _ in group.items))
    box = group.box
    return Region(
        id="",
        kind="other",
        sheet=sheet_no,
        box_min=(round(box[0], 3), round(box[1], 3)),
        box_max=(round(box[2], 3), round(box[3], 3)),
        size_m=(round((box[2] - box[0]) * to_metres, 3), round((box[3] - box[1]) * to_metres, 3)),
        geometry_count=sum(e.dxftype() not in NON_GEOMETRY for e in entities),
        layer_counts=dict(Counter(e.dxf.layer for e in entities if e.dxf.hasattr("layer")).most_common()),
        block_names=sorted({e.dxf.name for e, _ in group.items if e.dxftype() == "INSERT"}),
        texts=[t for t in (_text_of(e) for e in entities) if t],
    )


def _mark_plans(regions: list[Region]) -> None:
    """A plan is big on both sides and has a fair share of the geometry."""
    if not regions:
        return
    biggest = max(r.geometry_count for r in regions)
    for r in regions:
        if (
            min(r.size_m) >= MIN_PLAN_SIDE_M
            and r.geometry_count >= MIN_PLAN_SHARE * biggest
            and r.geometry_count > len(r.texts)
        ):
            r.kind = "plan"


# --------------------------------------------------------------------------- level guessing

_ORDINAL_WORDS = {
    "ground": 0, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
}
_ABBREVIATIONS = {"g": 0, "f": 1, "s": 2, "t": 3}  # GF, FF, SF, TF

# (regex, strength, function(match) -> (level, label)). Full words are
# stronger evidence than abbreviations.
_LEVEL_PATTERNS = [
    (re.compile(r"\bbasement(?:\s*-?\s*(\d+))?\b", re.I), 2,
     lambda m: (-int(m.group(1) or 1), "basement")),
    (re.compile(r"\b(" + "|".join(_ORDINAL_WORDS) + r")\s+floor\b", re.I), 2,
     lambda m: (_ORDINAL_WORDS[m.group(1).lower()], f"{m.group(1).lower()} floor")),
    (re.compile(r"\b(\d+)\s*(?:st|nd|rd|th)\s+floor\b", re.I), 2,
     lambda m: (int(m.group(1)), f"floor {m.group(1)}")),
    (re.compile(r"\b(?:floor|level)\s*-?\s*(\d+)\b", re.I), 2,
     lambda m: (int(m.group(1)), f"level {m.group(1)}")),
    (re.compile(r"\bstilt\b", re.I), 2, lambda m: (0, "stilt")),
    (re.compile(r"\b(?:terrace|roof)\b", re.I), 1, lambda m: (None, "terrace")),
    (re.compile(r"\b([gfst])\.?\s?f\b", re.I), 1,
     lambda m: (_ABBREVIATIONS[m.group(1).lower()], f"{m.group(1).upper()}F")),
]

_SOURCE_BONUS = {"block name": 1.0, "text near plan": 1.0, "text in plan": 0.5, "sheet text": 0.0}


def _guess_levels(regions: list[Region], unit: float) -> None:
    """Guess the level of each plan from names and text in, near or around it."""
    plans = [r for r in regions if r.kind == "plan"]
    others = [r for r in regions if r.kind != "plan"]
    near = NEAR_TEXT_M * unit
    plans_per_sheet = Counter(p.sheet for p in plans)

    # Titles are often a little apart from their plan (even in another group).
    # Each one counts only for the closest plan, if that is within reach.
    titles_of: dict[str, list[str]] = {p.id: [] for p in plans}
    for o in others:
        if plans and o.texts:
            closest = min(plans, key=lambda p: _distance(_box(o), _box(p)))
            if _distance(_box(o), _box(closest)) <= near:
                titles_of[closest.id] += o.texts

    for plan in plans:
        sources = [(name, "block name") for name in plan.block_names]
        sources += [(t, "text in plan") for t in plan.texts]
        sources += [(t, "text near plan") for t in titles_of[plan.id]]
        if plans_per_sheet[plan.sheet] == 1:  # sheet title only counts if it is the sheet's only plan
            sources += [(t, "sheet text") for o in others if o.sheet == plan.sheet for t in o.texts]

        candidates = []  # (score, level, label, source)
        for text, where in sources:
            matches = list(_match_levels(text))
            if len({(lvl, lbl) for lvl, lbl, _ in matches}) != 1:
                continue  # no match, or "GROUND & FIRST FLOOR PLAN": ambiguous
            level, label, strength = max(matches, key=lambda m: m[2])
            score = strength + _SOURCE_BONUS[where] + (2 if re.search(r"\bplan\b", text, re.I) else 0)
            candidates.append((score, level, label, f'{where}: "{text[:80]}"'))
        if candidates:
            _, plan.level, plan.level_label, plan.level_source = max(candidates, key=lambda c: c[0])


def _match_levels(text: str):
    for pattern, strength, to_level in _LEVEL_PATTERNS:
        for m in pattern.finditer(text):
            level, label = to_level(m)
            yield level, label, strength


def _level_warnings(regions: list[Region]) -> list[str]:
    plans = [r for r in regions if r.kind == "plan"]
    if not plans:
        return ["No floor plan found in the drawing."]
    warnings = []
    for r in plans:
        if r.level is None:
            seen_as = f" (labelled '{r.level_label}')" if r.level_label else ""
            warnings.append(f"{r.id}: floor level unknown{seen_as}; architect must set it.")
    for level, n in Counter(r.level for r in plans if r.level is not None).items():
        if n > 1:
            warnings.append(f"{n} plans guessed as level {level}; architect must check.")
    return warnings


# --------------------------------------------------------------------------- helpers


def _near(a: Box, b: Box, gap: float) -> bool:
    return a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]


def _distance(a: Box, b: Box) -> float:
    """Gap between two boxes; 0 if they touch or overlap."""
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return (dx * dx + dy * dy) ** 0.5


def _union(a: Box, b: Box) -> Box:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _box(r: Region) -> Box:
    return (*r.box_min, *r.box_max)


def _count_big(groups: list[_Group], unit: float) -> int:
    return sum(_big_enough(g.box, unit) for g in groups)


def _big_enough(box: Box, unit: float) -> bool:
    return min(box[2] - box[0], box[3] - box[1]) >= MIN_PLAN_SIDE_M * unit


def _geometry_count(items) -> int:
    return sum(
        e.dxftype() not in NON_GEOMETRY
        for e in disassemble.recursive_decompose(e for e, _ in items)
    )


def _text_of(e) -> str | None:
    kind = e.dxftype()
    if kind == "MTEXT":
        text = e.plain_text()
    elif kind in ("TEXT", "ATTRIB"):
        text = e.dxf.get("text", "")
    else:
        return None
    text = " ".join(text.split())
    return text or None
