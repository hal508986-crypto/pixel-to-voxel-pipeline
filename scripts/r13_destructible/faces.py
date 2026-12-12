"""単位面集合: 占有配列と静的GLBの外観を「(向き, 所有ボクセル, 色)」の集合として同じ土俵で比較する。

面キー = ((axis*2+dir)*1024 + x)*1024 + y)*1024 + z。axis 0..2=ボクセル x,y,z、dir 0=負側 1=正側、
(x,y,z) はその面を持つ「固体ボクセル」。色は 0xRRGGBB。
GLB側は Froxel の color-atlas＋greedy 結合メッシュを三角形ごとに単位面へ展開し、UV からテクセル色を引く。
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Sequence, Tuple

import numpy as np
import pygltflib
from PIL import Image

_B = 1024
FaceSet = Dict[int, int]  # key -> 0xRRGGBB


def _key(axis, d, x, y, z):
    return ((((axis * 2 + d) * _B + x) * _B + y) * _B + z)


def occupancy_face_set(grid: np.ndarray, palette: Sequence[Tuple[int, int, int]]) -> FaceSet:
    """露出面（隣が空 or 範囲外）を列挙する。palette はパレット番号 1 始まり（palette[i-1]）。"""
    solid = grid > 0
    pal = np.zeros(256, dtype=np.uint32)
    for i, (r, g, b) in enumerate(palette, start=1):
        pal[i] = (r << 16) | (g << 8) | b
    out: FaceSet = {}
    padded = np.pad(solid, 1)
    for axis in range(3):
        for d in (0, 1):
            sl = [slice(1, -1)] * 3
            sl[axis] = slice(2, None) if d else slice(0, -2)
            exposed = solid & ~padded[tuple(sl)]
            for x, y, z in np.argwhere(exposed):
                out[_key(axis, d, int(x), int(y), int(z))] = int(pal[grid[x, y, z]])
    return out


@dataclass(frozen=True)
class GridMapping:
    """ボクセル境界座標 <-> GLBワールド(m)。export_static_voxel_glb＋restore_tile_pivot の結果と等価。

    world X = (bx - Sx/2)/T、world Z = -(by - Sy/2)/T、world Y = (bz - z_origin)/T。
    z_origin = 占有の最小z + top_z_vox。
    """
    dims: Tuple[int, int, int]
    tile_vox: int
    z_origin: float

    @staticmethod
    def for_grid(grid: np.ndarray, tile_vox: int, top_z_vox: float) -> "GridMapping":
        zmin = int(np.nonzero(grid)[2].min())
        return GridMapping(tuple(int(s) for s in grid.shape), tile_vox, zmin + float(top_z_vox))

    def world_to_boundary(self, p: np.ndarray) -> np.ndarray:
        """(N,3) world -> (N,3) ボクセル境界座標(浮動小数)。"""
        T = self.tile_vox
        sx, sy, _ = self.dims
        return np.stack([p[:, 0] * T + sx / 2, sy / 2 - p[:, 2] * T, p[:, 1] * T + self.z_origin], axis=1)


def _accessor(gltf, blob, index):
    a = gltf.accessors[index]
    v = gltf.bufferViews[a.bufferView]
    dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2"}[a.componentType]
    n = {"VEC3": 3, "VEC2": 2, "SCALAR": 1}[a.type]
    stride = v.byteStride
    off = (v.byteOffset or 0) + (a.byteOffset or 0)
    if stride and stride != n * np.dtype(dtype).itemsize:
        raw = np.frombuffer(blob, np.uint8, count=a.count * stride, offset=off).reshape(a.count, stride)
        return np.ascontiguousarray(raw[:, : n * np.dtype(dtype).itemsize]).view(dtype).reshape(a.count, n)
    return np.frombuffer(blob, dtype, a.count * n, off).reshape(a.count, n)


def glb_face_set(glb_path: Path, mapping: GridMapping, eps: float = 1e-3) -> FaceSet:
    """GLB の三角形を単位面へ展開する。ノード変換が恒等でない／軸整列でない面は例外。"""
    gltf = pygltflib.GLTF2().load(str(glb_path))
    blob = gltf.binary_blob()
    for node in gltf.nodes or []:
        if any((node.translation, node.rotation, node.scale, node.matrix)):
            raise ValueError("非恒等ノード変換を持つGLBは面集合へ展開できません")
    img_view = gltf.bufferViews[gltf.images[0].bufferView]
    atlas = np.asarray(Image.open(io.BytesIO(blob[img_view.byteOffset:img_view.byteOffset + img_view.byteLength]))
                       .convert("RGBA"))
    ah, aw = atlas.shape[:2]
    out: FaceSet = {}
    for mesh in gltf.meshes:
        for prim in mesh.primitives:
            pos = mapping.world_to_boundary(_accessor(gltf, blob, prim.attributes.POSITION).astype(np.float64))
            uv = _accessor(gltf, blob, prim.attributes.TEXCOORD_0).astype(np.float64)
            idx = _accessor(gltf, blob, prim.indices).reshape(-1, 3)
            for tri in idx:
                _raster_triangle(pos[tri], uv[tri], atlas, aw, ah, out, eps)
    return out


def _raster_triangle(p, uv, atlas, aw, ah, out, eps):
    ext = p.max(0) - p.min(0)
    axis = int(np.argmin(ext))
    if ext[axis] > eps:
        raise ValueError("軸整列でない三角形")
    plane = float(p[:, axis].mean())
    b = int(round(plane))
    if abs(plane - b) > eps:
        raise ValueError("面がボクセル境界上にない")
    # 外向き(正/負)は巻き順で決める。world→voxel 写像(軸入替＋Z反転)は向きを保つ(行列式+1)。
    n = np.cross(p[1] - p[0], p[2] - p[0])[axis]
    if n == 0:
        return
    u_ax, v_ax = [a for a in range(3) if a != axis]
    d = 1 if n > 0 else 0
    lo = np.floor(p.min(0) + eps).astype(int)
    hi = np.ceil(p.max(0) - eps).astype(int)
    a, bb, c = p[0], p[1], p[2]
    e1, e2 = bb - a, c - a
    det = e1[u_ax] * e2[v_ax] - e1[v_ax] * e2[u_ax]
    if abs(det) < 1e-12:
        return
    for i in range(lo[u_ax], hi[u_ax]):
        for j in range(lo[v_ax], hi[v_ax]):
            cu, cv = i + 0.5 - a[u_ax], j + 0.5 - a[v_ax]
            s = (cu * e2[v_ax] - cv * e2[u_ax]) / det
            t = (e1[u_ax] * cv - e1[v_ax] * cu) / det
            if s < -eps or t < -eps or s + t > 1 + eps:
                continue
            tex = uv[0] + s * (uv[1] - uv[0]) + t * (uv[2] - uv[0])
            px = min(max(int(tex[0] * aw), 0), aw - 1)
            py = min(max(int(tex[1] * ah), 0), ah - 1)
            r, g, bl = (int(v) for v in atlas[py, px, :3])
            cell = [0, 0, 0]
            cell[axis] = b - 1 if d else b
            cell[u_ax], cell[v_ax] = i, j
            out[_key(axis, d, *cell)] = (r << 16) | (g << 8) | bl


def compare_face_sets(expected: FaceSet, actual: FaceSet) -> dict:
    """expected(占有由来) と actual(GLB由来) の差。"""
    missing = [k for k in expected if k not in actual]
    extra = [k for k in actual if k not in expected]
    both = [k for k in expected if k in actual]
    mism = [k for k in both if expected[k] != actual[k]]
    return {"expected": len(expected), "actual": len(actual), "matched": len(both) - len(mism),
            "missing": len(missing), "extra": len(extra), "color_mismatch": len(mism)}
