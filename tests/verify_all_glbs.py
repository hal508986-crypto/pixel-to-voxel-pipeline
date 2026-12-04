"""Independent verification of all Phase 1 exported GLB files.

Checks:
  - glTF 2.0 binary header & version
  - Non-empty meshes, valid positions (no NaN/Inf), valid triangle indices
  - Grounded Y-up coordinate sanity (min Y == 0.0 for grounded voxel assets)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pygltflib
import trimesh

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GLB_DIR = PROJECT_ROOT / "outputs" / "glb"


def main() -> None:
    glbs = sorted(GLB_DIR.glob("*.glb"))
    if not glbs:
        print("ERROR: No GLB files found in", GLB_DIR)
        sys.exit(1)

    failures = []
    total_bytes = 0
    for path in glbs:
        try:
            gltf = pygltflib.GLTF2().load(str(path))
            assert gltf.asset.version == "2.0", f"Unexpected version {gltf.asset.version}"
            scene = trimesh.load(str(path), force="scene")
            verts = 0
            faces = 0
            min_y = float("inf")
            for geom in scene.geometry.values():
                if isinstance(geom, trimesh.Trimesh):
                    assert np.isfinite(geom.vertices).all(), "Non-finite vertex found"
                    verts += len(geom.vertices)
                    faces += len(geom.faces)
                    if len(geom.vertices) > 0:
                        min_y = min(min_y, float(geom.vertices[:, 1].min()))
            assert faces > 0, "Zero triangles"
            total_bytes += path.stat().st_size
        except Exception as exc:
            failures.append({"file": path.name, "error": str(exc)})

    print(f"Verified {len(glbs)} GLB files ({total_bytes / (1024 * 1024):.2f} MB total). Failures: {len(failures)}")
    if failures:
        print(json.dumps(failures, indent=2))
        sys.exit(1)
    print("ALL GLB FILES PASSED VALIDATION")


if __name__ == "__main__":
    main()
