"""96Hz 武器スイープ抽出器（combat_motion_core.glb_rig.RigGLB 読み取り利用）。"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from research.combat_motion_core.glb_rig import RigGLB


def extract_bone_endpoints(rig: RigGLB, bone_name: str = "Weapon_R") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """指定ボーンの実頂点からローカル主軸・根元 (base_local)・先端 (tip_local) を自動同定する。"""
    if bone_name not in rig.ix:
        raise ValueError(f"GLB に {bone_name} ボーン/ソケットが存在しません")
    verts = rig.joint_vertices(bone_name)
    if len(verts) < 3:
        raise ValueError(f"{bone_name} の頂点数が不足しています: {len(verts)}")

    j = rig.ix[bone_name]
    ibm = rig.ibm[j]
    loc = (ibm[:3, :3] @ verts.T).T + ibm[:3, 3]
    mean_loc = loc.mean(axis=0)
    centered = loc - mean_loc
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    ax = vh[0].copy()
    # グリップ/関節原点 (0,0,0) から重心へ向かう向きを先端 (+ax) とする
    if float(np.dot(mean_loc, ax)) < 0.0:
        ax = -ax
    norm_ax = float(np.linalg.norm(ax))
    if norm_ax <= 1e-9:
        raise ValueError(f"{bone_name} 主軸の正規化に失敗しました")
    ax = ax / norm_ax

    proj = loc @ ax
    eps = 2.0 / rig.vpm
    base_mask = proj <= float(proj.min()) + eps
    tip_mask = proj >= float(proj.max()) - eps
    base_local = loc[base_mask].mean(axis=0) if np.any(base_mask) else loc[int(np.argmin(proj))]
    tip_local = loc[tip_mask].mean(axis=0) if np.any(tip_mask) else loc[int(np.argmax(proj))]

    if float(np.linalg.norm(tip_local - base_local)) <= 1e-6:
        raise ValueError(f"{bone_name} の先端と根元が重なっています")
    return ax, base_local, tip_local


def extract_weapon_endpoints(rig: RigGLB) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Weapon_R 実頂点からローカル主軸・根元 (base_local)・先端 (tip_local) を自動同定する。"""
    return extract_bone_endpoints(rig, "Weapon_R")


_LIMB_CANDIDATES = ("Hand_R", "Hand_L", "Foot_R", "Foot_L")


