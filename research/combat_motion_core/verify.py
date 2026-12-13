"""真のキー間中点を含むサブフレーム回帰検証（両手把持差分・実頂点床クリアランス・ボクセル体積貫通・スイング弧角）。"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .glb_rig import ARM_BONES, BodyVolume, RigGLB


def _weapon_principal_axis(rig: RigGLB, body: BodyVolume) -> np.ndarray | None:
    if "Weapon_R" not in rig.ix:
        return None
    pts = body.occ.get("Weapon_R")
    if pts is None or len(pts) < 3:
        return None
    j = rig.ix["Weapon_R"]
    ibm = rig.ibm[j]
    loc = (ibm[:3, :3] @ pts.T).T + ibm[:3, 3]
    centered = loc - loc.mean(axis=0)
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    ax = vh[0].copy()
    if float(np.dot(loc.mean(axis=0), ax)) < 0.0:
        ax = -ax
    n = float(np.linalg.norm(ax))
    return ax / n if n > 1e-9 else None


def _build_subframe_times(dur: float, subframe_hz: float, *key_arrays: np.ndarray) -> np.ndarray:
    """固定格子 ∪ 関連キー時刻 ∪ 隣接キー間中点の和集合を返す（192Hz キー間誤差の見逃し防止）。"""
    n_grid = max(1, int(round(dur * subframe_hz)))
    parts: list[np.ndarray] = [np.linspace(0.0, dur, n_grid + 1)]
    for arr in key_arrays:
        if arr is not None and len(arr) >= 1:
            clipped = np.clip(np.asarray(arr, dtype=np.float64), 0.0, dur)
            parts.append(clipped)
            if len(clipped) >= 2:
                mids = 0.5 * (clipped[:-1] + clipped[1:])
                parts.append(mids)
    return np.unique(np.round(np.concatenate(parts), 7))


def _rot_angle_deg(Ra: np.ndarray, Rb: np.ndarray) -> float:
    tr = float(np.trace(Ra.T @ Rb))
    return float(math.degrees(math.acos(float(np.clip((tr - 1.0) * 0.5, -1.0, 1.0)))))


def verify_model(
    glb_path: str | Path,
    *,
    clips: Sequence[str] | None = None,
    subframe_hz: float = 96.0,
    penetration_fps: float = 24.0,
    vox_per_meter: float = 70.0,
    include_midpoints: bool = True,
) -> dict[str, Any]:
    """単体 GLB の貫通体積・実メッシュ頂点武器最低 Y・スイング弧角を計測する。"""
    rig = RigGLB(glb_path, vox_per_meter=vox_per_meter)
    body = BodyVolume(rig)
    wpn_verts = rig.joint_vertices("Weapon_R")
    has_wpn = "Weapon_R" in rig.ix and len(wpn_verts) > 0
    bow_bone = next((b for b in ("Bow_L", "Weapon_L", "Bow_R") if b in rig.ix and len(body.occ.get(b, [])) > 0), None)
    wpn_axis = _weapon_principal_axis(rig, body)

    target_clips = list(clips) if clips else list(rig.clips.keys())
    per_clip: dict[str, Any] = {}

    for name in target_clips:
        if name not in rig.clips:
            continue
        dur, _ = rig.clips[name]
        n_pen = max(1, int(round(dur * penetration_fps)))
        arm_sp, arm_hd, wpn_sp, wpn_hd = 0, 0, 0, 0
        bow_sp, bow_hd = 0, 0
        arm_hd_d1, wpn_hd_d1 = 0, 0
        worst_arm_sp_f = 0
        dirs: list[np.ndarray] = []

        for k in range(n_pen + 1):
            t = dur * k / n_pen
            W, skin = rig.pose(name, t)
            a_sp = sum(body.intrude(skin, a, "Spine", 2)[0] for a in ARM_BONES if a in rig.ix)
            if a_sp > arm_sp:
                arm_sp, worst_arm_sp_f = a_sp, k
            arm_hd = max(arm_hd, sum(body.intrude(skin, a, "Head", 2)[0] for a in ARM_BONES if a in rig.ix))
            arm_hd_d1 = max(arm_hd_d1, sum(body.intrude(skin, a, "Head", 1)[0] for a in ARM_BONES if a in rig.ix))
            if has_wpn:
                wpn_sp = max(wpn_sp, body.intrude(skin, "Weapon_R", "Spine", 2)[0])
                wpn_hd = max(wpn_hd, body.intrude(skin, "Weapon_R", "Head", 2)[0])
                wpn_hd_d1 = max(wpn_hd_d1, body.intrude(skin, "Weapon_R", "Head", 1)[0])
                if wpn_axis is not None:
                    v = W[rig.ix["Weapon_R"]][:3, :3] @ wpn_axis
                    nv = float(np.linalg.norm(v))
                    if nv > 1e-6:
                        dirs.append(v / nv)
            elif "Hand_R" in rig.ix and "UpperArm_R" in rig.ix:
                v = W[rig.ix["Hand_R"]][:3, 3] - W[rig.ix["UpperArm_R"]][:3, 3]
                nv = float(np.linalg.norm(v))
                if nv > 1e-6:
                    dirs.append(v / nv)
            if bow_bone is not None:
                bow_sp = max(bow_sp, body.intrude(skin, bow_bone, "Spine", 2)[0])
                bow_hd = max(bow_hd, body.intrude(skin, bow_bone, "Head", 2)[0])

        span_deg, cum_deg = 0.0, 0.0
        if len(dirs) >= 2:
            D = np.asarray(dirs, dtype=np.float64)
            dots = np.clip(D @ D.T, -1.0, 1.0)
            span_deg = float(math.degrees(math.acos(float(dots.min()))))
            step_dots = np.clip(np.sum(D[:-1] * D[1:], axis=1), -1.0, 1.0)
            cum_deg = float(np.degrees(np.arccos(step_dots)).sum())

        # 実メッシュ頂点から武器最低 Y を厳密計測（復元ボクセル中心ではなく実頂点を使用）
        wpn_min_y = None
        if has_wpn:
            keys_r = rig.clip_sample_times(name, fallback_fps=subframe_hz, joints=["Hand_R", "Weapon_R"]) if include_midpoints else np.array([])
            eval_times = _build_subframe_times(dur, subframe_hz, keys_r)
            wj = rig.ix["Weapon_R"]
            miny = 1e9
            for t in eval_times:
                _, skin = rig.pose(name, float(t))
                sk = skin[wj]
                y = float(((sk[:3, :3] @ wpn_verts.T).T + sk[:3, 3])[:, 1].min()) * rig.vpm
                if y < miny:
                    miny = y
            wpn_min_y = round(miny, 2)

        per_clip[name] = {
            "duration_s": round(dur, 3),
            "arm_spine_max_vox": int(arm_sp),
            "arm_spine_worst_frame": int(worst_arm_sp_f),
            "arm_head_max_vox": int(arm_hd),
            "arm_head_d1_max_vox": int(arm_hd_d1),
            "wpn_spine_max_vox": int(wpn_sp),
            "wpn_head_max_vox": int(wpn_hd),
            "wpn_head_d1_max_vox": int(wpn_hd_d1),
            "bow_spine_max_vox": int(bow_sp),
            "bow_head_max_vox": int(bow_hd),
            "weapon_min_y_vox": wpn_min_y,
            "swing_arc_span_deg": round(span_deg, 1),
            "swing_arc_cum_deg": round(cum_deg, 1),
        }

    return {
        "glb": str(glb_path),
        "vox_per_meter": rig.vpm,
        "subframe_hz": float(subframe_hz),
        "penetration_fps": float(penetration_fps),
        "includes_key_midpoints": bool(include_midpoints),
        "weapon_clearance_method": "mesh_vertices",
        "clips": per_clip,
    }


def compare_models(
    orig_glb: str | Path,
    new_glb: str | Path,
    *,
    clips: Sequence[str] | None = None,
    subframe_hz: float = 96.0,
    penetration_fps: float = 24.0,
    vox_per_meter: float = 70.0,
    check_two_hand: bool = True,
    anonymize_paths: bool = False,
) -> dict[str, Any]:
    """処理前後 GLB を固定格子＋全キー＋キー間中点で比較し、両手把持差分・実頂点床高・貫通変化を返す。"""
    A = RigGLB(orig_glb, vox_per_meter=vox_per_meter)
    B = RigGLB(new_glb, vox_per_meter=vox_per_meter)
    rep_a = verify_model(orig_glb, clips=clips, subframe_hz=subframe_hz, penetration_fps=penetration_fps, vox_per_meter=vox_per_meter)
    rep_b = verify_model(new_glb, clips=clips, subframe_hz=subframe_hz, penetration_fps=penetration_fps, vox_per_meter=vox_per_meter)

    has_two_hand = check_two_hand and all(k in A.ix and k in B.ix for k in ("Weapon_R", "Hand_L"))
    target_clips = list(clips) if clips else [c for c in B.clips if c in A.clips]

    diff: dict[str, Any] = {}
    for name in target_clips:
        if name not in A.clips or name not in B.clips:
            continue
        dur = B.clips[name][0]
        grip_delta = None
        grip_rot_delta = None
        worst_t = None
        eval_count = 0

        if has_two_hand:
            ka = A.clip_sample_times(name, fallback_fps=subframe_hz, joints=list(ARM_BONES) + ["Weapon_R"])
            kb = B.clip_sample_times(name, fallback_fps=subframe_hz, joints=list(ARM_BONES) + ["Weapon_R"])
            eval_times = _build_subframe_times(dur, subframe_hz, ka, kb)
            eval_count = len(eval_times)
            ge = 0.0
            gr = 0.0
            wt = 0.0
            for t in eval_times:
                Wa, _ = A.pose(name, float(t))
                Wb, _ = B.pose(name, float(t))
                ra = np.linalg.inv(Wa[A.ix["Weapon_R"]]) @ Wa[A.ix["Hand_L"]]
                rb = np.linalg.inv(Wb[B.ix["Weapon_R"]]) @ Wb[B.ix["Hand_L"]]
                err = float(np.linalg.norm(rb[:3, 3] - ra[:3, 3])) * B.vpm
                rerr = _rot_angle_deg(ra[:3, :3], rb[:3, :3])
                if err > ge:
                    ge = err
                    wt = float(t)
                if rerr > gr:
                    gr = rerr
            grip_delta = round(ge, 5)
            grip_rot_delta = round(gr, 3)
            worst_t = round(wt, 4)

        ca, cb = rep_a["clips"][name], rep_b["clips"][name]
        diff[name] = {
            "grip_delta_vox": grip_delta,
            "grip_rotation_delta_deg": grip_rot_delta,
            "worst_grip_time_s": worst_t,
            "grip_eval_samples": eval_count,
            "weapon_min_y_orig": ca["weapon_min_y_vox"],
            "weapon_min_y_new": cb["weapon_min_y_vox"],
            "arm_spine_orig": ca["arm_spine_max_vox"],
            "arm_spine_new": cb["arm_spine_max_vox"],
            "wpn_spine_orig": ca["wpn_spine_max_vox"],
            "wpn_spine_new": cb["wpn_spine_max_vox"],
            "wpn_head_d1_orig": ca["wpn_head_d1_max_vox"],
            "wpn_head_d1_new": cb["wpn_head_d1_max_vox"],
            "swing_arc_orig": ca["swing_arc_span_deg"],
            "swing_arc_new": cb["swing_arc_span_deg"],
        }

    return {
        "orig_glb": "candidate_orig" if anonymize_paths else str(orig_glb),
        "new_glb": "candidate_new" if anonymize_paths else str(new_glb),
        "subframe_hz": float(subframe_hz),
        "penetration_fps": float(penetration_fps),
        "includes_key_midpoints": True,
        "weapon_clearance_method": "mesh_vertices",
        "two_hand_checked": bool(has_two_hand),
        "clips": diff,
    }
