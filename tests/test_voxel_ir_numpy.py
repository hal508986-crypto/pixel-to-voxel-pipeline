"""Voxel IR NumPy 参照評価器のテスト（小規模モデル・決定論・境界・不正入力）。"""
from __future__ import annotations

import copy
import hashlib
import sys
from pathlib import Path

import jsonschema
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from voxel_ir.backend_numpy import (  # noqa: E402
    MAX_GRID_CELLS,
    CompiledVoxels,
    compile_ir_numpy,
    occupancy_sha256,
)
from voxel_ir.expr import SafeExprError  # noqa: E402


def _ir() -> dict:
    return {
        "ir_version": "1.1",
        "asset_id": "test_tower",
        "seed": 7,
        "space": {"density_tier": 24, "grid_shape": [32, 40, 32], "grounding": "y0"},
        "rig": {"default_bone": "Root", "bones": ["Root"], "sockets": {"top": [0, "params.h", 0]}},
        "params": {"h": {"type": "number", "default": 16.0, "min": 4, "max": 36}},
        "palette": {"stone": {"hex": "#C8B4A0"}, "orb": {"hex": "#5078C8"}},
        "nodes": [
            {
                "id": "body",
                "kind": "csg",
                "op": "smooth_union",
                "smooth_k": 1.5,
                "material": "stone",
                "children": [
                    {"id": "base", "kind": "primitive", "shape": "box", "size": [10, "params.h", 10],
                     "transform": {"translate": [0, "params.h * 0.5", 0]}, "material": "stone"},
                    {"id": "top", "kind": "primitive", "shape": "ellipsoid", "radii": [5, 5, 5],
                     "transform": {"translate": [0, "params.h + 3", 0]}, "material": "orb"},
                ],
            }
        ],
    }


def test_small_model_compiles_and_is_grounded():
    c = compile_ir_numpy(_ir())
    assert isinstance(c, CompiledVoxels)
    assert c.occ.any()
    ys = np.nonzero(c.occ.any(axis=(0, 2)))[0]
    assert ys.min() == 0, "y0 接地: 最下層が地面に接する"
    assert c.palette_names == ["stone", "orb"]
    assert c.sockets["top"] == [0.0, 16.0, 0.0]
    # 材質: 球体部（orb）が存在し、箱部（stone）が存在
    assert set(np.unique(c.pal_id[c.occ])) == {1, 2}


def test_deterministic_same_input_same_sha():
    a = occupancy_sha256(compile_ir_numpy(_ir()))
    b = occupancy_sha256(compile_ir_numpy(_ir()))
    assert a == b and len(a) == 64


def test_param_override_changes_volume_not_other_input():
    ir = _ir()
    small = compile_ir_numpy(ir, {"h": 8})
    big = compile_ir_numpy(ir, {"h": 28})
    assert big.occ.sum() > small.occ.sum()
    # 元の IR は変更されない
    assert ir["params"]["h"]["default"] == 16.0


def test_param_out_of_range_rejected():
    with pytest.raises(SafeExprError):
        compile_ir_numpy(_ir(), {"h": 99})


def test_schema_violation_rejected():
    bad = copy.deepcopy(_ir())
    bad["space"]["density_tier"] = 13
    with pytest.raises(jsonschema.ValidationError):
        compile_ir_numpy(bad)
    bad2 = copy.deepcopy(_ir())
    del bad2["nodes"]
    with pytest.raises(jsonschema.ValidationError):
        compile_ir_numpy(bad2)


def test_unknown_expression_symbol_rejected():
    bad = _ir()
    bad["nodes"][0]["children"][0]["size"] = [10, "nope", 10]
    with pytest.raises(SafeExprError):
        compile_ir_numpy(bad)


def test_unregistered_custom_op_rejected():
    bad = _ir()
    bad["nodes"].append({"id": "x", "kind": "custom_op", "op_id": "evil.op@1.0", "args": {}})
    with pytest.raises(KeyError, match="Unregistered"):
        compile_ir_numpy(bad)


def test_failed_constraint_rejected():
    ir = _ir()
    ir["constraints"] = [{"id": "h_small", "expr": "params.h < 10"}]
    with pytest.raises(ValueError, match="Constraint failed"):
        compile_ir_numpy(ir)


def test_grid_cell_cap_enforced():
    ir = _ir()
    ir["space"]["grid_shape"] = [512, 512, 512]
    assert 512 ** 3 > MAX_GRID_CELLS
    with pytest.raises(ValueError, match="grid"):
        compile_ir_numpy(ir)


def test_mirror_remaps_bones():
    ir = _ir()
    ir["rig"] = {"default_bone": "Root", "bones": ["Root", "Arm_L", "Arm_R"],
                 "bone_mirror_map": {"Arm_L": "Arm_R"}}
    ir["nodes"] = [{"id": "arm", "kind": "primitive", "shape": "box", "size": [4, 4, 4],
                    "transform": {"translate": [8, 10, 0]}, "bone": "Arm_L", "material": "stone",
                    "modifiers": [{"type": "mirror", "axes": ["x"], "pivot": [0, 0, 0]}]}]
    c = compile_ir_numpy(ir)
    names = {n: i + 1 for i, n in enumerate(c.bone_names)}
    gx = c.occ.shape[0]
    left = c.bone_id[: gx // 2][c.occ[: gx // 2]]
    right = c.bone_id[gx // 2 :][c.occ[gx // 2 :]]
    assert left.size and right.size
    assert set(np.unique(left)) == {names["Arm_R"]} or set(np.unique(right)) == {names["Arm_R"]}
    assert {names["Arm_L"], names["Arm_R"]} == set(np.unique(c.bone_id[c.occ])) - {0}


def test_sha_is_stable_across_processes():
    import subprocess, json
    code = (
        "import sys,json;sys.path.insert(0,r'%s');"
        "from voxel_ir.backend_numpy import compile_ir_numpy, occupancy_sha256;"
        "ir=json.loads(sys.stdin.read());print(occupancy_sha256(compile_ir_numpy(ir)))" % ROOT
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], input=__import__("json").dumps(_ir()),
                         capture_output=True, text=True, check=True).stdout.strip()
    assert out == occupancy_sha256(compile_ir_numpy(_ir()))
