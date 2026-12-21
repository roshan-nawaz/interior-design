# CAD to Immersive Interiors — Design Doc

Dec 8, 2026 · @gptUser · revised for the headless architecture

## 1. Overview

We turn an architect's AutoCAD drawing (DWG or DXF) into one shareable link: a walkable 3D house, 5 interior design variants built around a style the architect or builder picks, still renders and 360° views. The architecture in every variant is exactly the drawing's; only finishes, furniture, decor and lighting change. Python computes all geometry, AI agents name things and make design choices, and the architect confirms what we read before anything is built.

| User | What they do | What they need from us |
| --- | --- | --- |
| Architect | Uploads the drawing, picks the main style, corrects what we misread, approves variants | A fast confirm screen; dimensions they can trust |
| Builder | Buys the service, shares links with buyers | Good-looking variants, a link that works on any phone |
| Homebuyer | Opens the link | Walkthrough, 360°, gallery, switching between variants |

**Goals**

- One upload produces a link with 5 interior variants (the chosen style, 2 close to it, 2 in contrast), a walkthrough, stills and 360° views.
- Every dimension matches the drawing to ±1 cm.
- The architect spends minutes, not hours, on corrections, and every correction is kept as training data.
- The link works in a phone browser and VR headset with nothing to install.
- Several variants from one layout, with the architecture guaranteed unchanged. Tools like Propall deliver one model in about 2 days; this is our edge.

**Non-goals for v1**

- Changing the architecture: moving walls, resizing rooms, adding or removing openings.
- Scanned images or PDFs as input. Vector DWG/DXF only; raster images inside a DXF are flagged, not read.
- Microservices. One main app plus GPU workers until a decision in `docs/decisions/` says otherwise.
- A trained recognition model. That comes after we hold enough corrected drawings.

**Success criteria** (measured per project, reported on the admin dashboard)

| Measure | Target |
| --- | --- |
| Locked architecture matching the drawing within ±1 cm | 100% of measured dimensions |
| Architecture changes found in any variant | 0 |
| Time from upload to confirm screen | ≤ 10 min |
| Architect corrections per drawing | Falling release on release; first target set after 10 samples |
| Variants passing the validator on the first attempt | ≥ 70% |
| Close variants judged similar to the main style, and contrasts judged clearly different, in a blind check by architects | ≥ 80% |
| Time from architect confirm to link with all variants | ≤ 24 h |
| Walkthrough on a mid-range phone | Loads in ≤ 20 s, runs at ≥ 30 fps |
| GPU cost per variant | Target set after the first 5 real projects |

Targets are provisional until measured on the first 10 sample drawings.

## 2. Design principles

1. **Architecture is locked.** No step may change walls, openings, room shapes, floor heights or dimensions from the drawing. Variants change only finishes, furniture, decor and lighting.
2. **Python measures; agents name and design.** Geometry is computed in Python from the DXF, never guessed by an LLM. Dimensions match the drawing to ±1 cm.
3. **LLMs never read the raw DXF.** ezdxf reads the file; an agent sees a short text summary or a cropped image of the unclear part only.
4. **Every agent output passes the validator.** Failing output goes back to the agent with the errors; nothing is built from unvalidated output.
5. **house.json is the single source of truth.** Every step reads it and writes only its own part. Its schema lives in `shared/`; the schema changes first, readers and writers after.
6. **Plain code for anything with one right answer.** File conversion, geometry, checks, scene building, rendering and orchestration contain no agents.
7. **Humans confirm, agents propose.** The architect confirms the architecture and approves variants; no link is published without that approval.
8. **Every correction is training data.** Each architect fix on the confirm screen is stored with the before and after, and feeds the label cache now and a trained model later.
9. **Each step is a module with clear inputs and outputs.** Steps can move to a worker or a separate service later without changing their contract.
10. **Bounded loops.** Every retry loop has a limit and a defined action when the limit is hit (section 8).
11. **Headless first.** Every step runs with no screen attached and can be driven from the CLI, the API or a queue worker. Human gates are API requests; screens are clients of the API and hold no pipeline logic. Blender, Unity and ODA run without a display.

Assumed defaults unless the drawing says otherwise: wall height 3.0 m, slab 150 mm, window sill 0.9 m, door and window head 2.1 m. Units come from the DXF header and are checked.

## 3. System architecture

A headless modular monolith. One Python core (`interior_design`, in `backend/interior_design/`) holds every pipeline step and check and knows nothing about HTTP, queues or screens. Three thin drivers run it: a CLI, an HTTP API and a queue worker. GPU workers run Blender, Unity and ODA with no display. Stores are Postgres, a job queue and object storage. The web app, admin dashboard, viewer and partner integrations are clients of the API. Agents live inside the core and only ever return proposals the validator checks.

&#91;embedded content: system architecture · main app, 3 stores, GPU workers\]

| Layer | What it is | Knows about |
| --- | --- | --- |
| Core | Step functions, house.json models, validator, agent wrapper, `RunContext` | Files and house.json only |
| Drivers | CLI (`interior-design`), API (FastAPI, `/v1`), worker (queue consumer) | The core, plus their own transport |
| Engines | ODA under Xvfb, Blender `-b`, Unity `-batchmode` | `scene.json` or DXF in, files out |
| Stores | Postgres, job queue, object storage | Nothing above them |
| Clients | Web app, admin dashboard, viewer, partner integrations | The public API and the published `manifest.json` only |

