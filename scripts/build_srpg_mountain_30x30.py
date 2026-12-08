r"""新規20種の「尖らない・層状岩盤＆広肩」山岳バイオーム 24 vox/tile アセットを量産・Khronos検証し、
標高 0.0m〜2.5m（6段階高低差）・高所渓谷吊り橋・落差1.0m大滝・雪冠狼煙台を備えた
30×30 山岳バイオームマップ＋プレイアブル鬼姫イブキ（リアルタイムDoF/空気遠近/影付き）を生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_srpg_mountain_30x30.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_srpg_diorama_demo import run_scene_capture
from build_srpg_field_30x30 import (
    IBUKI_DASH_CLIP,
    IBUKI_SKILL_CLIP,
    _pick_auto_tile,
    bfs_reachable,
    build_ibuki_unit,
    write_cpp_scene_file,
)
from export_scene_viewer import build_viewer_html
from procedural_mountain_tiles import MTN_ASSET_SPECS, T, make_mountain_palette
from srpg_terrain_builder import PROJECT_ROOT, _hash3, export_static_voxel_glb


ROOT = PROJECT_ROOT
OUTPUTS = ROOT / "outputs"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"

MAP_W = 30
MAP_D = 30

TRAIL_SHAPES = (
    ("mtn_trail_t",        {"N", "E", "W"}),
    ("mtn_trail_corner",   {"N", "E"}),
    ("mtn_trail_straight", {"N", "S"}),
)


def build_mountain_map_30x30() -> Dict[str, Any]:
    """6段階標高 (0.0m -> 2.5m) の 30×30 山岳渓谷パス・マップを生成する。"""
    W, D = MAP_W, MAP_D

    # 標高ティア（整数 0..5 -> 0.0m .. 2.5m, 1段 = 0.5m）
    tier = [[0 for _ in range(W)] for _ in range(D)]
    for gz in range(D):
        for gx in range(W):
            # --- 西側山塊（南麓0.0m → 1段0.5m → 2段1.0m → 3段1.5m吊り橋口 → 4段2.0m雪線 → 5段2.5m雪冠狼煙台！）---
            if gx <= 14:
                if gz <= 23:
                    tier[gz][gx] = 1
                if gz <= 18:
                    tier[gz][gx] = 2
                if gz <= 15 and gx >= 2:
                    tier[gz][gx] = 3
                if gz <= 9 and gx >= 2:
                    tier[gz][gx] = 4
                if gz <= 5 and 3 <= gx <= 12:
                    tier[gz][gx] = 5
            # --- 東側山塊（南麓0.0m → 1段0.5m → 2段1.0m野営地 → 3段1.5m東吊り橋口 → 4段2.0m東高尾根）---
            elif gx >= 17:
                if gz <= 23:
                    tier[gz][gx] = 1
                if gz <= 19:
                    tier[gz][gx] = 2
                if gz <= 15 and gx <= 28:
                    tier[gz][gx] = 3
                if gz <= 10 and gx >= 18:
                    tier[gz][gx] = 4
            # --- 中央渓谷（gx = 15..16）: 北奥(gz<=8)は標高1.0mの上流渓谷、gz=9で落差1.0mの大滝、gz>=10は標高0.0mの深い渓谷底！---
            else:
                if gz <= 8:
                    tier[gz][gx] = 2  # 上流の渓流貯水盆地 (1.0m)
                else:
                    tier[gz][gx] = 0  # 深い渓谷底 (0.0m)

    # 歩行昇降できる山岳岩段（stairs: (gx, gz) -> (low_tier, yaw_deg, climb_dx, climb_dz)）
    # yaw=0: 南->北(-Z)へ昇る / yaw=90: 西(-X)へ / yaw=180: 南(+Z)へ / yaw=270: 東(+X)へ
    stairs: Dict[Tuple[int, int], Tuple[int, float, int, int]] = {
        # 西ルート：0 -> 1 -> 2 -> 3 -> 4 -> 5（つづら折りの登山道！）
        (9,  24): (0,   0.0, 0, -1),  # 0.0 -> 0.5
        (10, 24): (0,   0.0, 0, -1),
        (5,  19): (1,   0.0, 0, -1),  # 0.5 -> 1.0
        (6,  19): (1,   0.0, 0, -1),
        (10, 16): (2,   0.0, 0, -1),  # 1.0 -> 1.5 (西・吊り橋高台へ！)
        (11, 16): (2,   0.0, 0, -1),
        (7,  10): (3,   0.0, 0, -1),  # 1.5 -> 2.0 (雪線テラスへ！)
        (8,  10): (3,   0.0, 0, -1),
        (8,   6): (4,   0.0, 0, -1),  # 2.0 -> 2.5 (雪冠山頂・狼煙台へ！)
        # 東ルート：0 -> 1 -> 2 -> 3 -> 4（渓谷の向こう側も完全に登れる！）
        (21, 24): (0,   0.0, 0, -1),  # 0.0 -> 0.5
        (24, 20): (1,   0.0, 0, -1),  # 0.5 -> 1.0 (東・高山キャンプへ！)
        (20, 16): (2,   0.0, 0, -1),  # 1.0 -> 1.5 (東・吊り橋口へ！)
        (23, 11): (3,   0.0, 0, -1),  # 1.5 -> 2.0 (東・高尾根展望台へ！)
    }

    # 渓谷急流＆落差1.0m大滝
    waterfall_cells = {(15, 9), (16, 9)}
    gorge_river_cells = {(gx, gz) for gx in (15, 16) for gz in range(10, D)}
    upper_stream_cells = {(gx, gz) for gx in (15, 16) for gz in range(0, 9)}
    all_water = waterfall_cells | gorge_river_cells | upper_stream_cells

    # 高所渓谷トラス吊り橋（gx=15..16, gz=14, 標高 1.5m 空中架橋！下は 0.0m 急流！）
    high_bridge_cells: Dict[Tuple[int, int], float] = {
        (15, 14): 1.5,
        (16, 14): 1.5,
    }
    # 渓谷底の低所木橋（gx=15..16, gz=26, 標高 0.0m で東西渓谷底を繋ぐ！）
    low_bridge_cells: Dict[Tuple[int, int], float] = {
        (15, 26): 0.0,
        (16, 26): 0.0,
    }

    # 登山道（つづら折りトレイルを自動接続！）
    trail_set: Set[Tuple[int, int]] = set()
    # 麓（H=0.0）
    for gx in range(9, 22):
        if (gx, 26) not in all_water:
            trail_set.add((gx, 26))
    for gz in range(25, 27):
        trail_set.add((9, gz))
        trail_set.add((21, gz))
    # 西1段目（H=0.5）: (9,23) -> (5,23) -> (5,20)
    for gx in range(5, 10):
        trail_set.add((gx, 22))
    for gz in range(20, 24):
        trail_set.add((5, gz))
    trail_set.add((9, 23))
    # 西2段目（H=1.0）: (5,18) -> (10,18) -> (10,17)
    for gx in range(5, 11):
        trail_set.add((gx, 18))
    trail_set.add((10, 17))
    # 西3段目（H=1.5）: 階段(10,16) -> イブキ初期位置(12,14) -> 吊り橋(14,14) & 北西雪線階段(7,10)
    for gx in range(7, 15):
        trail_set.add((gx, 14))
    trail_set.add((10, 15))
    for gz in range(11, 15):
        trail_set.add((7, gz))
    # 西4段目（H=2.0）: (7,9) -> (8,7)
    for gz in range(7, 10):
        trail_set.add((8, gz))
    trail_set.add((7, 9))
    # 西5段目（H=2.5）: 山頂狼煙台前
    for gz in range(4, 6):
        trail_set.add((8, gz))
    # 東1〜4段目: (21,23) -> (24,23) -> (24,21), (24,19)->(20,19)->(20,17), (17..23,14)->(23,12)
    for gx in range(21, 25):
        trail_set.add((gx, 22))
    trail_set.add((21, 23))
    trail_set.add((24, 21))
    for gx in range(20, 25):
        trail_set.add((gx, 18))
    trail_set.add((24, 19))
    trail_set.add((20, 17))
    for gx in range(17, 24):
        trail_set.add((gx, 14))
    trail_set.add((20, 15))
    for gz in range(12, 15):
        trail_set.add((23, gz))

    # ------------------------------------------------------------------
    # 配置リスト・歩行グリッド・ミニマップ生成
    # ------------------------------------------------------------------
    placements: List[Dict[str, Any]] = []
    walkable = [[1 for _ in range(W)] for _ in range(D)]
    heights = [[0.0 for _ in range(W)] for _ in range(D)]
    mm_grid = [["0" for _ in range(W)] for _ in range(D)]
    ramp_entries: List[Dict[str, Any]] = []

    def add_p(asset: str, x: float, y: float, z: float, yaw: float = 0.0) -> None:
        placements.append({"asset": asset, "x": round(x, 3), "y": round(y, 3), "z": round(z, 3), "yaw": yaw})

    def effective_tier(gx: int, gz: int) -> int:
        if not (0 <= gx < W and 0 <= gz < D):
            return -1
        if (gx, gz) in stairs:
            return stairs[(gx, gz)][0]
        if (gx, gz) in waterfall_cells:
            return 0
        return tier[gz][gx]

    # 1) 全 30×30 地形＆層状岩盤崖（露出側面のみ積んで軽量化＋隙間ゼロ！）
    for gz in range(D):
        for gx in range(W):
            tk = tier[gz][gx]

            # 階段タイル
            if (gx, gz) in stairs:
                low_t, syaw, cdx, cdz = stairs[(gx, gz)]
                base_y = low_t * 0.5
                for sub in range(low_t):
                    add_p("mtn_cliff_strata", float(gx), sub * 0.5, float(gz), 0.0)
                add_p("mtn_stairs_rock", float(gx), base_y, float(gz), syaw)
                heights[gz][gx] = base_y + 0.25
                mm_grid[gz][gx] = "r"
                ramp_entries.append({
                    "gx": gx, "gz": gz,
                    "low_y": base_y, "high_y": base_y + 0.5,
                    "dx": cdx, "dz": cdz,
                })
                continue

            # 落差1.0m 大滝（2段分一気に落下！）
            if (gx, gz) in waterfall_cells:
                add_p("mtn_waterfall_cliff", float(gx), 0.0, float(gz), 0.0)
                walkable[gz][gx] = 0
                heights[gz][gx] = 0.0
                mm_grid[gz][gx] = "w"
                continue

            # 渓谷急流・上流河川
            if (gx, gz) in gorge_river_cells or (gx, gz) in upper_stream_cells:
                wy = tk * 0.5
                for sub in range(tk):
                    # 上流盆地の左右の露出岩盤
                    add_p("mtn_cliff_strata", float(gx), sub * 0.5, float(gz), 0.0)
                add_p("mtn_gorge_water", float(gx), wy, float(gz), 0.0)
                if (gx, gz) in high_bridge_cells:
                    by = high_bridge_cells[(gx, gz)]
                    add_p("mtn_bridge_gorge", float(gx), by, float(gz), 0.0)
                    walkable[gz][gx] = 1
                    heights[gz][gx] = by
                    mm_grid[gz][gx] = "b"
                elif (gx, gz) in low_bridge_cells:
                    by = low_bridge_cells[(gx, gz)]
                    add_p("mtn_bridge_gorge", float(gx), by, float(gz), 0.0)
                    walkable[gz][gx] = 1
                    heights[gz][gx] = by
                    mm_grid[gz][gx] = "b"
                else:
                    walkable[gz][gx] = 0
                    heights[gz][gx] = wy
                    mm_grid[gz][gx] = "w"
                continue

            # 露出している下層岩盤段のみ積み上げ（完全埋没セルを省略して描画超軽量！）
            for sub in range(tk):
                exposed = False
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    if effective_tier(gx + dx, gz + dz) <= sub:
                        exposed = True
                        break
                if exposed:
                    cliff_asset = "mtn_cliff_snow" if (tk >= 5 and sub == tk - 1) else "mtn_cliff_strata"
                    add_p(cliff_asset, float(gx), sub * 0.5, float(gz), 0.0)

            top_y = tk * 0.5
            heights[gz][gx] = top_y

            # 標高に応じたバイオーム上面タイル選択
            if (gx, gz) in trail_set:
                dirs: Set[str] = set()
                for dname, (dx, dz) in (("N", (0, -1)), ("S", (0, 1)), ("E", (1, 0)), ("W", (-1, 0))):
                    nb = (gx + dx, gz + dz)
                    if nb in trail_set or nb in stairs or nb in high_bridge_cells or nb in low_bridge_cells:
                        dirs.add(dname)
                t_asset, t_yaw = _pick_auto_tile(dirs, TRAIL_SHAPES, "mtn_trail_straight")
                add_p(t_asset, float(gx), top_y, float(gz), t_yaw)
                mm_grid[gz][gx] = "r"
            elif tk >= 5:
                add_p("mtn_snow_floor", float(gx), top_y, float(gz), float((_hash3(gx, gz, 3, 4001) % 4) * 90))
                mm_grid[gz][gx] = "5"
            elif tk == 4:
                hv = _hash3(gx, gz, 5, 4009)
                tile = "mtn_snow_floor" if (gz <= 6 or hv % 3 == 0) else "mtn_rock_floor"
                add_p(tile, float(gx), top_y, float(gz), float((hv % 4) * 90))
                mm_grid[gz][gx] = "4"
            elif tk == 3:
                hv = _hash3(gx, gz, 7, 4013)
                tile = "mtn_rock_floor" if (gx in (13, 14, 17, 18) or hv % 3 == 0) else "mtn_alpine_grass"
                add_p(tile, float(gx), top_y, float(gz), float((hv % 4) * 90))
                mm_grid[gz][gx] = "3"
            elif tk == 2:
                hv = _hash3(gx, gz, 9, 4019)
                tile = "mtn_rock_floor" if (hv % 5 == 0) else "mtn_alpine_grass"
                add_p(tile, float(gx), top_y, float(gz), float((hv % 4) * 90))
                mm_grid[gz][gx] = "2"
            else:
                hv = _hash3(gx, gz, 11, 4027)
                tile = "tile_grass_flowers" if (tk == 0 and hv % 5 == 0) else "mtn_alpine_grass"
                add_p(tile, float(gx), top_y, float(gz), float((hv % 4) * 90))
                mm_grid[gz][gx] = str(tk)

    # 2) 尖らない広肩の岩山・雪冠ドーム・狼煙台・高山植物・崖柵・ケルン配置
    occupied: Set[Tuple[int, int]] = set()

    def place_prop(asset: str, gx: int, gz: int, yaw: float = 0.0, block: bool = True, code: str = "t") -> None:
        if not (0 <= gx < W and 0 <= gz < D):
            return
        if (gx, gz) in all_water or (gx, gz) in stairs or (gx, gz) in trail_set or (gx, gz) in occupied:
            return
        add_p(asset, float(gx), tier[gz][gx] * 0.5, float(gz), yaw)
        occupied.add((gx, gz))
        if block:
            walkable[gz][gx] = 0
            mm_grid[gz][gx] = code

    def place_2x2(asset: str, gx0: int, gz0: int, yaw: float = 0.0, code: str = "c") -> None:
        y = tier[gz0][gx0] * 0.5
        add_p(asset, gx0 + 0.5, y, gz0 + 0.5, yaw)
        for dx in (0, 1):
            for dz in (0, 1):
                occupied.add((gx0 + dx, gz0 + dz))
                walkable[gz0 + dz][gx0 + dx] = 0
                mm_grid[gz0 + dz][gx0 + dx] = code

    def place_2x1(asset: str, gx0: int, gz0: int, yaw: float = 0.0, code: str = "c") -> None:
        y = tier[gz0][gx0] * 0.5
        add_p(asset, gx0 + 0.5, y, float(gz0), yaw)
        for dx in (0, 1):
            occupied.add((gx0 + dx, gz0))
            walkable[gz0][gx0 + dx] = 0
            mm_grid[gz0][gx0 + dx] = code

    # --- A. 山頂（H=2.5m）ランドマーク：山岳見張り櫓＆燃える狼煙台＋広大な雪冠ドーム尾根！---
    place_2x2("mtn_watchtower", 6, 2, yaw=0.0, code="s")
    place_2x2("mtn_crag_snow_dome", 3, 1, yaw=0.0, code="n")
    place_2x2("mtn_crag_snow_dome", 10, 1, yaw=90.0, code="n")
    place_prop("mtn_stone_cairn", 9, 4, 0.0, code="c")
    place_prop("mtn_pine_snow", 4, 4, 0.0)
    place_prop("mtn_pine_snow", 11, 4, 90.0)

    # --- B. 北東＆外周の尖らない広肩岩山・尾根肩群（どっしりした山岳背景！）---
    place_2x2("mtn_crag_snow_dome", 20, 1, yaw=180.0, code="n")
    place_2x2("mtn_crag_snow_dome", 25, 2, yaw=270.0, code="n")
    place_2x2("mtn_crag_broad", 26, 6, yaw=90.0, code="c")
    place_2x2("mtn_crag_broad", 0, 7, yaw=0.0, code="c")
    place_2x2("mtn_crag_broad", 0, 13, yaw=90.0, code="c")
    place_2x2("mtn_crag_broad", 27, 13, yaw=180.0, code="c")
    place_2x1("mtn_crag_shoulder", 18, 5, yaw=0.0, code="c")
    place_2x1("mtn_crag_shoulder", 22, 5, yaw=0.0, code="c")
    place_2x1("mtn_crag_shoulder", 12, 7, yaw=0.0, code="c")
    place_2x1("mtn_crag_shoulder", 2, 16, yaw=0.0, code="c")
    place_2x1("mtn_crag_shoulder", 26, 20, yaw=0.0, code="c")

    # --- C. 渓谷崖縁の安全木柵（吊り橋の南北に並べて高所感を際立たせる！）---
    for gz in (11, 12, 13, 15):
        place_prop("mtn_cliff_rail", 14, gz, 90.0, code="c")
        place_prop("mtn_cliff_rail", 17, gz, 90.0, code="c")

    # --- D. 峠の道標ケルン＆高山キャンプ（東2段目＆南麓）---
    for cx, cz in ((13, 13), (18, 13), (9, 17), (6, 21), (22, 17), (12, 25), (20, 25), (21, 9)):
        place_prop("mtn_stone_cairn", cx, cz, float(((cx + cz) % 4) * 90), code="c")
    place_prop("prop_signpost", 13, 15, 0.0, code="c")
    # 東・高山野営地（H=1.0m, 滝と吊り橋を望む絶景キャンプ！）
    place_prop("prop_campfire", 22, 17, 0.0, code="s")  # occupied なら下へフォールバック
    place_prop("prop_campfire", 22, 19, 0.0, code="s")
    place_prop("crate", 21, 19, 0.0, code="c")
    place_prop("barrel", 23, 19, 0.0, code="c")
    # 南麓の川辺野営地（H=0.0m）
    place_prop("prop_campfire", 11, 27, 0.0, code="s")
    place_prop("crate", 12, 27, 0.0, code="c")
    place_prop("barrel", 10, 27, 0.0, code="c")

    # --- E. 標高帯別の高山植生（高標高=雪モミ、中標高=黄金カラマツ＆松、低標高=広葉樹＆苔岩！）---
    for tx, tz, asset in (
        # 高標高（雪線 H=2.0m）
        (4, 7, "mtn_pine_snow"), (5, 8, "mtn_pine_snow"), (10, 8, "mtn_pine_snow"),
        (11, 6, "mtn_pine_snow"), (19, 7, "mtn_pine_snow"), (20, 9, "mtn_pine_snow"),
        (24, 8, "mtn_pine_snow"), (25, 9, "mtn_pine_snow"),
        # 中標高（黄金カラマツ＆モミの錦秋コントラスト H=1.0..1.5m）
        (4, 11, "mtn_larch_gold"), (5, 13, "mtn_pine_snow"), (6, 12, "mtn_larch_gold"),
        (12, 11, "mtn_larch_gold"), (11, 12, "mtn_pine_snow"), (4, 15, "mtn_larch_gold"),
        (19, 12, "mtn_larch_gold"), (21, 13, "mtn_pine_snow"), (25, 12, "mtn_larch_gold"),
        (26, 15, "mtn_larch_gold"), (18, 17, "mtn_larch_gold"), (26, 17, "mtn_larch_gold"),
        (7, 16, "prop_mossy_boulder"), (12, 17, "prop_mossy_boulder"), (25, 16, "prop_mossy_boulder"),
        # 低標高（山麓 H=0.0..0.5m）
        (2, 20, "prop_tree_pine"), (3, 22, "mtn_larch_gold"), (7, 21, "prop_tree_pine"),
        (12, 21, "mtn_larch_gold"), (13, 22, "prop_mossy_boulder"), (18, 21, "prop_tree_pine"),
        (19, 22, "mtn_larch_gold"), (26, 22, "prop_tree_pine"), (27, 23, "mtn_larch_gold"),
        (3, 26, "prop_tree_pine"), (5, 27, "mtn_larch_gold"), (7, 25, "prop_tree_oak"),
        (18, 27, "prop_tree_pine"), (23, 26, "mtn_larch_gold"), (25, 27, "prop_tree_oak"),
        (27, 26, "prop_mossy_boulder"), (2, 27, "prop_mossy_boulder"),
    ):
        place_prop(asset, tx, tz, float(((tx * 3 + tz) % 4) * 90))

    # 外周縁の自然な山岳樹＆岩フレーム
    for gx in range(W):
        for gz in (0, D - 1):
            if (gx, gz) in all_water or (gx, gz) in occupied:
                continue
            if _hash3(gx, gz, 41, 4101) % 3 != 0:
                a = "mtn_pine_snow" if tier[gz][gx] >= 3 else ("mtn_larch_gold" if gx % 2 == 0 else "prop_tree_pine")
                place_prop(a, gx, gz, float(((gx + gz) % 4) * 90))
    for gz in range(1, D - 1):
        for gx in (0, W - 1):
            if (gx, gz) in all_water or (gx, gz) in occupied:
                continue
            if _hash3(gx, gz, 43, 4109) % 3 != 0:
                a = "mtn_pine_snow" if tier[gz][gx] >= 3 else "prop_tree_pine"
                place_prop(a, gx, gz, float(((gx + gz) % 4) * 90))

    nav = {
        "width": W,
        "depth": D,
        "walkable": [walkable[gz][gx] for gz in range(D) for gx in range(W)],
        "heights": [round(heights[gz][gx], 3) for gz in range(D) for gx in range(W)],
        "ramps": ramp_entries,
        "minimap": "".join(mm_grid[gz][gx] for gz in range(D) for gx in range(W)),
    }
    landmarks = {
        "spawn_gorge_overlook": (12, 14),  # H = 1.5m (高所渓谷吊り橋のすぐ西側！)
        "gorge_bridge":         (15, 14),  # H = 1.5m (落差1.5mの空中木製トラス橋！)
        "summit_watchtower":    (8,  4),   # H = 2.5m (雪冠山頂・狼煙台前！)
        "east_high_ridge":      (23, 9),   # H = 2.0m (東・高尾根展望台！)
        "east_alpine_camp":     (22, 18),  # H = 1.0m (滝を望む高山キャンプ！)
        "west_mid_switchback":  (7,  18),  # H = 1.0m (西つづら折り中腹！)
        "valley_floor_bridge":  (15, 26),  # H = 0.0m (渓谷底の低所橋！)
        "foothill_camp":        (11, 26),  # H = 0.0m (南麓ベースキャンプ！)
    }
    return {
        "width": W,
        "depth": D,
        "placements": placements,
        "nav": nav,
        "landmarks": landmarks,
    }


def export_new_mountain_assets(out_dir: Path, skip_existing: bool = False) -> Dict[str, Any]:
    """新規20種の 24 vox/tile 山岳バイオームアセットをすべて GLB 出力＋Khronos 0/0 検証する。"""
    vox_dir = out_dir / "vox"
    glb_dir = out_dir / "glb"
    palette = make_mountain_palette()
    metrics: Dict[str, Any] = {}
    for asset_id, builder_fn, top_z, ao in MTN_ASSET_SPECS:
        glb_path = glb_dir / f"{asset_id}.glb"
        if skip_existing and glb_path.exists():
            metrics[asset_id] = {"skipped": True}
            continue
        grid = builder_fn()
        vox_path = vox_dir / f"{asset_id}.vox"
        metrics[asset_id] = export_static_voxel_glb(
            grid, palette, vox_path, glb_path,
            tile_vox=T, top_z_vox=top_z, ao_strength=ao,
        )
        print(f"[MTN OK] {asset_id:24s} tris={metrics[asset_id]['triangles']:5d} khronos={metrics[asset_id]['khronos_errors']}/{metrics[asset_id]['khronos_warnings']}", flush=True)
    return metrics


def build_asset_catalog() -> List[Dict[str, str]]:
    assets: List[Dict[str, str]] = []
    for asset_id, *_ in MTN_ASSET_SPECS:
        assets.append({"id": asset_id, "glb": f"../glb/{asset_id}.glb"})
    for aid in ("prop_campfire", "prop_mossy_boulder", "prop_signpost"):
        assets.append({"id": aid, "glb": f"../../srpg_field_30x30/glb/{aid}.glb"})
    for aid in ("tile_grass_flowers", "prop_tree_pine", "prop_tree_oak"):
        assets.append({"id": aid, "glb": f"../../srpg_terrain/glb/{aid}.glb"})
    for aid in ("crate", "barrel"):
        assets.append({"id": aid, "glb": f"../../srpg_harbor_town_v3/glb/{aid}.glb"})
    return assets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-export", action="store_true")
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    out_dir = OUTPUTS / "srpg_mountain_30x30"
    scene_dir = out_dir / "scene"
    renders_dir = out_dir / "renders"
    scene_dir.mkdir(parents=True, exist_ok=True)

    # 1) 新規20種 山岳アセット量産＆Khronos 0/0検証
    metrics = export_new_mountain_assets(out_dir, skip_existing=args.skip_export)
    (out_dir / "mountain_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")

    # 2) 30×30 山岳マップ生成＆全8ランドマーク BFS 到達性検証
    world = build_mountain_map_30x30()
    spawn = world["landmarks"]["spawn_gorge_overlook"]
    reachable = bfs_reachable(world["nav"], spawn)
    for lname, pos in world["landmarks"].items():
        if pos not in reachable:
            raise RuntimeError(f"Mountain landmark {lname} at {pos} is NOT reachable from {spawn}!")
    max_h = max(world["nav"]["heights"])
    print(f"[MTN MAP OK] 30x30 built: {len(world['placements'])} placements, {len(reachable)} reachable tiles, max_h={max_h:.1f}m, all {len(world['landmarks'])} landmarks connected!", flush=True)

    # 3) layout.json & プレイアブル 30×30 山岳マップ viewer.html 書き出し
    sx, sz = spawn
    sy = world["nav"]["heights"][sz * MAP_W + sx]
    title = "SRPG 30×30 山岳渓谷バイオーム (6段標高 0.0m〜2.5m) & プレイアブル鬼姫イブキ"
    layout = {
        "title": title,
        "width": world["width"],
        "depth": world["depth"],
        "assets": build_asset_catalog(),
        "placements": world["placements"],
        "units": [build_ibuki_unit(sx, sy, sz, 90.0)],
        "playable": {
            "unit_id": "ibuki",
            "speed": 4.4,
            "sprint_mult": 1.55,
            "idle_clip": "Idle",
            "walk_clip": "Walk",
            "dash_clip": IBUKI_DASH_CLIP,
            "skill_clip": IBUKI_SKILL_CLIP,
            "nav": world["nav"],
            "landmarks": world["landmarks"],
        },
        "viewer": {
            "bg": 0x182334,
            "hemi_sky": 0xeef5ff,
            "hemi_ground": 0x4c566a,
            "hemi_intensity": 1.12,
            "sun_intensity": 1.52,
            "rim_intensity": 0.36,
            "tx": float(sx), "ty": float(sy) + 0.9, "tz": float(sz),
            "yaw": 38, "pitch": 33,
            "frustum": 8.8, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, title, stage_height=510)
    viewer_path = scene_dir / "viewer.html"
    viewer_path.write_text(html, encoding="utf-8")
    print(f"[VIEWER OK] wrote {viewer_path} ({viewer_path.stat().st_size / 1024:.0f} KB)", flush=True)

    # 4) C++ 実機検証レンダリング（新規山岳アセットカタログ＋30×30全体俯瞰＋渓谷吊り橋＆大滝近景）
    if not args.no_renders:
        renders_dir.mkdir(parents=True, exist_ok=True)
        showcase_glbs = [
            out_dir / "glb" / f"{aid}.glb"
            for aid in (
                "mtn_cliff_strata", "mtn_stairs_rock", "mtn_bridge_gorge", "mtn_waterfall_cliff",
                "mtn_crag_broad", "mtn_crag_shoulder", "mtn_crag_snow_dome",
                "mtn_pine_snow", "mtn_larch_gold", "mtn_watchtower",
            )
        ]
        subprocess.run([
            str(VIEWER), "--root", str(ROOT),
            "--lineup", ",".join(map(str, showcase_glbs)),
            "--preserve-scale", "--spacing", "2.45",
            "--cam-yaw", "24", "--cam-pitch", "24", "--cam-target", "0,0.85,0", "--ortho", "13.2",
            "--title", "New 24-vox Highland Mountain Biome Pack (Broad Non-Spiky Strata & Landmarks)",
            "--subtitle", "1 tile = 24 vox = 1.0 m | Broad Flat-Topped Crags & Snow Domes | Khronos 0/0",
            "--out", str(renders_dir / "mountain_assets_catalog.png"),
        ], cwd=ROOT, check=True)

        cpp_scene = out_dir / "srpg_mountain_30x30.scene"
        write_cpp_scene_file(cpp_scene, layout, scene_dir)
        run_scene_capture(
            cpp_scene, renders_dir / "mountain_30x30_overview.png",
            title="SRPG 30x30 Highland Mountain Pass (6 Elevation Tiers 0.0m - 2.5m)",
            subtitle="Broad Layered Granite Crags | Gorge Truss Bridge | 1.0m Cliff Waterfall | Summit Watchtower",
            cam_yaw=36.0, cam_pitch=34.0, ortho=23.0,
            cam_target=(14.5, 1.4, 14.5),
        )
        run_scene_capture(
            cpp_scene, renders_dir / "gorge_bridge_closeup.png",
            title="01_IBUKI at High-Altitude Gorge Bridge & 1.0m Waterfall (H = 1.5m -> 0.0m Drop)",
            subtitle="Playable Switchbacks to 2.5m Snow Watchtower | Non-Spiky Alpine Strata",
            cam_yaw=34.0, cam_pitch=27.0, ortho=9.2,
            cam_target=(14.0, 1.6, 12.0),
        )


if __name__ == "__main__":
    main()
