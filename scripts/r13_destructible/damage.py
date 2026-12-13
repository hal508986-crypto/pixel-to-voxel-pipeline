"""ゲーム用の抽象ダメージ入力。整数演算のみで決定論的（C++実装と同一結果になる）。

座標系: ボクセル添字 i の中心を座標 i とみなす。内部は 1/4 voxel 単位の整数(floor(x*4+0.5))。
sphere: 中心(c)・半径(r)・威力(power)。d2<=R² の voxel に power*(R²-d2)//R² を与える（R=0 は中心のみ power）。
box: 中心(c)・半径方向の半幅(h,h,h)・威力。範囲内に一律 power。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

import numpy as np


def q4(x: float) -> int:
    return int(math.floor(x * 4 + 0.5))


@dataclass(frozen=True)
class DamageEvent:
    kind: str                      # "sphere" | "box"
    center: Tuple[float, float, float]
    extent: object                 # sphere: 半径(float) / box: (hx,hy,hz)
    power: float

    def to_dict(self) -> dict:
        return {"kind": self.kind, "center": list(self.center),
                "extent": list(self.extent) if self.kind == "box" else self.extent, "power": self.power}

    @staticmethod
    def from_dict(d: dict) -> "DamageEvent":
        ext = tuple(d["extent"]) if d["kind"] == "box" else d["extent"]
        return DamageEvent(d["kind"], tuple(d["center"]), ext, d["power"])

    def footprint(self, dims) -> Tuple[np.ndarray, np.ndarray]:
        """(線形添字 x-fastest, 与ダメージ int) を返す。範囲外は除外。"""
        c = [q4(v) for v in self.center]
        if self.kind == "sphere":
            R = q4(self.extent)
            reach = R // 4 + 1
        elif self.kind == "box":
            H = [q4(v) for v in self.extent]
            reach = max(H) // 4 + 1
        else:
            raise ValueError(f"未知のkind {self.kind}")
        lo = [max(0, c[a] // 4 - reach) for a in range(3)]
        hi = [min(dims[a] - 1, c[a] // 4 + reach + 1) for a in range(3)]
        if any(lo[a] > hi[a] for a in range(3)):
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        xs, ys, zs = np.meshgrid(*[np.arange(lo[a], hi[a] + 1) for a in range(3)], indexing="ij")
        px, py, pz = xs.ravel() * 4, ys.ravel() * 4, zs.ravel() * 4
        power = int(self.power)
        if self.kind == "sphere":
            d2 = (px - c[0]) ** 2 + (py - c[1]) ** 2 + (pz - c[2]) ** 2
            if R == 0:
                m = d2 == 0
                dmg = np.full(d2.shape, power, np.int64)
            else:
                m = d2 <= R * R
                dmg = power * (R * R - d2) // (R * R)
        else:
            m = (np.abs(px - c[0]) <= H[0]) & (np.abs(py - c[1]) <= H[1]) & (np.abs(pz - c[2]) <= H[2])
            dmg = np.full(px.shape, power, np.int64)
        m &= dmg > 0
        idx = xs.ravel()[m] + dims[0] * (ys.ravel()[m] + dims[1] * zs.ravel()[m])
        order = np.argsort(idx, kind="stable")
        return idx[order].astype(np.int64), dmg[m][order]
