"""Where a viewer stands: the arrival spot on each floor.

(Still and 360° camera spots per room come here too, with the Blender step.)

The arrival spot is the label of the floor's main room: the enclosed room
with the biggest size written on the drawing, else the biggest measured one.
A label is surely inside its room. The visitor faces the longest clear view
from there: the direction whose rays, and the rays either side, run furthest
before meeting a wall, column, window or the edge of the floor.
"""

import math

from interior_design.schema import house as h
from interior_design.schema import scene as s

from .geometry import band, ray_hit
from .placing import Placed
from .slabs import slab_rect

VIEW_RAYS = 36
VIEW_MAX_M = 30.0


def spawn(p: Placed) -> s.Spawn:
    rooms = [r for r in p.floor.rooms if r.enclosed and r.label_at]
    x0, y0, x1, y1 = slab_rect(p, None)
    if rooms:
        def size(r: h.Room) -> tuple[int, float]:
            if r.label_size_m:
                return (1, r.label_size_m[0] * r.label_size_m[1])
            return (0, r.area_m2 or 0.0)
        at = p.at(max(rooms, key=size).label_at)
    else:
        at = ((x0 + x1) / 2, (y0 + y1) / 2)

    outlines = [band(p.at(w.start), p.at(w.end), w.thickness_m) for w in p.floor.walls]
    outlines += [[p.at(q) for q in c.outline] for c in p.floor.columns if c.outline]
    outlines += [band(p.at(o.start), p.at(o.end), o.wall_thickness_m or 0.1)
                 for o in p.floor.openings if o.kind == "window"]
    outlines.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])  # a view out through a door does not count
    edges = [e for outline in outlines for e in zip(outline, outline[1:] + outline[:1])]

    reach = []
    for i in range(VIEW_RAYS):
        a = 2 * math.pi * i / VIEW_RAYS
        hits = [d for e in edges if (d := ray_hit(at, (math.cos(a), math.sin(a)), e)) is not None]
        reach.append(min([VIEW_MAX_M] + hits))
    best = max(range(VIEW_RAYS), key=lambda i: (min(reach[i - 1], reach[i], reach[(i + 1) % VIEW_RAYS]), reach[i]))
    return s.Spawn(floor=p.level, pos=[round(at[0], 4), round(at[1], 4), round(p.z, 4)],
                   yaw=round(360.0 * best / VIEW_RAYS, 1))
