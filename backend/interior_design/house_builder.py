"""Build the draft house.json from what recognition found.

Plain code. Copies each floor's recognised items into the house.json models
(schema/house.py), gives every item a house-wide id ("<floor id>.<item id>"),
fills in the assumed heights, and records where each item came from in
`provenance`. Nothing is measured or changed here.

The result is a draft: `meta.status` is "draft" and there is no
architecture hash until the architect confirms.
"""

import hashlib
from pathlib import Path

from interior_design.ingest.reading import DrawingSummary
from interior_design.recognition.floor import FloorItems
from interior_design.schema import house as h


def draft_house(dxf_path: Path, summary: DrawingSummary, floors: list[FloorItems]) -> h.House:
    """The draft house for one drawing. `floors` are in the order of `summary.floors`."""
    house = h.House(
        meta=h.Meta(
            source_file=Path(dxf_path).name,
            source_sha256=hashlib.sha256(Path(dxf_path).read_bytes()).hexdigest(),
            units=summary.units,
            to_metres=summary.to_metres,
        ),
        architecture=h.Architecture(),
    )
    for floor in floors:
        house.architecture.floors.append(_floor(floor, house))
    return h.House.model_validate(house.model_dump())  # fail here, not in a reader, if anything is off


def _floor(f: FloorItems, house: h.House) -> h.Floor:
    fid = f.region_id

    def gid(item_id: str | None) -> str | None:
        return f"{fid}.{item_id}" if item_id else None

    def seen(item_id: str, confidence: float, layer: str | None = None, note: str | None = None) -> str:
        house.provenance[gid(item_id)] = h.Provenance(confidence=confidence, layer=layer, note=note)
        return gid(item_id)

    storey = h.DEFAULT_WALL_HEIGHT_M + h.DEFAULT_SLAB_M
    floor = h.Floor(
        id=fid,
        level=f.level,
        label=f.level_label,
        box=f.box_m,
        elevation_m=round(f.level * storey, 3) if f.level is not None else None,
        assumed=["elevation_m", "height_m", "slab_m", "wall and column heights", "opening sill and head heights"],
    )

    for w in f.walls:
        floor.walls.append(h.Wall(
            id=seen(w.id, w.confidence, w.layer, w.note),
            start=w.start, end=w.end, thickness_m=w.thickness_m, length_m=w.length_m,
        ))
    for o in f.openings:
        floor.openings.append(h.Opening(
            id=seen(o.id, o.confidence, o.layer, o.note),
            kind=o.kind, start=o.start, end=o.end, width_m=o.width_m,
            wall_ids=[gid(i) for i in o.wall_ids], wall_thickness_m=o.wall_thickness_m,
            sill_m=h.DEFAULT_SILL_M if o.kind == "window" else 0.0,
            head_m=h.DEFAULT_HEAD_M,
            leaves=[h.Leaf(hinge=x.hinge, closed_tip=x.closed_tip, open_tip=x.open_tip, width_m=x.width_m) for x in o.leaves],
            part_of=gid(o.part_of),
        ))
    for c in f.columns:
        floor.columns.append(h.Column(
            id=seen(c.id, c.confidence, c.layer),
            shape=c.shape, centre=c.centre, width_m=c.width_m, depth_m=c.depth_m,
            angle_deg=c.angle_deg, outline=c.outline,
        ))
    for g in f.glass:
        floor.glass.append(h.GlassPartition(
            id=seen(g.id, g.confidence, g.layer),
            start=g.start, end=g.end, length_m=g.length_m, thickness_m=g.thickness_m,
        ))
    for s in f.stairs:
        floor.stairs.append(h.Stair(
            id=seen(s.id, s.confidence, s.layer, s.note),
            flights=[
                h.Flight(start=x.start, end=x.end, width_m=x.width_m, going_m=x.going_m,
                         risers=x.risers, length_m=x.length_m, outline=x.outline)
                for x in s.flights
            ],
            box=s.box, label=s.label, up_at=s.up_at, down_at=s.down_at,
        ))
    for r in f.rooms:
        floor.rooms.append(h.Room(
            id=seen(r.id, r.confidence, None, r.note),
            name=r.name, enclosed=r.enclosed, box=r.box, width_m=r.width_m, depth_m=r.depth_m,
            area_m2=r.area_m2, label_at=r.label_at, label_size_m=r.label_size_m,
            shares_space_with=[gid(i) for i in r.shares_space_with],
        ))
    for i in f.furnishings:
        if i.kind == "fixture":
            floor.fixtures.append(h.Fixture(
                id=seen(i.id, i.confidence, i.layer, f"drawn as {i.drawn_as}"),
                name=i.name, box=i.box, centre=i.centre, width_m=i.width_m, depth_m=i.depth_m,
                room_id=gid(i.room_id),
            ))
        else:  # loose furniture is not architecture: kept for reference, outside the hash
            house.drawn_furniture.append(h.DrawnFurniture(
                id=gid(i.id), floor_id=fid, name=i.name, box=i.box, centre=i.centre,
                width_m=i.width_m, depth_m=i.depth_m, room_id=gid(i.room_id),
                layer=i.layer, confidence=i.confidence,
            ))
    return floor
