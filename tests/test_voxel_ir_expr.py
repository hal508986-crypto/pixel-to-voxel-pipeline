"""Voxel IR 式評価器のテスト（安全性・上限・決定論）。"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from voxel_ir.expr import (  # noqa: E402
    MAX_EXPR_LEN,
    SafeExprError,
    SplitMix32,
    eval_expr,
    resolve_anchors,
    resolve_params,
)


def test_bare_and_params_prefix():
    p = {"a": 40.0, "b": 6.0}
    assert eval_expr("a * 0.5 + b", p) == 26.0
    assert eval_expr("params.a * 0.5 + params.b", p) == 26.0


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('echo x')",
        "().__class__",
        "[x for x in range(3)]",
        "(lambda: 1)()",
        "open('f')",
        "a.__class__",
        "'abc'",  # 文字列定数は数式として不可
    ],
)
def test_rejects_unsafe_expressions(expr):
    with pytest.raises(SafeExprError):
        eval_expr(expr, {"a": 1.0})


def test_pow_bomb_is_bounded():
    with pytest.raises(SafeExprError):
        eval_expr("9 ** 9 ** 9", {})
    with pytest.raises(SafeExprError):
        eval_expr("10 ** 400", {})


def test_expression_length_and_depth_limits():
    with pytest.raises(SafeExprError):
        eval_expr("1+" * (MAX_EXPR_LEN) + "1", {})
    with pytest.raises(SafeExprError):
        eval_expr("abs(" * 40 + "1" + ")" * 40, {})


def test_division_by_zero_is_safe_error():
    with pytest.raises(SafeExprError):
        eval_expr("1 / 0", {})


def test_non_finite_result_rejected():
    with pytest.raises(SafeExprError):
        eval_expr("sqrt(-1)", {})


def test_anchors_topological_and_cycle_detected():
    anc = resolve_anchors({"b": ["anchors.a.x + 1", 0, 0], "a": [2, 0, 0]}, {})
    assert anc["b"][0] == 3.0
    with pytest.raises(SafeExprError, match="cyclic"):
        resolve_anchors({"a": ["anchors.b.x", 0, 0], "b": ["anchors.a.x", 0, 0]}, {})


def test_anchor_real_error_is_not_masked_as_cycle():
    with pytest.raises(SafeExprError, match="1 / 0|division"):
        resolve_anchors({"a": ["1 / 0", 0, 0]}, {})


def test_resolve_params_type_and_range():
    specs = {"n": {"type": "integer", "default": 3, "min": 1, "max": 5}}
    assert resolve_params(specs, {"n": 4.4}) == {"n": 4}
    with pytest.raises(SafeExprError):
        resolve_params(specs, {"n": 9})
    with pytest.raises(SafeExprError):
        resolve_params(specs, {"unknown": 1})


def test_splitmix32_is_deterministic():
    a, b = SplitMix32(123), SplitMix32(123)
    assert [a.next_u32() for _ in range(5)] == [b.next_u32() for _ in range(5)]
    assert SplitMix32(0).next_u32() == 0x92CA2F0E  # 回帰固定値（参照値は実装で確定）
    assert 0.0 <= SplitMix32(1).next_float() < 1.0
    assert math.isfinite(SplitMix32(1).next_float())
