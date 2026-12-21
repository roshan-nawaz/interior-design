# CAD to Immersive Interiors

We turn an architect's AutoCAD drawing (DWG/DXF) into a walkable 3D house, generate **5 interior variants** from it (1 main style, 2 close, 2 contrast) **without changing the architecture**, and deliver a WebGL walkthrough, still renders and 360° views through one share link. B2B: architects upload, correct and approve; builders buy and share; homebuyers view.

The system is **headless**: one Python core runs every step with no screen attached; the CLI, the API and queue workers are thin drivers over it; screens are API clients.

- Architecture and the headless rules: @docs/architecture.md
- Full design doc (variants, validator, loops, state machine): `docs/design-doc.md`. Read the section you need, not the whole file.
- Setup: @docs/setup.md

## Commands

```
uv sync                                                    # Python 3.12 + locked deps; installs the package editable
uv run interior-design samples/aauto_cad_test_file.dxf     # read + floors; expect 3 floors (levels 0, 1, 2)
uv run interior-design <file.dxf> --out <folder>           # results go to output/<name>/summary.json by default
uv run pytest backend/tests                                # unit + golden-sample tests
uv build                                                   # wheel in dist/
```

Planned CLI subcommands (build them as the steps arrive, keep them in step with the API): `run`, `step <name>`, `confirm --corrections <file>`, `approve`, `status`.

## Hard rules

- **Architecture is locked.** No step may change walls, openings, room shapes, floor heights or dimensions from the drawing. Variants change only finishes, furniture, decor and lighting.
- **Python measures; agents name and design.** Geometry is computed in Python from the DXF and checked to ±1 cm (an internal target, not a customer promise). An LLM never produces a coordinate or size.
- **LLMs never read the raw DXF.** ezdxf reads it; an agent sees only a short summary or a cropped image.
- **Every agent output goes through the validator** before anything is built. On failure, send the structured errors back to the agent within the loop limit; never skip it.
- **house.json is the single source of truth.** Schema in `shared/`: change the schema first, then readers and writers. Any write whose architecture hash differs from the confirmed one is rejected.
- **Save every architect correction.** It is our training data.
- **Plain code, not agents,** for anything with one right answer: conversion, geometry, checks, scene building, rendering, orchestration.

## Headless rules

- **Core has no transport.** Nothing in `backend/interior_design/` imports FastAPI, the queue client or anything UI. HTTP lives in `api/`, the queue in `worker.py`, the terminal in `cli.py`.
- **Step contract.** Each step is `step(ctx: RunContext, inp: StepInput) -> StepOutput` with Pydantic models from `shared/`. Steps use `ctx` for storage, logging, budgets and versions, never raw paths or buckets. Steps are idempotent and never call the next step; `run_pipeline` decides order.
- **Gates are requests.** A step that needs a person returns `awaiting_confirm` or `awaiting_approval` and stops. Confirm, approve and chat changes arrive as JSON through the API or CLI. Never block on input or open a window.
- **Parity.** Anything the web app can do must exist as an API route and a CLI command. No business logic in `frontend/`.
- **Engines run without a display.** ODA via `xvfb-run`, Blender with `-b -P`, Unity with `-batchmode -quit -executeMethod Interiors.Engine.HeadlessBuild.Run`. Files in, files out, log to stdout, non-zero exit on failure. Don't add `-nographics` to Unity jobs that bake lighting.
- **Same run layout everywhere.** `output/<project>/` locally, a bucket prefix in production (layout in `docs/architecture.md`). `output/` holds client data and is gitignored.
- **Every state change is an event** (webhook, server-sent event). Clients don't poll.

## Agents (only these five)

1. Drawing interpreter: odd blocks, room labels, layer meanings.
2. Designer: style brief and picks per variant, within styles Python chose.
3. Render reviewer: flags obvious problems in renders.
4. Change-request editor: chat message to house.json edits on one variant.
5. Asset tagger (optional): tags a new library model once.

Each returns structured output against a schema in `shared/`, runs on its model tier behind one wrapper, and has a per-call and per-project budget. Agents never decide what runs next.

## Repo layout (modular monolith)

| Folder | What's in it |
|---|---|
| `backend/interior_design/` | Headless core: `pipeline.py`, `ingest/` (converter, reading, floors), recognition, geometry, scene builder (`scene/`: house.json to `scene.json` + `house.glb`), validator, agents |
| `backend/` | Drivers around the core: `cli.py`, `api/`, `worker.py`; accounts, projects, events. Tests in `backend/tests/` |
| `frontend/` | API clients: upload, confirm screen, chat, viewer |
| `workers/` | GPU job runners (Blender, Unity) and their images. Tests in `workers/tests/` |
| `engine/` | Unity template project and Blender script: `scene.json` + `house.glb` in, WebGL build and renders out. They never build geometry. Spec: `engine/SPEC.md` |
| `shared/` | house.json schema and step models used by backend and workers |
| `infra/`, `e2e/`, `samples/`, `assets/`, `docs/` | Deploy; full-pipeline tests; real drawings with `expected.json`; asset manifest (files in object storage, never git); docs and `docs/decisions/` |

One main app plus GPU workers. Do not split into services without a decision in `docs/decisions/`.

## Working conventions

- Test every change against the drawings in `samples/` and their expected results. A change that breaks a sample's expected result doesn't merge.
- Units come from `$INSUNITS` and are converted to metres once, in the read step. Defaults unless the drawing says otherwise: wall 3.0 m, slab 150 mm, sill 0.9 m, door and window head 2.1 m.
- Every loop has a limit and an on-exhaustion action (design doc section 8). The same error twice ends the loop.
- Secrets (`.env`, LLM keys, storage keys) never go in git. Samples are real client drawings: the repo stays private.
- Record each tech decision in `docs/decisions/` with the date and the reason.