**Step contract.** Every step is `step(ctx: RunContext, inp: StepInput) -> StepOutput`, with Pydantic models from `shared/`. `RunContext` gives the step its storage (a local folder from the CLI, a bucket prefix in production), logger, budgets and versions. Steps are idempotent, never call the next step, and return a gate result (`awaiting_confirm`, `awaiting_approval`) when a person is needed. The run resumes when the gate request arrives, from any client. The run folder has the same layout locally and in production (`docs/architecture.md`).

**Events.** Every state change in section 9 is emitted as an event: webhooks for integrations, server-sent events for the web app. Clients never poll.

| Component | Responsibility | Deterministic? |
| --- | --- | --- |
| Web app (client) | Upload, confirm screen, chat, variant review; calls the API only | Yes |
| API + accounts | Projects, users, roles, API keys, share links, payments, events; the only door into the core | Yes |
| CLI | Same operations as the API, for development, tests, staff fixes and batch runs | Yes |
| Ingest | DWG to DXF (ODA), read with ezdxf, split floors, guess levels | Yes |
| Recognition rules | Walls, openings, rooms, stairs from layers, blocks and geometry | Yes |
| Agents | Interpreter, designer, render reviewer, change editor, asset tagger (section 6) | No (LLM), checked by the validator |
| Confirm API | Serves the review bundle (plan SVG per floor, items with confidences), takes corrections as JSON, saves every correction | Yes |
| Geometry engine | Snaps walls, closes rooms, measures against the drawing | Yes |
| Validator | Every check in section 7, before anything is built | Yes |
| Placement + details | Places picked furniture, adds skirting, curtains, lights, rugs | Yes (rules); agent proposes only when refurnishing |
| Pipeline runner | Runs steps in order, retries, records state (section 9) | Yes |
| Workers | Recognition at scale, headless Blender renders, headless Unity WebGL builds | Yes |
| Publisher | Writes each approved variant set as a static bundle with `manifest.json` | Yes |
| Stores | Postgres (projects, runs, corrections), job queue, object storage | Yes |

Agents never decide what runs next. The pipeline runner owns the order of steps; agents only produce artifacts, which the validator accepts or rejects. No client can do anything the API and CLI cannot. Splitting the main app into services needs a recorded decision in `docs/decisions/`.

## 4. Data and state model

State is split by who owns it and how long it lives. house.json carries the house between steps; Postgres carries the project and run state; object storage carries files; the corrections log carries what architects fixed.

| Scope | Location | Contents | Written by | Lifetime |
| --- | --- | --- | --- | --- |
| Project | Postgres | Owner, members and roles, status (section 9), share links, payments | API | Life of the project |
| house.json | Postgres (JSONB, versioned) | Architecture layer + variant layers (below) | Pipeline steps, each its own part | Every version kept |
| Run | Postgres | One pipeline run: steps done, timings, warnings, retries, cost | Pipeline runner | Kept for analysis |
| Corrections log | Postgres | Item before, item after, drawing hash, user, time | Confirm API | Forever: training data |
| Files | Object storage | Original DWG/DXF, converted DXF, crops, renders, 360° images, WebGL builds | Ingest, workers | Life of the project |
| Asset library | Object storage + `assets/` manifest | Models, textures, tags, sizes, licences | Library builder (offline) | Versioned |

**house.json layers**

| Section | Holds | Changes after confirm? |
| --- | --- | --- |
| `meta` | Schema version, source file and its hash, units, scale to metres | No |
| `architecture` | Floors (level, elevation, height, slab), walls (centre line, thickness, height), openings (wall, offset, width, sill, head, type), rooms (polygon, name, area), stairs, columns, fixed fixtures | No. Locked and hashed |
| `provenance` | For each architecture item: found by rule, vision LLM or architect, with a confidence | No |
| `style` | Main style id and the user's notes, the 4 styles Python suggested, and any swaps the user made | Only by starting a new design round |
| `variants[]` | Name, role (main, close or contrast), style id and axis scores, style brief, budget, finishes per room and surface, furniture (asset id, room, position, yaw, elevation), lights, decor | Yes, one variant at a time |
| `outputs` | Links to renders, 360° images and the WebGL build, per variant | Yes |

**Invariants**

- **Architecture hash.** When the architect confirms, the `architecture` block is hashed. Any later write whose architecture hash differs is rejected.
- **Metres everywhere.** Units are converted once, in the read step. Plan coordinates are x and y with z up; the scene builder converts to each engine's axes.
- **Versioned schema.** `schema_version` is semver; a breaking change ships with a migration. Pydantic models in `shared/` generate the JSON Schema that the Unity and Blender readers check against.
- **Reproducible runs.** A run records the drawing hash, schema version, asset library version and model versions, so any output can be rebuilt.

**Authority order when sources disagree:** architect correction > what the drawing says > recognition rule > agent guess > assumed default.

**Gap today:** the Unity prototype reads a mesh-level house.json (named parts with raw vertices and triangles). That file is a scene output, not a source of truth; it becomes `scene.json`, produced by the scene builder from the semantic house.json.

## 5. Recognition and the confirm screen

Recognition runs cheapest first, and the architect has the last word. Each item carries a confidence; only low-confidence items need the architect's attention.

