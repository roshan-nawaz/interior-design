# Handoff: drawing to walkable 3D house (2026-12-12)

For the next session working in this repo. Read `CLAUDE.md` first, then
`engine/SPEC.md` for the 3D side. This file covers what those do not: where
each piece stands, what was decided, what is open, and how this user works.

## 1. Where it stands

Checked on 2026-12-12 with the one sample, `samples/aauto_cad_test_file.dxf`.
Every rule was tuned on that file; no other drawing has been tried.

| Pipeline step | Code | State |
|---|---|---|
| 1-2. Convert, read, split floors | `backend/interior_design/ingest/` | Working. R1 = level 0, R4 = level 1, R7 = level 2 |
| 3. Recognise | `backend/interior_design/recognition/` | Working: walls, doors, windows, columns, glass partitions, stairs, rooms, furniture, fixtures. Plain code, no AI |
| Review files | `recognition/review.py` | `review/plan_<level>.svg` and `review/items.json` |
| house.json | `schema/house.py` (0.2.0), `house_builder.py` | Working, always `status: draft`: there is no confirm step yet |
| 11. Scene build | `backend/interior_design/scene/` | Working. Writes `scene/house.glb` (all shapes) and `scene/scene.json` (1.0.0). A draft gets one grey variant |
| 12. Unity | `engine/unity/` | Builds headless from any scene.json. No WebGL yet: the module is not installed |
| 12. Blender | none | Not started; Blender is not installed |
| 4-10, 13-17 | none | Not started: interpreter, confirm, clean-up, variants, validator, render review, publish |

Results on the sample:

| | R1 | R4 | R7 |
|---|---|---|---|
| Walls | 101 | 93 | 50 |
| Doors / windows / plain gaps | 12 / 12 / 5 | 10 / 12 / 4 | 6 / 11 / 1 |
| Columns | 22 | 20 | 10 |
| Rooms | 14 | 11 | 5 |
| Furniture / fixtures | 35 / 10 | 26 / 8 | 14 / 5 |

- Scene checks: 244 walls and 71 openings match house.json, largest difference 0.10 mm.
- Unity: 629 pieces, all within 1 mm of where house.glb puts them.
- The Khronos glTF validator gave 0 errors on 2026-12-10. It has not been run
  since the frames, handles and railings were added.

## 2. How to run

```
uv sync
uv run interior-design samples/aauto_cad_test_file.dxf   # writes output/aauto_cad_test_file/
uv run python -m interior_design.schema                  # regenerates shared/*.schema.json
uv run pytest backend/tests                              # 9 wall tests
```

Unity 6000.6.8f1 is at `C:/Program Files/Unity/Hub/Editor/6000.6.8f1/Editor/Unity.exe`:

```
Unity.exe -batchmode -quit -projectPath E:/INTERIOR-DESIGN/engine/unity
  -executeMethod Interiors.Engine.HeadlessBuild.Run
  -scene E:/INTERIOR-DESIGN/output/aauto_cad_test_file/scene/scene.json
  [-out <webgl folder>] [-preview <folder for check PNGs>] -logFile <log>
```

- Exit codes: 0 built, 1 error, 2 scene rejected, 3 material missing, 4 WebGL failed.
- `-preview` writes pictures and `build_report.json`, to check a build without the editor.
- To walk the house: open `engine/unity` in Unity, choose **Interiors > Build From
  scene.json...**, then press Play. Click to look, WASD to walk, Shift to run,
  1/2/3 for floors, Esc to release the mouse.
- Close the editor before a headless build; Unity locks the project.
- Build output goes to `Assets/Generated/`, gitignored because it holds client data.

## 3. Decisions

- **Same code for every drawing.** A new drawing is new data, never new code.
- **Python makes all geometry;** Unity and Blender only load `house.glb` and draw.
  Wall pieces are built around doors and windows, never cut as holes.
- **The scene builder is in the Python package,** not in `engine/`, so an installed
  wheel can use it. The house.json and scene.json models are there for the same
  reason (`docs/decisions/2026-12-09-house-json-models-in-package.md`).
- **Draft preview:** a draft skips the hash check, gets one grey variant and is never published.
- **Unity lives in `engine/unity`.** `E:\interior_design_unity` is only a prototype: do not build there.
- **Short wall pieces, flush-face openings, walls cut under stairs, frames, handles
  and railings:** `docs/decisions/2026-12-12-short-wall-pieces-and-stair-safe-scene.md`.
