"""CompiledVoxels を既存パイプライン（vox_io → Froxel export_mesh → 正規化 → 品質ゲート）へ接続する。

IR は Y-up・+Z 前、既存 vox_io は Z-up・-Y 前（Froxel 規約）。ここで座標系を明示変換する。
GLB の骨格付き出力は対象外（R01 では静的アセットのみ。キャラクターは既存リグ経路を維持）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

from .backend_numpy import CompiledVoxels, occupancy_sha256

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _scripts():
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))


def froxel_available() -> bool:
    """Froxel 実行ファイルと Khronos validator が揃っているか。"""
    _scripts()
    try:
        from _paths import PROJECT_ROOT, get_froxel_exe
        exe = Path(get_froxel_exe())
        return exe.exists() and (PROJECT_ROOT / "external" / "gltf-validator" / "node_modules" / "gltf-validator").exists()
    except Exception:  # noqa: BLE001
        return False


def compiled_to_vox_grid(c: CompiledVoxels) -> Tuple[np.ndarray, List[Tuple[int, int, int]]]:
    """IR 格子 (x, y↑, z前) → vox_io 格子 (x, y後, z↑)。パレット index はそのまま（1..255）。"""
    gx, gy, gz = c.occ.shape
    pal = np.where(c.occ, c.pal_id, 0).astype(np.uint8)
    # vox[x, y', z'] ; z' = ir.y, y' = (gz-1) - ir.z
    grid = np.transpose(pal, (0, 2, 1))[:, ::-1, :].copy()
    if grid.shape[0] > 256 or grid.shape[1] > 256 or grid.shape[2] > 256:
        raise ValueError(f".vox は各軸 256 以下: {grid.shape}")
    return grid, [tuple(int(v) for v in rgb) for rgb in c.palette_rgb]


def export_static_glb(c: CompiledVoxels, out_prefix: Path, ao_strength: float = 0.0) -> Dict[str, Any]:
    """静的 GLB を出力する: .vox → Froxel (color atlas) → 接地/XZ 中央/スケール正規化 → Khronos 等の品質ゲート。

    out_prefix は拡張子なしの出力パス（`.vox` / `.glb` / `.meta.json` を作る）。品質ゲート不合格は例外。
    """
    _scripts()
    from _paths import get_froxel_exe
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel
    from srpg_terrain_builder import normalize_grid_glb_in_place
    from vox_io import write_vox

    out_prefix = Path(out_prefix).resolve()
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    vox_path = out_prefix.with_suffix(".vox")
    glb_path = out_prefix.with_suffix(".glb")
    meta_path = out_prefix.with_suffix(".meta.json")

    grid, palette = compiled_to_vox_grid(c)
    write_vox(vox_path, grid, palette)
    cmd = [str(get_froxel_exe()), "run", "export_mesh", "--input", str(vox_path), "--path", str(glb_path),
           "--merge", "true", "--color-atlas", "true"]
    if ao_strength > 0.0:
        cmd += ["--ao-strength", f"{ao_strength:.2f}", "--ao-radius", "2"]
    rc, out, err, _ = run_froxel(cmd)
    if rc != 0:
        raise RuntimeError(f"Froxel export_mesh failed: {err or out}")

    bounds = normalize_grid_glb_in_place(glb_path, tile_vox=c.density_tier, top_z_vox=0.0)
    deep = inspect_glb_deep(glb_path)
    if deep["khronos_errors"] != 0 or deep["khronos_warnings"] != 0:
        raise RuntimeError(f"Khronos validation failed for {glb_path.name}: {deep}")

    # ソケット(vox 単位, IR 座標) を GLB 座標(m)へ: XZ 中央・接地後の原点に合わせる
    pts = np.argwhere(c.occ)
    mn, mx = pts.min(axis=0), pts.max(axis=0) + 1
    cx, cz = 0.5 * (mn[0] + mx[0]), 0.5 * (mn[2] + mx[2])
    ox = c.origin_vox
    d = float(c.density_tier)
    sockets_m = {
        name: [round(((p[0] - ox[0]) - cx) / d, 6), round(((p[1] - ox[1]) - mn[1]) / d, 6),
               round(((p[2] - ox[2]) - cz) / d, 6)]
        for name, p in c.sockets.items()
    }
    meta = {
        "asset_id": c.asset_id, "density_tier": c.density_tier, "grounding": c.grounding,
        "params": c.params, "sha256": occupancy_sha256(c), "voxels": int(c.occ.sum()),
        "sockets": c.sockets, "sockets_m": sockets_m, "bones": c.bone_names, "palette": c.palette_names,
        "quality": {k: deep[k] for k in ("khronos_errors", "khronos_warnings", "normals_valid",
                                          "cross_bone_merged_triangles", "non_rigid_vertices", "triangles")},
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"glb_path": str(glb_path), "vox_path": str(vox_path), "meta_path": str(meta_path),
            "world_min": bounds["world_min"], "world_max": bounds["world_max"], "quality": deep}
