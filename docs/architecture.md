# Architecture (headless)

The product is a **headless pipeline**: one Python core that runs every step with no screen attached, three thin ways to drive it (CLI, HTTP API, queue worker), and GPU workers that run Blender, Unity and ODA with no display. The web app, the admin dashboard, the viewer and any partner integration are clients of the API. None of them holds pipeline logic.

Full reasoning: `docs/design-doc.md`. Setup: `docs/setup.md`.

## What "headless" means here

1. **Core first.** All pipeline logic lives in the `interior_design` package (`backend/interior_design/`). It has no web, UI or queue code in it. Every step is a plain function with typed inputs and outputs.
2. **Three drivers, one core.** The CLI, the API and the worker all call the same step functions. Nothing can be done from the web app that cannot also be done from the CLI or the API.
3. **Human gates are API calls, not screens.** Confirming the architecture, approving variants and asking for changes are requests with a JSON body (corrections, approval, chat message). The confirm screen is the best client for them, not the only one.
4. **Engines run without a display.** ODA under Xvfb, Blender with `-b`, Unity with `-batchmode`. Every GPU job is a command line with files in and files out.
5. **Outputs are a static bundle.** A published variant set is a folder of files (WebGL build, 360° images, stills, `manifest.json`) served from object storage or a CDN. Any viewer, ours or a builder's own site, reads the manifest.
6. **Events out, no polling.** Every state change in the project state machine is emitted as an event (webhooks for integrations, server-sent events for the web app).

## Flow

```
client (web app | CLI | integration)
  -> API: create project, upload DWG/DXF, pick main style
  -> queue -> convert (ODA, headless) -> read + floors (ezdxf) -> recognise (rules) -> interpret (agent)
  -> GATE 1: POST /confirm  (corrections JSON from any client) -> geometry clean-up -> locked, hashed architecture
  -> design 5 variants (designer agent + library search + placement) -> validator (loop back on failure)
  -> scene build (Python: scene.json + house.glb) -> GPU workers: Blender -b (stills, 360°) + Unity -batchmode (WebGL) -> render reviewer
  -> GATE 2: POST /approve -> publish static bundle + share link
  -> viewer reads manifest.json; change requests: POST /chat -> change editor -> validator -> rebuild one variant
every state change -> event (webhook / SSE)
```

## Layers

| Layer | What it is | Knows about |
|---|---|---|
| Core (`interior_design`) | Step functions, house.json models, validator, agent wrapper, run context | Files and house.json only. No HTTP, no queue, no UI |
| Drivers | `cli.py`, `api/` (FastAPI), `worker.py` (queue consumer) | The core, plus their own transport |
| Engines | Blender scripts, Unity `ProjectBuilder`, ODA converter | `scene.json` or DXF in, files out |
| Stores | Postgres (projects, runs, house.json versions, corrections), queue, object storage | Nothing above them |
| Clients | Web app, admin dashboard, viewer, partner integrations | The public API and the published manifest only |

## Step contract

Every step in `pipeline.py` has the same shape so any driver can run it:

```python
def step_name(ctx: RunContext, inp: StepInput) -> StepOutput: ...
```

- `RunContext` gives the run id, a storage handle (local folder in the CLI, object storage in production), the logger, budgets and versions. Steps never touch paths or buckets directly.
- Inputs and outputs are Pydantic models from `shared/`. Large outputs are artifacts in the run folder, referenced by key.
- A step is **idempotent**: same inputs and versions give the same outputs, so a retry or a re-run from the CLI is safe.
- A step never calls the next step. `run_pipeline` (or the worker) decides what runs next and records it.
- A step that needs a person returns a **gate** result (`awaiting_confirm`, `awaiting_approval`) and stops. The run resumes when the gate request arrives, from any client.

## Run layout (same locally and in production)

