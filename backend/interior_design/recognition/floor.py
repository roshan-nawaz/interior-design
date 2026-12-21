"""Recognise the walls, doors, windows, columns, glass partitions, stairs and rooms of each floor plan.

Plain code, no AI. For every floor region found by the read step:
1. Collect the floor's entities (blocks opened up) and turn them into
   straight segments and arcs in metres.
2. Decide which layers hold walls (`pick_wall_layers`), doors and windows
   (`pick_opening_layers`), columns (`pick_column_layers`) and glass
   partitions (`pick_glass_layers`).
3. Run the wall finder (walls.py), the opening finder (openings.py), the
   column finder (columns.py), the glass finder (glass.py) and the stair
   finder (stairs.py). Stairs are looked for on stair-named layers
   (`pick_stair_layers`), or else on every layer nothing else has claimed.
4. Find the rooms around the room labels (rooms.py), using what was found.
5. Group what is drawn on furniture and fixture layers
   (`pick_furnishing_layers`) into items (furnishings.py).

The `pick_...` functions are the only places that decide "which layers
are what". They can be swapped for an LLM layer labeller or a trained
classifier later without touching the measuring code: pass other functions
as `pick_walls` / `pick_openings` / `pick_columns` / `pick_glass` / `pick_stairs`.
"""

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import re

import ezdxf
from ezdxf import bbox
from ezdxf import path as ezpath

from interior_design.ingest.floors import Region, entities_in

from .columns import Column, find_columns
from .furnishings import Furnishing, Piece, assign_rooms, find_furnishings
from .glass import GlassPartition, find_glass
from .openings import MAX_LEAF_M, MAX_SWING_DEG, MIN_LEAF_M, MIN_SWING_DEG, Arc, Opening, find_openings
from .rooms import Room, find_rooms
from .stairs import Stair, find_stairs
from .walls import Segment, Wall, drawn_pieces, find_walls, number_walls

NAME_CONFIDENCE = 0.9  # layer picked because its name says "wall"
GEOMETRY_CONFIDENCE = 0.6  # layer picked because its lines pair up like walls

# Fallback when no layer is named "wall": a layer counts as a wall layer when
# it has enough line and most of it pairs up at a normal wall thickness.
FALLBACK_MIN_LINE_M = 5.0
FALLBACK_MIN_THICKNESS_M = 0.075
FALLBACK_MAX_THICKNESS_M = 0.35
FALLBACK_MIN_PAIRED_SHARE = 0.5

UNMATCHED_WARN_SHARE = 0.3  # warn when this much wall-layer line found no partner
CURVE_STEP_M = 0.01  # arcs and curves are drawn as chords at most this far off

# Layer names that mean doors/windows: these words anywhere, or these short codes as a whole word.
OPENING_WORDS = ("DOOR", "WINDOW")
OPENING_CODES = {"DW", "D", "W", "DR", "WIN", "WD", "DOORS", "WINDOWS"}
COLUMN_WORDS = ("COL", "PILLAR")  # layer names that mean columns
GLASS_WORDS = ("GLASS", "GLAZ")  # layer names that mean glass partitions
STAIR_WORDS = ("STAIR", "STEP")  # layer names that mean stairs
# layer names that mean fixtures (checked first) and furniture
FIXTURE_WORDS = ("FIXTURE", "SANITARY", "PLUMB", "KITCHEN", "APPLIANCE")
FURNITURE_WORDS = ("FURN", "FUR-", "SOFA", "BED", "TABLE", "CHAIR", "WARDROBE")
FALLBACK_MIN_SWINGS = 2  # fallback: a layer with at least this many door swings

LayerSegments = dict[str, list[Segment]]
LayerArcs = dict[str, list[Arc]]
# (layers, how they were picked: "name" | "geometry" | "none", confidence)
LayerPick = tuple[list[str], str, float]


