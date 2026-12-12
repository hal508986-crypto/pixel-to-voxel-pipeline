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
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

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


def _support_fraction(vol: TerrainVolume, agent: AgentCells) -> np.ndarray:
    """足元の円盤のうち床がある（上り下り許容段差内に固体がある）セルの割合。壁なし・奈落の縁で大型主体が
    空中に張り出して立つのを防ぐ。水平端の外は支え無し。"""
    occ = vol.occupancy
    X, Y, Z = occ.shape
    lo_n, hi_n = agent.step_down + 1, agent.step_up       # 窓: [z-1-down, z-1+up] の固体
    pad = np.concatenate([np.zeros((X, Y, lo_n), bool), occ, np.zeros((X, Y, hi_n), bool)], axis=2)
    cs = np.zeros((X, Y, pad.shape[2] + 1), np.int32)
    np.cumsum(pad, axis=2, out=cs[:, :, 1:], dtype=np.int32)
    z = np.arange(Z)
    sup = (cs[:, :, z + lo_n + hi_n] - cs[:, :, z]) > 0        # pad 添字 z..z+lo_n+hi_n-1
    r = agent.radius
    if r <= 0:
        return sup.astype(np.float32)
    p = np.pad(sup.astype(np.int32), ((r, r), (r, r), (0, 0)))
    acc = np.zeros(sup.shape, np.int32)
    n = 0
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r:
                acc += p[r + dx:r + dx + X, r + dy:r + dy + Y, :]
                n += 1
    return acc / float(n)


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
    ok = center & ring & support
    if agent.min_support > 0:
        ok &= _support_fraction(vol, agent) >= agent.min_support
    return ok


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
class NavGraph:
    """立てるセルを節点、通行可能な移動を辺とする CSR 疎グラフ。辺の判定は numpy で一括計算する。"""
    nodes: np.ndarray        # (N,3) int32
    node_id: np.ndarray      # (X,Y,Z) int32, -1=節点なし
    indptr: np.ndarray       # (N+1,)
    indices: np.ndarray      # (E,)
    weights: np.ndarray      # (E,) float32 [m]
    cell_m: float

    @property
    def n_nodes(self) -> int:
        return int(self.nodes.shape[0])

    @property
    def n_edges(self) -> int:
        return int(self.indices.shape[0])


def _run_free(cs: np.ndarray, Z: int, L: int) -> np.ndarray:
    """R[x,y,z] = z..z+L-1 がすべて空き（上端の外は空）。"""
    z = np.arange(Z)
    z1 = np.minimum(z + L, Z)
    return (cs[:, :, z1] - cs[:, :, :Z]) == (z1 - z)


def build_graph(vol: TerrainVolume, agent: AgentCells) -> NavGraph:
    std = standable_mask(vol, agent)
    X, Y, Z = std.shape
    nodes = np.argwhere(std).astype(np.int32)
    nid = np.full(std.shape, -1, dtype=np.int32)
    nid[tuple(nodes.T)] = np.arange(nodes.shape[0], dtype=np.int32)
    cs = _prefix(vol.free)
    runs: Dict[int, np.ndarray] = {}

    def run(L: int) -> np.ndarray:
        if L not in runs:
            runs[L] = _run_free(cs, Z, L)
        return runs[L]

    src_l: List[np.ndarray] = []
    dst_l: List[np.ndarray] = []
    w_l: List[np.ndarray] = []
    sx, sy, sz = nodes[:, 0], nodes[:, 1], nodes[:, 2]
    cm = vol.cell_m
    h = agent.height
    if agent.flying:
        moves = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    else:
        moves = [(dx, dy, dz) for dx, dy in _DIRS8 for dz in range(-agent.step_down, agent.step_up + 1)]
    for dx, dy, dz in moves:
        tx, ty, tz = sx + dx, sy + dy, sz + dz
        ok = (tx >= 0) & (tx < X) & (ty >= 0) & (ty < Y) & (tz >= 0) & (tz < Z)
        tx, ty, tz = np.where(ok, tx, 0), np.where(ok, ty, 0), np.where(ok, tz, 0)
        did = nid[tx, ty, tz]
        ok &= did >= 0
        if not agent.flying:
            ok &= run(h + max(0, dz))[sx, sy, sz] & run(h + max(0, -dz))[tx, ty, tz]
            if dx and dy:                                    # 角抜け禁止
                zz = np.maximum(sz, tz)
                ax, ay = np.clip(sx + dx, 0, X - 1), np.clip(sy + dy, 0, Y - 1)
                ok &= run(h)[ax, sy, zz] & run(h)[sx, ay, zz]
        sel = np.nonzero(ok)[0]
        src_l.append(sel.astype(np.int32))
        dst_l.append(did[sel])
        w_l.append(np.full(sel.shape[0], cm * math.sqrt(dx * dx + dy * dy + dz * dz), dtype=np.float32))
    src = np.concatenate(src_l) if src_l else np.zeros(0, np.int32)
    dst = np.concatenate(dst_l) if dst_l else np.zeros(0, np.int32)
    w = np.concatenate(w_l) if w_l else np.zeros(0, np.float32)
    order = np.argsort(src, kind="stable")
    indptr = np.zeros(nodes.shape[0] + 1, dtype=np.int64)
    np.cumsum(np.bincount(src, minlength=nodes.shape[0]), out=indptr[1:])
    return NavGraph(nodes, nid, indptr, dst[order], w[order], cm)


