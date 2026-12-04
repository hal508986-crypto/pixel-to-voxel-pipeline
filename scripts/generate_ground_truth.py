"""Procedural Ground-Truth Voxel Asset Generator for Phase 1.

Generates 6 distinct voxel assets at resolutions 16, 32, 64, 128:
  1. chest            - rectangular / simple form with domed lid & bands
  2. mushroom         - curved dome cap, spots, concave gills, curved stem
  3. sword            - very thin double-edged blade, guard, grip, pommel
  4. chair            - concave cavities under seat and between backrest slats
  5. female_swordsman - 2.5-3 head-tall humanoid in A-pose with separated limbs
  6. dragon           - complex asymmetric winged creature with curved tail

Outputs per (asset, res):
  assets/ground_truth/<asset>/<res>px/
    gt.vox
    gt.npz            (grid: uint8[N,N,N], palette: uint8[K,3])
    palette.json
    views/{front,back,left,right,top,bottom}.png
    depth/{front,back,left,right,top,bottom}.png
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import numpy as np

from vox_io import VIEW_AXES, render_orthographic_view, write_vox

RGB = Tuple[int, int, int]
AssetBuilder = Callable[[int], Tuple[np.ndarray, List[RGB]]]


def _coords(n: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Normalized voxel center coordinates in [0, 1]^3 with shape (n, n, n)."""
    c = (np.arange(n, dtype=np.float32) + 0.5) / float(n)
    return np.meshgrid(c, c, c, indexing="ij")


def _fill_box(grid: np.ndarray, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, slot: int) -> None:
    n = grid.shape[0]
    ix0 = max(0, int(round(x0 * n)))
    ix1 = min(n, int(round(x1 * n)))
    iy0 = max(0, int(round(y0 * n)))
    iy1 = min(n, int(round(y1 * n)))
    iz0 = max(0, int(round(z0 * n)))
    iz1 = min(n, int(round(z1 * n)))
    if ix1 > ix0 and iy1 > iy0 and iz1 > iz0:
        grid[ix0:ix1, iy0:iy1, iz0:iz1] = slot


def _fill_ellipsoid(
    grid: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    cx: float,
    cy: float,
    cz: float,
    rx: float,
    ry: float,
    rz: float,
    slot: int,
) -> None:
    mask = ((X - cx) / max(rx, 1e-4)) ** 2 + ((Y - cy) / max(ry, 1e-4)) ** 2 + ((Z - cz) / max(rz, 1e-4)) ** 2 <= 1.0
    grid[mask] = slot


def _fill_capsule(
    grid: np.ndarray,
    X: np.ndarray,
    Y: np.ndarray,
    Z: np.ndarray,
    p0: Tuple[float, float, float],
    p1: Tuple[float, float, float],
    r0: float,
    r1: float,
    slot: int,
) -> None:
    vx, vy, vz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    v2 = vx * vx + vy * vy + vz * vz
    if v2 < 1e-8:
        mask = (X - p0[0]) ** 2 + (Y - p0[1]) ** 2 + (Z - p0[2]) ** 2 <= r0 * r0
        grid[mask] = slot
        return
    t = np.clip(((X - p0[0]) * vx + (Y - p0[1]) * vy + (Z - p0[2]) * vz) / v2, 0.0, 1.0)
    qx = p0[0] + t * vx
    qy = p0[1] + t * vy
    qz = p0[2] + t * vz
    r = r0 + t * (r1 - r0)
    mask = (X - qx) ** 2 + (Y - qy) ** 2 + (Z - qz) ** 2 <= r * r
    grid[mask] = slot


def _ground_grid(grid: np.ndarray) -> np.ndarray:
    """Shift occupied voxels so minimum z is 0 (grounded)."""
    zs = np.nonzero(grid)[2]
    if len(zs) == 0:
        return grid
    zmin = int(zs.min())
    if zmin == 0:
        return grid
    out = np.zeros_like(grid)
    out[:, :, : grid.shape[2] - zmin] = grid[:, :, zmin:]
    return out


