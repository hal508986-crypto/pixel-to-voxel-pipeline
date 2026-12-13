"""支持判定。Mode B: アンカー6近傍連結。Mode C: B + 材質別の張り出し限界（初期健全性は免除）。

6近傍のみ（辺・角接触は支持にしない）。Mode C はゲーム用ヒューリスティックで構造力学ではない:
  柱支持(アンカーから垂直に連続する固体)を起点に固体を6近傍BFSした距離が材質の max_cantilever を超える部分は落ちる。
  最小支持断面(1voxの細首)は Mode C では判定しない（既知の限界として記録）。
"""
from __future__ import annotations

from typing import List

import numpy as np
from scipy import ndimage

from .vgrid import FLAG_ANCHOR, FLAG_EXEMPT

_STRUCT6 = ndimage.generate_binary_structure(3, 1)


def unanchored_components(solid: np.ndarray, anchor: np.ndarray) -> List[np.ndarray]:
    """アンカーに6近傍連結でない成分の (x,y,z) 座標配列リスト。ラベル順で決定論。"""
    labels, n = ndimage.label(solid, structure=_STRUCT6)
    if n == 0:
        return []
    anchored = np.zeros(n + 1, bool)
    anchored[np.unique(labels[solid & anchor])] = True
    out = []
    for lab in range(1, n + 1):
        if not anchored[lab]:
            out.append(np.argwhere(labels == lab))
    return out


def _column_supported(solid: np.ndarray, anchor: np.ndarray) -> np.ndarray:
    cs = np.zeros_like(solid)
    cs[:, :, 0] = solid[:, :, 0] & anchor[:, :, 0]
    for z in range(1, solid.shape[2]):
        cs[:, :, z] = solid[:, :, z] & (anchor[:, :, z] | cs[:, :, z - 1])
    return cs


def cantilever_violations(solid: np.ndarray, anchor: np.ndarray, max_cantilever: np.ndarray,
                          exempt: np.ndarray) -> np.ndarray:
    """張り出し限界を超える固体の真偽配列。max_cantilever は voxel ごとの許容距離。"""
    dist = np.full(solid.shape, np.iinfo(np.int32).max, np.int32)
    cs = _column_supported(solid, anchor)
    dist[cs] = 0
    frontier, d = cs, 0
    while frontier.any():
        d += 1
        grown = np.zeros_like(solid)
        for ax in range(3):
            for s in (1, -1):
                grown |= np.roll(frontier, s, axis=ax) & _edge_mask(solid.shape, ax, s)
        frontier = grown & solid & (dist == np.iinfo(np.int32).max)
        dist[frontier] = d
    reachable = dist != np.iinfo(np.int32).max
    return solid & reachable & (dist > max_cantilever) & ~exempt


def _edge_mask(shape, axis, shift):
    """np.roll の巻き込みを無効化するマスク。"""
    m = np.ones(shape, bool)
    sl = [slice(None)] * 3
    sl[axis] = 0 if shift == 1 else -1
    m[tuple(sl)] = False
    return m


def evaluate(solid, flags, max_cantilever, mode: str) -> List[np.ndarray]:
    """検出した分離成分(座標配列)のリスト。Mode C は張り出し違反を取り除いた上で再度連結性を見る。"""
    anchor = (flags & FLAG_ANCHOR) != 0
    if mode == "A":
        return []
    if mode not in ("B", "C"):
        raise ValueError(f"未知のモード {mode}")
    work = solid.copy()
    removed: List[np.ndarray] = []
    if mode == "C":
        exempt = (flags & FLAG_EXEMPT) != 0
        while True:
            viol = cantilever_violations(work, anchor, max_cantilever, exempt)
            if not viol.any():
                break
            removed.append(np.argwhere(viol))
            work &= ~viol
    comps = unanchored_components(work, anchor)
    out = ([np.concatenate(removed)] if removed else []) + comps
    return out
