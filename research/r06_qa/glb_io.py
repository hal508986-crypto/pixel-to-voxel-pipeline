"""GLB からワールド空間（バインド姿勢）のメッシュを取り出す最小リーダー。pygltflib + numpy のみ。"""
from __future__ import annotations

import numpy as np
from pygltflib import GLTF2

_DT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_accessor(gltf: GLTF2, blob: bytes, idx: int) -> np.ndarray:
    acc = gltf.accessors[idx]
    bv = gltf.bufferViews[acc.bufferView]
    nc, dt = _NC[acc.type], _DT[acc.componentType]
    off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    item = np.dtype(dt).itemsize * nc
    stride = bv.byteStride or item
    if stride == item:
        arr = np.frombuffer(blob, dtype=dt, count=acc.count * nc, offset=off)
    else:
        raw = np.frombuffer(blob, dtype=np.uint8, count=stride * (acc.count - 1) + item, offset=off)
        arr = np.ascontiguousarray(np.lib.stride_tricks.as_strided(raw, (acc.count, item), (stride, 1))).view(dt)
    return arr.reshape(acc.count, nc) if nc > 1 else arr


def _local(node) -> np.ndarray:
    if node.matrix:
        return np.array(node.matrix, dtype=np.float64).reshape(4, 4).T
    t = np.array(node.translation or [0, 0, 0], dtype=np.float64)
    x, y, z, w = node.rotation or [0, 0, 0, 1]
    s = np.array(node.scale or [1, 1, 1], dtype=np.float64)
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * s
    M[:3, 3] = t
    return M


def world_mesh(gltf: GLTF2, blob: bytes) -> tuple[np.ndarray, np.ndarray]:
    """メッシュを持つ全ノードのバインド姿勢ワールド頂点と三角形を連結して返す。"""
    parent = {c: i for i, n in enumerate(gltf.nodes) for c in (n.children or [])}
    cache: dict[int, np.ndarray] = {}

    def W(i: int) -> np.ndarray:
        if i not in cache:
            cache[i] = (W(parent[i]) if i in parent else np.eye(4)) @ _local(gltf.nodes[i])
        return cache[i]

    vs, ts, base = [], [], 0
    for ni, node in enumerate(gltf.nodes):
        if node.mesh is None:
            continue
        for prim in gltf.meshes[node.mesh].primitives:
            if prim.mode not in (None, 4):
                continue
            p = read_accessor(gltf, blob, prim.attributes.POSITION).astype(np.float64)
            idx = (read_accessor(gltf, blob, prim.indices).astype(np.int64) if prim.indices is not None
                   else np.arange(len(p)))
            M = W(ni)
            vs.append(p @ M[:3, :3].T + M[:3, 3])
            ts.append(idx.reshape(-1, 3) + base)
            base += len(p)
    if not vs:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    return np.vstack(vs), np.vstack(ts)


def estimate_vox_per_meter(gltf: GLTF2, blob: bytes):
    """メッシュローカル頂点（回転前）が整列する既知の vox 密度のうち最小を返す。該当なしは None。"""
    import sys
    from pathlib import Path
    sc = str(Path(__file__).resolve().parents[2] / "scripts")
    if sc not in sys.path:
        sys.path.insert(0, sc)
    import gltf_rig_eval as gre
    pts = [read_accessor(gltf, blob, p.attributes.POSITION).astype(np.float64) for m in gltf.meshes for p in m.primitives]
    if not pts:
        return None
    return gre.estimate_vox_per_meter(np.vstack(pts))
