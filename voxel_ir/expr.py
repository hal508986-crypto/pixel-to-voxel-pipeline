"""Safe AST-based symbolic expression evaluator & deterministic PRNG for Voxel IR v1.1."""
from __future__ import annotations

import ast
import math
from typing import Any, Dict, List, Mapping, Union

MAX_EXPR_LEN = 512          # 式の最大文字数
MAX_EXPR_DEPTH = 32         # AST の最大深さ
MAX_POW_EXPONENT = 64.0     # べき乗の指数上限（9**9**9 型の資源枯渇を防ぐ）
MAX_ABS_VALUE = 1e12        # 数式結果の絶対値上限


class SafeExprError(ValueError):
    """式の構文・安全性・値域の違反。"""


class UnresolvedRefError(SafeExprError):
    """未解決のアンカー参照（依存順解決でのみ再試行対象）。"""


def _safe_pow(a: Any, b: Any) -> Any:
    if abs(float(b)) > MAX_POW_EXPONENT:
        raise SafeExprError(f"pow exponent too large: {b}")
    if abs(float(a)) > MAX_ABS_VALUE:
        raise SafeExprError(f"pow base too large: {a}")
    try:
        r = a ** b
    except (OverflowError, ZeroDivisionError) as exc:
        raise SafeExprError(f"pow failed: {exc}") from exc
    if isinstance(r, complex):
        raise SafeExprError("pow produced complex result")
    return r


def _ast_depth(node: ast.AST) -> int:
    return 1 + max((_ast_depth(c) for c in ast.iter_child_nodes(node)), default=0)


SAFE_FUNCS = {
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "clamp": lambda v, lo, hi: max(lo, min(hi, v)),
    "lerp": lambda a, b, t: a + (b - a) * t,
}

SAFE_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: _safe_pow,
}

SAFE_UNARYOPS = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
    ast.Not: lambda a: not a,
}

SAFE_CMPOPS = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
}


def eval_expr(
    val: Union[int, float, bool, str],
    params: Mapping[str, Any],
    anchors: Mapping[str, List[float]] | None = None,
) -> Any:
    if isinstance(val, (int, float, bool)):
        return val
    if not isinstance(val, str):
        raise SafeExprError(f"Unsupported expression type: {type(val)}")
    anchors = anchors or {}
    if len(val) > MAX_EXPR_LEN:
        raise SafeExprError(f"expr too long ({len(val)} > {MAX_EXPR_LEN})")
    try:
        tree = ast.parse(val, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise SafeExprError(f"Syntax error in expr '{val[:60]}': {exc}") from exc
    if _ast_depth(tree) > MAX_EXPR_DEPTH:
        raise SafeExprError(f"expr too deep (> {MAX_EXPR_DEPTH})")

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, bool)):
                return node.value
            raise SafeExprError(f"Disallowed constant: {node.value!r}")
        if isinstance(node, ast.Name):
            if node.id in params:
                return params[node.id]
            if node.id == "pi":
                return math.pi
            raise SafeExprError(f"Unknown symbol '{node.id}' in expr '{val}'")
        if isinstance(node, ast.Attribute):
            # Allow params.<name> (v1.1 LLM ergonomics: accepts both bare name and params.name)
            if isinstance(node.value, ast.Name) and node.value.id == "params":
                pname = node.attr
                if pname not in params:
                    raise SafeExprError(f"Unknown param '{pname}' in expr '{val}'")
                return params[pname]
            # Allow anchors.<name>.<x|y|z>
            if (
                isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "anchors"
            ):
                anc_name = node.value.attr
                axis = node.attr
                if anc_name not in anchors:
                    raise UnresolvedRefError(f"Unknown anchor '{anc_name}' in expr '{val}'")
                idx_map = {"x": 0, "y": 1, "z": 2}
                if axis not in idx_map:
                    raise SafeExprError(f"Invalid anchor axis '{axis}' in expr '{val}'")
                return float(anchors[anc_name][idx_map[axis]])
            raise SafeExprError(f"Disallowed attribute access in expr '{val}'")
        if isinstance(node, ast.BinOp):
            fn = SAFE_BINOPS.get(type(node.op))
            if fn is None:
                raise SafeExprError(f"Disallowed operator {type(node.op)} in '{val}'")
            return fn(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp):
            fn = SAFE_UNARYOPS.get(type(node.op))
            if fn is None:
                raise SafeExprError(f"Disallowed unary operator {type(node.op)} in '{val}'")
            return fn(_eval(node.operand))
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                fn = SAFE_CMPOPS.get(type(op))
                if fn is None:
                    raise SafeExprError(f"Disallowed compare op {type(op)} in '{val}'")
                right = _eval(comp)
                if not fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(_eval(v) for v in node.values)
            if isinstance(node.op, ast.Or):
                return any(_eval(v) for v in node.values)
            raise SafeExprError(f"Disallowed bool op in '{val}'")
        if isinstance(node, ast.IfExp):
            return _eval(node.body) if _eval(node.test) else _eval(node.orelse)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCS:
                raise SafeExprError(f"Disallowed function call in '{val}'")
            args = [_eval(a) for a in node.args]
            return SAFE_FUNCS[node.func.id](*args)
        raise SafeExprError(f"Disallowed AST node {type(node).__name__} in '{val}'")

    try:
        out = _eval(tree)
    except ZeroDivisionError as exc:
        raise SafeExprError(f"division by zero in expr '{val}'") from exc
    except (OverflowError, ValueError, TypeError) as exc:
        if isinstance(exc, SafeExprError):
            raise
        raise SafeExprError(f"math error in expr '{val}': {exc}") from exc
    if isinstance(out, bool):
        return out
    if not isinstance(out, (int, float)) or not math.isfinite(out) or abs(out) > MAX_ABS_VALUE:
        raise SafeExprError(f"non-finite or out-of-range result in expr '{val}'")
    return out


