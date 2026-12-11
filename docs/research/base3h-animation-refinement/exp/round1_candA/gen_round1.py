#!/usr/bin/env python3
"""Round 1 (Candidate A) プロシージャル 3頭身ボクセル素体アニメーション生成スクリプト。

解析的 2ボーン脚IK（Analytical 2-Bone Leg IK）と仮想ベルト定速接地を用いて、
`voxel_base3h_ref` の 4クリップ（Idle / Walk / Dash / Jump, 24fps）の全フレームデータを生成する。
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

# Exact leg geometry in voxel space (X=left+, Y=back+/front-, Z=up+)
V1_REST = {
    "L": PIVOT["Shin_L"] - PIVOT["Thigh_L"],  # [+1.0, 0.0, -12.0]
    "R": PIVOT["Shin_R"] - PIVOT["Thigh_R"],  # [-1.0, 0.0, -12.0]
}
V2_REST = {
    "L": PIVOT["Foot_L"] - PIVOT["Shin_L"],   # [0.0, 0.0, -14.0]
    "R": PIVOT["Foot_R"] - PIVOT["Shin_R"],   # [0.0, 0.0, -14.0]
}
L1 = float(np.linalg.norm(V1_REST["L"]))  # 12.041594578792296
L2 = float(np.linalg.norm(V2_REST["L"]))  # 14.0

# Foot bounding box corners & sole center in bind pose (voxel space)
# Foot_L: x in [51, 64], y in [36, 56], z in [0, 8] -> pivot [56.5, 48.0, 8.0]
# Foot_R: x in [32, 45], y in [36, 56], z in [0, 8] -> pivot [39.5, 48.0, 8.0]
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
    # Exact sole center in bind pose (matches exp_audit.py bottom vertices mean)
    _sole = np.array([0.5 * (_mn[0] + _mx[0]), 0.5 * (_mn[1] + _mx[1]), 0.0], dtype=np.float64)
    FOOT_SOLE_BIND[_s] = _sole
    FOOT_SOLE_LOCAL[_s] = _sole - _piv


# ---------------------------------------------------------------------------
# Rotation math matching build_voxel_base3h_ref.euler_xyz_to_quat_vox
# (Intrinsic ZYX / Extrinsic XYZ: R = Rz(rz) @ Ry(ry) @ Rx(rx))
# ---------------------------------------------------------------------------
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


THIGH_REST_FRAME = {
    s: _build_frame(V1_REST[s], np.array([1.0, 0.0, 0.0])) for s in ("L", "R")
}
SHIN_REST_FRAME = {
    s: _build_frame(V2_REST[s], np.array([1.0, 0.0, 0.0])) for s in ("L", "R")
}


# ---------------------------------------------------------------------------
# Analytical 2-Bone Leg IK Solver
# ---------------------------------------------------------------------------
def ankle_target_from_sole(
    side: str,
    sole_xy: Tuple[float, float],
    min_z_target: float,
    foot_world_euler: Tuple[float, float, float],
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute exact ankle world position and R_foot_world so that:
    - The foot's sole center sits at world (sole_xy[0], sole_xy[1])
    - The lowest vertex of the foot sits at world Z == min_z_target
    """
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
    """Exact 3D analytical 2-bone IK for Thigh -> Shin -> Foot."""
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


def eval_piecewise(f: float, pts: List[Tuple[float, float, str]]) -> float:
    if f <= pts[0][0]:
        return pts[0][1]
    if f >= pts[-1][0]:
        return pts[-1][1]
    for (f0, v0, _), (f1, v1, mode) in zip(pts, pts[1:]):
        if f0 <= f <= f1:
            u = (f - f0) / max(f1 - f0, 1e-9)
            if mode == "linear":
                w = u
            elif mode == "smooth":
                w = smoothstep(u)
            elif mode == "smoother":
                w = smootherstep(u)
            elif mode == "ease_in":
                w = u * u
            elif mode == "ease_out":
                w = 1.0 - (1.0 - u) * (1.0 - u)
            elif mode == "cubic_in":
                w = u * u * u
            elif mode == "cubic_out":
                w = 1.0 - (1.0 - u) ** 3
            else:
                w = smoothstep(u)
            return lerp(v0, v1, w)
    return pts[-1][1]