```
<run root>/<project>/
  summary.json             read + floors result (built today)
  house.json               current version; history in Postgres
  review/plan_<level>.svg  confirm bundle: plan over the drawing
  review/items.json        recognised items with confidences
  scene/scene.json         engine input: variants, furniture, lights, cameras
  scene/house.glb          engine input: the building's geometry, built once
  variants/<id>/stills/, pano/, webgl/
  publish/manifest.json    what the viewer reads
  run.json                 steps, timings, warnings, retries, cost, versions
```

Locally the root is `output/` (gitignored, holds client data). In production it is a bucket prefix.

## Drivers

| Driver | Use | Examples |
|---|---|---|
| CLI | Development, tests, staff fixes, batch runs on samples | `interior-design <file.dxf>` (built). Planned: `run`, `step <name>`, `confirm --corrections fixes.json`, `approve`, `status` |
| API | Every client in production | `POST /v1/projects`, `POST /v1/projects/{id}/files`, `GET /v1/projects/{id}/review`, `POST /v1/projects/{id}/confirm`, `POST /v1/projects/{id}/approve`, `POST /v1/projects/{id}/variants/{v}/chat`, `GET /v1/projects/{id}/events` |
| Worker | Long and GPU jobs from the queue | Recognition at scale, Blender render, Unity build |

API rules: versioned (`/v1`), OpenAPI generated from the same Pydantic models, user tokens for the web app and API keys for integrations, per-project access on every route.

## Headless engines

| Tool | Command shape | Notes |
|---|---|---|
| ODA File Converter | `xvfb-run -a ODAFileConverter ...` via ezdxf `odafc` | Server install; path from `ODA_CONVERTER_PATH` or PATH |
| Blender (Cycles) | `blender -b engine/blender/materials.blend -P engine/blender/render.py -- --scene scene.json --variant <id> --out <dir>` | GPU via CUDA/OptiX, no display needed. Version pinned in the worker image |
| Unity 6 (URP) | `Unity -batchmode -quit -projectPath <fresh copy of engine/unity> -executeMethod Interiors.Engine.HeadlessBuild.Run -scene scene.json -out <webgl dir> -logFile -` | Lightmap baking needs the GPU, so do not pass `-nographics` on bake jobs. Headless build licence to check |

Engines only import `house.glb` and draw; all geometry is made in Python. Full engine spec: `engine/SPEC.md`.

Each engine job writes a log and exits non-zero on failure, so the worker retry loop (design doc section 8) can act on it.

## Pipeline steps

| # | Step | Who does it | Runs on |
|---|---|---|---|
| 1 | Upload, DWG to DXF, units and scale check | Python + ODA (headless) | API + worker |
| 2 | Read lines, blocks, layers, text; split floors | Python (ezdxf) | Core, any driver |
| 3 | Recognise walls, doors, windows, rooms, stairs | Python rules now; trained model later | Worker |
| 4 | Interpret unclear parts (blocks, labels like "MBR") | Agent: interpreter | Worker |
| 5 | Confirm or fix low-confidence items | Architect, via `POST /confirm` (confirm screen or CLI) | Gate |
| 6 | Clean geometry, lock and hash architecture | Python | Core |
| 7 | Variant briefs: 1 main, 2 close, 2 contrast | Agent: designer | Worker |
| 8 | Library search | Python | Core |
| 9 | Place furniture, add details | Python (agent picks a layout only for level 3) | Core |
| 10 | Validate | Python | Core |
| 11 | Scene build to `scene.json` + `house.glb` | Python | Worker |
| 12 | Stills, 360°, WebGL | Blender `-b`, Unity `-batchmode` | GPU worker |
| 13 | Review renders | Agent: render reviewer | Worker |
| 14 | Approve, publish static bundle and share link | Architect via `POST /approve`; Python publishes | Gate + core |
| 15 | Chat change -> house.json edit -> step 10 | Agent: change editor | API + worker |
| 16 | Orchestrate, retry, emit events | `run_pipeline` + queue | Core + worker |
| 17 | Tag new library assets | Agent: asset tagger, once per asset | Offline |

## Still true from before

Modular monolith: one main app plus GPU workers, no microservices without a decision in `docs/decisions/`. house.json is the single source of truth, the architecture is locked after confirm, and every agent output goes through the validator.
