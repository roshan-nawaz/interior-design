# Engine spec: automated 3D building

Dec 10, 2026 · lives at `engine/SPEC.md`

## 1. Goal

Turn any confirmed house.json into a walkable WebGL build, stills and 360° panoramas **with the same code for every drawing**. Nobody opens Unity or Blender for a project, and nobody writes a script for a drawing. A new drawing is new data, never new code.

## 2. Rules

1. **All engine code lives in `engine/`; the scene builder lives in the Python core.** `engine/` holds what runs inside Unity and Blender. The Python scene builder that makes the geometry is a pipeline step like the others, so it lives in the package at `backend/interior_design/scene/` and ships with it. The Unity prototype folder is frozen reference. No automation code is added to it, and the pipeline never runs it. Anything worth keeping from it (wall and stair ideas, the first-person controller, the variant switcher) is rewritten into `engine/`.
2. **Drawing-specific facts live only in data**: house.json, `scene.json`, `house.glb` and the asset manifest. Code in `engine/` and in the scene builder never mentions a project, size or file name of a real drawing. A CI check fails if it does.
3. **Python makes all geometry.** Walls, openings, slabs, ceilings, room floors and stairs are built in Python from house.json and written as a glTF binary (`house.glb`). Unity and Blender only import it, apply materials, place furniture, light and render. They never compute or cut a wall.
4. **Engines are written once and run headless.** One Unity entry point and one Blender script, run from the command line on a GPU worker. Files in, files out, a log, exit code 0 or not.
5. **One geometry, many variants.** The architecture is identical in every variant, so `house.glb` is built once per project. A variant is only a material map, a furniture list and a lighting setup.
6. **Every Unity job gets a fresh copy** of the template project, so two projects can build at once on one worker and nothing from one project leaks into the next.
7. **Drafts can be previewed.** Before the architect confirms, house.json is a draft with no architecture hash. The scene builder still builds it, marks `scene.json` as `"status": "draft"` and gives it one plain grey variant (`draft`: neutral grey walls and floors, clear glass, no furniture), so every draft can be walked and checked. The hash check applies only to a confirmed house; a draft is never published.

## 3. Folder layout

```
backend/interior_design/scene/   Python, part of the pipeline core (step 11)
  build_scene.py           house.json -> scene.json + house.glb
  walls.py                 wall pieces, with the pieces around each opening
  slabs.py                 floors, ceilings, per-room floor and ceiling pieces
  stairs.py                parametric stairs from house.json stair records
  openings.py              door and window frames, leaves and glazing from parametric rules
  cameras.py               still and 360° camera spots per room
  lights.py                light positions per room from rules + variant
  gltf_writer.py           glTF 2.0 binary with node names and extras

engine/
  SPEC.md                  this file
  unity/                   template Unity 6 (URP) project, never opened per project
    Assets/Engine/Editor/HeadlessBuild.cs    the one build entry point
    Assets/Engine/Editor/SceneAssembler.cs   import glb, apply materials, place furniture
    Assets/Engine/Editor/LightingBaker.cs    bake one lightmap set per variant
    Assets/Engine/Runtime/                   viewer runtime: walk controller, variant and floor switch, manifest loader
    Assets/Engine/Materials/                 material library (ids match the asset manifest)
    Packages/manifest.json                   glTF importer and URP, versions pinned
  blender/
    render.py              one script: import glb, apply variant, render stills and 360°
    materials.blend        material library, same ids as Unity
  tests/                   headless smoke tests for both engines

backend/tests/             golden-sample tests for the scene builder
```

## 4. Inputs and outputs

| Step | Input | Output | Runs on |
|---|---|---|---|
| A. Scene build | house.json (architecture + variants; a draft gets the draft variant), asset manifest | `scene/scene.json`, `scene/house.glb` | CPU worker, Python |
| B. Walkthrough build | `scene.json`, `house.glb`, furniture GLBs from the library | `variants/webgl/` (one build, all variants) | GPU worker, Unity batchmode |
| C. Stills and 360° | `scene.json`, `house.glb`, furniture GLBs | `variants/<id>/stills/`, `variants/<id>/pano/` | GPU worker, Blender `-b` |
| D. Publish | All of the above | `publish/manifest.json` | Python |

B and C run in parallel once A is done. Paths are inside the run folder (`docs/architecture.md`). Step D refuses a draft.

