"""草原アセットの種類を増やす前後で、ランダムに組んだ地図の「繰り返し感」を測る。

    python scripts/variety_compare.py --out outputs/srpg_variety/after
    python scripts/variety_compare.py --src <前のコミットの scripts> --out outputs/srpg_variety/before

同じ乱数・同じ割合で地図（平らな草原 1 枚・段のある地形 2 枚）を組み、遮蔽物を散らして、
- 地面: 平らなマス（草原・高台の草原）の 8 近傍の組のうち同じアセットの割合、マスから同じアセットまでの
  最短距離（チェビシェフ）の平均、2×2 の並びの種類の割合（同じ並びの繰り返しが少ないほど 1 に近い）
- 遮蔽物: 8 近傍の組のうち同じ上物の割合、使った種類の数
を出し、地図を描く。--src で別の版（増やす前のコミット）のモジュールを読める。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
ap.add_argument("--src", type=Path, default=Path(__file__).resolve().parent)
ap.add_argument("--out", type=Path, required=True)
ap.add_argument("--scale", type=float, default=2.4)
args = ap.parse_args()
sys.path.insert(0, str(args.src.resolve()))

import procedural_cover_props as P  # noqa: E402
import water_autotile as A  # noqa: E402
from build_srpg_water_v2 import NEW_PAL, _new_tile, assemble  # noqa: E402
from voxel_iso_preview import render_iso  # noqa: E402

COVER = dict(forest=0.12, trees=0.06, tall=0.14, bush=0.06, rocks=0.06)
NB8 = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]


def maps():
    yield "flat_16x12", A.resolve(np.ones((17, 13), int), seed=7), 7
    for seed in (2, 3):
        *_, lay = A.random_terrain_levels(16, 12, seed, water=0.12, high=0.4, levels=2)
        yield f"levels_16x12_s{seed}", lay, seed


def ground_ids(layout):
    out = {}
    for ty, row in enumerate(layout):
        for tx, e in enumerate(row):
            key, k, base = A.entry(e)
            if key.split(":")[0] in ("grass", "plateau"):
                out[(tx, ty)] = A.asset_id(key, k)
    return out


def same_rate(ids):
    pairs = same = 0
    for (x, y), a in ids.items():
        for dx, dy in NB8:
            b = ids.get((x + dx, y + dy))
            if b is not None and (dx, dy) > (0, 0):
                pairs += 1
                same += a == b
    return round(same / pairs, 4) if pairs else None


def nearest_same(ids):
    ds = []
    for (x, y), a in ids.items():
        d = min((max(abs(x - u), abs(y - v)) for (u, v), b in ids.items() if b == a and (u, v) != (x, y)),
                default=None)
        if d is not None:
            ds.append(d)
    return round(float(np.mean(ds)), 3) if ds else None


def unique_2x2(ids):
    wins = []
    for (x, y) in ids:
        w = tuple(ids.get((x + dx, y + dy)) for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)))
        if None not in w:
            wins.append(w)
    return round(len(set(wins)) / len(wins), 4) if wins else None


def main():
    args.out.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, lay, seed in maps():
        props = P.place_cover(lay, seed=seed, **COVER)
        g = ground_ids(lay)
        report[name] = {
            "flat_cells": len(g),
            "ground_kinds": len(set(g.values())),
            "ground_same_neighbour_rate": same_rate(g),
            "ground_nearest_same_mean": nearest_same(g),
            "ground_unique_2x2": unique_2x2(g),
            "props": len(props),
            "prop_kinds": len(set(props.values())),
            "prop_same_neighbour_rate": same_rate(props),
        }
        field = P.place_on(assemble(lay, _new_tile), lay, props)
        render_iso(field, NEW_PAL, args.scale).save(args.out / f"{name}.png")
        print(name, report[name])
    (args.out / "variety_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


main()
