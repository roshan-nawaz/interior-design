"""The full pipeline: drawing in, results out.

Each step is a function that takes the shared `PipelineRun`, does one job,
and stores its result on it. To add a step: write the function and add it
to STEPS in the right place.

Run from the command line:
    interior-design <drawing.dwg | drawing.dxf> [--out DIR]
Results are written to output/<drawing name>/ (or DIR), see `save`.
Or from code:
    from interior_design.pipeline import run_pipeline
    run = run_pipeline("drawing.dwg", out_dir="output/drawing")
"""

import argparse
import json
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from interior_design.house_builder import draft_house
from interior_design.ingest.converter import dwg_to_dxf
from interior_design.ingest.reading import DrawingSummary, read_dxf
from interior_design.recognition import review
from interior_design.recognition.floor import FloorItems, recognise_floors
from interior_design.scene import GEOMETRY_FILE, SceneBuild, build_scene
from interior_design.schema import House

log = logging.getLogger("pipeline")


@dataclass
class PipelineRun:
    """Everything one run knows so far. Each step fills in its part."""

    source: Path
    out_dir: Path | None = None  # where `save` writes results; None = write nothing
    dxf_path: Path | None = None  # step 1
    summary: DrawingSummary | None = None  # step 2 (includes the floor split)
    floors: list[FloorItems] = field(default_factory=list)  # step 3: walls and openings per floor
    house: House | None = None  # step 3: the draft house.json, built from `floors`
    scene: SceneBuild | None = None  # step 4: scene.json + house.glb, built from `house`
    warnings: list[str] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)  # step name -> seconds
    saved: list[Path] = field(default_factory=list)  # files written by `save`


class PipelineError(Exception):
    """A step failed. The message names the step."""


# --------------------------------------------------------------------------- steps


def convert(run: PipelineRun) -> None:
    """Step 1: DWG -> DXF (a DXF input is only checked)."""
    run.dxf_path = dwg_to_dxf(run.source)


def read(run: PipelineRun) -> None:
    """Step 2: read the DXF, split it into floors, collect warnings."""
    run.summary = read_dxf(run.dxf_path)
    run.warnings += run.summary.warnings


def recognise(run: PipelineRun) -> None:
    """Step 3: find the walls, doors, windows, columns, glass partitions, stairs, rooms,
    furniture and fixtures on each floor.

    Opens the DXF again: the read step keeps a summary, not the drawing itself.
    """
    if run.summary.to_metres is None:
        run.warnings.append("Walls not recognised: the drawing's units are unknown.")
        return
    run.floors = recognise_floors(run.dxf_path, run.summary.floors, run.summary.to_metres)
    for floor in run.floors:
        run.warnings += floor.warnings
    run.house = draft_house(run.dxf_path, run.summary, run.floors)


def scene(run: PipelineRun) -> None:
    """Build house.glb (every shape of the building) and scene.json (variants,
    lights, rooms, arrival spot) from the house, for Unity and Blender.
    Spec: engine/SPEC.md, step A.

    A draft house is built too, with one plain grey variant, so it can be
    walked and checked before the architect confirms it.
    """
    if run.house is None:
        return
    run.scene = build_scene(run.house, project=run.source.stem)
    run.warnings += run.scene.scene.warnings


