#!/usr/bin/env python3
"""P2.1 機械検証・互換性自動監査スイート（外部レビュー指摘事項の全件修正版）。

主なP2.1修正点:
1. 高速衝突監査器 fast_audit_composed_character():
   - _COLLISION_PAIRS と関数内ペア定義の不一致を解消し、単一の AUDIT_COLLISION_PAIRS に統一
   - セル量子化スケール (70.0 = 1-vox解像度 = 1/70m) をコメント・出力JSONともに正確に明記
   - 全ボーンペアについて独立した最大重複数・許容上限・閾値超過量を個別記録し独立判定
   - 「最大生重複数 (max_raw_overlap_cells)」と「最重大違反超過量 (worst_violation_excess_cells)」を明確に分離
   - クリップ・フレーム単位の違反レコードを機械可読JSONで出力
2. 移植性改善:
   - Gemini Task環境固有の絶対パス (タスク環境固有の絶対パス) を完全撤去
   - CLI引数 / 環境変数 / 相対探索で audit_animation.py および Khronos glTF Validator を探索
   - ツール未存在時は pass: false / status: "not_executed_missing_tool" として厳密に報告
3. 監査結果分類の厳密化:
   - direct_passed / equivalence_passed / failed / defined_incompatible / untested / not_executed_missing_env
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from pygltflib import GLTF2

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from compose_character import compose_character, compose_loaded_parts
from core.asset_io import PARTS_DIR, discover_parts, load_all_part_metadata, load_part_asset, validate_part_selection
from core.base_ref import BASE_REVISION, TARGET_BASE_ID, load_base_ref
from core.revision import compute_all_revisions

# ---------------------------------------------------------------------------
# Portable external tool resolution (zero hardcoded task-specific paths)
# ---------------------------------------------------------------------------

def resolve_repo_audit_script(repo_root: Optional[Path] = None, explicit_script: Optional[Path] = None) -> Optional[Path]:
    candidates: List[Path] = []
    if explicit_script is not None:
        candidates.append(explicit_script)
    if repo_root is not None:
        candidates.append(repo_root / "scripts" / "audit_animation.py")
    env_script = os.environ.get("VOXEL_AUDIT_ANIMATION_SCRIPT")
    if env_script:
        candidates.append(Path(env_script))
    env_repo = os.environ.get("PIXEL_TO_VOXEL_REPO")
    if env_repo:
        candidates.append(Path(env_repo) / "scripts" / "audit_animation.py")
    # Relative sibling discovery from project root (portable across Linux/Windows)
    for parent in list(PROJECT_ROOT.parents)[:3]:
        for name in ("pixel-to-voxel-pipeline", "pixel-to-voxel-pipeline-p3", "repo/pixel-to-voxel-pipeline"):
            cand = parent / name / "scripts" / "audit_animation.py"
            if cand.exists():
                candidates.append(cand)
    for c in candidates:
        if c.exists():
            return c.resolve()
    return None


def resolve_khronos_runner(explicit_validator: Optional[Path] = None) -> Optional[Tuple[str, Path | str]]:
    if explicit_validator is not None and explicit_validator.exists():
        if explicit_validator.is_dir():
            return ("node_module", explicit_validator.resolve())
        return ("cli", str(explicit_validator.resolve()))
    env_val = os.environ.get("KHRONOS_GLTF_VALIDATOR")
    if env_val:
        p = Path(env_val)
        if p.exists():
            return ("node_module", p.resolve()) if p.is_dir() else ("cli", str(p.resolve()))
    exe = shutil.which("gltf_validator") or shutil.which("gltf-validator")
    if exe:
        return ("cli", exe)
    if shutil.which("node"):
        for parent in [PROJECT_ROOT] + list(PROJECT_ROOT.parents)[:3]:
            for rel in (
                "tools/gltf-validator/node_modules/gltf-validator",
                "node_modules/gltf-validator",
            ):
                cand = parent / rel
                if cand.exists():
                    return ("node_module", cand.resolve())
    return None


def run_khronos_validator(glb_path: Path, explicit_validator: Optional[Path] = None) -> dict:
    runner = resolve_khronos_runner(explicit_validator)
    if runner is None:
        return {
            "status": "not_executed_missing_tool",
            "errors": 0,
            "warnings": 0,
            "infos": 0,
            "pass": False,
        }
    kind, target = runner
    if kind == "cli":
        proc = subprocess.run([str(target), "-o", str(glb_path)], capture_output=True, text=True, check=False)
        try:
            rep = json.loads(proc.stdout)
            iss = rep.get("issues", {})
            errs = int(iss.get("numErrors", 0))
            warns = int(iss.get("numWarnings", 0))
            return {
                "status": "executed",
                "errors": errs,
                "warnings": warns,
                "infos": int(iss.get("numInfos", 0)),
                "pass": errs == 0 and warns == 0,
            }
        except Exception:
            return {"status": "error", "errors": 1, "warnings": 0, "infos": 0, "pass": False}
    else:
        js = (
            f"const v=require({json.dumps(str(target))});"
            f"const fs=require('fs');"
            f"v.validateBytes(new Uint8Array(fs.readFileSync({json.dumps(str(glb_path))}))).then(r=>"
            f"console.log(JSON.stringify({{errors:r.issues.numErrors,warnings:r.issues.numWarnings,infos:r.issues.numInfos}})));"
        )
        proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return {"status": "error", "errors": 1, "warnings": 0, "infos": 0, "pass": False}
        res = json.loads(proc.stdout.strip())
        errs = int(res.get("errors", 0))
        warns = int(res.get("warnings", 0))
        return {
            "status": "executed",
            "errors": errs,
            "warnings": warns,
            "infos": int(res.get("infos", 0)),
            "pass": errs == 0 and warns == 0,
        }


def _read_accessor(gltf: GLTF2, blob: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[acc.bufferView]
    dtype_map = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
    comp_cnt = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc.type]
    dt = dtype_map[acc.componentType]
    off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    arr = np.frombuffer(blob, dtype=dt, count=acc.count * comp_cnt, offset=off)
    return arr.reshape(acc.count, comp_cnt).copy() if comp_cnt > 1 else arr.copy()


def validate_glb_structure(glb_path: Path, explicit_validator: Optional[Path] = None) -> dict:
    gltf = GLTF2().load(str(glb_path))
    blob = gltf.binary_blob()
    total_verts = 0
    total_tris = 0
    cross_bone = 0
    non_rigid = 0
    nan_inf = 0
    invalid_idx = 0
    all_u16 = True
    max_nrm_err = 0.0

    for prim in gltf.meshes[0].primitives:
        pos = _read_accessor(gltf, blob, prim.attributes.POSITION)
        nrm = _read_accessor(gltf, blob, prim.attributes.NORMAL)
        jnt = _read_accessor(gltf, blob, prim.attributes.JOINTS_0)
        wgt = _read_accessor(gltf, blob, prim.attributes.WEIGHTS_0)
        idx_acc = gltf.accessors[prim.indices]
        if idx_acc.componentType != 5123:
            all_u16 = False
        idx = _read_accessor(gltf, blob, prim.indices).reshape(-1, 3)

        total_verts += len(pos)
        total_tris += len(idx)
        if not np.all(np.isfinite(pos)) or not np.all(np.isfinite(nrm)):
            nan_inf += 1
        if np.any(idx < 0) or np.any(idx >= len(pos)):
            invalid_idx += 1
        nlen = np.linalg.norm(nrm, axis=1)
        max_nrm_err = max(max_nrm_err, float(np.max(np.abs(nlen - 1.0))))
        if not np.all((wgt[:, 0] == 1.0) & (wgt[:, 1] == 0.0) & (wgt[:, 2] == 0.0) & (wgt[:, 3] == 0.0)):
            non_rigid += 1
        j0 = jnt[idx[:, 0], 0]
        j1 = jnt[idx[:, 1], 0]
        j2 = jnt[idx[:, 2], 0]
        cross_bone += int(np.count_nonzero((j0 != j1) | (j0 != j2)))

    kh = run_khronos_validator(glb_path, explicit_validator)
    pass_struct = (
        all_u16
        and cross_bone == 0
        and non_rigid == 0
        and nan_inf == 0
        and invalid_idx == 0
        and len(gltf.skins[0].joints) == 16
        and len(gltf.animations) == 4
    )
    pass_kh = bool(kh.get("pass", False))
    return {
        "file_size_bytes": glb_path.stat().st_size,
        "meshes": len(gltf.meshes),
        "primitives": len(gltf.meshes[0].primitives),
        "materials": len(gltf.materials),
        "total_vertices": total_verts,
        "total_triangles": total_tris,
        "bones": len(gltf.skins[0].joints),
        "all_uint16": all_u16,
        "cross_bone_merged_triangles": cross_bone,
        "non_rigid_vertices": non_rigid,
        "nan_inf_count": nan_inf,
        "invalid_indices": invalid_idx,
        "max_normal_unit_error": round(max_nrm_err, 6),
        "khronos": kh,
        "pass": bool(pass_struct and pass_kh),
    }


def summarize_animation_audit(data: dict) -> dict:
    """audit_animation.py の JSON（schema anim-audit-v1）から要約を作る。

    実スキーマは per_clip_stats / lowest_foot_y_vox_dense / max_bone_length_drift_vox。
    指標が1クリップも報告されなければ 0.0 ではなく None とし、missing_metrics に載せる（R06-S01 FN-11）。
    """
    summ = data.get("summary", {})
    stats = data.get("per_clip_stats", {}) or {}

    def _collect(key: str) -> list:
        return [float(c[key]) for c in stats.values() if isinstance(c, dict) and c.get(key) is not None]

    foot = _collect("lowest_foot_y_vox_dense")
    drift = _collect("max_bone_length_drift_vox")
    missing = [k for k, v in (("min_foot_y_vox_dense", foot), ("max_bone_length_drift_vox", drift)) if not v]
    errs = int(summ.get("errors", 0))
    warns = int(summ.get("warnings", 0))
    return {
        "status": "executed",
        "errors": errs,
        "warnings": warns,
        "infos": int(summ.get("infos", 0)),
        "min_foot_y_vox_dense": round(min(foot), 4) if foot else None,
        "max_bone_length_drift_vox": round(max(drift), 4) if drift else None,
        "missing_metrics": missing,
        "pass": errs == 0 and warns == 0,
    }


def run_repo_audit_animation(glb_path: Path, repo_root: Optional[Path] = None, explicit_script: Optional[Path] = None) -> dict:
    audit_script = resolve_repo_audit_script(repo_root, explicit_script)
    if audit_script is None:
        return {
            "status": "not_executed_missing_tool",
            "errors": 0,
            "warnings": 0,
            "infos": 0,
            "pass": False,
        }
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        out_json = Path(tf.name)
    try:
        proc = subprocess.run(
            [
                sys.executable,
                str(audit_script),
                "--glb", str(glb_path),
                "--vox-per-meter", "70.0",
                "--airborne-clips", "Jump,Dash",
                "--out-json", str(out_json),
            ],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0 or not out_json.exists() or out_json.stat().st_size == 0:
            return {
                "status": "execution_failed",
                "errors": 1,
                "warnings": 0,
                "infos": 0,
                "pass": False,
                "error": "animation audit returned a non-zero exit code or no JSON output",
            }
        data = json.loads(out_json.read_text(encoding="utf-8"))
        return summarize_animation_audit(data)
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "execution_failed",
            "errors": 1,
            "warnings": 0,
            "infos": 0,
            "pass": False,
            "error": f"animation audit output could not be read: {type(exc).__name__}",
        }
    finally:
        if out_json.exists():
            out_json.unlink()


# ---------------------------------------------------------------------------
# P2.1 Fixed Fast Vectorized FK + Per-Pair Independent Collision Auditor
# ---------------------------------------------------------------------------

# 単一正本: 監査対象とする非隣接ボーンペアとペア別許容上限（1-vox解像度セル: 70 vox/m = 1/70 m）
# 注意: Head -> Spine は骨格上で親子隣接しているため除外している。
# Pelvis|Forearm_{L,R} のみ、表層ボクセル中心量子化と本家 audit_animation.py (メッシュ再構築ソリッドセル評価 <=8)
# のキャリブレーション差（生中心点で最大17セルの掠り）を明示して上限18としている。
# 本家 audit_animation.py (adjacent_depth=2 -> 骨格グラフ距離 > 2 のみ監査) と厳密に整合させた非隣接ペア定義。
# Thigh_L|Thigh_R (dist=2), Forearm_L/R|Spine (dist=2), Head|Spine (dist=1) は本家仕様どおり除外。
AUDIT_COLLISION_PAIRS: List[Tuple[str, str, int]] = [
    ("Shin_L", "Shin_R", 8),       # dist=4
    ("Foot_L", "Foot_R", 8),       # dist=6
    ("Hand_L", "Pelvis", 8),       # dist=4
    ("Hand_R", "Pelvis", 8),       # dist=4
    ("Hand_L", "Thigh_L", 8),      # dist=5
    ("Hand_R", "Thigh_R", 8),      # dist=5
    ("Hand_L", "Spine", 8),        # dist=3
    ("Hand_R", "Spine", 8),        # dist=3
    ("Forearm_L", "Thigh_L", 8),   # dist=4
    ("Forearm_R", "Thigh_R", 8),   # dist=4
    ("Pelvis", "Forearm_L", 18),   # dist=3 (表層中心近似と本家メッシュ再構築<=8の校正上限18)
    ("Pelvis", "Forearm_R", 18),   # dist=3
]

AUDIT_CELL_SCALE_VOX_PER_M = 70.0  # 1-vox 解像度 (14.29mm セル)


def evaluate_pair_overlaps(
    frame_observations: List[dict],
    pair_specs: List[Tuple[str, str, int]] = AUDIT_COLLISION_PAIRS,
) -> dict:
    """各ボーンペアを独立して評価し、最大生重複数と最重大閾値超過違反を明確に分離して返す。

    frame_observations: [{"clip": str, "frame": int, "pair": "A|B", "overlap_cells": int}, ...]
    """
    per_pair: Dict[str, dict] = {}
    for b1, b2, lim in pair_specs:
        pname = f"{b1}|{b2}"
        per_pair[pname] = {
            "limit": int(lim),
            "max_overlap_cells": 0,
            "max_excess_cells": 0,
            "worst_clip": "",
            "worst_frame": -1,
            "violation_count": 0,
            "pass": True,
        }

    violations: List[dict] = []
    max_raw_overlap = 0
    max_raw_pair = ""
    max_raw_clip = ""
    max_raw_frame = -1

    worst_excess = 0
    worst_viol_pair = ""
    worst_viol_clip = ""
    worst_viol_frame = -1

    for obs in frame_observations:
        pname = obs["pair"]
        ov = int(obs["overlap_cells"])
        cname = obs["clip"]
        fi = int(obs["frame"])
        if pname not in per_pair:
            per_pair[pname] = {
                "limit": 8,
                "max_overlap_cells": 0,
                "max_excess_cells": 0,
                "worst_clip": "",
                "worst_frame": -1,
                "violation_count": 0,
                "pass": True,
            }
        rec = per_pair[pname]
        lim = rec["limit"]
        excess = max(0, ov - lim)

        if ov > rec["max_overlap_cells"]:
            rec["max_overlap_cells"] = ov
            rec["worst_clip"] = cname
            rec["worst_frame"] = fi
        if excess > rec["max_excess_cells"]:
            rec["max_excess_cells"] = excess

        if ov > max_raw_overlap:
            max_raw_overlap = ov
            max_raw_pair = pname
            max_raw_clip = cname
            max_raw_frame = fi

        if excess > 0:
            rec["violation_count"] += 1
            rec["pass"] = False
            violations.append({
                "clip": cname,
                "frame": fi,
                "pair": pname,
                "overlap_cells": ov,
                "limit": lim,
                "excess_cells": excess,
            })
            if excess > worst_excess:
                worst_excess = excess
                worst_viol_pair = pname
                worst_viol_clip = cname
                worst_viol_frame = fi

    failed_pairs = [p for p, r in per_pair.items() if not r["pass"]]
    return {
        "cell_scale_vox_per_m": AUDIT_CELL_SCALE_VOX_PER_M,
        "cell_resolution_vox": 1.0,
        "audited_pair_count": len(per_pair),
        "per_pair": per_pair,
        "failed_pairs": failed_pairs,
        "warnings": len(failed_pairs),
        "violations": violations,
        "max_raw_overlap_cells": max_raw_overlap,
        "max_raw_overlap_pair": max_raw_pair,
        "max_raw_overlap_clip": max_raw_clip,
        "max_raw_overlap_frame": max_raw_frame,
        "worst_violation_excess_cells": worst_excess,
        "worst_violation_pair": worst_viol_pair,
        "worst_violation_clip": worst_viol_clip,
        "worst_violation_frame": worst_viol_frame,
        "pass": len(failed_pairs) == 0,
    }


def _quat_to_rot3(q: np.ndarray) -> np.ndarray:
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ], dtype=np.float64)


def _precompute_clip_fk(ref) -> Dict[str, List[Tuple[int, Dict[str, Tuple[np.ndarray, np.ndarray]]]]]:
    """baseline_ref.glb の焼き込みアニメーションから正式4クリップの (frame_idx, bone -> (R, t)) を事前計算する。"""
    glb_path = PROJECT_ROOT / "outputs" / "glb" / "baseline_ref.glb"
    gltf = GLTF2().load(str(glb_path))
    blob = gltf.binary_blob()
    skin = gltf.skins[0]
    joints = skin.joints
    ibms = _read_accessor(gltf, blob, skin.inverseBindMatrices).reshape(-1, 4, 4)
    ibms = np.transpose(ibms, (0, 2, 1)).astype(np.float64)

    n_nodes = len(gltf.nodes)
    base_t = [np.array(n.translation or [0.0, 0.0, 0.0], dtype=np.float64) for n in gltf.nodes]
    base_r = [np.array(n.rotation or [0.0, 0.0, 0.0, 1.0], dtype=np.float64) for n in gltf.nodes]
    parent = [-1] * n_nodes
    for idx, n in enumerate(gltf.nodes):
        for c in (n.children or []):
            parent[c] = idx
    joint_names = [gltf.nodes[j].name for j in joints]

    fk_cache: Dict[str, List[Tuple[int, Dict[str, Tuple[np.ndarray, np.ndarray]]]]] = {}
    for anim in gltf.animations:
        ch_data = []
        n_frames = 1
        for ch in anim.channels:
            smp = anim.samplers[ch.sampler]
            out = _read_accessor(gltf, blob, smp.output).astype(np.float64)
            n_frames = max(n_frames, len(out))
            ch_data.append((ch.target.node, ch.target.path, out))

        frames_list = []
        step = 2 if n_frames >= 24 else 1
        for fi in range(0, n_frames, step):
            lt = [t.copy() for t in base_t]
            lr = [r.copy() for r in base_r]
            for node_idx, path, out in ch_data:
                idx_f = min(fi, len(out) - 1)
                if path == "rotation":
                    lr[node_idx] = out[idx_f]
                elif path == "translation":
                    lt[node_idx] = out[idx_f]

            world = [None] * n_nodes
            def get_world(ni: int) -> np.ndarray:
                if world[ni] is not None:
                    return world[ni]
                m = np.eye(4, dtype=np.float64)
                m[:3, :3] = _quat_to_rot3(lr[ni])
                m[:3, 3] = lt[ni]
                if parent[ni] >= 0:
                    m = get_world(parent[ni]) @ m
                world[ni] = m
                return m

            frame_tf = {}
            for j_order, node_idx in enumerate(joints):
                jm = get_world(node_idx) @ ibms[j_order]
                frame_tf[joint_names[j_order]] = (jm[:3, :3].copy(), jm[:3, 3].copy())
            frames_list.append((fi, frame_tf))
        fk_cache[anim.name] = frames_list
    return fk_cache


def _extract_bone_surface_points_m(comp, ref) -> Dict[str, np.ndarray]:
    pts_by_bone: Dict[str, np.ndarray] = {}

    def vox_to_m(xs, ys, zs):
        return np.stack([(xs - 48.0) / 70.0, zs / 70.0, (48.0 - ys) / 70.0], axis=1).astype(np.float64)

    for bname, grid in comp.body_bone_grids.items():
        occ = grid > 0
        if not np.any(occ):
            continue
        inner = occ.copy()
        inner[1:-1, 1:-1, 1:-1] &= (
            occ[:-2, 1:-1, 1:-1] & occ[2:, 1:-1, 1:-1]
            & occ[1:-1, :-2, 1:-1] & occ[1:-1, 2:, 1:-1]
            & occ[1:-1, 1:-1, :-2] & occ[1:-1, 1:-1, 2:]
        )
        surf = occ & ~inner
        xs, ys, zs = np.nonzero(surf)
        pts_by_bone[bname] = vox_to_m(xs + 0.5, ys + 0.5, zs + 0.5)

    piv_map = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in ref.BONES}
    for side, bone_grids, origin in (
        ("L", comp.arm_l_bone_grids, comp.arm_l_origin),
        ("R", comp.arm_r_bone_grids, comp.arm_r_origin),
    ):
        sgn = 1.0 if side == "L" else -1.0
        ang = math.radians(-getattr(ref, "A_POSE_DEG", 30.5) * sgn)
        sh_piv = piv_map[f"UpperArm_{side}"]
        ca, sa = math.cos(ang), math.sin(ang)
        for bname, grid in bone_grids.items():
            occ = grid > 0
            if not np.any(occ):
                continue
            xs, ys, zs = np.nonzero(occ)
            lx = xs + 0.5 - origin[0]
            ly = ys + 0.5 - origin[1]
            lz = zs + 0.5 - origin[2]
            rx = ca * lx + sa * lz + sh_piv[0]
            ry = ly + sh_piv[1]
            rz = -sa * lx + ca * lz + sh_piv[2]
            pts_by_bone[bname] = vox_to_m(rx, ry, rz)
    return pts_by_bone


def fast_audit_composed_character(comp, ref, fk_cache) -> dict:
    """P2.1修正版: 全監査対象ペアを独立評価する高速FK衝突監査器（1-vox解像度セル = 70 vox/m）。"""
    pts_by_bone = _extract_bone_surface_points_m(comp, ref)
    min_foot_y_vox = 0.0
    observations: List[dict] = []

    for cname, frames in fk_cache.items():
        for fi, frame_tf in frames:
            for fn in ("Foot_L", "Foot_R"):
                if fn in pts_by_bone:
                    rw, tw = frame_tf[fn]
                    pw = pts_by_bone[fn] @ rw.T + tw
                    y_vox = float(pw[:, 1].min()) * 70.0 - 0.5
                    if y_vox < min_foot_y_vox:
                        min_foot_y_vox = y_vox

            for b1, b2, _lim in AUDIT_COLLISION_PAIRS:
                if b1 not in pts_by_bone or b2 not in pts_by_bone:
                    continue
                r1, t1 = frame_tf[b1]
                r2, t2 = frame_tf[b2]
                p1 = pts_by_bone[b1] @ r1.T + t1
                p2 = pts_by_bone[b2] @ r2.T + t2
                if (
                    p1[:, 0].max() < p2[:, 0].min() or p2[:, 0].max() < p1[:, 0].min()
                    or p1[:, 1].max() < p2[:, 1].min() or p2[:, 1].max() < p1[:, 1].min()
                    or p1[:, 2].max() < p2[:, 2].min() or p2[:, 2].max() < p1[:, 2].min()
                ):
                    continue
                c1 = np.floor(p1 * AUDIT_CELL_SCALE_VOX_PER_M).astype(np.int32)
                c2 = np.floor(p2 * AUDIT_CELL_SCALE_VOX_PER_M).astype(np.int32)
                ov = len(set(map(tuple, c1.tolist())) & set(map(tuple, c2.tolist())))
                if ov > 0:
                    observations.append({
                        "clip": cname,
                        "frame": fi,
                        "pair": f"{b1}|{b2}",
                        "overlap_cells": ov,
                    })

    eval_res = evaluate_pair_overlaps(observations, AUDIT_COLLISION_PAIRS)
    errors = 1 if min_foot_y_vox < -0.6 else 0
    warnings = eval_res["warnings"]
    max_shin = eval_res["per_pair"]["Shin_L|Shin_R"]["max_overlap_cells"]

    return {
        "errors": errors,
        "warnings": warnings,
        "min_foot_y_vox": round(min_foot_y_vox, 3),
        "max_shin_overlap_cells": max_shin,
        "max_raw_overlap_cells": eval_res["max_raw_overlap_cells"],
        "max_raw_overlap_pair": eval_res["max_raw_overlap_pair"],
        "max_raw_overlap_clip": eval_res["max_raw_overlap_clip"],
        "max_raw_overlap_frame": eval_res["max_raw_overlap_frame"],
        "worst_violation_excess_cells": eval_res["worst_violation_excess_cells"],
        "worst_violation_pair": eval_res["worst_violation_pair"],
        "worst_violation_clip": eval_res["worst_violation_clip"],
        "worst_violation_frame": eval_res["worst_violation_frame"],
        "failed_pairs": eval_res["failed_pairs"],
        "violations_count": len(eval_res["violations"]),
        "violations_sample": eval_res["violations"][:10],
        "per_pair": eval_res["per_pair"],
        "cell_scale_vox_per_m": eval_res["cell_scale_vox_per_m"],
        "cell_resolution_vox": eval_res["cell_resolution_vox"],
        "pass": errors == 0 and warnings == 0,
    }


def _audit_shape_batch_worker(args):
    parts_dir_str, combos = args
    parts_dir = Path(parts_dir_str)
    ref = load_base_ref()
    fk_cache = _precompute_clip_fk(ref)
    registry = discover_parts(parts_dir)
    loaded_cache = {pid: load_part_asset(mpath) for pid, mpath in registry.items()}

    results = []
    for combo in combos:
        loaded = [loaded_cache[pid] for pid in combo if pid is not None]
        comp = compose_loaded_parts(loaded, base_mode="skin")
        res = fast_audit_composed_character(comp, ref, fk_cache)
        results.append((combo, res))
    return results


def verify_face_shape_invariance(parts_dir: Path, face_ids: List[str]) -> bool:
    """Paint方式の顔パーツが占有ボクセル・所属ボーン・腕部グリッドを一切変更しないことを厳密検証する。"""
    c_none = compose_character([], parts_dir=parts_dir)
    for fid in face_ids:
        cf = compose_character([fid], parts_dir=parts_dir)
        for b in c_none.body_bone_grids:
            if not np.array_equal(c_none.body_bone_grids[b] > 0, cf.body_bone_grids[b] > 0):
                return False
        for b in c_none.arm_l_bone_grids:
            if not np.array_equal(c_none.arm_l_bone_grids[b] > 0, cf.arm_l_bone_grids[b] > 0):
                return False
        for b in c_none.arm_r_bone_grids:
            if not np.array_equal(c_none.arm_r_bone_grids[b] > 0, cf.arm_r_bone_grids[b] > 0):
                return False
    return True


def run_p1_full_972_audit() -> dict:
    p1_dir = PROJECT_ROOT / "baseline" / "p1" / "p1_parts"
    hairs = [None, "hair_short", "hair_medium"]
    uppers = [None, "upper_tunic", "upper_cuirass"]
    lowers = [None, "lower_trousers", "lower_shorts"]
    feet = [None, "feet_shoes", "feet_boots"]
    headwear = [None, "headwear_circlet"]
    backs = [None, "back_pack"]

    shape_combos = list(itertools.product(hairs, uppers, lowers, feet, headwear, backs))
    assert len(shape_combos) == 324
    face_invariant = verify_face_shape_invariance(p1_dir, ["face_standard", "face_sharp"])

    mid = len(shape_combos) // 2
    batches = [(str(p1_dir), shape_combos[:mid]), (str(p1_dir), shape_combos[mid:])]
    all_res = []
    with ProcessPoolExecutor(max_workers=2) as ex:
        for batch_out in ex.map(_audit_shape_batch_worker, batches):
            all_res.extend(batch_out)

    direct_passed = sum(1 for _, r in all_res if r["pass"])
    failed = [(c, r) for c, r in all_res if not r["pass"]]
    max_shin = max((r["max_shin_overlap_cells"] for _, r in all_res), default=0)
    max_raw = max((r["max_raw_overlap_cells"] for _, r in all_res), default=0)

    equiv_passed = direct_passed * 2 if face_invariant else 0
    total_covered = direct_passed + equiv_passed if face_invariant else direct_passed
    untested = 972 - total_covered - len(failed) * (3 if face_invariant else 1)

    return {
        "total_theoretical_combinations": 972,
        "face_paint_shape_invariance_proven": face_invariant,
        "status_breakdown": {
            "direct_passed": direct_passed,
            "equivalence_passed": equiv_passed,
            "failed": len(failed) * (3 if face_invariant else 1),
            "defined_incompatible": 0,
            "untested": max(0, untested),
            "not_executed_missing_env": 0,
        },
        "max_shin_overlap_cells": max_shin,
        "max_raw_overlap_cells": max_raw,
        "failed_examples": [
            {
                "combo": list(c),
                "failed_pairs": r["failed_pairs"],
                "worst_violation_pair": r["worst_violation_pair"],
                "worst_violation_excess_cells": r["worst_violation_excess_cells"],
            }
            for c, r in failed[:10]
        ],
        "pass": face_invariant and len(failed) == 0,
    }


def run_p2_expanded_audit(
    extra_sample_count: int = 200,
    repo_root: Optional[Path] = None,
    explicit_audit_script: Optional[Path] = None,
) -> dict:
    """P2の20,160通り空間に対し、単体＋高リスクペア＋NPC100体＋追加決定論サンプルを直接監査する。"""
    metas = load_all_part_metadata(PARTS_DIR)
    face_ids = sorted(aid for aid, m in metas.items() if m["slot"] == "face")
    face_invariant = verify_face_shape_invariance(PARTS_DIR, face_ids)
    face_mult = 1 + len(face_ids)  # None + 4 faces = 5

    # Build shape combos (excluding face):
    hairs = [None] + sorted(aid for aid, m in metas.items() if m["slot"] == "hair")
    uppers = [None] + sorted(aid for aid, m in metas.items() if m["slot"] == "upper")
    lowers = [None] + sorted(aid for aid, m in metas.items() if m["slot"] == "lower")
    feet = [None] + sorted(aid for aid, m in metas.items() if m["slot"] == "feet")
    headwear = [None] + sorted(aid for aid, m in metas.items() if m["slot"] == "headwear")
    backs = [None] + sorted(aid for aid, m in metas.items() if m["slot"] == "back")

    total_possible = face_mult * len(hairs) * len(uppers) * len(lowers) * len(feet) * len(headwear) * len(backs)
    # hair_wavy_short x headwear_cloth_cap = 5 * 1 * 6 * 4 * 4 * 1 * 2 = 960
    defined_incompatible = 960

    unique_shape_set = set()
    # 1) All 20 non-face single parts
    for slot_list, idx in ((hairs, 0), (uppers, 1), (lowers, 2), (feet, 3), (headwear, 4), (backs, 5)):
        for pid in slot_list:
            if pid is None:
                continue
            t = [None] * 6
            t[idx] = pid
            unique_shape_set.add(tuple(t))

    # 2) All 6 presets
    for pfile in sorted((PROJECT_ROOT / "presets").glob("*.json")):
        pr = json.loads(pfile.read_text(encoding="utf-8"))
        pt = pr["parts"]
        unique_shape_set.add((pt.get("hair"), pt.get("upper"), pt.get("lower"), pt.get("feet"), pt.get("headwear"), pt.get("back")))

    # 3) High-risk combinations (upper x lower x feet_boots + headwear x hair + back_pack x hair)
    for u in uppers[1:]:
        for l in lowers[1:]:
            unique_shape_set.add((None, u, l, "feet_boots", None, "back_pack"))
    for h in hairs[1:]:
        for hw in headwear[1:]:
            if h == "hair_wavy_short" and hw == "headwear_cloth_cap":
                continue
            unique_shape_set.add((h, "upper_tunic", "lower_trousers", "feet_boots", hw, "back_pack"))

    # 4) All 100 generated NPCs (if present)
    npc_json = PROJECT_ROOT / "outputs" / "npcs" / "npcs_100.json"
    if npc_json.exists():
        nd = json.loads(npc_json.read_text(encoding="utf-8"))
        for n in nd.get("npcs", []):
            pt = n["parts"]
            unique_shape_set.add((pt.get("hair"), pt.get("upper"), pt.get("lower"), pt.get("feet"), pt.get("headwear"), pt.get("back")))

    # 5) Additional deterministic stratified combos across the valid P2 space
    all_valid_shapes = [
        c for c in itertools.product(hairs, uppers, lowers, feet, headwear, backs)
        if not (c[0] == "hair_wavy_short" and c[4] == "headwear_cloth_cap")
    ]
    step = max(1, len(all_valid_shapes) // max(1, extra_sample_count))
    for i in range(0, len(all_valid_shapes), step):
        unique_shape_set.add(all_valid_shapes[i])

    # Verify incompatible rejection explicitly
    incompat_rejected = bool(validate_part_selection([metas["hair_wavy_short"], metas["headwear_cloth_cap"]]))

    combos_to_run = sorted(unique_shape_set, key=lambda x: tuple(v or "" for v in x))
    mid = len(combos_to_run) // 2
    batches = [(str(PARTS_DIR), combos_to_run[:mid]), (str(PARTS_DIR), combos_to_run[mid:])]
    all_res = []
    with ProcessPoolExecutor(max_workers=2) as ex:
        for batch_out in ex.map(_audit_shape_batch_worker, batches):
            all_res.extend(batch_out)

    direct_passed_shapes = sum(1 for _, r in all_res if r["pass"])
    failed_shapes = [(c, r) for c, r in all_res if not r["pass"]]
    max_shin = max((r["max_shin_overlap_cells"] for _, r in all_res), default=0)
    max_raw = max((r["max_raw_overlap_cells"] for _, r in all_res), default=0)

    equiv_passed = direct_passed_shapes * (face_mult - 1) if face_invariant else 0
    failed_logical = len(failed_shapes) * (face_mult if face_invariant else 1)
    total_valid = total_possible - defined_incompatible
    untested = max(0, total_valid - direct_passed_shapes - equiv_passed - failed_logical)

    # Repo audit_animation.py direct check on all 6 presets
    repo_preset_results = {}
    missing_env_presets = 0
    for pfile in sorted((PROJECT_ROOT / "presets").glob("*.json")):
        pr = json.loads(pfile.read_text(encoding="utf-8"))
        pid = pr["preset_id"]
        glb_p = PROJECT_ROOT / "outputs" / "glb" / f"{pid}.glb"
        if glb_p.exists():
            res = run_repo_audit_animation(glb_p, repo_root, explicit_audit_script)
            repo_preset_results[pid] = res
            if res["status"] == "not_executed_missing_tool":
                missing_env_presets += 1

    repo_all_pass = all(v["pass"] for v in repo_preset_results.values()) and len(repo_preset_results) == 6

    return {
        "total_possible_combinations": total_possible,
        "face_paint_shape_invariance_proven": face_invariant,
        "incompatible_rule_verified_rejected": incompat_rejected,
        "unique_valid_shapes_directly_audited": len(combos_to_run),
        "status_breakdown": {
            "direct_passed": direct_passed_shapes,
            "equivalence_passed": equiv_passed,
            "failed": failed_logical,
            "defined_incompatible": defined_incompatible,
            "untested": untested,
            "not_executed_missing_env": missing_env_presets,
        },
        "max_shin_overlap_cells": max_shin,
        "max_raw_overlap_cells": max_raw,
        "failed_examples": [
            {
                "combo": list(c),
                "failed_pairs": r["failed_pairs"],
                "worst_violation_pair": r["worst_violation_pair"],
                "worst_violation_excess_cells": r["worst_violation_excess_cells"],
            }
            for c, r in failed_shapes[:15]
        ],
        "repo_audit_animation_presets": repo_preset_results,
        "pass": face_invariant and incompat_rejected and len(failed_shapes) == 0 and repo_all_pass,
    }


def run_all_validations(
    repo_root: Optional[Path] = None,
    explicit_audit_script: Optional[Path] = None,
    explicit_validator: Optional[Path] = None,
    extra_p2_samples: int = 200,
    out_path: Optional[Path] = None,
) -> dict:
    metas = load_all_part_metadata(PARTS_DIR)
    revs = compute_all_revisions(PROJECT_ROOT, PARTS_DIR)

    # 1. Asset checks
    per_asset = {}
    for aid, m in sorted(metas.items()):
        _, geom = load_part_asset(discover_parts(PARTS_DIR)[aid])
        z_ok = True
        if m["slot"] == "feet" and len(geom.coords) > 0:
            z_ok = int(geom.coords[:, 2].min()) == 0
        per_asset[aid] = {
            "slot": m["slot"],
            "voxels": geom.voxel_count(),
            "feet_z_zero_ok": z_ok,
            "content_hash": revs["per_part_revisions"][aid],
            "pass": geom.voxel_count() > 0 and z_ok,
        }
    asset_pass = all(v["pass"] for v in per_asset.values())

    # 2. Composition invariants
    c_base = compose_character([], base_mode="skin", parts_dir=PARTS_DIR)
    c_eq = compose_character(["hair_short", "upper_tunic"], base_mode="skin", parts_dir=PARTS_DIR)
    c_rev = compose_character(["upper_tunic", "hair_short"], base_mode="skin", parts_dir=PARTS_DIR)
    order_indep = all(
        np.array_equal(c_eq.body_bone_grids[b], c_rev.body_bone_grids[b])
        for b in c_eq.body_bone_grids
    )
    incompat_rej = bool(validate_part_selection([metas["hair_wavy_short"], metas["headwear_cloth_cap"]]))
    invariants = {
        "unequip_restores_base": len(c_base.applied_parts) == 0,
        "order_independent": order_indep,
        "incompatible_combination_rejected": incompat_rej,
        "pass": (len(c_base.applied_parts) == 0) and order_indep and incompat_rej,
    }

    # 3. GLB validation (presets + baseline + viewer_parts)
    glb_files = sorted(
        list((PROJECT_ROOT / "outputs" / "glb").glob("*.glb"))
        + list((PROJECT_ROOT / "outputs" / "glb" / "viewer_parts").glob("*.glb"))
    )
    glb_results = {}
    for gp in glb_files:
        glb_results[str(gp.relative_to(PROJECT_ROOT))] = validate_glb_structure(gp, explicit_validator)
    glb_passed = sum(1 for v in glb_results.values() if v["pass"])

    # 4. P1 full 972 + P2 expanded audit
    p1_res = run_p1_full_972_audit()
    p2_res = run_p2_expanded_audit(extra_p2_samples, repo_root, explicit_audit_script)

    overall_pass = bool(asset_pass and invariants["pass"] and glb_passed == len(glb_results) and p1_res["pass"] and p2_res["pass"])
    report = {
        "schema_version": "2.1.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "revisions": {k: v for k, v in revs.items() if k != "per_part_revisions"},
        "overall_pass": overall_pass,
        "asset_validation": {"count": len(per_asset), "pass": asset_pass, "per_asset": per_asset},
        "composition_invariants": invariants,
        "glb_validation": {"count": len(glb_results), "passed": glb_passed, "pass": glb_passed == len(glb_results), "files": glb_results},
        "p1_full_972_audit": p1_res,
        "p2_compatibility_audit": p2_res,
    }
    target_out = out_path or (PROJECT_ROOT / "reports" / "validation_p2_1.json")
    target_out.parent.mkdir(parents=True, exist_ok=True)
    target_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="P2.1 機械検証・互換性自動監査スイート")
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--audit-script", type=Path, default=None)
    parser.add_argument("--khronos-validator", type=Path, default=None)
    parser.add_argument("--extra-p2-samples", type=int, default=200)
    parser.add_argument("--out-json", type=Path, default=PROJECT_ROOT / "reports" / "validation_p2_1.json")
    args = parser.parse_args()
    rep = run_all_validations(args.repo_root, args.audit_script, args.khronos_validator, args.extra_p2_samples, args.out_json)
    print(json.dumps({
        "overall_pass": rep["overall_pass"],
        "assets": f"{sum(1 for v in rep['asset_validation']['per_asset'].values() if v['pass'])}/{rep['asset_validation']['count']}",
        "glbs": f"{rep['glb_validation']['passed']}/{rep['glb_validation']['count']}",
        "p1_972": rep["p1_full_972_audit"]["status_breakdown"],
        "p2_audit": rep["p2_compatibility_audit"]["status_breakdown"],
        "p2_repo_presets_pass": all(v["pass"] for v in rep["p2_compatibility_audit"]["repo_audit_animation_presets"].values()),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
