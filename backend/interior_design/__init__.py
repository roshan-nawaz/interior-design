"""CAD to Immersive Interiors: drawing in, walkable house out.

The `interior-design` command runs the pipeline on one drawing.
"""


def main() -> None:
    from interior_design.pipeline import main as pipeline_main

    pipeline_main()
