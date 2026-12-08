"""港町の建物を 24 ボクセル/タイルで、数式（procedural_building）から作って旧版（8粒度の手打ち）と並べる。"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from glb_pivot import restore_tile_pivot  # noqa: E402
from procedural_building import BuildingColors, BuildingSpec, build_gable_building  # noqa: E402
from run_phase6_mesh_opt import inspect_glb_deep  # noqa: E402
from srpg_harbor_town_art import INDEX, PALETTE  # noqa: E402
from srpg_terrain_builder import export_static_voxel_glb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "harbor_buildings24"
TILE = 24


def colors(roof="roof_red", roof_l="roof_red_l"):
    n = lambda k: INDEX[k]
    return BuildingColors(plaster=n("cream"), plaster_d=n("cream_d"), timber=n("timber"), door=n("door"),
                          glass=n("glass"), lit=n("lit"), stone=n("stone"), stone_l=n("stone_l"), stone_d=n("stone_d"),
                          roof=n(roof), roof_l=n(roof_l), iron=n("iron"))


# 1タイル=24ボクセル。幅×奥行きは旧版の設置面（タイル数）に合わせる。
PRESETS = {
    "cottage_l": (BuildingSpec(width=72, depth=72, wall_h=33, door_x=36, windows=(
        ("front", 16, 20), ("front", 56, 20), ("left", 36, 20), ("right", 36, 20), ("back", 24, 20), ("back", 48, 20)),
        lit=(1,), chimney=True), colors()),
    "cottage_s": (BuildingSpec(width=48, depth=48, wall_h=24, door_w=8, door_h=15, door_x=24, windows=(
        ("front", 11, 15), ("front", 37, 15), ("left", 24, 15)), lit=(0,), chimney=True), colors()),
    "tower_house": (BuildingSpec(width=72, depth=72, wall_h=57, pitch=1.0, door_x=36, windows=(
        ("front", 16, 27), ("front", 56, 27), ("front", 16, 45), ("front", 36, 45), ("front", 56, 45),
        ("left", 36, 27), ("left", 36, 45), ("right", 36, 45)), lit=(3,)), colors("slate", "slate_l")),
    "warehouse_wide": (BuildingSpec(width=144, depth=48, wall_h=30, pitch=0.55, door_w=24, door_h=22, door_x=40,
                                    windows=(("front", 84, 22), ("front", 108, 22), ("front", 132, 22),
                                             ("left", 24, 22)), lit=()), colors("roof_teal", "roof_teal_l")),
}


def export(voxels, name):
    (OUT / "glb").mkdir(parents=True, exist_ok=True)
    (OUT / "vox").mkdir(parents=True, exist_ok=True)
    glb, vox = OUT / "glb" / f"{name}.glb", OUT / "vox" / f"{name}.vox"
    result = export_static_voxel_glb(voxels, PALETTE, vox, glb, TILE, top_z_vox=0)
    restore_tile_pivot(glb, voxels, TILE)
    deep = inspect_glb_deep(glb)
    assert not deep["khronos_errors"] and not deep["khronos_warnings"] and deep["normals_valid"], deep
    print(name, voxels.shape, "tris", deep["triangles"], "verts", result["vertices"])
    return glb


def main():
    glbs = {name: export(build_gable_building(spec, c, 11), name + "24") for name, (spec, c) in PRESETS.items()}
    old = ROOT / "outputs" / "srpg_harbor_town_v2" / "glb"
    exe = ROOT / "viewer" / "build" / "quarter_viewer.exe"
    shots = {
        "compare_cottage": [old / "cottage_l.glb", glbs["cottage_l"], glbs["cottage_s"]],
        "compare_big": [glbs["tower_house"], glbs["warehouse_wide"]],
    }
    for name, paths in shots.items():
        subprocess.run([str(exe), "--lineup", ",".join(str(p) for p in paths), "--preserve-scale",
                        "--out", str(OUT / f"{name}.png")], check=True)


if __name__ == "__main__":
    main()