def save(run: PipelineRun) -> None:
    """Last step: write everything the run found to run.out_dir.

    summary.json holds units, every layer with its entity count, blocks,
    texts, each region (floor plans and the rest) with its own layer counts,
    warnings and step timings. house.json is the draft house (not yet
    confirmed by the architect). scene/house.glb holds the building's shapes and
    scene/scene.json what the engines need besides. review/items.json holds the recognised walls,
    doors and windows, and review/plan_<level>.svg shows them over each
    floor's drawing.
    Skipped when out_dir is None.
    """
    if run.out_dir is None:
        return
    run.out_dir.mkdir(parents=True, exist_ok=True)
    drawing = run.summary.to_dict()
    drawing.pop("warnings", None)  # listed once, at the top
    result = {
        "source": str(run.source),
        "dxf": str(run.dxf_path),
        "warnings": run.warnings,
        "timings_s": run.timings,
        "floors": [r.id for r in run.summary.floors],  # plan regions, lowest level first
        "drawing": drawing,
    }
    path = run.out_dir / "summary.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    run.saved.append(path)

    if run.house is not None:
        path = run.out_dir / "house.json"
        path.write_text(run.house.model_dump_json(indent=2), encoding="utf-8")
        run.saved.append(path)

    if run.scene is not None:
        scene_dir = run.out_dir / "scene"
        scene_dir.mkdir(exist_ok=True)
        path = scene_dir / GEOMETRY_FILE
        path.write_bytes(run.scene.glb)
        run.saved.append(path)
        path = scene_dir / "scene.json"
        path.write_text(run.scene.scene.model_dump_json(indent=2), encoding="utf-8")
        run.saved.append(path)

    if not run.floors:
        return
    review_dir = run.out_dir / "review"
    review_dir.mkdir(exist_ok=True)
    path = review_dir / "items.json"
    path.write_text(json.dumps(review.items(run.floors), indent=2, ensure_ascii=False), encoding="utf-8")
    run.saved.append(path)
    levels = [f.level for f in run.floors]
    for floor in run.floors:
        # named by level; by region id when the level is unknown or shared by two plans
        name = floor.level if floor.level is not None and levels.count(floor.level) == 1 else floor.region_id
        path = review_dir / f"plan_{name}.svg"
        path.write_text(review.plan_svg(floor), encoding="utf-8")
        run.saved.append(path)


STEPS = [
    convert,
    read,
    recognise,  # walls, doors, windows, columns, glass, stairs, rooms, furniture, fixtures per floor
    scene,  # 3D shapes from the house
    save,  # keep last
]


# --------------------------------------------------------------------------- runner


