#!/usr/bin/env python3
"""3頭身ボクセル素体（voxel_base3h_ref）プロシージャル GLB ビルダー。

リファレンス4面図（正面・左側面・背面・右側面）を忠実に再現したニュートラルグレー素体。
hal508986-crypto/pixel-to-voxel-pipeline 仕様準拠:
  - 密度ティア: 70.0 vox/m 固定（1基本ブロック = 2x2x2 vox、全高 56ブロック = 112 vox = 1.600 m）
  - 座標系: Y-up, +Z forward, Y=0.0 厳密接地, XZ 中央寄せ（左右完全対称）
  - メッシュ: 2Dスライス Greedy Meshing（ボーン跨ぎ 0）、ボーン別 uint16 プリミティブ分割
  - スキニング: 16ボーン標準骨格（Root + 15体節）、剛体バインド WEIGHTS_0=[1,0,0,0]、byteStride: 16
  - マテリアル: 256x1 パレットテクスチャ（全方位均一トップライト＋3D局所AO焼込み、NEAREST + CLAMP_TO_EDGE）
  - アニメーション: 24fps 緩急イージング 4クリップ（Idle / Walk / Dash / Jump）、extras.loop 焼込み、FK接地補正
"""

from __future__ import annotations

import argparse
import io
import json
import math
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from pygltflib import (
    Accessor,
    Animation,
    AnimationChannel,
    AnimationChannelTarget,
    AnimationSampler,
    Asset,
    Buffer,
    BufferView,
    GLTF2,
    Image as GLTFImage,
    Material,
    Mesh,
    Node,
    PbrMetallicRoughness,
    Primitive,
    Sampler,
    Scene,
    Skin,
    Texture,
    TextureInfo,
)

# ---------------------------------------------------------------------------
# 定数・仕様
# ---------------------------------------------------------------------------
# 既定の出力先（リポジトリ流儀の outputs/ 配下）。注意: 既定値のまま実行すると正本 GLB を再生成版で置き換える。
# 検証・テスト目的の再生成は必ず --out-dir で別ディレクトリを指定すること。
DEFAULT_OUT_DIR = Path(__file__).resolve().parents[1] / "outputs" / "voxel_base3h_ref"
ANIMATION_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "voxel_base3h_ref_animations.json"
VOX_PER_METER = 70.0
SHAPE = (96, 96, 114)  # (X, Y, Z) ボクセル空間 Z-up; X中心=48, Y中心=48, Z=0接地
CX, CY = 48, 48
S = 2  # 1 マクロブロック = 2x2x2 vox
ARM_ANGLE_DEG = 30.5  # リファレンス A-pose 外開き角度

# ニュートラルクレイ（スタジオ石膏グレー）パレット: 全方位で均質な明るいグレー＋3D AO陰影
CLAY_PALETTE: Dict[str, Tuple[int, int, int]] = {
    "clay_0": (136, 138, 142),  # 最深AO / 顎下・脇下
    "clay_1": (158, 160, 164),  # 強影
    "clay_2": (176, 178, 182),  # 影
    "clay_3": (194, 196, 199),  # 中間
    "clay_4": (208, 210, 213),  # ベースクレイ
    "clay_5": (221, 223, 226),  # 明部
    "clay_6": (234, 236, 238),  # 頭頂・上面ハイライト
    "seam_d": (118, 120, 125),  # 肘・手首シーム固定暗色
}
PALETTE_INDEX = {name: i for i, name in enumerate(CLAY_PALETTE, 1)}

# 16ボーン標準骨格定義（humanoid_base3h_skeleton.json 準拠 + リファレンス寸法完全対称合わせ）
_ARM_RAD = math.radians(ARM_ANGLE_DEG)
_SIN_A, _COS_A = math.sin(_ARM_RAD), math.cos(_ARM_RAD)
_SH_X, _SH_Y, _SH_Z = 14.0, 48.0, 63.5
_LEN_UPPER = 14.5
_LEN_FORE = 12.5

BONES: List[dict] = [
    {"name": "Root",       "parent": None,         "pivot": [48.0, 48.0,  0.0]},
    {"name": "Pelvis",     "parent": "Root",       "pivot": [48.0, 48.0, 40.0]},
    {"name": "Spine",      "parent": "Pelvis",     "pivot": [48.0, 48.0, 46.0]},
    {"name": "Head",       "parent": "Spine",      "pivot": [48.0, 48.0, 74.0]},
    {"name": "UpperArm_L", "parent": "Spine",      "pivot": [48.0 + _SH_X, _SH_Y, _SH_Z]},
    {"name": "Forearm_L",  "parent": "UpperArm_L", "pivot": [48.0 + _SH_X + _LEN_UPPER * _SIN_A, _SH_Y, _SH_Z - _LEN_UPPER * _COS_A]},
    {"name": "Hand_L",     "parent": "Forearm_L",  "pivot": [48.0 + _SH_X + (_LEN_UPPER + _LEN_FORE) * _SIN_A, _SH_Y, _SH_Z - (_LEN_UPPER + _LEN_FORE) * _COS_A]},
    {"name": "UpperArm_R", "parent": "Spine",      "pivot": [48.0 - _SH_X, _SH_Y, _SH_Z]},
    {"name": "Forearm_R",  "parent": "UpperArm_R", "pivot": [48.0 - _SH_X - _LEN_UPPER * _SIN_A, _SH_Y, _SH_Z - _LEN_UPPER * _COS_A]},
    {"name": "Hand_R",     "parent": "Forearm_R",  "pivot": [48.0 - _SH_X - (_LEN_UPPER + _LEN_FORE) * _SIN_A, _SH_Y, _SH_Z - (_LEN_UPPER + _LEN_FORE) * _COS_A]},
    {"name": "Thigh_L",    "parent": "Pelvis",     "pivot": [55.5, 48.0, 34.0]},
    {"name": "Shin_L",     "parent": "Thigh_L",    "pivot": [56.5, 48.0, 22.0]},
    {"name": "Foot_L",     "parent": "Shin_L",     "pivot": [56.5, 48.0,  8.0]},
    {"name": "Thigh_R",    "parent": "Pelvis",     "pivot": [40.5, 48.0, 34.0]},
    {"name": "Shin_R",     "parent": "Thigh_R",    "pivot": [39.5, 48.0, 22.0]},
    {"name": "Foot_R",     "parent": "Shin_R",     "pivot": [39.5, 48.0,  8.0]},
]

OPTIONAL_SOCKETS: List[dict] = [
    {"name": "Ponytail",      "parent": "Head",   "pivot": [48.0, 66.0, 96.0]},
    {"name": "Cape",          "parent": "Spine",  "pivot": [48.0, 56.0, 66.0]},
    {"name": "Weapon_R",      "parent": "Hand_R", "pivot": [48.0 - _SH_X - (_LEN_UPPER + _LEN_FORE + 4.5) * _SIN_A, _SH_Y - 1.0, _SH_Z - (_LEN_UPPER + _LEN_FORE + 4.5) * _COS_A]},
    {"name": "Offhand_L",     "parent": "Hand_L", "pivot": [48.0 + _SH_X + (_LEN_UPPER + _LEN_FORE + 4.5) * _SIN_A, _SH_Y - 1.0, _SH_Z - (_LEN_UPPER + _LEN_FORE + 4.5) * _COS_A]},
]

BODY_PART_NAMES = (
    "Pelvis", "Spine", "Head",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
)
ARM_PART_NAMES = (
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R",
)


# ---------------------------------------------------------------------------
# 3D 局所 AO ＋均質トップライト擬似法線シェーディング
# ---------------------------------------------------------------------------
def _box_blur_3d(arr: np.ndarray, passes: int = 1) -> np.ndarray:
    out = arr
    for _ in range(passes):
        p = np.pad(out, 1, mode="constant")
        out = (p[:-2, 1:-1, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[2:, 1:-1, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, :-2, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 2:, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, 1:-1, :-2] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 1:-1, 2:]) * 0.25
    return out