## 5. Step A: scene builder (Python)

**Geometry rules, applied the same way to every drawing**

| Element | From house.json | How it is built |
|---|---|---|
| Wall | Centre line, thickness, height, floor | Box along the centre line; joints mitred where walls meet |
| Door and window openings | Wall, offset, width, sill, head, type | No holes are cut. The wall is built as pieces around the opening: the solid wall either side, a lintel piece above every door and window, a sill piece below every window. Frame and leaf or glazing from parametric rules per type |
| Floor slab | Floor outline, slab thickness, elevation | Extruded polygon |
| Room floor and ceiling | Room polygon | One flat piece per room, so each room can take its own finish |
| Stairs | Start, direction, width, rise, run, steps | Parametric flight and landing |
| Columns, fixed fixtures | Position, footprint, height or asset id | Box, or an asset placed at the drawn spot |
| Skirting | Room polygon minus door openings | Swept profile, height from the variant |

Building pieces instead of cutting holes gives the same shape, keeps every piece an exact box, and never fails the way boolean cuts can on odd shapes.

**Coordinates and units.** house.json is metres, z up. glTF is metres, y up. The scene builder converts once; engines never convert geometry again.

**Node naming and extras.** Every node is named `<floor>/<kind>/<id>` (for example `L1/wall/W17`, `L0/room_floor/R03`) and carries glTF `extras`:

```json
{ "kind": "wall", "id": "W17", "floor": 1, "room_ids": ["R03", "R04"],
  "surfaces": { "side_a": "room:R03:wall", "side_b": "room:R04:wall" } }
```

Each surface gets a **material slot** id such as `room:R03:floor` or `room:R03:wall`. Variants never touch geometry; they map slots to materials.

**scene.json** (schema in `shared/`, versioned like house.json):

```json
{
  "schema_version": "1.0.0",
  "project": "p_123", "status": "confirmed", "architecture_hash": "…",
  "geometry": "house.glb",
  "floors": [{ "level": 0, "elevation": 0.0, "height": 3.0 }],
  "variants": [{
    "id": "v1", "role": "main", "style": "japandi",
    "materials": { "room:R03:floor": "oak_natural", "room:R03:wall": "paint_warm_white" },
    "furniture": [{ "asset": "sofa_041", "room": "R03", "pos": [2.4, 1.1, 0.0], "yaw": 90 }],
    "lights":    [{ "type": "ceiling", "room": "R03", "pos": [3.0, 2.0, 2.9], "kelvin": 2700, "lumens": 1600 }]
  }],
  "cameras": [{ "room": "R03", "kind": "still", "pos": [0.6, 0.6, 1.5], "look_at": [3.5, 2.5, 1.2] },
              { "room": "R03", "kind": "pano",  "pos": [2.5, 2.0, 1.5] }],
  "spawn": { "floor": 0, "pos": [1.0, 0.5, 0.0], "yaw": 0 }
}
```

A draft has `"status": "draft"`, an empty `architecture_hash` and the single `draft` variant.

Furniture positions here are in house.json coordinates (metres, z up); each engine's importer converts them with one documented rule.

