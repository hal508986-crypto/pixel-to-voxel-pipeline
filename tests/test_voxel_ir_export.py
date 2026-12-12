"""Voxel IR → 既存パイプライン接続（座標変換・.vox 往復・Froxel GLB・品質ゲート）のテスト。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from voxel_ir.backend_numpy import compile_ir_numpy  # noqa: E402
from voxel_ir.export import compiled_to_vox_grid, export_static_glb, froxel_available  # noqa: E402

SAMPLE = ROOT / "assets_ir" / "samples" / "tower_sample.ir.json"


def _compiled():
    return compile_ir_numpy(json.loads(SAMPLE.read_text(encoding="utf-8")))


def test_vox_grid_axis_mapping_front_is_minus_y_up_is_plus_z():
    c = _compiled()
    g, palette = compiled_to_vox_grid(c)
    gx, gy, gz = c.occ.shape
    assert g.shape == (gx, gz, gy)  # vox (x, y=back, z=up) = IR (x, z, y)
    assert int((g > 0).sum()) == int(c.occ.sum())
    # IR の最下層(y=0) は vox の z=0 に載る
    assert (g[:, :, 0] > 0).any()
    # 前(+Z)は vox の -Y 側 (インデックス小): IR z -> vox y = gz-1-z
    iz = np.argwhere(c.occ)[:, 2]
    vy = np.argwhere(g > 0)[:, 1]
    assert sorted(iz.tolist()) == sorted((gz - 1 - vy).tolist())
    assert len(palette) >= 2 and palette[0] == (0xC8, 0xB4, 0xA0)


def test_vox_roundtrip_via_existing_vox_io(tmp_path):
    from vox_io import read_vox, write_vox
    c = _compiled()
    g, palette = compiled_to_vox_grid(c)
    p = tmp_path / "t.vox"
    write_vox(p, g, palette)
    g2, pal2, _ = read_vox(p)
    # 読み戻しは bbox へ詰める場合があるので占有数と色集合で比較
    assert int((g2 > 0).sum()) == int((g > 0).sum())
    assert set(np.unique(g2[g2 > 0])) == set(np.unique(g[g > 0]))


@pytest.mark.skipif(not froxel_available(), reason="Froxel / gltf-validator が未整備")
def test_static_glb_passes_existing_quality_gate(tmp_path):
    c = _compiled()
    res = export_static_glb(c, tmp_path / "tower")
    deep = res["quality"]
    assert deep["khronos_errors"] == 0 and deep["khronos_warnings"] == 0
    assert deep["normals_valid"] is True
    assert deep["cross_bone_merged_triangles"] == 0 and deep["non_rigid_vertices"] == 0
    # 接地 Y=0、XZ 中央、寸法は density_tier(24 vox/m) 由来
    assert abs(res["world_min"][1]) < 1e-4
    assert abs(res["world_min"][0] + res["world_max"][0]) < 1e-3
    h_vox = np.nonzero(c.occ.any(axis=(0, 2)))[0]
    assert abs((res["world_max"][1] - res["world_min"][1]) - (h_vox.max() - h_vox.min() + 1) / 24.0) < 1e-3
    # NEAREST + CLAMP_TO_EDGE
    import pygltflib
    gl = pygltflib.GLTF2().load(str(res["glb_path"]))
    s = gl.samplers[0]
    assert (s.magFilter, s.minFilter, s.wrapS, s.wrapT) == (9728, 9728, 33071, 33071)
    # ソケットは sidecar に出力される
    meta = json.loads(Path(res["meta_path"]).read_text(encoding="utf-8"))
    top = meta["sockets_m"]["top"]  # IR 座標 (0,16,0) → 接地・XZ 中央後の GLB メートル
    assert abs(top[0]) < 1e-3 and abs(top[2]) < 1e-3 and abs(top[1] - 16 / 24.0) < 1e-3
    assert meta["sha256"] and meta["density_tier"] == 24
