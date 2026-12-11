#!/usr/bin/env python3
"""Round 1 (Breakdowns, Splining & Polish) generator for voxel_base3h_ref Dash v2.

Applies all Agent B pre-splining key-pose fixes and generates splined,
Veloren-shaped non-sinusoidal Dash clips for:
  - Candidate A (Natural Run, 20f @ 24fps)      -> exp_v2/round1_candA/voxel_base3h_ref.glb
  - Candidate B (Dynamic Sprint, 16f @ 24fps)   -> exp_v2/round1_candB/voxel_base3h_ref.glb
  - Candidate C (Stylized RPG Dash, 14f @ 24fps)-> exp_v2/round1_candC/voxel_base3h_ref.glb

Preserves Idle, Walk, and Jump 100% identically from exp_v2/baseline1/anim_round4.json.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

V2_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = V2_ROOT.parent
REPO_SCRIPTS = WORKSPACE_ROOT / "repo" / "pixel-to-voxel-pipeline" / "scripts"
EXP_V1_SCRIPTS = WORKSPACE_ROOT / "exp" / "scripts"

sys.path.insert(0, str(REPO_SCRIPTS))
sys.path.insert(0, str(EXP_V1_SCRIPTS))

import build_voxel_base3h_ref as ref  # noqa: E402
from exp_builder import build_from_anim_json  # noqa: E402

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

ACTIVE_BONES = [
    "Pelvis", "Spine", "Head",
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
]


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
) -> Tuple[Dict[str, List[float]], float]:
    R_pelvis = euler_to_mat_vox(*pelvis_euler)
    P_pelvis = PIVOT["Pelvis"] + pelvis_offset
    hip_local = PIVOT[f"Thigh_{side}"] - PIVOT["Pelvis"]
    H = P_pelvis + R_pelvis @ hip_local

    d_vec = ankle_target - H
    d = float(np.linalg.norm(d_vec))
    d_min = abs(L1 - L2) + 0.1
    d_max = L1 + L2 - 0.12
    d_clamped = float(np.clip(d, d_min, d_max))
    e_dir = d_vec / max(d, 1e-9)
    A_eff = H + e_dir * d_clamped

    cos_a = float(np.clip((L1 * L1 + d_clamped * d_clamped - L2 * L2) / (2.0 * L1 * d_clamped), -1.0, 1.0))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))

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

    cos_knee = float(np.clip(np.dot(zt, zs), -1.0, 1.0))
    knee_flex_deg = math.degrees(math.acos(cos_knee))

    return {
        f"Thigh_{side}": mat_to_euler_vox(R_thigh_local),
        f"Shin_{side}": mat_to_euler_vox(R_shin_local),
        f"Foot_{side}": mat_to_euler_vox(R_foot_local),
    }, knee_flex_deg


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


def veloren_wave(phase_rad: float, shape: float = 1.4) -> float:
    """Non-sinusoidal Veloren-style wave: lingers near peaks, snaps briskly through zero."""
    s = math.sin(phase_rad)
    return s / math.sqrt(1.0 + shape * (1.0 - s * s) + 1e-9)


def veloren_cos(phase_rad: float, shape: float = 1.4) -> float:
    return veloren_wave(phase_rad + 0.5 * math.pi, shape=shape)


def _foot_trajectory(
    phase_f: float,
    side: str,
    frames: int,
    t_stance: float,
    v_belt: float,
    y_start: float,
    t_kick: float,
    y_kick: float,
    z_kick: float,
    t_reach: float,
    y_reach: float,
    z_reach: float,
    z_pass: float,
    x_clear: float,
    pitch_contact: float,
    pitch_push: float,
    pitch_kick: float,
) -> Tuple[Tuple[float, float], float, Tuple[float, float, float]]:
    p = phase_f % float(frames)
    y_end = y_start + t_stance * v_belt
    base_x = float(FOOT_SOLE_BIND[side][0])
    base_y = float(FOOT_SOLE_BIND[side][1])
    sgn = 1.0 if side == "L" else -1.0

    if p <= t_stance:
        sole_y = base_y + y_start + p * v_belt
        sole_x = base_x
        min_z = 0.0
        u = p / max(t_stance, 1e-6)
        if u <= 0.30:
            pitch = lerp(pitch_contact, 0.0, smoothstep(u / 0.30))
        elif u <= 0.65:
            pitch = lerp(0.0, 8.0, smoothstep((u - 0.30) / 0.35))
        else:
            pitch = lerp(8.0, pitch_push, smoothstep((u - 0.65) / 0.35))
    else:
        if p <= t_kick:
            u = (p - t_stance) / max(t_kick - t_stance, 1e-6)
            sole_y = base_y + hermite(u, y_end, y_kick, (t_kick - t_stance) * v_belt, 0.0)
            min_z = hermite(u, 0.0, z_kick, 4.5, 0.0)
            pitch = lerp(pitch_push, pitch_kick, smoothstep(u))
        elif p <= t_reach:
            u = (p - t_kick) / max(t_reach - t_kick, 1e-6)
            sole_y = base_y + hermite(u, y_kick, y_reach, 0.0, 0.0)
            t_mid = 0.5 * (t_kick + t_reach)
            if p <= t_mid:
                um = (p - t_kick) / max(t_mid - t_kick, 1e-6)
                min_z = hermite(um, z_kick, z_pass, 0.0, -1.0)
            else:
                um = (p - t_mid) / max(t_reach - t_mid, 1e-6)
                min_z = hermite(um, z_pass, z_reach, -1.0, -1.2)
            pitch = lerp(pitch_kick, pitch_contact - 2.0, smootherstep(u))
        else:
            u = (p - t_reach) / max(float(frames) - t_reach, 1e-6)
            sole_y = base_y + hermite(u, y_reach, y_start, 0.0, (float(frames) - t_reach) * v_belt)
            min_z = max(0.0, hermite(u, z_reach, 0.0, -1.2, -2.5))
            pitch = lerp(pitch_contact - 2.0, pitch_contact, smoothstep(u))

        u_all = (p - t_stance) / max(float(frames) - t_stance, 1e-6)
        sole_x = base_x + sgn * x_clear * (math.sin(math.pi * u_all) ** 1.4)

    return (sole_x, sole_y), min_z, (pitch, 0.0, 0.0)


def _pack_frame(tracks: Dict[str, List[dict]], f: int, frame_map: Dict[str, Tuple[List[float], List[float]]]) -> None:
    for bn in ACTIVE_BONES:
        eul, off = frame_map[bn]
        entry: Dict[str, Any] = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
        if any(abs(v) > 1e-6 for v in off):
            entry["offset"] = [round(float(v), 4) for v in off]
        tracks[bn].append(entry)


# ---------------------------------------------------------------------------
# Candidate A: Natural Run (20f @ 24fps = 0.833s)
# ---------------------------------------------------------------------------
def generate_candA() -> dict:
    frames = 20
    tracks: Dict[str, List[dict]] = {bn: [] for bn in ACTIVE_BONES}
    t_stance = 7.0
    v_belt = 3.55  # vox/f -> ~1.22 m/s
    y_start = -10.5

    for f in range(frames + 1):
        fm = f % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        bounce_z = -0.75 - 1.65 * math.sin(2.0 * th)
        shift_x = 1.05 * math.sin(th + 0.35)
        shift_y = -0.25 * math.cos(2.0 * th)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)
        pel_eul = (
            10.0 + 1.2 * math.sin(2.0 * th + 0.1),
            -2.2 * math.sin(th + 0.35),
            -7.5 * veloren_cos(th - 0.15, shape=0.8),
        )
        spine_eul = (
            13.2 + 1.1 * math.sin(2.0 * th - 0.3),
            1.8 * math.sin(th + 0.2),
            10.5 * veloren_cos(th - 0.25, shape=0.8),
        )
        head_eul = (
            -15.6 - 1.8 * math.sin(2.0 * th - 0.6),
            0.4 * math.sin(th),
            -3.0 * veloren_cos(th - 0.3, shape=0.8),
        )

        arm_r_x = -42.5 * veloren_cos(th - 0.20, shape=1.0) - 2.5
        arm_l_x = 42.5 * veloren_cos(th - 0.20, shape=1.0) - 2.5
        fore_r_x = -38.0 - 11.0 * math.cos(th - 0.70)
        fore_l_x = -38.0 + 11.0 * math.cos(th - 0.70)

        arm_l_eul = [arm_l_x, 14.0, -2.0 * math.cos(th - 0.2)]
        fore_l_eul = [min(-18.0, fore_l_x), 0.0, 0.0]
        arm_r_eul = [arm_r_x, -14.0, 2.0 * math.cos(th - 0.2)]
        fore_r_eul = [min(-18.0, fore_r_x), 0.0, 0.0]

        leg_euls = {}
        for side, phase_off in (("L", 0.0), ("R", 10.0)):
            sole_xy, min_z, foot_eul = _foot_trajectory(
                fm + phase_off, side, frames,
                t_stance=t_stance, v_belt=v_belt, y_start=y_start,
                t_kick=9.5, y_kick=15.2, z_kick=7.8,
                t_reach=16.5, y_reach=-12.2, z_reach=4.2,
                z_pass=6.8, x_clear=0.9,
                pitch_contact=-10.0, pitch_push=21.0, pitch_kick=30.0,
            )
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, min_z, foot_eul)
            ik_res, _ = solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot)
            leg_euls.update(ik_res)

        frame_map = {
            "Pelvis": (list(pel_eul), pel_off.tolist()),
            "Spine": (list(spine_eul), [0.0, 0.0, 0.0]),
            "Head": (list(head_eul), [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": ([-4.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": ([-4.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
        }
        for bn, eul in leg_euls.items():
            frame_map[bn] = (eul, [0.0, 0.0, 0.0])
        _pack_frame(tracks, f, frame_map)

    return enforce_dense_floor_zero({
        "frames": frames,
        "loop": True,
        "peak": 8,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    })


# ---------------------------------------------------------------------------
# Candidate B: Dynamic Sprint (16f @ 24fps = 0.667s)
# ---------------------------------------------------------------------------
def generate_candB() -> dict:
    frames = 16
    tracks: Dict[str, List[dict]] = {bn: [] for bn in ACTIVE_BONES}
    t_stance = 5.0
    v_belt = 4.95  # vox/f -> ~1.70 m/s
    y_start = -10.0

    for f in range(frames + 1):
        fm = (f + 1.0) % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        # Compressed vertical travel ~3.1 vox -> head_y_range <= 4.0 vox
        bounce_z = -0.55 - 1.55 * math.sin(2.0 * th + 0.15)
        shift_x = 1.10 * math.sin(th + 0.35)
        shift_y = -0.30 * math.cos(2.0 * th + 0.15)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)
        pel_eul = (
            14.2 + 1.2 * math.sin(2.0 * th + 0.20),
            -3.0 * math.sin(th + 0.35),
            -11.0 * veloren_cos(th - 0.15, shape=1.0),
        )
        spine_eul = (
            15.8 + 1.0 * math.sin(2.0 * th - 0.25),
            2.6 * math.sin(th + 0.20),
            16.0 * veloren_cos(th - 0.25, shape=1.0),
        )
        head_eul = (
            -19.5 - 1.6 * math.sin(2.0 * th - 0.55),
            0.5 * math.sin(th),
            -5.0 * veloren_cos(th - 0.30, shape=1.0),
        )

        # Open forearms (-54..-82) & ±16.5° shoulder splay -> zero Pelvis|Forearm collision
        arm_r_x = -54.0 * veloren_cos(th - 0.15, shape=1.2) - 4.0
        arm_l_x = 54.0 * veloren_cos(th - 0.15, shape=1.2) - 4.0
        fore_r_x = -68.0 - 13.0 * math.cos(th - 0.55)
        fore_l_x = -68.0 + 13.0 * math.cos(th - 0.55)

        arm_l_eul = [arm_l_x, 16.5, -3.0 * math.cos(th - 0.15)]
        fore_l_eul = [min(-48.0, fore_l_x), 0.0, 0.0]
        arm_r_eul = [arm_r_x, -16.5, 3.0 * math.cos(th - 0.15)]
        fore_r_eul = [min(-48.0, fore_r_x), 0.0, 0.0]

        leg_euls = {}
        for side, phase_off in (("L", 0.0), ("R", 8.0)):
            sole_xy, min_z, foot_eul = _foot_trajectory(
                fm + phase_off, side, frames,
                t_stance=t_stance, v_belt=v_belt, y_start=y_start,
                t_kick=7.8, y_kick=15.8, z_kick=11.6,
                t_reach=13.2, y_reach=-11.8, z_reach=5.2,
                z_pass=8.4, x_clear=1.2,
                pitch_contact=-8.0, pitch_push=23.5, pitch_kick=36.0,
            )
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, min_z, foot_eul)
            ik_res, _ = solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot)
            leg_euls.update(ik_res)

        frame_map = {
            "Pelvis": (list(pel_eul), pel_off.tolist()),
            "Spine": (list(spine_eul), [0.0, 0.0, 0.0]),
            "Head": (list(head_eul), [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": ([-5.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": ([-5.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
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
# Candidate C: Stylized RPG Dash (14f @ 24fps = 0.583s)
# ---------------------------------------------------------------------------
def generate_candC() -> dict:
    frames = 14
    tracks: Dict[str, List[dict]] = {bn: [] for bn in ACTIVE_BONES}
    t_stance = 4.2
    v_belt = 5.90  # vox/f -> ~2.02 m/s
    y_start = -10.0

    for f in range(frames + 1):
        fm = (f + 1.0) % frames
        u = fm / float(frames)
        th = 2.0 * math.pi * u

        # Compressed vertical travel ~3.3 vox -> head_y_range <= 4.2 vox; lateral sway ±1.05 vox
        bounce_z = -0.45 - 1.65 * math.sin(2.0 * th + 0.20)
        shift_x = 1.05 * math.sin(th + 0.35)
        shift_y = -0.30 * math.cos(2.0 * th + 0.20)

        pel_off = np.array([shift_x, shift_y, bounce_z], dtype=np.float64)
        pel_eul = (
            15.0 + 1.2 * math.sin(2.0 * th + 0.25),
            -3.5 * math.sin(th + 0.35),
            -12.0 * veloren_cos(th - 0.15, shape=1.3),
        )
        spine_eul = (
            15.5 + 1.0 * math.sin(2.0 * th - 0.20),
            3.0 * math.sin(th + 0.20),
            18.0 * veloren_cos(th - 0.25, shape=1.3),
        )
        head_eul = (
            -20.5 - 1.7 * math.sin(2.0 * th - 0.50),
            0.5 * math.sin(th),
            -6.0 * veloren_cos(th - 0.30, shape=1.3),
        )

        # Big readable RPG arcs with ±18.5° shoulder splay -> zero Pelvis|Forearm collision
        arm_r_x = -62.0 * veloren_cos(th - 0.15, shape=1.3) - 4.0
        arm_l_x = 62.0 * veloren_cos(th - 0.15, shape=1.3) - 4.0
        fore_r_x = -50.0 - 18.0 * math.cos(th - 0.50)
        fore_l_x = -50.0 + 18.0 * math.cos(th - 0.50)

        arm_l_eul = [arm_l_x, 18.5, -4.0 * math.cos(th - 0.15)]
        fore_l_eul = [min(-28.0, fore_l_x), 0.0, 0.0]
        arm_r_eul = [arm_r_x, -18.5, 4.0 * math.cos(th - 0.15)]
        fore_r_eul = [min(-28.0, fore_r_x), 0.0, 0.0]

        leg_euls = {}
        for side, phase_off in (("L", 0.0), ("R", 7.0)):
            sole_xy, min_z, foot_eul = _foot_trajectory(
                fm + phase_off, side, frames,
                t_stance=t_stance, v_belt=v_belt, y_start=y_start,
                t_kick=6.8, y_kick=16.0, z_kick=11.6,
                t_reach=11.6, y_reach=-12.0, z_reach=5.2,
                z_pass=8.2, x_clear=1.35,
                pitch_contact=-10.0, pitch_push=24.0, pitch_kick=38.0,
            )
            ankle_t, R_foot = ankle_target_from_sole(side, sole_xy, min_z, foot_eul)
            ik_res, _ = solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot)
            leg_euls.update(ik_res)

        frame_map = {
            "Pelvis": (list(pel_eul), pel_off.tolist()),
            "Spine": (list(spine_eul), [0.0, 0.0, 0.0]),
            "Head": (list(head_eul), [0.0, 0.0, 0.0]),
            "UpperArm_L": (arm_l_eul, [0.0, 0.0, 0.0]),
            "Forearm_L": (fore_l_eul, [0.0, 0.0, 0.0]),
            "Hand_L": ([-5.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
            "UpperArm_R": (arm_r_eul, [0.0, 0.0, 0.0]),
            "Forearm_R": (fore_r_eul, [0.0, 0.0, 0.0]),
            "Hand_R": ([-5.0, 0.0, 0.0], [0.0, 0.0, 0.0]),
        }
        for bn, eul in leg_euls.items():
            frame_map[bn] = (eul, [0.0, 0.0, 0.0])
        _pack_frame(tracks, f, frame_map)

    return enforce_dense_floor_zero({
        "frames": frames,
        "loop": True,
        "peak": 5,
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    })


def main() -> None:
    baseline_anim = json.loads((V2_ROOT / "baseline1" / "anim_round4.json").read_text(encoding="utf-8"))

    configs = [
        ("candA", "round1_candA", "Candidate A (Natural Run)", generate_candA),
        ("candB", "round1_candB", "Candidate B (Dynamic Sprint)", generate_candB),
        ("candC", "round1_candC", "Candidate C (Stylized RPG Dash)", generate_candC),
    ]
    for cid, dir_name, label, gen_fn in configs:
        out_dir = V2_ROOT / dir_name
        out_dir.mkdir(parents=True, exist_ok=True)
        anim_cfg = copy.deepcopy(baseline_anim)
        anim_cfg["description"] = f"Round 1 Splined & Polished: {label}"
        anim_cfg["clips"]["Dash"] = gen_fn()

        anim_path = out_dir / "anim_round1.json"
        anim_path.write_text(json.dumps(anim_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        build_from_anim_json(anim_path, out_dir, glb_name="voxel_base3h_ref.glb")
        print(f"Built {cid} -> {out_dir / 'voxel_base3h_ref.glb'} | frames={anim_cfg['clips']['Dash']['frames']}")


if __name__ == "__main__":
    main()