def compute_clay_palette(filled: np.ndarray, bias: np.ndarray, fixed_seam: np.ndarray | None = None) -> np.ndarray:
    """全方位で均質なスタジオクレイ表現のため、トップライト主体＋3D局所AOで階調を焼き込む。"""
    f = filled.astype(np.float32)
    s1 = _box_blur_3d(f, passes=1)
    s3 = _box_blur_3d(s1, passes=2)
    gx, gy, gz = np.gradient(s1)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nx /= norm
    ny /= norm
    nz /= norm
    # 正面・背面・左右側面が均等に明るく見えるトップライト主体 (Z=0.995, わずかに正面 -Y=0.08)
    ld = np.array([0.0, -0.08, 0.9968], dtype=np.float32)
    ndotl = nx * ld[0] + ny * ld[1] + nz * ld[2]
    ao = np.clip((s3 - 0.36) * 1.25, 0.0, 0.62)
    s = 0.55 * ndotl - ao + 0.18 + bias

    thresholds = (-0.42, -0.24, -0.08, 0.08, 0.26, 0.48)
    names = ("clay_0", "clay_1", "clay_2", "clay_3", "clay_4", "clay_5", "clay_6")
    out = np.zeros(filled.shape, dtype=np.uint8)
    m = filled
    if np.any(m):
        vals = s[m]
        res = np.full(vals.shape, PALETTE_INDEX[names[0]], dtype=np.uint8)
        for thr, name in zip(thresholds, names[1:]):
            res[vals >= thr] = PALETTE_INDEX[name]
        out[m] = res
    if fixed_seam is not None:
        out[filled & fixed_seam] = PALETTE_INDEX["seam_d"]
    return out


# ---------------------------------------------------------------------------
# 体幹・頭部・脚部ボクセル造形（リファレンス 56 ブロック厳密再現）
# ---------------------------------------------------------------------------
def _set_box(owner: np.ndarray, bias: np.ndarray, pid: int,
             x0: int, y0: int, z0: int, x1: int, y1: int, z1: int,
             bval: float = 0.0, overwrite: bool = True) -> None:
    ix0, ix1 = max(0, x0), min(owner.shape[0], x1)
    iy0, iy1 = max(0, y0), min(owner.shape[1], y1)
    iz0, iz1 = max(0, z0), min(owner.shape[2], z1)
    if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
        return
    sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
    if overwrite:
        owner[sl] = pid
        if bval != 0.0:
            bias[sl] = bval
    else:
        m = owner[sl] == 0
        owner[sl][m] = pid
        if bval != 0.0:
            bias[sl][m] = bval


def _carve_box(owner: np.ndarray, pid: int | None,
               x0: int, y0: int, z0: int, x1: int, y1: int, z1: int) -> None:
    ix0, ix1 = max(0, x0), min(owner.shape[0], x1)
    iy0, iy1 = max(0, y0), min(owner.shape[1], y1)
    iz0, iz1 = max(0, z0), min(owner.shape[2], z1)
    if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
        return
    sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
    if pid is None:
        owner[sl] = 0
    else:
        owner[sl][owner[sl] == pid] = 0


