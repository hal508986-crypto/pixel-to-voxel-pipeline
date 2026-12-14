"""Modular voxel part builders and pose assembler for the 11 mob soldier classes.

All parts operate at 70.0 vox/m in voxel_base3h_ref space (Z-up, -Y forward, +X left, Z=0 ground).
Body, headgear, backgear, weapon_r, offhand_l, and horse are meshed in separate voxel grids
so triangles never merge across attachment boundaries.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import build_voxel_base3h_ref as base3h
from research.mount_horse import build_warhorse as warhorse

from .palettes import SEAM_INDEX, SLOT_ID, palette_index_for, remap_horse_grid

VOX_PER_METER: float = 70.0

INFANTRY_PHASE1: Tuple[str, ...] = (
    "swordsman",
    "spearman",
    "axeman",
    "archer",
    "mage",
    "apothecary",
)
INFANTRY_PHASE2: Tuple[str, ...] = (
    "heavy_infantry",
    "heavy_spearman",
    "flagbearer",
)
INFANTRY_CLASSES: Tuple[str, ...] = INFANTRY_PHASE1 + INFANTRY_PHASE2
CAVALRY_CLASSES: Tuple[str, ...] = ("light_cavalry", "lancer_cavalry")
ALL_CLASSES: Tuple[str, ...] = INFANTRY_CLASSES + CAVALRY_CLASSES
TIERS: Tuple[str, ...] = ("light", "standard")

# Body canvas centered at (56, 56, 0) -> offset (+8, +8, 0) from base3h (48, 48, 0)
BODY_SHAPE = (112, 112, 148)
BODY_CX, BODY_CY = 56, 56
BASE3H_OFF = (BODY_CX - base3h.CX, BODY_CY - base3h.CY, 0)  # (8, 8, 0)

_BASE3H_PIVOTS: Dict[str, np.ndarray] = {
    b["name"]: np.array(b["pivot"], dtype=np.float64) for b in base3h.BONES
}
_SOCKET_PIVOTS: Dict[str, np.ndarray] = {
    s["name"]: np.array(s["pivot"], dtype=np.float64) for s in base3h.OPTIONAL_SOCKETS
}


# ---------------------------------------------------------------------------
# Shading & VoxelCanvas
# ---------------------------------------------------------------------------
def compute_shaded_palette(
    occ: np.ndarray,
    slot_grid: np.ndarray,
    bias_grid: np.ndarray,
    fixed_shade: np.ndarray,
    seam_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Apply 26-neighbor 3D local AO + top-light to produce 6-shade role palette indices."""
    occ_f = occ.astype(np.float32)
    sx, sy, sz = occ.shape
    pad = np.pad(occ_f, 1, mode="constant", constant_values=0.0)
    nbr = np.zeros_like(occ_f)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx == 0 and dy == 0 and dz == 0:
                    continue
                nbr += pad[1 + dx : 1 + dx + sx, 1 + dy : 1 + dy + sy, 1 + dz : 1 + dz + sz]

    ao = np.clip((nbr - 8.0) / 14.0, 0.0, 1.0)
    up_open = 1.0 - pad[1 : 1 + sx, 1 : 1 + sy, 2 : 2 + sz]
    dn_open = 1.0 - pad[1 : 1 + sx, 1 : 1 + sy, 0:sz]
    front_open = 1.0 - pad[1 : 1 + sx, 0:sy, 1 : 1 + sz]

    light = 0.50 + 0.24 * up_open - 0.14 * dn_open + 0.07 * front_open - 0.30 * ao + bias_grid
    shade = np.clip(np.round(light * 5.0), 0, 5).astype(np.int32)
    shade = np.where(fixed_shade >= 0, fixed_shade, shade)

    out = np.zeros(occ.shape, dtype=np.uint8)
    valid = occ & (slot_grid > 0)
    out[valid] = ((slot_grid[valid].astype(np.int32) - 1) * 6 + shade[valid] + 1).astype(np.uint8)
    if seam_mask is not None:
        out[valid & seam_mask] = SEAM_INDEX
    return out


