"""Review bundle for recognition: what was found, for a person to check.

- `items(floors)`: the recognised walls, openings and columns with
  confidences, as plain data for review/items.json.
- `plan_svg(floor)`: one floor as an SVG: the drawing in grey, each wall as a
  red band on its centre line, labelled with its id and thickness in mm.
  Doors are blue (with their swing), windows green, plain gaps orange and
  dashed; each is labelled with its id and width in mm. Columns are purple,
  glass partitions thick light-blue lines, stair flights brown boxes with
  their walking line. Rooms are tinted, with their name, measured size and
  area at the label. Furniture is a dashed teal box and fixtures a dashed
  pink box, with the block name where there is one.
  Opens in any browser; hover an item to see its details.

The SVG is in metres, moved so the floor's corner is at 0,0 (y flipped, since
SVG y runs downwards). items.json keeps the drawing's own coordinates.
"""

import math
from dataclasses import asdict
from xml.sax.saxutils import escape

from .floor import FloorItems

MARGIN_M = 0.5
PIXELS_PER_M = 60
ROOM_TINTS = ("#f4c430", "#6fbf73", "#64b5f6", "#f48fb1", "#ba68c8", "#ffb74d", "#4dd0e1", "#aed581")


def items(floors: list[FloorItems]) -> dict:
    return {
        "units": "m",
        "floors": [
            {
                "region": f.region_id,
                "level": f.level,
                "level_label": f.level_label,
                "wall_layers": f.wall_layers,
                "wall_layer_source": f.wall_layer_source,
                "wall_count": len(f.walls),
                "wall_length_m": round(sum(w.length_m for w in f.walls), 3),
                "wall_line_m": f.wall_line_m,
                "unmatched_m": f.unmatched_m,
                "opening_layers": f.opening_layers,
                "opening_layer_source": f.opening_layer_source,
                "opening_counts": {
                    kind: sum(o.kind == kind for o in f.openings) for kind in ("door", "window", "opening")
                },
                "column_layers": f.column_layers,
                "column_count": len(f.columns),
                "glass_layers": f.glass_layers,
                "glass_count": len(f.glass),
                "stair_layer_source": f.stair_layer_source,
                "stair_count": len(f.stairs),
                "room_count": len(f.rooms),
                "furnishing_layers": f.furnishing_layers,
                "furniture_count": sum(i.kind == "furniture" for i in f.furnishings),
                "fixture_count": sum(i.kind == "fixture" for i in f.furnishings),
                "warnings": f.warnings,
                "walls": [asdict(w) for w in f.walls],
                "openings": [asdict(o) for o in f.openings],
                "columns": [asdict(c) for c in f.columns],
                "glass": [asdict(g) for g in f.glass],
                "stairs": [asdict(s) for s in f.stairs],
                "furnishings": [asdict(i) for i in f.furnishings],
                "rooms": [{k: v for k, v in asdict(r).items() if k != "strips"} for r in f.rooms],
            }
            for f in floors
        ],
    }


