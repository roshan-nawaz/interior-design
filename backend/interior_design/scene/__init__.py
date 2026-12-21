"""Scene builder: house.json -> scene.json + house.glb (pipeline step 11). Spec: engine/SPEC.md."""

from .build_scene import GEOMETRY_FILE, SceneBuild, SceneError, build_scene

__all__ = ["GEOMETRY_FILE", "SceneBuild", "SceneError", "build_scene"]