def build_chest(n: int) -> Tuple[np.ndarray, List[RGB]]:
    palette: List[RGB] = [
        (138, 86, 46),   # 1: wood mid
        (102, 58, 28),   # 2: wood dark plank groove
        (168, 112, 62),  # 3: wood highlight
        (58, 62, 70),    # 4: iron band
        (232, 188, 52),  # 5: gold lock & rivets
        (36, 30, 26),    # 6: keyhole / dark shadow
    ]
    grid = np.zeros((n, n, n), dtype=np.uint8)
    X, Y, Z = _coords(n)

    # Base box: X in [0.15, 0.85], Y in [0.24, 0.76], Z in [0.0, 0.44]
    _fill_box(grid, 0.15, 0.85, 0.24, 0.76, 0.00, 0.44, 1)

    # Domed lid: half-cylinder along X centered at Y=0.50, Z=0.44, ry=0.26, rz=0.24
    lid_mask = (
        (X >= 0.15) & (X <= 0.85)
        & (Z >= 0.44)
        & (((Y - 0.50) / 0.26) ** 2 + ((Z - 0.44) / 0.24) ** 2 <= 1.0)
    )
    grid[lid_mask] = 1

    # Horizontal plank grooves
    for gz in (0.14, 0.28):
        groove = (grid > 0) & (np.abs(Z - gz) < 0.022)
        grid[groove] = 2

    # Lid seam
    seam = (grid > 0) & (Z >= 0.41) & (Z <= 0.46)
    grid[seam] = 4

    # Iron corner trim & twin straps
    iron_x = (
        ((X >= 0.15) & (X <= 0.21))
        | ((X >= 0.79) & (X <= 0.85))
        | ((X >= 0.34) & (X <= 0.40))
        | ((X >= 0.60) & (X <= 0.66))
    )
    # Only on outer shell of the chest so wood stays visible inside if cut
    grid[(grid > 0) & iron_x] = 4

    # Bottom rim
    grid[(grid > 0) & (Z <= 0.06)] = 4

    # Gold clasp plate on front (-Y face)
    _fill_box(grid, 0.44, 0.56, 0.21, 0.26, 0.34, 0.50, 5)
    # Dark keyhole
    _fill_box(grid, 0.48, 0.52, 0.20, 0.23, 0.38, 0.44, 6)

    # Top lid wood highlight strip
    grid[(grid == 1) & (Z >= 0.63)] = 3

    return _ground_grid(grid), palette


def build_mushroom(n: int) -> Tuple[np.ndarray, List[RGB]]:
    palette: List[RGB] = [
        (206, 46, 46),   # 1: red cap
        (158, 28, 32),   # 2: dark red cap rim
        (246, 240, 224), # 3: white spots
        (228, 210, 174), # 4: cream stem
        (178, 152, 114), # 5: gills / stem shadow
        (114, 92, 66),   # 6: soil base
    ]
    grid = np.zeros((n, n, n), dtype=np.uint8)
    X, Y, Z = _coords(n)

    # Slightly curved stem: z from 0.0 to 0.54
    stem_cx = 0.50 + 0.04 * np.sin((Z / 0.54) * math.pi)
    stem_cy = 0.50 - 0.03 * np.sin((Z / 0.54) * math.pi)
    stem_r = 0.14 + 0.05 * np.maximum(0.0, 1.0 - Z / 0.22) - 0.02 * (Z / 0.54)
    stem_mask = (Z >= 0.0) & (Z <= 0.54) & (((X - stem_cx) ** 2 + (Y - stem_cy) ** 2) <= stem_r ** 2)
    grid[stem_mask] = 4
    grid[stem_mask & (Z <= 0.06)] = 6

    # Dome cap: ellipsoid centered at (0.50, 0.50, 0.46), rx=0.38, ry=0.38, rz=0.36, clipped z >= 0.44
    cap_outer = (
        (Z >= 0.44)
        & (((X - 0.50) / 0.38) ** 2 + ((Y - 0.50) / 0.38) ** 2 + ((Z - 0.44) / 0.38) ** 2 <= 1.0)
    )
    # Concave underside cavity (gills hollowed upward inside the cap rim!)
    cap_hollow = (
        (Z >= 0.44)
        & (Z <= 0.54)
        & (((X - 0.50) / 0.30) ** 2 + ((Y - 0.50) / 0.30) ** 2 <= 1.0)
        & (((X - 0.50) ** 2 + (Y - 0.50) ** 2) > 0.12 ** 2)
    )
    cap_solid = cap_outer & (~cap_hollow)
    grid[cap_solid] = 1
    # Underside gills ring
    gills = cap_solid & (Z <= 0.50) & (((X - 0.50) ** 2 + (Y - 0.50) ** 2) <= 0.33 ** 2)
    grid[gills] = 5
    # Cap rim dark red
    rim = cap_solid & (Z <= 0.51) & (((X - 0.50) ** 2 + (Y - 0.50) ** 2) > 0.33 ** 2)
    grid[rim] = 2

    # White spots on dome surface
    spots = [
        (0.50, 0.50, 0.80, 0.095),
        (0.30, 0.34, 0.65, 0.085),
        (0.70, 0.34, 0.64, 0.080),
        (0.28, 0.66, 0.63, 0.085),
        (0.72, 0.65, 0.65, 0.085),
        (0.50, 0.18, 0.58, 0.075),
        (0.50, 0.82, 0.59, 0.075),
        (0.18, 0.50, 0.56, 0.070),
        (0.82, 0.50, 0.56, 0.070),
    ]
    for sx, sy, sz, sr in spots:
        sm = cap_solid & (((X - sx) ** 2 + (Y - sy) ** 2 + (Z - sz) ** 2) <= sr ** 2)
        grid[sm] = 3

    return _ground_grid(grid), palette


