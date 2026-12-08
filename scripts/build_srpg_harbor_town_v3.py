"""港町 v3: v2 と同じ構成を、全アセット数式の 24 ボクセル/タイルで作り直す（地形・建物・プロップ・樹木）。

1マス=24ボクセル=1.0m。配置は v2 の build_layout をそのまま使い、アセットだけ差し替える。
形が直線的な物（建物・地形）と回転対称な物（灯台・樽・井戸）、有機物（木）はそれぞれ数式で積む。
"""
import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_srpg_diorama_demo import _rel, run_scene_capture
from build_srpg_harbor_town import Placement, _chunk_name
from build_srpg_harbor_town_v2 import REFERENCE, build_units
from glb_pivot import restore_tile_pivot
from procedural_building import BuildingColors, BuildingSpec, build_gable_building
from procedural_props import barrel, boat, crate, lamp, lighthouse, pier, stall, well
from procedural_terrain import COLS, ROWS, T, ZBACK, ZPLAZA, ZQ, ZSEA, build_harbor_terrain, terrain_chunks
from procedural_tree import TreeColors, build_broadleaf_tree
from run_phase6_mesh_opt import inspect_glb_deep
from srpg_harbor_town_art import INDEX, PALETTE
from srpg_terrain_builder import PROJECT_ROOT, export_static_voxel_glb
import shutil
import numpy as np

TILE = T
LEVEL_Y = {"quay": 0.0, "plaza": (ZPLAZA - ZQ) / TILE, "back": (ZBACK - ZQ) / TILE}
WATER_Y = (ZSEA - ZQ) / TILE - 0.05

COLORS = {name: idx for name, idx in INDEX.items()}
COLORS.update(plaster=INDEX["cream"], plaster_d=INDEX["cream_d"])


def _building_colors(roof="roof_red", roof_l="roof_red_l", plaster="cream", plaster_d="cream_d"):
    n = INDEX
    return BuildingColors(plaster=n[plaster], plaster_d=n[plaster_d], timber=n["timber"], door=n["door"],
                          glass=n["glass"], lit=n["lit"], stone=n["stone"], stone_l=n["stone_l"], stone_d=n["stone_d"],
                          roof=n[roof], roof_l=n[roof_l], iron=n["iron"])


BUILDINGS = {
    "cottage_l": (BuildingSpec(width=72, depth=72, wall_h=33, door_x=36, windows=(
        ("front", 16, 20), ("front", 56, 20), ("left", 36, 20), ("right", 36, 20), ("back", 24, 20), ("back", 48, 20)),
        lit=(1,), chimney=True), _building_colors()),
    "cottage_s": (BuildingSpec(width=48, depth=48, wall_h=24, door_w=8, door_h=15, door_x=24, windows=(
        ("front", 11, 15), ("front", 37, 15), ("left", 24, 15)), lit=(0,), chimney=True), _building_colors()),
    "warehouse_wide": (BuildingSpec(width=144, depth=48, wall_h=30, pitch=0.55, door_w=24, door_h=22, door_x=40,
                                    windows=(("front", 84, 22), ("front", 108, 22), ("front", 132, 22),
                                             ("left", 24, 22))), _building_colors("roof_teal", "roof_teal_l")),
}
# 礼拝堂（石造りの背の高い建物）: 棟を奥行き方向にするため、棟x方向に作ってから x,y を入れ替える（妻面の扉が手前 y=0）
CHAPEL = (BuildingSpec(width=96, depth=72, wall_h=66, pitch=1.0, door_face="left", door_x=36, door_w=11, door_h=22,
                       windows=(("front", 24, 36, 6, 18), ("front", 48, 36, 6, 18), ("front", 72, 36, 6, 18),
                                ("back", 24, 36, 6, 18), ("back", 48, 36, 6, 18), ("back", 72, 36, 6, 18),
                                ("right", 36, 48, 10, 14)), half_timber=False),
          _building_colors("slate", "slate_l", "stone_l", "stone"))


def _tree():
    colors = TreeColors(*(INDEX[n] for n in ("leaf_d", "leaf", "leaf_lt", "leaf_h", "trunk_d", "trunk", "trunk_lt")))
    return build_broadleaf_tree(TILE, colors, 701)