| Pass | Method | Finds | Status |
| --- | --- | --- | --- |
| 1. Read and split | ezdxf: expand blocks, read `$INSUNITS`, group what touches what into sheets and regions | Floor plans, title blocks, notes; floor level guessed from text such as "GROUND FLOOR PLAN", "FF", "level 2" | Built |
| 2. Rules per floor | Python on layer names, block names and geometry | Walls (parallel line pairs + thickness), doors (blocks, arcs), windows (blocks, gaps), rooms (closed wall loops), room names from text inside | Next |
| 3. Vision LLM for leftovers | Block labeller: one call per distinct block, cached by shape. Interpreter: cropped image + short summary | Unknown blocks, unclear labels ("MBR", "DB"), odd layer names | Planned |
| 4. Confirm gate | Architect, through the confirm API (confirm screen or CLI) | Fixes floor levels, units, room names, openings; marks items as not architecture | Planned |
| 5. Geometry clean-up | Python | Snapped wall joints, closed room polygons, every dimension checked to ±1 cm; writes the locked `architecture` block | Planned |

**Confirm screen rules**

- The confirm API serves a review bundle: a plan SVG per floor over the original drawing and an item list with confidences, low-confidence items first. The confirm screen draws it; any other client can too.
- Confirming is one request, `POST /v1/projects/{id}/confirm`, with the corrections as JSON. The CLI can send the same file (`interior-design confirm --corrections fixes.json`) for tests and staff fixes.
- Units missing from the drawing must be set before anything is measured.
- Confirming locks the architecture and hashes it (section 4).
- Every change is saved to the corrections log and updates the block label cache, so the same block is never asked about twice.

Once there are enough corrected drawings, a trained model (for example SymPoint trained on FloorPlanCAD) replaces pass 2 and most of pass 3. The confirm screen stays.

## 6. AI agents and model routing

Agents are used in five places only. Each has one job, a narrow input, a structured output and a model tier. No agent writes geometry.

| Agent | Job | Input | Output | Model tier |
| --- | --- | --- | --- | --- |
| Drawing interpreter | Name what rules could not: blocks, room labels, layer meanings | Short floor summary, cropped images of unclear parts | Labels from a fixed vocabulary, each with a confidence | Vision, mid |
| Designer | Write each variant's style brief and pick items | Locked architecture summary (rooms, sizes, openings), budget, the main style and notes, the 4 styles Python picked | Per variant: brief, finishes per room and surface, furniture by asset id | Strongest |
| Render reviewer | Flag obvious problems in renders | Stills and 360° images, plus what should be in them | Flags: floating or clipping objects, dark or blown-out areas, missing items | Vision, mid |
| Change-request editor | Turn a chat message into house.json edits | Chat message, the variant's current state | Edits to that one variant | Mid |
| Asset tagger (optional) | Tag a new library model once | Renders of the model | Style, room type, category, colour tags | Vision, small |

**Contracts**

- Every agent returns structured output against a schema in `shared/`; free text is never parsed for values.
- Sizes, prices, licences and positions come from code and the asset manifest, never from an agent.
- Every agent output goes to the validator before it is used (section 7).

**Routing and cost rules**

- Strongest tier for design choices; mid tier for labelling and edits; small tier for tagging.
- One provider behind a small wrapper, so a model can be swapped without code changes (open decision, section 19).
- The architecture summary and asset catalogue are prompt-cached across calls in a run.
- Each agent has a per-call and per-project budget; going over it stops the step and escalates.
- Every call is logged with model, tokens, cost and result (section 15).

## 7. Validator

The validator (`backend/validator`) is plain Python and the only gate between a proposal and a build. It runs after every agent output, after every chat edit and before every scene build. Each check returns a list of errors with the item and the rule it broke.

| Check | Rule | Runs on | On failure |
| --- | --- | --- | --- |
| Schema | house.json valid against `shared/` | Everything | Reject; error back to the writer |
| Architecture hash | Architecture block unchanged since confirm | Variants, chat edits, rebuilds | Reject; never retried by an agent |
| Dimensions | Every measurable dimension within ±1 cm of the DXF | Geometry clean-up | Back to the confirm screen |
| Closed rooms | Every room polygon closed and inside the floor outline | Geometry clean-up | Back to the confirm screen |
| Asset exists | Every asset id is in the manifest and licensed | Designer, chat edits | Errors back to the agent |
| Fits the room | Item footprint inside its room, not through a wall | Placement | Python fixes position first; else back to the designer |
| Swap footprint | A swapped item's footprint within about ±10% of the drawn one | Placement (level 2) | Python picks the next-best model; else back to the designer |
| No overlap | No two items overlap; none block a door swing | Placement | Python fixes first; else back to the designer |
| Clearances | Walkways at least 0.6 m (assumed); window and door fronts clear | Placement | Errors back to the designer |
| Budget | Variant total within its budget, when one is set | Designer, chat edits | Errors back to the agent |
| Style spread | Close variants within distance d of the main style; contrasts at least D from it and from each other | Designer | Errors back to the designer, with the measured distances |
| Completeness | Every room has floor, wall and ceiling finishes; living spaces have lights | Variants | Detail rules fill gaps; else back to the designer |

**Rules**

- Python fixes what has one right answer (snap a sofa back to a wall, nudge a table off a door swing); agents retry only for real design choices.
- Errors go back to the agent as a short structured list, not prose.
- Retry limits and what happens when they run out are in section 8.
- The validator itself never calls an agent.

