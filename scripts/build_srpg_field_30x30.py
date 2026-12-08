r"""新規20種の 24 vox/tile フィールドタイルを量産・Khronos検証し、
30×30（900マス）の多段標高SRPG広大マップ＋自由に操作できるイブキ（WASD/矢印/クリック移動＋鬼技VFX）を生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_srpg_field_30x30.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_srpg_diorama_demo import run_scene_capture
from export_scene_viewer import build_viewer_html
from procedural_field_tiles import FIELD_ASSET_SPECS, T, make_field_palette
from srpg_terrain_builder import PROJECT_ROOT, _hash3, export_static_voxel_glb


ROOT = PROJECT_ROOT
CONFIG = ROOT / "configs"
OUTPUTS = ROOT / "outputs"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"

MAP_W = 30
MAP_D = 30
IBUKI_DASH_CLIP = "Combo1_Slash"
IBUKI_SKILL_CLIP = "Combo3_Benitsuki"


def build_ibuki_unit(x: float, y: float, z: float, yaw: float) -> dict:
    """フィールドと山岳で共通のプレイアブルモデルと技演出を定義する。"""
    ibuki_v1_anim = json.loads((CONFIG / "ibuki_animations.json").read_text(encoding="utf-8"))
    vfx = dict(ibuki_v1_anim["clips"]["BenitsukiSlash"]["vfx"], clip=IBUKI_SKILL_CLIP)
    return {
        "id": "ibuki",
        "glb": "../../ibuki_v2/glb/ibuki_v2.glb",
        "x": float(x), "y": float(y), "z": float(z), "yaw": float(yaw), "scale": 1.0,
        "clips": ["Idle", "Walk", IBUKI_DASH_CLIP, IBUKI_SKILL_CLIP],
        "vfx": vfx,
    }

# Three.js rotation.y (+90 deg): N(0,-1) -> W(-1,0) -> S(0,+1) -> E(+1,0) -> N
_ROT_CW_Y = {"N": "W", "W": "S", "S": "E", "E": "N"}


def _rot_dirs(dirs: Set[str], steps: int) -> Set[str]:
    cur = set(dirs)
    for _ in range(steps % 4):
        cur = {_ROT_CW_Y[d] for d in cur}
    return cur


def _pick_auto_tile(
    target_dirs: Set[str],
    shapes: Tuple[Tuple[str, Set[str]], ...],
    fallback: str,
) -> Tuple[str, float]:
    """隣接接続集合 target_dirs に厳密一致する (asset_id, yaw_deg) を返す。"""
    for asset_id, base_dirs in shapes:
        for k in range(4):
            if _rot_dirs(base_dirs, k) == target_dirs:
                return asset_id, float(k * 90)
    return fallback, 0.0


COBBLE_SHAPES = (
    ("tile_cobble_cross",    {"N", "S", "E", "W"}),
    ("tile_cobble_t",        {"N", "E", "W"}),
    ("tile_cobble_corner",   {"N", "E"}),
    ("tile_cobble_straight", {"N", "S"}),
)

RIVER_SHAPES = (
    ("river_cross",      {"N", "S", "E", "W"}),
    ("river_t_junction", {"N", "E", "W"}),
    ("river_corner",     {"N", "E"}),
    ("river_straight",   {"N", "S"}),
    ("river_end",        {"S"}),
)


def build_map_30x30() -> Dict[str, Any]:
    """30×30 多段標高SRPGフィールドマップの配置・歩行可否・標高・ミニマップ色を一括生成する。"""
    W, D = MAP_W, MAP_D

    # 標高グリッド (0.0 / 0.5 / 1.0)
    elev = [[0.0 for _ in range(W)] for _ in range(D)]
    for gz in range(D):
        for gx in range(W):
            # 1) 北中央・鬼神社の高台（Tier 1: y=0.5, Tier 2: y=1.0）
            if 9 <= gx <= 20 and 1 <= gz <= 9:
                elev[gz][gx] = 0.5
            if 11 <= gx <= 18 and 2 <= gz <= 6:
                elev[gz][gx] = 1.0
            # 2) 東・古代遺跡の岩盤高台（Tier 1: y=0.5）
            if 23 <= gx <= 28 and 4 <= gz <= 10:
                elev[gz][gx] = 0.5
            # 3) 北西・見晴らし松林の丘（Tier 1: y=0.5）
            if 1 <= gx <= 5 and 1 <= gz <= 6:
                elev[gz][gx] = 0.5

    # 歩行昇降できる石段（stairs: (gx, gz) -> (base_y, yaw_deg, climb_dx, climb_dz)）
    # yaw=0: 南(+Z)から北(-Z)へ昇る / yaw=90: 西(-X)へ / yaw=180: 南(+Z)へ / yaw=270: 東(+X)へ
    stairs: Dict[Tuple[int, int], Tuple[float, float, int, int]] = {
        # 鬼神社表参道（鳥居中央軸 x=14 に一直線: 0.0 -> 0.5）
        (14, 10): (0.0, 0.0, 0, -1),
        # 鬼神社本殿石段（鳥居奥: 0.5 -> 1.0）
        (14, 7):  (0.5, 0.0, 0, -1),
        # 東・古代遺跡高台への石段（西→東へ 0.0 -> 0.5）
        (22, 8):  (0.0, 270.0, 1, 0),
        (22, 9):  (0.0, 270.0, 1, 0),
        # 北西・松林丘への石段（南→北へ 0.0 -> 0.5）
        (4, 7):   (0.0, 0.0, 0, -1),
    }

    # 川＆滝ネットワーク（高台の源流→滝→蛇行する清流→睡蓮の池→東西端へ！）
    waterfall_cell = (24, 11)  # 東高台(24,10, h=0.5)から南(24,12, h=0.0)へ落下する滝！
    spring_cell = (24, 10)     # 東高台上の湧水(h=0.5)

    # 低地(h=0.0)の蛇行河川パス（西端 x=0 から東端 x=29 まで貫通＋滝支流合流）
    river_set: Set[Tuple[int, int]] = set()
    # 西〜中央〜南〜東の本流（連続4近傍チェーン）
    main_river_pts = [
        (0, 17), (1, 17), (2, 17), (3, 17), (4, 17), (5, 17), (6, 17), (7, 17), (8, 17),
        (8, 18), (9, 18), (10, 18), (11, 18), (12, 18), (13, 18), (14, 18), (15, 18), (16, 18),
        (16, 17), (17, 17), (18, 17), (19, 17),
        # 睡蓮の池へ合流し東端へ抜ける
        (23, 17), (24, 17), (25, 17), (25, 18), (26, 18), (27, 18), (28, 18), (29, 18),
        # 滝(24,11)から南下して池・本流へ合流する清流支流
        (24, 12), (24, 13), (24, 14), (24, 15), (24, 16),
    ]
    for pt in main_river_pts:
        river_set.add(pt)

    # 睡蓮の池（20..22, 16..18: 3×3 の穏やかな蓮池、川と接続！）
    pond_set: Set[Tuple[int, int]] = set()
    for gx in range(20, 23):
        for gz in range(16, 19):
            pond_set.add((gx, gz))

    water_all = river_set | pond_set | {waterfall_cell, spring_cell}

    # 4本の歩行可能な橋（川タイルの上に重ね置き！）
    bridges: Dict[Tuple[int, int], Tuple[str, float]] = {
        (14, 18): ("bridge_stone_arch",  90.0),   # 中央大街道の石造アーチ橋（E-W川を南北横断）
        (6,  17): ("bridge_wood_single", 90.0),   # 西・辺境の村への木橋（E-W川を南北横断）
        (26, 18): ("bridge_wood_single", 90.0),   # 東・野営地への木橋（E-W川を南北横断）
        (24, 13): ("bridge_wood_single",  0.0),   # 滝見の木橋（N-S滝支流を東西横断！）
    }

    # 石畳の街道ネットワーク（全5エリアをぐるっと繋ぐ！）
    cobble_set: Set[Tuple[int, int]] = set()
    # 中央南北大街道（鬼神社石段(14,10) <-> 中央十字路(14,14) <-> 石橋(14,18) <-> 南街道(14,24)）
    for gz in range(11, 25):
        if (14, gz) not in water_all:
            cobble_set.add((14, gz))
    # 東西幹線街道（西の松林道(4,14) <-> 中央十字路(14,14) <-> 東の遺跡道(21,14)）
    for gx in range(4, 22):
        if (gx, 14) not in water_all:
            cobble_set.add((gx, 14))
    # 西ルート：北西丘石段(4,7)へ北上＆西橋(6,17)へ南下→村広場(8,22)へ接続
    for gz in range(8, 15):
        cobble_set.add((4, gz))
    for gz in range(14, 23):
        if (6, gz) not in water_all:
            cobble_set.add((6, gz))
    for gx in range(6, 15):
        cobble_set.add((gx, 22))
    # 東ルート：(21,14) から北上して遺跡石段(22,8..9)へ接続
    for gz in range(8, 15):
        cobble_set.add((21, gz))
    # 南東ルート：中央南(14,24) から東橋(26,18)＆焚き火野営地(22,24)へ接続
    for gx in range(14, 27):
        cobble_set.add((gx, 24))
    for gz in range(19, 25):
        if (26, gz) not in water_all:
            cobble_set.add((26, gz))
    # 東橋北側から遺跡側(26,14..17)へもぐるっと周回可能に！
    for gz in range(12, 18):
        if (26, gz) not in water_all:
            cobble_set.add((26, gz))
    for gx in range(21, 27):
        if (gx, 13) not in water_all:
            cobble_set.add((gx, 13))

    # 特別地表面（鬼神社境内・村広場・麦畑・桜吹雪エリア）
    shrine_floor: Set[Tuple[int, int]] = set()
    for gx in range(11, 19):
        for gz in range(2, 7):
            shrine_floor.add((gx, gz))
    for gx in range(13, 17):
        for gz in range(8, 10):
            shrine_floor.add((gx, gz))

    village_plaza: Set[Tuple[int, int]] = set()
    for gx in range(6, 12):
        for gz in range(20, 24):
            village_plaza.add((gx, gz))

    wheat_cells: Set[Tuple[int, int]] = set()
    for gx in range(2, 6):
        for gz in range(23, 28):
            wheat_cells.add((gx, gz))

    # ------------------------------------------------------------------
    # 配置リスト生成（床タイル → 橋・階段 → 建物・ランドマーク・プロップ）
    # ------------------------------------------------------------------
    placements: List[Dict[str, Any]] = []
    walkable = [[1 for _ in range(W)] for _ in range(D)]
    heights = [[0.0 for _ in range(W)] for _ in range(D)]
    # ミニマップ用の地形カラーコード: g=grass, r=road, w=water, b=bridge, s=shrine, p=plaza, f=farm, h=highland, t=tree/block
    mm_grid = [["g" for _ in range(W)] for _ in range(D)]
    ramp_entries: List[Dict[str, Any]] = []

    def add_p(asset: str, x: float, y: float, z: float, yaw: float = 0.0) -> None:
        placements.append({"asset": asset, "x": round(x, 3), "y": round(y, 3), "z": round(z, 3), "yaw": yaw})

    # 1) 全 30×30 地形タイル
    for gz in range(D):
        for gx in range(W):
            h = elev[gz][gx]
            heights[gz][gx] = h

            # 石段タイル（0.0 -> 0.5 または 0.5 -> 1.0）
            if (gx, gz) in stairs:
                base_y, syaw, cdx, cdz = stairs[(gx, gz)]
                if base_y > 0.0:
                    add_p("tile_cliff_wall", float(gx), 0.0, float(gz), 0.0)
                add_p("tile_stone_stairs", float(gx), base_y, float(gz), syaw)
                heights[gz][gx] = base_y + 0.25
                mm_grid[gz][gx] = "r"
                ramp_entries.append({
                    "gx": gx, "gz": gz,
                    "low_y": base_y, "high_y": base_y + 0.5,
                    "dx": cdx, "dz": cdz,
                })
                continue

            # 滝＆高台源流
            if (gx, gz) == waterfall_cell:
                add_p("river_waterfall", float(gx), 0.0, float(gz), 0.0)
                walkable[gz][gx] = 0
                mm_grid[gz][gx] = "w"
                continue
            if (gx, gz) == spring_cell:
                add_p("tile_cliff_wall", float(gx), 0.0, float(gz), 0.0)
                add_p("river_end", float(gx), 0.5, float(gz), 0.0)
                walkable[gz][gx] = 0
                mm_grid[gz][gx] = "w"
                continue

            # 睡蓮の池
            if (gx, gz) in pond_set:
                add_p("tile_water_lily", float(gx), 0.0, float(gz), float(((gx * 3 + gz) % 4) * 90))
                walkable[gz][gx] = 0
                mm_grid[gz][gx] = "w"
                continue

            # 蛇行河川（4近傍自動接続）
            if (gx, gz) in river_set:
                dirs: Set[str] = set()
                for dname, (dx, dz) in (("N", (0, -1)), ("S", (0, 1)), ("E", (1, 0)), ("W", (-1, 0))):
                    nx, nz = gx + dx, gz + dz
                    if nx < 0 or nx >= W or (nx, nz) in water_all:
                        dirs.add(dname)
                r_asset, r_yaw = _pick_auto_tile(dirs, RIVER_SHAPES, "river_straight")
                add_p(r_asset, float(gx), 0.0, float(gz), r_yaw)
                if (gx, gz) in bridges:
                    b_asset, b_yaw = bridges[(gx, gz)]
                    add_p(b_asset, float(gx), 0.0, float(gz), b_yaw)
                    walkable[gz][gx] = 1
                    heights[gz][gx] = 0.08
                    mm_grid[gz][gx] = "b"
                else:
                    walkable[gz][gx] = 0
                    mm_grid[gz][gx] = "w"
                continue

            # 高台の土台壁（h=0.5 なら y=0.0 に1段、h=1.0 なら y=0.0 と y=0.5 に2段の崖壁を積む）
            if h >= 0.5:
                add_p("tile_cliff_wall", float(gx), 0.0, float(gz), 0.0)
            if h >= 1.0:
                add_p("tile_cliff_wall", float(gx), 0.5, float(gz), 0.0)

            # 上面タイル選択
            if (gx, gz) in shrine_floor:
                add_p("tile_shrine_flagstone", float(gx), h, float(gz), 0.0)
                mm_grid[gz][gx] = "s"
            elif (gx, gz) in cobble_set:
                dirs = set()
                for dname, (dx, dz) in (("N", (0, -1)), ("S", (0, 1)), ("E", (1, 0)), ("W", (-1, 0))):
                    nb = (gx + dx, gz + dz)
                    if nb in cobble_set or nb in bridges or nb in stairs or nb in village_plaza:
                        dirs.add(dname)
                c_asset, c_yaw = _pick_auto_tile(dirs, COBBLE_SHAPES, "tile_cobble_straight")
                add_p(c_asset, float(gx), h, float(gz), c_yaw)
                mm_grid[gz][gx] = "r"
            elif (gx, gz) in village_plaza:
                add_p("tile_stone_plaza", float(gx), h, float(gz), 0.0)
                mm_grid[gz][gx] = "p"
            elif (gx, gz) in wheat_cells:
                add_p("tile_wheat_field", float(gx), h, float(gz), 0.0)
                mm_grid[gz][gx] = "f"
            else:
                hv = _hash3(gx, gz, 19, 777)
                if 7 <= gx <= 22 and gz <= 13:
                    tile = "tile_sakura_grass" if (hv % 3 != 0) else "tile_grass_plain"
                elif h >= 0.5:
                    tile = "tile_meadow_h1" if (hv % 2 == 0) else "tile_grass_flowers"
                elif hv % 6 == 0:
                    tile = "tile_grass_flowers"
                elif hv % 9 == 0:
                    tile = "tile_sakura_grass"
                else:
                    tile = "tile_grass_plain"
                add_p(tile, float(gx), h, float(gz), float((hv % 4) * 90))
                mm_grid[gz][gx] = "h" if h >= 0.5 else "g"

    # 2) ランドマーク建築＆プロップ配置（衝突セルを同時登録）
    occupied_props: Set[Tuple[int, int]] = set()

    def place_prop(asset: str, gx: int, gz: int, yaw: float = 0.0, block: bool = True) -> None:
        if not (0 <= gx < W and 0 <= gz < D):
            return
        if (gx, gz) in water_all or (gx, gz) in stairs or (gx, gz) in cobble_set:
            return
        add_p(asset, float(gx), elev[gz][gx], float(gz), yaw)
        occupied_props.add((gx, gz))
        if block:
            walkable[gz][gx] = 0
            mm_grid[gz][gx] = "t"

    def place_2x2(asset: str, gx0: int, gz0: int, yaw: float = 0.0, code: str = "t") -> None:
        y = elev[gz0][gx0]
        add_p(asset, gx0 + 0.5, y, gz0 + 0.5, yaw)
        for dx in (0, 1):
            for dz in (0, 1):
                occupied_props.add((gx0 + dx, gz0 + dz))
                walkable[gz0 + dz][gx0 + dx] = 0
                mm_grid[gz0 + dz][gx0 + dx] = code

    # --- A. 北中央・鬼神社ランドマーク ---
    # 2×2 鬼神社の祠＆真紅宝玉祭壇（高台 Tier 2 中央）
    place_2x2("prop_shrine_altar", 14, 2, yaw=0.0, code="s")
    # 3マス幅の朱塗り大鳥居（x=14, z=8, y=0.5 — 左右柱(13,8),(15,8)のみ通行不可、中央(14,8)はくぐり抜け可！）
    add_p("prop_torii_gate", 14.0, 0.5, 8.0, 0.0)
    for px in (13, 15):
        occupied_props.add((px, 8))
        walkable[8][px] = 0
        mm_grid[8][px] = "s"
    # 境内の石灯籠（鳥居軸 x=14 を左右対称に挟む！）
    for lx, lz in ((12, 5), (16, 5), (12, 9), (16, 9), (13, 11), (15, 11)):
        place_prop("prop_stone_lantern", lx, lz, 0.0)
    # 神社を囲む満開の桜並木！
    for sx, sz in ((10, 2), (10, 5), (10, 8), (19, 2), (19, 5), (19, 8), (12, 2), (17, 2), (11, 11), (18, 11)):
        place_prop("prop_tree_sakura", sx, sz, float(((sx + sz) % 4) * 90))

    # --- B. 南西・辺境の村＆黄金麦畑 ---
    place_2x2("cottage_s", 2, 19, yaw=0.0, code="p")
    place_2x2("cottage_s", 8, 24, yaw=180.0, code="p")
    place_2x2("well", 8, 20, yaw=0.0, code="p")
    for lx, lz in ((7, 21), (11, 21), (7, 23)):
        place_prop("lamp", lx, lz, 0.0)
    place_prop("crate", 5, 20, 0.0)
    place_prop("barrel", 5, 21, 0.0)
    place_prop("crate", 10, 24, 90.0)
    place_prop("barrel", 10, 25, 0.0)
    # 十字路＆村入口の道標
    place_prop("prop_signpost", 13, 13, 0.0)
    place_prop("prop_signpost", 13, 21, 90.0)
    # 麦畑沿いの木柵（入口2マスは開放して麦畑の中へ走れる！）
    for fx in (2, 3, 5):
        place_prop("prop_wood_fence", fx, 22, 0.0)
    for fz in (23, 24, 26, 27):
        place_prop("prop_wood_fence", 1, fz, 90.0)

    # --- C. 東・古代遺跡の高台＆紅葉桜林 ---
    for px, pz in ((24, 5), (27, 5), (27, 8)):
        place_prop("prop_ruin_pillar", px, pz, 0.0)
    for px, pz in ((24, 8), (26, 6), (23, 5)):
        place_prop("prop_ruin_pillar_broken", px, pz, float(((px + pz) % 4) * 90))
    for rx, rz in ((25, 4), (28, 7), (28, 9), (23, 11)):
        place_prop("prop_mossy_boulder", rx, rz, float(((rx * 2 + rz) % 4) * 90))
    for tx, tz in ((21, 4), (21, 6), (28, 4), (27, 11)):
        place_prop("prop_tree_autumn", tx, tz, float(((tx + tz) % 4) * 90))

    # --- D. 南東・野営地の焚き火＆ささやきの森 ---
    place_prop("prop_campfire", 22, 22, 0.0)
    place_prop("crate", 21, 21, 0.0)
    place_prop("barrel", 23, 21, 0.0)
    for tx, tz, t_asset in (
        (19, 20, "prop_tree_oak"), (20, 21, "prop_tree_pine"), (24, 20, "prop_tree_autumn"),
        (18, 25, "prop_tree_oak"), (20, 26, "prop_tree_sakura"), (24, 26, "prop_tree_pine"),
        (26, 25, "prop_tree_autumn"), (27, 22, "prop_tree_oak"), (17, 22, "prop_cover_bush_rock"),
        (16, 26, "prop_mossy_boulder"), (23, 27, "prop_cover_bush_rock"),
    ):
        place_prop(t_asset, tx, tz, float(((tx * 3 + tz) % 4) * 90))

    # --- E. 北西・松林の高台＆街道脇の点景 ---
    for tx, tz, t_asset in (
        (2, 2, "prop_tree_pine"), (4, 2, "prop_tree_pine"), (2, 4, "prop_tree_autumn"),
        (5, 4, "prop_mossy_boulder"), (2, 8, "prop_tree_oak"), (7, 5, "prop_tree_pine"),
        (7, 8, "prop_tree_sakura"), (8, 11, "prop_tree_oak"), (2, 12, "prop_tree_pine"),
        (7, 13, "prop_cover_bush_rock"), (11, 16, "prop_mossy_boulder"), (17, 15, "prop_tree_sakura"),
        (19, 13, "prop_tree_autumn"), (12, 26, "prop_tree_oak"), (13, 27, "prop_tree_sakura"),
    ):
        place_prop(t_asset, tx, tz, float(((tx + tz * 2) % 4) * 90))

    # --- F. マップ外周の自然フレーム（木々＆苔岩で30×30を立体的に額縁化！） ---
    tree_cycle = ("prop_tree_pine", "prop_tree_oak", "prop_tree_autumn", "prop_tree_sakura", "prop_mossy_boulder")
    for gx in range(W):
        for gz in (0, D - 1):
            if (gx, gz) in water_all or (gx, gz) in occupied_props:
                continue
            if _hash3(gx, gz, 31, 901) % 3 != 0:
                place_prop(tree_cycle[_hash3(gx, gz, 5, 902) % len(tree_cycle)], gx, gz, float(((gx + gz) % 4) * 90))
    for gz in range(1, D - 1):
        for gx in (0, W - 1):
            if (gx, gz) in water_all or (gx, gz) in occupied_props:
                continue
            if _hash3(gx, gz, 37, 903) % 3 != 0:
                place_prop(tree_cycle[_hash3(gx, gz, 7, 904) % len(tree_cycle)], gx, gz, float(((gx + gz) % 4) * 90))

    # ナビゲーション＆ミニマップ情報をフラット化（JSON軽量化）
    nav = {
        "width": W,
        "depth": D,
        "walkable": [walkable[gz][gx] for gz in range(D) for gx in range(W)],
        "heights": [round(heights[gz][gx], 3) for gz in range(D) for gx in range(W)],
        "ramps": ramp_entries,
        "minimap": "".join(mm_grid[gz][gx] for gz in range(D) for gx in range(W)),
    }
    landmarks = {
        "spawn":          (14, 14),
        "torii_pass":     (14, 8),
        "oni_shrine":     (14, 5),
        "village_plaza":  (7, 22),
        "wheat_field":    (4, 25),
        "east_ruins":     (25, 8),
        "campfire_camp":  (22, 23),
        "nw_hill":        (4, 5),
    }
    return {
        "width": W,
        "depth": D,
        "placements": placements,
        "nav": nav,
        "landmarks": landmarks,
    }


def bfs_reachable(nav: Dict[str, Any], start: Tuple[int, int]) -> Set[Tuple[int, int]]:
    """段差 0.52m 以下（階段経由）で到達可能な全タイルを BFS で列挙する。"""
    W, D = nav["width"], nav["depth"]
    wk = nav["walkable"]
    hs = nav["heights"]
    sx, sz = start
    if not wk[sz * W + sx]:
        return set()
    visited = {(sx, sz)}
    q = deque([(sx, sz)])
    while q:
        x, z = q.popleft()
        h0 = hs[z * W + x]
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, nz = x + dx, z + dz
            if 0 <= nx < W and 0 <= nz < D and (nx, nz) not in visited:
                idx = nz * W + nx
                if wk[idx] and abs(hs[idx] - h0) <= 0.35:
                    visited.add((nx, nz))
                    q.append((nx, nz))
    return visited


def export_new_field_tiles(out_dir: Path, skip_existing: bool = False) -> Dict[str, Any]:
    """新規20種の 24 vox/tile フィールドアセットをすべて GLB 出力＋Khronos 0/0 検証する。"""
    vox_dir = out_dir / "vox"
    glb_dir = out_dir / "glb"
    palette = make_field_palette()
    metrics: Dict[str, Any] = {}
    for asset_id, builder_fn, top_z, ao in FIELD_ASSET_SPECS:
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
        print(f"[TILE OK] {asset_id:24s} tris={metrics[asset_id]['triangles']:5d} khronos={metrics[asset_id]['khronos_errors']}/{metrics[asset_id]['khronos_warnings']}", flush=True)
    return metrics


def build_asset_catalog(scene_dir: Path) -> List[Dict[str, str]]:
    """新規20種＋既存 srpg_terrain＋港町v3小物のアセット辞書を返す。"""
    assets: List[Dict[str, str]] = []
    # 1) 新規量産20種 (outputs/srpg_field_30x30/glb)
    for asset_id, *_ in FIELD_ASSET_SPECS:
        assets.append({"id": asset_id, "glb": f"../glb/{asset_id}.glb"})
    # 2) 既存 srpg_terrain (outputs/srpg_terrain/glb)
    for aid in (
        "tile_grass_plain", "tile_grass_flowers", "tile_meadow_h1", "tile_dirt_road", "tile_stone_plaza",
        "river_straight", "river_corner", "river_t_junction", "river_cross", "river_end", "river_waterfall",
        "bridge_stone_arch", "bridge_wood_single",
        "prop_tree_oak", "prop_tree_pine", "prop_tree_autumn", "prop_cover_bush_rock",
    ):
        assets.append({"id": aid, "glb": f"../../srpg_terrain/glb/{aid}.glb"})
    # 3) 既存 港町v3 建築＆小物 (outputs/srpg_harbor_town_v3/glb)
    for aid in ("cottage_s", "well", "crate", "barrel", "lamp"):
        assets.append({"id": aid, "glb": f"../../srpg_harbor_town_v3/glb/{aid}.glb"})
    return assets


def write_cpp_scene_file(scene_path: Path, layout: Dict[str, Any], scene_dir: Path) -> None:
    """C++ quarter_viewer.exe --scene 用のジオラマ .scene テキストを生成する。"""
    asset_map = {a["id"]: (scene_dir / a["glb"]).resolve() for a in layout["assets"]}
    lines = [
        "# SRPG 30x30 Tactical Field World + Playable 01_IBUKI",
        "# Format: glb_path  x  y  z  rotY_deg  scale  outline  clip  anim_frac",
    ]
    for p in layout["placements"]:
        rel = asset_map[p["asset"]].relative_to(ROOT).as_posix()
        lines.append(f"{rel} {p['x']:.3f} {p['y']:.3f} {p['z']:.3f} {p.get('yaw', 0.0):.1f} 1.000 0 0 0.000")
    for u in layout.get("units", []):
        urel = (scene_dir / u["glb"]).resolve().relative_to(ROOT).as_posix()
        lines.append(f"{urel} {u['x']:.3f} {u['y']:.3f} {u['z']:.3f} {u.get('yaw', 0.0):.1f} {u.get('scale', 1.0):.3f} 1 0 0.000")
    scene_path.parent.mkdir(parents=True, exist_ok=True)
    scene_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-export", action="store_true")
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    out_dir = OUTPUTS / "srpg_field_30x30"
    scene_dir = out_dir / "scene"
    renders_dir = out_dir / "renders"
    scene_dir.mkdir(parents=True, exist_ok=True)

    # 1) 新規20タイル量産＋Khronos検証
    metrics = export_new_field_tiles(out_dir, skip_existing=args.skip_export)
    (out_dir / "tile_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")

    # 2) 30×30 マップ構築＆到達性検証
    world = build_map_30x30()
    reachable = bfs_reachable(world["nav"], world["landmarks"]["spawn"])
    for lname, pos in world["landmarks"].items():
        if pos not in reachable:
            raise RuntimeError(f"Landmark {lname} at {pos} is NOT reachable from spawn!")
    print(f"[MAP OK] 30x30 built: {len(world['placements'])} placements, {len(reachable)} reachable tiles, all {len(world['landmarks'])} landmarks connected!", flush=True)

    # 3) layout.json & プレイアブル 30×30 viewer.html 書き出し
    sx, sz = world["landmarks"]["spawn"]
    assets = build_asset_catalog(scene_dir)
    title = "SRPG 30×30 広大フィールド & プレイアブル鬼姫イブキ"
    layout = {
        "title": title,
        "width": world["width"],
        "depth": world["depth"],
        "assets": assets,
        "placements": world["placements"],
        "units": [build_ibuki_unit(sx, 0.0, sz, 0.0)],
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
            "bg": 0x162030,
            "hemi_sky": 0xfff8f0,
            "hemi_ground": 0x526074,
            "hemi_intensity": 1.12,
            "sun_intensity": 1.48,
            "rim_intensity": 0.34,
            "tx": float(sx), "ty": 0.9, "tz": float(sz),
            "yaw": 36, "pitch": 34,
            "frustum": 8.6, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, title, stage_height=510)
    viewer_path = scene_dir / "viewer.html"
    viewer_path.write_text(html, encoding="utf-8")
    print(f"[VIEWER OK] wrote {viewer_path} ({viewer_path.stat().st_size / 1024:.0f} KB)", flush=True)

    # 4) C++ 実機検証レンダリング（新規プロップカタログ＋30×30全体ジオラマ＋神社＆イブキ近景）
    if not args.no_renders:
        renders_dir.mkdir(parents=True, exist_ok=True)
        # 新規タイル＆プロップ代表ラインナップ
        showcase_glbs = [
            out_dir / "glb" / f"{aid}.glb"
            for aid in (
                "tile_cobble_cross", "tile_stone_stairs", "tile_water_lily", "tile_wheat_field",
                "prop_tree_sakura", "prop_torii_gate", "prop_shrine_altar", "prop_stone_lantern",
                "prop_ruin_pillar", "prop_campfire",
            )
        ]
        subprocess.run([
            str(VIEWER), "--root", str(ROOT),
            "--lineup", ",".join(map(str, showcase_glbs)),
            "--preserve-scale", "--spacing", "2.15",
            "--cam-yaw", "24", "--cam-pitch", "24", "--cam-target", "0,0.65,0", "--ortho", "11.5",
            "--title", "New 24-vox SRPG Field & Oni Shrine Expansion Pack (Sample 10 of 20)",
            "--subtitle", "1 tile = 24 vox = 1.0 m | ColorAtlas Greedy Mesh | Khronos 0/0",
            "--out", str(renders_dir / "new_tiles_catalog.png"),
        ], cwd=ROOT, check=True)

        # 30×30 全体＆近景 C++ ジオラマ撮影
        cpp_scene = out_dir / "srpg_field_30x30.scene"
        write_cpp_scene_file(cpp_scene, layout, scene_dir)
        run_scene_capture(
            cpp_scene, renders_dir / "world_30x30_overview.png",
            title="SRPG 30x30 Tactical Field World (900 Tiles + Oni Shrine + Village + Ruins)",
            subtitle="35+ Modular 24-vox Assets | Multi-Elevation Stairs, River & Waterfall | Playable 01_IBUKI",
            cam_yaw=35.0, cam_pitch=34.0, ortho=22.5,
            cam_target=(14.5, 0.6, 14.5),
        )
        run_scene_capture(
            cpp_scene, renders_dir / "shrine_ibuki_closeup.png",
            title="01_IBUKI & Highland Oni Shrine Approach (30x30 Field Close-up)",
            subtitle="Crimson Torii Gate (Walk-Through Center) | Stone Stairs | Blooming Sakura Grove",
            cam_yaw=32.0, cam_pitch=26.0, ortho=8.2,
            cam_target=(14.0, 0.9, 9.5),
        )


if __name__ == "__main__":
    main()
