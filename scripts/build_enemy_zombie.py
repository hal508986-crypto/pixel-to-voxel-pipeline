r"""ENEMY #3 | ZOMBIE（高品質 3頭身ゾンビ）を造形 → リグ → GLB 出力 → Khronos 検証 → C++ 実機撮影まで一括実行する。

`humanoid_base3h` の 2-vox 面取りブロック＋1 vox 細部＋3D 局所 AO（`compute_clean_shading`）規約に従い、
・腐敗したティールオリーブ／灰色の肌＋露出した肋骨（胸の裂け目）＋左前腕の橈骨・尺骨
・苔むした茶×炭色のボロ布（裂けた不揃いの裾）
・乱れた黒いボサ髪の房＋禿げた頭皮
・不気味に光る琥珀色の眼＋開閉する暗い顎（Jaw ボーン）
・両手から伸びる暗紅×炭色の長い鉤爪（クォータービューでも爪攻撃が読める長さ）
を数式で積み上げる。骨格（17 ボーン）とアニメーション（Idle / Walk / ClawSwipe / FrenzyClaw）は
本スクリプト内に定義し、`humanoid_rig3h.sample_track`（build_clips_from_config 経由）で 24fps 展開する。

座標系（ボクセル空間 Z-up）: X 0..95（中心 48, +X=左, -X=右）, Y 0..95（-Y=正面）, Z 0..111（接地 Z=0）。
回転符号: +X = 前傾／膝曲げ／顎を開く, 肘曲げ・腕を前へ上げる = -X。

使い方:
  .\.venv\Scripts\python.exe scripts\build_enemy_zombie.py            # GLB 出力＋検証＋撮影
  .\.venv\Scripts\python.exe scripts\build_enemy_zombie.py --dry-run  # 造形＋リグ検証＋FK 診断のみ
  .\.venv\Scripts\python.exe scripts\build_enemy_zombie.py --no-renders
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

if __package__:
    from .humanoid_base3h import BASE_PART_NAMES, TILE_VOX, BlockCanvas, paint_shaded_colors
    from .humanoid_rig3h import (
        build_clips_from_config,
        evaluate_fk,
        export_rigged_humanoid_glb,
        quat_rotate,
        verify_rig_parts,
    )
else:
    from humanoid_base3h import BASE_PART_NAMES, TILE_VOX, BlockCanvas, paint_shaded_colors
    from humanoid_rig3h import (
        build_clips_from_config,
        evaluate_fk,
        export_rigged_humanoid_glb,
        quat_rotate,
        verify_rig_parts,
    )


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUT_DIR = OUTPUTS / "enemies" / "zombie"
GLB_PATH = OUT_DIR / "glb" / "zombie.glb"
RENDERS = OUT_DIR / "renders"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
IBUKI_GLB = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"

VOX_PER_METER = 70.0
SHAPE = (96, 96, 112)

# ---------------------------------------------------------------------------
# パレット（腐敗アンデッド Cel パレット。#120A16 の輪郭線とは別色の暗色を使う）
# ---------------------------------------------------------------------------
PALETTE = {
    # Decayed Teal-Olive / Ash-Grey Skin
    "skin_s":     (50, 66, 64),
    "skin_d":     (74, 94, 86),
    "skin_m":     (106, 128, 110),
    "skin_l":     (142, 160, 134),
    # Exposed Bone (Ribs / Radius & Ulna / Jawbone / Teeth)
    "bone_d":     (150, 140, 112),
    "bone_m":     (198, 188, 156),
    "bone_l":     (232, 224, 196),
    # Charcoal Rag Shirt
    "rag_s":      (30, 30, 36),
    "rag_d":      (46, 46, 54),
    "rag_m":      (68, 68, 76),
    "rag_l":      (96, 94, 100),
    # Mossy-Brown Rag Trousers / Rope Belt / Foot Wrap
    "moss_s":     (44, 40, 28),
    "moss_d":     (68, 62, 40),
    "moss_m":     (96, 92, 56),
    "moss_l":     (126, 122, 78),
    # Disheveled Dark Hair
    "hair_s":     (14, 16, 18),
    "hair_d":     (26, 28, 30),
    "hair_m":     (40, 43, 44),
    "hair_l":     (60, 64, 62),
    # Dark-Crimson / Charcoal Claws
    "claw_s":     (44, 16, 24),
    "claw_d":     (82, 24, 36),
    "claw_m":     (126, 38, 50),
    "claw_l":     (176, 70, 76),
    # Glowing Amber Eyes
    "eye_socket": (18, 12, 18),
    "eye_amber":  (255, 176, 36),
    "eye_core":   (255, 240, 150),
    # Mouth / Wounds / Bruises
    "mouth_dark": (34, 10, 16),
    "gum":        (98, 34, 42),
    "wound_d":    (66, 16, 26),
    "wound_m":    (122, 36, 46),
    "bruise":     (72, 70, 96),
    "rot":        (92, 112, 58),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_SKIN, M_BONE, M_RAG, M_MOSS, M_HAIR, M_CLAW = 1, 2, 3, 4, 5, 6

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_socket", "eye_amber", "eye_core", "mouth_dark", "gum",
    "wound_d", "wound_m", "bruise", "rot", "bone_m", "bone_l",
    "skin_d", "skin_s", "rag_s", "claw_l", "claw_s", "hair_d", "moss_s",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}
F = FIXED_ID

RAMPS = {
    M_SKIN: ((-0.38, -0.06, 0.40), ("skin_s", "skin_d", "skin_m", "skin_l")),
    M_BONE: ((-0.22, 0.30),        ("bone_d", "bone_m", "bone_l")),
    M_RAG:  ((-0.34, -0.04, 0.38), ("rag_s", "rag_d", "rag_m", "rag_l")),
    M_MOSS: ((-0.32, -0.04, 0.36), ("moss_s", "moss_d", "moss_m", "moss_l")),
    M_HAIR: ((-0.34, -0.02, 0.44), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_CLAW: ((-0.30, 0.00, 0.34),  ("claw_s", "claw_d", "claw_m", "claw_l")),
}

PART_NAMES = BASE_PART_NAMES + ("Jaw",)

# ---------------------------------------------------------------------------
# 骨格（17 ボーン：Root + 15 基本体節 + Jaw）
# ---------------------------------------------------------------------------
BONES = [
    {"name": "Root",       "parent": None,         "pivot": [48.0, 48.0, 0.0]},
    {"name": "Pelvis",     "parent": "Root",       "pivot": [48.0, 48.0, 44.0]},
    {"name": "Spine",      "parent": "Pelvis",     "pivot": [48.0, 48.0, 50.0]},
    {"name": "Head",       "parent": "Spine",      "pivot": [48.0, 49.0, 74.0]},
    {"name": "Jaw",        "parent": "Head",       "pivot": [48.0, 52.0, 78.0]},
    {"name": "UpperArm_L", "parent": "Spine",      "pivot": [59.0, 48.0, 66.0]},
    {"name": "Forearm_L",  "parent": "UpperArm_L", "pivot": [64.0, 48.0, 53.0]},
    {"name": "Hand_L",     "parent": "Forearm_L",  "pivot": [67.5, 48.0, 43.0]},
    {"name": "UpperArm_R", "parent": "Spine",      "pivot": [37.0, 48.0, 66.0]},
    {"name": "Forearm_R",  "parent": "UpperArm_R", "pivot": [32.0, 48.0, 53.0]},
    {"name": "Hand_R",     "parent": "Forearm_R",  "pivot": [28.5, 48.0, 43.0]},
    {"name": "Thigh_L",    "parent": "Pelvis",     "pivot": [55.0, 48.0, 40.0]},
    {"name": "Shin_L",     "parent": "Thigh_L",    "pivot": [55.0, 48.0, 25.0]},
    {"name": "Foot_L",     "parent": "Shin_L",     "pivot": [55.0, 48.0, 10.0]},
    {"name": "Thigh_R",    "parent": "Pelvis",     "pivot": [41.0, 48.0, 40.0]},
    {"name": "Shin_R",     "parent": "Thigh_R",    "pivot": [41.0, 48.0, 25.0]},
    {"name": "Foot_R",     "parent": "Shin_R",     "pivot": [41.0, 48.0, 10.0]},
]
BONE_NAMES = [b["name"] for b in BONES]


# ---------------------------------------------------------------------------
# 造形ヘルパー
# ---------------------------------------------------------------------------
def _sx(sgn: int, x: float) -> float:
    """右側（-X）基準の x 座標を左右へ写像する（sgn=-1: 右, +1: 左）。"""
    return 48.0 + sgn * (48.0 - x) if sgn > 0 else x


def _side_box(c: BlockCanvas, sgn: int, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0, overwrite=True):
    a, b = _sx(sgn, x0), _sx(sgn, x1)
    c.fine_box(min(a, b), y0, z0, max(a, b), y1, z1, part, mat, bias=bias, overwrite=overwrite)


def _side_paint(c: BlockCanvas, sgn: int, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0):
    a, b = _sx(sgn, x0), _sx(sgn, x1)
    c.paint_fine(min(a, b), y0, z0, max(a, b), y1, z1, part, mat, bias=bias)


def _side_carve(c: BlockCanvas, sgn: int, x0, y0, z0, x1, y1, z1, part=None):
    a, b = _sx(sgn, x0), _sx(sgn, x1)
    c.carve_fine(min(a, b), y0, z0, max(a, b), y1, z1, part)


def _strand(c: BlockCanvas, part, mat, x0, y0, z0, n, dx, dy, w0, w1, zdir=1, bias0=0.0, bias1=0.0,
            tip_mat=None, tip_layers=0, overwrite=True):
    """1 層ごとに xy を少しずつずらして積む房／爪。前層と必ず xy が重なるよう補正し 6 近傍連結を保証する。"""
    px = py = pw = None
    for k in range(n):
        t = k / max(1, n - 1)
        w = max(1, int(round(w0 + (w1 - w0) * t)))
        x = int(round(x0 + dx * k - w / 2.0))
        y = int(round(y0 + dy * k - w / 2.0))
        if px is not None:
            x = min(max(x, px - w + 1), px + pw - 1)
            y = min(max(y, py - w + 1), py + pw - 1)
        z = z0 + zdir * k
        m = tip_mat if (tip_mat is not None and k >= n - tip_layers) else mat
        c.fine_box(x, y, z, x + w, y + w, z + 1, part, m, bias=bias0 + (bias1 - bias0) * t, overwrite=overwrite)
        px, py, pw = x, y, w


def _jag(i: int, seq=(0, 2, 3, 1, 0, 4, 2, 1, 3, 0, 1, 5, 2, 0, 3, 1)) -> int:
    """裂けた裾のギザギザ量（決定論的パターン）。"""
    return seq[i % len(seq)]


# ---------------------------------------------------------------------------
# 1) 脚：素足（右）＋苔布巻き（左）／痩せた脛＋膝の骨張り／破れた苔色ズボン
# ---------------------------------------------------------------------------
def _sculpt_legs(c: BlockCanvas):
    for side, sx in (("R", 41.0), ("L", 55.0)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        # 足（z=0..10）：足裏・甲・足首
        c.fine_box(sx - 3.5, 39, 0, sx + 3.5, 53, 3, foot, M_SKIN, bias=-0.18)
        c.fine_box(sx - 3.0, 41, 3, sx + 3.0, 52, 6, foot, M_SKIN)
        c.fine_box(sx - 2.5, 44, 6, sx + 2.5, 51, 10, foot, M_SKIN)
        # 指（前方 y=37..39）＋指の隙間＋黒ずんだ爪
        c.fine_box(sx - 3.5, 37, 0, sx + 3.5, 39, 2, foot, M_SKIN, bias=0.04)
        for gx in (sx - 1.5, sx + 0.5):
            c.carve_fine(gx, 37, 0, gx + 1, 39, 2, foot)
        c.paint_fine(sx - 3.5, 37, 1, sx + 3.5, 38, 2, foot, F["rag_s"])
        # 甲の腐敗斑
        c.paint_fine(sx - 1, 41, 4, sx + 2, 43, 6, foot, F["rot"])

        # 脛（z=10..25）：痩せた灰緑の脛＋打撲痕
        c.fine_box(sx - 2.6, 45, 10, sx + 2.6, 51, 25, shin, M_SKIN)
        c.fine_box(sx - 3.0, 44, 22, sx + 3.0, 51, 25, shin, M_SKIN, bias=0.10)  # 膝の骨張り（下半分）
        # 太もも（z=25..40）
        c.fine_box(sx - 3.0, 44.5, 25, sx + 3.0, 51.5, 40, thigh, M_SKIN)
        c.fine_box(sx - 3.0, 44, 25, sx + 3.0, 51, 28, thigh, M_SKIN, bias=0.10)  # 膝の骨張り（上半分）

    # 右脚：膝上で千切れた短い破れズボン（裾のギザギザ）＋脛の打撲＆裂傷
    sx = 41.0
    for i, x in enumerate(range(int(sx - 4), int(sx + 4))):
        zb = 31 + _jag(i + 3)
        c.fine_box(x, 43.5, zb, x + 1, 44.5, 40, "Thigh_R", M_MOSS)
        c.fine_box(x, 51.5, zb + 1, x + 1, 52.5, 40, "Thigh_R", M_MOSS)
    for j, y in enumerate(range(44, 52)):
        zb = 31 + _jag(j + 7)
        c.fine_box(sx - 4, y, zb, sx - 3, y + 1, 40, "Thigh_R", M_MOSS)
        c.fine_box(sx + 3, y, zb + 1, sx + 4, y + 1, 40, "Thigh_R", M_MOSS)
    c.fine_box(sx - 3, 44.5, 34, sx + 3, 51.5, 40, "Thigh_R", M_MOSS)
    c.paint_fine(sx - 2, 44, 15, sx + 1, 46, 19, "Shin_R", F["bruise"])
    c.paint_fine(sx + 1, 44, 12, sx + 3, 46, 14, "Shin_R", F["wound_m"])
    c.paint_fine(sx - 2, 44, 29, sx + 2, 45, 31, "Thigh_R", F["wound_d"])

    # 左脚：脛下まで残るボロズボン（裾ギザギザ）＋足首の苔布巻き
    sx = 55.0
    for zone, (z_lo, z_hi, part) in enumerate(((17, 25, "Shin_L"), (25, 40, "Thigh_L"))):
        for i, x in enumerate(range(int(sx - 4), int(sx + 4))):
            zb = z_lo + (_jag(i + 5) if zone == 0 else 0)
            c.fine_box(x, 43.5, zb, x + 1, 44.5, z_hi, part, M_MOSS)
            c.fine_box(x, 51.5, zb + (1 if zone == 0 else 0), x + 1, 52.5, z_hi, part, M_MOSS)
        for j, y in enumerate(range(44, 52)):
            zb = z_lo + (_jag(j + 2) if zone == 0 else 0)
            c.fine_box(sx - 4, y, zb, sx - 3, y + 1, z_hi, part, M_MOSS)
            c.fine_box(sx + 3, y, zb, sx + 4, y + 1, z_hi, part, M_MOSS)
        c.fine_box(sx - 3, 44.5, z_lo + 3, sx + 3, 51.5, z_hi, part, M_MOSS)
    # 膝の裂け目から覗く灰緑の肌
    c.paint_fine(sx - 2, 43, 24, sx + 1, 45, 28, "Shin_L", F["skin_d"])
    c.paint_fine(sx - 2, 43, 25, sx + 1, 45, 28, "Thigh_L", F["skin_d"])
    # 足首の苔布巻き（Foot_L）＋垂れる布切れ
    c.fine_box(sx - 3.0, 43.5, 5, sx + 3.0, 51.5, 9, "Foot_L", M_MOSS)
    c.paint_fine(sx - 3.0, 43.5, 7, sx + 3.0, 51.5, 8, "Foot_L", F["moss_s"])
    c.fine_box(sx + 2.0, 50.5, 2, sx + 3.0, 52.5, 6, "Foot_L", M_MOSS, bias=-0.06)


# ---------------------------------------------------------------------------
# 2) Pelvis：苔色ボロ腰布＋縄ベルト＋前後に垂れる千切れ布
# ---------------------------------------------------------------------------
def _sculpt_pelvis(c: BlockCanvas):
    c.fine_box(37, 42, 38, 59, 54, 50, "Pelvis", M_MOSS)
    for cx0, cx1 in ((37, 38), (58, 59)):
        c.carve_fine(cx0, 42, 38, cx1, 43, 50, "Pelvis")
        c.carve_fine(cx0, 53, 38, cx1, 54, 50, "Pelvis")
    # 縄ベルト（z=40..43, シャツ裾の下から覗く）＋前の結び目＋垂れ紐
    c.fine_box(37, 41, 40, 59, 55, 43, "Pelvis", M_MOSS, bias=-0.12, overwrite=False)
    c.paint_fine(37, 41, 40, 59, 55, 43, "Pelvis", F["moss_s"])
    c.paint_fine(37, 41, 41, 59, 55, 42, "Pelvis", M_MOSS, bias=0.06)
    c.fine_box(51, 40, 39, 54, 42, 44, "Pelvis", M_MOSS, bias=0.14)
    _strand(c, "Pelvis", M_MOSS, 52.5, 40.5, 39, 7, 0.15, -0.05, 1.6, 1.0, zdir=-1, bias0=0.04, bias1=-0.10)
    # 前後に垂れる千切れ腰布（太ももと重ならない y 範囲、裾ギザギザ）
    for i, x in enumerate(range(43, 53)):
        zb = 31 + _jag(i + 1)
        c.fine_box(x, 41, zb, x + 1, 43, 40, "Pelvis", M_MOSS, overwrite=False)
    for i, x in enumerate(range(42, 55)):
        zb = 32 + _jag(i + 9)
        c.fine_box(x, 53, zb, x + 1, 55, 41, "Pelvis", M_MOSS, overwrite=False)
    # 腰布の泥染み
    c.paint_fine(45, 40, 33, 48, 43, 36, "Pelvis", F["moss_s"])


# ---------------------------------------------------------------------------
# 3) Spine：ゆったり破れた炭色シャツ＋肋骨の裂け目＋猫背のこぶ＋首
# ---------------------------------------------------------------------------
def _sculpt_torso(c: BlockCanvas):
    # 腰回りでたるむシャツ（Pelvis 上端を覆う）
    c.fine_box(36, 41, 50, 60, 55, 53, "Spine", M_RAG)
    for cx0, cx1 in ((36, 37), (59, 60)):
        c.carve_fine(cx0, 41, 50, cx1, 42, 53, "Spine")
        c.carve_fine(cx0, 54, 50, cx1, 55, 53, "Spine")
    # 腰の破れたシャツ裾（Pelvis 外周の 1 vox 殻、ギザギザで垂れる）
    for i, x in enumerate(range(37, 59)):
        c.fine_box(x, 41, 46 - _jag(i), x + 1, 42, 50, "Spine", M_RAG, overwrite=False)
        c.fine_box(x, 54, 46 - _jag(i + 6), x + 1, 55, 50, "Spine", M_RAG, overwrite=False)
    for j, y in enumerate(range(42, 54)):
        c.fine_box(36, y, 46 - _jag(j + 3), 37, y + 1, 50, "Spine", M_RAG, overwrite=False)
        c.fine_box(59, y, 46 - _jag(j + 11), 60, y + 1, 50, "Spine", M_RAG, overwrite=False)
    # 長く垂れる裂け布 2 本
    c.fine_box(39, 41, 36, 41, 42, 46, "Spine", M_RAG, bias=-0.06)
    c.fine_box(55, 54, 37, 57, 55, 46, "Spine", M_RAG, bias=-0.06)

    # 胴（z=53..70）：痩せた胸郭
    c.fine_box(39, 43, 53, 57, 53, 57, "Spine", M_RAG)
    c.fine_box(38, 42, 57, 58, 54, 70, "Spine", M_RAG)
    for ex0, ex1 in ((38, 39), (57, 58)):
        c.carve_fine(ex0, 42, 57, ex1, 43, 70, "Spine")
        c.carve_fine(ex0, 53, 57, ex1, 54, 70, "Spine")
    # 猫背のこぶ（背中上部の盛り上がり）
    c.fine_box(41, 54, 59, 55, 56, 69, "Spine", M_RAG, bias=0.06)
    c.carve_fine(41, 55, 59, 42, 56, 69, "Spine")
    c.carve_fine(54, 55, 59, 55, 56, 69, "Spine")
    c.fine_box(43, 56, 61, 53, 57, 68, "Spine", M_RAG, bias=0.10)
    # 背中の裂け目から覗く背骨
    c.paint_fine(46, 56, 62, 50, 58, 67, "Spine", F["wound_d"])
    for z in (62, 64, 66):
        c.paint_fine(47, 56, z, 49, 58, z + 1, "Spine", F["bone_m"])

    # 左肩：袖ごと千切れて素肌が露出（肩パッド域は肌）／右肩：ボロ半袖
    c.fine_box(36, 44, 61, 41, 52, 70, "Spine", M_RAG, overwrite=False)
    c.fine_box(55, 44, 61, 60, 52, 70, "Spine", M_SKIN, overwrite=False)
    c.paint_fine(55, 42, 63, 58, 54, 70, "Spine", M_SKIN)

    # 首元の V 字の裂け（灰緑の肌＋鎖骨）
    for z in range(64, 70):
        hw = 1 + (z - 64) * 0.8
        c.paint_fine(48 - hw, 42, z, 48 + hw, 44, z + 1, "Spine", M_SKIN)
    c.paint_fine(42, 42, 68, 54, 43, 69, "Spine", F["bone_m"])
    c.paint_fine(46, 42, 68, 50, 43, 69, "Spine", M_SKIN)

    # 胸右側の肋骨の裂け目（不定形の裂け目：肌の縁 → 傷口 → 3 vox 奥の暗部 → 奥まった肋骨＋胸骨）
    spans = {
        55: (44, 47), 56: (43, 48), 57: (42, 49), 58: (41, 49), 59: (40, 50), 60: (41, 50),
        61: (42, 50), 62: (41, 49), 63: (42, 49), 64: (42, 48), 65: (43, 48), 66: (45, 47),
    }
    for z, (x0, x1) in spans.items():
        c.paint_fine(x0 - 2, 42, z, x1 + 2, 44, z + 1, "Spine", M_SKIN, bias=-0.06)
    for z in (54, 67):
        x0, x1 = spans[z + 1] if z == 54 else spans[z - 1]
        c.paint_fine(x0 - 1, 42, z, x1 + 1, 44, z + 1, "Spine", M_SKIN, bias=-0.06)
    for z, (x0, x1) in spans.items():
        c.carve_fine(x0, 42, z, x1, 45, z + 1, "Spine")
        c.paint_fine(x0, 45, z, x1, 46, z + 1, "Spine", F["wound_d"])
        c.paint_fine(x0 - 1, 42, z, x1 + 1, 45, z + 1, "Spine", F["wound_m"])
    for z in (57, 60, 63):
        x0, x1 = spans[z]
        c.fine_box(x0, 43, z, x1, 45, z + 1, "Spine", M_BONE, bias=0.12)
        c.paint_fine(x0, 43, z, x0 + 2, 45, z + 1, "Spine", F["bone_m"])
    c.fine_box(48, 43, 56, 50, 45, 66, "Spine", M_BONE, bias=0.04)  # 胸骨
    # シャツの小さな破れ穴（肌がのぞく）
    c.paint_fine(52, 42, 54, 55, 43, 56, "Spine", F["skin_d"])
    c.paint_fine(53, 41, 51, 56, 42, 52, "Spine", F["skin_d"])
    c.paint_fine(40, 53, 55, 43, 54, 58, "Spine", F["skin_d"])
    # 首（筋張った灰緑の首＋腐敗斑）
    c.fine_box(45, 47, 70, 51, 52, 75, "Spine", M_SKIN)
    c.paint_fine(49, 47, 71, 51, 48, 73, "Spine", F["rot"])


# ---------------------------------------------------------------------------
# 4) 腕：長く垂れ下がる腕＋右ボロ袖＋左前腕の露出骨＋暗紅の長い鉤爪
# ---------------------------------------------------------------------------
def _sculpt_arms(c: BlockCanvas):
    for side, sgn in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        # 上腕（z=53..69）：肩から肘へわずかに外開き
        for iz in range(53, 69):
            cx = 36.5 - (68 - iz) * 0.30
            hw = 3.0 if iz >= 63 else 2.6
            y0, y1 = (44.5, 51.5) if iz >= 63 else (45, 51)
            mat = M_RAG if (side == "R" and iz >= 60) else M_SKIN
            _side_box(c, sgn, cx - hw, y0, iz, cx + hw, y1, iz + 1, up, mat)
        if side == "R":
            # ボロ半袖の裂けた裾
            for i, x in enumerate(range(31, 40)):
                zb = 58 + _jag(i + 4) // 2
                c.fine_box(x, 44.5, zb, x + 1, 45.5, 60, up, M_RAG, overwrite=False)
            c.paint_fine(33, 44, 64, 36, 46, 66, up, F["skin_d"])
        else:
            # 左上腕の打撲＆腐敗斑
            _side_paint(c, sgn, 32, 44, 57, 35, 46, 60, up, F["bruise"])
            _side_paint(c, sgn, 34, 50, 62, 37, 52, 65, up, F["rot"])

        # 前腕（z=43..53）
        for iz in range(43, 53):
            cx = 32.0 - (53 - iz) * 0.35
            _side_box(c, sgn, cx - 2.4, 45.5, iz, cx + 2.4, 50.5, iz + 1, fore, M_SKIN)
        if side == "L":
            # 左前腕の肉が剥げ落ち、橈骨＆尺骨が露出（後ろ半分の肉で連結を保つ）
            for iz in range(46, 51):
                cx = 32.0 - (53 - iz) * 0.35
                _side_carve(c, sgn, cx - 2.4, 45.5, iz, cx + 2.4, 48, iz + 1, fore)
                _side_paint(c, sgn, cx - 2.4, 48, iz, cx + 2.4, 49, iz + 1, fore, F["wound_d"])
                _side_box(c, sgn, cx - 2.0, 46, iz, cx - 0.5, 48, iz + 1, fore, M_BONE, bias=0.08)
                _side_box(c, sgn, cx + 0.5, 46, iz, cx + 2.0, 48, iz + 1, fore, M_BONE, bias=0.02)
            for iz in (45, 51):
                cx = 32.0 - (53 - iz) * 0.35
                _side_paint(c, sgn, cx - 2.4, 45.5, iz, cx + 2.4, 47, iz + 1, fore, F["wound_m"])
        else:
            _side_paint(c, sgn, 29, 45, 47, 31, 46, 50, fore, F["wound_m"])

        # 手（z=36..43）：骨ばった手の甲＋指 3 本＋親指
        for iz in range(39, 43):
            cx = 28.5 - (43 - iz) * 0.2
            _side_box(c, sgn, cx - 2.6, 44, iz, cx + 2.6, 52, iz + 1, hand, M_SKIN)
        hx = 27.7
        for fy in (44, 47, 50):
            _side_box(c, sgn, hx - 1.6, fy, 36, hx + 1.6, fy + 2, 39, hand, M_SKIN, bias=0.04)
        _side_box(c, sgn, hx + 1.6, 43, 37, hx + 3.6, 45, 40, hand, M_SKIN, bias=0.06)
        # 指先の黒ずみ（爪の根元）
        for fy in (44, 47, 50):
            _side_paint(c, sgn, hx - 1.6, fy, 36, hx + 1.6, fy + 2, 37, hand, F["claw_s"])

        # 暗紅×炭色の長い鉤爪（下へ伸び、先端は前方へ反る）
        for k, fy in enumerate((44, 47, 50)):
            length = 11 if k != 2 else 10
            curl = -0.24 if k == 0 else -0.20
            _strand(
                c, hand, M_CLAW, _sx(sgn, hx - 0.4), fy + 1.0, 35, length, 0.07 * (-sgn), curl, 2.0, 1.0, zdir=-1,
                bias0=-0.18, bias1=0.24, tip_mat=F["claw_l"], tip_layers=2,
            )
        # 親指の短い爪
        _strand(c, hand, M_CLAW, _sx(sgn, hx + 2.6), 43.5, 36, 6, 0.08 * (-sgn), -0.22, 2.0, 1.0, zdir=-1,
                bias0=-0.12, bias1=0.22, tip_mat=F["claw_l"], tip_layers=1)


# ---------------------------------------------------------------------------
# 5) 頭＋顎：落ちくぼんだ眼窩に光る琥珀の眼／崩れた鼻／開閉する顎（Jaw）
# ---------------------------------------------------------------------------
def _sculpt_head_and_jaw(c: BlockCanvas):
    # 頭部（z=76..96）＋後頭部の下垂れ（z=73..76, 首を囲む）
    c.fine_box(34, 39, 76, 62, 57, 96, "Head", M_SKIN)
    for cx0, cx1 in ((34, 36), (60, 62)):
        c.carve_fine(cx0, 39, 76, cx1, 41, 96, "Head")
        c.carve_fine(cx0, 55, 76, cx1, 57, 96, "Head")
    c.fine_box(36, 47, 73, 60, 57, 76, "Head", M_SKIN, overwrite=False)
    c.carve_fine(36, 55, 73, 38, 57, 76, "Head")
    c.carve_fine(58, 55, 73, 60, 57, 76, "Head")
    # こけた頬（側面の陰影）＋頬骨
    c.paint_fine(34, 41, 77, 38, 47, 81, "Head", F["skin_s"])
    c.paint_fine(58, 41, 77, 62, 47, 81, "Head", F["skin_s"])
    c.paint_fine(36, 39, 81, 40, 41, 82, "Head", M_SKIN, bias=0.18)
    c.paint_fine(56, 39, 81, 60, 41, 82, "Head", M_SKIN, bias=0.18)
    # 耳（右は無事、左は千切れて半分）
    c.fine_box(32, 46, 80, 35, 51, 86, "Head", M_SKIN)
    c.fine_box(61, 47, 80, 64, 51, 83, "Head", M_SKIN)
    c.paint_fine(63, 47, 82, 64, 51, 83, "Head", F["wound_m"])

    # 重い眉弓
    c.fine_box(36, 38, 86, 44, 39, 88, "Head", M_SKIN, bias=-0.06)
    c.fine_box(52, 38, 86, 60, 39, 88, "Head", M_SKIN, bias=-0.06)
    # 落ちくぼんだ眼窩（1 vox 彫り込み）＋光る琥珀の眼（左右非対称：左眼は大きく垂れ気味）
    for (x0, x1, z0, z1) in ((37, 43, 81, 86), (53, 59, 80, 86)):
        c.carve_fine(x0, 39, z0, x1, 40, z1, "Head")
        c.paint_fine(x0, 40, z0, x1, 41, z1, "Head", F["eye_socket"])
        c.paint_fine(x0 - 1, 39, z0, x0, 40, z1, "Head", F["skin_s"])
        c.paint_fine(x1, 39, z0, x1 + 1, 40, z1, "Head", F["skin_s"])
    c.paint_fine(39, 40, 82, 42, 41, 85, "Head", F["eye_amber"])
    c.paint_fine(40, 40, 83, 41, 41, 84, "Head", F["eye_core"])
    c.paint_fine(54, 40, 81, 58, 41, 85, "Head", F["eye_amber"])
    c.paint_fine(55, 40, 82, 57, 41, 84, "Head", F["eye_core"])
    # 目の下の黒ずみ
    c.paint_fine(38, 39, 80, 43, 40, 81, "Head", F["bruise"])
    c.paint_fine(53, 39, 79, 59, 40, 80, "Head", F["bruise"])

    # 崩れた鼻（暗い鼻腔）
    c.fine_box(46, 38, 78, 50, 39, 81, "Head", M_SKIN, bias=0.06)
    c.carve_fine(46, 38, 78, 50, 39, 80, "Head")
    c.paint_fine(46, 39, 78, 50, 40, 80, "Head", F["mouth_dark"])
    # 右頬の裂傷＋額の腐敗斑
    c.paint_fine(35, 41, 78, 37, 44, 80, "Head", F["wound_m"])
    c.paint_fine(36, 40, 78, 37, 41, 79, "Head", F["wound_d"])
    c.paint_fine(53, 39, 89, 57, 40, 91, "Head", F["rot"])

    # 上顎：口腔の天井（暗）＋上の歯列（隙間あり）
    c.paint_fine(37, 39, 76, 59, 47, 77, "Head", F["mouth_dark"])
    for x in (39, 41, 44, 46, 50, 53, 56):
        c.paint_fine(x, 39, 76, x + 1, 40, 77, "Head", F["bone_l"])
    c.paint_fine(37, 39, 77, 59, 40, 78, "Head", F["gum"])

    # 顎（Jaw: z=70..76, 前方 y=39..47）：だらりと下がる顎＋下の歯列＋左側の露出顎骨
    c.fine_box(37, 39, 72, 59, 47, 76, "Jaw", M_SKIN)
    c.fine_box(41, 39, 70, 55, 45, 72, "Jaw", M_SKIN, bias=-0.10)
    for cx0, cx1 in ((37, 39), (57, 59)):
        c.carve_fine(cx0, 39, 72, cx1, 41, 76, "Jaw")
    c.carve_fine(41, 39, 70, 43, 40, 72, "Jaw")
    c.carve_fine(53, 39, 70, 55, 40, 72, "Jaw")
    c.paint_fine(39, 40, 75, 57, 47, 76, "Jaw", F["mouth_dark"])
    c.paint_fine(39, 39, 74, 57, 40, 75, "Jaw", F["gum"])
    for x in (40, 42, 45, 47, 49, 52, 55):
        c.paint_fine(x, 39, 75, x + 1, 40, 76, "Jaw", F["bone_l"])
    c.paint_fine(57, 41, 72, 59, 46, 75, "Jaw", F["bone_m"])
    c.paint_fine(56, 41, 73, 59, 42, 74, "Jaw", F["wound_m"])
    c.paint_fine(41, 41, 70, 55, 45, 71, "Jaw", F["skin_s"])


# ---------------------------------------------------------------------------
# 6) 髪：乱れた黒いボサ髪（禿げた頭皮・逆立つ房・垂れ下がる束）
# ---------------------------------------------------------------------------
def _sculpt_hair(c: BlockCanvas):
    # 頭殻：頭に沿った 3 段ドーム（ヘルメット化しないよう張り出しは 1 vox まで）
    for z0, z1, x0, x1, y0, y1, bias in (
        (90, 96, 33, 63, 38, 59, 0.0),
        (96, 98, 34, 62, 39, 58, 0.08),
        (98, 100, 37, 59, 41, 56, 0.16),
    ):
        c.fine_box(x0, y0, z0, x1, y1, z1, "Head", M_HAIR, bias=bias)
        for cx0, cx1 in ((x0, x0 + 2), (x1 - 2, x1)):
            c.carve_fine(cx0, y0, z0, cx1, y0 + 2, z1, "Head")
            c.carve_fine(cx0, y1 - 2, z0, cx1, y1, z1, "Head")
    # 頭殻の縁をギザギザに欠く（直線的な帽子の縁を崩す）
    for i, x in enumerate(range(35, 61, 2)):
        if _jag(i + 3) >= 3:
            c.carve_fine(x, 38, 94, x + 1, 39, 96, "Head")
        if _jag(i + 8) >= 3:
            c.carve_fine(x, 58, 90, x + 2, 59, 93, "Head")
    for j, y in enumerate(range(41, 57, 2)):
        if _jag(j + 5) >= 3:
            c.carve_fine(33, y, 90, 34, y + 1, 93, "Head")
        if _jag(j + 1) >= 3:
            c.carve_fine(62, y, 90, 63, y + 1, 93, "Head")

    # 後頭部の髪（襟足へボサボサに垂れる）
    c.fine_box(35, 55, 82, 61, 59, 90, "Head", M_HAIR)
    for i, x in enumerate(range(34, 62, 2)):
        _strand(c, "Head", M_HAIR, x + 1, 57.5, 84, 3 + _jag(i + 2), 0.12 * ((i % 3) - 1), 0.22, 2.0, 1.0, zdir=-1,
                bias0=-0.04, bias1=-0.18)
    # 側頭部：箱ではなく垂れ下がる毛束で構成
    for y, n, dy in ((42.5, 6, -0.05), (46.5, 9, 0.02), (51.0, 7, 0.10), (55.0, 5, 0.15)):
        _strand(c, "Head", M_HAIR, 32.0, y, 92, n, -0.10, dy, 2.6, 1.0, zdir=-1, bias0=0.02, bias1=-0.16)
    for y, n, dy in ((43.5, 5, -0.05), (48.5, 6, 0.06), (53.0, 8, 0.12)):
        _strand(c, "Head", M_HAIR, 64.0, y, 92, n, 0.10, dy, 2.6, 1.0, zdir=-1, bias0=0.02, bias1=-0.16)

    # 額に垂れる不揃いな前髪（眼を隠さない z>=87）
    for i, x in enumerate((35, 38, 42, 45, 49, 53, 56, 59)):
        n = 3 + _jag(i + 1)
        _strand(c, "Head", M_HAIR, x + 1.0, 37.5, 93, n, 0.15 * ((i % 3) - 1), -0.10, 2.4, 1.0, zdir=-1,
                bias0=0.06, bias1=-0.10)

    # まだらに禿げた頭皮（右上・不定形）
    for x in range(36, 47):
        for y in range(41, 52):
            d = ((x - 41.0) ** 2 + (y - 46.0) ** 2) ** 0.5
            if d < 3.2 + 0.9 * ((x * 7 + y * 3) % 3 == 0):
                c.paint_fine(x, y, 96, x + 1, y + 1, 101, "Head", M_SKIN, bias=0.06)
    c.paint_fine(40, 45, 99, 41, 47, 101, "Head", F["skin_s"])

    # 逆立つボサ房（上・外へ散る）— 全高 ~1.48 m の最上部
    tufts = (
        # x, y, z0, 長さ, dx, dy, 太さ
        (49.0, 46.5, 99, 5, 0.10, -0.30, 3.4),
        (54.5, 44.0, 99, 5, 0.50, -0.30, 3.0),
        (57.5, 50.5, 99, 4, 0.70, 0.10, 3.0),
        (52.0, 54.0, 99, 5, 0.15, 0.55, 3.2),
        (45.5, 54.0, 99, 4, -0.40, 0.50, 2.8),
        (37.0, 53.0, 97, 5, -0.70, 0.30, 2.8),
        (60.5, 43.0, 97, 4, 0.70, -0.30, 2.6),
        (35.0, 42.5, 96, 4, -0.70, -0.30, 2.6),
        (44.0, 41.0, 99, 3, -0.20, -0.60, 2.6),
    )
    for x, y, z0, n, dx, dy, w in tufts:
        _strand(c, "Head", M_HAIR, x, y, z0, n, dx, dy, w, 1.0, zdir=1, bias0=0.12, bias1=0.32)


def build_zombie_parts(palette_index: dict = INDEX, report: dict | None = None) -> dict[str, np.ndarray]:
    """ゾンビの全 16 パーツ（Root 以外）のパレット番号配列辞書を返す。"""
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_legs(c)
    _sculpt_pelvis(c)
    _sculpt_torso(c)
    _sculpt_arms(c)
    _sculpt_head_and_jaw(c)
    _sculpt_hair(c)
    before = {n: int((c.owner == c.part_id[n]).sum()) for n in PART_NAMES}
    c.enforce_clean_components()
    after = {n: int((c.owner == c.part_id[n]).sum()) for n in PART_NAMES}
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    missing = int(np.count_nonzero((c.owner > 0) & (colors == 0)))
    if missing:
        raise RuntimeError(f"色未割当のボクセルが {missing} 個あります（RAMPS/FIXED_ID の漏れ）")
    if report is not None:
        report["voxels"] = after
        report["dropped_by_cleanup"] = {n: before[n] - after[n] for n in PART_NAMES if before[n] != after[n]}
    return {name: np.where(c.owner == c.part_id[name], colors, 0).astype(np.uint8) for name in PART_NAMES}


# ---------------------------------------------------------------------------
# アニメーション（ポーズ辞書 → 全ボーン同期キー → sample_track 展開）
# ---------------------------------------------------------------------------
ARM_BONES = ("UpperArm_L", "Forearm_L", "Hand_L", "UpperArm_R", "Forearm_R", "Hand_R")

# 猫背の基本姿勢（全クリップの基準）。Foot を省略すると足裏が水平になるよう自動算出する。
HUNCH = {
    "Pelvis": (8.0, 0.0, -3.0),
    "Pelvis_off": (0.0, 0.0, 0.0),
    "Spine": (24.0, 4.0, 5.0),
    "Head": (-12.0, -12.0, 8.0),
    "Jaw": (6.0, 0.0, 0.0),
    "UpperArm_R": (-38.0, -4.0, 0.0),
    "Forearm_R": (-12.0, 0.0, 0.0),
    "Hand_R": (6.0, 0.0, 0.0),
    "UpperArm_L": (-34.0, 6.0, 0.0),
    "Forearm_L": (-16.0, 0.0, 0.0),
    "Hand_L": (8.0, 0.0, 0.0),
    "Thigh_R": (-14.0, 0.0, 0.0),
    "Shin_R": (20.0, 0.0, 0.0),
    "Thigh_L": (-10.0, 0.0, 2.0),
    "Shin_L": (14.0, 0.0, 0.0),
}


def pose(**over) -> dict:
    """猫背基本姿勢に部分上書きしたポーズを返す（Foot 未指定なら足裏水平を自動算出）。"""
    p = copy.deepcopy(HUNCH)
    for k, v in over.items():
        p[k] = tuple(float(x) for x in v)
    for side in ("L", "R"):
        key = f"Foot_{side}"
        if key not in p:
            pitch = p["Pelvis"][0] + p[f"Thigh_{side}"][0] + p[f"Shin_{side}"][0]
            p[key] = (-pitch, 0.0, 0.0)
    return p


def clip_from_poses(frames: int, loop: bool, peak: int, keys: list[tuple]) -> dict:
    """(frame, pose, ease) 列から全ボーン同期のキー列を生成する。"""
    bones: dict[str, list] = {}
    for frame, p, ease in keys:
        for name in BONE_NAMES:
            if name == "Root":
                continue
            k = {"frame": int(frame), "euler": list(p[name]), "ease": ease}
            if name == "Pelvis":
                k["offset"] = list(p["Pelvis_off"])
            bones.setdefault(name, []).append(k)
    return {"frames": frames, "loop": loop, "peak": peak, "bones": bones}


def _idle() -> dict:
    h = pose()
    breathe = pose(
        Pelvis=(9.0, 1.0, -1.0), Spine=(26.0, 2.0, 3.0), Head=(-9.0, -18.0, 12.0), Jaw=(13.0, 0.0, 0.0),
        UpperArm_R=(-34.0, -2.0, 2.0), UpperArm_L=(-38.0, 4.0, -2.0), Forearm_R=(-15.0, 0, 0), Forearm_L=(-12.0, 0, 0),
    )
    sway = pose(
        Pelvis=(8.0, -1.0, -4.0), Spine=(24.0, 6.0, 6.0), Head=(-13.0, -6.0, 4.0), Jaw=(8.0, 0.0, 0.0),
        UpperArm_R=(-41.0, -6.0, -2.0), UpperArm_L=(-31.0, 8.0, 2.0),
    )
    twitch = pose(  # 不気味な首のカクつき
        Pelvis=(9.0, 1.0, -1.0), Spine=(25.0, 3.0, 4.0), Head=(-15.0, 10.0, 18.0), Jaw=(16.0, 0.0, 0.0),
        UpperArm_R=(-35.0, -2.0, 2.0), UpperArm_L=(-37.0, 4.0, -2.0),
    )
    return clip_from_poses(48, True, 24, [
        (0, h, "smooth"), (14, sway, "smooth"), (24, breathe, "smooth"),
        (29, twitch, "snap"), (36, twitch, "linear"), (48, h, "smooth"),
    ])


def _walk() -> dict:
    """右脚は普通に踏み出し、左脚は膝を伸ばしたまま引きずる非対称のすり足歩行。"""
    reach = dict(Forearm_R=(-14.0, 0, 0), Forearm_L=(-10.0, 0, 0), Hand_R=(14.0, 0, 0), Hand_L=(12.0, 0, 0))
    f0 = pose(  # 右脚接地（前）・左脚は後ろでつま先を引きずる
        Pelvis=(9.0, -6.0, -6.0), Pelvis_off=(0.0, 0.0, 0.0), Spine=(24.0, 8.0, 8.0), Head=(-15.0, -14.0, -6.0),
        Jaw=(10.0, 0, 0), UpperArm_R=(-92.0, -6.0, 4.0), UpperArm_L=(-78.0, 10.0, -4.0),
        Thigh_R=(-28.0, 0, 0), Shin_R=(10.0, 0, 0), Thigh_L=(14.0, 0, 2.0), Shin_L=(4.0, 0, 0), Foot_L=(8.0, 0, 0),
        **reach,
    )
    f8 = pose(  # 右脚に体重、左脚を伸ばしたまま引きずって前へ
        Pelvis=(8.0, -3.0, -2.0), Pelvis_off=(0.0, -1.0, 0.0), Spine=(22.0, 4.0, 4.0), Head=(-11.0, -10.0, -2.0),
        Jaw=(6.0, 0, 0), UpperArm_R=(-86.0, -4.0, 2.0), UpperArm_L=(-84.0, 8.0, -2.0),
        Thigh_R=(-8.0, 0, 0), Shin_R=(12.0, 0, 0), Thigh_L=(-2.0, 0, 4.0), Shin_L=(5.0, 0, 0), Foot_L=(10.0, 0, 0),
        **reach,
    )
    f16 = pose(  # 硬い左脚を前へ着地・右脚は後ろで膝を曲げる（肩が逆側へ傾く）
        Pelvis=(9.0, 6.0, 5.0), Pelvis_off=(0.0, -2.0, 0.0), Spine=(25.0, -7.0, -6.0), Head=(-14.0, -4.0, 10.0),
        Jaw=(12.0, 0, 0), UpperArm_R=(-78.0, -10.0, 4.0), UpperArm_L=(-94.0, 6.0, -4.0),
        Thigh_R=(18.0, 0, 0), Shin_R=(24.0, 0, 0), Thigh_L=(-20.0, 0, 2.0), Shin_L=(4.0, 0, 0),
        **reach,
    )
    f24 = pose(  # 右脚を膝高く振り出す・左脚は真下で支える
        Pelvis=(8.0, 3.0, 1.0), Pelvis_off=(0.0, -1.0, 0.0), Spine=(22.0, -3.0, -2.0), Head=(-10.0, -16.0, 4.0),
        Jaw=(7.0, 0, 0), UpperArm_R=(-88.0, -6.0, 2.0), UpperArm_L=(-82.0, 8.0, -2.0),
        Thigh_R=(-26.0, 0, 0), Shin_R=(42.0, 0, 0), Foot_R=(-14.0, 0, 0), Thigh_L=(4.0, 0, 2.0), Shin_L=(4.0, 0, 0),
        **reach,
    )
    return clip_from_poses(32, True, 8, [
        (0, f0, "smooth"), (8, f8, "smooth"), (16, f16, "smooth"), (24, f24, "smooth"), (32, f0, "smooth"),
    ])


def _claw_swipe() -> dict:
    """右爪を高く大きく振りかぶる → 胴をひねり斜めに引き裂く → よろめき戻る。"""
    h = pose()
    windup = pose(
        Pelvis=(4.0, 0.0, -14.0), Pelvis_off=(0.0, 1.5, 0.0), Spine=(6.0, -6.0, -26.0), Head=(-6.0, -6.0, 22.0),
        Jaw=(16.0, 0, 0), UpperArm_R=(-158.0, -46.0, 0.0), Forearm_R=(-26.0, 0, 0), Hand_R=(-20.0, 0, 0),
        UpperArm_L=(-40.0, 14.0, 0.0), Forearm_L=(-30.0, 0, 0),
        Thigh_R=(-6.0, 0, 0), Shin_R=(20.0, 0, 0), Thigh_L=(-22.0, 0, 0), Shin_L=(28.0, 0, 0),
    )
    strike = pose(
        Pelvis=(10.0, 0.0, 6.0), Pelvis_off=(0.0, -1.5, 0.0), Spine=(20.0, 4.0, 12.0), Head=(-12.0, 4.0, -8.0),
        Jaw=(26.0, 0, 0), UpperArm_R=(-100.0, -14.0, 20.0), Forearm_R=(-12.0, 0, 0), Hand_R=(0.0, 0, 0),
        UpperArm_L=(-20.0, 10.0, 0.0), Forearm_L=(-24.0, 0, 0),
        Thigh_R=(-22.0, 0, 0), Shin_R=(28.0, 0, 0), Thigh_L=(-4.0, 0, 0), Shin_L=(18.0, 0, 0),
    )
    peak = pose(
        Pelvis=(12.0, 0.0, 16.0), Pelvis_off=(0.0, -3.0, 0.0), Spine=(26.0, 8.0, 30.0), Head=(-14.0, 8.0, -18.0),
        Jaw=(32.0, 0, 0), UpperArm_R=(-68.0, -36.0, 0.0), Forearm_R=(-8.0, 0, 0), Hand_R=(12.0, 0, 0),
        UpperArm_L=(-6.0, 12.0, 0.0), Forearm_L=(-20.0, 0, 0),
        Thigh_R=(-30.0, 0, 0), Shin_R=(32.0, 0, 0), Thigh_L=(6.0, 0, 0), Shin_L=(16.0, 0, 0),
    )
    follow = pose(
        Pelvis=(12.0, 2.0, 18.0), Pelvis_off=(0.0, -3.2, 0.0), Spine=(28.0, 10.0, 32.0), Head=(-10.0, 12.0, -16.0),
        Jaw=(24.0, 0, 0), UpperArm_R=(-44.0, -44.0, 0.0), Forearm_R=(-14.0, 0, 0), Hand_R=(18.0, 0, 0),
        UpperArm_L=(-6.0, 12.0, 0.0), Forearm_L=(-20.0, 0, 0),
        Thigh_R=(-30.0, 0, 0), Shin_R=(34.0, 0, 0), Thigh_L=(6.0, 0, 0), Shin_L=(18.0, 0, 0),
    )
    stagger = pose(
        Pelvis=(8.0, 5.0, 6.0), Pelvis_off=(0.0, -1.5, 0.0), Spine=(18.0, -8.0, 8.0), Head=(4.0, 16.0, -6.0),
        Jaw=(18.0, 0, 0), UpperArm_R=(-22.0, 6.0, 6.0), Forearm_R=(-16.0, 0, 0),
        UpperArm_L=(-34.0, 14.0, 0.0), Forearm_L=(-20.0, 0, 0),
        Thigh_R=(-18.0, 0, 0), Shin_R=(26.0, 0, 0), Thigh_L=(-6.0, 0, 4.0), Shin_L=(20.0, 0, 0),
    )
    return clip_from_poses(40, False, 21, [
        (0, h, "smooth"), (12, windup, "ease_out"), (17, strike, "ease_in"), (21, peak, "snap"),
        (25, follow, "ease_out"), (32, stagger, "smooth"), (40, h, "smooth"),
    ])


def _frenzy_claw() -> dict:
    """しゃがみ込み → 踏み込み → 左右左右の乱れ引っ掻き → 両爪の叩きつけ → 重い吐息。"""
    h = pose()
    lunge_legs = dict(Thigh_R=(-44.0, 0, 0), Shin_R=(44.0, 0, 0), Thigh_L=(8.0, 0, 0), Shin_L=(34.0, 0, 0))
    crouch = pose(
        Pelvis=(14.0, 0, 0), Pelvis_off=(0.0, 2.0, 0.0), Spine=(26.0, 0, 0), Head=(-22.0, -4.0, 4.0), Jaw=(20.0, 0, 0),
        UpperArm_R=(12.0, -22.0, 0.0), Forearm_R=(-40.0, 0, 0), UpperArm_L=(12.0, 22.0, 0.0), Forearm_L=(-40.0, 0, 0),
        Thigh_R=(-38.0, 0, 0), Shin_R=(62.0, 0, 0), Thigh_L=(-38.0, 0, 0), Shin_L=(62.0, 0, 0),
    )
    lunge = pose(
        Pelvis=(16.0, 0, -6.0), Pelvis_off=(0.0, -5.0, 0.0), Spine=(24.0, 0, 8.0), Head=(-20.0, 0, -6.0), Jaw=(24.0, 0, 0),
        UpperArm_L=(-150.0, 30.0, 0.0), Forearm_L=(-30.0, 0, 0), UpperArm_R=(4.0, -20.0, 0.0), Forearm_R=(-36.0, 0, 0),
        **lunge_legs,
    )
    slash_l1 = pose(
        Pelvis=(16.0, 0, -10.0), Pelvis_off=(0.0, -6.0, 0.0), Spine=(26.0, 0, -18.0), Head=(-20.0, 0, 12.0), Jaw=(28.0, 0, 0),
        UpperArm_L=(-44.0, 28.0, 0.0), Forearm_L=(-8.0, 0, 0), Hand_L=(12.0, 0, 0),
        UpperArm_R=(-146.0, -30.0, 0.0), Forearm_R=(-30.0, 0, 0), **lunge_legs,
    )
    slash_r1 = pose(
        Pelvis=(16.0, 0, 10.0), Pelvis_off=(0.0, -6.5, 0.0), Spine=(26.0, 0, 18.0), Head=(-20.0, 0, -12.0), Jaw=(20.0, 0, 0),
        UpperArm_R=(-44.0, -28.0, 0.0), Forearm_R=(-8.0, 0, 0), Hand_R=(12.0, 0, 0),
        UpperArm_L=(-146.0, 30.0, 0.0), Forearm_L=(-30.0, 0, 0), **lunge_legs,
    )
    slash_l2 = pose(
        Pelvis=(17.0, 0, -10.0), Pelvis_off=(0.0, -7.5, 0.0), Spine=(28.0, 0, -16.0), Head=(-22.0, 0, 12.0), Jaw=(30.0, 0, 0),
        UpperArm_L=(-40.0, 26.0, 0.0), Forearm_L=(-8.0, 0, 0), Hand_L=(12.0, 0, 0),
        UpperArm_R=(-140.0, -28.0, 0.0), Forearm_R=(-30.0, 0, 0),
        Thigh_R=(-30.0, 0, 0), Shin_R=(40.0, 0, 0), Thigh_L=(-16.0, 0, 0), Shin_L=(40.0, 0, 0),
    )
    slash_r2 = pose(
        Pelvis=(17.0, 0, 10.0), Pelvis_off=(0.0, -8.0, 0.0), Spine=(28.0, 0, 16.0), Head=(-22.0, 0, -12.0), Jaw=(22.0, 0, 0),
        UpperArm_R=(-40.0, -26.0, 0.0), Forearm_R=(-8.0, 0, 0), Hand_R=(12.0, 0, 0),
        UpperArm_L=(-140.0, 28.0, 0.0), Forearm_L=(-30.0, 0, 0),
        Thigh_R=(-30.0, 0, 0), Shin_R=(40.0, 0, 0), Thigh_L=(-16.0, 0, 0), Shin_L=(40.0, 0, 0),
    )
    rear = pose(  # 両爪を頭上へ振りかぶる
        Pelvis=(4.0, 0, 0), Pelvis_off=(0.0, -8.0, 0.0), Spine=(2.0, 0, 0), Head=(-12.0, 0, 0), Jaw=(30.0, 0, 0),
        UpperArm_R=(-166.0, -16.0, 0.0), Forearm_R=(-28.0, 0, 0), Hand_R=(-16.0, 0, 0),
        UpperArm_L=(-166.0, 16.0, 0.0), Forearm_L=(-28.0, 0, 0), Hand_L=(-16.0, 0, 0),
        Thigh_R=(-20.0, 0, 0), Shin_R=(24.0, 0, 0), Thigh_L=(-14.0, 0, 0), Shin_L=(22.0, 0, 0),
    )
    slam = pose(  # 両爪の叩きつけ（ピーク）
        Pelvis=(16.0, 0, 0), Pelvis_off=(0.0, -9.0, 0.0), Spine=(34.0, 0, 0), Head=(-26.0, 0, 0), Jaw=(34.0, 0, 0),
        UpperArm_R=(-52.0, 12.0, 0.0), Forearm_R=(-6.0, 0, 0), Hand_R=(16.0, 0, 0),
        UpperArm_L=(-52.0, -12.0, 0.0), Forearm_L=(-6.0, 0, 0), Hand_L=(16.0, 0, 0),
        Thigh_R=(-40.0, 0, 0), Shin_R=(56.0, 0, 0), Thigh_L=(-30.0, 0, 0), Shin_L=(56.0, 0, 0),
    )
    exhale = pose(  # 重い吐息（肩を落とし顎を垂らす）
        Pelvis=(10.0, 0, 2.0), Pelvis_off=(0.0, -8.0, 0.0), Spine=(28.0, 4.0, 4.0), Head=(10.0, 10.0, 2.0), Jaw=(22.0, 0, 0),
        UpperArm_R=(-26.0, -4.0, 0.0), Forearm_R=(-8.0, 0, 0), UpperArm_L=(-24.0, 4.0, 0.0), Forearm_L=(-8.0, 0, 0),
        Thigh_R=(-24.0, 0, 0), Shin_R=(34.0, 0, 0), Thigh_L=(-20.0, 0, 0), Shin_L=(32.0, 0, 0),
    )
    step_back = pose(
        Pelvis=(8.0, 0, -2.0), Pelvis_off=(0.0, -3.5, 0.0), Spine=(20.0, 4.0, 5.0), Head=(0.0, -6.0, 6.0), Jaw=(12.0, 0, 0),
        Thigh_R=(-2.0, 0, 0), Shin_R=(36.0, 0, 0), Foot_R=(-10.0, 0, 0), Thigh_L=(-12.0, 0, 2.0), Shin_L=(18.0, 0, 0),
    )
    return clip_from_poses(60, False, 37, [
        (0, h, "smooth"), (8, crouch, "smooth"), (14, lunge, "ease_out"),
        (17, slash_l1, "snap"), (20, slash_r1, "snap"), (23, slash_l2, "snap"), (26, slash_r2, "snap"),
        (32, rear, "ease_out"), (37, slam, "snap"), (46, exhale, "smooth"), (53, step_back, "smooth"),
        (60, h, "smooth"),
    ])


def build_animation_config() -> dict:
    return {
        "schema_version": "1.0",
        "fps": 24,
        "clips": {
            "Idle": _idle(),
            "Walk": _walk(),
            "ClawSwipe": _claw_swipe(),
            "FrenzyClaw": _frenzy_claw(),
        },
    }


# ---------------------------------------------------------------------------
# FK 診断（接地自動補正・爪先／顎先の軌跡確認）
# ---------------------------------------------------------------------------
def _local_points(parts: dict, name: str, mode: str) -> np.ndarray:
    idx = np.argwhere(parts[name] > 0).astype(float)
    if mode == "foot_bottom":
        lo, hi = idx.min(axis=0), idx.max(axis=0) + 1.0
        return np.array([[x, y, lo[2]] for x in (lo[0], hi[0]) for y in (lo[1], hi[1])] +
                        [[x, y, lo[2] + 3.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1])])
    if mode == "lowest":
        zmin = idx[:, 2].min()
        return idx[idx[:, 2] == zmin] + 0.5
    if mode == "front_bottom":
        ymin = idx[:, 1].min()
        sel = idx[idx[:, 1] <= ymin + 1]
        return sel[sel[:, 2] == sel[:, 2].min()] + 0.5
    raise ValueError(mode)


def _world(wpos, wrot, pivots, bone, pts):
    return np.array([wpos[bone] + quat_rotate(wrot[bone], p - pivots[bone]) for p in pts])


def auto_ground(anim_cfg: dict, parts: dict) -> dict:
    """各キーフレームで両足の最下点が Z=0 に接するよう Pelvis offset Z を補正する（root は動かさない）。"""
    pivots = {b["name"]: np.array(b["pivot"], dtype=float) for b in BONES}
    feet = {s: _local_points(parts, f"Foot_{s}", "foot_bottom") for s in ("L", "R")}
    for _ in range(2):
        clips = build_clips_from_config(anim_cfg)
        for name, cfg in anim_cfg["clips"].items():
            for key in cfg["bones"]["Pelvis"]:
                wpos, wrot = evaluate_fk(BONES, clips[name], key["frame"])
                low = min(_world(wpos, wrot, pivots, f"Foot_{s}", feet[s])[:, 2].min() for s in ("L", "R"))
                key["offset"][2] = round(float(key["offset"][2] - low), 3)
    return anim_cfg


def fk_report(anim_cfg: dict, parts: dict) -> dict:
    pivots = {b["name"]: np.array(b["pivot"], dtype=float) for b in BONES}
    clips = build_clips_from_config(anim_cfg)
    feet = {s: _local_points(parts, f"Foot_{s}", "foot_bottom") for s in ("L", "R")}
    claws = {s: _local_points(parts, f"Hand_{s}", "lowest") for s in ("L", "R")}
    jaw = _local_points(parts, "Jaw", "front_bottom")
    out = {}
    for name, clip in clips.items():
        frames = int(round(clip["duration"] * 24))
        ground, below = [], []
        for f in range(frames + 1):
            wpos, wrot = evaluate_fk(BONES, clip, f)
            lows = [float(_world(wpos, wrot, pivots, f"Foot_{s}", feet[s])[:, 2].min()) for s in ("L", "R")]
            ground.append(min(lows))
            claw_low = min(float(_world(wpos, wrot, pivots, f"Hand_{s}", claws[s])[:, 2].min()) for s in ("L", "R"))
            below.append(claw_low)
        pk = int(round(clip["peak"] * frames))
        wpos, wrot = evaluate_fk(BONES, clip, pk)
        rest_jaw = jaw.mean(axis=0)
        jw = _world(wpos, wrot, pivots, "Jaw", jaw).mean(axis=0)
        hw = _world(wpos, wrot, pivots, "Head", [rest_jaw]).mean(axis=0)  # 顎が閉じていた場合の位置
        out[name] = {
            "foot_ground_min_max": [round(min(ground), 2), round(max(ground), 2)],
            "claw_tip_min_z": round(min(below), 2),
            "peak_frame": pk,
            "peak_claw_tip_R": np.round(_world(wpos, wrot, pivots, "Hand_R", claws["R"]).mean(axis=0) - wpos["Pelvis"], 1).tolist(),
            "peak_claw_tip_L": np.round(_world(wpos, wrot, pivots, "Hand_L", claws["L"]).mean(axis=0) - wpos["Pelvis"], 1).tolist(),
            "peak_jaw_drop_vs_closed": np.round(jw - hw, 2).tolist(),
        }
    return out


# ---------------------------------------------------------------------------
# 撮影
# ---------------------------------------------------------------------------
def _capture(name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float,
             title: str, subtitle: str, extra=()):
    out = RENDERS / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", f"{frac:.4f}", "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title, "--subtitle", subtitle, *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    return out


def _compose_strip(panels, out_name: str, crop=(330, 70, 950, 690)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(RENDERS / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(RENDERS / out_name)
    return RENDERS / out_name


def render_all(clips: dict) -> list[Path]:
    RENDERS.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    ty, o = 0.78, 2.15
    sub = "ENEMY #3 Zombie (3-Head) | Claws & Gaping Jaw"
    paths = []
    for name, clip, frac, yaw, pitch, ortho in (
        ("front", "Idle", 0.0, 0, 5, o),
        ("left", "Idle", 0.0, 90, 5, o),
        ("back", "Idle", 0.0, 180, 5, o),
        ("right", "Idle", 0.0, -90, 5, o),
        ("quarter", "Idle", 0.0, 32, 22, o + 0.14),
    ):
        paths.append(_capture(name, [GLB_PATH], idx[clip], frac, yaw, pitch, f"0,{ty},0", ortho, f"ZOMBIE | {name}", sub))
    paths.append(_compose_strip([("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png"))

    combat = []
    # 攻撃ショットは腕が短縮遠近で潰れない角度から撮る（右腕の攻撃は右側寄り）
    for key, clip, frac, label, yaw in (
        ("walk_drag", "Walk", 0.0, "Walk (drag step)", 34),
        ("walk_pass", "Walk", 16 / 32.0, "Walk (stiff leg plant)", 34),
        ("claw_windup", "ClawSwipe", 12 / 40.0, "ClawSwipe wind-up", -34),
        ("claw_swipe_peak", "ClawSwipe", 21 / 40.0, "ClawSwipe peak", -62),
        ("frenzy_slash", "FrenzyClaw", 20 / 60.0, "Frenzy R slash", -52),
        ("frenzy_peak", "FrenzyClaw", 37 / 60.0, "Frenzy double slam", 34),
    ):
        paths.append(_capture(key, [GLB_PATH], idx[clip], frac, yaw, 18, f"0,{ty - 0.06},-0.10", o + 0.40,
                              f"ZOMBIE | {label}", f"{sub} | {clip} {frac:.0%}"))
        combat.append((key, label))
    paths.append(_compose_strip(combat, "combat_strip.png", crop=(300, 60, 980, 700)))

    if IBUKI_GLB.exists():
        paths.append(_capture(
            "scale_check_ibuki", [IBUKI_GLB, GLB_PATH], 0, 0.0, 16, 12, "0,0.85,0", 3.4,
            "Scale check: IBUKI (1.65m w/ horns) vs ZOMBIE (~1.48m)", "--preserve-scale | Idle",
            ("--spacing", "1.2"),
        ))
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="造形＋リグ検証＋FK 診断のみ（Froxel/撮影なし）")
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    report: dict = {}
    parts = build_zombie_parts(INDEX, report)
    verify_rig_parts(parts, BONES)
    occupied_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    report["occupied_z"] = occupied_z
    report["height_m"] = round(occupied_z / VOX_PER_METER, 3)
    report["total_voxels"] = int(sum(int((g > 0).sum()) for g in parts.values()))

    anim_cfg = auto_ground(build_animation_config(), parts)
    report["fk"] = fk_report(anim_cfg, parts)
    print(json.dumps(report, indent=1, ensure_ascii=False), flush=True)
    if args.dry_run:
        return

    clips = build_clips_from_config(anim_cfg)
    metrics = export_rigged_humanoid_glb(
        GLB_PATH, parts, PALETTE, INDEX, BONES, clips, vox_per_meter=VOX_PER_METER, tile_vox=TILE_VOX,
    )
    print(json.dumps({"zombie": metrics}, indent=2, ensure_ascii=False, default=str), flush=True)

    if not args.no_renders:
        for p in render_all(clips):
            print(f"render: {p}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
