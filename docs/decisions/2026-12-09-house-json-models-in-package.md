# house.json models live in the package; `shared/` holds the generated JSON Schema

Date: 2026-12-09

## Decision

The Pydantic models that define house.json are in
`backend/interior_design/schema/house.py`, inside the `interior_design`
package. `shared/house.schema.json` is generated from them with
`uv run python -m interior_design.schema` and committed.

## Reason

CLAUDE.md says the schema lives in `shared/`. But `shared/` is outside the
package, so an installed wheel (`uv build`) could not import models kept
there, and the core must run from the wheel alone. Keeping the models in the
package and generating the JSON Schema into `shared/` gives both: Python
code imports the models, and the Unity and Blender readers (not Python)
check against the file in `shared/`.

## Consequences

- Change the models first, bump `SCHEMA_VERSION`, regenerate
  `shared/house.schema.json`, then change readers and writers.
- CLAUDE.md's repo layout table should say `shared/` holds the generated
  schema. Not edited yet: the user owns that file.

## Schema 0.1.0, in short

A draft straight out of recognition, before geometry clean-up: wall corners
not joined, an opening is a span on a wall line (not wall + offset), a room
has a box and area but no polygon, heights are assumed defaults. Item ids
are house-wide: `<floor id>.<item id>`. Loose drawn furniture is kept under
`drawn_furniture`, outside the architecture and its hash; fixed fixtures are
inside. `style`, `variants` and `outputs` come in later versions.
