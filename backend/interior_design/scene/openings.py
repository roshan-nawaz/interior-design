"""The pieces at each door and window: no holes are cut, pieces are built.

In house.json a door or window sits in the gap between two wall pieces.
Here the gap is filled in:
- a lintel above every door, window and plain opening, from its head up to the ceiling
- a sill below every window, from the floor up to its sill
- the window glass between sill and head
- each door leaf, standing open as drawn on the plan, with a lever handle on both faces
- an architrave round every door: a flat trim on both wall faces, beside and
  above the opening (it sits on the wall and lintel, so the clear opening keeps
  its drawn width)
- a window frame round the glass, with mullions so no pane is wider than
  MAX_PANE_M, and a window board on top of the sill

A window with doors inside it (a glazed opening with a door, `part_of`) gets
its lintel, sill and glass only where the doors are not.
"""

import math

from .geometry import Faces, Piece, along_band, band, prism, unit, without
from .placing import Placed
from .walls import wall_slot

GLASS_THICKNESS_M = 0.02
DOOR_LEAF_THICKNESS_M = 0.04
DEFAULT_THICKNESS_M = 0.1  # an opening whose wall thickness is unknown
ARCHITRAVE_W_M = 0.07  # trim width on the wall face
ARCHITRAVE_D_M = 0.015  # how far it stands off the wall face
FRAME_W_M = 0.05  # window frame and mullion face width
FRAME_D_M = 0.07  # window frame depth
MAX_PANE_M = 1.0
BOARD_OVER_M = 0.03  # a window board stands this far past each wall face
BOARD_T_M = 0.025
HANDLE_Z_M = 1.0  # lever handle height above the floor
HANDLE_FROM_EDGE_M = 0.06
HANDLE_LENGTH_M = 0.13
HANDLE_SIZE_M = 0.02
HANDLE_OFF_M = 0.05  # lever stands off the leaf face
FRAME_SLOT = "house:frame"
METAL_SLOT = "house:metal"


def openings(p: Placed) -> list[Piece]:
    out = []
    doors_in: dict[str, list] = {}  # window id -> the doors that sit inside it
    for o in p.floor.openings:
        if o.part_of:
            doors_in.setdefault(o.part_of, []).append(o)

    for o in p.floor.openings:
        thickness = o.wall_thickness_m or DEFAULT_THICKNESS_M
        a, b = p.at(o.start), p.at(o.end)
        spans = without(a, b, [(p.at(d.start), p.at(d.end)) for d in doors_in.get(o.id, [])])
        for n, (sa, sb) in enumerate(spans, start=1):
            part = str(n) if len(spans) > 1 else ""
            outline = band(sa, sb, thickness)
            if o.head_m < p.floor.height_m:
                out.append(Piece(p.level, "lintel", o.id, wall_slot(p.level), True,
                                 prism(outline, p.z + o.head_m, p.top), part))
            if o.kind == "window":
                if o.sill_m > 0:
                    out.append(Piece(p.level, "sill", o.id, wall_slot(p.level), True,
                                     prism(outline, p.z, p.z + o.sill_m), part))
                out.append(Piece(p.level, "window_glass", o.id, "house:glass", True,
                                 prism(band(sa, sb, GLASS_THICKNESS_M), p.z + o.sill_m, p.z + o.head_m), part))
            if o.kind == "window":
                out.append(Piece(p.level, "window_frame", o.id, FRAME_SLOT, False,
                                 _window_frame(sa, sb, p.z + o.sill_m, p.z + o.head_m), part))
                if o.sill_m > 0:
                    board = along_band(sa, sb, 0.0, math.dist(sa, sb), 0.0, thickness + 2 * BOARD_OVER_M)
                    out.append(Piece(p.level, "window_board", o.id, FRAME_SLOT, False,
                                     prism(board, p.z + o.sill_m, p.z + o.sill_m + BOARD_T_M), part))
        if o.kind == "door":
            if not o.part_of and o.head_m + ARCHITRAVE_W_M <= p.floor.height_m:
                out.append(Piece(p.level, "architrave", o.id, FRAME_SLOT, False,
                                 _architrave(a, b, thickness, p.z, p.z + o.head_m)))
            handles = Faces()
            for n, leaf in enumerate(o.leaves, start=1):
                hinge, tip = p.at(leaf.hinge), p.at(leaf.open_tip)
                out.append(Piece(p.level, "door", o.id, "house:door", False,
                                 prism(band(hinge, tip, DOOR_LEAF_THICKNESS_M), p.z, p.z + o.head_m),
                                 str(n) if len(o.leaves) > 1 else ""))
                handles.add(_handles(hinge, tip, p.z + HANDLE_Z_M))
            if handles.vertices:
                out.append(Piece(p.level, "handle", o.id, METAL_SLOT, False, handles))
    return out


