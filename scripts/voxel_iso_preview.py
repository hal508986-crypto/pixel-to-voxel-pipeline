"""Froxel・C++ 実機ビューワーなしで使える、ボクセル配列の簡易クォータービュー描画（NumPy + Pillow のみ）。

目的は「同じ撮影条件で並べて比べる」こと（ガイドライン §3-5）。実機の Cel ライティング・
スクリーンスペース輪郭の代用で、最終確認は `quarter_viewer.exe` で行う。

- 入力: g[x, y, z] のパレット番号（0 = 空）。x=東, y=北, z=上。
- 南西上方から見た等角投影（yaw -45°, pitch 35.264° 相当）。見える面は 上(+z)・南(-y)・西(-x)。
- 面ごとの固定明度（上 1.00 / 南 0.80 / 西 0.64）と、シルエットの外周輪郭（#120A16）。
- 面の描画は奥→手前の画家のアルゴリズム（単位立方体の正射影なので面中心の x+y-z で十分）。
"""
from __future__ import annotations

import math
from typing import Dict, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw

OUTLINE = (18, 10, 22)
SHADE = {"top": 1.00, "south": 0.80, "west": 0.64}
_A = math.cos(math.radians(45.0))
_B = math.sin(math.radians(45.0)) * math.sin(math.radians(35.264))
_C = math.cos(math.radians(35.264))


def _project(p: np.ndarray, s: float) -> np.ndarray:
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    return np.stack([(x - y) * _A * s, -(x + y) * _B * s - z * _C * s], axis=-1)


def _faces(g: np.ndarray):
    """(コーナー4点[N,4,3], パレット番号[N], 明度[N], 奥行きキー[N])。"""
    occ = g > 0
    pad = np.pad(occ, 1)
    out = []
    xs, ys, zs = np.nonzero(occ)
    col = g[xs, ys, zs]
    for name, (dx, dy, dz) in (("top", (0, 0, 1)), ("south", (0, -1, 0)), ("west", (-1, 0, 0))):
        open_ = ~pad[xs + 1 + dx, ys + 1 + dy, zs + 1 + dz]
        x, y, z = xs[open_].astype(float), ys[open_].astype(float), zs[open_].astype(float)
        if name == "top":
            c = [(x, y, z + 1), (x + 1, y, z + 1), (x + 1, y + 1, z + 1), (x, y + 1, z + 1)]
        elif name == "south":
            c = [(x, y, z), (x + 1, y, z), (x + 1, y, z + 1), (x, y, z + 1)]
        else:
            c = [(x, y, z), (x, y + 1, z), (x, y + 1, z + 1), (x, y, z + 1)]
        corners = np.stack([np.stack(v, axis=-1) for v in c], axis=1)
        center = corners.mean(axis=1)
        key = center[:, 0] + center[:, 1] - center[:, 2]
        out.append((corners, col[open_], np.full(len(x), SHADE[name]), key))
    corners = np.concatenate([o[0] for o in out])
    cols = np.concatenate([o[1] for o in out])
    shade = np.concatenate([o[2] for o in out])
    key = np.concatenate([o[3] for o in out])
    return corners, cols, shade, key


def render_iso(
    g: np.ndarray,
    palette: Dict[int, Tuple[int, int, int]],
    scale: float = 6.0,
    background: Tuple[int, int, int] = (34, 41, 56),
    margin: int = 12,
    outline: bool = True,
    recolor=None,
) -> Image.Image:
    """recolor(centers[N,3], cols[N]) -> cols[N] を渡すと面ごとに色番号を差し替える（風のプレビュー用）。"""
    corners, cols, shade, key = _faces(g)
    if recolor is not None:
        cols = recolor(corners.mean(axis=1), cols)
    pts = _project(corners, scale)
    lo = pts.reshape(-1, 2).min(axis=0)
    hi = pts.reshape(-1, 2).max(axis=0)
    w, h = (hi - lo + 2 * margin).astype(int) + 1
    pts = pts - lo + margin
    img = Image.new("RGB", (int(w), int(h)), background)
    mask = Image.new("L", (int(w), int(h)), 0)
    draw, mdraw = ImageDraw.Draw(img), ImageDraw.Draw(mask)
    order = np.lexsort((-shade, -key))  # 奥（key 大）から
    for i in order:
        rgb = palette[int(cols[i])]
        f = shade[i]
        fill = tuple(int(min(255, round(ch * f))) for ch in rgb)
        poly = [tuple(p) for p in pts[i]]
        draw.polygon(poly, fill=fill)
        mdraw.polygon(poly, fill=255)
    if outline:
        m = np.asarray(mask) > 0
        edge = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
        arr = np.asarray(img).copy()
        arr[edge] = OUTLINE
        img = Image.fromarray(arr)
    return img


def tile_grid(tiles: Sequence[Sequence[np.ndarray]]) -> np.ndarray:
    """tiles[row][col]（row 0 = 南）を1枚の配列へ並べる。高さは最大に揃える。"""
    zmax = max(t.shape[2] for row in tiles for t in row)
    tx, ty = tiles[0][0].shape[:2]
    out = np.zeros((tx * len(tiles[0]), ty * len(tiles), zmax), dtype=np.uint8)
    for r, row in enumerate(tiles):
        for c, t in enumerate(row):
            out[c * tx:(c + 1) * tx, r * ty:(r + 1) * ty, :t.shape[2]] = t
    return out


def label(img: Image.Image, text: str, color=(238, 244, 255), band: int = 22) -> Image.Image:
    out = Image.new("RGB", (img.width, img.height + band), (20, 24, 34))
    out.paste(img, (0, band))
    ImageDraw.Draw(out).text((6, 5), text, fill=color)
    return out


def hstack(images: Sequence[Image.Image], pad: int = 8, bg=(20, 24, 34)) -> Image.Image:
    h = max(i.height for i in images)
    w = sum(i.width for i in images) + pad * (len(images) + 1)
    out = Image.new("RGB", (w, h + 2 * pad), bg)
    x = pad
    for i in images:
        out.paste(i, (x, pad))
        x += i.width + pad
    return out


def vstack(images: Sequence[Image.Image], pad: int = 8, bg=(20, 24, 34)) -> Image.Image:
    w = max(i.width for i in images)
    h = sum(i.height for i in images) + pad * (len(images) + 1)
    out = Image.new("RGB", (w + 2 * pad, h), bg)
    y = pad
    for i in images:
        out.paste(i, (pad, y))
        y += i.height + pad
    return out
