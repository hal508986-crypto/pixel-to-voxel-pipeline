"""依存なし（numpy + PIL）の簡易等角サムネイル。比較ビューワー用で、実機（quarter_viewer）の見た目の代替ではない。"""
from __future__ import annotations

import base64
import io
from typing import Tuple

import numpy as np
from PIL import Image, ImageDraw

from .interfaces import VoxelAsset

_EL = np.deg2rad(30.0)


def render_iso(asset: VoxelAsset, size: int = 140, bg=(36, 40, 54)) -> Image.Image:
    g = asset.grid
    occ = g > 0
    img = Image.new("RGB", (size, size), bg)
    if not occ.any():
        return img
    pad = np.pad(occ, 1)
    # 表面ボクセルのみ（内部は不可視）
    inner = pad[2:, 1:-1, 1:-1] & pad[:-2, 1:-1, 1:-1] & pad[1:-1, 2:, 1:-1] & pad[1:-1, :-2, 1:-1] & \
        pad[1:-1, 1:-1, 2:] & pad[1:-1, 1:-1, :-2]
    xs, ys, zs = np.nonzero(occ & ~inner)
    top = ~pad[1:-1, 1:-1, 2:][xs, ys, zs]
    front = ~pad[1:-1, :-2, 1:-1][xs, ys, zs]
    shade = np.where(top, 1.12, np.where(front, 1.0, 0.78))
    pal = np.zeros((256, 3), dtype=np.float64)
    for i, c in enumerate(asset.palette[:255], start=1):
        pal[i] = c
    cols = np.clip(pal[g[xs, ys, zs]] * shade[:, None], 0, 255).astype(np.uint8)
    sx = (xs + ys) * 0.7071
    sy = zs * np.cos(_EL) + ((-xs + ys) * 0.7071) * np.sin(_EL)
    order = np.argsort(xs - ys + zs, kind="stable")
    span = max(sx.max() - sx.min(), sy.max() - sy.min(), 1.0) + 2
    s = (size - 8) / span
    ox = (size - (sx.max() - sx.min()) * s) / 2 - sx.min() * s
    oy = (size - (sy.max() - sy.min()) * s) / 2 + sy.max() * s
    d = ImageDraw.Draw(img)
    k = max(1.0, s * 1.15)
    for i in order:
        px, py = ox + sx[i] * s, oy - sy[i] * s
        d.rectangle([px, py - k, px + k, py], fill=tuple(int(v) for v in cols[i]))
    return img


def png_data_uri(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