@dataclass
class FloorItems:
    region_id: str
    level: int | None
    level_label: str | None
    wall_layers: list[str]
    wall_layer_source: str  # "name" | "geometry" | "none"
    walls: list[Wall]
    opening_layers: list[str]
    opening_layer_source: str  # "name" | "geometry" | "none"
    openings: list[Opening]  # doors, windows and plain openings
    column_layers: list[str]
    columns: list[Column]
    glass_layers: list[str]
    glass: list[GlassPartition]
    stair_layer_source: str  # "name" | "geometry" | "none"
    stairs: list[Stair]
    rooms: list[Room]
    furnishing_layers: dict[str, str]  # layer -> "furniture" | "fixture"
    furnishings: list[Furnishing]
    wall_line_m: float  # total length of line on the wall layers
    unmatched_m: float  # wall-layer line that found no partner
    box_m: tuple[float, float, float, float]  # floor box in metres: xmin, ymin, xmax, ymax
    warnings: list[str] = field(default_factory=list)
    # every line of the floor (curves as chords), for the review drawing; not saved to JSON
    drawing: list[Segment] = field(default_factory=list, repr=False)


def pick_wall_layers(by_layer: LayerSegments) -> LayerPick:
    """Decide which layers hold walls. Replaceable: see the module docstring."""
    # a "glass wall" layer is glass, not a wall: see pick_glass_layers
    named = sorted(
        name for name in by_layer
        if "WALL" in name.upper() and not any(word in name.upper() for word in GLASS_WORDS)
    )
    if named:
        return named, "name", NAME_CONFIDENCE

    found = []
    for name, segments in by_layer.items():
        total = sum(_length(s) for s in segments)
        if total < FALLBACK_MIN_LINE_M:
            continue
        walls, _ = find_walls([(s, name) for s in segments])
        paired = sum(
            2 * w.length_m for w in walls
            if FALLBACK_MIN_THICKNESS_M <= w.thickness_m <= FALLBACK_MAX_THICKNESS_M
        )
        if paired / total >= FALLBACK_MIN_PAIRED_SHARE:
            found.append(name)
    if found:
        return sorted(found), "geometry", GEOMETRY_CONFIDENCE
    return [], "none", 0.0


def pick_opening_layers(by_layer: LayerSegments, arcs_by_layer: LayerArcs) -> LayerPick:
    """Decide which layers hold doors and windows. Replaceable: see the module docstring."""
    names = set(by_layer) | set(arcs_by_layer)
    named = sorted(
        name for name in names
        if any(word in name.upper() for word in OPENING_WORDS)
        or OPENING_CODES & set(re.split(r"[^A-Z]+", name.upper()))
    )
    if named:
        return named, "name", NAME_CONFIDENCE

    found = sorted(
        name for name, arcs in arcs_by_layer.items()
        if sum(_is_swing(a) for a in arcs) >= max(FALLBACK_MIN_SWINGS, len(arcs) / 2)
    )
    if found:
        return found, "geometry", GEOMETRY_CONFIDENCE
    return [], "none", 0.0


def pick_column_layers(names: list[str]) -> LayerPick:
    """Decide which layers hold columns, from the layer names. Replaceable:
    see the module docstring. No fallback yet when no layer is named so."""
    named = sorted(name for name in names if any(word in name.upper() for word in COLUMN_WORDS))
    return (named, "name", NAME_CONFIDENCE) if named else ([], "none", 0.0)


def pick_glass_layers(names: list[str]) -> LayerPick:
    """Decide which layers hold glass partitions, from the layer names.
    Replaceable: see the module docstring. No fallback when none is named so."""
    named = sorted(name for name in names if any(word in name.upper() for word in GLASS_WORDS))
    return (named, "name", NAME_CONFIDENCE) if named else ([], "none", 0.0)


