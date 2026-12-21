"""Room records and ceiling lights for scene.json.

One ceiling light per room label (rooms sharing one open space get one each,
at their own label), just under the ceiling. Brightness from the room's size:
the size written on the drawing if there is one, else the measured area.
A variant can replace these; the draft variant uses them as they are.
"""

from interior_design.schema import scene as s

from .placing import Placed

LIGHT_BELOW_CEILING_M = 0.1
DRAFT_KELVIN = 3000.0
LUMENS_PER_M2 = 150.0
MIN_LUMENS, MAX_LUMENS = 400.0, 3000.0


def _where(p: Placed, room) -> tuple[float, float] | None:
    if room.label_at:
        return p.at(room.label_at)
    if room.box:
        return p.at(((room.box[0] + room.box[2]) / 2, (room.box[1] + room.box[3]) / 2))
    return None


def rooms(p: Placed) -> list[s.SceneRoom]:
    out = []
    for r in p.floor.rooms:
        at = _where(p, r)
        if at is None:
            continue
        box = [*p.at(r.box[:2]), *p.at(r.box[2:])] if r.box else []
        out.append(s.SceneRoom(
            id=r.id, floor=p.level, name=r.name or "",
            label_pos=[round(at[0], 4), round(at[1], 4), round(p.z, 4)],
            area_m2=r.area_m2 or 0.0,
            box=[round(v, 4) for v in box],
        ))
    return out


def room_lights(p: Placed) -> list[s.Light]:
    out = []
    for r in p.floor.rooms:
        at = _where(p, r)
        if at is None:
            continue
        size = r.label_size_m[0] * r.label_size_m[1] if r.label_size_m else (r.area_m2 or 0.0)
        out.append(s.Light(
            type="ceiling", room=r.id,
            pos=[round(at[0], 4), round(at[1], 4), round(p.top - LIGHT_BELOW_CEILING_M, 4)],
            kelvin=DRAFT_KELVIN,
            lumens=round(min(max(size * LUMENS_PER_M2, MIN_LUMENS), MAX_LUMENS)),
        ))
    return out
