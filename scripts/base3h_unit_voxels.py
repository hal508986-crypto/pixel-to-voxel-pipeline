"""正式素体 voxel_base3h_ref の静止 A ポーズを、タイルと同じ 24 vox/m のボクセルにする（見え方チェック用）。

素体ビルダー（build_voxel_base3h_ref.py）は GLB 書き出しのために pygltflib を読み込むが、ここでは造形の関数
（build_body_voxels / build_arm_local_voxels）だけを使うので、pygltflib が無い環境では空のモジュールで代用する。

- 70 vox/m・グリッド 96x96x114（Z 上・Y は前後）の部位を合成し、腕は肩の軸で A ポーズの角度に回す（GLB と同じ変換）。
- 24 vox/m へは「その小さな箱の中で多い色」で間引く（占有が 0.35 以上の箱だけを残す）。全高 1.6 m → 38〜39 vox。
- 素体は前（顔）が -Y。タイルの南（-y）を向いて置く。
"""
from __future__ import annotations

import math
import sys
import types
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _import_base():
    if "pygltflib" not in sys.modules:
        try:
            import pygltflib  # noqa: F401
        except ImportError:   # 造形の関数だけ使う（GLB は書かない）
            stub = types.ModuleType("pygltflib")
            stub.__getattr__ = lambda name: type(name, (), {})
            sys.modules["pygltflib"] = stub
    import build_voxel_base3h_ref as B
    return B


def base_model_hi() -> Tuple[np.ndarray, Dict[int, Tuple[int, int, int]], float]:
    """(70 vox/m の格子 [x, y, z]・色番号, 番号 → RGB, vox/m)。"""
    B = _import_base()
    grid = np.zeros(B.SHAPE, dtype=np.uint8)
    body, _ = B.build_body_voxels()
    for part in body.values():
        grid = np.where(part > 0, part, grid)
    pivots = {b["name"]: np.array(b["pivot"], dtype=float) for b in B.BONES}
    for side, sgn in (("L", +1), ("R", -1)):
        parts, origin = B.build_arm_local_voxels(side)
        ang = math.radians(-B.ARM_ANGLE_DEG * sgn)
        piv = pivots[f"UpperArm_{side}"]
        for part in parts.values():
            # 抜けが出ないよう 1 vox を 3x3x3 の点で回して、落ちた先の格子を塗る
            idx = np.argwhere(part > 0)
            sub = (np.stack(np.meshgrid(*[np.array([0.17, 0.5, 0.83])] * 3, indexing="ij"), -1)).reshape(-1, 3)
            pts = (idx[:, None, :] + sub[None]).reshape(-1, 3) - origin
            col = np.repeat(part[tuple(idx.T)], len(sub))
            w = B.rotate_y_vox(pts, ang) + piv
            q = np.floor(w).astype(int)
            ok = np.all((q >= 0) & (q < np.array(B.SHAPE)), axis=1)
            grid[tuple(q[ok].T)] = col[ok]
    pal = {i: rgb for i, rgb in zip(B.PALETTE_INDEX.values(), B.CLAY_PALETTE.values())}
    return grid, pal, float(B.VOX_PER_METER)


def downsample(grid: np.ndarray, src_vpm: float, dst_vpm: float = 24.0, keep: float = 0.35) -> np.ndarray:
    """多数決で間引く。出力の z = 0 は足の裏。"""
    f = src_vpm / dst_vpm
    occ = np.argwhere(grid > 0)
    lo = occ.min(axis=0)
    cells = np.floor((occ - lo) / f).astype(int)
    shape = cells.max(axis=0) + 1
    out = np.zeros(shape, dtype=grid.dtype)
    counts: Dict[Tuple[int, int, int], Dict[int, int]] = {}
    for c, p in zip(map(tuple, cells), occ):
        d = counts.setdefault(c, {})
        v = int(grid[tuple(p)])
        d[v] = d.get(v, 0) + 1
    full = f ** 3
    for c, d in counts.items():
        if sum(d.values()) >= keep * full:
            out[c] = max(d, key=d.get)
    return out


def unit_voxels(dst_vpm: float = 24.0) -> Tuple[np.ndarray, Dict[int, Tuple[int, int, int]]]:
    """24 vox/m の素体（[x, y, z]、x は東・y は北・z は上、顔は南 = -y）と、その色。"""
    grid, pal, vpm = base_model_hi()
    return downsample(grid, vpm, dst_vpm), pal


if __name__ == "__main__":
    g, pal = unit_voxels()
    print(g.shape, int((g > 0).sum()), sorted(pal))
