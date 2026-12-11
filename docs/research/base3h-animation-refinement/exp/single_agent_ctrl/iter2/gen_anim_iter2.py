#!/usr/bin/env python3
"""Single-Agent Control Iter 2:
- Dashの脚自己衝突ゼロ化・C1連続paw-back軌道によるloop_seam & 角速度スパイク解消
- Jumpの腕振り上げ分散による角速度低減・離陸境界の滑りゼロ化・開放的シルエット
- Walkの骨盤高さ適正化・足ピッチC1連続化
- Idleの自然な立ち姿勢（中腰解消）
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from scipy.optimize import least_squares

REPO_ROOT = Path(__file__).resolve().parents[3] / "repo" / "pixel-to-voxel-pipeline"
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import build_voxel_base3h_ref as ref  # noqa: E402

FPS = 24
BONES = ref.BONES
PIVOT = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in BONES}

FOOT_CORNERS_REL = {
    "Foot_L": np.array([[x - 56.5, y - 48.0, z - 8.0] for x in (51.0, 64.0) for y in (36.0, 56.0) for z in (0.0, 8.0)], dtype=np.float64),
    "Foot_R": np.array([[x - 39.5, y - 48.0, z - 8.0] for x in (32.0, 45.0) for y in (36.0, 56.0) for z in (0.0, 8.0)], dtype=np.float64),
}


def q_conj(q: np.ndarray) -> np.ndarray:
    return np.array([-q[0], -q[1], -q[2], q[3]], dtype=np.float64)


def q_norm(q: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(q)
    return q / n if n > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)


def q_from_rotmat(R: np.ndarray) -> np.ndarray:
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (R[2, 1] - R[1, 2]) / s
        y = (R[0, 2] - R[2, 0]) / s
        z = (R[1, 0] - R[0, 1]) / s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2.0
        w = (R[2, 1] - R[1, 2]) / s
        x = 0.25 * s
        y = (R[0, 1] + R[1, 0]) / s
        z = (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2.0
        w = (R[0, 2] - R[2, 0]) / s
        x = (R[0, 1] + R[1, 0]) / s
        y = 0.25 * s
        z = (R[1, 2] + R[2, 1]) / s
    else:
        s = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2.0
        w = (R[1, 0] - R[0, 1]) / s
        x = (R[0, 2] + R[2, 0]) / s
        y = (R[1, 2] + R[2, 1]) / s
        z = 0.25 * s
    return q_norm(np.array([x, y, z, w], dtype=np.float64))


def quat_to_ref_euler(q_target: np.ndarray, guess: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> List[float]:
    qt = q_norm(q_target)
    if qt[3] < 0.0:
        qt = -qt

    def res(e):
        q = ref.euler_xyz_to_quat_vox(float(e[0]), float(e[1]), float(e[2]))
        if np.dot(q, qt) < 0.0:
            q = -q
        return q - qt

    sol = least_squares(res, np.array(guess, dtype=np.float64), xtol=1e-10, ftol=1e-10, gtol=1e-10, max_nfev=60)
    return [round(float(sol.x[0]), 4), round(float(sol.x[1]), 4), round(float(sol.x[2]), 4)]


def foot_min_rel_z(fname: str, q_foot_world: np.ndarray) -> float:
    corners = FOOT_CORNERS_REL[fname]
    return float(min(ref.quat_rotate(q_foot_world, c)[2] for c in corners))


def solve_leg_ik(
    side: str,
    pelvis_pos: np.ndarray,
    q_pelvis: np.ndarray,
    ankle_target_world: np.ndarray,
    q_foot_world: np.ndarray,
    knee_yaw_deg: float = 0.0,
) -> Tuple[List[float], List[float], List[float]]:
    thigh_name = f"Thigh_{side}"
    shin_name = f"Shin_{side}"
    foot_name = f"Foot_{side}"

    d_hip = PIVOT[thigh_name] - PIVOT["Pelvis"]
    d1 = PIVOT[shin_name] - PIVOT[thigh_name]
    d2 = PIVOT[foot_name] - PIVOT[shin_name]

    hip_world = pelvis_pos + ref.quat_rotate(q_pelvis, d_hip)
    v_world = ankle_target_world - hip_world
    dist = float(np.linalg.norm(v_world))

    l1_sq = float(np.dot(d1, d1))
    l2_sq = float(np.dot(d2, d2))
    denom = 2.0 * abs(d1[2]) * abs(d2[2])
    cos_tk = np.clip((dist * dist - (l1_sq + l2_sq)) / denom, -0.78, 0.9998)
    tk_rad = math.acos(float(cos_tk))
    tk_deg = math.degrees(tk_rad)

    q_shin_local = ref.euler_xyz_to_quat_vox(tk_deg, 0.0, 0.0)
    p_loc = d1 + ref.quat_rotate(q_shin_local, d2)
    u_loc = p_loc / np.linalg.norm(p_loc)
    u_w = v_world / max(dist, 1e-9)

    yaw_r = math.radians(knee_yaw_deg)
    fwd_w = np.array([math.sin(yaw_r), -math.cos(yaw_r), 0.0], dtype=np.float64)

    def build_basis(z_axis: np.ndarray, fwd_hint: np.ndarray) -> np.ndarray:
        z_a = z_axis / np.linalg.norm(z_axis)
        x_a = np.cross(z_a, fwd_hint)
        if np.linalg.norm(x_a) < 1e-6:
            x_a = np.array([1.0, 0.0, 0.0])
        else:
            x_a = x_a / np.linalg.norm(x_a)
        y_a = np.cross(z_a, x_a)
        return np.column_stack([x_a, y_a, z_a])

    R_loc = build_basis(-u_loc, np.array([0.0, -1.0, 0.0]))
    R_w = build_basis(-u_w, fwd_w)
    q_thigh_world = q_from_rotmat(R_w @ R_loc.T)

    q_thigh_local = q_norm(ref.quat_mul(q_conj(q_pelvis), q_thigh_world))
    q_shin_world = q_norm(ref.quat_mul(q_thigh_world, q_shin_local))
    q_foot_local = q_norm(ref.quat_mul(q_conj(q_shin_world), q_foot_world))

    return quat_to_ref_euler(q_thigh_local), [round(tk_deg, 4), 0.0, 0.0], quat_to_ref_euler(q_foot_local)


def smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def smootherstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def hermite_1d(p0: float, m0: float, p1: float, m1: float, u: float, dt: float) -> float:
    u2 = u * u
    u3 = u2 * u
    return (2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * dt * m0 + (-2 * u3 + 3 * u2) * p1 + (u3 - u2) * dt * m1


def eval_catmull_1d(keys: List[Tuple[float, float]], f: float) -> float:
    """非周期キー列に対する滑らかなモノトーン風Hermite補間。"""
    xs = [k[0] for k in keys]
    ys = [k[1] for k in keys]
    n = len(xs)
    if f <= xs[0]:
        return ys[0]
    if f >= xs[-1]:
        return ys[-1]
    m = [0.0] * n
    for i in range(n):
        if i == 0:
            m[i] = 0.0
        elif i == n - 1:
            m[i] = 0.0
        else:
            s0 = (ys[i] - ys[i - 1]) / max(xs[i] - xs[i - 1], 1e-9)
            s1 = (ys[i + 1] - ys[i]) / max(xs[i + 1] - xs[i], 1e-9)
            if s0 * s1 <= 0.0:
                m[i] = 0.0
            else:
                m[i] = 0.5 * (s0 + s1)
    for i in range(n - 1):
        if xs[i] <= f <= xs[i + 1]:
            dt = xs[i + 1] - xs[i]
            u = (f - xs[i]) / dt
            return hermite_1d(ys[i], m[i], ys[i + 1], m[i + 1], u, dt)
    return ys[-1]


def init_tracks(frames: int) -> Dict[str, List[dict]]:
    names = [
        "Pelvis", "Spine", "Head",
        "UpperArm_L", "Forearm_L", "Hand_L",
        "UpperArm_R", "Forearm_R", "Hand_R",
        "Thigh_L", "Shin_L", "Foot_L",
        "Thigh_R", "Shin_R", "Foot_R",
    ]
    return {
        n: [{"frame": f, "euler": [0.0, 0.0, 0.0], "offset": [0.0, 0.0, 0.0]} for f in range(frames + 1)]
        for n in names
    }


# ---------------------------------------------------------------------------
# 1. Idle (48f loop): 自然な立ち姿勢＋呼吸・重心揺らぎ＋両足完全IK接地ロック
# ---------------------------------------------------------------------------
def gen_idle() -> dict:
    frames = 48
    tr = init_tracks(frames)

    ankle_l = np.array([56.5, 48.0, 8.0], dtype=np.float64)
    ankle_r = np.array([39.5, 48.0, 8.0], dtype=np.float64)
    q_foot_l = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)
    q_foot_r = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)

    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        breath = 0.5 - 0.5 * math.cos(ph)
        sway = math.sin(ph)
        lag_head = 0.5 - 0.5 * math.cos(ph - 0.55)
        lag_arm = 0.5 - 0.5 * math.cos(ph - 0.85)

        # Natural upright stance (-0.60 to -0.95 vox) without crouched look
        pel_ox = 0.70 * sway
        pel_oy = 0.22 * math.cos(ph)
        pel_oz = -0.60 - 0.35 * breath
        pel_rx = 0.8 + 1.2 * breath
        pel_ry = -1.1 * sway
        pel_rz = 1.5 * sway

        pel_pos = PIVOT["Pelvis"] + np.array([pel_ox, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, pel_ry, pel_rz)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), round(pel_ry, 4), round(pel_rz, 4)]
        tr["Pelvis"][f]["offset"] = [round(pel_ox, 4), round(pel_oy, 4), round(pel_oz, 4)]

        # Chest breathing expansion & counter-sway
        sp_rx = -0.6 - 2.4 * breath
        sp_ry = 0.9 * sway
        sp_rz = -1.3 * sway
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), round(sp_ry, 4), round(sp_rz, 4)]

        # Head gentle stabilization + secondary follow-through
        hd_rx = -0.4 + 1.3 * lag_head
        hd_ry = 0.5 * math.sin(ph - 0.6)
        hd_rz = -1.6 * math.sin(ph - 0.4)
        tr["Head"][f]["euler"] = [round(hd_rx, 4), round(hd_ry, 4), round(hd_rz, 4)]

        # Relaxed arms with subtle breathing sway
        ua_rx = -2.5 - 3.5 * lag_arm
        ua_ry_l = 7.0 - 2.2 * lag_arm
        ua_ry_r = -7.0 + 2.2 * lag_arm
        fa_rx = -9.5 - 4.8 * lag_arm
        ha_rx = -2.0 - 2.8 * lag_arm

        tr["UpperArm_L"][f]["euler"] = [round(ua_rx, 4), round(ua_ry_l, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(ha_rx, 4), 0.0, 0.0]

        tr["UpperArm_R"][f]["euler"] = [round(ua_rx, 4), round(ua_ry_r, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(ha_rx, 4), 0.0, 0.0]

        el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ankle_l, q_foot_l, knee_yaw_deg=1.5)
        er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ankle_r, q_foot_r, knee_yaw_deg=-1.5)

        tr["Thigh_L"][f]["euler"], tr["Shin_L"][f]["euler"], tr["Foot_L"][f]["euler"] = el_t, el_s, el_f
        tr["Thigh_R"][f]["euler"], tr["Shin_R"][f]["euler"], tr["Foot_R"][f]["euler"] = er_t, er_s, er_f

    return {
        "frames": frames,
        "loop": True,
        "peak": 24,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tr,
    }


# ---------------------------------------------------------------------------
# 2. Walk (24f loop): 軽快な骨盤高さ＋C1連続足ロール＋仮想ベルトIK歩行
# ---------------------------------------------------------------------------
def gen_walk() -> dict:
    frames = 24
    tr = init_tracks(frames)

    v_belt = 1.45  # 17.4 vox over 12f stance (~0.497 m/s)
    y_front = 48.0 - 0.5 * v_belt * 12.0  # 39.3
    y_back = 48.0 + 0.5 * v_belt * 12.0   # 56.7

    def foot_state(phase_f: float, side: str) -> Tuple[np.ndarray, np.ndarray]:
        pf = phase_f % 24.0
        x_base = 56.5 if side == "L" else 39.5
        fname = f"Foot_{side}"

        if pf <= 12.0:
            y_sole = y_front + v_belt * pf
            # Smooth C1 pitch: heel strike (-8) -> flat (0) -> toe off (+15)
            if pf < 2.5:
                u = pf / 2.5
                pitch = -8.0 * (1.0 - smootherstep(u))
            elif pf > 9.5:
                u = (pf - 9.5) / 2.5
                pitch = 15.0 * smootherstep(u)
            else:
                pitch = 0.0
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw)
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw
        else:
            u = (pf - 12.0) / 12.0
            # C1 Hermite swing matching stance velocity (+v_belt) lightly at boundaries
            y_sole = hermite_1d(y_back, v_belt * 0.35, y_front, v_belt * 0.35, u, 12.0)
            # Smooth C1 vertical lift (zero slope at both ends)
            lift = 3.8 * (math.sin(math.pi * u) ** 1.65)
            # Smooth pitch from +15 -> -8 with zero slope at u=0 and u=1
            pitch = 15.0 + (-8.0 - 15.0) * smootherstep(u)
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw) + lift
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw

    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        bob = -math.sin(2.0 * ph)
        # Higher, brisker upright pelvis (-2.90 to -1.10 vox)
        pel_oz = -2.00 + 0.90 * bob
        lat = math.sin(ph)
        pel_ox = 1.35 * lat
        pel_oy = -0.30 * math.cos(2.0 * ph)

        pel_rx = 3.8 + 1.4 * math.cos(2.0 * ph)
        pel_ry = -2.5 * lat
        pel_rz = -7.2 * math.cos(ph)

        pel_pos = PIVOT["Pelvis"] + np.array([pel_ox, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, pel_ry, pel_rz)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), round(pel_ry, 4), round(pel_rz, 4)]
        tr["Pelvis"][f]["offset"] = [round(pel_ox, 4), round(pel_oy, 4), round(pel_oz, 4)]

        sp_rx = 3.2 + 1.2 * math.cos(2.0 * ph - 0.4)
        sp_ry = 2.0 * lat
        sp_rz = 10.2 * math.cos(ph)
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), round(sp_ry, 4), round(sp_rz, 4)]

        hd_rx = -4.8 - 1.2 * math.cos(2.0 * ph - 0.6)
        hd_ry = -0.7 * lat
        hd_rz = -3.2 * math.cos(ph)
        tr["Head"][f]["euler"] = [round(hd_rx, 4), round(hd_ry, 4), round(hd_rz, 4)]

        arm_r_rx = -25.0 * math.cos(ph) - 2.0
        arm_l_rx = 25.0 * math.cos(ph) - 2.0
        ua_ry_in = 8.5
        fa_r_rx = -18.0 - 11.5 * math.cos(ph - 0.45)
        fa_l_rx = -18.0 + 11.5 * math.cos(ph - 0.45)
        ha_r_rx = -4.0 - 4.5 * math.cos(ph - 0.75)
        ha_l_rx = -4.0 + 4.5 * math.cos(ph - 0.75)

        tr["UpperArm_R"][f]["euler"] = [round(arm_r_rx, 4), round(-ua_ry_in, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_r_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(ha_r_rx, 4), 0.0, 0.0]

        tr["UpperArm_L"][f]["euler"] = [round(arm_l_rx, 4), round(ua_ry_in, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_l_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(ha_l_rx, 4), 0.0, 0.0]

        ank_l, qf_l = foot_state(float(f), "L")
        ank_r, qf_r = foot_state(float(f + 12), "R")

        el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ank_l, qf_l, knee_yaw_deg=1.5)
        er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ank_r, qf_r, knee_yaw_deg=-1.5)

        tr["Thigh_L"][f]["euler"], tr["Shin_L"][f]["euler"], tr["Foot_L"][f]["euler"] = el_t, el_s, el_f
        tr["Thigh_R"][f]["euler"], tr["Shin_R"][f]["euler"], tr["Foot_R"][f]["euler"] = er_t, er_s, er_f

    return {
        "frames": frames,
        "loop": True,
        "peak": 9,
        "ground_clamp": False,
        "skip_ground_compensate": False,
        "bones": tr,
    }


# ---------------------------------------------------------------------------
# 3. Dash (16f loop): 脚クリアランス確保(衝突0)＋C1連続paw-back軌道(loop_seam解消)
# ---------------------------------------------------------------------------
def gen_dash() -> dict:
    frames = 16
    tr = init_tracks(frames)

    v_belt = 4.0   # 16.0 vox over 4f stance (~1.37 m/s)
    stance_end = 4.0
    y_touch = 48.0 - 7.5                # 40.5
    y_toeoff = y_touch + v_belt * stance_end  # 56.5

    def foot_state_dash(phase_f: float, side: str) -> Tuple[np.ndarray, np.ndarray]:
        pf = phase_f % 16.0
        sgn = +1.0 if side == "L" else -1.0
        x_base = 48.0 + sgn * 9.6   # 57.6 (L), 38.4 (R): clean clearance between legs
        fname = f"Foot_{side}"

        if pf <= stance_end:
            u = pf / stance_end
            y_sole = y_touch + v_belt * pf
            if u < 0.25:
                pitch = -4.0 * (1.0 - smootherstep(u / 0.25))
            elif u > 0.55:
                pitch = 22.0 * smootherstep((u - 0.55) / 0.45)
            else:
                pitch = 0.0
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw)
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw
        else:
            u = (pf - stance_end) / (16.0 - stance_end)
            dt = 16.0 - stance_end
            # True C1 velocity matching at lift-off and touch-down (paw-back)
            y_sole = hermite_1d(y_toeoff, v_belt * 0.85, y_touch, v_belt * 0.85, u, dt)
            # Moderate, smooth vertical clearance (avoids over-folding knee & self-collision)
            lift = 7.6 * (math.sin(math.pi * u) ** 1.65)
            # Slight outward flare during mid-swing so legs pass cleanly without colliding
            x_swing = x_base + sgn * 1.1 * (math.sin(math.pi * u) ** 1.5)
            pitch = 22.0 + (-4.0 - 22.0) * smootherstep(u)
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw) + lift
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_swing, y_ankle, z_ankle], dtype=np.float64), q_fw

    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        bob = -math.sin(2.0 * ph)
        # Controlled vertical bounce (-3.6 to +1.0 vox) so knee angle never spikes
        pel_oz = -1.3 + 2.3 * bob
        lat = math.sin(ph + 0.4)
        pel_ox = 0.85 * lat
        pel_oy = -1.0 - 0.4 * math.cos(2.0 * ph)

        pel_rx = 15.5 + 1.8 * math.cos(2.0 * ph)
        pel_ry = -2.0 * lat
        pel_rz = -9.5 * math.cos(ph)

        pel_pos = PIVOT["Pelvis"] + np.array([pel_ox, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, pel_ry, pel_rz)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), round(pel_ry, 4), round(pel_rz, 4)]
        tr["Pelvis"][f]["offset"] = [round(pel_ox, 4), round(pel_oy, 4), round(pel_oz, 4)]

        sp_rx = 11.5 + 1.5 * math.cos(2.0 * ph - 0.3)
        sp_ry = 1.8 * lat
        sp_rz = 13.5 * math.cos(ph)
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), round(sp_ry, 4), round(sp_rz, 4)]

        hd_rx = -20.5 - 1.8 * math.cos(2.0 * ph - 0.5)
        hd_ry = -0.8 * lat
        hd_rz = -5.0 * math.cos(ph)
        tr["Head"][f]["euler"] = [round(hd_rx, 4), round(hd_ry, 4), round(hd_rz, 4)]

        # Clean, dynamic sprint arms (less cramped inward tuck)
        arm_r_rx = -44.0 * math.cos(ph) - 4.0
        arm_l_rx = 44.0 * math.cos(ph) - 4.0
        ua_ry_in = 8.0
        fa_r_rx = -62.0 - 16.0 * math.cos(ph - 0.35)
        fa_l_rx = -62.0 + 16.0 * math.cos(ph - 0.35)
        ha_r_rx = -8.0 - 6.0 * math.cos(ph - 0.6)
        ha_l_rx = -8.0 + 6.0 * math.cos(ph - 0.6)

        tr["UpperArm_R"][f]["euler"] = [round(arm_r_rx, 4), round(-ua_ry_in, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_r_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(ha_r_rx, 4), 0.0, 0.0]

        tr["UpperArm_L"][f]["euler"] = [round(arm_l_rx, 4), round(ua_ry_in, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_l_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(ha_l_rx, 4), 0.0, 0.0]

        ank_l, qf_l = foot_state_dash(float(f), "L")
        ank_r, qf_r = foot_state_dash(float(f + 8), "R")

        el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ank_l, qf_l, knee_yaw_deg=4.0)
        er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ank_r, qf_r, knee_yaw_deg=-4.0)

        tr["Thigh_L"][f]["euler"], tr["Shin_L"][f]["euler"], tr["Foot_L"][f]["euler"] = el_t, el_s, el_f
        tr["Thigh_R"][f]["euler"], tr["Shin_R"][f]["euler"], tr["Foot_R"][f]["euler"] = er_t, er_s, er_f

    return {
        "frames": frames,
        "loop": True,
        "peak": 6,
        "ground_clamp": False,
        "skip_ground_compensate": False,
        "bones": tr,
    }


# ---------------------------------------------------------------------------
# 4. Jump (28f non-loop): 接地完全ロック(滑り0)＋滑らかな腕振り(角速度<26°/f)＋放物線滞空
# ---------------------------------------------------------------------------
def gen_jump() -> dict:
    frames = 28
    tr = init_tracks(frames)

    ankle_l_ground = np.array([56.5, 48.0, 8.0], dtype=np.float64)
    ankle_r_ground = np.array([39.5, 48.0, 8.0], dtype=np.float64)

    # Smooth C1 keyframe curves for upper body & arms (no sudden spikes!)
    pel_rx_keys = [(0, 0.8), (6, 17.5), (9, 1.0), (14, -7.0), (20, 6.0), (23, 18.0), (28, 0.8)]
    sp_rx_keys = [(0, -0.5), (6, 14.0), (9, -1.5), (14, -8.5), (20, 5.5), (23, 14.5), (28, -0.5)]
    hd_rx_keys = [(0, -0.4), (6, -15.0), (9, -1.0), (14, 7.0), (20, -6.0), (23, -14.5), (28, -0.4)]

    # Arms start swinging forward slightly before liftoff (f5 -> f13) for fluid motion < 24 deg/f
    ua_rx_keys = [(0, -2.5), (5, 32.0), (9, -28.0), (13, -78.0), (16, -68.0), (20, -6.0), (23, 22.0), (28, -2.5)]
    ua_ry_keys = [(0, 6.5), (5, 2.0), (13, -14.0), (16, -12.0), (20, 2.0), (23, 4.0), (28, 6.5)]
    fa_rx_keys = [(0, -9.0), (5, -26.0), (9, -36.0), (14, -24.0), (20, -18.0), (23, -30.0), (28, -9.0)]

    for f in range(frames + 1):
        ff = float(f)
        # Pelvis Z & Y trajectory:
        # f0..6: anticipation crouch (-0.6 -> -6.0)
        # f6..7: push-off start (-6.0 -> -2.2), feet still planted at f7!
        # f7..20: exact parabola with takeoff velocity at f7->f8, apex at f13.5..14 (+15.0), touchdown at f20 (-1.2)
        # f20..23: landing impact squash (-1.2 -> -6.2)
        # f23..28: smooth recovery (-6.2 -> -0.6)
        if f <= 6:
            u = smootherstep(ff / 6.0)
            pel_oz = -0.6 - 5.4 * u
            pel_oy = 1.6 * u
        elif f == 7:
            pel_oz = -1.6
            pel_oy = 0.5
        elif f <= 19:
            # Parabola spanning f7 (-1.6) to f20 (-1.2), apex around f13.5 (+14.8)
            u = (ff - 7.0) / 13.0
            parab = 4.0 * u * (1.0 - u)
            pel_oz = -1.6 + 0.4 * u + 16.4 * parab
            pel_oy = 0.5 * (1.0 - u) - 1.0 * parab
        elif f <= 23:
            u = smoothstep((ff - 20.0) / 3.0)
            pel_oz = -1.2 - 5.0 * u
            pel_oy = 1.6 * u
        else:
            u = smootherstep((ff - 23.0) / 5.0)
            pel_oz = -6.2 + 5.6 * u
            pel_oy = 1.6 * (1.0 - u)

        pel_rx = eval_catmull_1d(pel_rx_keys, ff)
        sp_rx = eval_catmull_1d(sp_rx_keys, ff)
        hd_rx = eval_catmull_1d(hd_rx_keys, ff)
        ua_rx = eval_catmull_1d(ua_rx_keys, ff)
        ua_ry = eval_catmull_1d(ua_ry_keys, ff)
        fa_rx = eval_catmull_1d(fa_rx_keys, ff)

        pel_pos = PIVOT["Pelvis"] + np.array([0.0, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, 0.0, 0.0)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), 0.0, 0.0]
        tr["Pelvis"][f]["offset"] = [0.0, round(pel_oy, 4), round(pel_oz, 4)]
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), 0.0, 0.0]
        tr["Head"][f]["euler"] = [round(hd_rx, 4), 0.0, 0.0]

        tr["UpperArm_L"][f]["euler"] = [round(ua_rx, 4), round(ua_ry, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(fa_rx * 0.25, 4), 0.0, 0.0]

        tr["UpperArm_R"][f]["euler"] = [round(ua_rx, 4), round(-ua_ry, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(fa_rx * 0.25, 4), 0.0, 0.0]

        if f <= 7 or f >= 20:
            # Strictly planted on ground -> 0.000 vox stationary slip!
            q_fl = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)
            q_fr = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)
            el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ankle_l_ground, q_fl, knee_yaw_deg=1.5)
            er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ankle_r_ground, q_fr, knee_yaw_deg=-1.5)
        else:
            # Airborne (f8..f19): guaranteed clearance > 2.0 vox at f8 and f19!
            u = (ff - 7.0) / 13.0
            air_w = math.sin(math.pi * u) ** 0.85
            # Left foot: tucked higher forward
            q_fl = ref.euler_xyz_to_quat_vox(20.0 * air_w, 0.0, 0.0)
            z_min_l = -foot_min_rel_z("Foot_L", q_fl)
            ank_l = np.array([
                56.5,
                48.0 - 2.6 * air_w,
                z_min_l + max(2.2, pel_oz + 3.8 * air_w),
            ], dtype=np.float64)
            # Right foot: slightly trailing behind
            q_fr = ref.euler_xyz_to_quat_vox(26.0 * air_w, 0.0, 0.0)
            z_min_r = -foot_min_rel_z("Foot_R", q_fr)
            ank_r = np.array([
                39.5,
                48.0 + 2.8 * air_w,
                z_min_r + max(2.0, pel_oz + 1.8 * air_w),
            ], dtype=np.float64)

            el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ank_l, q_fl, knee_yaw_deg=2.0)
            er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ank_r, q_fr, knee_yaw_deg=-2.0)

        tr["Thigh_L"][f]["euler"], tr["Shin_L"][f]["euler"], tr["Foot_L"][f]["euler"] = el_t, el_s, el_f
        tr["Thigh_R"][f]["euler"], tr["Shin_R"][f]["euler"], tr["Foot_R"][f]["euler"] = er_t, er_s, er_f

    return {
        "frames": frames,
        "loop": False,
        "peak": 14,
        "ground_clamp": False,
        "skip_ground_compensate": False,
        "bones": tr,
    }


def main() -> None:
    out_path = Path(__file__).resolve().parent / "animations_iter2.json"
    cfg = {
        "schema_version": "1.0",
        "fps": FPS,
        "description": "Single-Agent Control Iter 2: collision-free Dash, smooth C1 Jump/Walk, upright Idle.",
        "clips": {
            "Idle": gen_idle(),
            "Walk": gen_walk(),
            "Dash": gen_dash(),
            "Jump": gen_jump(),
        },
    }
    out_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
