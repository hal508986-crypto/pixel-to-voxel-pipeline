"""計画層の局所修復。変更マスク・保護領域・変更量予算つきで、失敗は理由つきで返す（収束を宣言しない）。

修復は「床の追加（掘削）」のみ。既存の床と保護セルは変更しない。実寸側では地形/タイルを編集せず
プロップ撤去を優先する（S03）。
"""
from __future__ import annotations

import heapq
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from .plan import DungeonPlan, enforce_slope
from .plan_eval import capable_rooms, max_step_tiers, passable_mask, predict_reach, required_width_cells
from .units import AgentProfile


@dataclass
class RepairReport:
    success: bool
    reason: str
    changed_cells: int
    changed_ratio: float
    changed_mask: np.ndarray
    actions: List[str] = field(default_factory=list)
    passes: int = 0
    elapsed_ms: float = 0.0


def _ok(plan: DungeonPlan, agent: AgentProfile) -> bool:
    r = predict_reach(plan, agent)
    return r.entrance_to_exit and r.all_rooms_connected


def _find_path(plan: DungeonPlan, agent: AgentProfile, protected: Optional[np.ndarray], tier_max: int):
    """到達済み領域から未到達の対応可能な部屋へ。状態=(x,y,tier)。"""
    g = plan.grid
    W, D = g.floor.shape
    k = required_width_cells(agent)
    step = max_step_tiers(agent)
    pas = passable_mask(g.floor, k)
    reach = predict_reach(plan, agent)
    targets = {rid: plan.room(rid) for rid in reach.capable_rooms - reach.rooms_reached}
    if plan.exit in reach.capable_rooms and not reach.entrance_to_exit:
        targets.setdefault(plan.exit, plan.room(plan.exit))
    if not targets:
        return None, "nothing_to_connect"
    tgt_room = np.full((W, D), -1, np.int32)
    for rid, r in targets.items():
        tgt_room[r.x0:r.x1, r.y0:r.y1] = rid
    heap: List[tuple] = []
    best = {}
    parent = {}
    for x, y in zip(*np.nonzero(reach.mask)):
        st = (int(x), int(y), int(g.tier[x, y]))
        best[st] = 0.0
        heapq.heappush(heap, (0.0, st))
    if not heap:
        return None, "no_start"
    while heap:
        c, st = heapq.heappop(heap)
        if c > best.get(st, 1e18):
            continue
        x, y, t = st
        if tgt_room[x, y] >= 0 and g.floor[x, y] and pas[x, y]:
            path = [st]
            while path[-1] in parent:
                path.append(parent[path[-1]])
            return path[::-1], "ok"
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if not (1 <= nx < W - 1 and 1 <= ny < D - 1):
                continue
            if g.floor[nx, ny]:
                nt = int(g.tier[nx, ny])
                if abs(nt - t) > max(1, step) and abs(nt - t) > 1:
                    continue
                if abs(nt - t) > 1:
                    continue
                cost = 0.2 if pas[nx, ny] else 1.0
                ns = (nx, ny, nt)
            else:
                if protected is not None and protected[nx, ny]:
                    continue
                cost = 3.0
                for nt in (t, t - 1, t + 1):
                    if 0 <= nt <= tier_max:
                        ns = (nx, ny, nt)
                        nc = c + cost + (0.3 if nt != t else 0.0)
                        if nc < best.get(ns, 1e18):
                            best[ns] = nc
                            parent[ns] = st
                            heapq.heappush(heap, (nc, ns))
                continue
            nc = c + cost
            if nc < best.get(ns, 1e18):
                best[ns] = nc
                parent[ns] = st
                heapq.heappush(heap, (nc, ns))
    return None, ("protected_blocks_path" if protected is not None and protected.any() else "no_path")


def _carve(plan: DungeonPlan, path, k: int, protected: Optional[np.ndarray]) -> None:
    g = plan.grid
    W, D = g.floor.shape
    lo = -(k // 2)
    for x, y, t in path:
        for dx in range(lo, lo + k):
            for dy in range(lo, lo + k):
                xx, yy = x + dx, y + dy
                if not (1 <= xx < W - 1 and 1 <= yy < D - 1) or g.floor[xx, yy]:
                    continue
                if protected is not None and protected[xx, yy]:
                    continue
                # 隣接する既存の床との段差が 1 を超える場所は掘らない
                conflict = False
                for ax, ay in ((xx + 1, yy), (xx - 1, yy), (xx, yy + 1), (xx, yy - 1)):
                    if 0 <= ax < W and 0 <= ay < D and g.floor[ax, ay] and abs(int(g.tier[ax, ay]) - t) > 1:
                        conflict = True
                if not conflict:
                    g.floor[xx, yy] = True
                    g.tier[xx, yy] = t


def repair_plan(plan: DungeonPlan, agent: AgentProfile, budget_cells: int = 400,
                protected: Optional[np.ndarray] = None, max_passes: Optional[int] = None) -> RepairReport:
    t0 = time.perf_counter()
    g = plan.grid
    snap = (g.floor.copy(), g.tier.copy(), g.room_id.copy())
    k = required_width_cells(agent)
    tier_max = int(g.tier.max()) + 2 if g.floor.any() else 4
    actions: List[str] = []

    def rollback(reason: str, passes: int) -> RepairReport:
        g.floor[...], g.tier[...], g.room_id[...] = snap
        return RepairReport(False, reason, 0, 0.0, np.zeros_like(g.floor), actions, passes,
                            (time.perf_counter() - t0) * 1000)

    def changed_mask() -> np.ndarray:
        return (g.floor != snap[0]) | (g.tier != snap[1])

    passes = 0
    max_passes = max_passes or len(plan.rooms) + 4
    last_reached = -1
    while not _ok(plan, agent):
        if passes >= max_passes:
            return rollback("not_converged", passes)
        cur = predict_reach(plan, agent).reached_cells
        if cur <= last_reached:
            return rollback("no_progress", passes)      # 掘っても到達が増えない（段差衝突など）
        last_reached = cur
        passes += 1
        path, why = _find_path(plan, agent, protected, tier_max)
        if path is None:
            return rollback(why, passes)
        _carve(plan, path, k, protected)
        actions.append(f"carve_path(len={len(path)},width={k})")
        if int(changed_mask().sum()) > budget_cells:
            return rollback("budget_exceeded", passes)
    m = changed_mask()
    n = int(m.sum())
    return RepairReport(True, "ok" if n else "no_change_needed", n, n / m.size, m, actions, passes,
                        (time.perf_counter() - t0) * 1000)
