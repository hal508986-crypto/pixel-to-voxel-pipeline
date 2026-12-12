"""R13 テスト共通: 実パイプライン（Froxel→正規化→Khronos）で小さな実アセットを出力する。"""
import tempfile
from pathlib import Path

import numpy as np

from scripts import procedural_props as P
from scripts.glb_pivot import restore_tile_pivot
from scripts.srpg_harbor_town_art import INDEX, PALETTE
from scripts.srpg_terrain_builder import FROXEL_EXE, export_static_voxel_glb

TILE = 24
COLORS = {n: i for n, i in INDEX.items()}


def froxel_available() -> bool:
    return Path(str(FROXEL_EXE)).exists()


def export_asset(out: Path, name: str, grid: np.ndarray, top_z: float = 0):
    """v3 ビルダー `_export` と同じ手順（restore_tile_pivot まで）で vox/glb を出す。"""
    glb, vox = out / f"{name}.glb", out / f"{name}.vox"
    export_static_voxel_glb(grid, PALETTE, vox, glb, TILE, top_z_vox=top_z)
    restore_tile_pivot(glb, grid, TILE)
    return glb, vox


def crate_grid() -> np.ndarray:
    return P.crate(COLORS)


def barrel_grid() -> np.ndarray:
    return P.barrel(COLORS)
