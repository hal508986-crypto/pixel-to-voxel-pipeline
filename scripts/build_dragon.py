"""ドラゴンの VOX・GLB を生成し、魔王城のガーゴイルと実機で比較する。"""

import json
from pathlib import Path
import subprocess

if __package__:
    from .procedural_dragon import DRAGON_COLORS, TILE_VOX, build_dragon
    from .srpg_demon_castle_assets import COLORS
    from .glb_pivot import restore_tile_pivot
    from .run_phase6_mesh_opt import inspect_glb_deep
    from .srpg_terrain_builder import export_static_voxel_glb
else:
    from procedural_dragon import DRAGON_COLORS, TILE_VOX, build_dragon
    from srpg_demon_castle_assets import COLORS
    from glb_pivot import restore_tile_pivot
    from run_phase6_mesh_opt import inspect_glb_deep
    from srpg_terrain_builder import export_static_voxel_glb


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs" / "dragon"
GARGOYLE = ROOT / "outputs" / "srpg_demon_castle_v2" / "glb" / "gargoyle.glb"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"


def export_dragon(glb, vox):
    colors = COLORS | DRAGON_COLORS
    index = {name: i for i, name in enumerate(colors, 1)}
    grid = build_dragon(index)
    export_static_voxel_glb(grid, list(colors.values()), vox, glb, TILE_VOX, top_z_vox=0)
    bounds = restore_tile_pivot(glb, grid, TILE_VOX)
    metrics = inspect_glb_deep(glb)
    if metrics["khronos_errors"] or metrics["khronos_warnings"] or not metrics["normals_valid"]:
        raise RuntimeError(f"GLB の Khronos または法線検証に失敗しました。{metrics}")
    if metrics["draw_calls"] != 1 or metrics["vertices"] > 65535:
        raise RuntimeError(f"実機用の単一メッシュの頂点上限を超えています。{metrics}")
    print(json.dumps({"vox_shape": grid.shape, **bounds, **metrics}, indent=2), flush=True)


def capture_dragon(glb, out):
    shots = (
        ("compare.png", [glb, GARGOYLE], 29, 29, 3.32, "Dragon & Gargoyle"),
        ("front.png", [glb], -14, 17, 2.77, "Dragon | Front"),
        ("side.png", [glb], 74, 22, 2.78, "Dragon | Flank"),
    )
    for filename, models, yaw, pitch, ortho, title in shots:
        path = out / filename
        subprocess.run([
            str(VIEWER), "--lineup", ",".join(map(str, models)), "--preserve-scale",
            "--cam-yaw", str(yaw), "--cam-pitch", str(pitch), "--ortho", str(ortho),
            "--spacing", "2.55", "--title", title, "--subtitle", "1 tile = 1.0 m",
            "--out", str(path),
        ], cwd=ROOT, check=True)
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"実機画像を保存できませんでした。{path}")


def main():
    glb = OUTPUT / "glb" / "dragon.glb"
    export_dragon(glb, OUTPUT / "vox" / "dragon.vox")
    capture_dragon(glb, OUTPUT)


if __name__ == "__main__":
    main()