def build_body_voxels() -> Tuple[Dict[str, np.ndarray], np.ndarray]:
    """体幹・頭・脚（9体節）をリファレンス4面図の56段実測寸法通りに造形する。"""
    part_id = {name: i for i, name in enumerate(BODY_PART_NAMES, 1)}
    owner = np.zeros(SHAPE, dtype=np.uint8)
    bias = np.zeros(SHAPE, dtype=np.float32)

    def blk(pid: int, bx0: float, by0: float, bz0: float, bx1: float, by1: float, bz1: float,
            bval: float = 0.0, overwrite: bool = True):
        _set_box(
            owner, bias, pid,
            int(round(CX + bx0 * S)), int(round(CY + by0 * S)), int(round(bz0 * S)),
            int(round(CX + bx1 * S)), int(round(CY + by1 * S)), int(round(bz1 * S)),
            bval=bval, overwrite=overwrite,
        )

    def carve_blk(pid: int, bx0: float, by0: float, bz0: float, bx1: float, by1: float, bz1: float):
        _carve_box(
            owner, pid,
            int(round(CX + bx0 * S)), int(round(CY + by0 * S)), int(round(bz0 * S)),
            int(round(CX + bx1 * S)), int(round(CY + by1 * S)), int(round(bz1 * S)),
        )

    # ------------------------------------------------------------------
    # 1) 両脚＆両足（bz = 0..16 -> vox_z = 0..34）
    # ------------------------------------------------------------------
    for side, sgn in (("L", +1), ("R", -1)):
        p_foot = part_id[f"Foot_{side}"]
        p_shin = part_id[f"Shin_{side}"]
        p_thigh = part_id[f"Thigh_{side}"]

        def x_span(inner_b: float, outer_b: float) -> Tuple[float, float]:
            return (inner_b, outer_b) if sgn > 0 else (-outer_b, -inner_b)

        # Foot (bz = 0..4 -> vox_z = 0..8): 踵 y=+4 揃え、爪先 y=-6 まで3段ステップ
        fx0, fx1 = x_span(1.5, 8.0)
        blk(p_foot, fx0, -6.0, 0, fx1, 4.0, 2, bval=-0.04)
        blk(p_foot, fx0, -5.0, 2, fx1, 4.0, 3, bval=0.02)
        blk(p_foot, fx0, -3.0, 3, fx1, 4.0, 4, bval=0.04)
        blk(p_foot, fx0, -6.0, 0, fx1, -5.0, 1, bval=-0.06)

        # Shin (bz = 4..12 -> vox_z = 8..24): ふくらはぎ〜膝の1ブロックS字カーブ
        sx0, sx1 = x_span(1.5, 7.0)
        blk(p_shin, sx0, -2.0, 4, sx1, 3.0, 10, bval=0.0)
        blk(p_shin, sx0, -3.0, 10, sx1, 2.0, 12, bval=0.04)
        blk(p_shin, sx0 + (0.5 if sgn > 0 else 0.0), 2.0, 10, sx1 - (0.0 if sgn > 0 else 0.5), 3.0, 11, bval=-0.04)

        # Thigh (bz = 12..17 -> vox_z = 24..34): 股関節へ向けて内側へ 1 ブロック広がる
        tx0, tx1 = x_span(0.5, 7.0)
        blk(p_thigh, tx0, -3.0, 12, tx1, 3.0, 17, bval=0.02)
        rfx0, rfx1 = x_span(1.5, 6.0)
        blk(p_thigh, rfx0, -3.5, 13, rfx1, -3.0, 16, bval=0.06)
        blk(p_thigh, rfx0, 3.0, 13, rfx1, 3.5, 16, bval=0.02)

    # ------------------------------------------------------------------
    # 2) Pelvis（腰・骨盤: bz = 17..23 -> vox_z = 34..46）
    # ------------------------------------------------------------------
    p_pelvis = part_id["Pelvis"]
    blk(p_pelvis, -7.0, -4.0, 17, 7.0, 4.0, 22, bval=0.0)
    for cx0, cx1 in ((-7.0, -6.0), (6.0, 7.0)):
        carve_blk(p_pelvis, cx0, -4.0, 17, cx1, -3.0, 22)
        carve_blk(p_pelvis, cx0, 3.0, 17, cx1, 4.0, 22)
    # 前面 U/V 骨盤プレート
    blk(p_pelvis, -2.0, -5.0, 17, 2.0, -4.0, 18, bval=0.04)
    blk(p_pelvis, -3.0, -5.0, 18, 3.0, -4.0, 19, bval=0.05)
    blk(p_pelvis, -4.0, -5.0, 19, 4.0, -4.0, 20, bval=0.06)
    blk(p_pelvis, -5.0, -5.0, 20, 5.0, -4.0, 22, bval=0.07)
    # 背面ヒップレリーフ
    blk(p_pelvis, -5.0, 4.0, 18, 5.0, 5.0, 22, bval=0.04)
    blk(p_pelvis, -4.0, 4.0, 17, 4.0, 4.5, 18, bval=-0.04)
    # bz=22..23 ウエスト移行部
    blk(p_pelvis, -6.0, -4.0, 22, 6.0, 4.0, 23, bval=-0.02)
    blk(p_pelvis, -5.0, -5.0, 22, 5.0, -4.0, 23, bval=0.06)
    blk(p_pelvis, -4.0, 4.0, 22, 4.0, 5.0, 23, bval=0.02)

    # ------------------------------------------------------------------
    # 3) Spine（胴体・胸部・肩・首: bz = 23..37 -> vox_z = 46..74）
    # ------------------------------------------------------------------
    p_spine = part_id["Spine"]
    blk(p_spine, -6.0, -4.0, 23, 6.0, 4.0, 32, bval=0.0)
    # 前面 胸〜腹レリーフ（ウエストくびれ再現）
    blk(p_spine, -5.0, -5.0, 23, 5.0, -4.0, 24, bval=0.06)
    blk(p_spine, -4.0, -5.0, 24, 4.0, -4.0, 28, bval=0.07)
    blk(p_spine, -5.0, -5.0, 28, 5.0, -4.0, 33, bval=0.08)
    # 背面 背中プレートレリーフ
    blk(p_spine, -4.0, 4.0, 23, 4.0, 5.0, 27, bval=0.02)
    blk(p_spine, -5.0, 4.0, 27, 5.0, 5.0, 33, bval=0.05)
    # 肩・鎖骨・僧帽筋ステップ
    blk(p_spine, -7.0, -4.0, 31, 7.0, 4.0, 33, bval=0.02)
    blk(p_spine, -8.0, -4.0, 33, 8.0, 4.0, 34, bval=0.05)
    for cx0, cx1 in ((-8.0, -7.0), (7.0, 8.0)):
        carve_blk(p_spine, cx0, -4.0, 33, cx1, -3.0, 34)
        carve_blk(p_spine, cx0, 3.0, 33, cx1, 4.0, 34)
    blk(p_spine, -7.0, -3.0, 34, 7.0, 4.0, 35, bval=0.06)
    for cx0, cx1 in ((-7.0, -6.0), (6.0, 7.0)):
        carve_blk(p_spine, cx0, -3.0, 34, cx1, -2.0, 35)
        carve_blk(p_spine, cx0, 3.0, 34, cx1, 4.0, 35)

    # 首 (bz = 35..37 -> vox_z = 70..74)
    blk(p_spine, -4.0, -3.0, 35, 4.0, 3.0, 36, bval=-0.05)
    for cx0, cx1 in ((-4.0, -3.0), (3.0, 4.0)):
        carve_blk(p_spine, cx0, -3.0, 35, cx1, -2.0, 36)
        carve_blk(p_spine, cx0, 2.0, 35, cx1, 3.0, 36)
    blk(p_spine, -3.0, -3.0, 36, 3.0, 3.0, 37, bval=-0.08)
    for cx0, cx1 in ((-3.0, -2.0), (2.0, 3.0)):
        carve_blk(p_spine, cx0, -3.0, 36, cx1, -2.0, 37)
        carve_blk(p_spine, cx0, 2.0, 36, cx1, 3.0, 37)

    # ------------------------------------------------------------------
    # 4) Head（頭部: bz = 37..56 -> vox_z = 74..112、19ブロック高）
    # ------------------------------------------------------------------
    p_head = part_id["Head"]
    head_profile = {
        55: (4, -4, 3),
        54: (5, -6, 5),
        53: (6, -7, 6),
        52: (7, -8, 7),
        51: (7, -9, 8),
        50: (8, -9, 8),
        49: (8, -9, 9),
        48: (8, -9, 9),
        47: (8, -9, 9),
        46: (8, -9, 9),
        45: (8, -9, 9),
        44: (8, -9, 9),
        43: (8, -9, 9),
        42: (8, -9, 9),
        41: (8, -9, 8),
        40: (8, -9, 7),
        39: (7, -9, 6),
        38: (6, -9, 5),
        37: (5, -8, 3),
    }

    for bz, (rx, yf, yb) in head_profile.items():
        yc = 0.5 * (yf + yb)
        ry = 0.5 * (yb - yf)
        for bx in range(-rx, rx):
            xc = bx + 0.5
            nx_val = abs(xc) / max(rx - 0.12, 0.5)
            for by in range(yf, yb):
                yc_pt = by + 0.5
                ny_val = abs(yc_pt - yc) / max(ry - 0.12, 0.5)
                p_exp = 2.65 if yc_pt < yc else 2.48
                if (nx_val ** p_exp + ny_val ** p_exp) <= 1.04:
                    bval = 0.08 if bz >= 53 else (-0.06 if bz <= 38 else 0.02)
                    blk(p_head, bx, by, bz, bx + 1, by + 1, bz + 1, bval=bval)

    colors = compute_clay_palette(owner > 0, bias)
    parts = {name: np.where(owner == part_id[name], colors, 0) for name in BODY_PART_NAMES}
    return parts, owner > 0


# ---------------------------------------------------------------------------
# 腕・手（完全左右対称・A-pose 30.5° 回転配置用ローカル軸整列クリーン造形）
# ---------------------------------------------------------------------------
def build_arm_local_voxels(side: str) -> Tuple[Dict[str, np.ndarray], np.ndarray]:
    """片腕（UpperArm / Forearm / Hand）を完全左右対称のローカル軸整列グリッドで造形する。"""
    lshape = (24, 24, 48)
    lcx, lcy, lcz = 12, 12, 40  # ローカル肩原点
    sgn = +1 if side == "L" else -1

    names = (f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}")
    pid = {n: i for i, n in enumerate(names, 1)}
    owner = np.zeros(lshape, dtype=np.uint8)
    bias = np.zeros(lshape, dtype=np.float32)
    seam = np.zeros(lshape, dtype=bool)

    def sym_x(a: int, b: int) -> Tuple[int, int]:
        """+X が外側（L腕）基準の区間 [a, b) を R腕で完全鏡像変換する。"""
        return (a, b) if sgn > 0 else (-b, -a)

    def box(name: str, x0: int, y0: int, z0: int, x1: int, y1: int, z1: int,
            bval: float = 0.0, is_seam: bool = False):
        sx0, sx1 = sym_x(x0, x1)
        ix0, ix1 = lcx + sx0, lcx + sx1
        iy0, iy1 = lcy + y0, lcy + y1
        iz0, iz1 = lcz + z0, lcz + z1
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        owner[sl] = pid[name]
        bias[sl] = bval
        if is_seam:
            seam[sl] = True

    def carve(name: str, x0: int, y0: int, z0: int, x1: int, y1: int, z1: int):
        sx0, sx1 = sym_x(x0, x1)
        ix0, ix1 = lcx + sx0, lcx + sx1
        iy0, iy1 = lcy + y0, lcy + y1
        iz0, iz1 = lcz + z0, lcz + z1
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        m = owner[sl] == pid[name]
        owner[sl][m] = 0
        seam[sl][m] = False

    # 1) UpperArm (z = -14 .. +3): 完全対称 8x8 vox (4x4ブロック) + 肩丸み＋肘溝
    up = f"UpperArm_{side}"
    box(up, -4, -4, -13, 4, 4, 2, bval=0.04)
    box(up, -3, -3, 2, 3, 3, 3, bval=0.08)
    # 内側ソケット延長（胴体肩と隙間ゼロ接続）
    box(up, -6, -4, -3, -4, 4, 2, bval=-0.04)
    # 肘シーム溝（z = -14..-13）
    box(up, -3, -3, -14, 3, 3, -13, bval=-0.22, is_seam=True)

    # 2) Forearm (z = -27 .. -14): 8x8 vox + 手首溝
    fore = f"Forearm_{side}"
    box(fore, -4, -4, -26, 4, 4, -14, bval=0.03)
    box(fore, -3, -3, -27, 3, 3, -26, bval=-0.22, is_seam=True)

    # 3) Hand (z = -35 .. -27): 8x8 vox の端正な C 字グリップハンド（リファレンス準拠のタイトな親指ノッチ）
    hand = f"Hand_{side}"
    box(hand, -4, -4, -35, 4, 4, -27, bval=0.05)
    # 内側 (-4..-2) に 2-vox 親指ブロックを残し、(-2..0) の下半分 (-35..-31) を 2-vox 幅で切り抜く
    carve(hand, -2, -4, -35, 0, 4, -31)
    # 親指先端を 1 vox だけ短くしてリファレンスの C 字シルエットを忠実再現
    carve(hand, -4, -4, -35, -2, 4, -34)

    colors = compute_clay_palette(owner > 0, bias, fixed_seam=seam)
    parts = {n: np.where(owner == pid[n], colors, 0) for n in names}
    return parts, np.array([lcx, lcy, lcz], dtype=np.float64)