ACTIVE_BONES = [
    "Pelvis", "Spine", "Head",
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
]


def _empty_clip_tracks(bone_names: List[str]) -> Dict[str, List[dict]]:
    return {bn: [] for bn in bone_names}


# ---------------------------------------------------------------------------
# Clip 1: Idle (48f, loop=True)
# ---------------------------------------------------------------------------
def generate_idle() -> dict:
    frames = 48
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    for f in range(frames + 1):
        u = (f % frames) / float(frames)
        th = 2.0 * math.pi * u

        breath = math.sin(th)
        sway = math.sin(th - 0.45)
        sway2 = math.sin(2.0 * th - 0.3)

        # Tall, poised stance with subtle relaxed knee softness (-0.40..-0.95 vox)
        pel_off = np.array([
            0.90 * sway,
            0.30 * math.cos(th),
            -0.65 - 0.30 * breath,
        ], dtype=np.float64)
        pel_eul = (
            1.2 + 0.7 * breath,
            -1.2 * sway,
            1.6 * math.sin(th - 0.25),
        )

        # Spine breathing expansion with lag
        sp_breath = math.sin(th - 0.55)
        sp_sway = math.sin(th - 0.85)
        spine_eul = (
            -0.4 - 1.5 * sp_breath,
            1.0 * sp_sway,
            -2.0 * sp_sway,
        )

        # Head stabilizes + subtle alive glance
        hd_lag = math.sin(th - 1.15)
        head_eul = (
            -0.6 + 1.1 * hd_lag,
            0.7 * math.sin(th - 1.0),
            2.6 * math.sin(th - 0.75) + 0.6 * sway2,
        )

        # Arms: relaxed inward from A-pose, gentle breathing sway + elbow lag
        arm_l_eul = (
            -2.5 - 2.2 * math.sin(th - 0.6),
            7.5 + 1.5 * math.sin(th - 0.5),
            0.8 * sway,
        )
        fore_l_eul = (-11.0 - 3.2 * math.sin(th - 1.1), 0.0, 0.0)
        hand_l_eul = (-2.0 - 1.5 * math.sin(th - 1.5), 0.0, 0.0)

        arm_r_eul = (
            -2.5 - 2.2 * math.sin(th - 0.6 + 0.15),
            -7.5 - 1.5 * math.sin(th - 0.5 + 0.15),
            0.8 * sway,
        )
        fore_r_eul = (-11.0 - 3.2 * math.sin(th - 1.1 + 0.15), 0.0, 0.0)
        hand_r_eul = (-2.0 - 1.5 * math.sin(th - 1.5 + 0.15), 0.0, 0.0)

        leg_euls = {}
        for side in ("L", "R"):
            sole_xy = (float(FOOT_SOLE_BIND[side][0]), float(FOOT_SOLE_BIND[side][1]))
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, 0.0, (0.0, 0.0, 0.0))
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

        for bn in ACTIVE_BONES:
            eul, off = frame_map[bn]
            entry = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
            if any(abs(v) > 1e-6 for v in off):
                entry["offset"] = [round(float(v), 4) for v in off]
            tracks[bn].append(entry)

    return {
        "frames": frames,
        "loop": True,
        "peak": 24,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    }


# ---------------------------------------------------------------------------
# Clip 2: Walk (24f, loop=True) — Virtual Belt Zero-Slip 2-Bone IK
# ---------------------------------------------------------------------------
def _walk_foot_state(phase_f: float, side: str) -> Tuple[Tuple[float, float], float, Tuple[float, float, float]]:
    p = phase_f % 24.0
    v_belt = 1.45  # vox/frame backward (+Y) -> 34.8 vox stride = 0.497 m/s
    half_travel = 0.5 * 12.0 * v_belt  # 8.70 vox
    base_x = float(FOOT_SOLE_BIND[side][0])
    base_y = float(FOOT_SOLE_BIND[side][1])
    sgn = 1.0 if side == "L" else -1.0

    if p <= 12.0:
        sole_y = base_y - half_travel + p * v_belt
        sole_x = base_x
        min_z = 0.0
        if p <= 2.0:
            pitch = lerp(-6.5, 0.0, smoothstep(p / 2.0))
        elif p <= 9.5:
            pitch = 0.0
        else:
            pitch = lerp(0.0, 13.0, smoothstep((p - 9.5) / 2.5))
    else:
        u = (p - 12.0) / 12.0
        sole_y = base_y + half_travel - 2.0 * half_travel * smootherstep(u)
        sole_x = base_x + sgn * 0.45 * math.sin(math.pi * u)
        min_z = 4.5 * (math.sin(math.pi * u) ** 1.35)
        if u <= 0.22:
            pitch = lerp(13.0, 16.5, smoothstep(u / 0.22))
        elif u <= 0.62:
            pitch = lerp(16.5, -5.0, smoothstep((u - 0.22) / 0.40))
        else:
            pitch = lerp(-5.0, -6.5, smoothstep((u - 0.62) / 0.38))

    return (sole_x, sole_y), min_z, (pitch, 0.0, 0.0)


