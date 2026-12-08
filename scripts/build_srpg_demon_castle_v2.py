"""魔王城の玉座の間 v2: 床・壁・柱・小物を数式（procedural_castle, 24vox）、ガーゴイル・玉座・髑髏を数式（procedural_statues, 48vox）で作る。

配置（build_srpg_demon_castle の build_layout）は旧版と同じ。絨毯階段だけ旧版のまま。彫像は 1マス=48ボクセルで、
GLB の実寸は他と同じ 1.0m（書き出し時の tile_vox で換算）。
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import procedural_castle as P
import procedural_statues as ST
from build_srpg_demon_castle import capture, capture_extra, write_layout
from glb_pivot import restore_tile_pivot
from run_phase6_mesh_opt import inspect_glb_deep
from srpg_demon_castle_assets import PALETTE, TILE_VOX
from srpg_terrain_builder import export_static_voxel_glb
from srpg_demon_castle_assets import INDEX as C
from srpg_demon_castle_assets import Piece, build_pieces
from srpg_terrain_builder import PROJECT_ROOT

PROCEDURAL = {
    "demon_floor": lambda: P.demon_floor(C),
    "demon_floor_alt": lambda: P.demon_floor(C, alt=True),
    "carpet_runner": lambda: P.carpet_runner(C),
    "carpet_crest": lambda: P.carpet_runner(C, crest=True),
    "lava_pool": lambda: P.lava_pool(C),
    "lava_edge": lambda: P.lava_edge(C),
    "wall_plain": lambda: P.wall_plain(C),
    "wall_window": lambda: P.wall_window(C),
    "wall_arch_lava": lambda: P.wall_arch_lava(C),
    "wall_arch_open": lambda: P.wall_arch_open(C),
    "wall_junction": lambda: P.wall_junction(C),
    "pillar": lambda: P.pillar(C),
    "brazier_pedestal": lambda: P.brazier_pedestal(C),
    "crystal_cluster": lambda: P.crystal_cluster(C),
    "banner": lambda: P.banner(C),
    "wall_torch": lambda: P.wall_torch(C),
    "balustrade": lambda: P.balustrade(C),
    "gargoyle": lambda: ST.gargoyle(C),
    "throne": lambda: ST.throne(C),
    "demon_skull": lambda: ST.demon_skull(C),
}
HIGH_RES = {"gargoyle": 48, "throne": 48, "demon_skull": 48}   # 1マスあたりのボクセル数（既定は 24）


def export_parts(out, pieces):
    records = []
    for piece in pieces:
        tile = HIGH_RES.get(piece.id, TILE_VOX)
        glb, vox = Path("glb") / f"{piece.id}.glb", Path("vox") / f"{piece.id}.vox"
        result = export_static_voxel_glb(piece.voxels, PALETTE, out / vox, out / glb, tile,
                                         top_z_vox=tile // 2 if piece.floor else 0)
        if not result["normals_valid"] or result["draw_calls"] != 1 or result["vertices"] > 65535:
            raise RuntimeError(f"{piece.id}: メッシュ品質の検証に失敗: {result}")
        result.update(restore_tile_pivot(out / glb, piece.voxels, tile))
        deep = inspect_glb_deep(out / glb)
        if deep["khronos_errors"] or deep["khronos_warnings"] or not deep["normals_valid"]:
            raise RuntimeError(f"{piece.id}: Khronos/法線検証が通りません: {deep}")
        records.append({"id": piece.id, "label": piece.label, "glb": glb.as_posix(), "vox": vox.as_posix(),
                        "tile_vox": tile, "world_min": result["world_min"], "world_max": result["world_max"],
                        "triangles": deep["triangles"], "draw_calls": result["draw_calls"],
                        "normal_max_len_err": deep["normal_max_len_err"],
                        "khronos_errors": deep["khronos_errors"], "khronos_warnings": deep["khronos_warnings"]})
    return records


def build_pieces_v2():
    return [Piece(p.id, p.label, PROCEDURAL[p.id](), p.floor) if p.id in PROCEDURAL else p for p in build_pieces()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_demon_castle_v2")
    parser.add_argument("--no-preview", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    (out / "glb").mkdir(parents=True, exist_ok=True)
    (out / "vox").mkdir(parents=True, exist_ok=True)
    parts = export_parts(out, build_pieces_v2())
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
        capture_extra(out, scene)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings): {out}")


if __name__ == "__main__":
    main()
