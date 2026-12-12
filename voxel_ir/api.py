"""バックエンド選択の入口: NumPy 参照実装が正、C++ はオプション（auto は安全に NumPy へ戻す）。"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from . import backend_cpp, custom_ops  # noqa: F401 - custom_op 登録のため
from .backend_numpy import CompiledVoxels, compile_ir_numpy


def compile_ir(
    doc: Dict[str, Any],
    param_overrides: Optional[Mapping[str, Any]] = None,
    backend: str = "auto",
) -> Tuple[CompiledVoxels, Dict[str, Any]]:
    """戻り値 (CompiledVoxels, info)。info = {backend, fallback_reason?}。

    backend: "numpy"（参照）/ "cpp"（非対応・未整備なら例外）/ "auto"（cpp を試し、だめなら numpy へ明示フォールバック）。
    """
    if backend not in ("numpy", "cpp", "auto"):
        raise ValueError(f"unknown backend: {backend}")
    if backend == "numpy":
        return compile_ir_numpy(doc, param_overrides), {"backend": "numpy"}
    ok, why = backend_cpp.cpp_available()
    if not ok:
        if backend == "cpp":
            raise backend_cpp.CppBuildError(why)
        return compile_ir_numpy(doc, param_overrides), {"backend": "numpy", "fallback_reason": f"cpp unavailable: {why}"}
    try:
        return backend_cpp.compile_ir_cpp(doc, param_overrides), {"backend": "cpp"}
    except backend_cpp.CppUnsupported as exc:
        if backend == "cpp":
            raise
        return compile_ir_numpy(doc, param_overrides), {"backend": "numpy", "fallback_reason": f"cpp unsupported: {exc}"}
