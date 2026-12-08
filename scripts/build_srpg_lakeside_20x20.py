r"""20×20「湖畔の森：タクティカルマップ」生成＆Khronos 0/0 全検証スクリプト。

特徴:
- マーチングスクエア（21×21頂点マスク × 4隅12vox厳密接続）による完全シームレスな
  「複雑な入り江・突き出し岬・湾曲湖岸」を 24 vox/tile で再現。
- 西側を S 字に蛇行する砂土トレイル、北東・西中・南東の3箇所の草段丘 (+0.5m)、
  睡蓮・葦・水辺岩、遮蔽物としてまだら＆不規則に配置した大小広葉樹・花低木・苔岩。
- イブキ＆ヒルデの 2 キャラを配置し、C++ 実機ビューワー（移動・相棒追従・Quarter/TPS/FPS・影・DoF）で
  そのまま湖畔を探検可能。

使い方:
  .\.venv\Scripts\python.exe scripts\build_srpg_lakeside_20x20.py
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_srpg_field_30x30 import _pick_auto_tile
from procedural_lakeside_tiles import LAKESIDE_ASSET_SPECS, T, make_lakeside_palette
from srpg_terrain_builder import PROJECT_ROOT, _hash3, export_static_voxel_glb


ROOT = PROJECT_ROOT
OUTPUTS = ROOT / "outputs"
MAP_W = 20
MAP_D = 20


# Marching squares 4-corner tuple: (NW, NE, SE, SW), 1=land, 0=water.
# Under rotY = +90 deg: N->W, W->S, S->E, E->N  =>  NW->SW, SW->SE, SE->NE, NE->NW.
def _rot_corners(corners: Tuple[int, int, int, int], steps: int) -> Tuple[int, int, int, int]:
    nw, ne, se, sw = corners
    for _ in range(steps % 4):
        nw, ne, se, sw = ne, se, sw, nw
    return (nw, ne, se, sw)


SHORE_MS_SHAPES: Tuple[Tuple[str, Tuple[int, int, int, int]], ...] = (
    ("lake_water_shore_straight", (1, 1, 0, 0)),
    ("lake_water_shore_inner",    (1, 1, 0, 1)),
    ("lake_water_shore_outer",    (1, 0, 0, 0)),
    ("lake_water_shore_saddle",   (1, 0, 1, 0)),
)

PATH_SHAPES: Tuple[Tuple[str, Set[str]], ...] = (
    ("lake_path_curve",    {"N", "E"}),
    ("lake_path_straight", {"N", "S"}),
)


def _pick_shore_tile(corners: Tuple[int, int, int, int]) -> Tuple[str, float]:
    for asset_id, base_c in SHORE_MS_SHAPES:
        for k in range(4):
            if _rot_corners(base_c, k) == corners:
                return asset_id, float(k * 90)
    raise ValueError(f"Unexpected marching-squares corner mask: {corners}")


def build_lakeside_assets(out_dir: Path, skip_existing: bool = False) -> Dict[str, Any]:
    """18種の湖畔 24-vox GLB を生成＆Khronos 0/0 検証する。"""
    glb_dir = out_dir / "glb"
    vox_dir = out_dir / "vox"
    glb_dir.mkdir(parents=True, exist_ok=True)
    vox_dir.mkdir(parents=True, exist_ok=True)
    palette = make_lakeside_palette()

    summary: Dict[str, Any] = {}
    for name, builder, is_floor in LAKESIDE_ASSET_SPECS:
        glb_path = glb_dir / f"{name}.glb"
        vox_path = vox_dir / f"{name}.vox"
        if skip_existing and glb_path.exists():
            summary[name] = {"glb": str(glb_path), "skipped": True}
            continue
        grid = builder()
        top_z = 12 if is_floor else 0
        ao = 0.24 if ("water" in name or "lily" in name or "flowers" in name or "lupine" in name) else 0.36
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


def build_lakeside_map_20x20() -> Dict[str, Any]:
    """20×20 複雑な曲線湖畔＋S字小道＋3段丘＋まだら遮蔽樹林マップを生成する。"""
    W, D = MAP_W, MAP_D

    # ==========================================================================
    # 1. COMPLEX ORGANIC LAKE SHAPE ON 21x21 VERTEX GRID (1 = land, 0 = water)
    #    Modeled closely on reference image:
    #    - NW lily cove, protruding West grass peninsula, SW cove,
    #      North indentation, East rounded bay, SE stony bay!
    # ==========================================================================
    land_v = [[1 for _ in range(W + 1)] for _ in range(D + 1)]

    # Paint complex multi-lobe water vertices (0 = water)
    water_rects_and_ellipses = [
        # Main central lake basin
        (9.5, 9.2, 4.2, 3.6),
        # NW rounded lily cove
        (8.4, 7.2, 2.2, 1.8),
        # North-East cove
        (13.2, 6.8, 2.5, 1.9),
        # Far-East rounded lobe (lily bay)
        (15.6, 9.2, 2.3, 2.3),
        # South-West cove (carved south of the protruding West peninsula!)
        (9.4, 12.0, 2.4, 1.7),
        # South-East main bay
        (13.0, 12.2, 2.9, 2.2),
    ]
    for vz in range(D + 1):
        for vx in range(W + 1):
            in_water = False
            for cx, cz, rx, rz in water_rects_and_ellipses:
                if ((vx - cx) / rx) ** 2 + ((vz - cz) / rz) ** 2 <= 1.0:
                    in_water = True
                    break
            if in_water:
                land_v[vz][vx] = 0

    # Carve the iconic West protruding grassy peninsula (connected to west bank!) & North/NE/SE headlands!
    for vx, vz in [
        (5, 9), (6, 9), (7, 9), (8, 9), (9, 9),
        (5, 10), (6, 10), (7, 10), (8, 10), (9, 10),  # West peninsula jutting east into the lake!
        (10, 5), (11, 5), (10, 6),                    # North-central headland pinching top shore
        (15, 6), (16, 6),                             # NE headland
        (16, 12), (16, 13),                           # SE shore curve
    ]:
        land_v[vz][vx] = 1

    # Classify every cell (gx, gz) using Marching Squares corners (NW, NE, SE, SW)
    water_cells: Set[Tuple[int, int]] = set()
    shore_tiles: Dict[Tuple[int, int], Tuple[str, float]] = {}
    for gz in range(D):
        for gx in range(W):
            corners = (
                land_v[gz][gx],          # NW
                land_v[gz][gx + 1],      # NE
                land_v[gz + 1][gx + 1],  # SE
                land_v[gz + 1][gx],      # SW
            )
            if corners == (1, 1, 1, 1):
                continue
            elif corners == (0, 0, 0, 0):
                water_cells.add((gx, gz))
            else:
                shore_tiles[(gx, gz)] = _pick_shore_tile(corners)

    all_non_land = water_cells | set(shore_tiles.keys())

    # ==========================================================================
    # 2. THREE SMALL +0.5m RAISED GRASS TERRACES (NE, Mid-West, SE — matching ref!)
    # ==========================================================================
    terrace_cells: Set[Tuple[int, int]] = {
        # North-East sunlit knoll
        (13, 2), (14, 2), (15, 2), (13, 3), (14, 3), (15, 3), (14, 1),
        # Mid-West grassy ledge
        (1, 8), (2, 8), (1, 9), (2, 9), (3, 9), (1, 10), (2, 10),
        # South-East grassy knoll
        (14, 16), (15, 16), (16, 16), (13, 17), (14, 17), (15, 17), (16, 17),
    }
    terrace_cells -= all_non_land

    # ==========================================================================
    # 3. MEANDERING S-CURVE SANDY TRAIL (Strictly 4-connected, zero gaps!)
    # ==========================================================================
    path_seq: List[Tuple[int, int]] = [
        (9, 19), (9, 18), (9, 17), (9, 16),
        (8, 16), (8, 15), (8, 14),
        (7, 14), (6, 14), (6, 13), (5, 13), (4, 13),
        (4, 12), (4, 11), (4, 10), (4, 9), (4, 8),
        (4, 7),  (4, 6),  (4, 5),  (5, 5), (5, 4),
        (6, 4),  (7, 4),  (7, 3),  (8, 3), (8, 2),
        (9, 2),  (9, 1),  (10, 1), (10, 0),
    ]
    # Guarantee every trail cell is pure land and strictly 4-connected
    for p in path_seq:
        if p in all_non_land or p in terrace_cells:
            raise RuntimeError(f"Trail cell {p} overlaps water/shore/terrace!")
    for i in range(len(path_seq) - 1):
        x0, z0 = path_seq[i]
        x1, z1 = path_seq[i + 1]
        if abs(x1 - x0) + abs(z1 - z0) != 1:
            raise RuntimeError(f"Trail discontinuity between {path_seq[i]} and {path_seq[i + 1]}")
    path_set = set(path_seq)

    # ==========================================================================
    # 4. IRREGULAR / SPARSE COVER TREES, BLOOMING BUSHES & MOSSY BOULDERS
    #    Outer woodland rim + scattered tactical cover clusters across the map!
    # ==========================================================================
    props: Dict[Tuple[int, int], Tuple[str, float]] = {}

    def place_prop(gx: int, gz: int, kind: str, rot: float = -1.0) -> None:
        if not (0 <= gx < W and 0 <= gz < D):
            return
        if (gx, gz) in all_non_land or (gx, gz) in path_set:
            return
        if (gx, gz) in {(6, 12), (7, 12), (5, 9), (6, 9)}:  # keep hero start zone clear
            return
        if rot < 0.0:
            rot = float((_hash3(gx, gz, 5, 801) % 4) * 90)
        props[(gx, gz)] = (kind, rot)

    # Outer woodland edge (asymmetric, natural clumps — matching reference!)
    large_trees = [
        (1, 1), (3, 0), (5, 1), (1, 3),               # NW forest corner
        (14, 0), (17, 1), (18, 3),                    # NE forest corner
        (1, 13), (2, 16), (3, 18),                    # SW woodland
        (18, 11), (17, 15), (18, 17), (15, 18),       # E & SE woodland
        # Irregular interior tactical cover trees (sightline blockers!)
        (3, 5), (11, 2), (17, 6), (4, 15), (12, 16),
    ]
    med_trees = [
        (2, 2), (6, 0), (0, 5), (12, 0), (16, 0), (19, 2),
        (0, 11), (0, 15), (1, 18), (5, 18),
        (19, 8), (19, 14), (16, 18), (13, 18),
        # Scattered mid-field tactical cover trees
        (7, 1), (18, 5), (12, 18),
    ]
    bloom_bushes = [
        (4, 2), (1, 6), (3, 11), (3, 14), (6, 17), (11, 17),
        (16, 4), (18, 7), (17, 13), (14, 15), (8, 18),
        (2, 9),  # bush perched on mid-west terrace
    ]
    boulders = [
        (6, 6), (5, 15), (10, 16), (1, 8), (16, 14), (11, 4), (16, 11),
    ]

    for gx, gz in large_trees:
        place_prop(gx, gz, "lake_tree_oak_lg")
    for gx, gz in med_trees:
        place_prop(gx, gz, "lake_tree_oak_md")
    for gx, gz in bloom_bushes:
        place_prop(gx, gz, "lake_tree_bush_bloom")
    for gx, gz in boulders:
        place_prop(gx, gz, "lake_boulder_moss")

    # ==========================================================================
    # 5. WATER DETAILS (Lily pads, Reeds, Shallow Shore Rocks)
    # ==========================================================================
    water_override: Dict[Tuple[int, int], Tuple[str, float]] = {}
    for gx, gz in sorted(water_cells):
        # Count neighboring shore tiles to detect shallow coves vs open deep center
        adj_shore = sum(1 for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)) if (gx + dx, gz + dz) in shore_tiles)
        h = _hash3(gx, gz, 9, 823)
        if (gx, gz) in {(8, 7), (15, 9), (14, 10)}:
            water_override[(gx, gz)] = ("lake_water_lily", float((h % 4) * 90))
        elif (gx, gz) in {(13, 6), (14, 12), (9, 12)}:
            water_override[(gx, gz)] = ("lake_water_rocks", float((h % 4) * 90))
        elif adj_shore >= 1 and h % 4 == 0:
            water_override[(gx, gz)] = ("lake_water_reeds", float((h % 4) * 90))
        else:
            water_override[(gx, gz)] = ("lake_water_deep", float((h % 4) * 90))

    # ==========================================================================
    # 6. BFS REACHABILITY CHECK (South entrance -> North exit & West peninsula!)
    # ==========================================================================
    walkable: Set[Tuple[int, int]] = set()
    for gz in range(D):
        for gx in range(W):
            if (gx, gz) not in all_non_land and (gx, gz) not in props and (gx, gz) not in terrace_cells:
                walkable.add((gx, gz))

    start = (6, 12)
    if start not in walkable:
        start = path_seq[0]
    visited: Set[Tuple[int, int]] = {start}
    q = deque([start])
    while q:
        cx, cz = q.popleft()
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = (cx + dx, cz + dz)
            if nb in walkable and nb not in visited:
                visited.add(nb)
                q.append(nb)

    if path_seq[0] not in visited or path_seq[-1] not in visited:
        raise RuntimeError(f"Trail is disconnected! south={path_seq[0] in visited}, north={path_seq[-1] in visited}")

    # ==========================================================================
    # 7. EMIT SCENE INSTANCES
    # ==========================================================================
    lake_glb = "outputs/srpg_lakeside_20x20/glb"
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

    # Path connectivity helper for smooth curve/straight auto-tiling
    path_idx = {pos: i for i, pos in enumerate(path_seq)}

    for gz in range(D):
        for gx in range(W):
            if (gx, gz) in water_cells:
                wname, wrot = water_override[(gx, gz)]
                add_inst(f"{lake_glb}/{wname}.glb", float(gx), 0.0, float(gz), wrot)
                continue
            if (gx, gz) in shore_tiles:
                sname, srot = shore_tiles[(gx, gz)]
                add_inst(f"{lake_glb}/{sname}.glb", float(gx), 0.0, float(gz), srot)
                continue

            is_terrace = (gx, gz) in terrace_cells
            y = 0.5 if is_terrace else 0.0

            if is_terrace:
                # Earthy cliff skirt directly below terrace (+0.5m)
                add_inst(f"{lake_glb}/lake_cliff_skirt.glb", float(gx), 0.0, float(gz), 0.0)

            if (gx, gz) in path_set:
                dirs: Set[str] = set()
                idx = path_idx[(gx, gz)]
                for nb_idx in (idx - 1, idx + 1):
                    if 0 <= nb_idx < len(path_seq):
                        nx, nz = path_seq[nb_idx]
                        if nx == gx and nz == gz - 1:
                            dirs.add("N")
                        elif nx == gx and nz == gz + 1:
                            dirs.add("S")
                        elif nx == gx + 1 and nz == gz:
                            dirs.add("E")
                        elif nx == gx - 1 and nz == gz:
                            dirs.add("W")
                # Extend endpoints smoothly off map border
                if gz == 0:
                    dirs.add("N")
                if gz == D - 1:
                    dirs.add("S")
                p_asset, p_rot = _pick_auto_tile(dirs, PATH_SHAPES, "lake_path_straight")
                add_inst(f"{lake_glb}/{p_asset}.glb", float(gx), y, float(gz), p_rot)
            else:
                h = _hash3(gx, gz, 3, 853)
                # Purple lupines on terraces & woodland glades, daisies/buttercups scattered across meadow
                if (gx, gz) in {(14, 2), (2, 8), (14, 16), (3, 7), (15, 15), (7, 17)}:
                    g_asset = "lake_grass_lupine"
                elif h % 4 == 0:
                    g_asset = "lake_grass_flowers"
                else:
                    g_asset = "lake_grass_plain"
                add_inst(f"{lake_glb}/{g_asset}.glb", float(gx), y, float(gz), float((h % 4) * 90))

    # Grounded cover trees, bushes & boulders
    for (gx, gz), (pname, prot) in sorted(props.items()):
        py = 0.5 if (gx, gz) in terrace_cells else 0.0
        add_inst(f"{lake_glb}/{pname}.glb", float(gx), py, float(gz), prot)

    # Playable heroes: Ibuki on the west peninsula gazing across the lake, Hilde along the lakeside trail!
    add_inst("outputs/ibuki_v2/glb/ibuki_v2.glb", 7.0, 0.0, 9.0,  95.0, outline=1, clip=0)
    add_inst("outputs/hilde/glb/hilde.glb", 5.0, 0.0, 10.0, 75.0, outline=1, clip=0)

    return {
        "map_size": [W, D],
        "instances": instances,
        "stats": {
            "water_cells": len(water_cells),
            "curved_shore_cells": len(shore_tiles),
            "terrace_cells": len(terrace_cells),
            "path_cells": len(path_set),
            "cover_props": len(props),
            "reachable_walkable_cells": len(visited),
            "total_instances": len(instances),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 20x20 Lakeside Forest Tactical Map (24-vox)")
    parser.add_argument("--skip-assets", action="store_true", help="Reuse existing lakeside GLBs")
    args = parser.parse_args()

    out_dir = OUTPUTS / "srpg_lakeside_20x20"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[1/3] Building & validating 18 lakeside 24-vox GLB assets...")
    asset_info = build_lakeside_assets(out_dir, skip_existing=args.skip_assets)

    print("[2/3] Generating 20x20 Lakeside Forest tactical map + BFS reachability check...")
    lake_map = build_lakeside_map_20x20()
    stats = lake_map["stats"]
    print(f"  [MAP] {stats}")

    scene_path = out_dir / "srpg_lakeside_20x20.scene"
    lines = ["# 20x20 Lakeside Forest Tactical Map (Marching-Squares Curved Shore + Ibuki & Hilde)"]
    for it in lake_map["instances"]:
        lines.append(
            f"{it['path']} {it['x']:.3f} {it['y']:.3f} {it['z']:.3f} "
            f"{it['rot_y']:.1f} {it['scale']:.3f} {it['outline']} {it['clip']} {it['anim_frac']:.3f}"
        )
    scene_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    metrics_path = out_dir / "lakeside_metrics.json"
    metrics_path.write_text(
        json.dumps({"stats": stats, "assets": asset_info}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[3/3] Wrote {scene_path} ({stats['total_instances']} instances) & {metrics_path}")


if __name__ == "__main__":
    main()
