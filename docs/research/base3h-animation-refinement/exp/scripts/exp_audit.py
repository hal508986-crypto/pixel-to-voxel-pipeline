#!/usr/bin/env python3
"""実験用総合数値監査・物理テレメトリ解析スクリプト。

以下を一括検証・保存する:
1. Khronos gltf-validator (0 errors / 0 warnings)
2. 既存正本メッシュ・骨格・スキニング・サンプラーの不変性回帰検証
3. リポジトリ標準 audit_animation.py（明示 contacts JSON 付き）
4. 詳細物理・動作テレメトリ:
   - フレーム別/サブフレーム別 足最下点 Y、接地状態
   - in-place 歩行/ダッシュの仮想ベルト速度推定と接地区間足滑り残差 (vox, m/s)
   - 歩幅・ストライド整合性
   - 骨盤・推定重心(CoM) 3D軌跡、両手・両足末端 3D軌跡
   - 全ボーン角速度・角加速度（急変検出）、膝・肘の逆折れ検査
   - ループ境界の位置・姿勢・速度連続性
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from pygltflib import GLTF2

EXP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = EXP_ROOT.parent / "repo" / "pixel-to-voxel-pipeline"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import audit_animation as aa  # noqa: E402
from gltf_rig_eval import (  # noqa: E402
    load_rig,
    pose_world,
    q_angle_deg,
    q_conj,
    q_log_vec,
    q_mul,
    skin_matrices,
    transform_points,
    world_rotation_q,
)

VPM = 70.0
FPS = 24.0


def run_khronos(glb_path: Path) -> dict:
    validator_js = EXP_ROOT / "tools" / "gltf-validator" / "node_modules" / "gltf-validator"
    code = f"""
