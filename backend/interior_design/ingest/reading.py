"""Read a DXF with ezdxf and summarise what is in it.

Pipeline step 2. Plain code, no AI. The summary is what recognition
(step 3) and the interpreter agent (step 4) work from; no LLM ever sees
the raw DXF.

Block references (INSERT) are expanded, so geometry drawn inside blocks
is counted on its real layer, not hidden behind the block.
"""

from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import ezdxf
from ezdxf import bbox, disassemble, units
from ezdxf.enums import InsertUnits

from .floors import Region, split_regions


class ReadError(Exception):
    """Raised when a DXF cannot be opened or read."""


@dataclass
class TextItem:
    text: str
    x: float
    y: float
    layer: str
    height: float


@dataclass
class DrawingSummary:
    path: str
    dxf_version: str
    units: str | None  # e.g. "mm"; None if the drawing has no units set
    to_metres: float | None  # multiply drawing values by this to get metres
    extents_min: tuple[float, float] | None  # drawing units
    extents_max: tuple[float, float] | None
    size_m: tuple[float, float] | None  # width, height in metres
    entity_counts: dict[str, int]  # after expanding blocks
    layer_counts: dict[str, int]  # entities per layer, after expanding blocks
    all_layers: list[str]  # every layer defined, used or not
    block_counts: dict[str, int]  # block name -> times inserted in modelspace
    texts: list[TextItem]
    images: list[str]  # file names of embedded raster images
    regions: list[Region]  # separate areas of the drawing: plans, title blocks, notes
    warnings: list[str] = field(default_factory=list)

    @property
    def floors(self) -> list[Region]:
        """The regions that look like floor plans, lowest guessed level first."""
        plans = [r for r in self.regions if r.kind == "plan"]
        return sorted(plans, key=lambda r: (r.level is None, r.level if r.level is not None else 0))

    def to_dict(self) -> dict:
        return asdict(self)


def read_dxf(path: str | Path) -> DrawingSummary:
    """Open `path` and return a DrawingSummary of its modelspace."""
    path = Path(path)
    if not path.is_file():
        raise ReadError(f"DXF not found: {path}")
    try:
        doc = ezdxf.readfile(path)
    except (OSError, ezdxf.DXFStructureError) as exc:
        raise ReadError(f"Cannot read DXF {path}: {exc}") from exc

    msp = doc.modelspace()
    warnings: list[str] = []

    unit_name, to_metres = _units(doc, warnings)

    block_counts = Counter(e.dxf.name for e in msp.query("INSERT"))
    entities = list(disassemble.recursive_decompose(msp))
    entity_counts = Counter(e.dxftype() for e in entities)
    layer_counts = Counter(e.dxf.layer for e in entities if e.dxf.hasattr("layer"))

    texts = [t for t in (_text_item(e) for e in entities) if t is not None]
    images = [_image_name(e) for e in entities if e.dxftype() == "IMAGE"]
    if images:
        warnings.append(
            f"{len(images)} raster image(s) in the drawing. Usually a logo, but if one "
            "holds a plan it is not vector geometry and needs the vision route."
        )

    ext_min = ext_max = size_m = None
    box = bbox.extents(msp, fast=True)
    if box.has_data:
        ext_min = (round(box.extmin.x, 3), round(box.extmin.y, 3))
        ext_max = (round(box.extmax.x, 3), round(box.extmax.y, 3))
        if to_metres is not None:
            size_m = (round(box.size.x * to_metres, 3), round(box.size.y * to_metres, 3))
    else:
        warnings.append("Modelspace is empty; nothing to read.")

    regions, region_warnings = split_regions(msp, to_metres)
    warnings += region_warnings

    return DrawingSummary(
        path=str(path),
        dxf_version=doc.dxfversion,
        units=unit_name,
        to_metres=to_metres,
        extents_min=ext_min,
        extents_max=ext_max,
        size_m=size_m,
        entity_counts=dict(entity_counts.most_common()),
        layer_counts=dict(layer_counts.most_common()),
        all_layers=sorted(layer.dxf.name for layer in doc.layers),
        block_counts=dict(block_counts.most_common()),
        texts=texts,
        images=images,
        regions=regions,
        warnings=warnings,
    )


def _units(doc, warnings: list[str]) -> tuple[str | None, float | None]:
    """Return the drawing's unit name and its factor to metres, from $INSUNITS."""
    code = doc.header.get("$INSUNITS", 0)
    name = units.decode(code)
    if not code or name is None:
        warnings.append(
            "Drawing has no units set ($INSUNITS = 0). Units must be confirmed "
            "before any geometry is measured."
        )
        return None, None
    try:
        factor = units.conversion_factor(InsertUnits(code), InsertUnits.Meters)
    except (ValueError, KeyError):
        warnings.append(f"Unsupported unit code $INSUNITS = {code} ({name}).")
        return name, None
    return name, factor


def _text_item(e) -> TextItem | None:
    """Return the text of a TEXT, MTEXT or ATTRIB entity, or None for anything else."""
    kind = e.dxftype()
    if kind == "MTEXT":
        text = e.plain_text()
        height = e.dxf.get("char_height", 0.0)
    elif kind in ("TEXT", "ATTRIB"):
        text = e.dxf.get("text", "")
        height = e.dxf.get("height", 0.0)
    else:
        return None
    text = " ".join(text.split())
    if not text:
        return None
    pos = e.dxf.insert
    return TextItem(text=text, x=round(pos.x, 3), y=round(pos.y, 3), layer=e.dxf.layer, height=height)


def _image_name(e) -> str:
    image_def = e.image_def
    return Path(image_def.dxf.filename).name if image_def else "<missing image def>"
