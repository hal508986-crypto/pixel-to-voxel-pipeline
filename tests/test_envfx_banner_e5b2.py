"""旗の固定部分と布の変形を実素材で検証する。"""
import json
import sys
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from build_envfx_banner_e5b2 import SOURCE, build_banner
from envfx_foliage import foliage_offset
from run_phase6_mesh_opt import _read_accessor_np


def test_banner_geometry_and_wind(tmp_path):
    dst = build_banner(tmp_path)
    old, new = (GLTF2().load(str(p)) for p in (SOURCE, dst))
    a, b = old.meshes[0].primitives[0], new.meshes[0].primitives[0]
    read = lambda glb, i: _read_accessor_np(glb, glb.binary_blob(), i)
    assert new.binary_blob()[:len(old.binary_blob())] == old.binary_blob()
    for key in ('POSITION', 'NORMAL', 'TEXCOORD_0', 'COLOR_0'):
        index = getattr(a.attributes, key, None)
        if index is not None:
            assert np.array_equal(read(old, index), read(new, getattr(b.attributes, key)))
    assert np.array_equal(read(old, a.indices), read(new, b.indices))
    assert old.materials == new.materials
    p, uv = read(new, b.attributes.POSITION), read(new, b.attributes.TEXCOORD_1)
    tri = read(new, b.indices).reshape(-1, 3)
    assert (len(p), len(tri)) == (684, 392)
    params = json.loads(dst.with_suffix('.envfx.json').read_text(encoding='utf-8'))['parameters']['foliage']
    assert np.all(uv == 0)
    edges = np.unique(np.sort(np.concatenate((tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]])), axis=1), axis=0)
    lengths = np.linalg.norm(p[edges[:, 0]] - p[edges[:, 1]], axis=1)
    normal = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    max_move = 0
    for t in np.linspace(0, 4, 17):
        for direction in ((1, 0), (0, 1), (1, 1), (-1, 1)):
            delta = foliage_offset(p, uv[:, 0].astype(int), uv[:, 1], params, time=t, strength=1, direction=direction, radius=2)
            assert np.all(delta[p[:, 1] >= 32 / 24] == 0)
            max_move = max(max_move, float(np.linalg.norm(delta, axis=1).max()))
            moved = p + delta
            strain = np.linalg.norm(moved[edges[:, 0]] - moved[edges[:, 1]], axis=1) / lengths - 1
            assert np.max(np.abs(strain)) < 0.06
            n = np.cross(moved[tri[:, 1]] - moved[tri[:, 0]], moved[tri[:, 2]] - moved[tri[:, 0]])
            assert np.all(np.einsum('ij,ij->i', normal, n) > 0)
    assert max_move > 0.005