class VoxelCanvas:
    """Layered voxel builder with (cx, cy, cz) local origin and role-slot painting."""

    def __init__(self, shape: Tuple[int, int, int], origin: Tuple[float, float, float]):
        self.shape = shape
        self.origin = origin
        self.owner = np.zeros(shape, dtype=np.uint8)
        self.slot = np.zeros(shape, dtype=np.uint8)
        self.bias = np.zeros(shape, dtype=np.float32)
        self.fixed = np.full(shape, -1, dtype=np.int8)
        self.seam = np.zeros(shape, dtype=bool)
        self.part_ids: Dict[str, int] = {}
        self.X, self.Y, self.Z = np.ogrid[: shape[0], : shape[1], : shape[2]]

    def pid(self, part: str) -> int:
        if part not in self.part_ids:
            self.part_ids[part] = len(self.part_ids) + 1
        return self.part_ids[part]

    def paint_mask(
        self,
        mask: np.ndarray,
        part: str,
        slot_name: str,
        bval: float = 0.0,
        fshade: int = -1,
        overwrite: bool = True,
        is_seam: bool = False,
    ) -> None:
        if not overwrite:
            mask = mask & (self.owner == 0)
        if not np.any(mask):
            return
        self.owner[mask] = self.pid(part)
        self.slot[mask] = SLOT_ID[slot_name]
        self.bias[mask] = bval
        self.fixed[mask] = fshade
        self.seam[mask] = is_seam

    def paint_existing(
        self,
        mask: np.ndarray,
        slot_name: str,
        bval: float = 0.0,
        fshade: int = -1,
        part: Optional[str] = None,
    ) -> None:
        m = mask & (self.owner > 0)
        if part is not None:
            m = m & (self.owner == self.pid(part))
        if not np.any(m):
            return
        self.slot[m] = SLOT_ID[slot_name]
        if bval != 0.0:
            self.bias[m] = bval
        if fshade >= 0:
            self.fixed[m] = fshade

    def fill_box(
        self,
        part: str,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        z1: float,
        slot_name: str,
        bval: float = 0.0,
        fshade: int = -1,
        overwrite: bool = True,
    ) -> None:
        ox, oy, oz = self.origin
        ix0 = max(0, int(round(ox + x0)))
        ix1 = min(self.shape[0], int(round(ox + x1)))
        iy0 = max(0, int(round(oy + y0)))
        iy1 = min(self.shape[1], int(round(oy + y1)))
        iz0 = max(0, int(round(oz + z0)))
        iz1 = min(self.shape[2], int(round(oz + z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        m = np.zeros(self.shape, dtype=bool)
        m[ix0:ix1, iy0:iy1, iz0:iz1] = True
        self.paint_mask(m, part, slot_name, bval=bval, fshade=fshade, overwrite=overwrite)

    def carve_box(
        self,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        z1: float,
        part: Optional[str] = None,
    ) -> None:
        ox, oy, oz = self.origin
        ix0 = max(0, int(round(ox + x0)))
        ix1 = min(self.shape[0], int(round(ox + x1)))
        iy0 = max(0, int(round(oy + y0)))
        iy1 = min(self.shape[1], int(round(oy + y1)))
        iz0 = max(0, int(round(oz + z0)))
        iz1 = min(self.shape[2], int(round(oz + z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        if part is None:
            self.owner[sl] = 0
            self.slot[sl] = 0
            self.seam[sl] = False
        else:
            p = self.pid(part)
            m = self.owner[sl] == p
            self.owner[sl][m] = 0
            self.slot[sl][m] = 0
            self.seam[sl][m] = False

    def fill_ellipsoid(
        self,
        part: str,
        center: Tuple[float, float, float],
        radii: Tuple[float, float, float],
        slot_name: str,
        bval: float = 0.0,
        fshade: int = -1,
        power: float = 2.0,
        overwrite: bool = True,
    ) -> None:
        ox, oy, oz = self.origin
        cx, cy, cz = ox + center[0], oy + center[1], oz + center[2]
        rx, ry, rz = max(radii[0], 0.5), max(radii[1], 0.5), max(radii[2], 0.5)
        d = (
            np.abs((self.X - cx) / rx) ** power
            + np.abs((self.Y - cy) / ry) ** power
            + np.abs((self.Z - cz) / rz) ** power
        )
        self.paint_mask(d <= 1.0, part, slot_name, bval=bval, fshade=fshade, overwrite=overwrite)

    def fill_capsule(
        self,
        part: str,
        p0: Tuple[float, float, float],
        p1: Tuple[float, float, float],
        r0: Tuple[float, float, float],
        r1: Tuple[float, float, float],
        slot_name: str,
        steps: int = 16,
        bval: float = 0.0,
        fshade: int = -1,
        power: float = 2.2,
        overwrite: bool = True,
    ) -> None:
        for i in range(steps + 1):
            u = i / float(max(steps, 1))
            c = (
                p0[0] + (p1[0] - p0[0]) * u,
                p0[1] + (p1[1] - p0[1]) * u,
                p0[2] + (p1[2] - p0[2]) * u,
            )
            r = (
                r0[0] + (r1[0] - r0[0]) * u,
                r0[1] + (r1[1] - r0[1]) * u,
                r0[2] + (r1[2] - r0[2]) * u,
            )
            self.fill_ellipsoid(part, c, r, slot_name, bval=bval, fshade=fshade, power=power, overwrite=overwrite)

    def extract_shaded_parts(self) -> Dict[str, np.ndarray]:
        occ = self.owner > 0
        shaded = compute_shaded_palette(occ, self.slot, self.bias, self.fixed, self.seam)
        return {
            name: np.where(self.owner == p, shaded, 0).astype(np.uint8)
            for name, p in self.part_ids.items()
            if np.any(self.owner == p)
        }


# ---------------------------------------------------------------------------
# Base body & arm extractors (reusing voxel_base3h_ref geometry cleanly)
# ---------------------------------------------------------------------------
def _build_base_body_canvas() -> VoxelCanvas:
    """Populate a VoxelCanvas with voxel_base3h_ref body parts (C0 neutral skin)."""
    raw_parts, _ = base3h.build_body_voxels()
    cv = VoxelCanvas(BODY_SHAPE, (BODY_CX, BODY_CY, 0.0))
    ox, oy, oz = BASE3H_OFF
    sx, sy, sz = base3h.SHAPE
    for bname, grid in raw_parts.items():
        occ = grid > 0
        mask = np.zeros(BODY_SHAPE, dtype=bool)
        mask[ox : ox + sx, oy : oy + sy, oz : oz + sz] = occ
        cv.paint_mask(mask, bname, "C0", bval=0.0)
    return cv


def _build_base_arm_canvas(side: str, sleeve_slot: str, glove_slot: Optional[str]) -> Tuple[VoxelCanvas, np.ndarray]:
    """Build local-space arm canvas from voxel_base3h_ref with optional sleeve/glove coloring."""
    raw_parts, l_origin = base3h.build_arm_local_voxels(side)
    lshape = (24, 24, 48)
    cv = VoxelCanvas(lshape, (l_origin[0], l_origin[1], l_origin[2]))
    for pname, grid in raw_parts.items():
        occ = grid > 0
        seam = grid == base3h.PALETTE_INDEX["seam_d"]
        slot = "C0"
        if pname.startswith("UpperArm_") or pname.startswith("Forearm_"):
            slot = sleeve_slot
        elif pname.startswith("Hand_") and glove_slot is not None:
            slot = glove_slot
        cv.paint_mask(occ, pname, slot, bval=0.02)
        if np.any(seam):
            cv.seam[occ & seam] = True
    return cv, l_origin


# ---------------------------------------------------------------------------
# Common outfit & armor layering on top of voxel_base3h_ref
# ---------------------------------------------------------------------------
def _apply_body_outfit(cv: VoxelCanvas, soldier_class: str, tier: str) -> None:
    """Apply tunic, trousers, boots, breastplate, pauldrons, or robe on body canvas."""
    Z_rel = cv.Z  # z=0 at ground
    X_rel = cv.X - BODY_CX
    Y_rel = cv.Y - BODY_CY

    # 1. Footwear (Foot + lower Shin boots: Z = 0..16)
    boot_h = 18 if soldier_class in ("heavy_infantry", "heavy_spearman", "lancer_cavalry") else 14
    for part in ("Foot_L", "Foot_R"):
        cv.paint_existing(np.ones(BODY_SHAPE, dtype=bool), "C3", bval=0.0, part=part)
    for part in ("Shin_L", "Shin_R"):
        if soldier_class == "mage":
            cv.paint_existing(np.ones(BODY_SHAPE, dtype=bool), "C1", bval=0.0, part=part)
        else:
            cv.paint_existing(Z_rel < boot_h, "C3", bval=0.02, part=part)
            cv.paint_existing(Z_rel >= boot_h, "C2", bval=0.02, part=part)

    # Heavy greaves on standard heavy classes
    if tier == "standard" and soldier_class in ("heavy_infantry", "heavy_spearman", "lancer_cavalry"):
        for part in ("Shin_L", "Shin_R"):
            cv.paint_existing((Z_rel >= 8) & (Z_rel < 22), "C4", bval=0.06, part=part)

    # 2. Thighs -> Trousers (C2) or Robe
    for part in ("Thigh_L", "Thigh_R"):
        cv.paint_existing(np.ones(BODY_SHAPE, dtype=bool), "C1" if soldier_class == "mage" else "C2", part=part)

    # 3. Pelvis & Spine -> Base tunic / robe
    is_mage = soldier_class == "mage"
    if is_mage:
        # Wide flared A-line floor-length wizard robe (Z=2..70) hiding the legs!
        for zi in range(2, 70):
            t = max(0.0, (70 - zi) / 68.0)  # 0 at chest, 1 at hem
            rx = 11.5 + 8.5 * (t ** 1.15)
            ry = 8.2 + 5.8 * (t ** 1.15)
            d = (np.abs(X_rel / rx) ** 2.3) + (np.abs(Y_rel / ry) ** 2.3)
            part = "Pelvis" if zi < 46 else "Spine"
            cv.paint_mask((Z_rel == zi) & (d <= 1.0), part, "C1", bval=0.03)
        # Front vertical stole + gold/C5 hem trim
        cv.fill_box("Pelvis", -4, 4, -14, -7, 2, 46, "C5", bval=0.08)
        cv.fill_box("Spine", -4, 4, -11, -7, 46, 70, "C5", bval=0.08)
        cv.fill_box("Pelvis", -20, 20, -14, 14, 2, 6, "C5", bval=0.10, overwrite=False)
        # Robe collar/mantle around shoulders
        cv.fill_box("Spine", -14, 14, -10, 10, 62, 71, "C2", bval=0.05)
        cv.fill_box("Spine", -15, 15, -10, 10, 68, 72, "C5", bval=0.08)
        return

    # Non-mage tunic & belt
    cv.paint_existing(np.ones(BODY_SHAPE, dtype=bool), "C1", part="Pelvis")
    cv.paint_existing(Z_rel < 70, "C1", part="Spine")
    # Neck stays C0 neutral skin!
    cv.paint_existing(Z_rel >= 70, "C0", part="Spine")

    # Tunic skirt flap over hips (Z=30..44) for all non-mage classes
    skirt_z0 = 32 if soldier_class in ("apothecary", "archer", "light_cavalry") else 30
    cv.fill_box("Pelvis", -13, 13, -10, 10, skirt_z0, 44, "C1", bval=0.02, overwrite=False)
    # Leather belt (Z=38..43) + metal buckle
    cv.fill_box("Pelvis", -13, 13, -11, 11, 38, 43, "C3", bval=-0.02)
    cv.fill_box("Pelvis", -3, 3, -12, -10, 38, 43, "C4", bval=0.12)

    # Class-specific chest silhouette & armor layers
    if soldier_class == "axeman":
        # Bulkier muscular/padded chest & broad shoulders (distinct from swordsman!)
        cv.fill_box("Spine", -15, 15, -10, 10, 48, 69, "C1", bval=0.04, overwrite=False)
        cv.fill_box("Spine", -17, 17, -9, 9, 60, 70, "C1" if tier == "light" else "C4", bval=0.06)
        # Cross leather chest harness
        for step in range(10):
            u = step / 9.0
            cx = int(round(-10 + 20 * u))
            cz = int(round(46 + 20 * u))
            cv.fill_box("Spine", cx - 2, cx + 2, -12, -9, cz - 2, cz + 2, "C3", bval=0.05)
            cv.fill_box("Spine", -cx - 2, -cx + 2, -12, -9, cz - 2, cz + 2, "C3", bval=0.05)
        # Faction waist sash
        cv.fill_box("Pelvis", -14, 14, -11, 11, 34, 38, "C5", bval=0.08)
        if tier == "standard":
            # Heavy iron shoulder bands
            for sgn in (-1, 1):
                cv.fill_ellipsoid("Spine", (sgn * 16.0, 0.0, 65.0), (5.5, 7.5, 6.5), "C4", bval=0.08, power=2.2)

    elif soldier_class == "swordsman":
        if tier == "standard":
            # Metal breastplate + rounded shoulder pads + hip scabbard
            cv.fill_box("Spine", -11, 11, -11, 9, 48, 68, "C4", bval=0.08)
            cv.fill_box("Spine", -5, 5, -12, -10, 48, 66, "C5", bval=0.10)  # Tabard stripe
            for sgn in (-1, 1):
                cv.fill_ellipsoid("Spine", (sgn * 15.0, 0.0, 65.0), (4.5, 6.2, 5.2), "C4", bval=0.08, power=2.2)
        else:
            cv.fill_box("Spine", -4, 4, -11, -9, 46, 68, "C5", bval=0.08)
        # Empty scabbard on left hip (+X)
        cv.fill_capsule("Pelvis", (13.0, -3.0, 38.0), (16.0, 12.0, 20.0), (2.0, 2.0, 2.0), (1.5, 1.5, 1.5), "C3", steps=10, bval=0.04)

    elif soldier_class == "spearman":
        # Leaner silhouette! Vertical tabard stripe, minimal shoulders even in standard
        cv.fill_box("Spine", -3, 3, -11, -9, 44, 68, "C5", bval=0.10)
        cv.fill_box("Pelvis", -4, 4, -11, -9, 30, 40, "C5", bval=0.08)
        if tier == "standard":
            cv.fill_box("Spine", -10, 10, -11, 9, 54, 67, "C4", bval=0.08)
            cv.fill_box("Spine", -3, 3, -12, -10, 54, 67, "C5", bval=0.10)

    elif soldier_class == "archer":
        # Diagonal quiver strap across chest + cuffed tunic
        for step in range(11):
            u = step / 10.0
            cx = int(round(-10 + 20 * u))
            cz = int(round(46 + 21 * u))
            cv.fill_box("Spine", cx - 1, cx + 2, -12, 11, cz - 1, cz + 2, "C3", bval=0.04)
        cv.fill_box("Spine", -13, 13, -10, 10, 63, 68, "C5", bval=0.06, overwrite=False)
        if tier == "standard":
            # Light asymmetrical left shoulder guard (bow side +X)
            cv.fill_ellipsoid("Spine", (14.5, 0.0, 65.0), (4.0, 5.5, 4.5), "C3", bval=0.06)

    elif soldier_class == "apothecary":
        # Short field tunic (legs/boots clearly exposed!) + chunky bandage pouches on hips!
        cv.fill_box("Spine", -4, 4, -11, -9, 44, 68, "C2", bval=0.06)  # White apron front
        cv.fill_box("Pelvis", -5, 5, -11, -9, 33, 42, "C2", bval=0.06)
        cv.fill_box("Spine", -2, 2, -12, -10, 54, 62, "C6", bval=0.14)  # Glowing emblem on chest
        cv.fill_box("Spine", -4, 4, -12, -10, 57, 59, "C6", bval=0.14)
        # Side hip bandage pouches & potion belt vials (making hips visibly distinct from mage/infantry!)
        for sgn in (-1, 1):
            cv.fill_box("Pelvis", sgn * 12, sgn * 18, -6, 6, 33, 43, "C3", bval=0.05)
            cv.fill_box("Pelvis", sgn * 13, sgn * 19, -4, 4, 40, 45, "C2", bval=0.08)  # White bandage roll
        if tier == "standard":
            for sgn in (-1, 1):
                cv.fill_ellipsoid("Spine", (sgn * 14.5, 0.0, 65.0), (4.0, 5.5, 4.5), "C3", bval=0.04)

    elif soldier_class == "heavy_infantry":
        # Thickest boxy plate silhouette!
        body_mat = "C4" if tier == "standard" else "C1"
        cv.fill_box("Spine", -14, 14, -12, 11, 46, 70, body_mat, bval=0.07)
        cv.fill_box("Pelvis", -15, 15, -12, 11, 27, 45, body_mat, bval=0.04)  # Armored tassets
        cv.fill_box("Pelvis", -5, 5, -13, -10, 25, 44, "C5", bval=0.10)  # Bold front tabard
        cv.fill_box("Spine", -5, 5, -13, -10, 48, 67, "C5", bval=0.10)
        if tier == "standard":
            # Massive layered shoulder pauldrons (+-22 vox wide!)
            for sgn in (-1, 1):
                cv.fill_ellipsoid("Spine", (sgn * 18.0, 0.0, 66.0), (6.8, 9.0, 7.8), "C4", bval=0.10, power=2.3)
                cv.fill_box("Spine", sgn * 15, sgn * 22, -7, 7, 58, 63, "C5", bval=0.08)

    elif soldier_class == "heavy_spearman":
        # Wide heavy armor + tassets + flared spiked pauldrons (completely distinct from lean spearman!)
        body_mat = "C4" if tier == "standard" else "C1"
        cv.fill_box("Spine", -13, 13, -11, 10, 46, 70, body_mat, bval=0.07)
        cv.fill_box("Pelvis", -14, 14, -11, 10, 28, 45, body_mat, bval=0.04)
        cv.fill_box("Pelvis", -5, 5, -12, -10, 26, 44, "C5", bval=0.10)
        cv.fill_box("Spine", -5, 5, -12, -10, 48, 68, "C5", bval=0.10)
        if tier == "standard":
            for sgn in (-1, 1):
                cv.fill_ellipsoid("Spine", (sgn * 17.5, 0.0, 66.0), (6.4, 8.5, 7.5), "C4", bval=0.10, power=2.3)
                # Shoulder fin ridge pointing outward-up
                cv.fill_box("Spine", sgn * 17, sgn * 23, -3, 3, 68, 76, "C5", bval=0.12)

    elif soldier_class == "flagbearer":
        # Proud diagonal faction sash + front/back heraldic tabard
        cv.fill_box("Pelvis", -6, 6, -12, 12, 27, 45, "C5", bval=0.09)
        cv.fill_box("Spine", -6, 6, -11, 11, 46, 69, "C5", bval=0.09)
        for step in range(11):
            u = step / 10.0
            cx = int(round(-11 + 22 * u))
            cz = int(round(46 + 22 * u))
            cv.fill_box("Spine", cx - 2, cx + 2, -12, 12, cz - 2, cz + 2, "C2", bval=0.08)
        if tier == "standard":
            for sgn in (-1, 1):
                cv.fill_ellipsoid("Spine", (sgn * 15.5, 0.0, 65.0), (5.0, 6.5, 5.5), "C4", bval=0.08, power=2.2)

    elif soldier_class == "light_cavalry":
        # Light cavalry tunic + diagonal faction sash, no heavy plate
        cv.fill_box("Spine", -4, 4, -11, -9, 46, 68, "C5", bval=0.08)
        for step in range(10):
            u = step / 9.0
            cx = int(round(-10 + 20 * u))
            cz = int(round(46 + 20 * u))
            cv.fill_box("Spine", cx - 2, cx + 2, -11, 11, cz - 2, cz + 2, "C5", bval=0.08)

    elif soldier_class == "lancer_cavalry":
        # Heavy knightly breastplate + big pauldrons + tabard
        cv.fill_box("Spine", -13, 13, -12, 11, 46, 70, "C4", bval=0.08)
        cv.fill_box("Spine", -5, 5, -13, -10, 48, 68, "C5", bval=0.10)
        cv.fill_box("Pelvis", -14, 14, -12, 11, 31, 45, "C4", bval=0.05)
        cv.fill_box("Pelvis", -5, 5, -13, -10, 30, 44, "C5", bval=0.10)
        for sgn in (-1, 1):
            cv.fill_ellipsoid("Spine", (sgn * 17.5, 0.0, 66.0), (6.5, 8.5, 7.2), "C4", bval=0.10, power=2.3)
            cv.fill_box("Spine", sgn * 15, sgn * 22, -6, 6, 59, 63, "C5", bval=0.08)


# ---------------------------------------------------------------------------
# Modular Headgear (separate voxel grid -> never fuses with Head)
# ---------------------------------------------------------------------------
def _build_headgear(soldier_class: str, tier: str) -> Dict[str, np.ndarray]:
    """Build headgear in Head-centered canvas (origin=(40,40,0) -> (48,48,0) in base3h)."""
    cv = VoxelCanvas((80, 80, 156), (40.0, 40.0, 0.0))

    if tier == "light" and soldier_class not in ("mage", "apothecary", "archer", "flagbearer"):
        # Light infantry cap / faction headband (keeps faceless head visible)
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 102.0), (17.5, 19.0, 8.0), "C1", bval=0.04, power=2.4)
        cv.fill_box("headgear", -18, 18, -20, 19, 97, 102, "C5", bval=0.08)
        cv.carve_box(-14, 14, -16, 15, 74, 101)
        if soldier_class in ("heavy_infantry", "heavy_spearman"):
            # Open-faced light iron kettle cap
            cv.fill_ellipsoid("headgear", (0.0, 0.0, 106.0), (19.0, 20.5, 9.5), "C4", bval=0.08, power=2.3)
            cv.fill_box("headgear", -22, 22, -23, 23, 98, 101, "C4", bval=0.06)
            cv.carve_box(-14, 14, -16, 15, 74, 103)
        return cv.extract_shaded_parts()

    if soldier_class == "swordsman":
        # Rounded sallet helmet with swept rear neck guard & brow crest
        cv.fill_ellipsoid("headgear", (0.0, 0.5, 101.0), (18.5, 20.0, 14.5), "C4", bval=0.09, power=2.4)
        cv.fill_box("headgear", -16, 16, 8, 25, 84, 96, "C4", bval=0.06)  # Rear tail neckguard
        cv.fill_box("headgear", -2, 2, -19, 21, 108, 118, "C5", bval=0.10)  # Crest stripe
        cv.carve_box(-15, 15, -20, 14, 74, 97)  # Keep faceless front clear below brow

    elif soldier_class == "spearman":
        # Tall sleek conical Norman / Spangenhelm (flush rim, zero gap)
        for zi in range(96, 130):
            t = (zi - 96) / 33.0
            rx = 18.0 * (1.0 - 0.85 * t)
            ry = 19.5 * (1.0 - 0.85 * t)
            cv.fill_ellipsoid("headgear", (0.0, 0.0, float(zi)), (rx, ry, 1.8), "C4", bval=0.08 + 0.05 * t, power=2.2)
        cv.fill_box("headgear", -2, 2, -20, -17, 86, 100, "C4", bval=0.08)  # Nasal guard
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 98.0), (18.4, 19.9, 2.2), "C5", bval=0.08, power=2.2)
        cv.carve_box(-15, 15, -16, 15, 74, 97)

    elif soldier_class == "axeman":
        # Broad Norse iron-banded helm with lateral horn-lugs (unmistakably wider!)
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 101.0), (19.0, 20.0, 13.5), "C4", bval=0.08, power=2.4)
        cv.fill_box("headgear", -20, 20, -21, 21, 94, 99, "C3", bval=0.04)  # Iron-leather brow band
        # Short bold curved brow wings/horns on left & right (64px silhouette anchor!)
        for sgn in (-1, 1):
            cv.fill_capsule("headgear", (sgn * 18.0, 0.0, 99.0), (sgn * 28.0, 2.0, 114.0), (3.5, 3.5, 3.5), (1.5, 1.5, 1.5), "C2", steps=10, bval=0.08)
            cv.fill_box("headgear", sgn * 16, sgn * 21, -4, 4, 96, 103, "C4", bval=0.10)
        cv.carve_box(-15, 15, -17, 15, 74, 95)

    elif soldier_class == "archer":
        if tier == "standard":
            # Pointed Ranger Hood + sweeping side feather
            cv.fill_ellipsoid("headgear", (0.0, 2.0, 98.0), (18.5, 21.0, 18.0), "C1", bval=0.03, power=2.3)
            cv.fill_capsule("headgear", (0.0, 14.0, 104.0), (0.0, 28.0, 98.0), (9.0, 8.0, 8.0), (3.0, 3.0, 3.0), "C1", steps=10, bval=0.02)
            # Prominent C5 feather sweeping up-back on right side
            cv.fill_capsule("headgear", (-14.0, -4.0, 106.0), (-22.0, 16.0, 128.0), (2.2, 3.2, 2.2), (1.2, 2.0, 1.2), "C5", steps=12, bval=0.12)
            cv.carve_box(-14, 14, -22, 12, 74, 98)
        else:
            # Light ranger cap + feather
            cv.fill_ellipsoid("headgear", (0.0, 0.0, 103.0), (17.5, 19.0, 8.5), "C1", bval=0.04, power=2.4)
            cv.fill_capsule("headgear", (-13.0, -2.0, 105.0), (-19.0, 13.0, 122.0), (1.8, 2.5, 1.8), (1.0, 1.5, 1.0), "C5", steps=10, bval=0.12)
            cv.carve_box(-14, 14, -17, 15, 74, 100)

    elif soldier_class == "mage":
        # Iconic oversized wide-brimmed crooked wizard hat!
        brim_r = 32.0 if tier == "standard" else 24.0
        peak_z = 144.0 if tier == "standard" else 130.0
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 104.0), (brim_r, brim_r, 3.0), "C1", bval=0.06, power=2.2)
        cv.fill_box("headgear", -18, 18, -18, 18, 106, 111, "C5", bval=0.10)  # Hatband
        cv.fill_box("headgear", -4, 4, -20, -16, 106, 112, "C4", bval=0.14)  # Gold buckle
        # Tall curved pointed spire
        cv.fill_capsule("headgear", (0.0, 0.0, 108.0), (4.0, 10.0, peak_z), (15.0, 15.0, 6.0), (2.0, 2.0, 3.0), "C1", steps=18, bval=0.07)
        cv.carve_box(-16, 16, -18, 18, 74, 102)

    elif soldier_class == "apothecary":
        # FLAT-TOPPED medic cowl-beret (anti-mage silhouette: low, flat, boxy!)
        if tier == "standard":
            # Wide flat pancake/mortarboard medic hat + front band with C6 emblem
            cv.fill_box("headgear", -20, 20, -20, 20, 104, 113, "C1", bval=0.06)
            cv.fill_box("headgear", -18, 18, -19, 19, 98, 105, "C2", bval=0.04)  # White medic wrap
            cv.fill_box("headgear", -4, 4, -21, -18, 104, 112, "C6", bval=0.16)  # Glowing front alchemical gem
            # Side cowl flaps framing neck (never pointy!)
            for sgn in (-1, 1):
                cv.fill_box("headgear", sgn * 15, sgn * 19, -8, 14, 78, 100, "C1", bval=0.0)
            cv.carve_box(-15, 15, -20, 14, 74, 98)
        else:
            cv.fill_box("headgear", -17, 17, -18, 18, 102, 110, "C2", bval=0.06)
            cv.fill_box("headgear", -3, 3, -19, -17, 103, 109, "C6", bval=0.14)
            cv.carve_box(-14, 14, -18, 15, 74, 101)

    elif soldier_class == "heavy_infantry":
        # Flat-topped Cylindrical Bucket Greathelm with visor bar & crest
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 95.0), (19.5, 20.5, 22.0), "C4", bval=0.08, power=4.0)
        cv.fill_box("headgear", -20, 20, -21, 21, 111, 117, "C4", bval=0.12)  # Flat crown rim
        cv.fill_box("headgear", -3, 3, -22, -19, 82, 113, "C5", bval=0.10)  # Front cross vertical
        cv.fill_box("headgear", -15, 15, -22, -19, 95, 100, "C5", bval=0.10)  # Front cross horizontal
        # Recessed visor eye-slit shadow
        cv.carve_box(-13, 13, -23, -18, 92, 95)
        cv.carve_box(-15, 15, -16, 16, 74, 96)

    elif soldier_class == "heavy_spearman":
        # Visored Knight Armet + Tall Sweeping C5 Horsehair Plume!
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 97.0), (19.0, 20.5, 19.0), "C4", bval=0.09, power=2.6)
        cv.fill_box("headgear", -15, 15, -23, -17, 84, 98, "C4", bval=0.10)  # Pointed visor beak
        cv.fill_box("headgear", -2, 2, -24, -20, 88, 96, "C4", bval=0.12)
        # Tall sweeping horsehair plume arching up and back!
        cv.fill_capsule("headgear", (0.0, -4.0, 114.0), (0.0, 18.0, 134.0), (4.5, 6.0, 6.0), (4.5, 8.0, 7.0), "C5", steps=14, bval=0.12)
        cv.fill_capsule("headgear", (0.0, 18.0, 134.0), (0.0, 30.0, 114.0), (4.2, 6.0, 6.0), (2.2, 3.0, 3.0), "C5", steps=12, bval=0.06)
        cv.carve_box(-15, 15, -16, 15, 74, 98)

    elif soldier_class == "flagbearer":
        # Officer plumed morion / beret
        if tier == "standard":
            cv.fill_ellipsoid("headgear", (0.0, 0.0, 102.0), (18.5, 20.0, 12.0), "C4", bval=0.09, power=2.4)
            cv.fill_box("headgear", -3, 3, -21, 21, 110, 118, "C4", bval=0.12)  # Morion comb
        else:
            cv.fill_ellipsoid("headgear", (0.0, 0.0, 103.0), (18.0, 19.5, 9.0), "C1", bval=0.05, power=2.4)
        # Sweeping officer feather plume on left side
        cv.fill_capsule("headgear", (12.0, -2.0, 108.0), (22.0, 18.0, 132.0), (3.0, 4.0, 3.0), (1.8, 2.5, 2.0), "C5", steps=12, bval=0.12)
        cv.carve_box(-14, 14, -17, 15, 74, 98)

    elif soldier_class == "light_cavalry":
        # Open-faced Feathered Cavalier Hat / Light Cap (distinct from closed knight helm!)
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 105.0), (24.0, 24.0, 3.5), "C1", bval=0.05, power=2.3)
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 111.0), (16.5, 17.5, 8.0), "C1", bval=0.06, power=2.4)
        cv.fill_box("headgear", -17, 17, -18, 18, 107, 111, "C5", bval=0.10)
        cv.fill_capsule("headgear", (14.0, -4.0, 111.0), (24.0, 18.0, 128.0), (2.8, 3.5, 2.8), (1.5, 2.0, 1.5), "C5", steps=12, bval=0.12)
        cv.carve_box(-15, 15, -16, 16, 74, 102)

    elif soldier_class == "lancer_cavalry":
        # Heavy Knight Greathelm with Tall C5 Crest Plume
        cv.fill_ellipsoid("headgear", (0.0, 0.0, 96.0), (19.5, 20.5, 21.0), "C4", bval=0.09, power=3.6)
        cv.fill_box("headgear", -14, 14, -23, -17, 84, 98, "C4", bval=0.10)
        cv.fill_capsule("headgear", (0.0, -2.0, 115.0), (0.0, 20.0, 138.0), (4.5, 6.0, 6.0), (4.0, 7.5, 7.0), "C5", steps=14, bval=0.12)
        cv.fill_capsule("headgear", (0.0, 20.0, 138.0), (0.0, 32.0, 116.0), (4.0, 5.5, 5.5), (2.0, 3.0, 3.0), "C5", steps=12, bval=0.06)
        cv.carve_box(-13, 13, -23, -18, 92, 95)
        cv.carve_box(-15, 15, -16, 16, 74, 97)

    return cv.extract_shaded_parts()


