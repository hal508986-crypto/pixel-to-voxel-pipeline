"""単位・解像度契約と移動主体プロファイル（物理単位 m が正本）。

解像度の3層:
  plan   : 1 タイル = TILE_M (既定 1.0 m)。部屋・経路グラフ・ミニマップの単位
  nav    : NAV_CELL_M (既定 0.125 m = 3 vox)。移動可否判定の単位
  render : 1/VOX_PER_M m (24 vox/m)。GLB/タイルの描画占有の単位
内部座標は X/Y 水平・Z 上 (Z-up)。GLB は Y-up のため出力時にのみ変換する。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Tuple

# configs/srpg_tile_schema.json の grid_contract と一致（テストで照合）
TILE_VOX = 24
STEP_VOX = 12
TILE_M = 1.0
STEP_M = 0.5
VOX_PER_M = TILE_VOX / TILE_M
NAV_CELL_M = 0.125

_EPS = 1e-9


def _ceil(x: float) -> int:
    return int(math.ceil(x - _EPS))


def _floor(x: float) -> int:
    return int(math.floor(x + _EPS))


@dataclass(frozen=True)
class AgentCells:
    """セル単位（保守側丸め）の移動主体。"""
    radius: int
    height: int
    step_up: int
    step_down: int
    flying: bool = False
    min_support: float = 0.8     # 足元の円盤のうち床で支えられている割合の下限


@dataclass(frozen=True)
class AgentProfile:
    """物理単位の移動主体。衝突形状であり、見た目の外形幅とは別。"""
    name: str
    radius_m: float
    height_m: float
    max_step_up_m: float
    max_step_down_m: float
    flying: bool = False
    min_support: float = 0.8

    def to_cells(self, cell_m: float) -> AgentCells:
        """安全側丸め: 半径・高さは切り上げ、登降段差は切り捨て。"""
        return AgentCells(
            radius=max(0, _ceil(self.radius_m / cell_m)),
            height=max(1, _ceil(self.height_m / cell_m)),
            step_up=max(0, _floor(self.max_step_up_m / cell_m)),
            step_down=max(0, _floor(self.max_step_down_m / cell_m)),
            flying=self.flying,
            min_support=self.min_support,
        )


# 正式契約（provisional は S05 で正式衝突プロファイルと照合する暫定値）
AGENT_PRESETS: Dict[str, AgentProfile] = {
    # voxel_base3h_ref: 全高 1.60 m。衝突半径は外形幅 1.006 m と直結させない暫定値
    "humanoid_base3h": AgentProfile("humanoid_base3h", 0.30, 1.60, STEP_M, STEP_M),
    # MON_BASE_WOLF: 0.40 x 1.17 x 1.51 m（暫定: 衝突半径 0.40）
    "wolf_small_quadruped": AgentProfile("wolf_small_quadruped", 0.40, 1.17, STEP_M, STEP_M),
    # 大型四足/ボス（96 vox/m, 2x2 タイル級）暫定
    "boss_large": AgentProfile("boss_large", 1.00, 3.00, STEP_M, STEP_M),
    "flyer": AgentProfile("flyer", 0.40, 0.80, 1e9, 1e9, flying=True),
}

# 見た目の外形幅（衝突径に直結しないことを示す参照値）
VISUAL_WIDTH_M: Dict[str, float] = {"humanoid_base3h": 1.006}


def proxy_humanoid_physical(vox_per_m: float = VOX_PER_M) -> AgentProfile:
    """研究 PoC の人型プロキシ (半径1.8/高6/段差2 vox) を物理単位へ換算する。"""
    return AgentProfile(
        "proxy_humanoid_3h", 1.8 / vox_per_m, 6 / vox_per_m, 2 / vox_per_m, 2 / vox_per_m
    )


def vox_extent_m(shape: Tuple[int, int, int], vox_per_m: float) -> Tuple[float, float, float]:
    return tuple(s / vox_per_m for s in shape)  # type: ignore[return-value]


def cells_per_tile(cell_m: float) -> int:
    n = TILE_M / cell_m
    if abs(n - round(n)) > 1e-6:
        raise ValueError(f"cell_m={cell_m} は TILE_M={TILE_M} を整数分割しない")
    return int(round(n))


@dataclass(frozen=True)
class GridSpec:
    """あるグリッド層のワールド対応（セルサイズと原点）。"""
    cell_m: float
    origin_m: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    def world_to_cell(self, p: Tuple[float, float, float]) -> Tuple[int, int, int]:
        return tuple(int(math.floor((p[i] - self.origin_m[i]) / self.cell_m + _EPS)) for i in range(3))  # type: ignore[return-value]

    def cell_center(self, idx: Tuple[int, int, int]) -> Tuple[float, float, float]:
        return tuple(self.origin_m[i] + (idx[i] + 0.5) * self.cell_m for i in range(3))  # type: ignore[return-value]


def to_glb_position(p: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """内部 (X, Y, Z-up) → glTF/シーン (X, Y=上, Z)。内部の水平 Y をシーンの Z と同一視する。

    根拠(S03 実測): タイル .vox の y は glTF の -Z に写り、vox の z は glTF の Y（上）。
    本パッケージの内部 Y は「シーン Z 増加方向」と定義するため、変換は恒等的な軸入替のみ。
    """
    return (p[0], p[2], p[1])
