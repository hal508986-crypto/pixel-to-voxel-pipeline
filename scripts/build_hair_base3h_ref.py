#!/usr/bin/env python3
"""voxel_base3h_ref 素体用の付け替え髪型パーツビルダー。

素体の頭ボクセル（scripts/build_voxel_base3h_ref.py の build_body_voxels()）を 2 vox ブロック単位で
膨張させた「殻」から髪を作るので、どの髪型も頭にぴったり沿い、頭と重ならない（Z-fighting 0）。
髪型は configs/hair_base3h_ref_presets.json のプリセット（前髪・横髪・後ろ髪・追加パーツの組み合わせ）
として定義し、1 髪型 = 1 GLB を出力する。ポニーテール・ツイン・三つ編みは揺れボーン付きの剛体スキンで、
素体の 4 クリップに合わせた揺れを同名クリップとして焼き込む。

出力 GLB の契約:
  - 原点 = Head ボーンのピボット（ボクセル (48, 48, 74)）。実行時に Head ボーンの子として載せる。
  - 座標系は素体と同じ（Y-up, +Z 正面, 70 vox/m）。揺れ物の無い髪型はスキンなしの静的メッシュ 1 つ。
    揺れ物のある髪型は nodes[0] = Hair_Root（ここに extras）の下に揺れボーンを連ねた剛体スキン。
  - 256x1 パレットテクスチャ（NEAREST + CLAMP_TO_EDGE）。index 1..4 = 髪 4 階調（影→明）、
    5..7 = アクセント 3 階調（髪留め・リボン）。旧キャラクリ（char_creator.h）の髪色ランプと同じ並びなので、
    パレットの 1..4 行を差し替えるだけで髪色を変えられる。
  - node.extras に attach_bone / pivot_vox / vox_per_meter / palette_slots を焼き込む。

実行例:
  .\\.venv\\Scripts\\python.exe scripts\\build_hair_base3h_ref.py --out-dir outputs\\hair_base3h_ref
  .\\.venv\\Scripts\\python.exe scripts\\build_hair_base3h_ref.py --only hair_bob,hair_ponytail

依存: numpy / Pillow（素体ビルダーを import するため、その依存 pygltflib も要る）。外部通信・subprocess なし。
"""

from __future__ import annotations

import argparse
import io
import json
import math
import struct
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image

if __package__:
    from . import build_voxel_base3h_ref as base
else:  # スクリプト直接実行
    import build_voxel_base3h_ref as base

ROOT = Path(__file__).resolve().parents[1]
PRESETS_PATH = ROOT / "configs" / "hair_base3h_ref_presets.json"
DEFAULT_OUT_DIR = ROOT / "outputs" / "hair_base3h_ref"

