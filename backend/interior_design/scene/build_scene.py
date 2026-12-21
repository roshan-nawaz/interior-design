"""house.json -> scene.json + house.glb. Pipeline step 11; spec: engine/SPEC.md, step A.

Plain code, no AI, the same for every drawing. Every shape of the building
is made here (walls.py, openings.py, slabs.py, stairs.py) and written once
into house.glb; scene.json carries the rest (variants, lights, rooms, where a
visitor arrives). Unity and Blender only draw from these two files.

Nothing in the architecture is changed: walls, openings and sizes are used as
house.json has them. Where the plan says nothing (heights, which slab covers
what, stair details) a default is used and listed in `assumptions`.

Before handing over, the step checks (and fails, rather than build):
- every wall in house.glb has its house.json length, thickness and height,
  and every opening its width, within MAX_ERROR_M;
- a confirmed house's architecture hash matches the one confirmed;
- every material slot in house.glb has a material in every variant.

A draft house (not yet confirmed) gets one plain grey variant, "draft", so it
can be walked and checked before the architect confirms it.
"""

import hashlib
import math
from collections import Counter
from dataclasses import dataclass

from interior_design.schema import house as h
from interior_design.schema import scene as s

from .cameras import spawn
from .geometry import Piece, dot, unit
from .gltf_writer import write_glb
from .lights import room_lights, rooms
from .openings import openings
from .placing import Placed, place_floors
from .slabs import roof, slab
from .stairs import STEP_UNDERSIDE_M, stair_between
from .walls import GLASS_PARTITION_HEIGHT_M, columns, glass_partitions, wall_tops, walls

MAX_ERROR_M = 0.01
GEOMETRY_FILE = "house.glb"

# The draft variant: every surface plain grey, glass clear. surface -> (material id, colour in house.glb)
DRAFT_MATERIALS = {
    "wall": ("draft_wall", (0.80, 0.80, 0.80, 1.0)),
    "floor": ("draft_floor", (0.60, 0.60, 0.60, 1.0)),
    "ceiling": ("draft_ceiling", (0.90, 0.90, 0.90, 1.0)),
    "roof": ("draft_roof", (0.55, 0.55, 0.55, 1.0)),
    "glass": ("draft_glass", (0.80, 0.88, 0.95, 0.25)),
    "door": ("draft_door", (0.45, 0.45, 0.45, 1.0)),
    "stair": ("draft_stair", (0.70, 0.70, 0.70, 1.0)),
    "frame": ("draft_frame", (0.93, 0.93, 0.93, 1.0)),
    "metal": ("draft_metal", (0.30, 0.30, 0.32, 1.0)),
}

ASSUMPTIONS = [
    f"Heights are defaults, not from the drawing: walls and columns {h.DEFAULT_WALL_HEIGHT_M} m, "
    f"slabs {h.DEFAULT_SLAB_M} m, window sills {h.DEFAULT_SILL_M} m, door and window heads {h.DEFAULT_HEAD_M} m.",
    f"Glass partitions are {GLASS_PARTITION_HEIGHT_M} m high.",
    "Each floor slab is one rectangle around that floor's walls and rooms and the walls of the floor below; "
    "the roof is one rectangle around the top floor's walls.",
    "A stair between two floors is the flight marked UP on the lower plan plus the flight marked DN on the "
    "upper plan, with a landing as deep as the flight is wide; all risers are equal. Flights are "
    f"{STEP_UNDERSIDE_M} m thick under the steps, except a stair rising from the lowest floor, which is solid "
    "down to it (both flights and the landing).",
    "Doors stand open as drawn on the plan, with a lever handle on both faces and a 70 mm architrave "
    "on both wall faces; windows get a 50 mm frame, mullions so no pane is wider than 1 m, and a window board.",
    "Where a stair passes over a wall drawn under it, the wall stops 20 mm under the tread or landing there "
    "(its length and thickness are as drawn); each such wall is listed in the warnings.",
    "Stair railings (glass with a handrail, 0.9 m high) stand on every flight and landing side with no wall "
    "beside it, and round the opening in the floor above except where the stair arrives.",
    "Material slots are per floor (level:<n>:wall, :floor, :ceiling) until rooms have exact outlines.",
]


