#!/usr/bin/env python3
"""Single-Agent Control Iter 1: 2ボーン解析的IK＋物理ベース軌道による4クリップアニメーション生成。"""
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
PARENT = {b["name"]: b["parent"] for b in BONES}

# Foot bounding box relative to Foot pivot (L and R)
# Foot_L: x in [51, 64], y in [36, 56], z in [0, 8], pivot = [56.5, 48.0, 8.0]
# Foot_R: x in [32, 45], y in [36, 56], z in [0, 8], pivot = [39.5, 48.0, 8.0]
FOOT_CORNERS_REL = {
    "Foot_L": np.array([[x - 56.5, y - 48.0, z - 8.0] for x in (51.0, 64.0) for y in (36.0, 56.0) for z in (0.0, 8.0)], dtype=np.float64),
    "Foot_R": np.array([[x - 39.5, y - 48.0, z - 8.0] for x in (32.0, 45.0) for y in (36.0, 56.0) for z in (0.0, 8.0)], dtype=np.float64),
}


def q_conj(q: np.ndarray) -> np.ndarray:
    return np.array([-q[0], -q[1], -q[2], q[3]], dtype=np.float64)


def q_norm(q: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(q)
    return q / n if n > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)


def q_from_axis_angle(axis: np.ndarray, rad: float) -> np.ndarray:
    ax = axis / max(np.linalg.norm(axis), 1e-12)
    h = 0.5 * rad
    s = math.sin(h)
    return np.array([ax[0] * s, ax[1] * s, ax[2] * s, math.cos(h)], dtype=np.float64)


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
    """ref.euler_xyz_to_quat_vox と完全一致する (rx, ry, rz) [deg] を求める。"""
    qt = q_norm(q_target)
    if qt[3] < 0.0:
        qt = -qt

    # Fast exact path when only one axis is active or near identity
    def res(e):
        q = ref.euler_xyz_to_quat_vox(float(e[0]), float(e[1]), float(e[2]))
        if np.dot(q, qt) < 0.0:
            q = -q
        return q - qt

    sol = least_squares(res, np.array(guess, dtype=np.float64), xtol=1e-10, ftol=1e-10, gtol=1e-10, max_nfev=60)
    return [round(float(sol.x[0]), 4), round(float(sol.x[1]), 4), round(float(sol.x[2]), 4)]


def foot_min_rel_z(fname: str, q_foot_world: np.ndarray) -> float:
    corners = FOOT_CORNERS_REL[fname]
    zs = [ref.quat_rotate(q_foot_world, c)[2] for c in corners]
    return float(min(zs))