# ---------------------------------------------------------------------------
# 2D スライス Greedy Meshing（単一ボーン単位・ボーン跨ぎゼロ保証）
# ---------------------------------------------------------------------------
def greedy_mesh_part(grid: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    occ = grid > 0
    if not np.any(occ):
        return (
            np.zeros((0, 3), dtype=np.float32),
            np.zeros((0, 3), dtype=np.float32),
            np.zeros((0, 2), dtype=np.float32),
            np.zeros((0,), dtype=np.uint32),
        )

    positions: List[Tuple[float, float, float]] = []
    normals: List[Tuple[float, float, float]] = []
    uvs: List[Tuple[float, float]] = []
    indices: List[int] = []

    dirs = (
        (0, +1, (1.0, 0.0, 0.0)),
        (0, -1, (-1.0, 0.0, 0.0)),
        (1, +1, (0.0, 1.0, 0.0)),
        (1, -1, (0.0, -1.0, 0.0)),
        (2, +1, (0.0, 0.0, 1.0)),
        (2, -1, (0.0, 0.0, -1.0)),
    )

    for axis, sign, nrm in dirs:
        u_axis = (axis + 1) % 3
        v_axis = (axis + 2) % 3
        dim_u = grid.shape[u_axis]
        dim_v = grid.shape[v_axis]

        g_t = np.transpose(grid, (axis, u_axis, v_axis))
        o_t = g_t > 0

        exposed = np.zeros_like(g_t, dtype=np.uint8)
        if sign > 0:
            exposed[:-1] = np.where(o_t[:-1] & ~o_t[1:], g_t[:-1], 0)
            exposed[-1] = np.where(o_t[-1], g_t[-1], 0)
        else:
            exposed[1:] = np.where(o_t[1:] & ~o_t[:-1], g_t[1:], 0)
            exposed[0] = np.where(o_t[0], g_t[0], 0)

        active_slices = np.where(exposed.any(axis=(1, 2)))[0]
        for s_idx in active_slices:
            mask = exposed[s_idx].copy()
            plane = float(s_idx + 1) if sign > 0 else float(s_idx)

            for u0 in range(dim_u):
                row = mask[u0]
                if not row.any():
                    continue
                v0 = 0
                while v0 < dim_v:
                    val = int(row[v0])
                    if val == 0:
                        v0 += 1
                        continue
                    v1 = v0 + 1
                    while v1 < dim_v and int(row[v1]) == val:
                        v1 += 1
                    u1 = u0 + 1
                    while u1 < dim_u and np.all(mask[u1, v0:v1] == val):
                        u1 += 1
                    mask[u0:u1, v0:v1] = 0

                    corners_uv = ((u0, v0), (u1, v0), (u1, v1), (u0, v1)) if sign > 0 else ((u0, v0), (u0, v1), (u1, v1), (u1, v0))
                    base = len(positions)
                    u_tex = (val + 0.5) / 256.0
                    for cu, cv in corners_uv:
                        pt = [0.0, 0.0, 0.0]
                        pt[axis] = plane
                        pt[u_axis] = float(cu)
                        pt[v_axis] = float(cv)
                        positions.append((pt[0], pt[1], pt[2]))
                        normals.append(nrm)
                        uvs.append((u_tex, 0.5))
                    indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))
                    v0 = v1

    return (
        np.asarray(positions, dtype=np.float32),
        np.asarray(normals, dtype=np.float32),
        np.asarray(uvs, dtype=np.float32),
        np.asarray(indices, dtype=np.uint32),
    )


def rotate_y_vox(pts: np.ndarray, angle_rad: float) -> np.ndarray:
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    out = np.empty_like(pts)
    out[:, 0] = c * pts[:, 0] + s * pts[:, 2]
    out[:, 1] = pts[:, 1]
    out[:, 2] = -s * pts[:, 0] + c * pts[:, 2]
    return out


# ---------------------------------------------------------------------------
# アニメーション設計（Idle / Walk / Dash / Jump — 24fps + FK接地補正）
# ---------------------------------------------------------------------------
def ease_t(u: np.ndarray, mode: str) -> np.ndarray:
    if mode == "linear":
        return u
    if mode == "smooth":
        return u * u * (3.0 - 2.0 * u)
    if mode == "ease_in":
        return u * u * u
    if mode == "ease_out":
        inv = 1.0 - u
        return 1.0 - inv * inv * inv
    if mode == "snap":
        inv = 1.0 - u
        return 1.0 - inv * inv * inv * inv
    raise ValueError(f"Unknown ease: {mode}")


def euler_xyz_to_quat_vox(rx_deg: float, ry_deg: float, rz_deg: float) -> np.ndarray:
    rx, ry, rz = math.radians(rx_deg) * 0.5, math.radians(ry_deg) * 0.5, math.radians(rz_deg) * 0.5
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    qx = sx * cy * cz - cx * sy * sz
    qy = cx * sy * cz + sx * cy * sz
    qz = cx * cy * sz - sx * sy * cz
    qw = cx * cy * cz + sx * sy * sz
    return np.array([qx, qy, qz, qw], dtype=np.float64)


def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ], dtype=np.float64)


def quat_rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    qv = np.array([v[0], v[1], v[2], 0.0], dtype=np.float64)
    qi = np.array([-q[0], -q[1], -q[2], q[3]], dtype=np.float64)
    return quat_mul(quat_mul(q, qv), qi)[:3]


def vox_quat_to_gltf_quat(q_vox: np.ndarray) -> np.ndarray:
    return np.array([q_vox[0], q_vox[2], -q_vox[1], q_vox[3]], dtype=np.float64)


