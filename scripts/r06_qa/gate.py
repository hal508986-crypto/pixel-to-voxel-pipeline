"""R06 品質評価のオーケストレータ。非補償型・Shadow Mode 対応。"""
from __future__ import annotations

import time
from pathlib import Path

from pygltflib import GLTF2

from . import EVALUATOR_VERSION, glb_io, l0_structure, l1_geometry, l3_motion, l5_runtime
from .profiles import load_profile
from .schema import LayerResult, build_report

LAYER_NOT_IMPLEMENTED = {
    "L2": "色彩・視認性は未実装（S03 で advisory として検討）",
    "L4": "視覚アンカー／VLM は任意のオフライン評価（未実施）",
}


def evaluate_asset(glb: str | Path, profile: str | dict, *, run_khronos: bool = True, inspector=None,
                   vox_per_meter: float | None = None) -> dict:
    t0 = time.perf_counter()
    glb = Path(glb)
    prof = dict(load_profile(profile) if isinstance(profile, str) else profile)
    if vox_per_meter is not None:
        prof["vox_per_meter"] = float(vox_per_meter)
    gltf = GLTF2().load(str(glb))
    verts, tris = glb_io.world_mesh(gltf, gltf.binary_blob())
    layers: list[LayerResult] = []
    layers.append(l0_structure.evaluate(glb, prof, inspector=inspector) if run_khronos
                  else LayerResult.skipped("L0", "run_khronos=False（Khronos・法線・骨境界は未実施）"))
    layers.append(l1_geometry.evaluate(verts, tris, prof))
    layers.append(LayerResult.skipped("L2", LAYER_NOT_IMPLEMENTED["L2"]))
    layers.append(l3_motion.evaluate(glb, prof) if gltf.animations else LayerResult.skipped("L3", "アニメーションなし"))
    layers.append(LayerResult.skipped("L4", LAYER_NOT_IMPLEMENTED["L4"]))
    layers.append(l5_runtime.evaluate(int(len(tris)), prof))
    rep = build_report(glb.stem, prof, layers, evaluator_version=EVALUATOR_VERSION,
                       promoted_codes=frozenset(prof.get("promoted_codes", [])),
                       total_ms=(time.perf_counter() - t0) * 1000)
    rep["vox_per_meter_used"] = prof["vox_per_meter"]
    return rep
