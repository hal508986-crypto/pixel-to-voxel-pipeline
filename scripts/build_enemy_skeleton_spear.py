r"""ENEMY #2 | SKELETON SPEARMAN（骸骨槍兵 `skeleton_spear`, 3頭身）を造形 → リグ → 5クリップ → GLB 出力・Khronos 検証し、
C++ クォータービュー実機で4面図・攻撃ピーク・イブキとの実寸比較を撮影する単体ビルドスクリプト。

`humanoid_base3h` の 2-vox 面取りブロック造形＋1 vox 細部＋3D 局所 AO（`compute_clean_shading`）を土台に、
・象牙色の頭蓋骨（深い眼窩＋紫/シアンのピンプリック眼光・鼻腔・上歯列）＋独立した下顎 `Jaw`
・隙間の見える肋骨籠＋胸奥に灯る紫の魂火＋腰椎の背骨柱＋骨盤
・錆びた古代鉄兜（つば＋鉢＋真紅の馬毛飾り）・左肩だけの非対称な錆鉄肩当て
・ぼろぼろの暗真紅タバード（腰前垂れ）＋背中の破れマント `Cape`
・脛骨に被せた革グリーヴ＋骨の足指
・長柄の戦槍ハルバード `Spear_R`（暗色木柄・鋼ソケット・真紅の房・光る木葉形穂先・斧刃・背鉤）
・風化した鉄のバックラー `Shield_L`
を構築する。骨格・アニメーションはスクリプト内に定義（既存 configs は変更しない）。

使い方:
  .\.venv\Scripts\python.exe scripts\build_enemy_skeleton_spear.py
  .\.venv\Scripts\python.exe scripts\build_enemy_skeleton_spear.py --no-renders
  .\.venv\Scripts\python.exe scripts\build_enemy_skeleton_spear.py --check-only   # 造形＋リグ＋姿勢ゲートのみ（GLB 出力なし）
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))

from humanoid_base3h import BlockCanvas, _box_blur_3d, paint_shaded_colors  # noqa: E402
from humanoid_rig3h import (  # noqa: E402
    build_clips_from_config,
    evaluate_fk,
    export_rigged_humanoid_glb,
    quat_mul,
    verify_rig_parts,
)
from run_phase5_rig_anim import euler_xyz_to_quat  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUT_DIR = OUTPUTS / "enemies" / "skeleton_spear"
GLB_PATH = OUT_DIR / "glb" / "skeleton_spear.glb"
RENDERS = OUT_DIR / "renders"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
IBUKI_GLB = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"

VOX_PER_METER = 70.0
TILE_VOX = 64
SHAPE = (96, 96, 128)  # 長柄ハルバードの穂先（z<=126）まで収める

# ---------------------------------------------------------------------------
# パレット・素材
# ---------------------------------------------------------------------------
PALETTE = {
    # Aged Ivory Bone（象牙色の骨: 頭蓋・肋骨・四肢骨）
    "bone_s":   (104, 92, 82),
    "bone_d":   (160, 146, 124),
    "bone_m":   (210, 198, 172),
    "bone_l":   (238, 230, 208),
    # Dark Crimson Cloth（暗真紅のタバード・マント・房・馬毛飾り）
    "crim_s":   (54, 16, 26),
    "crim_d":   (86, 24, 36),
    "crim_m":   (124, 36, 48),
    "crim_l":   (164, 58, 66),
    # Ancient Iron（古代鉄: 兜・肩当て・盾・斧刃）
    "iron_s":   (38, 40, 48),
    "iron_d":   (60, 62, 72),
    "iron_m":   (92, 94, 104),
    "iron_l":   (132, 134, 144),
    # Rust（錆）
    "rust_d":   (86, 50, 38),
    "rust_m":   (122, 74, 50),
    "rust_l":   (154, 102, 70),
    # Old Leather（古革: グリーヴ・ベルト・ブレーサー・柄巻き）
    "lea_s":    (40, 28, 26),
    "lea_d":    (64, 44, 36),
    "lea_m":    (94, 66, 50),
    "lea_l":    (124, 90, 66),
    # Dark Ash Wood（暗色の柄）
    "wood_d":   (46, 34, 32),
    "wood_m":   (70, 52, 44),
    "wood_l":   (98, 74, 58),
    # Gleaming Steel（光る穂先・ソケット・盾ボス）
    "steel_d":  (86, 96, 116),
    "steel_m":  (140, 152, 172),
    "steel_l":  (194, 204, 222),
    "steel_h":  (240, 246, 255),
    # Tarnished Brass（くすんだ真鍮の縁取り・柄輪）
    "brass_d":  (112, 86, 44),
    "brass_m":  (160, 126, 64),
    "brass_l":  (204, 170, 94),
    # Void & Soul Glow（眼窩の闇＋紫/シアンの眼光・魂火）
    "void":     (26, 18, 34),
    "void_d":   (48, 36, 58),
    "glow_v":   (168, 92, 255),
    "glow_c":   (126, 236, 255),
    "glow_w":   (236, 252, 255),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_BONE, M_CRIMSON, M_IRON, M_RUST, M_LEATHER, M_WOOD, M_STEEL, M_BRASS = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "void", "void_d", "glow_v", "glow_c", "glow_w",
    "bone_s", "iron_s", "iron_l", "steel_h", "steel_l",
    "lea_s", "crim_l", "brass_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_BONE:    ((-0.34, -0.04, 0.36), ("bone_s", "bone_d", "bone_m", "bone_l")),
    M_CRIMSON: ((-0.30, -0.02, 0.38), ("crim_s", "crim_d", "crim_m", "crim_l")),
    M_IRON:    ((-0.30, -0.02, 0.36), ("iron_s", "iron_d", "iron_m", "iron_l")),
    M_RUST:    ((-0.24, 0.24),        ("rust_d", "rust_m", "rust_l")),
    M_LEATHER: ((-0.30, -0.02, 0.36), ("lea_s", "lea_d", "lea_m", "lea_l")),
    M_WOOD:    ((-0.22, 0.30),        ("wood_d", "wood_m", "wood_l")),
    M_STEEL:   ((-0.22, 0.30),        ("steel_d", "steel_m", "steel_l")),
    M_BRASS:   ((-0.22, 0.30),        ("brass_d", "brass_m", "brass_l")),
}

# ---------------------------------------------------------------------------
# 骨格（humanoid_base3h 16基本ボーン + Jaw / Cape / Shield_L / Spear_R = 20ボーン）
# ---------------------------------------------------------------------------
BONES = [
    {"name": "Root",       "parent": None,         "pivot": [48.0, 48.0, 0.0]},
    {"name": "Pelvis",     "parent": "Root",       "pivot": [48.0, 48.0, 42.0]},
    {"name": "Spine",      "parent": "Pelvis",     "pivot": [48.0, 48.0, 46.0]},
    {"name": "Head",       "parent": "Spine",      "pivot": [48.0, 48.0, 69.0]},
    {"name": "Jaw",        "parent": "Head",       "pivot": [48.0, 50.0, 70.0]},
    {"name": "Cape",       "parent": "Spine",      "pivot": [48.0, 56.0, 63.0]},
    {"name": "UpperArm_L", "parent": "Spine",      "pivot": [59.0, 48.0, 60.0]},
    {"name": "Forearm_L",  "parent": "UpperArm_L", "pivot": [68.0, 48.0, 48.0]},
    {"name": "Hand_L",     "parent": "Forearm_L",  "pivot": [71.5, 47.0, 39.0]},
    {"name": "Shield_L",   "parent": "Hand_L",     "pivot": [76.0, 44.0, 36.5]},
    {"name": "UpperArm_R", "parent": "Spine",      "pivot": [37.0, 48.0, 60.0]},
    {"name": "Forearm_R",  "parent": "UpperArm_R", "pivot": [28.0, 48.0, 48.0]},
    {"name": "Hand_R",     "parent": "Forearm_R",  "pivot": [24.5, 47.0, 39.0]},
    {"name": "Spear_R",    "parent": "Hand_R",     "pivot": [23.5, 42.5, 37.5]},
    {"name": "Thigh_L",    "parent": "Pelvis",     "pivot": [56.0, 48.0, 36.0]},
    {"name": "Shin_L",     "parent": "Thigh_L",    "pivot": [56.0, 48.0, 23.0]},
    {"name": "Foot_L",     "parent": "Shin_L",     "pivot": [56.0, 48.0, 10.0]},
    {"name": "Thigh_R",    "parent": "Pelvis",     "pivot": [40.0, 48.0, 36.0]},
    {"name": "Shin_R",     "parent": "Thigh_R",    "pivot": [40.0, 48.0, 23.0]},
    {"name": "Foot_R",     "parent": "Shin_R",     "pivot": [40.0, 48.0, 10.0]},
]
PART_NAMES = tuple(b["name"] for b in BONES if b["parent"] is not None)
PIVOT = {b["name"]: np.array(b["pivot"], dtype=float) for b in BONES}

# 槍の局所フレーム（静止姿勢: 手の握り点 H から前傾 12.7° で上へ伸びる）
SPEAR_H = np.array([23.5, 42.5, 37.5], dtype=float)
SPEAR_AXIS = np.array([0.0, -0.22, 0.975], dtype=float)
SPEAR_AXIS /= np.linalg.norm(SPEAR_AXIS)
SPEAR_LAT = np.array([1.0, 0.0, 0.0])          # 静止時 +X（斧刃は -X 側＝キャラ右外側）
SPEAR_FLAT = np.cross(SPEAR_LAT, SPEAR_AXIS)   # 穂先の厚み方向
SPEAR_TIP_T = 90.0
SPEAR_BUTT_T = -19.0  # 握りは石突き寄り（片手薙ぎで石突きが胴を貫かない長さ）

# 盾の局所フレーム（静止姿勢: 外側やや前向き）
SHIELD_C = np.array([80.0, 41.5, 38.0])
SHIELD_N = np.array([0.64, -0.77, 0.0])
SHIELD_N /= np.linalg.norm(SHIELD_N)
SHIELD_UP = np.array([0.0, 0.0, 1.0])
SHIELD_H = np.cross(SHIELD_N, SHIELD_UP)
SHIELD_R = 9.6


# ---------------------------------------------------------------------------
# 造形ヘルパー
# ---------------------------------------------------------------------------
def _mx(side: str, x0: float, x1: float):
    """右側（-X）基準の x 範囲を、左側なら中心 48 で鏡映する。"""
    return (x0, x1) if side == "R" else (96 - x1, 96 - x0)


def _box(c: BlockCanvas, side, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0, overwrite=True):
    a, b = _mx(side, x0, x1)
    c.fine_box(a, y0, z0, b, y1, z1, part, mat, bias, overwrite)


def _paint(c: BlockCanvas, side, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0):
    a, b = _mx(side, x0, x1)
    c.paint_fine(a, y0, z0, b, y1, z1, part, mat, bias)


def _carve(c: BlockCanvas, side, x0, y0, z0, x1, y1, z1, part):
    a, b = _mx(side, x0, x1)
    c.carve_fine(a, y0, z0, b, y1, z1, part)


def _local_grid(c: BlockCanvas, origin, ex, ey, ez, half: float):
    """origin 周りの立方領域について、局所正規直交フレーム (ex, ey, ez) 座標を返す。"""
    o = np.asarray(origin, dtype=float)
    lo = np.maximum(np.floor(o - half).astype(int), 0)
    hi = np.minimum(np.ceil(o + half).astype(int) + 1, np.array(c.shape))
    sl = tuple(slice(int(lo[i]), int(hi[i])) for i in range(3))
    xs = np.arange(lo[0], hi[0], dtype=np.float32)[:, None, None] + 0.5 - o[0]
    ys = np.arange(lo[1], hi[1], dtype=np.float32)[None, :, None] + 0.5 - o[1]
    zs = np.arange(lo[2], hi[2], dtype=np.float32)[None, None, :] + 0.5 - o[2]
    u = xs * ex[0] + ys * ex[1] + zs * ex[2]
    v = xs * ey[0] + ys * ey[1] + zs * ey[2]
    w = xs * ez[0] + ys * ez[1] + zs * ez[2]
    return sl, u, v, w


def _apply(c: BlockCanvas, sl, mask, part, mat, bias=0.0, mode="empty"):
    """mask を適用。mode: empty=空きのみ / own=空き or 同パーツ / all=上書き。"""
    owner = c.owner[sl]
    pid = c.part_id[part]
    if mode == "empty":
        mask = mask & (owner == 0)
    elif mode == "own":
        mask = mask & ((owner == 0) | (owner == pid))
    owner[mask] = pid
    c.mat[sl][mask] = mat
    if bias != 0.0:
        c.shade_bias[sl][mask] = bias


def _segment(c: BlockCanvas, a, b, radius, part, mat, bias=0.0, mode="empty"):
    """面取り距離（BlockCanvas.fine_segment と同じ計量）の円柱を mode 付きで置く。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    lo = np.maximum(np.floor(np.minimum(a, b) - radius - 1).astype(int), 0)
    hi = np.minimum(np.ceil(np.maximum(a, b) + radius + 1).astype(int), np.array(c.shape))
    if np.any(lo >= hi):
        return
    sl = tuple(slice(int(lo[i]), int(hi[i])) for i in range(3))
    xs = np.arange(lo[0], hi[0], dtype=np.float32)[:, None, None] + 0.5
    ys = np.arange(lo[1], hi[1], dtype=np.float32)[None, :, None] + 0.5
    zs = np.arange(lo[2], hi[2], dtype=np.float32)[None, None, :] + 0.5
    ab = b - a
    t = np.clip(((xs - a[0]) * ab[0] + (ys - a[1]) * ab[1] + (zs - a[2]) * ab[2]) / max(float(ab @ ab), 1e-6), 0.0, 1.0)
    dx = np.abs(xs - (a[0] + t * ab[0]))
    dy = np.abs(ys - (a[1] + t * ab[1]))
    dz = np.abs(zs - (a[2] + t * ab[2]))
    d = 0.65 * np.sqrt(dx * dx + dy * dy + dz * dz) + 0.35 * np.maximum(np.maximum(dx, dy), dz)
    _apply(c, sl, d <= radius, part, mat, bias, mode)