**Checks before handing over** (fail the step, don't build):
- Every measured wall length, opening width and room area in `house.glb` within ±1 cm of house.json.
- For a confirmed house: `architecture_hash` matches the confirmed hash. A draft skips this check and is marked as a draft.
- Every material id and asset id exists in the manifest; every slot in the glb has a material in every variant.

## 6. Step B: walkthrough build (Unity, headless)

**Command** (same for every project):

```
Unity -batchmode -quit -projectPath <fresh copy of engine/unity> \
  -executeMethod Interiors.Engine.HeadlessBuild.Run \
  -scene <run>/scene/scene.json -out <run>/variants/webgl -logFile -
```

**What `HeadlessBuild.Run` does, in order:**
1. Read and validate `scene.json` against its schema; exit 2 on a schema error.
2. Import `house.glb` with the glTF importer package into a generated scene. Nothing is hand-placed.
3. Fetch each furniture asset's GLB from the library cache, import it, place it by `pos` and `yaw`.
4. For each variant: assign materials to slots from the material library, add lights, bake a lightmap set (GPU lightmapper), store it under the variant id.
5. Add the runtime prefab: walk controller, spawn point, variant switcher (Main, Close, Contrast groups), floor switcher.
6. Apply WebGL settings: texture compression, Brotli, memory size, quality level for phones.
7. Build WebGL to `-out`, write `build_report.json` (size, time, bake time, warnings), exit 0. Any error: log it and exit non-zero.

**Variants at runtime.** One build holds all variants. Switching loads that variant's furniture set, material map and lightmap set. Geometry never changes.

**Not allowed:** project-specific scenes saved in the template, editor tools that need clicking, `-nographics` on bake jobs (baking needs the GPU), building or cutting any geometry.

## 7. Step C: stills and 360° (Blender, headless)

```
blender -b engine/blender/materials.blend -P engine/blender/render.py -- \
  --scene <run>/scene/scene.json --variant v1 --out <run>/variants/v1
```

`render.py` imports `house.glb`, links materials by the same ids as Unity, places furniture and lights, then renders each `still` camera and each `pano` camera (equirectangular) with Cycles on the GPU. Samples and resolution come from one settings block in the script, not from the project. Runs once per variant; variants run in parallel when GPUs allow.

## 8. Asset and material library

- One id per asset and per material, shared by Unity, Blender and the manifest.
- Furniture is stored as normalised GLB (metres, origin at floor centre, front facing +y in house coordinates).
- Materials exist twice, once as a Unity URP material and once in `materials.blend`, made from the same texture set. A check fails if an id exists in one and not the other.
- The draft variant's materials (`draft_wall`, `draft_floor`, `draft_glass` and so on) are part of the library like any other.
- Workers keep a local cache of library files keyed by library version.

## 9. Failure handling

| Failure | Behaviour |
|---|---|
| scene.json schema error | Exit 2; step fails at once, no retry; staff see the error |
| Missing asset or material id | Caught in step A checks; back to the validator, never reaches the engine |
| Unity or Blender crash or timeout | Retry the job twice (design doc section 8), then Needs staff |
| Bake too slow or build too big for phones | Warning in `build_report.json`; lower bake quality preset once, then flag |
| glb dimension check fails | Step A fails; this is a bug in the scene builder, never patched by hand |

## 10. Tests

| Test | Checks |
|---|---|
| Scene builder golden samples | Each sample in `samples/` produces a glb whose measured dimensions match `expected.json` within ±1 cm |
| No per-drawing code | CI fails if `engine/` or the scene builder contains a sample's file name or project id |
| Unity smoke | Headless build of a small synthetic house on a worker image, exit 0, WebGL loads, every variant switches |
| Blender smoke | One still and one pano of the synthetic house, exit 0, image not blank |
| Parity | Same material ids in Unity and Blender libraries |
| Phone budget | Build size and load time on a mid-range phone within the design doc targets |

## 11. Build order

1. `scene.json` schema in `shared/`, synthetic test house (two rooms, one door, one window, one stair).
2. Python scene builder: wall pieces around openings, slabs, room floors, glb writer, dimension check, draft variant.
3. Fresh Unity template in `engine/unity/` with `HeadlessBuild.Run`: import glb, materials, the draft variant, no bake. Run it headless on a worker.
4. Furniture placement and the runtime viewer (walk, switch variants and floors).
5. Lightmap bake per variant.
6. Blender `render.py`: stills, then 360°.
7. Run all of it on the real sample drawing with no code change; then on each new sample.

## 12. Open decisions

- [ ] glTF importer for Unity: glTFast (Unity's maintained package) proposed; pin the version.
- [ ] Unity licence that allows headless builds on our servers.
- [ ] Later option: build the WebGL viewer once and load each project's glb at runtime, with lighting baked in Blender into the textures. That removes the per-project Unity build but needs a phone test. Unity per project stays for v1.
- [ ] Bake quality presets and time budget per variant.
- [ ] Fresh copy per job: copy the template with its Unity `Library` cache already built, or every job re-imports and recompiles shaders (minutes per job).
- [ ] "No per-drawing code" check: limited to file names, project ids and hashes. Room words (KITCHEN, TOILET) appear in generic recognition rules, so checking room labels would fail on correct code.
- [ ] Lightmap sets for 5 variants in one WebGL build may be too large for phones; measure early.
- [ ] Until the confirm step and geometry clean-up exist, house.json has no room polygons, no opening offsets and no joined corners. The scene builder works from what the draft has (opening spans, room boxes) and moves to the spec's inputs as those steps arrive.
