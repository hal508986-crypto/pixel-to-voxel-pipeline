"""96Hz 武器スイープ抽出器（combat_motion_core.glb_rig.RigGLB 読み取り利用）。"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from research.combat_motion_core.glb_rig import RigGLB


def extract_weapon_endpoints(rig: RigGLB) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Weapon_R 実頂点からローカル主軸・根元 (base_local)・先端 (tip_local) を自動同定する。"""
    if "Weapon_R" not in rig.ix:
        raise ValueError("GLB に Weapon_R ボーン/ソケットが存在しません")
    wpn_verts = rig.joint_vertices("Weapon_R")
    if len(wpn_verts) < 3:
        raise ValueError(f"Weapon_R の頂点数が不足しています: {len(wpn_verts)}")

    j = rig.ix["Weapon_R"]
    ibm = rig.ibm[j]
    loc = (ibm[:3, :3] @ wpn_verts.T).T + ibm[:3, 3]
    mean_loc = loc.mean(axis=0)
    centered = loc - mean_loc
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    ax = vh[0].copy()
    # グリップ原点 (0,0,0) から武器重心へ向かう向きを先端 (+ax) とする
    if float(np.dot(mean_loc, ax)) < 0.0:
        ax = -ax
    norm_ax = float(np.linalg.norm(ax))
    if norm_ax <= 1e-9:
        raise ValueError("Weapon_R 主軸の正規化に失敗しました")
    ax = ax / norm_ax

    proj = loc @ ax
    eps = 2.0 / rig.vpm
    base_mask = proj <= float(proj.min()) + eps
    tip_mask = proj >= float(proj.max()) - eps
    base_local = loc[base_mask].mean(axis=0) if np.any(base_mask) else loc[int(np.argmin(proj))]
    tip_local = loc[tip_mask].mean(axis=0) if np.any(tip_mask) else loc[int(np.argmax(proj))]

    if float(np.linalg.norm(tip_local - base_local)) <= 1e-6:
        raise ValueError("Weapon_R の先端と根元が重なっています")
    return ax, base_local, tip_local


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
) -> dict[str, Any]:
    """指定クリップを 96Hz（既定）でサンプリングし、武器軌跡・速度ゲート・指標を抽出する。"""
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
    ax_local, base_local, tip_local = extract_weapon_endpoints(rig)
    wj = rig.ix["Weapon_R"]

    dur, _ = rig.clips[clip_name]
    dur = float(dur)
    n_samples = max(2, int(round(dur * hz)) + 1)
    times = np.linspace(0.0, dur, n_samples, dtype=np.float64)

    tips = np.zeros((n_samples, 3), dtype=np.float64)
    bases = np.zeros((n_samples, 3), dtype=np.float64)
    dirs = np.zeros((n_samples, 3), dtype=np.float64)

    for k, t in enumerate(times):
        W, _ = rig.pose(clip_name, float(t))
        M = W[wj]
        R = M[:3, :3]
        tr = M[:3, 3]
        b = R @ base_local + tr
        p = R @ tip_local + tr
        bases[k] = b
        tips[k] = p
        d = p - b
        dn = float(np.linalg.norm(d))
        dirs[k] = d / dn if dn > 1e-9 else np.array([0.0, 0.0, 1.0], dtype=np.float64)

    dt = np.maximum(np.diff(times), 1e-9)
    tip_steps = np.linalg.norm(np.diff(tips, axis=0), axis=1)
    speed_m_s = np.zeros(n_samples, dtype=np.float64)
    speed_m_s[1:] = tip_steps / dt

    step_dots = np.clip(np.sum(dirs[:-1] * dirs[1:], axis=1), -1.0, 1.0)
    ang_steps_deg = np.degrees(np.arccos(step_dots))
    angular_speed_deg_s = np.zeros(n_samples, dtype=np.float64)
    angular_speed_deg_s[1:] = ang_steps_deg / dt

    max_speed = float(speed_m_s.max())
    thresh = float(speed_threshold) if speed_threshold is not None else max(2.5, 0.25 * max_speed)
    active_gate = speed_m_s >= thresh

    peak_idx = int(np.argmax(speed_m_s))
    peak_t = float(times[peak_idx])
    peak_frame_24 = float(peak_t * 24.0)

    active_dirs = dirs[active_gate] if int(active_gate.sum()) >= 2 else dirs
    dots = np.clip(active_dirs @ active_dirs.T, -1.0, 1.0)
    arc_span_deg = float(math.degrees(math.acos(float(dots.min())))) if len(active_dirs) >= 2 else 0.0

    # アクティブ区間（speed_m_s[1:] がしきい値超え）の最大隣接先端ステップ / 中央値ステップ
    active_step_mask = active_gate[1:]
    active_steps = tip_steps[active_step_mask]
    if len(active_steps) >= 2:
        med_step = float(np.median(active_steps))
        jump_ratio = float(active_steps.max() / med_step) if med_step > 1e-9 else 1.0
    elif len(active_steps) == 1:
        jump_ratio = 1.0
    else:
        jump_ratio = 1.0

    # ガード基準点: クリップ中間時刻の Weapon_R 中点 と Hand_L 前方位置から算出
    t_mid = 0.5 * dur
    W_mid, _ = rig.pose(clip_name, t_mid)
    M_mid = W_mid[wj]
    b_mid = M_mid[:3, :3] @ base_local + M_mid[:3, 3]
    p_mid = M_mid[:3, :3] @ tip_local + M_mid[:3, 3]
    wpn_mid = 0.5 * (b_mid + p_mid)
    if "Hand_L" in rig.ix:
        hand_l_mid = W_mid[rig.ix["Hand_L"]][:3, 3]
    else:
        hand_l_mid = wpn_mid.copy()

    if float(hand_l_mid[2]) > float(wpn_mid[2]):
        guard_anchor = hand_l_mid + np.array([0.0, 0.0, 0.20], dtype=np.float64)
    else:
        guard_anchor = wpn_mid + np.array([0.0, 0.0, 0.06], dtype=np.float64)

    result: dict[str, Any] = {
        "schema_version": "combat_vfx_sweep_v1",
        "glb_name": path.name,
        "clip": clip_name,
        "clip_index": int(clip_index),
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
        "speed_m_s": [round(float(x), 6) for x in speed_m_s],
        "angular_speed_deg_s": [round(float(x), 6) for x in angular_speed_deg_s],
        "active_gate": [bool(x) for x in active_gate],
        "peak_t": round(peak_t, 6),
        "peak_frame_24": round(peak_frame_24, 4),
        "arc_span_deg": round(arc_span_deg, 4),
        "jump_ratio": round(jump_ratio, 4),
        "guard_anchor": [round(float(x), 6) for x in guard_anchor],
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
