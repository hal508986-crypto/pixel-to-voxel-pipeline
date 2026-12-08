"""部分フットプリントの静的 GLB を、タイル中心基準の本来の位置へ戻す。

`normalize_grid_glb_in_place` はジオメトリの bbox 中心を XZ 原点に置くため、旗や壁飾りのように
タイル内で偏ったプロップは壁の中心などへ寄ってしまう。ボクセル占有範囲から本来のずれを求めて頂点を戻す。
軸: ボクセル x → ワールド +X、ボクセル y（大きいほど北）→ ワールド -Z。
"""

import struct
from pathlib import Path

import numpy as np
import pygltflib


def pivot_shift_m(voxels: np.ndarray, tile_vox: int):
    """占有 bbox の中心が、タイル中心からどれだけずれているか（メートル、ワールド X/Z）。"""
    xs, ys, _ = np.nonzero(voxels)
    cx = (int(xs.min()) + int(xs.max()) + 1) / 2
    cy = (int(ys.min()) + int(ys.max()) + 1) / 2
    half = voxels.shape[0] / 2, voxels.shape[1] / 2
    return (cx - half[0]) / tile_vox, -(cy - half[1]) / tile_vox


def restore_tile_pivot(glb_path: Path, voxels: np.ndarray, tile_vox: int):
    """GLB の頂点を pivot_shift_m だけ動かし、accessor の min/max を float32 厳密値で更新する。"""
    dx, dz = pivot_shift_m(voxels, tile_vox)
    gltf = pygltflib.GLTF2().load(str(glb_path))
    blob = bytearray(gltf.binary_blob())
    seen = set()
    wmin = np.full(3, np.inf)
    wmax = np.full(3, -np.inf)
    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            index = prim.attributes.POSITION
            if index in seen:
                continue
            seen.add(index)
            acc = gltf.accessors[index]
            view = gltf.bufferViews[acc.bufferView]
            base = (view.byteOffset or 0) + (acc.byteOffset or 0)
            stride = view.byteStride or 12
            lo = np.full(3, np.inf, dtype=np.float32)
            hi = np.full(3, -np.inf, dtype=np.float32)
            for i in range(acc.count):
                off = base + i * stride
                x, y, z = struct.unpack_from("<fff", blob, off)
                p = np.array([x + dx, y, z + dz], dtype=np.float32)
                struct.pack_into("<fff", blob, off, *(float(c) for c in p))
                lo, hi = np.minimum(lo, p), np.maximum(hi, p)
            acc.min = [float(c) for c in lo]
            acc.max = [float(c) for c in hi]
            wmin, wmax = np.minimum(wmin, lo), np.maximum(wmax, hi)
    gltf.set_binary_blob(bytes(blob))
    gltf.save(str(glb_path))
    return {"world_min": [round(float(c), 4) for c in wmin], "world_max": [round(float(c), 4) for c in wmax]}