## 8. Loop engineering

Every loop in the pipeline is declared, bounded and measured. A loop has a trigger, the steps it re-runs, a measurable exit, a limit, and a defined action when the limit is hit. Limits below are proposals until the first real runs.

| Loop | Trigger | Steps re-run | Exit | Max | On exhaustion |
| --- | --- | --- | --- | --- | --- |
| Confirm fix | Geometry fails the ±1 cm or closed-room check | Confirm screen → geometry clean-up | All checks pass | — (waits for the architect) | Reminder to the architect after 2 days |
| Interpreter retry | Label outside the vocabulary or below the confidence threshold | Interpreter | Valid label above threshold | 2 | Item goes to the confirm screen as unknown |
| Variant design | Validator rejects a variant | Designer → library search → placement → validator | Validator passes | 3 | Variant dropped from the run; staff see the errors |
| Render review | Reviewer flags a render | Placement fix → scene build → render → reviewer | No flags, or flags dismissed by staff | 2 | Human 3D artist pass |
| Chat change | Architect or builder asks for a change | Change editor → validator → rebuild that variant | Validator passes and rebuild done | 3 | Reply in chat that the change can't be made, with the reason |
| Worker job | GPU job crashes or times out | That job only | Job succeeds | 2 | Run marked Failed; staff alerted |
| Conversion | ODA conversion fails | Convert | DXF produced | 1 | Ask the architect for a DXF export |

**Loop rules**

- **Bounded:** every loop has a max and an on-exhaustion action.
- **Progress-checked:** the same error twice in a row ends the loop early.
- **Budgeted:** every iteration counts against the project's agent and GPU budget.
- **Logged:** iteration count, errors and outcome go to the run record, so we can see which loops fail most and fix the cause.

## 9. Project lifecycle state machine

Each project moves through one state machine, stored in Postgres and shown on the admin dashboard and to the architect. It stops twice for the architect: to confirm the architecture and main style, and to approve the variants.

&#91;embedded content: project lifecycle · 10 states, 2 human gates\]

Gates are API requests, so the state machine does not depend on any screen. Every transition is emitted as an event (webhook and server-sent event) with the project id, old and new state, and reason.

Any state can move to **Needs staff** (a loop ran out or a job failed) or **Archived** (the project is closed, files kept). Revising one variant leaves the other variants published.

| Transition | Trigger | Guard |
| --- | --- | --- |
| Uploaded → Reading | File stored | DWG or DXF, within size limit |
| Reading → Recognising | DXF read, at least one floor plan found | Else Needs staff, with what was found |
| Recognising → Awaiting confirm | Rules and interpreter done | Low-confidence items listed first |
| Awaiting confirm → Locked | Confirm request from the architect (any client) | Units set; ±1 cm and closed-room checks pass; architecture hashed |
| Locked → Designing | Lock saved | Main style and 4 suggested styles set; budget present |
| Designing → Rendering | The main variant and at least 3 others pass the validator | Each variant ≤ 3 design attempts |
| Rendering → Awaiting approval | Builds and renders done, reviewer flags cleared | ≤ 2 render-review rounds, else 3D artist |
| Awaiting approval → Designing | Architect requests changes | Architecture hash unchanged |
| Awaiting approval → Published | Approve request from the architect (any client) | Static bundle written; share link created |
| Published → Revising | Chat change on one variant | Change touches only the variant layer |
| Revising → Rendering | Edit passes the validator | ≤ 3 attempts, else reply in chat |

## 10. End-to-end flow

One upload runs through five stages. Stages 1 and 2 produce the locked architecture; stage 3 designs the variants; stage 4 builds, checks and publishes; stage 5 handles viewing and changes.

&#91;embedded content: pipeline · 5 stages, 18 steps, 4 loops\]

| # | Stage | Actor | Output | Notes |
| --- | --- | --- | --- | --- |
| 1 | Upload | Architect | DWG or DXF in storage | Size and type checked |
| 2 | Convert | Python (ODA) | DXF | DXF input is only checked |
| 3 | Read + floors | Python (ezdxf) | Drawing summary, floor plans with guessed levels | Units from `$INSUNITS`; warnings collected |
| 4 | Recognise | Python rules | Walls, openings, rooms, stairs per floor with confidences | Section 5 |
| 5 | Interpret | Interpreter agent | Labels for leftovers | Crops and summaries only |
| 6 | Confirm | Architect | Corrected items | Every change saved |
| 7 | Clean geometry | Python | Locked, hashed `architecture` | ±1 cm check |
| 8 | Design | Designer agent | 5 briefs with picks (1 main, 2 close, 2 contrast) | One call per variant |
| 9 | Library search | Python | Concrete assets by size, style, budget | Reports "wanted but missing" |
| 10 | Place + details | Python | Positions, skirting, curtains, lights, rugs | Agent proposes only when refurnishing |
| 11 | Validate | Python | Pass or errors | Section 7 |
| 12 | Scene build | Worker | scene.json, Blender and Unity scenes | One build, all variants |
| 13 | Render | Worker (GPU) | Stills, 360°, WebGL build | Section 12 |
| 14 | Review renders | Reviewer agent | Flags | Section 8 loop |
| 15 | Approve + publish | Architect | Share link | Gate (section 13) |
| 16 | View + change | Buyer, architect, builder | Views, chat edits | Edits rebuild one variant |