# ---------------------------------------------------------------------------
# Modular Backgear (separate voxel grid -> posed with Spine)
# ---------------------------------------------------------------------------
def _build_backgear(soldier_class: str, tier: str) -> Dict[str, np.ndarray]:
    """Build back attachments (quiver, apothecary chest, capes) in Spine-centered canvas."""
    cv = VoxelCanvas((72, 72, 120), (36.0, 26.0, 0.0))  # origin Y=26 so +Y back has plenty of room!

    if soldier_class == "archer":
        # Prominent diagonal leather quiver + protruding feathered arrows peeking above shoulder!
        cv.fill_capsule("backgear", (4.0, 13.0, 44.0), (17.0, 18.0, 82.0), (4.5, 4.5, 4.5), (5.2, 5.2, 5.2), "C3", steps=14, bval=0.04)
        cv.fill_box("backgear", 13, 21, 14, 22, 78, 82, "C5", bval=0.10)  # Quiver collar
        # 4 visible arrow shafts + large C5/C2 fletchings sticking well above shoulder!
        for ax, ay, az in ((15, 16, 98), (20, 19, 102), (13, 21, 96), (18, 14, 100)):
            cv.fill_capsule("backgear", (15.0, 17.0, 78.0), (float(ax), float(ay), float(az)), (1.1, 1.1, 1.1), (1.1, 1.1, 1.1), "C2", steps=6, bval=0.06)
            cv.fill_box("backgear", ax - 2, ax + 2, ay - 2, ay + 2, az - 4, az + 2, "C5", bval=0.14)

    elif soldier_class == "mage":
        # Flowing caster stole / shoulder cape
        for zi in range(18, 68):
            t = (68 - zi) / 50.0
            w = 10.0 + 7.0 * t
            yb = 11.0 + 6.0 * t
            cv.fill_box("backgear", -w, w, yb, yb + 3.0, zi, zi + 1, "C2", bval=0.02)
        cv.fill_box("backgear", -16, 16, 16, 20, 18, 23, "C5", bval=0.10)

    elif soldier_class == "apothecary":
        # BIG boxy wooden apothecary backpack chest! (Key silhouette separator vs mage!)
        cv.fill_box("backgear", -11, 11, 11, 27, 42, 74, "C3", bval=0.05)
        # Iron corner bands
        cv.fill_box("backgear", -12, 12, 11, 28, 42, 46, "C4", bval=0.08)
        cv.fill_box("backgear", -12, 12, 11, 28, 69, 74, "C4", bval=0.08)
        # Rolled white bandage/blanket bedroll strapped across the TOP (Z=74..82)!
        cv.fill_capsule("backgear", (-13.0, 19.0, 78.0), (13.0, 19.0, 78.0), (4.5, 4.5, 4.5), (4.5, 4.5, 4.5), "C2", steps=14, bval=0.08)
        for sgn in (-1, 1):
            cv.fill_box("backgear", sgn * 7 - 1, sgn * 7 + 1, 14, 24, 73, 83, "C3", bval=0.02)
        # Bold glowing emerald-mint C6 medical cross on rear of chest!
        cv.fill_box("backgear", -2, 2, 26, 29, 49, 67, "C6", bval=0.16)
        cv.fill_box("backgear", -8, 8, 26, 29, 56, 60, "C6", bval=0.16)
        # Two glowing potion flasks mounted on left & right side holsters!
        for sgn in (-1, 1):
            cv.fill_box("backgear", sgn * 11, sgn * 16, 15, 22, 49, 62, "C6", bval=0.16)
            cv.fill_box("backgear", sgn * 12, sgn * 15, 17, 20, 62, 66, "C3", bval=0.04)  # Cork

    elif soldier_class in ("heavy_spearman", "lancer_cavalry") and tier == "standard":
        # Heavy flowing war-cape streaming down the back
        z_bot = 14 if soldier_class == "heavy_spearman" else 34
        for zi in range(z_bot, 68):
            t = (68 - zi) / float(68 - z_bot)
            w = 11.0 + 7.5 * t
            yb = 11.0 + 9.0 * t
            cv.fill_box("backgear", -w, w, yb, yb + 3.0, zi, zi + 1, "C1", bval=0.03)
        cv.fill_box("backgear", -18, 18, 19, 23, z_bot, z_bot + 5, "C5", bval=0.10)

    return cv.extract_shaded_parts()


