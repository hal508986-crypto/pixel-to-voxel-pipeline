"""常時浮遊する空棲ワイバーン（敵 #5 `wyvern`）を造形・リグ化し、GLB 出力・品質検証・C++ 実機撮影まで一括で行う。

造形はイブキ／ヒルデと同じ「2 vox 面取りブロック＋1 vox の角・鱗・棘＋3D 局所 AO（compute_clean_shading）」。
二足の翼竜で、エメラルド＝ティールの鱗・黒曜石の背・緋色の翼膜・金の腹板・琥珀に燃える瞳・
火の灯る口腔を持つ可動下顎・蝙蝠型の二関節翼・猛禽の脚・毒刃付きの三節尾で構成する。

座標系（ボクセル空間 Z-up, 70 vox = 1.0 m）:
  X: 0..179 (中心 90; +X=左, -X=右)
  Y: 0..169 (-Y=正面。鼻先 y≈2 → 尾刃 y≈166)
  Z: 0..89  (静止姿勢の最下点＝爪先 z=0。全クリップで Body に +HOVER vox の浮遊オフセットを常時付与)

`normalize_rigged_glb` は静止メッシュを Y=0 に接地させるため、浮遊は「Body ボーンの平行移動」で
全クリップ・全キーに焼き込む。FK で全フレームの最下点を測る浮遊ゲートを Froxel 実行前に通す。
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

if __package__:
    from .humanoid_base3h import BlockCanvas, paint_shaded_colors
    from .humanoid_rig3h import build_clips_from_config, evaluate_fk, export_rigged_humanoid_glb, verify_rig_parts
    from .procedural_statues import _largest_component
else:
    from humanoid_base3h import BlockCanvas, paint_shaded_colors
    from humanoid_rig3h import build_clips_from_config, evaluate_fk, export_rigged_humanoid_glb, verify_rig_parts
    from procedural_statues import _largest_component


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUTPUT = OUTPUTS / "enemies" / "wyvern"
GLB_PATH = OUTPUT / "glb" / "wyvern.glb"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"

VOX_PER_METER = 70.0
SHAPE = (180, 170, 90)
CX = 90  # 左右対称の中心（ボクセル境界）。右側は x_R = 179 - x_L で鏡像化する。

# 浮遊: Body の Z オフセット基準値（70 vox/m で 68 vox ≒ 0.97 m）
HOVER = 68.0
CORE_MIN_M = 0.85    # 胴・脚（爪先含む）の最下点が常に満たすべき高度
CORE_MAX_M = 1.25    # 胴・脚の最下点がこれを超えて舞い上がらない（画角・接地感の上限）
ALL_MIN_M = 0.60     # 翼端・尾先を含む全ジオメトリの最下点

PART_NAMES = (
    "Body", "Neck", "Head", "Jaw",
    "WingInner_L", "WingOuter_L", "WingInner_R", "WingOuter_R",
    "Leg_L", "Leg_R", "Tail1", "Tail2", "TailTip",
)
CORE_PARTS = ("Body", "Leg_L", "Leg_R")
MIRROR = {"WingInner_L": "WingInner_R", "WingOuter_L": "WingOuter_R", "Leg_L": "Leg_R"}

# ── 骨格（Root はジオメトリを持たない。L のピボットを x→180-x で R に鏡像）──
_PIVOTS_L = {
    "Root": (90, 70, 0),
    "Body": (90, 70, 30),
    "Neck": (90, 44, 40),
    # 実機の火炎ブレス銃口は Head ボーン局所 (前0.28m, 下0.22m) 固定なので、口元に来るよう頭頂後方へ置く
    "Head": (90, 27, 68),
    "Jaw": (90, 30, 54),
    "WingInner_L": (104, 55, 40),
    "WingOuter_L": (140, 52, 46),
    "Leg_L": (98, 82, 18),
    "Tail1": (90, 98, 30),
    "Tail2": (90, 122, 27),
    "TailTip": (90, 144, 24),
}
_PARENTS = {
    "Root": None, "Body": "Root", "Neck": "Body", "Head": "Neck", "Jaw": "Head",
    "WingInner_L": "Body", "WingOuter_L": "WingInner_L",
    "WingInner_R": "Body", "WingOuter_R": "WingInner_R",
    "Leg_L": "Body", "Leg_R": "Body",
    "Tail1": "Body", "Tail2": "Tail1", "TailTip": "Tail2",
}


def _pivot(name):
    if name in _PIVOTS_L:
        return list(map(float, _PIVOTS_L[name]))
    left = name[:-2] + "_L"
    x, y, z = _PIVOTS_L[left]
    return [float(2 * CX - x), float(y), float(z)]


BONES = [{"name": n, "parent": _PARENTS[n], "pivot": _pivot(n)} for n in ("Root",) + PART_NAMES]
CLIP_NAMES = ("Idle", "Fly", "TailWhip", "FireballSpit")

# ── パレット ──
PALETTE = {
    # エメラルド＝ティールの鱗
    "teal_s": (12, 44, 52), "teal_d": (20, 80, 86), "teal_m": (30, 122, 116), "teal_l": (74, 172, 150),
    # 黒曜石の背・翼骨
    "obs_s": (18, 16, 26), "obs_d": (34, 30, 44), "obs_m": (54, 48, 68), "obs_l": (84, 76, 100),
    # 金の腹板
    "gold_d": (150, 96, 34), "gold_m": (206, 150, 58), "gold_l": (244, 200, 104),
    # 緋色の翼膜
    "mem_d": (78, 14, 28), "mem_m": (128, 26, 40), "mem_l": (178, 48, 54),
    # 緋の棘・尾刃
    "crim_d": (104, 18, 26), "crim_m": (164, 34, 38), "crim_l": (220, 74, 58),
    # 角（骨色）
    "horn_d": (96, 84, 80), "horn_m": (170, 152, 130), "horn_l": (228, 214, 184),
    # 爪
    "claw_d": (30, 26, 34), "claw_m": (58, 52, 64), "claw_l": (98, 90, 104),
    # 固定色: 琥珀の瞳・口腔の火・牙・毒
    "eye_glow": (255, 168, 36), "eye_core": (255, 240, 168), "eye_dark": (44, 12, 14),
    "mouth": (72, 14, 18), "fire_glow": (255, 110, 28), "fire_core": (255, 208, 92),
    "tooth": (242, 234, 212), "venom": (150, 232, 70),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_TEAL, M_OBS, M_GOLD, M_MEM, M_CRIM, M_HORN, M_CLAW = 1, 2, 3, 4, 5, 6, 7
RAMPS = {
    M_TEAL: ((-0.34, -0.02, 0.40), ("teal_s", "teal_d", "teal_m", "teal_l")),
    M_OBS: ((-0.30, 0.00, 0.40), ("obs_s", "obs_d", "obs_m", "obs_l")),
    M_GOLD: ((-0.20, 0.32), ("gold_d", "gold_m", "gold_l")),
    M_MEM: ((-0.24, 0.30), ("mem_d", "mem_m", "mem_l")),
    M_CRIM: ((-0.22, 0.30), ("crim_d", "crim_m", "crim_l")),
    M_HORN: ((-0.22, 0.30), ("horn_d", "horn_m", "horn_l")),
    M_CLAW: ((-0.22, 0.30), ("claw_d", "claw_m", "claw_l")),
}
_FIXED_NAMES = ("eye_glow", "eye_core", "eye_dark", "mouth", "fire_glow", "fire_core", "tooth", "venom",
                "gold_d", "mem_d", "obs_s")
FIXED = {name: 40 + i for i, name in enumerate(_FIXED_NAMES)}
F_SEAM = FIXED["gold_d"]   # 腹板の継ぎ目
F_VEIN = FIXED["mem_d"]    # 翼膜の脈
F_PUPIL_RING = FIXED["obs_s"]


# ────────────────────────────── 造形ヘルパー ──────────────────────────────

def _chamfer_box(c, x0, x1, y0, y1, z0, z1, part, mat, axis, ch, overwrite=True, bias=0.0):
    """axis 方向に伸びる箱を、断面の四隅を ch vox 面取りした形で置く（今回置く範囲だけを削り、既存ボクセルは削らない）。"""
    lo = [max(0, int(round(v))) for v in (x0, y0, z0)]
    hi = [min(n, int(round(v))) for n, v in zip(c.shape, (x1, y1, z1))]
    if any(a >= b for a, b in zip(lo, hi)):
        return
    sl = tuple(slice(a, b) for a, b in zip(lo, hi))
    m = np.ones([b - a for a, b in zip(lo, hi)], dtype=bool)
    if ch > 0:
        u, v = [i for i in range(3) if i != axis]
        for ua in (slice(0, ch), slice(-ch, None)):
            for va in (slice(0, ch), slice(-ch, None)):
                idx = [slice(None)] * 3
                idx[u], idx[v] = ua, va
                m[tuple(idx)] = False
    if not overwrite:
        m &= c.owner[sl] == 0
    c.owner[sl][m] = c.part_id[part]
    c.mat[sl][m] = mat
    if bias:
        c.shade_bias[sl][m] = bias


def _tube_y(c, x0, x1, y0, y1, z0, z1, part, mat, ch=2, overwrite=True, bias=0.0):
    """Y 方向に伸びる箱（胴・首・尾の基本ブロック）。X-Z 断面の四隅を面取りする。"""
    _chamfer_box(c, x0, x1, y0, y1, z0, z1, part, mat, 1, ch, overwrite, bias)


def _tube_x(c, x0, x1, y0, y1, z0, z1, part, mat, ch=1):
    """X 方向に伸びる箱（翼の腕骨）。Y-Z 断面の四隅を面取りする。"""
    _chamfer_box(c, x0, x1, y0, y1, z0, z1, part, mat, 0, ch)


def _taper(c, part, mat, y0, y1, step, hw, cz, hh, ch=2, overwrite=True):
    """Y 区間を step vox ごとの面取り箱で段々に細らせる（尾・首の段差テーパー）。hw/cz/hh は (始点, 終点)。"""
    n = max(1, int(np.ceil((y1 - y0) / step)))
    for i in range(n):
        ya, yb = y0 + i * step, min(y1, y0 + (i + 1) * step)
        t = (i + 0.5) / n
        w = int(round(hw[0] + (hw[1] - hw[0]) * t))
        z = cz[0] + (cz[1] - cz[0]) * t
        h = int(round(hh[0] + (hh[1] - hh[0]) * t))
        zc = int(round(z))
        _tube_y(c, CX - w, CX + w, ya, yb, zc - h, zc + h, part, mat, ch=min(ch, max(1, w - 1)), overwrite=overwrite)


def _poly_mask_xy(poly, shape_xy):
    """XY 平面の多角形内部（ボクセル中心で判定）のマスクを返す。"""
    xs = np.arange(shape_xy[0])[:, None] + 0.5
    ys = np.arange(shape_xy[1])[None, :] + 0.5
    inside = np.zeros(shape_xy, dtype=bool)
    pts = list(poly)
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if y0 == y1:
            continue
        cond = (ys >= min(y0, y1)) & (ys < max(y0, y1))
        xint = x0 + (ys - y0) * (x1 - x0) / (y1 - y0)
        inside ^= cond & (xs < xint)
    return inside


def _sheet(c, mask_xy, zc_fn, part, mat, thick=2, overwrite=True):
    """XY マスクの各列に、高さ zc_fn(x, y) を中心とした厚さ thick の膜を張る。"""
    for x, y in np.argwhere(mask_xy):
        zc = int(round(zc_fn(x + 0.5, y + 0.5)))
        c.fine_box(x, y, zc - thick // 2, x + 1, y + 1, zc - thick // 2 + thick, part, mat, overwrite=overwrite)


def _part_top(c, part, x, y):
    col = np.flatnonzero(c.owner[x, y, :] == c.part_id[part])
    return int(col[-1]) if len(col) else None


def _spines(c, part, ys, height=4, mat=M_CRIM):
    """背骨沿いの 1〜2 vox 棘（中心 x=89..90）を、そのパーツの背面頂部から立てる。"""
    for y in ys:
        top = _part_top(c, part, CX - 1, y)
        if top is None:
            continue
        c.fine_box(CX - 1, y, top + 1, CX + 1, y + 3, top + 1 + height // 2, part, mat, overwrite=False)
        c.fine_box(CX - 1, y + 1, top + 1 + height // 2, CX + 1, y + 2, top + 1 + height, part, mat, overwrite=False)


# ────────────────────────────── 部位の造形 ──────────────────────────────

def _sculpt_body(c):
    # 胸郭（最も厚い）→ 腹 → 骨盤（尾の付け根）へ段々に絞る
    _tube_y(c, 78, 102, 40, 46, 22, 44, "Body", M_TEAL, ch=4)
    _tube_y(c, 76, 104, 46, 72, 16, 46, "Body", M_TEAL, ch=4)
    _tube_y(c, 78, 102, 72, 88, 18, 42, "Body", M_TEAL, ch=4)
    _tube_y(c, 80, 100, 88, 98, 20, 40, "Body", M_TEAL, ch=4)
    # 肩の筋肉の盛り（翼の付け根を受ける）
    _tube_y(c, 98, 104, 50, 62, 34, 46, "Body", M_TEAL, ch=2)
    _tube_y(c, 76, 82, 50, 62, 34, 46, "Body", M_TEAL, ch=2)


def _sculpt_head(c):
    # 頭蓋（2 vox 面取り）＋鼻面（上顎）
    _tube_y(c, 80, 100, 18, 34, 54, 72, "Head", M_TEAL, ch=4)
    _tube_y(c, 83, 97, 4, 20, 54, 66, "Head", M_TEAL, ch=2)
    # 鼻面の上面を前へ向かって落とす（猛禽的な楔形）
    c.carve_fine(83, 4, 63, 97, 10, 66, "Head")
    c.carve_fine(83, 4, 61, 97, 6, 63, "Head")
    c.carve_fine(83, 10, 65, 97, 14, 66, "Head")
    # 眉稜（黒曜石）: 目の上に張り出す怒り眉
    c.fine_box(80, 16, 66, 100, 24, 72, "Head", M_OBS)
    c.carve_fine(80, 16, 66, 82, 18, 72, "Head")
    c.carve_fine(98, 16, 66, 100, 18, 72, "Head")
    c.fine_box(84, 14, 64, 96, 18, 68, "Head", M_OBS)
    # 頭頂の黒曜石の鱗板
    c.fine_box(84, 22, 72, 96, 34, 74, "Head", M_OBS)
    # 後方へ流れる角（左右）＋頬の小棘
    for flip in (False, True):
        def X(x, flip=flip):
            return 2 * CX - x if flip else x
        c.fine_segment((X(85.5), 30, 70), (X(83), 40, 77), 2.4, "Head", M_HORN)
        c.fine_segment((X(83), 40, 77), (X(80.5), 50, 83), 1.6, "Head", M_HORN)
        c.fine_segment((X(80.5), 50, 83), (X(79.5), 56, 86), 1.0, "Head", M_HORN)
        c.fine_segment((X(81), 30, 60), (X(76.5), 37, 62), 1.3, "Head", M_OBS)
    # 鼻孔
    c.paint_fine(85, 4, 60, 87, 6, 62, "Head", FIXED["mouth"])
    c.paint_fine(93, 4, 60, 95, 6, 62, "Head", FIXED["mouth"])
    # 琥珀に燃える瞳（左右側面＋正面から覗く角）: 外周リング・光彩・芯・縦長の瞳孔
    for x0, x1 in ((80, 83), (97, 100)):
        c.paint_fine(x0, 18, 61, x1, 26, 66, "Head", F_PUPIL_RING)
        c.paint_fine(x0, 19, 62, x1, 25, 65, "Head", FIXED["eye_glow"])
        c.paint_fine(x0, 20, 63, x1, 23, 65, "Head", FIXED["eye_core"])
        c.paint_fine(x0, 21, 62, x1, 22, 65, "Head", FIXED["eye_dark"])
    # 口の天井（顎を開くと見える）: 暗い口腔＋上の牙
    c.paint_fine(85, 6, 54, 95, 32, 55, "Head", FIXED["mouth"])
    for y in range(6, 22, 3):
        c.paint_fine(85, y, 54, 86, y + 1, 55, "Head", FIXED["tooth"])
        c.paint_fine(94, y, 54, 95, y + 1, 55, "Head", FIXED["tooth"])


def _sculpt_jaw(c):
    # 下顎（蝶番 y≈30）: 前方ほど細く、顎先の下面を斜めに落とす
    _tube_y(c, 84, 96, 14, 30, 47, 54, "Jaw", M_TEAL, ch=2)
    _tube_y(c, 85, 95, 6, 14, 48, 54, "Jaw", M_TEAL, ch=2)
    c.carve_fine(84, 6, 47, 96, 10, 50, "Jaw")
    # 顎下の金の喉板
    c.paint_fine(86, 8, 47, 94, 30, 49, "Jaw", M_GOLD)
    # 口腔の火（舌〜喉奥に灯る炎）＋下の牙
    c.paint_fine(86, 9, 53, 94, 30, 54, "Jaw", FIXED["mouth"])
    c.paint_fine(88, 12, 53, 92, 29, 54, "Jaw", FIXED["fire_glow"])
    c.paint_fine(89, 16, 52, 91, 28, 54, "Jaw", FIXED["fire_core"])
    # 面取りで削れた縁の内側（x=87 / 92）に下の牙を並べる
    for y in range(8, 28, 3):
        c.paint_fine(87, y, 53, 88, y + 1, 54, "Jaw", FIXED["tooth"])
        c.paint_fine(92, y, 53, 93, y + 1, 54, "Jaw", FIXED["tooth"])


def _sculpt_neck(c):
    # 胸の前上面から頭蓋の後ろへ立ち上がる段々の首（既存ボクセルは奪わない）
    stack = (
        (30, 38, 34, 46, 10), (36, 44, 32, 46, 9), (42, 50, 30, 44, 8),
        (48, 56, 30, 42, 8), (54, 62, 30, 40, 7), (60, 68, 32, 40, 7),
    )
    for z0, z1, y0, y1, hw in stack:
        _tube_y(c, CX - hw, CX + hw, y0, y1, z0, z1, "Neck", M_TEAL, ch=2, overwrite=False)


def _arm_z(x):
    return 40.0 + (x - 104.0) * (6.0 / 36.0)


def _sculpt_wing_left(c):
    xy = c.shape[:2]
    # 内翼膜（腕骨の後ろ〜体側後方へ張る。後縁は内側へ弧を描く）
    inner = _poly_mask_xy([(105, 56), (140, 51), (140, 98), (131, 92), (121, 89), (112, 88), (105, 86)], xy)
    inner[140:, :] = False
    _sheet(c, inner, lambda x, y: _arm_z(x) - 1.0, "WingInner_L", M_MEM)
    # 腕骨（上腕＋前腕。根元から手首へ細る前縁）
    for x0 in range(104, 140, 6):
        x1 = min(140, x0 + 6)
        t = (x0 - 104) / 36.0
        yc = 55.0 - 3.0 * t
        zc = _arm_z(x0 + 3)
        hy = 3 if t < 0.5 else 2
        hz = 3 if t < 0.5 else 2
        _tube_x(c, x0, x1, int(round(yc - hy)), int(round(yc + hy)), int(round(zc - hz)), int(round(zc + hz)) + 1,
                "WingInner_L", M_TEAL, ch=1)
    c.paint_fine(104, 48, 44, 140, 60, 50, "WingInner_L", M_OBS)  # 腕骨の上面は黒曜石
    # 翼膜の脈
    for xv in (116, 128):
        for y in range(56, 90):
            col = np.flatnonzero(c.owner[xv, y, :] == c.part_id["WingInner_L"])
            if len(col) and c.mat[xv, y, col[0]] == M_MEM:
                c.mat[xv, y, col] = F_VEIN

    # 外翼（手首から先）: 3 本の指骨と、指間で弧を描く膜
    def outer_z(x, y):
        return 45.0 + (x - 140.0) * (3.0 / 37.0)

    outer = _poly_mask_xy([(140, 51), (177, 46), (166, 63), (170, 78), (156, 83), (152, 96), (146, 94), (140, 98)], xy)
    outer[:140, :] = False
    _sheet(c, outer, outer_z, "WingOuter_L", M_MEM)
    wrist = (140.5, 52.0, 46.0)
    for tip, r0, r1 in (((177.0, 46.5, 48.5), 2.2, 1.2), ((170.0, 78.0, 46.5), 1.7, 1.0), ((152.0, 96.0, 45.5), 1.7, 1.0)):
        mid = tuple(a + (b - a) * 0.5 for a, b in zip(wrist, tip))
        c.fine_segment(wrist, mid, r0, "WingOuter_L", M_OBS)
        c.fine_segment(mid, tip, r1, "WingOuter_L", M_OBS)
    # 手首の鉤爪（親指）
    c.fine_segment((141.0, 50.0, 47.0), (144.0, 44.0, 49.0), 1.4, "WingOuter_L", M_CLAW)
    c.fine_segment((144.0, 44.0, 49.0), (146.0, 41.5, 47.0), 0.9, "WingOuter_L", M_CLAW)
    c.fine_box(140, 48, 44, 143, 56, 49, "WingOuter_L", M_OBS)  # 手首の関節塊（内翼と面で接する）


def _sculpt_leg_left(c):
    # 腿（胴の下面に面で接する）→ 後ろへ折り畳んだ脛 → 足 → 前へ曲がる猛禽の爪
    _tube_y(c, 93, 103, 76, 90, 10, 18, "Leg_L", M_TEAL, ch=2)
    _tube_y(c, 95, 102, 84, 94, 4, 12, "Leg_L", M_OBS, ch=2)
    _tube_y(c, 94, 103, 78, 90, 2, 6, "Leg_L", M_OBS, ch=1)
    for x, r in ((95.5, 1.3), (98.5, 1.4), (101.5, 1.3)):
        c.fine_segment((x, 80.0, 3.5), (x, 74.5, 2.2), r, "Leg_L", M_CLAW)
        c.fine_segment((x, 74.5, 2.2), (x, 72.5, 0.6), 0.9, "Leg_L", M_CLAW)
    c.fine_segment((98.5, 89.0, 3.5), (98.5, 93.5, 0.8), 1.1, "Leg_L", M_CLAW)
    # 爪の先端は骨色
    for x in (95, 98, 101):
        c.paint_fine(x, 71, 0, x + 2, 74, 2, "Leg_L", FIXED["tooth"])


def _sculpt_tail(c):
    _taper(c, "Tail1", M_TEAL, 98, 122, 4, (9, 7), (30.0, 27.5), (8, 6), ch=3)
    _taper(c, "Tail2", M_TEAL, 122, 144, 4, (6, 4), (27.0, 24.5), (6, 4), ch=2)
    _taper(c, "TailTip", M_TEAL, 144, 152, 4, (3, 3), (24.0, 24.0), (3, 3), ch=1)
    # 毒刃（平たい矢じり形の刃＋中央の黒曜石の稜＋上へ反る毒針）
    blade = _poly_mask_xy([(90, 150), (99, 158), (93, 160), (90, 167), (87, 160), (81, 158)], c.shape[:2])
    _sheet(c, blade, lambda x, y: 24.0, "TailTip", M_CRIM, thick=3)
    c.fine_box(89, 150, 23, 91, 164, 27, "TailTip", M_OBS)
    c.fine_segment((90.0, 160.0, 26.0), (90.0, 164.0, 30.0), 1.2, "TailTip", M_OBS)
    c.fine_segment((90.0, 164.0, 30.0), (90.0, 162.0, 34.0), 0.9, "TailTip", M_OBS)
    c.paint_fine(89, 161, 32, 91, 164, 36, "TailTip", FIXED["venom"])
    # 左右の返し棘（尾刃の付け根）
    c.fine_segment((86.0, 150.0, 24.0), (82.0, 148.0, 24.0), 0.9, "TailTip", M_CRIM)
    c.fine_segment((94.0, 150.0, 24.0), (98.0, 148.0, 24.0), 0.9, "TailTip", M_CRIM)


def _paint_coat(c):
    """金の腹板・継ぎ目、黒曜石の背筋と尾の縞を、造形済みボクセルに塗り分ける。"""
    ids = {n: c.part_id[n] for n in ("Body", "Neck", "Tail1", "Tail2", "TailTip")}
    xs = np.arange(c.shape[0])[:, None, None]
    ys = np.arange(c.shape[1])[None, :, None]
    zs = np.arange(c.shape[2])[None, None, :]
    teal = c.mat == M_TEAL
    # 胴の腹板（下面＋胸の前）
    body = (c.owner == ids["Body"]) & teal
    belly = body & (np.abs(xs - 89.5) < 9) & ((zs < 24) | ((ys < 50) & (zs < 38)))
    c.mat[belly] = M_GOLD
    c.mat[belly & (ys % 6 == 0)] = F_SEAM
    # 首の前面（喉の金板）
    neck = (c.owner == ids["Neck"]) & teal
    front_y = np.where(neck.any(axis=(0, 1)), np.argmax(neck.any(axis=0), axis=0), 999)
    throat = neck & (np.abs(xs - 89.5) < 6) & (ys < front_y[None, None, :] + 3)
    c.mat[throat] = M_GOLD
    c.mat[throat & (zs % 5 == 0)] = F_SEAM
    # 尾の下面の金板＋上半分の黒曜石の縞
    tail = np.isin(c.owner, [ids["Tail1"], ids["Tail2"], ids["TailTip"]]) & teal
    bottom = np.where(tail.any(axis=(0, 2)), np.argmax(tail.any(axis=0), axis=1), 999)
    under = tail & (np.abs(xs - 89.5) < 5) & (zs < bottom[None, :, None] + 2)
    c.mat[under] = M_GOLD
    c.mat[under & (ys % 5 == 0)] = F_SEAM
    top = np.where(tail.any(axis=(0, 2)), c.shape[2] - 1 - np.argmax(tail.any(axis=0)[:, ::-1], axis=1), -1)
    centre = (bottom + top) / 2.0
    bands = tail & ~under & ((ys // 5) % 2 == 0) & (zs >= centre[None, :, None])
    c.mat[bands] = M_OBS
    # 胴・首の背筋（上面 4 vox 幅の黒曜石）
    for name in ("Body", "Neck"):
        m = (c.owner == ids[name]) & (c.mat == M_TEAL)
        top = np.where(m.any(axis=2), c.shape[2] - 1 - np.argmax(m[:, :, ::-1], axis=2), -1)
        dorsal = m & (np.abs(xs - 89.5) < 5) & (zs >= top[:, :, None] - 2)
        c.mat[dorsal] = M_OBS


def _mirror_left_to_right(c):
    """L 側の翼・脚を x→179-x で R 側パーツへ鏡像コピーする。"""
    for left, right in MIRROR.items():
        lid, rid = c.part_id[left], c.part_id[right]
        m = c.owner == lid
        mf = m[::-1]
        if np.any(c.owner[mf] != 0):
            raise ValueError(f"{right} の鏡像先が他パーツと重なっています")
        c.owner[mf] = rid
        c.mat[mf] = c.mat[::-1][mf]
        c.shade_bias[mf] = c.shade_bias[::-1][mf]


def _clean_components(c, max_drop=12):
    """各パーツの最大連結成分以外を除去し、黙って細部が消えないよう除去数が多ければ失敗させる。"""
    report = {}
    for name in c.part_names:
        mask = c.owner == c.part_id[name]
        if not mask.any():
            raise ValueError(f"パーツ {name} が空です")
        keep = _largest_component(mask)
        drop = mask & ~keep
        n = int(drop.sum())
        report[name] = n
        if n > max_drop:
            raise ValueError(f"パーツ {name} の孤立ボクセルが多すぎます（{n} vox）。細部が斜め接続のみになっていないか確認")
        if n:
            c.owner[drop] = 0
            c.mat[drop] = 0
    return report


def build_wyvern_canvas() -> BlockCanvas:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_body(c)
    _sculpt_head(c)
    _sculpt_jaw(c)
    _sculpt_neck(c)
    _sculpt_wing_left(c)
    _sculpt_leg_left(c)
    _sculpt_tail(c)
    _spines(c, "Neck", (36, 40), height=4)
    _spines(c, "Body", (44, 52, 60, 68, 76, 84, 92), height=5)
    _spines(c, "Tail1", (100, 106, 112, 118), height=4)
    _spines(c, "Tail2", (124, 130, 136), height=3)
    _paint_coat(c)
    _mirror_left_to_right(c)
    _clean_components(c)
    return c


def build_wyvern_parts() -> dict[str, np.ndarray]:
    c = build_wyvern_canvas()
    colors = paint_shaded_colors(c, INDEX, RAMPS, FIXED)
    return {name: np.where(c.owner == c.part_id[name], colors, 0).astype(np.uint8) for name in PART_NAMES}


# ────────────────────────────── アニメーション ──────────────────────────────

def _mirror_euler(e):
    """L 側の回転を R 側へ（X はそのまま、Y・Z は符号反転）。"""
    return [e[0], -e[1], -e[2]]


def _keys(frames_values, ease=None):
    keys = []
    for item in frames_values:
        frame, euler = item[0], item[1]
        key = {"frame": frame, "euler": list(euler)}
        if len(item) > 2 and item[2]:
            key["ease"] = item[2]
        keys.append(key)
    return keys


def _body_keys(frames):
    """Body の回転と浮遊オフセット。全キーに HOVER を必ず焼き込む（省略すると 0 へ補間され沈むため）。"""
    keys = []
    for item in frames:
        frame, euler, dz = item[0], item[1], item[2]
        key = {"frame": frame, "euler": list(euler), "offset": [0.0, 0.0, HOVER + float(dz)]}
        if len(item) > 3 and item[3]:
            key["ease"] = item[3]
        keys.append(key)
    return keys


def _wings(bones, inner, outer):
    bones["WingInner_L"] = _keys(inner)
    bones["WingOuter_L"] = _keys(outer)
    bones["WingInner_R"] = _keys([(f, _mirror_euler(e), *rest) for f, e, *rest in inner])
    bones["WingOuter_R"] = _keys([(f, _mirror_euler(e), *rest) for f, e, *rest in outer])


def _legs(bones, frames):
    bones["Leg_L"] = _keys(frames)
    bones["Leg_R"] = _keys([(f, _mirror_euler(e), *rest) for f, e, *rest in frames])


def _repeat(cycle, period, count):
    """1 周期分のキー列（0..period）を count 回並べる。"""
    out = []
    for k in range(count):
        for item in cycle:
            if k > 0 and item[0] == 0:
                continue
            out.append((item[0] + k * period, *item[1:]))
    return out


# 非ループクリップの始終端に置く中立浮遊姿勢
_N_INNER = (0, -10, 2)
_N_OUTER = (0, -4, 4)
_N_LEG = (6, 0, 0)
_N_JAW = (2, 0, 0)


def wyvern_animation_config() -> dict:
    clips = {}

    # 1) Idle: 1 秒 1 打の強い打ち下ろし＋上下の浮遊揺れ＋尾のうねり
    b = {}
    b["Body"] = _body_keys(_repeat([(0, (2, 0, 0), -3), (10, (-2, 0, 0), 3), (24, (2, 0, 0), -3)], 24, 2))
    _wings(b,
           _repeat([(0, (0, -34, 4)), (9, (0, 28, -6)), (24, (0, -34, 4))], 24, 2),
           _repeat([(0, (0, -18, 8)), (9, (0, 16, -2)), (15, (0, 22, 10)), (24, (0, -18, 8))], 24, 2))
    b["Neck"] = _keys(_repeat([(0, (-3, 0, 0)), (10, (3, 0, 0)), (24, (-3, 0, 0))], 24, 2))
    b["Head"] = _keys([(0, (2, 0, 0)), (10, (-2, 0, 4)), (24, (2, 0, 0)), (34, (-2, 0, -4)), (48, (2, 0, 0))])
    b["Jaw"] = _keys([(0, _N_JAW), (24, (7, 0, 0)), (48, _N_JAW)])
    b["Tail1"] = _keys([(0, (3, 0, 6)), (24, (-2, 0, -6)), (48, (3, 0, 6))])
    b["Tail2"] = _keys([(0, (0, 0, -2)), (12, (3, 0, 8)), (36, (-3, 0, -8)), (48, (0, 0, -2))])
    b["TailTip"] = _keys([(0, (-2, 0, -8)), (18, (4, 0, 12)), (42, (-4, 0, -12)), (48, (-2, 0, -8))])
    _legs(b, _repeat([(0, (6, 0, 0)), (10, (-2, 0, 0)), (24, (6, 0, 0))], 24, 2))
    clips["Idle"] = {"frames": 48, "loop": True, "peak": 9, "bones": b}

    # 2) Fly: 前傾の巡航。翼は前後にも掃く大振り、尾は流線形に伸ばし、脚は後ろへ畳む
    b = {}
    b["Body"] = _body_keys(_repeat([(0, (12, 0, 0), -2), (6, (11, 0, 0), 3), (16, (12, 0, 0), -2)], 16, 2))
    _wings(b,
           _repeat([(0, (0, -40, 10)), (6, (0, 34, -12)), (16, (0, -40, 10))], 16, 2),
           _repeat([(0, (0, -16, 14)), (5, (0, 6, -2)), (8, (0, 20, -6)), (12, (0, 18, 14)), (16, (0, -16, 14))], 16, 2))
    b["Neck"] = _keys(_repeat([(0, (-10, 0, 0)), (6, (-7, 0, 0)), (16, (-10, 0, 0))], 16, 2))
    b["Head"] = _keys(_repeat([(0, (-4, 0, 0)), (6, (-2, 0, 0)), (16, (-4, 0, 0))], 16, 2))
    b["Jaw"] = _keys([(0, (3, 0, 0)), (32, (3, 0, 0))])
    b["Tail1"] = _keys([(0, (-6, 0, 3)), (16, (-6, 0, -3)), (32, (-6, 0, 3))])
    b["Tail2"] = _keys([(0, (-4, 0, -4)), (16, (-4, 0, 4)), (32, (-4, 0, -4))])
    b["TailTip"] = _keys([(0, (-2, 0, 6)), (16, (-2, 0, -6)), (32, (-2, 0, 6))])
    _legs(b, _repeat([(0, (34, 0, 0)), (8, (30, 0, 0)), (16, (34, 0, 0))], 16, 2))
    clips["Fly"] = {"frames": 32, "loop": True, "peak": 6, "bones": b}

    # 3) TailWhip: 浮上の溜め＋胴の捻り → 尾を鞭のように前へ薙ぐ → 反動で中立へ
    b = {}
    b["Body"] = _body_keys([
        (0, (0, 0, 0), 0), (5, (0, 0, 6), 6), (11, (-4, 0, 22), 9, "ease_out"),
        (16, (0, 2, -10), 7, "ease_in"), (19, (2, 4, -26), 5, "snap"), (24, (0, 2, -18), 3),
        (32, (0, 0, 6), 1), (40, (0, 0, 0), 0),
    ])
    _wings(b,
           [(0, _N_INNER), (5, (0, 26, -6)), (11, (0, -30, 4)), (16, (0, 10, -4)), (19, (0, 30, -10), "snap"),
            (24, (0, 20, -6)), (32, (0, -16, 4)), (40, _N_INNER)],
           [(0, _N_OUTER), (5, (0, 14, -2)), (11, (0, -12, 8)), (16, (0, 6, 0)), (19, (0, 18, -4), "snap"),
            (24, (0, 12, -2)), (32, (0, -8, 6)), (40, _N_OUTER)])
    b["Neck"] = _keys([(0, (0, 0, 0)), (11, (0, 0, -14)), (16, (0, 0, 2)), (19, (0, 0, 12), "snap"),
                       (24, (0, 0, 8)), (32, (0, 0, -2)), (40, (0, 0, 0))])
    b["Head"] = _keys([(0, (0, 0, 0)), (11, (-4, 0, -8)), (19, (2, 0, 8), "snap"), (32, (0, 0, -1)), (40, (0, 0, 0))])
    b["Jaw"] = _keys([(0, _N_JAW), (11, (6, 0, 0)), (19, (16, 0, 0), "snap"), (28, (8, 0, 0)), (40, _N_JAW)])
    b["Tail1"] = _keys([(0, (0, 0, 0)), (11, (8, 0, 32), "ease_out"), (16, (14, 0, -20), "ease_in"),
                        (19, (16, 0, -44), "snap"), (24, (10, 0, -30)), (32, (2, 0, 10)), (40, (0, 0, 0))])
    b["Tail2"] = _keys([(0, (0, 0, 0)), (11, (6, 0, 30), "ease_out"), (16, (10, 0, -10), "ease_in"),
                        (19, (12, 0, -38), "snap"), (24, (6, 0, -42)), (32, (0, 0, 10)), (40, (0, 0, 0))])
    b["TailTip"] = _keys([(0, (0, 0, 0)), (11, (4, 0, 26), "ease_out"), (16, (6, 0, 0), "ease_in"),
                          (19, (8, 0, -34), "snap"), (24, (4, 0, -44)), (32, (0, 0, 8)), (40, (0, 0, 0))])
    _legs(b, [(0, _N_LEG), (11, (14, 0, 0)), (19, (2, 0, 0), "snap"), (32, (8, 0, 0)), (40, _N_LEG)])
    clips["TailWhip"] = {"frames": 40, "loop": False, "peak": 19, "bones": b}

    # 4) FireballSpit: 翼を広げて空中制動＋首を反らし顎を大きく開く溜め（0〜0.85s）
    #    → 頭を前へ打ち出し口を開けたまま噴射（〜2.75s）→ 羽ばたいて中立へ（3.0s）
    b = {}
    b["Body"] = _body_keys([
        (0, (0, 0, 0), 0), (8, (-12, 0, 0), 4), (18, (-16, 0, 0), 6), (20, (-16, 0, 0), 6),
        (23, (4, 0, 0), 2, "snap"), (32, (2, 0, 0), 4), (42, (4, 0, 0), 1), (52, (2, 0, 0), 4),
        (62, (4, 0, 0), 1), (66, (3, 0, 0), 2), (72, (0, 0, 0), 0),
    ])
    _wings(b,
           [(0, _N_INNER), (8, (0, -22, -18)), (18, (0, -30, -20)), (20, (0, -30, -20)), (23, (0, 30, -8), "snap"),
            (32, (0, -24, 6)), (42, (0, 26, -6)), (52, (0, -24, 6)), (62, (0, 26, -6)), (66, (0, 6, 0)), (72, _N_INNER)],
           [(0, _N_OUTER), (8, (0, -6, -10)), (18, (0, -10, -12)), (20, (0, -10, -12)), (23, (0, 16, -2), "snap"),
            (32, (0, -8, 8)), (42, (0, 14, -2)), (52, (0, -8, 8)), (62, (0, 14, -2)), (66, (0, 2, 2)), (72, _N_OUTER)])
    b["Neck"] = _keys([(0, (0, 0, 0)), (8, (-14, 0, 0)), (18, (-26, 0, 0)), (20, (-26, 0, 0)), (23, (12, 0, 0), "snap"),
                       (32, (12, 0, 2)), (42, (12, 0, -2)), (52, (12, 0, 2)), (62, (12, 0, -1)), (66, (10, 0, 0)),
                       (72, (0, 0, 0))])
    b["Head"] = _keys([(0, (0, 0, 0)), (8, (-8, 0, 0)), (18, (-16, 0, 0)), (20, (-16, 0, 0)), (23, (6, 0, 0), "snap"),
                       (32, (6, 0, -3)), (42, (6, 0, 3)), (52, (6, 0, -3)), (62, (6, 0, 2)), (66, (5, 0, 0)),
                       (72, (0, 0, 0))])
    b["Jaw"] = _keys([(0, _N_JAW), (8, (10, 0, 0)), (18, (32, 0, 0)), (20, (34, 0, 0)), (23, (36, 0, 0), "snap"),
                      (66, (34, 0, 0)), (72, _N_JAW)])
    b["Tail1"] = _keys([(0, (0, 0, 0)), (8, (6, 0, 0)), (18, (10, 0, 0)), (23, (-4, 0, 0), "snap"),
                        (42, (-2, 0, 4)), (62, (-2, 0, -4)), (72, (0, 0, 0))])
    b["Tail2"] = _keys([(0, (0, 0, 0)), (8, (4, 0, 0)), (18, (8, 0, 0)), (23, (-4, 0, 0), "snap"),
                        (42, (-2, 0, -6)), (62, (-2, 0, 6)), (72, (0, 0, 0))])
    b["TailTip"] = _keys([(0, (0, 0, 0)), (18, (6, 0, 0)), (23, (-6, 0, 0), "snap"),
                          (42, (-2, 0, 8)), (62, (-2, 0, -8)), (72, (0, 0, 0))])
    _legs(b, [(0, _N_LEG), (8, (-12, 0, 0)), (18, (-16, 0, 0)), (23, (10, 0, 0), "snap"), (66, (8, 0, 0)), (72, _N_LEG)])
    clips["FireballSpit"] = {"frames": 72, "loop": False, "peak": 32, "bones": b}

    return {"schema_version": "1.0", "fps": 24, "clips": clips}


def build_wyvern_clips() -> dict:
    clips = build_clips_from_config(wyvern_animation_config())
    # 検証・撮影で使う代表フレーム
    clips["Idle"].update({"upstroke_frame": 0, "downstroke_frame": 9})
    clips["TailWhip"].update({"coil_frame": 11})
    clips["FireballSpit"].update({"charge_frame": 18, "charge_end_s": 0.85})
    return clips


# ────────────────────────────── 浮遊ゲート ──────────────────────────────

def _quat_matrix(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _part_corners(parts):
    """各パーツのボクセル下面の角（最下点判定用）を返す。"""
    out = {}
    for name, grid in parts.items():
        filled = grid > 0
        below = np.zeros_like(filled)
        below[:, :, 1:] = filled[:, :, :-1]
        surf = np.argwhere(filled & ~below).astype(float)
        corners = [surf + np.array(o, dtype=float) for o in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0))]
        out[name] = np.unique(np.vstack(corners), axis=0)
    return out


def hover_report(parts, bones, clips) -> dict:
    """全クリップ全フレームについて、胴・脚／全体の最下点高度（m）と Body オフセット最小値を返す。"""
    pivots = {b["name"]: np.array(b["pivot"], dtype=float) for b in bones}
    corners = _part_corners(parts)
    report = {}
    for cname, clip in clips.items():
        frames = len(clip["bones"]["Body"])
        core_min, core_max, all_min = 1e9, -1e9, 1e9
        for f in range(frames):
            wpos, wrot = evaluate_fk(bones, clip, f)
            frame_core = 1e9
            for name, pts in corners.items():
                z = ((pts - pivots[name]) @ _quat_matrix(wrot[name]).T + wpos[name])[:, 2].min()
                all_min = min(all_min, z)
                if name in CORE_PARTS:
                    frame_core = min(frame_core, z)
            core_min = min(core_min, frame_core)
            core_max = max(core_max, frame_core)
        offsets = [k["offset"][2] for k in clip["bones"]["Body"]]
        report[cname] = {
            "core_min_m": round(core_min / VOX_PER_METER, 3),
            "core_max_m": round(core_max / VOX_PER_METER, 3),
            "all_min_m": round(all_min / VOX_PER_METER, 3),
            "body_offset_min_m": round(min(offsets) / VOX_PER_METER, 3),
        }
    return report


def verify_hover(parts, bones, clips) -> dict:
    """常時浮遊の契約を満たさなければ ValueError（Froxel 実行前に呼ぶ）。"""
    for cname in CLIP_NAMES:
        if cname not in clips or "Body" not in clips[cname]["bones"]:
            raise ValueError(f"クリップ {cname} に Body の浮遊トラックがありません")
    report = hover_report(parts, bones, clips)
    for cname, r in report.items():
        if r["body_offset_min_m"] < 0.8:
            raise ValueError(f"{cname}: Body の浮遊オフセットが不足しています {r}")
        if not (CORE_MIN_M <= r["core_min_m"] and r["core_max_m"] <= CORE_MAX_M):
            raise ValueError(f"{cname}: 胴・脚の高度が {CORE_MIN_M}〜{CORE_MAX_M} m を外れています {r}")
        if r["all_min_m"] < ALL_MIN_M:
            raise ValueError(f"{cname}: 翼端・尾先が低すぎます {r}")
    return report


# ────────────────────────────── 出力・撮影 ──────────────────────────────

def export_wyvern(path: Path = GLB_PATH):
    clips = build_wyvern_clips()
    parts = build_wyvern_parts()
    union = np.zeros(SHAPE, dtype=bool)
    for g in parts.values():
        union |= g > 0
    if int(np.flatnonzero(union.any(axis=(0, 1)))[0]) != 0:
        raise ValueError("静止姿勢の最下点が z=0 ではありません（実寸スケールがずれます）")
    verify_rig_parts(parts, BONES)
    hover = verify_hover(parts, BONES, clips)
    metrics = export_rigged_humanoid_glb(path, parts, PALETTE, INDEX, BONES, clips,
                                         vox_per_meter=VOX_PER_METER, tile_vox=int(VOX_PER_METER))
    gltf = GLTF2().load(str(path))
    tris = sum(gltf.accessors[p.indices].count // 3 for m in gltf.meshes for p in m.primitives)
    summary = {
        "glb": str(path), "voxels": int(union.sum()), "triangles": int(tris),
        "bones": [b["name"] for b in BONES], "clips": list(CLIP_NAMES),
        "hover": hover, **metrics,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return clips, summary


def _capture(renders, name, lineup, clip, fraction, yaw, pitch, target, ortho, options=(), subtitle=None):
    path = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", f"{fraction:.4f}", "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", "Airborne Wyvern | " + name.replace("_", " "),
        "--subtitle", subtitle or f"70 vox/m | always hovering ~0.9-1.0 m | pose {fraction:.0%}",
        *options, "--out", str(path),
    ], cwd=ROOT, check=True, capture_output=True)
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError(f"実機画像を保存できませんでした: {path}")
    return path


def _grass_top():
    """草地タイルの上面高さ（m）。"""
    gltf = GLTF2().load(str(OUTPUTS / "srpg_terrain" / "glb" / "tile_grass_plain.glb"))
    return max(gltf.accessors[p.attributes.POSITION].max[1] for m in gltf.meshes for p in m.primitives)


def _capture_shadow_scene(renders, path, clips):
    """lineup には影パスが無いため、草地タイル上の --scene --shadow で浮遊と落ち影を撮る。"""
    top = _grass_top()
    tile = "outputs/srpg_terrain/glb/tile_grass_plain.glb"
    lines = ["# glb x y z rotY scale outline clip anim_frac"]
    for gx in range(-2, 4):
        for gz in range(-2, 3):
            lines.append(f"{tile} {gx:.3f} 0.000 {gz:.3f} 0.0 1.000 0 0 0.000")
    rel = path.relative_to(ROOT).as_posix()
    lines.append(f"{rel} 0.000 {top:.3f} 0.000 0.0 1.000 1 0 {9 / 48:.3f}")
    ibuki = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"
    if ibuki.is_file():
        lines.append(f"{ibuki.relative_to(ROOT).as_posix()} 2.000 {top:.3f} 0.000 0.0 1.000 1 0 0.000")
    scene = OUTPUT / "scene" / "hover_shadow.scene"
    scene.parent.mkdir(parents=True, exist_ok=True)
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = renders / "hover_shadow_scene.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--shadow",
        "--cam-yaw", "24", "--cam-pitch", "24", "--ortho", "4.4", "--cam-target", "0.9,1.0,0",
        "--title", "Airborne Wyvern | hover shadow check (scene + shadow)",
        "--subtitle", "grass tiles 1.0 m | wyvern Idle downstroke vs Ibuki (grounded)", "--out", str(out),
    ], cwd=ROOT, check=True, capture_output=True)
    if not out.is_file() or not out.stat().st_size:
        raise RuntimeError(f"影シーン画像を保存できませんでした: {out}")
    return out


def capture_wyvern(path: Path, clips: dict):
    renders = OUTPUT / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(CLIP_NAMES)}
    shots = [
        ("front_hover", "Idle", 4 / 48, 0, 8, "0,1.25,0", 3.0),
        ("quarter_hover", "Idle", 5 / 48, 31, 25, "0,1.20,0", 3.2),
        ("side_hover", "Idle", 9 / 48, 90, 6, "0,1.05,0", 3.0),
        ("fly_cruise", "Fly", 6 / 32, 38, 20, "0,1.20,0", 3.2),
        ("tailwhip_coil", "TailWhip", 11 / 40, 20, 52, "0,1.10,0.2", 3.8),
        ("tailwhip_peak", "TailWhip", 19 / 40, 20, 52, "0,1.10,0.2", 3.8),
        ("fireball_charge", "FireballSpit", 18 / 72, 62, 14, "0,1.55,0", 3.5),
    ]
    paths = []
    for name, clip, frac, yaw, pitch, target, ortho in shots:
        paths.append(_capture(renders, name, [path], idx[clip], frac, yaw, pitch, target, ortho))
    paths.append(_capture(renders, "fireball_spit_peak", [path], idx["FireballSpit"], 32 / 72, 58, 18,
                          "0,1.00,0.75", 3.6, ("--vfx", "fire_breath")))
    ibuki = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"
    paths.append(_capture(renders, "scale_hover_vs_ibuki", [ibuki, path], idx["Idle"], 5 / 48, 28, 10,
                          "0,1.00,0", 3.8, ("--spacing", "2.6"),
                          subtitle="preserve-scale | left: Ibuki (1.5 m, grounded) | right: Wyvern hovering"))
    paths.append(_capture_shadow_scene(renders, path, clips))
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-renders", action="store_true", help="C++ 実機キャプチャを省略する")
    args = parser.parse_args()
    clips, _ = export_wyvern(GLB_PATH)
    if not args.no_renders:
        for p in capture_wyvern(GLB_PATH, clips):
            print(f"[render] {p}")


if __name__ == "__main__":
    main()