def plan_svg(floor: FloorItems) -> str:
    x0, y0, x1, y1 = floor.box_m
    x0, y0, x1, y1 = x0 - MARGIN_M, y0 - MARGIN_M, x1 + MARGIN_M, y1 + MARGIN_M
    width, height = x1 - x0, y1 - y0

    def pt(x: float, y: float) -> str:
        return f"{x - x0:.3f},{y1 - y:.3f}"

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.3f} {height:.3f}" '
        f'width="{width * PIXELS_PER_M:.0f}" height="{height * PIXELS_PER_M:.0f}">',
        "<style>"
        ".drawing{stroke:#9a9a9a;stroke-width:0.01;fill:none}"
        ".wall{fill:#e02020;fill-opacity:0.45;stroke:#a00000;stroke-width:0.01}"
        ".wall:hover{fill-opacity:0.85}"
        ".label{font:0.11px sans-serif;fill:#600000;text-anchor:middle;dominant-baseline:middle}"
        ".door{fill:#1f5fd0;stroke:#123c8a}.window{fill:#1a9a4a;stroke:#0d5f2c}"
        ".opening{fill:#f08c00;stroke:#a05c00;stroke-dasharray:0.05 0.04}"
        ".door,.window,.opening{fill-opacity:0.45;stroke-width:0.012}"
        ".door:hover,.window:hover,.opening:hover{fill-opacity:0.85}"
        ".column{fill:#7a2fb5;fill-opacity:0.6;stroke:#4a1570;stroke-width:0.012}"
        ".column:hover{fill-opacity:0.95}"
        ".clabel{font:0.08px sans-serif;fill:white;text-anchor:middle;dominant-baseline:middle}"
        ".glass{stroke:#00a6c8;stroke-width:0.06;stroke-opacity:0.7;stroke-linecap:round}"
        ".glass:hover{stroke-opacity:1}"
        ".glabel{font:0.1px sans-serif;fill:#005f73;text-anchor:middle}"
        ".stair{fill:#b06a1e;fill-opacity:0.25;stroke:#7a4510;stroke-width:0.02}"
        ".stair:hover{fill-opacity:0.6}"
        ".walk{stroke:#7a4510;stroke-width:0.03;stroke-dasharray:0.08 0.05}"
        ".slabel{font:0.12px sans-serif;fill:#4a2a08;text-anchor:middle}"
        ".room{fill-opacity:0.28;stroke:none}"
        ".rlabel{font:bold 0.13px sans-serif;fill:#222;text-anchor:middle}"
        ".rsize{font:0.1px sans-serif;fill:#444;text-anchor:middle}"
        ".furniture{fill:#00897b;stroke:#00695c}.fixture{fill:#d81b60;stroke:#ad1457}"
        ".furniture,.fixture{fill-opacity:0.08;stroke-width:0.015;stroke-dasharray:0.05 0.03}"
        ".furniture:hover,.fixture:hover{fill-opacity:0.4}"
        ".flabel{font:0.08px sans-serif;fill:#333;text-anchor:middle}"
        ".swing{fill:none;stroke:#123c8a;stroke-width:0.02}"
        ".olabel{font:0.1px sans-serif;fill:#0a1e46;text-anchor:middle;dominant-baseline:middle}"
        ".title{font:0.25px sans-serif;fill:#222}"
        "</style>",
        f'<rect width="{width:.3f}" height="{height:.3f}" fill="white"/>',
    ]

    drawn = set()
    for n, room in enumerate(floor.rooms):
        if not room.strips or id(room.strips) in drawn:
            continue  # rooms sharing an open space are tinted once
        drawn.add(id(room.strips))
        d = "".join(
            f"M{sx0 - x0:.3f} {y1 - sy1:.3f}h{sx1 - sx0:.3f}v{sy1 - sy0:.3f}h{sx0 - sx1:.3f}z"
            for sx0, sy0, sx1, sy1 in room.strips
        )
        out.append(f'<path class="room" fill="{ROOM_TINTS[n % len(ROOM_TINTS)]}" d="{d}"/>')

    path = " ".join(f"M{pt(ax, ay)}L{pt(bx, by)}" for ax, ay, bx, by in floor.drawing)
    out.append(f'<path class="drawing" d="{path}"/>')

    for w in floor.walls:
        (ax, ay), (bx, by) = w.start, w.end
        length = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = -(by - ay) / length * w.thickness_m / 2, (bx - ax) / length * w.thickness_m / 2
        corners = [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)]
        mm = round(w.thickness_m * 1000)
        tip = f"{w.id}: {mm} mm thick, {w.length_m} m long, layer {w.layer}, confidence {w.confidence}"
        if w.note:
            tip += f" ({w.note})"
        out.append(
            f'<polygon class="wall" points="{" ".join(pt(*c) for c in corners)}">'
            f"<title>{escape(tip)}</title></polygon>"
        )
        mx, my = (ax + bx) / 2 - x0, y1 - (ay + by) / 2
        turn = ' transform="rotate(-90 {:.3f} {:.3f})"'.format(mx, my) if abs(by - ay) > abs(bx - ax) else ""
        label = f"{w.id} {mm}" if w.length_m >= 0.6 else str(mm)
        out.append(f'<text class="label" x="{mx:.3f}" y="{my:.3f}"{turn}>{label}</text>')

    for o in floor.openings:
        (ax, ay), (bx, by) = o.start, o.end
        length = math.hypot(bx - ax, by - ay) or 1.0
        half = (o.wall_thickness_m or 0.1) / 2
        nx, ny = -(by - ay) / length * half, (bx - ax) / length * half
        corners = [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)]
        mm = round(o.width_m * 1000)
        tip = f"{o.id}: {o.kind}, {mm} mm wide, confidence {o.confidence}"
        if o.wall_ids:
            tip += f", between {' and '.join(o.wall_ids)}"
        if o.note:
            tip += f" ({o.note})"
        out.append(
            f'<polygon class="{o.kind}" points="{" ".join(pt(*c) for c in corners)}">'
            f"<title>{escape(tip)}</title></polygon>"
        )
        for leaf in o.leaves:
            hx, hy = leaf.hinge
            (cx, cy), (ox, oy) = leaf.closed_tip, leaf.open_tip
            # y is flipped in the SVG, so a turn that is anticlockwise in the drawing is sweep 0
            sweep = 0 if (cx - hx) * (oy - hy) - (cy - hy) * (ox - hx) > 0 else 1
            out.append(
                f'<path class="swing" d="M{pt(hx, hy)}L{pt(ox, oy)}M{pt(cx, cy)}'
                f'A{leaf.width_m:.3f} {leaf.width_m:.3f} 0 0 {sweep} {pt(ox, oy)}"/>'
            )
        mx, my = (ax + bx) / 2 - x0, y1 - (ay + by) / 2
        turn = ' transform="rotate(-90 {:.3f} {:.3f})"'.format(mx, my) if abs(by - ay) > abs(bx - ax) else ""
        out.append(f'<text class="olabel" x="{mx:.3f}" y="{my:.3f}"{turn}>{o.id} {mm}</text>')

    for i in floor.furnishings:
        bx0, by0, bx1, by1 = i.box
        tip = (
            f"{i.id}: {i.kind}, {i.name or 'no name'}, {i.width_m} x {i.depth_m} m, room {i.room_id or 'none'}, "
            f"layer {i.layer}, drawn as {i.drawn_as}, confidence {i.confidence}"
        )
        out.append(
            f'<rect class="{i.kind}" x="{bx0 - x0:.3f}" y="{y1 - by1:.3f}" width="{bx1 - bx0:.3f}" '
            f'height="{by1 - by0:.3f}"><title>{escape(tip)}</title></rect>'
        )
        out.append(
            f'<text class="flabel" x="{i.centre[0] - x0:.3f}" y="{y1 - i.centre[1]:.3f}">'
            f"{escape(i.id + (' ' + i.name if i.name else ''))}</text>"
        )

    for s in floor.stairs:
        for n, f in enumerate(s.flights, start=1):
            tip = (
                f"{s.id} flight {n}: {round(f.width_m * 1000)} mm wide, {f.risers} risers, "
                f"going {round(f.going_m * 1000)} mm, layer {s.layer}, label {s.label or 'none'}, "
                f"confidence {s.confidence}"
            )
            out.append(
                f'<polygon class="stair" points="{" ".join(pt(*p) for p in f.outline)}">'
                f"<title>{escape(tip)}</title></polygon>"
            )
            a_x, a_y = pt(*f.start).split(",")
            b_x, b_y = pt(*f.end).split(",")
            out.append(f'<line class="walk" x1="{a_x}" y1="{a_y}" x2="{b_x}" y2="{b_y}"/>')
        label = f"{s.id} stair" + (f" ({s.label})" if s.label else "")
        out.append(
            f'<text class="slabel" x="{(s.box[0] + s.box[2]) / 2 - x0:.3f}" '
            f'y="{y1 - s.box[3] - 0.06:.3f}">{escape(label)}</text>'
        )

    for g in floor.glass:
        (ax, ay), (bx, by) = g.start, g.end
        tip = f"{g.id}: glass partition, {g.length_m} m long, layer {g.layer}, confidence {g.confidence}"
        a_x, a_y = pt(ax, ay).split(",")
        b_x, b_y = pt(bx, by).split(",")
        out.append(
            f'<line class="glass" x1="{a_x}" y1="{a_y}" x2="{b_x}" y2="{b_y}"><title>{escape(tip)}</title></line>'
        )
        mx, my = (ax + bx) / 2 - x0, y1 - (ay + by) / 2
        out.append(f'<text class="glabel" x="{mx:.3f}" y="{my - 0.08:.3f}">{g.id} {round(g.length_m * 1000)}</text>')

    for c in floor.columns:
        tip = f"{c.id}: {c.shape} column, {round(c.width_m * 1000)} x {round(c.depth_m * 1000)} mm, layer {c.layer}"
        title = f"<title>{escape(tip)}</title>"
        if c.outline:
            out.append(f'<polygon class="column" points="{" ".join(pt(*p) for p in c.outline)}">{title}</polygon>')
        else:
            cx, cy = c.centre[0] - x0, y1 - c.centre[1]
            out.append(f'<circle class="column" cx="{cx:.3f}" cy="{cy:.3f}" r="{c.width_m / 2:.3f}">{title}</circle>')
        out.append(f'<text class="clabel" x="{c.centre[0] - x0:.3f}" y="{y1 - c.centre[1]:.3f}">{c.id}</text>')

    for room in floor.rooms:
        if room.label_at:
            lx, ly = room.label_at[0] - x0, y1 - room.label_at[1]
        else:
            lx, ly = (room.box[0] + room.box[2]) / 2 - x0, y1 - (room.box[1] + room.box[3]) / 2
        size = (
            f"{room.width_m} x {room.depth_m} m, {room.area_m2} m2" if room.box else "no closed outline"
        )
        if room.box and not room.enclosed:
            size += " (open area)"
        if room.shares_space_with:
            size += " (shared space)"
        tip = f"{room.id}: {room.name or 'no label'}, {size}, confidence {room.confidence}"
        if room.note:
            tip += f" ({room.note})"
        out.append(
            f'<text class="rlabel" x="{lx:.3f}" y="{ly + 0.3:.3f}">{escape(room.id + " " + (room.name or "(no label)"))}'
            f"<title>{escape(tip)}</title></text>"
        )
        out.append(f'<text class="rsize" x="{lx:.3f}" y="{ly + 0.45:.3f}">{escape(size)}</text>')

    level = f"level {floor.level}" if floor.level is not None else "level ?"
    title = (
        f"{floor.region_id} ({level}, {floor.level_label or 'no label'}): {len(floor.walls)} walls (red), "
        f"{sum(o.kind == 'door' for o in floor.openings)} doors (blue), "
        f"{sum(o.kind == 'window' for o in floor.openings)} windows (green), "
        f"{sum(o.kind == 'opening' for o in floor.openings)} plain gaps (orange), "
        f"{len(floor.columns)} columns (purple), {len(floor.glass)} glass partitions (light blue), {len(floor.stairs)} stairs (brown), {len(floor.rooms)} rooms (tinted), "
        f"{sum(i.kind == 'furniture' for i in floor.furnishings)} furniture (teal boxes), "
        f"{sum(i.kind == 'fixture' for i in floor.furnishings)} fixtures (pink boxes). "
        "Labels: id, then wall thickness or opening width in mm"
    )
    out.append(f'<text class="title" x="0.1" y="0.3">{escape(title)}</text>')
    out.append("</svg>")
    return "\n".join(out)