def generate_walk() -> dict:
    frames = 24
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    for f in range(frames + 1):
        fm = f % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        # Crisp 2-cycle vertical bounce: down at f3/f15 (-2.6), high at f8/f20 (-0.5)
        bounce_z = -1.55 - 1.05 * math.sin(2.0 * th) + 0.15 * math.cos(2.0 * th)
        shift_x = 1.65 * math.sin(th)
        shift_y = -0.35 * math.cos(2.0 * th)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)
        pel_eul = (
            4.8 + 1.2 * math.sin(2.0 * th),
            -2.6 * math.sin(th + 0.25),
            -7.5 * math.cos(th),
        )
        spine_eul = (
            3.8 + 1.0 * math.sin(2.0 * th - 0.45),
            2.2 * math.sin(th + 0.1),
            9.5 * math.cos(th - 0.15),
        )
        head_eul = (
            -4.2 - 1.4 * math.sin(2.0 * th - 0.85),
            0.4 * math.sin(th),
            -4.0 * math.cos(th - 0.25),
        )

        arm_r_x = -25.0 * math.cos(th) - 2.0
        arm_l_x = 25.0 * math.cos(th) - 2.0
        fore_r_x = -22.0 - 13.0 * math.cos(th - 0.55)
        fore_l_x = -22.0 + 13.0 * math.cos(th - 0.55)

        arm_l_eul = (arm_l_x, 8.5, -2.5 * math.cos(th))
        fore_l_eul = (min(-6.0, fore_l_x), 0.0, 0.0)
        hand_l_eul = (-3.0 + 3.0 * math.cos(th - 0.9), 0.0, 0.0)

        arm_r_eul = (arm_r_x, -8.5, 2.5 * math.cos(th))
        fore_r_eul = (min(-6.0, fore_r_x), 0.0, 0.0)
        hand_r_eul = (-3.0 - 3.0 * math.cos(th - 0.9), 0.0, 0.0)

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

        for bn in ACTIVE_BONES:
            eul, off = frame_map[bn]
            entry = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
            if any(abs(v) > 1e-6 for v in off):
                entry["offset"] = [round(float(v), 4) for v in off]
            tracks[bn].append(entry)

    return {
        "frames": frames,
        "loop": True,
        "peak": 6,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    }


