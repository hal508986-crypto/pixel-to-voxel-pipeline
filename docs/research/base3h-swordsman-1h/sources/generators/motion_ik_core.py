#!/usr/bin/env python3
"""片手剣士モーション生成用の共通数学・2-Bone脚IK・非対称イージング・基本4クリップ継承ライブラリ。

ボクセル空間（Z-up, -Y forward, +X left, -X right）で動作する。
回転規約: Euler XYZ (度), q = qz * qy * qx (build_voxel_base3h_ref.euler_xyz_to_quat_vox と完全一致)。
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

# 正式素体の脚寸法（configs/voxel_base3h_ref_skeleton.json より）
# Thigh: (55.5/40.5, 48.0, 34.0)
# Shin:  (56.5/39.5, 48.0, 22.0) -> L1 = sqrt(1^2 + 12^2) = 12.0416 vox
# Foot:  (56.5/39.5, 48.0,  8.0) -> L2 = 14.0 vox
# Foot sole bottom = z = 0.0 -> ankle height when flat = 8.0 vox
L_THIGH = 12.0
L_SHIN = 14.0
ANKLE_FLAT_Z = 8.0

BASE_BONE_NAMES = [
    "Root", "Pelvis", "Spine", "Head",
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
]


def ease_curve(u: float, mode: str) -> float:
    u = max(0.0, min(1.0, float(u)))
    if mode == "linear":
        return u
    if mode == "smooth":
        return u * u * (3.0 - 2.0 * u)
    if mode == "smoother":
        return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)
    if mode == "ease_in":
        return u * u * u
    if mode == "ease_in_quad":
        return u * u
    if mode == "ease_out":
        inv = 1.0 - u
        return 1.0 - inv * inv * inv
    if mode == "ease_out_quad":
        inv = 1.0 - u
        return 1.0 - inv * inv
    if mode == "snap_fast":
        # 予備動作の終わりから一瞬で加速して振り抜く攻撃本動作カーブ
        return 1.0 - (1.0 - u) ** 4 if u > 0.15 else (u / 0.15) ** 2 * 0.12
    if mode == "whip":
        # 序盤溜めて中盤〜終盤で急加速
        return u * u * (1.0 + 0.5 * (1.0 - u)) if u < 0.5 else 1.0 - 2.0 * ((1.0 - u) ** 3)
    if mode == "overshoot":
        # わずかな慣性オーバーシュート後に収束（武器の重量感表現）
        c1 = 1.45
        c3 = c1 + 1.0
        return 1.0 + c3 * ((u - 1.0) ** 3) + c1 * ((u - 1.0) ** 2)
    raise ValueError(f"Unknown ease mode: {mode}")


def solve_leg_ik_2d_sagittal(
    hip_y: float,
    hip_z: float,
    ankle_y: float,
    ankle_z: float,
    pelvis_rx_deg: float = 0.0,
    foot_world_rx_deg: float = 0.0,
) -> Tuple[float, float, float]:
    """矢状面（Y-Z面, -Yが前方, +Zが上）での解析的2-Bone脚IK。

    戻り値: (thigh_rx_deg, shin_rx_deg, foot_rx_deg) — ボクセル空間ローカルX回転（度）。
    規約確認:
      - 下向き(-Z)脚で rx < 0 は前方(-Y)へ振れる。
      - 膝曲げ（脛が後方+Yへ折れる）は shin_rx > 0。
    """
    # 前方ベクトルを +f = -dy (前方 -Y なので dy = ankle_y - hip_y, forward = -dy)
    fwd = -(ankle_y - hip_y)
    down = hip_z - ankle_z
    dist = math.hypot(fwd, down)

    # Holden ソフト伸展クランプ（膝の完全ロック・ポップを防ぐ）
    max_reach = (L_THIGH + L_SHIN) * 0.992
    min_reach = abs(L_THIGH - L_SHIN) + 1.5
    if dist > max_reach:
        scale = max_reach / max(dist, 1e-6)
        fwd *= scale
        down *= scale
        dist = max_reach
    elif dist < min_reach:
        dist = min_reach

    # 股関節から足首への方向角（真下=0, 前方が正）
    phi = math.atan2(fwd, max(down, 1e-4))
    # 余弦定理で股関節オフセット角と膝屈曲角を計算
    cos_alpha = (L_THIGH * L_THIGH + dist * dist - L_SHIN * L_SHIN) / (2.0 * L_THIGH * dist)
    cos_alpha = max(-1.0, min(1.0, cos_alpha))
    alpha = math.acos(cos_alpha)

    cos_beta = (L_THIGH * L_THIGH + L_SHIN * L_SHIN - dist * dist) / (2.0 * L_THIGH * L_SHIN)
    cos_beta = max(-1.0, min(1.0, cos_beta))
    knee_bend = math.pi - math.acos(cos_beta)  # >= 0（後方へ曲がる）

    # 膝は前方へ出るため、太ももは phi + alpha だけ前方（負のX回転）へ傾く
    thigh_world_rx = -math.degrees(phi + alpha)
    shin_local_rx = math.degrees(knee_bend)
    thigh_local_rx = thigh_world_rx - pelvis_rx_deg
    foot_local_rx = foot_world_rx_deg - (thigh_world_rx + shin_local_rx)
    return thigh_local_rx, shin_local_rx, foot_local_rx


def compute_stance_legs(
    pelvis_euler: Tuple[float, float, float],
    pelvis_offset: Tuple[float, float, float],
    foot_l_target_y: float = 48.0,
    foot_r_target_y: float = 48.0,
    foot_l_z: float = ANKLE_FLAT_Z,
    foot_r_z: float = ANKLE_FLAT_Z,
    foot_l_rx: float = 0.0,
    foot_r_rx: float = 0.0,
    foot_l_yaw: float = 0.0,
    foot_r_yaw: float = 0.0,
) -> Dict[str, Tuple[float, float, float]]:
    """Pelvis の姿勢・オフセットから、左右の足を目標位置に厳密接地させる脚ボーン角度を計算する。"""
    prx, pry, prz = pelvis_euler
    ox, oy, oz = pelvis_offset

    # 簡易3D股関節位置（Pelvisピボット [48,48,40] からの相対オフセットを Pelvis 回転で変換）
    rx_r, ry_r, rz_r = math.radians(prx), math.radians(pry), math.radians(prz)
    # Z * Y * X 回転行列
    cx, sx = math.cos(rx_r), math.sin(rx_r)
    cy, sy = math.cos(ry_r), math.sin(ry_r)
    cz, sz = math.cos(rz_r), math.sin(rz_r)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    R = Rz @ Ry @ Rx

    pel_pos = np.array([48.0 + ox, 48.0 + oy, 40.0 + oz])
    hip_l = pel_pos + R @ np.array([7.5, 0.0, -6.0])
    hip_r = pel_pos + R @ np.array([-7.5, 0.0, -6.0])

    tl_x, sl_x, fl_x = solve_leg_ik_2d_sagittal(hip_l[1], hip_l[2], foot_l_target_y, foot_l_z, pelvis_rx_deg=prx, foot_world_rx_deg=foot_l_rx)
    tr_x, sr_x, fr_x = solve_leg_ik_2d_sagittal(hip_r[1], hip_r[2], foot_r_target_y, foot_r_z, pelvis_rx_deg=prx, foot_world_rx_deg=foot_r_rx)

    # 骨盤のヨー・ロールを股関節で相殺して足裏の水平と接地向きを安定させる
    return {
        "Thigh_L": (tl_x, -pry * 0.7, -prz * 0.8 + foot_l_yaw),
        "Shin_L":  (sl_x, 0.0, 0.0),
        "Foot_L":  (fl_x, -pry * 0.3, -prz * 0.2),
        "Thigh_R": (tr_x, -pry * 0.7, -prz * 0.8 + foot_r_yaw),
        "Shin_R":  (sr_x, 0.0, 0.0),
        "Foot_R":  (fr_x, -pry * 0.3, -prz * 0.2),
    }


def interpolate_keypose_clip(
    frames: int,
    keyposes: List[dict],
    loop: bool = False,
    peak: int = 0,
    phase_lags: Optional[Dict[str, float]] = None,
) -> dict:
    """主要ポーズ列から全フレーム（0..frames）の密キーフレームクリップを生成する。

    各 keypose は以下の形式:
      {
        "frame": int,
        "ease": str (前のキーからこのキーへの補間モード),
        "pelvis_offset": [ox, oy, oz],
        "foot_l": {"y": 48.0, "z": 8.0, "rx": 0.0, "yaw": 0.0},  # 省略可（IK使用時）
        "foot_r": {"y": 48.0, "z": 8.0, "rx": 0.0, "yaw": 0.0},
        "bones": {"Pelvis": [rx, ry, rz], "Spine": [...], ...},
      }
    """
    # 各フレームの姿勢を補間
    kp_sorted = sorted(keyposes, key=lambda k: k["frame"])
    all_bones = set()
    for kp in kp_sorted:
        all_bones.update(kp.get("bones", {}).keys())

    # 生の角度・オフセット配列を全フレーム分サンプリング
    bone_euler: Dict[str, np.ndarray] = {b: np.zeros((frames + 1, 3), dtype=np.float64) for b in all_bones}
    pelvis_off = np.zeros((frames + 1, 3), dtype=np.float64)
    use_ik = any("foot_l" in kp or "foot_r" in kp for kp in kp_sorted)
    foot_l_y = np.full(frames + 1, 48.0)
    foot_r_y = np.full(frames + 1, 48.0)
    foot_l_z = np.full(frames + 1, ANKLE_FLAT_Z)
    foot_r_z = np.full(frames + 1, ANKLE_FLAT_Z)
    foot_l_rx = np.zeros(frames + 1)
    foot_r_rx = np.zeros(frames + 1)
    foot_l_yaw = np.zeros(frames + 1)
    foot_r_yaw = np.zeros(frames + 1)

    for idx_seg in range(len(kp_sorted) - 1):
        k0, k1 = kp_sorted[idx_seg], kp_sorted[idx_seg + 1]
        f0, f1 = int(k0["frame"]), int(k1["frame"])
        mode = k1.get("ease", "smooth")
        off0 = np.asarray(k0.get("pelvis_offset", [0.0, 0.0, 0.0]), dtype=np.float64)
        off1 = np.asarray(k1.get("pelvis_offset", [0.0, 0.0, 0.0]), dtype=np.float64)
        fl0, fl1 = k0.get("foot_l", {}), k1.get("foot_l", {})
        fr0, fr1 = k0.get("foot_r", {}), k1.get("foot_r", {})

        for f in range(f0, f1 + 1):
            u = 0.0 if f1 == f0 else (f - f0) / float(f1 - f0)
            w = ease_curve(u, mode)
            pelvis_off[f] = off0 + (off1 - off0) * w
            for b in all_bones:
                v0 = np.asarray(k0.get("bones", {}).get(b, [0.0, 0.0, 0.0]), dtype=np.float64)
                v1 = np.asarray(k1.get("bones", {}).get(b, [0.0, 0.0, 0.0]), dtype=np.float64)
                # ボーン固有のイージング上書きがあれば使用
                b_mode = k1.get("bone_ease", {}).get(b, mode)
                wb = ease_curve(u, b_mode) if b_mode != mode else w
                bone_euler[b][f] = v0 + (v1 - v0) * wb
            if use_ik:
                foot_l_y[f] = fl0.get("y", 48.0) + (fl1.get("y", 48.0) - fl0.get("y", 48.0)) * w
                foot_r_y[f] = fr0.get("y", 48.0) + (fr1.get("y", 48.0) - fr0.get("y", 48.0)) * w
                foot_l_z[f] = fl0.get("z", ANKLE_FLAT_Z) + (fl1.get("z", ANKLE_FLAT_Z) - fl0.get("z", ANKLE_FLAT_Z)) * w
                foot_r_z[f] = fr0.get("z", ANKLE_FLAT_Z) + (fr1.get("z", ANKLE_FLAT_Z) - fr0.get("z", ANKLE_FLAT_Z)) * w
                foot_l_rx[f] = fl0.get("rx", 0.0) + (fl1.get("rx", 0.0) - fl0.get("rx", 0.0)) * w
                foot_r_rx[f] = fr0.get("rx", 0.0) + (fr1.get("rx", 0.0) - fr0.get("rx", 0.0)) * w
                foot_l_yaw[f] = fl0.get("yaw", 0.0) + (fl1.get("yaw", 0.0) - fl0.get("yaw", 0.0)) * w
                foot_r_yaw[f] = fr0.get("yaw", 0.0) + (fr1.get("yaw", 0.0) - fr0.get("yaw", 0.0)) * w

    # 位相遅れ（運動連鎖: Forearm / Hand_R / Head 等のフォロー・オーバーラップ）
    if phase_lags:
        for b, lag_f in phase_lags.items():
            if b not in bone_euler or abs(lag_f) < 1e-4:
                continue
            orig = bone_euler[b].copy()
            shifted = np.empty_like(orig)
            for f in range(frames + 1):
                src = f - lag_f
                if loop:
                    src = src % frames
                else:
                    # 非ループでは両端の静止ポーズを保つため境界付近でラグをフェード
                    edge_fade = min(1.0, min(f, frames - f) / max(abs(lag_f) * 2.0, 1.0))
                    src = max(0.0, min(float(frames), f - lag_f * edge_fade))
                i0 = int(math.floor(src))
                i1 = min(frames, i0 + 1)
                frac = src - i0
                shifted[f] = orig[i0] * (1.0 - frac) + orig[i1] * frac
            if loop:
                shifted[frames] = shifted[0]
            bone_euler[b] = shifted

    # 脚IKの計算（use_ik時）
    if use_ik:
        for leg_b in ("Thigh_L", "Shin_L", "Foot_L", "Thigh_R", "Shin_R", "Foot_R"):
            bone_euler[leg_b] = np.zeros((frames + 1, 3), dtype=np.float64)
        for f in range(frames + 1):
            pe = tuple(bone_euler.get("Pelvis", np.zeros((frames + 1, 3)))[f])
            po = tuple(pelvis_off[f])
            legs = compute_stance_legs(
                pe, po,
                foot_l_target_y=float(foot_l_y[f]),
                foot_r_target_y=float(foot_r_y[f]),
                foot_l_z=float(foot_l_z[f]),
                foot_r_z=float(foot_r_z[f]),
                foot_l_rx=float(foot_l_rx[f]),
                foot_r_rx=float(foot_r_rx[f]),
                foot_l_yaw=float(foot_l_yaw[f]),
                foot_r_yaw=float(foot_r_yaw[f]),
            )
            for lb, val in legs.items():
                bone_euler[lb][f] = val

    # 密キー辞書へ変換
    tracks: Dict[str, List[dict]] = {}
    for b in BASE_BONE_NAMES:
        if b == "Root":
            continue
        if b not in bone_euler and b != "Pelvis":
            continue
        arr = bone_euler.get(b, np.zeros((frames + 1, 3)))
        tlist = []
        for f in range(frames + 1):
            entry = {
                "frame": f,
                "euler": [round(float(arr[f, 0]), 4), round(float(arr[f, 1]), 4), round(float(arr[f, 2]), 4)],
            }
            if b == "Pelvis":
                entry["offset"] = [round(float(pelvis_off[f, 0]), 4), round(float(pelvis_off[f, 1]), 4), round(float(pelvis_off[f, 2]), 4)]
            tlist.append(entry)
        tracks[b] = tlist

    return {
        "frames": frames,
        "loop": loop,
        "peak": peak,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    }


def apply_exact_ground_lock(clip: dict, ref_mod, bones: List[dict], foot_verts_vox: Dict[str, np.ndarray], allow_airborne: bool = False) -> dict:
    """FK実測で足最下点の床貫通や微小浮きをPelvis.offset[2]で厳密0.000に合わせる（非airborne用）。"""
    frames = clip["frames"]
    tracks_sampled = {bn: ref_mod.sample_track(keys, frames, 24) for bn, keys in clip["bones"].items()}
    piv = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in bones}

    for f in range(frames + 1):
        wpos, wrot = ref_mod.evaluate_fk_vox(bones, tracks_sampled, f)
        min_z = float("inf")
        for fname, verts in foot_verts_vox.items():
            rel = verts - piv[fname]
            qx, qy, qz, qw = wrot[fname]
            qvec = np.array([qx, qy, qz], dtype=np.float64)
            t = 2.0 * np.cross(qvec, rel)
            world = wpos[fname] + rel + qw * t + np.cross(qvec, t)
            min_z = min(min_z, float(world[:, 2].min()))
        if (not allow_airborne) or (min_z < 0.0):
            clip["bones"]["Pelvis"][f]["offset"][2] = round(clip["bones"]["Pelvis"][f]["offset"][2] - min_z, 4)

    if clip.get("loop"):
        clip["bones"]["Pelvis"][frames]["offset"] = list(clip["bones"]["Pelvis"][0]["offset"])
    return clip


def load_base4_and_merge(repo_root: Path, sword_clips: Dict[str, dict], description: str) -> dict:
    """正本 voxel_base3h_ref_animations.json の基本4クリップを一切変更せず継承し、剣士クリップを結合する。"""
    base_path = repo_root / "configs" / "voxel_base3h_ref_animations.json"
    base_cfg = json.loads(base_path.read_text(encoding="utf-8"))
    merged = {
        "schema_version": "1.0",
        "fps": 24,
        "description": description,
        "base_ref_inherited": ["Idle", "Walk", "Dash", "Jump"],
        "clips": {},
    }
    for cname in ("Idle", "Walk", "Dash", "Jump"):
        merged["clips"][cname] = copy.deepcopy(base_cfg["clips"][cname])
    for cname, cdata in sword_clips.items():
        merged["clips"][cname] = cdata
    return merged
