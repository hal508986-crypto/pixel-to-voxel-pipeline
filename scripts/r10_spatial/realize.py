"""計画 → 既存洞窟タイル(24 vox/tile)による実寸展開と、nav 解像度での再評価。

実寸の占有は GLB ではなく、既存のタイル builder (procedural_cave_tiles) の占有配列から合成する。
座標・回転は実測で確定した規約に従う（S03 の実機レンダー照合）:
  - タイル vox の y は シーン -Z、vox の z は上。内部 iy = 23 - y（内部 Y = シーン Z 増加方向）
  - rotY は右手系 Y 軸回りの標準回転 (X' = X cos + Z sin, Z' = -X sin + Z cos)
  - 床タイルの Y=0 は vox z=12 の境界。tier t の床タイル下端は volume z = 12 t vox（高さ基準面を 1 段下げる）
  - 階段タイルは rotY=0 で高端が +Z。インスタンス高さは (low_t+1)*0.5
  - 小物は床上面に接地（base z=0 が床上面）
nav 層へは、各タイルを回転後に 3 vox(=0.125 m) ブロックで any-solid 縮約してから配置する。
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .plan import DungeonPlan
from .plan_eval import predict_reach
from .traversability import analyze
from .units import AgentProfile, NAV_CELL_M, TILE_VOX
from .volume import TerrainVolume

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # scripts/ を import 可能にする

NAV_PER_TILE = 8                 # 24 vox / 3
VOX_PER_NAV = TILE_VOX // NAV_PER_TILE
TIER_VOX = 12                    # 1 段 = 0.5 m
_TILE_CACHE: Dict[str, np.ndarray] = {}

BLOCKERS = ("cave_blocker_pillar", "cave_blocker_rubble", "cave_blocker_crystal_wall", "cave_blocker_stalagmite")
DECOS = ("cave_brazier", "cave_torch_stand", "cave_crystal_small", "cave_mushrooms", "cave_supply_stash")
HAZARD_TILE = "cave_water_pool"


def tile_voxels(name: str) -> np.ndarray:
    """既存 builder の占有（bool, vox の (x,y,z)）。"""
    if name not in _TILE_CACHE:
        from procedural_cave_tiles import CAVE_ASSET_SPECS   # type: ignore
        for n, builder, _ in CAVE_ASSET_SPECS:
            if n == name:
                _TILE_CACHE[name] = builder() > 0
                break
        else:
            raise KeyError(name)
    return _TILE_CACHE[name]


def tile_internal(name: str) -> np.ndarray:
    """内部向き (iy = 23 - y) の占有。"""
    return np.ascontiguousarray(tile_voxels(name)[:, ::-1, :])


def rotate_internal(t: np.ndarray, rot_deg: int) -> np.ndarray:
    """rotY (90 度刻み) を内部配列へ適用。90°: (ix, iy) -> (iy, 23 - ix)。"""
    k = (int(rot_deg) // 90) % 4
    out = t
    for _ in range(k):
        n = np.zeros_like(out)
        ix, iy = np.meshgrid(np.arange(out.shape[0]), np.arange(out.shape[1]), indexing="ij")
        n[iy, out.shape[0] - 1 - ix, :] = out[ix, iy, :]
        out = n
    return out


def _to_nav(t: np.ndarray) -> np.ndarray:
    X, Y, Z = t.shape
    pz = (-Z) % VOX_PER_NAV
    t = np.pad(t, ((0, 0), (0, 0), (0, pz)))
    Z += pz
    return t.reshape(X // VOX_PER_NAV, VOX_PER_NAV, Y // VOX_PER_NAV, VOX_PER_NAV, Z // VOX_PER_NAV, VOX_PER_NAV).any(axis=(1, 3, 5))


@dataclass
class PropSpec:
    kind: str
    cx: int
    cy: int
    rot: int = 0
    protected: bool = False


@dataclass
class Instance:
    kind: str
    cx: int
    cy: int
    tier: int
    rot: int = 0
    base: str = "floor"          # floor | stairs | prop


@dataclass
class Realization:
    volume: TerrainVolume
    instances: List[Instance]
    props: List[PropSpec]
    hazards: List[Tuple[int, int]]
    stairs: Dict[Tuple[int, int], int]       # (cx,cy) -> rot
    stairs_enabled: bool = True


def nav_standing(plan: DungeonPlan, cx: int, cy: int) -> Tuple[int, int, int]:
    """タイル (cx,cy) 中心の nav セルと立つ高さ（平床の足元セル）。"""
    t = int(plan.grid.tier[cx, cy])
    return (cx * NAV_PER_TILE + NAV_PER_TILE // 2, cy * NAV_PER_TILE + NAV_PER_TILE // 2, (t + 1) * TIER_VOX // VOX_PER_NAV)


from .plan import STAIR_DIRS as _DIRS, stair_map as _stair_map   # noqa: E402


def realize(plan: DungeonPlan, seed: int = 0, stairs: bool = True, props: Optional[Sequence[PropSpec]] = None,
            hazards: Optional[Sequence[Tuple[int, int]]] = None) -> Realization:
    g = plan.grid
    W, D = g.floor.shape
    tmax = int(g.tier[g.floor].max()) if g.floor.any() else 0
    stair_cells = _stair_map(plan) if stairs else {}
    hz = list(hazards or [])
    pr = list(props or [])
    prop_h = 60 // VOX_PER_NAV + 2
    Zn = ((tmax + 2) * TIER_VOX) // VOX_PER_NAV + prop_h + 2
    occ = np.zeros((W * NAV_PER_TILE, D * NAV_PER_TILE, Zn), bool)
    haz = np.zeros_like(occ)
    insts: List[Instance] = []
    rng = np.random.default_rng(seed)

    def place(arr: np.ndarray, cx: int, cy: int, z0_vox: int, target: np.ndarray) -> None:
        nt = _to_nav(arr)
        x0, y0, z0 = cx * NAV_PER_TILE, cy * NAV_PER_TILE, z0_vox // VOX_PER_NAV
        sub = target[x0:x0 + NAV_PER_TILE, y0:y0 + NAV_PER_TILE, z0:z0 + nt.shape[2]]
        sub |= nt[:, :, :sub.shape[2]]

    hz_set = set(hz)
    for x in range(W):
        for y in range(D):
            if not g.floor[x, y]:
                continue
            t = int(g.tier[x, y])
            if (x, y) in hz_set:
                tile, base_z, kind, rot, role = HAZARD_TILE, TIER_VOX * t, HAZARD_TILE, 0, "floor"
            elif (x, y) in stair_cells:
                tile, rot = "cave_stairs_stone", stair_cells[(x, y)]
                base_z, kind, role = TIER_VOX * (t + 1), tile, "stairs"
            else:
                in_room = g.room_id[x, y] >= 0
                tile = "cave_floor_flagged" if in_room else ("cave_floor_moss" if rng.random() < 0.2 else "cave_floor_rock")
                base_z, kind, rot, role = TIER_VOX * t, tile, int(rng.integers(0, 4)) * 90 if tile != "cave_floor_flagged" else 0, "floor"
            arr = rotate_internal(tile_internal(tile), rot)
            # 床タイル下は固体（崖の skirt 相当）で埋める
            occ[x * NAV_PER_TILE:(x + 1) * NAV_PER_TILE, y * NAV_PER_TILE:(y + 1) * NAV_PER_TILE, :base_z // VOX_PER_NAV] = True
            place(arr, x, y, base_z, occ)
            if (x, y) in hz_set:
                tmp = np.zeros_like(occ)
                place(arr, x, y, base_z, tmp)
                tmp[x * NAV_PER_TILE:(x + 1) * NAV_PER_TILE, y * NAV_PER_TILE:(y + 1) * NAV_PER_TILE, :base_z // VOX_PER_NAV] = True
                haz |= tmp
            insts.append(Instance(kind, x, y, t, rot, role))
    for p in pr:
        t = int(g.tier[p.cx, p.cy])
        arr = rotate_internal(tile_internal(p.kind), p.rot)
        place(arr, p.cx, p.cy, TIER_VOX * (t + 1), occ)
        insts.append(Instance(p.kind, p.cx, p.cy, t, p.rot, "prop"))
    vol = TerrainVolume(occ, NAV_CELL_M, (-0.5, -0.5, -0.5), None, haz if haz.any() else None,
                        {"source": "r10_spatial.realize", "tile_vox": TILE_VOX})
    return Realization(vol, insts, pr, hz, stair_cells, stairs)


# ---------------------------------------------------------------- 比較・修復・出力

def _nav(real: Realization, plan: DungeonPlan, agent: AgentProfile):
    s = nav_standing(plan, *plan.room(plan.entrance).center)
    return analyze(real.volume, agent.to_cells(NAV_CELL_M), [s])


def compare_plan_nav(plan: DungeonPlan, real: Realization, agent: AgentProfile) -> Dict[str, object]:
    """計画層の到達予測と nav 実測（部屋中心の到達）を照合する。"""
    pr = predict_reach(plan, agent)
    res = _nav(real, plan, agent)
    nav_rooms = {r.id for r in plan.rooms if res.reachable(nav_standing(plan, *r.center))}
    ex = nav_standing(plan, *plan.room(plan.exit).center)
    nav_ex = bool(res.start_ok and res.reachable(ex))
    plan_rooms = set(pr.rooms_reached)
    return {
        "agent": agent.name,
        "plan_entrance_to_exit": pr.entrance_to_exit,
        "nav_entrance_to_exit": nav_ex,
        "plan_rooms": sorted(plan_rooms),
        "nav_rooms": sorted(nav_rooms),
        "agree": pr.entrance_to_exit == nav_ex and plan_rooms == nav_rooms,
        "plan_only_rooms": sorted(plan_rooms - nav_rooms),
        "nav_only_rooms": sorted(nav_rooms - plan_rooms),
        "nav_nodes": res.graph.n_nodes,
    }


@dataclass
class PropRepair:
    success: bool
    reason: str
    removed: List[PropSpec]
    realization: Realization


def _plan_path(plan: DungeonPlan, agent: AgentProfile) -> List[Tuple[int, int]]:
    r = predict_reach(plan, agent)
    e = plan.room(plan.exit).center
    if not r.entrance_to_exit:
        return []
    path = [e]
    while int(r.dist[path[-1]]) > 0:
        x, y = path[-1]
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < r.dist.shape[0] and 0 <= ny < r.dist.shape[1] and r.dist[nx, ny] == r.dist[x, y] - 1:
                path.append((nx, ny))
                break
    return path[::-1]


def repair_props(plan: DungeonPlan, real: Realization, agent: AgentProfile, seed: int = 0,
                 max_iter: int = 4) -> PropRepair:
    """装飾後の再評価で入口→出口が不通なら、計画経路上の遮蔽プロップを撤去する。地形・タイルは変更しない。"""
    cur = real
    removed: List[PropSpec] = []
    for _ in range(max_iter):
        res = _nav(cur, plan, agent)
        ex = nav_standing(plan, *plan.room(plan.exit).center)
        if res.start_ok and res.reachable(ex):
            return PropRepair(True, "ok" if removed else "no_change_needed", removed, cur)
        path = set(_plan_path(plan, agent))
        cand = [p for p in cur.props if p.kind in BLOCKERS and (p.cx, p.cy) in path]
        free = [p for p in cand if not p.protected]
        if not cand:
            return PropRepair(False, "no_removable_prop_on_path", removed, cur)
        if not free:
            return PropRepair(False, "protected_blocks_path", removed, cur)
        keep = [p for p in cur.props if p not in free]
        removed += free
        cur = realize(plan, seed, cur.stairs_enabled, keep, cur.hazards)
    res = _nav(cur, plan, agent)
    ok = bool(res.start_ok and res.reachable(nav_standing(plan, *plan.room(plan.exit).center)))
    return PropRepair(ok, "ok" if ok else "not_converged", removed, cur)


def scene_lines(real: Realization, glb_dir: str) -> List[str]:
    """quarter_viewer --scene 用の行（glb x y z rotY scale outline clip anim_frac）。"""
    out = []
    for i in real.instances:
        if i.base == "stairs":
            y = (i.tier + 1) * 0.5
        else:
            y = i.tier * 0.5
        out.append(f"{glb_dir}/{i.kind}.glb {float(i.cx):.3f} {y:.3f} {float(i.cy):.3f} {float(i.rot):.1f} 1.000 0 0 0.000")
    return out