def reach_ids(g: NavGraph, start_ids: Sequence[int]) -> np.ndarray:
    """レベル同期の numpy BFS で到達節点を返す。"""
    visited = np.zeros(g.n_nodes, dtype=bool)
    frontier = np.unique(np.asarray(list(start_ids), dtype=np.int64))
    if frontier.size == 0:
        return visited
    visited[frontier] = True
    while frontier.size:
        a = g.indptr[frontier]
        cnt = g.indptr[frontier + 1] - a
        total = int(cnt.sum())
        if total == 0:
            break
        offs = np.repeat(a - (np.cumsum(cnt) - cnt), cnt) + np.arange(total)
        nb = g.indices[offs]
        nb = np.unique(nb[~visited[nb]])
        visited[nb] = True
        frontier = nb
    return visited


def astar_m(g: NavGraph, start_id: int, goal_id: int) -> float:
    """経路長[m]。未到達は inf。ユークリッド距離を下限ヒューリスティックとする。"""
    if start_id == goal_id:
        return 0.0
    nodes, cm = g.nodes, g.cell_m
    indptr, indices, wts = g.indptr.tolist(), g.indices.tolist(), g.weights.tolist()
    gx, gy, gz = (int(v) for v in nodes[goal_id])
    xs, ys, zs = nodes[:, 0].tolist(), nodes[:, 1].tolist(), nodes[:, 2].tolist()

    def hfun(i: int) -> float:
        return cm * math.sqrt((xs[i] - gx) ** 2 + (ys[i] - gy) ** 2 + (zs[i] - gz) ** 2)

    best = {start_id: 0.0}
    heap = [(hfun(start_id), 0.0, start_id)]
    while heap:
        _, d, i = heapq.heappop(heap)
        if i == goal_id:
            return d
        if d > best.get(i, 1e18):
            continue
        for e in range(indptr[i], indptr[i + 1]):
            j = indices[e]
            nd = d + wts[e]
            if nd < best.get(j, 1e18):
                best[j] = nd
                heapq.heappush(heap, (nd + hfun(j), nd, j))
    return float("inf")


@dataclass
class TraversabilityResult:
    standable: np.ndarray
    graph: NavGraph
    reached_ids: np.ndarray       # bool (N,)
    starts: List[Cell]
    cell_m: float
    start_ok: bool
    _cache: Dict[int, float] = field(default_factory=dict)

    def _id(self, p: Cell) -> int:
        X, Y, Z = self.standable.shape
        if not (0 <= p[0] < X and 0 <= p[1] < Y and 0 <= p[2] < Z):
            return -1
        return int(self.graph.node_id[p])

    def reachable(self, p: Cell) -> bool:
        i = self._id(p)
        return i >= 0 and bool(self.reached_ids[i])

    def path_length_m(self, p: Cell) -> float:
        i = self._id(p)
        if i < 0 or not self.reached_ids[i] or not self.starts:
            return float("inf")
        if i not in self._cache:
            self._cache[i] = astar_m(self.graph, int(self.graph.node_id[self.starts[0]]), i)
        return self._cache[i]

    def detour_ratio(self, p: Cell) -> float:
        d = self.path_length_m(p)
        if not math.isfinite(d):
            return float("inf")
        e = math.dist(self.starts[0], p) * self.cell_m
        return 1.0 if e < 1e-9 else d / e

    @property
    def reached(self) -> np.ndarray:
        out = np.zeros(self.standable.shape, dtype=bool)
        n = self.graph.nodes[self.reached_ids]
        out[n[:, 0], n[:, 1], n[:, 2]] = True
        return out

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


def analyze(vol: TerrainVolume, agent: AgentCells, starts: Sequence[Cell],
            graph: Optional[NavGraph] = None) -> TraversabilityResult:
    g = graph or build_graph(vol, agent)
    std = np.zeros(vol.shape, dtype=bool)
    std[tuple(g.nodes.T)] = True
    snapped = [s for s in (_snap(std, p) for p in starts) if s is not None]
    ids = [int(g.node_id[s]) for s in snapped]
    return TraversabilityResult(std, g, reach_ids(g, ids), snapped, vol.cell_m, bool(snapped))
