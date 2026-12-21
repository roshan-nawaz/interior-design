# Sample drawings

Real drawings used to test the pipeline. Each DWG has its converted DXF next
to it, so you can run everything after conversion **without installing the
ODA File Converter** (see `docs/setup.md`).

| File | What it is | Expected result |
|---|---|---|
| `aauto_cad_test_file.dwg` | Original AutoCAD drawing (AutoCAD 2018 format) | Converts to the DXF below |
| `aauto_cad_test_file.dxf` | Converted with ODA File Converter 27.10, DXF R2018 | Units mm; 3 floor plans side by side on 3 sheets: level 0 (ground), 1 (first), 2 (second) |

Run the pipeline on a sample (no ODA needed for the DXF):

```
uv run interior-design samples/aauto_cad_test_file.dxf
```

## Adding a sample

1. Put the DWG here.
2. Convert it once on a machine that has ODA installed, and put the DXF next to it.
3. Add a row to the table with what the pipeline should find.

These are real client drawings: keep this repo private and only add drawings
we are allowed to share with the team.