def _chamfer_xy(c: BlockCanvas, side, x0, y0, z0, x1, y1, z1, part, k=1):
    """直方体の縦4辺を k vox 面取りする。"""
    for cx0, cx1 in ((x0, x0 + k), (x1 - k, x1)):
        for cy0, cy1 in ((y0, y0 + k), (y1 - k, y1)):
            _carve(c, side, cx0, cy0, z0, cx1, cy1, z1, part)


# ---------------------------------------------------------------------------
# 造形: 脚（骨の足指＋踵骨＋脛骨に被せた革グリーヴ＋膝蓋骨＋大腿骨）
# ---------------------------------------------------------------------------
def _sculpt_legs(c: BlockCanvas):
    for side in ("R", "L"):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        # --- Foot（z=0..9）: 革の足底巻き＋踵骨＋中足骨＋3本の骨の足指＋足首の距骨
        _box(c, side, 35, 40, 0, 45, 55, 2, foot, M_LEATHER, bias=-0.18)
        _box(c, side, 37, 50, 1, 43, 56, 5, foot, M_BONE)
        _box(c, side, 36, 41, 2, 44, 51, 5, foot, M_BONE)
        for tx in (36, 39, 42):
            _box(c, side, tx, 37, 0, tx + 2, 41, 3, foot, M_BONE, bias=0.06)
        _box(c, side, 35, 45, 2, 45, 47, 6, foot, M_LEATHER, bias=0.04)
        _box(c, side, 37, 45, 5, 43, 52, 9, foot, M_BONE)

        # --- Shin（z=9..25）: くるぶし＋脛骨＋脛骨頭＋前面と側面を覆う革グリーヴ＋膝蓋骨
        _box(c, side, 37, 46, 9, 43, 50, 11, shin, M_BONE, bias=0.04)
        _box(c, side, 38, 46, 11, 42, 51, 20, shin, M_BONE)
        _box(c, side, 37, 45, 19, 43, 51, 23, shin, M_BONE)
        _box(c, side, 36, 42, 11, 44, 46, 20, shin, M_LEATHER, bias=0.04)
        _box(c, side, 36, 46, 11, 38, 50, 20, shin, M_LEATHER)
        _box(c, side, 42, 46, 11, 44, 50, 20, shin, M_LEATHER)
        _carve(c, side, 36, 42, 11, 37, 43, 20, shin)
        _carve(c, side, 43, 42, 11, 44, 43, 20, shin)
        # 締め革ベルト2本＋前面の鉄鋲＋上端の折り返し
        for lz in (13, 17):
            _paint(c, side, 36, 42, lz, 44, 50, lz + 1, shin, FIXED_ID["lea_s"])
        _paint(c, side, 39, 42, 15, 41, 43, 16, shin, FIXED_ID["iron_l"])
        _paint(c, side, 36, 42, 19, 44, 46, 20, shin, M_LEATHER, bias=0.12)
        _box(c, side, 38, 43, 21, 42, 45, 24, shin, M_BONE, bias=0.12)

        # --- Thigh（z=23..38）: 大腿骨の顆部＋細い骨幹＋骨盤へ内向きに入る骨頭
        _box(c, side, 37, 45, 23, 43, 51, 26, thigh, M_BONE)
        _box(c, side, 38, 46, 26, 42, 50, 33, thigh, M_BONE)
        _box(c, side, 39, 46, 33, 44, 50, 36, thigh, M_BONE)
        _box(c, side, 41, 45, 34, 45, 51, 38, thigh, M_BONE, bias=0.06)


# ---------------------------------------------------------------------------
# 造形: 骨盤＋古革ベルト＋錆鉄バックル＋ぼろぼろの暗真紅タバード（前垂れ・後ろ垂れ）
# ---------------------------------------------------------------------------
TABARD_JAG_FRONT = (2, 0, 3, 1, 5, 2, 0, 4, 1, 3, 0, 2)
TABARD_JAG_BACK = (1, 3, 0, 2, 4, 0, 2, 1, 3, 0, 1, 2)