Each step is one function in `pipeline.py` with the step contract from section 3, so the CLI, the API and a worker all run the same code, and any step can be re-run alone (`interior-design step <name>`) on a saved run folder.

## 11. Design variants

A project gets 5 variants on the same locked architecture, built around one main style that the architect or builder picks: the main design, 2 close to it and 2 in strong contrast. Each is a separate layer in house.json, so one can be edited or rebuilt without touching the others.

| Element | Variant may change | Locked |
| --- | --- | --- |
| Walls, openings, room shapes, floor heights, stairs, columns | — | Yes |
| Wall, floor and ceiling finishes (paint, tile, wood, stone) | Yes | — |
| Doors and window frames: finish only | Yes | Size and position |
| Loose furniture, rugs, curtains, art, plants | Yes | — |
| Lighting: fixtures, colour temperature, intensity | Yes | — |
| Fixed fixtures drawn by the architect (kitchen counter, WC, basin) | Finish only | Position |
| Furniture drawn by the architect | Models swapped in place in every variant; moved only in Contrast variants (living, dining, bedrooms) | — |

**Style choice.** The architect or builder gives the main style as an input at upload: a style name in their own words, plus an optional short note such as "warm, lots of wood, no marble". It is required on the confirm screen; design does not start without it. The designer agent maps their input to the nearest catalogue style plus notes, and shows that back for them to confirm or correct.

**Variant set.** Python suggests the other 4 styles from the main one. The architect or builder can swap any of them on the confirm screen before design starts.

| # | Role | What it is | Example for "Japandi" |
| --- | --- | --- | --- |
| 1 | Main | The chosen style, with the user's notes | Japandi |
| 2 | Close A | A neighbouring style: same mood, different details | Scandinavian |
| 3 | Close B | Another neighbour, or the main style in another palette or budget band | Wabi-sabi |
| 4 | Contrast A | Far from the main style on at least 2 style axes | Art Deco luxury |
| 5 | Contrast B | Far from the main style and from Contrast A | Industrial |

**How close and far are measured.** We score each catalogue style once, by hand, from 0 to 1 on 5 axes:

- palette: warm to cool
- tone: light to dark
- materials: natural to polished
- decoration: minimal to layered
- era: classic to modern

Python picks the 2 nearest styles as Close and the 2 farthest as Contrast; the two Contrast styles must also differ from each other. The designer agent only writes the briefs and picks items within those styles. The validator then measures the result from the finishes and furniture tags actually chosen. Close variants must be within distance d of the main style, and contrasts at least D away; we set d and D from the first tests.

**Levels of change.** What a variant may change depends on its role. Colours alone make two styles look like the same room repainted, and moving everything in every variant adds risk and cost. So changes come in three levels.

| Level | What changes | Main | Close | Contrast |
| --- | --- | --- | --- | --- |
| 1. Finishes | Colours, materials, textures, light colour and intensity | Yes | Yes | Yes |
| 2. Furniture swap | Different models in the same positions, footprint within about ±10% of the drawn one | Yes | Yes | Yes |
| 3. Re-layout | Furniture moved, added or removed | No | No | Living, dining and bedrooms only |

- Kitchens, bathrooms and every fixture the architect drew keep their position in every variant; only their finishes change.
- Level 2 gives the largest visual change for the least risk: positions come from the drawing, and Python only checks that the new model fits.
- Level 3 is never free placement. Python generates 2 to 3 valid layouts per room type from rules (clearances, facing direction, TV wall, door swings); the designer agent picks one.
- v1 ships levels 1 and 2. Level 3 follows once the validator's placement checks are proven on real projects.

**Placement.** For levels 1 and 2, Python places library items on the furniture positions the architect drew, picking models whose footprint is within about ±10% of the drawn one. For a level 3 re-layout, Python generates the candidate layouts, the designer picks one, and the validator checks it like any other placement.

## 12. Scene building, rendering and the asset library

One scene builder turns house.json into `scene.json` once; two renderers use it. Blender (Cycles) makes photoreal stills and 360° panoramas. Unity makes the real-time walkthrough as a WebGL build. Both run headless on GPU workers: a command line with files in and files out, a log, and a non-zero exit code on failure.

| Engine | Headless command | Notes |
| --- | --- | --- |
| Blender | `blender -b -P engine/blender/render.py -- --scene scene.json --out <dir>` | Cycles on CUDA or OptiX; no display needed |
| Unity | `Unity -batchmode -quit -projectPath engine/unity -executeMethod ProjectBuilder.BuildFromCommandLine -input scene.json -output <dir> -logFile -` | Lightmap baking needs the GPU, so bake jobs run without `-nographics` |
| ODA | `xvfb-run -a ODAFileConverter ...` through ezdxf `odafc` | On the main app server, not the GPU workers |

The published output is a static bundle per project: stills, 360° images, the WebGL build and a `manifest.json` that lists variants, floors and files. Our viewer reads the manifest; a builder can embed it or build their own viewer on it.

| Output | Engine | Per variant | Notes |
| --- | --- | --- | --- |
| Still renders | Blender Cycles | 1 to 2 per main room (proposed) | Camera spots chosen by code from room shape and door positions |
| 360° panoramas | Blender Cycles | 1 per main room | Equirectangular; viewed in the browser and in VR |
| Walkthrough | Unity 6 (URP) to WebGL | One build holds all variants | Baked lighting per variant; switching changes materials, furniture and lights only |

