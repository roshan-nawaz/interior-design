"""scene.json: what the engines need besides the geometry. Spec: engine/SPEC.md.

Made by Python with house.glb (`interior_design.scene.build_scene`). house.glb
holds every shape of the building; scene.json says which file that is, what
material goes on each material slot in each variant, the furniture, lights,
camera spots, rooms and where a visitor arrives. Unity and Blender read both
and never measure or build geometry. These Pydantic models ARE the schema; the
JSON Schema is generated into shared/scene.schema.json
(`python -m interior_design.schema`).

Coordinates in this file: metres, z up, the same frame as house.glb
(scene coordinates: the floors already lined up). house.glb itself is in
glTF's axes, y up: a point (x, y, z) here is (x, z, -y) in the glb. A yaw is
in degrees, counter-clockwise from +x, seen from above.

A draft (house.json not yet confirmed by the architect) has status "draft",
an empty architecture_hash and one plain grey variant, "draft".
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCENE_SCHEMA_VERSION = "1.0.0"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Spawn(_Model):
    floor: int  # level
    pos: list[float]  # [x, y, z], on the floor
    yaw: float  # degrees, counter-clockwise from +x


class SceneFloor(_Model):
    id: str  # house.json floor id, e.g. "R1"
    level: int
    label: str = ""
    elevation: float  # top of this floor's slab, metres
    height: float  # floor to ceiling
    shift: list[float]  # [dx, dy] that lined this floor up over the one below
    aligned_by: str  # how the shift was found
    spawn: Spawn  # where a visitor arrives on this floor


class SceneRoom(_Model):
    id: str  # house.json id, e.g. "R1.RM4"
    floor: int  # level
    name: str  # "" when the drawing has no label
    label_pos: list[float]  # [x, y, z] where the name is shown, on the floor
    area_m2: float  # 0 when unknown
    box: list[float]  # [xmin, ymin, xmax, ymax], or [] when unknown


class Light(_Model):
    type: Literal["ceiling"]
    room: str  # house.json room id
    pos: list[float]  # [x, y, z]
    kelvin: float
    lumens: float


class Furniture(_Model):
    asset: str  # asset library id
    room: str
    pos: list[float]  # [x, y, z], the asset's floor centre
    yaw: float


class Variant(_Model):
    id: str  # "draft", or "v1" ... "v5"
    role: Literal["draft", "main", "close", "contrast"]
    style: str = ""
    materials: dict[str, str]  # material slot in house.glb -> material library id
    furniture: list[Furniture] = Field(default_factory=list)
    lights: list[Light] = Field(default_factory=list)


class Camera(_Model):
    room: str
    kind: Literal["still", "pano"]
    pos: list[float]
    look_at: list[float] = Field(default_factory=list)  # stills only


class Checks(_Model):
    """What was checked before handing over (engine/SPEC.md, step A)."""

    walls: int  # walls whose length, thickness and height in house.glb match house.json
    openings: int  # openings whose width matches
    max_error_m: float  # the largest difference found (must be under 0.01)
    hash: Literal["matched", "draft"]  # the architecture hash check, or skipped for a draft


class Scene(_Model):
    schema_version: str = SCENE_SCHEMA_VERSION
    project: str
    source_file: str  # the drawing
    status: Literal["draft", "confirmed"]
    architecture_hash: str = ""  # empty for a draft
    house_schema_version: str
    house_sha256: str  # the house.json this was built from
    geometry: str = "house.glb"  # next to this file
    geometry_sha256: str
    units: Literal["m"] = "m"
    up_axis: Literal["z"] = "z"  # of this file; house.glb is y up (glTF)
    floors: list[SceneFloor]
    rooms: list[SceneRoom] = Field(default_factory=list)
    variants: list[Variant]
    cameras: list[Camera] = Field(default_factory=list)
    spawn: Spawn
    checks: Checks
    assumptions: list[str] = Field(default_factory=list)  # defaults used where the drawing says nothing
    warnings: list[str] = Field(default_factory=list)