def build_assets():
    """id -> (voxels, top_z, label)。"""
    assets = {name: (build_gable_building(spec, c, 11), 0, name) for name, (spec, c) in BUILDINGS.items()}
    spec, c = CHAPEL
    assets["chapel"] = (build_gable_building(spec, c, 11).transpose(1, 0, 2).copy(), 0, "chapel")
    for name, fn in (("lamp", lamp), ("crate", crate), ("barrel", barrel), ("well", well), ("stall_red", stall),
                     ("boat_large", boat), ("lighthouse", lighthouse)):
        assets[name] = (fn(COLORS), 0, name)
    pier_voxels = pier(COLORS)
    assets["pier"] = (pier_voxels, pier_voxels.shape[2], "pier")
    assets["tree"] = (_tree(), 0, "tree")
    terrain = build_harbor_terrain(COLORS)
    for c0, c1, r0, r1 in terrain_chunks():
        sub = terrain[c0 * T:c1 * T, (ROWS - r1) * T:(ROWS - r0) * T].copy()
        assets[_chunk_name(c0, r0)] = (sub, ZQ, f"terrain chunk c{c0}-{c1 - 1} r{r0}-{r1 - 1}")
    return assets


def build_layout():
    from build_srpg_harbor_town_v2 import build_layout as v2_layout
    props = v2_layout()[1]
    chunks = [Placement(_chunk_name(c0, r0), (c0 + c1 - 1) / 2, (r0 + r1 - 1) / 2)
              for c0, c1, r0, r1 in terrain_chunks()]
    return chunks, props


def _export(out, piece_id, voxels, top_z, label):
    glb, vox = Path("glb") / f"{piece_id}.glb", Path("vox") / f"{piece_id}.vox"
    result = export_static_voxel_glb(voxels, PALETTE, out / vox, out / glb, TILE, top_z_vox=top_z)
    if not result["normals_valid"] or result["draw_calls"] != 1 or result["vertices"] > 65535:
        raise RuntimeError(f"{piece_id}: メッシュ品質の検証に失敗: {result}")
    result.update(restore_tile_pivot(out / glb, voxels, TILE))
    deep = inspect_glb_deep(out / glb)
    if deep["khronos_errors"] or deep["khronos_warnings"] or not deep["normals_valid"]:
        raise RuntimeError(f"{piece_id}: Khronos/法線検証が通りません: {deep}")
    return {"id": piece_id, "label": label, "glb": glb.as_posix(), "vox": vox.as_posix(),
            "world_min": result["world_min"], "world_max": result["world_max"],
            "triangles": deep["triangles"], "vertices": result["vertices"],
            "khronos_errors": deep["khronos_errors"], "khronos_warnings": deep["khronos_warnings"]}


def export_all(out):
    (out / "glb").mkdir(parents=True, exist_ok=True)
    (out / "vox").mkdir(parents=True, exist_ok=True)
    _, props = build_layout()
    used = {p.asset for p in props} | {c.asset for c in build_layout()[0]}
    assets = build_assets()
    records = [_export(out, pid, *assets[pid]) for pid in sorted(used)]
    for u in build_units():
        shutil.copyfile(u.source, out / u.glb)
    return records


def write_layout(out, parts):
    chunks, props = build_layout()
    placements = chunks + props
    paths = {p["id"]: p["glb"] for p in parts}
    layout = {"width": COLS, "depth": ROWS, "tile_size_m": 1.0, "tile_vox": TILE, "up_axis": "+Y",
              "levels_y_m": LEVEL_Y, "water_surface_y_m": WATER_Y, "reference_image": REFERENCE,
              "placements": [asdict(p) for p in placements], "assets": parts,
              "units": [{"id": u.id, "glb": u.glb, "x": u.x, "y": u.y, "z": u.z, "yaw": u.yaw,
                         "scale": u.scale, "clips": u.clips} for u in build_units()]}
    (out / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# GLB x y z rotY scale outline clip anim_frac"]
    for item in placements:
        lines.append(f"{_rel(out / paths[item.asset])} {item.x:.4f} {item.y:.4f} {item.z:.4f} {item.yaw} 1 0 0 0")
    for u in build_units():
        lines.append(f"{_rel(out / u.glb)} {u.x:.4f} {u.y:.4f} {u.z:.4f} {u.yaw} {u.scale} 0 0 0.0")
    scene = out / "harbor_town_v3.scene"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scene


def capture(out, scene):
    r = out / "renders"
    sub = "23 x 18 | procedural 24 vox/tile"
    run_scene_capture(scene, r / "01_overview.png", "Harbor Town v3", sub, 28, 38, 24.0, (11.0, 0.8, 8.0))
    run_scene_capture(scene, r / "02_front.png", "Harbor Town v3", "Quay, pier & ship", 0, 38, 22.0, (11.0, 0.5, 8.5))
    run_scene_capture(scene, r / "03_closeup_unit.png", "Harbor Town v3", "A character on the quay",
                      28, 38, 6.0, (12.0, 0.7, 9.5))
    run_scene_capture(scene, r / "04_west.png", "Harbor Town v3", "Seen from the west", -35, 38, 24.0, (11.0, 0.8, 8.0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_harbor_town_v3")
    parser.add_argument("--no-preview", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    parts = export_all(out)
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings): {out}")


if __name__ == "__main__":
    main()
