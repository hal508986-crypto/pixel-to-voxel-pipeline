"""水辺タイル v2 のオートタイル: 辺の種類と、陸/水の頂点・川の辺からのタイル選び。

辺の種類（ワールドの向きで見た 1 辺）:
  "L11"  陸だけ（草原 v2・川の閉じた辺・湖岸の陸側）
  "L00"  湖の水だけ
  "L01" / "L10"  半分が湖の水。数字は辺の両端の頂点（1 = 陸, 0 = 水）で、N/S 辺は西→東、E/W 辺は南→北の順
  "R"    川が開いている辺
  "H11"  高台（h1、1 段 = 0.5 m 上）の陸だけ（高台の草原・高台の川の閉じた辺・崖の上側）
  "C01" / "C10"  半分が高台の崖。数字は辺の両端の頂点（1 = 高台, 0 = 低い陸）で、並びは L01 と同じ
  "RH"   高台の川が開いている辺

頂点の値: 0 = 湖, 1 = 低い陸（h0）, 2 = 高台（h1）。湖と高台は同じマスに入れない（湖に落ちる崖のタイルはない）。
川のマス: 全部 1 なら川、全部 2 なら高台の川、崖の直線を高い側から低い側へまっすぐ横切るなら滝、
湖岸の直線に陸の側から入るなら河口（そこで川は終わる）。

同じ種類の辺どうしなら、どのタイル・どの yaw の組み合わせでも水域・高さ・色がマス境界でつながる
（tests/test_water_autotile.py が全組み合わせを確かめる）。種類が違う辺（川と湖、川と陸など）は合わせられない。

座標: layout[ty][tx]、ty は北が大きい（build_srpg_water_v2.assemble と同じ）。頂点 land[vx, vy] は (MAP_W+1)x(MAP_H+1)。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from procedural_water_tiles import CLIFF_KINDS, PLATEAU_ASSET, RIVER_EDGES, SHORE_SDF, _hash

SIDES = ("N", "E", "S", "W")
OPP = {"N": "S", "S": "N", "E": "W", "W": "E"}
STEP = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}
# yaw +90: N→W, W→S, S→E, E→N（build_srpg_lakeside_20x20.py の規約）
EDGE_ROT = {"N": "W", "W": "S", "S": "E", "E": "N"}
SHORE_BASE = {"straight": (1, 1, 0, 0), "inner": (1, 1, 0, 1), "outer": (1, 0, 0, 0), "saddle": (1, 0, 1, 0)}
GRASS_ASSET = {"a": "tile_grass_plain_v2", "b": "tile_grass_plain_v2b", "c": "tile_grass_plain_v2c",
               "flowers": "tile_grass_flowers_v2"}
LAKE_FILL = {"deep": "lake_water_deep_v2", "lily": "lake_water_lily_v2", "reeds": "lake_water_reeds_v2"}

PLATEAU_CYCLE = ("a", "b", "c", "a", "flowers", "c", "b")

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
    if kind in ("river", "riverh"):
        open_ = rot_edges(RIVER_EDGES[sub], k)
        lvl = "RH" if kind == "riverh" else "R"
        return {s: (lvl if s in open_ else ("H11" if kind == "riverh" else "L11")) for s in SIDES}
    if kind == "plateau":
        return {s: "H11" for s in SIDES}
    if kind in ("cliff", "waterfall"):
        nw, ne, se, sw = rot_corners(SHORE_BASE["straight" if kind == "waterfall" else sub], k)
        name = lambda a, b: "H11" if a and b else "L11" if not (a or b) else f"C{a}{b}"
        out = {"N": name(nw, ne), "S": name(sw, se), "W": name(sw, nw), "E": name(se, ne)}
        if kind == "waterfall":
            hi, = rot_edges(("N",), k)
            lo, = rot_edges(("S",), k)
            out[hi], out[lo] = "RH", "R"
        return out
    if kind == "mouth":
        nw, ne, se, sw = rot_corners(SHORE_BASE["straight"], k)
        out = {"N": f"L{nw}{ne}", "S": f"L{sw}{se}", "W": f"L{sw}{nw}", "E": f"L{se}{ne}"}
        up, = rot_edges(("N",), k)
        out[up] = "R"
        return out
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
    if kind in ("grass", "plateau"):
        if k % 4:
            raise ValueError("grass v2 tiles are placed with yaw 0 only; rotating them breaks the grass pattern")
        return GRASS_ASSET[sub] if kind == "grass" else PLATEAU_ASSET[sub]
    r = (k % 4) * 90
    if kind == "cliff":
        return f"cliff_{sub}_v2_r{r}"
    if kind == "riverh":
        return f"river_h1_{sub}_v2_r{r}"
    if kind in ("waterfall", "mouth"):
        return f"river_{kind}_v2_r{r}"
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
    out += [(f"plateau:{g}", 0) for g in PLATEAU_ASSET]
    out += [(f"cliff:{c}", k) for c in CLIFF_KINDS for k in range(4)]
    out += [(f"riverh:{r}", k) for r in RIVER_EDGES for k in range(4)]
    out += [(name, k) for name in ("waterfall", "mouth") for k in range(4)]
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


def corners_of(land, tx: int, ty: int) -> Tuple[int, int, int, int]:
    """マスの 4 頂点 (NW, NE, SE, SW)。"""
    return (int(land[tx][ty + 1]), int(land[tx + 1][ty + 1]), int(land[tx + 1][ty]), int(land[tx][ty]))


def _orient(bits, base=(1, 1, 0, 0)) -> int | None:
    for k in range(4):
        if rot_corners(base, k) == tuple(bits):
            return k
    return None


def classify_river_cell(c: Tuple[int, int, int, int], edges: Set[str]) -> Key:
    """川のマスのタイル。合わなければ EdgeMismatch。"""
    vals = set(c)
    if vals == {1}:
        kind, k = pick_river(edges)
        return (f"river:{kind}", k)
    if vals == {2}:
        kind, k = pick_river(edges)
        return (f"riverh:{kind}", k)
    if vals == {1, 2}:
        k = _orient(tuple(int(v == 2) for v in c))
        if k is not None and edges == rot_edges(("N", "S"), k):
            return ("waterfall", k)
        raise EdgeMismatch(f"river on a cliff cell {c} {sorted(edges)}: only a straight cliff crossed from the high "
                           "side to the low side can hold a waterfall")
    if vals == {0, 1}:
        k = _orient(c)
        if k is not None and edges == rot_edges(("N",), k):
            return ("mouth", k)
        raise EdgeMismatch(f"river on a shore cell {c} {sorted(edges)}: only a straight shore entered from the land "
                           "side can hold a river mouth")
    raise EdgeMismatch(f"river cell with corners {c} (lake and high ground in one cell)")


def resolve(land, rivers: Mapping[Tuple[int, int], Iterable[str]] | None = None, seed: int = 0,
            grass: Sequence[str] = ("a", "b", "c", "a", "flowers", "c", "b"),
            lake_mix: Tuple[float, float] = (0.12, 0.10)) -> List[List[Key]]:
    """頂点（0 = 湖, 1 = 低い陸, 2 = 高台）と川の開いた辺から、各マスのタイルと yaw を選ぶ。

    - 川のマスは classify_river_cell のどれか（川・高台の川・滝・河口）であること。開いた辺の先が地図の外で
      なければ、隣も同じ辺を開いていること。
    - 湖の内側は深水を基本に、睡蓮・葦を lake_mix の割合で混ぜ、yaw も散らす（湖面はワールドの向きなので模様は崩れない）。
    - 草原・高台の草原は yaw 0 で grass の順に回す。湖と高台が同じマスに入ったら止める。
    合わないときは EdgeMismatch。
    """
    rivers = {tuple(c): set(e) for c, e in (rivers or {}).items() if e}
    mw, mh = len(land) - 1, len(land[0]) - 1
    errors = []
    river_keys: Dict[Tuple[int, int], Key] = {}
    for (tx, ty), edges in rivers.items():
        if not (0 <= tx < mw and 0 <= ty < mh):
            errors.append(f"river cell ({tx},{ty}) is outside the map")
            continue
        try:
            river_keys[(tx, ty)] = classify_river_cell(corners_of(land, tx, ty), edges)
        except EdgeMismatch as exc:
            errors.append(f"({tx},{ty}) {exc}")
        for e in edges:
            nx, ny = tx + STEP[e][0], ty + STEP[e][1]
            if 0 <= nx < mw and 0 <= ny < mh and OPP[e] not in rivers.get((nx, ny), set()):
                errors.append(f"river cell ({tx},{ty}) opens {e} but ({nx},{ny}) does not open {OPP[e]}")
    for tx in range(mw):
        for ty in range(mh):
            c = corners_of(land, tx, ty)
            if 0 in c and 2 in c and (tx, ty) not in rivers:
                errors.append(f"cell ({tx},{ty}) has lake and high ground {c} (no lakeside cliff tile)")
    if errors:
        raise EdgeMismatch("; ".join(errors))
    out: List[List[Key]] = []
    for ty in range(mh):
        row: List[Key] = []
        for tx in range(mw):
            if (tx, ty) in river_keys:
                row.append(river_keys[(tx, ty)])
                continue
            c = corners_of(land, tx, ty)
            vals = set(c)
            if vals == {1}:
                row.append((f"grass:{grass[(tx * 3 + ty * 5) % len(grass)]}", 0))
            elif vals == {2}:
                row.append((f"plateau:{PLATEAU_CYCLE[(tx * 3 + ty * 5) % len(PLATEAU_CYCLE)]}", 0))
            elif vals == {0}:
                h = _hash(tx, ty, 91, seed)
                name = "lily" if h < lake_mix[0] else "reeds" if h < lake_mix[0] + lake_mix[1] else "deep"
                row.append((name, int(_hash(tx, ty, 92, seed) * 4) % 4))
            elif vals == {1, 2}:
                kind, k = pick_shore(tuple(int(v == 2) for v in c))
                row.append((f"cliff:{kind}", k))
            else:
                kind, k = pick_shore(c)
                row.append((f"shore:{kind}", k))
        out.append(row)
    problems = check(out)
    if problems:
        raise EdgeMismatch("; ".join(problems))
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


def random_terrain(mw: int, mh: int, seed: int, water: float = 0.3, high: float = 0.3, springs: int = 3,
                   max_len: int = 40, smooth: int = 5):
    """試し用: 湖・低い陸・高台の頂点をなめらかに振り、高台や草原の湧き口から川を下らせる。
    崖の直線では滝で降り、湖岸の直線に着いたら河口で湖に注ぐ。戻り値は (頂点, 川, layout)。"""
    import numpy as np

    rng = np.random.default_rng(seed)
    f = rng.random((mw + 1, mh + 1))
    for _ in range(smooth):
        p = np.pad(f, 1, mode="edge")
        f = sum(p[1 + dx:mw + 2 + dx, 1 + dy:mh + 2 + dy] for dx in (-1, 0, 1) for dy in (-1, 0, 1)) / 9.0
    lo, hi = np.quantile(f, water), np.quantile(f, 1.0 - high)
    land = np.where(f < lo, 0, np.where(f > hi, 2, 1))
    p = np.pad(land, 1, mode="edge")
    near_lake = np.zeros_like(land, bool)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            near_lake |= p[1 + dx:mw + 2 + dx, 1 + dy:mh + 2 + dy] == 0
    land = np.where((land == 2) & near_lake, 1, land)

    cells = [(x, y) for x in range(mw) for y in range(mh)]
    vals = {c: set(corners_of(land, *c)) for c in cells}
    rivers: Dict[Tuple[int, int], Set[str]] = {}
    fixed: Set[Tuple[int, int]] = set()

    def link(a, b, d):
        rivers.setdefault(a, set()).add(d)
        rivers.setdefault(b, set()).add(OPP[d])

    def inside(c):
        return 0 <= c[0] < mw and 0 <= c[1] < mh

    starts = [c for c in cells if vals[c] == {2}] or [c for c in cells if vals[c] == {1}]
    rng.shuffle(starts)
    for s0 in starts[:springs]:
        if s0 in rivers:
            continue
        saved = ({c: set(e) for c, e in rivers.items()}, set(fixed))
        cur, prev, steps = s0, None, 0
        rivers[cur] = set()
        while steps < max_len:
            dirs = list(SIDES)
            rng.shuffle(dirs)
            if prev and rng.random() < 0.55:
                dirs.remove(prev)
                dirs.insert(0, prev)
            moved = done = False
            for d in dirs:
                if prev and d == OPP[prev]:
                    continue
                n = (cur[0] + STEP[d][0], cur[1] + STEP[d][1])
                if not inside(n):
                    if steps >= 2:
                        rivers[cur].add(d)
                        done = True
                        break
                    continue
                v, here = vals[n], vals[cur]
                if v == here and len(v) == 1:                 # 同じ高さの陸
                    if n in rivers:
                        if n in fixed or not rivers[n]:
                            continue
                        link(cur, n, d)
                        done = True
                        break
                    link(cur, n, d)
                    cur, prev, moved = n, d, True
                    break
                if here == {2} and v == {1, 2} and n not in rivers:     # 滝
                    k = _orient(tuple(int(x == 2) for x in corners_of(land, *n)))
                    after = (n[0] + STEP[d][0], n[1] + STEP[d][1])
                    if (k is None or rot_edges(("N", "S"), k) != {OPP[d], d} or not inside(after)
                            or vals[after] != {1} or after in fixed):
                        continue
                    link(cur, n, d)
                    link(n, after, d)
                    fixed.add(n)
                    if after in rivers and len(rivers[after]) > 1:
                        done = True
                        break
                    cur, prev, moved = after, d, True
                    break
                if here == {1} and v == {0, 1} and n not in rivers:     # 河口
                    k = _orient(corners_of(land, *n))
                    if k is None or rot_edges(("N",), k) != {OPP[d]}:
                        continue
                    link(cur, n, d)
                    fixed.add(n)
                    done = True
                    break
            steps += 1
            if done or not moved:
                break
        if not done and steps < 4:          # どこにもつながらない短い流れ（湧いてすぐ止まる池）は取り消す
            rivers, fixed = saved
        rivers = {c: e for c, e in rivers.items() if e}
    return land, rivers, resolve(land, rivers, seed=seed)
