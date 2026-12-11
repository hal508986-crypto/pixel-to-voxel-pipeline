#!/usr/bin/env python3
"""Stage 1: Key-Pose Blocking generator for voxel_base3h_ref Dash v2 (Candidates A, B, C).

Generates stepped/keyframe-only blocking GLBs and key-pose contact sheets
with explicit L & R phase labels for:
  - Candidate A (Natural Run, 20f @ 24fps)  -> exp_v2/round1_candA/
  - Candidate B (Dynamic Sprint, 16f @ 24fps) -> exp_v2/round1_candB/
  - Candidate C (Stylized RPG Dash, 14f @ 24fps) -> exp_v2/round1_candC/

Preserves Idle, Walk, and Jump identically from exp_v2/baseline1/anim_round4.json.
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
EXP_V2_SCRIPTS = V2_ROOT / "scripts"

sys.path.insert(0, str(REPO_SCRIPTS))
sys.path.insert(0, str(EXP_V1_SCRIPTS))
sys.path.insert(0, str(EXP_V2_SCRIPTS))

import build_voxel_base3h_ref as ref  # noqa: E402
from exp_builder import build_from_anim_json  # noqa: E402
from exp_render import FastGLBRenderer  # noqa: E402
from exp_v2_render import render_keypose_sheet  # noqa: E402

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
    d_max = L1 + L2 - 0.15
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


def solve_pose(pose_def: dict) -> Tuple[Dict[str, Tuple[List[float], List[float]]], dict]:
    """Convert an intuitive key-pose spec into per-bone euler/offset + diagnostics."""
    pel_off = np.array(pose_def["pel_off"], dtype=np.float64)
    pel_eul = tuple(float(v) for v in pose_def["pel_eul"])
    spine_eul = [float(v) for v in pose_def["spine_eul"]]
    head_eul = [float(v) for v in pose_def["head_eul"]]

    leg_euls: Dict[str, List[float]] = {}
    knee_flex = {}
    for side in ("L", "R"):
        ld = pose_def[f"foot_{side}"]
        sx = float(FOOT_SOLE_BIND[side][0]) + float(ld.get("dx", 0.0))
        sy = float(FOOT_SOLE_BIND[side][1]) + float(ld["dy"])
        sz = float(ld["min_z"])
        fp = float(ld["pitch"])
        ankle_t, R_foot = ankle_target_from_sole(side, (sx, sy), sz, (fp, 0.0, 0.0))
        ik_res, k_deg = solve_leg_ik(side, pel_off, pel_eul, ankle_t, R_foot)
        leg_euls.update(ik_res)
        knee_flex[side] = round(k_deg, 1)

    frame_map: Dict[str, Tuple[List[float], List[float]]] = {
        "Pelvis": (list(pel_eul), pel_off.tolist()),
        "Spine": (spine_eul, [0.0, 0.0, 0.0]),
        "Head": (head_eul, [0.0, 0.0, 0.0]),
        "UpperArm_L": ([float(v) for v in pose_def["arm_L"]], [0.0, 0.0, 0.0]),
        "Forearm_L": ([float(v) for v in pose_def["fore_L"]], [0.0, 0.0, 0.0]),
        "Hand_L": ([float(v) for v in pose_def.get("hand_L", [-4.0, 0.0, 0.0])], [0.0, 0.0, 0.0]),
        "UpperArm_R": ([float(v) for v in pose_def["arm_R"]], [0.0, 0.0, 0.0]),
        "Forearm_R": ([float(v) for v in pose_def["fore_R"]], [0.0, 0.0, 0.0]),
        "Hand_R": ([float(v) for v in pose_def.get("hand_R", [-4.0, 0.0, 0.0])], [0.0, 0.0, 0.0]),
    }
    for bn, eul in leg_euls.items():
        frame_map[bn] = (eul, [0.0, 0.0, 0.0])

    world_chest_pitch = pel_eul[0] + spine_eul[0]
    world_head_pitch = world_chest_pitch + head_eul[0]
    diag = {
        "knee_flex_L_deg": knee_flex["L"],
        "knee_flex_R_deg": knee_flex["R"],
        "world_chest_pitch_deg": round(world_chest_pitch, 1),
        "world_head_pitch_deg": round(world_head_pitch, 1),
        "thigh_L_rx": round(leg_euls["Thigh_L"][0], 1),
        "thigh_R_rx": round(leg_euls["Thigh_R"][0], 1),
        "shin_L_rx": round(leg_euls["Shin_L"][0], 1),
        "shin_R_rx": round(leg_euls["Shin_R"][0], 1),
    }
    return frame_map, diag


def mirror_pose(pose_def: dict, label: str) -> dict:
    """Mirror an L-side key pose to the R-side key pose."""
    px, py, pz = pose_def["pel_off"]
    prx, pry, prz = pose_def["pel_eul"]
    srx, sry, srz = pose_def["spine_eul"]
    hrx, hry, hrz = pose_def["head_eul"]
    al_rx, al_ry, al_rz = pose_def["arm_L"]
    ar_rx, ar_ry, ar_rz = pose_def["arm_R"]
    fl_rx, fl_ry, fl_rz = pose_def["fore_L"]
    fr_rx, fr_ry, fr_rz = pose_def["fore_R"]
    hl = pose_def.get("hand_L", [-4.0, 0.0, 0.0])
    hr = pose_def.get("hand_R", [-4.0, 0.0, 0.0])
    fl = pose_def["foot_L"]
    fr = pose_def["foot_R"]

    return {
        "label": label,
        "pel_off": [-px, py, pz],
        "pel_eul": [prx, -pry, -prz],
        "spine_eul": [srx, -sry, -srz],
        "head_eul": [hrx, -hry, -hrz],
        "arm_L": [ar_rx, -ar_ry, -ar_rz],
        "arm_R": [al_rx, -al_ry, -al_rz],
        "fore_L": [fr_rx, -fr_ry, -fr_rz],
        "fore_R": [fl_rx, -fl_ry, -fl_rz],
        "hand_L": [hr[0], -hr[1], -hr[2]],
        "hand_R": [hl[0], -hl[1], -hl[2]],
        "foot_L": {"dx": -fr.get("dx", 0.0), "dy": fr["dy"], "min_z": fr["min_z"], "pitch": fr["pitch"]},
        "foot_R": {"dx": -fl.get("dx", 0.0), "dy": fl["dy"], "min_z": fl["min_z"], "pitch": fl["pitch"]},
    }


def build_candidate_specs() -> Dict[str, dict]:
    # -----------------------------------------------------------------------
    # Candidate A: Natural Run (20f @ 24fps = 0.833s, half-cycle = 10f)
    # Modest forward lean (~10° pelvis + ~13° spine = ~23° chest),
    # steady head (~7-8° world pitch), natural pendulum arms, suppressed bounce.
    # -----------------------------------------------------------------------
    candA_L = [
        {
            "frame": 0,
            "duration_frames": 2,
            "label": "Contact (L)",
            "pel_off": [0.9, 0.0, -0.8],
            "pel_eul": [10.0, -2.0, -7.5],
            "spine_eul": [13.0, 1.5, 10.5],
            "head_eul": [-15.5, 0.5, -3.0],
            "arm_L": [32.0, 13.0, -2.0],
            "fore_L": [-28.0, 0.0, 0.0],
            "arm_R": [-36.0, -13.0, 2.0],
            "fore_R": [-46.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": -9.5, "min_z": 0.0, "pitch": -11.0},
            "foot_R": {"dx": -0.6, "dy": 11.5, "min_z": 6.5, "pitch": 26.0},
        },
        {
            "frame": 2,
            "duration_frames": 2,
            "label": "Down (L)",
            "pel_off": [1.3, -0.3, -2.6],
            "pel_eul": [11.5, -2.5, -5.0],
            "spine_eul": [14.0, 2.0, 7.0],
            "head_eul": [-17.5, 0.5, -2.0],
            "arm_L": [20.0, 13.0, -1.0],
            "fore_L": [-32.0, 0.0, 0.0],
            "arm_R": [-24.0, -13.0, 1.0],
            "fore_R": [-44.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": -2.5, "min_z": 0.0, "pitch": 0.0},
            "foot_R": {"dx": -0.8, "dy": 6.8, "min_z": 7.6, "pitch": 24.0},
        },
        {
            "frame": 4,
            "duration_frames": 2,
            "label": "Passing (L)",
            "pel_off": [0.4, -0.1, -1.3],
            "pel_eul": [10.0, 0.0, 0.0],
            "spine_eul": [13.0, 0.0, 0.0],
            "head_eul": [-15.5, 0.0, 0.0],
            "arm_L": [-4.0, 13.0, 0.0],
            "fore_L": [-36.0, 0.0, 0.0],
            "arm_R": [4.0, -13.0, 0.0],
            "fore_R": [-36.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": 4.0, "min_z": 0.0, "pitch": 8.0},
            "foot_R": {"dx": -0.9, "dy": -0.5, "min_z": 7.0, "pitch": 8.0},
        },
        {
            "frame": 6,
            "duration_frames": 2,
            "label": "Push-off (L)",
            "pel_off": [-0.8, 0.2, 0.2],
            "pel_eul": [9.5, 2.0, 6.5],
            "spine_eul": [12.5, -1.5, -9.5],
            "head_eul": [-14.5, -0.5, 3.0],
            "arm_L": [-28.0, 13.0, 2.0],
            "fore_L": [-45.0, 0.0, 0.0],
            "arm_R": [26.0, -13.0, -2.0],
            "fore_R": [-30.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": 12.5, "min_z": 0.0, "pitch": 25.0},
            "foot_R": {"dx": -0.6, "dy": -8.5, "min_z": 5.5, "pitch": -6.0},
        },
        {
            "frame": 8,
            "duration_frames": 2,
            "label": "Flight (L->R)",
            "pel_off": [-1.0, 0.3, 0.9],
            "pel_eul": [9.5, 2.2, 8.0],
            "spine_eul": [12.5, -1.8, -11.0],
            "head_eul": [-14.5, -0.5, 3.0],
            "arm_L": [-38.0, 13.0, 2.5],
            "fore_L": [-48.0, 0.0, 0.0],
            "arm_R": [34.0, -13.0, -2.5],
            "fore_R": [-26.0, 0.0, 0.0],
            "foot_L": {"dx": 0.4, "dy": 13.0, "min_z": 6.2, "pitch": 30.0},
            "foot_R": {"dx": -0.2, "dy": -10.5, "min_z": 2.8, "pitch": -10.0},
        },
    ]

    # -----------------------------------------------------------------------
    # Candidate B: Dynamic Sprint (16f @ 24fps = 0.667s, half-cycle = 8f)
    # Clear athletic lean (~15° pelvis + ~18° spine = ~33° chest),
    # head counter-rotated (~11° world pitch), high knee drive & deep recovery tuck (~125-140°),
    # compact pumping sprint arms, crisp grounded-vs-airborne separation.
    # -----------------------------------------------------------------------
    candB_L = [
        {
            "frame": 0,
            "duration_frames": 1,
            "label": "Contact (L)",
            "pel_off": [1.0, 0.0, -1.0],
            "pel_eul": [15.0, -3.0, -11.0],
            "spine_eul": [18.0, 2.5, 16.0],
            "head_eul": [-22.0, 0.5, -5.0],
            "arm_L": [46.0, 12.0, -2.5],
            "fore_L": [-76.0, 0.0, 0.0],
            "arm_R": [-54.0, -12.0, 2.5],
            "fore_R": [-88.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": -10.0, "min_z": 0.0, "pitch": -8.0},
            "foot_R": {"dx": -0.8, "dy": 14.5, "min_z": 11.2, "pitch": 34.0},
        },
        {
            "frame": 1,
            "duration_frames": 2,
            "label": "Down (L)",
            "pel_off": [1.4, -0.4, -3.6],
            "pel_eul": [16.5, -3.5, -7.5],
            "spine_eul": [19.0, 3.0, 11.0],
            "head_eul": [-24.0, 0.5, -3.5],
            "arm_L": [30.0, 12.0, -1.5],
            "fore_L": [-80.0, 0.0, 0.0],
            "arm_R": [-36.0, -12.0, 1.5],
            "fore_R": [-86.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": -2.5, "min_z": 0.0, "pitch": 0.0},
            "foot_R": {"dx": -1.1, "dy": 9.2, "min_z": 12.0, "pitch": 32.0},
        },
        {
            "frame": 3,
            "duration_frames": 2,
            "label": "Passing (L)",
            "pel_off": [0.2, -0.2, -1.6],
            "pel_eul": [15.0, 0.0, 2.0],
            "spine_eul": [18.0, 0.0, -2.0],
            "head_eul": [-22.0, 0.0, 0.0],
            "arm_L": [-12.0, 12.0, 0.0],
            "fore_L": [-84.0, 0.0, 0.0],
            "arm_R": [10.0, -12.0, 0.0],
            "fore_R": [-80.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": 6.5, "min_z": 0.0, "pitch": 12.0},
            "foot_R": {"dx": -1.2, "dy": 2.0, "min_z": 10.0, "pitch": 14.0},
        },
        {
            "frame": 5,
            "duration_frames": 1,
            "label": "Push-off (L)",
            "pel_off": [-1.1, 0.3, 0.8],
            "pel_eul": [14.5, 3.0, 9.5],
            "spine_eul": [17.5, -2.5, -14.0],
            "head_eul": [-21.0, -0.5, 4.5],
            "arm_L": [-48.0, 12.0, 2.5],
            "fore_L": [-88.0, 0.0, 0.0],
            "arm_R": [42.0, -12.0, -2.5],
            "fore_R": [-78.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": 14.8, "min_z": 0.0, "pitch": 30.0},
            "foot_R": {"dx": -0.8, "dy": -10.8, "min_z": 7.5, "pitch": -4.0},
        },
        {
            "frame": 6,
            "duration_frames": 2,
            "label": "Flight (L->R)",
            "pel_off": [-1.2, 0.4, 1.8],
            "pel_eul": [14.5, 3.2, 11.5],
            "spine_eul": [17.5, -2.8, -16.5],
            "head_eul": [-21.0, -0.5, 5.0],
            "arm_L": [-58.0, 12.0, 3.0],
            "fore_L": [-88.0, 0.0, 0.0],
            "arm_R": [50.0, -12.0, -3.0],
            "fore_R": [-76.0, 0.0, 0.0],
            "foot_L": {"dx": 0.7, "dy": 15.5, "min_z": 10.8, "pitch": 38.0},
            "foot_R": {"dx": -0.3, "dy": -11.8, "min_z": 4.4, "pitch": -8.0},
        },
    ]

    # -----------------------------------------------------------------------
    # Candidate C: Stylized RPG Dash (14f @ 24fps = 0.583s, half-cycle = 7f)
    # Exaggerated chibi/RPG silhouette, snappy timing contrast (1f down, 2f passing, 2f hang-time),
    # big readable arm & leg arcs in quarter-view, expressive 3-head-tall appeal
    # without lumbar kink or head instability.
    # -----------------------------------------------------------------------
    candC_L = [
        {
            "frame": 0,
            "duration_frames": 1,
            "label": "Contact (L)",
            "pel_off": [1.1, 0.0, -1.2],
            "pel_eul": [15.5, -3.5, -11.5],
            "spine_eul": [16.5, 3.0, 17.5],
            "head_eul": [-22.0, 0.5, -6.0],
            "arm_L": [54.0, 16.0, -4.0],
            "fore_L": [-34.0, 0.0, 0.0],
            "arm_R": [-64.0, -16.0, 4.0],
            "fore_R": [-70.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": -10.8, "min_z": 0.0, "pitch": -10.0},
            "foot_R": {"dx": -0.9, "dy": 15.5, "min_z": 11.8, "pitch": 38.0},
        },
        {
            "frame": 1,
            "duration_frames": 1,
            "label": "Down (L)",
            "pel_off": [1.6, -0.5, -4.2],
            "pel_eul": [18.0, -4.5, -8.0],
            "spine_eul": [18.0, 3.5, 12.0],
            "head_eul": [-25.5, 0.5, -4.0],
            "arm_L": [32.0, 15.5, -2.5],
            "fore_L": [-42.0, 0.0, 0.0],
            "arm_R": [-40.0, -15.5, 2.5],
            "fore_R": [-68.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": -2.5, "min_z": 0.0, "pitch": 0.0},
            "foot_R": {"dx": -1.3, "dy": 9.8, "min_z": 12.4, "pitch": 35.0},
        },
        {
            "frame": 2,
            "duration_frames": 2,
            "label": "Passing (L)",
            "pel_off": [0.3, -0.2, -1.8],
            "pel_eul": [16.0, 0.0, 2.5],
            "spine_eul": [16.0, 0.0, -3.0],
            "head_eul": [-22.0, 0.0, 0.0],
            "arm_L": [-16.0, 15.0, 0.0],
            "fore_L": [-56.0, 0.0, 0.0],
            "arm_R": [14.0, -15.0, 0.0],
            "fore_R": [-48.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": 5.5, "min_z": 0.0, "pitch": 10.0},
            "foot_R": {"dx": -1.4, "dy": 1.5, "min_z": 9.5, "pitch": 12.0},
        },
        {
            "frame": 4,
            "duration_frames": 1,
            "label": "Push-off (L)",
            "pel_off": [-1.2, 0.4, 1.2],
            "pel_eul": [14.5, 4.0, 10.5],
            "spine_eul": [15.5, -3.5, -16.0],
            "head_eul": [-20.0, -0.5, 5.5],
            "arm_L": [-58.0, 16.0, 4.0],
            "fore_L": [-72.0, 0.0, 0.0],
            "arm_R": [48.0, -16.0, -4.0],
            "fore_R": [-36.0, 0.0, 0.0],
            "foot_L": {"dx": 0.0, "dy": 15.8, "min_z": 0.0, "pitch": 34.0},
            "foot_R": {"dx": -0.8, "dy": -11.5, "min_z": 8.5, "pitch": -6.0},
        },
        {
            "frame": 5,
            "duration_frames": 2,
            "label": "Flight (L->R)",
            "pel_off": [-1.4, 0.5, 2.6],
            "pel_eul": [14.0, 4.2, 12.0],
            "spine_eul": [15.0, -3.8, -18.0],
            "head_eul": [-19.5, -0.5, 6.0],
            "arm_L": [-70.0, 16.5, 4.5],
            "fore_L": [-70.0, 0.0, 0.0],
            "arm_R": [60.0, -16.5, -4.5],
            "fore_R": [-32.0, 0.0, 0.0],
            "foot_L": {"dx": 0.8, "dy": 16.8, "min_z": 11.8, "pitch": 42.0},
            "foot_R": {"dx": -0.3, "dy": -12.6, "min_z": 5.0, "pitch": -12.0},
        },
    ]

    def expand_half(l_poses: List[dict], half_frames: int) -> List[dict]:
        r_poses = []
        for p in l_poses:
            lbl = p["label"].replace("(L->R)", "(R->L)").replace("(L)", "(R)")
            mp = mirror_pose(p, lbl)
            mp["frame"] = p["frame"] + half_frames
            mp["duration_frames"] = p["duration_frames"]
            r_poses.append(mp)
        return l_poses + r_poses

    return {
        "candA": {
            "name": "Candidate A (Natural Run)",
            "dir_name": "round1_candA",
            "frames": 20,
            "half_frames": 10,
            "poses": expand_half(candA_L, 10),
        },
        "candB": {
            "name": "Candidate B (Dynamic Sprint)",
            "dir_name": "round1_candB",
            "frames": 16,
            "half_frames": 8,
            "poses": expand_half(candB_L, 8),
        },
        "candC": {
            "name": "Candidate C (Stylized RPG Dash)",
            "dir_name": "round1_candC",
            "frames": 14,
            "half_frames": 7,
            "poses": expand_half(candC_L, 7),
        },
    }


def build_stepped_dash_clip(frames: int, poses: List[dict]) -> Tuple[dict, List[dict]]:
    """Build a stepped/keyframe-only Dash clip (each frame holds its active key pose)."""
    tracks: Dict[str, List[dict]] = {bn: [] for bn in ACTIVE_BONES}
    solved_poses = []
    pose_by_frame = {}
    for p in poses:
        fmap, diag = solve_pose(p)
        pose_by_frame[p["frame"]] = (p, fmap, diag)
        solved_poses.append({
            "frame": p["frame"],
            "duration_frames": p["duration_frames"],
            "label": p["label"],
            "pelvis_offset_vox": p["pel_off"],
            "pelvis_euler_deg": p["pel_eul"],
            "spine_euler_deg": p["spine_eul"],
            "head_euler_deg": p["head_eul"],
            "arm_L_euler_deg": p["arm_L"],
            "forearm_L_euler_deg": p["fore_L"],
            "arm_R_euler_deg": p["arm_R"],
            "forearm_R_euler_deg": p["fore_R"],
            "foot_L_target": p["foot_L"],
            "foot_R_target": p["foot_R"],
            "solved_diagnostics": diag,
        })

    sorted_starts = sorted(pose_by_frame.keys())
    for f in range(frames + 1):
        fm = f % frames
        active_start = sorted_starts[0]
        for s in sorted_starts:
            if s <= fm:
                active_start = s
        _, fmap, _ = pose_by_frame[active_start]
        for bn in ACTIVE_BONES:
            eul, off = fmap[bn]
            entry: Dict[str, Any] = {"frame": f, "euler": [round(float(v), 4) for v in eul]}
            if any(abs(v) > 1e-6 for v in off):
                entry["offset"] = [round(float(v), 4) for v in off]
            tracks[bn].append(entry)

    clip = {
        "frames": frames,
        "loop": True,
        "peak": poses[4]["frame"],
        "ground_clamp": False,
        "skip_ground_compensate": True,
        "bones": tracks,
    }
    return clip, solved_poses


def main() -> None:
    baseline_anim_path = V2_ROOT / "baseline1" / "anim_round4.json"
    baseline_anim = json.loads(baseline_anim_path.read_text(encoding="utf-8"))

    specs = build_candidate_specs()
    for cid, spec in specs.items():
        out_dir = V2_ROOT / spec["dir_name"]
        out_dir.mkdir(parents=True, exist_ok=True)
        frames = spec["frames"]
        poses = spec["poses"]

        dash_clip, solved_poses = build_stepped_dash_clip(frames, poses)

        anim_cfg = copy.deepcopy(baseline_anim)
        anim_cfg["description"] = f"Stage 1 Key-Pose Blocking for {spec['name']} ({frames}f @ {FPS}fps)"
        anim_cfg["clips"]["Dash"] = dash_clip

        blocking_anim_path = out_dir / f"blocking_{cid}_anim.json"
        blocking_anim_path.write_text(json.dumps(anim_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        spec_out = {
            "candidate": cid,
            "name": spec["name"],
            "fps": FPS,
            "frames": frames,
            "duration_s": round(frames / float(FPS), 4),
            "half_cycle_frames": spec["half_frames"],
            "keyposes": solved_poses,
        }
        (out_dir / "keyposes_spec.json").write_text(
            json.dumps(spec_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        glb_name = f"blocking_{cid}.glb"
        build_from_anim_json(blocking_anim_path, out_dir, glb_name=glb_name)

        renderer = FastGLBRenderer(out_dir / glb_name)
        keypose_tuples = [(p["frame"], p["label"]) for p in poses]
        sheet_path = out_dir / f"keyposes_{cid}.png"
        render_keypose_sheet(
            renderer,
            "Dash",
            keypose_tuples,
            sheet_path,
            views=["side", "quarter", "front"],
            cell_size=192,
            show_bones=True,
            title=f"{spec['name']} | {frames}f ({frames/FPS:.2f}s) Key-Pose Blocking",
        )
        print(f"Built {cid}: {out_dir / glb_name} -> {sheet_path}")
        for sp in solved_poses[:5]:
            d = sp["solved_diagnostics"]
            print(
                f"  f{sp['frame']:02d} {sp['label']:14s} | "
                f"chest={d['world_chest_pitch_deg']:4.1f}° head={d['world_head_pitch_deg']:4.1f}° | "
                f"kneeL={d['knee_flex_L_deg']:5.1f}° kneeR={d['knee_flex_R_deg']:5.1f}°"
            )


if __name__ == "__main__":
    main()