def run_pipeline(source: str | Path, out_dir: str | Path | None = None) -> PipelineRun:
    """Run every step in order and return what they produced.

    With `out_dir`, the results are also written there (see `save`).
    """
    run = PipelineRun(source=Path(source), out_dir=Path(out_dir) if out_dir is not None else None)
    for step in STEPS:
        name = step.__name__
        log.info("step %s ...", name)
        start = time.perf_counter()
        try:
            step(run)
        except Exception as exc:
            raise PipelineError(f"step '{name}' failed: {exc}") from exc
        run.timings[name] = round(time.perf_counter() - start, 2)
        log.info("step %s done in %.2fs", name, run.timings[name])
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the drawing pipeline on one file.")
    parser.add_argument("source", help="path to a .dwg or .dxf drawing")
    parser.add_argument(
        "--out",
        help="folder for the results (default: output/<drawing name> in the current folder)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    out_dir = Path(args.out) if args.out else Path("output") / Path(args.source).stem
    run = run_pipeline(args.source, out_dir=out_dir)
    _report(run)


def _report(run: PipelineRun) -> None:
    s = run.summary
    print(f"\nDXF:    {run.dxf_path}")
    print(f"Units:  {s.units}   Size: {s.size_m} m")
    print(f"Floors: {len(s.floors)}")
    for f in s.floors:
        level = f"level {f.level}" if f.level is not None else "level ?"
        print(f"  {f.id}  {level:9} {f.level_label or '':14} {f.size_m[0]} x {f.size_m[1]} m"
              f"   ({f.level_source or 'no clue found'})")
    if run.floors:
        print("Walls:")
    for f in run.floors:
        thick = Counter(round(w.thickness_m * 1000) for w in f.walls)
        thick_text = ", ".join(f"{n} x {mm} mm" for mm, n in sorted(thick.items()))
        print(f"  {f.region_id}  {len(f.walls):3} walls, {sum(w.length_m for w in f.walls):.1f} m"
              f"   layers: {', '.join(f.wall_layers) or 'none'} (by {f.wall_layer_source})   {thick_text}")
    if run.floors:
        print("Doors and windows:")
    for f in run.floors:
        kinds = Counter(o.kind for o in f.openings)
        unsure = sum(o.confidence < 0.7 for o in f.openings)
        print(f"  {f.region_id}  {kinds['door']:2} doors, {kinds['window']:2} windows, {kinds['opening']:2} plain gaps"
              f"   layers: {', '.join(f.opening_layers) or 'none'} (by {f.opening_layer_source})"
              f"   {unsure} to check (confidence under 0.7)")
    if run.floors:
        print("Columns:")
    for f in run.floors:
        sizes = Counter(
            f"{round(c.width_m * 1000)} dia" if c.shape == "round"
            else f"{round(c.width_m * 1000)} x {round(c.depth_m * 1000)}" for c in f.columns
        )
        size_text = ", ".join(f"{n} of {size} mm" for size, n in sizes.most_common())
        print(f"  {f.region_id}  {len(f.columns):2} columns   layers: {', '.join(f.column_layers) or 'none'}   {size_text}")
    if run.floors:
        print("Glass partitions:")
    for f in run.floors:
        lengths = ", ".join(f"{g.id} {g.length_m} m" for g in f.glass)
        print(f"  {f.region_id}  {len(f.glass):2} found   layers: {', '.join(f.glass_layers) or 'none'}   {lengths}")
    if run.floors:
        print("Stairs:")
    for f in run.floors:
        if not f.stairs:
            print(f"  {f.region_id}  none found")
        for s in f.stairs:
            flights = ", ".join(f"{fl.risers} risers x {round(fl.width_m * 1000)} mm wide" for fl in s.flights)
            print(f"  {f.region_id}  {s.id}: {len(s.flights)} flight(s): {flights}   label: {s.label or 'none'}"
                  f"   layer: {s.layer} (by {f.stair_layer_source})   confidence {s.confidence}")
    if run.floors:
        print("Rooms:")
    for f in run.floors:
        print(f"  {f.region_id}  {len(f.rooms)} rooms")
        for r in f.rooms:
            size = f"{r.width_m} x {r.depth_m} m, {r.area_m2} m2" if r.box else "no closed outline"
            if r.box and not r.enclosed:
                size += " (open area)"
            written = f"   label says {r.label_size_m[0]} x {r.label_size_m[1]}" if r.label_size_m else ""
            shared = f"   shared with {', '.join(r.shares_space_with)}" if r.shares_space_with else ""
            print(f"      {r.id:5} {r.name or '(no label)':22} {size}{written}{shared}   confidence {r.confidence}")
    if run.floors:
        print("Furniture and fixtures:")
    for f in run.floors:
        for kind in ("furniture", "fixture"):
            found = [i for i in f.furnishings if i.kind == kind]
            names = Counter(i.name for i in found if i.name)
            named = ", ".join(f"{n} x {name}" for name, n in names.most_common())
            print(f"  {f.region_id}  {len(found):3} {kind:9}  named: {named or 'none'}"
                  f"   unnamed: {sum(i.name is None for i in found)}")
    if run.house is not None:
        items = sum(
            len(getattr(fl, kind)) for fl in run.house.architecture.floors
            for kind in ("walls", "openings", "columns", "glass", "stairs", "rooms", "fixtures")
        )
        print(f"House:  {run.house.meta.status}, schema {run.house.meta.schema_version}, "
              f"{len(run.house.architecture.floors)} floors, {items} architecture items, "
              f"{len(run.house.drawn_furniture)} drawn furniture")
    if run.scene is not None:
        sc = run.scene.scene
        print(f"Scene:  {sc.status}, {len(run.scene.glb) / 1e6:.2f} MB house.glb, variants: {', '.join(v.id for v in sc.variants)}")
        for fl in sc.floors:
            mine = [p for p in run.scene.pieces if p.level == fl.level]
            triangles = sum(len(p.faces.triangles) for p in mine)
            print(f"  {fl.id}  level {fl.level}  at {fl.elevation} m   {len(mine)} pieces, {triangles} triangles"
                  f"   lined up by: {fl.aligned_by}")
        print(f"  checks: {sc.checks.walls} walls and {sc.checks.openings} openings match house.json "
              f"(largest difference {sc.checks.max_error_m * 1000:.2f} mm), hash: {sc.checks.hash}")
    if run.warnings:
        print("Warnings:")
        for w in run.warnings:
            print(f"  - {w}")
    print(f"Time:   {run.timings}")
    for path in run.saved:
        print(f"Saved:  {path}")


if __name__ == "__main__":
    main()
