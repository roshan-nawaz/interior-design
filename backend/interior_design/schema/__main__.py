"""Write the JSON Schemas of house.json and scene.json for readers outside Python.

    python -m interior_design.schema [folder]

Writes <folder>/house.schema.json and <folder>/scene.schema.json (default
folder: shared). Run it after every change to the models in house.py or
scene.py and commit the result.
"""

import json
import sys
from pathlib import Path

from .house import House
from .scene import Scene


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "shared")
    folder.mkdir(parents=True, exist_ok=True)
    for name, model in (("house", House), ("scene", Scene)):
        path = folder / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
