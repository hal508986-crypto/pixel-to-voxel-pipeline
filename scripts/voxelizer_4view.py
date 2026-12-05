"""Generic 4-View Pixel-Art Sprite -> Part-Separated Rigged 3D Voxel GLB Converter (v2).

Converts any 4-view outline-peeled pixel-art turnaround (conforming to
configs/four_view_sprite_schema.json & configs/proportion_profiles.json) into a
clean, part-separated, skeleton-rigged, animated, Khronos-validated 1-DrawCall GLB.

v2 improvements (generalized from real visual inspection of 48px & 64px turnarounds):
  1. Horn/crest ghost-suppression: above head_top_z, prevents 2x2=4 ghost horns when
     side views draw both near/far horns slightly offset in depth.
  2. Ear-depth clamping: thin lateral head protrusions (pointed ears / ornaments) are
     clamped to realistic ear depth instead of extruding across the full head depth.
  3. Robust arm separation even with long flowing back-hair: splits UpperArm/Forearm/Hand
     cleanly using profile-guided torso width & front-view lateral silhouettes, eliminating
     side-view arm/tail extrusion artifacts.
  4. Part-aware 4-view color projection: avoids projecting side-view arm skin onto torso
     or cape flanks, keeping front eyes/face/outfits and back hair/inner-color razor sharp.
  5. Distance-transform 3D beveled weapon automatically anchored to Hand_R / Hand_L.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
from rig_builder import export_rigged_humanoid, load_proportion_profile


def _load_rgba(path: Path) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGBA"), dtype=np.uint8)


def _connected_runs_1d(mask: np.ndarray) -> List[Tuple[int, int]]:
    """Return inclusive [start, end] runs of True in a 1D boolean array."""
    runs: List[Tuple[int, int]] = []
    in_run = False
    start = 0
    n = len(mask)
    for i in range(n):
        if mask[i] and not in_run:
            start = i
            in_run = True
        elif not mask[i] and in_run:
            runs.append((start, i - 1))
            in_run = False
    if in_run:
        runs.append((start, n - 1))
    return runs


def _build_palette_index(
    images: List[np.ndarray],
    palette_rgb: Optional[List[List[int]]] = None,
) -> Tuple[Dict[str, Tuple[int, Tuple[int, int, int]]], np.ndarray]:
    """Build a Froxel-compatible palette map (1..N) and RGB lookup table."""
    colors: List[Tuple[int, int, int]] = []
    seen = set()
    if palette_rgb:
        for c in palette_rgb:
            t = (int(c[0]), int(c[1]), int(c[2]))
            if t not in seen:
                seen.add(t)
                colors.append(t)
    for im in images:
        m = im[:, :, 3] > 128
        if not np.any(m):
            continue
        uniq = np.unique(im[m, :3].reshape(-1, 3), axis=0)
        for row in uniq:
            t = (int(row[0]), int(row[1]), int(row[2]))
            if t not in seen:
                seen.add(t)
                colors.append(t)
    if not colors:
        raise ValueError("No opaque pixels found in input sprites.")
    if len(colors) > 250:
        raise ValueError(f"Palette has {len(colors)} colors (>250). Quantize sprites to <=16 cel colors first.")

    pal_map: Dict[str, Tuple[int, Tuple[int, int, int]]] = {}
    pal_arr = np.zeros((len(colors) + 1, 3), dtype=np.float32)
    for i, rgb in enumerate(colors, start=1):
        pal_map[f"c{i:02d}"] = (i, rgb)
        pal_arr[i] = rgb
    return pal_map, pal_arr


def _rgba_to_indices(rgba: np.ndarray, pal_arr: np.ndarray) -> np.ndarray:
    """Map an RGBA sprite to palette slot indices (0 = transparent, 1..N = palette slot)."""
    h, w, _ = rgba.shape
    idx_img = np.zeros((h, w), dtype=np.uint8)
    m = rgba[:, :, 3] > 128
    if not np.any(m):
        return idx_img
    pts = rgba[m, :3].astype(np.float32)
    valid = pal_arr[1:]
    dists = np.linalg.norm(pts[:, None, :] - valid[None, :, :], axis=2)
    nearest = np.argmin(dists, axis=1) + 1
    idx_img[m] = nearest.astype(np.uint8)
    return idx_img


def _nearest_nonzero_in_row(row: np.ndarray, pos: int) -> int:
    if 0 <= pos < len(row) and row[pos] > 0:
        return int(row[pos])
    nz = np.nonzero(row > 0)[0]
    if len(nz) == 0:
        return 0
    best = int(nz[np.argmin(np.abs(nz - pos))])
    return int(row[best])


def _nearest_nonzero_2d(img: np.ndarray, u: int, v: int, radius: int = 2) -> int:
    h, w = img.shape
    if 0 <= v < h and 0 <= u < w and img[v, u] > 0:
        return int(img[v, u])
    best_c = 0
    best_d2 = 1e9
    for dv in range(-radius, radius + 1):
        vv = v + dv
        if not (0 <= vv < h):
            continue
        for du in range(-radius, radius + 1):
            uu = u + du
            if 0 <= uu < w and img[vv, uu] > 0:
                d2 = du * du + dv * dv
                if d2 < best_d2:
                    best_d2 = d2
                    best_c = int(img[vv, uu])
    return best_c


def _estimate_landmarks_z(
    front_m: np.ndarray,
    profile: Dict[str, Any],
    ground_y: int,
    landmarks_y: Optional[Dict[str, Any]] = None,
) -> Dict[str, int]:
    """Resolve anatomical Z landmarks (z=0 at ground_y, +Z upward)."""
    ys, _ = np.nonzero(front_m)
    top_v = int(ys.min()) if len(ys) else 0
    total_h = max(1, ground_y - top_v + 1)

    if landmarks_y and "head_top" in landmarks_y:
        head_top_v = int(landmarks_y["head_top"])
    else:
        head_top_v = top_v
    stand_h = max(1, ground_y - head_top_v + 1)
    r = profile["body_ratios"]

    def _from_lm(key: str, ratio_key: str, default_frac: float) -> int:
        if landmarks_y and key in landmarks_y and landmarks_y[key] is not None:
            return max(0, ground_y - int(landmarks_y[key]))
        return int(round(stand_h * r.get(ratio_key, default_frac)))

    lm = {
        "ground_z": 0,
        "boot_top_z": _from_lm("boot_top", "foot_top", 0.12),
        "knee_z": _from_lm("knee", "knee", 0.20),
        "hip_z": _from_lm("hip", "hip", 0.31),
        "waist_z": _from_lm("waist", "waist", 0.43),
        "shoulder_z": _from_lm("shoulder", "shoulder", 0.57),
        "head_bottom_z": _from_lm("head_bottom", "neck", 0.62),
        "head_top_z": max(1, ground_y - head_top_v),
        "top_z": max(1, total_h - 1),
    }
    lm["knee_z"] = max(lm["boot_top_z"], lm["knee_z"])
    lm["hip_z"] = max(lm["knee_z"] + 1, lm["hip_z"])
    lm["waist_z"] = max(lm["hip_z"] + 1, lm["waist_z"])
    lm["shoulder_z"] = max(lm["waist_z"] + 1, lm["shoulder_z"])
    lm["head_bottom_z"] = max(lm["shoulder_z"] + 1, lm["head_bottom_z"])
    return lm


def _hollow_part_grid(grid: np.ndarray) -> np.ndarray:
    """Remove strictly interior voxels (all 6 face-neighbors occupied inside the same part).
    Produces the mathematically identical surface mesh while cutting 128px voxel count by ~80%.
    """
    m = grid > 0
    if not np.any(m):
        return grid
    pad = np.pad(m, 1, mode="constant", constant_values=False)
    interior = (
        m
        & pad[:-2, 1:-1, 1:-1]
        & pad[2:, 1:-1, 1:-1]
        & pad[1:-1, :-2, 1:-1]
        & pad[1:-1, 2:, 1:-1]
        & pad[1:-1, 1:-1, :-2]
        & pad[1:-1, 1:-1, 2:]
    )
    out = grid.copy()
    out[interior] = 0
    return out


def _build_beveled_weapon(
    weapon_idx: np.ndarray,
    grip_xy: Tuple[float, float],
    hand_center: Tuple[float, float, float],
    grid_size: int,
    weapon_style: str = "sword_slash",
    scale: float = 0.72,
    pitch_deg: float = 52.0,
    yaw_deg: float = -18.0,
    roll_deg: float = 12.0,
    max_half_thick: float = 1.6,
    canvas_scale: float = 1.0,
) -> np.ndarray:
    """Convert a 2D vertical weapon sprite into a 3D beveled voxel grid attached at hand_center."""
    h, w = weapon_idx.shape
    mask = weapon_idx > 0
    if not np.any(mask):
        return np.zeros((grid_size, grid_size, grid_size), dtype=np.uint8)

    dist = np.zeros((h, w), dtype=np.float32)
    cur = mask.copy()
    step = 0
    max_steps = max(10, int(round(12 * canvas_scale)))
    while np.any(cur):
        step += 1
        dist[cur] = float(step)
        p = np.pad(cur, 1, mode="constant", constant_values=False)
        cur = cur & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
        if step > max_steps:
            break

    gx, gy = float(grip_xy[0]), float(grip_xy[1])
    ys, xs = np.nonzero(mask)
    local_pts: List[Tuple[float, float, float, int]] = []

    eff_max_half_t = max(1.4, max_half_thick * canvas_scale)
    edge_thresh = max(1.0, 1.0 * canvas_scale)
    for v, u in zip(ys, xs):
        col = int(weapon_idx[v, u])
        d = dist[v, u]
        half_t = 0.0 if d <= edge_thresh else min(eff_max_half_t, 0.55 * (d - edge_thresh * 0.5))
        t_steps = int(math.floor(half_t + 0.01))
        lz = (gy - float(v)) * scale
        ly = -(float(u) - gx) * scale
        for tx in range(-t_steps, t_steps + 1):
            local_pts.append((float(tx) * 0.85, ly, lz, col))

    # Recall Froxel coords: -Y = forward, +Z = up, -X = model right.
    # Rx(+pitch) tilts +Z tip toward -Y (forward)!
    rx = math.radians(pitch_deg)
    ry = math.radians(roll_deg)
    rz = math.radians(yaw_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float64)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float64)
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float64)
    R = Rz @ Ry @ Rx

    hx, hy, hz = hand_center
    if weapon_style == "bow_shoot":
        offset = np.array([1.0 * canvas_scale, -0.5 * canvas_scale, 0.0], dtype=np.float64)
    else:
        offset = np.array([-0.6 * canvas_scale, -0.6 * canvas_scale, 0.0], dtype=np.float64)
    origin = np.array([hx, hy, hz], dtype=np.float64) + offset

    out = np.zeros((grid_size, grid_size, grid_size), dtype=np.uint8)
    for lx, ly, lz, col in local_pts:
        for jitter in ((0.0, 0.0, 0.0), (0.0, 0.3, 0.0), (0.0, -0.3, 0.0), (0.0, 0.0, 0.3), (0.0, 0.0, -0.3)):
            p_world = origin + R @ np.array([lx + jitter[0], ly + jitter[1], lz + jitter[2]], dtype=np.float64)
            ix, iy, iz = int(round(p_world[0])), int(round(p_world[1])), int(round(p_world[2]))
            if 0 <= ix < grid_size and 0 <= iy < grid_size and 0 <= iz < grid_size:
                if out[ix, iy, iz] == 0 or jitter == (0.0, 0.0, 0.0):
                    out[ix, iy, iz] = col

    return out


def voxelize_4view_humanoid(
    front_rgba: np.ndarray,
    side_left_rgba: np.ndarray,
    side_right_rgba: np.ndarray,
    back_rgba: np.ndarray,
    proportion_profile: str = "2.5h",
    weapon_style: str = "sword_slash",
    palette_rgb: Optional[List[List[int]]] = None,
    landmarks_y: Optional[Dict[str, Any]] = None,
    ground_y: Optional[int] = None,
    weapon_rgba: Optional[np.ndarray] = None,
    weapon_grip_xy: Optional[Tuple[float, float]] = None,
    weapon_scale: float = 0.72,
    weapon_pitch_deg: float = 52.0,
    weapon_yaw_deg: float = -18.0,
    weapon_roll_deg: float = 12.0,
    grid_pad: Optional[int] = None,
    hollow_shell: bool = False,
) -> Tuple[Dict[str, np.ndarray], Dict[str, Tuple[int, Tuple[int, int, int]]], Dict[str, Any]]:
    """Reconstruct a clean, part-separated humanoid voxel dictionary from 4-view peeled sprites.
    Supports 40px, 48px, 64px, and up to 128px canvases seamlessly via resolution scaling + hollow shells.
    """
    C = int(front_rgba.shape[0])
    assert front_rgba.shape[:2] == (C, C), f"Expected square canvas, got {front_rgba.shape}"
    canvas_scale = C / 64.0
    if grid_pad is None:
        grid_pad = max(16, int(round(C * 0.25)))
    profile = load_proportion_profile(proportion_profile)
    pvox = profile["proportions_vox"]

    all_imgs = [front_rgba, side_left_rgba, side_right_rgba, back_rgba]
    if weapon_rgba is not None:
        all_imgs.append(weapon_rgba)
    pal_map, pal_arr = _build_palette_index(all_imgs, palette_rgb=palette_rgb)

    f_idx = _rgba_to_indices(front_rgba, pal_arr)
    sl_idx = _rgba_to_indices(side_left_rgba, pal_arr)
    sr_idx = _rgba_to_indices(side_right_rgba, pal_arr)
    b_idx = _rgba_to_indices(back_rgba, pal_arr)
    w_idx = _rgba_to_indices(weapon_rgba, pal_arr) if weapon_rgba is not None else None

    f_m = f_idx > 0
    sl_m = sl_idx > 0
    sr_m = sr_idx > 0
    b_m = b_idx > 0

    if ground_y is None:
        ys_all = np.concatenate([np.nonzero(m)[0] for m in (f_m, sl_m, sr_m, b_m) if np.any(m)])
        ground_y = int(ys_all.max())

    # Estimate horizontal center from lower body (boots/legs) to avoid asymmetric hip-pouch skew
    ys_f, xs_f = np.nonzero(f_m)
    low_f = xs_f[ys_f >= ground_y - max(6, C // 5)]
    cx_2d = 0.5 * (float(low_f.min()) + float(low_f.max())) if len(low_f) else (C - 1) * 0.5
    if abs(cx_2d - (C - 1) * 0.5) < 1.5:
        cx_2d = (C - 1) * 0.5

    ys_sl, xs_sl = np.nonzero(sl_m)
    low_sl = xs_sl[ys_sl >= ground_y - max(6, C // 6)]
    cy_2d = 0.5 * (float(low_sl.min()) + float(low_sl.max())) if len(low_sl) else (C - 1) * 0.5
    if abs(cy_2d - (C - 1) * 0.5) < 2.0:
        cy_2d = (C - 1) * 0.5

    lm = _estimate_landmarks_z(f_m, profile, ground_y, landmarks_y=landmarks_y)
    stand_h = max(16.0, float(lm["head_top_z"] - lm["ground_z"] + 1))

    # Output 3D grid with generous padding so large weapons never clip
    S = C + grid_pad
    x_off = (S - C) // 2
    y_off = (S - C) // 2
    cx_3d = x_off + cx_2d
    cy_3d = y_off + cy_2d

    part_names = [
        "Head", "Hair", "Ponytail",
        "Torso", "Cape", "Pelvis",
        "UpperArm_L", "Forearm_L", "Hand_L",
        "UpperArm_R", "Forearm_R", "Hand_R",
        "Thigh_L", "Shin_L", "Foot_L",
        "Thigh_R", "Shin_R", "Foot_R",
        "Weapon", "Shield", "Arrow", "Quiver",
    ]
    parts: Dict[str, np.ndarray] = {n: np.zeros((S, S, S), dtype=np.uint8) for n in part_names}

    def _mirror_row(row: np.ndarray, center: float) -> np.ndarray:
        out = np.zeros_like(row)
        n = len(row)
        for u in range(n):
            if row[u] > 0:
                um = int(round(2.0 * center - u))
                if 0 <= um < n:
                    out[um] = row[u]
        return out

    b_canon = np.zeros_like(b_idx)
    sr_canon = np.zeros_like(sr_idx)
    for v in range(C):
        b_canon[v] = _mirror_row(b_idx[v], cx_2d)
        sr_canon[v] = _mirror_row(sr_idx[v], cy_2d)

    # -------------------------------------------------------------------------
    # GEOMETRIC PRIORS MEASURED FROM HEAD & PROFILE (immune to long-hair fusion!)
    # -------------------------------------------------------------------------
    # Measure cranium half-width & depth from upper half of head (above ears, below horns!)
    head_mid_z_list = list(range(
        lm["head_bottom_z"] + max(2, (lm["head_top_z"] - lm["head_bottom_z"]) // 2),
        lm["head_top_z"] - 1,
    ))
    head_rxs, head_rys, head_ycs = [], [], []
    for hz in head_mid_z_list:
        hv = ground_y - hz
        if 0 <= hv < C:
            xr = _connected_runs_1d(f_m[hv] | (b_canon[hv] > 0))
            yr = _connected_runs_1d((sl_idx[hv] > 0) | (sr_canon[hv] > 0))
            if xr:
                # pick central run
                for r0, r1 in xr:
                    if r0 <= cx_2d <= r1:
                        head_rxs.append(0.5 * (r1 - r0 + 1))
                        break
            if yr:
                main_y = max(yr, key=lambda t: t[1] - t[0])
                head_rys.append(0.5 * (main_y[1] - main_y[0] + 1))
                head_ycs.append(0.5 * (main_y[0] + main_y[1]))

    head_core_rx = float(np.median(head_rxs)) if head_rxs else stand_h * 0.20
    head_core_ry = float(np.median(head_rys)) if head_rys else stand_h * 0.18
    head_cy_2d = float(np.median(head_ycs)) if head_ycs else cy_2d

    # Profile-consistent torso core half-width (typically ~0.70-0.75 of head_rx in 2.5h chibi)
    prof_torso_ratio = float(pvox["torso_rx"]) / max(1.0, float(pvox["head_rx"]))
    torso_core_half_w = max(3.2, head_core_rx * min(0.76, max(0.62, prof_torso_ratio)))
    pelvis_core_half_w = torso_core_half_w * 1.12

    # Estimate torso front/back Y bounds robustly (using median of chest slices, rejecting outliers!)
    chest_front_ys = []
    for cz in range(lm["waist_z"], lm["shoulder_z"] + 1):
        cv = ground_y - cz
        if 0 <= cv < C:
            sruns = _connected_runs_1d((sl_idx[cv] > 0) | (sr_canon[cv] > 0))
            if sruns:
                # Take the central/largest body run, ignoring thin isolated arm/tail spikes
                main_s = max(sruns, key=lambda t: t[1] - t[0])
                chest_front_ys.append(float(main_s[0]))
    torso_front_y_2d = float(np.median(chest_front_ys)) if chest_front_ys else (head_cy_2d - torso_core_half_w * 0.75)
    est_torso_depth = max(5.0, min(head_core_ry * 1.15, torso_core_half_w * 1.38))
    torso_back_y_2d = torso_front_y_2d + est_torso_depth
    torso_cy_2d = 0.5 * (torso_front_y_2d + torso_back_y_2d)

    # Estimate realistic back-hair max Y boundary (median of upper-back hair, rejecting side-view tail/arm spikes!)
    back_hair_ys = []
    for bz in range(lm["waist_z"], lm["head_bottom_z"]):
        bv = ground_y - bz
        if 0 <= bv < C:
            sruns = _connected_runs_1d((sl_idx[bv] > 0) | (sr_canon[bv] > 0))
            if sruns:
                main_s = max(sruns, key=lambda t: t[1] - t[0])
                back_hair_ys.append(float(main_s[1]))
    max_sane_back_y = (
        float(np.median(back_hair_ys)) + 2.0
        if back_hair_ys
        else (torso_back_y_2d + head_core_ry * 0.85)
    )
    # Cap back-hair protrusion so thin trailing arms in side view never create a huge flat shelf!
    max_sane_back_y = min(max_sane_back_y, head_cy_2d + head_core_ry + 3.5 * canvas_scale)

    # Arm band landmarks
    arm_top_z = lm["shoulder_z"]
    arm_bot_z = max(lm["hip_z"] - 2, lm["waist_z"] - int(round(stand_h * 0.14)))
    arm_elb_z = int(round(arm_bot_z + 0.56 * (arm_top_z - arm_bot_z)))
    arm_hand_z = arm_bot_z + max(2, int(round(0.26 * (arm_top_z - arm_bot_z))))

    # Estimate clean single-boot Y envelope anchored to torso center (prevents 2-foot stride soles!)
    boot_half_d = max(2, int(round(est_torso_depth * 0.45)))
    boot_ref_y0 = int(round(torso_cy_2d - boot_half_d - 1))
    boot_ref_y1 = int(round(torso_cy_2d + boot_half_d))

    occ = np.zeros((S, S, S), dtype=bool)
    part_id_grid = np.zeros((S, S, S), dtype=np.uint8)
    part_name_to_id = {n: i + 1 for i, n in enumerate(part_names)}

    def _set_vox(pname: str, x: int, y: int, z: int) -> None:
        if 0 <= x < S and 0 <= y < S and 0 <= z < S:
            occ[x, y, z] = True
            part_id_grid[x, y, z] = part_name_to_id[pname]

    hand_pts: Dict[str, List[Tuple[int, int, int]]] = {"L": [], "R": []}

    # =========================================================================
    # PASS 1: Z-SLICE SILHOUETTE-GUIDED VOLUME CARVING & PART ASSIGNMENT
    # =========================================================================
    for v in range(C):
        z = ground_y - v
        if z < 0 or z >= S:
            continue

        row_f = f_idx[v]
        row_b = b_canon[v]
        row_sl = sl_idx[v]
        row_sr = sr_canon[v]

        x_mask_f = row_f > 0
        x_mask_b = row_b > 0
        x_mask = x_mask_f | x_mask_b
        y_mask = (row_sl > 0) | (row_sr > 0)

        if not np.any(x_mask) or not np.any(y_mask):
            continue

        x_runs = _connected_runs_1d(x_mask)
        y_runs = _connected_runs_1d(y_mask)

        # -----------------------------------------------------------------
        # REGION A: ABOVE NECK (Horns, Cranium, Face, Hair, Pointed Ears)
        # -----------------------------------------------------------------
        if z >= lm["head_bottom_z"]:
            is_horn_zone = z > lm["head_top_z"]

            if is_horn_zone:
                # FIX 1: Prevent 2x2=4 ghost horns when side views draw both horns offset in Y!
                # If front/back has >=2 horns (X runs) AND side has >=2 Y runs, pick the single
                # frontmost/primary Y run (or average central horn band) so each X horn maps 1-to-1!
                if len(x_runs) >= 2 and len(y_runs) >= 2:
                    # Pick the Y run closest to front-top of head (typical oni horn placement)
                    chosen_y = min(y_runs, key=lambda r: abs(0.5 * (r[0] + r[1]) - (head_cy_2d - 1.0)))
                    use_y_runs = [chosen_y]
                else:
                    use_y_runs = y_runs

                for x0, x1 in x_runs:
                    for y0, y1 in use_y_runs:
                        # Clamp single horn depth so it stays conical/round rather than a long fin
                        xw = x1 - x0 + 1
                        yw = y1 - y0 + 1
                        if yw > max(4, xw + 2):
                            yc = 0.5 * (y0 + y1)
                            half_d = max(1.0, 0.5 * (xw + 1))
                            y0_c = int(round(yc - half_d))
                            y1_c = int(round(yc + half_d))
                        else:
                            y0_c, y1_c = y0, y1
                        xc = 0.5 * (x0 + x1)
                        yc = 0.5 * (y0_c + y1_c)
                        rx = max(0.6, 0.5 * (x1 - x0 + 1))
                        ry = max(0.6, 0.5 * (y1_c - y0_c + 1))
                        for u_x in range(x0, x1 + 1):
                            for u_y in range(y0_c, y1_c + 1):
                                if (x1 - x0 + 1) >= 3 and (y1_c - y0_c + 1) >= 3:
                                    if ((u_x - xc) / (rx + 0.25)) ** 2 + ((u_y - yc) / (ry + 0.25)) ** 2 > 1.05:
                                        continue
                                _set_vox("Head", x_off + u_x, y_off + u_y, z)
            else:
                # Cranium + Face + Ears slice
                main_y = max(y_runs, key=lambda t: t[1] - t[0])
                y0, y1 = main_y
                yw = y1 - y0 + 1
                yc = 0.5 * (y0 + y1)
                ry = max(0.8, 0.5 * yw)

                # Ear depth band: slightly behind face center, scaled cleanly with canvas resolution!
                ear_thick = max(2, int(round(2.5 * canvas_scale)))
                ear_y0 = int(round(head_cy_2d - 0.5 * canvas_scale))
                ear_y1 = ear_y0 + ear_thick - 1

                for x0, x1 in x_runs:
                    # Split central cranium from thin protruding ears beyond head_core_rx!
                    cran_x0 = max(x0, int(math.floor(cx_2d - head_core_rx - 0.5)))
                    cran_x1 = min(x1, int(math.ceil(cx_2d + head_core_rx + 0.5)))
                    if cran_x0 <= cran_x1:
                        xw = cran_x1 - cran_x0 + 1
                        xc = 0.5 * (cran_x0 + cran_x1)
                        rx = max(0.8, 0.5 * xw)
                        use_round = (xw >= 5) and (yw >= 5)
                        for u_x in range(cran_x0, cran_x1 + 1):
                            for u_y in range(y0, y1 + 1):
                                if use_round:
                                    nx = abs(u_x - xc) / (rx + 0.15)
                                    ny = abs(u_y - yc) / (ry + 0.15)
                                    p = 3.2 if u_y < yc else 2.25
                                    if (nx ** p + ny ** p) > 1.05:
                                        continue
                                _set_vox("Head", x_off + u_x, y_off + u_y, z)

                    # FIX 2: Thin pointed ears sticking out left/right of cranium -> crisp 2-3px depth!
                    if x0 < cran_x0:
                        for u_x in range(x0, cran_x0):
                            for u_y in range(ear_y0, ear_y1 + 1):
                                _set_vox("Head", x_off + u_x, y_off + u_y, z)
                    if x1 > cran_x1:
                        for u_x in range(cran_x1 + 1, x1 + 1):
                            for u_y in range(ear_y0, ear_y1 + 1):
                                _set_vox("Head", x_off + u_x, y_off + u_y, z)

        # -----------------------------------------------------------------
        # REGION B: TORSO + ARMS + PELVIS + FLOWING BACK HAIR / CAPE
        # -----------------------------------------------------------------
        elif z >= lm["hip_z"]:
            in_arm_band = arm_bot_z <= z <= arm_top_z
            f_runs = _connected_runs_1d(x_mask_f)
            b_runs = _connected_runs_1d(x_mask_b)

            # Filter side Y runs to reject trailing arm/tail outliers beyond max_sane_back_y!
            main_y = max(y_runs, key=lambda t: t[1] - t[0])
            y_min_all = main_y[0]
            y_max_all = min(main_y[1], int(round(max_sane_back_y)))

            # Core torso/pelvis X bounds strictly bounded by profile-guided core width
            # (so flowing back hair behind shoulders never swallows the arms!)
            core_hw = torso_core_half_w if z >= lm["waist_z"] else pelvis_core_half_w
            core_x_min = int(math.floor(cx_2d - core_hw))
            core_x_max = int(math.ceil(cx_2d + core_hw))

            arm_runs_l: List[Tuple[int, int]] = []
            arm_runs_r: List[Tuple[int, int]] = []
            body_x_runs: List[Tuple[int, int]] = []

            for r0, r1 in (f_runs if f_runs else x_runs):
                if in_arm_band:
                    # Inner portion inside core_x -> Torso / Pelvis
                    c0, c1 = max(r0, core_x_min), min(r1, core_x_max)
                    if c0 <= c1:
                        body_x_runs.append((c0, c1))
                    # Outer flanks beyond torso_core_half_w -> Left (+X) & Right (-X) Arms!
                    # Allow shoulder connection at top of arm band
                    arm_split_l = int(math.ceil(cx_2d + torso_core_half_w + 0.3))
                    arm_split_r = int(math.floor(cx_2d - torso_core_half_w - 0.3))
                    if r1 >= arm_split_l:
                        al0 = max(r0, arm_split_l)
                        if al0 <= r1:
                            arm_runs_l.append((al0, r1))
                    if r0 <= arm_split_r:
                        ar1 = min(r1, arm_split_r)
                        if r0 <= ar1:
                            arm_runs_r.append((r0, ar1))
                else:
                    body_x_runs.append((r0, r1))

            # Clamp core body depth cleanly so back-hair goes to Cape!
            has_back_flow = y_max_all > torso_back_y_2d + 1.2
            body_y0 = max(int(round(torso_front_y_2d - 1.5)), y_min_all)
            body_y1 = int(round(torso_back_y_2d)) if has_back_flow else y_max_all
            body_y1 = max(body_y0 + 2, min(body_y1, y_max_all))

            # 1) Carve central Torso / Pelvis (with left-hip pouch kept on Pelvis if below arm_bot!)
            part_core = "Torso" if z >= lm["waist_z"] else "Pelvis"
            byc = 0.5 * (body_y0 + body_y1)
            bry = max(1.0, 0.5 * (body_y1 - body_y0 + 1))
            for x0, x1 in body_x_runs:
                bxc = 0.5 * (x0 + x1)
                brx = max(1.0, 0.5 * (x1 - x0 + 1))
                for u_x in range(x0, x1 + 1):
                    for u_y in range(body_y0, body_y1 + 1):
                        if (x1 - x0 + 1) >= 4 and (body_y1 - body_y0 + 1) >= 4:
                            nx = abs(u_x - bxc) / (brx + 0.15)
                            ny = abs(u_y - byc) / (bry + 0.15)
                            if (nx ** 2.6 + ny ** 2.6) > 1.05:
                                continue
                        _set_vox(part_core, x_off + u_x, y_off + u_y, z)

            # 2) Carve flowing back-hair / cape behind torso (bound to Cape bone!)
            if has_back_flow:
                cape_y0 = body_y1 + 1
                cape_y1 = y_max_all
                # Width from back view central hair curtain (clamped to shoulder/head width so arms stay free!)
                max_cape_hw = head_core_rx + 1.5
                cape_x_runs = []
                for r0, r1 in (b_runs if b_runs else body_x_runs):
                    cc0 = max(r0, int(math.floor(cx_2d - max_cape_hw)))
                    cc1 = min(r1, int(math.ceil(cx_2d + max_cape_hw)))
                    if cc0 <= cc1:
                        cape_x_runs.append((cc0, cc1))
                for x0, x1 in cape_x_runs:
                    cxc = 0.5 * (x0 + x1)
                    crx = max(1.0, 0.5 * (x1 - x0 + 1))
                    for u_x in range(x0, x1 + 1):
                        edge_t = abs(u_x - cxc) / (crx + 0.5)
                        local_y1 = int(round(cape_y1 - 1.2 * (edge_t ** 2)))
                        local_y0 = max(cape_y0, local_y1 - max(1, (cape_y1 - cape_y0)))
                        for u_y in range(local_y0, local_y1 + 1):
                            if not occ[x_off + u_x, y_off + u_y, z]:
                                _set_vox("Cape", x_off + u_x, y_off + u_y, z)

            # 3) Carve Left & Right Arms cleanly as independent rounded limbs!
            arm_yc = int(round(torso_cy_2d - 0.3))
            arm_max_w = max(2, int(round(stand_h * 0.085)))  # ~3px at 48px, ~4px at 64px
            for side, aruns in [("L", arm_runs_l), ("R", arm_runs_r)]:
                if not aruns:
                    continue
                if z >= arm_elb_z:
                    apname = f"UpperArm_{side}"
                elif z >= arm_hand_z:
                    apname = f"Forearm_{side}"
                else:
                    apname = f"Hand_{side}"

                # Take the outermost run as the actual arm (avoiding inner hair strip next to torso!)
                ax0, ax1 = (aruns[-1] if side == "L" else aruns[0])
                if (ax1 - ax0 + 1) > arm_max_w:
                    if side == "L":
                        ax0 = ax1 - arm_max_w + 1
                    else:
                        ax1 = ax0 + arm_max_w - 1
                aw = max(1, ax1 - ax0 + 1)
                ad = max(2, min(max(3, int(round(3.5 * canvas_scale))), aw))
                ay0 = arm_yc - ad // 2
                ay1 = ay0 + ad - 1
                for u_x in range(ax0, ax1 + 1):
                    for u_y in range(ay0, ay1 + 1):
                        if not occ[x_off + u_x, y_off + u_y, z]:
                            _set_vox(apname, x_off + u_x, y_off + u_y, z)
                            if apname == f"Hand_{side}":
                                hand_pts[side].append((x_off + u_x, y_off + u_y, z))

        # -----------------------------------------------------------------
        # REGION C: LEGS & BOOTS (Left/Right strictly separated!)
        # -----------------------------------------------------------------
        else:
            main_y = max(y_runs, key=lambda t: t[1] - t[0])
            y_min_all = main_y[0]
            y_max_all = min(main_y[1], int(round(max_sane_back_y)))

            has_low_hair = y_max_all > torso_back_y_2d + 2.0 and z >= lm["knee_z"]
            leg_y0 = y_min_all
            leg_y1 = int(round(torso_back_y_2d)) if has_low_hair else y_max_all
            leg_y1 = max(leg_y0 + 2, min(leg_y1, y_max_all))

            for side in ("L", "R"):
                if z < lm["boot_top_z"]:
                    lpname = f"Foot_{side}"
                elif z < lm["knee_z"]:
                    lpname = f"Shin_{side}"
                else:
                    lpname = f"Thigh_{side}"

                if side == "L":
                    smask = x_mask_f & (np.arange(C) >= math.ceil(cx_2d))
                else:
                    smask = x_mask_f & (np.arange(C) < math.floor(cx_2d) + 1)
                sruns = _connected_runs_1d(smask)
                if not sruns:
                    continue
                # Pick leg run closest to leg center (excludes outer dangling hand/hair)
                leg_run = min(sruns, key=lambda r: abs(0.5 * (r[0] + r[1]) - (cx_2d + (3.5 if side == "L" else -3.5))))
                lx0, lx1 = leg_run
                if side == "L" and lx0 <= int(math.floor(cx_2d)):
                    lx0 = int(math.floor(cx_2d)) + 1
                if side == "R" and lx1 >= int(math.ceil(cx_2d)):
                    lx1 = int(math.ceil(cx_2d)) - 1
                if lx0 > lx1:
                    continue

                lxc = 0.5 * (lx0 + lx1)
                lrx = max(0.8, 0.5 * (lx1 - lx0 + 1))
                if z >= lm["boot_top_z"] and (leg_y1 - leg_y0 + 1) > (lx1 - lx0 + int(round(2.5 * canvas_scale))):
                    target_d = max(2, min(max(4, int(round(4.5 * canvas_scale))), (lx1 - lx0 + 1)))
                    ly0_c = int(round(torso_cy_2d - target_d * 0.5))
                    ly1_c = ly0_c + target_d - 1
                elif z < lm["boot_top_z"]:
                    # Clamp foot sole/heel strictly to ankle-aligned boot envelope (prevents back-heel ski plates!)
                    ly0_c = max(leg_y0, boot_ref_y0)
                    ly1_c = min(leg_y1, boot_ref_y1)
                    if ly0_c > ly1_c:
                        ly0_c, ly1_c = leg_y0, leg_y1
                else:
                    ly0_c, ly1_c = leg_y0, leg_y1
                lyc_u = 0.5 * (ly0_c + ly1_c)
                lry_u = max(0.8, 0.5 * (ly1_c - ly0_c + 1))

                for u_x in range(lx0, lx1 + 1):
                    for u_y in range(ly0_c, ly1_c + 1):
                        if (lx1 - lx0 + 1) >= 3 and (ly1_c - ly0_c + 1) >= 3:
                            nx = abs(u_x - lxc) / (lrx + 0.2)
                            ny = abs(u_y - lyc_u) / (lry_u + 0.2)
                            if (nx ** 2.8 + ny ** 2.8) > 1.08:
                                continue
                        _set_vox(lpname, x_off + u_x, y_off + u_y, z)

            if has_low_hair:
                max_cape_hw = head_core_rx + 1.5
                for r0, r1 in _connected_runs_1d(x_mask_b):
                    cc0 = max(r0, int(math.floor(cx_2d - max_cape_hw)))
                    cc1 = min(r1, int(math.ceil(cx_2d + max_cape_hw)))
                    for u_x in range(cc0, cc1 + 1):
                        for u_y in range(leg_y1 + 1, y_max_all + 1):
                            if not occ[x_off + u_x, y_off + u_y, z]:
                                _set_vox("Cape", x_off + u_x, y_off + u_y, z)

    # =========================================================================
    # PASS 2: PART-AWARE VISIBILITY + SURFACE-NORMAL 4-VIEW COLOR PROJECTION
    # =========================================================================
    min_y_xz = np.full((S, S), S, dtype=np.int32)
    max_y_xz = np.full((S, S), -1, dtype=np.int32)
    max_x_yz = np.full((S, S), -1, dtype=np.int32)
    min_x_yz = np.full((S, S), S, dtype=np.int32)

    oxs, oys, ozs = np.nonzero(occ)
    for x, y, z in zip(oxs, oys, ozs):
        if y < min_y_xz[x, z]:
            min_y_xz[x, z] = y
        if y > max_y_xz[x, z]:
            max_y_xz[x, z] = y
        if x > max_x_yz[y, z]:
            max_x_yz[y, z] = x
        if x < min_x_yz[y, z]:
            min_x_yz[y, z] = x

    id_to_part_name = {i + 1: n for i, n in enumerate(part_names)}
    arm_pids = {part_name_to_id[n] for n in ("UpperArm_L", "Forearm_L", "Hand_L", "UpperArm_R", "Forearm_R", "Hand_R")}
    cape_pid = part_name_to_id["Cape"]
    torso_pid = part_name_to_id["Torso"]

    color_grid = np.zeros((S, S, S), dtype=np.uint8)
    for x, y, z in zip(oxs, oys, ozs):
        v = ground_y - z
        u_x = x - x_off
        u_y = y - y_off
        if not (0 <= v < C):
            continue

        pid = int(part_id_grid[x, y, z])
        nx = (0 if (x + 1 < S and occ[x + 1, y, z]) else 1) - (0 if (x - 1 >= 0 and occ[x - 1, y, z]) else 1)
        ny = (0 if (y + 1 < S and occ[x, y + 1, z]) else 1) - (0 if (y - 1 >= 0 and occ[x, y - 1, z]) else 1)
        nz = (0 if (z + 1 < S and occ[x, y, z + 1]) else 1) - (0 if (z - 1 >= 0 and occ[x, y, z - 1]) else 1)

        is_front_vis = (y == min_y_xz[x, z])
        is_back_vis = (y == max_y_xz[x, z])
        is_left_vis = (x == max_x_yz[y, z])
        is_right_vis = (x == min_x_yz[y, z])

        c_front = _nearest_nonzero_2d(f_idx, u_x, v, radius=1)
        c_back = _nearest_nonzero_2d(b_canon, u_x, v, radius=1)
        c_left = _nearest_nonzero_2d(sl_idx, u_y, v, radius=1)
        c_right = _nearest_nonzero_2d(sr_canon, u_y, v, radius=1)

        chosen = 0
        if pid in arm_pids:
            # Arms are clearest in front & back views (side view overlaps torso/hair)
            if y <= cy_3d:
                chosen = c_front or c_back or (c_left if x >= cx_3d else c_right)
            else:
                chosen = c_back or c_front or (c_left if x >= cx_3d else c_right)
        elif pid == cape_pid:
            # Flowing back hair/cape: back face gets back view (black hair + red tips);
            # inner/front face gets front view (crimson inner color!) or side view behind torso!
            if is_back_vis and c_back > 0:
                chosen = c_back
            elif ny < 0 and c_front > 0:
                chosen = c_front
            elif is_left_vis and c_left > 0 and nx > 0:
                chosen = c_left
            elif is_right_vis and c_right > 0 and nx < 0:
                chosen = c_right
            else:
                chosen = c_back or c_front or c_left or c_right
        elif pid == torso_pid:
            # Torso sides are occluded by arms in side_left/side_right -> prefer front/back tunic colors!
            if is_front_vis and c_front > 0:
                chosen = c_front
            elif is_back_vis and c_back > 0:
                chosen = c_back
            else:
                chosen = c_front or c_back or c_left or c_right
        else:
            # Head, Pelvis (with left hip pouch!), Legs, Boots: full 4-view normal-priority projection!
            # Special crown guard: on top dome of head (just below horns), use side-view crown color
            # sampled safely below horn-base pixels so horn ivory never streaks across the hair dome!
            crown_band = max(2, int(round(3.0 * canvas_scale)))
            if (
                nz > 0
                and lm["head_top_z"] - crown_band <= z <= lm["head_top_z"] + 1
                and abs(x - cx_3d) < head_core_rx * 0.94
            ):
                v_safe = min(C - 1, v + max(3, int(round(4.0 * canvas_scale))))
                c_side_crown = _nearest_nonzero_2d(sl_idx if x >= cx_3d else sr_canon, u_y, v_safe, radius=1)
                chosen = c_side_crown or c_left or c_right or c_back or c_front
            elif is_front_vis and c_front > 0 and (ny < 0 or (z >= lm["head_bottom_z"] and y <= cy_3d - 1.0)):
                chosen = c_front
            elif is_back_vis and c_back > 0 and ny > 0:
                chosen = c_back
            elif is_left_vis and c_left > 0 and nx > 0:
                chosen = c_left
            elif is_right_vis and c_right > 0 and nx < 0:
                chosen = c_right
            elif is_front_vis and c_front > 0:
                chosen = c_front
            elif is_back_vis and c_back > 0:
                chosen = c_back
            elif is_left_vis and c_left > 0:
                chosen = c_left
            elif is_right_vis and c_right > 0:
                chosen = c_right
            else:
                if y <= cy_3d:
                    chosen = c_front or c_left or c_right or c_back
                else:
                    chosen = c_back or c_left or c_right or c_front

        if chosen == 0:
            chosen = _nearest_nonzero_in_row(f_idx[v], u_x) or _nearest_nonzero_in_row(b_canon[v], u_x) or 1

        color_grid[x, y, z] = chosen

    for x, y, z in zip(oxs, oys, ozs):
        pid = int(part_id_grid[x, y, z])
        if pid > 0:
            parts[id_to_part_name[pid]][x, y, z] = color_grid[x, y, z]

    # Hollow out strictly interior voxels per part (exact same mesh, ~5x faster at 128px!)
    solid_voxels = int(np.count_nonzero(occ))
    if hollow_shell:
        for pname in list(parts.keys()):
            if np.any(parts[pname]):
                parts[pname] = _hollow_part_grid(parts[pname])

    # =========================================================================
    # PASS 3: OPTIONAL STANDALONE WEAPON SPRITE -> 3D BEVELED WEAPON
    # =========================================================================
    if w_idx is not None and np.any(w_idx > 0):
        attach_side = "L" if weapon_style == "bow_shoot" else "R"
        if hand_pts[attach_side]:
            hp = np.array(hand_pts[attach_side], dtype=np.float64)
            h_center = (float(hp[:, 0].mean()), float(hp[:, 1].min()), float(hp[:, 2].mean()))
        else:
            sign = 1.0 if attach_side == "L" else -1.0
            h_center = (cx_3d + sign * (torso_core_half_w + 2.5 * canvas_scale), cy_3d - 1.0 * canvas_scale, float(arm_bot_z + 1))

        if weapon_grip_xy is None:
            wys, wxs = np.nonzero(w_idx > 0)
            weapon_grip_xy = (
                0.5 * (float(wxs.min()) + float(wxs.max())),
                float(wys.min()) + 0.65 * (float(wys.max()) - float(wys.min())),
            )

        wpn_grid = _build_beveled_weapon(
            w_idx,
            grip_xy=weapon_grip_xy,
            hand_center=h_center,
            grid_size=S,
            weapon_style=weapon_style,
            scale=weapon_scale,
            pitch_deg=weapon_pitch_deg,
            yaw_deg=weapon_yaw_deg,
            roll_deg=weapon_roll_deg,
            canvas_scale=canvas_scale,
        )
        wpn_grid[occ] = 0
        parts["Weapon"] = wpn_grid

    info = {
        "canvas_size": C,
        "grid_size": S,
        "ground_y": ground_y,
        "landmarks_z": lm,
        "head_core_rx": round(head_core_rx, 2),
        "torso_core_half_w": round(torso_core_half_w, 2),
        "palette_count": len(pal_map),
        "solid_body_voxels": solid_voxels,
        "hollow_shell_enabled": hollow_shell,
        "part_voxel_counts": {k: int(np.count_nonzero(v)) for k, v in parts.items() if np.any(v)},
    }
    return parts, pal_map, info


def convert_metadata_to_glb(
    metadata_path: Path,
    vox_out: Path,
    glb_out: Path,
    unit_id: Optional[str] = None,
    proportion_profile: Optional[str] = None,
    weapon_style: Optional[str] = None,
    target_height: float = 1.48,
    weapon_scale: float = 0.72,
    weapon_pitch_deg: float = 52.0,
    weapon_yaw_deg: float = -18.0,
    weapon_roll_deg: float = 12.0,
) -> Dict[str, Any]:
    """High-level entry point: read sprite metadata JSON -> voxelize -> rig -> export validated GLB."""
    vox_out = vox_out.resolve()
    glb_out = glb_out.resolve()
    meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    base_dir = metadata_path.parent

    def _resolve(p_str: str) -> Path:
        p = Path(p_str)
        if p.is_absolute():
            return p
        if (PROJECT_ROOT / p).exists():
            return PROJECT_ROOT / p
        return base_dir / p

    entry = meta
    if "views" not in meta and "body_views" not in meta:
        for k, v in meta.items():
            if isinstance(v, dict) and ("views" in v or "body_views" in v):
                entry = v
                if unit_id is None:
                    unit_id = k
                break

    uid = unit_id or meta.get("unit_id") or meta.get("character_id") or metadata_path.stem
    prof = proportion_profile or meta.get("proportion_profile") or "2.5h"
    wstyle = weapon_style or meta.get("weapon_style") or "sword_slash"

    views_dict = entry.get("body_views") or entry.get("views")
    if not views_dict:
        raise ValueError(f"No 'body_views' or 'views' found in {metadata_path}")
    if "body_views" not in entry:
        print(
            "[WARN] Top-level rule recommends separated 'body_views' (weaponless body 4-view) + 'weapon' layer; "
            "falling back to 'views'.",
            file=sys.stderr,
        )

    def _get_view_path(vname: str) -> Path:
        vobj = views_dict[vname]
        if isinstance(vobj, str):
            return _resolve(vobj)
        return _resolve(vobj.get("peeled") or vobj.get("native"))

    front_rgba = _load_rgba(_get_view_path("front"))
    sl_rgba = _load_rgba(_get_view_path("side_left"))
    sr_rgba = _load_rgba(_get_view_path("side_right"))
    back_rgba = _load_rgba(_get_view_path("back"))

    weapon_rgba = None
    weapon_grip_xy = None
    w_info = entry.get("weapon") or meta.get("weapon")
    if isinstance(w_info, dict):
        wp = w_info.get("peeled") or w_info.get("peeled_front") or w_info.get("native")
        if wp:
            weapon_rgba = _load_rgba(_resolve(wp))
        gxy = w_info.get("grip_xy")
        if gxy and len(gxy) == 2:
            weapon_grip_xy = (float(gxy[0]), float(gxy[1]))

    landmarks_y = entry.get("landmarks_y") or meta.get("landmarks_y")
    ground_y = None
    if "peeled_ground_y" in meta and meta["peeled_ground_y"] is not None:
        ground_y = int(meta["peeled_ground_y"])
    elif landmarks_y and "ground_y" in landmarks_y:
        ground_y = int(landmarks_y["ground_y"])
    elif "native_ground_y" in meta:
        ground_y = int(meta["native_ground_y"])

    palette_rgb = entry.get("palette_rgb") or meta.get("palette_rgb")

    parts, pal_map, vox_info = voxelize_4view_humanoid(
        front_rgba=front_rgba,
        side_left_rgba=sl_rgba,
        side_right_rgba=sr_rgba,
        back_rgba=back_rgba,
        proportion_profile=prof,
        weapon_style=wstyle,
        palette_rgb=palette_rgb,
        landmarks_y=landmarks_y,
        ground_y=ground_y,
        weapon_rgba=weapon_rgba,
        weapon_grip_xy=weapon_grip_xy,
        weapon_scale=weapon_scale,
        weapon_pitch_deg=weapon_pitch_deg,
        weapon_yaw_deg=weapon_yaw_deg,
        weapon_roll_deg=weapon_roll_deg,
    )

    metrics = export_rigged_humanoid(
        unit_id=uid,
        parts=parts,
        palette_map=pal_map,
        proportion_profile=prof,
        weapon_style=wstyle,
        vox_out=vox_out,
        glb_out=glb_out,
        target_height=target_height,
    )
    metrics["voxelizer_info"] = vox_info
    return metrics


def main() -> None:
    ap = argparse.ArgumentParser(description="Convert 4-view pixel-art sprites to a rigged, validated 3D voxel GLB.")
    ap.add_argument("--meta", type=Path, required=True, help="Path to 4-view sprite metadata JSON")
    ap.add_argument("--vox-out", type=Path, required=True, help="Output .vox file path")
    ap.add_argument("--glb-out", type=Path, required=True, help="Output .glb file path")
    ap.add_argument("--unit-id", type=str, default=None)
    ap.add_argument("--profile", type=str, default=None, choices=["2.0h", "2.5h", "3.0h"])
    ap.add_argument(
        "--weapon-style",
        type=str,
        default=None,
        choices=["sword_slash", "sword_shield", "spear_thrust", "bow_shoot", "staff_cast"],
    )
    ap.add_argument("--target-height", type=float, default=1.48)
    ap.add_argument("--weapon-scale", type=float, default=0.72)
    ap.add_argument("--weapon-pitch", type=float, default=52.0)
    ap.add_argument("--weapon-yaw", type=float, default=-18.0)
    ap.add_argument("--weapon-roll", type=float, default=12.0)
    args = ap.parse_args()

    metrics = convert_metadata_to_glb(
        metadata_path=args.meta,
        vox_out=args.vox_out,
        glb_out=args.glb_out,
        unit_id=args.unit_id,
        proportion_profile=args.profile,
        weapon_style=args.weapon_style,
        target_height=args.target_height,
        weapon_scale=args.weapon_scale,
        weapon_pitch_deg=args.weapon_pitch,
        weapon_yaw_deg=args.weapon_yaw,
        weapon_roll_deg=args.weapon_roll,
    )
    print(json.dumps(metrics, indent=2))
    if metrics["khronos_errors"] != 0 or metrics["khronos_warnings"] != 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
