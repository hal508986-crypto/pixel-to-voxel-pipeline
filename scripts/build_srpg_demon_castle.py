"""魔王城の玉座の間（参考画像ベース）のタイル＆プロップを出力し、7×12マスのジオラマを実機撮影する。

出力: vox/・glb/（各パーツ）、layout.json、demon_castle.scene、renders/*.png、demon_castle.zip
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_srpg_diorama_demo import _rel, run_scene_capture
from glb_pivot import restore_tile_pivot
from srpg_demon_castle_assets import PALETTE, TILE_VOX, build_pieces
from run_phase6_mesh_opt import inspect_glb_deep
from srpg_terrain_builder import PROJECT_ROOT, export_static_voxel_glb

SIZE_X, SIZE_Z = 7, 12          # 床の範囲 x=0..6, z=0..11（外周は壁・欄干、外側に溶岩）
CARPET_X = 3
DAIS_ROWS = (0, 1, 2)            # 玉座壇（+0.5m）。階段は z=3
DAIS_Y = 0.5


@dataclass(frozen=True)
class Placement:
    asset: str
    x: float
    z: float
    yaw: int = 0
    y: float = 0.0


def _row_y(z):
    return DAIS_Y if z in DAIS_ROWS else 0.0


def build_floor():
    floors = []
    for z in range(SIZE_Z):
        for x in range(SIZE_X):
            if x == CARPET_X and 4 <= z <= 11 or x == CARPET_X and z in (1, 2):
                crest = z in (9, 6, 2)
                asset = "carpet_crest" if crest else "carpet_runner"
            elif x == CARPET_X and z == 3:
                asset = "carpet_stairs"
            else:
                asset = "demon_floor_alt" if (x * 5 + z * 3) % 7 == 0 else "demon_floor"
            y = 0.0 if asset == "carpet_stairs" else _row_y(z)
            floors.append(Placement(asset, x, z, y=y))
    for z in range(SIZE_Z + 1):  # 外側の溶岩（手前=南の列と東の列）
        floors.append(Placement("lava_edge" if z < SIZE_Z else "lava_pool", SIZE_X, z, yaw=90))
    for x in range(SIZE_X):
        floors.append(Placement("lava_edge", x, SIZE_Z, yaw=180))
    return floors


def build_walls():
    walls = []
    back = {0: "wall_junction", 1: "wall_window", 2: "wall_plain", 3: "wall_plain",
            4: "wall_plain", 5: "wall_window", 6: "wall_junction"}
    for x, asset in back.items():
        walls.append(Placement(asset, x, 0, y=DAIS_Y))
    west = {1: "wall_plain", 2: "wall_window", 3: "wall_arch_lava", 4: "wall_plain", 5: "wall_window",
            6: "wall_arch_lava", 7: "wall_plain", 8: "wall_window", 9: "wall_arch_lava",
            10: "wall_plain", 11: "wall_junction"}
    for z, asset in west.items():
        walls.append(Placement(asset, 0, z, yaw=90, y=_row_y(z)))
    for z in range(3, 10):  # 東の欄干
        walls.append(Placement("balustrade", SIZE_X - 1, z, yaw=90))
    for x in (1, 2, 4, 5):  # 南の欄干（中央は入口）
        walls.append(Placement("balustrade", x, SIZE_Z - 1))
    for x in (1, 2, 4, 5):
        walls.append(Placement("balustrade", x, 2.45, y=DAIS_Y))
    return walls


def build_props():
    props = [
        Placement("throne", CARPET_X, 0.6, y=DAIS_Y),
        Placement("demon_skull", CARPET_X, 0, y=DAIS_Y + 0.8),
        Placement("banner", 2, 0, y=DAIS_Y + 0.15),
        Placement("banner", 4, 0, y=DAIS_Y + 0.15),
        Placement("crystal_cluster", 1, 2, y=DAIS_Y),
        Placement("crystal_cluster", 5, 2, y=DAIS_Y),
        Placement("pillar", SIZE_X - 1, 3),
        Placement("pillar", SIZE_X - 1, SIZE_Z - 1),
        Placement("gargoyle", 1, 10),
        Placement("gargoyle", 5, 10),
    ]
    for z in (4, 7, 10):
        props.append(Placement("banner", 0, z, yaw=90, y=0.15))
    for z in (3.5, 6.5, 9.5):
        props.append(Placement("wall_torch", 0, z, yaw=90, y=0.4))
    for z in (5, 7, 9):
        for x in (2, 4):
            props.append(Placement("brazier_pedestal", x, z))
    for x in (1, 5):
        props.append(Placement("crystal_cluster", x, 5.5))
    return props


def build_layout():
    return build_floor(), build_walls(), build_props()


def export_parts(out, pieces=None):
    records = []
    for piece in (pieces if pieces is not None else build_pieces()):
        glb = Path("glb") / f"{piece.id}.glb"
        vox = Path("vox") / f"{piece.id}.vox"
        result = export_static_voxel_glb(
            piece.voxels, PALETTE, out / vox, out / glb,
            TILE_VOX, top_z_vox=TILE_VOX // 2 if piece.floor else 0,
        )
        if not result["normals_valid"] or result["draw_calls"] != 1 or result["vertices"] > 65535:
            raise RuntimeError(f"{piece.id}: メッシュ品質の検証に失敗: {result}")
        result.update(restore_tile_pivot(out / glb, piece.voxels, TILE_VOX))
        deep = inspect_glb_deep(out / glb)
        result.update({k: deep[k] for k in ("khronos_errors", "khronos_warnings", "normals_valid")})
        if result["khronos_errors"] or result["khronos_warnings"]:
            raise RuntimeError(f"{piece.id}: Khronos 検証が通りません: {result}")
        records.append({
            "id": piece.id, "label": piece.label, "glb": glb.as_posix(), "vox": vox.as_posix(),
            **{k: result[k] for k in ("world_min", "world_max", "triangles", "draw_calls",
                                      "normal_max_len_err", "khronos_errors", "khronos_warnings")},
        })
    return records


def write_layout(out, parts):
    floors, walls, props = build_layout()
    placements = floors + walls + props
    paths = {p["id"]: p["glb"] for p in parts}
    layout = {
        "width": SIZE_X, "depth": SIZE_Z, "tile_size_m": 1.0, "tile_vox": TILE_VOX,
        "up_axis": "+Y", "front_axis": "+Z", "throne_cell": (CARPET_X, 0),
        "placements": [asdict(p) for p in placements], "assets": parts,
    }
    (out / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# GLB x y z rotY scale outline clip anim_frac"]
    for item in placements:
        lines.append(f"{_rel(out / paths[item.asset])} {item.x:.4f} {item.y:.4f} {item.z:.4f} {item.yaw} 1 0 0 0")
    scene = out / "demon_castle.scene"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scene


def capture(out, scene):
    r = out / "renders"
    run_scene_capture(scene, r / "01_demon_throne_hall.png", "Demon Castle", "Throne Hall | 7 x 12",
                      28, 38, 11.0, (3.2, 0.9, 5.2))
    run_scene_capture(scene, r / "02_throne_closeup.png", "Demon Castle", "Throne & Dais",
                      28, 38, 5.5, (3.0, 1.0, 1.8))


def capture_extra(out, scene):
    run_scene_capture(scene, out / "renders" / "03_west_wall_lava_arches.png", "Demon Castle", "Lava arches & windows",
                      70, 30, 6.0, (0.3, 1.0, 6.0))


def package(out, parts):
    with ZipFile(out / "demon_castle.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(out / "layout.json", "layout.json")
        for part in parts:
            for key in ("glb", "vox"):
                archive.write(out / part[key], part[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_demon_castle")
    parser.add_argument("--no-preview", action="store_true", help="実機ビューワーでの撮影を省く")
    args = parser.parse_args()
    out = args.out.resolve()
    parts = export_parts(out)
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
        capture_extra(out, scene)
    package(out, parts)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings): {out}")


if __name__ == "__main__":
    main()