# ---------------------------------------------------------------------------
# Modular Weapon_R & Offhand_L builders (local grip at (0,0,0), zero body fusion)
# ---------------------------------------------------------------------------
def _build_weapon_r(soldier_class: str, tier: str) -> Dict[str, np.ndarray]:
    """Build primary right-hand weapon around grip origin (0,0,0), pointing +Z up by default."""
    if soldier_class == "swordsman":
        cv = VoxelCanvas((32, 32, 88), (16.0, 16.0, 16.0))
        # Pommel & grip (Z = -12..+5)
        cv.fill_box("weapon_r", -2, 2, -2, 2, -12, -8, "C4", bval=0.10)
        cv.fill_box("weapon_r", -1.5, 1.5, -1.5, 1.5, -8, 4, "C3", bval=0.02)
        # Wide bold crossguard
        cv.fill_box("weapon_r", -10, 10, -2.5, 2.5, 4, 8, "C4", bval=0.12)
        # Broad double-edged blade (Z = 8..66, width 7 vox -> crisp 64px read!)
        cv.fill_box("weapon_r", -3.5, 3.5, -1.5, 1.5, 8, 56, "C4", bval=0.12)
        cv.fill_box("weapon_r", -1.5, 1.5, -2.0, 2.0, 10, 52, "C5", bval=0.04)  # Fuller/ridge
        cv.fill_capsule("weapon_r", (0.0, 0.0, 56.0), (0.0, 0.0, 68.0), (3.2, 1.4, 2.0), (0.6, 0.6, 1.5), "C4", steps=6, bval=0.16)
        return cv.extract_shaded_parts()

    if soldier_class == "spearman":
        cv = VoxelCanvas((24, 24, 164), (12.0, 12.0, 32.0))
        # Tall vertical shaft (Z = -26..+106 -> total 132 vox = 1.89 m!)
        cv.fill_box("weapon_r", -1.5, 1.5, -1.5, 1.5, -26, 106, "C3", bval=0.04)
        cv.fill_box("weapon_r", -2.5, 2.5, -2.5, 2.5, 98, 106, "C5", bval=0.10)  # Collar
        # Exaggerated leaf spearhead (Z = 106..128)
        cv.fill_capsule("weapon_r", (0.0, 0.0, 106.0), (0.0, 0.0, 114.0), (2.2, 1.5, 2.0), (4.2, 1.8, 2.0), "C4", steps=6, bval=0.12)
        cv.fill_capsule("weapon_r", (0.0, 0.0, 114.0), (0.0, 0.0, 128.0), (4.2, 1.8, 2.0), (0.6, 0.6, 1.5), "C4", steps=8, bval=0.16)
        return cv.extract_shaded_parts()

    if soldier_class == "axeman":
        cv = VoxelCanvas((48, 48, 104), (24.0, 24.0, 24.0))
        # Thick long axe haft (Z = -18..+72)
        cv.fill_box("weapon_r", -2, 2, -2, 2, -18, 72, "C3", bval=0.04)
        cv.fill_box("weapon_r", -2.5, 2.5, -2.5, 2.5, 45, 50, "C5", bval=0.08)
        cv.fill_box("weapon_r", -2.5, 2.5, -2.5, 2.5, -20, -16, "C4", bval=0.10)
        # MASSIVE crescent bearded battleaxe head jutting FORWARD (-Y) & slightly outward (-X) so it reads huge in Quarter view!
        cv.fill_box("weapon_r", -3, 3, -7, 4, 52, 62, "C4", bval=0.10)  # Socket
        for zi in range(38, 76):
            t = abs(zi - 57) / 19.0
            reach = 22.0 - 6.0 * (t ** 1.5)
            cv.fill_box("weapon_r", -2.0, 2.0, -reach, -4.0, zi, zi + 1, "C4", bval=0.10 + 0.06 * (1.0 - t))
            # Bright bevel edge
            cv.fill_box("weapon_r", -1.2, 1.2, -reach - 2.5, -reach, zi, zi + 1, "C2", bval=0.16)
        # Rear armor-piercing spike (+Y)
        cv.fill_capsule("weapon_r", (0.0, 3.0, 57.0), (0.0, 12.0, 58.0), (1.8, 2.2, 2.2), (0.6, 0.6, 1.0), "C4", steps=6, bval=0.14)
        return cv.extract_shaded_parts()

    if soldier_class == "archer":
        # Drawn arrow in right hand (short, clear)
        cv = VoxelCanvas((20, 36, 20), (10.0, 18.0, 10.0))
        cv.fill_capsule("weapon_r", (0.0, 8.0, 0.0), (0.0, -14.0, 0.0), (1.0, 1.0, 1.0), (1.0, 1.0, 1.0), "C3", steps=10, bval=0.05)
        cv.fill_box("weapon_r", -2, 2, -16, -12, -1.5, 1.5, "C4", bval=0.14)  # Arrowhead
        cv.fill_box("weapon_r", -2, 2, 5, 10, -2, 2, "C5", bval=0.12)  # Fletching
        return cv.extract_shaded_parts()

    if soldier_class == "mage":
        cv = VoxelCanvas((32, 32, 152), (16.0, 16.0, 32.0))
        # Tall ornate arcane staff (Z = -28..+92)
        cv.fill_box("weapon_r", -1.8, 1.8, -1.8, 1.8, -28, 92, "C3", bval=0.04)
        cv.fill_box("weapon_r", -3, 3, -3, 3, 86, 93, "C4", bval=0.12)
        # Crescent / diamond gold cradle (Z = 93..114)
        cv.fill_capsule("weapon_r", (0.0, 0.0, 93.0), (-9.0, 0.0, 104.0), (2.5, 2.5, 2.5), (2.0, 2.0, 2.0), "C4", steps=8, bval=0.12)
        cv.fill_capsule("weapon_r", (0.0, 0.0, 93.0), (9.0, 0.0, 104.0), (2.5, 2.5, 2.5), (2.0, 2.0, 2.0), "C4", steps=8, bval=0.12)
        cv.fill_capsule("weapon_r", (-9.0, 0.0, 104.0), (0.0, 0.0, 114.0), (2.0, 2.0, 2.0), (1.5, 1.5, 2.5), "C4", steps=8, bval=0.14)
        cv.fill_capsule("weapon_r", (9.0, 0.0, 104.0), (0.0, 0.0, 114.0), (2.0, 2.0, 2.0), (1.5, 1.5, 2.5), "C4", steps=8, bval=0.14)
        # Large glowing Arcane Orb (C6!) floating inside cradle
        cv.fill_ellipsoid("weapon_r", (0.0, 0.0, 103.5), (5.0, 5.0, 5.0), "C6", bval=0.22, power=2.0)
        return cv.extract_shaded_parts()

    if soldier_class == "apothecary":
        # SHORT stubby wooden herb-pestle / crook (Z = -10..+36 -> stays BELOW shoulder height!)
        cv = VoxelCanvas((24, 24, 60), (12.0, 12.0, 16.0))
        cv.fill_box("weapon_r", -2, 2, -2, 2, -10, 28, "C3", bval=0.04)
        cv.fill_ellipsoid("weapon_r", (0.0, 0.0, 31.0), (4.5, 4.5, 5.5), "C3", bval=0.06, power=2.2)
        cv.fill_box("weapon_r", -3, 3, -3, 3, 25, 28, "C6", bval=0.16)  # Glowing band
        cv.fill_ellipsoid("weapon_r", (0.0, 0.0, -10.0), (3.5, 3.5, 4.0), "C4", bval=0.10)  # Pestle head
        return cv.extract_shaded_parts()

    if soldier_class == "heavy_infantry":
        # Thick heavy spiked flanged mace (Z = -10..+52)
        cv = VoxelCanvas((32, 32, 76), (16.0, 16.0, 16.0))
        cv.fill_box("weapon_r", -2.2, 2.2, -2.2, 2.2, -10, 36, "C3", bval=0.03)
        cv.fill_box("weapon_r", -3, 3, -3, 3, -12, -8, "C4", bval=0.10)
        # Oversized flanged mace head!
        cv.fill_ellipsoid("weapon_r", (0.0, 0.0, 42.0), (5.5, 5.5, 9.0), "C4", bval=0.10, power=2.4)
        cv.fill_box("weapon_r", -9, 9, -2, 2, 37, 48, "C4", bval=0.14)
        cv.fill_box("weapon_r", -2, 2, -9, 9, 37, 48, "C4", bval=0.14)
        cv.fill_box("weapon_r", -3, 3, -3, 3, 50, 56, "C4", bval=0.16)  # Top spike
        return cv.extract_shaded_parts()

    if soldier_class == "heavy_spearman":
        # ULTRA-TALL winged halberd-pike + fluttering C5 pennant (streaming outward-forward -Y so it clears helmet plume!)
        cv = VoxelCanvas((48, 48, 192), (24.0, 24.0, 34.0))
        cv.fill_box("weapon_r", -2, 2, -2, 2, -30, 122, "C3", bval=0.04)
        # Winged partisan/halberd head (Z = 120..152)
        cv.fill_box("weapon_r", -8, 8, -2, 2, 120, 127, "C4", bval=0.12)
        cv.fill_capsule("weapon_r", (-7.0, 0.0, 124.0), (-12.0, 0.0, 132.0), (2.0, 1.5, 2.0), (0.8, 0.8, 1.2), "C4", steps=6, bval=0.14)
        cv.fill_capsule("weapon_r", (7.0, 0.0, 124.0), (12.0, 0.0, 132.0), (2.0, 1.5, 2.0), (0.8, 0.8, 1.2), "C4", steps=6, bval=0.14)
        cv.fill_capsule("weapon_r", (0.0, 0.0, 124.0), (0.0, 0.0, 154.0), (4.5, 2.0, 2.0), (0.7, 0.7, 1.5), "C4", steps=10, bval=0.16)
        # Fluttering C5 lance pennant along -X/-Y (clear of helmet plume!)
        for xi in range(2, 20):
            u = (xi - 2) / 18.0
            dx = -xi
            dy = -int(round(0.45 * xi + 2.0 * math.sin(u * math.pi * 1.5)))
            h = max(3, int(round(15.0 * (1.0 - 0.65 * u))))
            cv.fill_box("weapon_r", dx - 1, dx + 1, dy - 1, dy + 2, 116 - h, 118, "C5", bval=0.12)
        return cv.extract_shaded_parts()

    if soldier_class == "flagbearer":
        # GIANT Army Standard Pole + Billowing Banner (40 vox wide x 54 vox tall, angled cleanly for Quarter view!)
        cv = VoxelCanvas((84, 60, 212), (56.0, 30.0, 34.0))
        # Tall pole (Z = -30..+160)
        cv.fill_box("weapon_r", -2, 2, -2, 2, -30, 160, "C3", bval=0.04)
        # Ornate spear finial at top (Z = 160..176)
        cv.fill_capsule("weapon_r", (0.0, 0.0, 160.0), (0.0, 0.0, 176.0), (4.0, 2.2, 2.2), (0.7, 0.7, 1.5), "C4", steps=8, bval=0.16)
        # Crossbar (X = -42..+4)
        cv.fill_box("weapon_r", -43, 4, -2, 2, 152, 156, "C4", bval=0.12)
        # HUGE billowing banner flag hanging from crossbar (X = -40..-2, Z = 96..152)
        for xi in range(2, 41):
            u = (xi - 2) / 38.0
            dy = int(round(3.5 * math.sin(u * math.pi * 1.8)))
            z_bot = 98 if (u < 0.35 or u > 0.65) else 110
            for zi in range(z_bot, 152):
                is_border = (zi <= z_bot + 2) or (zi >= 150) or (xi >= 39)
                is_emblem = (abs(xi - 21) + abs(zi - 126)) <= 12
                if is_border:
                    slot = "C4"
                    bval = 0.12
                elif is_emblem:
                    slot = "C5"
                    bval = 0.12
                else:
                    slot = "C1"
                    bval = 0.05
                cv.fill_box("weapon_r", -xi - 1, -xi, dy - 1, dy + 2, zi, zi + 1, slot, bval=bval)
        return cv.extract_shaded_parts()

    if soldier_class == "light_cavalry":
        # Sweeping Curved Cavalry Saber
        cv = VoxelCanvas((32, 48, 72), (16.0, 24.0, 16.0))
        cv.fill_box("weapon_r", -1.5, 1.5, -1.5, 1.5, -8, 4, "C3", bval=0.02)
        cv.fill_box("weapon_r", -2, 2, -6, 6, 4, 7, "C4", bval=0.12)  # Knuckle guard
        for zi in range(7, 50):
            u = (zi - 7) / 43.0
            yc = 4.0 * (u ** 1.7)  # Graceful backward curve along +Y
            w = 3.2 - 1.2 * u
            cv.fill_box("weapon_r", -1.5, 1.5, yc - w, yc + w, zi, zi + 1, "C4", bval=0.14)
        return cv.extract_shaded_parts()

    if soldier_class == "lancer_cavalry":
        # MASSIVE Forward-Couched Knight Lance (along -Y forward!) + Vamplate + Pennant!
        cv = VoxelCanvas((36, 196, 48), (18.0, 154.0, 24.0))
        # Butt counter-weight (+Y = +28 down to 0)
        cv.fill_capsule("weapon_r", (0.0, 28.0, 0.0), (0.0, 4.0, 0.0), (3.0, 2.0, 3.0), (2.2, 2.0, 2.2), "C3", steps=10, bval=0.03)
        # Conical Vamplate Handguard in front of grip (Y = -4..-14)
        cv.fill_capsule("weapon_r", (0.0, -4.0, 0.0), (0.0, -14.0, 0.0), (6.5, 2.0, 6.5), (2.5, 2.0, 2.5), "C4", steps=8, bval=0.12)
        # Long tapering lance shaft (-Y = -14..-126)
        cv.fill_capsule("weapon_r", (0.0, -14.0, 0.0), (0.0, -126.0, 0.0), (2.8, 2.0, 2.8), (1.4, 2.0, 1.4), "C3", steps=24, bval=0.05)
        # Bright steel lance tip (-Y = -126..-146)
        cv.fill_capsule("weapon_r", (0.0, -126.0, 0.0), (0.0, -146.0, 0.0), (2.6, 2.0, 2.6), (0.6, 1.5, 0.6), "C4", steps=8, bval=0.16)
        # Fluttering C5 lance pennant near tip (-Y = -100..-124, hanging down & trailing back!)
        for yi in range(100, 125):
            u = (124 - yi) / 24.0
            dx = int(round(2.2 * math.sin(u * math.pi * 1.5)))
            h = max(3, int(round(14.0 * (1.0 - 0.65 * u))))
            cv.fill_box("weapon_r", dx - 1, dx + 2, -yi - 1, -yi, -h, 0, "C5", bval=0.12)
        return cv.extract_shaded_parts()

    return {}


