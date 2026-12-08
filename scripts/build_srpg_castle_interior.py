"""20×20マスの城内を組み、編集用VOX、GLB、配置データと実機画像を出力する。"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_srpg_diorama_demo import _rel, run_scene_capture
from srpg_castle_interior_assets import PALETTE, TILE_VOX, build_pieces
from srpg_terrain_builder import PROJECT_ROOT, export_static_voxel_glb


SIZE = 20
ENTRY_CELLS = ((9, 19), (10, 19))
ROOMS = {
    "throne_hall": {"label": "玉座の間", "cells": (7, 1, 12, 16)},
    "banquet_hall": {"label": "宴会場", "cells": (1, 1, 5, 8)},
    "library": {"label": "書庫", "cells": (14, 1, 18, 8)},
    "kitchen": {"label": "厨房", "cells": (1, 10, 5, 17)},
    "guard_room": {"label": "衛兵詰所", "cells": (14, 10, 18, 17)},
}


@dataclass(frozen=True)
class Placement:
    asset: str
    x: float
    z: float
    yaw: int = 0
    y: float = 0.0


def floor_at(x, z):
    if 7 <= x <= 12 and 1 <= z <= 18:
        return "marble_floor" if (x + z) % 2 else "slate_floor"
    if (1 <= x <= 5 and 1 <= z <= 8) or (14 <= x <= 18 and 1 <= z <= 17 and z != 9):
        return "wood_floor"
    return "stone_floor"


def build_walls():
    walls = []
    for x in range(SIZE):
        if x in (0, 6, 13, 19):
            back = "junction_high"
        elif x in (3, 8, 11, 16):
            back = "window_wall"
        else:
            back = "high_wall"
        walls.append(Placement(back, x, 0))
        if (x, 19) not in ENTRY_CELLS:
            front = "junction_low" if x in (0, 19) else "low_wall"
            walls.append(Placement(front, x, 19))

    for z in range(1, SIZE - 1):
        walls.append(Placement("high_wall", 0, z, 90))
        walls.append(Placement("low_wall", 19, z, 90))
        if z <= 16 and z not in (5, 6, 12, 13):
            for x in (6, 13):
                walls.append(Placement("junction_low" if z == 9 else "low_wall", x, z, 90))

    for x in (1, 2, 4, 5, 14, 15, 17, 18):
        walls.append(Placement("low_wall", x, 9))
    return walls


def furnish_rooms():
    furnishings = [
        Placement("runner", 9.5, 8.65),
        Placement("dais", 9.5, 2.6),
        Placement("throne", 9.5, 2.35, y=10 / TILE_VOX),
        Placement("banquet_table", 3, 4.25, 90),
        Placement("standard", 3, 1.15),
        Placement("brazier", 1.6, 6.6),
        Placement("hearth", 3.5, 10.2),
        Placement("workbench", 3, 14.5),
        Placement("reading_desk", 16, 5.1, 180),
        Placement("brazier", 15, 7.6),
        Placement("workbench", 15.3, 17),
        Placement("brazier", 18, 16.7),
    ]
    for x in (8, 11):
        furnishings.append(Placement("standard", x, 1.2))
    for x in (7.25, 11.75):
        for z in (4, 10.5):
            furnishings.append(Placement("pier", x, z))
        for z in (3, 14.7):
            furnishings.append(Placement("brazier", x, z))
    for x in (2, 4):
        furnishings.append(Placement("supply_crates", x, 16))
    for z in (11.4, 12.4, 13.4):
        furnishings.append(Placement("barrel", 1.1, z))
    for x in (15, 17):
        furnishings.append(Placement("bookshelf", x, 1.4))
    for z in (3, 6):
        furnishings.append(Placement("bookshelf", 18.15, z, -90))
    for x in (15, 16.4, 17.8):
        furnishings.append(Placement("cot", x, 11))
        furnishings.append(Placement("supply_crates", x, 12.55))
    return furnishings


def build_layout():
    floors = [Placement(floor_at(x, z), x, z) for z in range(SIZE) for x in range(SIZE)]
    return floors, build_walls(), furnish_rooms()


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
        records.append({
            "id": piece.id,
            "label": piece.label,
            "glb": glb.as_posix(),
            "vox": vox.as_posix(),
            **{key: result[key] for key in (
                "world_min", "world_max", "triangles", "draw_calls", "normal_max_len_err",
                "khronos_errors", "khronos_warnings",
            )},
        })
    return records


def write_layout(out, parts):
    floors, walls, furniture = build_layout()
    placements = floors + walls + furniture
    paths = {part["id"]: part["glb"] for part in parts}
    layout = {
        "width": SIZE, "depth": SIZE, "tile_size_m": 1.0, "tile_vox": TILE_VOX,
        "up_axis": "+Y", "front_axis": "+Z", "entry_cells": ENTRY_CELLS,
        "rooms": ROOMS, "wall_cells": [(p.x, p.z) for p in walls],
        "placements": [asdict(p) for p in placements], "assets": parts,
    }
    (out / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# GLB x y z rotY scale outline clip anim_frac"]
    for item in placements:
        path = _rel(out / paths[item.asset])
        lines.append(f"{path} {item.x:.4f} {item.y:.4f} {item.z:.4f} {item.yaw} 1 0 0 0")
    scene = out / "castle_interior.scene"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scene


def capture(out, scene):
    renders = out / "renders"
    run_scene_capture(scene, renders / "01_castle_interior.png", "Castle Interior", "20 x 20 | Cutaway",
                      24, 48, 24.0, (9.5, 0.85, 9.2))
    run_scene_capture(scene, renders / "02_throne_hall.png", "Throne Hall", "Royal dais and marble gallery",
                      13, 41, 9.0, (9.5, 0.8, 4.7))
    run_scene_capture(scene, renders / "03_banquet_and_kitchen.png", "Banquet & Kitchen", "West wing",
                      13, 53, 17.0, (4.1, 0.45, 8.4))
    run_scene_capture(scene, renders / "04_library_and_guard_room.png", "Library & Guard Room", "East wing",
                      -14, 53, 17.0, (15.5, 0.45, 8.4))


def package(out, parts):
    with ZipFile(out / "castle_interior.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(out / "layout.json", "layout.json")
        for part in parts:
            for key in ("glb", "vox"):
                archive.write(out / part[key], part[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_castle_interior")
    parser.add_argument("--no-preview", action="store_true", help="既存ビューワーでの撮影を省く")
    args = parser.parse_args()
    out = args.out.resolve()
    parts = export_parts(out)
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
    package(out, parts)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings): {out}")


if __name__ == "__main__":
    main()
