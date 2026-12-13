"""QD 片手剣を正式素体 `voxel_base3h_ref`（16ボーン不変）の `Weapon_R` ソケットへ装着し、既存の監査で検証する。

素体・骨格・基本4モーションは一切変更しない。変化するのは剣だけ。研究版（base3h-swordsman-1h）の
`export_swordsman_glb` と `audit_swordsman_glb`（Khronos / 骨境界 / 剛体 / 基本4モーション不変 / 武器床クリアランス /
身体干渉 等）をそのまま使い、合否を全て記録する。不合格の剣はゲーム投入可としない。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

from .interfaces import VoxelAsset

ROOT = Path(__file__).resolve().parents[3]
RESEARCH = ROOT / "docs" / "research" / "base3h-swordsman-1h"


def _paths() -> None:
    for p in (ROOT / "scripts", RESEARCH / "sources" / "generators"):
        s = str(p)
        if s not in sys.path:
            sys.path.insert(0, s)


def mount_and_audit(asset: VoxelAsset, out_dir: Path, name: str) -> Dict[str, Any]:
    _paths()
    import build_voxel_base3h_ref as ref
    import swordsman_audit as audit
    import swordsman_rig as rig
    from run_phase6_mesh_opt import inspect_glb_deep
    from .adapters.sword1h import _load

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    glb = out_dir / f"{name}.glb"
    cfg = json.loads((RESEARCH / "final_best" / "animations.json").read_text(encoding="utf-8"))
    mod = _load()
    spec = mod.WeaponSpec(**asset.metadata["export"]["weapon_spec"])
    rig.export_swordsman_glb(ref, glb, cfg, spec)
    deep = inspect_glb_deep(glb)
    rep, _ = audit.audit_swordsman_glb(glb, ROOT, ROOT / "external" / "gltf-validator",
                                       out_dir / f"{name}.audit.json", out_dir / f"{name}.telemetry.json")
    gates = {k: (bool(v.get("pass", v)) if isinstance(v, dict) else bool(v)) for k, v in rep["gates"].items()}
    return {"name": name, "glb": str(glb), "triangles": deep["triangles"],
            "khronos_errors": deep["khronos_errors"], "khronos_warnings": deep["khronos_warnings"],
            "cross_bone_merged_triangles": deep["cross_bone_merged_triangles"],
            "non_rigid_vertices": deep["non_rigid_vertices"], "audit_gates": gates,
            "all_gates_passed": bool(all(gates.values()) and deep["khronos_errors"] == 0
                                     and deep["khronos_warnings"] == 0
                                     and deep["cross_bone_merged_triangles"] == 0 and deep["non_rigid_vertices"] == 0),
            "weapon_total_len_vox": spec.total_len_vox}