def eval_vec3(
    vec: List[Any],
    params: Mapping[str, Any],
    anchors: Mapping[str, List[float]] | None = None,
) -> List[float]:
    return [float(eval_expr(v, params, anchors)) for v in vec]


def resolve_params(
    param_specs: Mapping[str, Dict[str, Any]] | None,
    overrides: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    """型変換・範囲検査つきでパラメータを解決する。未知の上書きキーはエラー。"""
    out: Dict[str, Any] = {}
    specs = param_specs or {}
    overrides = overrides or {}
    unknown = set(overrides) - set(specs)
    if unknown:
        raise SafeExprError(f"unknown param override(s): {sorted(unknown)}")
    for name, spec in specs.items():
        val = overrides.get(name, spec["default"])
        ptype = spec.get("type", "number")
        if ptype == "integer":
            val = int(round(float(val)))
        elif ptype == "number":
            val = float(val)
        elif ptype == "boolean":
            val = bool(val)
        if ptype in ("integer", "number"):
            if not math.isfinite(float(val)):
                raise SafeExprError(f"param '{name}' is not finite")
            if "min" in spec and val < spec["min"]:
                raise SafeExprError(f"param '{name}'={val} below min {spec['min']}")
            if "max" in spec and val > spec["max"]:
                raise SafeExprError(f"param '{name}'={val} above max {spec['max']}")
        out[name] = val
    return out


def resolve_anchors(
    anchor_defs: Mapping[str, List[Any]] | None,
    params: Mapping[str, Any],
    existing: Mapping[str, List[float]] | None = None,
) -> Dict[str, List[float]]:
    """Topologically resolve anchor definitions (detecting cyclic references)."""
    resolved: Dict[str, List[float]] = dict(existing or {})
    pending = dict(anchor_defs or {})
    for _ in range(len(pending) + 2):
        if not pending:
            break
        progressed = False
        for name in list(pending.keys()):
            try:
                resolved[name] = eval_vec3(pending[name], params, resolved)
                del pending[name]
                progressed = True
            except UnresolvedRefError:
                continue
        if not progressed:
            raise SafeExprError(f"Unresolvable or cyclic anchors: {sorted(pending.keys())}")
    return resolved


def fnv1a_32(text: str) -> int:
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


class SplitMix32:
    """Cross-language deterministic PRNG (Python/JS/C++ bit-exact)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & 0xFFFFFFFF

    def next_u32(self) -> int:
        self.state = (self.state + 0x9E3779B9) & 0xFFFFFFFF
        z = self.state
        z = ((z ^ (z >> 16)) * 0x85EBCA6B) & 0xFFFFFFFF
        z = ((z ^ (z >> 13)) * 0xC2B2AE35) & 0xFFFFFFFF
        return (z ^ (z >> 16)) & 0xFFFFFFFF

    def next_float(self) -> float:
        return self.next_u32() / 4294967296.0