def build_sword(n: int) -> Tuple[np.ndarray, List[RGB]]:
    palette: List[RGB] = [
        (214, 224, 236), # 1: bright steel edge
        (146, 162, 182), # 2: steel mid/fuller
        (232, 188, 56),  # 3: gold guard & pommel
        (168, 122, 32),  # 4: dark gold trim
        (110, 56, 36),   # 5: leather grip
        (196, 42, 58),   # 6: pommel ruby gem
    ]
    grid = np.zeros((n, n, n), dtype=np.uint8)
    X, Y, Z = _coords(n)

    # Pommel at bottom (Z in [0.02, 0.12])
    _fill_ellipsoid(grid, X, Y, Z, 0.50, 0.50, 0.07, 0.075, 0.055, 0.06, 3)
    _fill_ellipsoid(grid, X, Y, Z, 0.50, 0.50, 0.07, 0.035, 0.062, 0.035, 6)

    # Grip (Z in [0.11, 0.27])
    _fill_box(grid, 0.45, 0.55, 0.46, 0.54, 0.11, 0.27, 5)

    # Crossguard (Z in [0.27, 0.34], wide X in [0.24, 0.76], thin Y in [0.43, 0.57])
    _fill_box(grid, 0.24, 0.76, 0.43, 0.57, 0.27, 0.33, 3)
    # Guard flared tips
    _fill_box(grid, 0.22, 0.27, 0.44, 0.56, 0.29, 0.36, 4)
    _fill_box(grid, 0.73, 0.78, 0.44, 0.56, 0.29, 0.36, 4)

    # Very thin tapered blade (Z in [0.33, 0.96])
    # Width tapers near tip (Z > 0.78); keep at least 1 cell thick along Y even at 16px.
    half_w = np.where(
        Z <= 0.78,
        np.maximum(0.095 - 0.015 * ((Z - 0.33) / 0.45), 1.05 / float(n)),
        np.maximum(0.08 * np.maximum(0.0, (0.96 - Z) / 0.18), 0.55 / float(n) * (Z <= 0.94)),
    )
    # Diamond cross-section: at 16px, voxel centers closest to 0.5 are at |Y-0.5| = 0.5/n
    cell_half = 0.52 / float(n)
    min_half_y = max(cell_half * 1.15, 0.024)
    dx = np.abs(X - 0.50)
    dy = np.abs(Y - 0.50)
    max_dy = np.maximum(cell_half, min_half_y * np.maximum(0.35, 1.0 - dx / np.maximum(half_w, 1e-4)))
    blade = (Z >= 0.33) & (Z <= 0.96) & (dx <= half_w) & (dy <= max_dy)
    grid[blade] = 1
    # Center ridge / fuller
    fuller = blade & (dx <= max(0.035, 0.6 / float(n))) & (Z <= 0.80)
    grid[fuller] = 2

    return _ground_grid(grid), palette


