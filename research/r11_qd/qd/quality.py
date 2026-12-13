"""2段階の安価な品質評価（ハードゲート → ソフト Fitness）。探索中の feasibility 判定用。

ハードゲートは構造・規格の最低条件だけを見る。審美品質を保証する指標ではない。
R06 の精密ゲートは探索後に代表候補へ適用する（`QualityEvaluator` を差し替える）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List

import numpy as np

from .interfaces import QualityEvaluator, QualityReport, VoxelAsset


@dataclass(frozen=True)
class QualityProfile:
    name: str
    ground_mode: str = "z0"          # "z0": z=0 に接地 / "socket": 全ソケット近傍が実体 / "none"
    min_voxels: int = 80
    max_voxels: int = 200000
    min_largest_cc6_ratio: float = 0.97
    max_spike_noise_ratio: float = 0.20
    min_unique_colors: int = 2
    max_unique_colors: int = 255
    # ソフト Fitness の目標（カテゴリごとに較正する）
    target_occupancy: float = 0.30
    occupancy_sigma: float = 0.18
    target_compactness: float = 0.45
    target_front_sil: float = 0.50
    target_com_z: float = 0.45
    target_color_entropy: float = 2.0
    max_color_edge_ratio: float = 0.60
    prefer_symmetry: bool = False


def _gauss(v: float, target: float, sigma: float) -> float:
    z = (v - target) / max(1e-6, sigma)
    return float(math.exp(-0.5 * z * z))


class LightweightQualityEvaluator(QualityEvaluator):
    def __init__(self, profile: QualityProfile):
        self.profile = profile

    def evaluate(self, asset: VoxelAsset, features: Dict[str, float]) -> QualityReport:
        p = self.profile
        gates: Dict[str, bool] = {}
        reasons: List[str] = []

        n = int(features.get("voxel_count", 0.0))
        gates["voxel_count_bounds"] = p.min_voxels <= n <= p.max_voxels
        if not gates["voxel_count_bounds"]:
            reasons.append(f"VOXEL_COUNT_OUT({n})")

        cc = float(features.get("largest_cc6_ratio", 0.0))
        gates["connectivity_cc6"] = cc >= p.min_largest_cc6_ratio
        if not gates["connectivity_cc6"]:
            reasons.append(f"DISCONNECTED({cc:.3f})")

        gates["grounding"] = self._grounded(asset)
        if not gates["grounding"]:
            reasons.append(f"GROUNDING({p.ground_mode})")

        nc = int(features.get("unique_colors", 0.0))
        gates["palette_bounds"] = p.min_unique_colors <= nc <= p.max_unique_colors
        if not gates["palette_bounds"]:
            reasons.append(f"PALETTE_OUT({nc})")

        spike = float(features.get("spike_noise_ratio", 1.0))
        gates["anti_spike_noise"] = spike <= p.max_spike_noise_ratio
        if not gates["anti_spike_noise"]:
            reasons.append(f"SPIKE_NOISE({spike:.3f})")

        passed = all(gates.values())
        integrity = float(np.clip(1.0 - (spike / max(0.04, p.max_spike_noise_ratio)) ** 1.2, 0.0, 1.0)) * cc
        silhouette = (0.55 * _gauss(features.get("compactness", 0.0), p.target_compactness, 0.22)
                      + 0.45 * _gauss(features.get("front_sil_ratio", 0.0), p.target_front_sil, 0.22))
        density = _gauss(features.get("occupancy", 0.0), p.target_occupancy, p.occupancy_sigma)
        balance = _gauss(features.get("com_z_norm", 0.5), p.target_com_z, 0.18)
        color = (0.6 * _gauss(features.get("color_entropy", 0.0), p.target_color_entropy, 1.15)
                 + 0.4 * float(np.clip(1.0 - max(0.0, features.get("color_edge_ratio", 0.0) - p.max_color_edge_ratio) * 2.8, 0, 1)))
        parts = {"integrity": integrity, "silhouette": silhouette, "density": density, "color_readability": color,
                 "balance": balance}
        w = {"integrity": 0.26, "silhouette": 0.26, "density": 0.16, "color_readability": 0.22, "balance": 0.10}
        if p.prefer_symmetry:
            parts["symmetry"] = float(features.get("symmetry_x", 0.0))
            w = {"integrity": 0.24, "silhouette": 0.24, "density": 0.16, "color_readability": 0.18, "balance": 0.08,
                 "symmetry": 0.10}
        raw = sum(w[k] * parts[k] for k in w)
        if passed:
            fitness = float(np.clip(raw, 0.0, 1.0))
        else:  # 不合格は常に合格より低く、Archive へは入れない
            fitness = 0.14 * (sum(gates.values()) / len(gates)) * float(np.clip(cc, 0.0, 1.0))
        return QualityReport(passed, fitness, gates, parts, reasons, f"r11_lightweight_{p.name}_v1")

    def _grounded(self, asset: VoxelAsset) -> bool:
        mode = self.profile.ground_mode
        if mode == "none":
            return True
        if mode == "z0":
            return bool(asset.grid.shape[2] > 0 and asset.grid[:, :, 0].any())
        if mode == "socket":
            if not asset.sockets:
                return False
            for sx, sy, sz in asset.sockets.values():
                ix, iy, iz = int(round(sx)), int(round(sy)), int(round(sz))
                sl = asset.grid[max(0, ix - 1):ix + 2, max(0, iy - 1):iy + 2, max(0, iz - 1):iz + 2]
                if not (sl > 0).any():
                    return False
            return True
        raise ValueError(f"unknown ground_mode: {mode}")
