#!/usr/bin/env python3
"""voxel_base3h_ref 素体用の付け替え髪型パーツビルダー。

素体の頭ボクセル（scripts/build_voxel_base3h_ref.py の build_body_voxels()）を 2 vox ブロック単位で
膨張させた「殻」から髪を作るので、どの髪型も頭にぴったり沿い、頭と重ならない（Z-fighting 0）。
髪型は configs/hair_base3h_ref_presets.json のプリセット（前髪・横髪・後ろ髪・追加パーツの組み合わせ）
として定義し、1 髪型 = 1 静的 GLB を出力する。

出力 GLB の契約:
  - 原点 = Head ボーンのピボット（ボクセル (48, 48, 74)）。実行時に Head ボーンの子として載せる。
  - 座標系は素体と同じ（Y-up, +Z 正面, 70 vox/m）。スキンなしの静的メッシュ 1 つ。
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
def _stamp_sphere(grid: np.ndarray, center, radius: float, mat: int, overwrite: bool = False):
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


def _abs_anchor(a) -> Tuple[float, float, float]:
    """プリセットの [dx, dy, bz]（頭中心からのブロック相対・z は絶対）をブロック格子座標へ。"""
    return (CB + float(a[0]), CB + float(a[1]), float(a[2]))


def _add_tail(grid, anchor, length: float, radius: float, side: float = 0.0, hang: bool = False):
    """ポニー／ツインテール。anchor から後ろ（＋外側）へ弧を描いて垂れる。"""
    ax, ay, az = anchor
    steps = max(int(length * 2), 8)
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
        _stamp_sphere(grid, (x, y, z), max(r, 0.9), M_HAIR)
    # 結び目（アクセント）
    _stamp_sphere(grid, (ax, ay + 0.3, az), radius * 0.75, M_ACC, overwrite=True)


def _add_braid(grid, anchor, bottom: float, radius: float):
    ax, ay, az = anchor
    z = az
    k = 0
    while z > bottom:
        off = 0.6 if k % 2 == 0 else -0.6
        _stamp_sphere(grid, (ax + off, ay + 0.4, z), radius, M_HAIR)
        z -= radius * 1.15
        k += 1
    _stamp_sphere(grid, (ax, ay + 0.4, bottom + radius * 0.5), radius * 0.6, M_ACC, overwrite=True)
    _stamp_sphere(grid, (ax, ay + 0.6, bottom - radius * 0.4), radius * 0.85, M_HAIR)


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


# ---------------------------------------------------------------------------
# 髪型の組み立て（ブロック単位）
# ---------------------------------------------------------------------------
def build_hair_blocks(preset: dict, defaults: dict, head: np.ndarray, body: np.ndarray) -> np.ndarray:
    """プリセット 1 つ分の髪をブロック格子（0=空, 1=髪, 2=アクセント）で返す。"""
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

    # 頭より下へ伸びる後ろ髪（背中側に弧を描いて垂れるカーテン。体の背面より後ろだけに置く）
    bb = float(back["bottom"])
    if bb < 37.0:
        flare = float(back.get("flare", 0.0))
        taper = float(back.get("taper", 0.0))
        jag_tips = bool(back.get("jagged", False))
        z_lo = int(math.floor(bb))
        for bz in range(z_lo, 37):
            t = (37 - bz) / max(37 - bb, 1.0)  # 0=頭の下端, 1=毛先
            ax = 8.4 + flare * t - taper * 4.0 * t
            ay = 9.8 + flare * 0.6 * t
            sl_dx = dx[:, :, bz]
            sl_dy = dy[:, :, bz]
            r = np.sqrt((sl_dx / ax) ** 2 + (sl_dy / ay) ** 2)
            band = (r <= 1.0) & (r >= 1.0 - 1.6 / ay) & (sl_dy >= 5.6)
            # 毛先: ロングは中央が少し長い V 字、段カットは列ごとのギザギザ
            if bz - z_lo < 3:
                depth = bz - z_lo  # 0..2
                if jag_tips:
                    band &= (_jag(ix[:, :, bz]) == 0) | (depth >= 2)
                else:
                    band &= np.abs(sl_dx) <= (ax * (0.45 + 0.28 * depth))
            grid[:, :, bz][band] = M_HAIR

    # 追加パーツ
    for ex in preset.get("extras", []):
        kind = ex["type"]
        if kind == "ponytail":
            _add_tail(grid, _abs_anchor(ex["anchor"]), float(ex["length"]), float(ex["radius"]),
                      hang=bool(ex.get("hang", False)))
        elif kind == "twintails":
            a = ex["anchor"]
            for sgn in (-1, 1):
                _add_tail(grid, _abs_anchor([sgn * abs(a[0]), a[1], a[2]]), float(ex["length"]),
                          float(ex["radius"]), side=float(sgn))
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
            _add_braid(grid, _abs_anchor(ex["anchor"]), float(ex["bottom"]), float(ex["radius"]))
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
    return grid


def blocks_to_vox(grid_blk: np.ndarray) -> np.ndarray:
    return grid_blk.repeat(S, axis=0).repeat(S, axis=1).repeat(S, axis=2)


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


def write_part_glb(path: Path, name: str, colors_vox: np.ndarray, extras: dict) -> dict:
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

    def add_view(data: bytes, target=None):
        pad = (-len(blob)) % 4
        blob.extend(b"\x00" * pad)
        off = len(blob)
        blob.extend(data)
        v = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if target is not None:
            v["target"] = target
        views.append(v)
        return len(views) - 1

    img_view = add_view(build_palette_png())
    pos_view = add_view(pos.tobytes(), 34962)
    nrm_view = add_view(nrm.tobytes(), 34962)
    uv_view = add_view(uv.astype(np.float32).tobytes(), 34962)
    idx_view = add_view(idx_arr.tobytes(), 34963)
    pad = (-len(blob)) % 4
    blob.extend(b"\x00" * pad)

    pmin = [float(v) for v in pos.min(axis=0)]
    pmax = [float(v) for v in pos.max(axis=0)]
    gltf = {
        "asset": {"version": "2.0", "generator": "pixel-to-voxel-pipeline build_hair_base3h_ref"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0, "extras": extras}],
        "meshes": [{"name": name, "primitives": [{
            "attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
            "indices": 3,
            "material": 0,
            "mode": 4,
        }]}],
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
        "accessors": [
            {"bufferView": pos_view, "componentType": 5126, "count": n_verts, "type": "VEC3", "min": pmin, "max": pmax},
            {"bufferView": nrm_view, "componentType": 5126, "count": n_verts, "type": "VEC3"},
            {"bufferView": uv_view, "componentType": 5126, "count": n_verts, "type": "VEC2"},
            {"bufferView": idx_view, "componentType": 5123 if idx_is_u16 else 5125, "count": int(len(idx_arr)), "type": "SCALAR"},
        ],
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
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
    head_blk, body_blk, head_vox = masks if masks is not None else load_base_masks()
    blk = build_hair_blocks(preset, defaults, head_blk, body_blk)
    colors = shade_hair(blocks_to_vox(blk), head_vox)
    return blk, colors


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
        blk, colors = build_style(preset, defaults, masks)
        extras = {
            "attach_bone": "Head",
            "pivot_vox": list(HEAD_PIVOT_VOX),
            "vox_per_meter": VOX_PER_METER,
            "palette_slots": PALETTE_SLOTS,
            "hair_id": preset["id"],
            "tags": preset.get("tags", []),
        }
        path = glb_dir / f"{preset['id']}.glb"
        m = write_part_glb(path, preset["id"], colors, extras)
        catalog["hairs"].append({
            "id": preset["id"],
            "label": preset["label"],
            "label_ja": preset.get("label_ja", preset["label"]),
            "tags": preset.get("tags", []),
            "path": path.relative_to(out_dir).as_posix(),
            "voxels": int(np.count_nonzero(colors)),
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