def _build_offhand_l(soldier_class: str, tier: str) -> Dict[str, np.ndarray]:
    """Build left-hand offhand equipment (shields, bow, lantern, parrying blade)."""
    if soldier_class == "swordsman":
        # Classic Round Bossed Shield facing outward (+X) / forward (-Y)
        r = 14.5 if tier == "standard" else 11.5
        cv = VoxelCanvas((24, 38, 38), (10.0, 19.0, 19.0))
        Y, Z = cv.Y - 19.0, cv.Z - 19.0
        dist = np.sqrt(Y * Y + Z * Z)
        plate = (cv.X >= 10) & (cv.X < 13) & (dist <= r)
        cv.paint_mask(plate, "offhand_l", "C1", bval=0.05)
        cv.paint_mask(plate & (dist >= r - 2.4), "offhand_l", "C4", bval=0.12)  # Iron rim
        cv.paint_mask(plate & ((np.abs(Y) <= 1.8) | (np.abs(Z) <= 1.8)) & (dist < r - 2.4), "offhand_l", "C5", bval=0.10)
        cv.fill_ellipsoid("offhand_l", (3.5, 0.0, 0.0), (2.2, 3.5, 3.5), "C4", bval=0.15)  # Boss
        return cv.extract_shaded_parts()

    if soldier_class == "archer":
        # Large deeply curved C-shaped Greatbow (vertical along Z, bow belly toward -Y!)
        cv = VoxelCanvas((24, 48, 84), (12.0, 24.0, 42.0))
        for zi in range(-33, 34):
            u = zi / 33.0  # -1..+1
            yb = -15.0 * (1.0 - u * u)  # Belly curves far forward (-Y)
            slot = "C4" if abs(zi) >= 28 else "C3"
            cv.fill_box("offhand_l", -1.5, 1.5, yb - 1.5, yb + 2.0, zi, zi + 1, slot, bval=0.06)
        # Grip wrap
        cv.fill_box("offhand_l", -2, 2, -17, -12, -4, 4, "C5", bval=0.10)
        # Visible bowstring connecting upper & lower tips (at Y = 0)!
        cv.fill_box("offhand_l", -0.8, 0.8, -1.0, 1.0, -32, 33, "C2", bval=0.08)
        return cv.extract_shaded_parts()

    if soldier_class == "apothecary":
        # Hanging Glowing Potion Lantern (C4 cage + bright C6 emerald-mint flask) held out!
        cv = VoxelCanvas((28, 28, 48), (14.0, 14.0, 34.0))
        cv.fill_box("offhand_l", -1.5, 1.5, -1.5, 1.5, -4, 6, "C4", bval=0.10)  # Handle hook
        # Lantern frame & cap (hanging at Z = -28..-4)
        cv.fill_box("offhand_l", -7, 7, -7, 7, -8, -4, "C4", bval=0.10)
        cv.fill_box("offhand_l", -7, 7, -7, 7, -28, -24, "C4", bval=0.08)
        for sx in (-6, 5):
            for sy in (-6, 5):
                cv.fill_box("offhand_l", sx, sx + 2, sy, sy + 2, -25, -7, "C4", bval=0.08)
        # Bright glowing C6 potion core inside cage!
        cv.fill_ellipsoid("offhand_l", (0.0, 0.0, -16.5), (5.0, 5.0, 8.5), "C6", bval=0.22, power=2.2)
        return cv.extract_shaded_parts()

    if soldier_class == "heavy_infantry":
        # MASSIVE Tower Shield (Z = -28..+46 -> 74 vox tall x 22 vox wide!)
        cv = VoxelCanvas((24, 36, 92), (10.0, 18.0, 40.0))
        w_half = 11.0 if tier == "standard" else 9.0
        cv.fill_box("offhand_l", 0, 4, -w_half, w_half, -26, 46, "C1", bval=0.05)
        # Heavy C4 rim
        cv.fill_box("offhand_l", 0, 5, -w_half, w_half, 42, 46, "C4", bval=0.12)
        cv.fill_box("offhand_l", 0, 5, -w_half, w_half, -26, -22, "C4", bval=0.12)
        cv.fill_box("offhand_l", 0, 5, -w_half, -w_half + 3, -26, 46, "C4", bval=0.12)
        cv.fill_box("offhand_l", 0, 5, w_half - 3, w_half, -26, 46, "C4", bval=0.12)
        # Bold C5 heraldic cross on shield face
        cv.fill_box("offhand_l", 3, 5, -2.5, 2.5, -20, 40, "C5", bval=0.12)
        cv.fill_box("offhand_l", 3, 5, -w_half + 3, w_half - 3, 8, 14, "C5", bval=0.12)
        return cv.extract_shaded_parts()

    if soldier_class in ("heavy_spearman", "lancer_cavalry"):
        # Knightly Heater / Kite Shield
        cv = VoxelCanvas((24, 36, 52), (10.0, 18.0, 28.0))
        for zi in range(-20, 20):
            u = (zi + 20) / 40.0  # 0 at bottom tip, 1 at top
            w = 2.0 + 9.0 * min(1.0, u / 0.55)
            slot = "C4" if (zi >= 17 or zi <= -17) else "C1"
            cv.fill_box("offhand_l", 0, 3.5, -w, w, zi, zi + 1, slot, bval=0.06)
            if zi < 17 and zi > -17:
                cv.fill_box("offhand_l", 0, 4.0, -w, -w + 2, zi, zi + 1, "C4", bval=0.10)
                cv.fill_box("offhand_l", 0, 4.0, w - 2, w, zi, zi + 1, "C4", bval=0.10)
        # Bold C5 chevron/stripe
        cv.fill_box("offhand_l", 2.5, 4.2, -3, 3, -10, 15, "C5", bval=0.12)
        cv.fill_box("offhand_l", 2.5, 4.2, -7, 7, 3, 8, "C5", bval=0.12)
        return cv.extract_shaded_parts()

    if soldier_class == "flagbearer":
        # Short parrying sword / gladius in left hand
        cv = VoxelCanvas((24, 24, 54), (12.0, 12.0, 14.0))
        cv.fill_box("offhand_l", -1.5, 1.5, -1.5, 1.5, -8, 3, "C3", bval=0.02)
        cv.fill_box("offhand_l", -6, 6, -2, 2, 3, 6, "C4", bval=0.12)
        cv.fill_capsule("offhand_l", (0.0, 0.0, 6.0), (0.0, 0.0, 34.0), (2.2, 1.2, 2.0), (0.6, 0.6, 1.5), "C4", steps=10, bval=0.14)
        return cv.extract_shaded_parts()

    return {}