def solve_leg_ik(
    side: str,
    pelvis_pos: np.ndarray,
    q_pelvis: np.ndarray,
    ankle_target_world: np.ndarray,
    q_foot_world: np.ndarray,
    knee_yaw_deg: float = 0.0,
) -> Tuple[List[float], List[float], List[float]]:
    """2ボーン解析的IKで Thigh, Shin, Foot のローカルオイラー角を求める。"""
    thigh_name = f"Thigh_{side}"
    shin_name = f"Shin_{side}"
    foot_name = f"Foot_{side}"

    d_hip = PIVOT[thigh_name] - PIVOT["Pelvis"]
    d1 = PIVOT[shin_name] - PIVOT[thigh_name]   # [±1.0, 0, -12.0]
    d2 = PIVOT[foot_name] - PIVOT[shin_name]    # [0.0, 0, -14.0]

    hip_world = pelvis_pos + ref.quat_rotate(q_pelvis, d_hip)
    v_world = ankle_target_world - hip_world
    dist = float(np.linalg.norm(v_world))

    # Exact law of cosines with d1 = [±1, 0, -12], d2 = [0, 0, -14]
    # ||d1 + Rx(tk) d2||^2 = 1 + 144 + 196 + 336 cos(tk) = 341 + 336 cos(tk)
    l1_sq = float(np.dot(d1, d1))
    l2_sq = float(np.dot(d2, d2))
    denom = 2.0 * abs(d1[2]) * abs(d2[2])  # 336.0
    cos_tk = np.clip((dist * dist - (l1_sq + l2_sq)) / denom, -0.85, 0.9998)
    tk_rad = math.acos(float(cos_tk))
    tk_deg = math.degrees(tk_rad)

    # Local hip->ankle vector in Thigh frame when Shin rotated by +tk_deg around X
    q_shin_local = ref.euler_xyz_to_quat_vox(tk_deg, 0.0, 0.0)
    p_loc = d1 + ref.quat_rotate(q_shin_local, d2)
    u_loc = p_loc / np.linalg.norm(p_loc)
    u_w = v_world / max(dist, 1e-9)

    # Desired knee-forward direction in world space (-Y rotated by knee_yaw_deg around Z)
    yaw_r = math.radians(knee_yaw_deg)
    fwd_w = np.array([math.sin(yaw_r), -math.cos(yaw_r), 0.0], dtype=np.float64)

    # Build orthonormal basis in local frame (z_loc = -u_loc, y_loc ~ -fwd_loc = +Y)
    def build_basis(z_axis: np.ndarray, fwd_hint: np.ndarray) -> np.ndarray:
        z_a = z_axis / np.linalg.norm(z_axis)
        # x_a = fwd_hint x z_a (for z_a = [0,0,1] and fwd_hint = [0,-1,0], fwd x z = [-1,0,0], so use z x fwd = [+1,0,0]!)
        x_a = np.cross(z_a, fwd_hint)
        if np.linalg.norm(x_a) < 1e-6:
            x_a = np.array([1.0, 0.0, 0.0])
        else:
            x_a = x_a / np.linalg.norm(x_a)
        y_a = np.cross(z_a, x_a)
        return np.column_stack([x_a, y_a, z_a])

    R_loc = build_basis(-u_loc, np.array([0.0, -1.0, 0.0]))
    R_w = build_basis(-u_w, fwd_w)
    R_thigh_world = R_w @ R_loc.T
    q_thigh_world = q_from_rotmat(R_thigh_world)

    q_thigh_local = q_norm(ref.quat_mul(q_conj(q_pelvis), q_thigh_world))
    q_shin_world = q_norm(ref.quat_mul(q_thigh_world, q_shin_local))
    q_foot_local = q_norm(ref.quat_mul(q_conj(q_shin_world), q_foot_world))

    e_thigh = quat_to_ref_euler(q_thigh_local)
    e_shin = [round(tk_deg, 4), 0.0, 0.0]
    e_foot = quat_to_ref_euler(q_foot_local)
    return e_thigh, e_shin, e_foot


def smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)


def smootherstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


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
# 1. Idle (48f loop): 呼吸＋自然な体重移動＋両足完全IK接地ロック
# ---------------------------------------------------------------------------
def gen_idle() -> dict:
    frames = 48
    tr = init_tracks(frames)

    # Both feet locked cleanly on ground (slight natural stance width, zero slip)
    ankle_l = np.array([56.5, 48.0, 8.0], dtype=np.float64)
    ankle_r = np.array([39.5, 48.0, 8.0], dtype=np.float64)
    q_foot_l = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)
    q_foot_r = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)

    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        # Breathing (2 cycles per 48f? No, 1 full deep calm breath cycle = 2.0s)
        breath = 0.5 - 0.5 * math.cos(ph)          # 0 at f0 -> 1 at f24 -> 0 at f48
        sway = math.sin(ph)                         # smooth lateral sway
        lag_breath = 0.5 - 0.5 * math.cos(ph - 0.55) # phase-delayed follow-through
        lag_arm = 0.5 - 0.5 * math.cos(ph - 0.85)

        # Keep pelvis slightly lowered (-1.0 to -1.7 vox) so knees have a natural soft bend
        pel_ox = 0.65 * sway
        pel_oy = 0.25 * math.cos(ph)
        pel_oz = -1.35 - 0.45 * breath
        pel_rx = 1.5 + 1.4 * breath
        pel_ry = -1.2 * sway
        pel_rz = 1.6 * sway

        pel_pos = PIVOT["Pelvis"] + np.array([pel_ox, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, pel_ry, pel_rz)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), round(pel_ry, 4), round(pel_rz, 4)]
        tr["Pelvis"][f]["offset"] = [round(pel_ox, 4), round(pel_oy, 4), round(pel_oz, 4)]

        # Spine counters pelvis roll/yaw and expands chest slightly on inhale
        sp_rx = -1.0 - 2.2 * breath
        sp_ry = 1.0 * sway
        sp_rz = -1.4 * sway
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), round(sp_ry, 4), round(sp_rz, 4)]

        # Head stabilizes gaze with gentle secondary motion
        hd_rx = -0.5 + 1.2 * lag_breath
        hd_ry = 0.4 * math.sin(ph - 0.6)
        hd_rz = -1.8 * math.sin(ph - 0.4)
        tr["Head"][f]["euler"] = [round(hd_rx, 4), round(hd_ry, 4), round(hd_rz, 4)]

        # Arms: relaxed slightly inward from A-pose (y-rotation inward), soft elbow bend, breathing drift
        ua_rx = -3.0 - 3.2 * lag_arm
        ua_ry_l = 6.5 - 2.0 * lag_arm   # +Y brings L arm slightly inward toward body
        ua_ry_r = -6.5 + 2.0 * lag_arm
        fa_rx = -10.0 - 4.5 * lag_arm
        ha_rx = -2.0 - 2.5 * lag_arm

        tr["UpperArm_L"][f]["euler"] = [round(ua_rx, 4), round(ua_ry_l, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(ha_rx, 4), 0.0, 0.0]

        tr["UpperArm_R"][f]["euler"] = [round(ua_rx, 4), round(ua_ry_r, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(ha_rx, 4), 0.0, 0.0]

        # Legs via exact 2-bone IK -> zero foot slip!
        el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ankle_l, q_foot_l, knee_yaw_deg=2.0)
        er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ankle_r, q_foot_r, knee_yaw_deg=-2.0)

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
# 2. Walk (24f loop): 仮想ベルト速度一定IK歩行＋重心上下・左右移動＋上半身カウンター
# ---------------------------------------------------------------------------
def gen_walk() -> dict:
    frames = 24
    tr = init_tracks(frames)

    # Belt speed in vox/frame (+Y in vox space = backward = -Z in glTF)
    # 1 cycle = 24f, stance duration = 13f (small double support of 1f at each transfer)
    # Wait: if stance is 12f out of 24f (0..12 for L, 12..24 for R), each foot travels 12 * v_belt backward during stance!
    # Choose half-stride = 9.0 vox -> total stance travel = 18.0 vox over 12 frames -> v_belt = 1.50 vox/frame = 0.514 m/s!
    # Let's check leg reach: Hip Z ~ 31.5..33.0, ankle Z ~ 8.0 -> dz = 23.5..25.0; max leg = 26.0.
    # At dy = ±9.0, sqrt(26^2 - 9^2) = 24.39 -> Hip Z <= 32.39 -> Pelvis oz <= -1.61. Very comfortable!
    v_belt = 1.50  # vox per frame
    stance_len = 12.0  # frames
    y_front = 48.0 - 0.5 * v_belt * stance_len  # 39.0 (forward)
    y_back = 48.0 + 0.5 * v_belt * stance_len   # 57.0 (backward)

    def foot_state(phase_f: float, side: str) -> Tuple[np.ndarray, np.ndarray]:
        """phase_f in [0, 24): 0..12 = stance (front -> back at constant v_belt), 12..24 = swing."""
        pf = phase_f % 24.0
        x_base = 56.5 if side == "L" else 39.5
        fname = f"Foot_{side}"

        if pf <= 12.0:
            # Stance phase: foot sole moves backward at exact constant speed v_belt!
            u = pf / 12.0
            y_sole = y_front + v_belt * pf  # linear!
            # Subtle heel-strike (f0..2) -> flat (f2..10) -> toe-off (f10..12)
            if pf < 2.0:
                pitch = -10.0 * (1.0 - smoothstep(pf / 2.0))
            elif pf > 10.0:
                pitch = 16.0 * smoothstep((pf - 10.0) / 2.0)
            else:
                pitch = 0.0
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw)
            # Keep sole center on the constant belt line (compensate ankle-to-sole shift slightly)
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw
        else:
            # Swing phase (12..24): lift foot smoothly, swing forward, prepare for heel strike
            u = (pf - 12.0) / 12.0
            s = smootherstep(u)
            y_sole = y_back + (y_front - y_back) * s
            # Clear ground arc (peak 4.2 vox at mid-swing)
            lift = 4.2 * (math.sin(math.pi * u) ** 1.35)
            # Pitch transitions smoothly from toe-off (+16) -> neutral/slightly plantar -> dorsiflex (-10)
            if u < 0.5:
                pitch = 16.0 * (1.0 - smoothstep(u / 0.5)) - 4.0 * smoothstep(u / 0.5)
            else:
                pitch = -4.0 * (1.0 - smoothstep((u - 0.5) / 0.5)) - 10.0 * smoothstep((u - 0.5) / 0.5)
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw) + lift
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw

    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        # Double-frequency vertical bob:
        # f0/f12 = contact, f3/f15 = down (lowest), f9/f21 = high (highest)
        # -sin(2*ph) is lowest at ph = pi/4 (f3) and 5pi/4 (f15), highest at 3pi/4 (f9) and 7pi/4 (f21)!
        bob = -math.sin(2.0 * ph)
        pel_oz = -2.75 + 1.15 * bob   # range: -3.90 (down) to -1.60 (high) -> always reachable!
        # Lateral weight shift toward stance leg (+X = L during f0..12, -X = R during f12..24)
        lat = math.sin(ph)
        pel_ox = 1.45 * lat
        pel_oy = -0.35 * math.cos(2.0 * ph)

        pel_rx = 4.5 + 1.5 * math.cos(2.0 * ph)
        pel_ry = -2.8 * lat             # hip drop on swing side
        pel_rz = -7.5 * math.cos(ph)    # L hip forward at f0 (-Z? wait: +Z rotates +X toward +Y(back), so -Z moves L(+X) forward(-Y)!)

        pel_pos = PIVOT["Pelvis"] + np.array([pel_ox, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, pel_ry, pel_rz)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), round(pel_ry, 4), round(pel_rz, 4)]
        tr["Pelvis"][f]["offset"] = [round(pel_ox, 4), round(pel_oy, 4), round(pel_oz, 4)]

        # Spine counter-rotation & subtle vertical bob lag
        sp_rx = 3.5 + 1.2 * math.cos(2.0 * ph - 0.4)
        sp_ry = 2.2 * lat
        sp_rz = 10.5 * math.cos(ph)
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), round(sp_ry, 4), round(sp_rz, 4)]

        # Head stabilizes forward gaze
        hd_rx = -5.5 - 1.2 * math.cos(2.0 * ph - 0.6)
        hd_ry = -0.8 * lat
        hd_rz = -3.5 * math.cos(ph)
        tr["Head"][f]["euler"] = [round(hd_rx, 4), round(hd_ry, 4), round(hd_rz, 4)]

        # Arms: opposite phase to legs (at f0, L leg forward -> R arm forward (-X), L arm back (+X))
        # Slight phase lag on forearm for natural pendulum follow-through
        arm_r_rx = -24.0 * math.cos(ph) - 2.0
        arm_l_rx = 24.0 * math.cos(ph) - 2.0
        # Bring arms slightly inward from 30.5° A-pose so walk looks natural, not stiff A-pose
        ua_ry_in = 10.0
        fa_r_rx = -18.0 - 11.0 * math.cos(ph - 0.45)
        fa_l_rx = -18.0 + 11.0 * math.cos(ph - 0.45)
        ha_r_rx = -4.0 - 4.0 * math.cos(ph - 0.75)
        ha_l_rx = -4.0 + 4.0 * math.cos(ph - 0.75)

        tr["UpperArm_R"][f]["euler"] = [round(arm_r_rx, 4), round(-ua_ry_in, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_r_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(ha_r_rx, 4), 0.0, 0.0]

        tr["UpperArm_L"][f]["euler"] = [round(arm_l_rx, 4), round(ua_ry_in, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_l_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(ha_l_rx, 4), 0.0, 0.0]

        # Legs IK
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
# 3. Dash (16f loop): 一定ベルト速度スタンスIK＋明確な滞空期＋力強い前傾＆腕振り
# ---------------------------------------------------------------------------
def gen_dash() -> dict:
    frames = 16
    tr = init_tracks(frames)

    # 1 step = 8f: stance = 4.5f (f0..f4 grounded), flight = 3.5f (f5..f7 both airborne)
    # Belt speed = 4.2 vox/frame (~1.44 m/s -> stride = 16*4.2 = 67.2 vox = 0.96 m)
    v_belt = 4.2
    stance_end = 4.0  # f0, f1, f2, f3, f4 grounded (5 frames = 4 steps)
    # Center of stance slightly behind pelvis for forward-leaning dash
    y_touch = 48.0 - 7.0               # 41.0 (touchdown forward)
    y_toeoff = y_touch + v_belt * stance_end  # 41.0 + 16.8 = 57.8 (toe-off backward)

    def foot_state_dash(phase_f: float, side: str) -> Tuple[np.ndarray, np.ndarray]:
        pf = phase_f % 16.0
        x_base = 56.0 if side == "L" else 40.0
        fname = f"Foot_{side}"

        if pf <= stance_end:
            # Stance: exact constant backward belt speed!
            u = pf / stance_end
            y_sole = y_touch + v_belt * pf
            # Midfoot strike -> flat -> strong toe-off push
            if u < 0.3:
                pitch = -4.0 * (1.0 - smoothstep(u / 0.3))
            elif u > 0.6:
                pitch = 24.0 * smoothstep((u - 0.6) / 0.4)
            else:
                pitch = 0.0
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw)
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw
        else:
            # Swing phase (4..16, duration 12f):
            # 4..8: rear kick-up / heel fold, 8..13: high knee drive forward, 13..16: descend to strike
            u = (pf - stance_end) / (16.0 - stance_end)
            # Smooth C1 trajectory for y_sole that matches velocity at u=0 (+v_belt) and u=1 (+v_belt)
            # Use Hermite interpolation with dt = 12 frames!
            dt = 16.0 - stance_end
            m0 = v_belt * 0.45  # trailing kick momentum
            m1 = v_belt * 0.55  # paw-back before landing
            u2 = u * u
            u3 = u2 * u
            h00 = 2 * u3 - 3 * u2 + 1
            h10 = u3 - 2 * u2 + u
            h01 = -2 * u3 + 3 * u2
            h11 = u3 - u2
            y_sole = h00 * y_toeoff + h10 * dt * m0 + h01 * y_touch + h11 * dt * m1

            # High foot clearance arc (peaks around u=0.45 at 11.5 vox)
            lift = 11.5 * (math.sin(math.pi * u) ** 1.15)
            # Pitch: toe-off (+24) -> relaxed plantar (+18) -> dorsiflex (-4)
            if u < 0.35:
                pitch = 24.0 * (1.0 - smoothstep(u / 0.35)) + 16.0 * smoothstep(u / 0.35)
            else:
                pitch = 16.0 * (1.0 - smoothstep((u - 0.35) / 0.65)) - 4.0 * smoothstep((u - 0.35) / 0.65)
            q_fw = ref.euler_xyz_to_quat_vox(pitch, 0.0, 0.0)
            z_ankle = -foot_min_rel_z(fname, q_fw) + lift
            sole_rel = ref.quat_rotate(q_fw, np.array([0.0, -2.0, -8.0]))
            y_ankle = y_sole - sole_rel[1] - 2.0
            return np.array([x_base, y_ankle, z_ankle], dtype=np.float64), q_fw

    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        # Pelvis vertical bounce: lowest at mid-stance (f2, f10), highest at mid-flight (f6, f14)
        # -sin(2*ph) is lowest at f2, f10 and highest at f6, f14!
        bob = -math.sin(2.0 * ph)
        pel_oz = -1.8 + 3.2 * bob  # -5.0 (mid-stance absorb) to +1.4 (flight apex)
        lat = math.sin(ph + 0.4)
        pel_ox = 1.1 * lat
        pel_oy = -1.2 - 0.5 * math.cos(2.0 * ph)

        pel_rx = 16.5 + 2.0 * math.cos(2.0 * ph)
        pel_ry = -3.2 * lat
        pel_rz = -10.5 * math.cos(ph)

        pel_pos = PIVOT["Pelvis"] + np.array([pel_ox, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, pel_ry, pel_rz)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), round(pel_ry, 4), round(pel_rz, 4)]
        tr["Pelvis"][f]["offset"] = [round(pel_ox, 4), round(pel_oy, 4), round(pel_oz, 4)]

        # Spine strong forward lean + counter-twist
        sp_rx = 12.0 + 1.5 * math.cos(2.0 * ph - 0.3)
        sp_ry = 2.5 * lat
        sp_rz = 14.5 * math.cos(ph)
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), round(sp_ry, 4), round(sp_rz, 4)]

        # Head looks straight ahead despite strong torso lean
        hd_rx = -22.0 - 2.0 * math.cos(2.0 * ph - 0.5)
        hd_ry = -1.0 * lat
        hd_rz = -5.5 * math.cos(ph)
        tr["Head"][f]["euler"] = [round(hd_rx, 4), round(hd_ry, 4), round(hd_rz, 4)]

        # Energetic running arm pump (inward tucked elbows, strong swing)
        arm_r_rx = -46.0 * math.cos(ph) - 4.0
        arm_l_rx = 46.0 * math.cos(ph) - 4.0
        ua_ry_in = 14.0
        fa_r_rx = -64.0 - 16.0 * math.cos(ph - 0.35)
        fa_l_rx = -64.0 + 16.0 * math.cos(ph - 0.35)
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

        el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ank_l, qf_l, knee_yaw_deg=1.0)
        er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ank_r, qf_r, knee_yaw_deg=-1.0)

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
# 4. Jump (28f non-loop): 接地完全IKロック＋物理放物線滞空＋スナップゼロ
# ---------------------------------------------------------------------------
def gen_jump() -> dict:
    frames = 28
    tr = init_tracks(frames)

    # Phases:
    # f0..f6   : Anticipation crouch (both feet strictly locked at Y=0, Z=48.0 -> 0 slip!)
    # f6..f8   : Takeoff push-off (feet stay planted through f7, lift off at f8)
    # f8..f20  : Airborne parabola (12 frames in air, apex at f14, peak Pelvis +14.5 vox)
    # f20..f23 : Landing impact absorption (both feet touch down at f20 and lock immediately -> 0 slip!)
    # f23..f28 : Smooth recovery to neutral standing
    ankle_l_ground = np.array([56.5, 48.0, 8.0], dtype=np.float64)
    ankle_r_ground = np.array([39.5, 48.0, 8.0], dtype=np.float64)

    for f in range(frames + 1):
        # 1) Pelvis trajectory & torso angles
        if f <= 6:
            # Crouch down (anticipation)
            u = smootherstep(f / 6.0)
            pel_oz = -1.0 - 5.2 * u         # -1.0 -> -6.2 vox
            pel_oy = 1.6 * u                # hips shift slightly back for balance
            pel_rx = 1.0 + 16.0 * u
            sp_rx = -0.5 + 13.5 * u
            hd_rx = -0.5 - 14.5 * u
            # Arms swing back
            ua_rx = -2.0 + 34.0 * u
            ua_ry = 6.0 - 6.0 * u
            fa_rx = -8.0 - 18.0 * u
        elif f <= 8:
            # Explosive takeoff extension (f6 -> f8)
            u = smoothstep((f - 6.0) / 2.0)
            pel_oz = -6.2 + 5.8 * u         # -6.2 -> -0.4 vox
            pel_oy = 1.6 * (1.0 - u)
            pel_rx = 17.0 - 15.0 * u        # 17 -> 2
            sp_rx = 13.0 - 14.0 * u         # 13 -> -1
            hd_rx = -15.0 + 14.0 * u        # -15 -> -1
            # Arms swing forward & up smoothly
            ua_rx = 32.0 - 72.0 * u         # 32 -> -40 (36 deg/f max? Let's keep it gentle)
            ua_ry = 0.0 - 6.0 * u
            fa_rx = -26.0 - 8.0 * u
        elif f <= 20:
            # Exact physical parabola from f8 (pel_oz = -0.4) to f20 (pel_oz = -0.4), apex at f14 (+14.6)
            u = (f - 8.0) / 12.0            # 0..1
            parab = 4.0 * u * (1.0 - u)     # 0 at f8, 1 at f14, 0 at f20
            pel_oz = -0.4 + 15.0 * parab
            pel_oy = -0.8 * parab
            pel_rx = 2.0 - 8.0 * parab + 4.0 * u
            sp_rx = -1.0 - 6.0 * parab + 6.0 * u
            hd_rx = -1.0 + 7.0 * parab - 5.0 * u
            # Arms reach up near apex then prepare for landing (smooth, no snaps!)
            ua_rx = -40.0 - 30.0 * parab + 38.0 * smoothstep(max(0.0, (u - 0.55) / 0.45))
            ua_ry = -6.0 - 6.0 * parab + 8.0 * smoothstep(max(0.0, (u - 0.55) / 0.45))
            fa_rx = -34.0 + 4.0 * parab + 10.0 * smoothstep(max(0.0, (u - 0.55) / 0.45))
        elif f <= 23:
            # Landing absorption squash (f20 -> f23)
            u = smoothstep((f - 20.0) / 3.0)
            pel_oz = -0.4 - 5.8 * u         # -0.4 -> -6.2 vox
            pel_oy = 1.5 * u
            pel_rx = 6.0 + 12.0 * u         # 6 -> 18
            sp_rx = 5.0 + 9.0 * u           # 5 -> 14
            hd_rx = -6.0 - 8.0 * u          # -6 -> -14
            # Arms swing down & slightly back for landing balance
            ua_rx = -2.0 + 24.0 * u
            ua_ry = 2.0 + 2.0 * u
            fa_rx = -20.0 - 8.0 * u
        else:
            # Recovery (f23 -> f28)
            u = smootherstep((f - 23.0) / 5.0)
            pel_oz = -6.2 + 5.2 * u         # -6.2 -> -1.0
            pel_oy = 1.5 * (1.0 - u)
            pel_rx = 18.0 - 17.0 * u        # 18 -> 1.0
            sp_rx = 14.0 - 14.5 * u         # 14 -> -0.5
            hd_rx = -14.0 + 13.5 * u        # -14 -> -0.5
            ua_rx = 22.0 - 24.0 * u         # 22 -> -2.0
            ua_ry = 4.0 + 2.0 * u           # 4 -> 6.0
            fa_rx = -28.0 + 20.0 * u        # -28 -> -8.0

        pel_pos = PIVOT["Pelvis"] + np.array([0.0, pel_oy, pel_oz])
        q_pel = ref.euler_xyz_to_quat_vox(pel_rx, 0.0, 0.0)

        tr["Pelvis"][f]["euler"] = [round(pel_rx, 4), 0.0, 0.0]
        tr["Pelvis"][f]["offset"] = [0.0, round(pel_oy, 4), round(pel_oz, 4)]
        tr["Spine"][f]["euler"] = [round(sp_rx, 4), 0.0, 0.0]
        tr["Head"][f]["euler"] = [round(hd_rx, 4), 0.0, 0.0]

        tr["UpperArm_L"][f]["euler"] = [round(ua_rx, 4), round(ua_ry, 4), 0.0]
        tr["Forearm_L"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_L"][f]["euler"] = [round(fa_rx * 0.2, 4), 0.0, 0.0]

        tr["UpperArm_R"][f]["euler"] = [round(ua_rx, 4), round(-ua_ry, 4), 0.0]
        tr["Forearm_R"][f]["euler"] = [round(fa_rx, 4), 0.0, 0.0]
        tr["Hand_R"][f]["euler"] = [round(fa_rx * 0.2, 4), 0.0, 0.0]

        # 2) Feet: locked to ground on f0..f7 and f20..f28; airborne tucked pose on f8..f19
        if f <= 7 or f >= 20:
            # Grounded: strict IK lock -> 0.00 vox slip!
            q_fl = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)
            q_fr = ref.euler_xyz_to_quat_vox(0.0, 0.0, 0.0)
            el_t, el_s, el_f = solve_leg_ik("L", pel_pos, q_pel, ankle_l_ground, q_fl, knee_yaw_deg=1.5)
            er_t, er_s, er_f = solve_leg_ik("R", pel_pos, q_pel, ankle_r_ground, q_fr, knee_yaw_deg=-1.5)
        else:
            # Airborne (f8..f19): smooth tuck & slight asymmetry (L higher tuck, R slightly trailing)
            u = (f - 7.0) / 13.0  # 0 at f7, 1 at f20
            air_w = math.sin(math.pi * u) ** 0.85
            # Left foot: higher tuck forward-up
            ank_l = np.array([
                56.5,
                48.0 - 2.5 * air_w,
                8.0 + max(0.8, pel_oz + 4.8 * air_w),
            ], dtype=np.float64)
            # Right foot: slightly trailing behind
            ank_r = np.array([
                39.5,
                48.0 + 3.0 * air_w,
                8.0 + max(0.8, pel_oz + 2.8 * air_w),
            ], dtype=np.float64)
            q_fl = ref.euler_xyz_to_quat_vox(20.0 * air_w, 0.0, 0.0)
            q_fr = ref.euler_xyz_to_quat_vox(26.0 * air_w, 0.0, 0.0)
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
    out_path = Path(__file__).resolve().parent / "animations_iter1.json"
    cfg = {
        "schema_version": "1.0",
        "fps": FPS,
        "description": "Single-Agent Control Iter 1: 2-bone IK grounding + virtual belt locomotion + parabolic jump.",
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