def _sculpt_pelvis(c: BlockCanvas):
    p = "Pelvis"
    # 腸骨翼（左右に張り出す骨盤の羽根）＋恥骨輪＋仙骨
    c.fine_box(37, 43, 37, 45, 52, 44, p, M_BONE)
    c.fine_box(51, 43, 37, 59, 52, 44, p, M_BONE)
    c.carve_fine(37, 43, 37, 38, 52, 39, p)
    c.carve_fine(58, 43, 37, 59, 52, 39, p)
    c.fine_box(43, 44, 33, 53, 50, 38, p, M_BONE, overwrite=False)
    c.fine_box(44, 50, 36, 52, 54, 45, p, M_BONE)

    # 暗真紅タバード前垂れ（z=24..42、裾はぎざぎざに裂ける）
    for i, x in enumerate(range(42, 54)):
        zb = 24 + TABARD_JAG_FRONT[i]
        fold = 0.06 if (x // 2) % 2 else -0.05
        c.fine_box(x, 40, zb, x + 1, 42, 42, p, M_CRIMSON, bias=fold)
    # くすんだ真鍮の縁取り＋中央の色褪せた逆三角紋
    c.paint_fine(42, 40, 26, 43, 42, 41, p, M_BRASS, bias=-0.04)
    c.paint_fine(53, 40, 27, 54, 42, 41, p, M_BRASS, bias=-0.04)
    for k, z in enumerate(range(31, 37)):
        hw = 0.5 + k * 0.5
        c.paint_fine(48 - hw, 40, z, 48 + hw, 41, z + 1, p, FIXED_ID["crim_l"])
    # 裂け穴
    c.carve_fine(45, 40, 28, 46, 42, 30, p)

    # 後ろ垂れ（短め）
    for i, x in enumerate(range(42, 54)):
        zb = 30 + TABARD_JAG_BACK[i]
        c.fine_box(x, 54, zb, x + 1, 56, 42, p, M_CRIMSON, bias=-0.04)

    # 古革ベルト（z=41..45）＋角の面取り＋錆鉄の角バックル
    c.fine_box(36, 42, 41, 60, 54, 45, p, M_LEATHER, bias=-0.04)
    for cx0, cx1 in ((36, 37), (59, 60)):
        c.carve_fine(cx0, 42, 41, cx1, 43, 45, p)
        c.carve_fine(cx0, 53, 41, cx1, 54, 45, p)
    c.paint_fine(36, 42, 44, 60, 54, 45, p, FIXED_ID["lea_s"])
    c.fine_box(45, 40, 40, 51, 42, 46, p, M_IRON, bias=0.10)
    c.carve_fine(47, 40, 42, 49, 41, 44, p)
    # 左腰に下がる小さな骨片の飾り（鎖代わりの革紐）
    c.fine_box(57, 44, 36, 59, 46, 41, p, M_LEATHER)
    c.fine_box(56, 43, 32, 60, 47, 36, p, M_BONE, bias=0.08)


# ---------------------------------------------------------------------------
# 造形: 背骨・肋骨籠（隙間あり）・胸骨・肩甲帯・首・魂火・斜め掛け革帯
# ---------------------------------------------------------------------------
RIB_BANDS = (
    # z0, z1, x0, x1, y0, y1
    (51, 53, 41, 55, 43, 53),
    (54, 56, 40, 56, 42, 54),
    (57, 59, 39, 57, 41, 54),
    (60, 62, 39, 57, 41, 54),
)


def _sculpt_spine(c: BlockCanvas):
    s = "Spine"
    # 腰椎（椎体2段＋細い椎間板）＋背面の棘突起
    for z0 in (45, 48, 51):
        c.fine_box(45, 47, z0, 51, 53, z0 + 2, s, M_BONE)
        c.fine_box(46, 48, z0 + 2, 50, 52, z0 + 3, s, M_BONE, bias=-0.12)
    c.fine_box(46, 49, 51, 50, 54, 65, s, M_BONE)
    c.fine_box(47, 53, 46, 49, 55, 62, s, M_BONE, bias=0.06)

    # 肋骨籠: 2 vox 肋骨リング×4 段＋1 vox の隙間（中空）
    for z0, z1, x0, x1, y0, y1 in RIB_BANDS:
        c.fine_box(x0, y0, z0, x1, y0 + 2, z1, s, M_BONE, bias=0.04)
        c.fine_box(x0, y1 - 2, z0, x1, y1, z1, s, M_BONE)
        c.fine_box(x0, y0, z0, x0 + 2, y1, z1, s, M_BONE)
        c.fine_box(x1 - 2, y0, z0, x1, y1, z1, s, M_BONE)
        for cx0, cx1 in ((x0, x0 + 1), (x1 - 1, x1)):
            for cy0, cy1 in ((y0, y0 + 1), (y1 - 1, y1)):
                c.carve_fine(cx0, cy0, z0, cx1, cy1, z1, s)
    # 胸骨（前面で各肋骨を束ねる）
    c.fine_box(46, 40, 52, 50, 44, 63, s, M_BONE, bias=0.10)
    # 肩甲帯（鎖骨＋肩甲骨）
    c.fine_box(38, 43, 62, 58, 53, 65, s, M_BONE)
    _chamfer_xy(c, "R", 38, 43, 62, 58, 53, 65, s)
    c.fine_box(39, 42, 63, 57, 44, 65, s, M_BONE, bias=0.10)
    # 首（頸椎）
    c.fine_box(46, 46, 64, 50, 50, 70, s, M_BONE)
    c.fine_box(45, 45, 66, 51, 51, 67, s, M_BONE, bias=-0.08)

    # 胸奥に灯る紫の魂火（肋骨の隙間から覗く）
    c.fine_box(46, 46, 55, 50, 49, 60, s, FIXED_ID["glow_v"])
    c.fine_box(47, 45, 56, 49, 47, 59, s, FIXED_ID["glow_c"])
    c.fine_box(47, 45, 57, 48, 46, 58, s, FIXED_ID["glow_w"])

    # 左肩→右腰へ斜めに掛かる古革の帯（肋骨の隙間をまたぐ）
    for z in range(50, 65):
        x = 40.0 + (z - 50) * (16.0 / 14.0)
        y0 = 40 if z < 54 else 39
        c.fine_box(round(x - 1.5), y0, z, round(x - 1.5) + 3, y0 + 3, z + 1, s, M_LEATHER)
    c.fine_box(46, 38, 56, 50, 40, 59, s, M_IRON, bias=0.12)


# ---------------------------------------------------------------------------
# 造形: 腕（上腕骨・肘・橈骨/尺骨の隙間・革ブレーサー・骨の手）＋左肩の非対称な錆鉄肩当て
# ---------------------------------------------------------------------------
def _sculpt_arm_bones(c: BlockCanvas, side: str):
    up, fore = f"UpperArm_{side}", f"Forearm_{side}"
    # 上腕骨頭（肩甲帯と重なる分は Spine 優先）
    _box(c, side, 33, 45, 57, 38, 51, 63, up, M_BONE, bias=0.06, overwrite=False)
    for iz in range(50, 58):
        t = (57 - iz) / 7.0
        cx = 34.5 - 5.0 * t
        x0 = int(math.floor(cx - 2.0 + 0.5))
        _box(c, side, x0, 46, iz, x0 + 4, 50, iz + 1, up, M_BONE)
    _box(c, side, 25, 45, 48, 32, 51, 51, up, M_BONE, bias=0.06)

    # 前腕: 肘関節ブロック＋橈骨（前）・尺骨（後）の2本骨＋革ブレーサー
    _box(c, side, 25, 44, 46, 31, 51, 48, fore, M_BONE)
    for iz in range(42, 46):
        t = (45 - iz) / 3.0
        x0 = int(math.floor(27.0 - 1.5 * t - 1.0 + 0.5))
        _box(c, side, x0, 44, iz, x0 + 3, 46, iz + 1, fore, M_BONE)
        _box(c, side, x0, 49, iz, x0 + 3, 51, iz + 1, fore, M_BONE, bias=-0.04)
    _box(c, side, 22, 43, 39, 29, 52, 42, fore, M_LEATHER)
    _chamfer_xy(c, side, 22, 43, 39, 29, 52, 42, fore)
    _paint(c, side, 22, 43, 40, 29, 52, 41, fore, FIXED_ID["lea_s"])
    _paint(c, side, 24, 43, 41, 26, 44, 42, fore, FIXED_ID["iron_l"])


def _sculpt_right_hand(c: BlockCanvas):
    """槍の柄を握る骨の右手（柄が通る x=22..24 / y=41..44 の溝を空けて指を巻き付ける）。"""
    h = "Hand_R"
    c.fine_box(22, 44, 35, 27, 50, 39, h, M_BONE)
    c.fine_box(21, 40, 32, 27, 42, 38, h, M_BONE, bias=0.06)
    c.carve_fine(21, 40, 34, 27, 41, 35, h)
    c.carve_fine(21, 40, 36, 27, 41, 37, h)
    c.fine_box(20, 41, 32, 22, 45, 38, h, M_BONE)
    c.fine_box(25, 41, 32, 27, 44, 38, h, M_BONE)
    c.fine_box(25, 40, 38, 28, 43, 40, h, M_BONE, bias=0.08)


def _sculpt_left_hand(c: BlockCanvas):
    """盾の握りを掴む骨の左拳。"""
    h = "Hand_L"
    c.fine_box(69, 44, 35, 74, 50, 39, h, M_BONE)
    c.fine_box(69, 41, 32, 75, 44, 38, h, M_BONE, bias=0.06)
    c.carve_fine(69, 41, 34, 75, 42, 35, h)
    c.carve_fine(69, 41, 36, 75, 42, 37, h)
    c.fine_box(68, 41, 37, 71, 44, 40, h, M_BONE, bias=0.08)


def _sculpt_arms(c: BlockCanvas):
    for side in ("R", "L"):
        _sculpt_arm_bones(c, side)
    _sculpt_right_hand(c)
    _sculpt_left_hand(c)

    # 右上腕に結んだ暗真紅のぼろ布（色の呼応＋左右非対称）
    c.fine_box(29, 45, 53, 36, 51, 55, "UpperArm_R", M_CRIMSON, bias=0.04)
    c.fine_box(28, 47, 51, 30, 49, 53, "UpperArm_R", M_CRIMSON, bias=-0.06, overwrite=False)
    c.fine_box(27, 50, 49, 29, 52, 54, "UpperArm_R", M_CRIMSON, bias=-0.10, overwrite=False)

    # 左肩だけの錆びた古代鉄の肩当て（3枚の段板＋巻き縁＋鋲）
    u = "UpperArm_L"
    for x0, y0, z0, x1, y1, z1 in (
        (57, 42, 63, 67, 54, 67),
        (59, 41, 60, 69, 55, 64),
        (62, 41, 57, 71, 55, 61),
    ):
        c.fine_box(x0, y0, z0, x1, y1, z1, u, M_IRON, overwrite=False)
        for cx0, cx1 in ((x1 - 1, x1),):
            for cy0, cy1 in ((y0, y0 + 1), (y1 - 1, y1)):
                c.carve_fine(cx0, cy0, z0, cx1, cy1, z1, u)
        c.paint_fine(x0, y0, z0, x1, y1, z0 + 1, u, FIXED_ID["iron_s"])
    c.fine_box(58, 47, 67, 66, 49, 68, u, M_IRON, bias=0.14, overwrite=False)
    for rx, ry, rz in ((64, 42, 62), (67, 41, 59), (61, 42, 65), (64, 54, 62), (67, 54, 59)):
        c.paint_fine(rx, ry, rz, rx + 1, ry + 1, rz + 1, u, FIXED_ID["iron_l"])


# ---------------------------------------------------------------------------
# 造形: 頭蓋骨（深い眼窩＋眼光・鼻腔・上歯列・頬骨・ひび）＋錆鉄兜＋真紅の馬毛飾り
# ---------------------------------------------------------------------------
TEETH_GAPS_X = (43, 46, 49, 52)


def _sculpt_skull_and_helm(c: BlockCanvas):
    hd = "Head"
    # 頭蓋の土台（頭蓋底）＋脳頭蓋（縦4辺を 2 vox 面取り）
    c.fine_box(37, 44, 70, 59, 58, 72, hd, M_BONE)
    c.fine_box(35, 41, 72, 61, 58, 90, hd, M_BONE)
    _chamfer_xy(c, "R", 35, 41, 72, 61, 58, 90, hd, k=2)
    # 張り出した眉弓（前面 y=40）
    c.fine_box(36, 40, 80, 60, 41, 86, hd, M_BONE, bias=0.10)
    # 上顎（吻部）＋頬骨
    c.fine_box(41, 41, 67, 55, 48, 72, hd, M_BONE)
    c.fine_box(35, 41, 71, 40, 46, 76, hd, M_BONE, bias=0.08)
    c.fine_box(56, 41, 71, 61, 46, 76, hd, M_BONE, bias=0.08)
    # 上歯列（歯間を 1 vox 彫り込んで奥を闇色に）
    c.paint_fine(41, 41, 67, 55, 42, 70, hd, M_BONE, bias=0.12)
    for gx in TEETH_GAPS_X:
        c.carve_fine(gx, 41, 67, gx + 1, 42, 70, hd)
        c.paint_fine(gx, 42, 67, gx + 1, 43, 70, hd, FIXED_ID["void"])

    # 鼻腔（上が尖った洋梨形）
    c.carve_fine(46, 40, 72, 50, 44, 75, hd)
    c.carve_fine(47, 40, 75, 49, 44, 76, hd)
    c.paint_fine(46, 44, 72, 50, 45, 76, hd, FIXED_ID["void"])

    # 深い眼窩（4 vox 掘り込み・角丸・怒り眉の斜め上縁）＋奥の闇＋ピンプリック眼光
    for side in ("R", "L"):
        x0, x1 = _mx(side, 37, 45)
        _carve(c, side, 37, 40, 75, 45, 44, 82, hd)
        _box(c, side, 37, 40, 75, 38, 44, 76, hd, M_BONE)
        _box(c, side, 44, 40, 75, 45, 44, 76, hd, M_BONE)
        _box(c, side, 37, 40, 81, 38, 44, 82, hd, M_BONE)
        _box(c, side, 42, 40, 81, 45, 44, 82, hd, M_BONE, bias=0.06)
        _box(c, side, 44, 40, 80, 45, 44, 81, hd, M_BONE, bias=0.06)
        c.paint_fine(x0 - 1, 42, 74, x1 + 1, 44, 83, hd, FIXED_ID["void_d"])
        c.paint_fine(x0, 44, 75, x1, 45, 82, hd, FIXED_ID["void"])
        # 紫の光輪＋シアンの芯＋白い一点（奥壁から 1〜2 vox 浮かせて斜めからも見える）
        _paint(c, side, 39, 44, 76, 43, 45, 80, hd, FIXED_ID["glow_v"])
        _paint(c, side, 40, 44, 77, 42, 45, 79, hd, FIXED_ID["glow_c"])
        _box(c, side, 40, 43, 77, 42, 44, 79, hd, FIXED_ID["glow_c"])
        _box(c, side, 40, 42, 78, 41, 43, 79, hd, FIXED_ID["glow_w"])

    # 側頭部: 頬骨弓＋耳孔（真横シルエットの平板さを崩す）＋側頭線
    for side in ("R", "L"):
        _box(c, side, 34, 46, 72, 35, 49, 74, hd, M_BONE, bias=0.08)
        _carve(c, side, 35, 49, 73, 37, 51, 75, hd)
        _paint(c, side, 37, 49, 73, 38, 51, 75, hd, FIXED_ID["void"])
        _paint(c, side, 35, 44, 82, 36, 56, 83, hd, M_BONE, bias=-0.22)

    # 額から左眼窩へ走るひび
    for x, z in ((52, 86), (53, 85), (53, 84), (54, 83), (54, 82), (55, 81)):
        c.paint_fine(x, 40, z, x + 1, 42, z + 1, hd, FIXED_ID["bone_s"])

    # 錆びた古代鉄兜: 張り出したつば（z=85..88）＋3段の鉢＋鋲＋欠け
    c.fine_box(32, 37, 85, 64, 61, 88, hd, M_IRON)
    _chamfer_xy(c, "R", 32, 37, 85, 64, 61, 88, hd, k=2)
    c.paint_fine(32, 37, 85, 64, 61, 86, hd, FIXED_ID["iron_s"])
    for x0, y0, z0, x1, y1, z1, k in (
        (34, 39, 88, 62, 59, 92, 2),
        (36, 41, 92, 60, 57, 95, 2),
        (39, 44, 95, 57, 54, 97, 1),
    ):
        c.fine_box(x0, y0, z0, x1, y1, z1, hd, M_IRON, bias=0.04 * k)
        _chamfer_xy(c, "R", x0, y0, z0, x1, y1, z1, hd, k=k)
    c.paint_fine(34, 39, 88, 62, 59, 89, hd, FIXED_ID["iron_s"])
    for rx in (38, 43, 52, 57):
        c.paint_fine(rx, 39, 90, rx + 1, 40, 91, hd, FIXED_ID["iron_l"])
    c.carve_fine(55, 37, 86, 58, 39, 88, hd)
    c.carve_fine(56, 39, 87, 57, 40, 88, hd)

    # 鉄の鶏冠＋暗真紅の馬毛飾り（頭頂から背へ垂れる）
    c.fine_box(47, 42, 97, 49, 57, 99, hd, M_IRON, bias=0.12)
    for yy in range(42, 58):
        ztop = int(round(100 + 3.5 * math.sin(math.pi * (yy - 42) / 18.0)))
        c.fine_box(46, yy, 99, 50, yy + 1, ztop, hd, M_CRIMSON, bias=0.04 if yy % 3 else -0.06)
    for zz in range(86, 101):
        yb = 58 + int(round(3.0 * (1.0 - (zz - 86) / 15.0)))
        c.fine_box(46, 56, zz, 50, yb + 1, zz + 1, hd, M_CRIMSON, bias=-0.04)
    for x in (46, 48):
        c.carve_fine(x, 56, 86, x + 1, 62, 88, hd)


def _sculpt_jaw(c: BlockCanvas):
    """独立した下顎（U 字の下顎体＋下歯列＋顎関節へ上がる下顎枝）。中央は頸椎が通る中空。"""
    j = "Jaw"
    c.fine_box(40, 41, 61, 56, 45, 66, j, M_BONE)
    c.fine_box(44, 41, 60, 52, 44, 62, j, M_BONE, bias=0.06)
    c.fine_box(40, 41, 62, 43, 53, 66, j, M_BONE)
    c.fine_box(53, 41, 62, 56, 53, 66, j, M_BONE)
    c.fine_box(40, 48, 64, 43, 53, 70, j, M_BONE, bias=-0.04)
    c.fine_box(53, 48, 64, 56, 53, 70, j, M_BONE, bias=-0.04)
    c.carve_fine(40, 41, 61, 41, 42, 66, j)
    c.carve_fine(55, 41, 61, 56, 42, 66, j)
    # 下歯列
    c.fine_box(41, 41, 66, 55, 44, 67, j, M_BONE, bias=0.12)
    for gx in TEETH_GAPS_X:
        c.carve_fine(gx, 41, 66, gx + 1, 42, 67, j)


# ---------------------------------------------------------------------------
# 造形: 背中の破れマント（Cape）
# ---------------------------------------------------------------------------
CAPE_JAG = (0, 3, 1, 5, 2, 0, 4, 1, 6, 2, 0, 3, 5, 1, 2, 4, 0, 3, 1, 5, 2, 0, 3, 1, 4, 2, 0)


def _sculpt_cape(c: BlockCanvas):
    cp = "Cape"
    c.fine_box(39, 54, 60, 57, 57, 66, cp, M_CRIMSON, bias=0.04, overwrite=False)
    c.fine_box(38, 53, 63, 41, 56, 66, cp, M_IRON, bias=0.10, overwrite=False)
    for iz in range(19, 61):
        t = (60 - iz) / 41.0
        hw = 9.5 + 3.5 * t
        base_y = 55 + int(round(3.0 * t))
        for x in range(int(round(48 - hw)), int(round(48 + hw))):
            if iz < 19 + CAPE_JAG[x % len(CAPE_JAG)]:
                continue
            fold = 1 if (x // 3) % 2 else 0
            bias = -0.07 if fold else 0.05
            c.fine_box(x, base_y + fold, iz, x + 1, base_y + fold + 2, iz + 1, cp, M_CRIMSON, bias=bias, overwrite=False)
    # 裂け穴
    for x0, z0, x1, z1 in ((43, 30, 45, 32), (52, 37, 53, 39), (49, 25, 51, 26)):
        c.carve_fine(x0, 50, z0, x1, 64, z1, cp)


# ---------------------------------------------------------------------------
# 造形: 長柄の戦槍ハルバード（Spear_R）
# ---------------------------------------------------------------------------
def _spear_p(t: float) -> np.ndarray:
    return SPEAR_H + SPEAR_AXIS * t


def _sculpt_spear(c: BlockCanvas):
    sp = "Spear_R"
    P = _spear_p
    # 暗色木柄（握りの指の溝を通って上下へ）＋鉄輪
    _segment(c, P(-14.0), P(48.0), 1.55, sp, M_WOOD)
    _segment(c, P(-6.0), P(1.5), 1.85, sp, M_LEATHER, mode="own")
    for t in (-5.0, -2.0, 1.0):
        _segment(c, P(t - 0.4), P(t + 0.4), 1.85, sp, FIXED_ID["lea_s"], mode="own")
    for t in (-10.0, 22.0):
        _segment(c, P(t - 0.8), P(t + 0.8), 2.05, sp, M_IRON, bias=0.08, mode="own")
    # 石突き（鉄のフェルール＋短い突起）
    _segment(c, P(-15.2), P(-12.8), 2.05, sp, M_IRON, mode="own")
    _segment(c, P(-17.2), P(-15.0), 1.35, sp, M_IRON, mode="own")
    _segment(c, P(SPEAR_BUTT_T), P(-16.8), 0.85, sp, FIXED_ID["steel_l"], mode="own")
    # 真紅の房（結び紐＋6本の房糸が広がる）
    _segment(c, P(44.0), P(46.6), 2.3, sp, M_CRIMSON, bias=0.06, mode="own")
    for k in range(6):
        ang = math.radians(15 + 60 * k)
        d = math.cos(ang) * SPEAR_LAT + math.sin(ang) * SPEAR_FLAT
        _segment(c, P(45.0) + d * 2.0, P(36.0) + d * 3.4, 1.0, sp, M_CRIMSON, bias=-0.02 * (k % 3))
        _segment(c, P(36.5) + d * 3.3, P(34.5) + d * 3.6, 0.95, sp, FIXED_ID["crim_l"])
    # 真鍮の柄輪＋鋼のソケット
    _segment(c, P(47.0), P(49.0), 2.4, sp, M_BRASS, bias=0.10, mode="own")
    _segment(c, P(49.0), P(66.0), 2.0, sp, M_STEEL, mode="own")

    # 斧刃（-X 側・下へ伸びる髭付きの弧刃）＋三日月の透かし
    sl, u, v, w = _local_grid(c, P(57.0), SPEAR_LAT, SPEAR_AXIS, SPEAR_FLAT, 16.0)
    q = -u
    t = 57.0 + v
    q_out = 10.5 - 4.0 * ((t - 58.0) / 8.0) ** 2
    t_lo = 53.0 - np.maximum(q - 1.2, 0.0) * 0.8
    t_hi = 63.0 + np.maximum(q - 1.2, 0.0) * 0.45
    thick = np.where(q < 5.0, 1.05, 0.72)
    axe = (q >= 1.2) & (q <= q_out) & (t >= t_lo) & (t <= t_hi) & (np.abs(w) <= thick)
    hole = ((q - 6.2) ** 2 + (t - 58.0) ** 2 <= 1.6 ** 2)
    axe &= ~hole
    edge = axe & (q > q_out - 1.4)
    _apply(c, sl, axe & ~edge, sp, M_IRON, bias=-0.02)
    _apply(c, sl, edge, sp, FIXED_ID["steel_h"])
    # 背鉤（+X 側の短い鉤爪）
    q2 = u
    tc = 58.0 - 0.3 * (q2 - 1.2)
    spike = (q2 >= 1.2) & (q2 <= 7.0) & (np.abs(t - tc) <= 2.4 * (1.0 - (q2 - 1.2) / 5.8) + 0.35) & (np.abs(w) <= 0.9)
    _apply(c, sl, spike & (q2 < 5.2), sp, M_IRON, bias=0.04)
    _apply(c, sl, spike & (q2 >= 5.2), sp, FIXED_ID["steel_l"])

    # 光る木葉形の穂先（鎬筋＋刃縁の輝き）
    sl, u, v, w = _local_grid(c, P(77.0), SPEAR_LAT, SPEAR_AXIS, SPEAR_FLAT, 15.0)
    t = 77.0 + v
    uu = (t - 64.0) / (SPEAR_TIP_T - 64.0)
    wid = np.where(
        uu < 0.10, 1.7,
        np.where(uu < 0.36, 1.7 + 2.9 * (uu - 0.10) / 0.26, 4.6 * np.clip(1.0 - (uu - 0.36) / 0.64, 0.0, 1.0) ** 0.85 + 0.3),
    )
    au = np.abs(u)
    thick = np.where(au < 0.9, 1.15, 0.7)
    head = (uu >= 0.0) & (uu <= 1.0) & (au <= wid) & (np.abs(w) <= thick)
    edge = head & (au > wid - 1.0) & (uu > 0.10)
    ridge = head & (au < 0.9) & ~edge
    _apply(c, sl, head & ~edge & ~ridge, sp, M_STEEL, mode="own")
    _apply(c, sl, ridge, sp, FIXED_ID["steel_l"], mode="own")
    _apply(c, sl, edge, sp, FIXED_ID["steel_h"], mode="own")


# ---------------------------------------------------------------------------
# 造形: 風化した鉄のバックラー（Shield_L）
# ---------------------------------------------------------------------------
def _sculpt_shield(c: BlockCanvas):
    sh = "Shield_L"
    sl, sn, sh_, su = _local_grid(c, SHIELD_C, SHIELD_N, SHIELD_H, SHIELD_UP, 13.0)
    r = np.sqrt(sh_ * sh_ + su * su)
    dome = 0.6 + 1.0 * np.clip(1.0 - (r / SHIELD_R) ** 2, 0.0, 1.0)
    body = (r <= SHIELD_R) & (sn >= -1.1) & (sn <= dome)
    rim = (r >= 8.3) & (r <= 9.9) & (sn >= -1.3) & (sn <= 1.5)
    band = body & (r >= 4.3) & (r <= 5.7)
    boss = (r <= 3.3) & (sn >= -1.1) & (sn <= 1.6 + 0.85 * np.sqrt(np.clip(3.3 ** 2 - r * r, 0.0, None)))
    rivet = np.zeros_like(body)
    for k in range(8):
        ang = math.radians(22.5 + 45.0 * k)
        rh, ru = 7.0 * math.cos(ang), 7.0 * math.sin(ang)
        rivet |= ((sh_ - rh) ** 2 + (su - ru) ** 2 <= 0.9 ** 2) & (sn >= -1.1) & (sn <= 1.75)
    _apply(c, sl, body & ~band, sh, M_IRON)
    _apply(c, sl, band, sh, M_CRIMSON, bias=-0.06)
    _apply(c, sl, rim, sh, M_IRON, bias=-0.14, mode="own")
    _apply(c, sl, boss, sh, M_STEEL, bias=0.08, mode="own")
    _apply(c, sl, rivet, sh, FIXED_ID["iron_l"], mode="own")
    # 握り（左拳の外面に触れる革グリップ→盾裏中央へ伸びる支柱）
    c.fine_box(75, 42, 33, 78, 46, 39, sh, M_LEATHER, overwrite=False)
    _segment(c, (76.5, 44.0, 36.0), SHIELD_C - SHIELD_N * 0.3, 2.0, sh, M_LEATHER)


# ---------------------------------------------------------------------------
# 風化（錆・色褪せ・骨の汚れ）
# ---------------------------------------------------------------------------
def _weather(c: BlockCanvas):
    rng = np.random.default_rng(1337)
    noise = _box_blur_3d(rng.random(c.shape).astype(np.float32), passes=3)
    noise = (noise - noise.min()) / max(float(noise.max() - noise.min()), 1e-6)
    iron = c.mat == M_IRON
    if np.any(iron):
        thr = np.percentile(noise[iron], 70)
        c.mat[iron & (noise > thr)] = M_RUST
    # 盾の真紅帯は剥げて鉄地が覗く
    sid = c.part_id["Shield_L"]
    chip = (c.owner == sid) & (c.mat == M_CRIMSON) & (noise > np.percentile(noise[(c.owner == sid)], 70))
    c.mat[chip] = M_IRON
    centered = noise - 0.5
    for mat_id, amp in ((M_BONE, 0.22), (M_CRIMSON, 0.30), (M_LEATHER, 0.20), (M_RUST, 0.30)):
        m = c.mat == mat_id
        c.shade_bias[m] += centered[m] * amp


def build_skeleton_spear_canvas() -> BlockCanvas:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_legs(c)
    _sculpt_pelvis(c)
    _sculpt_spine(c)
    _sculpt_arms(c)
    _sculpt_skull_and_helm(c)
    _sculpt_jaw(c)
    _sculpt_cape(c)
    _sculpt_spear(c)
    _sculpt_shield(c)
    _weather(c)
    return c


def build_skeleton_spear_parts(palette_index: dict = INDEX, report: dict | None = None) -> dict[str, np.ndarray]:
    c = build_skeleton_spear_canvas()
    before = {n: int(np.count_nonzero(c.owner == c.part_id[n])) for n in PART_NAMES}
    c.enforce_clean_components()
    after = {n: int(np.count_nonzero(c.owner == c.part_id[n])) for n in PART_NAMES}
    dropped = {n: before[n] - after[n] for n in PART_NAMES if before[n] != after[n]}
    if report is not None:
        report["voxels"] = after
        report["dropped_islands"] = dropped
    # 造形ミス（意図した細部が孤立して消える）を検出するゲート
    bad = {n: d for n, d in dropped.items() if d > 12}
    if bad:
        raise ValueError(f"孤立片として大量に削除されたパーツがあります（造形の連結ミス）: {bad}")
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0).astype(np.uint8) for name in PART_NAMES}