def build_chair(n: int) -> Tuple[np.ndarray, List[RGB]]:
    palette: List[RGB] = [
        (156, 102, 54),  # 1: light oak seat & slats
        (114, 70, 36),   # 2: darker oak frame & legs
        (194, 62, 58),   # 3: red seat cushion
        (150, 40, 38),   # 4: cushion edge trim
    ]
    grid = np.zeros((n, n, n), dtype=np.uint8)

    # 4 distinct legs (open hollow space between them!)
    leg_w = 0.11
    leg_coords = [(0.20, 0.22), (0.69, 0.22), (0.20, 0.67), (0.69, 0.67)]
    for lx, ly in leg_coords:
        _fill_box(grid, lx, lx + leg_w, ly, ly + leg_w, 0.00, 0.42, 2)

    # Lower stretchers connecting legs on left & right sides (leaves front-back & center hollow!)
    _fill_box(grid, 0.22, 0.29, 0.30, 0.69, 0.14, 0.20, 2)
    _fill_box(grid, 0.71, 0.78, 0.30, 0.69, 0.14, 0.20, 2)

    # Seat slab (Z in [0.40, 0.48])
    _fill_box(grid, 0.18, 0.82, 0.20, 0.80, 0.40, 0.48, 1)

    # Seat cushion on top of seat (concave step around rim)
    _fill_box(grid, 0.23, 0.77, 0.24, 0.72, 0.48, 0.54, 3)
    _fill_box(grid, 0.23, 0.77, 0.24, 0.28, 0.48, 0.53, 4)

    # Backrest side posts at back (+Y side: Y in [0.69, 0.79])
    _fill_box(grid, 0.20, 0.31, 0.69, 0.79, 0.48, 0.94, 2)
    _fill_box(grid, 0.69, 0.80, 0.69, 0.79, 0.48, 0.94, 2)

    # Top rail & mid rail (creating hollow openings between slats!)
    _fill_box(grid, 0.20, 0.80, 0.69, 0.79, 0.84, 0.94, 2)
    _fill_box(grid, 0.28, 0.72, 0.71, 0.78, 0.62, 0.68, 1)

    # Vertical backrest slats with clear gaps between them
    _fill_box(grid, 0.40, 0.47, 0.71, 0.77, 0.48, 0.85, 1)
    _fill_box(grid, 0.53, 0.60, 0.71, 0.77, 0.48, 0.85, 1)

    return _ground_grid(grid), palette