# ---------------------------------------------------------------------------
# Static Pose Definitions (using voxel_base3h_ref BONES via evaluate_fk_vox)
# ---------------------------------------------------------------------------
_INFANTRY_POSES: Dict[str, Dict[str, Tuple[float, float, float]]] = {
    "swordsman": {
        "UpperArm_R": (-20.0, 4.0, 0.0),
        "Forearm_R": (-34.0, 0.0, 0.0),
        "UpperArm_L": (-24.0, -6.0, 0.0),
        "Forearm_L": (-28.0, 0.0, 0.0),
    },
    "spearman": {
        "UpperArm_R": (-16.0, 4.0, 0.0),
        "Forearm_R": (-28.0, 0.0, 0.0),
        "UpperArm_L": (-6.0, 6.0, 0.0),
        "Forearm_L": (-14.0, 0.0, 0.0),
    },
    "axeman": {
        "UpperArm_R": (-34.0, 16.0, 0.0),
        "Forearm_R": (-28.0, 0.0, 0.0),
        "UpperArm_L": (-14.0, -8.0, 0.0),
        "Forearm_L": (-18.0, 0.0, 0.0),
    },
    "archer": {
        "UpperArm_L": (-46.0, -18.0, 0.0),
        "Forearm_L": (-18.0, 0.0, 0.0),
        "UpperArm_R": (8.0, 4.0, 0.0),
        "Forearm_R": (-42.0, 0.0, 0.0),
    },
    "mage": {
        "UpperArm_R": (-22.0, 6.0, 0.0),
        "Forearm_R": (-24.0, 0.0, 0.0),
        "UpperArm_L": (-18.0, -4.0, 0.0),
        "Forearm_L": (-26.0, 0.0, 0.0),
    },
    "apothecary": {
        "UpperArm_R": (-18.0, 4.0, 0.0),
        "Forearm_R": (-26.0, 0.0, 0.0),
        "UpperArm_L": (-26.0, -12.0, 0.0),
        "Forearm_L": (-24.0, 0.0, 0.0),
    },
    "heavy_infantry": {
        "UpperArm_R": (-20.0, 8.0, 0.0),
        "Forearm_R": (-28.0, 0.0, 0.0),
        "UpperArm_L": (-18.0, -6.0, 0.0),
        "Forearm_L": (-22.0, 0.0, 0.0),
    },
    "heavy_spearman": {
        "UpperArm_R": (-16.0, 6.0, 0.0),
        "Forearm_R": (-26.0, 0.0, 0.0),
        "UpperArm_L": (-24.0, -4.0, 0.0),
        "Forearm_L": (-26.0, 0.0, 0.0),
    },
    "flagbearer": {
        "UpperArm_R": (-22.0, 6.0, 0.0),
        "Forearm_R": (-30.0, 0.0, 0.0),
        "UpperArm_L": (-14.0, -4.0, 0.0),
        "Forearm_L": (-18.0, 0.0, 0.0),
    },
}