# ---------------------------------------------------------------------------
# アニメーション: 回転ユーティリティ（脚 IK・武器エイム）
# ---------------------------------------------------------------------------
def _q(e) -> np.ndarray:
    return np.array(euler_xyz_to_quat(*e), dtype=float)


def _qmat(q) -> np.ndarray:
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _mat_to_euler_candidates(R: np.ndarray):
    """R = Rz(c)·Ry(b)·Rx(a)（euler_xyz_to_quat の規約）の2解を度で返す。"""
    b = math.degrees(math.asin(max(-1.0, min(1.0, -R[2, 0]))))
    a = math.degrees(math.atan2(R[2, 1], R[2, 2]))
    cc = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    return [(a, b, cc), (a + 180.0, 180.0 - b, cc + 180.0)]


def _closest_euler(R: np.ndarray, prev):
    best, best_d = None, None
    for cand in _mat_to_euler_candidates(R):
        e = []
        for v, p in zip(cand, prev):
            v = v + 360.0 * round((p - v) / 360.0)
            e.append(v)
        d = sum((v - p) ** 2 for v, p in zip(e, prev))
        if best is None or d < best_d:
            best, best_d = e, d
    return [round(v, 3) for v in best]


def _frame(primary, secondary):
    """primary を第2軸、secondary を第1軸方向へ直交化した正規直交フレーム [ex, ey, ez]。"""
    a = np.asarray(primary, dtype=float)
    a /= np.linalg.norm(a)
    s = np.asarray(secondary, dtype=float)
    s = s - a * float(s @ a)
    s /= np.linalg.norm(s)
    return np.column_stack((s, a, np.cross(s, a)))


