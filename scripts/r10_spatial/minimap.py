"""計画層から派生するミニマップ画像と探索情報データ。ゲーム用 GLB ではなく UI/計画の補助表示。

画像の x は計画 x、y 行は計画 y（=シーン Z 増加方向）。単層(2.5D)。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Set, Tuple

import numpy as np
from PIL import Image

from .plan import DungeonPlan

COLOR_VOID = (18, 14, 24)
COLOR_ENTRANCE = (60, 220, 110)
COLOR_EXIT = (230, 70, 70)
COLOR_PORTAL = (250, 220, 120)
_TIER_LO = np.array([70, 84, 110])
_TIER_HI = np.array([190, 170, 130])


def render_minimap(plan: DungeonPlan, scale: int = 8, reach: Optional[np.ndarray] = None,
                   explored: Optional[Set[int]] = None) -> Image.Image:
    g = plan.grid
    W, D = g.floor.shape
    tmax = max(1, int(g.tier[g.floor].max()) if g.floor.any() else 1)
    cells = np.zeros((W, D, 3), np.uint8)
    cells[:] = COLOR_VOID
    f = g.floor
    frac = (g.tier.astype(float) / tmax)[f][:, None]
    cells[f] = (_TIER_LO + (_TIER_HI - _TIER_LO) * frac).astype(np.uint8)
    if reach is not None:
        cells[f & reach] = np.minimum(255, cells[f & reach].astype(int) + np.array([0, 40, 0])).astype(np.uint8)
    if explored is not None:
        for r in plan.rooms:
            if r.id not in explored:
                sub = cells[r.x0:r.x1, r.y0:r.y1]
                cells[r.x0:r.x1, r.y0:r.y1] = (sub * 0.4).astype(np.uint8)
    for p in plan.portals:
        for x, y in p.cells:
            if g.room_id[x, y] < 0:
                cells[x, y] = COLOR_PORTAL if explored is None or (p.a in explored or p.b in explored) else cells[x, y]
    ex, ey = plan.room(plan.entrance).center
    xx, yy = plan.room(plan.exit).center
    img = np.transpose(cells, (1, 0, 2))
    img = np.repeat(np.repeat(img, scale, axis=0), scale, axis=1)
    for (cx, cy), col in (((ex, ey), COLOR_ENTRANCE), ((xx, yy), COLOR_EXIT)):
        img[cy * scale + 1:cy * scale + scale - 1, cx * scale + 1:cx * scale + scale - 1] = col
    return Image.fromarray(img, "RGB")


def plan_to_dict(plan: DungeonPlan, explored: Optional[Set[int]] = None) -> Dict[str, Any]:
    return {
        "version": plan.version,
        "seed": plan.seed,
        "levels": 1,
        "tile_m": 1.0,
        "tier_m": 0.5,
        "entrance": plan.entrance,
        "exit": plan.exit,
        "rooms": [{"id": r.id, "rect": [r.x0, r.y0, r.x1, r.y1], "tier": r.tier, "kind": r.kind,
                   "explored": True if explored is None else (r.id in explored)} for r in plan.rooms],
        "portals": [{"a": p.a, "b": p.b, "width": p.width, "kind": p.kind, "path": [list(c) for c in p.cells]}
                    for p in plan.portals],
        "floor": plan.grid.floor.astype(int).tolist(),
        "tier": plan.grid.tier.astype(int).tolist(),
    }