def _sample_bone_trajectory(
    rig: RigGLB,
    clip_name: str,
    bone_name: str,
    times: np.ndarray,
    base_local: np.ndarray,
    tip_local: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """指定ボーンの (bases, tips, scale_vals) をサンプリングする（スケールトラックは回転のみ正規化して幾何長を保つ）。"""
    j = rig.ix[bone_name]
    n_samples = len(times)
    tips = np.zeros((n_samples, 3), dtype=np.float64)
    bases = np.zeros((n_samples, 3), dtype=np.float64)
    scales = np.ones(n_samples, dtype=np.float64)

    for k, t in enumerate(times):
        W, _ = rig.pose(clip_name, float(t))
        M = W[j]
        R = M[:3, :3]
        col_norms = np.linalg.norm(R, axis=0)
        scales[k] = float(np.min(col_norms))
        R_unit = R / np.where(col_norms > 1e-6, col_norms, 1.0)
        tr = M[:3, 3]
        bases[k] = R_unit @ base_local + tr
        tips[k] = R_unit @ tip_local + tr
    return bases, tips, scales


def resolve_active_bone(
    rig: RigGLB,
    clip_name: str,
    bone: str = "auto",
    *,
    hz: float = 48.0,
) -> str:
    """抽出対象ボーンを決定する（auto 時は Weapon_R 優先、素手職は最活発な四肢末端を選択）。"""
    if bone != "auto":
        if bone not in rig.ix:
            raise ValueError(f"GLB にボーン '{bone}' が存在しません")
        if len(rig.joint_vertices(bone)) < 3:
            raise ValueError(f"ボーン '{bone}' の頂点数が不足しています")
        return bone

    if "Weapon_R" in rig.ix and len(rig.joint_vertices("Weapon_R")) >= 3:
        return "Weapon_R"

    candidates = [b for b in _LIMB_CANDIDATES if b in rig.ix and len(rig.joint_vertices(b)) >= 3]
    if not candidates:
        raise ValueError("GLB に Weapon_R および有効な四肢末端ボーン (Hand_R/L, Foot_R/L) が存在しません")

    dur = float(rig.clips[clip_name][0])
    n_samples = max(2, int(round(dur * min(hz, 48.0))) + 1)
    times = np.linspace(0.0, dur, n_samples, dtype=np.float64)
    dt = np.maximum(np.diff(times), 1e-9)

    best_bone = candidates[0]
    best_peak = -1.0
    for cand in candidates:
        _, b_loc, t_loc = extract_bone_endpoints(rig, cand)
        _, tips, _ = _sample_bone_trajectory(rig, clip_name, cand, times, b_loc, t_loc)
        spd = np.linalg.norm(np.diff(tips, axis=0), axis=1) / dt
        peak = float(spd.max()) if len(spd) else 0.0
        if peak > best_peak + 1e-6:
            best_peak = peak
            best_bone = cand
    return best_bone


def list_clips(glb_path: str | Path) -> list[dict[str, Any]]:
    """GLB 内のアニメーションクリップ一覧を返す。"""
    rig = RigGLB(glb_path)
    out: list[dict[str, Any]] = []
    for idx, anim in enumerate(rig.gltf.get("animations", [])):
        name = anim.get("name", f"clip_{idx}")
        dur = float(rig.clips[name][0]) if name in rig.clips else 0.0
        out.append({
            "index": idx,
            "name": name,
            "duration": round(dur, 6),
            "frames_24fps": round(dur * 24.0, 2),
            "loop": rig.is_loop(name),
        })
    return out


def extract_sweep(
    glb_path: str | Path,
    clip_name: str,
    *,
    hz: float = 96.0,
    speed_threshold: float | None = None,
    bone: str = "auto",
) -> dict[str, Any]:
    """指定クリップを 96Hz（既定）でサンプリングし、武器/四肢軌跡・速度ゲート・指標を抽出する。"""
    if hz <= 0.0 or not math.isfinite(hz):
        raise ValueError(f"hz は正の有限値である必要があります: {hz}")

    path = Path(glb_path)
    rig = RigGLB(path)
    if clip_name not in rig.clips:
        avail = ", ".join(rig.clips.keys())
        raise KeyError(f"クリップ '{clip_name}' が見つかりません（候補: {avail}）")

    clip_index = next(
        (i for i, a in enumerate(rig.gltf.get("animations", [])) if a.get("name") == clip_name),
        0,
    )
    active_bone = resolve_active_bone(rig, clip_name, bone=bone, hz=hz)
    ax_local, base_local, tip_local = extract_bone_endpoints(rig, active_bone)
    wj = rig.ix[active_bone]

    dur, _ = rig.clips[clip_name]
    dur = float(dur)
    n_samples = max(2, int(round(dur * hz)) + 1)
    times = np.linspace(0.0, dur, n_samples, dtype=np.float64)

    bases, tips, scales = _sample_bone_trajectory(rig, clip_name, active_bone, times, base_local, tip_local)
    dirs = np.zeros((n_samples, 3), dtype=np.float64)
    for k in range(n_samples):
        d = tips[k] - bases[k]
        dn = float(np.linalg.norm(d))
        dirs[k] = d / dn if dn > 1e-9 else np.array([0.0, 0.0, 1.0], dtype=np.float64)

    has_bow = "Bow_L" in rig.ix
    bow_idx = rig.ix["Bow_L"] if has_bow else rig.ix.get("Hand_L", wj)
    bow_pos = np.zeros((n_samples, 3), dtype=np.float64)
    for k, t in enumerate(times):
        W, _ = rig.pose(clip_name, float(t))
        bow_pos[k] = W[bow_idx][:3, 3]

    dt = np.maximum(np.diff(times), 1e-9)
    tip_steps = np.linalg.norm(np.diff(tips, axis=0), axis=1)
    speed_m_s = np.zeros(n_samples, dtype=np.float64)
    speed_m_s[1:] = tip_steps / dt

    step_dots = np.clip(np.sum(dirs[:-1] * dirs[1:], axis=1), -1.0, 1.0)
    ang_steps_deg = np.degrees(np.arccos(step_dots))
    angular_speed_deg_s = np.zeros(n_samples, dtype=np.float64)
    angular_speed_deg_s[1:] = ang_steps_deg / dt

    visible_mask = scales >= 0.5
    step_vis_mask = visible_mask[:-1] & visible_mask[1:]
    valid_speed = np.where(visible_mask, speed_m_s, 0.0)
    if np.any(step_vis_mask):
        valid_speed_steps = np.where(step_vis_mask, speed_m_s[1:], 0.0)
        max_speed = float(valid_speed_steps.max())
        peak_idx = int(np.argmax(valid_speed_steps)) + 1
    else:
        max_speed = float(valid_speed.max()) if np.any(visible_mask) else 0.0
        peak_idx = int(np.argmax(valid_speed)) if np.any(visible_mask) else 0

    thresh = float(speed_threshold) if speed_threshold is not None else max(2.5, 0.25 * max_speed)
    active_gate = (speed_m_s >= thresh) & visible_mask
    active_gate[1:] = active_gate[1:] & step_vis_mask

    peak_t = float(times[peak_idx])
    peak_frame_24 = float(peak_t * 24.0)

    active_dirs = dirs[active_gate] if int(active_gate.sum()) >= 2 else (dirs[visible_mask] if int(visible_mask.sum()) >= 2 else dirs)
    dots = np.clip(active_dirs @ active_dirs.T, -1.0, 1.0)
    arc_span_deg = float(math.degrees(math.acos(float(dots.min())))) if len(active_dirs) >= 2 else 0.0

    # アクティブ区間（speed_m_s[1:] がしきい値超え）の最大隣接先端ステップ / 中央値ステップ
    active_step_mask = active_gate[1:] & step_vis_mask
    active_steps = tip_steps[active_step_mask]
    if len(active_steps) >= 2:
        med_step = float(np.median(active_steps))
        jump_ratio = float(active_steps.max() / med_step) if med_step > 1e-9 else 1.0
    elif len(active_steps) == 1:
        jump_ratio = 1.0
    else:
        jump_ratio = 1.0

    # ガード / 弓基準点: クリップ中間時刻の装備・手位置から算出
    t_mid = 0.5 * dur
    W_mid, _ = rig.pose(clip_name, t_mid)
    M_mid = W_mid[wj]
    R_mid = M_mid[:3, :3]
    cn_mid = np.linalg.norm(R_mid, axis=0)
    R_mid_u = R_mid / np.where(cn_mid > 1e-6, cn_mid, 1.0)
    b_mid = R_mid_u @ base_local + M_mid[:3, 3]
    p_mid = R_mid_u @ tip_local + M_mid[:3, 3]
    wpn_mid = 0.5 * (b_mid + p_mid)
    if "Hand_L" in rig.ix:
        hand_l_mid = W_mid[rig.ix["Hand_L"]][:3, 3]
    else:
        hand_l_mid = wpn_mid.copy()
    bow_mid = W_mid[bow_idx][:3, 3]

    if has_bow:
        guard_anchor = bow_mid + np.array([0.0, 0.0, 0.14], dtype=np.float64)
    elif "Weapon_R" not in rig.ix and "Hand_R" in rig.ix:
        hand_r_mid = W_mid[rig.ix["Hand_R"]][:3, 3]
        guard_anchor = 0.5 * (hand_l_mid + hand_r_mid) + np.array([0.0, 0.0, 0.14], dtype=np.float64)
    elif float(hand_l_mid[2]) > float(wpn_mid[2]):
        guard_anchor = hand_l_mid + np.array([0.0, 0.0, 0.20], dtype=np.float64)
    else:
        guard_anchor = wpn_mid + np.array([0.0, 0.0, 0.06], dtype=np.float64)

    result: dict[str, Any] = {
        "schema_version": "combat_vfx_sweep_v1",
        "glb_name": path.name,
        "clip": clip_name,
        "clip_index": int(clip_index),
        "active_bone": active_bone,
        "hz": float(hz),
        "duration": round(dur, 6),
        "vox_per_meter": float(rig.vpm),
        "speed_threshold_m_s": round(thresh, 6),
        "axis_local": [round(float(x), 6) for x in ax_local],
        "base_local": [round(float(x), 6) for x in base_local],
        "tip_local": [round(float(x), 6) for x in tip_local],
        "times": [round(float(x), 6) for x in times],
        "tip": [[round(float(v), 6) for v in row] for row in tips],
        "base": [[round(float(v), 6) for v in row] for row in bases],
        "weapon_scale": [round(float(x), 6) for x in scales],
        "speed_m_s": [round(float(x), 6) for x in speed_m_s],
        "angular_speed_deg_s": [round(float(x), 6) for x in angular_speed_deg_s],
        "active_gate": [bool(x) for x in active_gate],
        "peak_t": round(peak_t, 6),
        "peak_frame_24": round(peak_frame_24, 4),
        "arc_span_deg": round(arc_span_deg, 4),
        "jump_ratio": round(jump_ratio, 4),
        "guard_anchor": [round(float(x), 6) for x in guard_anchor],
        "bow_anchor": [round(float(x), 6) for x in bow_mid],
        "bow_pos": [[round(float(v), 6) for v in row] for row in bow_pos],
        "guard_hand_l": [round(float(x), 6) for x in hand_l_mid],
        "guard_weapon_mid": [round(float(x), 6) for x in wpn_mid],
    }

    _assert_finite(result)
    return result


def _assert_finite(obj: Any) -> None:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"非有限値が含まれています: {obj}")
    elif isinstance(obj, list):
        for item in obj:
            _assert_finite(item)
    elif isinstance(obj, dict):
        for val in obj.values():
            _assert_finite(val)


def write_sweep_json(data: dict[str, Any], out_path: str | Path) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
