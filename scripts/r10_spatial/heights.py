"""床高さの量子化（SRPG 段丘化）と段差違反の検出 (F10)。"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np


def quantize_heights(h: np.ndarray, quantum: int, mode: str = "floor") -> np.ndarray:
    """mode: floor（推奨・切り捨て）/ round_half_up / round_half_even（F10 の原因）。"""
    h = np.asarray(h)
    r = h / quantum
    if mode == "floor":
        q = np.floor(r)
    elif mode == "round_half_up":
        q = np.floor(r + 0.5)
    elif mode == "round_half_even":
        q = np.round(r)
    else:
        raise ValueError(f"unknown mode: {mode}")
    return (q * quantum).astype(h.dtype if np.issubdtype(h.dtype, np.integer) else float)


def step_violations(orig: np.ndarray, quant: np.ndarray, max_step: int) -> List[Tuple[int, tuple]]:
    """元は登れた隣接差が量子化後に max_step を超えた箇所 (axis, index)。"""
    out: List[Tuple[int, tuple]] = []
    for ax in range(orig.ndim):
        d0 = np.abs(np.diff(orig, axis=ax))
        d1 = np.abs(np.diff(quant, axis=ax))
        for idx in np.argwhere((d0 <= max_step) & (d1 > max_step)):
            out.append((ax, tuple(int(i) for i in idx)) if orig.ndim > 1 else (ax, (int(idx[0]),)))
    return out