# ---------------------------------------------------------------------------
# Clip 3: Dash (16f, loop=True) — Sprint with Flight Phase & Constant Belt Push
# ---------------------------------------------------------------------------
def _dash_foot_state(phase_f: float, side: str) -> Tuple[Tuple[float, float], float, Tuple[float, float, float]]:
    p = phase_f % 16.0
    v_belt = 3.20  # vox/frame -> 1.097 m/s, stride 51.2 vox = 0.731 m
    y_start = -5.8
    base_x = float(FOOT_SOLE_BIND[side][0])
    base_y = float(FOOT_SOLE_BIND[side][1])
    sgn = 1.0 if side == "L" else -1.0

    if p <= 4.0:
        sole_y = base_y + y_start + p * v_belt  # -5.8 -> +7.0
        sole_x = base_x
        min_z = 0.0
        if p <= 1.0:
            pitch = lerp(-5.0, 0.0, smoothstep(p))
        elif p <= 2.5:
            pitch = lerp(0.0, 5.0, smoothstep((p - 1.0) / 1.5))
        else:
            pitch = lerp(5.0, 22.0, smoothstep((p - 2.5) / 1.5))
    else:
        u = (p - 4.0) / 12.0
        y_end = y_start + 4.0 * v_belt  # +7.0
        if u <= 0.18:
            t = u / 0.18
            sole_y = base_y + lerp(y_end, y_end + 3.8, 1.0 - (1.0 - t) ** 2)
        elif u <= 0.80:
            t = (u - 0.18) / 0.62
            sole_y = base_y + lerp(y_end + 3.8, y_start - 2.4, smootherstep(t))
        else:
            t = (u - 0.80) / 0.20
            sole_y = base_y + lerp(y_start - 2.4, y_start, smoothstep(t))

        sole_x = base_x + sgn * 0.6 * math.sin(math.pi * u)

        # Clean athletic lift peaking at 8.2 vox (prevents excessive knee folding while keeping clear flight)
        if u <= 0.45:
            t = u / 0.45
            min_z = 8.2 * (math.sin(0.5 * math.pi * t) ** 1.1)
        else:
            t = (u - 0.45) / 0.55
            min_z = 8.2 * (math.cos(0.5 * math.pi * t) ** 1.3)

        if u <= 0.25:
            pitch = lerp(22.0, 26.0, smoothstep(u / 0.25))
        elif u <= 0.72:
            pitch = lerp(26.0, -8.0, smoothstep((u - 0.25) / 0.47))
        else:
            pitch = lerp(-8.0, -5.0, smoothstep((u - 0.72) / 0.28))

    return (sole_x, sole_y), min_z, (pitch, 0.0, 0.0)


def generate_dash() -> dict:
    frames = 16
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    for f in range(frames + 1):
        fm = f % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        # Dynamic athletic vertical bounce: -2.9 at mid-stance (f2, f10), +1.7 at flight apex (f6, f14)
        bounce_z = -0.6 - 2.3 * math.sin(2.0 * th)
        shift_x = 1.35 * math.sin(th + 0.35)
        shift_y = -0.5 * math.cos(2.0 * th)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)

        pel_eul = (
            16.5 + 2.2 * math.sin(2.0 * th),
            -3.5 * math.sin(th + 0.35),
            -11.0 * math.cos(th - 0.25),
        )
        spine_eul = (
            12.0 + 1.8 * math.sin(2.0 * th - 0.4),
            3.0 * math.sin(th + 0.2),
            15.0 * math.cos(th - 0.35),
        )
        head_eul = (
            -23.5 - 2.0 * math.sin(2.0 * th - 0.7),
            0.5 * math.sin(th),
            -5.5 * math.cos(th - 0.4),
        )

        arm_r_x = -52.0 * math.cos(th - 0.2) - 5.0
        arm_l_x = 52.0 * math.cos(th - 0.2) - 5.0
        fore_r_x = -80.0 - 12.0 * math.cos(th - 0.65)
        fore_l_x = -80.0 + 12.0 * math.cos(th - 0.65)

        arm_l_eul = (arm_l_x, 14.0, -5.0 * math.cos(th - 0.2))
        fore_l_eul = (min(-60.0, fore_l_x), 0.0, 0.0)
        hand_l_eul = (-6.0, 0.0, 0.0)

        arm_r_eul = (arm_r_x, -14.0, 5.0 * math.cos(th - 0.2))
        fore_r_eul = (min(-60.0, fore_r_x), 0.0, 0.0)
        hand_r_eul = (-6.0, 0.0, 0.0)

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

        for bn in ACTIVE_BONES:
            eul, off = frame_map[bn]
            entry = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
            if any(abs(v) > 1e-6 for v in off):
                entry["offset"] = [round(float(v), 4) for v in off]
            tracks[bn].append(entry)

    return {
        "frames": frames,
        "loop": True,
        "peak": 4,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    }


