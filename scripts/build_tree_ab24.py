"""木の A/B を 24 ボクセル/タイル（Gemini の松と同じ粒度）で作り、松と並べて撮影する。

  A24: 数式で3Dを直接積む（scripts/procedural_tree.py）
  B24: GPT の参考画像を 24 粒度の格子へ写し取り（trace_voxel_ref）→ 4面図 → Visual Hull
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from glb_pivot import restore_tile_pivot  # noqa: E402
from pixel_prop_voxelizer import parse_prop_text, rows_to_indices, voxelize_views  # noqa: E402
from procedural_tree import TreeColors, build_broadleaf_tree  # noqa: E402
from run_phase6_mesh_opt import inspect_glb_deep  # noqa: E402
from srpg_harbor_town_art import INDEX, LEGEND, PALETTE  # noqa: E402
from srpg_terrain_builder import export_static_voxel_glb  # noqa: E402
from trace_voxel_ref import trace  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "tree_ab24"
REF = ROOT / "outputs" / "srpg_terrain" / "glb" / "prop_tree_pine.glb"
GPT_REF = ROOT / "outputs" / "tree_ab" / "reference"
TILE = 24
COLORS = TreeColors(*(INDEX[n] for n in ("leaf_d", "leaf", "leaf_lt", "leaf_h", "trunk_d", "trunk", "trunk_lt")))


def tree_a24(seed=701):
    return build_broadleaf_tree(TILE, COLORS, seed)


def tree_b24():
    txt = ROOT / "configs" / "harbor_town_pixel_art" / "tree_b24.txt"
    trace(GPT_REF, "tree_voxel_art_gpt", 36, 30, 48, 0, txt,
          "# 木B24 36 x 30 x 48 vox。GPT 参考画像を trace_voxel_ref.py で 24 粒度の格子へ写し取った下書き。")
    art = parse_prop_text(txt.read_text(encoding="utf-8"))
    views = {k: rows_to_indices(art[k], LEGEND) for k in ("front", "side", "top")}
    return voxelize_views(views["front"], views["side"], views["top"])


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
    glbs = [REF, export(tree_a24(), "tree_a24"), export(tree_b24(), "tree_b24")]
    shot = OUT / "compare.png"
    exe = ROOT / "viewer" / "build" / "quarter_viewer.exe"
    subprocess.run([str(exe), "--lineup", ",".join(str(g) for g in glbs), "--preserve-scale", "--out", str(shot)], check=True)
    print(shot)


if __name__ == "__main__":
    main()