def build_female_swordsman(n: int) -> Tuple[np.ndarray, List[RGB]]:
    """2.5~3 head-tall deformed medieval fantasy female swordsman in A-pose (no weapon)."""
    palette: List[RGB] = [
        (246, 206, 174), # 1: skin
        (166, 92, 46),   # 2: chestnut hair
        (118, 60, 28),   # 3: hair shadow / boots dark
        (46, 74, 134),   # 4: navy tunic / skirt
        (214, 222, 232), # 5: light steel chestplate & pauldron
        (232, 188, 56),  # 6: gold belt / trim
        (36, 44, 62),    # 7: eyes / dark boots
        (248, 248, 252), # 8: eye whites / collar
        (188, 52, 64),   # 9: red ribbon / scarf accent
    ]
    grid = np.zeros((n, n, n), dtype=np.uint8)
    X, Y, Z = _coords(n)

    # --- Legs & Boots (clearly separated along X) ---
    for sx in (-1, 1):
        cx = 0.50 + sx * 0.085
        # Boot
        _fill_box(grid, cx - 0.055, cx + 0.055, 0.40, 0.58, 0.00, 0.14, 7)
        _fill_box(grid, cx - 0.050, cx + 0.050, 0.43, 0.56, 0.14, 0.18, 3)
        # Upper leg
        _fill_capsule(grid, X, Y, Z, (cx, 0.50, 0.17), (cx, 0.50, 0.30), 0.048, 0.052, 1)

    # --- Skirt / Waist (flared cone-like tunic bottom) ---
    skirt_r_x = 0.155 - 0.035 * np.clip((Z - 0.24) / 0.16, 0.0, 1.0)
    skirt_r_y = 0.125 - 0.025 * np.clip((Z - 0.24) / 0.16, 0.0, 1.0)
    skirt = (Z >= 0.24) & (Z <= 0.40) & (((X - 0.50) / skirt_r_x) ** 2 + ((Y - 0.50) / skirt_r_y) ** 2 <= 1.0)
    grid[skirt] = 4

    # Gold belt
    belt = (Z >= 0.38) & (Z <= 0.43) & (((X - 0.50) / 0.125) ** 2 + ((Y - 0.50) / 0.105) ** 2 <= 1.0)
    grid[belt] = 6

    # --- Torso & Light Armor ---
    torso = (Z >= 0.42) & (Z <= 0.60) & (((X - 0.50) / 0.125) ** 2 + ((Y - 0.50) / 0.10) ** 2 <= 1.0)
    grid[torso] = 4
    # Silver light breastplate
    plate = (Z >= 0.45) & (Z <= 0.58) & (((X - 0.50) / 0.118) ** 2 + ((Y - 0.48) / 0.095) ** 2 <= 1.0)
    grid[plate] = 5
    # Red scarf / ribbon at collar
    _fill_ellipsoid(grid, X, Y, Z, 0.50, 0.48, 0.60, 0.095, 0.085, 0.032, 9)

    # --- Arms in clean A-pose (separated from torso!) ---
    for sx in (-1, 1):
        # Shoulder pauldron
        _fill_ellipsoid(grid, X, Y, Z, 0.50 + sx * 0.155, 0.50, 0.575, 0.062, 0.062, 0.050, 5)
        # Upper arm -> forearm angled outward (~30 deg A-pose)
        _fill_capsule(
            grid, X, Y, Z,
            (0.50 + sx * 0.165, 0.50, 0.55),
            (0.50 + sx * 0.265, 0.50, 0.38),
            0.042, 0.036, 4,
        )
        # Hand
        _fill_ellipsoid(grid, X, Y, Z, 0.50 + sx * 0.285, 0.50, 0.35, 0.038, 0.038, 0.038, 1)

    # --- Neck & Head (chibi proportion: large distinct head) ---
    _fill_capsule(grid, X, Y, Z, (0.50, 0.50, 0.59), (0.50, 0.50, 0.65), 0.045, 0.045, 1)
    _fill_ellipsoid(grid, X, Y, Z, 0.50, 0.50, 0.77, 0.165, 0.155, 0.160, 1)

    # --- Hair: cap + side bangs + back ponytail ---
    hair_cap = (
        (((X - 0.50) / 0.182) ** 2 + ((Y - 0.515) / 0.175) ** 2 + ((Z - 0.79) / 0.175) ** 2 <= 1.0)
        & ((Z >= 0.81) | (Y >= 0.49))
    )
    grid[hair_cap] = 2
    # Front bangs
    bangs = (
        (Y >= 0.33) & (Y <= 0.46)
        & (Z >= 0.79) & (Z <= 0.90)
        & (np.abs(X - 0.50) <= 0.16)
        & ((((X - 0.50) / 0.18) ** 2 + ((Y - 0.50) / 0.175) ** 2 + ((Z - 0.78) / 0.17) ** 2) <= 1.0)
    )
    grid[bangs] = 2
    # Side locks framing face
    for sx in (-1, 1):
        _fill_capsule(grid, X, Y, Z, (0.50 + sx * 0.145, 0.44, 0.80), (0.50 + sx * 0.155, 0.45, 0.64), 0.038, 0.026, 2)
    # Red hair tie + distinct back ponytail (+Y)
    _fill_ellipsoid(grid, X, Y, Z, 0.50, 0.675, 0.80, 0.045, 0.032, 0.045, 9)
    _fill_capsule(grid, X, Y, Z, (0.50, 0.69, 0.79), (0.50, 0.77, 0.62), 0.068, 0.040, 2)
    _fill_capsule(grid, X, Y, Z, (0.50, 0.77, 0.62), (0.50, 0.74, 0.49), 0.040, 0.018, 3)

    # --- Eyes on front (-Y) surface of face ---
    for sx in (-1, 1):
        ex = 0.50 + sx * 0.068
        # Find frontmost skin surface around eye region
        eye_mask = (grid == 1) & (Y <= 0.39) & (np.abs(X - ex) <= 0.028) & (Z >= 0.71) & (Z <= 0.775)
        grid[eye_mask] = 7
        hi_mask = (grid == 7) & (np.abs(X - (ex - 0.01)) <= 0.014) & (Z >= 0.75)
        grid[hi_mask] = 8

    return _ground_grid(grid), palette


