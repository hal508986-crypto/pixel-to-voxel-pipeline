r"""ENEMY 04 | ANCIENT STONE GOLEM（古代石像ゴーレム＋輝くルーン, 全高 ~2.25m）を
2-vox 面取り石ブロック＋1-vox ヒビ・苔・ルーン＋3D 局所 AO で造形し、
重量級専用 16 ボーンリグ（Shin 付き）と 4 クリップ（Idle / Walk / HeavyPunch / DoubleSlam）を付けて
GLB 出力 → Khronos 検証 → C++ クォータービュー実機撮影まで一括実行する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_enemy_golem.py              # ビルド＋検証＋撮影
  .\.venv\Scripts\python.exe scripts\build_enemy_golem.py --report-only # FK 姿勢診断のみ（Froxel/撮影なし）
  .\.venv\Scripts\python.exe scripts\build_enemy_golem.py --no-renders

出力:
  outputs/enemies/golem/glb/golem.glb
  outputs/enemies/golem/renders/*.png

座標系（ボクセル空間 Z-up）:
  X: 0..119 (中心 60; +X=左, -X=右)
  Y: 0..107 (中心 54; -Y=正面, +Y=背面)
  Z: 0..135 (接地 Z=0, 頭頂 z=134 ≒ 2.23 m @ 60 vox/m)
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

if __package__:
    from .humanoid_base3h import BlockCanvas, paint_shaded_colors
    from .humanoid_rig3h import build_clips_from_config, evaluate_fk, export_rigged_humanoid_glb, quat_rotate, verify_rig_parts
else:
    from humanoid_base3h import BlockCanvas, paint_shaded_colors
    from humanoid_rig3h import build_clips_from_config, evaluate_fk, export_rigged_humanoid_glb, quat_rotate, verify_rig_parts


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUT_DIR = OUTPUTS / "enemies" / "golem"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
IBUKI_GLB = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"

SHAPE = (120, 108, 136)
W = SHAPE[0]  # 左右ミラー基準（x' = W - x）
VOX_PER_METER = 60.0
TILE_VOX = 60

# ---------------------------------------------------------------------------
# パレット（風化した古代砂岩グレー／玄武岩の関節芯／苔／古代青銅金／シアン魔導ルーン／琥珀の眼）
# ---------------------------------------------------------------------------
PALETTE = {
    # Weathered Ancient Sandstone-Grey（主装甲石）
    "stone_s":    (66, 62, 66),
    "stone_d":    (104, 98, 94),
    "stone_m":    (146, 138, 126),
    "stone_l":    (188, 180, 162),
    # Deep Basalt（関節芯・腰・靴底）
    "basalt_s":   (34, 36, 46),
    "basalt_d":   (52, 56, 68),
    "basalt_m":   (76, 82, 96),
    "basalt_l":   (104, 110, 124),
    # Emerald Moss（苔むした肩・頭頂・背中）
    "moss_d":     (46, 88, 50),
    "moss_m":     (78, 136, 64),
    "moss_l":     (130, 182, 86),
    # Ancient Bronze-Gold Trim（彫刻装飾帯）
    "gold_d":     (138, 96, 46),
    "gold_m":     (196, 150, 72),
    "gold_l":     (240, 206, 122),
    # Arcane Cyan Rune（胸核・腕紋・額紋 — 暗シアン縁取り＋ほぼ白の芯）
    "rune_d":     (24, 104, 138),
    "rune_m":     (64, 206, 232),
    "rune_l":     (206, 255, 255),
    # Amber Visor Eyes
    "visor_dark": (22, 18, 26),
    "eye_amber":  (255, 146, 36),
    "eye_bright": (255, 238, 156),
    # Deep Crack（ヒビ — #120A16 輪郭線とは別色）
    "crack":      (44, 38, 46),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_STONE, M_BASALT, M_MOSS, M_GOLD = 1, 2, 3, 4

M_FIXED_BASE = 20
FIXED_NAMES = (
    "rune_d", "rune_m", "rune_l", "visor_dark", "eye_amber", "eye_bright",
    "crack", "gold_l", "moss_d", "stone_s",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_STONE:  ((-0.34, -0.02, 0.40), ("stone_s", "stone_d", "stone_m", "stone_l")),
    M_BASALT: ((-0.30, 0.00, 0.40),  ("basalt_s", "basalt_d", "basalt_m", "basalt_l")),
    M_MOSS:   ((-0.20, 0.30),        ("moss_d", "moss_m", "moss_l")),
    M_GOLD:   ((-0.22, 0.30),        ("gold_d", "gold_m", "gold_l")),
}

# ---------------------------------------------------------------------------
# 重量級ゴーレム専用 16 ボーン骨格（Root 先頭・親は子より前）
# ---------------------------------------------------------------------------
def _mirror_pivot(p):
    return [float(W - p[0]), float(p[1]), float(p[2])]


_R_ARM = {"Shoulder": [28.0, 55.0, 100.0], "Forearm": [19.0, 55.0, 70.0], "Fist": [17.0, 54.0, 40.0]}
_R_LEG = {"Thigh": [47.0, 54.0, 46.0], "Shin": [47.0, 54.0, 28.0], "Foot": [47.0, 52.0, 10.0]}

BONES = [
    {"name": "Root",   "parent": None,     "pivot": [60.0, 54.0, 0.0]},
    {"name": "Pelvis", "parent": "Root",   "pivot": [60.0, 54.0, 50.0]},
    {"name": "Torso",  "parent": "Pelvis", "pivot": [60.0, 54.0, 60.0]},
    {"name": "Head",   "parent": "Torso",  "pivot": [60.0, 52.0, 110.0]},
]
for _side in ("L", "R"):
    _prev = "Torso"
    for _seg in ("Shoulder", "Forearm", "Fist"):
        _p = _R_ARM[_seg] if _side == "R" else _mirror_pivot(_R_ARM[_seg])
        BONES.append({"name": f"{_seg}_{_side}", "parent": _prev, "pivot": list(_p)})
        _prev = f"{_seg}_{_side}"
for _side in ("L", "R"):
    _prev = "Pelvis"
    for _seg in ("Thigh", "Shin", "Foot"):
        _p = _R_LEG[_seg] if _side == "R" else _mirror_pivot(_R_LEG[_seg])
        BONES.append({"name": f"{_seg}_{_side}", "parent": _prev, "pivot": list(_p)})
        _prev = f"{_seg}_{_side}"

PART_NAMES = tuple(b["name"] for b in BONES if b["parent"] is not None)


# ---------------------------------------------------------------------------
# 造形ヘルパー
# ---------------------------------------------------------------------------
def mx(side: str, x0: float, x1: float):
    """R 側座標 [x0, x1) を L 側へミラーする。"""
    return (x0, x1) if side == "R" else (W - x1, W - x0)


def mxp(side: str, x: int) -> int:
    """1 vox 列 x を L 側へミラーする。"""
    return x if side == "R" else W - 1 - x


def cbox(c: BlockCanvas, x0, y0, z0, x1, y1, z1, part, mat, ch=2, top=0, bottom=0, bias=0.0):
    """縦4辺を ch vox 面取り、上下辺を top/bottom vox 面取りした石ブロックを置く。"""
    c.fine_box(x0, y0, z0, x1, y1, z1, part, mat, bias)
    if ch:
        for ax0, ax1 in ((x0, x0 + ch), (x1 - ch, x1)):
            for ay0, ay1 in ((y0, y0 + ch), (y1 - ch, y1)):
                c.carve_fine(ax0, ay0, z0, ax1, ay1, z1, part)
    for size, zz0, zz1 in ((top, z1 - top, z1), (bottom, z0, z0 + bottom)):
        if size:
            for a in ((x0, y0, x0 + size, y1), (x1 - size, y0, x1, y1), (x0, y0, x1, y0 + size), (x0, y1 - size, x1, y1)):
                c.carve_fine(a[0], a[1], zz0, a[2], a[3], zz1, part)


def ring(c: BlockCanvas, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0):
    """既存ボクセルを残したまま外周 1 vox だけ埋める装飾帯（金帯・ブレーサー）。"""
    c.fine_box(x0, y0, z0, x1, y1, z1, part, mat, bias, overwrite=False)


def paint_line(c: BlockCanvas, part, pts, axis, lo, hi, mat):
    """平面上のポリライン (u, z) を 1 vox 幅で既存表面にペイントする。axis='y' は u=x・奥行き y∈[lo,hi)。"""
    for (u0, z0), (u1, z1) in zip(pts, pts[1:]):
        n = max(abs(u1 - u0), abs(z1 - z0), 1)
        for i in range(n + 1):
            u = int(round(u0 + (u1 - u0) * i / n))
            z = int(round(z0 + (z1 - z0) * i / n))
            if axis == "y":
                c.paint_fine(u, lo, z, u + 1, hi, z + 1, part, mat)
            else:
                c.paint_fine(lo, u, z, hi, u + 1, z + 1, part, mat)


def moss_patch(c: BlockCanvas, part, cx, cy, rx, ry, rng, lumps=3):
    """上向き面に不定形の苔パッチ（深さ1〜2 vox）＋2x2 の盛り上がり苔塊を置く。"""
    pid = c.part_id[part]
    cells = []
    for x in range(int(cx - rx - 1), int(cx + rx + 2)):
        for y in range(int(cy - ry - 1), int(cy + ry + 2)):
            if not (0 <= x < c.shape[0] and 0 <= y < c.shape[1]):
                continue
            d = ((x + 0.5 - cx) / rx) ** 2 + ((y + 0.5 - cy) / ry) ** 2
            if d > 1.0 + rng.uniform(-0.35, 0.15):
                continue
            col = np.flatnonzero(c.owner[x, y, :] == pid)
            if not col.size:
                continue
            zt = int(col[-1])
            depth = 2 if d < 0.5 else 1
            c.mat[x, y, max(0, zt - depth + 1):zt + 1] = M_MOSS
            cells.append((x, y, zt))
    for _ in range(lumps if cells else 0):
        x, y, zt = cells[int(rng.integers(len(cells)))]
        x, y = x - x % 2, y - y % 2
        if zt + 1 < c.shape[2] and np.all(c.owner[x:x + 2, y:y + 2, zt] == pid):
            c.fine_box(x, y, zt + 1, x + 2, y + 2, zt + 2, part, M_MOSS, bias=0.12, overwrite=False)


def rune_core(c: BlockCanvas, part, x0, z0, size, y_front, depth=3):
    """暗シアン縁取り→シアン→ほぼ白の芯の3層グロー核を前面へ埋め込む。"""
    c.fine_box(x0, y_front, z0, x0 + size, y_front + depth, z0 + size, part, FIXED_ID["rune_d"])
    c.paint_fine(x0 + 2, y_front, z0 + 2, x0 + size - 2, y_front + depth, z0 + size - 2, part, FIXED_ID["rune_m"])
    c.paint_fine(x0 + 4, y_front, z0 + 4, x0 + size - 4, y_front + depth, z0 + size - 4, part, FIXED_ID["rune_l"])


# ---------------------------------------------------------------------------
# 部位造形
# ---------------------------------------------------------------------------
def sculpt_legs(c: BlockCanvas, rng):
    """玄武岩の靴底＋3本指の石爪先＋柱のような脛・腿（金の足首帯＆膝当て）。"""
    for side in ("R", "L"):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        # Foot（z=0..10）
        a, b = mx(side, 35, 59)
        cbox(c, a, 32, 0, b, 70, 4, foot, M_BASALT, ch=2, bias=-0.18)
        a, b = mx(side, 36, 58)
        cbox(c, a, 35, 4, b, 68, 10, foot, M_STONE, ch=2, top=2)
        for tx in (36, 44, 52):
            a, b = mx(side, tx, tx + 6)
            cbox(c, a, 27, 0, b, 36, 7, foot, M_STONE, ch=2, top=2, bias=0.04)
            c.paint_fine(a, 27, 0, b, 30, 2, foot, FIXED_ID["stone_s"])
        # Shin（z=10..28）＋金の足首帯＋前面の膝石
        a, b = mx(side, 38, 56)
        cbox(c, a, 42, 10, b, 66, 28, shin, M_STONE, ch=2)
        a, b = mx(side, 37, 57)
        ring(c, a, 41, 11, b, 67, 14, shin, M_GOLD, bias=0.06)
        a, b = mx(side, 40, 54)
        cbox(c, a, 38, 19, b, 43, 28, shin, M_STONE, ch=2, bias=0.06)
        # Thigh（z=28..46）＋下端の膝当て石
        a, b = mx(side, 37, 57)
        cbox(c, a, 40, 28, b, 68, 46, thigh, M_STONE, ch=3)
        a, b = mx(side, 39, 55)
        cbox(c, a, 37, 28, b, 41, 37, thigh, M_STONE, ch=2, bias=0.06)
        a, b = mx(side, 36, 58)
        ring(c, a, 39, 30, b, 69, 32, thigh, M_GOLD)
        # ヒビ（腿・脛の前面）
        x = lambda v: mxp(side, v)
        paint_line(c, thigh, [(x(44), 45), (x(46), 42), (x(45), 39), (x(48), 36)], "y", 37, 42, FIXED_ID["crack"])
        paint_line(c, shin, [(x(50), 18), (x(49), 15), (x(51), 12)], "y", 41, 45, FIXED_ID["crack"])
        # 爪先の苔
        moss_patch(c, foot, (x(42) + 0.5), 38, 4, 3, rng, lumps=1)


def sculpt_pelvis(c: BlockCanvas):
    """玄武岩の腰ブロック＋金のベルト帯＋前垂れルーン石板＋腰側の石塊。"""
    cbox(c, 36, 38, 46, 84, 70, 60, "Pelvis", M_BASALT, ch=3, bias=-0.04)
    for side in ("R", "L"):
        a, b = mx(side, 33, 37)
        cbox(c, a, 42, 48, b, 66, 58, "Pelvis", M_STONE, ch=1)
    # 前垂れ石板（腿より前 y<40 なので歩行で干渉しない）
    cbox(c, 50, 34, 44, 70, 38, 58, "Pelvis", M_STONE, ch=2, bottom=2, bias=0.04)
    paint_line(c, "Pelvis", [(60, 55), (60, 47)], "y", 34, 36, FIXED_ID["rune_m"])
    paint_line(c, "Pelvis", [(56, 51), (64, 51)], "y", 34, 36, FIXED_ID["rune_m"])
    c.paint_fine(59, 34, 50, 61, 36, 52, "Pelvis", FIXED_ID["rune_l"])
    ring(c, 35, 37, 54, 85, 71, 58, "Pelvis", M_GOLD, bias=0.06)


def sculpt_torso(c: BlockCanvas, rng):
    """括れた腰→巨大な胸郭→背中の瘤→頭を沈める高い襟。胸に3層グローのルーン核。"""
    T = "Torso"
    # 腰（z=60..72）＋腹の石板2段
    cbox(c, 38, 40, 60, 82, 70, 72, T, M_BASALT, ch=3, bias=-0.04)
    cbox(c, 44, 37, 61, 76, 41, 66, T, M_STONE, ch=2, bias=0.02)
    cbox(c, 42, 37, 66, 78, 41, 72, T, M_STONE, ch=2, bias=0.04)
    # 胸郭下段（z=72..86）・上段（z=84..108）
    cbox(c, 34, 36, 72, 86, 74, 86, T, M_STONE, ch=4)
    cbox(c, 30, 34, 84, 90, 76, 108, T, M_STONE, ch=4, top=2)
    # 大胸筋の石板（核の左右）
    for side in ("R", "L"):
        a, b = mx(side, 34, 56)
        cbox(c, a, 31, 86, b, 35, 104, T, M_STONE, ch=2, top=2, bottom=2, bias=0.06)
    # 背中の瘤（z=90..112）
    cbox(c, 36, 66, 90, 84, 82, 112, T, M_STONE, ch=4, top=3)
    # 首（玄武岩）＋襟（後ろ・横は高く、前は低い）
    c.fine_box(50, 44, 104, 70, 62, 110, T, M_BASALT, bias=-0.1)
    cbox(c, 40, 64, 104, 80, 74, 121, T, M_STONE, ch=2, top=2)
    for side in ("R", "L"):
        a, b = mx(side, 38, 46)  # 頭（x=48..72）との間に 2 vox の隙間
        cbox(c, a, 42, 104, b, 66, 118, T, M_STONE, ch=2, top=2)
    cbox(c, 44, 34, 104, 76, 42, 110, T, M_STONE, ch=2, top=1, bias=0.04)
    # 襟の金縁
    c.paint_fine(40, 64, 119, 80, 74, 121, T, M_GOLD, bias=0.10)
    c.paint_fine(38, 42, 116, 46, 66, 118, T, M_GOLD, bias=0.10)
    c.paint_fine(74, 42, 116, 82, 66, 118, T, M_GOLD, bias=0.10)
    c.paint_fine(44, 34, 108, 76, 42, 110, T, M_GOLD, bias=0.10)
    # 胸の金帯（大胸筋の上端）
    ring(c, 29, 30, 104, 91, 77, 106, T, M_GOLD, bias=0.08)
    # 胸のルーン核（金枠＋3層グロー）
    c.fine_box(52, 30, 86, 68, 34, 102, T, M_GOLD, bias=0.10)
    rune_core(c, T, 54, 88, 12, 29, depth=3)
    # 核から放射するルーン線（大胸筋の前面）
    for side in ("R", "L"):
        x = lambda v: mxp(side, v)
        paint_line(c, T, [(x(51), 94), (x(40), 94), (x(40), 99), (x(36), 99)], "y", 31, 33, FIXED_ID["rune_m"])
        paint_line(c, T, [(x(48), 89), (x(44), 89), (x(44), 87)], "y", 31, 33, FIXED_ID["rune_m"])
        paint_line(c, T, [(x(50), 70), (x(50), 63)], "y", 37, 39, FIXED_ID["rune_d"])
    paint_line(c, T, [(60, 85), (60, 74)], "y", 36, 38, FIXED_ID["rune_m"])
    # 背中の円環ルーン
    for pts in (
        [(54, 96), (54, 106), (66, 106), (66, 96), (54, 96)],
        [(60, 92), (60, 110)],
        [(50, 101), (70, 101)],
    ):
        paint_line(c, T, pts, "y", 80, 82, FIXED_ID["rune_m"])
    c.paint_fine(59, 80, 100, 61, 82, 102, T, FIXED_ID["rune_l"])
    # ヒビ
    paint_line(c, T, [(38, 103), (41, 99), (39, 95), (42, 91)], "y", 31, 34, FIXED_ID["crack"])
    paint_line(c, T, [(80, 100), (78, 97), (81, 93)], "y", 31, 34, FIXED_ID["crack"])
    paint_line(c, T, [(76, 84), (73, 80), (75, 76)], "y", 36, 39, FIXED_ID["crack"])
    paint_line(c, T, [(44, 108), (47, 104), (45, 100), (48, 95)], "y", 80, 83, FIXED_ID["crack"])
    # 苔（背中の瘤上面・肩口・襟の後ろ）
    moss_patch(c, T, 46, 74, 8, 5, rng, lumps=3)
    moss_patch(c, T, 75, 70, 6, 4, rng, lumps=2)
    moss_patch(c, T, 60, 69, 12, 4, rng, lumps=3)


def sculpt_head(c: BlockCanvas, rng):
    """襟に沈む一枚岩の頭＋張り出した眉稜＋琥珀に光るバイザー眼＋額のルーン＋金の額帯。"""
    H = "Head"
    cbox(c, 48, 40, 110, 72, 64, 134, H, M_STONE, ch=3, top=2)
    cbox(c, 50, 38, 110, 70, 42, 120, H, M_STONE, ch=2, bias=0.02)      # 顎
    cbox(c, 47, 36, 125, 73, 41, 130, H, M_STONE, ch=1, bias=0.10)      # 眉稜
    # バイザーの切り欠き（1 vox 凹み）＋琥珀の眼
    c.carve_fine(50, 38, 120, 70, 41, 125, H)
    c.fine_box(50, 41, 120, 70, 42, 125, H, FIXED_ID["visor_dark"])
    for ex in (52, 62):
        c.fine_box(ex, 40, 121, ex + 6, 41, 124, H, FIXED_ID["eye_amber"])
        c.paint_fine(ex + 2, 40, 122, ex + 4, 41, 123, H, FIXED_ID["eye_bright"])
    # 額のルーン（眉稜前面の菱形）＋金の額帯
    paint_line(c, H, [(60, 129), (58, 127), (60, 125), (62, 127), (60, 129)], "y", 36, 37, FIXED_ID["rune_m"])
    c.paint_fine(60, 36, 127, 61, 37, 128, H, FIXED_ID["rune_l"])
    c.paint_fine(48, 41, 130, 72, 64, 132, H, M_GOLD, bias=0.08)
    c.paint_fine(48, 36, 130, 72, 41, 131, H, M_GOLD, bias=0.08)
    # 頬のヒビと側頭部の縦ルーン
    paint_line(c, H, [(67, 119), (65, 116), (67, 113)], "y", 38, 41, FIXED_ID["crack"])
    paint_line(c, H, [(44, 128), (44, 120), (48, 120)], "x", 48, 49, FIXED_ID["rune_m"])
    paint_line(c, H, [(44, 128), (44, 120), (48, 120)], "x", 71, 72, FIXED_ID["rune_m"])
    # 頭頂の苔
    moss_patch(c, H, 56, 54, 6, 7, rng, lumps=2)


def sculpt_arms(c: BlockCanvas, rng):
    """巨岩の肩当て＋玄武岩の上腕＋巨大な石の前腕（金ブレーサー＆腕ルーン）＋ハンマーのような拳。"""
    for side in ("R", "L"):
        sh, fa, fi = f"Shoulder_{side}", f"Forearm_{side}", f"Fist_{side}"
        x = lambda v: mxp(side, v)
        # 肩の巨岩（z=88..116）＋金縁＋上腕（z=70..88）
        a, b = mx(side, 6, 30)
        cbox(c, a, 38, 88, b, 72, 116, sh, M_STONE, ch=4, top=4, bottom=2)
        a, b = mx(side, 8, 28)
        cbox(c, a, 36, 96, b, 40, 112, sh, M_STONE, ch=2, top=2, bias=0.06)   # 前面の段石
        a, b = mx(side, 5, 31)
        ring(c, a, 37, 90, b, 73, 93, sh, M_GOLD, bias=0.06)
        a, b = mx(side, 10, 28)
        cbox(c, a, 44, 70, b, 66, 88, sh, M_BASALT, ch=2)
        paint_line(c, sh, [(x(12), 110), (x(16), 106), (x(14), 102), (x(18), 98)], "y", 36, 39, FIXED_ID["crack"])
        moss_patch(c, sh, x(17) + 0.5, 56, 10, 13, rng, lumps=4)
        # 前腕（z=40..70）＋肘の石＋金ブレーサー2本＋外側のルーン
        a, b = mx(side, 3, 31)
        cbox(c, a, 38, 40, b, 72, 70, fa, M_STONE, ch=4, top=2)
        a, b = mx(side, 9, 25)
        cbox(c, a, 70, 54, b, 76, 70, fa, M_STONE, ch=2, bias=-0.04)
        a, b = mx(side, 2, 32)
        ring(c, a, 37, 43, b, 73, 47, fa, M_GOLD, bias=0.06)
        ring(c, a, 37, 63, b, 73, 66, fa, M_GOLD, bias=0.06)
        ox0, ox1 = (3, 5) if side == "R" else (W - 5, W - 3)
        paint_line(c, fa, [(52, 61), (52, 56), (46, 56), (46, 51), (52, 51), (52, 48)], "x", ox0, ox1, FIXED_ID["rune_m"])
        paint_line(c, fa, [(60, 61), (60, 49)], "x", ox0, ox1, FIXED_ID["rune_d"])
        paint_line(c, fa, [(x(22), 61), (x(20), 57), (x(23), 53), (x(21), 49)], "y", 38, 41, FIXED_ID["crack"])
        # 拳（z=8..40）＋手首の金帯＋指の溝＋親指＋底面のナックル
        a, b = mx(side, 1, 33)
        cbox(c, a, 36, 12, b, 72, 40, fi, M_STONE, ch=4, bottom=2)
        a, b = mx(side, 0, 34)
        ring(c, a, 35, 36, b, 73, 40, fi, M_GOLD, bias=0.06)
        for gx in (9, 17, 25):
            paint_line(c, fi, [(x(gx), 33), (x(gx), 14)], "y", 36, 38, FIXED_ID["crack"])
        a, b = mx(side, 22, 32)
        cbox(c, a, 31, 22, b, 37, 34, fi, M_STONE, ch=2, top=2, bias=0.08)
        for kx in (3, 11, 19, 25):
            a, b = mx(side, kx, kx + 6)
            cbox(c, a, 40, 8, b, 68, 12, fi, M_BASALT, ch=2, bias=-0.04)
        c.paint_fine(*(lambda p: (p[0], 36, 28, p[1], 38, 31))(mx(side, 4, 8)), fi, FIXED_ID["rune_m"])


def build_golem_canvas(seed: int = 7) -> BlockCanvas:
    rng = np.random.default_rng(seed)
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    sculpt_legs(c, rng)
    sculpt_pelvis(c)
    sculpt_torso(c, rng)
    sculpt_head(c, rng)
    sculpt_arms(c, rng)
    return c


def build_golem_parts(palette_index: dict = INDEX, report: bool = True) -> dict[str, np.ndarray]:
    """全 15 パーツ配列辞書（Root 以外の全ボーン）を返す。孤立片除去で 3% 超減ったパーツがあれば停止する。"""
    c = build_golem_canvas()
    before = {n: int(np.count_nonzero(c.owner == c.part_id[n])) for n in PART_NAMES}
    c.enforce_clean_components()
    after = {n: int(np.count_nonzero(c.owner == c.part_id[n])) for n in PART_NAMES}
    for n in PART_NAMES:
        lost = before[n] - after[n]
        if report:
            print(f"  voxels {n:<11} {after[n]:>6}  (dropped {lost})")
        if lost > 0.03 * max(1, before[n]):
            raise RuntimeError(f"{n} の孤立片除去で {lost} vox 消えました（造形の分断を確認してください）")
    lift_back_and_side_faces(c)
    colors = paint_shaded_colors(c, palette_index, RAMPS, FIXED_ID)
    return {n: np.where(c.owner == c.part_id[n], colors, 0).astype(np.uint8) for n in PART_NAMES}


def lift_back_and_side_faces(c: BlockCanvas, back=0.30, side=0.18):
    """正面寄りの光源で背面・側面の大きな石面が最暗色に潰れないよう、露出面ボクセルの階調を持ち上げる。"""
    filled = c.owner > 0
    p = np.pad(filled, 1, mode="constant")
    open_back = ~p[1:-1, 2:, 1:-1]                       # +Y（背面）が空気
    open_side = ~p[2:, 1:-1, 1:-1] | ~p[:-2, 1:-1, 1:-1]  # ±X（側面）が空気
    c.shade_bias[filled & open_back] += back
    c.shade_bias[filled & open_side & ~open_back] += side


# ---------------------------------------------------------------------------
# アニメーション（24fps・重い溜めと snap インパクト）
# ---------------------------------------------------------------------------
FPS = 24


def _keys(frames, eulers, offsets=None, eases=None):
    out = []
    for i, f in enumerate(frames):
        k = {"frame": f, "euler": list(eulers[i])}
        if offsets is not None:
            k["offset"] = list(offsets[i])
        if eases is not None and i > 0 and eases[i - 1]:
            k["ease"] = eases[i - 1]
        out.append(k)
    return out


def _x(vals):
    return [(v, 0, 0) for v in vals]


# --- 静的ポーズ FK（クリップ構築時の IK・角度探索用） --------------------------
_PIV = {b["name"]: np.array(b["pivot"], dtype=float) for b in BONES}
# 拳の造形 bbox（ナックル z=8・金帯込み）。L は X ミラー。
_FIST_BOX = {"R": ((0, 35, 8), (34, 73, 40)), "L": ((W - 34, 35, 8), (W, 73, 40))}


def pose_fk(pose: dict):
    """{bone: (euler, offset)} の静的ポーズを evaluate_fk で評価する。"""
    clip = {"bones": {n: [{"euler": tuple(e), "offset": tuple(o)}] for n, (e, o) in pose.items()}}
    return evaluate_fk(BONES, clip, 0)


def _fist_corners(side, wpos, wrot):
    (x0, y0, z0), (x1, y1, z1) = _FIST_BOX[side]
    pts = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], dtype=float)
    R = _quat_to_mat(wrot[f"Fist_{side}"])
    return (pts - _PIV[f"Fist_{side}"]) @ R.T + wpos[f"Fist_{side}"]


def _fist_center(side, wpos, wrot):
    return _fist_corners(side, wpos, wrot).mean(axis=0)


def _leg_world(pel_e, pel_off, side, t, s, f):
    pose = {"Pelvis": (pel_e, pel_off), f"Thigh_{side}": ((t, 0, 0), (0, 0, 0)),
            f"Shin_{side}": ((s, 0, 0), (0, 0, 0)), f"Foot_{side}": ((f, 0, 0), (0, 0, 0))}
    wpos, wrot = pose_fk(pose)
    return wpos[f"Foot_{side}"], wrot[f"Foot_{side}"]


def solve_leg(pel_e, pel_off, side, delta, pitch=0.0, guess=(-10.0, 20.0)):
    """足首ピボットを rest + delta へ運ぶ 股/膝 X 角（膝は +X 側の解）と、足裏ピッチ pitch°（+ でつま先上げ）になる足首角を解く。"""
    target = _PIV[f"Foot_{side}"] + np.asarray(delta, dtype=float)
    t, s = float(guess[0]), max(2.0, float(guess[1]))
    for _ in range(80):
        pos, _ = _leg_world(pel_e, pel_off, side, t, s, 0.0)
        err = target - pos
        if np.linalg.norm(err) < 1e-3:
            break
        h = 0.05
        J = np.column_stack([
            (_leg_world(pel_e, pel_off, side, t + h, s, 0.0)[0] - pos) / h,
            (_leg_world(pel_e, pel_off, side, t, s + h, 0.0)[0] - pos) / h,
        ])
        step = np.linalg.solve(J.T @ J + 1e-3 * np.eye(2), J.T @ err)
        n = np.linalg.norm(step)
        if n > 8.0:
            step *= 8.0 / n
        t = float(np.clip(t + step[0], -120.0, 90.0))
        s = float(np.clip(s + step[1], 0.5, 150.0))

    def toe_pitch(f):
        _, r = _leg_world(pel_e, pel_off, side, t, s, f)
        v = quat_rotate(r, np.array([0.0, -1.0, 0.0]))
        return np.degrees(np.arcsin(np.clip(v[2], -1, 1)))

    f = -(t + s + pel_e[0]) - pitch
    for _ in range(20):
        g = toe_pitch(f) - pitch
        if abs(g) < 1e-3:
            break
        d = (toe_pitch(f + 0.05) - toe_pitch(f)) / 0.05
        f -= g / (d if abs(d) > 1e-6 else -1.0)
    return round(t, 3), round(s, 3), round(f, 3)


def ik_leg_keys(frames, pel_e, pel_off, targets, eases=None):
    """各キーフレームの骨盤姿勢に対して両脚を IK で解き、Thigh/Shin/Foot のキー列を返す。
    targets[side][i] = (dy, dz, pitch)。"""
    out = {}
    for side in ("R", "L"):
        th, sh, ft = [], [], []
        guess = (-6.0, 12.0)
        for i in range(len(frames)):
            dy, dz, pitch = targets[side][i]
            t, s, f = solve_leg(pel_e[i], pel_off[i], side, (0.0, dy, dz), pitch, guess)
            th.append((t, 0, 0)), sh.append((s, 0, 0)), ft.append((f, 0, 0))
        out[f"Thigh_{side}"] = _keys(frames, th, eases=eases)
        out[f"Shin_{side}"] = _keys(frames, sh, eases=eases)
        out[f"Foot_{side}"] = _keys(frames, ft, eases=eases)
    return out


def tune_shoulder_x(base_pose: dict, side_y: dict, target_min_z: float, lo=-150.0, hi=0.0):
    """両肩の X 角を二分探索し、両拳の最小 z を target_min_z に合わせる（肩を下げるほど拳は低くなる）。"""
    def fist_min(sx):
        pose = dict(base_pose)
        for side in ("R", "L"):
            pose[f"Shoulder_{side}"] = ((sx, side_y[side], 0), (0, 0, 0))
        wpos, wrot = pose_fk(pose)
        return min(_fist_corners(s, wpos, wrot)[:, 2].min() for s in ("R", "L"))
    # lo（腕を前へ高く）ほど拳が高い前提で単調区間を探索
    a, b = lo, hi
    for _ in range(50):
        m = 0.5 * (a + b)
        if fist_min(m) > target_min_z:
            a = m
        else:
            b = m
    return round(0.5 * (a + b), 2)


def _loop_close(keys_by_bone):
    """ループクリップの最終キーを先頭キーと完全一致させる。"""
    for keys in keys_by_bone.values():
        keys[-1]["euler"] = list(keys[0]["euler"])
        if "offset" in keys[0]:
            keys[-1]["offset"] = list(keys[0]["offset"])


def _idle_clip():
    f = [0, 32, 64]
    pel_e = [(0, 0, -1), (1, 0, 1), (0, 0, -1)]
    pel_o = [(0, 0, -1.0), (0, 0, -2.2), (0, 0, -1.0)]
    planted = [(0.0, 0.0, 0.0)] * 3
    bones = {
        "Pelvis": _keys(f, pel_e, pel_o),
        "Torso": _keys(f, [(1, 0, 1.5), (3.5, 0, -1.5), (1, 0, 1.5)], [(0, 0, 0), (0, 0, 0.6), (0, 0, 0)]),
        "Head": _keys(f, [(0, 2, 2), (2, -2, -3), (0, 2, 2)]),
        "Shoulder_R": _keys(f, [(2, 0, 0), (-3, 0, 0), (2, 0, 0)]),
        "Forearm_R": _keys(f, _x([-6, -10, -6])),
        "Fist_R": _keys(f, _x([0, -3, 0])),
        "Shoulder_L": _keys(f, [(-2, 0, 0), (3, 0, 0), (-2, 0, 0)]),
        "Forearm_L": _keys(f, _x([-9, -5, -9])),
        "Fist_L": _keys(f, _x([-2, 1, -2])),
        **ik_leg_keys(f, pel_e, pel_o, {"R": planted, "L": planted}),
    }
    _loop_close(bones)
    return {"frames": 64, "loop": True, "peak": 32, "bones": bones}


def _walk_ankle(p):
    """R 脚の足首軌道（位相 p∈[0,1)）: 前半は接地して後ろへ送り、後半は持ち上げて前へ振り出す（その場歩き）。"""
    stride = 9.0
    if p < 0.5:
        u = p / 0.5
        return (-stride + 2 * stride * u, 0.0, 0.0)
    u = (p - 0.5) / 0.5
    w = u * u * (3 - 2 * u)
    lift = 10.0 * np.sin(np.pi * u)
    pitch = -14.0 * np.sin(np.pi * min(1.0, u * 2.0)) * (u < 0.5) + 10.0 * np.sin(np.pi * u) * (u >= 0.5)
    return (stride - 2 * stride * w, lift, float(pitch))


def _walk_clip():
    n = 48
    f = list(range(0, n + 1, 4))
    pel_e, pel_o = [], []
    for fr in f:
        a = 2 * np.pi * fr / n
        # 接地直後（f4 / f28）に最も沈むドスン、パッシング（f16 / f40）で最も高い
        bob = -3.2 - 1.6 * np.cos(2 * (a - 2 * np.pi * 4 / n))
        pel_e.append((0.0, round(-2.0 * np.sin(a), 3), round(6.0 * np.cos(a), 3)))
        pel_o.append((0.0, 0.0, round(float(bob), 3)))
    targets = {"R": [], "L": []}
    for fr in f:
        targets["R"].append(_walk_ankle((fr / n) % 1.0))
        targets["L"].append(_walk_ankle((fr / n + 0.5) % 1.0))
    bones = {"Pelvis": _keys(f, pel_e, pel_o, eases=["linear"] * (len(f) - 1))}
    bones.update(ik_leg_keys(f, pel_e, pel_o, targets, eases=["linear"] * (len(f) - 1)))
    f6 = [0, 6, 12, 18, 24, 30, 36, 42, 48]
    sh = lambda v: v + [v[0]]
    ph = lambda v: sh(v[4:] + v[:4])  # 半周期ずらし（L 側）
    bones["Torso"] = _keys(
        f6, sh([(6, 2, -9), (7, 2, -8), (6, 0, -3), (5, -2, 4), (6, -2, 9), (7, -2, 8), (6, 0, 3), (5, 2, -4)]))
    bones["Head"] = _keys(
        f6, sh([(-4, 0, 5), (-6, 0, 4), (-4, 0, 1), (-3, 0, -3), (-4, 0, -5), (-6, 0, -4), (-4, 0, -1), (-3, 0, 3)]))
    arm = [16, 14, 4, -10, -20, -18, -6, 8]
    fore = [-8, -10, -12, -16, -20, -18, -14, -10]
    bones["Shoulder_R"] = _keys(f6, _x(sh(arm)))
    bones["Shoulder_L"] = _keys(f6, _x(ph(arm)))
    bones["Forearm_R"] = _keys(f6, _x(sh(fore)))
    bones["Forearm_L"] = _keys(f6, _x(ph(fore)))
    _loop_close(bones)
    return {"frames": n, "loop": True, "peak": 4, "bones": bones}


def _heavy_punch_clip():
    # 0 構え → 18 溜め（胴を捻り右拳を大きく後ろへ）→ 23 溜め極み（左足を浮かせる）→ 28 踏み込みインパクト(snap)
    # → 34 フォロースルー → 46 余韻 → 60 復帰
    f = [0, 18, 23, 28, 34, 46, 60]
    e = ["smooth", "ease_out", "snap", "ease_out", "smooth", "smooth"]
    z0 = (0, 0, 0)
    pel_e = [z0, (-3, 0, -10), (-4, 0, -12), (6, 0, 8), (7, 0, 10), (5, 0, 7), z0]
    pel_o = [(0, 0, -1.0), (0, 3.0, -2.5), (0, 3.5, -2.0), (0, -5.0, -5.0), (0, -6.0, -5.5), (0, -4.0, -4.0), (0, 0, -1.0)]
    planted = [(0.0, 0.0, 0.0)] * len(f)
    step_l = [(0, 0, 0), (0, 0, 0), (-5, 7, 6), (-14, 0, 0), (-14, 0, 0), (-14, 0, 0), (0, 0, 0)]
    return {"frames": 60, "loop": False, "peak": 28, "bones": {
        "Pelvis": _keys(f, pel_e, pel_o, e),
        "Torso": _keys(f, [z0, (-6, 0, -26), (-8, 0, -32), (14, 0, 14), (16, 0, 17), (10, 0, 11), z0], eases=e),
        "Head": _keys(f, [z0, (4, 0, 18), (4, 0, 22), (-8, 0, -14), (-8, 0, -16), (-4, 0, -10), z0], eases=e),
        "Shoulder_R": _keys(f, _x([0, 38, 44, -98, -101, -76, 0]), eases=e),
        "Forearm_R": _keys(f, _x([0, -80, -88, -6, -4, -20, 0]), eases=e),
        "Fist_R": _keys(f, _x([0, -12, -14, 4, 6, 0, 0]), eases=e),
        "Shoulder_L": _keys(f, _x([0, -38, -42, 22, 24, 12, 0]), eases=e),
        "Forearm_L": _keys(f, _x([0, -50, -56, -36, -34, -24, 0]), eases=e),
        **ik_leg_keys(f, pel_e, pel_o, {"R": planted, "L": step_l}, eases=e),
    }}


def _double_slam_clip():
    # 0 構え → 20 両腕を頭上へ → 27 両拳を頭上で組んで溜め極み → 36 全身で振り下ろし(snap)
    # → 40 着弾（骨盤が沈み胴が前傾）→ 54 着弾ホールド → 72 ゆっくり起き上がり
    f = [0, 20, 27, 36, 40, 54, 72]
    e = ["smooth", "ease_out", "snap", "ease_out", "smooth", "smooth"]
    z0 = (0, 0, 0)
    pel_e = [z0, (-5, 0, 0), (-6, 0, 0), (16, 0, 0), (18, 0, 0), (14, 0, 0), z0]
    pel_o = [(0, 0, -1.0), (0, 1.5, -1.0), (0, 2.0, -1.2), (0, -3.0, -10.0), (0, -3.5, -11.0), (0, -3.0, -9.5), (0, 0, -1.0)]
    tor_e = [z0, (-10, 0, 0), (-12, 0, 0), (30, 0, 0), (34, 0, 0), (28, 0, 0), z0]
    planted = [(0.0, 0.0, 0.0)] * len(f)
    # 組み手: 上腕を前上方へ・肘を後ろへ畳んで頭上で両拳を寄せる（FK 診断で拳中心距離 ~27 vox に調整済み）
    sh_x = [0, -110, -120, None, None, None, 0]
    sh_y = [0, 20, 28, 6, 6, 6, 0]
    fore = [0, -36, -44, -8, -6, -10, 0]
    fist = [0, -8, -12, 0, 0, 0, 0]
    # 振り下ろし〜着弾〜ホールドの肩角は、拳の最小 z が地面直上に来るよう探索で決める
    # （探索は拳の bbox 角で行うため、面取り分 ~4 vox 低めの目標値にする）
    for i, tz in ((3, 2.0), (4, -3.0), (5, -2.5)):
        base = {"Pelvis": (pel_e[i], pel_o[i]), "Torso": (tor_e[i], z0)}
        for side in ("R", "L"):
            base[f"Forearm_{side}"] = ((fore[i], 0, 0), z0)
            base[f"Fist_{side}"] = ((fist[i], 0, 0), z0)
        sh_x[i] = tune_shoulder_x(base, {"R": sh_y[i], "L": -sh_y[i]}, tz)
    return {"frames": 72, "loop": False, "peak": 40, "bones": {
        "Pelvis": _keys(f, pel_e, pel_o, e),
        "Torso": _keys(f, tor_e, eases=e),
        "Head": _keys(f, [z0, (-14, 0, 0), (-16, 0, 0), (-12, 0, 0), (-12, 0, 0), (-8, 0, 0), z0], eases=e),
        "Shoulder_R": _keys(f, [(sh_x[i], sh_y[i], 0) for i in range(len(f))], eases=e),
        "Shoulder_L": _keys(f, [(sh_x[i], -sh_y[i], 0) for i in range(len(f))], eases=e),
        "Forearm_R": _keys(f, _x(fore), eases=e),
        "Forearm_L": _keys(f, _x(fore), eases=e),
        "Fist_R": _keys(f, _x(fist), eases=e),
        "Fist_L": _keys(f, _x(fist), eases=e),
        **ik_leg_keys(f, pel_e, pel_o, {"R": planted, "L": planted}, eases=e),
    }}


def build_anim_config() -> dict:
    return {
        "schema_version": "1.0",
        "fps": FPS,
        "clips": {
            "Idle": _idle_clip(),
            "Walk": _walk_clip(),
            "HeavyPunch": _heavy_punch_clip(),
            "DoubleSlam": _double_slam_clip(),
        },
    }


CLIP_ORDER = ("Idle", "Walk", "HeavyPunch", "DoubleSlam")


def check_anim_contract(cfg: dict):
    """黙って捨てられる契約（未知ボーン名・クリップ順・ループ端点）を assert で塞ぐ。"""
    names = {b["name"] for b in BONES}
    assert BONES[0]["name"] == "Root" and BONES[0]["parent"] is None
    seen = set()
    for b in BONES:
        assert b["parent"] is None or b["parent"] in seen, f"親が子より後ろ: {b['name']}"
        seen.add(b["name"])
    assert tuple(cfg["clips"]) == CLIP_ORDER, tuple(cfg["clips"])
    for cname, clip in cfg["clips"].items():
        for k in ("frames", "loop", "peak"):
            assert k in clip, (cname, k)
        for bname, keys in clip["bones"].items():
            assert bname in names, f"{cname}: 骨格に無いボーン名 {bname}"
            assert keys[0]["frame"] == 0 and keys[-1]["frame"] == clip["frames"], (cname, bname)
            if clip["loop"]:
                assert keys[0]["euler"] == keys[-1]["euler"], f"{cname}/{bname} ループ端点不一致"
                assert keys[0].get("offset", [0, 0, 0]) == keys[-1].get("offset", [0, 0, 0])


# ---------------------------------------------------------------------------
# FK 姿勢診断（Froxel を通さず、パーツ表面ボクセルをワールドへ変換して数値で検証）
# ---------------------------------------------------------------------------
def _quat_to_mat(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _part_points(parts):
    pts = {}
    for n, g in parts.items():
        idx = np.argwhere(g > 0).astype(float)
        # 角 8 点を全て含めるとワールド最小 z の評価が厳密になる
        corners = np.array([[dx, dy, dz] for dx in (0, 1) for dy in (0, 1) for dz in (0, 1)], dtype=float)
        lo, hi = idx.min(axis=0), idx.max(axis=0) + 1
        sub = idx[(idx[:, 2] <= lo[2] + 2) | (idx[:, 2] >= hi[2] - 3) | (idx[:, 1] <= lo[1] + 2) | (idx[:, 1] >= hi[1] - 3)]
        pts[n] = (sub[:, None, :] + corners[None]).reshape(-1, 3)
        pts[n + "#center"] = idx.mean(axis=0) + 0.5
    return pts


def world_points(pts, wpos, wrot, name):
    piv = {b["name"]: np.array(b["pivot"], dtype=float) for b in BONES}
    R = _quat_to_mat(wrot[name])
    p = pts[name]
    return (p - piv[name]) @ R.T + wpos[name]


def pose_report(parts, clips, verbose=True) -> dict:
    """全クリップ全フレームで足裏・拳の最小 z、組み手距離、パンチの前後位置を集計し、受け入れ条件を判定する。"""
    pts = _part_points(parts)
    rep = {}
    for cname, clip in clips.items():
        frames = len(next(iter(clip["bones"].values())))
        foot_min, fist_min, rows = 1e9, 1e9, []
        for fr in range(frames):
            wpos, wrot = evaluate_fk(BONES, clip, fr)
            fz = min(world_points(pts, wpos, wrot, f"Foot_{s}")[:, 2].min() for s in "LR")
            hz = min(world_points(pts, wpos, wrot, f"Fist_{s}")[:, 2].min() for s in "LR")
            allz = min(world_points(pts, wpos, wrot, n)[:, 2].min() for n in PART_NAMES)
            cen = {}
            for s in "LR":
                R = _quat_to_mat(wrot[f"Fist_{s}"])
                piv = np.array(next(b["pivot"] for b in BONES if b["name"] == f"Fist_{s}"))
                cen[s] = (pts[f"Fist_{s}#center"] - piv) @ R.T + wpos[f"Fist_{s}"]
            tor_front = world_points(pts, wpos, wrot, "Torso")[:, 1].min()
            tor_back = world_points(pts, wpos, wrot, "Torso")[:, 1].max()
            foot_min, fist_min = min(foot_min, fz), min(fist_min, hz)
            rows.append({"frame": fr, "foot_min_z": fz, "fist_min_z": hz, "all_min_z": allz,
                         "fist_R": cen["R"], "fist_L": cen["L"], "torso_front_y": tor_front, "torso_back_y": tor_back})
        rep[cname] = {"foot_min_z": foot_min, "fist_min_z": fist_min, "rows": rows}
        if verbose:
            print(f"[{cname}] foot_min_z={foot_min:.2f} fist_min_z={fist_min:.2f}")
    return rep


def check_poses(rep, cfg, verbose=True):
    """受け入れ条件: 足のめり込み < 1.5 vox、地面より下に潜るパーツなし（着弾拳のみ -1 まで許容）、
    組み手で両拳が寄る＆頭上、パンチ溜めで右拳が後方・ピークで胴前面より前、着弾で拳が地面付近。"""
    problems = []
    for cname, r in rep.items():
        if r["foot_min_z"] < -1.5:
            problems.append(f"{cname}: 足が {r['foot_min_z']:.2f} vox めり込み")
        for row in r["rows"]:
            if row["all_min_z"] < -1.5:
                problems.append(f"{cname} f{row['frame']}: パーツが地面下 {row['all_min_z']:.2f}")
                break
    hp = rep["HeavyPunch"]["rows"]
    wind, peak = hp[23], hp[cfg["clips"]["HeavyPunch"]["peak"]]
    if verbose:
        print(f"  HeavyPunch windup fist_R={np.round(wind['fist_R'], 1)} torso_back_y={wind['torso_back_y']:.1f}")
        print(f"  HeavyPunch peak   fist_R={np.round(peak['fist_R'], 1)} torso_front_y={peak['torso_front_y']:.1f}")
    if wind["fist_R"][1] < 66:
        problems.append(f"HeavyPunch 溜め: 右拳が十分後ろにない (y={wind['fist_R'][1]:.1f})")
    if peak["fist_R"][1] > peak["torso_front_y"] - 30:
        problems.append(f"HeavyPunch ピーク: 右拳が胴前面より十分前にない (y={peak['fist_R'][1]:.1f})")
    ds = rep["DoubleSlam"]["rows"]
    clasp, slam = ds[27], ds[cfg["clips"]["DoubleSlam"]["peak"]]
    dist = float(np.linalg.norm(clasp["fist_R"] - clasp["fist_L"]))
    if verbose:
        print(f"  DoubleSlam clasp fist_R={np.round(clasp['fist_R'], 1)} fist_L={np.round(clasp['fist_L'], 1)} dist={dist:.1f}")
        print(f"  DoubleSlam slam  fist_R={np.round(slam['fist_R'], 1)} fist_min_z={slam['fist_min_z']:.2f} foot_min_z={slam['foot_min_z']:.2f}")
    if dist > 36:
        problems.append(f"DoubleSlam 組み手: 両拳が離れすぎ ({dist:.1f})")
    if min(clasp["fist_R"][2], clasp["fist_L"][2]) < 134:
        problems.append("DoubleSlam 組み手: 両拳が頭上にない")
    if not (-1.0 <= slam["fist_min_z"] <= 4.0):
        problems.append(f"DoubleSlam 着弾: 拳の最小 z={slam['fist_min_z']:.2f}（0〜4 vox が目標）")
    if slam["fist_R"][1] > 40:
        problems.append(f"DoubleSlam 着弾: 拳が体の前にない (y={slam['fist_R'][1]:.1f})")
    return problems


# ---------------------------------------------------------------------------
# 実機撮影
# ---------------------------------------------------------------------------
SUB = "ENEMY 04 Ancient Stone Golem | 2.25m | 16 bones"


def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float,
             target: str, ortho: float, title: str, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title, "--subtitle", f"{SUB} | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True, timeout=180)
    return out


def _compose_strip(renders: Path, panels, out_name: str, crop=(300, 60, 980, 700)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(renders / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(renders / out_name)


def render_all(glb: Path, cfg: dict):
    renders = OUT_DIR / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    idx = {n: i for i, n in enumerate(CLIP_ORDER)}
    ty, o = 1.15, 3.2
    for name, yaw, pitch, oo in (("front", 0, 5, o), ("left", 90, 5, o), ("back", 180, 5, o),
                                 ("right", -90, 5, o), ("quarter", 30, 20, o + 0.2)):
        _capture(renders, name, [glb], idx["Idle"], 0.0, yaw, pitch, f"0,{ty},0", oo, f"GOLEM | {name}")
    _compose_strip(renders, [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")

    hp, ds, wk = cfg["clips"]["HeavyPunch"], cfg["clips"]["DoubleSlam"], cfg["clips"]["Walk"]
    shots = (
        ("walk_stomp", "Walk", 6 / wk["frames"], 34, "1. Walk Stomp"),
        ("punch_windup", "HeavyPunch", 23 / hp["frames"], 34, "2. HeavyPunch Windup"),
        ("punch_peak", "HeavyPunch", hp["peak"] / hp["frames"], 34, "3. HeavyPunch Impact"),
        ("slam_clasp", "DoubleSlam", 27 / ds["frames"], 34, "4. DoubleSlam Clasp"),
        ("slam_peak", "DoubleSlam", ds["peak"] / ds["frames"], 34, "5. DoubleSlam Impact"),
    )
    panels = []
    # 頭上で拳を組むショットは全高 ~2.9m に達するため、注視点を上げて画角を広げる
    framing = {"slam_clasp": (ty + 0.45, o + 1.3)}
    for key, clip, frac, yaw, label in shots:
        cy, oo = framing.get(key, (ty + 0.1, o + 0.6))
        _capture(renders, key, [glb], idx[clip], frac, yaw, 16, f"0,{cy},-0.2", oo, f"GOLEM | {label}")
        panels.append((key, label))
    _compose_strip(renders, panels, "combat_strip.png", crop=(260, 40, 1020, 710))
    # 側面からの攻撃シルエット（パンチの前後動・振り下ろしの軌道確認）
    _capture(renders, "punch_peak_side", [glb], idx["HeavyPunch"], hp["peak"] / hp["frames"], -90, 6, f"0,{ty},-0.3", o + 0.6, "GOLEM | HeavyPunch side")
    _capture(renders, "slam_clasp_side", [glb], idx["DoubleSlam"], 27 / ds["frames"], -90, 6, f"0,{ty + 0.3},0", o + 0.9, "GOLEM | DoubleSlam clasp side")
    _capture(renders, "slam_peak_side", [glb], idx["DoubleSlam"], ds["peak"] / ds["frames"], -90, 6, f"0,{ty - 0.2},-0.3", o + 0.6, "GOLEM | DoubleSlam impact side")
    if IBUKI_GLB.exists():
        _capture(renders, "scale_vs_ibuki", [IBUKI_GLB, glb], 0, 0.0, 16, 12, "0,1.1,0", 3.6,
                 "Scale check: IBUKI 1.5m vs GOLEM 2.25m", ("--spacing", "2.0"))
    return sorted(str(p) for p in renders.glob("*.png"))


# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report-only", action="store_true", help="FK 姿勢診断のみ実行")
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    cfg = build_anim_config()
    check_anim_contract(cfg)
    clips = build_clips_from_config(cfg)
    assert tuple(clips) == CLIP_ORDER

    print("[1/4] sculpt golem parts", flush=True)
    parts = build_golem_parts(INDEX)
    verify_rig_parts(parts, BONES)
    occ_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    print(f"  occupied height = {occ_z} vox = {occ_z / VOX_PER_METER:.3f} m", flush=True)

    print("[2/4] FK pose diagnostics", flush=True)
    rep = pose_report(parts, clips)
    problems = check_poses(rep, cfg)
    for p in problems:
        print("  !!", p)
    if args.report_only:
        return
    if problems:
        raise SystemExit("FK 姿勢診断が受け入れ条件を満たしていません")

    print("[3/4] export + Khronos validation", flush=True)
    glb = OUT_DIR / "glb" / "golem.glb"
    metrics = export_rigged_humanoid_glb(glb, parts, PALETTE, INDEX, BONES, clips,
                                         vox_per_meter=VOX_PER_METER, tile_vox=TILE_VOX)
    print(json.dumps({"golem": metrics}, indent=2, default=str), flush=True)

    if not args.no_renders:
        print("[4/4] quarter_viewer renders", flush=True)
        for p in render_all(glb, cfg):
            print("  ", p)


if __name__ == "__main__":
    main()