class SceneError(Exception):
    """The scene cannot be handed to the engines. The message says why."""


@dataclass
class SceneBuild:
    scene: s.Scene  # becomes scene.json
    glb: bytes  # becomes house.glb, next to it
    pieces: list[Piece]


def build_scene(house: h.House, project: str) -> SceneBuild:
    warnings: list[str] = []
    placed = place_floors(house, warnings)

    pieces: list[Piece] = []
    floors: list[s.SceneFloor] = []
    scene_rooms: list[s.SceneRoom] = []
    lights: list[s.Light] = []
    built_heights: dict[str, float] = {}  # walls cut down under a stair: id -> tallest built part
    for i, p in enumerate(placed):
        below = placed[i - 1] if i else None
        above = placed[i + 1] if i + 1 < len(placed) else None
        stair_up = stair_between(p, above, warnings, on_ground=below is None) if above else None
        stair_from_below = stair_between(below, p, [], on_ground=i == 1) if below else None

        surfaces = stair_up.surfaces if stair_up else []
        for w in p.floor.walls:
            tops = wall_tops(p, w, surfaces)
            if len(tops) > 1 or tops[0][2] < p.z + w.height_m:
                built_heights[w.id] = max(z for _, _, z in tops) - p.z
                warnings.append(f"{w.id} stops under the stair where it passes over it: " + ", ".join(
                    f"{t0:.2f}-{t1:.2f} m along it at {z - p.z:.2f} m" for t0, t1, z in tops if z < p.z + w.height_m - 1e-4))
        pieces += walls(p, surfaces) + columns(p) + glass_partitions(p) + openings(p)
        pieces += slab(p, below, stair_from_below.holes if stair_from_below else [])
        if above is None:
            pieces.append(roof(p))
        if stair_up:
            pieces += stair_up.pieces
        scene_rooms += rooms(p)
        lights += room_lights(p)
        floors.append(s.SceneFloor(
            id=p.floor.id, level=p.level, label=p.floor.label or "",
            elevation=p.z, height=p.floor.height_m,
            shift=[round(p.shift[0], 4), round(p.shift[1], 4)], aligned_by=p.how,
            spawn=spawn(p),
        ))

    names = Counter(piece.name for piece in pieces)
    if any(n > 1 for n in names.values()):
        raise SceneError(f"two pieces share a name: {[k for k, n in names.items() if n > 1][:5]}")

    hash_check = _check_hash(house)
    slots = sorted({piece.slot for piece in pieces})
    variants = [_draft_variant(slots, lights)]
    if house.meta.status == "confirmed":
        warnings.append("No design variants in house.json yet; the plain draft variant is used.")
    _check_slots(slots, variants)
    walls_checked, openings_checked, max_error = _check_dimensions(placed, pieces, built_heights)

    house_json = house.model_dump_json().encode("utf-8")
    colours = {slot: DRAFT_MATERIALS[_surface(slot)][1] for slot in slots}
    glb = write_glb(pieces, colours, extras={
        "project": project, "status": house.meta.status,
        "architecture_hash": house.meta.architecture_hash or "",
        "house_sha256": hashlib.sha256(house_json).hexdigest(),
        "units": "m", "up_axis": "y",
    })

    scene = s.Scene(
        project=project,
        source_file=house.meta.source_file,
        status=house.meta.status,
        architecture_hash=house.meta.architecture_hash or "",
        house_schema_version=house.meta.schema_version,
        house_sha256=hashlib.sha256(house_json).hexdigest(),
        geometry=GEOMETRY_FILE,
        geometry_sha256=hashlib.sha256(glb).hexdigest(),
        floors=floors,
        rooms=scene_rooms,
        variants=variants,
        spawn=floors[0].spawn,
        checks=s.Checks(walls=walls_checked, openings=openings_checked,
                        max_error_m=round(max_error, 6), hash=hash_check),
        assumptions=ASSUMPTIONS,
        warnings=warnings,
    )
    return SceneBuild(scene, glb, pieces)