def build_dragon(n: int) -> Tuple[np.ndarray, List[RGB]]:
    """Complex asymmetric winged fantasy dragon."""
    palette: List[RGB] = [
        (46, 134, 86),   # 1: emerald scales
        (28, 92, 60),    # 2: dark scales / wing bones
        (222, 198, 128), # 3: pale belly plates
        (216, 124, 52),  # 4: orange wing membrane
        (236, 224, 194), # 5: horns & claws
        (238, 206, 48),  # 6: glowing yellow eyes / dorsal crest
    ]
    grid = np.zeros((n, n, n), dtype=np.uint8)
    X, Y, Z = _coords(n)

    # Torso (elongated along Y, slightly angled upward toward front -Y)
    _fill_capsule(grid, X, Y, Z, (0.50, 0.34, 0.34), (0.50, 0.62, 0.28), 0.13, 0.14, 1)
    # Pale belly strip on underside
    belly = (grid == 1) & (Z <= 0.27) & (np.abs(X - 0.50) <= 0.09)
    grid[belly] = 3

    # Neck curving forward (-Y) and upward (+Z)
    _fill_capsule(grid, X, Y, Z, (0.50, 0.34, 0.36), (0.50, 0.24, 0.56), 0.088, 0.068, 1)

    # Head & Snout facing -Y
    _fill_ellipsoid(grid, X, Y, Z, 0.50, 0.22, 0.60, 0.085, 0.095, 0.075, 1)
    _fill_capsule(grid, X, Y, Z, (0.50, 0.19, 0.585), (0.50, 0.09, 0.565), 0.058, 0.042, 1)
    # Twin curved horns sweeping back & up
    for sx in (-1, 1):
        _fill_capsule(
            grid, X, Y, Z,
            (0.50 + sx * 0.055, 0.25, 0.65),
            (0.50 + sx * 0.115, 0.34, 0.77),
            0.028, 0.012, 5,
        )
        # Yellow eyes
        _fill_ellipsoid(grid, X, Y, Z, 0.50 + sx * 0.065, 0.165, 0.62, 0.025, 0.025, 0.024, 6)

    # 4 legs with claws (planted at z=0)
    legs = [
        (0.38, 0.34, 0.36, 0.30),  # front right
        (0.62, 0.34, 0.64, 0.30),  # front left
        (0.37, 0.58, 0.34, 0.60),  # hind right
        (0.63, 0.58, 0.66, 0.60),  # hind left
    ]
    for hx, hy, fx, fy in legs:
        _fill_capsule(grid, X, Y, Z, (hx, hy, 0.26), (fx, fy, 0.05), 0.052, 0.042, 2)
        _fill_ellipsoid(grid, X, Y, Z, fx, fy - 0.025, 0.035, 0.045, 0.055, 0.035, 2)
        _fill_ellipsoid(grid, X, Y, Z, fx, fy - 0.065, 0.025, 0.032, 0.022, 0.022, 5)

    # Asymmetric S-curved tail sweeping to the right (+X) and curling forward!
    tail_pts = [
        (0.50, 0.62, 0.27, 0.095),
        (0.53, 0.74, 0.23, 0.070),
        (0.64, 0.84, 0.21, 0.052),
        (0.78, 0.85, 0.24, 0.038),
        (0.86, 0.76, 0.30, 0.026),
        (0.84, 0.67, 0.37, 0.018),
    ]
    for a, b in zip(tail_pts[:-1], tail_pts[1:]):
        _fill_capsule(grid, X, Y, Z, a[:3], b[:3], a[3], b[3], 1)

    # Dorsal spikes along neck, back, and tail
    spike_pts = [
        (0.50, 0.30, 0.54),
        (0.50, 0.36, 0.49),
        (0.50, 0.44, 0.46),
        (0.50, 0.52, 0.44),
        (0.50, 0.60, 0.41),
        (0.56, 0.75, 0.31),
        (0.70, 0.85, 0.29),
    ]
    for px, py, pz in spike_pts:
        _fill_ellipsoid(grid, X, Y, Z, px, py, pz, 0.022, 0.028, 0.042, 6)

    # Spread wings (slightly asymmetric elevation for complex shape!)
    for sx, lift in ((-1, 0.0), (1, 0.04)):
        shoulder = (0.50 + sx * 0.10, 0.40, 0.42)
        elbow = (0.50 + sx * 0.28, 0.44, 0.64 + lift)
        tip = (0.50 + sx * 0.44, 0.56, 0.78 + lift)
        lower_tip = (0.50 + sx * 0.38, 0.62, 0.46 + lift)
        # Wing membrane: thin sheet spanning triangle (shoulder, tip, lower_tip) + (shoulder, elbow, tip)
        # Parameterize across u in [0, 1] along wing span
        for u_step in range(28):
            u = u_step / 27.0
            # Top bone spline shoulder -> elbow -> tip
            if u < 0.5:
                tu = u * 2.0
                top_p = tuple(shoulder[k] + tu * (elbow[k] - shoulder[k]) for k in range(3))
            else:
                tu = (u - 0.5) * 2.0
                top_p = tuple(elbow[k] + tu * (tip[k] - elbow[k]) for k in range(3))
            bot_p = tuple(
                (0.50 + sx * (0.11 + 0.27 * u), 0.47 + 0.15 * u, 0.36 + (0.10 + lift) * u)
            )
            _fill_capsule(grid, X, Y, Z, top_p, bot_p, 0.018, 0.016, 4)
        # Leading wing bones
        _fill_capsule(grid, X, Y, Z, shoulder, elbow, 0.032, 0.026, 2)
        _fill_capsule(grid, X, Y, Z, elbow, tip, 0.026, 0.018, 2)
        _fill_capsule(grid, X, Y, Z, elbow, lower_tip, 0.022, 0.014, 2)

    return _ground_grid(grid), palette


