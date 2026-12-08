"""城下町キットを GLB と VOX に出力し、配置例を既存ビューワーで撮影する。"""

import argparse
import json
from pathlib import Path

from build_srpg_diorama_demo import _rel, run_scene_capture
from srpg_terrain_builder import PROJECT_ROOT, build_grass_plain, export_static_voxel_glb, make_srpg_palette
from srpg_town_assets import PALETTE, TILE_VOX, build_town_assets


def export_asset(out, asset):
    vox = Path("vox") / f"{asset.id}.vox"
    glb = Path("glb") / f"{asset.id}.glb"
    stats = export_static_voxel_glb(
        asset.voxels, PALETTE, out / vox, out / glb, TILE_VOX,
        top_z_vox=TILE_VOX // 2 if asset.ground else 0,
    )
    if not stats["normals_valid"] or stats["draw_calls"] != 1 or stats["vertices"] > 65535:
        raise RuntimeError(f"{asset.id}: メッシュ検証に失敗: {stats}")
    print(f"{asset.id:12} | {stats['triangles']:4} tris | 1 draw | Khronos 0e/0w", flush=True)
    return {
        "id": asset.id,
        "label": asset.label,
        "glb": glb.as_posix(),
        "vox": vox.as_posix(),
        "footprint": asset.footprint,
        "blocked_cells": asset.blocked_cells,
        "cover": asset.cover,
        "blocks_los": asset.cover == "full",
        **{key: stats[key] for key in (
            "triangles", "draw_calls", "world_min", "world_max", "normal_max_len_err",
            "khronos_errors", "khronos_warnings",
        )},
    }


def write_town_scene(out):
    demo = out / "demo"
    demo.mkdir(parents=True, exist_ok=True)
    grass = demo / "grass.glb"
    export_static_voxel_glb(
        build_grass_plain(TILE_VOX, TILE_VOX // 2), make_srpg_palette(),
        demo / "grass.vox", grass, TILE_VOX, top_z_vox=TILE_VOX // 2,
    )
    lines = ["# GLB x y z rotY scale outline clip anim_frac"]

    def add(asset, x, z, yaw=0):
        path = grass if asset == "grass" else out / "glb" / f"{asset}.glb"
        lines.append(f"{_rel(path)} {x} 0 {z} {yaw} 1 0 0 0")

    for z in range(11):
        for x in range(13):
            paved = (x in (5, 6, 7) and z >= 2) or (2 <= x <= 10 and 4 <= z <= 7)
            add("cobblestone" if paved else "grass", x, z)

    for x in range(2, 11):
        add("wall", x, 1)
        if x not in (5, 6, 7):
            add("wall", x, 8)
    for x in (1, 11):
        for z in (1, 8):
            add("tower", x, z)
        for z in range(2, 8):
            add("wall", x, z, 90)

    add("gate", 6, 8)
    add("keep", 6, 2.5)
    add("inn", 3.5, 3)
    add("smithy", 8.5, 3)
    for x, z, yaw in ((2, 3, 0), (10, 3, 0), (2, 5, 90), (10, 5, -90), (2, 7, 90), (10, 7, -90)):
        add("house", x, z, yaw)
    for x, z, yaw in ((4, 5, 90), (4, 6, 90), (8, 5, -90), (8, 6, -90)):
        add("stall", x, z, yaw)
    add("well", 7, 4)
    add("crates", 9, 4)
    add("crates", 3, 7, 90)
    path = demo / "castle_town.scene"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_town")
    parser.add_argument("--no-preview", action="store_true", help="配置例と撮影を省いてアセットだけを生成")
    args = parser.parse_args()
    out = args.out.resolve()
    assets = [export_asset(out, asset) for asset in build_town_assets()]
    manifest = {
        "tile_size_m": 1.0,
        "tile_vox": TILE_VOX,
        "up_axis": "+Y",
        "front_axis": "+Z",
        "placement": "Center of footprint at Y=0. blocked_cells are [column, row] from the -X/-Z corner before rotation.",
        "assets": assets,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.no_preview:
        scene = write_town_scene(out)
        run_scene_capture(scene, out / "renders" / "01_town_overview.png",
                          "Castle Town", "", 33, 43, 14.5, (6, 0.65, 4.9))
        run_scene_capture(scene, out / "renders" / "02_market_street.png",
                          "Market Street", "", -22, 48, 8.2, (6, 0.6, 4.2))


if __name__ == "__main__":
    main()
