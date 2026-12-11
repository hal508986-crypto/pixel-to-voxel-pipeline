#!/usr/bin/env python3
"""片手剣士 GLB の包括的技術監査スクリプト。

以下を一括検証し、audit.json および telemetry.json を出力する:
  1. Khronos glTF Validator (0 errors / 0 warnings)
  2. リポジトリ既存 audit_animation.py (0 errors / 0 warnings)
  3. 骨格・バインド姿勢・剛体スキニング・NaN/Inf 検証
  4. 既存基本4モーション (Idle/Walk/Dash/Jump) の完全不変性検証
  5. 武器固有監査（サブフレーム含む）:
     - Grip 位置・回転誤差 (Weapon_R vs Hand_R ソケット契約)
     - 剣先 (Blade_Tip) ワールド軌跡・速度・緩急比 (peak/mean)
     - 武器と床の最小距離 (weapon_ground_penetration)
     - 武器と人体コアの異常干渉 vs Hand_R の正常グリップ接触の分離
     - 推定 CoM（ボーン質量近似であることを明記）移動量
     - 接地区間と足滑り（移動クリップは仮想ベルト速度も算出）
     - ループ境界・コンボ接続性
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from pygltflib import GLTF2

FPS = 24.0
VPM = 70.0

# 推定 CoM 用ボーン質量比（厳密なボクセル積分ではなく骨格質量近似であることを出力JSONに明記）
ESTIMATED_BONE_MASS = {
    "Pelvis": 0.16,
    "Spine": 0.26,
    "Head": 0.22,  # 3頭身のため頭部質量比を高めに設定
    "UpperArm_L": 0.03, "Forearm_L": 0.02, "Hand_L": 0.01,
    "UpperArm_R": 0.03, "Forearm_R": 0.02, "Hand_R": 0.01,
    "Thigh_L": 0.06, "Shin_L": 0.04, "Foot_L": 0.02,
    "Thigh_R": 0.06, "Shin_R": 0.04, "Foot_R": 0.02,
    "Weapon_R": 0.03,
}


def run_khronos_validator(glb_path: Path, node_tools_dir: Path) -> dict:
    """ローカルインストール済み gltf-validator (Node) で Khronos 公式検証を実行する。"""
    validator_mod = node_tools_dir / "node_modules" / "gltf-validator"
    if not validator_mod.exists():
        return {"executed": False, "reason": f"gltf-validator not found at {validator_mod}"}
    js = (
        "const fs=require('fs'), v=require('gltf-validator');"
        "const data=fs.readFileSync(process.argv[1]);"
        "v.validateBytes(new Uint8Array(data)).then(r=>{"
        "console.log(JSON.stringify({numErrors:r.issues.numErrors,numWarnings:r.issues.numWarnings,"
        "numInfos:r.issues.numInfos,numHints:r.issues.numHints,messages:r.issues.messages.slice(0,20)}));"
        "}).catch(e=>{console.error(e);process.exit(1);});"
    )
    proc = subprocess.run(
        ["node", "-e", js, str(glb_path.resolve())],
        cwd=str(node_tools_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return {"executed": False, "reason": proc.stderr.strip() or proc.stdout.strip()}
    res = json.loads(proc.stdout)
    res["executed"] = True
    res["pass"] = (res["numErrors"] == 0 and res["numWarnings"] == 0)
    return res


def check_base4_invariance(rig, base_anim_cfg: dict, ref_mod) -> dict:
    """基本4クリップ (Idle/Walk/Dash/Jump) の全16基本ボーンの回転・移動が正本と一致するか検証する。"""
    base_clips = ["Idle", "Walk", "Dash", "Jump"]
    base_bones = {b["name"] for b in ref_mod.BONES}
    max_rot_err = 0.0
    max_trans_err = 0.0
    mismatches = []

    pivots_g = {}
    scale = 1.0 / ref_mod.VOX_PER_METER
    for b in ref_mod.BONES:
        p = b["pivot"]
        pivots_g[b["name"]] = np.array([
            float(np.float32((p[0] - ref_mod.CX) * scale)),
            float(np.float32(p[2] * scale)),
            float(np.float32(-(p[1] - ref_mod.CY) * scale)),
        ], dtype=np.float64)
    parent_map = {b["name"]: b["parent"] for b in ref_mod.BONES}

    for cname in base_clips:
        clip = rig.clip_by_name(cname)
        if clip is None:
            mismatches.append(f"Missing base clip: {cname}")
            continue
        cdata = base_anim_cfg["clips"][cname]
        frames = cdata["frames"]
        ch_map = {(rig.names[ch.node], ch.path): ch for ch in clip.channels}
        for bname, keys in cdata["bones"].items():
            if bname not in base_bones:
                continue
            track = ref_mod.sample_track(keys, frames, base_anim_cfg["fps"])
            # rotation check
            ch_r = ch_map.get((bname, "rotation"))
            if ch_r is None:
                mismatches.append(f"{cname}.{bname}: missing rotation channel")
                continue
            for f, k in enumerate(track):
                qg = ref_mod.vox_quat_to_gltf_quat(ref_mod.euler_xyz_to_quat_vox(*k["euler"]))
                qg /= max(float(np.linalg.norm(qg)), 1e-8)
                qg32 = qg.astype(np.float32).astype(np.float64)
                obs = ch_r.values[f]
                if float(np.dot(qg32, obs)) < 0.0:
                    obs = -obs
                comp_err = float(np.max(np.abs(qg32 - obs)))
                dot = min(1.0, max(-1.0, float(np.dot(qg32, obs)) / max(float(np.linalg.norm(qg32) * np.linalg.norm(obs)), 1e-12)))
                ang = 0.0 if comp_err < 1e-6 else math.degrees(2.0 * math.acos(min(1.0, abs(dot))))
                max_rot_err = max(max_rot_err, ang)
                if comp_err > 1e-5:
                    mismatches.append(f"{cname}.{bname}@f{f} quat comp_err={comp_err:.6f}")
            # translation check if present
            if any(any(abs(v) > 1e-6 for v in k["offset"]) for k in track):
                ch_t = ch_map.get((bname, "translation"))
                if ch_t is None:
                    mismatches.append(f"{cname}.{bname}: missing translation channel")
                    continue
                p_name = parent_map[bname]
                rest_t = pivots_g[bname] if p_name is None else (pivots_g[bname] - pivots_g[p_name])
                for f, k in enumerate(track):
                    ox, oy, oz = k["offset"]
                    exp_t = rest_t + np.array([ox * scale, oz * scale, -oy * scale], dtype=np.float64)
                    err = float(np.linalg.norm(ch_t.values[f] - exp_t)) * VPM
                    max_trans_err = max(max_trans_err, err)
                    if err > 1e-3:
                        mismatches.append(f"{cname}.{bname}@f{f} trans err={err:.5f} vox")

    return {
        "pass": len(mismatches) == 0 and max_rot_err < 1e-3 and max_trans_err < 1e-3,
        "max_rot_err_deg": round(max_rot_err, 6),
        "max_trans_err_vox": round(max_trans_err, 6),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:10],
    }


def estimate_virtual_belt_speed(foot_l_xz: np.ndarray, foot_r_xz: np.ndarray, foot_l_y: np.ndarray, foot_r_y: np.ndarray, fps: float = FPS) -> dict:
    """Walk/Dash 等の移動クリップで、接地中フレーム（y <= 0.6 vox）の足後退速度から推奨仮想ベルト速度と累積足滑りを算出する。"""
    n = len(foot_l_y) - 1
    dt = 1.0 / fps
    contact_thr = 0.6 / VPM
    vz_samples = []
    for f in range(n):
        if foot_l_y[f] <= contact_thr and foot_l_y[f + 1] <= contact_thr:
            vz_samples.append(-(foot_l_xz[f + 1, 1] - foot_l_xz[f, 1]) / dt)
        if foot_r_y[f] <= contact_thr and foot_r_y[f + 1] <= contact_thr:
            vz_samples.append(-(foot_r_xz[f + 1, 1] - foot_r_xz[f, 1]) / dt)
    if not vz_samples:
        return {"recommended_speed_m_s": 0.0, "max_cumulative_slip_vox": 0.0, "contact_steps": 0}
    rec_v = float(np.median(vz_samples))
    # 各接地区間での累積滑り
    max_cum = 0.0
    for fxz, fy in ((foot_l_xz, foot_l_y), (foot_r_xz, foot_r_y)):
        cum = 0.0
        for f in range(n):
            if fy[f] <= contact_thr and fy[f + 1] <= contact_thr:
                dz_world = (fxz[f + 1, 1] - fxz[f, 1]) + rec_v * dt
                dx_world = fxz[f + 1, 0] - fxz[f, 0]
                cum += math.hypot(dx_world, dz_world) * VPM
                max_cum = max(max_cum, cum)
            else:
                cum = 0.0
    return {
        "recommended_speed_m_s": round(rec_v, 4),
        "max_cumulative_slip_vox": round(max_cum, 4),
        "contact_steps": len(vz_samples),
    }


def audit_swordsman_glb(
    glb_path: Path,
    repo_root: Path,
    node_tools_dir: Path,
    out_audit_json: Optional[Path] = None,
    out_telemetry_json: Optional[Path] = None,
) -> Tuple[dict, dict]:
    scripts_dir = str((repo_root / "scripts").resolve())
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    import audit_animation as base_audit
    import build_voxel_base3h_ref as ref_mod
    import gltf_rig_eval as rig_eval

    rig = rig_eval.load_rig(glb_path)
    gltf = GLTF2().load(str(glb_path))

    # 1. Khronos Validator
    khronos = run_khronos_validator(glb_path, node_tools_dir)

    # 2. リポジトリ既存 audit_animation.py
    airborne = ("Jump", "Dash", "Sword_Dash")
    repo_audit = base_audit.audit_glb(
        glb_path,
        vox_per_meter=VPM,
        airborne_clips=airborne,
        grip_depth=3,
    )

    # 3. 構造・剛体・NaN/Infチェック
    has_nan_pos = bool(not np.all(np.isfinite(rig.positions)))
    non_rigid = int(np.sum(np.abs(rig.weights0[:, 0] - 1.0) > 1e-5))
    base_names = [b["name"] for b in ref_mod.BONES]
    actual_joint_names = [rig.names[n] for n in rig.joints]
    base16_preserved = (actual_joint_names[:16] == base_names)

    # 4. 基本4モーション不変性
    base_anim_cfg = ref_mod.build_animation_config()
    base4_inv = check_base4_invariance(rig, base_anim_cfg, ref_mod)

    # 5. 武器・軌道・CoM・接地詳細テレメトリ
    name_to_node = {nm: i for i, nm in enumerate(rig.names)}
    n_weapon = name_to_node.get("Weapon_R")
    n_hand_r = name_to_node.get("Hand_R")
    n_grip = name_to_node.get("Grip")
    n_base = name_to_node.get("Blade_Base")
    n_tip = name_to_node.get("Blade_Tip")

    W_rest = rig_eval.pose_world(rig, None, 0.0)
    expected_grip_local_in_hand = None
    if n_weapon is not None and n_hand_r is not None:
        expected_grip_local_in_hand = np.linalg.inv(W_rest[n_hand_r]) @ W_rest[n_weapon]

    dj = rig.dominant_joint()
    vert_groups = {int(j): np.flatnonzero(dj == j) for j in np.unique(dj)}
    name_to_j = {rig.names[n]: j for j, n in enumerate(rig.joints)}
    j_fl, j_fr = name_to_j["Foot_L"], name_to_j["Foot_R"]
    j_wpn = name_to_j.get("Weapon_R")

    telemetry: Dict[str, dict] = {}
    clip_metrics: Dict[str, dict] = {}

    for clip in rig.clips:
        cname = clip.name
        n_frames = int(round(clip.duration * FPS))
        times = np.array([f / FPS for f in range(n_frames + 1)], dtype=np.float64)
        # サブフレーム（0.25f刻み）で剣先軌跡と速度・干渉を精密チェック
        sub_times = np.linspace(0.0, clip.duration, n_frames * 4 + 1)

        tip_traj = []
        grip_traj = []
        base_traj = []
        edge_dirs = []
        com_traj = []
        foot_l_y = []
        foot_r_y = []
        foot_l_xz = []
        foot_r_xz = []
        grip_pos_errs_vox = []
        grip_rot_errs_deg = []
        min_weapon_y_vox = float("inf")
        max_rot_vel = 0.0

        for f, t in enumerate(times):
            W = rig_eval.pose_world(rig, clip, float(t))
            SK = rig_eval.skin_matrices(rig, W)

            # 推定 CoM
            com = np.zeros(3, dtype=np.float64)
            w_sum = 0.0
            for bname, mass in ESTIMATED_BONE_MASS.items():
                ni = name_to_node.get(bname)
                if ni is not None:
                    com += W[ni, :3, 3] * mass
                    w_sum += mass
            com /= max(w_sum, 1e-8)
            com_traj.append(com.tolist())

            # 足位置
            v_fl = rig_eval.transform_points(SK[j_fl], rig.positions[vert_groups[j_fl]])
            v_fr = rig_eval.transform_points(SK[j_fr], rig.positions[vert_groups[j_fr]])
            foot_l_y.append(float(v_fl[:, 1].min()))
            foot_r_y.append(float(v_fr[:, 1].min()))
            foot_l_xz.append([float(v_fl[:, 0].mean()), float(v_fl[:, 2].mean())])
            foot_r_xz.append([float(v_fr[:, 0].mean()), float(v_fr[:, 2].mean())])

            if n_weapon is not None and n_hand_r is not None:
                # グリップ誤差: Hand_R の子としての Weapon_R 期待位置と実測位置の差
                exp_w = W[n_hand_r] @ expected_grip_local_in_hand
                pos_err = float(np.linalg.norm(W[n_weapon, :3, 3] - exp_w[:3, 3])) * VPM
                q_obs = rig_eval.world_rotation_q(W, n_weapon)
                q_exp = rig_eval.mat3_to_q(exp_w[:3, :3])
                rot_err = rig_eval.q_angle_deg(q_obs, q_exp)
                grip_pos_errs_vox.append(pos_err)
                grip_rot_errs_deg.append(rot_err)

                g_pos = W[n_grip, :3, 3] if n_grip is not None else W[n_weapon, :3, 3]
                b_pos = W[n_base, :3, 3] if n_base is not None else W[n_weapon, :3, 3]
                t_pos = W[n_tip, :3, 3] if n_tip is not None else W[n_weapon, :3, 3]
                grip_traj.append(g_pos.tolist())
                base_traj.append(b_pos.tolist())
                tip_traj.append(t_pos.tolist())
                # 刃の向き（glTFローカル [0,-1,0] をワールド変換）
                ed = W[n_weapon, :3, :3] @ np.array([0.0, -1.0, 0.0])
                ed /= max(float(np.linalg.norm(ed)), 1e-8)
                edge_dirs.append(ed.tolist())

                if j_wpn is not None and j_wpn in vert_groups:
                    vw = rig_eval.transform_points(SK[j_wpn], rig.positions[vert_groups[j_wpn]])
                    min_weapon_y_vox = min(min_weapon_y_vox, float(vw[:, 1].min()) * VPM)

        # サブフレーム剣先軌跡・速度・床貫通チェック
        sub_tip = []
        for t in sub_times:
            W = rig_eval.pose_world(rig, clip, float(t))
            if n_tip is not None:
                sub_tip.append(W[n_tip, :3, 3])
            if j_wpn is not None and j_wpn in vert_groups:
                SK = rig_eval.skin_matrices(rig, W)
                vw = rig_eval.transform_points(SK[j_wpn], rig.positions[vert_groups[j_wpn]])
                min_weapon_y_vox = min(min_weapon_y_vox, float(vw[:, 1].min()) * VPM)

        tip_arr = np.asarray(tip_traj, dtype=np.float64)
        sub_tip_arr = np.asarray(sub_tip, dtype=np.float64)
        tip_speeds_m_s = []
        if len(tip_arr) > 1:
            disp = np.linalg.norm(np.diff(tip_arr, axis=0), axis=1)
            tip_speeds_m_s = (disp * FPS).tolist()
        sub_speeds = []
        if len(sub_tip_arr) > 1:
            dt_sub = float(sub_times[1] - sub_times[0])
            sub_speeds = (np.linalg.norm(np.diff(sub_tip_arr, axis=0), axis=1) / max(dt_sub, 1e-9)).tolist()

        peak_tip_speed = max(tip_speeds_m_s) if tip_speeds_m_s else 0.0
        mean_tip_speed = float(np.mean(tip_speeds_m_s)) if tip_speeds_m_s else 0.0
        speed_contrast = peak_tip_speed / max(mean_tip_speed, 1e-6) if peak_tip_speed > 0 else 0.0
        peak_tip_frame = int(np.argmax(tip_speeds_m_s)) + 1 if tip_speeds_m_s else 0

        com_arr = np.asarray(com_traj, dtype=np.float64)
        com_range_vox = ((com_arr.max(axis=0) - com_arr.min(axis=0)) * VPM).tolist() if len(com_arr) else [0, 0, 0]

        fl_xz = np.asarray(foot_l_xz, dtype=np.float64)
        fr_xz = np.asarray(foot_r_xz, dtype=np.float64)
        fl_y = np.asarray(foot_l_y, dtype=np.float64)
        fr_y = np.asarray(foot_r_y, dtype=np.float64)

        belt = None
        if cname in ("Walk", "Dash", "Sword_Walk", "Sword_Dash"):
            belt = estimate_virtual_belt_speed(fl_xz, fr_xz, fl_y, fr_y, FPS)

        repo_cs = repo_audit["per_clip_stats"].get(cname, {})
        clip_metrics[cname] = {
            "frames": n_frames,
            "duration_s": round(clip.duration, 4),
            "loop": clip.loop,
            "max_grip_pos_err_vox": round(max(grip_pos_errs_vox, default=0.0), 5),
            "max_grip_rot_err_deg": round(max(grip_rot_errs_deg, default=0.0), 4),
            "min_weapon_y_vox_subframe": round(min_weapon_y_vox, 3) if math.isfinite(min_weapon_y_vox) else None,
            "weapon_body_overlap_cells": repo_cs.get("max_weapon_body_overlap_cells_dense", 0),
            "self_collision_pairs": repo_cs.get("self_collision_pairs", {}),
            "lowest_foot_y_vox": repo_cs.get("lowest_foot_y_vox_dense", None),
            "peak_blade_tip_speed_m_s": round(peak_tip_speed, 3),
            "peak_blade_tip_speed_frame": peak_tip_frame,
            "mean_blade_tip_speed_m_s": round(mean_tip_speed, 3),
            "blade_speed_contrast_ratio": round(speed_contrast, 3),
            "peak_blade_tip_speed_subframe_m_s": round(max(sub_speeds, default=0.0), 3),
            "estimated_com_range_vox": [round(v, 3) for v in com_range_vox],
            "com_note": "Estimated via weighted bone-pivot mass approximation (not exact voxel integral).",
            "max_world_rot_deg_per_frame": repo_cs.get("max_world_rot_deg_per_frame", 0.0),
            "fastest_bone": repo_cs.get("fastest_bone", ""),
            "loop_seam": repo_cs.get("loop_seam", None),
            "virtual_belt": belt,
        }

        telemetry[cname] = {
            "frames": n_frames,
            "fps": FPS,
            "loop": clip.loop,
            "blade_tip_xyz": [[round(v, 5) for v in p] for p in tip_traj],
            "grip_xyz": [[round(v, 5) for v in p] for p in grip_traj],
            "blade_base_xyz": [[round(v, 5) for v in p] for p in base_traj],
            "edge_dir_xyz": [[round(v, 4) for v in p] for p in edge_dirs],
            "blade_tip_speed_m_s": [round(v, 4) for v in tip_speeds_m_s],
            "com_estimated_xyz": [[round(v, 5) for v in p] for p in com_traj],
            "foot_l_y_vox": [round(v * VPM, 3) for v in foot_l_y],
            "foot_r_y_vox": [round(v * VPM, 3) for v in foot_r_y],
        }

    # 技術ゲート合否集約
    max_grip_err = max((m["max_grip_pos_err_vox"] for m in clip_metrics.values()), default=0.0)
    min_wpn_y = min((m["min_weapon_y_vox_subframe"] for m in clip_metrics.values() if m["min_weapon_y_vox_subframe"] is not None), default=0.0)
    max_wpn_overlap = max((m["weapon_body_overlap_cells"] for m in clip_metrics.values()), default=0)

    gates = {
        "khronos_pass": bool(khronos.get("pass", False)),
        "repo_audit_pass": (repo_audit["summary"]["errors"] == 0 and repo_audit["summary"]["warnings"] == 0),
        "structural_pass": (not has_nan_pos and non_rigid == 0 and base16_preserved),
        "base4_invariance_pass": base4_inv["pass"],
        "grip_pos_pass": max_grip_err <= 0.01,
        "weapon_ground_pass": min_wpn_y >= -0.05,
        "weapon_body_overlap_pass": max_wpn_overlap == 0,
    }
    gates["all_technical_gates_pass"] = all(gates.values())

    report = {
        "glb": str(glb_path),
        "sha256": rig.sha256,
        "file_size_bytes": rig.file_size,
        "gates": gates,
        "khronos_validator": khronos,
        "structural": {
            "has_nan_positions": has_nan_pos,
            "non_rigid_vertices": non_rigid,
            "base16_preserved": base16_preserved,
            "total_joints": len(rig.joints),
            "joint_names": actual_joint_names,
            "grip_pairs_allowed": repo_audit["bone_roles"]["grip_pairs_allowed"],
            "weapon_core_bones": repo_audit["bone_roles"]["weapon_core"],
        },
        "base4_invariance": base4_inv,
        "repo_audit_summary": repo_audit["summary"],
        "repo_audit_findings": repo_audit["findings"],
        "per_clip_metrics": clip_metrics,
    }

    if out_audit_json:
        out_audit_json.parent.mkdir(parents=True, exist_ok=True)
        out_audit_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out_telemetry_json:
        out_telemetry_json.parent.mkdir(parents=True, exist_ok=True)
        out_telemetry_json.write_text(json.dumps(telemetry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report, telemetry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--node-tools-dir", type=Path, required=True)
    parser.add_argument("--out-audit", type=Path, required=True)
    parser.add_argument("--out-telemetry", type=Path, required=True)
    args = parser.parse_args()
    rep, _ = audit_swordsman_glb(args.glb, args.repo_root, args.node_tools_dir, args.out_audit, args.out_telemetry)
    print(json.dumps({"gates": rep["gates"], "repo_audit": rep["repo_audit_summary"], "khronos": {k: rep["khronos_validator"].get(k) for k in ("numErrors", "numWarnings", "pass")}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