**What exists.** A Unity 6 (6000.6.8f1, URP 17.6) project with a headless entry point, `ProjectBuilder.BuildFromCommandLine -input house.json -output <webgl folder>`. It builds walls, slabs, stairs, doors and glass from the prototype house.json, places 77 furniture items from a 15-model library, and switches four variants live (keys 1 to 4). A first-person controller handles walking.

**Asset library.** Quality depends on it more than on any model. Each asset has a manifest entry in `assets/`: id, storage location, real size in metres, normalised origin and facing, category, room types, style tags, price band, licence.

| Step | Who | Rule |
| --- | --- | --- |
| Source | Person | CC0 model sites first, bought ranges later |
| Licence check | Person | Each model approved before it enters the library |
| Normalise | Script | Metres, origin at floor centre, front facing +y |
| Tag | Asset tagger agent, once | Style, room type, category, colour |
| Gaps | Runs | Each run reports what the designer wanted but the library lacked |

**Gap today:** furniture files sit inside the Unity project, and two 4K `.blend.zip` files (56 MB) sit in the repo. Both move to object storage behind the manifest.

## 13. Human gates and user flows

Two gates are required and one is optional. No agent skips a gate or approves on a person's behalf.

| Gate | Reviewer | Reviews | Channel | Approval means |
| --- | --- | --- | --- | --- |
| Architecture confirm | Architect | Floors, units, walls, openings, rooms; main style and the 4 suggested styles | Confirm API (confirm screen, or CLI for staff) | Architecture locked and hashed; design starts |
| 3D artist pass (optional, early projects) | Our 3D artist | Renders with reviewer flags | Internal tool | Renders cleared for the architect |
| Variant approval | Architect | All variants: walkthrough, stills, 360° | Approve API (variant review screen) | Link may be published |

**Screens** (all are API clients; none holds pipeline logic)

| Screen | Used by | What it does |
| --- | --- | --- |
| Upload | Architect, builder | Drop a DWG or DXF, name the project, see progress per step |
| Confirm screen | Architect | Plan view over the original drawing; fix floors, units, rooms, openings |
| Variant review | Architect | See the variants, ask for changes, approve |
| Chat for changes | Architect, builder | "Make the living room warmer"; only that variant is rebuilt |
| Viewer | Anyone with the link; reads the published `manifest.json` | Walkthrough, 360°, gallery, variant switcher grouped as Main, Close and Contrast, floor switcher |
| Share and analytics | Builder | A link per buyer; which variants buyers open and for how long |

**Flows**

1. **Architect:** upload and pick a main style, wait for recognition, fix highlighted items, confirm or swap the 4 suggested styles, wait for variants, request changes in chat, approve.
2. **Builder:** create a project or receive one from the architect, pay, share links with buyers, see which variants get attention.
3. **Homebuyer:** open the link, walk through, switch variants and floors, look at stills and 360° views. No account needed.

**Changes after publishing** go through chat, the validator and a rebuild of that one variant. The published link updates once the architect approves the new version.

## 14. Integrations and external tools

Each external tool sits behind a small module with a narrow interface, so it can be replaced without touching pipeline steps.

| Tool | Used for | Runs where | Interface | Notes |
| --- | --- | --- | --- | --- |
| ODA File Converter | DWG to DXF | Main app server | `ingest/converter.py` via ezdxf's `odafc` add-on | Installed once on the server; path from `ODA_CONVERTER_PATH` or PATH; Xvfb on Linux |
| ezdxf | Reading DXF: entities, blocks, units, text | Main app | `ingest/reading.py`, `ingest/floors.py` | Pinned in `uv.lock` |
| Shapely (or similar) | Geometry clean-up, room polygons, collisions | Main app | Geometry engine | Open decision |
| LLM provider | All five agents | External API | One wrapper module | Key in a secrets store, never in the repo |
| Blender (Cycles) | Stills and 360° | GPU worker | `blender -b -P` script (section 12) | Version pinned per worker image |
| Unity 6 (URP) | WebGL walkthrough | GPU worker | `-batchmode -executeMethod ProjectBuilder.BuildFromCommandLine` | Headless build licence to check |
| Object storage | Drawings, assets, renders, builds | Cloud | Storage module, signed URLs | S3-compatible |
| Postgres | Projects, runs, house.json versions, corrections | Cloud | ORM layer |  |
| Payments | Builder purchases | External | Payments module | Provider not chosen |
| Webhooks | Project events to integrations | Main app | Events module | Signed payloads, retried with backoff |

Versions of the converter, Blender, Unity and the LLM model are recorded on every run (section 4) so outputs can be reproduced.

## 15. Security, governance, observability and cost

**Security**

- Client drawings are confidential: private storage, per-project access, signed URLs that expire.
- Share links are unguessable and can be revoked by the builder.
- Secrets (LLM key, storage keys, ODA path) live in environment settings or a secrets store, never in git; `.env` is already ignored.
- Agents receive crops and summaries, not whole drawings, and never client names or addresses.
- Sample drawings in `samples/` are real client files: the repo stays private and only drawings we may share go in.

**Governance**

