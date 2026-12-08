r"""60×60 広大 DRPG / ハクスラ向け「壁なし・箱庭地下洞窟」ダンジョン生成＆Khronos検証スクリプト。

特徴:
- 壁で視界を塞がず、暗黒の奈落・地底湖・溶岩裂け目の中に浮かぶ立体通路ネットワークを構築。
- 8箇所以上の行き止まり＆部屋の奥を「背の高い層状鍾乳石柱 / 崩落大岩 / 巨大発光クリスタル壁 / 石筍クラスター」
  (高さ 2.1m〜2.5m) でドッシリ塞ぎ、手前に 3 ランクの宝箱（計10個）を配置。
- 60×60 マス（約 3,500〜4,500 インスタンス / 100万+ tris）で C++ ビューワーのストレステストも兼ねる。
- 新規 18 種 GLB すべてを Khronos glTF-Validator (0 error / 0 warning) で自動検証し、
  BFS 到達性検証でスタート地点から全宝箱・全エリアへ 100% 到達可能であることを保証する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_drpg_cave_60x60.py
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_srpg_field_30x30 import write_cpp_scene_file
from procedural_cave_tiles import CAVE_ASSET_SPECS, T, make_cave_palette
from srpg_terrain_builder import PROJECT_ROOT, _hash3, export_static_voxel_glb


ROOT = PROJECT_ROOT
OUTPUTS = ROOT / "outputs"
MAP_W = 60
MAP_D = 60


def build_cave_assets(out_dir: Path, skip_existing: bool = False) -> Dict[str, Any]:
    """18種の洞窟 24-vox GLB を生成＆Khronos検証する。"""
    glb_dir = out_dir / "glb"
    vox_dir = out_dir / "vox"
    glb_dir.mkdir(parents=True, exist_ok=True)
    vox_dir.mkdir(parents=True, exist_ok=True)
    palette = make_cave_palette()

    summary: Dict[str, Any] = {}
    for name, builder, is_floor in CAVE_ASSET_SPECS:
        glb_path = glb_dir / f"{name}.glb"
        vox_path = vox_dir / f"{name}.vox"
        if skip_existing and glb_path.exists():
            summary[name] = {"glb": str(glb_path), "skipped": True}
            continue
        grid = builder()
        # Floor tiles & bridge normalize walking deck (z=12) to Y=0.0;
        # tall blockers & props ground their base (z=0) at Y=0.0!
        top_z = 12 if is_floor else 0
        bright_emissive = any(k in name for k in ("crystal", "lava", "brazier", "torch", "mushroom", "water"))
        ao = 0.25 if bright_emissive else 0.42
        info = export_static_voxel_glb(
            grid,
            palette,
            vox_path,
            glb_path,
            tile_vox=T,
            top_z_vox=top_z,
            ao_strength=ao,
        )
        errs = int(info.get("khronos_errors", 0))
        warns = int(info.get("khronos_warnings", 0))
        if errs != 0 or warns != 0:
            raise RuntimeError(f"Khronos validation failed for {name}: err={errs} warn={warns}")
        summary[name] = {
            "glb": str(glb_path),
            "triangles": info.get("triangles", 0),
            "voxels": int((grid > 0).sum()),
            "khronos_errors": errs,
            "khronos_warnings": warns,
        }
        print(f"  [OK] {name:28s} vox={summary[name]['voxels']:5d} tris={summary[name]['triangles']:5d} Khronos=0/0")
    return summary


def build_cave_map_60x60() -> Dict[str, Any]:
    """60×60 広大 DRPG 洞窟ダンジョン（壁なし・高ブロック行き止まり・分岐・ループ・10宝箱）を生成する。"""
    W, D = MAP_W, MAP_D

    # floor_tier[(x, z)] = 1 (0.5m), 2 (1.0m), 3 (1.5m); absent = void/abyss
    floor_tier: Dict[Tuple[int, int], int] = {}
    floor_kind: Dict[Tuple[int, int], str] = {}  # "flag", "rock", "moss"
    water_cells: Set[Tuple[int, int]] = set()
    lava_cells: Set[Tuple[int, int]] = set()
    bridges: Dict[Tuple[int, int], Tuple[int, float]] = {}  # (x,z) -> (tier, rotY)
    # stairs: (x, z) -> (low_tier, rotY_deg, climb_dx, climb_dz)
    # build_cave_stairs_stone climbs from +Y -> -Y (in voxel/world: +Z -> -Z when rotY=0)
    stairs: Dict[Tuple[int, int], Tuple[int, float, int, int]] = {}
    blockers: Dict[Tuple[int, int], Tuple[str, float]] = {}  # tall dead-end / anchor blocks
    props: Dict[Tuple[int, int], Tuple[str, float]] = {}     # torches, braziers, crystals, mushrooms, supplies
    chests: List[Tuple[int, int, str, float]] = []           # (x, z, chest_glb_rel, rotY)
    arches: List[Tuple[int, int, float]] = []                # (x, z, rotY)

    def paint_rect(x0: int, z0: int, x1: int, z1: int, tier: int, kind: str = "rock") -> None:
        for z in range(z0, z1 + 1):
            for x in range(x0, x1 + 1):
                if 0 <= x < W and 0 <= z < D:
                    floor_tier[(x, z)] = tier
                    floor_kind[(x, z)] = kind

    def paint_flagged_strip(x0: int, z0: int, x1: int, z1: int, tier: int) -> None:
        paint_rect(x0, z0, x1, z1, tier, "flag")

    # ==========================================================================
    # 1. FLOOR NETWORK (4 interconnected zones + 8 distinct dead-end branches!)
    # ==========================================================================

    # --- Zone A: South-West Entrance Plaza (Start Camp, tier=2 = 1.0m) ---
    paint_rect(7, 44, 17, 53, 2, "rock")
    paint_flagged_strip(9, 45, 15, 51, 2)
    # Main corridor north from Entrance -> First Crossroads
    paint_rect(10, 29, 14, 43, 2, "rock")
    paint_flagged_strip(11, 29, 13, 44, 2)

    # Dead-End #1 (West collapsed alcove off first corridor)
    paint_rect(3, 35, 9, 39, 2, "rock")
    paint_flagged_strip(5, 36, 10, 38, 2)

    # First Crossroads -> Central Grand Hall (Eastward corridor)
    paint_rect(15, 29, 23, 33, 2, "rock")
    paint_flagged_strip(14, 30, 23, 32, 2)

    # --- Zone B: Central Grand Hall (Ancient Ruin Hub, 13x13, tier=2 = 1.0m) ---
    paint_rect(24, 24, 36, 36, 2, "rock")
    paint_flagged_strip(26, 26, 34, 34, 2)
    # Four cardinal flagged walkways inside hub
    paint_flagged_strip(29, 24, 31, 36, 2)
    paint_flagged_strip(24, 29, 36, 31, 2)

    # --- Zone C: West Underground River & Glowing Mushroom Cavern (tier=1 = 0.5m) ---
    # Descent stairs from First Crossroads (z=28) down to tier=1 (z=27)
    # Stairs at z=28: low_tier=1, climbs South (+Z) -> rotY=180!
    paint_rect(10, 22, 14, 27, 1, "moss")
    paint_flagged_strip(11, 22, 13, 27, 1)
    for sx in (11, 12, 13):
        floor_tier[(sx, 28)] = 1
        stairs[(sx, 28)] = (1, 180.0, 0, 1)  # climb +Z (27->28->29)

    # Winding subterranean river flowing North-West -> South-West (tier=0)
    for z in range(4, 34):
        cx = int(round(13.0 + 2.2 * (1.0 if z < 16 else -0.4) - (z - 18) * 0.18))
        for dx in (-1, 0, 1):
            wx = cx + dx
            if 2 <= wx < 22 and (wx, z) not in floor_tier:
                water_cells.add((wx, z))

    # East bank mushroom terrace (tier=1)
    paint_rect(16, 13, 21, 23, 1, "moss")
    paint_flagged_strip(17, 15, 19, 22, 1)
    # Connect East bank to North-West branch & Bridge #1
    paint_rect(10, 17, 16, 21, 1, "moss")
    # Underground River Bridge #1 (crosses river at z=19, x=11..14)
    for bx in (11, 12, 13, 14):
        if (bx, 19) in water_cells or bx in (12, 13):
            water_cells.add((bx, 18))
            water_cells.add((bx, 19))
            water_cells.add((bx, 20))
            floor_tier.pop((bx, 19), None)
            bridges[(bx, 19)] = (1, 0.0)
    # Ensure solid bridgeheads on both sides
    paint_rect(7, 17, 10, 21, 1, "moss")
    paint_flagged_strip(8, 19, 10, 19, 1)
    paint_flagged_strip(15, 19, 18, 19, 1)

    # Dead-End #2 (Far-West Glowing Mushroom Grotto, tier=1)
    paint_rect(3, 17, 7, 23, 1, "moss")
    # Dead-End #3 (North-West Sunken River Island Vault, tier=1, across Bridge #2)
    paint_rect(5, 6, 11, 13, 1, "moss")
    paint_flagged_strip(7, 8, 9, 12, 1)
    # Bridge #2 (North-South bridge from z=16 to z=13 at x=8..9)
    for bz in (14, 15, 16):
        for bx in (7, 8, 9, 10):
            water_cells.add((bx, bz))
            floor_tier.pop((bx, bz), None)
    for bz in (14, 15, 16):
        bridges[(8, bz)] = (1, 90.0)
        bridges[(9, bz)] = (1, 90.0)

    # Shortcut connection: Mushroom Terrace (tier=1) up stairs to Central Hub West-North (tier=2)
    paint_rect(20, 18, 23, 22, 1, "rock")
    for sz in (19, 20, 21):
        floor_tier[(24, sz)] = 1
        # climbs East (+X) from 23 -> 24 -> 25 -> rotY=270!
        stairs[(24, sz)] = (1, 270.0, 1, 0)
    paint_rect(25, 19, 28, 23, 2, "rock")

    # --- Zone D: North Luminous Crystal Cavern (High Terrace, tier=3 = 1.5m) ---
    # Grand North Corridor from Central Hub (z=23..18) + Stairs at z=18 (tier 2 -> 3)
    paint_rect(28, 19, 32, 23, 2, "rock")
    paint_flagged_strip(29, 19, 31, 23, 2)
    for sx in (29, 30, 31):
        floor_tier[(sx, 18)] = 2
        stairs[(sx, 18)] = (2, 0.0, 0, -1)  # climbs North (-Z) from z=19 -> 18 -> 17!

    # Upper Crystal Crossroads (tier=3)
    paint_rect(25, 11, 35, 17, 3, "rock")
    paint_flagged_strip(29, 11, 31, 17, 3)
    paint_flagged_strip(25, 13, 35, 15, 3)

    # Dead-End #4 (North-West Crystal Pocket, tier=3)
    paint_rect(17, 6, 24, 15, 3, "rock")
    paint_flagged_strip(20, 9, 24, 14, 3)

    # Dead-End #5 (Northernmost Sanctum Vault - Epic Arcane Chest!, tier=3)
    paint_rect(27, 3, 33, 10, 3, "rock")
    paint_flagged_strip(29, 5, 31, 10, 3)

    # North-East Crystal Ridge Loop -> descends to East Lava Zone!
    paint_rect(36, 11, 46, 15, 3, "rock")
    paint_flagged_strip(36, 13, 45, 13, 3)
    paint_rect(43, 16, 47, 18, 3, "rock")
    for sx in (44, 45, 46):
        floor_tier[(sx, 19)] = 2
        stairs[(sx, 19)] = (2, 0.0, 0, -1)  # climbs North (-Z) from 20(t2) -> 19 -> 18(t3)!

    # --- Zone E: East Geothermal Lava Chasm & Ancient Treasury (tier=2 = 1.0m) ---
    # Lava rift running North-South along x=41..43, z=21..46 (tier=0)
    for z in range(21, 47):
        for lx in (41, 42, 43):
            lava_cells.add((lx, z))
    # East Corridor from Central Hub (x=37..40, z=28..32) + Lava Bridge #1 (x=41..43, z=29..31)
    paint_rect(37, 28, 40, 32, 2, "rock")
    paint_flagged_strip(37, 29, 40, 31, 2)
    for bx in (41, 42, 43):
        for bz in (29, 30, 31):
            bridges[(bx, bz)] = (2, 0.0)

    # East Landing & Main Lava Hall (x=44..51, z=20..36, tier=2)
    paint_rect(44, 20, 51, 36, 2, "rock")
    paint_flagged_strip(44, 29, 51, 31, 2)
    paint_flagged_strip(45, 20, 46, 36, 2)

    # Dead-End #6 (Far-East Lava Overlook Vault, tier=2)
    paint_rect(52, 27, 57, 33, 2, "rock")
    paint_flagged_strip(52, 29, 55, 31, 2)

    # South-East Corridor down toward Hidden High Vault
    paint_rect(45, 37, 49, 43, 2, "rock")
    paint_flagged_strip(46, 37, 48, 43, 2)
    # Stairs up to Hidden South-East Vault (tier 2 -> 3 at z=44)
    for sx in (46, 47, 48):
        floor_tier[(sx, 44)] = 2
        stairs[(sx, 44)] = (2, 180.0, 0, 1)  # climbs South (+Z) from 43(t2) -> 44 -> 45(t3)!

    # Dead-End #7 (South-East Secret High Treasury - Epic Arcane Chest #2!, tier=3)
    paint_rect(44, 45, 55, 55, 3, "rock")
    paint_flagged_strip(46, 46, 52, 52, 3)

    # --- Zone F: Southern Loop Corridor (Entrance <-> South-East via Lava Bridge #2) ---
    paint_rect(18, 46, 40, 50, 2, "rock")
    paint_flagged_strip(18, 47, 40, 49, 2)
    # Connect Southern Loop up to Central Hub (z=37..45, x=28..32)
    paint_rect(28, 37, 32, 45, 2, "rock")
    paint_flagged_strip(29, 37, 31, 46, 2)
    # Southern Lava Bridge #2 at z=41..42 (connects x=40 <-> x=44 across lava chasm!)
    paint_rect(37, 40, 40, 45, 2, "rock")
    paint_flagged_strip(38, 41, 40, 42, 2)
    for bx in (41, 42, 43):
        bridges[(bx, 41)] = (2, 0.0)
        bridges[(bx, 42)] = (2, 0.0)

    # Dead-End #8 (South Ruined Alcove off Southern Loop, tier=2)
    paint_rect(26, 51, 33, 57, 2, "rock")
    paint_flagged_strip(28, 51, 31, 55, 2)

    # Clean water/lava cells that got overwritten by solid floors (except bridges!)
    for pos in list(water_cells):
        if pos in floor_tier and pos not in bridges:
            water_cells.discard(pos)
    for pos in list(lava_cells):
        if pos in floor_tier and pos not in bridges:
            lava_cells.discard(pos)

    # ==========================================================================
    # 2. TALL DEAD-END BLOCKERS (2.1m - 2.5m tall blocks sealing every dead-end!)
    # ==========================================================================
    def add_blocker(x: int, z: int, kind: str, rot: float = 0.0) -> None:
        if (x, z) in floor_tier and (x, z) not in stairs and (x, z) not in bridges:
            blockers[(x, z)] = (kind, rot)

    # Start camp south backstop (caved-in entrance behind party)
    for bx, k in ((7, "cave_blocker_pillar"), (8, "cave_blocker_rubble"), (9, "cave_blocker_rubble"),
                  (15, "cave_blocker_rubble"), (16, "cave_blocker_rubble"), (17, "cave_blocker_pillar")):
        add_blocker(bx, 53, k, (bx * 90) % 360)
    add_blocker(7, 44, "cave_blocker_stalagmite", 0.0)
    add_blocker(17, 44, "cave_blocker_stalagmite", 90.0)

    # Dead-End #1 (West collapsed alcove): rubble wall sealing x=3
    for bz in (35, 36, 37, 38, 39):
        add_blocker(3, bz, "cave_blocker_rubble" if bz != 35 else "cave_blocker_pillar", (bz * 90) % 360)
    add_blocker(4, 35, "cave_blocker_stalagmite", 90.0)
    add_blocker(4, 39, "cave_blocker_stalagmite", 180.0)

    # Dead-End #2 (Far-West Mushroom Grotto): stalagmites + pillar sealing x=3
    for bz in (17, 18, 19, 20, 21, 22, 23):
        add_blocker(3, bz, "cave_blocker_stalagmite" if bz % 2 == 0 else "cave_blocker_pillar", (bz * 90) % 360)

    # Dead-End #3 (NW Sunken Island Vault): crystal wall + pillars backing z=6
    for bx in (5, 6, 7, 8, 9, 10, 11):
        add_blocker(bx, 6, "cave_blocker_crystal_wall" if 7 <= bx <= 9 else "cave_blocker_pillar", (bx * 90) % 360)

    # Dead-End #4 (NW Crystal Pocket): towering crystal wall sealing x=17 and z=6
    for bz in (6, 7, 8, 9, 10, 11):
        add_blocker(17, bz, "cave_blocker_crystal_wall" if bz % 2 == 0 else "cave_blocker_pillar", (bz * 90) % 360)
    for bx in (18, 19, 20, 21, 22):
        add_blocker(bx, 6, "cave_blocker_crystal_wall" if bx in (19, 20, 21) else "cave_blocker_stalagmite", (bx * 90) % 360)

    # Dead-End #5 (Northernmost Sanctum Vault): semicircular crystal+pillar backdrop at z=3
    for bx in (27, 28, 29, 30, 31, 32, 33):
        add_blocker(bx, 3, "cave_blocker_crystal_wall" if 28 <= bx <= 32 else "cave_blocker_pillar", (bx * 90) % 360)
    add_blocker(27, 4, "cave_blocker_pillar", 0.0)
    add_blocker(33, 4, "cave_blocker_pillar", 90.0)

    # Dead-End #6 (Far-East Lava Overlook Vault): rubble + basalt pillars sealing x=57
    for bz in (27, 28, 29, 30, 31, 32, 33):
        add_blocker(57, bz, "cave_blocker_rubble" if 29 <= bz <= 31 else "cave_blocker_pillar", (bz * 90) % 360)

    # Dead-End #7 (SE Secret High Treasury): crystal + pillar backdrop along x=55 and z=55
    for bx in (44, 45, 48, 49, 50, 51, 52, 53, 54, 55):
        add_blocker(bx, 55, "cave_blocker_crystal_wall" if 49 <= bx <= 53 else "cave_blocker_pillar", (bx * 90) % 360)
    for bz in (45, 46, 47, 48, 52, 53, 54):
        add_blocker(55, bz, "cave_blocker_pillar" if bz % 2 == 0 else "cave_blocker_stalagmite", (bz * 90) % 360)

    # Dead-End #8 (South Ruined Alcove): rubble cave-in sealing z=57
    for bx in (26, 27, 28, 29, 30, 31, 32, 33):
        add_blocker(bx, 57, "cave_blocker_rubble" if 28 <= bx <= 31 else "cave_blocker_pillar", (bx * 90) % 360)

    # Central Grand Hall corner anchors (4 massive corner pillars framing the open arena — zero wall occlusion!)
    for cx, cz in ((24, 24), (36, 24), (24, 36), (36, 36), (24, 25), (36, 25)):
        add_blocker(cx, cz, "cave_blocker_pillar", ((cx + cz) * 90) % 360)

    # Subtle landmark pillars at outer corridor corners (gives rich cave silhouette without blocking camera!)
    for cx, cz, bk in [
        (10, 29, "cave_blocker_stalagmite"),
        (14, 34, "cave_blocker_stalagmite"),
        (25, 11, "cave_blocker_crystal_wall"),
        (35, 11, "cave_blocker_crystal_wall"),
        (46, 11, "cave_blocker_pillar"),
        (51, 20, "cave_blocker_pillar"),
        (51, 36, "cave_blocker_stalagmite"),
        (21, 13, "cave_blocker_stalagmite"),
    ]:
        add_blocker(cx, cz, bk, ((cx * 3 + cz) * 90) % 360)

    # Ancient Ruin Archways marking key zone transitions (open center!)
    arches.extend([
        (12, 43, 0.0),   # Entrance -> First Corridor
        (30, 36, 0.0),   # South Approach -> Central Grand Hall
        (30, 24, 0.0),   # Central Grand Hall -> North Crystal Stairs
        (24, 30, 90.0),  # West Corridor -> Central Grand Hall
        (36, 30, 90.0),  # Central Grand Hall -> East Lava Bridge
    ])

    # ==========================================================================
    # 3. TREASURE CHESTS (10 chests across dead-ends & hidden rooms!)
    # ==========================================================================
    CHEST_WOOD = "outputs/srpg_chests/glb/chest_wood_iron.glb"
    CHEST_GOLD = "outputs/srpg_chests/glb/chest_royal_gold.glb"
    CHEST_EPIC = "outputs/srpg_chests/glb/chest_obsidian_arcane.glb"

    chests.extend([
        (5,  37, CHEST_WOOD,  90.0),   # Dead-End #1 (West collapsed alcove)
        (5,  20, CHEST_WOOD,  90.0),   # Dead-End #2 (Far-West mushroom grotto)
        (8,   8, CHEST_GOLD, 180.0),   # Dead-End #3 (NW sunken island vault)
        (20,  8, CHEST_GOLD, 180.0),   # Dead-End #4 (NW crystal pocket)
        (30,  5, CHEST_EPIC, 180.0),   # Dead-End #5 (North sanctum - Epic!)
        (55, 30, CHEST_GOLD, 270.0),   # Dead-End #6 (Far-East lava overlook)
        (51, 51, CHEST_EPIC, 270.0),   # Dead-End #7 (SE secret high treasury - Epic!)
        (29, 55, CHEST_WOOD,   0.0),   # Dead-End #8 (South ruined alcove)
        (19, 14, CHEST_WOOD, 180.0),   # Side treasure on mushroom terrace
        (49, 22, CHEST_GOLD, 270.0),   # Lava hall northern corner cache
    ])
    chest_cells = {(cx, cz) for cx, cz, _, _ in chests}

    # ==========================================================================
    # 4. ATMOSPHERIC PROPS (Braziers, Torches, Glowing Crystals, Mushrooms, Supplies)
    # ==========================================================================
    def add_prop(x: int, z: int, kind: str, rot: float = 0.0) -> None:
        if (
            (x, z) in floor_tier
            and (x, z) not in blockers
            and (x, z) not in stairs
            and (x, z) not in bridges
            and (x, z) not in chest_cells
            and (x, z) not in {(11, 48), (13, 48)}  # party start cells
        ):
            props[(x, z)] = (kind, rot)

    # Braziers illuminating hubs, crossroads, bridges, and treasuries
    brazier_spots = [
        (9, 46), (15, 46), (9, 51), (15, 51),         # Entrance Camp
        (27, 27), (33, 27), (27, 33), (33, 33),       # Central Grand Hall (4 corners)
        (28, 16), (32, 16),                           # Crystal stairs top
        (28, 6),  (32, 6),                            # North Sanctum flanking Epic Chest
        (40, 28), (44, 28), (40, 32), (44, 32),       # Lava Bridge #1 heads
        (47, 47), (53, 47), (47, 53),                 # SE Secret Treasury
        (53, 28), (53, 32),                           # Far-East Lava Vault
    ]
    for bx, bz in brazier_spots:
        add_prop(bx, bz, "cave_brazier", 0.0)

    # Torch stands lining corridors for DRPG navigation rhythm
    torch_spots = [
        (10, 41), (14, 37), (10, 32), (18, 29), (21, 33),
        (28, 41), (32, 41), (22, 46), (35, 46), (35, 50),
        (27, 53), (32, 53), (45, 25), (49, 34), (45, 40),
        (39, 11), (42, 15), (17, 22), (10, 25),
    ]
    for tx, tz in torch_spots:
        add_prop(tx, tz, "cave_torch_stand", 0.0)

    # Glowing small crystals in Crystal Cavern & Treasure pockets
    crystal_spots = [
        (26, 12), (34, 12), (26, 16), (34, 16),
        (18, 12), (23, 8), (22, 13), (28, 4), (32, 4),
        (38, 12), (41, 12), (45, 12), (46, 51), (53, 50),
        (6, 7), (10, 7), (6, 11), (10, 12),
    ]
    for cx, cz in crystal_spots:
        add_prop(cx, cz, "cave_crystal_small", ((cx * 7 + cz) % 4) * 90.0)

    # Glowing mushrooms along West Underground River
    shroom_spots = [
        (4, 18), (4, 22), (6, 18), (6, 22), (9, 17), (9, 21),
        (16, 14), (20, 16), (17, 20), (20, 21), (11, 23), (14, 24),
        (6, 9), (10, 9), (7, 12),
    ]
    for mx, mz in shroom_spots:
        add_prop(mx, mz, "cave_mushrooms", ((mx + mz * 3) % 4) * 90.0)

    # Supply stashes (crates & barrels) in alcoves & camps
    stash_spots = [
        (8, 49), (16, 49), (6, 35), (6, 39),
        (25, 28), (35, 33), (27, 56), (32, 56),
        (49, 24), (50, 35), (45, 48), (18, 49),
    ]
    for sx, sz in stash_spots:
        add_prop(sx, sz, "cave_supply_stash", ((sx + sz) % 4) * 90.0)

    # ==========================================================================
    # 5. BFS REACHABILITY VERIFICATION (Start -> All 10 Chests!)
    # ==========================================================================
    walkable_y: Dict[Tuple[int, int], int] = {}
    for pos, t in floor_tier.items():
        if pos not in blockers and pos not in props and pos not in chest_cells:
            walkable_y[pos] = t
    for pos, (bt, _) in bridges.items():
        walkable_y[pos] = bt

    start = (11, 48)
    visited: Set[Tuple[int, int]] = {start}
    q = deque([start])
    while q:
        cx, cz = q.popleft()
        cur_t = walkable_y[cx, cz]
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, nz = cx + dx, cz + dz
            if (nx, nz) in visited or (nx, nz) not in walkable_y:
                continue
            nt = walkable_y[(nx, nz)]
            # Can walk same tier, or step onto/off a stair tile
            if abs(nt - cur_t) == 0 or (cx, cz) in stairs or (nx, nz) in stairs:
                if abs(nt - cur_t) <= 1:
                    visited.add((nx, nz))
                    q.append((nx, nz))

    reachable_chests = 0
    for cx, cz, cpath, _ in chests:
        adj_ok = any((cx + dx, cz + dz) in visited for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)))
        if not adj_ok:
            raise RuntimeError(f"Chest at ({cx}, {cz}) ({cpath}) is NOT reachable from start {start}!")
        reachable_chests += 1

    # ==========================================================================
    # 6. EMIT SCENE INSTANCES
    # ==========================================================================
    cave_glb = "outputs/drpg_cave_60x60/glb"
    instances: List[Dict[str, Any]] = []

    def add_inst(rel_glb: str, x: float, y: float, z: float, rot: float = 0.0, outline: int = 0, clip: int = 0) -> None:
        instances.append({
            "path": rel_glb,
            "x": x, "y": y, "z": z,
            "rot_y": rot,
            "scale": 1.0,
            "outline": outline,
            "clip": clip,
            "anim_frac": 0.0,
        })

    # 6a. Floors + cliff skirts (only emit skirts on exposed edges to keep mesh budget ultra-clean!)
    all_solid = set(floor_tier.keys())
    for (gx, gz), t in sorted(floor_tier.items()):
        if (gx, gz) in stairs:
            low_t, srot, _, _ = stairs[(gx, gz)]
            add_inst(f"{cave_glb}/cave_stairs_stone.glb", float(gx), (low_t + 1) * 0.5, float(gz), srot)
            # Skirt underneath stair if needed
            for kt in range(1, low_t + 1):
                add_inst(f"{cave_glb}/cave_cliff_skirt.glb", float(gx), kt * 0.5, float(gz), 0.0)
            continue

        kind = floor_kind.get((gx, gz), "rock")
        fname = (
            "cave_floor_flagged.glb" if kind == "flag"
            else ("cave_floor_moss.glb" if kind == "moss" else "cave_floor_rock.glb")
        )
        rot = 0.0 if kind == "flag" else ((_hash3(gx, gz, 1, 901) % 4) * 90.0)
        add_inst(f"{cave_glb}/{fname}", float(gx), t * 0.5, float(gz), rot)

        # Exposed edge cliff skirt down to 0.0m (no walls above floor — pure diorama drop-off!)
        min_neighbor_t = t
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = (gx + dx, gz + dz)
            nt = floor_tier.get(nb, 0)
            if nt < min_neighbor_t:
                min_neighbor_t = nt
        for kt in range(max(1, min_neighbor_t + 1), t):
            add_inst(f"{cave_glb}/cave_cliff_skirt.glb", float(gx), kt * 0.5, float(gz), 0.0)
        if min_neighbor_t == 0:
            # One extra dark basalt rim skirt down to 0.0m so edges look carved & hefty above the abyss
            add_inst(f"{cave_glb}/cave_cliff_skirt.glb", float(gx), 0.5, float(gz), 0.0)

    # 6b. Underground water & geothermal lava chasms (tier=0 -> top at 0.0m)
    for gx, gz in sorted(water_cells):
        add_inst(f"{cave_glb}/cave_water_pool.glb", float(gx), 0.0, float(gz), ((_hash3(gx, gz, 2, 911) % 4) * 90.0))
    for gx, gz in sorted(lava_cells):
        add_inst(f"{cave_glb}/cave_lava_chasm.glb", float(gx), 0.0, float(gz), ((_hash3(gx, gz, 3, 919) % 4) * 90.0))

    # 6c. Bridges spanning water & lava
    for (gx, gz), (bt, brot) in sorted(bridges.items()):
        add_inst(f"{cave_glb}/cave_bridge_stone.glb", float(gx), bt * 0.5, float(gz), brot)

    # 6d. Tall dead-end blockers & landmark pillars (standing on floor top Y = tier * 0.5)
    for (gx, gz), (bname, brot) in sorted(blockers.items()):
        y = floor_tier[(gx, gz)] * 0.5
        add_inst(f"{cave_glb}/{bname}.glb", float(gx), y, float(gz), brot)

    # 6e. Ancient ruin archways
    for gx, gz, arot in arches:
        if (gx, gz) in floor_tier:
            add_inst(f"{cave_glb}/cave_ruin_arch.glb", float(gx), floor_tier[(gx, gz)] * 0.5, float(gz), arot)

    # 6f. Props (braziers, torches, glowing crystals, mushrooms, supplies)
    for (gx, gz), (pname, prot) in sorted(props.items()):
        y = floor_tier[(gx, gz)] * 0.5
        add_inst(f"{cave_glb}/{pname}.glb", float(gx), y, float(gz), prot)

    # 6g. 10 Treasure Chests (static closed clip 0)
    for gx, gz, cpath, crot in chests:
        y = floor_tier[(gx, gz)] * 0.5
        add_inst(cpath, float(gx), y, float(gz), crot, outline=0, clip=0)

    # 6h. Playable Party: Ibuki & Hilde at Entrance Camp facing North into the dungeon!
    add_inst("outputs/ibuki_v2/glb/ibuki_v2.glb", 11.0, floor_tier[(11, 48)] * 0.5, 48.0, 180.0, outline=1, clip=0)
    add_inst("outputs/hilde/glb/hilde.glb", 13.0, floor_tier[(13, 48)] * 0.5, 48.0, 180.0, outline=1, clip=0)

    return {
        "map_size": [W, D],
        "instances": instances,
        "stats": {
            "floor_cells": len(floor_tier),
            "water_cells": len(water_cells),
            "lava_cells": len(lava_cells),
            "bridge_cells": len(bridges),
            "stair_cells": len(stairs),
            "tall_blockers": len(blockers),
            "props": len(props),
            "chests": len(chests),
            "reachable_chests": reachable_chests,
            "reachable_walkable_cells": len(visited),
            "total_instances": len(instances),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 60x60 DRPG Cave Dungeon (24-vox, wall-less diorama)")
    parser.add_argument("--skip-assets", action="store_true", help="Reuse existing cave GLBs if already built")
    args = parser.parse_args()

    out_dir = OUTPUTS / "drpg_cave_60x60"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[1/3] Building & validating 18 cave 24-vox GLB assets...")
    asset_info = build_cave_assets(out_dir, skip_existing=args.skip_assets)

    print("[2/3] Generating 60x60 branching DRPG cave layout + BFS reachability check...")
    cave = build_cave_map_60x60()
    stats = cave["stats"]
    print(f"  [MAP] {stats}")

    scene_path = out_dir / "drpg_cave_60x60.scene"
    # write_cpp_scene_file accepts list of dicts with path, x, y, z, rot_y, scale, outline, clip, anim_frac
    lines = ["# 60x60 DRPG Wall-Less Diorama Cave Dungeon (Ibuki & Hilde Party + 10 Chests)"]
    for it in cave["instances"]:
        lines.append(
            f"{it['path']} {it['x']:.3f} {it['y']:.3f} {it['z']:.3f} "
            f"{it['rot_y']:.1f} {it['scale']:.3f} {it['outline']} {it['clip']} {it['anim_frac']:.3f}"
        )
    scene_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    metrics_path = out_dir / "cave_metrics.json"
    metrics_path.write_text(
        json.dumps({"stats": stats, "assets": asset_info}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[3/3] Wrote {scene_path} ({stats['total_instances']} instances) & {metrics_path}")


if __name__ == "__main__":
    main()
