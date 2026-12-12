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

# 接地許容誤差 [m]。意図的に浮遊するアセットは UNGROUNDED_ALLOWLIST にファイル名で明示する（無言で除外しない）。
GROUND_TOL_M = 1e-4
# Phase2/3 の旧研究用試作（Visual Hull を接地正規化せず出力。実測で min_y が +3〜+15 m。2026-12 時点で 12/135 件）。
# 新規 GLB はここへ追加せず接地すること。
UNGROUNDED_ALLOWLIST: frozenset[str] = frozenset({
    "phase2_B_ref_4v_FBLR.glb",
    "phase2_B_ref_6v_ALL.glb",
    "phase2_E1_controlnet_t2i_2v_FR.glb",
    "phase2_E1_controlnet_t2i_3v_FRT.glb",
    "phase2_E1_controlnet_t2i_4v_FBLR.glb",
    "phase2_E1_controlnet_t2i_6v_ALL.glb",
    "phase3_D1a_dav2_box.glb",
    "phase3_D1b_dav2_hull_gamma.glb",
    "phase3_D1c_dav2_hull_regions.glb",
    "phase3_D2a_ai_depth_hull.glb",
    "phase3_D2b_hybrid_dav2_ai.glb",
    "phase3_D4_manual_edt_hull.glb",
})


def assert_grounded(name: str, min_y: float, *, tol: float = GROUND_TOL_M, ungrounded_allowlist=UNGROUNDED_ALLOWLIST) -> None:
    """足元 Y=0 の接地契約を検査する（R06-S01 FN-10: 従来は min_y を計算するだけで検査が無かった）。"""
    assert np.isfinite(min_y), f"{name}: 頂点が無く min_y を算出できない"
    if name in ungrounded_allowlist:
        return
    assert abs(min_y) <= tol, f"{name}: min_y={min_y:.6f} m が接地面 Y=0 から {tol} m を超えてずれている"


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
            assert_grounded(path.name, min_y)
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