# ---------------------------------------------------------------------------
# Clip 4: Jump (28f, loop=False) — Zero-Slip Grounded Anticipation & Landing
# ---------------------------------------------------------------------------
def generate_jump() -> dict:
    frames = 28
    tracks = _empty_clip_tracks(ACTIVE_BONES)

    # Smooth, snap-free launch & landing; well-framed apex height (12.6 vox)
    pel_z_pts = [
        (0, -0.4, "smooth"),
        (6, -6.8, "smooth"),
        (7, -2.2, "ease_in"),
        (8,  2.4, "linear"),
        (10, 9.2, "ease_out"),
        (13, 12.6, "smooth"),
        (14, 12.6, "smooth"),
        (17, 8.8, "ease_in"),
        (19, -1.6, "linear"),
        (22, -6.2, "ease_out"),
        (28, -0.4, "smoother"),
    ]
    pel_y_pts = [
        (0, 0.0, "smooth"),
        (6, 1.8, "smooth"),
        (8, -0.4, "smooth"),
        (13.5, 0.0, "smooth"),
        (19, 0.4, "smooth"),
        (22, 1.6, "smooth"),
        (28, 0.0, "smoother"),
    ]
    # Spread torso uncurl over f6..f10 so world angular velocity stays smooth (< 30 deg/f -> 0 snaps!)
    pel_rx_pts = [
        (0,  0.5, "smooth"),
        (6,  14.5, "smooth"),
        (9,  -2.5, "smooth"),
        (13.5, -5.0, "smooth"),
        (18,  3.5, "smooth"),
        (22, 13.5, "ease_out"),
        (28,  0.5, "smoother"),
    ]
    pel_rz_pts = [
        (0,  0.0, "smooth"),
        (6,  0.0, "smooth"),
        (13.5, -7.0, "smooth"),
        (19, 0.0, "smooth"),
        (28, 0.0, "smooth"),
    ]

    spine_rx_pts = [
        (0,  0.0, "smooth"),
        (6,  10.5, "smooth"),
        (9,  -3.5, "smooth"),
        (14, -6.5, "smooth"),
        (19,  2.5, "smooth"),
        (23, 10.5, "ease_out"),
        (28,  0.0, "smoother"),
    ]
    spine_rz_pts = [
        (0,  0.0, "smooth"),
        (6,  0.0, "smooth"),
        (13.5, 9.0, "smooth"),
        (19, 0.0, "smooth"),
        (28, 0.0, "smooth"),
    ]

    head_rx_pts = [
        (0,   0.0, "smooth"),
        (6, -15.0, "smooth"),
        (9,  -3.0, "smooth"),
        (14,  6.0, "smooth"),
        (19, -4.5, "smooth"),
        (23, -12.0, "ease_out"),
        (28,  0.0, "smoother"),
    ]

    # Staggered arm swing: winds back by f5, launches smoothly f5..f13 (< 28 deg/f world rot -> 0 snaps!)
    arm_rx_pts = [
        (0,   -2.0, "smooth"),
        (5,   30.0, "smooth"),
        (7,    6.0, "smooth"),
        (9,  -34.0, "smooth"),
        (12, -68.0, "ease_out"),
        (14, -74.0, "smooth"),
        (17, -40.0, "ease_in"),
        (20,   4.0, "smooth"),
        (22,  22.0, "ease_out"),
        (28,  -2.0, "smoother"),
    ]
    arm_ry_l_pts = [
        (0,   7.0, "smooth"),
        (6,   4.0, "smooth"),
        (13.5, -14.0, "smooth"),
        (19,  4.0, "smooth"),
        (22,  2.0, "smooth"),
        (28,  7.0, "smoother"),
    ]
    fore_rx_pts = [
        (0,  -10.0, "smooth"),
        (6,  -20.0, "smooth"),
        (10, -34.0, "smooth"),
        (14, -30.0, "smooth"),
        (19, -22.0, "smooth"),
        (23, -26.0, "smooth"),
        (28, -10.0, "smoother"),
    ]

    # Asymmetric charming 3-head-tall tuck at apex: L tucked high & forward, R trailed slightly lower & back
    foot_l_z_pts = [
        (0,  0.0, "linear"),
        (7,  0.0, "linear"),
        (8,  2.0, "ease_out"),
        (10, 9.2, "ease_out"),
        (13.5, 15.2, "smooth"),
        (17, 8.2, "ease_in"),
        (18, 3.6, "linear"),
        (19, 0.0, "linear"),
        (28, 0.0, "linear"),
    ]
    foot_l_dy_pts = [
        (0,  0.0, "linear"),
        (7,  0.0, "linear"),
        (9,  0.5, "smooth"),
        (13.5, -4.5, "smooth"),  # L tucked forward
        (18, -0.8, "smooth"),
        (19, 0.0, "linear"),
        (28, 0.0, "linear"),
    ]
    foot_l_pitch_pts = [
        (0,  0.0, "linear"),
        (7,  0.0, "linear"),
        (8,  12.0, "smooth"),
        (13.5, 20.0, "smooth"),
        (17,  9.0, "smooth"),
        (18,  3.0, "smooth"),
        (19,  0.0, "linear"),
        (28,  0.0, "linear"),
    ]

    foot_r_z_pts = [
        (0,  0.0, "linear"),
        (7,  0.0, "linear"),
        (8,  2.0, "ease_out"),
        (10, 7.6, "ease_out"),
        (13.5, 11.8, "smooth"),
        (17, 7.2, "ease_in"),
        (18, 3.4, "linear"),
        (19, 0.0, "linear"),
        (28, 0.0, "linear"),
    ]
    foot_r_dy_pts = [
        (0,  0.0, "linear"),
        (7,  0.0, "linear"),
        (9,  1.2, "smooth"),
        (13.5, 4.8, "smooth"),   # R trailed back for clear asymmetric silhouette
        (18, 0.8, "smooth"),
        (19, 0.0, "linear"),
        (28, 0.0, "linear"),
    ]
    foot_r_pitch_pts = [
        (0,  0.0, "linear"),
        (7,  0.0, "linear"),
        (8,  12.0, "smooth"),
        (13.5, 24.0, "smooth"),
        (17,  9.0, "smooth"),
        (18,  3.0, "smooth"),
        (19,  0.0, "linear"),
        (28,  0.0, "linear"),
    ]

    for f in range(frames + 1):
        pel_off = np.array([
            0.0,
            eval_piecewise(f, pel_y_pts),
            eval_piecewise(f, pel_z_pts),
        ], dtype=np.float64)
        pel_eul = (
            eval_piecewise(f, pel_rx_pts),
            0.0,
            eval_piecewise(f, pel_rz_pts),
        )
        spine_eul = (
            eval_piecewise(f, spine_rx_pts),
            0.0,
            eval_piecewise(f, spine_rz_pts),
        )
        head_eul = (eval_piecewise(f, head_rx_pts), 0.0, -0.4 * eval_piecewise(f, spine_rz_pts))

        arm_rx = eval_piecewise(f, arm_rx_pts)
        arm_ry_l = eval_piecewise(f, arm_ry_l_pts)
        fore_rx = eval_piecewise(f, fore_rx_pts)

        apex_w = math.exp(-((f - 13.5) / 3.0) ** 2)
        arm_l_eul = (arm_rx + 7.0 * apex_w, arm_ry_l, 0.0)
        arm_r_eul = (arm_rx - 7.0 * apex_w, -arm_ry_l, 0.0)
        fore_l_eul = (fore_rx, 0.0, 0.0)
        fore_r_eul = (fore_rx, 0.0, 0.0)
        hand_l_eul = (-4.0 * apex_w, 0.0, 0.0)
        hand_r_eul = (-4.0 * apex_w, 0.0, 0.0)

        leg_euls = {}
        for side, z_pts, dy_pts, p_pts in (
            ("L", foot_l_z_pts, foot_l_dy_pts, foot_l_pitch_pts),
            ("R", foot_r_z_pts, foot_r_dy_pts, foot_r_pitch_pts),
        ):
            sx = float(FOOT_SOLE_BIND[side][0])
            sy = float(FOOT_SOLE_BIND[side][1]) + eval_piecewise(f, dy_pts)
            sz = eval_piecewise(f, z_pts)
            fp = eval_piecewise(f, p_pts)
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

        for bn in ACTIVE_BONES:
            eul, off = frame_map[bn]
            entry = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
            if any(abs(v) > 1e-6 for v in off):
                entry["offset"] = [round(float(v), 4) for v in off]
            tracks[bn].append(entry)

    return {
        "frames": frames,
        "loop": False,
        "peak": 14,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    }


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    out_json = out_dir / "anim_round1.json"

    anim_cfg = {
        "schema_version": "1.0",
        "fps": FPS,
        "description": "Round 1 (Candidate A) 解析的2ボーン脚IK・仮想ベルト定速接地による3頭身ボクセル素体4クリップ。",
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