def _legacy_animation_config() -> dict:
    return {
        "schema_version": "1.0",
        "fps": 24,
        "description": "3頭身リファレンス再現ボクセル素体（voxel_base3h_ref）の4基本モーション（Idle / Walk / Dash / Jump）。",
        "clips": {
            "Idle": {
                "frames": 48,
                "loop": True,
                "peak": 24,
                "ground_clamp": True,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [0.8,  0.0, -1.2], "offset": [0, 0, -0.1]},
                        {"frame": 24, "euler": [2.2,  0.5,  1.2], "offset": [0, 0, -0.8]},
                        {"frame": 48, "euler": [0.8,  0.0, -1.2], "offset": [0, 0, -0.1]},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [-0.5,  0.0,  1.0]},
                        {"frame": 24, "euler": [ 1.8, -0.4, -1.0]},
                        {"frame": 48, "euler": [-0.5,  0.0,  1.0]},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [-0.4,  0.4,  0.6]},
                        {"frame": 16, "euler": [-1.6,  0.8, -2.4]},
                        {"frame": 34, "euler": [ 0.8, -0.6,  2.4]},
                        {"frame": 48, "euler": [-0.4,  0.4,  0.6]},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [-2.0, -2.0, 0.0]},
                        {"frame": 24, "euler": [-5.5,  1.5, 0.0]},
                        {"frame": 48, "euler": [-2.0, -2.0, 0.0]},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [ -6.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [-11.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [ -6.0, 0.0, 0.0]},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [-2.0,  2.0, 0.0]},
                        {"frame": 24, "euler": [-5.5, -1.5, 0.0]},
                        {"frame": 48, "euler": [-2.0,  2.0, 0.0]},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [ -6.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [-11.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [ -6.0, 0.0, 0.0]},
                    ],
                    "Thigh_L": [
                        {"frame": 0,  "euler": [-2.5, 0.0, 0.0]},
                        {"frame": 24, "euler": [-6.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [-2.5, 0.0, 0.0]},
                    ],
                    "Shin_L": [
                        {"frame": 0,  "euler": [ 5.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [12.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [ 5.0, 0.0, 0.0]},
                    ],
                    "Foot_L": [
                        {"frame": 0,  "euler": [-2.5, 0.0, 0.0]},
                        {"frame": 24, "euler": [-6.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [-2.5, 0.0, 0.0]},
                    ],
                    "Thigh_R": [
                        {"frame": 0,  "euler": [-2.5, 0.0, 0.0]},
                        {"frame": 24, "euler": [-6.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [-2.5, 0.0, 0.0]},
                    ],
                    "Shin_R": [
                        {"frame": 0,  "euler": [ 5.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [12.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [ 5.0, 0.0, 0.0]},
                    ],
                    "Foot_R": [
                        {"frame": 0,  "euler": [-2.5, 0.0, 0.0]},
                        {"frame": 24, "euler": [-6.0, 0.0, 0.0]},
                        {"frame": 48, "euler": [-2.5, 0.0, 0.0]},
                    ],
                },
            },
            "Walk": {
                "frames": 24,
                "loop": True,
                "peak": 6,
                "ground_clamp": True,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [4.5, -2.0, -6.5], "offset": [0, 0, -0.5]},
                        {"frame": 3,  "euler": [5.5, -2.5, -3.5], "offset": [0, 0, -0.9]},
                        {"frame": 6,  "euler": [4.0,  0.0,  0.0], "offset": [0, 0,  0.3]},
                        {"frame": 12, "euler": [4.5,  2.0,  6.5], "offset": [0, 0, -0.5]},
                        {"frame": 15, "euler": [5.5,  2.5,  3.5], "offset": [0, 0, -0.9]},
                        {"frame": 18, "euler": [4.0,  0.0,  0.0], "offset": [0, 0,  0.3]},
                        {"frame": 24, "euler": [4.5, -2.0, -6.5], "offset": [0, 0, -0.5]},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [4.5,  1.8,  8.5]},
                        {"frame": 6,  "euler": [3.0,  0.0,  0.0]},
                        {"frame": 12, "euler": [4.5, -1.8, -8.5]},
                        {"frame": 18, "euler": [3.0,  0.0,  0.0]},
                        {"frame": 24, "euler": [4.5,  1.8,  8.5]},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [-4.5, 0.0, -4.0]},
                        {"frame": 6,  "euler": [-2.5, 0.0,  0.0]},
                        {"frame": 12, "euler": [-4.5, 0.0,  4.0]},
                        {"frame": 18, "euler": [-2.5, 0.0,  0.0]},
                        {"frame": 24, "euler": [-4.5, 0.0, -4.0]},
                    ],
                    "Thigh_L": [
                        {"frame": 0,  "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [ -4.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ 20.0, 0.0, 0.0]},
                        {"frame": 18, "euler": [-16.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [-24.0, 0.0, 0.0]},
                    ],
                    "Shin_L": [
                        {"frame": 0,  "euler": [ 8.0, 0.0, 0.0]},
                        {"frame": 3,  "euler": [16.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [ 8.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [14.0, 0.0, 0.0]},
                        {"frame": 18, "euler": [42.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [ 8.0, 0.0, 0.0]},
                    ],
                    "Foot_L": [
                        {"frame": 0,  "euler": [ -8.0, 0.0, 0.0]},
                        {"frame": 3,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [ -4.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ 16.0, 0.0, 0.0]},
                        {"frame": 18, "euler": [-12.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [ -8.0, 0.0, 0.0]},
                    ],
                    "Thigh_R": [
                        {"frame": 0,  "euler": [ 20.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-16.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 18, "euler": [ -4.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [ 20.0, 0.0, 0.0]},
                    ],
                    "Shin_R": [
                        {"frame": 0,  "euler": [14.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [42.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ 8.0, 0.0, 0.0]},
                        {"frame": 15, "euler": [16.0, 0.0, 0.0]},
                        {"frame": 18, "euler": [ 8.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [14.0, 0.0, 0.0]},
                    ],
                    "Foot_R": [
                        {"frame": 0,  "euler": [ 16.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-12.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ -8.0, 0.0, 0.0]},
                        {"frame": 15, "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 18, "euler": [ -4.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [ 16.0, 0.0, 0.0]},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ 20.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [-24.0, 0.0, 0.0]},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ -8.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [-24.0, 0.0, 0.0]},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [ 20.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [ 20.0, 0.0, 0.0]},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [ -8.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 24, "euler": [ -8.0, 0.0, 0.0]},
                    ],
                },
            },
            "Dash": {
                "frames": 16,
                "loop": True,
                "peak": 4,
                "ground_clamp": False,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [18.0, -3.5, -11.0], "offset": [0, 0, -1.8]},
                        {"frame": 4,  "euler": [16.0,  0.0,   0.0], "offset": [0, 0,  2.4]},
                        {"frame": 8,  "euler": [18.0,  3.5,  11.0], "offset": [0, 0, -1.8]},
                        {"frame": 12, "euler": [16.0,  0.0,   0.0], "offset": [0, 0,  2.4]},
                        {"frame": 16, "euler": [18.0, -3.5, -11.0], "offset": [0, 0, -1.8]},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [12.0,  3.0,  15.0]},
                        {"frame": 4,  "euler": [10.0,  0.0,   0.0]},
                        {"frame": 8,  "euler": [12.0, -3.0, -15.0]},
                        {"frame": 12, "euler": [10.0,  0.0,   0.0]},
                        {"frame": 16, "euler": [12.0,  3.0,  15.0]},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [-20.0, 0.0, -6.0]},
                        {"frame": 4,  "euler": [-16.0, 0.0,  0.0]},
                        {"frame": 8,  "euler": [-20.0, 0.0,  6.0]},
                        {"frame": 12, "euler": [-16.0, 0.0,  0.0]},
                        {"frame": 16, "euler": [-20.0, 0.0, -6.0]},
                    ],
                    "Thigh_L": [
                        {"frame": 0,  "euler": [-38.0, 0.0, 0.0]},
                        {"frame": 4,  "euler": [  8.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [ 32.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [-38.0, 0.0, 0.0]},
                    ],
                    "Shin_L": [
                        {"frame": 0,  "euler": [24.0, 0.0, 0.0]},
                        {"frame": 4,  "euler": [28.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [48.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [60.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [24.0, 0.0, 0.0]},
                    ],
                    "Foot_L": [
                        {"frame": 0,  "euler": [ -6.0, 0.0, 0.0]},
                        {"frame": 4,  "euler": [  8.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [ 14.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [ -8.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [ -6.0, 0.0, 0.0]},
                    ],
                    "Thigh_R": [
                        {"frame": 0,  "euler": [ 32.0, 0.0, 0.0]},
                        {"frame": 4,  "euler": [-24.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [-38.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [  8.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [ 32.0, 0.0, 0.0]},
                    ],
                    "Shin_R": [
                        {"frame": 0,  "euler": [48.0, 0.0, 0.0]},
                        {"frame": 4,  "euler": [60.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [24.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [28.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [48.0, 0.0, 0.0]},
                    ],
                    "Foot_R": [
                        {"frame": 0,  "euler": [ 14.0, 0.0, 0.0]},
                        {"frame": 4,  "euler": [ -8.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [ -6.0, 0.0, 0.0]},
                        {"frame": 12, "euler": [  8.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [ 14.0, 0.0, 0.0]},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [-52.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [ 42.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [-52.0, 0.0, 0.0]},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [-68.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [-48.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [-68.0, 0.0, 0.0]},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [ 42.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [-52.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [ 42.0, 0.0, 0.0]},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [-48.0, 0.0, 0.0]},
                        {"frame": 8,  "euler": [-68.0, 0.0, 0.0]},
                        {"frame": 16, "euler": [-48.0, 0.0, 0.0]},
                    ],
                },
            },
            "Jump": {
                "frames": 28,
                "loop": False,
                "peak": 14,
                "ground_clamp": False,
                "bones": {
                    "Pelvis": [
                        {"frame": 0,  "euler": [ 0.0, 0.0, 0.0], "offset": [0, 0,  0.0]},
                        {"frame": 6,  "euler": [16.0, 0.0, 0.0], "offset": [0, 0, -4.5], "ease": "ease_in"},
                        {"frame": 14, "euler": [-6.0, 0.0, 0.0], "offset": [0, 0, 14.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [14.0, 0.0, 0.0], "offset": [0, 0, -4.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [ 0.0, 0.0, 0.0], "offset": [0, 0,  0.0], "ease": "smooth"},
                    ],
                    "Spine": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [ 12.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [ -8.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [ 10.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Head": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-14.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [  6.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-10.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "UpperArm_R": [
                        {"frame": 0,  "euler": [  0.0,  0.0, 0.0]},
                        {"frame": 6,  "euler": [ 28.0,  8.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [-76.0, 16.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [ 22.0,  8.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0,  0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_R": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-26.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [-30.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-22.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "UpperArm_L": [
                        {"frame": 0,  "euler": [  0.0,   0.0, 0.0]},
                        {"frame": 6,  "euler": [ 28.0,  -8.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [-76.0, -16.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [ 22.0,  -8.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0,   0.0, 0.0], "ease": "smooth"},
                    ],
                    "Forearm_L": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-26.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [-30.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-22.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Thigh_L": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-34.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [-30.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-32.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Shin_L": [
                        {"frame": 0,  "euler": [ 0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [54.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [56.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [50.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [ 0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Foot_L": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-20.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [ 24.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-18.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Thigh_R": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-34.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [-14.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-32.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Shin_R": [
                        {"frame": 0,  "euler": [ 0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [54.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [36.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [50.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [ 0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                    "Foot_R": [
                        {"frame": 0,  "euler": [  0.0, 0.0, 0.0]},
                        {"frame": 6,  "euler": [-20.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 14, "euler": [ 22.0, 0.0, 0.0], "ease": "ease_out"},
                        {"frame": 22, "euler": [-18.0, 0.0, 0.0], "ease": "ease_in"},
                        {"frame": 28, "euler": [  0.0, 0.0, 0.0], "ease": "smooth"},
                    ],
                },
            },
        },
    }


def build_animation_config() -> dict:
    """正式アニメーション定義を唯一の設定ファイルから読み込む。"""
    config = json.loads(ANIMATION_CONFIG.read_text(encoding="utf-8"))
    if config.get("fps") != 24 or set(config.get("clips", {})) != {"Idle", "Walk", "Dash", "Jump"}:
        raise ValueError(f"正式アニメーション定義が不正です: {ANIMATION_CONFIG}")
    return config


def sample_track(keys: list[dict], frames: int, fps: int) -> list[dict]:
    # フレーム0..Nの密キーは研究版でベイク済み。再イージングせず時刻だけ付与する。
    if len(keys) == frames + 1 and all(int(k["frame"]) == i for i, k in enumerate(keys)):
        return [{"time": i / float(fps), "euler": [float(v) for v in k.get("euler", (0, 0, 0))],
                 "offset": [float(v) for v in k.get("offset", (0, 0, 0))]} for i, k in enumerate(keys)]
    track = [{"time": frame / float(fps)} for frame in range(frames + 1)]
    for channel, default in (("euler", (0.0, 0.0, 0.0)), ("offset", (0.0, 0.0, 0.0))):
        sampled = np.zeros((frames + 1, 3), dtype=np.float64)
        f_first, f_last = int(keys[0]["frame"]), int(keys[-1]["frame"])
        sampled[:f_first + 1] = keys[0].get(channel, default)
        sampled[f_last:] = keys[-1].get(channel, default)
        for k0, k1 in zip(keys, keys[1:]):
            f0, f1 = int(k0["frame"]), int(k1["frame"])
            v0 = np.asarray(k0.get(channel, default), dtype=np.float64)
            v1 = np.asarray(k1.get(channel, default), dtype=np.float64)
            if f1 <= f0:
                sampled[f1] = v1
                continue
            mode = k1.get(f"{channel}_ease", k1.get("ease", "smooth"))
            idx = np.arange(f0, f1 + 1)
            u = (idx - f0) / float(f1 - f0)
            w = ease_t(u, mode)[:, None]
            sampled[f0:f1 + 1] = v0 + (v1 - v0) * w
        for sample, val in zip(track, sampled.tolist()):
            sample[channel] = val
    return track


def evaluate_fk_vox(bones: list[dict], tracks: dict, frame: int) -> Tuple[dict, dict]:
    piv = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in bones}
    par = {b["name"]: b["parent"] for b in bones}
    wpos, wrot = {}, {}
    for b in bones:
        n, p = b["name"], par[b["name"]]
        k = tracks[n][frame] if n in tracks else {"euler": (0.0, 0.0, 0.0), "offset": (0.0, 0.0, 0.0)}
        q = euler_xyz_to_quat_vox(*k["euler"])
        off = np.array(k.get("offset", (0.0, 0.0, 0.0)), dtype=np.float64)
        if p is None:
            wpos[n] = piv[n] + off
            wrot[n] = q
        else:
            wpos[n] = wpos[p] + quat_rotate(wrot[p], (piv[n] - piv[p]) + off)
            wrot[n] = quat_mul(wrot[p], q)
    return wpos, wrot


def ground_compensate_clips(clips: dict, bones: list[dict], foot_verts_vox: Dict[str, np.ndarray]) -> dict:
    piv = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in bones}
    for clip in clips.values():
        frames = clip["frames"]
        tracks = clip["bones"]
        if "Pelvis" not in tracks:
            tracks["Pelvis"] = [{"time": f / 24.0, "euler": [0.0, 0.0, 0.0], "offset": [0.0, 0.0, 0.0]} for f in range(frames + 1)]
        clamp = clip["ground_clamp"]
        for f in range(frames + 1):
            wpos, wrot = evaluate_fk_vox(bones, tracks, f)
            min_z = float("inf")
            for fname, verts in foot_verts_vox.items():
                rel = verts - piv[fname]
                qx, qy, qz, qw = wrot[fname]
                qvec = np.array([qx, qy, qz], dtype=np.float64)
                t = 2.0 * np.cross(qvec, rel)
                world = wpos[fname] + rel + qw * t + np.cross(qvec, t)
                min_z = min(min_z, float(world[:, 2].min()))
            if clamp or min_z < 0.0:
                tracks["Pelvis"][f]["offset"][2] -= min_z
        # サブフレーム（f + 0.5）補間時の微小な床沈み込みも自動補正（audit_animation 0 warning 保証）
        if not clamp:
            for _pass in range(2):
                for f in range(frames):
                    # f と f+1 の中間線形補間トラックを作成して FK 評価
                    mid_tracks = {}
                    for bn, tr in tracks.items():
                        k0, k1 = tr[f], tr[f + 1]
                        mid_tracks[bn] = [{
                            "euler": [0.5 * (k0["euler"][i] + k1["euler"][i]) for i in range(3)],
                            "offset": [0.5 * (k0["offset"][i] + k1["offset"][i]) for i in range(3)],
                        }]
                    wpos, wrot = evaluate_fk_vox(bones, mid_tracks, 0)
                    min_z = float("inf")
                    for fname, verts in foot_verts_vox.items():
                        rel = verts - piv[fname]
                        qx, qy, qz, qw = wrot[fname]
                        qvec = np.array([qx, qy, qz], dtype=np.float64)
                        t = 2.0 * np.cross(qvec, rel)
                        world = wpos[fname] + rel + qw * t + np.cross(qvec, t)
                        min_z = min(min_z, float(world[:, 2].min()))
                    if min_z < -0.15:
                        lift = -min_z
                        tracks["Pelvis"][f]["offset"][2] += lift
                        tracks["Pelvis"][f + 1]["offset"][2] += lift
            if clip.get("loop"):
                # ループ端の完全一致を保証
                z_end = max(tracks["Pelvis"][0]["offset"][2], tracks["Pelvis"][frames]["offset"][2])
                tracks["Pelvis"][0]["offset"][2] = z_end
                tracks["Pelvis"][frames]["offset"][2] = z_end
    return clips


# ---------------------------------------------------------------------------
# glTF 2.0 バイナリ構築（厳密規約準拠）
# ---------------------------------------------------------------------------
def build_palette_png() -> bytes:
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()
    for name, idx in PALETTE_INDEX.items():
        r, g, b = CLAY_PALETTE[name]
        px[idx, 0] = (r, g, b, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def export_glb(
    out_path: Path,
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    bones: list[dict],
    clips: dict,
    vox_per_meter: float = VOX_PER_METER,
) -> dict:
    scale = 1.0 / vox_per_meter

    def to_gltf_pos(v: np.ndarray) -> np.ndarray:
        out = np.empty_like(v, dtype=np.float32)
        out[:, 0] = (v[:, 0] - CX) * scale
        out[:, 1] = v[:, 2] * scale
        out[:, 2] = -(v[:, 1] - CY) * scale
        return out

    def to_gltf_nrm(n: np.ndarray) -> np.ndarray:
        out = np.empty_like(n, dtype=np.float32)
        out[:, 0] = n[:, 0]
        out[:, 1] = n[:, 2]
        out[:, 2] = -n[:, 1]
        ln = np.linalg.norm(out, axis=1, keepdims=True)
        out /= np.maximum(ln, 1e-8)
        return out

    def to_gltf_pt(p: List[float]) -> List[float]:
        return [
            float(np.float32((p[0] - CX) * scale)),
            float(np.float32(p[2] * scale)),
            float(np.float32(-(p[1] - CY) * scale)),
        ]

    blob = bytearray()
    buffer_views: List[BufferView] = []
    accessors: List[Accessor] = []

    def add_bv(data: bytes, target: int | None = None, byte_stride: int | None = None) -> int:
        pad = (-len(blob)) % 4
        if pad:
            blob.extend(b"\x00" * pad)
        offset = len(blob)
        blob.extend(data)
        buffer_views.append(BufferView(buffer=0, byteOffset=offset, byteLength=len(data), target=target, byteStride=byte_stride))
        return len(buffer_views) - 1

    def add_acc(bv_idx: int, comp_type: int, count: int, acc_type: str,
                mn: list | None = None, mx: list | None = None) -> int:
        accessors.append(Accessor(
            bufferView=bv_idx,
            byteOffset=0,
            componentType=comp_type,
            count=count,
            type=acc_type,
            min=mn,
            max=mx,
        ))
        return len(accessors) - 1

    img_bv = add_bv(build_palette_png())

    bone_index = {b["name"]: i for i, b in enumerate(bones)}
    max_verts = max(len(m[0]) for m in part_meshes_vox.values())
    if max_verts > 65535:
        raise RuntimeError(f"単一ボーン頂点数が uint16 上限を超過しました: {max_verts}")

    shared_weights = np.zeros((max_verts, 4), dtype=np.float32)
    shared_weights[:, 0] = 1.0
    weights_bv = add_bv(shared_weights.tobytes(), target=34962, byte_stride=16)

    primitives: List[Primitive] = []
    total_verts = 0
    total_tris = 0
    global_min = np.array([float("inf")] * 3, dtype=np.float32)
    global_max = np.array([float("-inf")] * 3, dtype=np.float32)

    for b in bones:
        bname = b["name"]
        if bname not in part_meshes_vox:
            continue
        pos_v, nrm_v, uv_v, idx_v = part_meshes_vox[bname]
        if len(pos_v) == 0:
            continue

        pos_g = to_gltf_pos(pos_v)
        nrm_g = to_gltf_nrm(nrm_v)
        uv_g = uv_v.astype(np.float32)
        idx_u16 = idx_v.astype(np.uint16)
        joints = np.zeros((len(pos_g), 4), dtype=np.uint8)
        joints[:, 0] = bone_index[bname]

        global_min = np.minimum(global_min, pos_g.min(axis=0))
        global_max = np.maximum(global_max, pos_g.max(axis=0))
        total_verts += len(pos_g)
        total_tris += len(idx_u16) // 3

        pos_bv = add_bv(pos_g.tobytes(), target=34962)
        nrm_bv = add_bv(nrm_g.tobytes(), target=34962)
        uv_bv = add_bv(uv_g.tobytes(), target=34962)
        jnt_bv = add_bv(joints.tobytes(), target=34962)
        idx_bv = add_bv(idx_u16.tobytes(), target=34963)

        pmin = [float(v) for v in pos_g.min(axis=0)]
        pmax = [float(v) for v in pos_g.max(axis=0)]
        nmin = [float(v) for v in nrm_g.min(axis=0)]
        nmax = [float(v) for v in nrm_g.max(axis=0)]

        pos_acc = add_acc(pos_bv, 5126, len(pos_g), "VEC3", mn=pmin, mx=pmax)
        nrm_acc = add_acc(nrm_bv, 5126, len(nrm_g), "VEC3", mn=nmin, mx=nmax)
        uv_acc = add_acc(uv_bv, 5126, len(uv_g), "VEC2")
        jnt_acc = add_acc(jnt_bv, 5121, len(joints), "VEC4")
        wgt_acc = add_acc(weights_bv, 5126, len(pos_g), "VEC4")
        idx_acc = add_acc(idx_bv, 5123, len(idx_u16), "SCALAR")

        primitives.append(
            Primitive(
                attributes={
                    "POSITION": pos_acc,
                    "NORMAL": nrm_acc,
                    "TEXCOORD_0": uv_acc,
                    "JOINTS_0": jnt_acc,
                    "WEIGHTS_0": wgt_acc,
                },
                indices=idx_acc,
                material=0,
            )
        )

    pivots_g = {b["name"]: np.array(to_gltf_pt(b["pivot"]), dtype=np.float32) for b in bones}
    children_map: Dict[str, List[int]] = {b["name"]: [] for b in bones}
    for i, b in enumerate(bones):
        if b["parent"] is not None:
            children_map[b["parent"]].append(i)

    nodes: List[Node] = []
    for i, b in enumerate(bones):
        p = b["parent"]
        t = pivots_g[b["name"]] if p is None else (pivots_g[b["name"]] - pivots_g[p])
        node_kwargs = {"name": b["name"], "translation": [float(t[0]), float(t[1]), float(t[2])]}
        if children_map[b["name"]]:
            node_kwargs["children"] = children_map[b["name"]]
        nodes.append(Node(**node_kwargs))

    mesh_node_idx = len(nodes)
    nodes.append(Node(name="VoxelBase3H_Mesh", mesh=0, skin=0))

    ibms = []
    for b in bones:
        m = np.eye(4, dtype=np.float32)
        m[:3, 3] = -pivots_g[b["name"]]
        ibms.append(m.reshape(16, order="F"))
    ibm_bv = add_bv(np.vstack(ibms).astype(np.float32).tobytes())
    ibm_acc = add_acc(ibm_bv, 5126, len(bones), "MAT4")

    gltf_anims: List[Animation] = []
    for clip_name, clip in clips.items():
        frames = clip["frames"]
        times = np.array([f / 24.0 for f in range(frames + 1)], dtype=np.float32)
        t_bv = add_bv(times.tobytes())
        t_acc = add_acc(t_bv, 5126, len(times), "SCALAR", mn=[float(times[0])], mx=[float(times[-1])])

        channels: List[AnimationChannel] = []
        samplers: List[AnimationSampler] = []

        for bname, track in clip["bones"].items():
            if bname not in bone_index:
                continue
            b_idx = bone_index[bname]
            parent_name = bones[b_idx]["parent"]
            rest_t = pivots_g[bname] if parent_name is None else (pivots_g[bname] - pivots_g[parent_name])

            quats = np.zeros((frames + 1, 4), dtype=np.float32)
            prev_q = None
            for f, k in enumerate(track):
                qg = vox_quat_to_gltf_quat(euler_xyz_to_quat_vox(*k["euler"]))
                qg /= max(float(np.linalg.norm(qg)), 1e-8)
                if prev_q is not None and float(np.dot(prev_q, qg)) < 0.0:
                    qg = -qg
                prev_q = qg
                quats[f] = qg.astype(np.float32)

            q_bv = add_bv(quats.tobytes())
            q_acc = add_acc(q_bv, 5126, len(quats), "VEC4")
            s_idx = len(samplers)
            samplers.append(AnimationSampler(input=t_acc, output=q_acc, interpolation="LINEAR"))
            channels.append(AnimationChannel(sampler=s_idx, target=AnimationChannelTarget(node=b_idx, path="rotation")))

            if any(any(abs(v) > 1e-6 for v in k["offset"]) for k in track):
                trans = np.zeros((frames + 1, 3), dtype=np.float32)
                for f, k in enumerate(track):
                    ox, oy, oz = k["offset"]
                    trans[f] = rest_t + np.array([ox * scale, oz * scale, -oy * scale], dtype=np.float32)
                tr_bv = add_bv(trans.tobytes())
                tr_acc = add_acc(tr_bv, 5126, len(trans), "VEC3")
                s_idx2 = len(samplers)
                samplers.append(AnimationSampler(input=t_acc, output=tr_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=s_idx2, target=AnimationChannelTarget(node=b_idx, path="translation")))

        gltf_anims.append(Animation(name=clip_name, channels=channels, samplers=samplers, extras={"loop": bool(clip["loop"])}))

    pad = (-len(blob)) % 4
    if pad:
        blob.extend(b"\x00" * pad)

    gltf = GLTF2(
        asset=Asset(version="2.0", generator="pixel-to-voxel-pipeline/voxel_base3h_ref"),
        scene=0,
        scenes=[Scene(nodes=[0, mesh_node_idx])],
        nodes=nodes,
        meshes=[Mesh(name="VoxelBase3H", primitives=primitives)],
        skins=[Skin(name="VoxelBase3H_Skin", inverseBindMatrices=ibm_acc, joints=list(range(len(bones))), skeleton=0)],
        materials=[
            Material(
                name="NeutralClayPalette",
                pbrMetallicRoughness=PbrMetallicRoughness(
                    baseColorTexture=TextureInfo(index=0),
                    metallicFactor=0.0,
                    roughnessFactor=0.88,
                ),
            )
        ],
        textures=[Texture(sampler=0, source=0)],
        images=[GLTFImage(bufferView=img_bv, mimeType="image/png")],
        samplers=[Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)],
        animations=gltf_anims,
        accessors=accessors,
        bufferViews=buffer_views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_path))

    return {
        "file": str(out_path),
        "file_size_bytes": out_path.stat().st_size,
        "vox_per_meter": vox_per_meter,
        "total_vertices": total_verts,
        "total_triangles": total_tris,
        "primitives": len(primitives),
        "max_primitive_vertices": max_verts,
        "bones": len(bones),
        "animations": list(clips.keys()),
        "bounds_m": {
            "min": [round(float(x), 4) for x in global_min],
            "max": [round(float(x), 4) for x in global_max],
            "size": [round(float(global_max[i] - global_min[i]), 4) for i in range(3)],
        },
    }


def build_all(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    body_parts, _ = build_body_voxels()
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {
        name: greedy_mesh_part(grid) for name, grid in body_parts.items()
    }

    bone_pivot = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in BONES}
    for side, sgn in (("L", +1), ("R", -1)):
        arm_parts, l_origin = build_arm_local_voxels(side)
        sh_piv = bone_pivot[f"UpperArm_{side}"]
        ang = math.radians(-ARM_ANGLE_DEG * sgn)
        for name, grid in arm_parts.items():
            pos, nrm, uv, idx = greedy_mesh_part(grid)
            pos_rot = rotate_y_vox(pos.astype(np.float64) - l_origin, ang) + sh_piv
            nrm_rot = rotate_y_vox(nrm.astype(np.float64), ang)
            part_meshes_vox[name] = (pos_rot.astype(np.float32), nrm_rot.astype(np.float32), uv, idx)

    anim_cfg = build_animation_config()
    fps = anim_cfg["fps"]
    clips = {
        cname: {
            "frames": cdata["frames"],
            "duration": cdata["frames"] / float(fps),
            "loop": cdata["loop"],
            "peak": cdata["peak"],
            "ground_clamp": cdata["ground_clamp"],
            "skip_ground_compensate": cdata.get("skip_ground_compensate", False),
            "bones": {bn: sample_track(keys, cdata["frames"], fps) for bn, keys in cdata["bones"].items()},
        }
        for cname, cdata in anim_cfg["clips"].items()
    }

    foot_corners = {}
    for fname in ("Foot_L", "Foot_R"):
        vp = part_meshes_vox[fname][0].astype(np.float64)
        mn, mx = vp.min(axis=0), vp.max(axis=0)
        foot_corners[fname] = np.array(
            [[x, y, z] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])],
            dtype=np.float64,
        )
    compensate = {name: clip for name, clip in clips.items() if not clip["skip_ground_compensate"]}
    if compensate:
        ground_compensate_clips(compensate, BONES, foot_corners)

    glb_path = out_dir / "voxel_base3h_ref.glb"
    metrics = export_glb(glb_path, part_meshes_vox, BONES, clips, vox_per_meter=VOX_PER_METER)

    cfg_dir = out_dir / "configs"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    skel_json = {
        "schema_version": "1.0",
        "description": "3頭身リファレンス再現ボクセル素体（voxel_base3h_ref）の16ボーン標準骨格＋拡張ソケット。",
        "grid_shape": list(SHAPE),
        "vox_per_meter": VOX_PER_METER,
        "arm_apose_deg": ARM_ANGLE_DEG,
        "bones": BONES,
        "optional_sockets": OPTIONAL_SOCKETS,
    }
    (cfg_dir / "voxel_base3h_ref_skeleton.json").write_text(
        json.dumps(skel_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (cfg_dir / "voxel_base3h_ref_animations.json").write_text(
        json.dumps(anim_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                        help="出力先（既定: outputs/voxel_base3h_ref。正本を置き換えるので検証時は別ディレクトリを指定）")
    args = parser.parse_args()
    metrics = build_all(args.out_dir)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