# --------------------------------------------------------------------------- variants


def _surface(slot: str) -> str:
    return slot.rsplit(":", 1)[1]


def _draft_variant(slots: list[str], lights: list[s.Light]) -> s.Variant:
    return s.Variant(
        id="draft", role="draft",
        materials={slot: DRAFT_MATERIALS[_surface(slot)][0] for slot in slots},
        lights=lights,
    )


# --------------------------------------------------------------------------- checks


def _check_hash(house: h.House) -> str:
    if house.meta.status != "confirmed":
        return "draft"
    actual = h.architecture_hash(house.architecture)
    if actual != house.meta.architecture_hash:
        raise SceneError(
            f"architecture hash {actual[:12]}... does not match the confirmed {str(house.meta.architecture_hash)[:12]}...; "
            "the architecture changed after it was confirmed"
        )
    return "matched"


def _check_slots(slots: list[str], variants: list[s.Variant]) -> None:
    for v in variants:
        missing = [slot for slot in slots if slot not in v.materials]
        if missing:
            raise SceneError(f"variant {v.id} has no material for slots {missing[:5]}")


def _check_dimensions(placed: list[Placed], pieces: list[Piece],
                      built_heights: dict[str, float]) -> tuple[int, int, float]:
    """Measure the built pieces against house.json. Returns (walls, openings, largest error).
    A wall wholly under a stair is checked against the height it was cut to (`built_heights`)."""
    by_key = {(piece.kind, piece.id, piece.part): piece for piece in pieces}
    worst = 0.0
    problems: list[str] = []
    walls_checked = openings_checked = 0

    def measure(piece: Piece, a, b) -> tuple[float, float, float]:
        """Length along a-b, width across it and height of a piece."""
        ux, uy = unit(a, b)
        along = [dot((x, y), (ux, uy)) for x, y, _ in piece.faces.vertices]
        across = [dot((x, y), (-uy, ux)) for x, y, _ in piece.faces.vertices]
        zs = [z for _, _, z in piece.faces.vertices]
        return max(along) - min(along), max(across) - min(across), max(zs) - min(zs)

    def compare(what: str, got: float, want: float) -> None:
        nonlocal worst
        error = abs(got - want)
        worst = max(worst, error)
        if error > MAX_ERROR_M:
            problems.append(f"{what}: built {got:.4f} m, house.json {want:.4f} m")

    for p in placed:
        for w in p.floor.walls:
            piece = by_key.get(("wall", w.id, ""))
            if piece is None:
                problems.append(f"{w.id}: wall not built")
                continue
            length, thickness, height = measure(piece, p.at(w.start), p.at(w.end))
            compare(f"{w.id} length", length, math.dist(w.start, w.end))
            compare(f"{w.id} thickness", thickness, w.thickness_m)
            compare(f"{w.id} height", height, built_heights.get(w.id, w.height_m))
            walls_checked += 1
        has_doors = {o.part_of for o in p.floor.openings if o.part_of}
        for o in p.floor.openings:
            if o.id in has_doors:
                continue  # built in pieces around its doors; the doors are checked themselves
            piece = by_key.get(("window_glass" if o.kind == "window" else "lintel", o.id, ""))
            if piece is None:
                continue  # an opening as high as the ceiling has no lintel
            length, _, _ = measure(piece, p.at(o.start), p.at(o.end))
            compare(f"{o.id} width", length, math.dist(o.start, o.end))
            openings_checked += 1

    if problems:
        raise SceneError(f"{len(problems)} dimension(s) off by more than {MAX_ERROR_M} m: " + "; ".join(problems[:5]))
    return walls_checked, openings_checked, worst
