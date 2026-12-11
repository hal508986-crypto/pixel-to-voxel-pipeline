#!/usr/bin/env python3
"""P2 モジュラーアセット造形ライブラリ（A/B実験・本番24種共通）。

現行正式素体 `voxel_base3h_ref` (96x96x114, 70 vox/m, A-pose 30.5°) の
実測占有ボクセルを解析し、髪型・顔・衣装をコード駆動で生成する。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np
from scipy.ndimage import binary_dilation, label

from core.asset_io import PartVoxelData
from core.base_ref import (
    BASE_REVISION,
    SPACE_ARM_LOCAL_L,
    SPACE_ARM_LOCAL_R,
    SPACE_BODY_WORLD,
    TARGET_BASE_ID,
)
from core.palette import (
    MAT_ACCENT,
    MAT_EYE,
    MAT_EYE_WHITE,
    MAT_FIXED,
    MAT_HAIR,
    MAT_LEATHER,
    MAT_METAL,
    MAT_PRIMARY_CLOTH,
    MAT_SECONDARY_CLOTH,
    MAT_SKIN,
    PAL_BLUSH,
    PAL_BROW_D,
    PAL_EYE_BRIGHT,
    PAL_EYE_DARK,
    PAL_EYE_IRIS,
    PAL_EYE_IRIS_D,
    PAL_EYE_WHITE,
    PAL_GEM_CYAN,
    PAL_GEM_GOLD,
    PAL_GEM_RED,
    PAL_MOUTH_D,
    PAL_MOUTH_M,
    PAL_SEAM_DARK,
)


class SparsePartBuilder:
    """複数空間 (body_world, arm_local_L, arm_local_R) にまたがる疎ボクセルビルダー。"""

    def __init__(self, body_shape: Tuple[int, int, int], arm_shape: Tuple[int, int, int], bone_id_map: Dict[str, int]):
        self.shapes = {
            SPACE_BODY_WORLD: body_shape,
            SPACE_ARM_LOCAL_L: arm_shape,
            SPACE_ARM_LOCAL_R: arm_shape,
        }
        self.bone_id_map = bone_id_map
        self.voxels: Dict[Tuple[int, int, int, int], Tuple[int, float, int, int]] = {}
        self.hides: Dict[Tuple[int, int, int, int], int] = {}

    def _in_bounds(self, space_id: int, x: int, y: int, z: int) -> bool:
        sx, sy, sz = self.shapes[space_id]
        return 0 <= x < sx and 0 <= y < sy and 0 <= z < sz

    def set_vox(
        self,
        space_id: int,
        x: int,
        y: int,
        z: int,
        bone: str,
        mat_id: int,
        bias: float = 0.0,
        fixed_pal: int = 0,
    ) -> None:
        if not self._in_bounds(space_id, x, y, z):
            return
        self.voxels[(space_id, int(x), int(y), int(z))] = (
            int(mat_id),
            float(bias),
            int(fixed_pal),
            self.bone_id_map[bone],
        )

    def set_box(
        self,
        space_id: int,
        x0: int,
        y0: int,
        z0: int,
        x1: int,
        y1: int,
        z1: int,
        bone: str,
        mat_id: int,
        bias: float = 0.0,
        fixed_pal: int = 0,
    ) -> None:
        sx, sy, sz = self.shapes[space_id]
        ix0, ix1 = max(0, int(x0)), min(sx, int(x1))
        iy0, iy1 = max(0, int(y0)), min(sy, int(y1))
        iz0, iz1 = max(0, int(z0)), min(sz, int(z1))
        bid = self.bone_id_map[bone]
        for x in range(ix0, ix1):
            for y in range(iy0, iy1):
                for z in range(iz0, iz1):
                    self.voxels[(space_id, x, y, z)] = (int(mat_id), float(bias), int(fixed_pal), bid)

    def set_ellipsoid(
        self,
        space_id: int,
        cx: float,
        cy: float,
        cz: float,
        rx: float,
        ry: float,
        rz: float,
        bone: str,
        mat_id: int,
        bias: float = 0.0,
        fixed_pal: int = 0,
    ) -> None:
        sx, sy, sz = self.shapes[space_id]
        ix0, ix1 = max(0, int(np.floor(cx - rx))), min(sx, int(np.ceil(cx + rx)) + 1)
        iy0, iy1 = max(0, int(np.floor(cy - ry))), min(sy, int(np.ceil(cy + ry)) + 1)
        iz0, iz1 = max(0, int(np.floor(cz - rz))), min(sz, int(np.ceil(cz + rz)) + 1)
        bid = self.bone_id_map[bone]
        for x in range(ix0, ix1):
            dx = (x - cx) / max(rx, 1e-4)
            dx2 = dx * dx
            if dx2 > 1.0:
                continue
            for y in range(iy0, iy1):
                dy = (y - cy) / max(ry, 1e-4)
                dxy = dx2 + dy * dy
                if dxy > 1.0:
                    continue
                for z in range(iz0, iz1):
                    dz = (z - cz) / max(rz, 1e-4)
                    if dxy + dz * dz <= 1.0:
                        self.voxels[(space_id, x, y, z)] = (int(mat_id), float(bias), int(fixed_pal), bid)

    def carve_box(self, space_id: int, x0: int, y0: int, z0: int, x1: int, y1: int, z1: int) -> None:
        for x in range(int(x0), int(x1)):
            for y in range(int(y0), int(y1)):
                for z in range(int(z0), int(z1)):
                    self.voxels.pop((space_id, x, y, z), None)

    def set_mask(
        self,
        space_id: int,
        mask: np.ndarray,
        bone: str,
        mat_id: int,
        bias: float = 0.0,
        fixed_pal: int = 0,
        overwrite: bool = True,
    ) -> None:
        xs, ys, zs = np.nonzero(mask)
        bid = self.bone_id_map[bone]
        for x, y, z in zip(xs.tolist(), ys.tolist(), zs.tolist()):
            key = (space_id, x, y, z)
            if overwrite or key not in self.voxels:
                self.voxels[key] = (int(mat_id), float(bias), int(fixed_pal), bid)

    def adjust_bias_box(self, space_id: int, x0: int, y0: int, z0: int, x1: int, y1: int, z1: int, delta: float) -> None:
        for x in range(int(x0), int(x1)):
            for y in range(int(y0), int(y1)):
                for z in range(int(z0), int(z1)):
                    k = (space_id, x, y, z)
                    if k in self.voxels:
                        m, b, fp, bid = self.voxels[k]
                        self.voxels[k] = (m, float(b + delta), fp, bid)

    def remove_isolated_voxels(self, space_id: int, min_size: int = 3) -> int:
        """微小な孤立ボクセル（ゴミ）を除去する。"""
        keys = [k for k in self.voxels if k[0] == space_id]
        if not keys:
            return 0
        grid = np.zeros(self.shapes[space_id], dtype=bool)
        for _, x, y, z in keys:
            grid[x, y, z] = True
        lbl, n_comp = label(grid)
        if n_comp <= 1:
            return 0
        counts = np.bincount(lbl.ravel())
        removed = 0
        for k in keys:
            _, x, y, z = k
            if counts[lbl[x, y, z]] < min_size:
                del self.voxels[k]
                removed += 1
        return removed

    def add_hide_mask(self, space_id: int, mask: np.ndarray, bone: str | None = None) -> None:
        xs, ys, zs = np.nonzero(mask)
        bid = 255 if bone is None else self.bone_id_map[bone]
        for x, y, z in zip(xs.tolist(), ys.tolist(), zs.tolist()):
            self.hides[(space_id, x, y, z)] = bid

    def to_part_voxel_data(self) -> PartVoxelData:
        keys = sorted(self.voxels.keys())
        n = len(keys)
        coords = np.zeros((n, 3), dtype=np.int16)
        mat_id = np.zeros((n,), dtype=np.uint8)
        bias = np.zeros((n,), dtype=np.float32)
        fixed_pal = np.zeros((n,), dtype=np.uint8)
        bone_id = np.zeros((n,), dtype=np.uint8)
        space_id = np.zeros((n,), dtype=np.uint8)
        for i, k in enumerate(keys):
            sp, x, y, z = k
            m, b, fp, bid = self.voxels[k]
            space_id[i] = sp
            coords[i] = (x, y, z)
            mat_id[i] = m
            bias[i] = b
            fixed_pal[i] = fp
            bone_id[i] = bid

        hkeys = sorted(self.hides.keys())
        m_cnt = len(hkeys)
        h_coords = np.zeros((m_cnt, 3), dtype=np.int16)
        h_bone = np.zeros((m_cnt,), dtype=np.uint8)
        h_space = np.zeros((m_cnt,), dtype=np.uint8)
        for i, k in enumerate(hkeys):
            sp, x, y, z = k
            h_space[i] = sp
            h_coords[i] = (x, y, z)
            h_bone[i] = self.hides[k]

        return PartVoxelData(
            coords=coords,
            mat_id=mat_id,
            bias=bias,
            fixed_pal=fixed_pal,
            bone_id=bone_id,
            space_id=space_id,
            hide_coords=h_coords,
            hide_bone_id=h_bone,
            hide_space_id=h_space,
        )


def _dilate_xy(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    struct = np.zeros((3, 3, 3), dtype=bool)
    struct[:, :, 1] = True
    out = mask.copy()
    for _ in range(radius):
        out = binary_dilation(out, structure=struct)
    return out


def _dilate_3d_cross(mask: np.ndarray, radius: int = 1) -> np.ndarray:
    struct = np.zeros((3, 3, 3), dtype=bool)
    struct[1, 1, :] = True
    struct[1, :, 1] = True
    struct[:, 1, 1] = True
    out = mask.copy()
    for _ in range(radius):
        out = binary_dilation(out, structure=struct)
    return out


def _front_surface_y(head_occ: np.ndarray, x: int, z: int) -> int | None:
    ys = np.nonzero(head_occ[x, :, z])[0]
    if len(ys) == 0:
        return None
    return int(ys.min())


# ============================================================================
# 1. FACE BUILDERS (P2 improved + new variants + A/B candidates)
# ============================================================================

def build_face_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
    asset_id_override: str | None = None,
) -> tuple[dict, PartVoxelData]:
    """Paint方式: 素体Headの前面表層ボクセルをそのまま着色（形状変化0）。
    対応 variant:
      - face_standard (P2最終採用)
      - face_sharp (P2最終採用)
      - face_gentle (P2新規: たれ目・穏やか)
      - face_calm (P2新規: 細目・落ち着き)
      - ab_face_r1a (A/B候補1A: 最小コンパクト)
      - ab_face_r1b (A/B候補1B: 過剰ディテール・不採用検証用)
      - ab_face_r1c (A/B候補1C: 高コントラストRPG)
    """
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    head_occ = body_parts["Head"] > 0

    def paint_front(x: int, z: int, mat_id: int, fixed_pal: int, depth: int = 1) -> None:
        y0 = _front_surface_y(head_occ, x, z)
        if y0 is None:
            return
        for dy in range(depth):
            if head_occ[x, y0 + dy, z]:
                b.set_vox(SPACE_BODY_WORLD, x, y0 + dy, z, "Head", mat_id, bias=0.0, fixed_pal=fixed_pal)

    # 左右対称の目領域（中心 x=47.5 に対し R: 38..43, L: 52..57、幅6）
    for side, x_start in (("R", 38), ("L", 52)):
        for dx in range(6):
            # dx=0: 外側(目尻), dx=5: 内側(目頭)
            x = (x_start + dx) if side == "R" else (x_start + 5 - dx)

            if variant == "ab_face_r1a":
                # 1A: コンパクト4x4（遠距離64pxで視認性がやや弱い比較候補）
                if dx in (1, 2, 3, 4):
                    paint_front(x, 87, MAT_EYE, PAL_EYE_DARK)
                    if dx == 1:
                        for z in (84, 85, 86):
                            paint_front(x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    else:
                        paint_front(x, 86, MAT_EYE, PAL_EYE_IRIS_D)
                        paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS)
                        paint_front(x, 84, MAT_EYE, PAL_EYE_BRIGHT)
                    if dx == 3:
                        paint_front(x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)
                if dx in (1, 2, 3):
                    paint_front(x, 89, MAT_FIXED, PAL_BROW_D)

            elif variant == "ab_face_r1b":
                # 1B: 過剰ディテール（二重まつげ＋下アイライン＋鼻筋影＋広チーク→64pxでノイズ化）
                paint_front(x, 89, MAT_EYE, PAL_EYE_DARK)
                paint_front(x, 88, MAT_EYE, PAL_EYE_DARK)
                paint_front(x, 82, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1):
                    for z in range(83, 88):
                        paint_front(x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    paint_front(x, 87, MAT_EYE, PAL_EYE_DARK)
                    paint_front(x, 86, MAT_EYE, PAL_EYE_IRIS_D)
                    paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS)
                    paint_front(x, 84, MAT_EYE, PAL_EYE_IRIS_D)
                    paint_front(x, 83, MAT_EYE, PAL_EYE_BRIGHT)
                if dx in (2, 4):
                    paint_front(x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)
                if dx == 3:
                    paint_front(x, 84, MAT_EYE_WHITE, PAL_EYE_WHITE)
                for z in (90, 91):
                    paint_front(x, z, MAT_FIXED, PAL_BROW_D)
                if dx in (0, 1, 2):
                    paint_front(x, 81, MAT_FIXED, PAL_BLUSH)
                    paint_front(x, 80, MAT_FIXED, PAL_BLUSH)

            elif variant in ("face_standard", "ab_face_r1c"):
                # P2標準顔 / 1C: 視認性の高いアーチ上まつげ＋豊かな虹彩階調＋明瞭な白目
                is_final = variant == "face_standard"
                # 上まつげアーチ（中央が高く目尻が優しく下がる）
                lash_z = 88 if dx in (1, 2, 3, 4) else 87
                paint_front(x, lash_z, MAT_EYE, PAL_EYE_DARK)
                if dx in (0, 1, 2, 3, 4):
                    paint_front(x, 87, MAT_EYE, PAL_EYE_DARK)
                # 白目（外側 dx=0..1, z=83..86）
                if dx in (0, 1):
                    for z in range(83, 87):
                        paint_front(x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    # 虹彩（dx=2..5, z=83..86）: 上暗→中→下明のクリアグラデーション
                    paint_front(x, 86, MAT_EYE, PAL_EYE_IRIS_D)
                    paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS)
                    paint_front(x, 84, MAT_EYE, PAL_EYE_IRIS)
                    paint_front(x, 83, MAT_EYE, PAL_EYE_BRIGHT)
                    if is_final and dx in (3, 4):
                        paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS_D)
                # キャッチライト（左上1-vox + 下端微小反射なし＝ノイズ抑制）
                if dx == 4:
                    paint_front(x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)
                # 眉（表情豊かな自然なアーチ z=90..91）
                if dx in (1, 2, 3, 4):
                    bz = 91 if (is_final and dx in (2, 3)) else 90
                    paint_front(x, bz, MAT_FIXED, PAL_BROW_D)
                # 控えめチーク（z=81）
                if dx in (0, 1):
                    paint_front(x, 81, MAT_FIXED, PAL_BLUSH)

            elif variant == "face_sharp":
                # P2改善 つり目系: 明確な切れ長ライン＋凛々しい斜め眉（64pxでも即判別）
                z_lift = 2 if dx == 0 else (1 if dx == 1 else 0)
                # 鋭角な上まつげ
                paint_front(x, 87 + z_lift, MAT_EYE, PAL_EYE_DARK)
                if dx <= 3:
                    paint_front(x, 86 + z_lift, MAT_EYE, PAL_EYE_DARK)
                # 白目（外側のみ細くシャープ）
                if dx in (0, 1):
                    for z in range(84 + (1 if dx == 0 else 0), 86 + z_lift):
                        paint_front(x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    # 切れ長虹彩 (高さ4 vox: z=83..86)
                    paint_front(x, 86, MAT_EYE, PAL_EYE_DARK)
                    paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS_D)
                    paint_front(x, 84, MAT_EYE, PAL_EYE_IRIS)
                    paint_front(x, 83, MAT_EYE, PAL_EYE_BRIGHT)
                if dx == 4:
                    paint_front(x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)
                # 凛々しく上がった斜め眉（内側 z=89 → 外側 z=91）
                if dx in (0, 1, 2, 3, 4):
                    bz = 91 if dx <= 1 else (90 if dx <= 3 else 89)
                    paint_front(x, bz, MAT_FIXED, PAL_BROW_D)

            elif variant == "face_gentle":
                # P2新規 たれ目・穏やかな顔: 目尻が2 vox下がる優しい瞳＋ハの字眉＋温かい頬
                z_drop = -1 if dx <= 1 else 0
                # 柔らかなたれ目上まつげ
                paint_front(x, 87 + z_drop, MAT_EYE, PAL_EYE_DARK)
                if dx in (2, 3, 4):
                    paint_front(x, 88, MAT_EYE, PAL_EYE_DARK)
                # 白目（外側下がり）
                if dx in (0, 1):
                    for z in range(82, 87 + z_drop):
                        paint_front(x, z, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    # 大きめで丸い瞳 (z=82..86)
                    paint_front(x, 86, MAT_EYE, PAL_EYE_IRIS_D)
                    paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS)
                    paint_front(x, 84, MAT_EYE, PAL_EYE_IRIS)
                    paint_front(x, 83, MAT_EYE, PAL_EYE_BRIGHT)
                    paint_front(x, 82, MAT_EYE, PAL_EYE_BRIGHT)
                # 大きめハイライトで親しみやすさ
                if dx == 4:
                    paint_front(x, 86, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    paint_front(x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)
                # 優しい下がり眉（内側 z=91 → 外側 z=89）
                if dx in (1, 2, 3, 4):
                    bz = 89 if dx == 1 else (90 if dx <= 3 else 91)
                    paint_front(x, bz, MAT_FIXED, PAL_BROW_D)
                # 温かいチーク
                if dx in (0, 1):
                    paint_front(x, 80, MAT_FIXED, PAL_BLUSH)

            elif variant == "face_calm":
                # P2新規 細目・落ち着いた顔: 3 vox高の涼やかな細目＋水平眉＋落ち着いた口元
                # しっかりした水平上まぶた (z=86)
                paint_front(x, 86, MAT_EYE, PAL_EYE_DARK)
                if dx in (1, 2, 3, 4):
                    paint_front(x, 87, MAT_EYE, PAL_EYE_DARK)
                # 白目（z=84..85 の細いスリット）
                if dx in (0, 1):
                    paint_front(x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)
                    paint_front(x, 84, MAT_EYE_WHITE, PAL_EYE_WHITE)
                else:
                    # 落ち着いた瞳 (z=84..85 の2 vox高)
                    paint_front(x, 85, MAT_EYE, PAL_EYE_IRIS_D)
                    paint_front(x, 84, MAT_EYE, PAL_EYE_IRIS)
                    if dx in (3, 4):
                        paint_front(x, 84, MAT_EYE, PAL_EYE_BRIGHT)
                if dx == 4:
                    paint_front(x, 85, MAT_EYE_WHITE, PAL_EYE_WHITE)
                # 落ち着いた直線眉 (z=90)
                if dx in (0, 1, 2, 3, 4):
                    paint_front(x, 90, MAT_FIXED, PAL_BROW_D)

    # 鼻筋（1Bのみ過剰ディテール比較として描画）
    if variant == "ab_face_r1b":
        for z in (81, 82, 83):
            paint_front(47, z, MAT_FIXED, PAL_SEAM_DARK)
            paint_front(48, z, MAT_FIXED, PAL_SEAM_DARK)

    # 口の造形（表情差を明確化）
    if variant in ("face_standard", "ab_face_r1c"):
        # 親しみやすい微笑み
        for x in (46, 47, 48, 49):
            paint_front(x, 78, MAT_FIXED, PAL_MOUTH_M)
        for x in (47, 48):
            paint_front(x, 77, MAT_FIXED, PAL_MOUTH_D)
    elif variant == "face_sharp":
        # 引き締まった凛々しい一文字口
        for x in (46, 47, 48, 49):
            paint_front(x, 78, MAT_FIXED, PAL_MOUTH_D)
    elif variant == "face_gentle":
        # 穏やかな微笑み（口角やや上がり）
        paint_front(45, 79, MAT_FIXED, PAL_MOUTH_M)
        paint_front(50, 79, MAT_FIXED, PAL_MOUTH_M)
        for x in (46, 47, 48, 49):
            paint_front(x, 78, MAT_FIXED, PAL_MOUTH_M)
        for x in (47, 48):
            paint_front(x, 77, MAT_FIXED, PAL_MOUTH_D)
    elif variant == "face_calm":
        # 控えめで落ち着いた小口
        for x in (47, 48):
            paint_front(x, 78, MAT_FIXED, PAL_MOUTH_D)
    elif variant == "ab_face_r1a":
        for x in (47, 48):
            paint_front(x, 78, MAT_FIXED, PAL_MOUTH_M)
    elif variant == "ab_face_r1b":
        for x in (45, 46, 47, 48, 49, 50):
            paint_front(x, 78, MAT_FIXED, PAL_MOUTH_D)
            paint_front(x, 77, MAT_FIXED, PAL_MOUTH_M)

    vdata = b.to_part_voxel_data()
    names = {
        "face_standard": "標準的な顔 / Standard Face (P2)",
        "face_sharp": "つり目系の顔 / Sharp Face (P2)",
        "face_gentle": "たれ目・穏やかな顔 / Gentle Face",
        "face_calm": "細目・落ち着いた顔 / Calm Face",
        "ab_face_r1a": "A/B 1A Compact Face",
        "ab_face_r1b": "A/B 1B Overdetailed Face",
        "ab_face_r1c": "A/B 1C High-Contrast RPG Face",
    }
    aid = asset_id_override or variant
    meta = {
        "asset_id": aid,
        "display_name": names.get(variant, aid),
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "face",
        "compose_mode": "paint",
        "bones": ["Head"],
        "socket": None,
        "coordinate_space": "body_world",
        "origin": [48.0, 48.0, 0.0],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{aid}.npz",
        "hide_mask_ref": None,
        "color_categories": ["Eye", "EyeWhite", "FixedColor"],
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": [],
            "clipping_notes": "Paint方式のため素体形状を変更せず、全髪型・頭装備と競合なし。",
        },
        "priority": 10,
        "tags": ["face", "paint", "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata


# ============================================================================
# 2. HAIR BUILDERS (P2 improved + 4 new hairstyles + A/B candidates)
# ============================================================================

def _sculpt_hair_base_dome(
    b: SparsePartBuilder,
    head_occ: np.ndarray,
    body_shape: Tuple[int, int, int],
    crown_boost: int = 2,
    part_x: int | None = None,
    face_open_z: int = 94,
) -> None:
    """ヘルメット感を抑えた段階的面取り頭頂ベースを生成する。"""
    gx, gy, gz = np.indices(body_shape)
    dil2 = _dilate_3d_cross(head_occ, radius=2)
    shell = dil2 & ~head_occ
    face_open = (gy <= 36) & (gz < face_open_z)
    chin_open = (gz < 80) & (gy < 54)
    hair_cap = shell & ~face_open & ~chin_open & (gz >= 78)
    b.set_mask(SPACE_BODY_WORLD, hair_cap, "Head", MAT_HAIR, bias=0.02)

    # 頭頂の自然な丸み（2-vox段階的面取り楕円ドーム）
    if crown_boost >= 2:
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 108.5, 15.5, 16.5, 5.2, "Head", MAT_HAIR, bias=0.10)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 110.5, 11.5, 12.5, 3.2, "Head", MAT_HAIR, bias=0.16)
    elif crown_boost == 1:
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 108.0, 15.0, 16.0, 4.2, "Head", MAT_HAIR, bias=0.08)

    # 分け目の陰影溝（1-vox浅い凹み + 暗バイアス）
    if part_x is not None:
        b.adjust_bias_box(SPACE_BODY_WORLD, part_x, 32, 106, part_x + 1, 58, 114, -0.24)
        b.adjust_bias_box(SPACE_BODY_WORLD, part_x - 1, 34, 108, part_x + 2, 56, 114, -0.10)


def _add_strand_bundle(
    b: SparsePartBuilder,
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    z_bot: int,
    z_top: int,
    bias: float = 0.06,
    taper_bottom: bool = True,
) -> None:
    """立体的な毛束（先端テーパー＋境界陰影）を配置する。"""
    b.set_box(SPACE_BODY_WORLD, x0, y0, z_bot + (2 if taper_bottom else 0), x1, y1, z_top, "Head", MAT_HAIR, bias=bias)
    if taper_bottom and (x1 - x0) >= 2:
        # 先端2 voxを1 vox細くして自然な毛先を作る
        tx0 = x0 + (1 if (x1 - x0) >= 3 else 0)
        tx1 = x1 - (1 if (x1 - x0) >= 4 else 0)
        b.set_box(SPACE_BODY_WORLD, tx0, y0, z_bot, tx1, y1, z_bot + 2, "Head", MAT_HAIR, bias=bias - 0.08)


def build_hair_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
    asset_id_override: str | None = None,
) -> tuple[dict, PartVoxelData]:
    """Overlay方式: P2改善髪型（2種）＋新規髪型（4種）＋A/B候補（3種）。"""
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    head_occ = body_parts["Head"] > 0

    if variant == "ab_hair_r1a":
        # A/B 1A: ボリューム重視の太束ショート（シルエット明瞭だが頭が大きく見えやすい）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=2, part_x=45)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.0, 109.0, 17.5, 18.0, 6.0, "Head", MAT_HAIR, bias=0.12)
        for x0, x1, y0, zb in ((33, 39, 27, 89), (39, 45, 27, 91), (45, 51, 26, 87), (51, 57, 27, 91), (57, 63, 27, 89)):
            _add_strand_bundle(b, x0, x1, y0, 32, zb, 97, bias=0.08)
        for sx0, sx1 in ((29, 34), (62, 67)):
            b.set_box(SPACE_BODY_WORLD, sx0, 34, 80, sx1, 47, 95, "Head", MAT_HAIR, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 35, 62, 76, 61, 68, 86, "Head", MAT_HAIR, bias=-0.04)

    elif variant == "ab_hair_r1b":
        # A/B 1B: 過剰1-voxギザギザ細束（64px縮小時にノイズ化・輪郭不安定→不採用検証用）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=1, part_x=None)
        for i, x in enumerate(range(34, 62, 2)):
            zb = 88 + ((i * 3) % 5)
            y_off = 27 + (i % 2)
            b.set_box(SPACE_BODY_WORLD, x, y_off, zb, x + 1, 32, 97, "Head", MAT_HAIR, bias=0.14 if i % 2 == 0 else -0.14)
        for sx in (30, 64):
            for z in range(78, 94, 2):
                b.set_box(SPACE_BODY_WORLD, sx, 34 + (z % 3), z, sx + 2, 43, z + 1, "Head", MAT_HAIR, bias=-0.10)
        for x in range(36, 60, 2):
            b.set_box(SPACE_BODY_WORLD, x, 63, 75 + (x % 3), x + 1, 67, 84, "Head", MAT_HAIR, bias=-0.12)

    elif variant in ("ab_hair_r1c", "hair_short"):
        # 1C / P2最終 hair_short: 分け目＋大小毛束階層＋側頭〜後頭部連続レイヤー＋段差襟足
        is_final = variant == "hair_short"
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=2, part_x=43)

        # 前髪：左寄り分け目 (x=43) から左右へ流れる大小毛束（目 z=83..88 を隠さず立体感）
        bangs = [
            (33, 37, 28, 88, 0.04),  # 左こめかみ
            (37, 42, 27, 91, 0.10),  # 大束1
            (42, 44, 29, 93, -0.14), # 分け目谷（陰影）
            (44, 49, 26, 88, 0.14),  # 主軸の斜め前髪束（1 vox前方突出）
            (49, 53, 27, 90, 0.08),  # 中束
            (53, 58, 28, 91, 0.06),  # 大束2
            (58, 63, 28, 88, 0.04),  # 右こめかみ
        ]
        for x0, x1, y0, zb, bi in bangs:
            _add_strand_bundle(b, x0, x1, y0, 32, zb, 97, bias=bi, taper_bottom=True)

        # 側頭部〜耳前もみあげ（連続カーブ＋テーパー）
        for side_sign, sx0, sx1 in ((-1, 30, 34), (1, 62, 66)):
            b.set_box(SPACE_BODY_WORLD, sx0, 34, 83, sx1, 48, 96, "Head", MAT_HAIR, bias=0.04)
            # 耳上レイヤー段差
            b.set_box(SPACE_BODY_WORLD, sx0 + (1 if side_sign < 0 else 0), 35, 79, sx1 - (0 if side_sign < 0 else 1), 44, 83, "Head", MAT_HAIR, bias=-0.04)
            # 側頭〜後頭部へのつなぎ毛束
            b.set_box(SPACE_BODY_WORLD, sx0 + (1 if side_sign < 0 else -1), 48, 80, sx1 + (1 if side_sign < 0 else -1), 62, 95, "Head", MAT_HAIR, bias=0.00)

        # 後頭部レイヤー（丸み＋縦毛束陰影溝＋段差襟足）
        b.set_box(SPACE_BODY_WORLD, 35, 61, 79, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 37, 62, 76, 59, 67, 79, "Head", MAT_HAIR, bias=-0.06)
        if is_final:
            # 襟足の中央・両端の自然なシャギー段差 + 背面縦陰影溝
            b.carve_box(SPACE_BODY_WORLD, 37, 65, 76, 40, 67, 78)
            b.carve_box(SPACE_BODY_WORLD, 56, 65, 76, 59, 67, 78)
            for gx_groove in (42, 48, 54):
                b.adjust_bias_box(SPACE_BODY_WORLD, gx_groove, 64, 78, gx_groove + 1, 67, 102, -0.14)
            # 頭頂の流れ毛束アクセント
            b.set_box(SPACE_BODY_WORLD, 44, 38, 111, 52, 54, 113, "Head", MAT_HAIR, bias=0.20)

    elif variant == "hair_medium":
        # P2改善 ミディアムヘア: 流れる前髪＋頬沿いロングレイヤー＋背面立体毛束（back_packクリア z>=66）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=2, part_x=44)
        bangs = [
            (33, 37, 27, 87, 0.04),
            (37, 43, 27, 91, 0.10),
            (43, 45, 29, 93, -0.14),
            (45, 50, 26, 88, 0.14),
            (50, 54, 27, 90, 0.08),
            (54, 59, 27, 91, 0.06),
            (59, 63, 28, 87, 0.04),
        ]
        for x0, x1, y0, zb, bi in bangs:
            _add_strand_bundle(b, x0, x1, y0, 32, zb, 97, bias=bi)
        # 頬に沿うレイヤーサイド（顎下 z=70 まで段階的に細く）
        for side_sign, sx0, sx1 in ((-1, 29, 34), (1, 62, 67)):
            b.set_box(SPACE_BODY_WORLD, sx0, 34, 77, sx1, 49, 96, "Head", MAT_HAIR, bias=0.04)
            b.set_box(SPACE_BODY_WORLD, sx0 + (1 if side_sign < 0 else 0), 35, 71, sx1 - (0 if side_sign < 0 else 1), 46, 77, "Head", MAT_HAIR, bias=-0.04)
            b.set_box(SPACE_BODY_WORLD, sx0 + (2 if side_sign < 0 else 0), 37, 68, sx1 - (0 if side_sign < 0 else 2), 43, 71, "Head", MAT_HAIR, bias=-0.10)
        # 後ろ髪（3本の大きな毛束構成＋陰影溝、下端 z=66 厳守で back_pack z<=65 とクリアランス確保）
        b.set_box(SPACE_BODY_WORLD, 33, 60, 74, 63, 67, 96, "Head", MAT_HAIR, bias=0.04)
        for bx0, bx1, zb in ((35, 42, 68), (42, 54, 66), (54, 61, 68)):
            _add_strand_bundle(b, bx0, bx1, 61, 67, zb, 75, bias=0.02, taper_bottom=True)
        for gx_groove in (41, 47, 54):
            b.adjust_bias_box(SPACE_BODY_WORLD, gx_groove, 64, 68, gx_groove + 1, 67, 102, -0.16)

    elif variant == "hair_bob":
        # P2新規1: ボブヘア（丸みのある顎ライン内巻きシルエット＋ぱっつん寄り柔らか前髪）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=2, part_x=47)
        # 柔らかアーチ前髪（中央揃え＋両端頬包み）
        for x0, x1, y0, zb, bi in (
            (33, 37, 27, 88, 0.04),
            (37, 43, 27, 90, 0.08),
            (43, 47, 26, 90, 0.12),
            (47, 52, 26, 90, 0.12),
            (52, 58, 27, 90, 0.08),
            (58, 63, 27, 88, 0.04),
        ):
            b.set_box(SPACE_BODY_WORLD, x0, y0, zb, x1, 32, 97, "Head", MAT_HAIR, bias=bi)
        b.adjust_bias_box(SPACE_BODY_WORLD, 46, 26, 90, 48, 30, 97, -0.10)
        # 膨らみのある丸いサイドボブ（z=77..95 で外に膨らみ、z=74..77 で内巻き）
        for side_sign, sx0, sx1 in ((-1, 29, 34), (1, 62, 67)):
            b.set_box(SPACE_BODY_WORLD, sx0, 33, 77, sx1, 56, 96, "Head", MAT_HAIR, bias=0.06)
            # 顎ライン内巻きステップ
            in_x0 = sx0 + (2 if side_sign < 0 else 0)
            in_x1 = sx1 - (0 if side_sign < 0 else 2)
            b.set_box(SPACE_BODY_WORLD, in_x0, 35, 74, in_x1, 54, 77, "Head", MAT_HAIR, bias=-0.06)
        # 丸くまとまった背面ボブ（z=74..96、裾内巻き）
        b.set_box(SPACE_BODY_WORLD, 33, 60, 77, 63, 67, 96, "Head", MAT_HAIR, bias=0.04)
        b.set_box(SPACE_BODY_WORLD, 35, 59, 74, 61, 65, 77, "Head", MAT_HAIR, bias=-0.08)
        for gx_groove in (40, 48, 56):
            b.adjust_bias_box(SPACE_BODY_WORLD, gx_groove, 64, 76, gx_groove + 1, 67, 98, -0.12)

    elif variant == "hair_center_part":
        # P2新規2: センター分け（額中央が開き左右へ流れるカーテン前髪＋知的シルエット）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=2, part_x=47)
        # 額中央 (x=45..50) は z>=93 まで開け、左右に大きく弧を描くカーテン前髪
        curtain = [
            (32, 37, 27, 84, 0.06),  # 外側長く頬へ
            (37, 42, 26, 88, 0.12),  # 中間カーブ
            (42, 46, 27, 91, 0.08),  # 内側分け目寄り
            (50, 54, 27, 91, 0.08),
            (54, 59, 26, 88, 0.12),
            (59, 64, 27, 84, 0.06),
        ]
        for x0, x1, y0, zb, bi in curtain:
            _add_strand_bundle(b, x0, x1, y0, 33, zb, 98, bias=bi)
        # サイドレイヤー（耳を覆うすっきりシルエット）
        for side_sign, sx0, sx1 in ((-1, 30, 34), (1, 62, 66)):
            b.set_box(SPACE_BODY_WORLD, sx0, 34, 78, sx1, 52, 96, "Head", MAT_HAIR, bias=0.02)
            b.set_box(SPACE_BODY_WORLD, sx0 + (1 if side_sign < 0 else 0), 38, 74, sx1 - (0 if side_sign < 0 else 1), 50, 78, "Head", MAT_HAIR, bias=-0.06)
        # 後頭部（首筋に沿う整った襟足）
        b.set_box(SPACE_BODY_WORLD, 35, 60, 76, 61, 67, 96, "Head", MAT_HAIR, bias=0.02)
        b.set_box(SPACE_BODY_WORLD, 38, 61, 73, 58, 66, 76, "Head", MAT_HAIR, bias=-0.08)
        for gx_groove in (43, 47, 52):
            b.adjust_bias_box(SPACE_BODY_WORLD, gx_groove, 64, 75, gx_groove + 1, 67, 102, -0.14)

    elif variant == "hair_wavy_short":
        # P2新規3: 癖毛・ウェーブ系ショート（躍動感ある2-vox段差ウェーブ房＋ふわっとした頭頂）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=2, part_x=None)
        # 頭頂のふわっとしたウェーブ房（これにより布帽とは非互換とする物理的根拠）
        for cx, cy, cz, rx, ry, rz in (
            (42.0, 44.0, 111.5, 5.0, 5.5, 3.0),
            (53.0, 45.0, 111.5, 5.0, 5.5, 3.0),
            (47.5, 52.0, 112.0, 6.0, 5.5, 3.2),
            (37.0, 48.0, 107.0, 4.5, 6.0, 4.0),
            (58.0, 48.0, 107.0, 4.5, 6.0, 4.0),
        ):
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, cy, cz, rx, ry, rz, "Head", MAT_HAIR, bias=0.14)
        # 波打つ前髪房
        wave_bangs = [
            (32, 37, 26, 88, 0.10),
            (37, 42, 27, 90, 0.02),
            (42, 47, 25, 87, 0.16),
            (47, 52, 27, 89, 0.04),
            (52, 58, 26, 88, 0.14),
            (58, 64, 27, 89, 0.06),
        ]
        for x0, x1, y0, zb, bi in wave_bangs:
            _add_strand_bundle(b, x0, x1, y0, 32, zb, 98, bias=bi)
        # サイド＆後頭部のうねるカール塊
        for cx, cy, cz in (
            (31.5, 40.0, 88.0), (31.0, 48.0, 83.0),
            (63.5, 40.0, 88.0), (64.0, 48.0, 83.0),
            (39.0, 64.0, 83.0), (47.5, 65.0, 80.0), (56.0, 64.0, 83.0),
        ):
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, cy, cz, 4.0, 4.2, 4.8, "Head", MAT_HAIR, bias=0.04)
        # 溝でメリハリを付与
        for gx_groove in (39, 46, 54):
            b.adjust_bias_box(SPACE_BODY_WORLD, gx_groove, 62, 77, gx_groove + 1, 68, 100, -0.18)

    elif variant == "hair_low_tie":
        # P2新規4: 低い位置でまとめた髪型（すっきりまとめた頭部＋襟足の低め結び目＆アクセント紐）
        _sculpt_hair_base_dome(b, head_occ, body_shape, crown_boost=1, part_x=45)
        # すっきり斜め前髪＋こめかみ後れ毛
        for x0, x1, y0, zb, bi in (
            (33, 36, 28, 86, 0.04),  # 左後れ毛
            (36, 42, 27, 91, 0.10),
            (42, 45, 29, 93, -0.14),
            (45, 51, 26, 89, 0.12),
            (51, 59, 27, 91, 0.08),
            (59, 63, 28, 86, 0.04),  # 右後れ毛
        ):
            _add_strand_bundle(b, x0, x1, y0, 32, zb, 97, bias=bi)
        # 耳周りをタイトに後ろへ流すサイド
        for sx0, sx1 in ((31, 34), (62, 65)):
            b.set_box(SPACE_BODY_WORLD, sx0, 36, 82, sx1, 56, 95, "Head", MAT_HAIR, bias=0.02)
        # 後頭部のすっきりまとめ＋低め結び目（z=73..82, y=64..72: back_pack上端z=65より十分上で非干渉）
        b.set_box(SPACE_BODY_WORLD, 36, 60, 77, 60, 66, 96, "Head", MAT_HAIR, bias=0.02)
        # 結び目バンド（Accent色）
        b.set_box(SPACE_BODY_WORLD, 44, 65, 78, 52, 68, 81, "Head", MAT_ACCENT, bias=0.16)
        # 低い位置のまとめ束（お団子＋短めテール z=70..81）
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 69.5, 78.0, 4.8, 3.8, 4.2, "Head", MAT_HAIR, bias=0.06)
        _add_strand_bundle(b, 44, 52, 67, 72, 70, 76, bias=-0.02, taper_bottom=True)

    # 素体Head内部と重複するセルを除去してOverlay純度を保つ
    for k in list(b.voxels.keys()):
        sp, x, y, z = k
        if sp == SPACE_BODY_WORLD and head_occ[x, y, z]:
            del b.voxels[k]
    b.remove_isolated_voxels(SPACE_BODY_WORLD, min_size=4)

    vdata = b.to_part_voxel_data()
    names = {
        "hair_short": "ショートヘア / Short Hair (P2)",
        "hair_medium": "ミディアムヘア / Medium Hair (P2)",
        "hair_bob": "ボブヘア / Bob Hair",
        "hair_center_part": "センター分け / Center-Part Hair",
        "hair_wavy_short": "癖毛・ウェーブショート / Wavy Short Hair",
        "hair_low_tie": "低めまとめ髪 / Low-Tie Hair",
        "ab_hair_r1a": "A/B 1A Volume Sculpt Hair",
        "ab_hair_r1b": "A/B 1B Fine Serrated Hair",
        "ab_hair_r1c": "A/B 1C Layered Asymmetric Hair",
    }
    aid = asset_id_override or variant
    incompat = ["headwear_cloth_cap"] if variant == "hair_wavy_short" else []
    color_cats = ["Hair", "Accent"] if variant == "hair_low_tie" else ["Hair"]
    meta = {
        "asset_id": aid,
        "display_name": names.get(variant, aid),
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "hair",
        "compose_mode": "overlay",
        "bones": ["Head"],
        "socket": None,
        "coordinate_space": "body_world",
        "origin": [48.0, 48.0, 0.0],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{aid}.npz",
        "hide_mask_ref": None,
        "color_categories": color_cats,
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": incompat,
            "clipping_notes": (
                "頭頂ウェーブ房が高ボリュームのため、密着型の布帽 (headwear_cloth_cap) とは非互換。"
                if incompat
                else "全頭装備・背中装備とクリアランス確保済み。"
            ),
        },
        "priority": 50,
        "tags": ["hair", variant, "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata


# ============================================================================
# 3. UPPER CLOTHING BUILDERS (P2 improved 2 + new 3 + A/B candidates)
# ============================================================================

def build_upper_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    arm_parts_l: Dict[str, np.ndarray],
    arm_parts_r: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
    asset_id_override: str | None = None,
) -> tuple[dict, PartVoxelData]:
    """上半身衣装（Overlay / Replace）。腕ローカル空間の袖・肩甲はA-pose 30.5°へ自動整合。"""
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    spine_occ = body_parts["Spine"] > 0
    pelvis_occ = body_parts["Pelvis"] > 0
    gx, gy, gz = np.indices(body_shape)
    aid = asset_id_override or variant

    if variant in ("upper_tunic", "ab_cloth_r1a", "ab_cloth_r1b", "ab_cloth_r1c"):
        # 長袖チュニック系（A/B 1A / 1B / 1C / P2最終採用）
        spine_zone = spine_occ & (gz <= 69)
        vneck = (gy <= 41) & (gz >= 64) & (gx >= 44) & (gx < 52)
        spine_shell = (_dilate_xy(spine_zone, radius=1) | spine_zone) & (gz >= 46) & (gz <= 69) & ~vneck
        b.set_mask(SPACE_BODY_WORLD, spine_shell, "Spine", MAT_PRIMARY_CLOTH, bias=0.04)

        # インナーシャツのチラ見せ（Vネック奥の重ね着感）
        if variant in ("upper_tunic", "ab_cloth_r1c"):
            inner_neck = (gy >= 39) & (gy <= 42) & (gz >= 64) & (gz <= 67) & (gx >= 45) & (gx < 51) & spine_occ
            b.set_mask(SPACE_BODY_WORLD, inner_neck, "Spine", MAT_SECONDARY_CLOTH, bias=-0.06)

        # 立体ラペル襟（折り返し感）
        collar = spine_shell & (
            ((gz >= 63) & (gz <= 69) & (gy <= 40) & ((gx == 42) | (gx == 43) | (gx == 52) | (gx == 53)))
            | ((gz == 62) & (gy <= 40) & (gx >= 44) & (gx < 52))
            | ((gz >= 68) & (gz <= 69) & (gy >= 40) & (gy <= 56) & (gx >= 39) & (gx < 57))
        )
        b.set_mask(SPACE_BODY_WORLD, collar, "Spine", MAT_ACCENT if variant != "ab_cloth_r1a" else MAT_SECONDARY_CLOTH, bias=0.14)

        # 胸合わせの縦ステッチ（1Bは過剰な格子模様でノイズ検証用）
        if variant == "ab_cloth_r1b":
            noise = spine_shell & (((gx + gz) % 3) == 0) & (gy <= 41)
            b.set_mask(SPACE_BODY_WORLD, noise, "Spine", MAT_ACCENT, bias=0.20)
            # 過剰な肩トゲ
            b.set_box(SPACE_BODY_WORLD, 35, 44, 67, 38, 52, 72, "Spine", MAT_METAL, bias=0.18)
            b.set_box(SPACE_BODY_WORLD, 58, 44, 67, 61, 52, 72, "Spine", MAT_METAL, bias=0.18)
        else:
            placket = spine_shell & (gy <= 40) & (gz >= 46) & (gz <= 62) & ((gx == 47) | (gx == 48))
            b.set_mask(SPACE_BODY_WORLD, placket, "Spine", MAT_PRIMARY_CLOTH, bias=-0.10)

        # Pelvis部 チュニック裾（P2ではフロントスリット＋立体ベルト＋腰ポーチで布の重なりを表現）
        pelvis_zone = pelvis_occ & (gz >= 35)
        pelvis_shell = (_dilate_xy(pelvis_zone, radius=1) | pelvis_zone) & (gz >= 35) & (gz <= 45)
        if variant in ("upper_tunic", "ab_cloth_r1c"):
            # フロントスリット (z=35..38, x=47..48, 前面) を切り欠いて躍動感＆布の重なり
            front_slit = (gy <= 41) & (gz >= 35) & (gz <= 38) & (gx >= 47) & (gx <= 48)
            pelvis_shell &= ~front_slit
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.02)

        # 立体革ベルト（前後のみ+1 vox段差、左右側面は前腕スイング干渉回避のためradius=1維持）+ 金属バックル + 背面寄り小ポーチ
        belt_side_keepout = (gx <= 38) | (gx >= 58)
        belt_outer = ((_dilate_xy(pelvis_zone & (gz >= 42) & (gz <= 44), radius=2) & ~belt_side_keepout) | (pelvis_shell & (gz >= 42) & (gz <= 44))) & (gz >= 42) & (gz <= 44)
        belt_mask = (pelvis_shell & (gz >= 42) & (gz <= 44)) if variant == "ab_cloth_r1b" else belt_outer
        b.set_mask(SPACE_BODY_WORLD, belt_mask, "Pelvis", MAT_LEATHER, bias=-0.04)
        b.set_box(SPACE_BODY_WORLD, 46, 35, 42, 50, 39, 45, "Pelvis", MAT_ACCENT, bias=0.20)
        if variant in ("upper_tunic", "ab_cloth_r1a"):
            # 腰後ろ右側の小型革ポーチ（前腕スイング帯を避けた背面寄り配置 y=53..59, x=52..57）
            b.set_box(SPACE_BODY_WORLD, 52, 55, 38, 57, 60, 43, "Pelvis", MAT_LEATHER, bias=0.06)
            b.set_box(SPACE_BODY_WORLD, 54, 59, 40, 56, 61, 42, "Pelvis", MAT_ACCENT, bias=0.18)

        # 裾のアクセントライン
        hem_mask = pelvis_shell & (gz == 35)
        b.set_mask(SPACE_BODY_WORLD, hem_mask, "Pelvis", MAT_ACCENT, bias=0.14)

        b.add_hide_mask(SPACE_BODY_WORLD, spine_zone & ~vneck, "Spine")
        b.add_hide_mask(SPACE_BODY_WORLD, pelvis_zone, "Pelvis")

        # 腕ローカル空間の長袖（ロールカフス付き）
        for side, sp_id, arm_parts in (("L", SPACE_ARM_LOCAL_L, arm_parts_l), ("R", SPACE_ARM_LOCAL_R, arm_parts_r)):
            up_name, fore_name = f"UpperArm_{side}", f"Forearm_{side}"
            up_occ, fore_occ = arm_parts[up_name] > 0, arm_parts[fore_name] > 0
            _, _, az = np.indices(arm_shape)
            up_sleeve = _dilate_xy(up_occ, radius=1) | up_occ
            b.set_mask(sp_id, up_sleeve, up_name, MAT_PRIMARY_CLOTH, bias=0.04)
            b.add_hide_mask(sp_id, up_occ, up_name)

            fore_zone = fore_occ & (az >= 15)
            fore_sleeve = (_dilate_xy(fore_zone, radius=1) | fore_zone) & (az >= 15) & (az <= 26)
            b.set_mask(sp_id, fore_sleeve, fore_name, MAT_PRIMARY_CLOTH, bias=0.02)
            # 折り返しカフス（Pelvis|Forearm自己干渉防止のためradius=1を維持し色段差で表現）
            cuff = fore_sleeve & (az >= 15) & (az <= 17)
            b.set_mask(sp_id, cuff, fore_name, MAT_SECONDARY_CLOTH if variant in ("upper_tunic", "ab_cloth_r1c") else MAT_ACCENT, bias=0.10)
            b.set_mask(sp_id, cuff & (az == 15), fore_name, MAT_ACCENT, bias=0.18)
            b.add_hide_mask(sp_id, fore_zone, fore_name)

        bones = ["Spine", "Pelvis", "UpperArm_L", "Forearm_L", "UpperArm_R", "Forearm_R"]
        mode, pri = "overlay", 40
        colors = ["PrimaryCloth", "SecondaryCloth", "Accent", "Leather"]
        dname = {
            "upper_tunic": "長袖チュニック / Long-Sleeve Tunic (P2)",
            "ab_cloth_r1a": "A/B 1A Layered Tabard Tunic",
            "ab_cloth_r1b": "A/B 1B Over-Ornamented Tunic",
            "ab_cloth_r1c": "A/B 1C Tapered Lapel Tunic",
        }[variant]

    elif variant == "upper_cuirass":
        # P2改善 軽装の胸甲（Replace方式）：立体胸板段差＋喉当てゴルジェット＋多層ポールトロン＋腰タセット
        replace_zone = spine_occ & (gz >= 48) & (gz <= 68)
        b.add_hide_mask(SPACE_BODY_WORLD, replace_zone, "Spine")
        cuirass_body = (_dilate_xy(replace_zone, radius=1) | replace_zone) & (gz >= 48) & (gz <= 68)
        neck_open = (gz >= 65) & (gy <= 40) & (gx >= 44) & (gx < 52)
        cuirass_body &= ~neck_open
        b.set_mask(SPACE_BODY_WORLD, cuirass_body, "Spine", MAT_METAL, bias=0.06)

        # 胸板の2段階面取りレリーフ＋中央稜線＋紋章
        b.set_box(SPACE_BODY_WORLD, 41, 35, 53, 55, 38, 64, "Spine", MAT_METAL, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 43, 34, 55, 53, 36, 62, "Spine", MAT_METAL, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 47, 34, 54, 49, 36, 63, "Spine", MAT_ACCENT, bias=0.22)
        b.set_box(SPACE_BODY_WORLD, 44, 34, 58, 52, 36, 60, "Spine", MAT_ACCENT, bias=0.22)
        # 背面プレート段差＋革留め具
        b.set_box(SPACE_BODY_WORLD, 42, 56, 52, 54, 59, 64, "Spine", MAT_METAL, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 43, 58, 50, 53, 59, 52, "Spine", MAT_LEATHER, bias=-0.08)

        # 腹部革インナー＆ベルト
        waist_zone = spine_occ & (gz >= 46) & (gz <= 50)
        waist_shell = (_dilate_xy(waist_zone, radius=1) | waist_zone) & (gz >= 46) & (gz <= 50)
        b.set_mask(SPACE_BODY_WORLD, waist_shell, "Spine", MAT_LEATHER, bias=-0.04)
        b.add_hide_mask(SPACE_BODY_WORLD, waist_zone, "Spine")

        # 胸甲の金縁取り
        trim = cuirass_body & ((gz == 51) | (gz == 68))
        b.set_mask(SPACE_BODY_WORLD, trim, "Spine", MAT_ACCENT, bias=0.18)

        # 腕ローカル空間：二段ポールトロン＋革袖アンダー
        for side, sp_id, arm_parts in (("L", SPACE_ARM_LOCAL_L, arm_parts_l), ("R", SPACE_ARM_LOCAL_R, arm_parts_r)):
            up_name = f"UpperArm_{side}"
            up_occ = arm_parts[up_name] > 0
            _, _, az = np.indices(arm_shape)
            pauldron_zone = up_occ & (az >= 33)
            pauldron = (_dilate_xy(pauldron_zone, radius=1) | pauldron_zone) & (az >= 33) & (az <= 43)
            b.set_mask(sp_id, pauldron, up_name, MAT_METAL, bias=0.08)
            # 外層肩甲段差 (az=37..43)
            upper_cap = (_dilate_xy(up_occ & (az >= 37), radius=2) & (az >= 37) & (az <= 43))
            b.set_mask(sp_id, upper_cap, up_name, MAT_METAL, bias=0.14)
            p_trim = (pauldron & (az == 33)) | (upper_cap & (az == 37))
            b.set_mask(sp_id, p_trim, up_name, MAT_ACCENT, bias=0.20)
            b.add_hide_mask(sp_id, pauldron_zone, up_name)

        bones = ["Spine", "UpperArm_L", "UpperArm_R"]
        mode, pri = "replace", 42
        colors = ["Metal", "Accent", "Leather"]
        dname = "軽装の胸甲 / Light Cuirass (P2)"

    elif variant == "upper_villager_shirt":
        # P2新規1: 一般的な村人のシャツ（素朴な開き襟＋七分袖ロールアップ＋シンプルな革紐）
        spine_zone = spine_occ & (gz <= 69)
        vneck = (gy <= 41) & (gz >= 63) & (gx >= 45) & (gx < 51)
        spine_shell = (_dilate_xy(spine_zone, radius=1) | spine_zone) & (gz >= 46) & (gz <= 69) & ~vneck
        b.set_mask(SPACE_BODY_WORLD, spine_shell, "Spine", MAT_PRIMARY_CLOTH, bias=0.04)
        # 素朴な開き襟（布折り返し）
        collar = spine_shell & (((gz >= 63) & (gz <= 68) & (gy <= 40) & ((gx == 44) | (gx == 51))) | ((gz == 69) & (gy >= 40) & (gy <= 56)))
        b.set_mask(SPACE_BODY_WORLD, collar, "Spine", MAT_PRIMARY_CLOTH, bias=0.14)
        # 胸元の革ひも結び
        b.set_box(SPACE_BODY_WORLD, 46, 37, 61, 50, 39, 63, "Spine", MAT_LEATHER, bias=-0.04)

        # 腰まで短め裾 (z=38..45) + 細い革ベルト
        pelvis_zone = pelvis_occ & (gz >= 38)
        pelvis_shell = (_dilate_xy(pelvis_zone, radius=1) | pelvis_zone) & (gz >= 38) & (gz <= 45)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.02)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz >= 43) & (gz <= 44), "Pelvis", MAT_LEATHER, bias=-0.06)
        b.add_hide_mask(SPACE_BODY_WORLD, spine_zone & ~vneck, "Spine")
        b.add_hide_mask(SPACE_BODY_WORLD, pelvis_zone, "Pelvis")

        # 腕ローカル：半袖〜七分袖（肘上ロールアップで活動的な村人シルエット）
        for side, sp_id, arm_parts in (("L", SPACE_ARM_LOCAL_L, arm_parts_l), ("R", SPACE_ARM_LOCAL_R, arm_parts_r)):
            up_name = f"UpperArm_{side}"
            up_occ = arm_parts[up_name] > 0
            _, _, az = np.indices(arm_shape)
            up_zone = up_occ & (az >= 28)
            up_sleeve = (_dilate_xy(up_zone, radius=1) | up_zone) & (az >= 28)
            b.set_mask(sp_id, up_sleeve, up_name, MAT_PRIMARY_CLOTH, bias=0.04)
            # 袖口ロール
            roll = (_dilate_xy(up_occ & (az >= 28) & (az <= 30), radius=2) | up_sleeve) & (az >= 28) & (az <= 30)
            b.set_mask(sp_id, roll, up_name, MAT_SECONDARY_CLOTH, bias=0.10)
            b.add_hide_mask(sp_id, up_zone, up_name)

        bones = ["Spine", "Pelvis", "UpperArm_L", "UpperArm_R"]
        mode, pri = "overlay", 40
        colors = ["PrimaryCloth", "SecondaryCloth", "Leather"]
        dname = "村人のシャツ / Villager Shirt"

    elif variant == "upper_merchant_vest":
        # P2新規2: 商人のベスト（SecondaryCloth白系シャツの上にPrimaryCloth仕立てベスト＋金ボタン＋襟スカーフ）
        spine_zone = spine_occ & (gz <= 69)
        spine_shell = (_dilate_xy(spine_zone, radius=1) | spine_zone) & (gz >= 46) & (gz <= 69)
        # ベース：長袖シャツ (SecondaryCloth)
        b.set_mask(SPACE_BODY_WORLD, spine_shell, "Spine", MAT_SECONDARY_CLOTH, bias=0.08)

        # 重ね着ベスト本体（+1 vox段差、胸元V開きでシャツとネクタイ/スカーフが見える）
        vest_vopen = (gy <= 41) & (gz >= 59) & (gx >= 44) & (gx < 52)
        vest_shell = (_dilate_xy(spine_zone & (gz <= 67), radius=2) & ~(_dilate_xy(spine_zone, radius=1)) | spine_shell) & (gz >= 46) & (gz <= 67) & ~vest_vopen
        # 側面過膨張を避け前後中心に立体感を出す
        vest_clean = spine_shell & (gz >= 46) & (gz <= 67) & ~vest_vopen
        b.set_mask(SPACE_BODY_WORLD, vest_clean, "Spine", MAT_PRIMARY_CLOTH, bias=0.02)
        # ベストの折り返しラペル＆前面段差
        b.set_box(SPACE_BODY_WORLD, 41, 36, 46, 46, 39, 64, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        b.set_box(SPACE_BODY_WORLD, 50, 36, 46, 55, 39, 64, "Spine", MAT_PRIMARY_CLOTH, bias=0.08)
        # 襟元のネッカチーフ (Accent)
        b.set_box(SPACE_BODY_WORLD, 46, 37, 61, 50, 40, 67, "Spine", MAT_ACCENT, bias=0.14)
        # 金ボタン縦列 (Accent 1-vox)
        for bz in (49, 53, 57):
            b.set_box(SPACE_BODY_WORLD, 47, 36, bz, 49, 38, bz + 1, "Spine", MAT_ACCENT, bias=0.22)
        # ベスト縁の金トリム
        b.set_mask(SPACE_BODY_WORLD, vest_clean & (gz == 46), "Spine", MAT_ACCENT, bias=0.14)

        # 腰部ベスト裾（燕尾風に後ろが少し長いシルエット）
        pelvis_zone = pelvis_occ & (gz >= 37)
        pelvis_shell = (_dilate_xy(pelvis_zone, radius=1) | pelvis_zone) & (gz >= 37) & (gz <= 45)
        front_cut = (gy <= 42) & (gz <= 39) & (gx >= 45) & (gx < 51)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & ~front_cut, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.02)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz >= 43) & (gz <= 44), "Pelvis", MAT_LEATHER, bias=-0.04)
        b.set_box(SPACE_BODY_WORLD, 46, 36, 43, 50, 39, 45, "Pelvis", MAT_ACCENT, bias=0.20)

        b.add_hide_mask(SPACE_BODY_WORLD, spine_zone, "Spine")
        b.add_hide_mask(SPACE_BODY_WORLD, pelvis_zone, "Pelvis")

        # 腕ローカル：仕立ての良い長袖シャツ（SecondaryCloth + カフスボタン）
        for side, sp_id, arm_parts in (("L", SPACE_ARM_LOCAL_L, arm_parts_l), ("R", SPACE_ARM_LOCAL_R, arm_parts_r)):
            up_name, fore_name = f"UpperArm_{side}", f"Forearm_{side}"
            up_occ, fore_occ = arm_parts[up_name] > 0, arm_parts[fore_name] > 0
            _, _, az = np.indices(arm_shape)
            b.set_mask(sp_id, _dilate_xy(up_occ, radius=1) | up_occ, up_name, MAT_SECONDARY_CLOTH, bias=0.08)
            b.add_hide_mask(sp_id, up_occ, up_name)
            fore_zone = fore_occ & (az >= 15)
            fore_sleeve = (_dilate_xy(fore_zone, radius=1) | fore_zone) & (az >= 15) & (az <= 26)
            b.set_mask(sp_id, fore_sleeve, fore_name, MAT_SECONDARY_CLOTH, bias=0.06)
            b.set_mask(sp_id, fore_sleeve & (az <= 16), fore_name, MAT_ACCENT, bias=0.18)
            b.add_hide_mask(sp_id, fore_zone, fore_name)

        bones = ["Spine", "Pelvis", "UpperArm_L", "Forearm_L", "UpperArm_R", "Forearm_R"]
        mode, pri = "overlay", 40
        colors = ["PrimaryCloth", "SecondaryCloth", "Accent", "Leather"]
        dname = "商人のベスト / Merchant Vest"

    elif variant == "upper_artisan_apron":
        # P2新規3: 職人のエプロン付き衣装（ワークシャツ＋厚手革エプロン＋工具ポケット＋金具）
        spine_zone = spine_occ & (gz <= 69)
        vneck = (gy <= 41) & (gz >= 65) & (gx >= 45) & (gx < 51)
        spine_shell = (_dilate_xy(spine_zone, radius=1) | spine_zone) & (gz >= 46) & (gz <= 69) & ~vneck
        b.set_mask(SPACE_BODY_WORLD, spine_shell, "Spine", MAT_PRIMARY_CLOTH, bias=0.04)

        # 厚手革エプロンの胸当て（前面 +1 vox 立体段差）＋肩掛けストラップ
        b.set_box(SPACE_BODY_WORLD, 41, 35, 46, 55, 39, 62, "Spine", MAT_LEATHER, bias=0.04)
        # 肩掛け革ストラップ（前後つなぎ）
        for sx0 in (41, 53):
            b.set_box(SPACE_BODY_WORLD, sx0, 36, 62, sx0 + 2, 41, 69, "Spine", MAT_LEATHER, bias=-0.04)
            b.set_box(SPACE_BODY_WORLD, sx0, 54, 48, sx0 + 2, 58, 69, "Spine", MAT_LEATHER, bias=-0.06)
        # 胸ポケット＆金具リベット
        b.set_box(SPACE_BODY_WORLD, 43, 34, 54, 53, 36, 59, "Spine", MAT_LEATHER, bias=0.12)
        b.set_box(SPACE_BODY_WORLD, 43, 34, 58, 45, 35, 59, "Spine", MAT_METAL, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 51, 34, 58, 53, 35, 59, "Spine", MAT_METAL, bias=0.20)

        # 腰部エプロン前垂れ（Pelvis前面を革エプロンで覆い、背面はワークシャツ）
        pelvis_zone = pelvis_occ & (gz >= 35)
        pelvis_shell = (_dilate_xy(pelvis_zone, radius=1) | pelvis_zone) & (gz >= 35) & (gz <= 45)
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", MAT_PRIMARY_CLOTH, bias=0.02)
        # 前垂れエプロン（y<=44, x=39..57, z=34..45）
        b.set_box(SPACE_BODY_WORLD, 39, 35, 34, 57, 41, 45, "Pelvis", MAT_LEATHER, bias=0.02)
        # 腰紐（背面一周）＋工具ホルダー金属リング
        b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz >= 43) & (gz <= 44), "Pelvis", MAT_LEATHER, bias=-0.08)
        b.set_box(SPACE_BODY_WORLD, 42, 34, 38, 54, 36, 42, "Pelvis", MAT_LEATHER, bias=0.10)
        b.set_box(SPACE_BODY_WORLD, 52, 34, 41, 54, 35, 43, "Pelvis", MAT_METAL, bias=0.22)

        b.add_hide_mask(SPACE_BODY_WORLD, spine_zone & ~vneck, "Spine")
        b.add_hide_mask(SPACE_BODY_WORLD, pelvis_zone, "Pelvis")

        # 腕ローカル：腕まくり作業シャツ（前腕は肌露出で職人らしさを強調）
        for side, sp_id, arm_parts in (("L", SPACE_ARM_LOCAL_L, arm_parts_l), ("R", SPACE_ARM_LOCAL_R, arm_parts_r)):
            up_name = f"UpperArm_{side}"
            up_occ = arm_parts[up_name] > 0
            _, _, az = np.indices(arm_shape)
            up_zone = up_occ & (az >= 27)
            up_sleeve = (_dilate_xy(up_zone, radius=1) | up_zone) & (az >= 27)
            b.set_mask(sp_id, up_sleeve, up_name, MAT_PRIMARY_CLOTH, bias=0.04)
            cuff = (_dilate_xy(up_occ & (az >= 27) & (az <= 29), radius=2) | up_sleeve) & (az >= 27) & (az <= 29)
            b.set_mask(sp_id, cuff, up_name, MAT_SECONDARY_CLOTH, bias=0.10)
            b.add_hide_mask(sp_id, up_zone, up_name)

        bones = ["Spine", "Pelvis", "UpperArm_L", "UpperArm_R"]
        mode, pri = "overlay", 41
        colors = ["PrimaryCloth", "SecondaryCloth", "Leather", "Metal"]
        dname = "職人のエプロン衣装 / Artisan Apron"
    else:
        raise ValueError(f"Unknown upper variant: {variant}")

    vdata = b.to_part_voxel_data()
    meta = {
        "asset_id": aid,
        "display_name": dname,
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "upper",
        "compose_mode": mode,
        "bones": bones,
        "socket": None,
        "coordinate_space": "hybrid_body_arm",
        "origin": [48.0, 48.0, 0.0],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{aid}.npz",
        "hide_mask_ref": f"{aid}.npz#hide_mask",
        "color_categories": colors,
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": [],
            "clipping_notes": "腕ローカル空間で袖・肩甲を造形しているため A-pose 30.5° 変換後も胴体と干渉なし。",
        },
        "priority": pri,
        "tags": ["upper", variant, "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata


# ============================================================================
# 4. LOWER / FEET / HEADWEAR / BACK BUILDERS
# ============================================================================

def build_lower_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> tuple[dict, PartVoxelData]:
    """Overlay方式 + hide_mask: lower_trousers / lower_shorts / lower_work_pants。"""
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    gx, gy, gz = np.indices(body_shape)
    inner_keepout = (gx >= 46) & (gx <= 49)

    pelvis_occ = body_parts["Pelvis"] > 0
    pelvis_shell = (_dilate_xy(pelvis_occ, radius=1) | pelvis_occ) & (gz >= 34) & (gz <= 45)
    b.set_mask(SPACE_BODY_WORLD, pelvis_shell, "Pelvis", MAT_SECONDARY_CLOTH, bias=0.02)
    b.set_mask(SPACE_BODY_WORLD, pelvis_shell & (gz >= 44), "Pelvis", MAT_LEATHER, bias=-0.04)
    b.add_hide_mask(SPACE_BODY_WORLD, pelvis_occ, "Pelvis")

    bones = ["Pelvis", "Thigh_L", "Thigh_R"]
    if variant == "lower_trousers":
        for side in ("L", "R"):
            t_name, s_name = f"Thigh_{side}", f"Shin_{side}"
            t_occ, s_occ = body_parts[t_name] > 0, body_parts[s_name] > 0
            t_shell = (_dilate_xy(t_occ, radius=1) | t_occ) & (gz >= 24) & (gz <= 33)
            b.set_mask(SPACE_BODY_WORLD, t_shell, t_name, MAT_SECONDARY_CLOTH, bias=0.02)
            # 側面ステッチライン
            b.add_hide_mask(SPACE_BODY_WORLD, t_occ, t_name)

            s_shell = (_dilate_xy(s_occ, radius=1) | s_occ) & (gz >= 8) & (gz <= 23)
            b.set_mask(SPACE_BODY_WORLD, s_shell, s_name, MAT_SECONDARY_CLOTH, bias=0.00)
            b.set_mask(SPACE_BODY_WORLD, s_shell & (gz >= 19) & (gz <= 22), s_name, MAT_SECONDARY_CLOTH, bias=0.08)
            # 足首カフス
            b.set_mask(SPACE_BODY_WORLD, s_shell & (gz >= 8) & (gz <= 9), s_name, MAT_SECONDARY_CLOTH, bias=-0.08)
            b.add_hide_mask(SPACE_BODY_WORLD, s_occ, s_name)
        bones.extend(["Shin_L", "Shin_R"])
        dname = "長ズボン / Long Trousers (P2)"
        colors = ["SecondaryCloth", "Leather"]

    elif variant == "lower_shorts":
        for side in ("L", "R"):
            t_name = f"Thigh_{side}"
            t_occ = body_parts[t_name] > 0
            t_zone = t_occ & (gz >= 26)
            t_shell = (_dilate_xy(t_zone, radius=1) | t_zone) & (gz >= 26) & (gz <= 33)
            b.set_mask(SPACE_BODY_WORLD, t_shell, t_name, MAT_SECONDARY_CLOTH, bias=0.02)
            # 折り返し裾カフス（内側キープアウト遵守）
            hem_zone = t_occ & (gz >= 26) & (gz <= 27)
            hem = ((_dilate_xy(hem_zone, radius=2) & ~inner_keepout) | t_shell) & (gz >= 26) & (gz <= 27)
            b.set_mask(SPACE_BODY_WORLD, hem, t_name, MAT_ACCENT, bias=0.10)
            b.add_hide_mask(SPACE_BODY_WORLD, t_zone, t_name)
        dname = "ショートパンツ / Shorts (P2)"
        colors = ["SecondaryCloth", "Leather", "Accent"]

    elif variant == "lower_work_pants":
        # P2新規: ゆったり作業用ズボン（外・前後方向へ+2 voxゆったり膨張、内股 x=46..49 は+1 vox制限で干渉ゼロ＋革膝当て＋ロール裾）
        for side in ("L", "R"):
            t_name, s_name = f"Thigh_{side}", f"Shin_{side}"
            t_occ, s_occ = body_parts[t_name] > 0, body_parts[s_name] > 0
            t_shell = ((_dilate_xy(t_occ, radius=2) & ~inner_keepout) | _dilate_xy(t_occ, radius=1) | t_occ) & (gz >= 24) & (gz <= 33)
            b.set_mask(SPACE_BODY_WORLD, t_shell, t_name, MAT_SECONDARY_CLOTH, bias=0.04)
            b.add_hide_mask(SPACE_BODY_WORLD, t_occ, t_name)

            s_shell = ((_dilate_xy(s_occ, radius=2) & ~inner_keepout) | _dilate_xy(s_occ, radius=1) | s_occ) & (gz >= 8) & (gz <= 23)
            b.set_mask(SPACE_BODY_WORLD, s_shell, s_name, MAT_SECONDARY_CLOTH, bias=0.02)
            # 革の補強膝当て（前面 y<=44, z=18..22）
            knee_patch = s_shell & (gy <= 44) & (gz >= 18) & (gz <= 22)
            b.set_mask(SPACE_BODY_WORLD, knee_patch, s_name, MAT_LEATHER, bias=0.08)
            # 裾ロールアップ（z=8..10）
            cuff = s_shell & (gz >= 8) & (gz <= 10)
            b.set_mask(SPACE_BODY_WORLD, cuff, s_name, MAT_ACCENT, bias=-0.04)
            b.add_hide_mask(SPACE_BODY_WORLD, s_occ, s_name)
        bones.extend(["Shin_L", "Shin_R"])
        dname = "ゆったり作業用ズボン / Baggy Work Pants"
        colors = ["SecondaryCloth", "Leather", "Accent"]
    else:
        raise ValueError(f"Unknown lower variant: {variant}")

    vdata = b.to_part_voxel_data()
    meta = {
        "asset_id": variant,
        "display_name": dname,
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "lower",
        "compose_mode": "overlay",
        "bones": bones,
        "socket": None,
        "coordinate_space": "body_world",
        "origin": [48.0, 48.0, 0.0],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{variant}.npz",
        "hide_mask_ref": f"{variant}.npz#hide_mask",
        "color_categories": colors,
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": [],
            "clipping_notes": "内股キープアウト(x=46..49)を適用済み。上位優先度のUpper/Bootsと自動整合。",
        },
        "priority": 20,
        "tags": ["lower", variant, "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata


def build_feet_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> tuple[dict, PartVoxelData]:
    """Replace方式: feet_shoes / feet_boots / feet_villager_shoes。靴底 z=0 厳守。"""
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    gx, gy, gz = np.indices(body_shape)
    inner_keepout = (gx >= 46) & (gx <= 49)
    is_boots = variant == "feet_boots"
    bones = ["Foot_L", "Foot_R"]

    for side in ("L", "R"):
        foot_name = f"Foot_{side}"
        foot_occ = body_parts[foot_name] > 0
        b.add_hide_mask(SPACE_BODY_WORLD, foot_occ, foot_name)

        # 靴底 z=0..1 は素体フットプリント厳守（接地精度 0.0 維持）
        sole = foot_occ & (gz <= 1)
        b.set_mask(SPACE_BODY_WORLD, sole, foot_name, MAT_LEATHER, bias=-0.24)

        upper_foot = foot_occ & (gz >= 2)
        shoe_upper = (_dilate_xy(upper_foot, radius=1) | upper_foot) & (gz >= 2) & (gz <= 7)

        if variant == "feet_villager_shoes":
            # P2新規: 一般住民向けの簡素な革靴（装飾控えめ・丸みのあるつま先＋足首布縁）
            b.set_mask(SPACE_BODY_WORLD, shoe_upper, foot_name, MAT_LEATHER, bias=0.02)
            # 足首縁の素朴な布巻き (z=7)
            b.set_mask(SPACE_BODY_WORLD, shoe_upper & (gz == 7), foot_name, MAT_SECONDARY_CLOTH, bias=0.06)
            # つま先のさりげない段差陰影
            b.set_mask(SPACE_BODY_WORLD, shoe_upper & (gy <= 37) & (gz <= 4), foot_name, MAT_LEATHER, bias=-0.08)
        elif variant == "feet_shoes":
            # P2改善 短靴（つま先キャップ＋踵補強＋甲バックル）
            b.set_mask(SPACE_BODY_WORLD, shoe_upper, foot_name, MAT_LEATHER, bias=0.04)
            b.set_mask(SPACE_BODY_WORLD, shoe_upper & (gy <= 38) & (gz <= 4), foot_name, MAT_LEATHER, bias=0.12)
            buckle = shoe_upper & (gz >= 5) & (gz <= 6) & (gy <= 40)
            b.set_mask(SPACE_BODY_WORLD, buckle, foot_name, MAT_ACCENT, bias=0.20)
        elif variant == "feet_boots":
            # P2改善 ブーツ（つま先キャップ＋足首ストラップ＋内側キープアウト厳守の折り返しカフス）
            b.set_mask(SPACE_BODY_WORLD, shoe_upper, foot_name, MAT_LEATHER, bias=0.04)
            b.set_mask(SPACE_BODY_WORLD, shoe_upper & (gy <= 38) & (gz <= 4), foot_name, MAT_LEATHER, bias=0.12)
            buckle = shoe_upper & (gz >= 5) & (gz <= 6) & (gy <= 40)
            b.set_mask(SPACE_BODY_WORLD, buckle, foot_name, MAT_METAL, bias=0.20)

            shin_name = f"Shin_{side}"
            shin_occ = body_parts[shin_name] > 0
            shin_zone = shin_occ & (gz >= 8) & (gz <= 17)
            b.add_hide_mask(SPACE_BODY_WORLD, shin_zone, shin_name)
            b.add_hide_mask(SPACE_BODY_WORLD, _dilate_xy(shin_zone, radius=2) & ~inner_keepout & (gz >= 8) & (gz <= 17), shin_name)
            b.add_hide_mask(SPACE_BODY_WORLD, _dilate_xy(shin_zone, radius=1) & (gz >= 8) & (gz <= 17), shin_name)

            shaft = (_dilate_xy(shin_zone, radius=1) | shin_zone) & (gz >= 8) & (gz <= 17)
            b.set_mask(SPACE_BODY_WORLD, shaft, shin_name, MAT_LEATHER, bias=0.02)
            # 足首革ベルト (z=10..11)
            b.set_mask(SPACE_BODY_WORLD, shaft & (gz >= 10) & (gz <= 11), shin_name, MAT_LEATHER, bias=-0.10)
            # 折り返しカフス (z=15..17)：P1で実証した内側キープアウト x=46..49 を厳守
            cuff_zone = shin_occ & (gz >= 15) & (gz <= 17)
            cuff = ((_dilate_xy(cuff_zone, radius=2) & ~inner_keepout) | _dilate_xy(cuff_zone, radius=1) | cuff_zone) & (gz >= 15) & (gz <= 17)
            b.set_mask(SPACE_BODY_WORLD, cuff, shin_name, MAT_LEATHER, bias=0.10)
            b.set_mask(SPACE_BODY_WORLD, cuff & (gz == 15), shin_name, MAT_ACCENT, bias=0.18)
        else:
            raise ValueError(f"Unknown feet variant: {variant}")

    if is_boots:
        bones.extend(["Shin_L", "Shin_R"])

    dnames = {
        "feet_shoes": "短靴 / Leather Shoes (P2)",
        "feet_boots": "ブーツ / Leather Boots (P2)",
        "feet_villager_shoes": "村人の簡素な革靴 / Villager Leather Shoes",
    }
    colors = {
        "feet_shoes": ["Leather", "Accent"],
        "feet_boots": ["Leather", "Accent", "Metal"],
        "feet_villager_shoes": ["Leather", "SecondaryCloth"],
    }[variant]

    vdata = b.to_part_voxel_data()
    meta = {
        "asset_id": variant,
        "display_name": dnames[variant],
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "feet",
        "compose_mode": "replace",
        "bones": bones,
        "socket": None,
        "coordinate_space": "body_world",
        "origin": [48.0, 48.0, 0.0],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{variant}.npz",
        "hide_mask_ref": f"{variant}.npz#hide_mask",
        "color_categories": colors,
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": [],
            "clipping_notes": "靴底 z=0 厳守。ブーツは内側キープアウト (x=46..49) で Shin_L|Shin_R 自己干渉を防止。",
        },
        "priority": 32 if is_boots else 30,
        "tags": ["feet", variant, "replace", "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata


def build_headwear_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> tuple[dict, PartVoxelData]:
    """Attachment方式: headwear_circlet / headwear_cloth_cap。"""
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    head_occ = body_parts["Head"] > 0
    gx, gy, gz = np.indices(body_shape)

    if variant == "headwear_circlet":
        dil2 = _dilate_xy(head_occ, radius=2)
        dil3 = _dilate_xy(head_occ, radius=3)
        ring = (dil3 & ~dil2) & (gz >= 95) & (gz <= 97) & (gy <= 56)
        b.set_mask(SPACE_BODY_WORLD, ring, "Head", MAT_METAL, bias=0.14)
        # 額中央の立体ティアラ紋章＋左右小突起
        b.set_box(SPACE_BODY_WORLD, 43, 26, 95, 53, 28, 99, "Head", MAT_ACCENT, bias=0.20)
        b.set_box(SPACE_BODY_WORLD, 46, 26, 99, 50, 28, 102, "Head", MAT_ACCENT, bias=0.24)
        b.set_box(SPACE_BODY_WORLD, 47, 25, 96, 49, 27, 99, "Head", MAT_FIXED, bias=0.0, fixed_pal=PAL_GEM_CYAN)
        b.set_box(SPACE_BODY_WORLD, 43, 26, 98, 45, 28, 100, "Head", MAT_METAL, bias=0.18)
        b.set_box(SPACE_BODY_WORLD, 51, 26, 98, 53, 28, 100, "Head", MAT_METAL, bias=0.18)
        dname = "サークレット / Royal Circlet (P2)"
        colors = ["Metal", "Accent", "FixedColor"]
        incompat: List[str] = []
        note = "頭部外周+3 voxリング配置のため全髪型と干渉なし。"

    elif variant == "headwear_cloth_cap":
        # P2新規: 布製の作業帽 / ハンチング・ベレー風キャップ（頭頂を覆う外殻＋前面つば＋アクセント帯）
        # 髪型ドーム(z<=113)の外周を包み込む柔らかキャップ（z=101..113）
        dil3 = _dilate_xy(head_occ, radius=3)
        dil2 = _dilate_xy(head_occ, radius=2)
        # 帯リング (z=100..103)
        band = (dil3 & ~dil2) & (gz >= 100) & (gz <= 103)
        b.set_mask(SPACE_BODY_WORLD, band, "Head", MAT_SECONDARY_CLOTH, bias=-0.04)
        # クラウン（頭頂上を丸く覆う布ドーム z=103..113）
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 48.5, 107.0, 17.0, 18.0, 6.2, "Head", MAT_PRIMARY_CLOTH, bias=0.06)
        b.set_ellipsoid(SPACE_BODY_WORLD, 47.5, 49.0, 111.5, 12.5, 13.5, 2.5, "Head", MAT_PRIMARY_CLOTH, bias=0.14)
        # 頭頂の小さなボタンつまみ
        b.set_box(SPACE_BODY_WORLD, 46, 47, 112, 50, 51, 114, "Head", MAT_ACCENT, bias=0.20)
        # 前面のつば（バイザー y=22..29, z=99..101）
        b.set_box(SPACE_BODY_WORLD, 36, 23, 99, 60, 29, 101, "Head", MAT_SECONDARY_CLOTH, bias=-0.06)
        b.carve_box(SPACE_BODY_WORLD, 36, 23, 99, 39, 25, 101)
        b.carve_box(SPACE_BODY_WORLD, 57, 23, 99, 60, 25, 101)
        # 帯のアクセントステッチ
        b.set_mask(SPACE_BODY_WORLD, band & (gz == 102), "Head", MAT_ACCENT, bias=0.14)
        # 素体Head内部および下部(z<99)をくり抜いてキャップ形状をクリーンに保つ
        for k in list(b.voxels.keys()):
            sp, x, y, z = k
            if sp == SPACE_BODY_WORLD and (head_occ[x, y, z] or z < 99):
                del b.voxels[k]
        b.remove_isolated_voxels(SPACE_BODY_WORLD, min_size=4)
        dname = "布製の作業帽 / Cloth Work Cap"
        colors = ["PrimaryCloth", "SecondaryCloth", "Accent"]
        incompat = ["hair_wavy_short"]
        note = "頭頂を覆う密着布帽のため、高ボリュームの癖毛 (hair_wavy_short) とは非互換。"
    else:
        raise ValueError(f"Unknown headwear variant: {variant}")

    vdata = b.to_part_voxel_data()
    meta = {
        "asset_id": variant,
        "display_name": dname,
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "headwear",
        "compose_mode": "attachment",
        "bones": ["Head"],
        "socket": None,
        "coordinate_space": "body_world",
        "origin": [48.0, 48.0, 74.0],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{variant}.npz",
        "hide_mask_ref": None,
        "color_categories": colors,
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": incompat,
            "clipping_notes": note,
        },
        "priority": 60,
        "tags": ["headwear", "attachment", variant, "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata


def build_back_part(
    variant: str,
    body_parts: Dict[str, np.ndarray],
    bone_id_map: Dict[str, int],
    socket_map: Dict[str, dict],
    body_shape: Tuple[int, int, int],
    arm_shape: Tuple[int, int, int],
) -> tuple[dict, PartVoxelData]:
    """Attachment方式: Capeソケット基準の小型背負い鞄（P2改善版）。"""
    b = SparsePartBuilder(body_shape, arm_shape, bone_id_map)
    cape_piv = socket_map["Cape"]["pivot"]

    # 面取り本体
    b.set_box(SPACE_BODY_WORLD, 40, 58, 48, 56, 66, 62, "Spine", MAT_LEATHER, bias=0.02)
    for x0, x1 in ((40, 41), (55, 56)):
        b.carve_box(SPACE_BODY_WORLD, x0, 65, 48, x1, 66, 62)
        b.carve_box(SPACE_BODY_WORLD, x0, 58, 48, x1, 66, 50)
    # 立体フラップ蓋 + 下端ステッチ
    b.set_box(SPACE_BODY_WORLD, 40, 58, 59, 56, 67, 63, "Spine", MAT_LEATHER, bias=0.10)
    b.set_box(SPACE_BODY_WORLD, 41, 66, 58, 55, 67, 59, "Spine", MAT_ACCENT, bias=0.14)
    # 縦ストラップ＋金属バックル
    for sx0 in (43, 51):
        b.set_box(SPACE_BODY_WORLD, sx0, 66, 51, sx0 + 2, 68, 62, "Spine", MAT_LEATHER, bias=-0.10)
        b.set_box(SPACE_BODY_WORLD, sx0, 66, 55, sx0 + 2, 68, 57, "Spine", MAT_METAL, bias=0.20)
    # 上部ロールマット (z=63..65 厳守で hair_medium z>=66 と非干渉)
    b.set_box(SPACE_BODY_WORLD, 41, 59, 63, 55, 65, 66, "Spine", MAT_PRIMARY_CLOTH, bias=0.12)
    b.set_box(SPACE_BODY_WORLD, 43, 59, 63, 45, 66, 66, "Spine", MAT_ACCENT, bias=0.18)
    b.set_box(SPACE_BODY_WORLD, 51, 59, 63, 53, 66, 66, "Spine", MAT_ACCENT, bias=0.18)
    # 左右ポケット（右に金属水筒アクセント）
    b.set_box(SPACE_BODY_WORLD, 38, 60, 50, 40, 64, 56, "Spine", MAT_LEATHER, bias=-0.04)
    b.set_box(SPACE_BODY_WORLD, 56, 60, 50, 58, 64, 56, "Spine", MAT_LEATHER, bias=-0.04)
    b.set_box(SPACE_BODY_WORLD, 56, 61, 56, 58, 63, 58, "Spine", MAT_METAL, bias=0.18)
    # 背中密着ストラップ
    b.set_box(SPACE_BODY_WORLD, 42, 57, 50, 45, 58, 63, "Spine", MAT_LEATHER, bias=-0.12)
    b.set_box(SPACE_BODY_WORLD, 51, 57, 50, 54, 58, 63, "Spine", MAT_LEATHER, bias=-0.12)

    vdata = b.to_part_voxel_data()
    meta = {
        "asset_id": "back_pack",
        "display_name": "小型の背負い鞄 / Adventurer Pack (P2)",
        "schema_version": "1.0.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "slot": "back",
        "compose_mode": "attachment",
        "bones": ["Spine"],
        "socket": "Cape",
        "coordinate_space": "body_world",
        "origin": [float(v) for v in cape_piv],
        "vox_per_meter": 70.0,
        "geometry_ref": "back_pack.npz",
        "hide_mask_ref": None,
        "color_categories": ["Leather", "PrimaryCloth", "Accent", "Metal"],
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": [],
            "clipping_notes": "ロールマット上端(z=65)と全髪型(z>=66)の間にクリアランスを確保。",
        },
        "priority": 70,
        "tags": ["back", "attachment", "pack", "p2"],
        "stats": {"voxels": vdata.voxel_count(), "hide_mask_voxels": vdata.hide_count()},
    }
    return meta, vdata
