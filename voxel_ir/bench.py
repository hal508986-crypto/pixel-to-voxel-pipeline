"""NumPy / C++ バックエンドの同条件ベンチ（python -m voxel_ir.bench）。

同一 IR・同一格子で、評価（compile）のみを計測する。ビルド/エクスポート/描画は含まない。
メモリは tracemalloc のピーク（Python/NumPy が確保した配列。C++ 内部の作業域は含まない）。
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
import tracemalloc
from typing import Any, Dict

import numpy as np

from . import backend_cpp
from .backend_numpy import compile_ir_numpy, occupancy_sha256

TIERS = {"tier1_64x80x64": (64, 80, 64), "tier2_96x112x96": (96, 112, 96), "tier3_160x160x160": (160, 160, 160)}


def scene(grid) -> Dict[str, Any]:
    gx, gy, gz = grid
    s = min(gx, gz) / 64.0
    def prim(i, shape, mat, **kw):
        return {"id": i, "kind": "primitive", "shape": shape, "material": mat, **kw}
    nodes = [{
        "id": "body", "kind": "csg", "op": "smooth_union", "smooth_k": 3.0 * s, "children": [
            prim("torso", "ellipsoid", "a", radii=[10 * s, 14 * s, 8 * s], transform={"translate": [0, 26 * s, 0]}),
            prim("head", "ellipsoid", "b", radii=[7 * s, 7 * s, 7 * s], transform={"translate": [0, 44 * s, 0]}),
            prim("arm", "capsule", "a", a=[10 * s, 34 * s, 0], b=[18 * s, 20 * s, 4 * s], radius=3 * s, bone="Arm_L",
                 modifiers=[{"type": "mirror", "axes": ["x"]}]),
            prim("leg", "capsule", "c", a=[5 * s, 14 * s, 0], b=[6 * s, 1 * s, 2 * s], radius=3.5 * s, bone="Leg_L",
                 modifiers=[{"type": "mirror", "axes": ["x"]}]),
            prim("hat", "cone", "b", height=10 * s, radius=8 * s, transform={"translate": [0, 54 * s, 0]}),
        ]},
        prim("belt", "torus", "c", major_radius=10.5 * s, minor_radius=1.6 * s, transform={"translate": [0, 22 * s, 0]}, order=1),
        prim("blade", "box", "b", size=[2 * s, 30 * s, 5 * s], round=0.5,
             transform={"translate": [24 * s, 26 * s, 0], "rotate_deg": [0, 0, 25]}, order=2),
    ]
    return {"ir_version": "1.1", "asset_id": "bench_scene", "seed": 1,
            "space": {"density_tier": 48, "grid_shape": list(grid), "grounding": "y0"},
            "rig": {"default_bone": "Root", "bones": ["Root", "Arm_L", "Arm_R", "Leg_L", "Leg_R"],
                    "bone_mirror_map": {"Arm_L": "Arm_R", "Leg_L": "Leg_R"}},
            "palette": {"a": {"hex": "#C8B4A0"}, "b": {"hex": "#5078C8"}, "c": {"hex": "#40A060"}}, "nodes": nodes}


def _time(fn, repeats: int):
    fn()  # ウォームアップ（DLL ロード・キャッシュ）
    ts, peak = [], 0
    for _ in range(repeats):
        tracemalloc.start()
        t0 = time.perf_counter()
        out = fn()
        ts.append((time.perf_counter() - t0) * 1000.0)
        peak = max(peak, tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()
    return out, ts, peak


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--tiers", nargs="*", default=list(TIERS))
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    ok, why = backend_cpp.cpp_available()
    env = {"platform": platform.platform(), "python": sys.version.split()[0], "numpy": np.__version__,
           "cpp_available": ok, "cpp_reason": why}
    rows = []
    if ok:
        t0 = time.perf_counter()
        backend_cpp.build_library(force=True)
        env["cpp_cold_build_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        import ctypes
        env["cpp_threads"] = backend_cpp._lib().vir_max_threads() if hasattr(backend_cpp._lib(), "vir_max_threads") else None
    for tname in args.tiers:
        doc = scene(TIERS[tname])
        ref, ts, peak = _time(lambda: compile_ir_numpy(doc), args.repeats)
        sha = occupancy_sha256(ref)
        rows.append({"tier": tname, "cells": int(np.prod(TIERS[tname])), "backend": "numpy",
                     "median_ms": round(statistics.median(ts), 2), "min_ms": round(min(ts), 2),
                     "peak_py_mb": round(peak / 1048576, 2), "voxels": int(ref.occ.sum()), "sha256": sha[:16]})
        if ok:
            out, ts2, peak2 = _time(lambda: backend_cpp.compile_ir_cpp(doc), args.repeats)
            rows.append({"tier": tname, "cells": int(np.prod(TIERS[tname])), "backend": "cpp",
                         "median_ms": round(statistics.median(ts2), 2), "min_ms": round(min(ts2), 2),
                         "peak_py_mb": round(peak2 / 1048576, 2), "voxels": int(out.occ.sum()),
                         "sha256": occupancy_sha256(out)[:16], "identical_to_numpy": occupancy_sha256(out) == sha,
                         "speedup_median": round(statistics.median(ts) / statistics.median(ts2), 2)})
    result = {"env": env, "repeats": args.repeats, "rows": rows}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        from pathlib import Path
        Path(args.out).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
