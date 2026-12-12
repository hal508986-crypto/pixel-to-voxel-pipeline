"""主体別の移動可能領域解析（numpy のみ）。

足元(立てる床)・頭上・水平クリアランス(円柱)・登降段差・斜め移動を独立に判定する。
- 水平クリアランスは床から step_up 以上の高さにだけ要求する（walkableClimb、F09）。
  この結果、登れる最大勾配は概ね step_up / radius に制限される。
- 空洞の連結（void_connected）と歩行可否は別物 (F01)。
- 立てるセルは「足元の直下が固体かつ危険でない」「中心列が高さ分空き」「円柱の足元以外が空き」。
- 上端の外側は空(空)、水平端と下端の外側は不通として扱う。
"""
from __future__ import annotations

import heapq
import math
from collections import deque
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .units import AgentCells
from .volume import TerrainVolume

Cell = Tuple[int, int, int]
_DIRS8 = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]


def _prefix(free: np.ndarray) -> np.ndarray:
    cs = np.zeros(free.shape[:2] + (free.shape[2] + 1,), dtype=np.int32)
    np.cumsum(free, axis=2, dtype=np.int32, out=cs[:, :, 1:])
    return cs


def _window_all(free: np.ndarray, start: int, length: int) -> np.ndarray:
    """W[x,y,z] = free[x,y,z+start : z+start+length] がすべて空き（グリッド上端の外は空）。"""
    X, Y, Z = free.shape
    f = np.concatenate([free, np.ones((X, Y, start + length), dtype=bool)], axis=2)
    cs = _prefix(f)
    i0 = np.arange(Z) + start
    return (cs[:, :, i0 + length] - cs[:, :, i0]) == length


def _erode_disc(w: np.ndarray, r: int) -> np.ndarray:
    if r <= 0:
        return w.copy()
    X, Y, _ = w.shape
    p = np.pad(w, ((r, r), (r, r), (0, 0)), constant_values=False)   # 水平端の外は壁
    out = np.ones_like(w)
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r:
                out &= p[r + dx:r + dx + X, r + dy:r + dy + Y, :]
    return out


def standable_mask(vol: TerrainVolume, agent: AgentCells) -> np.ndarray:
    free = vol.free
    h = agent.height
    if agent.flying:
        return _erode_disc(_window_all(free, 0, h), agent.radius)
    center = _window_all(free, 0, h)
    ks = min(agent.step_up, h - 1)
    ring = _erode_disc(_window_all(free, ks, h - ks), agent.radius)
    support = np.zeros_like(vol.occupancy)
    support[:, :, 1:] = vol.occupancy[:, :, :-1]
    if vol.hazard is not None:
        support[:, :, 1:] &= ~vol.hazard[:, :, :-1]
    return center & ring & support


def void_connected(vol: TerrainVolume, a: Cell, b: Cell) -> bool:
    """空洞(6近傍)としての連結。歩行可否を意味しない (F01)。"""
    free = vol.free
    if not (free[a] and free[b]):
        return False
    seen = np.zeros_like(free)
    seen[a] = True
    q = deque([a])
    X, Y, Z = free.shape
    while q:
        x, y, z = q.popleft()
        if (x, y, z) == b:
            return True
        for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (x + dx, y + dy, z + dz)
            if 0 <= n[0] < X and 0 <= n[1] < Y and 0 <= n[2] < Z and free[n] and not seen[n]:
                seen[n] = True
                q.append(n)
    return False


@dataclass
class TraversabilityResult:
    standable: np.ndarray
    dist_m: np.ndarray            # float32, inf=未到達
    starts: List[Cell]
    cell_m: float
    start_ok: bool

    def reachable(self, p: Cell) -> bool:
        return bool(np.isfinite(self.dist_m[p]))

    def path_length_m(self, p: Cell) -> float:
        return float(self.dist_m[p])

    def detour_ratio(self, p: Cell) -> float:
        d = self.path_length_m(p)
        if not math.isfinite(d) or not self.starts:
            return float("inf")
        s = self.starts[0]
        e = math.dist(s, p) * self.cell_m
        return 1.0 if e < 1e-9 else d / e

    @property
    def reached(self) -> np.ndarray:
        return np.isfinite(self.dist_m)

    def coverage(self) -> float:
        """立てる水平位置(xy 列)のうち到達できた割合。"""
        col_std = self.standable.any(axis=2)
        if not col_std.any():
            return 0.0
        return float((self.reached.any(axis=2) & col_std).sum() / col_std.sum())

    def reached_area_m2(self) -> float:
        return float(self.reached.any(axis=2).sum()) * self.cell_m ** 2


def _snap(std: np.ndarray, p: Cell, tol_z: int = 1) -> Optional[Cell]:
    x, y, z = p
    X, Y, Z = std.shape
    if not (0 <= x < X and 0 <= y < Y):
        return None
    for dz in sorted(range(-tol_z, tol_z + 1), key=abs):
        if 0 <= z + dz < Z and std[x, y, z + dz]:
            return (x, y, z + dz)
    return None


def analyze(vol: TerrainVolume, agent: AgentCells, starts: Sequence[Cell]) -> TraversabilityResult:
    std = standable_mask(vol, agent)
    free = vol.free
    X, Y, Z = std.shape
    h = agent.height
    cs = _prefix(free)

    def colfree(x: int, y: int, z0: int, z1: int) -> bool:
        z0 = max(z0, 0)
        z1c = min(z1, Z)
        return z1c <= z0 or (cs[x, y, z1c] - cs[x, y, z0]) == (z1c - z0)

    dist = np.full(std.shape, np.inf, dtype=np.float32)
    snapped = [s for s in (_snap(std, p) for p in starts) if s is not None]
    heap: List[Tuple[float, Cell]] = []
    for s in snapped:
        dist[s] = 0.0
        heap.append((0.0, s))
    heapq.heapify(heap)
    cm = vol.cell_m
    if agent.flying:
        while heap:
            d, (x, y, z) = heapq.heappop(heap)
            if d > dist[x, y, z]:
                continue
            for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = (x + dx, y + dy, z + dz)
                if 0 <= n[0] < X and 0 <= n[1] < Y and 0 <= n[2] < Z and std[n]:
                    nd = d + cm
                    if nd < dist[n]:
                        dist[n] = nd
                        heapq.heappush(heap, (nd, n))
        return TraversabilityResult(std, dist, snapped, cm, bool(snapped))

    up, down = agent.step_up, agent.step_down
    while heap:
        d, (x, y, z) = heapq.heappop(heap)
        if d > dist[x, y, z]:
            continue
        for dx, dy in _DIRS8:
            nx, ny = x + dx, y + dy
            if not (0 <= nx < X and 0 <= ny < Y):
                continue
            step = cm * (1.41421356 if dx and dy else 1.0)
            for nz in range(max(0, z - down), min(Z - 1, z + up) + 1):
                if not std[nx, ny, nz]:
                    continue
                hi = max(z, nz) + h
                # 出発列は自分の足元から、到着列は到着の足元から、体が通る高さまで空いていること
                if not (colfree(x, y, z, hi) and colfree(nx, ny, nz, hi)):
                    continue
                if dx and dy and not (colfree(x + dx, y, max(z, nz), hi) and colfree(x, y + dy, max(z, nz), hi)):
                    continue                              # 角抜け禁止
                nd = d + step
                if nd < dist[nx, ny, nz]:
                    dist[nx, ny, nz] = nd
                    heapq.heappush(heap, (nd, (nx, ny, nz)))
    return TraversabilityResult(std, dist, snapped, cm, bool(snapped))
