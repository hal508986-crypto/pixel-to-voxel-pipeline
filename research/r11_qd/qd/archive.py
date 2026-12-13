"""全アルゴリズムで共通に使う評価 Archive（一様グリッド、セルごとに最高 Fitness の1体）。

方式間の公平比較のため、探索器の内部状態とは別に、全方式が同じ挿入規則でここへ登録する。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


@dataclass
class Elite:
    cell: Tuple[int, ...]
    fitness: float
    bd: List[float]
    payload: Dict[str, Any]


class GridArchive:
    def __init__(self, dims: Sequence[int], bounds: Sequence[Tuple[float, float]]):
        if len(dims) != len(bounds):
            raise ValueError("dims and bounds must have the same length")
        self.dims = tuple(int(d) for d in dims)
        self.bounds = [(float(lo), float(hi)) for lo, hi in bounds]
        self._elites: Dict[Tuple[int, ...], Elite] = {}
        self.counters: Dict[str, int] = {"new": 0, "improved": 0, "rejected": 0, "out_of_range": 0}

    def __len__(self) -> int:
        return len(self._elites)

    @property
    def total_cells(self) -> int:
        return int(np.prod(self.dims))

    def cell_of(self, bd: Sequence[float]) -> Optional[Tuple[int, ...]]:
        """範囲外・NaN は丸めず None を返す（呼び出し側で数える。上端ちょうどは最終セルに含める）。"""
        idx = []
        for v, (lo, hi), n in zip(bd, self.bounds, self.dims):
            v = float(v)
            if not np.isfinite(v) or v < lo or v > hi:
                return None
            t = 0.0 if hi <= lo else (v - lo) / (hi - lo)
            idx.append(min(n - 1, int(t * n)))
        return tuple(idx)

    def add(self, payload: Dict[str, Any], fitness: float, bd: Sequence[float]) -> str:
        cell = self.cell_of(bd)
        if cell is None:
            self.counters["out_of_range"] += 1
            return "out_of_range"
        prev = self._elites.get(cell)
        if prev is None:
            status = "new"
        elif fitness > prev.fitness:
            status = "improved"
        else:
            self.counters["rejected"] += 1
            return "rejected"
        self._elites[cell] = Elite(cell, float(fitness), [float(x) for x in bd], payload)
        self.counters[status] += 1
        return status

    def elites(self) -> Dict[Tuple[int, ...], Elite]:
        return dict(self._elites)

    def metrics(self) -> Dict[str, float]:
        fits = [e.fitness for e in self._elites.values()]
        return {
            "elites": float(len(fits)),
            "total_cells": float(self.total_cells),
            "coverage": len(fits) / self.total_cells,
            "qd_score": float(sum(fits)),
            "mean_elite_fitness": float(np.mean(fits)) if fits else 0.0,
            "max_fitness": float(max(fits)) if fits else 0.0,
        }
