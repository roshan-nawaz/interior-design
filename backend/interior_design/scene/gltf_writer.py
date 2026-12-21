"""Write house.glb: a glTF 2.0 binary of all the pieces. Standard library only.

One node per piece, named <floor>/<kind>/<id> ("L0/wall/W17") with its extras
(kind, id, floor, material slot, collide), grouped under one node per floor
("L0", "L1" ...). One glTF material per material slot, named after the slot,
with a plain colour so the file looks sensible in any viewer; engines replace
it with the variant's material for that slot.

Axes: pieces are in scene coordinates (metres, z up); glTF is y up. A point
(x, y, z) is written as (x, z, -y): a rotation, so faces keep their winding
(counter-clockwise seen from outside, as glTF wants).
"""

import json
import math
import struct
import sys
from array import array

from .geometry import Piece

FLOAT, UNSIGNED_SHORT, UNSIGNED_INT = 5126, 5123, 5125
ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER = 34962, 34963
TRIANGLES = 4


def to_gltf(p: tuple[float, float, float]) -> tuple[float, float, float]:
    """A scene point (z up) in glTF axes (y up)."""
    return (p[0], p[2], -p[1])


def write_glb(pieces: list[Piece], slot_colours: dict[str, tuple[float, float, float, float]],
              extras: dict | None = None) -> bytes:
    """The bytes of house.glb."""
    binary = bytearray()
    views: list[dict] = []
    accessors: list[dict] = []
    meshes: list[dict] = []
    nodes: list[dict] = []
    materials: list[dict] = []
    material_of: dict[str, int] = {}
    floors: dict[int, list[int]] = {}

    def view(data: bytes, target: int) -> int:
        while len(binary) % 4:
            binary.append(0)
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data), "target": target})
        binary.extend(data)
        return len(views) - 1

    def material(slot: str) -> int:
        if slot not in material_of:
            r, g, b, a = slot_colours.get(slot, (0.8, 0.8, 0.8, 1.0))
            m = {"name": slot,
                 "pbrMetallicRoughness": {"baseColorFactor": [r, g, b, a], "metallicFactor": 0.0, "roughnessFactor": 0.85}}
            if a < 1.0:
                m["alphaMode"] = "BLEND"
                m["doubleSided"] = True
            material_of[slot] = len(materials)
            materials.append(m)
        return material_of[slot]

    for piece in pieces:
        positions = [to_gltf(v) for v in piece.faces.vertices]
        if not positions or not piece.faces.triangles:
            continue
        normals = _normals(positions, piece.faces.triangles)

        pos = _floats(c for p in positions for c in p)
        nrm = _floats(c for n in normals for c in n)
        idx = array("H" if len(positions) < 65536 else "I", (i for t in piece.faces.triangles for i in t))
        if sys.byteorder != "little":
            for a in (pos, nrm, idx):
                a.byteswap()
        xs, ys, zs = pos[0::3], pos[1::3], pos[2::3]  # the stored float32 values, so min/max match the data exactly

        accessors.append({"bufferView": view(pos.tobytes(), ARRAY_BUFFER), "componentType": FLOAT,
                          "count": len(positions), "type": "VEC3",
                          "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]})
        a_pos = len(accessors) - 1
        accessors.append({"bufferView": view(nrm.tobytes(), ARRAY_BUFFER), "componentType": FLOAT,
                          "count": len(normals), "type": "VEC3"})
        a_nrm = len(accessors) - 1
        accessors.append({"bufferView": view(idx.tobytes(), ELEMENT_ARRAY_BUFFER),
                          "componentType": UNSIGNED_SHORT if idx.typecode == "H" else UNSIGNED_INT,
                          "count": len(idx), "type": "SCALAR"})
        a_idx = len(accessors) - 1

        meshes.append({"name": piece.name, "primitives": [{
            "attributes": {"POSITION": a_pos, "NORMAL": a_nrm}, "indices": a_idx,
            "material": material(piece.slot), "mode": TRIANGLES}]})
        nodes.append({"name": piece.name, "mesh": len(meshes) - 1, "extras": piece.extras()})
        floors.setdefault(piece.level, []).append(len(nodes) - 1)

    roots = []
    for level in sorted(floors):
        nodes.append({"name": f"L{level}", "children": floors[level], "extras": {"kind": "floor_group", "floor": level}})
        roots.append(len(nodes) - 1)
    while len(binary) % 4:
        binary.append(0)

    gltf = {
        "asset": {"version": "2.0", "generator": "interior_design scene builder"},
        "scene": 0,
        "scenes": [{"name": "house", "nodes": roots}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(binary)}],
    }
    if extras:
        gltf["extras"] = extras
    text = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    text += b" " * (-len(text) % 4)  # the JSON chunk is padded with spaces

    total = 12 + 8 + len(text) + 8 + len(binary)
    return b"".join([
        struct.pack("<III", 0x46546C67, 2, total),  # "glTF", version 2
        struct.pack("<II", len(text), 0x4E4F534A), text,  # JSON chunk
        struct.pack("<II", len(binary), 0x004E4942), bytes(binary),  # BIN chunk
    ])


def _floats(values) -> array:
    return array("f", values)


def _normals(positions, triangles) -> list[tuple[float, float, float]]:
    """One normal per vertex. Every polygon has its own vertices, so a vertex's
    triangles all lie in one plane and share its normal (flat shading)."""
    normals = [(0.0, 1.0, 0.0)] * len(positions)
    for a, b, c in triangles:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = positions[a], positions[b], positions[c]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length < 1e-12:
            continue  # a sliver; its corners get their normal from the polygon's other triangles
        n = (nx / length, ny / length, nz / length)
        for i in (a, b, c):
            normals[i] = n
    return normals