- Nothing is published without the architect's approval (section 13).
- The architecture cannot change after confirm; the hash check enforces it (section 4).
- Every human and agent decision is recorded: corrections log, run records, approval with user and time.
- Every 3D model has an approved licence before it enters the library.

**Observability**

- Each run records every step with timings, warnings, retries, model, tokens and cost.
- An admin dashboard shows each project's state (section 9), where it is stuck, and its cost so far.
- Alerts on failed runs, exhausted loops and budget overruns.

**Cost control**

- Budgets per project for agent spend and GPU time; going over stops the step and alerts staff.
- Model tiering and prompt caching keep routine calls cheap (section 6).
- Stills and 360° are rendered for approved variants only; drafts use the faster walkthrough engine.
- Cost per variant is the success measure in section 1.

## 16. Testing and evaluation

Every sample drawing comes with its expected result, and every step is tested against it. A change that breaks a sample's expected result does not merge.

| Level | What it checks | Where |
| --- | --- | --- |
| Unit | One function: unit conversion, region split, level guessing, wall pairing, each validator rule | `backend/tests/`, `workers/tests/` |
| Golden samples | Each drawing against a checked-in expected file: floors, levels, room names and areas, wall lengths, opening sizes | `samples/<name>/expected.json` |
| Dimension check | Every measurable dimension in house.json against the DXF, ±1 cm | Validator, also run in tests |
| Agent evals | Fixed inputs per agent, scored on passing the validator first time and matching a reference | Run on any prompt or model change |
| Render checks | Scene builds without errors; walkthrough loads within the phone budget | Worker tests |
| Headless engines | Blender and Unity jobs run on a worker image with no display and exit 0 on a small sample scene | Worker tests |
| API parity | Every gate and operation the web app uses has an API route and a CLI command | `backend/tests/` |
| End to end | Run a sample through the CLI with a saved corrections file and approval, get a bundle with renders and a working walkthrough | `e2e/` |

**Samples we need.** Today there is one drawing (3 floors, millimetres, AutoCAD 2018). We need at least 10 before trusting the rules: apartments and villas, metres and millimetres, missing units, plans inside blocks, plans in paperspace, messy layer names, and one with a raster image of a plan.

**Corrections as the main metric.** Architect corrections per drawing should fall as the rules, the label cache and later the trained model improve. Each correction also becomes a new test case.

## 17. Edge cases and failure handling

Every case below is handled by one of four mechanisms: a warning to the architect on the confirm screen, the validator, a bounded loop (section 8), or the architecture hash.

| Scenario | Behaviour |
| --- | --- |
| Drawing has no units (`$INSUNITS` = 0) | Warning; architect must set units before anything is measured |
| Units set but the scale looks wrong (a 300 m bedroom) | Warning with the suspect size; architect confirms or fixes units |
| DWG fails to convert | One retry, then ask the architect for a DXF export |
| Plan is a raster image, not vector lines | Flagged; not read in v1; architect asked for a vector drawing |
| No floor plan found | Run stops at read; architect sees the regions we found |
| Two plans guessed as the same level, or a level not found | Warning; architect sets levels on the confirm screen |
| Plans inside a block, or several plans in one block | Block opened and split (built) |
| Plans only in paperspace | Read from layouts; flagged for confirm (planned) |
| Odd layer and block names | Rules first, then the block labeller; cached by shape |
| Wall gaps or overlapping lines | Geometry clean-up snaps within tolerance; larger gaps go to confirm |
| Room has no label | Interpreter guesses from size and fixtures; low confidence goes to confirm |
| Same drawing uploaded again | Matched by file hash; earlier corrections offered |
| New drawing revision after confirm | New project version; architecture re-confirmed; variants re-validated against the new architecture |
| Designer picks an asset the library lacks | Validator rejects; logged as "wanted but missing" |
| Variant fails validation 3 times | Dropped from the run; staff see the errors |
| No main style picked | Architecture can still be confirmed; design waits and the confirm screen asks for a style |
| Style typed that is not in the catalogue | Designer maps it to the nearest catalogue style plus notes; the user confirms |
| A close variant drifts too far, or a contrast comes out too similar | Style-spread check fails; errors back to the designer with the measured distances |
| GPU job crashes | Retried twice, then the run is marked Failed and staff alerted |
| Render reviewer keeps flagging the same problem | Human 3D artist pass |
| Chat asks to move a wall or resize a room | Refused in chat: architecture is locked; suggest contacting the architect |
| Budget exceeded mid-run | Step stops; staff and builder notified |
| LLM provider error or rate limit | Retry with backoff; the step stays where it was |
| Walkthrough too heavy for a phone | Texture compression; fall back to 360° views on that device |

## 18. Repo layout and current state

Two pipeline steps work on the sample drawing, and a Unity prototype shows the target experience. Everything from recognition to a validated house.json is still to build. Nothing is committed to git yet.

**Target layout**

| Folder | Holds |
| --- | --- |
| `backend/interior_design/` | The headless core: pipeline steps, house.json models, validator, agents wrapper |
| `backend/` (around the core) | Drivers: `cli.py`, `api/` (FastAPI), `worker.py`; accounts, projects, events; tests in `backend/tests/` |
| `frontend/` | API clients: upload, confirm screen, chat, viewer |
| `workers/` | Recognition, Blender rendering, WebGL build; tests in `workers/tests/` |
| `engine/` | Unity project and Blender scripts: house.json in, 3D scene out |
| `shared/` | house.json schema and code used by backend and workers |
| `infra/` | Deployment, queue, storage, GPU machine setup |
| `e2e/` | Full-pipeline tests |
| `samples/` | Real DWG/DXF drawings and their expected results |
| `assets/` | Asset library manifest; files live in object storage |
| `docs/` | Architecture, decisions, setup |