def pick_stair_layers(names: list[str], claimed: list[str]) -> LayerPick:
    """Decide which layers to search for stairs. Replaceable: see the module
    docstring. Stairs often share a layer with other things, so when no layer
    is named for them, every layer not `claimed` by walls, openings, columns
    or glass is searched, with lower confidence."""
    named = sorted(name for name in names if any(word in name.upper() for word in STAIR_WORDS))
    if named:
        return named, "name", NAME_CONFIDENCE
    rest = sorted(set(names) - set(claimed))
    return (rest, "geometry", GEOMETRY_CONFIDENCE) if rest else ([], "none", 0.0)


def pick_furnishing_layers(names: list[str]) -> dict[str, str]:
    """Decide which layers hold furniture and which fixtures, from the layer
    names: layer -> "furniture" | "fixture". Replaceable: see the module docstring."""
    picked = {}
    for name in names:
        upper = name.upper()
        if any(word in upper for word in FIXTURE_WORDS):
            picked[name] = "fixture"
        elif any(word in upper for word in FURNITURE_WORDS):
            picked[name] = "furniture"
    return picked


def recognise_floor(
    entities,
    region: Region,
    to_metres: float,
    pick_walls: Callable[[LayerSegments], LayerPick] = pick_wall_layers,
    pick_openings: Callable[[LayerSegments, LayerArcs], LayerPick] = pick_opening_layers,
    pick_columns: Callable[[list[str]], LayerPick] = pick_column_layers,
    pick_glass: Callable[[list[str]], LayerPick] = pick_glass_layers,
    pick_stairs: Callable[[list[str], list[str]], LayerPick] = pick_stair_layers,
    pick_furnishings: Callable[[list[str]], dict[str, str]] = pick_furnishing_layers,
) -> FloorItems:
    """Find the walls and openings in one floor's entities (as given by `entities_in`)."""
    by_layer: LayerSegments = defaultdict(list)
    arcs_by_layer: LayerArcs = defaultdict(list)
    outlines_by_layer: dict[str, list] = defaultdict(list)  # closed polylines, as corner points
    circles_by_layer: dict[str, list] = defaultdict(list)  # (centre, radius)
    labels: list[tuple[str, tuple[float, float]]] = []  # texts with their positions
    drawing: list[Segment] = []
    edges: list[Segment] = []  # every line not on a furniture/fixture layer: bounds open areas
    entities = list(entities)
    furnishing_layers = pick_furnishings(sorted({e.dxf.layer for e in entities}))
    pieces: list[Piece] = []
    box_cache = bbox.Cache()
    for e in entities:
        piece = _piece(e, furnishing_layers, to_metres, box_cache)
        if piece:
            pieces.append(piece)
        straight, chords = _segments(e, to_metres)
        by_layer[e.dxf.layer] += straight
        drawing += straight + chords
        if piece is None:
            edges += straight + chords
        kind = e.dxftype()
        if kind in ("TEXT", "MTEXT"):
            text = e.plain_text() if kind == "MTEXT" else e.dxf.get("text", "")
            if text.strip():
                labels.append((text, (e.dxf.insert.x * to_metres, e.dxf.insert.y * to_metres)))
        elif kind == "ARC":
            arcs_by_layer[e.dxf.layer].append(_arc(e, to_metres))
        elif kind == "CIRCLE":
            centre = e.ocs().to_wcs(e.dxf.center)
            circles_by_layer[e.dxf.layer].append(
                ((centre.x * to_metres, centre.y * to_metres), e.dxf.radius * to_metres)
            )
        elif kind in ("LWPOLYLINE", "POLYLINE"):
            outline = _closed_outline(e, to_metres)
            if outline:
                outlines_by_layer[e.dxf.layer].append(outline)

    layers, source, confidence = pick_walls(by_layer)
    wall_segments = [(s, name) for name in layers for s in by_layer[name]]
    walls, unmatched = find_walls(wall_segments, confidence)
    wall_line = round(sum(_length(s) for s, _ in wall_segments), 3)

    warnings = []
    if not layers:
        warnings.append(f"{region.id}: no wall layer found; architect must mark the walls.")
    elif source == "geometry":
        warnings.append(
            f"{region.id}: no layer is named as walls; guessed {', '.join(layers)} from the line pattern."
        )
    if wall_line and unmatched / wall_line > UNMATCHED_WARN_SHARE:
        warnings.append(
            f"{region.id}: {unmatched:.1f} m of {wall_line:.1f} m wall-layer line has no parallel "
            "partner; some walls may be missing."
        )

    column_layers, _, column_confidence = pick_columns(
        sorted(set(outlines_by_layer) | set(circles_by_layer))
    )
    columns, skipped = find_columns(
        [(o, name) for name in column_layers for o in outlines_by_layer.get(name, [])],
        [(c, r, name) for name in column_layers for c, r in circles_by_layer.get(name, [])],
        column_confidence,
    )
    if skipped:
        warnings.append(
            f"{region.id}: {skipped} closed shape(s) on the column layer are too small or too big "
            "to be a column and were left out."
        )

    # short pieces pairing missed: piers, jamb returns, the squares where walls meet
    extra = drawn_pieces(wall_segments, walls, [c.outline for c in columns if c.outline], confidence)
    if extra:
        walls += extra
        number_walls(walls)

    open_layers, open_source, open_confidence = pick_openings(by_layer, arcs_by_layer)
    openings = find_openings(
        walls,
        [a for name in open_layers for a in arcs_by_layer.get(name, [])],
        [(s, name) for name in open_layers for s in by_layer.get(name, [])],
        open_confidence,
        # swings on any other layer except furniture and fixtures (chair backs, basins)
        [
            a for name, arcs in arcs_by_layer.items()
            if name not in open_layers and name not in furnishing_layers for a in arcs
        ],
    ) if walls else []
    if walls and not open_layers:
        warnings.append(f"{region.id}: no door/window layer found; only gaps in walls are reported.")

    glass_layers, _, glass_confidence = pick_glass(sorted(by_layer))
    glass = find_glass([(s, name) for name in glass_layers for s in by_layer[name]], glass_confidence)

    stair_layers, stair_source, stair_confidence = pick_stairs(
        sorted(by_layer), [*layers, *open_layers, *column_layers, *glass_layers]
    )
    stairs = find_stairs(
        [(s, name) for name in stair_layers for s in by_layer[name]], labels, stair_confidence
    )

    box_m = tuple(round(v * to_metres, 4) for v in (*region.box_min, *region.box_max))
    furnishings = find_furnishings(pieces)
    rooms = find_rooms(
        box_m, walls, openings, columns, [s for s, _ in wall_segments], labels, to_metres, edges,
        [i.centre for i in furnishings],
    ) if walls else []
    assign_rooms(furnishings, rooms)
    no_outline = [r.name or r.id for r in rooms if r.box is None]
    if no_outline:
        warnings.append(
            f"{region.id}: {len(no_outline)} labelled space(s) have no closed outline "
            f"({', '.join(no_outline)}); a wall or opening is missing around them."
        )

    return FloorItems(
        region_id=region.id,
        level=region.level,
        level_label=region.level_label,
        wall_layers=layers,
        wall_layer_source=source,
        walls=walls,
        opening_layers=open_layers,
        opening_layer_source=open_source,
        openings=openings,
        column_layers=column_layers,
        columns=columns,
        glass_layers=glass_layers,
        glass=glass,
        stair_layer_source=stair_source,
        stairs=stairs,
        rooms=rooms,
        furnishing_layers=furnishing_layers,
        furnishings=furnishings,
        wall_line_m=wall_line,
        unmatched_m=unmatched,
        box_m=box_m,
        warnings=warnings,
        drawing=drawing,
    )