_CAVALRY_BASE_LEGS: Dict[str, Tuple[float, float, float]] = {
    "Spine": (4.0, 0.0, 0.0),
    "Head": (-3.0, 0.0, 0.0),
    "Thigh_L": (-26.0, -32.0, -6.0),
    "Shin_L": (34.0, 20.0, 0.0),
    "Foot_L": (-8.0, 0.0, 0.0),
    "Thigh_R": (-26.0, 32.0, 6.0),
    "Shin_R": (34.0, -20.0, 0.0),
    "Foot_R": (-8.0, 0.0, 0.0),
}

_CAVALRY_POSES: Dict[str, Dict[str, Tuple[float, float, float]]] = {
    "light_cavalry": {
        **_CAVALRY_BASE_LEGS,
        "UpperArm_L": (-32.0, 24.0, 8.0),
        "Forearm_L": (-42.0, 12.0, 0.0),
        "UpperArm_R": (-34.0, 36.0, -18.0),
        "Forearm_R": (-28.0, 0.0, 0.0),
    },
    "lancer_cavalry": {
        **_CAVALRY_BASE_LEGS,
        "UpperArm_L": (-28.0, 18.0, 6.0),
        "Forearm_L": (-40.0, 10.0, 0.0),
        "UpperArm_R": (-54.0, -4.0, 0.0),
        "Forearm_R": (-24.0, 0.0, 0.0),
    },
}

# Desired world tilt (rx, ry, rz) in voxel space for each weapon/offhand attachment
_WEAPON_R_WORLD_EULER: Dict[str, Tuple[float, float, float]] = {
    "swordsman": (-16.0, 20.0, 0.0),
    "spearman": (-8.0, 6.0, 0.0),
    "axeman": (-18.0, 18.0, 14.0),
    "archer": (-8.0, 0.0, -18.0),
    "mage": (-6.0, 6.0, 0.0),
    "apothecary": (-10.0, 4.0, 0.0),
    "heavy_infantry": (-14.0, 10.0, 0.0),
    "heavy_spearman": (-10.0, 8.0, 0.0),
    "flagbearer": (-4.0, 4.0, -22.0),
    "light_cavalry": (-16.0, 36.0, 0.0),
    "lancer_cavalry": (-14.0, 0.0, 0.0),  # Forward couched lance tilted slightly upward (-rx raises -Y tip)
}

_OFFHAND_L_WORLD_EULER: Dict[str, Tuple[float, float, float]] = {
    "swordsman": (0.0, 8.0, -82.0),
    "archer": (0.0, 10.0, -28.0),
    "apothecary": (0.0, 0.0, 0.0),
    "heavy_infantry": (0.0, 0.0, -80.0),
    "heavy_spearman": (0.0, 0.0, -78.0),
    "flagbearer": (-18.0, -8.0, 0.0),
    "lancer_cavalry": (0.0, 0.0, -76.0),
}


def _evaluate_static_pose(pose_eulers: Dict[str, Tuple[float, float, float]]) -> Tuple[dict, dict]:
    tracks = {
        b["name"]: [{"euler": list(pose_eulers.get(b["name"], (0.0, 0.0, 0.0))), "offset": [0.0, 0.0, 0.0]}]
        for b in base3h.BONES
    }
    return base3h.evaluate_fk_vox(base3h.BONES, tracks, 0)


