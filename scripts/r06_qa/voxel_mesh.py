"""ボクセル集合 → 三角形メッシュ（露出面のみ・1 面 2 三角形）。テストと合成欠陥の生成に使う。"""
from __future__ import annotations

import numpy as np

_FACES = (
    ((1, 0, 0), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))),
    ((-1, 0, 0), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
    ((0, 1, 0), ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0))),
    ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
    ((0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ((0, 0, -1), ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0))),
)


def voxels_to_mesh(voxels, vox_per_meter: float) -> tuple[np.ndarray, np.ndarray]:
    """voxels: {(i,j,k)}。戻り値は (verts[N,3] m, tris[M,3])。頂点は面ごとに独立（シェーディング境界を持つ実出力と同形）。"""
    vs: list = []
    ts: list = []
    occ = set(map(tuple, voxels))
    for (i, j, k) in sorted(occ):
        for (dx, dy, dz), quad in _FACES:
            if (i + dx, j + dy, k + dz) in occ:
                continue
            base = len(vs)
            vs.extend([(i + a, j + b, k + c) for a, b, c in quad])
            ts.extend([(base, base + 1, base + 2), (base, base + 2, base + 3)])
    if not vs:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    return np.asarray(vs, dtype=np.float64) / vox_per_meter, np.asarray(ts, dtype=np.int64)