def recognise_floors(dxf_path: str | Path, floors: list[Region], to_metres: float) -> list[FloorItems]:
    """Open the DXF and recognise the walls, openings and columns of every floor region."""
    msp = ezdxf.readfile(dxf_path).modelspace()
    return [recognise_floor(entities_in(msp, region), region, to_metres) for region in floors]


# --------------------------------------------------------------------------- segments


def _segments(e, to_metres: float) -> tuple[list[Segment], list[Segment]]:
    """One entity as (straight segments, chords of its curved parts), in metres.

    Only the straight segments can be wall faces; chords are for drawing only.
    """
    kind = e.dxftype()
    if kind == "LINE":
        return [_segment(e.dxf.start, e.dxf.end, to_metres)], []
    if kind in ("LWPOLYLINE", "POLYLINE"):
        straight, chords = [], []
        try:
            parts = list(e.virtual_entities())
        except (AttributeError, TypeError, ezdxf.DXFError):
            return [], []  # meshes and other polylines that cannot be opened up
        for part in parts:
            s, c = _segments(part, to_metres)
            straight += s
            chords += c
        return straight, chords
    if kind in ("ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
        try:
            points = list(ezpath.make_path(e).flattening(CURVE_STEP_M / to_metres))
        except (TypeError, ValueError, ezdxf.DXFError):
            return [], []
        return [], [_segment(a, b, to_metres) for a, b in zip(points, points[1:])]
    return [], []


def _piece(e, kinds: dict[str, str], to_metres: float, cache) -> Piece | None:
    """The entity as a furniture/fixture piece, if it (or the block it was
    drawn in) is on a furniture or fixture layer."""
    if e.dxftype() in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF", "DIMENSION", "HATCH"):
        return None
    insert = e.source_block_reference
    kind = kinds.get(e.dxf.layer) or (kinds.get(insert.dxf.layer) if insert is not None else None)
    if kind is None:
        return None
    b = bbox.extents([e], fast=True, cache=cache)
    if not b.has_data:
        return None
    return Piece(
        box=(b.extmin.x * to_metres, b.extmin.y * to_metres, b.extmax.x * to_metres, b.extmax.y * to_metres),
        kind=kind,
        layer=e.dxf.layer,
        block=id(insert) if insert is not None else None,
        block_name=insert.dxf.name if insert is not None else None,
    )


def _closed_outline(e, to_metres: float) -> list[tuple[float, float]] | None:
    """Corner points (metres) of a closed polyline; None if it is open.
    Curved sides become short chords."""
    closed = e.closed if e.dxftype() == "LWPOLYLINE" else e.is_closed
    try:
        points = [
            (p.x * to_metres, p.y * to_metres)
            for p in ezpath.make_path(e).flattening(CURVE_STEP_M / to_metres)
        ]
    except (TypeError, ValueError, AttributeError, ezdxf.DXFError):
        return None
    if len(points) < 4:
        return None
    ends_meet = math.dist(points[0], points[-1]) <= 1e-6
    if not (closed or ends_meet):
        return None
    return points[:-1] if ends_meet else points


def _arc(e, to_metres: float) -> Arc:
    """An ARC in metres, in drawing coordinates (mirrored blocks included)."""
    centre = e.ocs().to_wcs(e.dxf.center)
    start, end = e.start_point, e.end_point
    return Arc(
        centre=(centre.x * to_metres, centre.y * to_metres),
        radius_m=e.dxf.radius * to_metres,
        start=(start.x * to_metres, start.y * to_metres),
        end=(end.x * to_metres, end.y * to_metres),
        sweep_deg=(e.dxf.end_angle - e.dxf.start_angle) % 360,
        layer=e.dxf.layer,
    )


def _is_swing(a: Arc) -> bool:
    return MIN_SWING_DEG <= a.sweep_deg <= MAX_SWING_DEG and MIN_LEAF_M <= a.radius_m <= MAX_LEAF_M


def _segment(a, b, to_metres: float) -> Segment:
    return (a.x * to_metres, a.y * to_metres, b.x * to_metres, b.y * to_metres)


def _length(s: Segment) -> float:
    return ((s[2] - s[0]) ** 2 + (s[3] - s[1]) ** 2) ** 0.5