def _transform_mesh_pts(
    pos: np.ndarray,
    nrm: np.ndarray,
    pivot: np.ndarray,
    wpos: np.ndarray,
    wrot: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray]:
    if len(pos) == 0:
        return pos, nrm
    rel = pos.astype(np.float64) - pivot[None, :]
    qx, qy, qz, qw = wrot
    qvec = np.array([qx, qy, qz], dtype=np.float64)

    t_pos = 2.0 * np.cross(qvec[None, :], rel)
    out_pos = wpos[None, :] + rel + qw * t_pos + np.cross(qvec[None, :], t_pos)

    n64 = nrm.astype(np.float64)
    t_nrm = 2.0 * np.cross(qvec[None, :], n64)
    out_nrm = n64 + qw * t_nrm + np.cross(qvec[None, :], t_nrm)
    return out_pos.astype(np.float32), out_nrm.astype(np.float32)


def _rotate_mesh_euler(
    pos: np.ndarray,
    nrm: np.ndarray,
    center: np.ndarray,
    euler_deg: Tuple[float, float, float],
) -> Tuple[np.ndarray, np.ndarray]:
    q = base3h.euler_xyz_to_quat_vox(*euler_deg)
    return _transform_mesh_pts(pos, nrm, np.zeros(3, dtype=np.float64), center, q)


def assemble_soldier_meshes(
    soldier_class: str,
    tier: str = "standard",
) -> Tuple[Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]], Tuple[float, float]]:
    """Build and pose all separated voxel layers for the given class and tier.

    Returns:
      (part_meshes_vox, (origin_x, origin_y)) where coordinates are Z-up, -Y forward, Z=0 ground.
    """
    if soldier_class not in ALL_CLASSES:
        raise ValueError(f"Unknown class '{soldier_class}'. Expected one of {ALL_CLASSES}")
    if tier not in TIERS:
        raise ValueError(f"Unknown tier '{tier}'. Expected one of {TIERS}")

    is_cavalry = soldier_class in CAVALRY_CLASSES
    pose = _CAVALRY_POSES[soldier_class] if is_cavalry else _INFANTRY_POSES[soldier_class]
    wpos, wrot = _evaluate_static_pose(pose)

    part_meshes: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}

    # 1. Body parts (in base3h centered space: CX=48, CY=48)
    body_cv = _build_base_body_canvas()
    _apply_body_outfit(body_cv, soldier_class, tier)
    body_grids = body_cv.extract_shaded_parts()
    for bname, grid in body_grids.items():
        pos, nrm, uv, idx = base3h.greedy_mesh_part(grid)
        if len(pos) == 0:
            continue
        pos = pos - np.array(BASE3H_OFF, dtype=np.float32)[None, :]
        pos, nrm = _transform_mesh_pts(pos, nrm, _BASE3H_PIVOTS[bname], wpos[bname], wrot[bname])
        part_meshes[f"body_{bname}"] = (pos, nrm, uv, idx)

    # 2. Arms (L & R)
    sleeve_slot = "C0" if (soldier_class == "axeman" and tier == "light") else "C1"
    glove_slot = "C3" if (tier == "standard" and soldier_class in ("heavy_infantry", "heavy_spearman", "lancer_cavalry", "apothecary")) else None
    for side, sgn in (("L", +1), ("R", -1)):
        arm_cv, l_origin = _build_base_arm_canvas(side, sleeve_slot, glove_slot)
        arm_grids = arm_cv.extract_shaded_parts()
        sh_piv = _BASE3H_PIVOTS[f"UpperArm_{side}"]
        apose_ang = math.radians(-base3h.ARM_ANGLE_DEG * sgn)
        for aname, grid in arm_grids.items():
            pos, nrm, uv, idx = base3h.greedy_mesh_part(grid)
            if len(pos) == 0:
                continue
            pos_rest = base3h.rotate_y_vox(pos.astype(np.float64) - l_origin, apose_ang) + sh_piv
            nrm_rest = base3h.rotate_y_vox(nrm.astype(np.float64), apose_ang)
            pos_p, nrm_p = _transform_mesh_pts(pos_rest, nrm_rest, _BASE3H_PIVOTS[aname], wpos[aname], wrot[aname])
            part_meshes[f"body_{aname}"] = (pos_p, nrm_p, uv, idx)

    # 3. Headgear (separate voxel grid -> posed with Head)
    hg_grids = _build_headgear(soldier_class, tier)
    for k, grid in hg_grids.items():
        pos, nrm, uv, idx = base3h.greedy_mesh_part(grid)
        if len(pos) == 0:
            continue
        pos = pos - np.array([40.0 - base3h.CX, 40.0 - base3h.CY, 0.0], dtype=np.float32)[None, :]
        pos, nrm = _transform_mesh_pts(pos, nrm, _BASE3H_PIVOTS["Head"], wpos["Head"], wrot["Head"])
        part_meshes[k] = (pos, nrm, uv, idx)

    # 4. Backgear (separate voxel grid -> posed with Spine)
    bg_grids = _build_backgear(soldier_class, tier)
    for k, grid in bg_grids.items():
        pos, nrm, uv, idx = base3h.greedy_mesh_part(grid)
        if len(pos) == 0:
            continue
        pos = pos - np.array([36.0 - base3h.CX, 26.0 - base3h.CY, 0.0], dtype=np.float32)[None, :]
        pos, nrm = _transform_mesh_pts(pos, nrm, _BASE3H_PIVOTS["Spine"], wpos["Spine"], wrot["Spine"])
        part_meshes[k] = (pos, nrm, uv, idx)

    # 5. Weapon_R (separate voxel grid -> anchored at posed Weapon_R socket!)
    wr_origin = np.array([16.0, 16.0, 16.0], dtype=np.float64)
    if soldier_class == "spearman":
        wr_origin = np.array([12.0, 12.0, 32.0], dtype=np.float64)
    elif soldier_class == "axeman":
        wr_origin = np.array([24.0, 24.0, 24.0], dtype=np.float64)
    elif soldier_class == "archer":
        wr_origin = np.array([10.0, 18.0, 10.0], dtype=np.float64)
    elif soldier_class == "mage":
        wr_origin = np.array([16.0, 16.0, 32.0], dtype=np.float64)
    elif soldier_class == "apothecary":
        wr_origin = np.array([12.0, 12.0, 16.0], dtype=np.float64)
    elif soldier_class == "heavy_spearman":
        wr_origin = np.array([24.0, 24.0, 34.0], dtype=np.float64)
    elif soldier_class == "flagbearer":
        wr_origin = np.array([56.0, 30.0, 34.0], dtype=np.float64)
    elif soldier_class == "light_cavalry":
        wr_origin = np.array([16.0, 24.0, 16.0], dtype=np.float64)
    elif soldier_class == "lancer_cavalry":
        wr_origin = np.array([18.0, 154.0, 24.0], dtype=np.float64)

    hand_r_piv = _BASE3H_PIVOTS["Hand_R"]
    wr_socket_world = wpos["Hand_R"] + base3h.quat_rotate(wrot["Hand_R"], _SOCKET_PIVOTS["Weapon_R"] - hand_r_piv)
    for k, grid in _build_weapon_r(soldier_class, tier).items():
        pos, nrm, uv, idx = base3h.greedy_mesh_part(grid)
        if len(pos) == 0:
            continue
        pos = pos - wr_origin.astype(np.float32)[None, :]
        pos, nrm = _rotate_mesh_euler(pos, nrm, wr_socket_world, _WEAPON_R_WORLD_EULER[soldier_class])
        part_meshes[k] = (pos, nrm, uv, idx)

    # 6. Offhand_L (separate voxel grid -> anchored at posed Offhand_L socket!)
    ol_origins: Dict[str, Tuple[float, float, float]] = {
        "swordsman": (10.0, 19.0, 19.0),
        "archer": (12.0, 24.0, 42.0),
        "apothecary": (14.0, 14.0, 34.0),
        "heavy_infantry": (10.0, 18.0, 40.0),
        "heavy_spearman": (10.0, 18.0, 28.0),
        "lancer_cavalry": (10.0, 18.0, 28.0),
        "flagbearer": (12.0, 12.0, 14.0),
    }
    hand_l_piv = _BASE3H_PIVOTS["Hand_L"]
    ol_socket_world = wpos["Hand_L"] + base3h.quat_rotate(wrot["Hand_L"], _SOCKET_PIVOTS["Offhand_L"] - hand_l_piv)
    for k, grid in _build_offhand_l(soldier_class, tier).items():
        pos, nrm, uv, idx = base3h.greedy_mesh_part(grid)
        if len(pos) == 0:
            continue
        orig = np.array(ol_origins[soldier_class], dtype=np.float32)
        pos = pos - orig[None, :]
        pos, nrm = _rotate_mesh_euler(pos, nrm, ol_socket_world, _OFFHAND_L_WORLD_EULER.get(soldier_class, (0.0, 0.0, 0.0)))
        part_meshes[k] = (pos, nrm, uv, idx)

    # 7. Cavalry: shift rider onto Rider_Seat and merge unmodified build_horse_voxels()
    if is_cavalry:
        shift = warhorse.RIDER_SHIFT_VOX.astype(np.float32)
        for k, (pos, nrm, uv, idx) in list(part_meshes.items()):
            part_meshes[k] = (pos + shift[None, :], nrm, uv, idx)

        coat = "bay" if soldier_class == "light_cavalry" else "white"
        horse_parts, _ = warhorse.build_horse_voxels()
        for hname, hgrid in horse_parts.items():
            remapped = remap_horse_grid(hgrid, coat)
            pos, nrm, uv, idx = base3h.greedy_mesh_part(remapped)
            if len(pos) > 0:
                part_meshes[f"horse_{hname}"] = (pos, nrm, uv, idx)

        return part_meshes, (float(warhorse.CX), float(warhorse.CY))

    return part_meshes, (float(base3h.CX), float(base3h.CY))
