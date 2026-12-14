"""Automated regression tests for research/mob_soldiers."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Tuple

import numpy as np
import pygltflib
import pytest
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_phase6_mesh_opt import inspect_glb_deep
from research.mob_soldiers.palettes import FACTION_PRESETS, swap_glb_faction
from research.mob_soldiers.parts import ALL_CLASSES, INFANTRY_PHASE1
from research.mob_soldiers.build_mobs import build_mob_glb


def _read_mesh_geometry_signature(glb_path: Path) -> Tuple[list, bytes]:
    """Return per-primitive raw geometry bytes (POS/NRM/UV/IDX) and embedded PNG bytes."""
    gltf = pygltflib.GLTF2().load(str(glb_path))
    blob = gltf.binary_blob()
    sigs = []
    for prim in gltf.meshes[0].primitives:
        prim_bytes = []
        for acc_idx in (
            prim.attributes.POSITION,
            prim.attributes.NORMAL,
            prim.attributes.TEXCOORD_0,
            prim.indices,
        ):
            acc = gltf.accessors[acc_idx]
            bv = gltf.bufferViews[acc.bufferView]
            off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
            prim_bytes.append(blob[off : off + bv.byteLength])
        sigs.append(tuple(prim_bytes))
    img_bv = gltf.bufferViews[gltf.images[0].bufferView]
    img_off = img_bv.byteOffset or 0
    png_bytes = blob[img_off : img_off + img_bv.byteLength]
    return sigs, png_bytes


def _check_glb_contract(glb_path: Path, expected_y_min_tol: float = 1e-4) -> dict:
    gltf = pygltflib.GLTF2().load(str(glb_path))
    assert len(gltf.animations or []) == 0, "Expected static GLB with 0 animations"
    assert len(gltf.skins or []) == 0, "Expected static GLB with 0 skins"
    assert len(gltf.samplers or []) == 1
    smp = gltf.samplers[0]
    assert smp.magFilter == 9728 and smp.minFilter == 9728, "Palette texture must use NEAREST filtering"
    assert smp.wrapS == 33071 and smp.wrapT == 33071, "Palette texture must use CLAMP_TO_EDGE"

    blob = gltf.binary_blob()
    y_min = float("inf")
    y_max = float("-inf")
    for prim in gltf.meshes[0].primitives:
        acc_pos = gltf.accessors[prim.attributes.POSITION]
        acc_idx = gltf.accessors[prim.indices]
        assert acc_idx.componentType == 5123, "Indices must be uint16 (UNSIGNED_SHORT)"
        bv = gltf.bufferViews[acc_pos.bufferView]
        pts = np.frombuffer(blob, dtype=np.float32, count=acc_pos.count * 3, offset=bv.byteOffset or 0).reshape(-1, 3)
        y_min = min(y_min, float(pts[:, 1].min()))
        y_max = max(y_max, float(pts[:, 1].max()))

    assert abs(y_min) <= expected_y_min_tol, f"GLB not grounded at Y=0.0: {y_min}"

    report = inspect_glb_deep(glb_path)
    assert report["khronos_errors"] == 0, f"Khronos errors: {report}"
    assert report["khronos_warnings"] == 0, f"Khronos warnings: {report['khronos_sample_warnings']}"
    assert report["normals_valid"] is True
    assert report["normal_max_len_err"] < 1e-3
    assert report["texture_dims"] == [[256, 1]]
    report["y_min"] = y_min
    report["y_max"] = y_max
    return report


@pytest.mark.parametrize("soldier_class", ALL_CLASSES)
def test_all_11_classes_standard_empire_valid(tmp_path: Path, soldier_class: str) -> None:
    out_glb = tmp_path / f"{soldier_class}_standard_empire.glb"
    info = build_mob_glb(soldier_class, out_glb, faction="empire", tier="standard")
    rep = _check_glb_contract(out_glb)
    assert rep["triangles"] > 400
    assert info["vox_per_meter"] == 70.0
    # 3-head-tall infantry >= 1.55 m; mounted / banner / pike taller
    assert rep["y_max"] >= 1.55

    # Verify weapon/shield separation: no primitive mixes weapon/shield with body
    gltf = pygltflib.GLTF2().load(str(out_glb))
    part_names = [p.extras.get("part", "") for p in gltf.meshes[0].primitives if p.extras]
    assert any(n.startswith("body_") for n in part_names)
    if soldier_class != "archer":
        assert "weapon_r" in part_names
    else:
        assert "weapon_r" in part_names and "offhand_l" in part_names


@pytest.mark.parametrize("soldier_class", INFANTRY_PHASE1)
def test_phase1_light_tier_differs_and_valid(tmp_path: Path, soldier_class: str) -> None:
    std_glb = tmp_path / f"{soldier_class}_std.glb"
    light_glb = tmp_path / f"{soldier_class}_light.glb"
    std_info = build_mob_glb(soldier_class, std_glb, faction="empire", tier="standard")
    light_info = build_mob_glb(soldier_class, light_glb, faction="empire", tier="light")
    _check_glb_contract(light_glb)
    assert (std_info["triangles"] != light_info["triangles"]) or (std_info["size_m"] != light_info["size_m"])


def test_faction_palette_swap_preserves_geometry_changes_texture(tmp_path: Path) -> None:
    base_glb = tmp_path / "swordsman_empire.glb"
    build_mob_glb("swordsman", base_glb, faction="empire", tier="standard")
    base_sig, base_png = _read_mesh_geometry_signature(base_glb)
    base_pixels = np.asarray(Image.open(io.BytesIO(base_png)).convert("RGBA"))

    for faction in FACTION_PRESETS:
        if faction == "empire":
            continue
        # 1. Direct build with different faction
        direct_glb = tmp_path / f"swordsman_{faction}_direct.glb"
        build_mob_glb("swordsman", direct_glb, faction=faction, tier="standard")
        _check_glb_contract(direct_glb)
        dir_sig, dir_png = _read_mesh_geometry_signature(direct_glb)
        assert dir_sig == base_sig, f"Geometry changed for direct faction {faction}"
        dir_pixels = np.asarray(Image.open(io.BytesIO(dir_png)).convert("RGBA"))
        assert not np.array_equal(dir_pixels, base_pixels), f"Palette identical for {faction}"

        # 2. In-place swap_glb_faction
        swapped_glb = tmp_path / f"swordsman_{faction}_swap.glb"
        swap_glb_faction(base_glb, swapped_glb, faction)
        _check_glb_contract(swapped_glb)
        swp_sig, swp_png = _read_mesh_geometry_signature(swapped_glb)
        assert swp_sig == base_sig, f"Geometry changed after swap_glb_faction({faction})"
        swp_pixels = np.asarray(Image.open(io.BytesIO(swp_png)).convert("RGBA"))
        assert np.array_equal(swp_pixels, dir_pixels)
