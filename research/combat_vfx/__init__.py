"""3 頭身ボクセル戦闘 VFX 隔離研究モジュール（PoC-0 / PoC-1）。"""
from __future__ import annotations

from .box16 import (
    Box16,
    check_vfx_stream_invariants,
    crossed_hits,
    ease_out3,
    hash01,
    pack_box16,
    unpack_box16,
    window,
)
from .extract_sweep import extract_sweep, extract_weapon_endpoints, list_clips
from .spec import load_vfx_spec, validate_vfx_spec
from .vfx_gate import (
    check_v0_structure,
    check_v1_geometry,
    check_v3_stream_and_hits,
    check_v3_temporal,
    check_v5_runtime,
    evaluate_vfx_gate,
)
from .vfx_ledger import distill_vfx_priors, iter_vfx_runs, record_vfx_run

__all__ = [
    "Box16",
    "pack_box16",
    "unpack_box16",
    "window",
    "ease_out3",
    "hash01",
    "crossed_hits",
    "check_vfx_stream_invariants",
    "extract_sweep",
    "extract_weapon_endpoints",
    "list_clips",
    "load_vfx_spec",
    "validate_vfx_spec",
    "check_v0_structure",
    "check_v1_geometry",
    "check_v3_temporal",
    "check_v3_stream_and_hits",
    "check_v5_runtime",
    "evaluate_vfx_gate",
    "record_vfx_run",
    "iter_vfx_runs",
    "distill_vfx_priors",
]
