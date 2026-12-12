"""計画層（1 タイル）での到達予測と指標。最終地形の通行は保証しない（S03 で nav 層と照合する）。"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import numpy as np

from .plan import STAIR_DIRS, DungeonPlan, stair_map
from .units import AgentProfile, STEP_M, TILE_M

CALIBRATION_SEEDS = tuple(range(100, 120))     # 閾値・パラメータの校正に使う
EVAL_SEEDS = tuple(range(1000, 1040))          # 校正に使わない独立評価

_EPS = 1e-9


def required_width_cells(agent: AgentProfile) -> int:
    return max(1, int(math.ceil(2 * agent.radius_m / TILE_M - _EPS)))


def max_step_tiers(agent: AgentProfile) -> int:
    return int(math.floor(agent.max_step_up_m / STEP_M + _EPS))


def passable_mask(floor: np.ndarray, k: int) -> np.ndarray:
    """k×k の床ブロックのいずれかに含まれるセル（幅 k 以上で通れる）。"""
    if k <= 1:
        return floor.copy()
    W, D = floor.shape
    block = np.ones((W - k + 1, D - k + 1), bool)
    for dx in range(k):
        for dy in range(k):
            block &= floor[dx:dx + W - k + 1, dy:dy + D - k + 1]
    out = np.zeros_like(floor)
    for dx in range(k):
        for dy in range(k):
            out[dx:dx + W - k + 1, dy:dy + D - k + 1] |= block
    return out


@dataclass
class PlanReach:
    mask: np.ndarray
    dist: np.ndarray
    entrance_to_exit: bool
    all_rooms_connected: bool
    reached_cells: int
    rooms_reached: Set[int]
    capable_rooms: Set[int]


def capable_rooms(plan: DungeonPlan, agent: AgentProfile) -> Set[int]:
    k = required_width_cells(agent)
    return {r.id for r in plan.rooms if r.min_side >= k}


def predict_reach(plan: DungeonPlan, agent: AgentProfile, stairs: bool = True) -> PlanReach:
    g = plan.grid
    k = required_width_cells(agent)
    pas = passable_mask(g.floor, k)
    W, D = g.floor.shape
    step = max_step_tiers(agent)
    tier = g.tier.astype(int)
    dist = np.full((W, D), -1, dtype=np.int32)
    smap = stair_map(plan) if (stairs and step < 1) else {}
    s = plan.room(plan.entrance).center
    if pas[s]:
        dist[s] = 0
        q = deque([s])
        while q:
            x, y = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < W and 0 <= ny < D and pas[nx, ny] and dist[nx, ny] < 0):
                    continue
                dt = abs(tier[nx, ny] - tier[x, y])
                ok = dt <= step
                if not ok and dt == 1 and smap:           # 段差 1 は階段セル経由のみ（戦術規則）
                    lo, hi = ((x, y), (nx, ny)) if tier[x, y] < tier[nx, ny] else ((nx, ny), (x, y))
                    rot = smap.get(lo)
                    ok = rot is not None and (hi[0] - lo[0], hi[1] - lo[1]) in STAIR_DIRS and STAIR_DIRS[(hi[0] - lo[0], hi[1] - lo[1])] == rot
                if ok:
                    dist[nx, ny] = dist[x, y] + 1
                    q.append((nx, ny))
    mask = dist >= 0
    reached = {r.id for r in plan.rooms if mask[r.x0:r.x1, r.y0:r.y1].any()}
    cap = capable_rooms(plan, agent)
    ex = plan.room(plan.exit).center
    return PlanReach(mask, dist, bool(mask[ex]), cap <= reached, int(mask.sum()), reached, cap)


def plan_metrics(plan: DungeonPlan, agent: AgentProfile) -> Dict[str, Any]:
    r = predict_reach(plan, agent)
    pas = passable_mask(plan.grid.floor, required_width_cells(agent))
    s, e = plan.room(plan.entrance).center, plan.room(plan.exit).center
    d = int(r.dist[e]) if r.entrance_to_exit else None
    eu = math.dist(s, e)
    return {
        "agent": agent.name,
        "required_width_cells": required_width_cells(agent),
        "entrance_to_exit": r.entrance_to_exit,
        "all_rooms_connected": r.all_rooms_connected,
        "reached_ratio": float(r.reached_cells / max(1, int(pas.sum()))),
        "path_len_tiles": d,
        "detour": (d / eu) if (d is not None and eu > 0) else None,
        "rooms_reached": len(r.rooms_reached),
        "rooms_total": len(plan.rooms),
        "plazas": sum(1 for rid in r.rooms_reached if plan.room(rid).area >= 30),
        "min_portal_width": min((p.width for p in plan.portals), default=0),
    }


def evaluate_generator(gen, params: Dict[str, Any], seeds: Iterable[int], agent: AgentProfile, w: int, d: int,
                       budget_cells: int = 600) -> Dict[str, Any]:
    from .repair import repair_plan
    seeds = list(seeds)
    raw = rep = 0
    ratios: List[float] = []
    failures: List[Dict[str, Any]] = []
    for sd in seeds:
        plan = gen(w, d, seed=sd, **params)
        ok0 = predict_reach(plan, agent)
        good0 = ok0.entrance_to_exit and ok0.all_rooms_connected
        raw += good0
        if good0:
            rep += 1
            ratios.append(0.0)
            continue
        rr = repair_plan(plan, agent, budget_cells=budget_cells)
        ratios.append(rr.changed_ratio)
        if rr.success:
            rep += 1
        else:
            failures.append({"seed": sd, "reason": rr.reason})
    n = len(seeds)
    return {"n": n, "reach_raw": raw / n, "reach_repaired": rep / n,
            "mean_changed_ratio": float(np.mean(ratios)) if ratios else 0.0, "failures": failures}
