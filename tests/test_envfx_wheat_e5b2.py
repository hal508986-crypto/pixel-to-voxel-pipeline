"""麦の実データと W1 の固定・変形契約。"""
import json
import sys
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from envfx_foliage import foliage_offset
from run_phase6_mesh_opt import _read_accessor_np
from build_envfx_wheat_e5b2 import SOURCE, build_wheat


def test_wheat_tip_moves_visibly_in_strong_wind(tmp_path):
    dst = build_wheat(tmp_path)
    glb = GLTF2().load(str(dst))
    primitive = glb.meshes[0].primitives[0]
    p = _read_accessor_np(glb, glb.binary_blob(), primitive.attributes.POSITION)
    uv = _read_accessor_np(glb, glb.binary_blob(), primitive.attributes.TEXCOORD_1)
    params = json.loads(dst.with_suffix('.envfx.json').read_text(encoding='utf-8'))['parameters']['foliage']
    radius = np.linalg.norm(p - params['crown_pivot'], axis=1).max()
    tip = p[:, 1] >= p[:, 1].max() - 1e-6
    peak = 0.0
    for angle in np.arange(8) * np.pi / 4:
        direction = (np.cos(angle), np.sin(angle))
        for t in np.linspace(0, 4, 33):
            delta = foliage_offset(p, uv[:, 0].astype(int), uv[:, 1], params, time=t,
                                   strength=1, direction=direction, radius=radius)
            peak = max(peak, np.linalg.norm(delta[tip], axis=1).max())
    assert peak >= 0.012, f'穂先変位 {peak * 1000:.2f} mm'


def test_wheat_source_preserved_and_deformation_safe(tmp_path):
    dst = build_wheat(tmp_path)
    old, new = (GLTF2().load(str(p)) for p in (SOURCE, dst))
    a, b = old.meshes[0].primitives[0], new.meshes[0].primitives[0]
    assert new.binary_blob()[:len(old.binary_blob())] == old.binary_blob()
    read = lambda glb, i: _read_accessor_np(glb, glb.binary_blob(), i)
    for key in ("POSITION", "NORMAL", "TEXCOORD_0", "COLOR_0"):
        index = getattr(a.attributes, key, None)
        if index is not None:
            assert np.array_equal(read(old, index), read(new, getattr(b.attributes, key)))
    assert np.array_equal(read(old, a.indices), read(new, b.indices))
    assert old.materials == new.materials
    p = read(new, b.attributes.POSITION)
    uv = read(new, b.attributes.TEXCOORD_1)
    tri = read(new, b.indices).reshape(-1, 3)
    assert len(p) == 3660 and len(tri) == 2080
    assert np.all(uv == 0)
    params = json.loads(dst.with_suffix('.envfx.json').read_text(encoding='utf-8'))['parameters']['foliage']
    radius = np.linalg.norm(p - params['crown_pivot'], axis=1).max()
    edges = np.unique(np.sort(np.concatenate((tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]])), axis=1), axis=0)
    lengths = np.linalg.norm(p[edges[:, 0]] - p[edges[:, 1]], axis=1)
    normal = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    # 6% は面の形状を保つ既存の上限。方向と時刻を広げても緩めない。
    for t in np.linspace(0, 4, 33):
        for angle in np.arange(8) * np.pi / 4:
            direction = (np.cos(angle), np.sin(angle))
            delta = foliage_offset(p, uv[:, 0].astype(int), uv[:, 1], params, time=t, strength=1, direction=direction, radius=radius)
            assert np.all(delta[p[:, 1] <= 0] == 0)
            moved = p + delta
            strain = np.linalg.norm(moved[edges[:, 0]] - moved[edges[:, 1]], axis=1) / lengths - 1
            assert np.max(np.abs(strain)) < 0.06
            moved_normal = np.cross(moved[tri[:, 1]] - moved[tri[:, 0]], moved[tri[:, 2]] - moved[tri[:, 0]])
            assert np.all(np.einsum('ij,ij->i', normal, moved_normal) > 0)
    assert np.any(delta[p[:, 1] > 0] != 0)