- **Axes:** scene.json is z up. A point (x, y, z) is (x, z, -y) in house.glb and
  (-x, z, -y) in Unity. Every Unity build checks this and fails on a mismatch.
- **Material slots are per floor for now** (`level:<n>:wall`); per-room slots need room polygons.
- **Layer choices are replaceable:** each is one `pick_*` function in `recognition/floor.py`.
- **Variants:** 1 main, 2 close, 2 contrast. v1 changes finishes and swaps furniture in place.

## 4. Open points

For the user or the architect to check:
- R4 OP1 and OP2 (front) are plain openings, with door frames drawn on `BELOW`.
- R7 WIN7 and WIN10 (stairwell): an outer glazing line beside WIN8.
- Door swings found on `BELOW` (balcony doors) have low confidence.
- The wide glazed openings may be sliding doors; a plan cannot tell.
- The R1 front entrance has no door, and VERANDAH has no closed outline.
- Some rooms measure bigger than their label (BEDROOM 01). Not investigated.
- The 400 mm pieces are real pilasters (settled 2026-12-09). Keep them.

Known limits:
- Stairs need UP/DN text and a dog-leg shape; spiral stairs are not handled.
- Each floor slab is one rectangle, so an L-shaped house gets slab over the garden.
- Heights are project defaults, not from the drawing.
- In the per-floor check pictures, names of rooms on other floors float in the air:
  labels and lights are not grouped by floor. The walkthrough is not affected.
- No furniture in 3D yet.

## 5. Next steps

1. The user walks the house in Unity and says what looks wrong.
2. Try more drawings. This is the biggest risk; the user had none to hand on 2026-12-09.
3. Install the WebGL module in Unity Hub and test `-out`, which has never been run.
4. Furniture in 3D. There is no asset library or `assets/` folder yet.
5. Confirm step: apply corrections, save them as training data, lock and hash.
6. Geometry clean-up: joined corners, room polygons, openings as wall + offset.
7. Blender stills and 360° pictures.

Rest of the 3D work (lightmaps, variant switcher, fresh project copy per job): `engine/SPEC.md`.

## 6. Out of step (flagged, not fixed)

- Steps are still `step(run)`, not `step(ctx, inp) -> StepOutput`; terminal code is in
  `pipeline.py`, not `cli.py`.
- `docs/decisions/2026-12-10-scene-json-and-unity-project.md` describes the old
  scene.json with triangles inside it. `engine/SPEC.md` replaced that.
- `CLAUDE.md` says the schema is in `shared/`; only the generated JSON Schema is. The
  Layers table in `docs/architecture.md` still says Unity `ProjectBuilder`.
- Only the wall finder has tests, and there is no `expected.json`. The user said no
  tests for now.
- The prototype folder still holds files added on 2026-12-10 (`SceneData.cs`,
  `SceneBuilder.cs`, `Label.shader`, `Built/`). The user was asked about removing
  them and has not answered.
- The repo root may still hold duplicates of files in `docs/`; ask before deleting.
- Design doc (https://claude.ai/artifact/YA5vAvndaXMar3fns8NYtF): section 18 and the
  section 3 diagram are outdated.
- Git: one commit, `be4631b`. The scene builder, `engine/` and the 2026-12-12 fixes
  are not committed. The user commits.

## 7. Working with this user

- Before editing, say in plain words which files change and why. If they stop an
  edit to ask a question, answer it and wait for a go-ahead.
- Small steps, short answers, plain language.

## 8. What the sample holds

| Layer | Content |
|---|---|
| `WALL` | Walls, nearly all single lines |
| `COLUMN` | Columns, as closed shapes and circles |
| `DW`, `A-TDOOR-1` | Doors and windows |
| `BELOW` | Stairs, and some balcony door swings |
| `Glass Partition` | Shower screens |
| `Fixtures`, `FIXTURE`, `KITCHEN APP` | Fixtures |
| `A-FURN`, `A-FURN-8`, `FURNITURE`, `FUR-F` | Furniture |

Units are mm. The plans sit inside a block, so get a floor's entities with
`entities_in` (`ingest/floors.py`); a plain modelspace query finds nothing.
