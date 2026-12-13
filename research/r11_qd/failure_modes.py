"""失敗モードの実測: 色違い水増し・孤立ノイズ・代理スコア攻略・高次元疎化。結果 JSON を標準出力へ。

実行: .\\.venv\\Scripts\\python.exe -m research.r11_qd.failure_modes
"""
from __future__ import annotations

import json

import numpy as np

from .qd.algorithms import SearchConfig, run_search
from .qd.features import GeometryFeatureExtractor, extract_features
from .qd.interfaces import VoxelAsset
from .qd.quality import LightweightQualityEvaluator
from .qd.registry import build


def recolor_inflation(n=100):
    gen = build("sword1h")[0]()
    rng = np.random.default_rng(0)
    content, geom = set(), set()
    for i in range(n):
        a = gen.generate(rng.random(11), i)
        for k in range(3):  # 3 種のパレット（RGB 回転）
            pal = [tuple(int(v) for v in np.roll(c, k)) for c in a.palette]
            b = VoxelAsset(**{**a.__dict__, "palette": pal})
            content.add(b.content_hash())
            geom.add(b.geometry_hash())
    return {"models": n, "palettes": 3, "unique_by_content_hash": len(content), "unique_by_geometry_hash": len(geom)}


def noise_and_gaming():
    gen, ext, ev = build("sword1h")
    g, e, q = gen(), ext(), ev()
    rng = np.random.default_rng(1)
    base = g.generate(rng.random(11), 1)
    grid = base.grid.copy()
    pts = rng.integers(0, grid.shape, size=(60, 3))
    for x, y, z in pts:  # 孤立 1 voxel を散布（AABB・表面積・色境界を稼ぐ）
        grid[x, y, z] = 3
    noisy = VoxelAsset(**{**base.__dict__, "grid": grid})
    f0, f1 = extract_features(base), extract_features(noisy)
    r0, r1 = q.evaluate(base, f0), q.evaluate(noisy, f1)
    naive = lambda f: f["surface_area"] / max(1.0, f["voxel_count"]) + f["color_edge_ratio"]  # 代理スコアの例
    return {"clean": {"gates": r0.passed_hard_gates, "fitness": round(r0.fitness, 3), "naive_score": round(naive(f0), 3)},
            "with_60_isolated_voxels": {"gates": r1.passed_hard_gates, "failures": r1.failure_reasons,
                                        "fitness": round(r1.fitness, 3), "naive_score": round(naive(f1), 3),
                                        "cc6_count": f1["cc6_count"], "bbox_long": f1["bbox_long"], "bbox_clean": f0["bbox_long"]}}


def high_dim_sparsity(budget=300):
    gen, _, ev = build("sword1h")
    out = {}
    for name, names, bounds, dims in (
        ("2D 10x10", ("bbox_long", "bbox_h"), [(36, 96), (8, 24)], (10, 10)),
        ("4D 6^4", ("bbox_long", "bbox_h", "occupancy", "com_long_norm"), [(36, 96), (8, 24), (0.05, 0.75), (0.4, 0.7)], (6, 6, 6, 6)),
    ):
        r = run_search("random", gen(), GeometryFeatureExtractor(names, bounds), ev(), SearchConfig(budget=budget, grid_dims=dims, seed=42))
        out[name] = {"cells": int(np.prod(dims)), "elites": len(r.archive), "coverage": round(r.metrics["coverage"], 3),
                     "mean_fitness": round(r.metrics["mean_elite_fitness"], 3)}
    return out


if __name__ == "__main__":
    print(json.dumps({"recolor_inflation": recolor_inflation(), "noise_and_gaming": noise_and_gaming(),
                      "high_dim_sparsity": high_dim_sparsity()}, ensure_ascii=False, indent=1))