**Current state**

| Area | Status | Where it is now |
| --- | --- | --- |
| DWG to DXF | Built | `backend/interior_design/ingest/converter.py` |
| Read + floor split | Built; finds 3 plans, levels 0, 1, 2 on the sample | `ingest/reading.py`, `ingest/floors.py` |
| Pipeline runner | Built for 2 steps | `backend/interior_design/pipeline.py` (`run_pipeline`) |
| CLI | Built: `interior-design <file.dxf>` writes `output/<name>/summary.json` | `uv run interior-design` |
| Recognition rules, schema, validator, agents | Not started | — |
| API, confirm screen, web app | Not started; FastAPI is a dependency | — |
| Unity walkthrough | Prototype; its house.json generator is not in the repo | `interior_design/` (Unity 6, URP) |
| Blender rendering | Not started | — |
| Asset library | Prototype: 15 Kenney + 2 realistic models inside Unity | `interior_design/Assets/InteriorDesign/Furniture/` |

**Housekeeping before the first commit**

- [ ] Move code into the target layout; the Unity project goes to `engine/`.
- [x] Point `pyproject.toml` at the real package (`backend/interior_design/`, per `docs/setup.md`).
- [ ] Add Unity's `Library/`, `Temp/`, `Logs/`, `UserSettings/` and `*.blend.zip` to `.gitignore`.
- [ ] Keep one copy of the sample drawing; it sits in `CAD/`, `dwg_test_designs/` and `samples/`.
- [ ] Delete `grep.exe.stackdump`; write the README.
- [ ] Move `docs/architecture.md` and `docs/setup.md` to the root `docs/`, where CLAUDE.md expects them.

## 19. Roadmap and open decisions

We build one house end to end before we build variants. Each move to the next milestone is gated by a measurable check, not a date; no dates are set yet.

&#91;embedded content: roadmap · 5 milestones and a later phase, each with its gate\]

**Build order for M0 to M2**

1. Repo in the target layout, first commit, `shared/` schema v1, `RunContext` and the step contract, CLI subcommands (`run`, `step`, `confirm`, `approve`, `status`), validator skeleton, 10 sample drawings with expected results.
2. Recognition rules per floor, then the geometry clean-up and ±1 cm check, tested on every sample.
3. Confirm API (review bundle in, corrections JSON out) and corrections log, usable from the CLI; then the confirm screen as its first client.
4. Interpreter agent and block label cache for what the rules miss.
5. Scene builder from the semantic house.json; Unity reads `scene.json` instead of the prototype file.
6. Web viewer and share links, tested on a mid-range phone.
7. Designer agent with levels 1 and 2: finishes and in-place furniture swaps for all 5 variants; each variant carries its own furniture set and the viewer switches between sets.
8. Level 3 re-layouts for Contrast variants: layout rules per room type and the placement checks in the validator.

**Open decisions** (each recorded in `docs/decisions/` with its date and reason)

- [ ] Backend framework: FastAPI (proposed; already a dependency)?
- [ ] Database: Postgres with house.json versions in JSONB (proposed)?
- [ ] Job queue: Postgres-backed first, Redis later if needed (proposed)?
- [ ] File storage: which S3-compatible provider?
- [ ] Frontend: React + TypeScript; confirm screen in SVG or canvas?
- [ ] Walkthrough engine: keep Unity WebGL, or move to a three.js viewer if the phone test fails?
- [ ] LLM provider and model per tier?
- [ ] GPU hosting: rented on demand or reserved?
- [ ] Geometry library: Shapely or another?
- [ ] Human 3D artist pass: for how many early projects?
- [ ] Success targets in section 1: confirm after the first 10 samples.
- [ ] Loop limits in section 8: confirm after the first real runs.
- [ ] Licences: ODA converter and Unity for server use; payment provider.
- [ ] API access for integrations: API keys per builder or OAuth?
- [ ] Event transport: webhooks plus server-sent events (proposed)?
- [ ] Unity bake jobs on GPU workers: run with a virtual display or a headless GPU context?
- [ ] Style catalogue: which styles (about 12 to 20), their scores on the 5 axes, and sample images?
- [ ] Style distances d (close) and D (contrast): set from the first blind checks.

**Risks**

| Risk | Effect | What we do about it |
| --- | --- | --- |
| Real drawings are messier than the sample | Many corrections, slow confirm step | Collect 10+ varied samples early; track corrections per drawing |
| Asset library too small or mismatched | Variants look alike or cheap | Track "wanted but missing"; budget for bought ranges; the style-spread check keeps contrasts distinct |
| WebGL walkthrough too heavy for phones | Buyers drop off | Size and frame-rate budget; compress textures; fall back to 360° |
| Render time and GPU cost per project | Margins and turnaround suffer | Measure per variant from the first runs; render stills only for approved variants |
| Licences for ODA, Unity headless builds, 3D models | Legal exposure | Check server-use terms before launch; licence check per asset |