SPEAR_CHAIN = ("Pelvis", "Spine", "UpperArm_R", "Forearm_R", "Hand_R")
SHIELD_CHAIN = ("Pelvis", "Spine", "UpperArm_L", "Forearm_L", "Hand_L")
SPEAR_REST_FRAME = _frame(SPEAR_AXIS, SPEAR_LAT)
SHIELD_REST_FRAME = _frame(SHIELD_UP, SHIELD_N)


def _aim_local_euler(pose: dict, chain, rest_frame, primary, secondary, prev):
    qw = np.array([0.0, 0.0, 0.0, 1.0])
    for bone in chain:
        qw = quat_mul(qw, _q(pose.get(bone, {}).get("euler", (0, 0, 0))))
    Rp = _qmat(qw)
    Rw = _frame(primary, secondary) @ rest_frame.T
    return _closest_euler(Rp.T @ Rw, prev)


def _leg_ik(pose: dict, side: str, foot_dy: float, lift: float, toe: float = 0.0):
    """骨盤姿勢から足首目標（静止位置 +dy, +lift）へ届く Thigh/Shin/Foot の X 回転を解く（足裏水平）。"""
    pel = pose.get("Pelvis", {})
    pe = pel.get("euler", (0, 0, 0))
    po = np.array(pel.get("offset", (0, 0, 0)), dtype=float)
    hip_rest = PIVOT[f"Thigh_{side}"]
    hip = PIVOT["Pelvis"] + po + _qmat(_q(pe)) @ (hip_rest - PIVOT["Pelvis"])
    # 足を傾けたとき（踵着地・爪先離地）に踵/爪先が床へ沈まないよう足首を持ち上げる
    tr = math.radians(toe)
    lowest = min(yc * math.sin(tr) - 10.0 * math.cos(tr) for yc in (8.0, -11.0))
    target = np.array([hip_rest[0], 48.0 + foot_dy, 10.0 + lift + max(0.0, -10.0 - lowest)])
    vy, vz = target[1] - hip[1], target[2] - hip[2]
    L = 13.0
    D = min(math.hypot(vy, vz), 2 * L - 0.05)
    phi = math.degrees(math.atan2(vy, -vz))
    alpha = math.degrees(math.acos(D / (2 * L)))
    th1, th2 = phi - alpha, phi + alpha
    return (
        [round(th1 - pe[0], 3), 0.0, 0.0],
        [round(2 * alpha, 3), 0.0, 0.0],
        [round(-th2 + toe, 3), 0.0, 0.0],
    )


