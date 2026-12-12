"""MassPack M1 共通スカルプト・メタデータ・ハッシュユーティリティ。"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Tuple

import numpy as np

from core.asset_io import PartVoxelData
from core.base_ref import (
    BASE_REVISION,
    SPACE_ARM_LOCAL_L,
    SPACE_ARM_LOCAL_R,
    SPACE_BODY_WORLD,
    TARGET_BASE_ID,
)
from core.sculpt_lib import SparsePartBuilder, _dilate_3d_cross, _dilate_xy, _front_surface_y

__all__ = [
    "SparsePartBuilder",
    "_dilate_xy",
    "_dilate_3d_cross",
    "_front_surface_y",
    "compute_params_hash",
    "compute_vdata_revision",
    "build_masspack_meta",
    "add_tapered_strand",
    "add_tube_chain",
    "build_symmetric_incompat",
]


def compute_params_hash(params: Dict[str, Any]) -> str:
    raw = json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def compute_vdata_revision(vdata: PartVoxelData, params_hash: str) -> str:
    h = hashlib.sha256()
    h.update(params_hash.encode("ascii"))
    for arr in (
        vdata.coords,
        vdata.mat_id,
        vdata.bias,
        vdata.fixed_pal,
        vdata.bone_id,
        vdata.space_id,
        vdata.hide_coords,
        vdata.hide_bone_id,
        vdata.hide_space_id,
    ):
        h.update(np.ascontiguousarray(arr).tobytes())
    return f"m1_{h.hexdigest()[:12]}"


def build_masspack_meta(
    spec: Dict[str, Any],
    vdata: PartVoxelData,
    bones: List[str],
    coordinate_space: str,
    origin: List[float],
    color_categories: List[str],
    clipping_notes: str,
    socket: str | None = None,
    hide_mask_ref: str | None = None,
) -> Dict[str, Any]:
    aid = spec["asset_id"]
    params_sha = compute_params_hash(spec.get("params", {}))
    rev = compute_vdata_revision(vdata, params_sha)
    incompat_assets = sorted(set(spec.get("incompatible_with", [])))
    palette_behavior = spec.get("palette_behavior") or {
        "primary_swappable": True,
        "uses_fixed_colors": "FixedColor" in color_categories,
        "palette_channels": color_categories,
        "recolor_resilience": "high",
    }
    return {
        "asset_id": aid,
        "display_name": spec["display_name"],
        "schema_version": "1.1.0",
        "target_base_id": TARGET_BASE_ID,
        "target_base_revision": BASE_REVISION,
        "category": spec["category"],
        "slot": spec["slot"],
        "compose_mode": spec["compose_mode"],
        "bones": bones,
        "socket": socket,
        "coordinate_space": coordinate_space,
        "origin": [float(v) for v in origin],
        "vox_per_meter": 70.0,
        "geometry_ref": f"{aid}.npz",
        "hide_mask_ref": hide_mask_ref,
        "color_categories": color_categories,
        "palette_behavior": palette_behavior,
        "style_tags": list(spec.get("style_tags", [])),
        "silhouette_tags": list(spec.get("silhouette_tags", [])),
        "interference_tags": list(spec.get("interference_tags", [])),
        "compatible_with": list(spec.get("compatible_with", [])),
        "incompatible_with": incompat_assets,
        "recommended_jobs": list(spec.get("recommended_jobs", [])),
        "conflicts": {
            "incompatible_slots": [],
            "incompatible_assets": incompat_assets,
            "clipping_notes": clipping_notes,
        },
        "priority": int(spec["priority"]),
        "authoring_round": spec.get("authoring_round", "Final"),
        "revision": rev,
        "status": spec.get("status", "final"),
        "generator": {
            "module": spec["generator_module"],
            "function": spec["generator_fn"],
            "spec_ref": f"categories/{spec['category']}/specs/{aid}.spec.json",
            "params_sha256": params_sha,
        },
        "tags": sorted(set([spec["category"], spec["slot"], spec["compose_mode"], "masspack_m1"] + list(spec.get("style_tags", [])))),
        "stats": {
            "voxels": vdata.voxel_count(),
            "hide_mask_voxels": vdata.hide_count(),
        },
    }


def add_tapered_strand(
    b: SparsePartBuilder,
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    z_bot: int,
    z_top: int,
    bone: str,
    mat_id: int,
    bias: float = 0.06,
    taper_bottom: bool = True,
) -> None:
    """2-vox基準の立体毛束・布垂れ（先端テーパー付き）。"""
    z_mid = z_bot + (2 if taper_bottom and (z_top - z_bot) >= 4 else 0)
    b.set_box(SPACE_BODY_WORLD, x0, y0, z_mid, x1, y1, z_top, bone, mat_id, bias=bias)
    if z_mid > z_bot and (x1 - x0) >= 2:
        tx0 = x0 + (1 if (x1 - x0) >= 3 else 0)
        tx1 = x1 - (1 if (x1 - x0) >= 4 else 0)
        b.set_box(SPACE_BODY_WORLD, tx0, y0, z_bot, tx1, y1, z_mid, bone, mat_id, bias=bias - 0.08)


def add_tube_chain(
    b: SparsePartBuilder,
    pts: List[Tuple[float, float, float, float]],
    bone: str,
    mat_id: int,
    bias: float = 0.04,
) -> None:
    """(x, y, z, radius) の制御点列を楕円球補間で繋ぎ、三つ編み・ポニーテール・ストラップを造形する。"""
    for i in range(len(pts) - 1):
        x0, y0, z0, r0 = pts[i]
        x1, y1, z1, r1 = pts[i + 1]
        steps = max(2, int(np.ceil(np.linalg.norm([x1 - x0, y1 - y0, z1 - z0]) * 1.4)))
        for s in range(steps + 1):
            t = s / float(steps)
            cx = x0 + (x1 - x0) * t
            cy = y0 + (y1 - y0) * t
            cz = z0 + (z1 - z0) * t
            r = r0 + (r1 - r0) * t
            b.set_ellipsoid(SPACE_BODY_WORLD, cx, cy, cz, r, r, r, bone, mat_id, bias=bias)


def build_symmetric_incompat(specs: List[Dict[str, Any]]) -> None:
    """全スペック間の incompatible_with を対称に正規化する。"""
    by_id = {s["asset_id"]: s for s in specs}
    for s in specs:
        aid = s["asset_id"]
        for other in list(s.get("incompatible_with", [])):
            if other in by_id:
                oth_list = by_id[other].setdefault("incompatible_with", [])
                if aid not in oth_list:
                    oth_list.append(aid)
    for s in specs:
        if "incompatible_with" in s:
            s["incompatible_with"] = sorted(set(s["incompatible_with"]))
