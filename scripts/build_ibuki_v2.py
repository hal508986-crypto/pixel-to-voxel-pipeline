r"""01_IBUKI v2 | 鬼姫イブキ v2（`ibuki_v2`, 3頭身）を造形 → IK リグ → 7クリップ → FK 姿勢ゲート → GLB 出力・Khronos 検証し、
C++ クォータービュー実機で v1 との並列比較・4面図・コンボピーク帯を撮影する単体ビルドスクリプト。

既存の v1（`procedural_ibuki.py` / `build_ibuki.py` / `configs/ibuki_*.json` / `outputs/ibuki/`）には一切触れず、
骨格・アニメーション・造形をすべて本スクリプト内に定義する（A/B 比較用の完全独立ビルド）。

造形（`humanoid_base3h` の 2-vox 面取りブロック＋1 vox 細部＋3D 局所 AO, 70 vox/m, 本体 ~1.50 m / 角込み ~1.65 m）:
・紅金の鬼刃「紅月」(Weapon_R): 黒漆の柄＋真紅の柄巻き＋金の柄頭、金レリーフ＆真紅象嵌の襟金具、
  背の真紅の双棘、鎬の段差が立つ鋼の広刃（刃縁ハイライト）＋紅く光る樋＋真紅の切先
・漆黒の姫カット: 筋の陰影が入った前髪＋先細りのサイドロック（真紅の毛先）、
  7束に割った後ろ髪（束の隙間から真紅のインナーが覗き、毛先は深紅のグラデーション）
・象牙 → 桃 → 真紅へ移る鋭い双鬼角、6x6 の真紅の瞳＋八重歯のニヤリ口（頬は無地）
・黒金の高襟＋金縁の打ち合わせ襟の真紅の戦衣、黒帯（金の帯締め＋背の結び）、
  プリーツ入りの真紅の袴風スカート、左腰の革ポーチ、黒地に真紅の手首巻き、編み上げの革ブーツ

リグ（18ボーン, v1 と同じボーン名・ピボット）:
・脚: 解析的 2 ボーン IK（足首目標＋爪先角）で全キーの足裏を Y=0 に接地
・腕: キーフレーム毎の 2 ボーン IK（握り位置＋肘ポール）、武器はワールド方向（柄軸 A＋刃向き E）へエイム
・FK 姿勢ゲート: 全フレームで足の沈み/浮き・武器の床抜け・武器の胴/頭/髪/脚への貫通・髪の胴への食い込みを検証

使い方:
  .\.venv\Scripts\python.exe scripts\build_ibuki_v2.py
  .\.venv\Scripts\python.exe scripts\build_ibuki_v2.py --check-only        # 造形＋リグ＋姿勢ゲートのみ（GLB 出力なし）
  .\.venv\Scripts\python.exe scripts\build_ibuki_v2.py --debug-clip Combo1_Slash
  .\.venv\Scripts\python.exe scripts\build_ibuki_v2.py --no-renders
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))

from humanoid_base3h import BlockCanvas, paint_chibi_eyes, paint_shaded_colors, sculpt_base_head  # noqa: E402
from humanoid_rig3h import (  # noqa: E402
    build_clips_from_config,
    evaluate_fk,
    export_rigged_humanoid_glb,
    quat_mul,
    quat_rotate,
    sample_track,
    verify_rig_parts,
)
from run_phase5_rig_anim import euler_xyz_to_quat  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUT_DIR = OUTPUTS / "ibuki_v2"
GLB_PATH = OUT_DIR / "glb" / "ibuki_v2.glb"
RENDERS = OUT_DIR / "renders"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
V1_GLB = OUTPUTS / "ibuki" / "glb" / "ibuki.glb"

VOX_PER_METER = 70.0
TILE_VOX = 64
SHAPE = (96, 96, 124)
CLIP_ORDER = ("Idle", "Walk", "Combo1_Slash", "Combo2_Reverse", "Combo3_Benitsuki", "Iai_Flash", "Spear_Summon")

# ---------------------------------------------------------------------------
# パレット・素材
# ---------------------------------------------------------------------------
PALETTE = {
    # Jet Charcoal-Black（髪・帯・柄・手袋 — #120A16 輪郭線とは別色）
    "black_s":     (24, 24, 32),
    "black_d":     (38, 40, 50),
    "black_m":     (56, 60, 74),
    "black_l":     (82, 88, 106),
    # Oni Crimson（戦衣・袴・髪インナー・角先・柄巻き・棘）
    "crimson_s":   (98, 18, 32),
    "crimson_d":   (150, 28, 46),
    "crimson_m":   (206, 46, 64),
    "crimson_l":   (244, 92, 104),
    "crimson_g":   (255, 136, 128),   # 紅く光る樋・切先の発光
    # Hair Deep Crimson（後ろ髪毛先の深紅グラデーション）
    "hairred_s":   (62, 16, 28),
    "hairred_d":   (104, 22, 38),
    "hairred_m":   (148, 32, 50),
    # Horn（象牙 → 桃 → 真紅）
    "horn_d":      (214, 168, 158),
    "horn_m":      (244, 206, 194),
    "horn_l":      (255, 230, 220),
    "horn_pink":   (240, 156, 152),
    # Peach Skin
    "skin_d":      (222, 174, 150),
    "skin_m":      (250, 216, 192),
    "skin_l":      (255, 234, 216),
    # Sacred Oni Gold（襟・帯締め・襟金具レリーフ・柄頭）
    "gold_d":      (164, 120, 52),
    "gold_m":      (222, 180, 90),
    "gold_l":      (250, 222, 140),
    "gold_h":      (255, 244, 196),
    # Warm Leather Brown（ブーツ・ポーチ）
    "brown_s":     (52, 36, 30),
    "brown_d":     (82, 58, 46),
    "brown_m":     (118, 86, 68),
    "brown_l":     (156, 118, 94),
    # Blade Steel（鋼の広刃）
    "steel_d":     (64, 70, 88),
    "steel_m":     (132, 140, 160),
    "steel_l":     (190, 198, 216),
    "steel_h":     (242, 246, 255),
    # Crimson Eyes
    "eye_dark":    (40, 16, 24),
    "eye_crimson": (200, 40, 58),
    "eye_bright":  (255, 176, 176),
    "eye_white":   (250, 246, 246),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_BLACK, M_CRIMSON, M_HORN, M_SKIN, M_GOLD, M_BROWN, M_STEEL, M_HAIRRED = 1, 2, 3, 4, 5, 6, 7, 8

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_crimson", "eye_bright", "eye_white",
    "skin_d", "crimson_m", "crimson_l", "crimson_g", "crimson_d",
    "gold_m", "gold_l", "gold_h", "gold_d",
    "brown_s", "steel_d", "steel_l", "steel_h", "horn_pink", "black_s",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_BLACK:   ((-0.34, -0.02, 0.42), ("black_s", "black_d", "black_m", "black_l")),
    M_CRIMSON: ((-0.34, -0.04, 0.36), ("crimson_s", "crimson_d", "crimson_m", "crimson_l")),
    M_HORN:    ((-0.24, 0.30),        ("horn_d", "horn_m", "horn_l")),
    M_SKIN:    ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_GOLD:    ((-0.22, 0.30),        ("gold_d", "gold_m", "gold_l")),
    M_BROWN:   ((-0.32, -0.04, 0.36), ("brown_s", "brown_d", "brown_m", "brown_l")),
    M_STEEL:   ((-0.24, 0.26),        ("steel_d", "steel_m", "steel_l")),
    M_HAIRRED: ((-0.24, 0.20),        ("hairred_s", "hairred_d", "hairred_m")),
}

# ---------------------------------------------------------------------------
# 骨格（v1 と同じ 18 ボーン名・ピボット。Weapon_R だけ握り点を柄の中心へ合わせる）
# ---------------------------------------------------------------------------
BONES = [
    {"name": "Root",       "parent": None,         "pivot": [48.0, 48.0, 0.0]},
    {"name": "Pelvis",     "parent": "Root",       "pivot": [48.0, 48.0, 42.0]},
    {"name": "Spine",      "parent": "Pelvis",     "pivot": [48.0, 48.0, 46.0]},
    {"name": "Head",       "parent": "Spine",      "pivot": [48.0, 48.0, 68.0]},
    {"name": "LongHair",   "parent": "Head",       "pivot": [48.0, 61.0, 82.0]},
    {"name": "UpperArm_L", "parent": "Spine",      "pivot": [59.0, 48.0, 59.0]},
    {"name": "Forearm_L",  "parent": "UpperArm_L", "pivot": [68.0, 48.0, 48.0]},
    {"name": "Hand_L",     "parent": "Forearm_L",  "pivot": [72.0, 47.0, 39.0]},
    {"name": "UpperArm_R", "parent": "Spine",      "pivot": [37.0, 48.0, 59.0]},
    {"name": "Forearm_R",  "parent": "UpperArm_R", "pivot": [28.0, 48.0, 48.0]},
    {"name": "Hand_R",     "parent": "Forearm_R",  "pivot": [24.0, 47.0, 39.0]},
    {"name": "Weapon_R",   "parent": "Hand_R",     "pivot": [23.5, 41.5, 37.5]},
    {"name": "Thigh_L",    "parent": "Pelvis",     "pivot": [56.0, 48.0, 36.0]},
    {"name": "Shin_L",     "parent": "Thigh_L",    "pivot": [56.0, 48.0, 23.0]},
    {"name": "Foot_L",     "parent": "Shin_L",     "pivot": [56.0, 48.0, 10.0]},
    {"name": "Thigh_R",    "parent": "Pelvis",     "pivot": [40.0, 48.0, 36.0]},
    {"name": "Shin_R",     "parent": "Thigh_R",    "pivot": [40.0, 48.0, 23.0]},
    {"name": "Foot_R",     "parent": "Shin_R",     "pivot": [40.0, 48.0, 10.0]},
]
PART_NAMES = tuple(b["name"] for b in BONES if b["parent"] is not None)
PIVOT = {b["name"]: np.array(b["pivot"], dtype=float) for b in BONES}

# 武器の局所フレーム（静止姿勢は軸揃え: 柄軸 A=+Z, 刃向き E=+Y（背中側）, 厚み=X）
W_H = PIVOT["Weapon_R"].copy()
W_A0 = np.array([0.0, 0.0, 1.0])
W_E0 = np.array([0.0, 1.0, 0.0])
W_BUTT_T = -12.5
W_COLLAR_T = (13.0, 21.0)
W_BLADE_T = (21.0, 55.0)
W_TIP_T = 55.0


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


# ---------------------------------------------------------------------------
# 造形: 脚（編み上げ革ブーツ＋脛の鬼紋＋素足の太もも＋黒ショーツ）
# ---------------------------------------------------------------------------
def _sculpt_legs(c: BlockCanvas):
    for side in ("R", "L"):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        # --- Foot（z=0..9）: 黒い厚底＋丸いトウキャップ＋編み上げ甲＋金のハトメ
        _box(c, side, 35, 39, 0, 45, 55, 2, foot, M_BLACK, bias=-0.20)
        _box(c, side, 36, 40, 2, 44, 54, 6, foot, M_BROWN)
        _box(c, side, 37, 39, 2, 43, 41, 5, foot, M_BROWN, bias=0.08)
        _box(c, side, 37, 42, 6, 43, 53, 9, foot, M_BROWN)
        _box(c, side, 36, 50, 6, 44, 54, 9, foot, M_BROWN, bias=-0.04)
        for lz in (3, 5, 7):
            _paint(c, side, 38, 39, lz, 42, 43, lz + 1, foot, FIXED_ID["brown_s"])
        for lz in (4, 6, 8):
            _paint(c, side, 37, 39, lz, 38, 43, lz + 1, foot, FIXED_ID["gold_m"])
            _paint(c, side, 42, 39, lz, 43, 43, lz + 1, foot, FIXED_ID["gold_m"])

        # --- Shin（z=9..24）: 編み上げのブーツ胴＋金縁の折り返し＋外側の金バックル＋素肌の鬼紋
        _box(c, side, 36, 42, 9, 44, 54, 18, shin, M_BROWN)
        _box(c, side, 35, 41, 16, 45, 55, 20, shin, M_BROWN, bias=0.08)
        _paint(c, side, 35, 41, 19, 45, 55, 20, shin, M_GOLD, bias=0.10)
        for lz in range(10, 17):
            if lz % 2 == 0:
                _paint(c, side, 38, 42, lz, 42, 43, lz + 1, shin, FIXED_ID["brown_s"])
            else:
                _paint(c, side, 37, 42, lz, 38, 43, lz + 1, shin, FIXED_ID["gold_m"])
                _paint(c, side, 42, 42, lz, 43, 43, lz + 1, shin, FIXED_ID["gold_m"])
        _paint(c, side, 35, 46, 12, 36, 50, 15, shin, FIXED_ID["gold_l"])
        _box(c, side, 37, 44, 20, 43, 52, 24, shin, M_SKIN)
        _paint(c, side, 37, 44, 20, 43, 45, 21, shin, FIXED_ID["crimson_m"])
        _paint(c, side, 37, 44, 21, 39, 45, 23, shin, FIXED_ID["crimson_m"])

        # --- Thigh（z=24..38）: 素足の太もも＋黒ショーツの裾
        _box(c, side, 37, 44, 24, 43, 52, 34, thigh, M_SKIN)
        _box(c, side, 36, 43, 33, 44, 53, 38, thigh, M_BLACK)


# ---------------------------------------------------------------------------
# 造形: 腰（黒ショーツ＋プリーツの真紅袴スカート＋黒帯＆金の帯締め＋背の結び＋左腰ポーチ）
# ---------------------------------------------------------------------------
def _sculpt_pelvis(c: BlockCanvas):
    p = "Pelvis"
    c.fine_box(37, 42, 34, 59, 54, 47, p, M_BLACK)
    for cx0, cx1 in ((37, 38), (58, 59)):
        c.carve_fine(cx0, 42, 34, cx1, 43, 47, p)
        c.carve_fine(cx0, 53, 34, cx1, 54, 47, p)

    # プリーツ入りの袴風スカート（前後パネル z=28..42 ＋ 横の短いパネル z=33..42）
    for iz in range(28, 42):
        t = (42 - iz) / 14.0
        hw = 8.6 + 3.0 * t
        yf = int(round(40.4 - 2.6 * t))
        yb = int(round(55.6 + 2.4 * t))
        for y0, y1 in ((yf, yf + 3), (yb - 3, yb)):
            c.fine_box(48 - hw, y0, iz, 48 + hw, y1, iz + 1, p, M_CRIMSON, overwrite=False)
            # プリーツ（3 vox 毎の陰影ストライプ）
            for px in range(int(48 - hw), int(48 + hw) + 1, 3):
                if (px // 3) % 2:
                    c.paint_fine(px, y0, iz, px + 1, y1, iz + 1, p, M_CRIMSON, bias=-0.16)
            if iz < 30:
                c.paint_fine(48 - hw, y0, iz, 48 + hw, y1, iz + 1, p, M_GOLD, bias=0.12)
    for iz in range(33, 42):
        t = (42 - iz) / 9.0
        ox = 10.6 + 1.8 * t
        for x0, x1 in ((48 - ox - 2.4, 48 - ox), (48 + ox, 48 + ox + 2.4)):
            c.fine_box(x0, 44, iz, x1, 53, iz + 1, p, M_CRIMSON, overwrite=False)
            if iz < 35:
                c.paint_fine(x0, 44, iz, x1, 53, iz + 1, p, M_GOLD, bias=0.10)
    # 前面の金菱（袴の前紋）
    c.paint_fine(47, 37, 31, 49, 41, 37, p, FIXED_ID["gold_l"])
    c.paint_fine(45, 37, 33, 51, 41, 35, p, FIXED_ID["gold_l"])

    # 黒帯（z=41..47）＋金の帯締め（z=44）＋前の真紅の結び玉
    c.fine_box(37, 40, 41, 59, 56, 47, p, M_BLACK, bias=-0.04)
    for ex0, ex1 in ((37, 38), (58, 59)):
        c.carve_fine(ex0, 40, 41, ex1, 41, 47, p)
        c.carve_fine(ex0, 55, 41, ex1, 56, 47, p)
    c.paint_fine(37, 40, 44, 59, 56, 45, p, FIXED_ID["gold_m"])
    c.fine_box(46, 38, 42, 50, 40, 46, p, M_CRIMSON, bias=0.14)
    c.paint_fine(47, 38, 43, 49, 39, 45, p, FIXED_ID["gold_l"])

    # 背中の帯結び（左右の輪＋中央の結び目＋垂れ）
    c.fine_box(39, 56, 42, 47, 59, 48, p, M_BLACK, bias=0.06)
    c.fine_box(49, 56, 42, 57, 59, 48, p, M_BLACK, bias=0.06)
    c.carve_fine(39, 56, 42, 40, 59, 43, p)
    c.carve_fine(56, 56, 42, 57, 59, 43, p)
    c.fine_box(46, 56, 41, 50, 60, 47, p, M_CRIMSON, bias=0.10)
    c.paint_fine(46, 59, 43, 50, 60, 45, p, FIXED_ID["gold_m"])
    for x0 in (43, 50):
        for iz in range(33, 42):
            taper = 1 if iz < 35 else 0
            c.fine_box(x0 + taper, 56, iz, x0 + 3 - taper, 58, iz + 1, p, M_BLACK, overwrite=False)

    # 左腰（+X）の革ポーチ＋金の留め具
    c.fine_box(59, 42, 32, 65, 51, 41, p, M_BROWN)
    c.paint_fine(59, 42, 38, 65, 51, 41, p, M_BROWN, bias=0.14)
    c.fine_box(64, 45, 35, 66, 48, 38, p, M_GOLD, bias=0.18)


# ---------------------------------------------------------------------------
# 造形: 胴（真紅の戦衣＋黒金の高襟＋金縁の打ち合わせ襟＋ホルターストラップ）＆腕
# ---------------------------------------------------------------------------
def _sculpt_spine_and_arms(c: BlockCanvas):
    s = "Spine"
    c.fine_box(40, 44, 47, 56, 52, 51, s, M_CRIMSON)
    c.fine_box(39, 42, 51, 57, 53, 63, s, M_CRIMSON)
    for ex0, ex1 in ((39, 40), (56, 57)):
        c.carve_fine(ex0, 42, 51, ex1, 43, 63, s)
        c.carve_fine(ex0, 52, 51, ex1, 53, 63, s)
    # 控えめな胸カーブ
    c.fine_box(41, 39, 52, 55, 43, 59, s, M_CRIMSON, bias=0.06)
    c.carve_fine(41, 39, 52, 42, 40, 59, s)
    c.carve_fine(54, 39, 52, 55, 40, 59, s)
    c.fine_box(42, 38, 53, 54, 40, 57, s, M_CRIMSON, bias=0.10)
    c.paint_fine(41, 40, 51, 55, 44, 52, s, M_CRIMSON, bias=-0.22)

    # 金縁の打ち合わせ襟（黒の V 字インナー＋金の縁）
    for iz in range(54, 63):
        w = (iz - 54) * 0.75
        c.paint_fine(48 - w - 1.0, 37, iz, 48 + w + 1.0, 44, iz + 1, s, FIXED_ID["black_s"])
        c.paint_fine(48 - w - 2.2, 37, iz, 48 - w - 1.0, 44, iz + 1, s, FIXED_ID["gold_m"])
        c.paint_fine(48 + w + 1.0, 37, iz, 48 + w + 2.2, 44, iz + 1, s, FIXED_ID["gold_m"])
    # 胸元下の金菱
    c.paint_fine(47, 37, 51, 49, 41, 54, s, FIXED_ID["gold_l"])
    # 背中の金菱（後ろ姿のアクセント）
    c.paint_fine(46, 52, 56, 50, 54, 60, s, FIXED_ID["gold_m"])

    # 黒＆金縁の高襟（z=62..66）
    c.fine_box(43, 42, 62, 53, 53, 66, s, M_BLACK)
    c.paint_fine(43, 42, 62, 53, 53, 63, s, M_GOLD, bias=0.16)
    c.paint_fine(43, 42, 65, 53, 53, 66, s, M_GOLD, bias=0.18)
    c.paint_fine(47, 42, 63, 49, 43, 65, s, FIXED_ID["crimson_m"])
    # 黒いホルターストラップ（襟から肩へ）
    for hx in (41, 53):
        c.fine_box(hx, 42, 60, hx + 2, 54, 63, s, M_BLACK, overwrite=True)
    # 首
    c.fine_box(45, 45, 65, 51, 51, 70, s, M_SKIN)

    # 20° A-pose の素肌の腕＋真紅の腕輪＋前腕の鬼紋＋黒地に真紅の手首巻き＋黒指抜き手袋
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(36, 44, 56, 41, 52, 62, s, M_SKIN, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60, 52, 62, s, M_SKIN, overwrite=False)
        for iz in range(48, 62):
            t = max(0.0, (56 - iz) / 8.0)
            cx = (33.5 - 5.5 * t) if sign < 0 else (62.5 + 5.5 * t)
            if iz >= 57:
                cx = (36.5 - (62 - iz) * 0.6) if sign < 0 else (59.5 + (62 - iz) * 0.6)
            c.fine_box(cx - 2.6, 44, iz, cx + 2.6, 51, iz + 1, up, M_SKIN)
            if iz in (50, 51):
                c.fine_box(cx - 3.1, 43, iz, cx + 3.1, 52, iz + 1, up, M_CRIMSON, bias=0.08)
            if iz == 52:
                c.fine_box(cx - 3.1, 43, iz, cx + 3.1, 52, iz + 1, up, M_GOLD, bias=0.12)
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            if iz >= 45:
                c.fine_box(cx - 2.4, 44, iz, cx + 2.4, 50, iz + 1, fore, M_SKIN)
                if iz in (46, 47):
                    c.paint_fine(cx - 2.4, 44, iz, cx + 2.4, 46, iz + 1, fore, FIXED_ID["crimson_m"])
            else:
                # 黒地の手首巻き＋斜めに巻いた真紅の帯
                c.fine_box(cx - 3.0, 43, iz, cx + 3.0, 51, iz + 1, fore, M_BLACK)
                k = iz - 40
                c.paint_fine(cx - 3.0 + k * 1.5, 43, iz, cx - 1.5 + k * 1.5, 51, iz + 1, fore, FIXED_ID["crimson_m"])
                if iz == 44:
                    c.paint_fine(cx - 3.0, 43, iz, cx + 3.0, 51, iz + 1, fore, FIXED_ID["gold_m"])
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.4, 44, 36, hx + 2.4, 50, 40, hand, M_BLACK)
        c.fine_box(hx - 2.0, 44, 34, hx + 2.0, 49, 37, hand, M_SKIN)
        tx0 = hx + 1.4 if sign < 0 else hx - 3.0
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, M_SKIN)


# ---------------------------------------------------------------------------
# 造形: 頭（6x6 真紅の瞳＋八重歯の口＋尖り耳＋姫カット＋双鬼角）
# ---------------------------------------------------------------------------
def _sculpt_head(c: BlockCanvas):
    h = "Head"
    sculpt_base_head(c, skin_mat=M_SKIN, skin_shadow_id=FIXED_ID["skin_d"])
    paint_chibi_eyes(c, dark_id=FIXED_ID["eye_dark"], iris_id=FIXED_ID["eye_crimson"], white_id=FIXED_ID["eye_white"])
    # 瞳のハイライト（上は白っぽい桃、下は明るい真紅）
    for x0, x1, inner_first in ((39, 43, True), (53, 57, False)):
        hx = x0 if inner_first else x1 - 1
        c.paint_fine(hx, 39, 74, hx + 1, 41, 75, h, FIXED_ID["eye_bright"])
        c.paint_fine(x0, 39, 72, x1, 41, 73, h, FIXED_ID["crimson_l"])
    # 八重歯のニヤリ口（口線＋右上がりの口角＋白い牙 1px）
    c.paint_fine(46, 39, 70, 50, 40, 71, h, FIXED_ID["eye_dark"])
    c.paint_fine(50, 39, 71, 51, 40, 72, h, FIXED_ID["eye_dark"])
    c.paint_fine(48, 39, 69, 49, 40, 70, h, FIXED_ID["eye_white"])

    # 漆黒の頭殻＋丸いドーム
    c.fine_box(30, 38, 80, 66, 62, 92, h, M_BLACK)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, h)
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, h)
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, h, M_BLACK, chamfer_xy=1, bias=0.08)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, h, M_BLACK, chamfer_xy=1, bias=0.14)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, h, M_BLACK, chamfer_xy=1, bias=0.20)
    # 後頭部・襟足＋側頭部の丸み
    c.fine_box(32, 52, 66, 64, 63, 80, h, M_BLACK)
    c.fine_box(34, 56, 64, 62, 62, 67, h, M_BLACK, bias=-0.12)
    c.fine_box(29, 41, 76, 31, 58, 90, h, M_BLACK)
    c.fine_box(65, 41, 76, 67, 58, 90, h, M_BLACK)

    # 姫カット前髪（ぱっつん＋3本の尖った毛先＋筋の陰影＋浅い切れ込み）
    c.fine_box(32, 35, 79, 64, 38, 92, h, M_BLACK)
    c.fine_box(46, 35, 77, 50, 38, 79, h, M_BLACK, bias=0.04)
    c.fine_box(32, 35, 76, 36, 38, 79, h, M_BLACK)
    c.fine_box(60, 35, 76, 64, 38, 79, h, M_BLACK)
    for k, xs in enumerate(range(32, 64, 4)):
        c.paint_fine(xs, 35, 79, xs + 4, 36, 92, h, M_BLACK, bias=0.08 if k % 2 else -0.04)
    c.carve_fine(40, 35, 79, 41, 36, 83, h)
    c.carve_fine(55, 35, 79, 56, 36, 83, h)

    # 頬を包むサイドロック（先細り＋真紅の毛先グラデーション, 頬面には色を置かない）
    for side in ("R", "L"):
        _box(c, side, 28, 39, 60, 34, 46, 84, h, M_BLACK)
        _carve(c, side, 28, 39, 60, 30, 46, 64, h)
        _carve(c, side, 28, 44, 60, 34, 46, 62, h)
        _paint(c, side, 28, 39, 60, 34, 46, 63, h, FIXED_ID["crimson_m"])
        _paint(c, side, 28, 39, 63, 34, 46, 66, h, FIXED_ID["crimson_d"])
        # 鋭く尖った鬼耳（サイドロックの後ろから横へ突き出る）
        for step, dz0 in enumerate((71, 72, 73, 74, 75)):
            ex = 32 - step
            _box(c, side, ex, 46, dz0, ex + 1, 50, 76, h, M_SKIN, bias=0.04 * step)

    # 双鬼角（象牙の根元 → 桃 → 真紅の尖端, z=88..115）
    for sign in (-1, 1):
        for iz in range(88, 116):
            t = (iz - 88) / 27.0
            hx = 48.0 + sign * (8.6 + 3.6 * math.sin(t * math.pi * 0.55))
            hy = 42.4 + 2.2 * t - 1.0 * t * t
            rad = 3.1 * (1.0 - 0.74 * (t ** 1.1)) + 0.3
            if t < 0.34:
                mat, bias = M_HORN, 0.10
            elif t < 0.52:
                mat, bias = FIXED_ID["horn_pink"], 0.0
            elif t < 0.80:
                mat, bias = FIXED_ID["crimson_l"], 0.0
            else:
                mat, bias = FIXED_ID["crimson_m"], 0.0
            c.fine_box(hx - rad, hy - rad, iz, hx + rad, hy + rad, iz + 1, h, mat, bias=bias)


# ---------------------------------------------------------------------------
# 造形: 後ろ髪（LongHair: 7束の漆黒ストレート＋真紅インナー＋深紅の毛先グラデーション）
# ---------------------------------------------------------------------------
HAIR_TIPS = (38, 35, 39, 36, 39, 35, 38)
HAIR_OMBRE = (47, 50, 46, 49, 46, 50, 47)


def _sculpt_long_hair(c: BlockCanvas):
    lh = "LongHair"
    c.fine_box(33, 56, 72, 63, 65, 90, lh, M_BLACK, overwrite=False)
    for iz in range(34, 89):
        t = (89 - iz) / 55.0
        for k in range(7):
            if iz < HAIR_TIPS[k]:
                continue
            bx0, bx1 = 31 + 5 * k, 36 + 5 * k
            yo = int(round(62.0 + 5.0 * t - 0.7 * abs(k - 3)))
            taper = max(0, HAIR_TIPS[k] + 3 - iz) * 0.8
            x0, x1 = bx0 + taper, bx1 - taper
            if x1 - x0 < 1.0:
                continue
            outer_mat = M_HAIRRED if iz < HAIR_OMBRE[k] else M_BLACK
            c.fine_box(x0, yo - 3, iz, x1, yo, iz + 1, lh, outer_mat, overwrite=False)
            inner_mat = M_CRIMSON if iz <= 76 else M_BLACK
            c.fine_box(x0, yo - 5, iz, x1, yo - 3, iz + 1, lh, inner_mat, bias=0.10, overwrite=False)
            # 束の継ぎ目を 1 vox 削ってインナーの真紅を覗かせる
            if k > 0 and iz < 74:
                c.carve_fine(bx0, yo - 3, iz, bx0 + 1, yo + 1, iz + 1, lh)
    # 外縁の束は側面も漆黒で締める
    for iz in range(40, 89):
        t = (89 - iz) / 55.0
        yo = int(round(62.0 + 5.0 * t - 2.1))
        c.fine_box(31, yo - 5, iz, 32, yo - 2, iz + 1, lh, M_BLACK)
        c.fine_box(65, yo - 5, iz, 66, yo - 2, iz + 1, lh, M_BLACK)


# ---------------------------------------------------------------------------
# 造形: 紅金の鬼刃「紅月」(Weapon_R, 軸揃えの静止フレーム: 柄 +Z / 刃 +Y / 厚み X)
# ---------------------------------------------------------------------------
def _blade_profile(u: np.ndarray):
    """刃の背（spine）と刃縁（edge）の q 座標（u: 刃元 0 → 切先 1）。"""
    spine = np.where(u < 0.6, -1.5, -1.5 + 4.5 * ((u - 0.6) / 0.4) ** 2)
    edge = np.where(
        u < 0.55,
        3.5 + 6.0 * np.clip(u / 0.55, 0.0, 1.0) ** 0.7,
        3.0 + 6.5 * (1.0 - np.clip((u - 0.55) / 0.45, 0.0, 1.0) ** 1.5),
    )
    return spine, edge


def _sculpt_weapon(c: BlockCanvas):
    wp = "Weapon_R"
    x0, x1, y0, y1, z0, z1 = 18, 30, 28, 56, 22, 96
    sl = (slice(x0, x1), slice(y0, y1), slice(z0, z1))
    w, q, t = np.meshgrid(
        np.arange(x0, x1) + 0.5 - W_H[0],
        np.arange(y0, y1) + 0.5 - W_H[1],
        np.arange(z0, z1) + 0.5 - W_H[2],
        indexing="ij",
    )
    aq, aw = np.abs(q), np.abs(w)
    r = 0.65 * np.sqrt(q * q + w * w) + 0.35 * np.maximum(aq, aw)

    # 1) 黒漆の柄＋手のひらアンカー（握り拳の前面へ面接触）
    _apply(c, sl, (r <= 1.55) & (t >= -10.0) & (t <= 24.0), wp, M_BLACK)
    c.fine_box(22, 42, 34, 25, 44, 40, wp, M_BLACK, overwrite=False)
    # 真紅の柄巻き（3 vox 毎の巻き帯）＋金の口輪
    wrap = (r <= 1.8) & (t >= -9.0) & (t <= 11.0) & (np.mod(np.floor(t), 3.0) == 0)
    _apply(c, sl, wrap, wp, FIXED_ID["crimson_d"], mode="own")
    _apply(c, sl, (r <= 2.05) & (((t >= 11.0) & (t <= 13.0)) | ((t >= -10.5) & (t <= -9.0))), wp, M_GOLD, bias=0.10, mode="own")
    # 金の柄頭＋真紅の宝玉
    pom = (t >= -12.0) & (t < -10.5) & (r <= 2.3)
    _apply(c, sl, pom, wp, M_GOLD, bias=0.06, mode="own")
    _apply(c, sl, (t >= W_BUTT_T) & (t < -12.0) & (r <= 1.3), wp, FIXED_ID["crimson_l"], mode="own")

    # 2) 金レリーフ＆真紅象嵌の襟金具（t=13..21）
    ct0, ct1 = W_COLLAR_T
    collar = (t >= ct0) & (t <= ct1) & (aq <= 3.5) & (aw <= 2.0) & ~((aq > 2.5) & (aw > 1.0))
    rim = collar & ((t < ct0 + 1.5) | (t > ct1 - 1.5))
    inlay = collar & (aw > 1.5) & (aq <= 2.5) & (t >= ct0 + 2.0) & (t <= ct1 - 2.0)
    tm = 0.5 * (ct0 + ct1)
    relief = inlay & ((aq < 0.6) | (np.abs(np.abs(q) + np.abs(t - tm) - 2.5) < 0.6))
    _apply(c, sl, collar & ~rim & ~inlay, wp, M_GOLD, bias=0.08, mode="own")
    _apply(c, sl, rim, wp, M_GOLD, bias=-0.12, mode="own")
    _apply(c, sl, inlay & ~relief, wp, M_CRIMSON, bias=-0.04, mode="own")
    _apply(c, sl, relief, wp, FIXED_ID["gold_h"], mode="own")

    # 3) 背の真紅の双棘（襟金具から前方 -q へ反り返る）
    d = -q - 3.5
    tc = 15.0 + 0.9 * d
    hh = 2.6 * (1.0 - d / 6.5) + 0.5
    fin1 = (d >= 0.0) & (d <= 6.5) & (np.abs(t - tc) <= hh) & (aw <= np.where(d < 3.5, 1.0, 0.5))
    d2 = -q - 1.5
    tc2 = 24.0 + 1.1 * d2
    hh2 = 1.9 * (1.0 - d2 / 5.5) + 0.45
    fin2 = (d2 >= 0.0) & (d2 <= 5.5) & (np.abs(t - tc2) <= hh2) & (aw <= np.where(d2 < 3.0, 1.0, 0.5)) & (t > ct1)
    for fin, dd, dmax in ((fin1, d, 6.5), (fin2, d2, 5.5)):
        _apply(c, sl, fin & (dd < dmax - 2.2), wp, M_CRIMSON, bias=0.06, mode="own")
        _apply(c, sl, fin & (dd >= dmax - 2.2), wp, FIXED_ID["crimson_l"], mode="own")

    # 4) 鋼の広刃（鎬の段差＋刃縁ハイライト＋紅く光る樋＋真紅の切先）
    bt0, bt1 = W_BLADE_T
    u = (t - bt0) / (bt1 - bt0)
    spine, edge = _blade_profile(u)
    inb = (u >= 0.0) & (u <= 1.0) & (q >= spine) & (q <= edge)
    core = inb & (q <= edge - 2.5) & (aw <= 1.0)
    bevel = inb & (q > edge - 2.5) & (q <= edge - 1.0) & (aw <= 0.5)
    rim_e = inb & (q > edge - 1.0) & (aw <= 0.5)
    tip = u > 0.80
    base = u < 0.07
    ridge = core & (q < spine + 1.2)
    fuller = core & (aw > 0.5) & (q > 0.5) & (q < 2.5) & (u > 0.12) & (u < 0.76)
    _apply(c, sl, core & ~tip & ~base & ~ridge & ~fuller, wp, M_STEEL, mode="own")
    _apply(c, sl, ridge & ~tip & ~base, wp, FIXED_ID["steel_d"], mode="own")
    _apply(c, sl, fuller & (q < 1.5), wp, FIXED_ID["crimson_g"], mode="own")
    _apply(c, sl, fuller & (q >= 1.5), wp, FIXED_ID["crimson_d"], mode="own")
    _apply(c, sl, core & base, wp, M_GOLD, bias=0.06, mode="own")
    _apply(c, sl, core & tip, wp, M_CRIMSON, bias=0.08, mode="own")
    _apply(c, sl, bevel & ~tip, wp, FIXED_ID["steel_l"], mode="own")
    _apply(c, sl, rim_e & ~tip, wp, FIXED_ID["steel_h"], mode="own")
    _apply(c, sl, (bevel | rim_e) & tip, wp, FIXED_ID["crimson_g"], mode="own")


def build_ibuki_v2_canvas() -> BlockCanvas:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_legs(c)
    _sculpt_pelvis(c)
    _sculpt_spine_and_arms(c)
    _sculpt_head(c)
    _sculpt_long_hair(c)
    _sculpt_weapon(c)
    return c


def build_ibuki_v2_parts(palette_index: dict = INDEX, report: dict | None = None) -> dict[str, np.ndarray]:
    c = build_ibuki_v2_canvas()
    before = {n: int(np.count_nonzero(c.owner == c.part_id[n])) for n in PART_NAMES}
    c.enforce_clean_components()
    after = {n: int(np.count_nonzero(c.owner == c.part_id[n])) for n in PART_NAMES}
    dropped = {n: before[n] - after[n] for n in PART_NAMES if before[n] != after[n]}
    if report is not None:
        report["voxels"] = after
        report["dropped_islands"] = dropped
    bad = {n: d for n, d in dropped.items() if d > 12}
    if bad:
        raise ValueError(f"孤立片として大量に削除されたパーツがあります（造形の連結ミス）: {bad}")
    occ = c.owner > 0
    edge_hits = {
        "x": int(occ[0].sum() + occ[-1].sum()),
        "y": int(occ[:, 0].sum() + occ[:, -1].sum()),
        "z_top": int(occ[:, :, -1].sum()),
    }
    if any(edge_hits.values()):
        raise ValueError(f"造形がグリッド境界に接しています（切り詰めの疑い）: {edge_hits}")
    zs = np.flatnonzero(occ.any(axis=(0, 1)))
    hair_mask = (c.owner == c.part_id["Head"]) & (c.mat == M_BLACK)
    body_top = int(np.flatnonzero(hair_mask.any(axis=(0, 1)))[-1]) + 1
    if report is not None:
        report["height_vox"] = {"total_top_z": int(zs[-1]) + 1, "hair_top_z": body_top}
        report["height_m"] = {
            "with_horns": round((int(zs[-1]) + 1) / VOX_PER_METER, 3),
            "body_hair_top": round(body_top / VOX_PER_METER, 3),
        }
    if not (112 <= int(zs[-1]) + 1 <= 118):
        raise ValueError(f"角込みの全高が v1 規格（~116 vox ≒ 1.65 m）から外れています: {int(zs[-1]) + 1}")
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0).astype(np.uint8) for name in PART_NAMES}


# ---------------------------------------------------------------------------
# アニメーション: 回転ユーティリティ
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


def _closest_euler(R: np.ndarray, prev):
    """R = Rz(c)·Ry(b)·Rx(a)（euler_xyz_to_quat の規約）の2解のうち prev に最も近い度数表現を返す。"""
    b = math.degrees(math.asin(max(-1.0, min(1.0, -R[2, 0]))))
    a = math.degrees(math.atan2(R[2, 1], R[2, 2]))
    cc = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    best, best_d = None, None
    for cand in ((a, b, cc), (a + 180.0, 180.0 - b, cc + 180.0)):
        e = [v + 360.0 * round((p - v) / 360.0) for v, p in zip(cand, prev)]
        dist = sum((v - p) ** 2 for v, p in zip(e, prev))
        if best is None or dist < best_d:
            best, best_d = e, dist
    return [round(v, 3) for v in best]


def _frame(primary, secondary):
    """primary を第2軸、secondary を primary に直交化して第1軸とする正規直交フレーム [s, a, s×a]。"""
    a = np.asarray(primary, dtype=float)
    a = a / np.linalg.norm(a)
    s = np.asarray(secondary, dtype=float)
    s = s - a * float(s @ a)
    s = s / np.linalg.norm(s)
    return np.column_stack((s, a, np.cross(s, a)))


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


W_REST = _frame(W_A0, W_E0)


def fk_pose(pose: dict):
    """ポーズ辞書（ボーン → euler/offset）のワールド位置・回転（ボクセル空間）。"""
    wpos, wrot = {}, {}
    for b in BONES:
        n, p = b["name"], b["parent"]
        k = pose.get(n, {})
        q = _q(k.get("euler", (0.0, 0.0, 0.0)))
        off = np.asarray(k.get("offset", (0.0, 0.0, 0.0)), dtype=float)
        if p is None:
            wpos[n] = PIVOT[n] + off
            wrot[n] = q
        else:
            wpos[n] = wpos[p] + quat_rotate(wrot[p], PIVOT[n] - PIVOT[p] + off)
            wrot[n] = quat_mul(wrot[p], q)
    return wpos, wrot


# --- 脚: 解析的 2 ボーン IK（足裏水平・踵/爪先の床抜け補正）
LEG_L = 13.0
FOOT_HEEL, FOOT_TOE, FOOT_SOLE = 7.0, -9.0, 10.0


def _leg_ik(pose: dict, side: str, foot_dy: float, lift: float, toe: float = 0.0):
    pel = pose["Pelvis"]
    pe = pel.get("euler", (0, 0, 0))
    po = np.asarray(pel.get("offset", (0, 0, 0)), dtype=float)
    hip_rest = PIVOT[f"Thigh_{side}"]
    hip = PIVOT["Pelvis"] + po + _qmat(_q(pe)) @ (hip_rest - PIVOT["Pelvis"])
    tr = math.radians(toe)
    lowest = min(yc * math.sin(tr) - FOOT_SOLE * math.cos(tr) for yc in (FOOT_HEEL, FOOT_TOE))
    target = np.array([hip_rest[0], 48.0 + foot_dy, FOOT_SOLE + lift + max(0.0, -FOOT_SOLE - lowest)])
    vy, vz = target[1] - hip[1], target[2] - hip[2]
    dist = math.hypot(vy, vz)
    D = min(dist, 2 * LEG_L - 0.05)
    phi = math.degrees(math.atan2(vy, -vz))
    alpha = math.degrees(math.acos(D / (2 * LEG_L)))
    th1, th2 = phi - alpha, phi + alpha
    return (
        [round(th1 - pe[0], 3), 0.0, 0.0],
        [round(2 * alpha, 3), 0.0, 0.0],
        [round(-th2 + toe, 3), 0.0, 0.0],
        round(dist - D, 3),
    )


# --- 腕: キーフレーム毎の 2 ボーン IK（握り点＋肘ポール）
ARM = {
    "R": {"ua": "UpperArm_R", "fa": "Forearm_R", "hand": "Hand_R", "grip": W_H.copy(), "pole": (-0.5, 0.8, -0.3)},
    "L": {"ua": "UpperArm_L", "fa": "Forearm_L", "hand": "Hand_L", "grip": np.array([72.5, 41.5, 37.5]), "pole": (0.5, 0.8, -0.3)},
}


def _spec_point(spec, wpos, wrot):
    """('S'|'P'|'W', x, y, z) → ワールド点。S/P は Spine/Pelvis 局所（静止座標で指定）。"""
    frame, x, y, z = spec
    p = np.array([x, y, z], dtype=float)
    if frame == "W":
        return p
    bone = {"S": "Spine", "P": "Pelvis"}[frame]
    return wpos[bone] + _qmat(wrot[bone]) @ (p - PIVOT[bone])


def _arm_ik(pose: dict, side: str, target_w, pole_local, prev_ua, prev_fa):
    a = ARM[side]
    wpos, wrot = fk_pose(pose)
    sh = wpos[a["ua"]]
    Rsp = _qmat(wrot["Spine"])
    u0 = PIVOT[a["fa"]] - PIVOT[a["ua"]]
    f0 = a["grip"] - PIVOT[a["fa"]]
    Lu, Lf = float(np.linalg.norm(u0)), float(np.linalg.norm(f0))
    n0 = np.cross(u0, f0)
    d = np.asarray(target_w, dtype=float) - sh
    dist = float(np.linalg.norm(d))
    dirv = d / max(dist, 1e-6)
    D = float(np.clip(dist, abs(Lu - Lf) + 0.5, (Lu + Lf) * 0.97))
    cos_a = (Lu * Lu + D * D - Lf * Lf) / (2 * Lu * D)
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    pole = Rsp @ _unit(pole_local)
    p = pole - dirv * float(pole @ dirv)
    p = p / max(np.linalg.norm(p), 1e-6)
    elbow = sh + Lu * (cos_a * dirv + sin_a * p)
    wrist = sh + D * dirv
    u1, f1 = elbow - sh, wrist - elbow
    n1 = np.cross(u1, f1)
    Rua = _frame(u1, n1) @ _frame(u0, n0).T
    Rfa = _frame(f1, n1) @ _frame(f0, n0).T
    e_ua = _closest_euler(Rsp.T @ Rua, prev_ua)
    e_fa = _closest_euler(Rua.T @ Rfa, prev_fa)
    return e_ua, e_fa, round(dist - D, 2)


# --- 武器エイム（柄軸 A＋刃向き E をワールドで指定）
Z_UP = np.array([0.0, 0.0, 1.0])
X_AX = np.array([1.0, 0.0, 0.0])


def ccw(A):
    """上から見て反時計回り（キャラの右 → 左）の水平薙ぎ: 刃は進行方向を向く。"""
    return np.cross(Z_UP, A)


def cw(A):
    """上から見て時計回り（キャラの左 → 右）の水平薙ぎ。"""
    return np.cross(-Z_UP, A)


def about(n):
    """回転軸 n まわりの振り（刃は n×A 方向＝進行方向）。"""
    n = _unit(n)
    return lambda A: np.cross(n, A)


def cleave(A):
    """縦の振り下ろし（+X 軸まわり: 上 → 前 → 下）。"""
    return np.cross(X_AX, A)


WPTS: np.ndarray | None = None  # 武器ボクセル中心（静止座標）。床エイムの解法に使う


def _edge_vec(E, A):
    e = E(A) if callable(E) else np.asarray(E, dtype=float)
    e = e - A * float(e @ A)
    if np.linalg.norm(e) < 1e-4:
        e = np.cross(A, X_AX)
    return _unit(e)


def _weapon_min_z(grip_w, A, E):
    R = _frame(A, E) @ W_REST.T
    return float(grip_w[2] + ((WPTS - W_H) @ R.T)[:, 2].min() - 0.5)


def _resolve_aim(aim, pose):
    """('dir', A, E) または ('floor', (hx, hy), 最下点 z, E) → (A, E)。"""
    if aim[0] == "dir":
        A = _unit(aim[1])
        return A, _edge_vec(aim[2], A)
    _, heading, tip_z, efn = aim
    h = _unit([heading[0], heading[1], 0.0])
    wpos, _ = fk_pose(pose)
    g = wpos["Weapon_R"]
    lo, hi = -88.0, 70.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        A = np.array([h[0] * math.cos(math.radians(mid)), h[1] * math.cos(math.radians(mid)), math.sin(math.radians(mid))])
        if _weapon_min_z(g, A, _edge_vec(efn, A)) > tip_z:
            hi = mid
        else:
            lo = mid
    A = np.array([h[0] * math.cos(math.radians(hi)), h[1] * math.cos(math.radians(hi)), math.sin(math.radians(hi))])
    return A, _edge_vec(efn, A)


def _weapon_euler(pose: dict, A, E, prev):
    _, wrot = fk_pose(pose)
    Rp = _qmat(wrot["Hand_R"])
    Rw = _frame(A, E) @ W_REST.T
    return _closest_euler(Rp.T @ Rw, prev)


# ---------------------------------------------------------------------------
# キーフレーム解決（脚 IK・腕 IK・武器エイムをキー毎に解き、補間は sample_track に任せる）
# ---------------------------------------------------------------------------
def K(frame, pose, legs, grip, aim, lh=None, ease=None, pole_r=None, pole_l=None):
    kf = {"frame": frame, "pose": pose, "legs": legs, "grip": grip, "aim": aim, "lh": lh}
    if ease:
        kf["ease"] = ease
    if pole_r is not None:
        kf["pole_r"] = pole_r
    if pole_l is not None:
        kf["pole_l"] = pole_l
    return kf


def B(pel, pel_off, spi, head, **extra) -> dict:
    pose = {
        "Pelvis": {"euler": list(pel), "offset": list(pel_off)},
        "Spine": {"euler": list(spi)},
        "Head": {"euler": list(head)},
    }
    for bone, e in extra.items():
        pose[bone] = {"euler": list(e)}
    return pose


def _to_spine_local(p_world, wpos, wrot) -> list:
    return (PIVOT["Spine"] + _qmat(wrot["Spine"]).T @ (np.asarray(p_world, dtype=float) - wpos["Spine"])).tolist()


def _sampled(keyframes: list[dict], values: list, frames: int) -> np.ndarray:
    """キー毎の 3 ベクトルを sample_track（キーの ease 付き）で全フレームへ展開する。"""
    keys = []
    for kf, v in zip(keyframes, values):
        k = {"frame": kf["frame"], "euler": list(map(float, v))}
        if "ease" in kf:
            k["ease"] = kf["ease"]
        keys.append(k)
    return np.array([s["euler"] for s in sample_track(keys, frames, 24)], dtype=float)


def _resolve_keyframes(keyframes: list[dict], hair_keys: list, frames: int) -> dict[str, list[dict]]:
    """キーポーズ＋IK 目標を sample_track の緩急で全フレームへ補間し、フレーム毎に脚/腕 IK・武器エイムを解く。

    1) キー毎: 脚 IK → 右腕 IK → 武器エイム（床エイムは最下点 z を二分探索）を解き、
       握り点・左手目標（柄上の点を含む）を Spine 局所座標へ、武器方向を (A, E) ベクトルへ確定する。
    2) 体幹ボーンのオイラー・骨盤オフセット・足首目標・握り点・肘ポール・A/E を sample_track で補間。
    3) フレーム毎に IK とエイムを解き直し、毎フレームキー（linear）として出力する。
    """
    has_lh = all(kf.get("lh") is not None for kf in keyframes)
    key_grip, key_lh, key_A, key_E, key_pr, key_pl = [], [], [], [], [], []
    for kf in keyframes:
        pose = copy.deepcopy(kf["pose"])
        for side in ("L", "R"):
            dy, lift, *rest = kf["legs"][side]
            th, sh, ft, _ = _leg_ik(pose, side, dy, lift, rest[0] if rest else 0.0)
            pose[f"Thigh_{side}"], pose[f"Shin_{side}"], pose[f"Foot_{side}"] = {"euler": th}, {"euler": sh}, {"euler": ft}
        wpos, wrot = fk_pose(pose)
        tgt = _spec_point(kf["grip"], wpos, wrot)
        key_grip.append(_to_spine_local(tgt, wpos, wrot))
        pr = kf.get("pole_r", ARM["R"]["pole"])
        e_ua, e_fa, _ = _arm_ik(pose, "R", tgt, pr, [0, 0, 0], [0, 0, 0])
        pose["UpperArm_R"], pose["Forearm_R"] = {"euler": e_ua}, {"euler": e_fa}
        A, E = _resolve_aim(kf["aim"], pose)
        key_A.append(A)
        key_E.append(E)
        key_pr.append(_unit(pr))
        key_pl.append(_unit(kf.get("pole_l", ARM["L"]["pole"])))
        if has_lh:
            lh = kf["lh"]
            pose["Weapon_R"] = {"euler": _weapon_euler(pose, A, E, [0, 0, 0])}
            wpos, wrot = fk_pose(pose)
            if lh[0] == "haft":
                ltgt = wpos["Weapon_R"] + _qmat(wrot["Weapon_R"]) @ (W_A0 * lh[1])
            else:
                ltgt = _spec_point(lh, wpos, wrot)
            key_lh.append(_to_spine_local(ltgt, wpos, wrot))

    # 体幹＋FK 指定ボーンのキー列（sample_track で補間）
    fk_bones = sorted({b for kf in keyframes for b in kf["pose"]})
    body = {}
    for bone in fk_bones:
        keys = []
        for kf in keyframes:
            src = kf["pose"].get(bone, {})
            k = {"frame": kf["frame"], "euler": list(src.get("euler", (0.0, 0.0, 0.0)))}
            if bone == "Pelvis":
                k["offset"] = list(src.get("offset", (0.0, 0.0, 0.0)))
            if "ease" in kf:
                k["ease"] = kf["ease"]
            keys.append(k)
        body[bone] = sample_track(keys, frames, 24)
    legs = {s: _sampled(keyframes, [list(kf["legs"][s]) + [0.0] * (3 - len(kf["legs"][s])) for kf in keyframes], frames) for s in ("L", "R")}
    grip = _sampled(keyframes, key_grip, frames)
    sA = _sampled(keyframes, key_A, frames)
    sE = _sampled(keyframes, key_E, frames)
    spr = _sampled(keyframes, key_pr, frames)
    spl = _sampled(keyframes, key_pl, frames)
    slh = _sampled(keyframes, key_lh, frames) if has_lh else None

    out: dict[str, list[dict]] = {}
    prev: dict[str, list] = {}

    def emit(bone, f, euler, offset=None):
        k = {"frame": f, "euler": [round(float(v), 3) for v in euler], "ease": "linear"}
        if offset is not None:
            k["offset"] = [round(float(v), 3) for v in offset]
        out.setdefault(bone, []).append(k)
        prev[bone] = list(euler)

    for f in range(frames + 1):
        pose = {b: {"euler": body[b][f]["euler"]} for b in fk_bones}
        pose["Pelvis"]["offset"] = body["Pelvis"][f]["offset"]
        for side in ("L", "R"):
            dy, lift, toe = legs[side][f]
            th, sh, ft, _ = _leg_ik(pose, side, dy, lift, toe)
            pose[f"Thigh_{side}"], pose[f"Shin_{side}"], pose[f"Foot_{side}"] = {"euler": th}, {"euler": sh}, {"euler": ft}
        wpos, wrot = fk_pose(pose)
        tgt = _spec_point(("S", *grip[f]), wpos, wrot)
        e_ua, e_fa, _ = _arm_ik(pose, "R", tgt, spr[f], prev.get("UpperArm_R", [0, 0, 0]), prev.get("Forearm_R", [0, 0, 0]))
        pose["UpperArm_R"], pose["Forearm_R"] = {"euler": e_ua}, {"euler": e_fa}
        A = _unit(sA[f])
        E = _edge_vec(sE[f], A)
        pose["Weapon_R"] = {"euler": _weapon_euler(pose, A, E, prev.get("Weapon_R", [0, 0, 0]))}
        if has_lh:
            ltgt = _spec_point(("S", *slh[f]), wpos, wrot)
            e_ua, e_fa, _ = _arm_ik(pose, "L", ltgt, spl[f], prev.get("UpperArm_L", [0, 0, 0]), prev.get("Forearm_L", [0, 0, 0]))
            pose["UpperArm_L"], pose["Forearm_L"] = {"euler": e_ua}, {"euler": e_fa}
        for bone, v in pose.items():
            emit(bone, f, v["euler"], v.get("offset") if bone == "Pelvis" else None)

    # 後ろ髪: 遅れて追従するキー（sample_track）＋頭の局所回転を打ち消して背中側に留める補正
    hk = [{"frame": fr, "euler": list(e), **({"ease": ez} if ez else {})} for fr, e, ez in hair_keys]
    hs = sample_track(hk, frames, 24)
    for f in range(frames + 1):
        hx, hy, hz = hs[f]["euler"]
        head = out["Head"][f]["euler"]
        hx = min(30.0, max(0.0, hx + max(0.0, -head[0])))
        hz = hz - 0.85 * head[2]
        emit("LongHair", f, [hx, hy - 0.85 * head[1], hz])
    return out


# ---------------------------------------------------------------------------
# アニメーション: 7 クリップ（24fps, 溜め「間」→ 斬撃スナップ → 残心）
# ---------------------------------------------------------------------------
IDLE_LEGS = {"L": (-5.0, 0.0), "R": (5.0, 0.0)}


def _idle_kf(frame, b=0.0, ease=None):
    return K(
        frame,
        B([3.0 + 1.0 * b, 0.0, -10.0], [0.0, 0.5, -1.6 - 0.7 * b], [2.0 + 1.5 * b, 0.0, 4.0], [-2.0 + 1.0 * b, 0.0, 6.0 - 1.0 * b]),
        IDLE_LEGS,
        ("S", 27.0, 37.0, 42.0 + 0.6 * b),
        ("dir", [-0.30, -0.38 - 0.04 * b, 0.87], [-1.0, -0.35, 0.0]),
        lh=("S", 63.0, 42.0, 45.0 - 0.4 * b),
        pole_l=(1.0, 0.25, -0.2),
        ease=ease,
    )


def build_animation_config() -> dict:
    clips = {}

    # 0) Idle（48f loop）: 鬼刃を右脇に構えた不敵な呼吸＋左手は腰
    idle = _resolve_keyframes(
        [_idle_kf(0, 0.0), _idle_kf(24, 1.0), _idle_kf(48, 0.0)],
        [(0, (2.0, 0.0, -1.0), None), (14, (5.0, 0.0, 1.5), None), (34, (1.5, 0.0, -1.5), None), (48, (2.0, 0.0, -1.0), None)], 48,
    )
    clips["Idle"] = {"frames": 48, "loop": True, "peak": 24, "bones": idle}

    # 1) Walk（24f loop）: 鬼刃を右肩に担いだ前傾の駆け足（IK 接地の足運び）
    foot_cycle = {
        0: (-10.0, 0.0, -10.0), 3: (-5.0, 0.0, -3.0), 6: (0.0, 0.0, 0.0), 9: (5.0, 0.0, 5.0),
        12: (10.0, 1.0, 16.0), 15: (5.0, 5.5, 6.0), 18: (-3.0, 7.0, -6.0), 21: (-9.0, 3.5, -12.0),
    }
    bob = {0: -4.4, 3: -3.6, 6: -2.6, 9: -3.0, 12: -4.4, 15: -3.6, 18: -2.6, 21: -3.0}
    walk_kfs = []
    for f in range(0, 25, 3):
        ph = math.pi * f / 12.0
        walk_kfs.append(K(
            f,
            B([8.0, 0.0, -7.0 * math.cos(ph)], [0.0, 0.0, bob[f % 24]], [6.0, 0.0, 9.0 * math.cos(ph)], [-7.0, 0.0, -2.0 * math.cos(ph)],
              UpperArm_L=[30.0 * math.cos(ph), 0.0, -4.0], Forearm_L=[-46.0 - 6.0 * math.sin(ph), 0.0, 0.0]),
            {"L": foot_cycle[f % 24], "R": foot_cycle[(f + 12) % 24]},
            ("S", 27.0, 36.0, 54.0 + 0.8 * math.sin(2 * ph)),
            ("dir", [-0.20, 0.55, 0.81], [-1.0, 0.0, 0.0]),
            pole_r=(-0.7, 0.2, -0.7),
        ))
    walk_hair = []
    for f in range(0, 25, 3):
        ph = math.pi * (f - 2) / 12.0
        walk_hair.append((f, (8.0 + 2.5 * math.sin(2 * ph), 0.0, 5.0 * math.cos(ph)), None))
    clips["Walk"] = {"frames": 24, "loop": True, "peak": 6, "bones": _resolve_keyframes(walk_kfs, walk_hair, 24)}

    # 2) Combo1_Slash（28f）: 踏み込み右 → 左の水平薙ぎ（小さな溜め → スナップ → 残心）
    st = {"L": (-5.0, 0.0), "R": (5.0, 0.0)}
    lunge = {"L": (-13.0, 0.0), "R": (6.0, 0.0)}
    c1 = [
        _idle_kf(0, 0.0),
        K(5, B([4, 0, -20], [0, 1.5, -3.0], [0, 0, -10], [-4, 0, 26]), {"L": (-4.0, 2.5), "R": (5.0, 0.0)},
          ("S", 20.0, 47.0, 52.0), ("dir", [-0.85, 0.45, 0.28], ccw), lh=("S", 66.0, 30.0, 52.0), ease="smooth",
          pole_r=(-0.6, 0.0, -0.8)),
        K(7, B([8, 0, -2], [0, -2.0, -3.5], [3, 0, 0], [-6, 0, 8]), {"L": (-9.0, 0.6), "R": (5.0, 0.0)},
          ("S", 27.0, 30.0, 52.0), ("dir", [-0.90, -0.42, 0.10], ccw), lh=("S", 68.0, 38.0, 50.0), ease="linear"),
        K(9, B([10, 0, 18], [0, -5.0, -4.5], [4, 0, 14], [-8, 0, -24]), lunge,
          ("S", 42.0, 22.0, 52.0), ("dir", [0.30, -0.95, 0.04], ccw), lh=("S", 70.0, 50.0, 48.0), ease="snap"),
        K(12, B([9, 0, 26], [0, -5.5, -4.6], [4, 0, 20], [-8, 0, -34]), lunge,
          ("S", 46.0, 22.0, 54.0), ("dir", [0.94, -0.30, -0.02], ccw), lh=("S", 70.0, 54.0, 48.0), ease="ease_out"),
        K(20, B([7, 0, 22], [0, -5.0, -4.2], [3, 0, 17], [-6, 0, -28]), lunge,
          ("S", 45.0, 23.0, 53.0), ("dir", [0.88, -0.36, -0.30], [0.3, 0.6, -0.4]), lh=("S", 68.0, 52.0, 48.0), ease="smooth"),
        _idle_kf(28, 0.0, ease="smooth"),
    ]
    c1_hair = [(0, (2, 0, -1), None), (6, (4, 0, 7), None), (10, (6, 0, -6), "ease_out"), (14, (16, 0, -14), None),
               (22, (6, 0, -6), None), (28, (2, 0, -1), None)]
    clips["Combo1_Slash"] = {"frames": 28, "loop": False, "peak": 9, "bones": _resolve_keyframes(c1, c1_hair, 28)}

    # 3) Combo2_Reverse（30f）: 逆胴から捻り戻す左下 → 右上の切り上げ（Combo1 の振り抜きから繋がる）
    n2 = (-0.707, 0.0, -0.707)
    c2 = [
        _idle_kf(0, 0.0),
        K(4, B([8, 0, 22], [0, -2.0, -3.5], [6, 0, 14], [-6, 0, -28]), {"L": (-8.0, 0.0), "R": (5.0, 0.0)},
          ("S", 44.0, 30.0, 45.0), ("dir", [0.75, 0.25, -0.45], about(n2)), lh=("S", 64.0, 36.0, 50.0), ease="smooth"),
        K(7, B([8, 0, 8], [0, -3.0, -3.8], [5, 0, 5], [-7, 0, -10]), {"L": (-10.0, 0.0), "R": (5.5, 0.0)},
          ("S", 41.0, 26.0, 47.0), ("dir", [0.55, -0.80, -0.20], about(n2)), lh=("S", 66.0, 40.0, 50.0), ease="ease_in"),
        K(9, B([7, 0, -8], [0, -4.5, -3.6], [1, 0, -6], [-9, 0, 12]), {"L": (-12.0, 0.0), "R": (6.0, 0.0)},
          ("S", 33.0, 25.0, 58.0), ("dir", [-0.30, -0.85, 0.42], about(n2)), lh=("S", 66.0, 42.0, 50.0), ease="linear",
          pole_r=(-0.9, 0.3, -0.2)),
        K(11, B([6, 0, -22], [0, -5.0, -3.2], [-4, 0, -16], [-10, 0, 26]), {"L": (-12.0, 0.0), "R": (6.0, 0.0)},
          ("S", 27.0, 25.0, 66.0), ("dir", [-0.80, -0.22, 0.56], about(n2)), lh=("S", 66.0, 44.0, 50.0), ease="snap",
          pole_r=(-0.9, 0.3, -0.2)),
        K(14, B([4, 0, -28], [0, -4.5, -2.8], [-6, 0, -20], [-10, 0, 32]), {"L": (-12.0, 0.0), "R": (6.0, 0.0)},
          ("S", 25.0, 29.0, 70.0), ("dir", [-0.82, -0.04, 0.57], about(n2)), lh=("S", 68.0, 46.0, 50.0), ease="ease_out",
          pole_r=(-0.9, 0.3, -0.2)),
        K(22, B([3, 0, -24], [0, -4.0, -2.6], [-5, 0, -17], [-8, 0, 28]), {"L": (-12.0, 0.0), "R": (6.0, 0.0)},
          ("S", 26.0, 29.0, 68.0), ("dir", [-0.80, -0.06, 0.60], [0.4, 0.6, 0.3]), lh=("S", 66.0, 44.0, 49.0), ease="smooth",
          pole_r=(-0.9, 0.3, -0.2)),
        _idle_kf(30, 0.0, ease="smooth"),
    ]
    c2_hair = [(0, (2, 0, -1), None), (5, (6, 0, -8), None), (9, (4, 0, -6), None), (13, (12, 0, 10), "ease_out"),
               (17, (18, 0, 12), None), (25, (6, 0, 4), None), (30, (2, 0, -1), None)]
    clips["Combo2_Reverse"] = {"frames": 30, "loop": False, "peak": 11, "bones": _resolve_keyframes(c2, c2_hair, 30)}

    # 4) Combo3_Benitsuki（44f）: 右肩越しに大きく引き絞る溜め → 全身の振り下ろし（snap）→ 残心の構え
    c3 = [
        _idle_kf(0, 0.0),
        K(6, B([0, 0, -10], [0, 1.0, -2.0], [-4, 0, -4], [-4, 0, 12]), st,
          ("S", 22.0, 40.0, 70.0), ("dir", [-0.25, 0.05, 0.97], cleave), lh=("S", 66.0, 34.0, 54.0), ease="smooth",
          pole_r=(-1.0, 0.2, -0.1)),
        K(10, B([-4, 0, -14], [0, 2.0, -3.0], [-8, 0, -6], [-1, 0, 18]), st,
          ("S", 20.0, 42.0, 77.0), ("dir", [-0.30, 0.60, 0.74], cleave), lh=("S", 67.0, 32.0, 58.0), ease="smooth",
          pole_r=(-1.0, 0.2, -0.1)),
        K(14, B([-6, 0, -16], [0, 2.6, -3.5], [-11, 0, -7], [2, 0, 22]), {"L": (-6.0, 0.0), "R": (6.0, 0.0)},
          ("S", 19.0, 43.0, 78.0), ("dir", [-0.38, 0.75, -0.54], cleave), lh=("S", 68.0, 30.0, 62.0), ease="smooth",
          pole_r=(-1.0, 0.2, -0.1)),
        K(20, B([-7, 0, -18], [0, 3.0, -3.8], [-12, 0, -8], [3, 0, 25]), {"L": (-6.0, 0.0), "R": (6.0, 0.0)},
          ("S", 19.0, 43.5, 78.0), ("dir", [-0.38, 0.78, -0.50], cleave), lh=("S", 68.0, 29.0, 63.0), ease="smooth",
          pole_r=(-1.0, 0.2, -0.1)),
        K(22, B([-2, 0, -8], [0, 1.0, -3.6], [-6, 0, -4], [-2, 0, 12]), {"L": (-9.0, 1.0), "R": (6.5, 0.0)},
          ("S", 22.0, 40.0, 80.0), ("dir", [-0.25, 0.20, 0.95], cleave), lh=("S", 68.0, 32.0, 58.0), ease="ease_in",
          pole_r=(-1.0, 0.2, -0.1)),
        K(23, B([6, 0, 2], [0, -2.5, -4.6], [4, 0, 3], [-8, 0, -4]), {"L": (-12.0, 0.5), "R": (7.0, 0.0)},
          ("S", 28.0, 28.0, 72.0), ("dir", [-0.18, -0.62, 0.76], cleave), lh=("S", 68.0, 30.0, 54.0), ease="linear",
          pole_r=(-1.0, 0.2, -0.1)),
        K(25, B([16, 0, 14], [0, -7.0, -6.0], [14, 0, 10], [-14, 0, -18]), {"L": (-15.0, 0.0), "R": (8.0, 0.0, 8.0)},
          ("S", 34.0, 22.0, 50.0), ("floor", (-0.08, -1.0), 3.0, cleave), lh=("S", 68.0, 34.0, 46.0), ease="snap"),
        K(28, B([14, 0, 12], [0, -6.5, -5.6], [12, 0, 9], [-12, 0, -16]), {"L": (-15.0, 0.0), "R": (8.0, 0.0, 8.0)},
          ("S", 33.0, 23.0, 51.0), ("floor", (-0.08, -1.0), 4.5, cleave), lh=("S", 69.0, 40.0, 47.0), ease="ease_out"),
        K(34, B([10, 0, 6], [0, -6.0, -5.0], [8, 0, 4], [-8, 0, -8]), {"L": (-15.0, 0.0), "R": (8.0, 0.0, 8.0)},
          ("S", 25.0, 34.0, 45.0), ("dir", [-0.60, -0.50, -0.50], [0.0, -1.0, 0.0]), lh=("S", 66.0, 50.0, 50.0), ease="smooth"),
        K(38, B([10, 0, 6], [0, -5.8, -4.9], [8, 0, 4], [-8, 0, -8]), {"L": (-15.0, 0.0), "R": (8.0, 0.0, 8.0)},
          ("S", 25.0, 34.0, 45.5), ("dir", [-0.60, -0.50, -0.48], [0.0, -1.0, 0.0]), lh=("S", 66.0, 50.0, 50.0), ease="smooth"),
        _idle_kf(44, 0.0, ease="smooth"),
    ]
    c3_hair = [(0, (2, 0, -1), None), (8, (2, 0, 4), None), (14, (4, 0, 10), None), (21, (4, 0, 12), None),
               (24, (0, 0, 2), None), (27, (26, 0, -12), "ease_out"), (31, (30, 0, -8), None), (37, (10, 0, -3), None),
               (44, (2, 0, -1), None)]
    clips["Combo3_Benitsuki"] = {"frames": 44, "loop": False, "peak": 25, "bones": _resolve_keyframes(c3, c3_hair, 44)}

    # 5) Iai_Flash（42f）: 右腰後ろへ刃を寝かせた低い静の構え → 地を滑る踏み込みの閃光一文字（右 → 左）→ 残心 → 血振り
    iai_st = {"L": (-9.0, 0.0), "R": (7.0, 0.0, 4.0)}
    iai_lunge = {"L": (-16.0, 0.0), "R": (9.0, 0.0, 10.0)}
    sheath = ("dir", [-0.36, 0.90, -0.26], ccw)
    c5 = [
        _idle_kf(0, 0.0),
        K(4, B([6, 0, -16], [0, 1.0, -4.0], [6, 0, -6], [-8, 0, 16]), {"L": (-7.0, 0.0), "R": (6.0, 0.0, 2.0)},
          ("S", 24.0, 44.0, 48.0), ("dir", [-0.45, 0.55, 0.70], ccw), lh=("S", 66.0, 32.0, 50.0), ease="smooth"),
        K(8, B([10, 0, -30], [0, 1.5, -7.0], [12, 0, -8], [-16, 0, 32]), iai_st,
          ("P", 26.0, 39.0, 40.0), sheath, lh=("S", 66.0, 28.0, 48.0), ease="smooth", pole_r=(-0.8, 0.2, -0.6)),
        K(16, B([10, 0, -31], [0, 1.6, -7.3], [12, 0, -9], [-16, 0, 33]), iai_st,
          ("P", 26.0, 39.0, 39.5), sheath, lh=("S", 66.0, 28.0, 47.5), ease="smooth", pole_r=(-0.8, 0.2, -0.6)),
        K(18, B([11, 0, -29], [0, 2.0, -7.8], [13, 0, -8], [-16, 0, 31]), iai_st,
          ("P", 26.0, 39.5, 39.0), ("dir", [-0.48, 0.84, -0.24], ccw), lh=("S", 66.0, 29.0, 47.0), ease="ease_in",
          pole_r=(-0.8, 0.2, -0.6)),
        K(20, B([9, 0, -12], [0, -5.0, -7.0], [9, 0, -4], [-12, 0, 12]), {"L": (-13.0, 0.6), "R": (8.0, 0.0, 6.0)},
          ("S", 24.0, 32.0, 48.0), ("dir", [-0.88, -0.45, -0.10], ccw), lh=("S", 68.0, 40.0, 50.0), ease="linear",
          pole_r=(-0.8, 0.2, -0.6)),
        K(21, B([8, 0, 6], [0, -8.5, -6.8], [8, 0, 4], [-10, 0, -10]), iai_lunge,
          ("S", 34.0, 23.0, 49.0), ("dir", [-0.05, -1.0, -0.06], ccw), lh=("S", 70.0, 50.0, 52.0), ease="linear"),
        K(23, B([8, 0, 32], [0, -12.0, -6.6], [6, 0, 16], [-10, 0, -40]), iai_lunge,
          ("S", 45.0, 23.0, 51.0), ("dir", [0.97, -0.22, -0.05], ccw), lh=("S", 70.0, 56.0, 54.0), ease="snap"),
        K(31, B([7, 0, 30], [0, -11.5, -6.3], [5, 0, 15], [-9, 0, -38]), iai_lunge,
          ("S", 44.5, 23.5, 50.5), ("dir", [0.95, -0.25, -0.18], [0.0, 0.0, -1.0]), lh=("S", 70.0, 55.0, 53.0), ease="smooth"),
        K(35, B([7, 0, 26], [0, -11.0, -6.0], [5, 0, 12], [-8, 0, -32]), iai_lunge,
          ("S", 43.0, 25.0, 48.0), ("dir", [0.72, -0.30, -0.62], [-0.2, -0.9, 0.0]), lh=("S", 68.0, 52.0, 51.0), ease="snap"),
        _idle_kf(42, 0.0, ease="smooth"),
    ]
    c5_hair = [(0, (2, 0, -1), None), (8, (6, 0, -4), None), (16, (5, 0, -4), None), (20, (3, 0, 6), None),
               (24, (34, 0, -16), "ease_out"), (28, (28, 0, -10), None), (35, (10, 0, -4), None), (42, (2, 0, -1), None)]
    clips["Iai_Flash"] = {"frames": 42, "loop": False, "peak": 22, "bones": _resolve_keyframes(c5, c5_hair, 42)}

    # 6) Spear_Summon（44f）: 鬼刃を天へ掲げる詠唱 → 切先を地へ叩きつけ鬼槍を召喚 → 圧し込む残心 → 振り払い
    c6 = [
        _idle_kf(0, 0.0),
        K(8, B([-4, 0, -8], [0, 1.0, -1.0], [-10, 0, -4], [-12, 0, 10]), st,
          ("S", 21.0, 42.0, 82.0), ("dir", [-0.08, 0.05, 1.0], [0.0, -1.0, 0.0]), lh=("S", 76.0, 40.0, 76.0),
          ease="ease_out", pole_r=(-1.0, 0.3, 0.0), pole_l=(1.0, 0.3, 0.0)),
        K(14, B([-5, 0, -8], [0, 1.2, -0.6], [-12, 0, -4], [-14, 0, 10]), st,
          ("S", 21.0, 42.0, 83.0), ("dir", [-0.08, 0.04, 1.0], [0.0, -1.0, 0.0]), lh=("S", 77.0, 40.0, 78.0),
          ease="smooth", pole_r=(-1.0, 0.3, 0.0), pole_l=(1.0, 0.3, 0.0)),
        K(17, B([4, 0, -4], [0, -1.0, -3.0], [0, 0, -2], [-8, 0, 6]), {"L": (-9.0, 1.0), "R": (7.0, 0.0)},
          ("S", 26.0, 30.0, 74.0), ("dir", [-0.06, -0.55, 0.83], cleave), lh=("S", 72.0, 34.0, 66.0),
          ease="ease_in", pole_r=(-1.0, 0.3, 0.0), pole_l=(1.0, 0.3, 0.0)),
        K(18, B([10, 0, 0], [0, -2.5, -5.0], [6, 0, 0], [-14, 0, 2]), {"L": (-10.0, 0.5), "R": (7.5, 0.0, 3.0)},
          ("S", 33.0, 24.0, 62.0), ("dir", [-0.04, -0.95, 0.30], cleave), lh=("S", 70.0, 30.0, 56.0),
          ease="linear", pole_r=(-1.0, 0.3, -0.3), pole_l=(1.0, 0.3, -0.3)),
        K(20, B([20, 0, 6], [0, -5.0, -9.0], [16, 0, 2], [-24, 0, -6]), {"L": (-11.0, 0.0), "R": (8.0, 0.0, 6.0)},
          ("S", 38.0, 22.0, 46.0), ("floor", (0.0, -1.0), 1.5, cleave), lh=("S", 66.0, 28.0, 44.0), ease="snap"),
        K(22, B([21, 0, 6], [0, -5.0, -9.6], [17, 0, 2], [-25, 0, -6]), {"L": (-11.0, 0.0), "R": (8.0, 0.0, 6.0)},
          ("S", 38.0, 22.0, 45.0), ("floor", (0.0, -1.0), 1.0, cleave), lh=("S", 66.0, 28.0, 43.0), ease="ease_out"),
        K(24, B([20, 0, 6], [0, -5.0, -9.1], [16, 0, 2], [-24, 0, -6]), {"L": (-11.0, 0.0), "R": (8.0, 0.0, 6.0)},
          ("S", 38.0, 22.0, 46.0), ("floor", (0.0, -1.0), 1.5, cleave), lh=("S", 66.0, 28.0, 44.0), ease="smooth"),
        K(32, B([19, 0, 6], [0, -4.8, -8.8], [15, 0, 2], [-23, 0, -6]), {"L": (-11.0, 0.0), "R": (8.0, 0.0, 6.0)},
          ("S", 38.0, 22.5, 46.5), ("floor", (0.0, -1.0), 1.8, cleave), lh=("S", 66.0, 29.0, 45.0), ease="smooth"),
        K(37, B([4, 0, -12], [0, -2.0, -3.0], [2, 0, -8], [-6, 0, 16]), {"L": (-8.0, 0.0), "R": (6.0, 0.0)},
          ("S", 24.0, 40.0, 60.0), ("dir", [-0.70, -0.20, 0.68], ccw), lh=("S", 68.0, 44.0, 50.0), ease="ease_out"),
        _idle_kf(44, 0.0, ease="smooth"),
    ]
    c6_hair = [(0, (2, 0, -1), None), (8, (1, 0, 0), None), (14, (1, 0, 2), None), (19, (2, 0, 0), None),
               (22, (26, 0, 0), "ease_out"), (27, (18, 0, 2), None), (34, (6, 0, 0), None), (39, (10, 0, 6), None),
               (44, (2, 0, -1), None)]
    clips["Spear_Summon"] = {"frames": 44, "loop": False, "peak": 20, "bones": _resolve_keyframes(c6, c6_hair, 44)}

    if tuple(clips) != CLIP_ORDER:
        raise RuntimeError(f"クリップ順が仕様と一致しません: {list(clips)}")
    return {
        "schema_version": "1.0",
        "fps": 24,
        "description": "01_IBUKI v2 鬼姫イブキの7クリップ（Idle / Walk / Combo1_Slash / Combo2_Reverse / Combo3_Benitsuki / Iai_Flash / Spear_Summon）。脚 IK 接地＋腕 IK＋武器ワールドエイムをキー毎に解き、補間は sample_track の緩急に任せる。",
        "clips": clips,
    }


# ---------------------------------------------------------------------------
# FK 姿勢ゲート（全フレームで剛体パーツを動かし、接地・床抜け・干渉を数値検証）
# ---------------------------------------------------------------------------
BODY_CORE = ("Pelvis", "Spine", "Head", "LongHair", "Thigh_L", "Shin_L", "Foot_L", "Thigh_R", "Shin_R", "Foot_R")
HAIR_BLOCK = ("Pelvis", "Spine", "Thigh_L", "Thigh_R")
TORSO = ("Pelvis", "Spine", "Head")
ARM_R = ("UpperArm_R", "Forearm_R")
ARM_L = ("UpperArm_L", "Forearm_L")


def _cells(p: np.ndarray) -> np.ndarray:
    ci = np.floor(p).astype(np.int64) + 512
    return (ci[:, 0] << 22) | (ci[:, 1] << 11) | ci[:, 2]


def _posed(pts, wpos, wrot, names):
    out = {}
    for n in names:
        R = _qmat(wrot[n])
        out[n] = wpos[n] + (pts[n] - PIVOT[n]) @ R.T
    return out


def _quat_angle(q0, q1) -> float:
    d = abs(float(np.dot(q0, q1)))
    return math.degrees(2.0 * math.acos(min(1.0, d)))


def run_pose_gates(parts: dict, clips: dict) -> dict:
    pts = {n: np.argwhere(g > 0).astype(float) + 0.5 for n, g in parts.items()}
    report = {}
    for cname, clip in clips.items():
        n_frames = len(next(iter(clip["bones"].values())))
        foot_min, foot_lowest_max, w_min = 1e9, -1e9, 1e9
        w_hit, hair_hit, armr_hit, arml_hit = 0, 0, 0, 0
        w_hit_f, max_rate, rate_bone = -1, 0.0, ""
        prev_q = None
        for f in range(n_frames):
            wpos, wrot = evaluate_fk(BONES, clip, f)
            posed = _posed(pts, wpos, wrot, PART_NAMES)
            fz = min(float(posed[n][:, 2].min()) - 0.5 for n in ("Foot_L", "Foot_R"))
            foot_min = min(foot_min, fz)
            foot_lowest_max = max(foot_lowest_max, fz)
            w_min = min(w_min, float(posed["Weapon_R"][:, 2].min()) - 0.5)
            core = np.unique(np.concatenate([_cells(posed[n]) for n in BODY_CORE]))
            hits = int(np.isin(_cells(posed["Weapon_R"]), core).sum())
            if hits > w_hit:
                w_hit, w_hit_f = hits, f
            blk = np.unique(np.concatenate([_cells(posed[n]) for n in HAIR_BLOCK]))
            hair_hit = max(hair_hit, int(np.isin(_cells(posed["LongHair"]), blk).sum()))
            torso = np.unique(np.concatenate([_cells(posed[n]) for n in TORSO]))
            armr_hit = max(armr_hit, int(np.isin(np.concatenate([_cells(posed[n]) for n in ARM_R]), torso).sum()))
            arml_hit = max(arml_hit, int(np.isin(np.concatenate([_cells(posed[n]) for n in ARM_L]), torso).sum()))
            if prev_q is not None:
                for b in clip["bones"]:
                    a = _quat_angle(prev_q[b], wrot[b])
                    if a > max_rate:
                        max_rate, rate_bone = a, f"{b}@f{f}"
            prev_q = {b: wrot[b] for b in clip["bones"]}
        report[cname] = {
            "frames": n_frames - 1,
            "lowest_foot_z": round(foot_min, 2),
            "max_lowest_foot_z": round(foot_lowest_max, 2),
            "lowest_weapon_z": round(w_min, 2),
            "max_weapon_body_overlap": w_hit,
            "worst_weapon_frame": w_hit_f,
            "max_hair_body_overlap": hair_hit,
            "max_armR_torso_overlap": armr_hit,
            "max_armL_torso_overlap": arml_hit,
            "max_world_rot_per_frame_deg": round(max_rate, 1),
            "fastest_bone": rate_bone,
        }
    failures = []
    for cname, r in report.items():
        if r["lowest_foot_z"] < -1.5:
            failures.append(f"{cname}: 足が床へ沈み込んでいます ({r['lowest_foot_z']})")
        if r["max_lowest_foot_z"] > 1.0:
            failures.append(f"{cname}: 両足が浮いているフレームがあります ({r['max_lowest_foot_z']})")
        if r["lowest_weapon_z"] < 0.0:
            failures.append(f"{cname}: 武器が床を突き抜けています ({r['lowest_weapon_z']})")
        if r["max_weapon_body_overlap"] > 6:
            failures.append(f"{cname}: 武器が胴/頭/髪/脚を貫通しています ({r['max_weapon_body_overlap']} cells @f{r['worst_weapon_frame']})")
        if r["max_hair_body_overlap"] > 40:
            failures.append(f"{cname}: 後ろ髪が胴/腰に食い込んでいます ({r['max_hair_body_overlap']} cells)")
        if r["max_world_rot_per_frame_deg"] > 110.0:
            failures.append(f"{cname}: 1フレームの回転が過大（オイラー補間の破綻疑い）: {r['max_world_rot_per_frame_deg']}° {r['fastest_bone']}")
    report["failures"] = failures
    return report


def debug_clip(parts: dict, clips: dict, cname: str):
    """フレーム毎の握り点・切先・最下点・干渉数を表示する（ポーズ調整用）。"""
    pts = {n: np.argwhere(g > 0).astype(float) + 0.5 for n, g in parts.items()}
    clip = clips[cname]
    n_frames = len(next(iter(clip["bones"].values())))
    prev_q = None
    for f in range(n_frames):
        wpos, wrot = evaluate_fk(BONES, clip, f)
        rot = ""
        if prev_q is not None:
            a, b = max((_quat_angle(prev_q[n], wrot[n]), n) for n in clip["bones"])
            rot = f"rot={a:.0f}:{b}"
        prev_q = dict(wrot)
        posed = _posed(pts, wpos, wrot, PART_NAMES)
        core = np.unique(np.concatenate([_cells(posed[n]) for n in BODY_CORE]))
        hit_by = {}
        wc = _cells(posed["Weapon_R"])
        for n in BODY_CORE:
            k = int(np.isin(wc, _cells(posed[n])).sum())
            if k:
                hit_by[n] = k
        Rw = _qmat(wrot["Weapon_R"])
        tip = wpos["Weapon_R"] + Rw @ (W_A0 * W_TIP_T)
        torso = np.unique(np.concatenate([_cells(posed[n]) for n in TORSO]))
        print(
            f"{cname} f{f:02d} grip={np.round(wpos['Weapon_R'], 1).tolist()} A={np.round(Rw @ W_A0, 2).tolist()} "
            f"tip={np.round(tip, 1).tolist()} wmin={float(posed['Weapon_R'][:, 2].min()) - 0.5:.1f} "
            f"hit={int(np.isin(wc, core).sum())} {hit_by} "
            f"armR={int(np.isin(np.concatenate([_cells(posed[n]) for n in ARM_R]), torso).sum())} "
            f"armL={int(np.isin(np.concatenate([_cells(posed[n]) for n in ARM_L]), torso).sum())} "
            f"hair={int(np.isin(_cells(posed['LongHair']), np.unique(np.concatenate([_cells(posed[n]) for n in HAIR_BLOCK]))).sum())} "
            f"footz={min(float(posed[n][:, 2].min()) - 0.5 for n in ('Foot_L', 'Foot_R')):.2f} {rot}"
        )


# ---------------------------------------------------------------------------
# C++ 実機撮影
# ---------------------------------------------------------------------------
def _capture(name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, title: str,
             subtitle: str | None = None, extra=()):
    out = RENDERS / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", f"{frac:.4f}", "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title,
        "--subtitle", subtitle or f"01_IBUKI v2 Demon Princess (3-Head) | Crimson-Gold Demon Blade BENITSUKI | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    return out


def _compose_strip(panels, out_name: str, crop=(350, 75, 930, 685)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(RENDERS / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(RENDERS / out_name)


def render_all(clips: dict):
    RENDERS.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    glb = GLB_PATH
    ty, o = 0.92, 2.45

    def frac(cname, frame):
        return frame / float(int(round(clips[cname]["duration"] * 24)))

    # 4面図（Idle f0）
    for name, yaw, pitch in (("front", 0, 5), ("left", 90, 5), ("back", 180, 5), ("right", -90, 5), ("quarter", 28, 20)):
        _capture(name, [glb], idx["Idle"], 0.0, yaw, pitch, f"0,{ty},0", o + (0.14 if name == "quarter" else 0.0),
                 f"01_IBUKI v2 | {name}")
    _compose_strip([("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")

    # v1 vs v2 並列比較（--preserve-scale, Idle = clip 0 は両 GLB 共通）
    if V1_GLB.exists():
        for name, yaw, pitch in (("front", 0, 6), ("quarter", 30, 20), ("back", 180, 6)):
            _capture(f"compare_v1_vs_v2_{name}", [V1_GLB, glb], 0, 0.0, yaw, pitch, "0,0.92,0", 3.3,
                     (f"01_IBUKI  v2 (left)  vs  v1 (right) | {name} (seen from behind)" if name == "back"
                      else f"01_IBUKI  v1 (left)  vs  v2 (right) | {name}"),
                     subtitle="--preserve-scale | 70 vox/m | Idle f0 | v1: Benitsuki Axe  ->  v2: Crimson-Gold Demon Blade + IK rig",
                     extra=("--spacing", "1.30"))

    # コンボのピーク帯
    combat = (
        ("peak_combo1", "Combo1_Slash", 9, -35, 30, "0,0.70,0.35", 2.9, "1. Combo1 Slash"),
        ("peak_combo2", "Combo2_Reverse", 11, -25, 16, "0,0.95,0.20", 2.9, "2. Combo2 Reverse"),
        ("peak_combo3", "Combo3_Benitsuki", 25, -68, 16, "0,0.65,0.45", 2.9, "3. Benitsuki Finisher"),
        ("peak_iai", "Iai_Flash", 22, -12, 20, "0,0.70,0.30", 3.0, "4. Shunsen Crimson Iai"),
        ("peak_summon", "Spear_Summon", 20, -65, 16, "0,0.65,0.40", 2.9, "5. Oni Spear Summon"),
    )
    panels = []
    for key, cname, f, yaw, pitch, target, oo, label in combat:
        _capture(key, [glb], idx[cname], frac(cname, f), yaw, pitch, target, oo, f"01_IBUKI v2 | {label}")
        panels.append((key, label))
    _compose_strip(panels, "combat_strip.png", crop=(300, 60, 980, 700))

    # 溜め（間）と残心の補助ショット
    extra = (
        ("anticip_combo3", "Combo3_Benitsuki", 20, -70, 14, "0,0.90,0.30", 3.0, "Benitsuki windup (Ma)"),
        ("anticip_iai", "Iai_Flash", 12, -60, 16, "0,0.60,0.20", 2.9, "Iai quiet stance"),
        ("raise_summon", "Spear_Summon", 12, -25, 12, "0,1.10,0.10", 3.2, "Spear Summon raise"),
        ("walk_mid", "Walk", 3, -60, 14, "0,0.90,0", 2.8, "Walk (shoulder carry)"),
    )
    panels = []
    for key, cname, f, yaw, pitch, target, oo, label in extra:
        _capture(key, [glb], idx[cname], frac(cname, f), yaw, pitch, target, oo, f"01_IBUKI v2 | {label}")
        panels.append((key, label))
    _compose_strip(panels, "anticipation_strip.png", crop=(300, 60, 980, 700))


# ---------------------------------------------------------------------------
def main():
    global WPTS
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-renders", action="store_true")
    parser.add_argument("--check-only", action="store_true", help="造形・リグ・姿勢ゲートのみ実行（GLB 出力なし）")
    parser.add_argument("--debug-clip", default=None, help="指定クリップのフレーム毎の姿勢を表示して終了")
    parser.add_argument("--renders-only", action="store_true", help="既存の GLB で実機撮影だけをやり直す")
    args = parser.parse_args()

    report = {}
    parts = build_ibuki_v2_parts(INDEX, report)
    verify_rig_parts(parts, BONES)
    report["verify_rig_parts"] = "passed"
    WPTS = np.argwhere(parts["Weapon_R"] > 0).astype(float) + 0.5
    anim_cfg = build_animation_config()
    clips = build_clips_from_config(anim_cfg)
    if list(clips) != list(CLIP_ORDER):
        raise RuntimeError(f"クリップ順が仕様と一致しません: {list(clips)}")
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
    if args.renders_only:
        render_all(clips)
        return

    metrics = export_rigged_humanoid_glb(
        GLB_PATH, parts, PALETTE, INDEX, BONES, clips,
        vox_per_meter=VOX_PER_METER, tile_vox=TILE_VOX,
    )
    report["glb"] = str(GLB_PATH)
    report["metrics"] = metrics
    report["bones"] = [b["name"] for b in BONES]
    report["clips"] = {n: {"frames": int(round(c["duration"] * 24)), "loop": c["loop"], "peak_frac": round(c["peak"], 3)} for n, c in clips.items()}
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "ibuki_v2_animations.json").write_text(json.dumps(anim_cfg, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT_DIR / "ibuki_v2_skeleton.json").write_text(json.dumps({"schema_version": "1.0", "vox_per_meter": VOX_PER_METER, "bones": BONES}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"ibuki_v2": metrics}, indent=2, default=str), flush=True)

    if not args.no_renders:
        render_all(clips)


if __name__ == "__main__":
    main()