def _norm(v):
    v = np.asarray(v, dtype=float)
    return (v / np.linalg.norm(v)).tolist()


def _sweep_lat(d):
    """薙ぎ払い（上から見て反時計回り）で斧刃が進行方向を向く横軸。"""
    return [d[1], -d[0], 0.0]


def _resolve_keyframes(keyframes: list[dict]) -> dict[str, list[dict]]:
    """ポーズ列（脚 IK・槍/盾エイム指定込み）をボーン別キー列へ展開する。"""
    bones = set()
    resolved = []
    prev_spear, prev_shield = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    for kf in keyframes:
        pose = {b: dict(v) for b, v in kf["pose"].items()}
        legs = kf.get("legs")
        if legs:
            for side in ("L", "R"):
                dy, lift, *rest = legs[side]
                th, sh, ft = _leg_ik(pose, side, dy, lift, rest[0] if rest else 0.0)
                pose[f"Thigh_{side}"] = {"euler": th}
                pose[f"Shin_{side}"] = {"euler": sh}
                pose[f"Foot_{side}"] = {"euler": ft}
        if "spear" in kf:
            d, lat = kf["spear"]
            prev_spear = _aim_local_euler(pose, SPEAR_CHAIN, SPEAR_REST_FRAME, d, lat, prev_spear)
            pose["Spear_R"] = {"euler": prev_spear}
        if "shield" in kf:
            n, up = kf["shield"]
            prev_shield = _aim_local_euler(pose, SHIELD_CHAIN, SHIELD_REST_FRAME, up, n, prev_shield)
            pose["Shield_L"] = {"euler": prev_shield}
        bones |= set(pose)
        resolved.append((kf, pose))
    tracks = {}
    for bone in sorted(bones):
        keys = []
        for kf, pose in resolved:
            k = {"frame": kf["frame"], "euler": list(pose.get(bone, {}).get("euler", (0, 0, 0)))}
            off = pose.get(bone, {}).get("offset")
            if off is not None or bone == "Pelvis":
                k["offset"] = list(off if off is not None else (0, 0, 0))
            if "ease" in kf:
                k["ease"] = kf["ease"]
            keys.append(k)
        tracks[bone] = keys
    return tracks


# ---------------------------------------------------------------------------
# アニメーション: 5クリップ定義（24fps）
# ---------------------------------------------------------------------------
def _idle_pose(breath: float = 0.0) -> dict:
    """槍を前へ傾けて構える威圧的な戦闘待機（左足前・半身・膝を緩める）。"""
    b = breath
    return {
        "Pelvis": {"euler": [4.0 + 1.0 * b, 0.0, -8.0], "offset": [0.0, 0.0, -1.5 - 0.8 * b]},
        "Spine": {"euler": [5.0 + 2.0 * b, 1.0 * b, -4.0]},
        "Head": {"euler": [-8.0 + 1.5 * b, 0.0, 11.0 - 1.0 * b]},
        "Cape": {"euler": [3.0 + 2.0 * b, 0.0, 1.5 * b]},
        "UpperArm_R": {"euler": [-16.0 - 2.0 * b, 0.0, -6.0]},
        "Forearm_R": {"euler": [-50.0 - 3.0 * b, 0.0, 0.0]},
        "UpperArm_L": {"euler": [-28.0 - 2.0 * b, 0.0, -14.0]},
        "Forearm_L": {"euler": [-46.0 - 2.0 * b, 0.0, 0.0]},
    }


def _idle_kf(frame, breath=0.0, ease=None, pitch=56.0):
    kf = {
        "frame": frame,
        "pose": _idle_pose(breath),
        "legs": {"L": (-5.0, 0.0), "R": (4.0, 0.0)},
        "spear": (_norm([-0.06, -math.sin(math.radians(pitch)), math.cos(math.radians(pitch))]), [1.0, 0.0, 0.0]),
        "shield": (_norm([0.42, -0.9, 0.0]), [0.0, 0.0, 1.0]),
    }
    if ease:
        kf["ease"] = ease
    return kf


def _jaw_track(frames, events):
    """顎のカタカタ（events: [(frame, deg), ...]）を snap/smooth で鳴らす。"""
    keys = [{"frame": 0, "euler": [0.0, 0.0, 0.0]}]
    for f, deg in events:
        keys.append({"frame": f, "euler": [deg, 0.0, 0.0], "ease": "snap" if deg else "smooth"})
    if keys[-1]["frame"] != frames:
        keys.append({"frame": frames, "euler": [0.0, 0.0, 0.0]})
    return keys


