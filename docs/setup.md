# Developer setup

## 1. Python (everyone)

1. Install [uv](https://docs.astral.sh/uv/).
2. From the repo root (`E:\INTERIOR-DESIGN` or wherever you cloned it):
   ```
   uv sync
   ```
   This installs Python 3.12 and every Python package at the versions in `uv.lock`.
3. Check it works on a sample DXF (no other installs needed):
   ```
   uv run interior-design samples/aauto_cad_test_file.dxf
   ```
   You should see 3 floors: level 0, 1 and 2. Everything the run found
   (units, every layer with its counts, blocks, texts, each floor's own
   layer counts, warnings, timings) is saved to
   `output/aauto_cad_test_file/summary.json`. Use `--out <folder>` to save
   elsewhere. `output/` is gitignored: it holds client drawing data.

That is all you need to work on reading, floors, recognition and later steps.
Use the DXF files in `samples/`.

The Python code is one package, `interior_design`, in `backend/interior_design/`
(`pyproject.toml` points uv there). `uv sync` installs it into the environment
in editable mode, so your changes apply without reinstalling.

### Building the package

```
uv build
```
writes a wheel to `dist/`. Install it anywhere with
`pip install dist/interior_design-<version>-py3-none-any.whl`, then run
`interior-design <drawing.dxf>`, or `from interior_design.pipeline import run_pipeline`.

## 2. DWG conversion (only if you work on the converter)

DWG is Autodesk's closed format. We convert it with the free **ODA File
Converter**, a separate program that `uv sync` cannot install. In production
it is installed once on the server, so architects never need it. Locally you
only need it to work on `backend/interior_design/ingest/converter.py` or to add new DWG samples.
Converted DXF files go in a `converted/` folder next to the DWG.

Download: https://www.opendesign.com/guestfiles/oda_file_converter

**Windows**
1. Run the Windows installer.
2. Create a `.env` file in the repo root (it is gitignored) with one line:
   `ODA_CONVERTER_PATH=<path to the installed ODAFileConverter.exe>`.
   The converter looks for `.env` in the folder you run from and the folders above it.

**Linux / WSL (Ubuntu)**
```
sudo apt update && sudo apt install -y xvfb
sudo apt install -y ./ODAFileConverter_*.deb      # the Linux .deb you downloaded
command -v ODAFileConverter                       # should print a path
```
No `.env` needed: it is found on the PATH. Xvfb lets it run without opening a window.

## Windows and WSL on the same folder

If you use both on one checkout, give Windows its own environment folder so
the two don't overwrite each other's `.venv`. In Windows (once, for your user):
```
[Environment]::SetEnvironmentVariable("UV_PROJECT_ENVIRONMENT", ".venv-win", "User")
```
Then restart VS Code. WSL keeps using `.venv`.
