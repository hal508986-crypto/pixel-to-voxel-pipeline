"""TerrainVolume: 占有・材質・危険床・注釈を分離して保持する、移動判定用の密グリッド。

軸は (X, Y, Z) で Z が上。セル (i,j,k) の中心は origin_m + (i+.5, j+.5, k+.5)*cell_m。
占有と描画（GLB）は別物で、本クラスは移動・空間解析の正本ではなく派生入力として扱う。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

import numpy as np

VOLUME_VERSION = "r10-volume-1"


@dataclass
class TerrainVolume:
    occupancy: np.ndarray                       # bool (X,Y,Z) True=固体
    cell_m: float
    origin_m: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    material: Optional[np.ndarray] = None       # uint8 論理材質（占有とは独立）
    hazard: Optional[np.ndarray] = None         # bool 固体セルのうち「立てない床」(水・溶岩など)
    annotations: Dict[str, Any] = field(default_factory=dict)
    version: str = VOLUME_VERSION

    def __post_init__(self) -> None:
        self.occupancy = np.asarray(self.occupancy, dtype=bool)
        if self.occupancy.ndim != 3:
            raise ValueError("occupancy は 3 次元")
        for name in ("material", "hazard"):
            arr = getattr(self, name)
            if arr is not None and arr.shape != self.occupancy.shape:
                raise ValueError(f"{name} の形状が occupancy と不一致")

    @property
    def shape(self) -> Tuple[int, int, int]:
        return tuple(self.occupancy.shape)  # type: ignore[return-value]

    @property
    def free(self) -> np.ndarray:
        return ~self.occupancy

    def copy(self) -> "TerrainVolume":
        return TerrainVolume(
            self.occupancy.copy(), self.cell_m, self.origin_m,
            None if self.material is None else self.material.copy(),
            None if self.hazard is None else self.hazard.copy(),
            dict(self.annotations), self.version,
        )

    def extent_m(self) -> Tuple[float, float, float]:
        return tuple(s * self.cell_m for s in self.shape)  # type: ignore[return-value]


def volume_from_heightfield(heights: np.ndarray, nz: int, cell_m: float,
                            origin_m: Tuple[float, float, float] = (0.0, 0.0, 0.0)) -> TerrainVolume:
    """2.5D 高さ場（セル単位の床の高さ）を固体ボリュームへ展開する。既存の 2.5D 地形用。"""
    h = np.asarray(heights)
    if h.ndim != 2:
        raise ValueError("heights は 2 次元")
    z = np.arange(nz)[None, None, :]
    return TerrainVolume(z < h[:, :, None], cell_m, origin_m)


def downsample_conservative(vol: TerrainVolume, factor: int) -> TerrainVolume:
    """any-solid の保守側ダウンサンプル。通路は狭まり、粗い連結が細かい連結を保証しない (F04)。

    水平端の余りは固体、上端の余りは空として埋める。
    """
    if factor < 1:
        raise ValueError("factor >= 1")
    if factor == 1:
        return vol.copy()
    X, Y, Z = vol.shape

    def pad(arr: np.ndarray, fill_xy: bool, fill_z: bool) -> np.ndarray:
        px, py, pz = (-X) % factor, (-Y) % factor, (-Z) % factor
        out = np.pad(arr, ((0, px), (0, 0), (0, 0)), constant_values=fill_xy)
        out = np.pad(out, ((0, 0), (0, py), (0, 0)), constant_values=fill_xy)
        return np.pad(out, ((0, 0), (0, 0), (0, pz)), constant_values=fill_z)

    def reduce_any(arr: np.ndarray, fill_xy: bool, fill_z: bool) -> np.ndarray:
        p = pad(arr, fill_xy, fill_z)
        a, b, c = p.shape
        return p.reshape(a // factor, factor, b // factor, factor, c // factor, factor).any(axis=(1, 3, 5))

    occ = reduce_any(vol.occupancy, True, False)
    haz = None if vol.hazard is None else reduce_any(vol.hazard, False, False)
    return TerrainVolume(occ, vol.cell_m * factor, vol.origin_m, None, haz, dict(vol.annotations), vol.version)
