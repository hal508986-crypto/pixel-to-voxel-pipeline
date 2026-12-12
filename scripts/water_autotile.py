"""水辺タイル v2 のオートタイル: 辺の種類と、陸/水の頂点・川の辺からのタイル選び。

辺の種類（ワールドの向きで見た 1 辺）:
  "L11"  陸だけ（草原 v2・川の閉じた辺・湖岸の陸側）
  "L00"  湖の水だけ
  "L01" / "L10"  半分が湖の水。数字は辺の両端の頂点（1 = 陸, 0 = 水）で、N/S 辺は西→東、E/W 辺は南→北の順
  "R"    川が開いている辺
  "H11"  高台（h1、1 段 = 0.5 m 上）の陸だけ（高台の草原・高台の川の閉じた辺・崖の上側）
  "C01" / "C10"  半分が高台の崖。数字は辺の両端の頂点（1 = 高台, 0 = 低い陸）で、並びは L01 と同じ
  "RH"   高台の川が開いている辺

  "H22"  2 段上の陸だけ（高い崖の上側）
  "C02" / "C20" / "C12" / "C21"  崖の辺。数字は両端の頂点の段（置く段からの差）、並びは C01 と同じ

段（いろいろな高さ）: タイルは「置く段 base からの差」だけを持ち、エンジンは base 段 × 0.5 m 持ち上げて置く
（GLB の原点はタイルの低い歩行面）。layout の 1 マスは (キー, k) か (キー, k, base) で、base を省くと 0。
辺は base を足した絶対の段で比べる（absolute / world_sides）。例: base 2 の草原（L11）は base 1 の高台（H11）と、
base 1 の崖の上側（H11）とつながる。地図の端で段の下が見えるときは埋め土 terrain_fill_v2 を積む。

頂点の値: 0 = 湖, 1 = 段 0 の陸, 2 = 段 1, 3 = 段 2 …（値 - 1 が段）。1 マスの段の差は 2 まで
（差 1 は崖、差 2 は高い崖、3 つの段が入るマスは段の変わる崖 cliff_step_<NW NE SE SW>_v2）。湖は段 0 の陸とだけ同じマスに入る（湖に落ちる崖のタイルはない）。
川のマス: 全部同じ段なら川（段 0）・高台の川（段 1 以上）、差 1 の崖の直線を高い側から低い側へまっすぐ
横切るなら滝、湖岸の直線に陸の側から入るなら河口（そこで川は終わる）。高い崖には滝を置けない。
坂のマス（ramps）: 差 1 の崖の直線を坂にする（低い側から高い側へ 1 段歩いて上がれる）。

同じ種類の辺どうしなら、どのタイル・どの yaw の組み合わせでも水域・高さ・色がマス境界でつながる
（tests/test_water_autotile.py が全組み合わせを確かめる）。種類が違う辺（川と湖、川と陸など）は合わせられない。

座標: layout[ty][tx]、ty は北が大きい（build_srpg_water_v2.assemble と同じ）。頂点 land[vx, vy] は (MAP_W+1)x(MAP_H+1)。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from procedural_water_tiles import (CLIFF_KINDS, CROSSINGS, FILL_ASSET, GRASS_VARIANTS, PLATEAU_ASSET, RIVER_EDGES,
                                    SHORE_SDF, STEP_CODES, _hash)

SIDES = ("N", "E", "S", "W")
OPP = {"N": "S", "S": "N", "E": "W", "W": "E"}
STEP = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}
# yaw +90: N→W, W→S, S→E, E→N（build_srpg_lakeside_20x20.py の規約）
EDGE_ROT = {"N": "W", "W": "S", "S": "E", "E": "N"}
SHORE_BASE = {"straight": (1, 1, 0, 0), "inner": (1, 1, 0, 1), "outer": (1, 0, 0, 0), "saddle": (1, 0, 1, 0)}
GRASS_ASSET = dict(GRASS_VARIANTS)
LAKE_FILL = {"deep": "lake_water_deep_v2", "lily": "lake_water_lily_v2", "reeds": "lake_water_reeds_v2"}

PLATEAU_CYCLE = ("a", "b", "c", "a", "flowers", "c", "b")   # grass= を渡したときの旧い回し方（高台側）
# 草原・高台の草原の変種の出やすさ。平地 6 種が 7 割強、飾りのある 7 種が 3 割弱（花・石・土が目立ちすぎない量）
GRASS_WEIGHTS = {"a": 3.0, "b": 3.0, "c": 3.0, "d": 3.0, "e": 3.0, "f": 3.0,
                 "flowers": 0.9, "flowers2": 1.0, "clover": 1.2, "pebbles": 1.0, "dry": 1.0, "bare": 0.6}
FEATURED = frozenset(k for k in GRASS_WEIGHTS if len(k) > 1)      # 飾りのある変種

Key = Tuple   # ("shore:inner", k) か ("cliff:straight", k, base)。k は yaw / 90、base は置く段（省くと 0）


class EdgeMismatch(ValueError):
    """合わない辺どうしが隣り合っている（例: 川の開いた辺が湖・陸に向いている）。"""


def entry(e) -> Tuple[str, int, int]:
    """layout の 1 マス → (キー, k, base)。"""
    return (e[0], e[1], e[2] if len(e) > 2 else 0)


def _key(key: str, k: int, base: int) -> Key:
    return (key, k) if base == 0 else (key, k, base)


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
        open_ = rot_edges(RIVER_EDGES["straight" if sub in CROSSINGS else sub], k)   # 橋・浅瀬は直線と同じ辺
        lvl = "RH" if kind == "riverh" else "R"
        return {s: (lvl if s in open_ else ("H11" if kind == "riverh" else "L11")) for s in SIDES}
    if kind == "plateau":
        return {s: "H11" for s in SIDES}
    if kind == "step":           # 段の変わる崖（ワールドの向きの頂点の段、yaw 0）
        if k % 4:
            raise ValueError("step cliffs are baked in world orientation; place them with yaw 0")
        nw, ne, se, sw = (int(ch) for ch in sub)
        name = lambda a, b: ("L11" if a == 0 else f"H{a}{a}") if a == b else f"C{a}{b}"
        return {"N": name(nw, ne), "S": name(sw, se), "W": name(sw, nw), "E": name(se, ne)}
    if kind in ("cliff", "cliff2", "waterfall", "ramp"):
        nw, ne, se, sw = rot_corners(SHORE_BASE[sub if kind.startswith("cliff") else "straight"], k)
        h = 2 if kind == "cliff2" else 1
        name = lambda a, b: f"H{h}{h}" if a and b else "L11" if not (a or b) else f"C{a * h}{b * h}"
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
    if kind == "cliff2":
        return f"cliff_tall_{sub}_v2_r{r}"
    if kind == "step":
        if k % 4:
            raise ValueError("step cliffs are placed with yaw 0 only")
        return f"cliff_step_{sub}_v2"
    if kind == "ramp":
        return f"ramp_grass_v2_r{r}"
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
    out += [(f"cliff2:{c}", k) for c in CLIFF_KINDS for k in range(4)]
    out += [("ramp", k) for k in range(4)]
    out += [(f"step:{c}", 0) for c in STEP_CODES]
    out += [(f"{lv}:{c}", k) for lv in ("river", "riverh") for c in CROSSINGS for k in range(4)]
    return out


def absolute(name: str, base: int = 0) -> Tuple:
    """辺の種類 + 置く段 → 絶対の辺（比べる値）。("G", a, b) は両端が段 a, b の陸、("R", L) は段 L の川、
    湖の辺（L00 / L01 / L10）は段 0 にしか無い。"""
    if name in ("L00", "L01", "L10"):
        return (name, base)
    if name == "L11":
        return ("G", base, base)
    if name[0] == "H":
        return ("G", base + int(name[1]), base + int(name[2]))
    if name[0] == "C":
        return ("G", base + int(name[1]), base + int(name[2]))
    if name == "R":
        return ("R", base)
    if name == "RH":
        return ("R", base + 1)
    raise KeyError(name)


def world_sides(key: str, k: int, base: int = 0) -> Dict[str, Tuple]:
    """置いたタイルの各辺の絶対の種類（ワールドの向き、base 段に置いたとき）。"""
    return {s: absolute(n, base) for s, n in sides(key, k).items()}


def edge_table() -> Dict[str, Dict[str, object]]:
    """アセット ID → {yaw, sides}。エンジン側のオートタイルにそのまま渡せる表。"""
    out: Dict[str, Dict[str, object]] = {}
    for key, k in all_keys():
        out[asset_id(key, k)] = {"yaw_deg": k * 90, "sides": sides(key, k)}
    out[FILL_ASSET] = {"yaw_deg": 0, "sides": {}, "stack_only": True}
    return out


def check(layout: Sequence[Sequence[Key]]) -> List[str]:
    """隣り合う辺の種類が合わない箇所（空なら破綻なし）。"""
    problems = []
    mh, mw = len(layout), len(layout[0])
    for ty in range(mh):
        for tx in range(mw):
            a = world_sides(*entry(layout[ty][tx]))
            for s in ("E", "N"):
                nx, ny = tx + STEP[s][0], ty + STEP[s][1]
                if nx >= mw or ny >= mh:
                    continue
                b = world_sides(*entry(layout[ny][nx]))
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
    lo, hi = min(vals), max(vals)
    if len(vals) == 1 and lo >= 1:
        kind, k = pick_river(edges)
        return (f"river:{kind}", k) if lo == 1 else _key(f"riverh:{kind}", k, lo - 2)
    if 0 not in vals and len(vals) == 2 and hi - lo == 1:
        k = _orient(tuple(int(v == hi) for v in c))
        if k is not None and edges == rot_edges(("N", "S"), k):
            return _key("waterfall", k, lo - 1)
        raise EdgeMismatch(f"river on a cliff cell {c} {sorted(edges)}: only a straight cliff crossed from the high "
                           "side to the low side can hold a waterfall")
    if vals == {0, 1}:
        k = _orient(c)
        if k is not None and edges == rot_edges(("N",), k):
            return ("mouth", k)
        raise EdgeMismatch(f"river on a shore cell {c} {sorted(edges)}: only a straight shore entered from the land "
                           "side can hold a river mouth")
    if 0 not in vals and len(vals) == 2 and hi - lo == 2:
        raise EdgeMismatch(f"river on a tall cliff cell {c}: a waterfall drops one step only")
    raise EdgeMismatch(f"river cell with corners {c} (lake and high ground, or three heights in one cell)")


def classify_land_cell(c: Tuple[int, int, int, int], ramp: bool = False) -> Key:
    """川でないマスのタイル（湖・草原・湖岸は別に選ぶ）。合わなければ EdgeMismatch。"""
    vals = set(c)
    lo, hi = min(vals), max(vals)
    if ramp:
        k = _orient(tuple(int(v == hi) for v in c)) if 0 not in vals and len(vals) == 2 and hi - lo == 1 else None
        if k is None:
            raise EdgeMismatch(f"ramp on cell {c}: a ramp goes up one step across a straight cliff")
        return _key("ramp", k, lo - 1)
    if 0 in vals:
        raise EdgeMismatch(f"cell {c} has lake and high ground (no lakeside cliff tile)")
    if hi - lo > 2:
        raise EdgeMismatch(f"cell {c} drops more than two steps (no tile for it)")
    if len(vals) == 3:
        return _key("step:" + "".join(str(v - lo) for v in c), 0, lo - 1)
    kind, k = pick_shore(tuple(int(v == hi) for v in c))
    return _key(f"{'cliff' if hi - lo == 1 else 'cliff2'}:{kind}", k, lo - 1)


def pick_grass(tx: int, ty: int, seed: int, picked: Mapping[Tuple[int, int], str],
               weights: Mapping[str, float] = GRASS_WEIGHTS) -> str:
    """草原の変種を 1 つ選ぶ。重みつきの乱択（seed とマスで決まる）で、もう選んだまわり 8 マスと同じ変種は避け、
    飾りのある変種どうしは上下左右に並べない。行ごとに tx, ty の小さい順に呼ぶ前提（左・下の 4 マスが決まっている）。"""
    near = [picked.get((tx + dx, ty + dy)) for dx, dy in ((-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0), (0, 1),
                                                         (-1, 1), (1, 1))]
    side = [picked.get((tx + dx, ty + dy)) for dx, dy in ((-1, 0), (0, -1), (1, 0), (0, 1))]
    names = sorted(weights)
    keys = []
    for i, n in enumerate(names):
        u = max(_hash(tx, ty, 131 + i, seed), 1e-6)
        keys.append((-(u ** (1.0 / weights[n])), n))               # 重みつきの順番（Efraimidis-Spirakis）
    order = [n for _, n in sorted(keys)]
    for strict in (True, False):
        for n in order:
            if n in near:
                continue
            if strict and n in FEATURED and any(m in FEATURED for m in side if m):
                continue
            return n
    return order[0]


def resolve(land, rivers: Mapping[Tuple[int, int], Iterable[str]] | None = None, seed: int = 0,
            grass: Sequence[str] | None = None,
            lake_mix: Tuple[float, float] = (0.12, 0.10),
            ramps: Iterable[Tuple[int, int]] | None = None,
            crossings: Mapping[Tuple[int, int], str] | None = None) -> List[List[Key]]:
    """頂点（0 = 湖, 1 = 段 0 の陸, 2 = 段 1 …）と川の開いた辺・坂のマスから、各マスのタイルと yaw と段を選ぶ。

    - 川のマスは classify_river_cell のどれか（川・高台の川・滝・河口）であること。開いた辺の先が地図の外で
      なければ、隣も同じ辺を開いていること。
    - 坂のマスは差 1 の崖の直線であること（川とは重ねない）。
    - crossings（マス → "bridge" / "ford"）は川・高台の川の直線のマスを橋・浅瀬にする（辺は直線と同じ）。
    - 湖の内側は深水を基本に、睡蓮・葦を lake_mix の割合で混ぜ、yaw も散らす（湖面はワールドの向きなので模様は崩れない）。
    - 草原・高台の草原は yaw 0。変種は pick_grass で選ぶ（重みつき、まわり 8 マスに同じ変種を置かない）。
      grass に並びを渡すと旧い決まった順で回す。段 L（1 以上）の平らなマスは base L-1 の高台の草原。
    - 湖と段 1 以上が同じマス、3 つの段が同じマス、差 3 段以上のマスは止める。
    合わないときは EdgeMismatch。
    """
    rivers = {tuple(c): set(e) for c, e in (rivers or {}).items() if e}
    ramps = {tuple(c) for c in (ramps or ())}
    mw, mh = len(land) - 1, len(land[0]) - 1
    errors = []
    fixed: Dict[Tuple[int, int], Key] = {}
    for (tx, ty), edges in rivers.items():
        if not (0 <= tx < mw and 0 <= ty < mh):
            errors.append(f"river cell ({tx},{ty}) is outside the map")
            continue
        if (tx, ty) in ramps:
            errors.append(f"({tx},{ty}) is both a river and a ramp")
        try:
            fixed[(tx, ty)] = classify_river_cell(corners_of(land, tx, ty), edges)
        except EdgeMismatch as exc:
            errors.append(f"({tx},{ty}) {exc}")
        for e in edges:
            nx, ny = tx + STEP[e][0], ty + STEP[e][1]
            if 0 <= nx < mw and 0 <= ny < mh and OPP[e] not in rivers.get((nx, ny), set()):
                errors.append(f"river cell ({tx},{ty}) opens {e} but ({nx},{ny}) does not open {OPP[e]}")
    for tx in range(mw):
        for ty in range(mh):
            if (tx, ty) in rivers:
                continue
            c = corners_of(land, tx, ty)
            vals = set(c)
            if (tx, ty) not in ramps and (len(vals) == 1 or vals == {0, 1}):
                continue
            try:
                fixed[(tx, ty)] = classify_land_cell(c, (tx, ty) in ramps)
            except EdgeMismatch as exc:
                errors.append(f"({tx},{ty}) {exc}")
    for c in ramps:
        if not (0 <= c[0] < mw and 0 <= c[1] < mh):
            errors.append(f"ramp cell {c} is outside the map")
    for c, kind in (crossings or {}).items():
        c = tuple(c)
        got = fixed.get(c)
        if kind not in CROSSINGS:
            errors.append(f"crossing {c}: unknown kind {kind!r}")
        elif got is None or got[0] not in ("river:straight", "riverh:straight"):
            errors.append(f"crossing {c}: a bridge or ford goes on a straight river cell (got {got})")
        else:
            fixed[c] = (got[0].split(":")[0] + ":" + kind,) + tuple(got[1:])
    if errors:
        raise EdgeMismatch("; ".join(errors))
    out: List[List[Key]] = []
    picked: Dict[Tuple[int, int], str] = {}
    for ty in range(mh):
        row: List[Key] = []
        for tx in range(mw):
            if (tx, ty) in fixed:
                row.append(fixed[(tx, ty)])
                continue
            c = corners_of(land, tx, ty)
            vals = set(c)
            v = max(vals)
            if vals == {1}:
                sub = grass[(tx * 3 + ty * 5) % len(grass)] if grass else pick_grass(tx, ty, seed, picked)
                picked[(tx, ty)] = sub
                row.append((f"grass:{sub}", 0))
            elif len(vals) == 1 and v >= 2:
                sub = (PLATEAU_CYCLE[(tx * 3 + ty * 5) % len(PLATEAU_CYCLE)] if grass
                       else pick_grass(tx, ty, seed, picked))
                picked[(tx, ty)] = sub
                row.append(_key(f"plateau:{sub}", 0, v - 2))
            elif vals == {0}:
                h = _hash(tx, ty, 91, seed)
                name = "lily" if h < lake_mix[0] else "reeds" if h < lake_mix[0] + lake_mix[1] else "deep"
                row.append((name, int(_hash(tx, ty, 92, seed) * 4) % 4))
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
    """試し用: 湖・低い陸・高台（1 段）の頂点をなめらかに振り、高台や草原の湧き口から川を下らせる。
    崖の直線では滝で降り、湖岸の直線に着いたら河口で湖に注ぐ。戻り値は (頂点, 川, layout)。"""
    land, rivers, _, layout = random_terrain_levels(mw, mh, seed, water=water, high=high, levels=1, tall=0.0,
                                                    springs=springs, max_len=max_len, smooth=smooth, ramps=False)
    return land, rivers, layout


def _repair_levels(land, rng, tall: float):
    """1 マスの段の差が 3 以上・湖と段 1 以上が同じマスに入らないよう、頂点を下げる（下げるだけなので必ず止まる）。
    3 つの段のマスは tall の割合で中の段を下げて高い崖（差 2）にする（残りは段の変わる崖のまま）。"""
    mw, mh = land.shape[0] - 1, land.shape[1] - 1
    hs = int(rng.integers(1 << 30))
    tall_cell = {(x, y): float(_hash(x, y, 93, hs)) < tall for x in range(mw) for y in range(mh)}
    changed = True
    while changed:
        changed = False
        for x in range(mw):
            for y in range(mh):
                idx = ((x, y + 1), (x + 1, y + 1), (x + 1, y), (x, y))
                c = [int(land[i]) for i in idx]
                lv = sorted(set(v for v in c if v > 0))
                if 0 in c:
                    target = {i: 1 for i, v in zip(idx, c) if v > 1}
                elif lv[-1] - lv[0] > 2:
                    target = {i: lv[0] + 2 for i, v in zip(idx, c) if v > lv[0] + 2}
                elif len(lv) == 3 and tall_cell[(x, y)]:
                    target = {i: lv[0] for i, v in zip(idx, c) if v == lv[0] + 1}
                else:
                    continue
                for i, v in target.items():
                    land[i] = v
                changed |= bool(target)
    return land


def _components(land, rivers, cells):
    """平らな陸のマス（川でない）の 4 近傍のつながり（同じ段どうし）。マス → 番号。"""
    comp: Dict[Tuple[int, int], int] = {}
    flat = {c for c in cells if c not in rivers and len(set(corners_of(land, *c))) == 1
            and min(corners_of(land, *c)) >= 1}
    n = 0
    for c in sorted(flat):
        if c in comp:
            continue
        stack = [c]
        comp[c] = n
        while stack:
            a = stack.pop()
            for d in SIDES:
                b = (a[0] + STEP[d][0], a[1] + STEP[d][1])
                if b in flat and b not in comp and corners_of(land, *b) == corners_of(land, *a):
                    comp[b] = n
                    stack.append(b)
        n += 1
    return comp


def place_ramps(land, rivers, rng=None, cells=None, carve: bool = False) -> Set[Tuple[int, int]]:
    """平らな陸のつながり同士を、差 1 の崖の直線に坂を置いて結ぶ（つながりが増える所だけ。全域木）。
    carve=True なら、坂を置ける直線が無い組を、崖 2 マス分の帯を 1 マス削って作る（land を書き換える）。"""
    import numpy as np

    if carve:
        rng = rng or np.random.default_rng(0)
        for _ in range(64):
            ramps = place_ramps(land, rivers, rng, cells)
            if not _carve_once(land, rivers, ramps, rng, cells):
                return ramps
        return place_ramps(land, rivers, rng, cells)

    rng = rng or np.random.default_rng(0)
    mw, mh = len(land) - 1, len(land[0]) - 1
    cells = cells or [(x, y) for x in range(mw) for y in range(mh)]
    comp = _components(land, rivers, cells)
    parent = {v: v for v in set(comp.values())}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    cand = []
    for c in cells:
        if c in rivers:
            continue
        cs = corners_of(land, *c)
        vals = set(cs)
        if 0 in vals or len(vals) != 2 or max(vals) - min(vals) != 1:
            continue
        k = _orient(tuple(int(v == max(vals)) for v in cs))
        if k is None:
            continue
        up, = rot_edges(("N",), k)
        a = (c[0] + STEP[OPP[up]][0], c[1] + STEP[OPP[up]][1])
        b = (c[0] + STEP[up][0], c[1] + STEP[up][1])
        if a in comp and b in comp:
            cand.append((c, comp[a], comp[b]))
    order = rng.permutation(len(cand)) if cand else []
    ramps: Set[Tuple[int, int]] = set()
    for i in order:
        c, a, b = cand[i]
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
            ramps.add(c)
    return ramps


def walk_regions(layout) -> Dict[Tuple[int, int], int]:
    """歩ける平らなマス（草原・高台・坂・橋・浅瀬）の 4 近傍のつながり。マス → 番号。
    隣と共有する辺がどちらも ("G", L, L)（同じ段の平らな陸）のときだけ歩いて渡れる。坂は低い側と高い側の辺が
    それぞれ下と上の段の平らな辺なので、ここで段がつながる。崖マスの上下の縁・川・湖は数えない（控えめな見積もり）。"""
    mh, mw = len(layout), len(layout[0])
    walk = {}
    for ty in range(mh):
        for tx in range(mw):
            key, k, base = entry(layout[ty][tx])
            if key == "ramp" or key.split(":")[0] in ("grass", "plateau") or key.partition(":")[2] in CROSSINGS:
                walk[(tx, ty)] = world_sides(key, k, base)   # 橋・浅瀬は岸側の 2 辺（陸の辺）でつながる
    comp: Dict[Tuple[int, int], int] = {}
    n = 0
    for c in sorted(walk):
        if c in comp:
            continue
        comp[c] = n
        stack = [c]
        while stack:
            a = stack.pop()
            for d in SIDES:
                b = (a[0] + STEP[d][0], a[1] + STEP[d][1])
                if b not in walk or b in comp:
                    continue
                e = walk[a][d]
                if e[0] == "G" and e[1] == e[2] and e == walk[b][OPP[d]]:
                    comp[b] = n
                    stack.append(b)
        n += 1
    return comp


def _cell_ok(c) -> bool:
    vals = set(c)
    return vals <= {0, 1} or (0 not in vals and max(vals) - min(vals) <= 2)


def _carve_once(land, rivers, ramps, rng, cells=None) -> bool:
    """まだつながっていない平らな段の組（低い段 L のマス a、崖マス c、崖マス n、段 L+1 のマス b が一直線）を 1 つ選び、
    c と n の間の 2 頂点を L+1 に上げて c を差 1 の直線の崖・n を段 L+1 の平らなマスにする。川・坂・湖に触る所はやめる。
    変えたら True。"""
    mw, mh = len(land) - 1, len(land[0]) - 1
    cells = cells or [(x, y) for x in range(mw) for y in range(mh)]
    comp = _components(land, rivers, cells)
    parent = {v: v for v in set(comp.values())}

    def find(a):
        while parent[a] != a:
            a = parent[a]
        return a

    for r in ramps:     # 坂でつながった組はまとめる
        cs = corners_of(land, *r)
        k = _orient(tuple(int(v == max(cs)) for v in cs))
        up, = rot_edges(("N",), k)
        a = (r[0] - STEP[up][0], r[1] - STEP[up][1])
        b = (r[0] + STEP[up][0], r[1] + STEP[up][1])
        if a in comp and b in comp:
            parent[find(comp[a])] = find(comp[b])
    cand = []
    for a in comp:
        la = corners_of(land, *a)[0]
        for d in SIDES:
            c = (a[0] + STEP[d][0], a[1] + STEP[d][1])
            n = (c[0] + STEP[d][0], c[1] + STEP[d][1])
            b = (n[0] + STEP[d][0], n[1] + STEP[d][1])
            if b in comp and c not in comp and n not in comp and corners_of(land, *b)[0] == la + 1 \
                    and find(comp[a]) != find(comp[b]):
                cand.append((a, d, c, n))
    for i in (rng.permutation(len(cand)) if cand else []):
        a, d, c, n = cand[i]
        la = corners_of(land, *a)[0]
        # c と n の間の 2 頂点（c の d 側の辺の両端）
        ex, ey = {"N": ((0, 1), (1, 1)), "S": ((0, 0), (1, 0)), "E": ((1, 0), (1, 1)), "W": ((0, 0), (0, 1))}[d]
        verts = [(c[0] + ex[0], c[1] + ex[1]), (c[0] + ey[0], c[1] + ey[1])]
        if any(land[vx][vy] == 0 for vx, vy in verts):
            continue
        touched = {(vx - i, vy - j) for vx, vy in verts for i in (0, 1) for j in (0, 1)}
        touched = {t for t in touched if 0 <= t[0] < mw and 0 <= t[1] < mh}
        if touched & (set(rivers) | set(ramps)):
            continue
        old = [land[vx][vy] for vx, vy in verts]
        for vx, vy in verts:
            land[vx][vy] = la + 1
        if all(_cell_ok(corners_of(land, *t)) for t in touched) and len(set(corners_of(land, *n))) == 1:
            return True
        for (vx, vy), o in zip(verts, old):
            land[vx][vy] = o
    return False


def random_terrain_levels(mw: int, mh: int, seed: int, water: float = 0.22, high: float = 0.6, levels: int = 3,
                          tall: float = 0.4, springs: int = 3, max_len: int = 40, smooth: int = 7,
                          ramps: bool = True):
    """試し用の段つき地形: 湖・段 0〜levels の頂点をなめらかに振り（高い崖は tall の割合）、高い段の湧き口から
    川を下らせ（差 1 の崖の直線で滝、湖岸の直線で河口）、平らな段どうしを坂で結ぶ。
    戻り値は (頂点, 川, 坂のマス, layout)。"""
    import numpy as np

    rng = np.random.default_rng(seed)
    f = rng.random((mw + 1, mh + 1))
    for _ in range(smooth):
        p = np.pad(f, 1, mode="edge")
        f = sum(p[1 + dx:mw + 2 + dx, 1 + dy:mh + 2 + dy] for dx in (-1, 0, 1) for dy in (-1, 0, 1)) / 9.0
    lo = np.quantile(f, water)
    cuts = [np.quantile(f, 1.0 - high * (levels - i) / levels) for i in range(levels)]
    land = np.where(f < lo, 0, 1 + np.searchsorted(np.array(cuts), f, side="right"))
    p = np.pad(land, 1, mode="edge")
    near_lake = np.zeros_like(land, bool)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            near_lake |= p[1 + dx:mw + 2 + dx, 1 + dy:mh + 2 + dy] == 0
    land = np.where((land >= 2) & near_lake, 1, land)
    # 1 頂点だけの小さな塔・穴（出隅 4 つの柱になる）はまわりに合わせる
    for _ in range(2):
        p = np.pad(land, 1, mode="edge")
        nb = [p[1 + dx:mw + 2 + dx, 1 + dy:mh + 2 + dy] for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
        lo_n, hi_n = np.min(nb, axis=0), np.max(nb, axis=0)
        land = np.where((land > hi_n) & (land > 1), hi_n, np.where((land < lo_n) & (land >= 1), lo_n, land))
    land = _repair_levels(land, rng, tall)

    cells = [(x, y) for x in range(mw) for y in range(mh)]
    vals = {c: set(corners_of(land, *c)) for c in cells}
    rivers: Dict[Tuple[int, int], Set[str]] = {}
    fixed: Set[Tuple[int, int]] = set()

    def link(a, b, d):
        rivers.setdefault(a, set()).add(d)
        rivers.setdefault(b, set()).add(OPP[d])

    def inside(c):
        return 0 <= c[0] < mw and 0 <= c[1] < mh

    starts = ([c for c in cells if len(vals[c]) == 1 and min(vals[c]) >= 2]
              or [c for c in cells if vals[c] == {1}])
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
                hv = max(here)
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
                if hv >= 2 and v == {hv - 1, hv} and n not in rivers:     # 滝（1 段）
                    k = _orient(tuple(int(x == hv) for x in corners_of(land, *n)))
                    after = (n[0] + STEP[d][0], n[1] + STEP[d][1])
                    if (k is None or rot_edges(("N", "S"), k) != {OPP[d], d} or not inside(after)
                            or vals[after] != {hv - 1} or after in fixed):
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
    ramp_cells = place_ramps(land, rivers, rng, cells, carve=True) if ramps else set()
    return land, rivers, ramp_cells, resolve(land, rivers, seed=seed, ramps=ramp_cells)