def build_animation_config() -> dict:
    clips = {}

    # 1) Idle（48f loop）: 骨の揺らぎ＋顎のカタカタ
    idle = _resolve_keyframes([
        _idle_kf(0, 0.0),
        _idle_kf(24, 1.0, pitch=58.0),
        _idle_kf(48, 0.0),
    ])
    idle["Jaw"] = _jaw_track(48, [(4, 7.0), (7, 0.0), (10, 5.0), (13, 0.0), (30, 6.0), (33, 0.0), (36, 3.0), (39, 0.0)])
    clips["Idle"] = {"frames": 48, "loop": True, "peak": 24, "bones": idle}

    # 2) Walk（24f loop）: 槍を前へ傾けたまま行進する不死の槍兵
    # 左足の接地サイクル（dy, lift, toe）: 踵着地 → 立脚 → 爪先離地 → 遊脚。右足は 12f ずらす
    foot_cycle = {
        0: (-7.0, 0.0, -8.0), 3: (-4.0, 0.0, -2.0), 6: (0.0, 0.0, 0.0), 9: (4.0, 0.0, 4.0),
        12: (7.0, 0.0, 14.0), 15: (3.0, 3.5, 6.0), 18: (-2.0, 4.0, -4.0), 21: (-6.0, 1.5, -8.0),
    }
    pelvis_bob = {0: -1.4, 3: -1.0, 6: -0.1, 9: -0.6, 12: -1.4, 15: -1.0, 18: -0.1, 21: -0.6}
    walk_kfs = []
    for f in range(0, 25, 3):
        ph = f / 12.0
        s = math.sin(math.pi * ph)        # 左右の重心
        bob = pelvis_bob[f % 24]
        pitch = 44.0 + 4.0 * math.cos(math.pi * ph)
        walk_kfs.append({
            "frame": f,
            "legs": {"L": foot_cycle[f % 24], "R": foot_cycle[(f + 12) % 24]},
            "pose": {
                "Pelvis": {"euler": [5.0, -2.0 * math.cos(math.pi * ph), -6.0 * math.cos(math.pi * ph)], "offset": [0.0, 0.0, bob]},
                "Spine": {"euler": [5.0, 1.5 * math.cos(math.pi * ph), 7.0 * math.cos(math.pi * ph)]},
                "Head": {"euler": [-6.0, 0.0, -3.0 * math.cos(math.pi * ph)]},
                "Cape": {"euler": [11.0 + 3.0 * abs(s), 0.0, 4.0 * math.cos(math.pi * ph)]},
                "UpperArm_R": {"euler": [-20.0 - 5.0 * math.cos(math.pi * ph), 0.0, -6.0]},
                "Forearm_R": {"euler": [-44.0, 0.0, 0.0]},
                "UpperArm_L": {"euler": [-26.0 + 8.0 * math.cos(math.pi * ph), 0.0, -12.0]},
                "Forearm_L": {"euler": [-42.0, 0.0, 0.0]},
            },
            "spear": (_norm([-0.05, -math.sin(math.radians(pitch)), math.cos(math.radians(pitch))]), [1.0, 0.0, 0.0]),
            "shield": (_norm([0.45, -0.89, 0.0]), [0.0, 0.0, 1.0]),
        })
    walk = _resolve_keyframes(walk_kfs)
    walk["Jaw"] = _jaw_track(24, [(2, 6.0), (5, 0.0), (14, 6.0), (17, 0.0)])
    clips["Walk"] = {"frames": 24, "loop": True, "peak": 6, "bones": walk}

    # 3) SpearThrust（40f）: 胴と槍を大きく引き絞る溜め → 爆発的な水平突き → ピタッと静止 → 復帰
    coil_pose = {
        "Pelvis": {"euler": [6.0, 0.0, -24.0], "offset": [0.0, 4.0, -3.0]},
        "Spine": {"euler": [2.0, 0.0, -22.0]},
        "Head": {"euler": [-4.0, 0.0, 40.0]},
        "Jaw": {"euler": [10.0, 0.0, 0.0]},
        "Cape": {"euler": [4.0, 0.0, -8.0]},
        "UpperArm_R": {"euler": [32.0, 0.0, -8.0]},
        "Forearm_R": {"euler": [-96.0, 0.0, 0.0]},
        "UpperArm_L": {"euler": [-52.0, 0.0, -24.0]},
        "Forearm_L": {"euler": [-48.0, 0.0, 0.0]},
    }
    strike_pose = {
        "Pelvis": {"euler": [12.0, 0.0, 12.0], "offset": [0.0, -9.0, -4.5]},
        "Spine": {"euler": [8.0, 0.0, 16.0]},
        "Head": {"euler": [-16.0, 0.0, -26.0]},
        "Jaw": {"euler": [4.0, 0.0, 0.0]},
        "Cape": {"euler": [24.0, 0.0, 6.0]},
        "UpperArm_R": {"euler": [-80.0, 0.0, -4.0]},
        "Forearm_R": {"euler": [-8.0, 0.0, 0.0]},
        "UpperArm_L": {"euler": [8.0, 0.0, 18.0]},
        "Forearm_L": {"euler": [-34.0, 0.0, 0.0]},
    }
    hold_pose = json.loads(json.dumps(strike_pose))
    hold_pose["Pelvis"]["offset"] = [0.0, -8.4, -4.2]
    hold_pose["Cape"]["euler"] = [12.0, 0.0, 3.0]
    hold_pose["Jaw"]["euler"] = [9.0, 0.0, 0.0]
    fwd = [0.0, -1.0, 0.0]
    thrust = _resolve_keyframes([
        _idle_kf(0, 0.0),
        {"frame": 10, "pose": coil_pose, "legs": {"L": (-5.0, 0.0), "R": (4.0, 0.0)},
         "spear": (_norm([0.0, -1.0, 0.08]), [1.0, 0.0, 0.0]), "shield": (_norm([0.3, -0.95, 0.0]), [0, 0, 1]), "ease": "smooth"},
        {"frame": 12, "pose": coil_pose, "legs": {"L": (-6.0, 1.5), "R": (4.0, 0.0)},
         "spear": (_norm([0.0, -1.0, 0.08]), [1.0, 0.0, 0.0]), "shield": (_norm([0.3, -0.95, 0.0]), [0, 0, 1]), "ease": "linear"},
        {"frame": 15, "pose": strike_pose, "legs": {"L": (-17.0, 0.0), "R": (4.0, 0.0)},
         "spear": (fwd, [1.0, 0.0, 0.0]), "shield": (_norm([0.85, -0.5, 0.0]), [0, 0, 1]), "ease": "snap"},
        {"frame": 26, "pose": hold_pose, "legs": {"L": (-17.0, 0.0), "R": (4.0, 0.0)},
         "spear": (fwd, [1.0, 0.0, 0.0]), "shield": (_norm([0.85, -0.5, 0.0]), [0, 0, 1]), "ease": "smooth"},
        _idle_kf(40, 0.0, ease="smooth"),
    ])
    clips["SpearThrust"] = {"frames": 40, "loop": False, "peak": 15, "bones": thrust}

    # 4) SpearSweep（44f）: 大きく右後方へ振りかぶる → 前方の弧を水平に薙ぐ斧刃 → 振り抜き
    def sweep_kf(frame, pel, spi, head, ua_r, fa_r, d, ua_l, fa_l, legs, ease, pel_off, cape, jaw):
        dn = _norm(d)
        return {
            "frame": frame,
            "pose": {
                "Pelvis": {"euler": pel, "offset": pel_off},
                "Spine": {"euler": spi},
                "Head": {"euler": head},
                "Jaw": {"euler": [jaw, 0.0, 0.0]},
                "Cape": {"euler": cape},
                "UpperArm_R": {"euler": ua_r},
                "Forearm_R": {"euler": fa_r},
                "UpperArm_L": {"euler": ua_l},
                "Forearm_L": {"euler": fa_l},
            },
            "legs": legs,
            "spear": (dn, _sweep_lat(dn)),
            "shield": (_norm([0.5, -0.86, 0.0]), [0.0, 0.0, 1.0]),
            "ease": ease,
        }

    st = {"L": (-6.0, 0.0), "R": (5.0, 0.0)}
    lunge = {"L": (-13.0, 0.0), "R": (5.0, 0.0)}
    sweep = _resolve_keyframes([
        _idle_kf(0, 0.0),
        # 振りかぶりの中間キー（穂先を右上へ持ち上げて通し、オイラー補間で床下をくぐらせない）
        sweep_kf(6, [4, 0, -18], [3, -2, -16], [-6, 0, 28], [-30, 30, -2], [-38, 0, 0], [-0.62, -0.2, 0.76],
                 [-36, 0, -13], [-43, 0, 0], st, "smooth", [0.0, 1.5, -2.3], [5, 0, -5], 4.0),
        sweep_kf(12, [4, 0, -30], [0, -4, -30], [-4, 0, 46], [-24, 58, 0], [-26, 0, 0], [-0.78, 0.55, 0.30],
                 [-44, 0, -12], [-40, 0, 0], st, "smooth", [0.0, 3.0, -3.0], [6, 0, -10], 8.0),
        sweep_kf(15, [5, 0, -14], [3, -2, -12], [-6, 0, 26], [-50, 40, 0], [-18, 0, 0], [-0.96, -0.22, 0.12],
                 [-40, 0, -8], [-40, 0, 0], st, "ease_in", [0.0, 1.0, -3.5], [8, 0, -4], 6.0),
        sweep_kf(19, [10, 0, 14], [8, 4, 18], [-12, 0, -22], [-82, 8, 0], [-6, 0, 0], [0.02, -1.0, -0.04],
                 [-10, 0, 10], [-36, 0, 0], lunge, "snap", [0.0, -5.0, -4.2], [10, 0, 12], 3.0),
        sweep_kf(23, [10, 0, 30], [8, 6, 30], [-10, 0, -36], [-72, -18, 18], [-10, 0, 0], [0.8, -0.56, -0.08],
                 [8, 0, 24], [-30, 0, 0], lunge, "ease_out", [0.0, -5.5, -4.4], [14, 0, 18], 10.0),
        sweep_kf(32, [9, 0, 28], [7, 5, 28], [-9, 0, -32], [-68, -16, 16], [-12, 0, 0], [0.78, -0.6, -0.06],
                 [6, 0, 20], [-32, 0, 0], lunge, "smooth", [0.0, -5.0, -4.0], [8, 0, 10], 4.0),
        _idle_kf(44, 0.0, ease="smooth"),
    ])
    clips["SpearSweep"] = {"frames": 44, "loop": False, "peak": 19, "bones": sweep}

    # 5) Guard（36f loop）: 腰を落として盾を前へ掲げ、槍を脇に抱え込む防御の構え
    def guard_kf(frame, b, ease=None):
        kf = {
            "frame": frame,
            "pose": {
                "Pelvis": {"euler": [9.0, 0.0, -10.0], "offset": [0.0, 1.0, -4.5 - 0.7 * b]},
                "Spine": {"euler": [10.0 + 1.5 * b, 0.0, -2.0]},
                "Head": {"euler": [-16.0 - 1.0 * b, 0.0, 8.0]},
                "Cape": {"euler": [4.0 + 1.5 * b, 0.0, 0.0]},
                "UpperArm_L": {"euler": [-74.0 - 2.0 * b, 0.0, -30.0]},
                "Forearm_L": {"euler": [-58.0, 0.0, 0.0]},
                "UpperArm_R": {"euler": [12.0, 0.0, -6.0]},
                "Forearm_R": {"euler": [-86.0 - 2.0 * b, 0.0, 0.0]},
            },
            "legs": {"L": (-7.0, 0.0), "R": (6.0, 0.0)},
            "spear": (_norm([0.04, -0.97, 0.20 + 0.02 * b]), [1.0, 0.0, 0.0]),
            "shield": (_norm([0.0, -1.0, 0.0]), [0.0, 0.0, 1.0]),
        }
        if ease:
            kf["ease"] = ease
        return kf

    guard = _resolve_keyframes([guard_kf(0, 0.0), guard_kf(18, 1.0), guard_kf(36, 0.0)])
    guard["Jaw"] = _jaw_track(36, [(8, 4.0), (11, 0.0), (26, 3.0), (29, 0.0)])
    clips["Guard"] = {"frames": 36, "loop": True, "peak": 12, "bones": guard}

    return {"schema_version": "1.0", "fps": 24, "clips": clips}


# ---------------------------------------------------------------------------
# 姿勢ゲート（FK で全フレームの剛体パーツを動かし、接地・突き方向・干渉を数値検証）
# ---------------------------------------------------------------------------
BODY_CORE = ("Pelvis", "Spine", "Head", "Jaw", "Thigh_L", "Shin_L", "Foot_L", "Thigh_R", "Shin_R", "Foot_R")


def _posed_points(pts: dict, wpos, wrot, name):
    R = _qmat(wrot[name])
    return wpos[name] + (pts[name] - PIVOT[name]) @ R.T


def _cells(p: np.ndarray) -> np.ndarray:
    ci = np.floor(p).astype(np.int64) + 512
    return (ci[:, 0] << 22) | (ci[:, 1] << 11) | ci[:, 2]


def spear_world_axis(clip, frame):
    wpos, wrot = evaluate_fk(BONES, clip, frame)
    R = _qmat(wrot["Spear_R"])
    tip = wpos["Spear_R"] + R @ (_spear_p(SPEAR_TIP_T) - PIVOT["Spear_R"])
    butt = wpos["Spear_R"] + R @ (_spear_p(SPEAR_BUTT_T) - PIVOT["Spear_R"])
    return R @ SPEAR_AXIS, tip, butt