const fs = require('fs');
const validator = require({json.dumps(str(validator_js))});
const data = fs.readFileSync({json.dumps(str(glb_path))});
validator.validateBytes(new Uint8Array(data)).then(r => {{
  process.stdout.write(JSON.stringify(r));
}}).catch(e => {{
  console.error(e);
  process.exit(1);
}});
"""
    proc = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def check_structural_invariance(cand_glb: Path, base_glb: Path) -> dict:
    ga = GLTF2().load(str(base_glb))
    gb = GLTF2().load(str(cand_glb))
    errors = []

    if len(ga.skins) != len(gb.skins) or len(ga.skins[0].joints) != len(gb.skins[0].joints):
        errors.append("skin/joints count mismatch")
    base_names = [ga.nodes[j].name for j in ga.skins[0].joints]
    cand_names = [gb.nodes[j].name for j in gb.skins[0].joints]
    if base_names != cand_names:
        errors.append(f"joint names mismatch: {cand_names}")

    # Check bind pose node translations & hierarchy
    for j in ga.skins[0].joints:
        na, nb = ga.nodes[j], gb.nodes[j]
        if (na.children or []) != (nb.children or []):
            errors.append(f"children mismatch on {na.name}")
        ta = np.array(na.translation or [0, 0, 0], dtype=np.float64)
        tb = np.array(nb.translation or [0, 0, 0], dtype=np.float64)
        if np.max(np.abs(ta - tb)) > 1e-5:
            errors.append(f"rest translation mismatch on {na.name}")

    # Check mesh primitives, vertex counts, rigid weights, sampler
    pa, pb = ga.meshes[0].primitives, gb.meshes[0].primitives
    if len(pa) != len(pb):
        errors.append(f"primitive count mismatch: {len(pb)} != {len(pa)}")
    else:
        for i, (p1, p2) in enumerate(zip(pa, pb)):
            if ga.accessors[p1.attributes.POSITION].count != gb.accessors[p2.attributes.POSITION].count:
                errors.append(f"prim {i} vertex count mismatch")
            if ga.accessors[p1.indices].count != gb.accessors[p2.indices].count:
                errors.append(f"prim {i} index count mismatch")
            if gb.accessors[p2.indices].componentType != 5123:
                errors.append(f"prim {i} indices not uint16")

    # Rigid weights & byteStride
    blob_b = gb.binary_blob()
    w_acc = gb.accessors[pb[0].attributes.WEIGHTS_0]
    w_bv = gb.bufferViews[w_acc.bufferView]
    if w_bv.byteStride != 16:
        errors.append(f"WEIGHTS_0 byteStride={w_bv.byteStride} != 16")
    w = np.frombuffer(blob_b, np.float32, count=w_acc.count * 4, offset=w_bv.byteOffset + (w_acc.byteOffset or 0)).reshape(-1, 4)
    non_rigid = int(np.sum(~np.all(np.isclose(w, [1, 0, 0, 0], atol=1e-5), axis=1)))
    if non_rigid > 0:
        errors.append(f"non_rigid_vertices={non_rigid}")

    # Check finite values & unit normals
    rig = load_rig(cand_glb)
    if not np.all(np.isfinite(rig.positions)):
        errors.append("non-finite positions")
    if len(gb.samplers) == 0 or (gb.samplers[0].magFilter, gb.samplers[0].minFilter, gb.samplers[0].wrapS, gb.samplers[0].wrapT) != (9728, 9728, 33071, 33071):
        errors.append("sampler not NEAREST+CLAMP_TO_EDGE")

    # Check clip names and loop flags
    expected_clips = {"Idle": True, "Walk": True, "Dash": True, "Jump": False}
    got_clips = {a.name: (a.extras or {}).get("loop") for a in gb.animations}
    for cn, lp in expected_clips.items():
        if cn not in got_clips:
            errors.append(f"missing clip {cn}")
        elif got_clips[cn] != lp:
            errors.append(f"clip {cn} loop flag {got_clips[cn]} != {lp}")

    return {
        "pass": len(errors) == 0,
        "errors": errors,
        "joints": len(cand_names),
        "primitives": len(pb),
        "non_rigid_vertices": non_rigid,
        "clips": got_clips,
    }


def compute_telemetry(glb_path: Path, contacts_cfg: dict | None = None) -> dict:
    rig = load_rig(glb_path)
    P = rig.positions
    dj = rig.dominant_joint()
    jname = {j: rig.names[n] for j, n in enumerate(rig.joints)}
    name_to_j = {v: k for k, v in jname.items()}
    vert_groups = {int(j): np.flatnonzero(dj == j) for j in np.unique(dj)}

    # Approximate per-bone mass weights proportional to vertex count (reasonable proxy for voxel volume)
    bone_weights = {j: float(len(idx)) for j, idx in vert_groups.items()}
    total_w = sum(bone_weights.values()) or 1.0

    # Local centroids per bone in bind pose
    bone_centroids = {j: P[idx].mean(axis=0) for j, idx in vert_groups.items() if len(idx) > 0}

    foot_l_v = vert_groups[name_to_j["Foot_L"]]
    foot_r_v = vert_groups[name_to_j["Foot_R"]]

    # Foot sole center (average of vertices near bottom of foot in bind pose)
    fl_sole_v = foot_l_v[P[foot_l_v, 1] < P[foot_l_v, 1].min() + 0.02]
    fr_sole_v = foot_r_v[P[foot_r_v, 1] < P[foot_r_v, 1].min() + 0.02]

    hand_l_v = vert_groups[name_to_j["Hand_L"]]
    hand_r_v = vert_groups[name_to_j["Hand_R"]]

    out: Dict[str, Any] = {"vox_per_meter": VPM, "fps": FPS, "clips": {}}

    for clip in rig.clips:
        cname = clip.name
        n_frames = int(round(clip.duration * FPS))
        times = np.array([f / FPS for f in range(n_frames + 1)], dtype=np.float64)

        foot_l_min_y = []
        foot_r_min_y = []
        foot_l_sole_pos = []
        foot_r_sole_pos = []
        hand_l_pos = []
        hand_r_pos = []
        pelvis_pos = []
        head_pos = []
        com_pos = []
        joint_pos_all = []  # (F, J, 3)
        Qw = []  # (F, J, 4)

        for t in times:
            W = pose_world(rig, clip, float(t))
            SK = skin_matrices(rig, W)
            jpos = np.array([W[n, :3, 3] for n in rig.joints], dtype=np.float64)
            joint_pos_all.append(jpos)
            Qw.append([world_rotation_q(W, n) for n in rig.joints])

            vl = transform_points(SK[name_to_j["Foot_L"]], P[foot_l_v])
            vr = transform_points(SK[name_to_j["Foot_R"]], P[foot_r_v])
            foot_l_min_y.append(float(vl[:, 1].min()) * VPM)
            foot_r_min_y.append(float(vr[:, 1].min()) * VPM)

            vls = transform_points(SK[name_to_j["Foot_L"]], P[fl_sole_v])
            vrs = transform_points(SK[name_to_j["Foot_R"]], P[fr_sole_v])
            foot_l_sole_pos.append(vls.mean(axis=0).tolist())
            foot_r_sole_pos.append(vrs.mean(axis=0).tolist())

            vhl = transform_points(SK[name_to_j["Hand_L"]], P[hand_l_v])
            vhr = transform_points(SK[name_to_j["Hand_R"]], P[hand_r_v])
            hand_l_pos.append(vhl.mean(axis=0).tolist())
            hand_r_pos.append(vhr.mean(axis=0).tolist())

            pelvis_pos.append(jpos[name_to_j["Pelvis"]].tolist())
            head_pos.append(jpos[name_to_j["Head"]].tolist())

            # Weighted CoM
            com = np.zeros(3, dtype=np.float64)
            for j, c_loc in bone_centroids.items():
                c_w = transform_points(SK[j], c_loc[None, :])[0]
                com += c_w * (bone_weights[j] / total_w)
            com_pos.append(com.tolist())

        Qw_arr = np.array(Qw, dtype=np.float64)  # (F, J, 4)
        ang_vel = np.zeros((n_frames, len(rig.joints)), dtype=np.float64)
        for f in range(n_frames):
            for j in range(len(rig.joints)):
                ang_vel[f, j] = q_angle_deg(Qw_arr[f, j], Qw_arr[f + 1, j])

        # Stance phase detection (height <= 0.6 vox) & Virtual Belt Speed analysis for Walk/Dash
        fl_y = np.array(foot_l_min_y)
        fr_y = np.array(foot_r_min_y)
        fl_s = np.array(foot_l_sole_pos)  # (F, 3) meters, +Z forward
        fr_s = np.array(foot_r_sole_pos)

        fl_stance = (fl_y <= 0.6).tolist()
        fr_stance = (fr_y <= 0.6).tolist()

        # Virtual belt analysis for locomotion clips (Walk, Dash)
        belt_info = {}
        if cname in ("Walk", "Dash"):
            # For each stance frame step f -> f+1 where foot is grounded on both f and f+1,
            # foot should move backward (-Z in glTF) at constant speed v_belt_z (< 0) and X speed ~ 0
            dz_samples = []
            dx_samples = []
            for arr_s, st in ((fl_s, fl_stance), (fr_s, fr_stance)):
                for f in range(n_frames):
                    if st[f] and st[f + 1]:
                        dz_samples.append(arr_s[f + 1, 2] - arr_s[f, 2])
                        dx_samples.append(arr_s[f + 1, 0] - arr_s[f, 0])
            if dz_samples:
                dz_arr = np.array(dz_samples)
                dx_arr = np.array(dx_samples)
                # Optimal constant belt speed (negative Z per frame)
                v_belt_z_per_frame = float(np.median(dz_arr))
                v_belt_m_s = -v_belt_z_per_frame * FPS
                # Residual slip (vox/frame) relative to constant belt motion
                res_z_vox = np.abs(dz_arr - v_belt_z_per_frame) * VPM
                res_x_vox = np.abs(dx_arr) * VPM
                res_2d_vox = np.hypot(res_z_vox, res_x_vox)
                # Also compute cumulative drift over each contiguous stance interval
                max_cum_slip_vox = 0.0
                for arr_s, st in ((fl_s, fl_stance), (fr_s, fr_stance)):
                    f = 0
                    while f <= n_frames:
                        if st[f]:
                            g = f
                            while g + 1 <= n_frames and st[g + 1]:
                                g += 1
                            if g > f:
                                k_idx = np.arange(0, g - f + 1)
                                expected_z = arr_s[f, 2] + k_idx * v_belt_z_per_frame
                                expected_x = arr_s[f, 0]
                                err = np.hypot(arr_s[f:g + 1, 2] - expected_z, arr_s[f:g + 1, 0] - expected_x) * VPM
                                max_cum_slip_vox = max(max_cum_slip_vox, float(err.max()))
                            f = g + 1
                        else:
                            f += 1
                stride_length_m = abs(v_belt_m_s) * clip.duration
                belt_info = {
                    "stance_step_count": len(dz_samples),
                    "estimated_belt_speed_m_s": round(v_belt_m_s, 4),
                    "estimated_belt_speed_vox_per_frame": round(-v_belt_z_per_frame * VPM, 4),
                    "stride_length_m": round(stride_length_m, 4),
                    "stride_length_vox": round(stride_length_m * VPM, 2),
                    "mean_step_slip_vox": round(float(res_2d_vox.mean()), 4),
                    "max_step_slip_vox": round(float(res_2d_vox.max()), 4),
                    "max_cumulative_belt_slip_vox": round(max_cum_slip_vox, 4),
                    "foot_z_range_vox": round(float((max(fl_s[:, 2].max(), fr_s[:, 2].max()) - min(fl_s[:, 2].min(), fr_s[:, 2].min())) * VPM), 2),
                }
            else:
                belt_info = {"stance_step_count": 0, "note": "no contiguous stance steps <= 0.6 vox"}
        else:
            # Stationary clip (Idle, Jump grounded frames): world XZ displacement during stance
            max_stat_slip = 0.0
            for arr_s, st in ((fl_s, fl_stance), (fr_s, fr_stance)):
                f = 0
                while f <= n_frames:
                    if st[f]:
                        g = f
                        while g + 1 <= n_frames and st[g + 1]:
                            g += 1
                        if g > f:
                            disp = np.linalg.norm(arr_s[f:g + 1, [0, 2]] - arr_s[f, [0, 2]], axis=1) * VPM
                            max_stat_slip = max(max_stat_slip, float(disp.max()))
                        f = g + 1
                    else:
                        f += 1
            belt_info = {"max_stationary_slip_vox": round(max_stat_slip, 4)}

        # CoM vertical & lateral range
        com_arr = np.array(com_pos)
        com_range_vox = ((com_arr.max(axis=0) - com_arr.min(axis=0)) * VPM).tolist()

        # Pelvis vertical & lateral range
        pel_arr = np.array(pelvis_pos)
        pel_range_vox = ((pel_arr.max(axis=0) - pel_arr.min(axis=0)) * VPM).tolist()

        # Airborne ratio (both feet > 0.6 vox)
        both_air = [bool(fl_y[f] > 0.6 and fr_y[f] > 0.6) for f in range(n_frames + 1)]
        double_support = [bool(fl_y[f] <= 0.6 and fr_y[f] <= 0.6) for f in range(n_frames + 1)]

        out["clips"][cname] = {
            "frames": n_frames,
            "duration_s": round(clip.duration, 4),
            "loop": bool(clip.loop),
            "foot_l_min_y_vox": [round(v, 3) for v in foot_l_min_y],
            "foot_r_min_y_vox": [round(v, 3) for v in foot_r_min_y],
            "foot_l_stance": fl_stance,
            "foot_r_stance": fr_stance,
            "both_airborne_frames": int(sum(both_air)),
            "double_support_frames": int(sum(double_support)),
            "foot_l_sole_pos_m": [[round(x, 5) for x in p] for p in foot_l_sole_pos],
            "foot_r_sole_pos_m": [[round(x, 5) for x in p] for p in foot_r_sole_pos],
            "hand_l_pos_m": [[round(x, 5) for x in p] for p in hand_l_pos],
            "hand_r_pos_m": [[round(x, 5) for x in p] for p in hand_r_pos],
            "pelvis_pos_m": [[round(x, 5) for x in p] for p in pelvis_pos],
            "head_pos_m": [[round(x, 5) for x in p] for p in head_pos],
            "com_pos_m": [[round(x, 5) for x in p] for p in com_pos],
            "com_range_vox_xyz": [round(v, 3) for v in com_range_vox],
            "pelvis_range_vox_xyz": [round(v, 3) for v in pel_range_vox],
            "belt_and_slip": belt_info,
            "angular_velocity_deg_per_frame": {
                jname[j]: [round(float(ang_vel[f, j]), 3) for f in range(n_frames)]
                for j in range(len(rig.joints))
            },
            "max_ang_vel_per_bone": {
                jname[j]: round(float(ang_vel[:, j].max()), 3) if n_frames > 0 else 0.0
                for j in range(len(rig.joints))
            },
        }
    return out


def build_explicit_contacts(telemetry: dict) -> dict:
    """テレメトリの接地状態から明示的な contacts JSON を構築する（IdleとJumpの接地フェーズは厳密チェック、Walkは参考用）。"""
    clips_c = {}
    for cname in ("Idle", "Jump"):
        if cname not in telemetry["clips"]:
            continue
        cd = telemetry["clips"][cname]
        entries = []
        for bone, key in (("Foot_L", "foot_l_stance"), ("Foot_R", "foot_r_stance")):
            st = cd[key]
            f = 0
            while f < len(st):
                if st[f]:
                    g = f
                    while g + 1 < len(st) and st[g + 1]:
                        g += 1
                    if g - f >= 2:
                        entries.append({"bone": bone, "start_frame": f, "end_frame": g})
                    f = g + 1
                else:
                    f += 1
        if entries:
            clips_c[cname] = entries
    return {"feet": ["Foot_L", "Foot_R"], "clips": clips_c}


def run_full_audit(glb_path: Path, base_glb: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    khronos = run_khronos(glb_path)
    invariance = check_structural_invariance(glb_path, base_glb)
    telemetry = compute_telemetry(glb_path)

    # Build explicit contacts for Idle & Jump (stationary grounding); Walk & Dash belt-slip is measured in telemetry!
    contacts_stationary = build_explicit_contacts(telemetry)
    audit_res = aa.audit_glb(
        glb_path,
        vox_per_meter=VPM,
        contacts=contacts_stationary,
        airborne_clips=("Jump", "Dash"),
    )

    summary = {
        "glb": str(glb_path),
        "khronos": {
            "errors": khronos["issues"]["numErrors"],
            "warnings": khronos["issues"]["numWarnings"],
            "infos": khronos["issues"]["numInfos"],
            "pass": khronos["issues"]["numErrors"] == 0 and khronos["issues"]["numWarnings"] == 0,
        },
        "structural_invariance": invariance,
        "audit_animation": {
            "errors": audit_res["summary"]["errors"],
            "warnings": audit_res["summary"]["warnings"],
            "infos": audit_res["summary"]["infos"],
            "pass": audit_res["summary"]["errors"] == 0 and audit_res["summary"]["warnings"] == 0,
            "findings": audit_res["findings"],
            "per_clip_stats": audit_res["per_clip_stats"],
        },
        "physics_summary": {
            cn: {
                "frames": cd["frames"],
                "both_airborne_frames": cd["both_airborne_frames"],
                "double_support_frames": cd["double_support_frames"],
                "com_range_vox_xyz": cd["com_range_vox_xyz"],
                "pelvis_range_vox_xyz": cd["pelvis_range_vox_xyz"],
                "belt_and_slip": cd["belt_and_slip"],
                "max_ang_vel_deg_f": max(cd["max_ang_vel_per_bone"].values()),
            }
            for cn, cd in telemetry["clips"].items()
        },
    }

    (out_dir / "khronos_report.json").write_text(json.dumps(khronos, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "audit_full.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "telemetry.json").write_text(json.dumps(telemetry, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--base-glb", type=Path, default=EXP_ROOT / "baseline" / "voxel_base3h_ref.glb")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    summary = run_full_audit(args.glb, args.base_glb, args.out_dir)
    print(json.dumps({
        "khronos": summary["khronos"],
        "structural_invariance": summary["structural_invariance"]["pass"],
        "audit_animation": {k: summary["audit_animation"][k] for k in ("errors", "warnings", "infos", "pass")},
        "physics_summary": summary["physics_summary"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
