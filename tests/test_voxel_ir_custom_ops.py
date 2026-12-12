"""汎用 custom_op（前面ビットマップデカール）のテスト。"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from voxel_ir.api import compile_ir  # noqa: E402
from voxel_ir.backend_numpy import compile_ir_numpy, occupancy_sha256  # noqa: E402

OP = "voxel_ops.surface.front_decal@1.0"


def _doc(args):
    return {
        "ir_version": "1.1", "asset_id": "decal_test", "seed": 5,
        "space": {"density_tier": 24, "grid_shape": [32, 32, 32], "grounding": "y0"},
        "palette": {"body": {"hex": "#4080C0"}, "dark": {"hex": "#101020"}, "white": {"hex": "#F0F0F0"}},
        "nodes": [
            {"id": "ball", "kind": "primitive", "shape": "ellipsoid", "radii": [10, 10, 10], "material": "body",
             "transform": {"translate": [0, 12, 0]}},
            {"id": "face", "kind": "custom_op", "op_id": OP, "args": args, "order": 1},
        ],
    }


ARGS = {"rows": ["#.#", ".W."], "legend": {"#": "dark", "W": "white"}, "anchor": [0, 14], "depth": 1}


def test_decal_paints_front_surface_only_and_keeps_shape():
    base = compile_ir_numpy(_doc({"rows": [], "legend": {}, "anchor": [0, 14], "depth": 1}))
    c = compile_ir_numpy(_doc(ARGS))
    assert np.array_equal(base.occ, c.occ), "デカールは形状（占有）を変えない"
    names = {n: i + 1 for i, n in enumerate(c.palette_names)}
    assert (c.pal_id == names["dark"]).sum() == 2 and (c.pal_id == names["white"]).sum() == 1
    zs = np.argwhere(c.pal_id == names["dark"])[:, 2]
    # 球の前面(+Z)側に載る: 中心 z 以上
    assert zs.min() >= 16


def test_decal_is_deterministic_and_cpp_hybrid_matches():
    h1 = occupancy_sha256(compile_ir_numpy(_doc(ARGS)))
    assert h1 == occupancy_sha256(compile_ir_numpy(copy.deepcopy(_doc(ARGS))))
    out, info = compile_ir(_doc(ARGS), backend="auto")
    assert occupancy_sha256(out) == h1


def test_decal_rejects_unknown_legend_and_ragged_rows():
    with pytest.raises(ValueError, match="legend"):
        compile_ir_numpy(_doc({"rows": ["#?"], "legend": {"#": "dark"}, "anchor": [0, 14]}))
    with pytest.raises(ValueError, match="same length"):
        compile_ir_numpy(_doc({"rows": ["##", "#"], "legend": {"#": "dark"}, "anchor": [0, 14]}))


def test_decal_outside_silhouette_is_ignored():
    c = compile_ir_numpy(_doc({"rows": ["#"], "legend": {"#": "dark"}, "anchor": [30, 14]}))
    names = {n: i + 1 for i, n in enumerate(c.palette_names)}
    assert (c.pal_id == names["dark"]).sum() == 0
