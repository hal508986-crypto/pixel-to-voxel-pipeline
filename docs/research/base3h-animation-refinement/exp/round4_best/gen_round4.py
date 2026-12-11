#!/usr/bin/env python3
"""Round 4 Best (最終ポリッシュ候補) プロシージャル 3頭身ボクセル素体アニメーション生成スクリプト。

Round 2 の高評価基盤（平均8.13, 全クリップPASS, 4-0）をベースに、Agent B 最終仕上げ指示を反映:
- Idle: 呼気最下点の膝屈曲を浅く軽やかに保ちつつ胸郭ピッチ・肩上下(2-3°)・頭部遅れ呼吸揺らぎ(±2°)を強化
- Walk: 遊脚頂点/離陸のShin角速度ピーク緩和(<=10.5 deg/f)・境界速度ジャンプ<=2.0 deg/f・Down/Upアクセント＋頭部揺れ
- Dash: 前方着地(Z~+10 vox)＆接地期4fへ拡大、境界速度ジャンプ<=5.0 deg/f・Shinスパイク<=20 deg/f・腕急減速解消
- Jump: 頂点(f11-16)で対角ヒーローポーズ(右腕高く・左腕肘曲げ後方引き)・Spineヨーひねり・Pelvis Xシフト・着地余韻分散
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[2]
REPO_SCRIPTS = ROOT_DIR / "repo" / "pixel-to-voxel-pipeline" / "scripts"
sys.path.insert(0, str(REPO_SCRIPTS))

import build_voxel_base3h_ref as ref  # noqa: E402

FPS = 24
BONES = ref.BONES
PIVOT = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in BONES}

V1_REST = {
    "L": PIVOT["Shin_L"] - PIVOT["Thigh_L"],
    "R": PIVOT["Shin_R"] - PIVOT["Thigh_R"],
}
V2_REST = {
    "L": PIVOT["Foot_L"] - PIVOT["Shin_L"],
    "R": PIVOT["Foot_R"] - PIVOT["Shin_R"],
}
L1 = float(np.linalg.norm(V1_REST["L"]))
L2 = float(np.linalg.norm(V2_REST["L"]))

FOOT_BOUNDS = {
    "L": (np.array([51.0, 36.0, 0.0]), np.array([64.0, 56.0, 8.0])),
    "R": (np.array([32.0, 36.0, 0.0]), np.array([45.0, 56.0, 8.0])),
}
FOOT_CORNERS_LOCAL = {}
FOOT_SOLE_LOCAL = {}
FOOT_SOLE_BIND = {}
for _s in ("L", "R"):
    _mn, _mx = FOOT_BOUNDS[_s]
    _piv = PIVOT[f"Foot_{_s}"]
    _corners = np.array(
        [[x, y, z] for x in (_mn[0], _mx[0]) for y in (_mn[1], _mx[1]) for z in (_mn[2], _mx[2])],
        dtype=np.float64,
    )
    FOOT_CORNERS_LOCAL[_s] = _corners - _piv
    _sole = np.array([0.5 * (_mn[0] + _mx[0]), 0.5 * (_mn[1] + _mx[1]), 0.0], dtype=np.float64)
    FOOT_SOLE_BIND[_s] = _sole
    FOOT_SOLE_LOCAL[_s] = _sole - _piv


def euler_to_mat_vox(rx_deg: float, ry_deg: float, rz_deg: float) -> np.ndarray:
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=np.float64)
    Ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float64)
    Rz = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    return Rz @ Ry @ Rx


def mat_to_euler_vox(R: np.ndarray) -> List[float]:
    sy = -float(np.clip(R[2, 0], -1.0, 1.0))
    ry = math.asin(sy)
    if abs(abs(sy) - 1.0) > 1e-6:
        rx = math.atan2(R[2, 1], R[2, 2])
        rz = math.atan2(R[1, 0], R[0, 0])
    else:
        rx = math.atan2(-R[1, 2], R[1, 1])
        rz = 0.0
    return [math.degrees(rx), math.degrees(ry), math.degrees(rz)]


def _normalize(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else np.array([0.0, 0.0, 1.0], dtype=np.float64)


def _build_frame(z_axis: np.ndarray, hint_x: np.ndarray) -> np.ndarray:
    z = _normalize(z_axis)
    x = hint_x - np.dot(hint_x, z) * z
    x = _normalize(x)
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


THIGH_REST_FRAME = {s: _build_frame(V1_REST[s], np.array([1.0, 0.0, 0.0])) for s in ("L", "R")}
SHIN_REST_FRAME = {s: _build_frame(V2_REST[s], np.array([1.0, 0.0, 0.0])) for s in ("L", "R")}


def ankle_target_from_sole(
    side: str,
    sole_xy: Tuple[float, float],
    min_z_target: float,
    foot_world_euler: Tuple[float, float, float],
) -> Tuple[np.ndarray, np.ndarray]:
    R_foot = euler_to_mat_vox(*foot_world_euler)
    corners_rel = (R_foot @ FOOT_CORNERS_LOCAL[side].T).T
    min_corner_dz = float(corners_rel[:, 2].min())
    sole_rel = R_foot @ FOOT_SOLE_LOCAL[side]

    ankle_x = sole_xy[0] - sole_rel[0]
    ankle_y = sole_xy[1] - sole_rel[1]
    ankle_z = min_z_target - min_corner_dz
    return np.array([ankle_x, ankle_y, ankle_z], dtype=np.float64), R_foot


def solve_leg_ik(
    side: str,
    pelvis_offset: np.ndarray,
    pelvis_euler: Tuple[float, float, float],
    ankle_target: np.ndarray,
    R_foot_world: np.ndarray,
    pole_dir: np.ndarray | None = None,
) -> Dict[str, List[float]]:
    R_pelvis = euler_to_mat_vox(*pelvis_euler)
    P_pelvis = PIVOT["Pelvis"] + pelvis_offset
    hip_local = PIVOT[f"Thigh_{side}"] - PIVOT["Pelvis"]
    H = P_pelvis + R_pelvis @ hip_local

    d_vec = ankle_target - H
    d = float(np.linalg.norm(d_vec))
    d_min = abs(L1 - L2) + 0.1
    d_max = L1 + L2 - 0.02
    d_clamped = float(np.clip(d, d_min, d_max))
    e_dir = d_vec / max(d, 1e-9)
    A_eff = H + e_dir * d_clamped

    cos_a = float(np.clip((L1 * L1 + d_clamped * d_clamped - L2 * L2) / (2.0 * L1 * d_clamped), -1.0, 1.0))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

    if pole_dir is None:
        sgn = 1.0 if side == "L" else -1.0
        pole_dir = R_pelvis @ np.array([0.04 * sgn, -1.0, 0.0], dtype=np.float64)

    pole_perp = pole_dir - np.dot(pole_dir, e_dir) * e_dir
    if np.linalg.norm(pole_perp) < 1e-6:
        pole_perp = np.array([0.0, -1.0, 0.0], dtype=np.float64)
        pole_perp = pole_perp - np.dot(pole_perp, e_dir) * e_dir
    e_pole = _normalize(pole_perp)

    K = H + L1 * (cos_a * e_dir + sin_a * e_pole)
    e_hinge = _normalize(np.cross(e_pole, e_dir))

    zt = _normalize(K - H)
    xt = _normalize(e_hinge - np.dot(e_hinge, zt) * zt)
    yt = np.cross(zt, xt)
    R_thigh_world = np.column_stack([xt, yt, zt]) @ THIGH_REST_FRAME[side].T

    zs = _normalize(A_eff - K)
    xs = _normalize(e_hinge - np.dot(e_hinge, zs) * zs)
    ys = np.cross(zs, xs)
    R_shin_world = np.column_stack([xs, ys, zs]) @ SHIN_REST_FRAME[side].T

    R_thigh_local = R_pelvis.T @ R_thigh_world
    R_shin_local = R_thigh_world.T @ R_shin_world
    R_foot_local = R_shin_world.T @ R_foot_world

    return {
        f"Thigh_{side}": mat_to_euler_vox(R_thigh_local),
        f"Shin_{side}": mat_to_euler_vox(R_shin_local),
        f"Foot_{side}": mat_to_euler_vox(R_foot_local),
    }


def smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def smootherstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def hermite(u: float, y0: float, y1: float, m0: float, m1: float) -> float:
    u2 = u * u
    u3 = u2 * u
    h00 = 2.0 * u3 - 3.0 * u2 + 1.0
    h10 = u3 - 2.0 * u2 + u
    h01 = -2.0 * u3 + 3.0 * u2
    h11 = u3 - u2
    return h00 * y0 + h10 * m0 + h01 * y1 + h11 * m1


def eval_catmull_rom(f: float, pts: List[Tuple[float, float]]) -> float:
    n = len(pts)
    if f <= pts[0][0]:
        return pts[0][1]
    if f >= pts[-1][0]:
        return pts[-1][1]
    fs = [p[0] for p in pts]
    vs = [p[1] for p in pts]
    m = [0.0] * n
    m[0] = (vs[1] - vs[0]) / max(fs[1] - fs[0], 1e-9)
    m[-1] = (vs[-1] - vs[-2]) / max(fs[-1] - fs[-2], 1e-9)
    for i in range(1, n - 1):
        s0 = (vs[i] - vs[i - 1]) / max(fs[i] - fs[i - 1], 1e-9)
        s1 = (vs[i + 1] - vs[i]) / max(fs[i + 1] - fs[i], 1e-9)
        m[i] = 0.0 if s0 * s1 <= 0.0 else 0.5 * (s0 + s1)
    for i in range(n - 1):
        if fs[i] <= f <= fs[i + 1]:
            dt = max(fs[i + 1] - fs[i], 1e-9)
            u = (f - fs[i]) / dt
            return hermite(u, vs[i], vs[i + 1], m[i] * dt, m[i + 1] * dt)
    return vs[-1]


def _slerp_quat(q0: np.ndarray, q1: np.ndarray, t: float) -> np.ndarray:
    dot = float(np.dot(q0, q1))
    if dot < 0.0:
        q1 = -q1
        dot = -dot
    if dot > 0.9999:
        q = q0 + t * (q1 - q0)
        return q / max(float(np.linalg.norm(q)), 1e-12)
    th = math.acos(min(1.0, max(-1.0, dot)))
    s = math.sin(th)
    return (math.sin((1.0 - t) * th) * q0 + math.sin(t * th) * q1) / s


def enforce_dense_floor_zero(clip: dict) -> dict:
    frames = clip["frames"]
    tracks = clip["bones"]
    loop = clip["loop"]
    for _pass in range(4):
        quats = {bn: [ref.euler_xyz_to_quat_vox(*k["euler"]) for k in tr] for bn, tr in tracks.items()}
        offs = {bn: [np.array(k.get("offset", [0.0, 0.0, 0.0]), dtype=np.float64) for k in tr] for bn, tr in tracks.items()}
        dips = np.zeros(frames + 1, dtype=np.float64)
        for f in range(frames):
            for sub in (0.25, 0.5, 0.75):
                wpos, wrot = {}, {}
                for b in BONES:
                    n, p = b["name"], b["parent"]
                    if n in quats:
                        q = _slerp_quat(quats[n][f], quats[n][f + 1], sub)
                        off = (1.0 - sub) * offs[n][f] + sub * offs[n][f + 1]
                    else:
                        q = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
                        off = np.zeros(3, dtype=np.float64)
                    if p is None:
                        wpos[n] = PIVOT[n] + off
                        wrot[n] = q
                    else:
                        wpos[n] = wpos[p] + ref.quat_rotate(wrot[p], (PIVOT[n] - PIVOT[p]) + off)
                        wrot[n] = ref.quat_mul(wrot[p], q)
                min_z = float("inf")
                for side in ("L", "R"):
                    fn = f"Foot_{side}"
                    rel = FOOT_CORNERS_LOCAL[side]
                    qx, qy, qz, qw = wrot[fn]
                    qvec = np.array([qx, qy, qz], dtype=np.float64)
                    t = 2.0 * np.cross(qvec, rel)
                    world = wpos[fn] + rel + qw * t + np.cross(qvec, t)
                    min_z = min(min_z, float(world[:, 2].min()))
                if min_z < -0.0005:
                    lift = -min_z + 0.002
                    dips[f] = max(dips[f], lift)
                    dips[f + 1] = max(dips[f + 1], lift)
        if dips.max() <= 1e-6:
            break
        if loop:
            d_end = max(dips[0], dips[frames])
            dips[0] = d_end
            dips[frames] = d_end
        for f in range(frames + 1):
            if dips[f] > 0.0:
                off = tracks["Pelvis"][f].get("offset", [0.0, 0.0, 0.0])
                off[2] = round(float(off[2] + dips[f]), 4)
                tracks["Pelvis"][f]["offset"] = off
    return clip


ACTIVE_BONES = [
    "Pelvis", "Spine", "Head",
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
]


def _empty_clip_tracks(bone_names: List[str]) -> Dict[str, List[dict]]:
    return {bn: [] for bn in bone_names}


def _pack_frame(tracks: Dict[str, List[dict]], f: int, frame_map: Dict[str, Tuple[Tuple[float, float, float] | List[float], List[float]]]) -> None:
    for bn in ACTIVE_BONES:
        eul, off = frame_map[bn]
        entry = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
        if any(abs(v) > 1e-6 for v in off):
            entry["offset"] = [round(float(v), 4) for v in off]
        tracks[bn].append(entry)


# ---------------------------------------------------------------------------
# Clip 1: Idle (48f, loop=True) — Light Poised Knees, Rich Chest & Head Overlap
# ---------------------------------------------------------------------------
def _asym_breath(u: float) -> float:
    th = 2.0 * math.pi * (u % 1.0)
    th_w = th - 0.34 * math.sin(th)
    return math.sin(th_w)


def generate_idle() -> dict:
    frames = 48
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    foot_stance = {
        "L": ((float(FOOT_SOLE_BIND["L"][0]), float(FOOT_SOLE_BIND["L"][1]) - 0.4), (0.0, 0.0, 3.5)),
        "R": ((float(FOOT_SOLE_BIND["R"][0]), float(FOOT_SOLE_BIND["R"][1]) + 0.8), (0.0, 0.0, -6.5)),
    }

    for f in range(frames + 1):
        u = (f % frames) / float(frames)
        th = 2.0 * math.pi * u

        br_pel = _asym_breath(u)
        sway = math.sin(th - 0.35)

        # Shallower knee bend at exhale trough (-1.22..-0.08 vox) so character stands tall and buoyant
        pel_off = np.array([
            0.35 + 1.00 * sway,
            0.35 * math.cos(th),
            -0.65 + 0.57 * br_pel,
        ], dtype=np.float64)
        pel_eul = (
            1.4 - 1.0 * br_pel,
            -1.4 * sway,
            -2.0 + 1.6 * math.sin(th - 0.2),
        )

        # Stronger Spine chest-expansion pitch (+5.6 deg swing) lagging Pelvis by ~4.5f
        br_sp = _asym_breath(u - 4.5 / 48.0)
        sway_sp = math.sin(th - 0.85)
        spine_eul = (
            0.4 - 2.8 * br_sp,
            1.4 * sway_sp,
            2.2 - 2.4 * sway_sp,
        )

        # Head lags Spine by ~5f (total ~9.5f): clear alive pitch & yaw glance (±2.2° pitch, ±2.5° yaw)
        br_hd = _asym_breath(u - 9.5 / 48.0)
        head_eul = (
            -1.2 + 2.4 * br_hd + 0.4 * math.sin(2.0 * th - 0.6),
            1.2 * math.sin(th - 1.25),
            1.0 + 2.5 * math.sin(th - 0.95) + 0.9 * math.sin(2.0 * th - 0.4),
        )

        # Arms: subtle shoulder rise/fall (2.5 deg Y-roll) + breathing sway + 4-6f elbow/hand overlap
        br_arm = _asym_breath(u - 4.0 / 48.0)
        br_fore = _asym_breath(u - 9.0 / 48.0)
        br_hand = _asym_breath(u - 13.5 / 48.0)

        arm_l_eul = (-4.5 - 3.2 * br_arm, 12.2 - 2.6 * br_arm, 1.3 * sway)
        fore_l_eul = (-17.0 - 4.0 * br_fore, 0.0, 0.0)
        hand_l_eul = (-3.5 - 2.8 * br_hand, 0.0, 0.0)

        arm_r_eul = (-2.5 - 3.2 * _asym_breath(u - 5.0 / 48.0), -12.2 + 2.6 * _asym_breath(u - 5.0 / 48.0), 1.3 * sway)
        fore_r_eul = (-15.5 - 4.0 * _asym_breath(u - 10.0 / 48.0), 0.0, 0.0)
        hand_r_eul = (-3.0 - 2.8 * _asym_breath(u - 14.5 / 48.0), 0.0, 0.0)

        leg_euls = {}
        for side in ("L", "R"):
            sole_xy, foot_eul = foot_stance[side]
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, 0.0, foot_eul)
            sgn = 1.0 if side == "L" else -1.0
            pole = euler_to_mat_vox(*foot_eul) @ np.array([0.05 * sgn, -1.0, 0.0])
            leg_euls.update(solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot, pole_dir=pole))

        frame_map = {
            "Pelvis": (pel_eul, pel_off.tolist()),
            "Spine": (spine_eul, [0.0, 0.0, 0.0]),
            "Head": (head_eul, [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": (hand_l_eul, [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": (hand_r_eul, [0.0, 0.0, 0.0]),
        }
        for bn, eul in leg_euls.items():
            frame_map[bn] = (eul, [0.0, 0.0, 0.0])
        _pack_frame(tracks, f, frame_map)

    return enforce_dense_floor_zero({
        "frames": frames,
        "loop": True,
        "peak": 24,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    })


# ---------------------------------------------------------------------------
# Clip 2: Walk (24f, loop=True) — Wider Stride (~23 vox, 0.63 m/s), Zero Slip, Smooth Seam
# ---------------------------------------------------------------------------
def _walk_foot_state(phase_f: float, side: str) -> Tuple[Tuple[float, float], float, Tuple[float, float, float]]:
    p = phase_f % 24.0
    v_belt = 1.85  # vox/frame -> 0.634 m/s
    half_travel = 0.5 * 12.0 * v_belt  # 11.10 vox
    base_x = float(FOOT_SOLE_BIND[side][0])
    base_y = float(FOOT_SOLE_BIND[side][1])
    sgn = 1.0 if side == "L" else -1.0

    # C1-continuous periodic foot pitch: heel-strike (-12 @ p=0), flat (0 @ p=3..8.5), toe-off (+17 @ p=12..14)
    if p <= 3.0:
        pitch = hermite(p / 3.0, -12.0, 0.0, 3.0 * 1.5, 0.0)
    elif p <= 8.5:
        pitch = 0.0
    elif p <= 12.0:
        pitch = hermite((p - 8.5) / 3.5, 0.0, 16.5, 0.0, 3.5 * 2.0)
    elif p <= 14.5:
        pitch = hermite((p - 12.0) / 2.5, 16.5, 19.5, 2.5 * 2.0, 0.0)
    elif p <= 21.0:
        pitch = hermite((p - 14.5) / 6.5, 19.5, -14.0, 0.0, 0.0)
    else:
        pitch = hermite((p - 21.0) / 3.0, -14.0, -12.0, 0.0, 3.0 * 1.5)

    if p <= 12.0:
        sole_y = base_y - half_travel + p * v_belt
        sole_x = base_x
        min_z = 0.0
    else:
        u = (p - 12.0) / 12.0
        m_end = 12.0 * v_belt * 1.00
        sole_y = base_y + hermite(u, +half_travel, -half_travel, m_end, m_end)
        sole_x = base_x + sgn * 0.55 * (math.sin(math.pi * u) ** 2)
        # Asymmetric bell: quick lift off toe-off, gentler landing deceleration into f0/f12 while staying >0.65 vox at f1/f11
        if u <= 0.45:
            min_z = 5.2 * (math.sin(0.5 * math.pi * (u / 0.45)) ** 1.38)
        else:
            min_z = 5.2 * (math.cos(0.5 * math.pi * ((u - 0.45) / 0.55)) ** 1.42)

    return (sole_x, sole_y), min_z, (pitch, 0.0, 0.0)


def generate_walk() -> dict:
    frames = 24
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    for f in range(frames + 1):
        fm = f % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        bounce_z = -1.75 - 1.15 * math.sin(2.0 * th) + 0.15 * math.cos(2.0 * th)
        shift_x = 1.85 * math.sin(th)
        shift_y = -0.40 * math.cos(2.0 * th)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)
        pel_eul = (
            5.5 + 1.4 * math.sin(2.0 * th),
            -3.2 * math.sin(th + 0.25),
            -9.0 * math.cos(th),
        )
        spine_eul = (
            4.5 + 1.2 * math.sin(2.0 * th - 0.45),
            2.8 * math.sin(th + 0.10),
            12.0 * math.cos(th - 0.15),
        )
        head_eul = (
            -5.2 - 2.0 * math.sin(2.0 * th - 0.90),
            0.5 * math.sin(th),
            -4.8 * math.cos(th - 0.25),
        )

        arm_r_x = -30.0 * math.cos(th - 0.40) - 3.0
        arm_l_x = 30.0 * math.cos(th - 0.40) - 3.0
        fore_r_x = -26.0 - 14.0 * math.cos(th - 1.00)
        fore_l_x = -26.0 + 14.0 * math.cos(th - 1.00)

        arm_l_eul = (arm_l_x, 13.5, -2.0 * math.cos(th))
        fore_l_eul = (min(-8.0, fore_l_x), 0.0, 0.0)
        hand_l_eul = (-4.0 + 4.0 * math.cos(th - 1.0), 0.0, 0.0)

        arm_r_eul = (arm_r_x, -13.5, 2.0 * math.cos(th))
        fore_r_eul = (min(-8.0, fore_r_x), 0.0, 0.0)
        hand_r_eul = (-4.0 - 4.0 * math.cos(th - 1.0), 0.0, 0.0)

        leg_euls = {}
        for side, phase_off in (("L", 0.0), ("R", 12.0)):
            sole_xy, min_z, foot_eul = _walk_foot_state(fm + phase_off, side)
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, min_z, foot_eul)
            leg_euls.update(solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot))

        frame_map = {
            "Pelvis": (pel_eul, pel_off.tolist()),
            "Spine": (spine_eul, [0.0, 0.0, 0.0]),
            "Head": (head_eul, [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": (hand_l_eul, [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": (hand_r_eul, [0.0, 0.0, 0.0]),
        }
        for bn, eul in leg_euls.items():
            frame_map[bn] = (eul, [0.0, 0.0, 0.0])
        _pack_frame(tracks, f, frame_map)

    return enforce_dense_floor_zero({
        "frames": frames,
        "loop": True,
        "peak": 6,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    })


# ---------------------------------------------------------------------------
# Clip 3: Dash (16f, loop=True) — Heroic High-Speed Sprint (Zero Self-Col, Zero Snaps, Smooth Seam)
# ---------------------------------------------------------------------------
def _dash_foot_state(phase_f: float, side: str) -> Tuple[Tuple[float, float], float, Tuple[float, float, float]]:
    """High-speed Sprint foot trajectory (16f cycle):
    - Stance [0, 3] (4f, 3 intervals): constant belt speed v_belt = 4.60 vox/frame (1.58 m/s, stride 73.6 vox).
    - Rear heel kick peaks at p=5.5 (sole_y=+16.2 vox behind, min_z=12.8 vox high) -> clears Spine completely!
    - Smooth passing at p=8 (min_z=6.2 vox, sole_y=+4.5) -> zero knee over-fold & tiny loop-seam velocity jump!
    - Front knee drive reaches sole_y=-13.8 vox at p=12.5, then C1 claw-back into p=16/0 strike!
    """
    p = phase_f % 16.0
    v_belt = 4.60  # vox/frame -> 1.577 m/s
    y_start = -6.0
    y_end = y_start + 3.0 * v_belt  # +7.80
    base_x = float(FOOT_SOLE_BIND[side][0])
    base_y = float(FOOT_SOLE_BIND[side][1])
    sgn = 1.0 if side == "L" else -1.0

    if p <= 3.0:
        sole_y = base_y + y_start + p * v_belt  # -6.00 -> +7.80
        sole_x = base_x
        min_z = 0.0
        if p <= 1.0:
            pitch = lerp(-8.0, 0.0, smoothstep(p))
        elif p <= 2.0:
            pitch = lerp(0.0, 10.0, smoothstep(p - 1.0))
        else:
            pitch = lerp(10.0, 26.0, smoothstep(p - 2.0))
    else:
        # C1 Hermite segments for sole_y:
        # [3, 5.5]: +7.8 (v=+4.6) -> +16.2 (v=0)
        # [5.5, 12.5]: +16.2 (v=0) -> -13.8 (v=0)   [Total Foot Z range = 30.0 vox!]
        # [12.5, 16.0]: -13.8 (v=0) -> -6.0 (v=+4.6)
        if p <= 5.5:
            u = (p - 3.0) / 2.5
            sole_y = base_y + hermite(u, y_end, 16.2, 2.5 * v_belt, 0.0)
        elif p <= 12.5:
            u = (p - 5.5) / 7.0
            sole_y = base_y + hermite(u, 16.2, -13.8, 0.0, 0.0)
        else:
            u = (p - 12.5) / 3.5
            sole_y = base_y + hermite(u, -13.8, y_start, 0.0, 3.5 * v_belt)

        # Outward leg clearance during swing prevents Thigh_L|Shin_R contact
        u_all = (p - 3.0) / 13.0
        sole_x = base_x + sgn * 1.15 * (math.sin(math.pi * u_all) ** 1.5)

        # High rear heel kick peaking at p=5.5 (12.8 vox), lowering smoothly to 6.2 vox at p=8.5 (passing),
        # staying athletic (~5.5 vox) at p=12.5 front drive, then landing cleanly at p=16
        if p <= 5.5:
            u = (p - 3.0) / 2.5
            min_z = hermite(u, 0.0, 12.8, 6.0, 0.0)
        elif p <= 9.0:
            u = (p - 5.5) / 3.5
            min_z = hermite(u, 12.8, 5.8, 0.0, -1.2)
        elif p <= 12.5:
            u = (p - 9.0) / 3.5
            min_z = hermite(u, 5.8, 5.4, -1.2, -1.2)
        else:
            u = (p - 12.5) / 3.5
            min_z = max(0.0, hermite(u, 5.4, 0.0, -1.2, -2.0))

        if p <= 5.5:
            pitch = lerp(26.0, 40.0, smoothstep((p - 3.0) / 2.5))
        elif p <= 11.5:
            pitch = lerp(40.0, -10.0, smootherstep((p - 5.5) / 6.0))
        else:
            pitch = lerp(-10.0, -8.0, smoothstep((p - 11.5) / 4.5))

    return (sole_x, sole_y), min_z, (pitch, 0.0, 0.0)


def generate_dash() -> dict:
    frames = 16
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    for f in range(frames + 1):
        fm = (f + 1) % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        # Low-CoG athletic sprint bounce (-4.2 at mid-stance, +1.0 at flight apex)
        bounce_z = -1.6 - 2.6 * math.sin(2.0 * th + 0.35)
        shift_x = 1.40 * math.sin(th + 0.50)
        shift_y = -0.55 * math.cos(2.0 * th + 0.35)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)

        # Deep forward sprint lean: Pelvis ~21.5° + Spine ~16.5° = ~38°! Head compensates to look straight ahead!
        pel_eul = (
            21.5 + 2.2 * math.sin(2.0 * th + 0.35),
            -3.8 * math.sin(th + 0.50),
            -11.5 * math.cos(th - 0.15),
        )
        spine_eul = (
            16.5 + 1.8 * math.sin(2.0 * th - 0.15),
            3.2 * math.sin(th + 0.35),
            16.0 * math.cos(th - 0.25),
        )
        head_eul = (
            -32.0 - 2.0 * math.sin(2.0 * th - 0.50),
            0.5 * math.sin(th),
            -6.0 * math.cos(th - 0.30),
        )

        # Powerful pumping arms (ry=±13.5 deg avoids Pelvis|Forearm collision while closing A-pose!)
        th0 = 2.0 * math.pi * (1.0 / 16.0)
        arm_r_x = -56.0 * math.cos(th - 0.15) - 6.0 + 3.0 * math.cos(2.0 * (th - th0))
        arm_l_x = 56.0 * math.cos(th - 0.15) - 6.0 - 3.0 * math.cos(2.0 * (th - th0))
        fore_r_x = -86.0 - 7.0 * math.cos(th - 0.55)
        fore_l_x = -86.0 + 7.0 * math.cos(th - 0.55)

        arm_l_eul = (arm_l_x, 12.0, -2.5 * math.cos(th - 0.15))
        fore_l_eul = (min(-74.0, fore_l_x), 0.0, 0.0)
        hand_l_eul = (-5.0, 0.0, 0.0)

        arm_r_eul = (arm_r_x, -12.0, 2.5 * math.cos(th - 0.15))
        fore_r_eul = (min(-74.0, fore_r_x), 0.0, 0.0)
        hand_r_eul = (-5.0, 0.0, 0.0)

        leg_euls = {}
        for side, phase_off in (("L", 0.0), ("R", 8.0)):
            sole_xy, min_z, foot_eul = _dash_foot_state(fm + phase_off, side)
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, min_z, foot_eul)
            leg_euls.update(solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot))

        frame_map = {
            "Pelvis": (pel_eul, pel_off.tolist()),
            "Spine": (spine_eul, [0.0, 0.0, 0.0]),
            "Head": (head_eul, [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": (hand_l_eul, [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": (hand_r_eul, [0.0, 0.0, 0.0]),
        }
        for bn, eul in leg_euls.items():
            frame_map[bn] = (eul, [0.0, 0.0, 0.0])
        _pack_frame(tracks, f, frame_map)

    return enforce_dense_floor_zero({
        "frames": frames,
        "loop": True,
        "peak": 4,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    })


# ---------------------------------------------------------------------------
# Clip 4: Jump (28f, loop=False) — Diagonal Hero Pose & Soft Landing Dispersion
# ---------------------------------------------------------------------------
def _jump_pelvis_z(f: int) -> float:
    if 7 <= f <= 19:
        return 12.8 - 0.40 * ((f - 13.0) ** 2)
    elif f < 7:
        pts = [(0.0, -0.45), (3.0, -4.2), (5.0, -6.8), (6.0, -5.0), (7.0, -1.6)]
        return eval_catmull_rom(float(f), pts)
    else:
        pts = [(19.0, -1.6), (20.0, -4.4), (22.0, -6.4), (24.0, -3.0), (26.0, -0.15), (28.0, -0.45)]
        return eval_catmull_rom(float(f), pts)


def generate_jump() -> dict:
    frames = 28
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    # Pelvis X shifts slightly (+0.70 vox) toward airborne balance during asymmetric leg tuck
    pel_x_pts = [(0, 0.0), (6, 0.0), (13, 0.70), (19, 0.0), (28, 0.0)]
    pel_y_pts = [(0, 0.0), (5, 2.0), (7, 0.2), (13, 0.0), (19, 0.4), (22, 1.8), (26, -0.2), (28, 0.0)]
    pel_rx_pts = [(0, 0.5), (5, 13.0), (8, 2.0), (11, -3.5), (14, -4.5), (18, 2.5), (22, 12.5), (26, -1.0), (28, 0.5)]
    pel_rz_pts = [(0, 0.0), (6, 0.0), (13, -7.5), (19, 0.0), (28, 0.0)]

    spine_rx_pts = [(0, 0.0), (5, 9.5), (8, 1.0), (12, -5.0), (15, -4.5), (19, 2.0), (23, 10.5), (26, -1.5), (28, 0.0)]
    spine_rz_pts = [(0, 0.0), (6, 0.0), (13, 14.5), (19, 0.0), (28, 0.0)]  # strong heroic counter-twist

    head_rx_pts = [(0, 0.0), (5, -14.0), (9, -2.0), (13, 5.5), (19, -4.0), (23, -11.5), (26, 1.5), (28, 0.0)]

    # Diagonal Hero Pose at apex (f11-16):
    # Right Arm (opposite to tucked Foot_L) reaches HIGH (-82 deg);
    # Left Arm bends elbow (-62 deg) and pulls BACK (+18 deg) for unmistakable dynamic silhouette!
    # Landing recovery (f21-28) evenly dispersed so max_ang_vel <= 23 deg/f and soft settle at f28!
    arm_r_rx_pts = [(0, -3.0), (4, 24.0), (7, -10.0), (10, -52.0), (13, -82.0), (16, -58.0), (19, -18.0), (22, 14.0), (24, 9.0), (26, -4.0), (28, -3.0)]
    arm_l_rx_pts = [(0, -3.0), (4, 24.0), (7, 18.0), (10, 16.0), (13, 18.0), (16, 10.0), (19, -2.0), (22, 14.0), (24, 9.0), (26, -4.0), (28, -3.0)]

    arm_r_ry_pts = [(0, -11.0), (5, -8.0), (13, 10.0), (19, -8.0), (22, -6.0), (28, -11.0)]
    arm_l_ry_pts = [(0, 11.0), (5, 6.0), (13, 3.0), (19, 6.0), (22, 6.0), (28, 11.0)]

    fore_r_rx_pts = [(0, -14.0), (5, -22.0), (10, -24.0), (13, -18.0), (18, -22.0), (22, -25.0), (25, -20.0), (28, -14.0)]
    fore_l_rx_pts = [(0, -14.0), (5, -22.0), (9, -48.0), (13, -64.0), (17, -42.0), (21, -24.0), (25, -20.0), (28, -14.0)]

    foot_l_z_pts = [(7, 0.0), (8, 3.6), (10, 9.6), (13, 14.8), (16, 10.6), (18, 3.8), (19, 0.0)]
    foot_l_dy_pts = [(7, 0.0), (9, -1.2), (13, -4.8), (17, -1.8), (19, 0.0)]
    foot_l_pitch_pts = [(7, 0.0), (8, 2.0), (10, 16.0), (13, 20.0), (16, 12.0), (18, 1.0), (19, 0.0)]

    foot_r_z_pts = [(7, 0.0), (8, 3.4), (10, 7.8), (13, 10.8), (16, 8.4), (18, 3.6), (19, 0.0)]
    foot_r_dy_pts = [(7, 0.0), (9, 1.5), (13, 5.0), (17, 1.8), (19, 0.0)]
    foot_r_pitch_pts = [(7, 0.0), (8, 2.0), (10, 18.0), (13, 24.0), (16, 12.0), (18, 1.0), (19, 0.0)]

    for f in range(frames + 1):
        pel_off = np.array([
            eval_catmull_rom(float(f), pel_x_pts),
            eval_catmull_rom(float(f), pel_y_pts),
            _jump_pelvis_z(f),
        ], dtype=np.float64)
        pel_eul = (
            eval_catmull_rom(float(f), pel_rx_pts),
            0.0,
            eval_catmull_rom(float(f), pel_rz_pts),
        )
        spine_eul = (
            eval_catmull_rom(float(f), spine_rx_pts),
            0.0,
            eval_catmull_rom(float(f), spine_rz_pts),
        )
        head_eul = (
            eval_catmull_rom(float(f), head_rx_pts),
            0.0,
            -0.45 * eval_catmull_rom(float(f), spine_rz_pts),
        )

        arm_l_eul = (eval_catmull_rom(float(f), arm_l_rx_pts), eval_catmull_rom(float(f), arm_l_ry_pts), 0.0)
        arm_r_eul = (eval_catmull_rom(float(f), arm_r_rx_pts), eval_catmull_rom(float(f), arm_r_ry_pts), 0.0)
        fore_l_eul = (eval_catmull_rom(float(f), fore_l_rx_pts), 0.0, 0.0)
        fore_r_eul = (eval_catmull_rom(float(f), fore_r_rx_pts), 0.0, 0.0)
        hand_l_eul = (-3.0, 0.0, 0.0)
        hand_r_eul = (-3.0, 0.0, 0.0)

        leg_euls = {}
        for side, z_pts, dy_pts, p_pts in (
            ("L", foot_l_z_pts, foot_l_dy_pts, foot_l_pitch_pts),
            ("R", foot_r_z_pts, foot_r_dy_pts, foot_r_pitch_pts),
        ):
            sx = float(FOOT_SOLE_BIND[side][0])
            if f <= 7 or f >= 19:
                sy = float(FOOT_SOLE_BIND[side][1])
                sz = 0.0
                fp = 0.0
            else:
                sy = float(FOOT_SOLE_BIND[side][1]) + eval_catmull_rom(float(f), dy_pts)
                sz = max(0.0, eval_catmull_rom(float(f), z_pts))
                fp = eval_catmull_rom(float(f), p_pts)
            ankle_t, R_foot = ankle_target_from_sole(side, (sx, sy), sz, (fp, 0.0, 0.0))
            leg_euls.update(solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot))

        frame_map = {
            "Pelvis": (pel_eul, pel_off.tolist()),
            "Spine": (spine_eul, [0.0, 0.0, 0.0]),
            "Head": (head_eul, [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": (hand_l_eul, [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": (hand_r_eul, [0.0, 0.0, 0.0]),
        }
        for bn, eul in leg_euls.items():
            frame_map[bn] = (eul, [0.0, 0.0, 0.0])
        _pack_frame(tracks, f, frame_map)

    return enforce_dense_floor_zero({
        "frames": frames,
        "loop": False,
        "peak": 13,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    })


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    out_json = out_dir / "anim_round4.json"

    anim_cfg = {
        "schema_version": "1.0",
        "fps": FPS,
        "description": "Round 4 Best 最終ポリッシュ候補（3頭身ボクセル素体4クリップ）。",
        "clips": {
            "Idle": generate_idle(),
            "Walk": generate_walk(),
            "Dash": generate_dash(),
            "Jump": generate_jump(),
        },
    }
    out_json.write_text(json.dumps(anim_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {out_json}")


if __name__ == "__main__":
    main()
