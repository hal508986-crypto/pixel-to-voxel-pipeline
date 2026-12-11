#!/usr/bin/env python3
"""v2 Dash研究用 総合数値監査・物理テレメトリ・回帰検証スクリプト。

v1 exp_audit.py に以下を追加:
1. Idle / Walk / Jump の Baseline 1 (Round 4 Best) との完全一致回帰検証
2. Head ワールド回転（Pitch/Yaw/Roll）と Head 上下移動量 (vox) の計測
3. 実移動速度整合性解析 (In-place / 0.8x / 1.0x推奨 / 1.2x / 共通比較速度)
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from pygltflib import GLTF2

V2_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = V2_ROOT.parent
EXP_V1_SCRIPTS = WORKSPACE_ROOT / "exp" / "scripts"
REPO_ROOT = WORKSPACE_ROOT / "repo" / "pixel-to-voxel-pipeline"
sys.path.insert(0, str(EXP_V1_SCRIPTS))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import exp_audit as v1_audit  # noqa: E402
from gltf_rig_eval import load_rig, pose_world, skin_matrices, transform_points, world_rotation_q  # noqa: E402

VPM = 70.0
FPS = 24.0


def _read_accessor_raw(gltf: GLTF2, blob: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[acc.bufferView]
    offset = bv.byteOffset + (acc.byteOffset or 0)
    dt = {5126: np.float32, 5123: np.uint16, 5125: np.uint32, 5121: np.uint8}[acc.componentType]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc.type]
    arr = np.frombuffer(blob, dtype=dt, count=acc.count * ncomp, offset=offset)
    return arr if ncomp == 1 else arr.reshape(acc.count, ncomp)


def check_non_dash_regression(cand_glb: Path, baseline1_glb: Path) -> dict:
    """Idle, Walk, Jump の全アニメーションチャンネルが Baseline 1 と完全一致するか検証する。"""
    ga = GLTF2().load(str(baseline1_glb))
    gb = GLTF2().load(str(cand_glb))
    ba = ga.binary_blob()
    bb = gb.binary_blob()

    anims_a = {a.name: a for a in ga.animations}
    anims_b = {a.name: a for a in gb.animations}
    errors: List[str] = []
    checked: Dict[str, dict] = {}

    for cname in ("Idle", "Walk", "Jump"):
        if cname not in anims_a or cname not in anims_b:
            errors.append(f"Missing clip {cname}")
            continue
        aa, ab = anims_a[cname], anims_b[cname]
        if len(aa.channels) != len(ab.channels):
            errors.append(f"{cname}: channel count {len(ab.channels)} != {len(aa.channels)}")
            continue
        map_a = {(ga.nodes[c.target.node].name, c.target.path): aa.samplers[c.sampler] for c in aa.channels}
        map_b = {(gb.nodes[c.target.node].name, c.target.path): ab.samplers[c.sampler] for c in ab.channels}
        if set(map_a.keys()) != set(map_b.keys()):
            errors.append(f"{cname}: channel target set mismatch")
            continue

        max_time_diff = 0.0
        max_val_diff = 0.0
        for key in map_a:
            sa, sb = map_a[key], map_b[key]
            ta = _read_accessor_raw(ga, ba, sa.input)
            tb = _read_accessor_raw(gb, bb, sb.input)
            va = _read_accessor_raw(ga, ba, sa.output)
            vb = _read_accessor_raw(gb, bb, sb.output)
            if ta.shape != tb.shape or va.shape != vb.shape:
                errors.append(f"{cname} {key}: shape mismatch {tb.shape}/{vb.shape} != {ta.shape}/{va.shape}")
                continue
            max_time_diff = max(max_time_diff, float(np.max(np.abs(ta - tb))))
            # For quaternion output, q and -q represent identical rotation
            if key[1] == "rotation":
                dots = np.sum(va * vb, axis=-1, keepdims=True)
                vb_aligned = np.where(dots < 0, -vb, vb)
                diff = float(np.max(np.abs(va - vb_aligned)))
            else:
                diff = float(np.max(np.abs(va - vb)))
            max_val_diff = max(max_val_diff, diff)

        if max_time_diff > 1e-5 or max_val_diff > 1e-5:
            errors.append(f"{cname}: max_time_diff={max_time_diff:.6f}, max_val_diff={max_val_diff:.6f}")
        checked[cname] = {
            "channels": len(map_a),
            "max_time_diff": round(max_time_diff, 8),
            "max_val_diff": round(max_val_diff, 8),
            "identical": max_time_diff <= 1e-5 and max_val_diff <= 1e-5,
        }

    return {
        "pass": len(errors) == 0,
        "errors": errors,
        "clips": checked,
    }


def compute_head_and_spine_metrics(glb_path: Path) -> dict:
    """Head / Spine / Pelvis のワールド回転（Pitch/Yaw/Roll）および Head 上下移動量を計測する。"""
    rig = load_rig(glb_path)
    jname = {j: rig.names[n] for j, n in enumerate(rig.joints)}
    name_to_j = {v: k for k, v in jname.items()}
    out = {}

    for clip in rig.clips:
        n_frames = int(round(clip.duration * FPS))
        times = [f / FPS for f in range(n_frames + 1)]
        head_y_vox = []
        head_pitch, head_yaw, head_roll = [], [], []
        spine_pitch, pelvis_pitch = [], []

        for t in times:
            W = pose_world(rig, clip, float(t))
            hn = rig.joints[name_to_j["Head"]]
            sn = rig.joints[name_to_j["Spine"]]
            pn = rig.joints[name_to_j["Pelvis"]]

            head_y_vox.append(float(W[hn, 1, 3]) * VPM)
            for node_idx, p_list, y_list, r_list in (
                (hn, head_pitch, head_yaw, head_roll),
                (sn, spine_pitch, None, None),
                (pn, pelvis_pitch, None, None),
            ):
                R = W[node_idx, :3, :3]
                # Local +Y is up, +Z is forward, +X is left
                up_v = R[:, 1]
                fwd_v = R[:, 2]
                right_v = R[:, 0]
                pitch = math.degrees(math.atan2(up_v[2], up_v[1]))
                p_list.append(round(pitch, 3))
                if y_list is not None:
                    yaw = math.degrees(math.atan2(fwd_v[0], fwd_v[2]))
                    roll = math.degrees(math.atan2(right_v[1], right_v[0]))
                    y_list.append(round(yaw, 3))
                    r_list.append(round(roll, 3))

        out[clip.name] = {
            "head_y_vox": [round(v, 3) for v in head_y_vox],
            "head_y_range_vox": round(max(head_y_vox) - min(head_y_vox), 3),
            "head_pitch_deg": head_pitch,
            "head_pitch_mean_deg": round(float(np.mean(head_pitch)), 2),
            "head_pitch_range_deg": round(max(head_pitch) - min(head_pitch), 2),
            "head_yaw_deg": head_yaw,
            "head_yaw_range_deg": round(max(head_yaw) - min(head_yaw), 2),
            "head_roll_deg": head_roll,
            "head_roll_range_deg": round(max(head_roll) - min(head_roll), 2),
            "spine_pitch_deg": spine_pitch,
            "spine_pitch_mean_deg": round(float(np.mean(spine_pitch)), 2),
            "pelvis_pitch_deg": pelvis_pitch,
            "pelvis_pitch_mean_deg": round(float(np.mean(pelvis_pitch)), 2),
        }
    return out


def compute_world_speed_matrix(telemetry: dict, common_speed_m_s: float = 1.54) -> dict:
    """Dash の実移動速度別 (In-place, 0.8x, 1.0x推奨, 1.2x, 共通比較速度) の足滑り整合性を算出する。"""
    cd = telemetry["clips"]["Dash"]
    n_frames = cd["frames"]
    dur = cd["duration_s"]
    bs = cd["belt_and_slip"]
    rec_speed = float(bs.get("estimated_belt_speed_m_s", 0.0))
    fl_s = np.array(cd["foot_l_sole_pos_m"])
    fr_s = np.array(cd["foot_r_sole_pos_m"])
    fl_st = cd["foot_l_stance"]
    fr_st = cd["foot_r_stance"]

    def eval_at_speed(v_world_m_s: float) -> dict:
        v_z_per_frame = -v_world_m_s / FPS  # Expected sole dZ per frame in root-space
        step_slips = []
        max_cum = 0.0
        for arr_s, st in ((fl_s, fl_st), (fr_s, fr_st)):
            f = 0
            while f <= n_frames:
                if st[f]:
                    g = f
                    while g + 1 <= n_frames and st[g + 1]:
                        g += 1
                    if g > f:
                        for k in range(f, g):
                            dz = arr_s[k + 1, 2] - arr_s[k, 2]
                            dx = arr_s[k + 1, 0] - arr_s[k, 0]
                            step_slips.append(math.hypot((dz - v_z_per_frame) * VPM, dx * VPM))
                        k_idx = np.arange(0, g - f + 1)
                        exp_z = arr_s[f, 2] + k_idx * v_z_per_frame
                        exp_x = arr_s[f, 0]
                        err = np.hypot(arr_s[f:g + 1, 2] - exp_z, arr_s[f:g + 1, 0] - exp_x) * VPM
                        max_cum = max(max_cum, float(err.max()))
                    f = g + 1
                else:
                    f += 1
        return {
            "world_speed_m_s": round(v_world_m_s, 4),
            "stride_at_speed_m": round(v_world_m_s * dur, 4),
            "mean_step_slip_vox": round(float(np.mean(step_slips)), 4) if step_slips else 0.0,
            "max_step_slip_vox": round(float(np.max(step_slips)), 4) if step_slips else 0.0,
            "max_cumulative_slip_vox": round(max_cum, 4),
        }

    return {
        "duration_s": dur,
        "frames": n_frames,
        "recommended_speed_m_s": round(rec_speed, 4),
        "common_speed_m_s": round(common_speed_m_s, 4),
        "modes": {
            "in_place_0x": eval_at_speed(0.0),
            "slow_0.8x": eval_at_speed(rec_speed * 0.8),
            "recommended_1.0x": eval_at_speed(rec_speed),
            "fast_1.2x": eval_at_speed(rec_speed * 1.2),
            "common_speed": eval_at_speed(common_speed_m_s),
        },
    }


def run_v2_audit(glb_path: Path, base0_glb: Path, base1_glb: Path, out_dir: Path, common_speed: float = 1.54) -> dict:
    summary = v1_audit.run_full_audit(glb_path, base0_glb, out_dir)
    telemetry = json.loads((out_dir / "telemetry.json").read_text(encoding="utf-8"))

    regression = check_non_dash_regression(glb_path, base1_glb)
    head_spine = compute_head_and_spine_metrics(glb_path)
    world_matrix = compute_world_speed_matrix(telemetry, common_speed_m_s=common_speed)

    summary["non_dash_regression"] = regression
    summary["head_and_spine_dash"] = head_spine["Dash"]
    summary["head_and_spine_all"] = head_spine
    summary["world_speed_analysis"] = world_matrix

    (out_dir / "audit_full.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--base0-glb", type=Path, default=V2_ROOT / "baseline0" / "voxel_base3h_ref.glb")
    parser.add_argument("--base1-glb", type=Path, default=V2_ROOT / "baseline1" / "voxel_base3h_ref.glb")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--common-speed", type=float, default=1.54)
    args = parser.parse_args()

    summary = run_v2_audit(args.glb, args.base0_glb, args.base1_glb, args.out_dir, common_speed=args.common_speed)
    print(json.dumps({
        "khronos": summary["khronos"],
        "structural_invariance": summary["structural_invariance"]["pass"],
        "non_dash_regression": summary["non_dash_regression"]["pass"],
        "audit_animation": {k: summary["audit_animation"][k] for k in ("errors", "warnings", "infos", "pass")},
        "dash_physics": summary["physics_summary"]["Dash"],
        "head_and_spine_dash": {
            k: summary["head_and_spine_dash"][k]
            for k in ("head_y_range_vox", "head_pitch_mean_deg", "head_pitch_range_deg", "head_yaw_range_deg", "spine_pitch_mean_deg", "pelvis_pitch_mean_deg")
        },
        "world_speed_modes": summary["world_speed_analysis"]["modes"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
