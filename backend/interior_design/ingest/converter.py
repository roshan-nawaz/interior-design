"""Convert an AutoCAD drawing (DWG) to DXF using the ODA File Converter.

Pipeline step 1. Plain code, no AI. The DXF this returns is what the
reader (ezdxf) works from in step 2.
"""

import os
import platform
from pathlib import Path

import ezdxf
from dotenv import find_dotenv, load_dotenv
from ezdxf.addons import odafc

DEFAULT_DXF_VERSION = "R2018"
CONVERTED_DIR_NAME = "converted"  # DXF output goes in this folder next to the DWG


class ConversionError(Exception):
    """Raised when a drawing cannot be turned into a readable DXF."""


def _configure_oda() -> None:
    """Point ezdxf at the ODA converter if ODA_CONVERTER_PATH is set.

    Reads the nearest .env (the current folder or one above it, normally the
    repo root) on each call rather than at import time, so any caller in the
    flow gets it. Variables already set in the real environment take priority
    over .env.

    The path is only used if it exists on this machine, because .env may be
    shared between Windows and WSL/Linux. Otherwise ezdxf finds the converter
    itself (on Linux: `ODAFileConverter` on the PATH).
    """
    load_dotenv(find_dotenv(usecwd=True))
    exe = os.environ.get("ODA_CONVERTER_PATH")
    if exe and Path(exe).is_file():
        ezdxf.options.set("odafc-addon", "win_exec_path", exe)
        ezdxf.options.set("odafc-addon", "unix_exec_path", exe)
    if not odafc.is_installed():
        raise ConversionError(
            f"ODA File Converter not found on {platform.system()}. Install it for this "
            "system, or set ODA_CONVERTER_PATH to its ODAFileConverter executable."
        )


def dwg_to_dxf(
    src: str | Path,
    out_dir: str | Path | None = None,
    version: str = DEFAULT_DXF_VERSION,
) -> Path:
    """Convert `src` to a DXF in `out_dir` and return the DXF path.

    `out_dir` defaults to a `converted` folder next to `src`.

    A .dxf input is not converted; it is only checked and returned as is.
    The output is always reopened with ezdxf, so a returned path is a DXF
    the next step can read.
    """
    src = Path(src)
    if not src.is_file():
        raise ConversionError(f"Input file not found: {src}")

    suffix = src.suffix.lower()
    if suffix == ".dxf":
        _verify(src)
        return src
    if suffix != ".dwg":
        raise ConversionError(f"Unsupported file type '{src.suffix}'; expected .dwg or .dxf")

    _configure_oda()
    out_dir = Path(out_dir) if out_dir is not None else src.parent / CONVERTED_DIR_NAME
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / (src.stem + ".dxf")

    try:
        odafc.convert(src, dest, version=version, replace=True)
    except odafc.ODAFCError as exc:
        raise ConversionError(f"ODA conversion failed for {src.name}: {exc}") from exc

    if not dest.is_file():
        raise ConversionError(f"Converter reported success but no DXF was written: {dest}")
    _verify(dest)
    return dest


def _verify(dxf_path: Path) -> None:
    """Make sure ezdxf can open the DXF."""
    try:
        ezdxf.readfile(dxf_path)
    except (OSError, ezdxf.DXFStructureError) as exc:
        raise ConversionError(f"DXF is not readable: {dxf_path} ({exc})") from exc
