"""R06-S02: L1 幾何（ミクセル・格子連結成分・接地）。合成ボクセルで契約を固定する。"""
import numpy as np

from research.r06_qa import l1_geometry as g
from research.r06_qa.voxel_mesh import voxels_to_mesh

VPM = 70.0


def _box(x0, y0, z0, nx, ny, nz):
    return {(x0 + i, y0 + j, z0 + k) for i in range(nx) for j in range(ny) for k in range(nz)}


def _rot_y(v, deg):
    a = np.radians(deg)
    R = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    return v @ R.T


def test_clean_mesh_has_zero_mixel():
    v, t = voxels_to_mesh(_box(0, 0, 0, 5, 8, 3), VPM)
    assert g.mixel_stats(v, t, VPM)["mixel_ratio"] == 0.0


def test_mixel_is_rotation_invariant():
    v, t = voxels_to_mesh(_box(0, 0, 0, 5, 8, 3), VPM)
    assert g.mixel_stats(_rot_y(v, 37.0), t, VPM)["mixel_ratio"] == 0.0


def test_scale_mismatch_is_detected():
    v, t = voxels_to_mesh(_box(0, 0, 0, 5, 8, 3), VPM)
    assert g.mixel_stats(v * 1.37, t, VPM)["mixel_ratio"] > 0.3


def test_edge_touching_cubes_are_one_component():
    v, t = voxels_to_mesh({(0, 0, 0), (1, 1, 0)}, VPM)
    assert g.lattice_components(v, t, VPM)["count"] == 1


def test_gap_makes_floating_component():
    v, t = voxels_to_mesh(_box(0, 0, 0, 3, 3, 3) | {(6, 6, 6)}, VPM)
    c = g.lattice_components(v, t, VPM)
    assert c["count"] == 2 and c["detached_triangle_ratio"] > 0


def test_thin_long_blade_is_single_component_at_native_pitch():
    # 80 vox 長の 1x1 断面の剣。粗格子では分断されるがネイティブ格子では連結（PoC の偽陽性ケース）
    v, t = voxels_to_mesh({(0, y, 0) for y in range(80)} | _box(-2, 0, 0, 5, 1, 1), VPM)
    assert g.lattice_components(v, t, VPM)["count"] == 1


def test_rotated_assembly_stays_connected():
    v, t = voxels_to_mesh(_box(0, 0, 0, 3, 3, 3) | _box(3, 0, 0, 3, 3, 3), VPM)
    assert g.lattice_components(_rot_y(v, 20.0), t, VPM)["count"] == 1


def test_grounding_levels():
    assert g.grounding_level(0.0, tol_ok=0.015, tol_fail=0.05) == "ok"
    assert g.grounding_level(0.03, tol_ok=0.015, tol_fail=0.05) == "drift"
    assert g.grounding_level(-0.2, tol_ok=0.015, tol_fail=0.05) == "violation"


def test_leg_mode_flags_sloped_faces_but_lattice_mode_accepts_them():
    # 45° 斜面（頂点は格子上）。リグ付き用の脚長方式は偽陽性になるため、静的プロップは lattice 方式を使う
    vpm = 24.0
    v = np.array([[0, 0, 0], [1, 1, 0], [0, 0, 1], [2, 1, 0], [0, 0, 0], [0, 0, 1]], dtype=float) / vpm
    t = np.array([[0, 1, 2], [4, 3, 5]])
    assert g.mixel_stats(v, t, vpm)["mixel_ratio"] > 0.0
    assert g.lattice_alignment_stats(v, vpm)["mixel_ratio"] == 0.0


def test_lattice_mode_detects_scale_mismatch_on_static_mesh():
    v, t = voxels_to_mesh(_box(0, 0, 0, 5, 8, 3) | _box(5, 0, 0, 2, 2, 2), VPM)
    assert g.lattice_alignment_stats(v, VPM)["mixel_ratio"] == 0.0
    assert g.lattice_alignment_stats(v * 1.37, VPM)["mixel_ratio"] > 0.3


def test_lattice_mode_tolerates_half_voxel_origin_offset():
    v, _ = voxels_to_mesh(_box(0, 0, 0, 4, 4, 4), VPM)
    assert g.lattice_alignment_stats(v + 0.5 / VPM, VPM)["mixel_ratio"] == 0.0
