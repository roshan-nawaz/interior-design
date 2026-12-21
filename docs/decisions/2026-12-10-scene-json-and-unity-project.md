# Our own scene.json; a new Unity project in `engine/unity`

Date: 2026-12-10

## Decision

1. **Python makes every 3D shape.** A scene step turns house.json into
   `scene/scene.json`: ready triangles for every wall, the wall below a
   window (sill) and above an opening (lintel), window glass, door leaves,
   columns, glass partitions, floor slabs, the roof and stair steps, plus
   rooms (label and light position) and a spawn point. The engines (Unity
   for the walkthrough, Blender later for stills and 360°) only turn these
   triangles into objects, add materials, lights and a camera, and build.
2. **scene.json format is ours,** defined as Pydantic models in
   `backend/interior_design/schema/scene.py`, with the JSON Schema generated
   into `shared/scene.schema.json` (same rule as house.json, see
   `2026-12-09-house-json-models-in-package.md`).
3. **A new Unity project in `engine/unity/`** (Unity 6000.6.8f1, URP),
   built from scratch. The older prototype at `E:\interior_design_unity` is
   not used and not copied.
4. **shapely** (geometry library, plain code) is added for polygon work:
   slab outlines, stair holes and triangulating polygons.

## Reason

- "Python measures": sizes and positions stay in one place, checked by
  Python tests to ±1 cm. Unity and Blender read the same file, so the
  walkthrough and the renders always show the same building.
- Every mesh carries the house.json id it came from (`R1.W3`), so a viewer
  or the render reviewer can point back to the drawing.
- The format avoids `null` and nested arrays so Unity's built-in
  `JsonUtility` can read it with no extra package.

## Format rules (scene schema 0.1.0)

- Metres. Right-handed, **z up**, x and y as on the plan, after the floors
  are lined up (see below). The ground floor's drawing box corner
  (xmin, ymin) is the origin.
- A mesh: `vertices` is a flat list x, y, z, x, y, z ...; `triangles` is a
  flat list of vertex indices, three per triangle, counter-clockwise seen
  from outside. Each face has its own vertices (flat shading).
- Unity: a point (x, y, z) becomes (x, z, y), and each triangle's order is
  reversed (Unity is left-handed, front faces clockwise). Blender: as is.

## Floors are lined up by their columns

Floor plans are drawn side by side on one sheet, so each floor's
coordinates are shifted. The scene step finds each floor's shift by
matching its column centres with the ground floor's (the shift most column
pairs agree on, then averaged). On the first sample this matches 16 columns
for the first floor and 7 for the second, and the stairs agree. If fewer
than 3 columns match, the floor boxes' centres are lined up and a warning
is written.

This belongs in house.json (it is architecture and should be confirmed and
hashed); it moves to the geometry clean-up step when that is built.

## Known limits of the first version (grey box)

- No furniture, fixtures, textures or variants yet.
- Wall corners are joined for display only; house.json is not changed.
- Stairs are built from each floor's own drawn flights; a flight that sits
  right over a flight of the floor below is that same stair seen from above
  and is skipped. Landings are not built. If the drawn risers are too few
  to reach the floor above, the steps are capped at 0.25 m and a warning is
  written; the walkthrough also has keys to move between floors.
- Each floor's slab covers its own outline plus everything enclosed on the
  floor below (the lower floor's roof). The stair box of the floor below is
  cut out as the stair hole.