ASSETS: Dict[str, AssetBuilder] = {
    "chest": build_chest,
    "mushroom": build_mushroom,
    "sword": build_sword,
    "chair": build_chair,
    "female_swordsman": build_female_swordsman,
    "dragon": build_dragon,
}


def generate_all(root: Path, resolutions: Tuple[int, ...] = (16, 32, 64, 128)) -> None:
    gt_root = root / "assets" / "ground_truth"
    summary: Dict[str, Dict[str, dict]] = {}

    for name, builder in ASSETS.items():
        summary[name] = {}
        for res in resolutions:
            grid, palette = builder(res)
            out_dir = gt_root / name / f"{res}px"
            views_dir = out_dir / "views"
            depth_dir = out_dir / "depth"
            views_dir.mkdir(parents=True, exist_ok=True)
            depth_dir.mkdir(parents=True, exist_ok=True)

            write_vox(out_dir / "gt.vox", grid, palette)
            np.savez_compressed(
                out_dir / "gt.npz",
                grid=grid,
                palette=np.array(palette, dtype=np.uint8),
            )
            with open(out_dir / "palette.json", "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "resolution": res,
                        "asset": name,
                        "colors": [
                            {"slot": i + 1, "rgb": list(rgb), "hex": f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"}
                            for i, rgb in enumerate(palette)
                        ],
                    },
                    f,
                    indent=2,
                )

            for view in VIEW_AXES:
                c_img, d_img = render_orthographic_view(grid, palette, view)
                c_img.save(views_dir / f"{view}.png")
                d_img.save(depth_dir / f"{view}.png")

            nz = np.nonzero(grid)
            vcount = int(len(nz[0]))
            bounds = (
                [int(nz[0].min()), int(nz[1].min()), int(nz[2].min())]
                + [int(nz[0].max()), int(nz[1].max()), int(nz[2].max())]
                if vcount > 0
                else [0, 0, 0, 0, 0, 0]
            )
            summary[name][f"{res}px"] = {
                "voxels": vcount,
                "palette_colors": len(palette),
                "bounds_min_max": bounds,
            }
            print(f"[GT] {name:18s} {res:3d}px -> {vcount:7d} voxels, bounds={bounds}")

    with open(gt_root / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parent.parent
    generate_all(project_root)