def _architrave(a, b, thickness: float, z0: float, head: float) -> Faces:
    """Trim on both wall faces: up each side of the opening and across its head."""
    faces = Faces()
    length = math.dist(a, b)
    for side in (-1, 1):
        off = side * (thickness / 2 + ARCHITRAVE_D_M / 2)
        faces.add(prism(along_band(a, b, -ARCHITRAVE_W_M, 0.0, off, ARCHITRAVE_D_M), z0, head + ARCHITRAVE_W_M))
        faces.add(prism(along_band(a, b, length, length + ARCHITRAVE_W_M, off, ARCHITRAVE_D_M), z0, head + ARCHITRAVE_W_M))
        faces.add(prism(along_band(a, b, 0.0, length, off, ARCHITRAVE_D_M), head, head + ARCHITRAVE_W_M))
    return faces


def _window_frame(a, b, z0: float, z1: float) -> Faces:
    """Frame round the glass, with mullions so no pane is wider than MAX_PANE_M."""
    faces = Faces()
    length = math.dist(a, b)
    if length <= 2 * FRAME_W_M or z1 - z0 <= 2 * FRAME_W_M:
        return faces
    panes = max(1, math.ceil(length / MAX_PANE_M))
    for k in range(panes + 1):  # jambs and mullions
        t = length * k / panes
        t0 = min(max(t - FRAME_W_M / 2, 0.0), length - FRAME_W_M)
        faces.add(prism(along_band(a, b, t0, t0 + FRAME_W_M, 0.0, FRAME_D_M), z0, z1))
    faces.add(prism(along_band(a, b, 0.0, length, 0.0, FRAME_D_M), z0, z0 + FRAME_W_M))
    faces.add(prism(along_band(a, b, 0.0, length, 0.0, FRAME_D_M), z1 - FRAME_W_M, z1))
    return faces


def _handles(hinge, tip, z: float) -> Faces:
    """A lever handle on each face of a leaf, near its free edge."""
    faces = Faces()
    width = math.dist(hinge, tip)
    if width < 3 * HANDLE_FROM_EDGE_M + HANDLE_LENGTH_M:
        return faces
    t1 = width - HANDLE_FROM_EDGE_M
    for side in (-1, 1):
        stand = side * (DOOR_LEAF_THICKNESS_M / 2 + HANDLE_OFF_M / 2)
        lever = side * (DOOR_LEAF_THICKNESS_M / 2 + HANDLE_OFF_M + HANDLE_SIZE_M / 2)
        faces.add(prism(along_band(hinge, tip, t1 - HANDLE_SIZE_M, t1, stand, HANDLE_OFF_M),
                        z - HANDLE_SIZE_M / 2, z + HANDLE_SIZE_M / 2))
        faces.add(prism(along_band(hinge, tip, t1 - HANDLE_LENGTH_M, t1, lever, HANDLE_SIZE_M),
                        z - HANDLE_SIZE_M / 2, z + HANDLE_SIZE_M / 2))
    return faces
