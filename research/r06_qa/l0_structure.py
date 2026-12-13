"""L0: GLB 構造。既存の必須ゲート（Khronos 0/0・法線・rigid weight・骨境界）を再利用する。

重い検証は既存 `run_phase6_mesh_opt.inspect_glb_deep` に委譲し、再実装しない。
検証器が無い環境では PASS ではなく skipped を返す（未実施を合格と混同しない）。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from .schema import Finding, LayerResult

L = "L0"
_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def default_inspector(glb: Path) -> dict:
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import run_phase6_mesh_opt as m
    override = os.environ.get("R06_GLTF_VALIDATOR_DIR")
    if override:
        m.VALIDATOR_DIR = Path(override)
    if not Path(m.VALIDATOR_DIR).exists():
        raise FileNotFoundError(f"gltf-validator が見つかりません: {m.VALIDATOR_DIR}（R06_GLTF_VALIDATOR_DIR で指定可）")
    return m.inspect_glb_deep(Path(glb).resolve())


def evaluate(glb: Path, profile: dict, *, inspector=None) -> LayerResult:
    t0 = time.perf_counter()
    try:
        info = (inspector or default_inspector)(Path(glb))
    except (FileNotFoundError, OSError) as exc:
        return LayerResult.skipped(L, f"{type(exc).__name__}: {exc}")
    except Exception as exc:  # node 実行失敗など。握りつぶさず skipped に理由を残す
        return LayerResult.skipped(L, f"検査器の実行失敗: {type(exc).__name__}: {exc}")
    fs: list[Finding] = []
    if info["khronos_errors"] or info["khronos_warnings"]:
        fs.append(Finding("L0_KHRONOS", L, "hard", f"Khronos errors={info['khronos_errors']} warnings={info['khronos_warnings']}",
                          info["khronos_errors"] + info["khronos_warnings"], 0))
    if not info["normals_valid"]:
        fs.append(Finding("L0_NORMALS", L, "hard", f"法線が不正（最大単位長誤差 {info['normal_max_len_err']}）", info["normal_max_len_err"], 1e-3))
    if info["rig_compatible"]:
        if info["cross_bone_merged_triangles"]:
            fs.append(Finding("L0_CROSS_BONE", L, "hard", f"骨境界を跨ぐ三角形 {info['cross_bone_merged_triangles']}", info["cross_bone_merged_triangles"], 0))
        if info["non_rigid_vertices"]:
            fs.append(Finding("L0_NON_RIGID", L, "hard", f"非剛体ウェイト頂点 {info['non_rigid_vertices']}", info["non_rigid_vertices"], 0))
    return LayerResult(L, findings=fs, elapsed_ms=(time.perf_counter() - t0) * 1000,
                       metrics={k: info[k] for k in ("triangles", "vertices", "glb_bytes", "draw_calls", "rig_compatible", "animations")})
