"""house.json: the single source of truth for one house.

These Pydantic models ARE the schema. Change them first, bump
SCHEMA_VERSION, then change readers and writers. The JSON Schema that the
Unity and Blender readers check against is generated from them into
shared/house.schema.json (`python -m interior_design.schema`).

Everything is in metres. Plan coordinates are x and y in the drawing's own
frame, z up. Item ids are unique in the whole house: "<floor id>.<item id>",
for example "R1.W12".

Sections:
- meta: what drawing this came from, and whether the architecture is still
  a draft or has been confirmed (then `architecture_hash` is set).
- architecture: per floor, the walls, openings, columns, glass partitions,
  stairs, rooms and fixed fixtures. Locked and hashed at confirm.
- provenance: for each architecture item, who found it (rule, agent or
  architect) and how sure.
- drawn_furniture: the loose furniture the architect drew. Reference only:
  it is not architecture, is not hashed, and variants replace it.

Version 0.2.0 added where a stair's UP and DN labels are (the scene builder
needs them to know which way each flight rises).

Version 0.1.0 is the draft straight out of recognition, before geometry
clean-up: wall corners are not joined, an opening is a span on a wall line
(start, end) rather than a wall plus an offset, and a room has a box and an
area but no polygon yet. Heights are assumed defaults until the architect
sets them. Style, variants and outputs are added in later versions.
"""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "0.2.0"

# Defaults used when the drawing does not say (a plan has no heights).
DEFAULT_WALL_HEIGHT_M = 3.0
DEFAULT_SLAB_M = 0.15
DEFAULT_SILL_M = 0.9
DEFAULT_HEAD_M = 2.1

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # xmin, ymin, xmax, ymax


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Meta(_Model):
    schema_version: str = SCHEMA_VERSION
    source_file: str  # the drawing's file name
    source_sha256: str  # hash of the DXF that was read
    units: str | None  # the drawing's own units, e.g. "mm"
    to_metres: float | None  # drawing value x this = metres
    status: Literal["draft", "confirmed"] = "draft"
    architecture_hash: str | None = None  # set when the architect confirms


class Wall(_Model):
    id: str
    start: Point  # centre line
    end: Point
    thickness_m: float
    length_m: float
    height_m: float = DEFAULT_WALL_HEIGHT_M


class Leaf(_Model):
    hinge: Point
    closed_tip: Point
    open_tip: Point
    width_m: float


class Opening(_Model):
    id: str
    kind: Literal["door", "window", "opening"]
    start: Point  # span on the wall centre line
    end: Point
    width_m: float
    wall_ids: list[str]  # the wall pieces on either side
    wall_thickness_m: float | None
    sill_m: float  # height of the bottom above the floor
    head_m: float  # height of the top above the floor
    leaves: list[Leaf] = Field(default_factory=list)
    part_of: str | None = None  # a door inside a wider glazed opening: that window's id


class Column(_Model):
    id: str
    shape: Literal["rectangle", "round", "other"]
    centre: Point
    width_m: float
    depth_m: float
    angle_deg: float
    outline: list[Point]
    height_m: float = DEFAULT_WALL_HEIGHT_M


class GlassPartition(_Model):
    id: str
    start: Point
    end: Point
    length_m: float
    thickness_m: float


class Flight(_Model):
    start: Point  # walking line
    end: Point
    width_m: float
    going_m: float
    risers: int
    length_m: float
    outline: list[Point]


class Stair(_Model):
    id: str
    flights: list[Flight]
    box: Box
    label: str | None  # "up" | "down" | "up and down", from the drawing's text
    up_at: Point | None = None  # where "UP" is written: the foot of the flight going up from this floor
    down_at: Point | None = None  # where "DN" is written: the head of the flight coming up from below


class Room(_Model):
    id: str
    name: str | None
    enclosed: bool  # False: an open area (balcony, sit-out) or a space with no outline found
    box: Box | None
    width_m: float | None
    depth_m: float | None
    area_m2: float | None
    polygon: list[Point] | None = None  # exact outline; filled in by geometry clean-up
    label_at: Point | None = None
    label_size_m: tuple[float, float] | None = None  # the size written on the drawing
    shares_space_with: list[str] = Field(default_factory=list)


class Fixture(_Model):
    """Something fixed that was drawn in place: toilet, basin, kitchen appliance."""

    id: str
    name: str | None
    box: Box
    centre: Point
    width_m: float
    depth_m: float
    room_id: str | None


class Floor(_Model):
    id: str  # the drawing region it came from, e.g. "R1"
    level: int | None  # 0 = ground, 1 = first, -1 = basement
    label: str | None  # e.g. "ground floor"
    box: Box
    elevation_m: float | None  # top of this floor's slab above the ground floor's
    height_m: float = DEFAULT_WALL_HEIGHT_M  # floor to ceiling
    slab_m: float = DEFAULT_SLAB_M
    assumed: list[str] = Field(default_factory=list)  # fields above that are defaults, not from the drawing
    walls: list[Wall] = Field(default_factory=list)
    openings: list[Opening] = Field(default_factory=list)
    columns: list[Column] = Field(default_factory=list)
    glass: list[GlassPartition] = Field(default_factory=list)
    stairs: list[Stair] = Field(default_factory=list)
    rooms: list[Room] = Field(default_factory=list)
    fixtures: list[Fixture] = Field(default_factory=list)


class Architecture(_Model):
    floors: list[Floor] = Field(default_factory=list)


class Provenance(_Model):
    source: Literal["rule", "agent", "architect"] = "rule"
    confidence: float
    layer: str | None = None  # the drawing layer it was found on
    note: str | None = None


class DrawnFurniture(_Model):
    id: str
    floor_id: str
    name: str | None
    box: Box
    centre: Point
    width_m: float
    depth_m: float
    room_id: str | None
    layer: str
    confidence: float


class House(_Model):
    meta: Meta
    architecture: Architecture
    provenance: dict[str, Provenance] = Field(default_factory=dict)  # item id -> where it came from
    drawn_furniture: list[DrawnFurniture] = Field(default_factory=list)


def architecture_hash(architecture: Architecture) -> str:
    """SHA-256 of the architecture block, written the same way every time
    (sorted keys, no spaces). Set at confirm; a later write whose hash
    differs is rejected."""
    canonical = json.dumps(architecture.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
