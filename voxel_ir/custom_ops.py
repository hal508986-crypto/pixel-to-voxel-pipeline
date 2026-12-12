"""登録済みの決定論的 custom_op（静的登録のみ。任意コードのロードはしない）。

voxel_ops.surface.front_decal@1.0
    ドット絵ビットマップを +Z 前面から -Z 方向へ投影し、最初に当たる表面ボクセルの材質だけを置換する。
    形状（占有）・ボーンは変えない。データ駆動で、アセット固有の座標をコードに持たない。
    args: rows(list[str]) legend({文字: パレット名}, '.'/' ' は透明) anchor([x, y] 中心、IR 座標 vox)
          depth(表面から奥へ塗る層数, 既定 1) flip_y(既定 false: rows[0] が上)
"""
from __future__ import annotations

from typing import Any, Dict

import numpy as np

from .backend_numpy import CustomOpContext, register_custom_op

TRANSPARENT = {".", " "}


@register_custom_op("voxel_ops.surface.front_decal@1.0")
def front_decal(ctx: CustomOpContext, occ: np.ndarray, pal_id: np.ndarray, bone_id: np.ndarray,
                args: Dict[str, Any]) -> None:
    rows = list(args.get("rows", []))
    if not rows:
        return
    width = len(rows[0])
    if any(len(r) != width for r in rows):
        raise ValueError("decal rows must have the same length")
    legend = args.get("legend", {})
    for ch in set("".join(rows)) - TRANSPARENT:
        if ch not in legend or legend[ch] not in ctx.palette_to_idx:
            raise ValueError(f"decal legend missing or unknown palette for {ch!r}")
    depth = max(1, int(args.get("depth", 1)))
    ax, ay = args.get("anchor", [0, 0])
    gx, gy, gz = occ.shape
    ox, oy = float(ctx.origin_vox[0]), float(ctx.origin_vox[1])
    h = len(rows)
    for r, row in enumerate(rows):
        for c_, ch in enumerate(row):
            if ch in TRANSPARENT:
                continue
            # 中心 anchor、rows[0] が最上段。セル中心 → グリッド添字
            wx = ax + (c_ - (width - 1) / 2.0)
            wy = ay + ((h - 1) / 2.0 - r)
            ix = int(np.floor(wx - ox))
            iy = int(np.floor(wy - oy))
            if not (0 <= ix < gx and 0 <= iy < gy):
                continue
            zs = np.nonzero(occ[ix, iy, :])[0]
            if zs.size == 0:
                continue
            z_front = int(zs.max())
            pal_id[ix, iy, max(0, z_front - depth + 1): z_front + 1] = ctx.palette_to_idx[legend[ch]]
