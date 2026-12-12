"""A/B 比較の指標: 既存の命令型ビルダー(A)と Voxel IR(B)の同一アセット比較。

指標: 3D 占有 IoU、3 軸シルエット IoU（前/側/上。正射影なので前=後・左=右）、重なり部の RGB 一致率、
コード量（実コード行数/文字数）、評価時間・メモリ、決定論、編集時の ROI 外差分率。
位置合わせ: 占有 bbox を XY 中心・Z 最小で重ねる（平行移動のみ。回転・拡縮はしない）。
"""
from __future__ import annotations

import time
import tracemalloc
from typing import Any, Callable, Dict, List, Sequence, Tuple

import numpy as np


def _bbox(g: np.ndarray):
    pts = np.argwhere(g > 0)
    return pts.min(axis=0), pts.max(axis=0) + 1


def register(a: np.ndarray, b: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """bbox を XY 中心・Z 最小で揃えた同形状の 2 配列を返す。"""
    (amn, amx), (bmn, bmx) = _bbox(a), _bbox(b)
    ash, bsh = amx - amn, bmx - bmn
    size = np.maximum(ash, bsh) + 2
    size[0] += size[0] % 2
    size[1] += size[1] % 2
    out = []
    for g, mn, sh in ((a, amn, ash), (b, bmn, bsh)):
        canvas = np.zeros(tuple(size), dtype=g.dtype)
        off = np.array([(size[0] - sh[0]) // 2, (size[1] - sh[1]) // 2, 0])
        crop = g[mn[0]:mn[0] + sh[0], mn[1]:mn[1] + sh[1], mn[2]:mn[2] + sh[2]]
        canvas[off[0]:off[0] + sh[0], off[1]:off[1] + sh[1], off[2]:off[2] + sh[2]] = crop
        out.append(canvas)
    return out[0], out[1]


def iou(a: np.ndarray, b: np.ndarray) -> float:
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 1.0


def metrics(a_grid: np.ndarray, a_pal: Sequence[Tuple[int, int, int]],
            b_grid: np.ndarray, b_pal: Sequence[Tuple[int, int, int]]) -> Dict[str, Any]:
    ra, rb = register(a_grid, b_grid)
    oa, ob = ra > 0, rb > 0
    sils = {"front": iou(oa.any(axis=1), ob.any(axis=1)),
            "side": iou(oa.any(axis=0), ob.any(axis=0)),
            "top": iou(oa.any(axis=2), ob.any(axis=2))}
    both = oa & ob
    rgb_a = np.asarray(a_pal, dtype=np.int32)[np.clip(ra[both].astype(int) - 1, 0, len(a_pal) - 1)]
    rgb_b = np.asarray(b_pal, dtype=np.int32)[np.clip(rb[both].astype(int) - 1, 0, len(b_pal) - 1)]
    rgb_match = float(np.all(rgb_a == rgb_b, axis=1).mean()) if both.any() else 0.0
    # 外から見える面（6 近傍に空きのある占有）だけで色を照合する（内部は不可視）
    def _surf(o):
        pad = np.pad(o, 1)
        nb = (pad[:-2, 1:-1, 1:-1] & pad[2:, 1:-1, 1:-1] & pad[1:-1, :-2, 1:-1] & pad[1:-1, 2:, 1:-1]
              & pad[1:-1, 1:-1, :-2] & pad[1:-1, 1:-1, 2:])
        return o & ~nb
    sb = _surf(oa) & _surf(ob)
    srgb = None
    if sb.any():
        ca = np.asarray(a_pal, dtype=np.int32)[np.clip(ra[sb].astype(int) - 1, 0, len(a_pal) - 1)]
        cb = np.asarray(b_pal, dtype=np.int32)[np.clip(rb[sb].astype(int) - 1, 0, len(b_pal) - 1)]
        srgb = round(float(np.all(ca == cb, axis=1).mean()), 4)
    return {
        "surface_iou": round(iou(_surf(oa), _surf(ob)), 4), "rgb_match_on_visible_surface": srgb,
        "voxels_a": int(oa.sum()), "voxels_b": int(ob.sum()),
        "iou3d": round(iou(oa, ob), 4),
        "sil_front": round(sils["front"], 4), "sil_side": round(sils["side"], 4), "sil_top": round(sils["top"], 4),
        "sil_mean": round(float(np.mean(list(sils.values()))), 4),
        "rgb_match_on_overlap": round(rgb_match, 4),
        "bbox_a": (_bbox(a_grid)[1] - _bbox(a_grid)[0]).tolist(), "bbox_b": (_bbox(b_grid)[1] - _bbox(b_grid)[0]).tolist(),
    }


def code_size(text: str, comment_prefixes: Sequence[str] = ("#",)) -> Dict[str, int]:
    """空行・コメント行を除いた実コード行数と文字数。"""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith(tuple(comment_prefixes))]
    return {"lines": len(lines), "chars": sum(len(ln.strip()) for ln in lines)}


def measure(fn: Callable[[], Any], repeats: int = 3) -> Tuple[Any, Dict[str, float]]:
    fn()
    ts, peak = [], 0
    out = None
    for _ in range(repeats):
        tracemalloc.start()
        t0 = time.perf_counter()
        out = fn()
        ts.append((time.perf_counter() - t0) * 1000.0)
        peak = max(peak, tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    return out, {"median_ms": round(float(np.median(ts)), 2), "peak_mb": round(peak / 1048576, 2)}


def outside_roi_diff(before: np.ndarray, after: np.ndarray, roi_min: Sequence[int], roi_max: Sequence[int]) -> Dict[str, Any]:
    """編集前後の（同一格子の）差分のうち ROI(最小/最大インデックス, 両端含まない上端) の外にある割合。"""
    assert before.shape == after.shape
    diff = (before != after)
    mask = np.ones(diff.shape, dtype=bool)
    mask[roi_min[0]:roi_max[0], roi_min[1]:roi_max[1], roi_min[2]:roi_max[2]] = False
    out_n = int((diff & mask).sum())
    base = max(1, int((before > 0).sum()))
    return {"changed_total": int(diff.sum()), "changed_outside_roi": out_n,
            "outside_roi_ratio": round(out_n / base, 5)}