def run_pose_gates(parts: dict, clips: dict) -> dict:
    pts = {n: np.argwhere(g > 0).astype(float) + 0.5 for n, g in parts.items()}
    report = {}
    for cname, clip in clips.items():
        frames = len(next(iter(clip["bones"].values())))
        foot_min, foot_max_planted, spear_min = 1e9, -1e9, 1e9
        spear_hits, shield_hits, arm_hits = 0, 0, 0
        for f in range(frames):
            wpos, wrot = evaluate_fk(BONES, clip, f)
            posed = {n: _posed_points(pts, wpos, wrot, n) for n in PART_NAMES}
            fz = min(float(posed[n][:, 2].min()) - 0.5 for n in ("Foot_L", "Foot_R"))
            foot_min = min(foot_min, fz)
            foot_max_planted = max(foot_max_planted, fz)
            spear_min = min(spear_min, float(posed["Spear_R"][:, 2].min()) - 0.5)
            core = np.unique(np.concatenate([_cells(posed[n]) for n in BODY_CORE + ("Cape",)]))
            spear_hits = max(spear_hits, int(np.isin(_cells(posed["Spear_R"]), core).sum()))
            shield_hits = max(shield_hits, int(np.isin(_cells(posed["Shield_L"]), core).sum()))
            arms = np.unique(np.concatenate([_cells(posed[n]) for n in ("UpperArm_R", "Forearm_R", "Hand_R")]))
            arm_hits = max(arm_hits, int(np.isin(_cells(posed["Shield_L"]), arms).sum()))
        report[cname] = {
            "lowest_foot_z": round(foot_min, 2),
            "lowest_spear_z": round(spear_min, 2),
            "max_spear_body_overlap": spear_hits,
            "max_shield_body_overlap": shield_hits,
            "max_shield_spear_arm_overlap": arm_hits,
        }

    # 突きピーク: 槍が真っ直ぐ前方（-Y）へ水平に伸びていること
    tclip = clips["SpearThrust"]
    tpeak = int(round(tclip["peak"] * (len(next(iter(tclip["bones"].values()))) - 1)))
    axis, tip, butt = spear_world_axis(tclip, tpeak)
    thrust_err = math.degrees(math.acos(max(-1.0, min(1.0, float(axis @ np.array([0.0, -1.0, 0.0]))))))
    report["SpearThrust"]["peak_axis"] = [round(v, 3) for v in axis]
    report["SpearThrust"]["peak_axis_error_deg"] = round(thrust_err, 2)
    report["SpearThrust"]["peak_tip_reach_vox"] = round(float(PIVOT["Root"][1] - tip[1]), 1)
    report["SpearThrust"]["peak_tip_z"] = round(float(tip[2]), 1)

    # 薙ぎ払い: 振りかぶり（右）→ 命中（前・水平）→ 振り抜き（左）
    sclip = clips["SpearSweep"]
    n = len(next(iter(sclip["bones"].values())))
    a_wind, _, _ = spear_world_axis(sclip, 12)
    a_hit, _, _ = spear_world_axis(sclip, int(round(sclip["peak"] * (n - 1))))
    a_follow, _, _ = spear_world_axis(sclip, 23)
    report["SpearSweep"]["windup_hit_follow_axis"] = [[round(v, 2) for v in a] for a in (a_wind, a_hit, a_follow)]

    failures = []
    if thrust_err > 6.0:
        failures.append(f"SpearThrust ピークの槍が前方水平からずれています: {thrust_err:.1f}°")
    if not (a_wind[0] < -0.5 and a_hit[1] < -0.9 and abs(a_hit[2]) < 0.15 and a_follow[0] > 0.5):
        failures.append("SpearSweep の振りかぶり→命中→振り抜きの弧が成立していません")
    for cname, r in report.items():
        if r["lowest_foot_z"] < -1.5:
            failures.append(f"{cname}: 足が床へ沈み込んでいます ({r['lowest_foot_z']})")
        if r["lowest_spear_z"] < -1.5:
            failures.append(f"{cname}: 槍が床を突き抜けています ({r['lowest_spear_z']})")
        if r["max_spear_body_overlap"] > 14:
            failures.append(f"{cname}: 槍が胴体を貫通しています ({r['max_spear_body_overlap']} cells)")
        if r["max_shield_body_overlap"] > 14:
            failures.append(f"{cname}: 盾が胴体に食い込んでいます ({r['max_shield_body_overlap']} cells)")
    report["failures"] = failures
    return report


def debug_clip(parts: dict, clips: dict, cname: str):
    """フレーム毎の手・槍先・石突き・盾中心と干渉数を表示する（ポーズ調整用）。"""
    pts = {n: np.argwhere(g > 0).astype(float) + 0.5 for n, g in parts.items()}
    clip = clips[cname]
    frames = len(next(iter(clip["bones"].values())))
    for f in range(frames):
        wpos, wrot = evaluate_fk(BONES, clip, f)
        posed = {n: _posed_points(pts, wpos, wrot, n) for n in PART_NAMES}
        core = np.unique(np.concatenate([_cells(posed[n]) for n in BODY_CORE + ("Cape",)]))
        axis, tip, butt = spear_world_axis(clip, f)
        Rs = _qmat(wrot["Shield_L"])
        sc = wpos["Shield_L"] + Rs @ (SHIELD_C - PIVOT["Shield_L"])
        print(
            f"{cname} f{f:02d} handR={np.round(wpos['Hand_R'], 1).tolist()} axis={np.round(axis, 2).tolist()} "
            f"tip={np.round(tip, 1).tolist()} butt={np.round(butt, 1).tolist()} "
            f"spear_hit={int(np.isin(_cells(posed['Spear_R']), core).sum())} "
            f"shieldC={np.round(sc, 1).tolist()} shieldN={np.round(Rs @ SHIELD_N, 2).tolist()} "
            f"shield_hit={int(np.isin(_cells(posed['Shield_L']), core).sum())} "
            f"footz={min(float(posed[n][:, 2].min()) - 0.5 for n in ('Foot_L', 'Foot_R')):.2f}"
        )


# ---------------------------------------------------------------------------
# C++ 実機撮影
# ---------------------------------------------------------------------------
def _capture(name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, title: str, extra=()):
    out = RENDERS / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", f"{frac:.4f}", "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title,
        "--subtitle", f"ENEMY 02 Skeleton Spearman (3-Head) | War Halberd + Buckler | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    return out


def _compose_strip(panels, out_name: str, crop=(330, 60, 950, 700)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(RENDERS / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(RENDERS / out_name)


def render_all(clip_names: list[str], clips: dict):
    RENDERS.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clip_names)}
    glb = GLB_PATH
    ty, o = 0.95, 2.75

    def frac(cname, frame):
        return frame / float(int(round(clips[cname]["duration"] * 24)))

    for name, yaw, pitch, oo in (
        ("front", 0, 5, o), ("left", 90, 5, o), ("back", 180, 5, o), ("right", -90, 5, o), ("quarter", 28, 20, o + 0.1),
    ):
        _capture(name, [glb], idx["Idle"], 0.0, yaw, pitch, f"0,{ty},0", oo, f"ENEMY 02 SKELETON SPEARMAN | {name}")
    _compose_strip([("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")

    combat = (
        ("thrust_coil", "SpearThrust", 10, 58, 16, "0,0.80,0.30", 3.3, "1. Thrust Coil"),
        ("thrust_peak", "SpearThrust", 15, 58, 16, "0,0.80,0.75", 3.9, "2. Spear Thrust (peak)"),
        ("sweep_windup", "SpearSweep", 12, 40, 38, "0,0.80,0.20", 3.7, "3. Sweep Windup"),
        ("sweep_peak", "SpearSweep", 19, 62, 40, "0,0.70,0.70", 3.9, "4. Halberd Sweep (peak)"),
        ("guard", "Guard", 12, 30, 16, "0,0.80,0.25", 3.1, "5. Shield Guard"),
    )
    panels = []
    for key, cname, f, yaw, pitch, target, oo, label in combat:
        _capture(key, [glb], idx[cname], frac(cname, f), yaw, pitch, target, oo, f"ENEMY 02 SKELETON SPEARMAN | {label}")
        panels.append((key, label))
    _compose_strip(panels, "combat_strip.png", crop=(240, 50, 1040, 700))

    if IBUKI_GLB.exists():
        _capture(
            "scale_check_vs_ibuki", [IBUKI_GLB, glb], 0, 0.0, 16, 12, "0,0.90,0", 3.4,
            "Scale Check (--preserve-scale): 01_IBUKI 1.50m | ENEMY 02 Skeleton Spearman",
            ("--spacing", "1.25"),
        )


# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-renders", action="store_true")
    parser.add_argument("--check-only", action="store_true", help="造形・リグ・姿勢ゲートのみ実行（GLB 出力なし）")
    parser.add_argument("--debug-clip", default=None, help="指定クリップのフレーム毎の姿勢を表示して終了")
    args = parser.parse_args()

    report = {}
    parts = build_skeleton_spear_parts(INDEX, report)
    verify_rig_parts(parts, BONES)
    anim_cfg = build_animation_config()
    clips = build_clips_from_config(anim_cfg)
    if args.debug_clip:
        debug_clip(parts, clips, args.debug_clip)
        return
    pose_report = run_pose_gates(parts, clips)
    report["pose_gates"] = pose_report
    print(json.dumps({"build": {k: v for k, v in report.items() if k != "pose_gates"}}, ensure_ascii=False), flush=True)
    print(json.dumps({"pose_gates": pose_report}, ensure_ascii=False, indent=1), flush=True)
    if pose_report["failures"]:
        raise RuntimeError(f"姿勢ゲート不合格: {pose_report['failures']}")
    if args.check_only:
        return

    metrics = export_rigged_humanoid_glb(
        GLB_PATH, parts, PALETTE, INDEX, BONES, clips,
        vox_per_meter=VOX_PER_METER, tile_vox=TILE_VOX,
    )
    report["glb"] = str(GLB_PATH)
    report["metrics"] = metrics
    report["bones"] = [b["name"] for b in BONES]
    report["clips"] = list(clips)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"skeleton_spear": metrics}, indent=2, default=str), flush=True)

    if not args.no_renders:
        render_all(list(clips), clips)


if __name__ == "__main__":
    main()
