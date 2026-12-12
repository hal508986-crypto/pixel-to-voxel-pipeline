"""粗解像度（1 タイル=1 m）の空間計画。部屋・ポータル（経路）グラフ + 床高さ(段=0.5 m)。

ミニマップ・経路グラフ・探索情報の正本で、最終地形の通行は保証しない（nav/描画層で再評価する）。
生成は numpy の default_rng(seed) のみに依存し決定論的。
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

PLAN_VERSION = "r10-plan-1"
Cell = Tuple[int, int]


@dataclass
class Room:
    id: int
    x0: int
    y0: int
    x1: int          # 排他的
    y1: int
    tier: int = 0
    kind: str = "room"

    @property
    def center(self) -> Cell:
        return ((self.x0 + self.x1 - 1) // 2, (self.y0 + self.y1 - 1) // 2)

    @property
    def area(self) -> int:
        return (self.x1 - self.x0) * (self.y1 - self.y0)

    @property
    def min_side(self) -> int:
        return min(self.x1 - self.x0, self.y1 - self.y0)


@dataclass
class Portal:
    a: int
    b: int
    width: int
    cells: List[Cell] = field(default_factory=list)   # 中心線
    kind: str = "corridor"


@dataclass
class PlanGrid:
    floor: np.ndarray      # bool (W,D)
    tier: np.ndarray       # int16 (W,D) 段(0.5 m)単位の床高さ
    room_id: np.ndarray    # int32 (W,D) 部屋 id, 無し=-1

    @classmethod
    def empty(cls, w: int, d: int) -> "PlanGrid":
        return cls(np.zeros((w, d), bool), np.zeros((w, d), np.int16), np.full((w, d), -1, np.int32))

    def copy(self) -> "PlanGrid":
        return PlanGrid(self.floor.copy(), self.tier.copy(), self.room_id.copy())


@dataclass
class DungeonPlan:
    grid: PlanGrid
    rooms: List[Room]
    portals: List[Portal]
    entrance: int
    exit: int
    seed: int = 0
    params: Dict[str, object] = field(default_factory=dict)
    version: str = PLAN_VERSION

    def adjacency(self) -> Dict[int, List[int]]:
        adj: Dict[int, List[int]] = {r.id: [] for r in self.rooms}
        for p in self.portals:
            adj[p.a].append(p.b)
            adj[p.b].append(p.a)
        return adj

    def is_connected(self) -> bool:
        adj = self.adjacency()
        if not adj:
            return True
        start = next(iter(adj))
        seen = {start}
        q = deque([start])
        while q:
            for n in adj[q.popleft()]:
                if n not in seen:
                    seen.add(n)
                    q.append(n)
        return len(seen) == len(adj)

    def loop_count(self) -> int:
        return len(self.portals) - len(self.rooms) + 1

    def dead_end_count(self) -> int:
        return sum(1 for v in self.adjacency().values() if len(v) == 1)

    def room(self, rid: int) -> Room:
        return next(r for r in self.rooms if r.id == rid)


# ---------------------------------------------------------------- 構築の共通部品

def enforce_slope(grid: PlanGrid) -> None:
    """隣接する床の段差を 1 段以内にする（高い側を下げる）。"""
    f = grid.floor
    big = 10_000
    t = np.where(f, grid.tier.astype(np.int32), big)
    for _ in range(f.shape[0] + f.shape[1]):
        m = t.copy()
        m[1:, :] = np.minimum(m[1:, :], t[:-1, :] + 1)
        m[:-1, :] = np.minimum(m[:-1, :], t[1:, :] + 1)
        m[:, 1:] = np.minimum(m[:, 1:], t[:, :-1] + 1)
        m[:, :-1] = np.minimum(m[:, :-1], t[:, 1:] + 1)
        m = np.where(f, m, big)
        if np.array_equal(m, t):
            break
        t = m
    grid.tier = np.where(f, t, 0).astype(np.int16)


def _brush(grid: PlanGrid, x: int, y: int, width: int, tier: int) -> None:
    lo = -(width // 2)
    hi = lo + width
    W, D = grid.floor.shape
    for dx in range(lo, hi):
        for dy in range(lo, hi):
            xx, yy = x + dx, y + dy
            if 1 <= xx < W - 1 and 1 <= yy < D - 1 and not grid.floor[xx, yy]:
                grid.floor[xx, yy] = True
                grid.tier[xx, yy] = tier


def _centerline(p0: Cell, p1: Cell, rng: np.random.Generator, wobble: bool) -> List[Cell]:
    x, y = p0
    out = [(x, y)]
    horiz_first = bool(rng.integers(0, 2))
    while (x, y) != p1:
        dx, dy = int(np.sign(p1[0] - x)), int(np.sign(p1[1] - y))
        if wobble and dx and dy and rng.random() < 0.5:
            move_x = bool(rng.integers(0, 2))
        elif dx and dy:
            move_x = horiz_first
        else:
            move_x = bool(dx)
        if move_x and dx:
            x += dx
        elif dy:
            y += dy
        else:
            x += dx
        out.append((x, y))
    return out


def _assemble(w: int, d: int, rooms: List[Room], edges: Sequence[Tuple[int, int]], rng: np.random.Generator,
              corridor_width: int, organic: bool, tier_range: int, seed: int, params: Dict[str, object]) -> DungeonPlan:
    grid = PlanGrid.empty(w, d)
    adj: Dict[int, List[int]] = {r.id: [] for r in rooms}
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    # 部屋の段（グラフ上で ±1 のランダムウォーク）
    tiers: Dict[int, int] = {rooms[0].id: int(rng.integers(0, tier_range + 1))}
    q = deque([rooms[0].id])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in tiers:
                tiers[v] = int(np.clip(tiers[u] + rng.integers(-2, 3), 0, tier_range))
                q.append(v)
    for r in rooms:
        r.tier = tiers[r.id]
        grid.floor[r.x0:r.x1, r.y0:r.y1] = True
        grid.tier[r.x0:r.x1, r.y0:r.y1] = r.tier
        grid.room_id[r.x0:r.x1, r.y0:r.y1] = r.id
    by_id = {r.id: r for r in rooms}
    portals: List[Portal] = []
    for a, b in edges:
        ra, rb = by_id[a], by_id[b]
        line = _centerline(ra.center, rb.center, rng, organic)
        n = max(1, len(line) - 1)
        for i, (x, y) in enumerate(line):
            t = int(round(ra.tier + (rb.tier - ra.tier) * i / n))
            _brush(grid, x, y, corridor_width, t)
        portals.append(Portal(a, b, corridor_width, line))
    enforce_slope(grid)
    # 入口/出口: グラフ距離が最大の部屋対（二段 BFS）
    def far(src: int) -> Tuple[int, Dict[int, int]]:
        dist = {src: 0}
        qq = deque([src])
        while qq:
            u = qq.popleft()
            for v in adj[u]:
                if v not in dist:
                    dist[v] = dist[u] + 1
                    qq.append(v)
        return max(dist, key=lambda k: (dist[k], -k)), dist
    ent, _ = far(rooms[0].id)
    ext, _ = far(ent)
    return DungeonPlan(grid, rooms, portals, ent, ext, seed, params)


def _place_rooms(w: int, d: int, rng: np.random.Generator, n: int, size: Tuple[int, int]) -> List[Room]:
    rooms: List[Room] = []
    for _ in range(n * 60):
        if len(rooms) >= n:
            break
        rw, rh = int(rng.integers(size[0], size[1] + 1)), int(rng.integers(size[0], size[1] + 1))
        if rw + 4 >= w or rh + 4 >= d:
            continue
        x0, y0 = int(rng.integers(2, w - rw - 2)), int(rng.integers(2, d - rh - 2))
        cand = Room(len(rooms), x0, y0, x0 + rw, y0 + rh)
        if all(cand.x0 - 3 >= o.x1 or o.x0 - 3 >= cand.x1 or cand.y0 - 3 >= o.y1 or o.y0 - 3 >= cand.y1 for o in rooms):
            rooms.append(cand)
    return rooms


def _mst_edges(rooms: List[Room]) -> List[Tuple[int, int]]:
    cs = [r.center for r in rooms]
    in_tree = {0}
    edges: List[Tuple[int, int]] = []
    while len(in_tree) < len(rooms):
        best = None
        for i in in_tree:
            for j in range(len(rooms)):
                if j in in_tree:
                    continue
                dd = math.dist(cs[i], cs[j])
                if best is None or dd < best[0]:
                    best = (dd, i, j)
        in_tree.add(best[2])
        edges.append((best[1], best[2]))
    return edges


def _loop_edges(rooms: List[Room], tree: List[Tuple[int, int]], count: int, rng: np.random.Generator) -> List[Tuple[int, int]]:
    have = {frozenset(e) for e in tree}
    cs = [r.center for r in rooms]
    cands = sorted(((math.dist(cs[i], cs[j]), i, j) for i in range(len(rooms)) for j in range(i + 1, len(rooms))
                    if frozenset((i, j)) not in have))
    pool = cands[: max(count * 3, count)]
    pick = rng.permutation(len(pool))[:count] if pool else []
    return [(pool[k][1], pool[k][2]) for k in sorted(pick)]


# ---------------------------------------------------------------- 生成器

def generate_graph_guided(w: int, d: int, seed: int = 0, n_rooms: Optional[int] = None, loop_ratio: float = 0.25,
                          corridor_width: int = 1, organic: bool = True, tier_range: int = 3,
                          room_size: Tuple[int, int] = (4, 9)) -> DungeonPlan:
    """部屋配置 → MST + ループ辺 → 通路。自然洞窟・地下迷宮向け（グラフ誘導）。"""
    rng = np.random.default_rng(seed)
    n = n_rooms or int(np.clip(w * d // 150, 5, 30))
    rooms = _place_rooms(w, d, rng, n, room_size)
    tree = _mst_edges(rooms)
    edges = tree + _loop_edges(rooms, tree, int(round(loop_ratio * len(rooms))), rng)
    return _assemble(w, d, rooms, edges, rng, corridor_width, organic, tier_range, seed,
                     {"gen": "graph_guided", "loop_ratio": loop_ratio, "corridor_width": corridor_width})


def generate_bsp(w: int, d: int, seed: int = 0, min_room: int = 5, max_room: int = 12, corridor_width: int = 1,
                 loop_ratio: float = 0.0, tier_range: int = 2) -> DungeonPlan:
    """BSP 分割 → 葉ごとに部屋 → 兄弟間を接続。人工的な迷宮・城内向け。"""
    rng = np.random.default_rng(seed)
    leaves: List[Tuple[int, int, int, int]] = []
    pairs: List[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]] = []
    min_leaf = min_room + 4

    def split(x0, y0, x1, y1):
        wd, hd = x1 - x0, y1 - y0
        can_x, can_y = wd >= 2 * min_leaf, hd >= 2 * min_leaf
        if not (can_x or can_y) or (wd <= max_room + 6 and hd <= max_room + 6 and rng.random() < 0.3):
            leaves.append((x0, y0, x1, y1))
            return (x0, y0, x1, y1)
        vertical = can_x and (wd >= hd or not can_y)
        if vertical:
            c = int(rng.integers(x0 + min_leaf, x1 - min_leaf + 1))
            a, b = split(x0, y0, c, y1), split(c, y0, x1, y1)
        else:
            c = int(rng.integers(y0 + min_leaf, y1 - min_leaf + 1))
            a, b = split(x0, y0, x1, c), split(x0, c, x1, y1)
        pairs.append((a, b))
        return (x0, y0, x1, y1)

    split(1, 1, w - 1, d - 1)
    rooms: List[Room] = []
    for lf in leaves:
        x0, y0, x1, y1 = lf
        rw = int(rng.integers(min_room, min(max_room, x1 - x0 - 2) + 1))
        rh = int(rng.integers(min_room, min(max_room, y1 - y0 - 2) + 1))
        rx = int(rng.integers(x0 + 1, x1 - rw))
        ry = int(rng.integers(y0 + 1, y1 - rh))
        rooms.append(Room(len(rooms), rx, ry, rx + rw, ry + rh))
    edges: List[Tuple[int, int]] = []
    # 兄弟の部分木に含まれる部屋のうち、最近接の部屋対どうしを接続（木になる）
    for a, b in pairs:
        ga = [r.id for r in rooms if a[0] <= r.x0 and r.x1 <= a[2] and a[1] <= r.y0 and r.y1 <= a[3]]
        gb = [r.id for r in rooms if b[0] <= r.x0 and r.x1 <= b[2] and b[1] <= r.y0 and r.y1 <= b[3]]
        best = min(((math.dist(rooms[i].center, rooms[j].center), i, j) for i in ga for j in gb), default=None)
        if best:
            edges.append((best[1], best[2]))
    edges += _loop_edges(rooms, edges, int(round(loop_ratio * len(rooms))), rng)
    return _assemble(w, d, rooms, edges, rng, corridor_width, False, tier_range, seed,
                     {"gen": "bsp", "loop_ratio": loop_ratio, "corridor_width": corridor_width})


# ---------------------------------------------------------------- 階段（段差の実現規則）

STAIR_DIRS = {(0, 1): 0, (1, 0): 90, (0, -1): 180, (-1, 0): 270}   # 高端の向き -> rotY


def stair_map(plan: "DungeonPlan") -> Dict[Tuple[int, int], int]:
    g = plan.grid
    W, D = g.floor.shape
    out: Dict[Tuple[int, int], int] = {}
    for x in range(W):
        for y in range(D):
            if not g.floor[x, y]:
                continue
            t = int(g.tier[x, y])
            for (dx, dy), rot in STAIR_DIRS.items():
                hx, hy, ox, oy = x + dx, y + dy, x - dx, y - dy
                if not (0 <= hx < W and 0 <= hy < D and 0 <= ox < W and 0 <= oy < D):
                    continue
                if g.floor[hx, hy] and int(g.tier[hx, hy]) == t + 1 and g.floor[ox, oy] and int(g.tier[ox, oy]) in (t - 1, t):
                    out[(x, y)] = rot
                    break
    return out
