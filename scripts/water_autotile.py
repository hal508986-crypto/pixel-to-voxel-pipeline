"""水辺タイル v2 のオートタイル: 辺の種類と、陸/水の頂点・川の辺からのタイル選び。

辺の種類（ワールドの向きで見た 1 辺）:
  "L11"  陸だけ（草原 v2・川の閉じた辺・湖岸の陸側）
  "L00"  湖の水だけ
  "L01" / "L10"  半分が湖の水。数字は辺の両端の頂点（1 = 陸, 0 = 水）で、N/S 辺は西→東、E/W 辺は南→北の順
  "R"    川が開いている辺

同じ種類の辺どうしなら、どのタイル・どの yaw の組み合わせでも水域・高さ・色がマス境界でつながる
（tests/test_water_autotile.py が全組み合わせを確かめる）。種類が違う辺（川と湖、川と陸など）は合わせられない。

座標: layout[ty][tx]、ty は北が大きい（build_srpg_water_v2.assemble と同じ）。頂点 land[vx, vy] は (MAP_W+1)x(MAP_H+1)。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from procedural_water_tiles import RIVER_EDGES, SHORE_SDF, _hash

SIDES = ("N", "E", "S", "W")
OPP = {"N": "S", "S": "N", "E": "W", "W": "E"}
STEP = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}
# yaw +90: N→W, W→S, S→E, E→N（build_srpg_lakeside_20x20.py の規約）
EDGE_ROT = {"N": "W", "W": "S", "S": "E", "E": "N"}
SHORE_BASE = {"straight": (1, 1, 0, 0), "inner": (1, 1, 0, 1), "outer": (1, 0, 0, 0), "saddle": (1, 0, 1, 0)}
GRASS_ASSET = {"a": "tile_grass_plain_v2", "b": "tile_grass_plain_v2b", "c": "tile_grass_plain_v2c",
               "flowers": "tile_grass_flowers_v2"}
LAKE_FILL = {"deep": "lake_water_deep_v2", "lily": "lake_water_lily_v2", "reeds": "lake_water_reeds_v2"}

Key = Tuple[str, int]   # ("shore:inner", k)。k は yaw / 90


class EdgeMismatch(ValueError):
    """合わない辺どうしが隣り合っている（例: 川の開いた辺が湖・陸に向いている）。"""


def rot_corners(c: Tuple[int, int, int, int], k: int) -> Tuple[int, int, int, int]:
    nw, ne, se, sw = c
    for _ in range(k % 4):
        nw, ne, se, sw = ne, se, sw, nw
    return (nw, ne, se, sw)


def rot_edges(edges: Iterable[str], k: int) -> Set[str]:
    cur = set(edges)
    for _ in range(k % 4):
        cur = {EDGE_ROT[e] for e in cur}
    return cur


def pick_shore(corners) -> Tuple[str, int]:
    for kind, base in SHORE_BASE.items():
        for k in range(4):
            if rot_corners(base, k) == tuple(corners):
                return kind, k
    raise ValueError(corners)


def pick_river(edges: Iterable[str]) -> Tuple[str, int]:
    edges = set(edges)
    for kind, base in RIVER_EDGES.items():
        for k in range(4):
            if rot_edges(base, k) == edges:
                return kind, k
    raise ValueError(edges)


def sides(key: str, k: int) -> Dict[str, str]:
    """置いたタイルの各辺の種類（ワールドの向き）。"""
    kind, _, sub = key.partition(":")
    if kind == "river":
        open_ = rot_edges(RIVER_EDGES[sub], k)
        return {s: ("R" if s in open_ else "L11") for s in SIDES}
    if kind == "grass":
        c = (1, 1, 1, 1)
    elif kind in LAKE_FILL:
        c = (0, 0, 0, 0)
    elif kind == "shore":
        c = rot_corners(SHORE_BASE[sub], k)
    else:
        raise KeyError(key)
    nw, ne, se, sw = c
    return {"N": f"L{nw}{ne}", "S": f"L{sw}{se}", "W": f"L{sw}{nw}", "E": f"L{se}{ne}"}


def asset_id(key: str, k: int) -> str:
    """書き出すアセット ID。草原 v2 は yaw 0 でしか置かない（k は 0 であること）。"""
    kind, _, sub = key.partition(":")
    if kind == "grass":
        if k % 4:
            raise ValueError("grass v2 tiles are placed with yaw 0 only; rotating them breaks the grass pattern")
        return GRASS_ASSET[sub]
    r = (k % 4) * 90
    if kind in LAKE_FILL:
        return f"{LAKE_FILL[kind]}_r{r}"
    if kind == "shore":
        return f"lake_water_shore_{sub}_v2_r{r}"
    return f"river_{sub}_v2_r{r}"


def all_keys() -> List[Key]:
    """置けるタイルと yaw の全組み合わせ。"""
    out: List[Key] = [(f"grass:{g}", 0) for g in GRASS_ASSET]
    out += [(name, k) for name in LAKE_FILL for k in range(4)]
    out += [(f"shore:{s}", k) for s in SHORE_SDF for k in range(4)]
    out += [(f"river:{r}", k) for r in RIVER_EDGES for k in range(4)]
    return out


def edge_table() -> Dict[str, Dict[str, object]]:
    """アセット ID → {yaw, sides}。エンジン側のオートタイルにそのまま渡せる表。"""
    out: Dict[str, Dict[str, object]] = {}
    for key, k in all_keys():
        out[asset_id(key, k)] = {"yaw_deg": k * 90, "sides": sides(key, k)}
    return out


def check(layout: Sequence[Sequence[Key]]) -> List[str]:
    """隣り合う辺の種類が合わない箇所（空なら破綻なし）。"""
    problems = []
    mh, mw = len(layout), len(layout[0])
    for ty in range(mh):
        for tx in range(mw):
            a = sides(*layout[ty][tx])
            for s in ("E", "N"):
                nx, ny = tx + STEP[s][0], ty + STEP[s][1]
                if nx >= mw or ny >= mh:
                    continue
                b = sides(*layout[ny][nx])
                if a[s] != b[OPP[s]]:
                    problems.append(f"({tx},{ty}) {s} {a[s]} | ({nx},{ny}) {OPP[s]} {b[OPP[s]]}")
    return problems


def resolve(land, rivers: Mapping[Tuple[int, int], Iterable[str]] | None = None, seed: int = 0,
            grass: Sequence[str] = ("a", "b", "c", "a", "flowers", "c", "b"),
            lake_mix: Tuple[float, float] = (0.12, 0.10)) -> List[List[Key]]:
    """陸/水の頂点（1 = 陸）と川の開いた辺から、各マスのタイルと yaw を選ぶ。

    - 川のマスは 4 頂点とも陸であること。開いた辺の先が地図の外でなければ、隣も同じ辺を開いていること。
    - 湖の内側は深水を基本に、睡蓮・葦を lake_mix の割合で混ぜ、yaw も散らす（湖面はワールドの向きなので模様は崩れない）。
    - 草原は yaw 0 で grass の順に回す。
    合わないときは EdgeMismatch。
    """
    rivers = {tuple(c): set(e) for c, e in (rivers or {}).items() if e}
    mw, mh = len(land) - 1, len(land[0]) - 1
    errors = []
    for (tx, ty), edges in rivers.items():
        if not (0 <= tx < mw and 0 <= ty < mh):
            errors.append(f"river cell ({tx},{ty}) is outside the map")
            continue
        if land[tx][ty] + land[tx + 1][ty] + land[tx][ty + 1] + land[tx + 1][ty + 1] != 4:
            errors.append(f"river cell ({tx},{ty}) touches lake water (no river mouth tile yet)")
        for e in edges:
            nx, ny = tx + STEP[e][0], ty + STEP[e][1]
            if 0 <= nx < mw and 0 <= ny < mh and OPP[e] not in rivers.get((nx, ny), set()):
                errors.append(f"river cell ({tx},{ty}) opens {e} but ({nx},{ny}) does not open {OPP[e]}")
    if errors:
        raise EdgeMismatch("; ".join(errors))
    out: List[List[Key]] = []
    for ty in range(mh):
        row: List[Key] = []
        for tx in range(mw):
            if (tx, ty) in rivers:
                kind, k = pick_river(rivers[(tx, ty)])
                row.append((f"river:{kind}", k))
                continue
            c = (land[tx][ty + 1], land[tx + 1][ty + 1], land[tx + 1][ty], land[tx][ty])
            if sum(c) == 4:
                row.append((f"grass:{grass[(tx * 3 + ty * 5) % len(grass)]}", 0))
            elif sum(c) == 0:
                h = _hash(tx, ty, 91, seed)
                name = "lily" if h < lake_mix[0] else "reeds" if h < lake_mix[0] + lake_mix[1] else "deep"
                row.append((name, int(_hash(tx, ty, 92, seed) * 4) % 4))
            else:
                kind, k = pick_shore(c)
                row.append((f"shore:{kind}", k))
        out.append(row)
    return out


def random_layout(mw: int, mh: int, seed: int, water: float = 0.45, river_p: float = 0.45) -> List[List[Key]]:
    """試し用のランダム配置: 頂点ごとに陸/水を振り、全頂点が陸のマスに川網を張って resolve する。"""
    import numpy as np

    rng = np.random.default_rng(seed)
    land = (rng.random((mw + 1, mh + 1)) > water).astype(int)
    cells = {(x, y) for x in range(mw) for y in range(mh)
             if land[x, y] + land[x + 1, y] + land[x, y + 1] + land[x + 1, y + 1] == 4}
    rivers: Dict[Tuple[int, int], Set[str]] = {c: set() for c in cells}
    for c in sorted(cells):
        for d in ("N", "E"):
            n = (c[0] + STEP[d][0], c[1] + STEP[d][1])
            if n in cells and rng.random() < river_p:
                rivers[c].add(d)
                rivers[n].add(OPP[d])
    return resolve(land, rivers, seed=seed)