VOX_PER_METER = base.VOX_PER_METER
S = base.S  # 1 ブロック = 2 vox
HEAD_PIVOT_VOX = (48.0, 48.0, 74.0)
# 髪はスパイクやお団子が頭頂より上・後ろへはみ出すので、素体グリッド (96, 96, 114) と同じ原点のまま広げる。
HAIR_SHAPE_VOX = (96, 112, 128)
HAIR_SHAPE_BLK = tuple(v // S for v in HAIR_SHAPE_VOX)  # (48, 56, 64)
CB = base.CX // S  # ブロック中心 24（X, Y 共通）

# 髪 4 階調 + アクセント 3 階調。既定色は旧キャラクリの "Chestnut" / "Hero Gold" と同じ。
HAIR_PALETTE: Dict[str, Tuple[int, int, int]] = {
    "hair_s": (62, 46, 42),
    "hair_d": (96, 70, 62),
    "hair_m": (138, 102, 88),
    "hair_l": (178, 138, 118),
    "acc_d": (154, 112, 36),
    "acc_m": (214, 166, 56),
    "acc_l": (248, 214, 112),
}
HAIR_INDEX = {name: i for i, name in enumerate(HAIR_PALETTE, 1)}
PALETTE_SLOTS = {"hair": [1, 2, 3, 4], "accent": [5, 6, 7]}

M_HAIR, M_ACC = 1, 2

# 生え際（ブロック z）。正面＝額の上、横＝耳の上、後ろ＝襟足。
HAIRLINE_FRONT = 51.0
HAIRLINE_SIDE = 45.0
HAIRLINE_BACK = 38.0
# 前髪の扱いに使う角度（0°=正面, 180°=真後ろ）
BANGS_MAX_DEG = 52.0
SIDES_MAX_DEG = 112.0
# 毛束のスジ（X 2 vox 周期の明暗）。0 で無地。上げると味は出るが三角形数が増える。
STRAND_CONTRAST = 0.0


# ---------------------------------------------------------------------------
# 素体マスク（ブロック単位）
# ---------------------------------------------------------------------------
def _vox_to_block_mask(mask_vox: np.ndarray) -> np.ndarray:
    """素体グリッドのボクセルマスクを髪グリッドのブロックマスクへ（ブロック内に 1 つでもあれば占有）。"""
    out = np.zeros(HAIR_SHAPE_BLK, dtype=bool)
    sx, sy, sz = (d // S for d in mask_vox.shape)
    m = mask_vox[: sx * S, : sy * S, : sz * S].reshape(sx, S, sy, S, sz, S).any(axis=(1, 3, 5))
    out[:sx, :sy, :sz] = m
    return out


def load_base_masks() -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(head_blk, body_blk, head_vox_in_hair_grid) を返す。body は頭以外の体幹・脚（腕は含まない）。"""
    parts, _ = base.build_body_voxels()
    head_vox = parts["Head"] > 0
    body_vox = np.zeros_like(head_vox)
    for name, grid in parts.items():
        if name != "Head":
            body_vox |= grid > 0
    head_big = np.zeros(HAIR_SHAPE_VOX, dtype=bool)
    hx, hy, hz = head_vox.shape
    head_big[:hx, :hy, :hz] = head_vox
    return _vox_to_block_mask(head_vox), _vox_to_block_mask(body_vox), head_big


def _shift(a: np.ndarray, dx: int, dy: int, dz: int) -> np.ndarray:
    out = np.zeros_like(a)
    sx = slice(max(dx, 0), a.shape[0] + min(dx, 0))
    sy = slice(max(dy, 0), a.shape[1] + min(dy, 0))
    sz = slice(max(dz, 0), a.shape[2] + min(dz, 0))
    tx = slice(max(-dx, 0), a.shape[0] + min(-dx, 0))
    ty = slice(max(-dy, 0), a.shape[1] + min(-dy, 0))
    tz = slice(max(-dz, 0), a.shape[2] + min(-dz, 0))
    out[sx, sy, sz] = a[tx, ty, tz]
    return out


_N18 = [
    (dx, dy, dz)
    for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
    if 0 < abs(dx) + abs(dy) + abs(dz) <= 2
]


def dilate18(a: np.ndarray) -> np.ndarray:
    out = a.copy()
    for d in _N18:
        out |= _shift(a, *d)
    return out


def shell_layers(head: np.ndarray, n: int) -> List[np.ndarray]:
    """頭の外側に 1 ブロックずつ重なる殻（layer[0] が頭に接する層）。"""
    layers = []
    cur = head
    for _ in range(n):
        nxt = dilate18(cur)
        layers.append(nxt & ~cur)
        cur = nxt
    return layers


# ---------------------------------------------------------------------------
# 角度・生え際
# ---------------------------------------------------------------------------
def _block_coords():
    ix, iy, iz = np.indices(HAIR_SHAPE_BLK, dtype=np.float32)
    dx = ix + 0.5 - CB
    dy = iy + 0.5 - CB  # +Y = 後ろ（-Y が顔）
    theta = np.degrees(np.arctan2(np.abs(dx), -dy))  # 0 = 正面, 180 = 真後ろ
    return ix, iy, iz, dx, dy, theta


def hairline_z(theta: np.ndarray, lift: float = 0.0) -> np.ndarray:
    c = np.cos(np.radians(theta))
    hl = HAIRLINE_SIDE + (HAIRLINE_FRONT - HAIRLINE_SIDE) * np.clip(c, 0, None) \
        + (HAIRLINE_BACK - HAIRLINE_SIDE) * np.clip(-c, 0, None)
    return hl + lift


def _jag(ix: np.ndarray, period: int = 2) -> np.ndarray:
    """毛先のギザギザ（列ごとに 0 / 1 ブロック）。中心からの距離で決めるので左右対称になる。"""
    d = np.floor(np.abs(ix.astype(np.float32) + 0.5 - CB)).astype(np.int32)
    return (d % period == 1).astype(np.float32)


# ---------------------------------------------------------------------------
# 追加パーツ
# ---------------------------------------------------------------------------
def _stamp_sphere(grid: np.ndarray, center, radius: float, mat: int, overwrite: bool = False,
                  tag: np.ndarray | None = None, tag_val: int = 0):
    """球を置く。tag を渡すと、書いたブロックに tag_val（揺れチェーン番号、0 = 頭に固定）を記録する。"""
    cx, cy, cz = center
    r = radius
    x0, x1 = int(math.floor(cx - r)), int(math.ceil(cx + r)) + 1
    y0, y1 = int(math.floor(cy - r)), int(math.ceil(cy + r)) + 1
    z0, z1 = int(math.floor(cz - r)), int(math.ceil(cz + r)) + 1
    for x in range(max(x0, 0), min(x1, grid.shape[0])):
        for y in range(max(y0, 0), min(y1, grid.shape[1])):
            for z in range(max(z0, 0), min(z1, grid.shape[2])):
                if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 + (z + 0.5 - cz) ** 2 <= r * r:
                    if overwrite or grid[x, y, z] == 0:
                        grid[x, y, z] = mat
                        if tag is not None:
                            tag[x, y, z] = tag_val


def _abs_anchor(a) -> Tuple[float, float, float]:
    """プリセットの [dx, dy, bz]（頭中心からのブロック相対・z は絶対）をブロック格子座標へ。"""
    return (CB + float(a[0]), CB + float(a[1]), float(a[2]))


def _add_tail(grid, anchor, length: float, radius: float, side: float = 0.0, hang: bool = False,
              tag: np.ndarray | None = None, chain: int = 0) -> List[Tuple[float, float, float]]:
    """ポニー／ツインテール。anchor から後ろ（＋外側）へ弧を描いて垂れる。中心線（ブロック座標）を返す。"""
    ax, ay, az = anchor
    steps = max(int(length * 2), 8)
    line = []
    for i in range(steps + 1):
        t = i / steps
        if hang:  # 襟足から真下に近い軌道
            y = ay + 2.0 * t ** 0.6
            z = az - length * t
        else:  # 高い位置から後ろへ跳ねてから垂れる
            y = ay + 6.0 * t ** 0.7
            z = az + 2.0 * math.sin(t * math.pi * 0.6) - length * t ** 1.35
        x = ax + side * 3.5 * t ** 0.8
        r = radius * (1.0 - 0.45 * t) + 0.35 * math.sin(t * math.pi)  # 中ほどを少し膨らませる
        _stamp_sphere(grid, (x, y, z), max(r, 0.9), M_HAIR, tag=tag, tag_val=chain)
        line.append((x, y, z))
    # 結び目（アクセント）は頭に固定
    _stamp_sphere(grid, (ax, ay + 0.3, az), radius * 0.75, M_ACC, overwrite=True, tag=tag, tag_val=0)
    return line


def _add_braid(grid, anchor, bottom: float, radius: float,
               tag: np.ndarray | None = None, chain: int = 0, mirror: float = 1.0) -> List[Tuple[float, float, float]]:
    """三つ編み。編み目は左右に 0.6 ずつ振る。mirror=-1 で振り方を左右反転（おさげの対）。"""
    ax, ay, az = anchor
    z = az
    k = 0
    line = []
    while z > bottom:
        off = (0.6 if k % 2 == 0 else -0.6) * mirror
        _stamp_sphere(grid, (ax + off, ay + 0.4, z), radius, M_HAIR, tag=tag, tag_val=chain)
        line.append((ax, ay + 0.4, z))
        z -= radius * 1.15
        k += 1
    _stamp_sphere(grid, (ax, ay + 0.4, bottom + radius * 0.5), radius * 0.6, M_ACC, overwrite=True, tag=tag, tag_val=chain)
    _stamp_sphere(grid, (ax, ay + 0.6, bottom - radius * 0.4), radius * 0.85, M_HAIR, tag=tag, tag_val=chain)
    line.append((ax, ay + 0.6, bottom - radius * 0.4))
    return line


def _add_spikes(grid):
    spikes = [  # (起点 dx,dy,bz) → (先端 dx,dy,bz), 根元の太さ
        ((0, -2, 54), (0, -5, 62), 2.8),
        ((-5, -1, 53), (-10, -4, 60), 2.6),
        ((5, -1, 53), (10, -4, 60), 2.6),
        ((-8, 2, 49), (-14, 3, 53), 2.4),
        ((8, 2, 49), (14, 3, 53), 2.4),
        ((-4, 5, 53), (-7, 12, 59), 2.6),
        ((4, 5, 53), (7, 12, 59), 2.6),
        ((0, 8, 49), (0, 15, 51), 2.6),
        ((-5, 8, 44), (-8, 14, 41), 2.2),
        ((5, 8, 44), (8, 14, 41), 2.2),
    ]
    for a, b, r in spikes:
        pa, pb = np.array(_abs_anchor(a)), np.array(_abs_anchor(b))
        n = 14
        for i in range(n + 1):
            t = i / n
            _stamp_sphere(grid, tuple(pa + (pb - pa) * t), max(r * (1.0 - 0.7 * t), 1.0), M_HAIR)


def _add_tufts(grid):
    for a, r in (((0, -2, 57), 1.4), ((-4, 0, 56.5), 1.3), ((4, 0, 56.5), 1.3)):
        _stamp_sphere(grid, _abs_anchor(a), r, M_HAIR)


def _add_ahoge(grid):
    for a, r in (((0, 0, 57), 0.8), ((0.6, 0.2, 58), 0.75), ((1.4, 0.6, 59), 0.7), ((2.2, 1.0, 59), 0.6)):
        _stamp_sphere(grid, _abs_anchor(a), r, M_HAIR)


def _add_drill(grid, anchor, length: float, radius: float, side: float = 0.0, turns: float = 4.0,
               tag: np.ndarray | None = None, chain: int = 0) -> List[Tuple[float, float, float]]:
    """縦ロール。中心線のまわりにらせん状の房を巻き、芯を埋めて 1 本の巻き髪にする。中心線を返す。"""
    ax, ay, az = anchor
    steps = max(int(length * 4), 16)
    line = []
    for i in range(steps + 1):
        t = i / steps
        x = ax + side * 2.5 * t ** 0.7
        y = ay + 1.5 * t
        z = az - length * t
        hr = radius * (1.0 - 0.35 * t)  # らせんの半径（毛先ほど細い）
        a = turns * 2.0 * math.pi * t
        if side < 0:
            a = math.pi - a  # 左右で巻き方向を鏡写しにする
        tube = max(radius * 0.62 * (1.0 - 0.3 * t), 0.9)
        _stamp_sphere(grid, (x + hr * math.cos(a), y + hr * math.sin(a), z), tube, M_HAIR, tag=tag, tag_val=chain)
        _stamp_sphere(grid, (x, y, z), max(hr * 0.7, 0.8), M_HAIR, tag=tag, tag_val=chain)
        line.append((x, y, z))
    _stamp_sphere(grid, (ax, ay, az + 0.3), radius * 0.7, M_ACC, overwrite=True, tag=tag, tag_val=0)
    return line


def _add_side_locks(grid, ex: dict) -> None:
    """もみあげの前に垂れる触覚（顔まわりの毛束）。頭に固定。"""
    x0 = float(ex.get("x", 8.6))
    y0 = float(ex.get("y", -1.5))
    top = float(ex.get("top", 47.0))
    bottom = float(ex.get("bottom", 36.0))
    r = float(ex.get("radius", 1.3))
    for sgn in (1.0, -1.0):
        pa = np.array(_abs_anchor([sgn * x0, y0, top]))
        pb = np.array(_abs_anchor([sgn * (x0 + 0.6), y0 - 0.8, bottom]))
        n = max(int((top - bottom) * 2), 6)
        for i in range(n + 1):
            t = i / n
            _stamp_sphere(grid, tuple(pa + (pb - pa) * t), max(r * (1.0 - 0.35 * t), 0.8), M_HAIR)


def _add_flip(grid, head: np.ndarray, bottoms: np.ndarray, amount: int) -> None:
    """外ハネ。横髪・後ろ髪の下 2 段を外側（頭の中心から離れる向き）へ押し出す。"""
    ix, iy, iz, dx, dy, _ = _block_coords()
    zc = iz + 0.5
    rel = zc - bottoms
    sel = (grid > 0) & (rel >= 0) & (rel < 2.0)
    for x, y, z in zip(*np.nonzero(sel)):
        ddx, ddy = float(dx[x, y, z]), float(dy[x, y, z])
        rho = math.hypot(ddx, ddy)
        if rho < 1e-3:
            continue
        k = amount if rel[x, y, z] < 1.0 else max(amount - 1, 1)
        for j in range(1, k + 1):
            f = (rho + j) / rho
            nx = CB + int(math.floor(ddx * f))
            ny = CB + int(math.floor(ddy * f))
            if 0 <= nx < grid.shape[0] and 0 <= ny < grid.shape[1] and grid[nx, ny, z] == 0:
                grid[nx, ny, z] = M_HAIR


# ---------------------------------------------------------------------------
# 髪型の組み立て（ブロック単位）
# ---------------------------------------------------------------------------
FALL_BACK_BELOW = 38.0  # 後ろ髪の下端がこれより下の髪型は「落ちる後ろ髪」にする
HEAD_BOTTOM_BZ = 37  # 頭ブロックの下端（ここから下は首・体）
DRAPE_BLOCKS = 5.0  # 頭の下端から背中に沿うまでのブロック数


def _add_back_fall(grid: np.ndarray, head: np.ndarray, body: np.ndarray, back: dict) -> None:
    """後ろ髪を、頭の後ろでいちばん張った輪郭から下へまっすぐ落とし、首の後ろを埋めて背中へ沿わせる。

    これまでの「頭の殻 + 離れた板」だと、頭の下側の丸みで一度内側へ入ってから板が始まり、
    横から見ると段差、後ろから見ると貼り付けたように見えた。ここでは
      1. 頭の範囲（bz >= 37）では、各列 x の外形を上から累積最大で取って下へ落とし、頭・首との間を埋める
      2. 頭より下では、外形を DRAPE_BLOCKS かけて「体の背面 + 厚み」へ寄せ、背中に乗せる
      3. 幅は頭の後ろの幅から始めて flare / taper で変え、端は丸める
      4. 毛先は jagged（段）/ blunt（ぱっつん）/ 既定は中央が少し長い U 字
    """
    bb = float(back["bottom"])
    flare = float(back.get("flare", 0.0))
    taper = float(back.get("taper", 0.0))
    tip = "jagged" if back.get("jagged", False) else str(back.get("tip", "round"))
    nx, ny, nz = grid.shape
    solid = head | body
    xs = np.arange(nx)
    dxc = np.abs(xs + 0.5 - CB)  # 列の中心からの距離（左右対称に扱う）

    def back_extent(mask2d):  # 各列 x で、中心より後ろにある占有の最大 y（無ければ -1）
        m = mask2d.copy()
        m[:, :CB] = False
        has = m.any(axis=1)
        top = ny - 1 - np.argmax(m[:, ::-1], axis=1)
        return np.where(has, top, -1)

    # 1. 頭の後ろの外形（髪の外側）を上から落とす
    z_top = 52
    prof = np.full(nx, -1, dtype=np.int64)
    profs = {}
    for z in range(z_top, HEAD_BOTTOM_BZ - 1, -1):
        prof = np.maximum(prof, back_extent(grid[:, :, z] > 0))
        profs[z] = prof.copy()
    w0 = float(dxc[prof >= 0].max()) if np.any(prof >= 0) else 8.0
    z_lo = int(math.floor(bb))
    span = max(HEAD_BOTTOM_BZ - bb, 1.0)

    # 体の背面（列ごと）。体が無い列は、体の端の値から前へ回り込ませる
    def body_back(z):
        e = back_extent(body[:, :, z]) if z >= 0 else np.full(nx, -1)
        if not np.any(e >= 0):
            return None
        idx = np.nonzero(e >= 0)[0]
        out = e.astype(np.float64)
        for x in range(nx):
            if e[x] < 0:
                k = idx[np.argmin(np.abs(idx - x))]
                out[x] = e[k] - 1.2 * abs(x - k)
        return out

    for z in range(min(z_top, nz - 1), z_lo - 1, -1):
        if z >= HEAD_BOTTOM_BZ:
            y_out = profs.get(z, prof).astype(np.float64)
            width = w0 + 1.0
            y_in = np.full(nx, CB + 1.0)
        else:
            t = (HEAD_BOTTOM_BZ - z) / span  # 0 = 頭の下端, 1 = 毛先
            s_ = min(1.0, (HEAD_BOTTOM_BZ - z) / DRAPE_BLOCKS)
            e_ = s_ * s_ * (3.0 - 2.0 * s_)
            bbk = body_back(z)
            if bbk is None:
                bbk = np.full(nx, CB + 3.0)
            thick = 3.0 - 1.0 * t
            y_rest = bbk + 1.0 + thick
            y_out = np.maximum(prof * (1.0 - e_) + y_rest * e_, y_rest)
            y_in = np.maximum(bbk + 1.0, CB + 1.0)
            width = w0 + 1.0 - 0.5 * e_ + flare * t - taper * 4.0 * t
            # 端は丸める（外側ほど薄く）
            edge = np.clip((dxc - (width - 2.5)) / 2.5, 0.0, 1.0)
            y_out = y_out - np.round(edge * edge * (y_out - y_in) * 0.8)
            # 毛束のスジ（3 列ごとに外面を 1 ブロック凹ませる）
            groove = ((np.floor(dxc).astype(np.int64) % 3 == 1) & (y_out - y_in >= 2.0) & (dxc < width - 1.0)
                      & (z <= HEAD_BOTTOM_BZ - 3))
            y_out = y_out - groove.astype(np.float64)
        # 毛先
        if z - z_lo < 3 and z < HEAD_BOTTOM_BZ:
            depth = z - z_lo
            if tip == "jagged":
                keep = (_jag(xs) == 0) | (depth >= 2)
            elif tip == "blunt":
                keep = np.ones(nx, dtype=bool)
            else:  # U 字（中央が長い）
                keep = dxc <= width * (0.5 + 0.25 * depth)
        else:
            keep = np.ones(nx, dtype=bool)
        cols = (dxc <= width) & (prof >= 0) & keep
        for x in np.nonzero(cols)[0]:
            y0 = int(math.ceil(y_in[x]))
            y1 = int(round(y_out[x]))
            if y1 < y0:
                continue
            seg = slice(max(y0, 0), min(y1 + 1, ny))
            col = grid[x, seg, z]
            free = ~solid[x, seg, z]
            col[free & (col == 0)] = M_HAIR


def build_hair_blocks(preset: dict, defaults: dict, head: np.ndarray, body: np.ndarray) -> np.ndarray:
    """プリセット 1 つ分の髪をブロック格子（0=空, 1=髪, 2=アクセント）で返す。"""
    return build_hair_layout(preset, defaults, head, body)[0]


def build_hair_layout(preset: dict, defaults: dict, head: np.ndarray, body: np.ndarray):
    """(ブロック格子, 揺れチェーン番号の格子, チェーン一覧) を返す。

    チェーン一覧の各要素は {"name": ボーン名の頭, "line": 中心線（ブロック座標）}。番号は 1 始まり。
    """
    def opt(key):
        v = dict(defaults.get(key, {})) if isinstance(defaults.get(key), dict) else defaults.get(key)
        p = preset.get(key)
        if isinstance(v, dict) and isinstance(p, dict):
            v.update(p)
            return v
        return p if p is not None else v

    volume = int(opt("volume") or 1)
    top_volume = int(opt("top_volume") or volume)
    lift = float(preset.get("hairline_lift", 0.0))
    bangs = opt("bangs")
    sides = opt("sides")
    back = opt("back")

    n_layers = max(volume, top_volume, int(sides.get("volume", 1)), int(back.get("volume", 1)), 1)
    layers = shell_layers(head, n_layers)
    ix, iy, iz, dx, dy, theta = _block_coords()
    zc = iz + 0.5
    hl = hairline_z(theta, lift)
    grid = np.zeros(HAIR_SHAPE_BLK, dtype=np.uint8)
    tag = np.zeros(HAIR_SHAPE_BLK, dtype=np.int16)
    chains: List[dict] = []

    def new_chain(name: str) -> int:
        chains.append({"name": name, "line": []})
        return len(chains)

    is_front = theta < BANGS_MAX_DEG
    is_side = (theta >= BANGS_MAX_DEG) & (theta < SIDES_MAX_DEG)
    is_back = theta >= SIDES_MAX_DEG

    for li, layer in enumerate(layers):
        # 頭頂の盛り（top_volume）と、それ以外のベース厚み（volume）
        cap = layer & (zc >= hl)
        if li >= volume:
            # 頭頂の盛りは外側の層ほど高い位置だけに付けて、キノコ状の段差を作らない
            cap = cap & (zc >= 52.0 + 1.5 * (li - volume)) if li < top_volume else np.zeros_like(cap)
        grid[cap] = M_HAIR

        # 横髪
        if li < int(sides.get("volume", 1)):
            sb = float(sides["bottom"])
            if sides.get("jagged", False):
                sb = sb + _jag(iz + iy)  # 段差
            grid[layer & is_side & (zc >= sb) & ((zc < hl + 1) | (li > 0))] = M_HAIR  # 外側の層は頭頂側までつなげて段差を作らない

        # 後ろ髪（頭の範囲内）
        if li < int(back.get("volume", 1)):
            bb = float(back["bottom"])
            grid[layer & is_back & (zc >= max(bb, 37.0)) & ((zc < hl + 1) | (li > 0))] = M_HAIR

    # 前髪（頭に接する層だけ。額より下は顔なので残す）
    style = bangs.get("style", "straight")
    if style != "none":
        bottom = float(bangs.get("bottom", 46))
        edge = np.full(HAIR_SHAPE_BLK, bottom, dtype=np.float32)
        if style == "side_swept":
            edge = bottom + np.clip((dx + 8.0) * 0.32, 0.0, 5.0)  # 右（-X 側）が長く、左へ上がる
        elif style == "split":
            edge = bottom + np.clip(3.2 - np.abs(dx) * 0.9, 0.0, 4.0)  # センター分け
        if bangs.get("jagged", True):
            edge = edge + _jag(ix)
        fringe = layers[0] & is_front & (zc >= edge) & (zc < hl + 1)
        grid[fringe] = M_HAIR
        # 前髪の厚み（2 層目は 1 ブロック短く）
        if len(layers) > 1:
            grid[layers[1] & is_front & (zc >= edge + 1) & (zc < hl + 1)] = M_HAIR

    # 外ハネ（横髪・後ろ髪の毛先を外へ）
    flip = int(preset.get("flip", 0))
    if flip > 0:
        bottoms = np.where(is_side, float(sides["bottom"]),
                           np.where(is_back, max(float(back["bottom"]), 37.0), np.inf)).astype(np.float32)
        _add_flip(grid, head, bottoms, flip)

    # 肩より長い後ろ髪は、頭のいちばん張った所からまっすぐ落ちて背中に乗る形にする（頭の下の丸みに沿わせない）
    if float(back["bottom"]) < FALL_BACK_BELOW:
        _add_back_fall(grid, head, body, back)

    # 追加パーツ
    for ex in preset.get("extras", []):
        kind = ex["type"]
        if kind == "ponytail":
            c = new_chain("Hair_Tail")
            chains[c - 1]["line"] = _add_tail(grid, _abs_anchor(ex["anchor"]), float(ex["length"]), float(ex["radius"]),
                                              hang=bool(ex.get("hang", False)), tag=tag, chain=c)
        elif kind == "twintails":
            a = ex["anchor"]
            for sgn, sfx in ((1, "L"), (-1, "R")):  # +X = 左（素体の UpperArm_L と同じ）
                c = new_chain(f"Hair_Tail_{sfx}")
                chains[c - 1]["line"] = _add_tail(grid, _abs_anchor([sgn * abs(a[0]), a[1], a[2]]), float(ex["length"]),
                                                  float(ex["radius"]), side=float(sgn), tag=tag, chain=c)
        elif kind == "buns":
            for c in ex["centers"]:
                _stamp_sphere(grid, _abs_anchor(c), float(ex["radius"]), M_HAIR)
                ac = _abs_anchor(c)
                # 根元の髪留め
                toward = np.array([CB, CB, 50.0]) - np.array(ac)
                toward /= max(np.linalg.norm(toward), 1e-6)
                band = np.array(ac) + toward * float(ex["radius"]) * 0.85
                _stamp_sphere(grid, tuple(band), 1.1, M_ACC, overwrite=True)
        elif kind == "braid":
            c = new_chain("Hair_Braid")
            chains[c - 1]["line"] = _add_braid(grid, _abs_anchor(ex["anchor"]), float(ex["bottom"]), float(ex["radius"]),
                                               tag=tag, chain=c)
        elif kind == "side_tail":
            sgn = 1.0 if float(ex["anchor"][0]) >= 0 else -1.0
            c = new_chain("Hair_Tail")
            chains[c - 1]["line"] = _add_tail(grid, _abs_anchor(ex["anchor"]), float(ex["length"]), float(ex["radius"]),
                                              side=sgn, tag=tag, chain=c)
        elif kind == "twin_braids":
            a = ex["anchor"]
            for sgn, sfx in ((1, "L"), (-1, "R")):
                c = new_chain(f"Hair_Braid_{sfx}")
                chains[c - 1]["line"] = _add_braid(grid, _abs_anchor([sgn * abs(a[0]), a[1], a[2]]), float(ex["bottom"]),
                                                   float(ex["radius"]), tag=tag, chain=c, mirror=float(sgn))
        elif kind == "drills":
            a = ex["anchor"]
            for sgn, sfx in ((1, "L"), (-1, "R")):
                c = new_chain(f"Hair_Drill_{sfx}")
                chains[c - 1]["line"] = _add_drill(grid, _abs_anchor([sgn * abs(a[0]), a[1], a[2]]), float(ex["length"]),
                                                   float(ex["radius"]), side=float(sgn), turns=float(ex.get("turns", 4.0)),
                                                   tag=tag, chain=c)
        elif kind == "side_locks":
            _add_side_locks(grid, ex)
        elif kind == "spikes":
            _add_spikes(grid)
        elif kind == "tufts":
            _add_tufts(grid)
        elif kind == "ahoge":
            _add_ahoge(grid)
        else:
            raise ValueError(f"unknown extra type: {kind}")

    # 頭・体と重ねない（素体と同じ位置に面を作らない）
    grid[head | body] = 0
    tag[grid == 0] = 0
    return grid, tag, chains


def blocks_to_vox(grid_blk: np.ndarray) -> np.ndarray:
    return grid_blk.repeat(S, axis=0).repeat(S, axis=1).repeat(S, axis=2)


# ---------------------------------------------------------------------------
# 揺れボーン（ポニーテール・ツインテール・三つ編み）
# ---------------------------------------------------------------------------
# 揺れる部分は中心線に沿って 3 本のボーンの連なりに分け、剛体スキン（1 頂点 1 ボーン）で載せる。
# 根元（中心線の最初の SWAY_ROOT_T）と結び目は Hair_Root（= Head に固定）のまま。
# 揺れは素体の 4 クリップ（Idle/Walk/Dash/Jump）の頭の動きからバネで計算して焼き込む。
# 頭の動きに遅れて追従するので、揺れのピークは体幹のピークより数フレーム後ろへずれる。
SWAY_SEGMENTS = 3
SWAY_ROOT_T = 0.15
SWAY_FREQ_HZ = (2.4, 2.0, 1.7)  # 根元 → 毛先。毛先ほど柔らかい
SWAY_DAMPING = 0.32
SWAY_MAX_DEG = 32.0  # 1 関節あたりの最大の曲がり
SWAY_SUBSTEPS = 4
SWAY_LOOP_PASSES = 3
SWAY_LOOP_BLEND = 6  # ループ端（単発クリップは終わりの静止姿勢）へなめらかにつなぐフレーム数


def _resample_line(line, n: int = 240) -> Tuple[np.ndarray, np.ndarray]:
    pts = np.asarray(line, dtype=np.float64)
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    total = max(float(acc[-1]), 1e-6)
    tq = np.linspace(0.0, 1.0, n)
    out = np.stack([np.interp(tq * total, acc, pts[:, k]) for k in range(3)], axis=1)
    return out, tq


def assign_sway_bones(grid: np.ndarray, tag: np.ndarray, chains: List[dict]):
    """(ボーン番号のブロック格子, ジョイント一覧, チェーン一覧) を返す。

    ジョイント 0 = Hair_Root（Head ピボット）。各ジョイントは name / parent / pos_vox（素体ボクセル座標）。
    チェーンは揺れ計算用に joints（ジョイント番号 3 つ）と rest（根元〜毛先 4 点、Head ピボット基準の vox）を持つ。
    """
    bone = np.zeros(grid.shape, dtype=np.int16)
    joints = [{"name": "Hair_Root", "parent": -1, "pos_vox": np.array(HEAD_PIVOT_VOX, dtype=np.float64)}]
    sim = []
    coords = np.indices(grid.shape).transpose(1, 2, 3, 0).astype(np.float64) + 0.5
    step = (1.0 - SWAY_ROOT_T) / SWAY_SEGMENTS
    for ci, ch in enumerate(chains, 1):
        pts, ts = _resample_line(ch["line"])
        jt = [SWAY_ROOT_T + k * step for k in range(SWAY_SEGMENTS)] + [1.0]
        at = lambda t: np.array([np.interp(t, ts, pts[:, k]) for k in range(3)])
        first = len(joints)
        for k in range(SWAY_SEGMENTS):
            joints.append({
                "name": f"{ch['name']}_{k}",
                "parent": 0 if k == 0 else first + k - 1,
                "pos_vox": at(jt[k]) * S,
            })
        mask = (tag == ci) & (grid > 0)
        if np.any(mask):
            c = coords[mask]
            d2 = ((c[:, None, :] - pts[None, ::4, :]) ** 2).sum(axis=2)
            t_near = ts[::4][np.argmin(d2, axis=1)]
            seg = np.floor((t_near - SWAY_ROOT_T) / step).astype(np.int64)
            ids = np.where(t_near < SWAY_ROOT_T, 0, first + np.clip(seg, 0, SWAY_SEGMENTS - 1))
            bone[mask] = ids.astype(np.int16)
        rest = np.stack([at(t) * S for t in jt]) - np.array(HEAD_PIVOT_VOX, dtype=np.float64)
        sim.append({"name": ch["name"], "joints": list(range(first, first + SWAY_SEGMENTS)), "rest": rest})
    return bone, joints, sim


_MOTION_CACHE: dict = {}


def base_head_motion() -> dict:
    """素体の各クリップでの Head ピボットのワールド位置・回転（vox, Z-up）を返す。

    素体ビルダーの build_all() と同じ手順（キー補間 → 接地補正）でクリップを作るので、素体 GLB の動きと一致する。
    """
    if _MOTION_CACHE:
        return _MOTION_CACHE
    parts, _ = base.build_body_voxels()
    foot = {}
    for fname in ("Foot_L", "Foot_R"):
        vp = base.greedy_mesh_part(parts[fname])[0].astype(np.float64)
        mn, mx = vp.min(axis=0), vp.max(axis=0)
        foot[fname] = np.array([[x, y, z] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])])
    cfg = base.build_animation_config()
    fps = int(cfg["fps"])
    clips = {
        name: {
            "frames": c["frames"], "loop": c["loop"], "peak": c["peak"], "ground_clamp": c["ground_clamp"],
            "bones": {bn: base.sample_track(keys, c["frames"], fps) for bn, keys in c["bones"].items()},
        }
        for name, c in cfg["clips"].items()
    }
    clips = base.ground_compensate_clips(clips, base.BONES, foot)
    for name, c in clips.items():
        hp, hr = [], []
        for f in range(c["frames"] + 1):
            wpos, wrot = base.evaluate_fk_vox(base.BONES, c["bones"], f)
            hp.append(wpos["Head"])
            hr.append(wrot["Head"])
        _MOTION_CACHE[name] = {"fps": fps, "frames": c["frames"], "loop": bool(c["loop"]),
                               "pos": np.array(hp), "rot": np.array(hr)}
    return _MOTION_CACHE


def _qnorm(q):
    return q / max(float(np.linalg.norm(q)), 1e-12)


def _qconj(q):
    return np.array([-q[0], -q[1], -q[2], q[3]])


def _qnlerp(a, b, w):
    if float(np.dot(a, b)) < 0.0:
        b = -b
    return _qnorm(a * (1.0 - w) + b * w)


def _qarc(a, b):
    """a を b へ向ける最短回転。"""
    a = a / max(np.linalg.norm(a), 1e-12)
    b = b / max(np.linalg.norm(b), 1e-12)
    c = np.cross(a, b)
    w = 1.0 + float(np.dot(a, b))
    if w < 1e-8:  # 真逆
        axis = np.cross(a, [1.0, 0.0, 0.0])
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, [0.0, 1.0, 0.0])
        return _qnorm(np.array([*axis, 0.0]))
    return _qnorm(np.array([c[0], c[1], c[2], w]))


def _qclamp(q, max_deg: float):
    q = q if q[3] >= 0.0 else -q
    ang = 2.0 * math.degrees(math.acos(min(1.0, float(q[3]))))
    if ang <= max_deg:
        return q
    return _qnlerp(np.array([0.0, 0.0, 0.0, 1.0]), q, max_deg / ang)


def bake_sway(rest: np.ndarray, motion: dict) -> np.ndarray:
    """1 本のチェーンの揺れを焼く。戻り値 (SWAY_SEGMENTS, frames+1, 4) = 各ジョイントのローカル回転（vox 座標系の xyzw）。"""
    frames, fps = motion["frames"], motion["fps"]
    hpos, hrot = motion["pos"], motion["rot"]
    n = len(rest)  # 根元〜毛先 4 点
    seglen = np.linalg.norm(np.diff(rest, axis=0), axis=1)
    rest_dir = [rest[k + 1] - rest[k] for k in range(n - 1)]
    omega = [2.0 * math.pi * f for f in SWAY_FREQ_HZ]
    dt = 1.0 / (fps * SWAY_SUBSTEPS)

    def head_at(u):
        f0 = min(int(math.floor(u)), frames)
        f1 = min(f0 + 1, frames)
        w = u - f0
        return hpos[f0] * (1 - w) + hpos[f1] * w, _qnlerp(hrot[f0], hrot[f1], w)

    def targets(u):
        hp, hr = head_at(u)
        return [hp + base.quat_rotate(hr, rest[k]) for k in range(n)], hr

    tg, _ = targets(0.0)
    x = [p.copy() for p in tg]
    v = [np.zeros(3) for _ in range(n)]
    passes = SWAY_LOOP_PASSES if motion["loop"] else 1
    rec = None
    for _p in range(passes):
        rec = []

        def record(u):
            _, hr = head_at(u)
            inv = _qconj(hr)
            q_abs = [_qarc(rest_dir[k], base.quat_rotate(inv, x[k + 1] - x[k])) for k in range(n - 1)]
            local = [q_abs[0]] + [base.quat_mul(_qconj(q_abs[k - 1]), q_abs[k]) for k in range(1, n - 1)]
            rec.append([_qclamp(_qnorm(q), SWAY_MAX_DEG) for q in local])

        record(0.0)
        for f in range(frames):
            for s_ in range(1, SWAY_SUBSTEPS + 1):
                u = f + s_ / SWAY_SUBSTEPS
                tg, _ = targets(u)
                x[0] = tg[0]
                for k in range(1, n):
                    old = x[k].copy()
                    w = omega[k - 1]
                    a = w * w * (tg[k] - x[k]) - 2.0 * SWAY_DAMPING * w * v[k]
                    v[k] = v[k] + a * dt
                    x[k] = x[k] + v[k] * dt
                    d = x[k] - x[k - 1]
                    x[k] = x[k - 1] + d / max(np.linalg.norm(d), 1e-9) * seglen[k - 1]
                    v[k] = (x[k] - old) / dt
            record(f + 1.0)
    out = np.array(rec).transpose(1, 0, 2)  # (joint, frame, 4)
    if motion["loop"]:
        for j in range(out.shape[0]):
            for f in range(max(frames - SWAY_LOOP_BLEND, 0), frames + 1):
                w = (f - (frames - SWAY_LOOP_BLEND)) / float(SWAY_LOOP_BLEND)
                out[j, f] = _qnlerp(out[j, f], out[j, 0], w * w * (3 - 2 * w))
            out[j, frames] = out[j, 0]
    else:  # 単発クリップ（Jump）は終わりで静止姿勢に戻し、次のクリップへ飛ばずにつながるようにする
        ident = np.array([0.0, 0.0, 0.0, 1.0])
        for j in range(out.shape[0]):
            for f in range(max(frames - SWAY_LOOP_BLEND, 0), frames + 1):
                w = (f - (frames - SWAY_LOOP_BLEND)) / float(SWAY_LOOP_BLEND)
                out[j, f] = _qnlerp(out[j, f], ident, w * w * (3 - 2 * w))
    for j in range(out.shape[0]):  # 隣り合うキーの符号をそろえる（LINEAR 補間で裏回りしない）
        for f in range(1, out.shape[1]):
            if float(np.dot(out[j, f - 1], out[j, f])) < 0.0:
                out[j, f] = -out[j, f]
    return out


def bake_sway_clips(sim: List[dict]) -> List[dict]:
    """素体の各クリップについて、全チェーンのジョイント回転（glTF 座標系）を返す。"""
    clips = []
    for name, motion in base_head_motion().items():
        tracks = {}
        for ch in sim:
            q = bake_sway(ch["rest"], motion)
            for k, j in enumerate(ch["joints"]):
                tracks[j] = np.array([base.vox_quat_to_gltf_quat(qq) for qq in q[k]], dtype=np.float32)
        clips.append({"name": name, "fps": motion["fps"], "frames": motion["frames"], "loop": motion["loop"],
                      "tracks": tracks})
    return clips


# ---------------------------------------------------------------------------
# 陰影（素体と同じトップライト＋局所 AO を髪ランプへ割り当て）
# ---------------------------------------------------------------------------
def shade_hair(mat_vox: np.ndarray, head_vox: np.ndarray) -> np.ndarray:
    hair = mat_vox > 0
    occ = (hair | head_vox).astype(np.float32)
    s1 = base._box_blur_3d(occ, passes=1)
    s3 = base._box_blur_3d(s1, passes=2)
    gx, gy, gz = np.gradient(s1)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    ld = np.array([0.0, -0.08, 0.9968], dtype=np.float32)
    ndotl = (nx * ld[0] + ny * ld[1] + nz * ld[2]) / norm
    ao = np.clip((s3 - 0.36) * 1.25, 0.0, 0.62)
    # 毛束感: 縦方向の細いスジ（X 2 vox 周期）
    ix = np.indices(mat_vox.shape)[0]
    strand = np.where((ix // 2) % 2 == 0, STRAND_CONTRAST, -STRAND_CONTRAST).astype(np.float32)
    s = 0.55 * ndotl - ao + 0.18 + strand

    out = np.zeros(mat_vox.shape, dtype=np.uint8)
    hm = mat_vox == M_HAIR
    if np.any(hm):
        v = s[hm]
        res = np.full(v.shape, HAIR_INDEX["hair_s"], dtype=np.uint8)
        res[v >= -0.30] = HAIR_INDEX["hair_d"]
        res[v >= -0.02] = HAIR_INDEX["hair_m"]
        res[v >= 0.30] = HAIR_INDEX["hair_l"]
        out[hm] = res
    am = mat_vox == M_ACC
    if np.any(am):
        v = s[am]
        res = np.full(v.shape, HAIR_INDEX["acc_d"], dtype=np.uint8)
        res[v >= -0.12] = HAIR_INDEX["acc_m"]
        res[v >= 0.25] = HAIR_INDEX["acc_l"]
        out[am] = res
    return out


# ---------------------------------------------------------------------------
# GLB 書き出し（静的パーツ 1 メッシュ。pygltflib 不要の最小実装）
# ---------------------------------------------------------------------------
def build_palette_png() -> bytes:
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()
    for name, idx in HAIR_INDEX.items():
        px[idx, 0] = (*HAIR_PALETTE[name], 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def to_gltf_positions(pos_vox: np.ndarray, pivot=HEAD_PIVOT_VOX) -> np.ndarray:
    s = np.float32(1.0 / VOX_PER_METER)
    out = np.empty_like(pos_vox, dtype=np.float32)
    out[:, 0] = (pos_vox[:, 0] - np.float32(pivot[0])) * s
    out[:, 1] = (pos_vox[:, 2] - np.float32(pivot[2])) * s
    out[:, 2] = -(pos_vox[:, 1] - np.float32(pivot[1])) * s
    return out


def to_gltf_normals(n: np.ndarray) -> np.ndarray:
    out = np.empty_like(n, dtype=np.float32)
    out[:, 0] = n[:, 0]
    out[:, 1] = n[:, 2]
    out[:, 2] = -n[:, 1]
    return out


def write_part_glb(path: Path, name: str, colors_vox: np.ndarray, extras: dict,
                   bone_vox: np.ndarray | None = None, joints: List[dict] | None = None,
                   clips: List[dict] | None = None) -> dict:
    """髪 1 つを GLB に書く。

    joints が無ければスキンなしの静的メッシュ 1 つ（nodes[0] がメッシュ）。
    joints があれば nodes[0] = Hair_Root を頭に、揺れボーンを子に持つ剛体スキンのメッシュにする。
    ジョイントごとに別々に Greedy Meshing するので、三角形がボーン境界をまたがない。
    """
    skinned = joints is not None and len(joints) > 1
    if skinned:
        parts = []
        for j in range(len(joints)):
            sub = np.where(bone_vox == j, colors_vox, 0).astype(colors_vox.dtype)
            if np.any(sub):
                parts.append((j, base.greedy_mesh_part(sub)))
        pos_l, nrm_l, uv_l, idx_l, jnt_l = [], [], [], [], []
        off = 0
        for j, (pv, nv, uv_, ix) in parts:
            if len(pv) == 0:
                continue
            pos_l.append(pv); nrm_l.append(nv); uv_l.append(uv_); idx_l.append(ix.astype(np.int64) + off)
            jnt_l.append(np.full(len(pv), j, dtype=np.uint8))
            off += len(pv)
        pos_v, nrm_v, uv = np.concatenate(pos_l), np.concatenate(nrm_l), np.concatenate(uv_l)
        idx = np.concatenate(idx_l)
        jnt = np.concatenate(jnt_l)
    else:
        pos_v, nrm_v, uv, idx = base.greedy_mesh_part(colors_vox)
    if len(pos_v) == 0:
        raise RuntimeError(f"empty hair mesh: {name}")
    pos = to_gltf_positions(pos_v)
    nrm = to_gltf_normals(nrm_v)
    n_verts = len(pos)
    idx_is_u16 = n_verts <= 65535
    idx_arr = idx.astype(np.uint16 if idx_is_u16 else np.uint32)

    blob = bytearray()
    views = []
    accessors = []

    def add_view(data: bytes, target=None):
        pad = (-len(blob)) % 4
        blob.extend(b"\x00" * pad)
        off_ = len(blob)
        blob.extend(data)
        v = {"buffer": 0, "byteOffset": off_, "byteLength": len(data)}
        if target is not None:
            v["target"] = target
        views.append(v)
        return len(views) - 1

    def add_acc(view, ctype, count, typ, mn=None, mx=None):
        a_ = {"bufferView": view, "componentType": ctype, "count": int(count), "type": typ}
        if mn is not None:
            a_["min"], a_["max"] = mn, mx
        accessors.append(a_)
        return len(accessors) - 1

    img_view = add_view(build_palette_png())
    pmin = [float(v) for v in pos.min(axis=0)]
    pmax = [float(v) for v in pos.max(axis=0)]
    attrs = {
        "POSITION": add_acc(add_view(pos.tobytes(), 34962), 5126, n_verts, "VEC3", pmin, pmax),
        "NORMAL": add_acc(add_view(nrm.tobytes(), 34962), 5126, n_verts, "VEC3"),
        "TEXCOORD_0": add_acc(add_view(uv.astype(np.float32).tobytes(), 34962), 5126, n_verts, "VEC2"),
    }
    if skinned:
        j4 = np.zeros((n_verts, 4), dtype=np.uint8)
        j4[:, 0] = jnt
        w4 = np.zeros((n_verts, 4), dtype=np.float32)
        w4[:, 0] = 1.0
        attrs["JOINTS_0"] = add_acc(add_view(j4.tobytes(), 34962), 5121, n_verts, "VEC4")
        attrs["WEIGHTS_0"] = add_acc(add_view(w4.tobytes(), 34962), 5126, n_verts, "VEC4")
    idx_acc = add_acc(add_view(idx_arr.tobytes(), 34963), 5123 if idx_is_u16 else 5125, len(idx_arr), "SCALAR")

    mesh = {"name": name, "primitives": [{"attributes": attrs, "indices": idx_acc, "material": 0, "mode": 4}]}
    animations = []
    if skinned:
        jpos = [to_gltf_positions(j["pos_vox"][None, :].astype(np.float32))[0] for j in joints]
        nodes = []
        for i, j in enumerate(joints):
            t = jpos[i] if j["parent"] < 0 else jpos[i] - jpos[j["parent"]]
            nd = {"name": j["name"], "translation": [float(t[0]), float(t[1]), float(t[2])]}
            kids = [k for k, jj in enumerate(joints) if jj["parent"] == i]
            if kids:
                nd["children"] = kids
            nodes.append(nd)
        nodes[0]["extras"] = extras
        mesh_node = len(nodes)
        nodes.append({"name": f"{name}_Mesh", "mesh": 0, "skin": 0})
        ibm = []
        for p_ in jpos:
            m = np.eye(4, dtype=np.float32)
            m[:3, 3] = -p_
            ibm.append(m.reshape(16, order="F"))
        ibm_acc = add_acc(add_view(np.vstack(ibm).astype(np.float32).tobytes()), 5126, len(joints), "MAT4")
        skins = [{"name": f"{name}_Skin", "inverseBindMatrices": ibm_acc, "joints": list(range(len(joints))), "skeleton": 0}]
        for clip in clips or []:
            times = np.arange(clip["frames"] + 1, dtype=np.float32) / np.float32(clip["fps"])
            t_acc = add_acc(add_view(times.tobytes()), 5126, len(times), "SCALAR", [float(times[0])], [float(times[-1])])
            samplers, channels = [], []
            for j, quats in sorted(clip["tracks"].items()):
                q_acc = add_acc(add_view(np.ascontiguousarray(quats, dtype=np.float32).tobytes()), 5126, len(quats), "VEC4")
                samplers.append({"input": t_acc, "output": q_acc, "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1, "target": {"node": j, "path": "rotation"}})
            animations.append({"name": clip["name"], "channels": channels, "samplers": samplers,
                               "extras": {"loop": bool(clip["loop"])}})
        scene_nodes = [0, mesh_node]
    else:
        nodes = [{"name": name, "mesh": 0, "extras": extras}]
        skins = []
        scene_nodes = [0]
    pad = (-len(blob)) % 4
    blob.extend(b"\x00" * pad)

    gltf = {
        "asset": {"version": "2.0", "generator": "pixel-to-voxel-pipeline build_hair_base3h_ref"},
        "scene": 0,
        "scenes": [{"nodes": scene_nodes}],
        "nodes": nodes,
        "meshes": [mesh],
        "materials": [{
            "name": "HairPalette",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                "baseColorTexture": {"index": 0, "texCoord": 0},
                "metallicFactor": 0.0,
                "roughnessFactor": 0.88,
            },
            "alphaMode": "OPAQUE",
            "doubleSided": False,
        }],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [{"magFilter": 9728, "minFilter": 9728, "wrapS": 33071, "wrapT": 33071}],
        "images": [{"bufferView": img_view, "mimeType": "image/png"}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    if skins:
        gltf["skins"] = skins
    if animations:
        gltf["animations"] = animations
    js = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    js += b" " * ((-len(js)) % 4)
    total = 12 + 8 + len(js) + 8 + len(blob)
    out = bytearray()
    out += struct.pack("<4sII", b"glTF", 2, total)
    out += struct.pack("<I4s", len(js), b"JSON") + js
    out += struct.pack("<I4s", len(blob), b"BIN\x00") + blob
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return {
        "vertices": n_verts,
        "triangles": int(len(idx_arr) // 3),
        "bytes": len(out),
        "bbox_min_m": pmin,
        "bbox_max_m": pmax,
    }


# ---------------------------------------------------------------------------
# まとめてビルド
# ---------------------------------------------------------------------------
def load_presets(path: Path = PRESETS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_style(preset: dict, defaults: dict, masks=None) -> Tuple[np.ndarray, np.ndarray]:
    """(ブロック格子, 陰影済みボクセル格子) を返す。"""
    blk, colors, _bone, _joints, _sim = build_style_full(preset, defaults, masks)
    return blk, colors


def build_style_full(preset: dict, defaults: dict, masks=None):
    """(ブロック格子, 陰影済みボクセル格子, ボーン番号のボクセル格子, ジョイント一覧, 揺れチェーン一覧)。"""
    head_blk, body_blk, head_vox = masks if masks is not None else load_base_masks()
    blk, tag, chains = build_hair_layout(preset, defaults, head_blk, body_blk)
    colors = shade_hair(blocks_to_vox(blk), head_vox)
    bone_blk, joints, sim = assign_sway_bones(blk, tag, chains)
    return blk, colors, blocks_to_vox(bone_blk), joints, sim


def build_all(out_dir: Path = DEFAULT_OUT_DIR, only: List[str] | None = None) -> dict:
    cfg = load_presets()
    defaults = cfg.get("defaults", {})
    masks = load_base_masks()
    glb_dir = out_dir / "glb"
    catalog = {
        "schema_version": "1.0",
        "base": "voxel_base3h_ref",
        "attach_bone": "Head",
        "pivot_vox": list(HEAD_PIVOT_VOX),
        "vox_per_meter": VOX_PER_METER,
        "palette": {name: "#{:02x}{:02x}{:02x}".format(*rgb) for name, rgb in HAIR_PALETTE.items()},
        "palette_slots": PALETTE_SLOTS,
        "hairs": [],
    }
    for preset in cfg["presets"]:
        if only and preset["id"] not in only:
            continue
        blk, colors, bone_vox, joints, sim = build_style_full(preset, defaults, masks)
        clips = bake_sway_clips(sim) if sim else None
        extras = {
            "attach_bone": "Head",
            "pivot_vox": list(HEAD_PIVOT_VOX),
            "vox_per_meter": VOX_PER_METER,
            "palette_slots": PALETTE_SLOTS,
            "hair_id": preset["id"],
            "tags": preset.get("tags", []),
        }
        path = glb_dir / f"{preset['id']}.glb"
        if sim:
            extras["sway_joints"] = [j["name"] for j in joints[1:]]
        m = write_part_glb(path, preset["id"], colors, extras,
                           bone_vox=bone_vox if sim else None, joints=joints if sim else None, clips=clips)
        catalog["hairs"].append({
            "id": preset["id"],
            "label": preset["label"],
            "label_ja": preset.get("label_ja", preset["label"]),
            "tags": preset.get("tags", []),
            "path": path.relative_to(out_dir).as_posix(),
            "voxels": int(np.count_nonzero(colors)),
            "sway_joints": [j["name"] for j in joints[1:]] if sim else [],
            "animations": [c["name"] for c in clips] if clips else [],
            **m,
        })
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return catalog


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--only", type=str, default="", help="カンマ区切りの髪型 id だけ作る")
    args = ap.parse_args()
    only = [s for s in args.only.split(",") if s] or None
    cat = build_all(args.out_dir, only)
    for h in cat["hairs"]:
        print(f"{h['id']:<20} vox={h['voxels']:>6} tris={h['triangles']:>6} bytes={h['bytes']:>7}")


if __name__ == "__main__":
    main()
