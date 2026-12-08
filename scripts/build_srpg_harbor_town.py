"""港町（23×18マス）: 手打ち4面図から起こしたプロップ＋地形チャンクを GLB 化し、実機で撮影する。

入力: configs/harbor_town_pixel_art/*.txt（Claude が参考画像を見て手打ちした正面・側面・上面）
出力: outputs/srpg_harbor_town/（glb/ vox/ sources/ renders/ layout.json harbor_town.scene harbor_town.zip）
座標: 1マス=1.0m=8ボクセル。tile 行0=北(奥)、行が増えると南(手前=海)。Y=0 は埠頭の天面。
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_srpg_diorama_demo import _rel, run_scene_capture
from glb_pivot import restore_tile_pivot
from run_phase6_mesh_opt import inspect_glb_deep
from srpg_harbor_town_art import INDEX, PALETTE, PROPS, TILE_VOX, build_prop_pieces
from srpg_terrain_builder import PROJECT_ROOT, export_static_voxel_glb

COLS, ROWS = 23, 18
CHUNK = 6
# 高さ（ボクセル）。Y=0 は埠頭の天面 ZQ。
ZQ = 12
ZSEA = ZQ - 2
ZBED = 4
ZPLAZA = ZQ + 4
ZBACK = ZQ + 8
LEVEL_Y = {"quay": 0.0, "plaza": (ZPLAZA - ZQ) / TILE_VOX, "back": (ZBACK - ZQ) / TILE_VOX}
WATER_Y = (ZSEA - ZQ) / TILE_VOX - 0.05


@dataclass(frozen=True)
class Placement:
    asset: str
    x: float
    z: float
    yaw: int = 0
    y: float = 0.0


def _h(x, y, salt=0):
    return ((x * 73856093) ^ (y * 19349663) ^ (salt * 83492791)) & 0xFFFF


def chunk_ranges(total, size):
    return [(a, min(a + size, total)) for a in range(0, total, size)]


def _cobble(x, y):
    off = (y // 4 % 2) * 2
    if y % 4 == 0 or (x + off) % 4 == 0:
        return "stone_d"
    return "stone_l" if _h((x + off) // 4, y // 4, 3) % 3 == 0 else "stone"


def _grass(x, y):
    return "grass_d" if _h(x, y, 5) % 7 == 0 else ("leaf" if _h(x, y, 9) % 5 == 0 else "grass")


def _water(x, y):
    h = _h(x // 2, y // 2, 11) % 40
    return "foam" if h == 0 else "water_fx" if h < 3 else "water_l" if h < 9 else "water"


def _wall(x, y, z):
    return "stone_d" if z % 4 == 0 or (x + y + (z // 4 % 2) * 2) % 4 == 0 else "stone"


def _tile_y(row):
    return (ROWS - 1 - row) * TILE_VOX


def build_terrain():
    """(x, y, z) ボクセル。y は北が大きい。地形の層構成と舗装/芝/水面の模様をここで決める。"""
    v = np.zeros((COLS * 8, ROWS * 8, ZBACK + 1), dtype=np.uint8)

    def column(x, y, top, surface):
        for z in range(top - 1):
            v[x, y, z] = INDEX[_wall(x, y, z)]
        v[x, y, top - 1] = INDEX[surface]

    for col in range(COLS):
        for row in range(ROWS):
            for dx in range(8):
                for dy in range(8):
                    x, y = col * 8 + dx, _tile_y(row) + dy
                    if row >= 13:  # 海（外周は石の縁）
                        if col in (0, COLS - 1) or row == ROWS - 1:
                            column(x, y, ZQ if row < ROWS - 1 else ZQ - 1, _cobble(x, y))
                        else:
                            for z in range(ZBED):
                                v[x, y, z] = INDEX[_wall(x, y, z)]
                            for z in range(ZBED, ZSEA - 1):
                                v[x, y, z] = INDEX["deep"]
                            v[x, y, ZSEA - 1] = INDEX[_water(x, y)]
                    elif row >= 9:  # 埠頭
                        column(x, y, ZQ, _cobble(x, y))
                    elif row >= 3:  # 広場（中央は石畳、左右は芝）
                        column(x, y, ZPLAZA, _cobble(x, y) if 3 <= col <= 19 else _grass(x, y))
                    else:  # 奥の段丘
                        column(x, y, ZBACK, _cobble(x, y) if 7 <= col <= 16 else _grass(x, y))
    # 石段: 埠頭→広場（cols 10..12, rows 8..9）、広場→奥（cols 10..12, row 2）。奥(北)へ上る。
    for col in (10, 11, 12):
        for dx in range(8):
            for k in range(16):  # rows 8,9 の 16 ボクセル
                y = _tile_y(9) + k
                level = ZQ + 1 + k // 4
                for dy_z in range(ZBACK + 1):
                    v[col * 8 + dx, y, dy_z] = 0
                for z in range(level - 1):
                    v[col * 8 + dx, y, z] = INDEX[_wall(col * 8 + dx, y, z)]
                v[col * 8 + dx, y, level - 1] = INDEX["stone_l" if k % 4 == 0 else "stone"]
            for k in range(8):  # row 2
                y = _tile_y(2) + k
                level = ZPLAZA + 1 + k // 2
                for z in range(ZBACK + 1):
                    v[col * 8 + dx, y, z] = 0
                for z in range(level - 1):
                    v[col * 8 + dx, y, z] = INDEX[_wall(col * 8 + dx, y, z)]
                v[col * 8 + dx, y, level - 1] = INDEX["stone_l" if k % 2 == 0 else "stone"]
    return v


def terrain_chunks():
    return [(c0, c1, r0, r1) for r0, r1 in chunk_ranges(ROWS, CHUNK) for c0, c1 in chunk_ranges(COLS, CHUNK)]


def _chunk_name(c0, r0):
    return f"terrain_c{c0}_r{r0}"


def build_layout():
    chunks = [Placement(_chunk_name(c0, r0), (c0 + c1 - 1) / 2, (r0 + r1 - 1) / 2)
              for c0, c1, r0, r1 in terrain_chunks()]
    props = []

    def put(asset, col, row, cols, rows, level):
        props.append(Placement(asset, col + (cols - 1) / 2, row + (rows - 1) / 2, y=LEVEL_Y[level]))

    def at(asset, col, row, level):
        put(asset, col, row, 1, 1, level)

    put("lighthouse", 0, 10, 3, 3, "quay")
    put("pier", 5, 12, 2, 4, "quay")
    put("pier", 16, 12, 2, 4, "quay")
    props.append(Placement("boat_large", 9, 14.5, y=WATER_Y))
    props.append(Placement("boat_small", 14, 14, y=WATER_Y))
    put("warehouse", 4, 9, 4, 3, "quay")
    put("warehouse", 16, 9, 4, 3, "quay")
    put("stall_red", 8, 10, 3, 2, "quay")
    put("stall_blue", 13, 10, 3, 2, "quay")
    put("crane", 20, 10, 3, 2, "quay")
    put("fountain", 10, 5, 3, 3, "plaza")
    put("guildhall", 4, 3, 5, 4, "plaza")
    put("tavern", 14, 4, 5, 3, "plaza")
    put("house_red", 0, 4, 4, 3, "plaza")
    put("house_red", 19, 4, 4, 3, "plaza")
    put("house_tall_red", 8, 0, 4, 3, "back")
    put("house_tall_teal", 16, 0, 4, 3, "back")
    for col, row in ((6, 1), (13, 0), (15, 1), (21, 1)):
        at("tree", col, row, "back")
    for col, row in ((9, 3), (1, 7), (5, 7), (16, 8), (19, 7), (22, 7)):
        at("tree", col, row, "plaza")
    for col, row in ((3, 9), (12, 12), (20, 8)):
        at("lamp", col, row, "quay" if row >= 9 else "plaza")
    for col, row in ((3, 8), (9, 4), (12, 3), (9, 8), (16, 7)):
        at("lamp", col, row, "plaza")
    for col, row in ((8, 8), (14, 8)):
        at("flag", col, row, "plaza")
    for col, row in ((3, 11), (7, 12), (15, 12)):
        at("crate", col, row, "quay")
    for col, row in ((19, 12), (17, 6)):
        at("barrel", col, row, "quay" if row >= 9 else "plaza")
    return chunks, props


def _export(out, piece_id, voxels, top_z, label):
    glb, vox = Path("glb") / f"{piece_id}.glb", Path("vox") / f"{piece_id}.vox"
    result = export_static_voxel_glb(voxels, PALETTE, out / vox, out / glb, TILE_VOX, top_z_vox=top_z)
    if not result["normals_valid"] or result["draw_calls"] != 1 or result["vertices"] > 65535:
        raise RuntimeError(f"{piece_id}: メッシュ品質の検証に失敗: {result}")
    result.update(restore_tile_pivot(out / glb, voxels, TILE_VOX))  # 偏ったプロップをタイル中心基準へ
    deep = inspect_glb_deep(out / glb)
    if deep["khronos_errors"] or deep["khronos_warnings"] or not deep["normals_valid"]:
        raise RuntimeError(f"{piece_id}: Khronos/法線検証が通りません: {deep}")
    return {"id": piece_id, "label": label, "glb": glb.as_posix(), "vox": vox.as_posix(),
            "world_min": result["world_min"], "world_max": result["world_max"],
            "triangles": deep["triangles"], "vertices": result["vertices"],
            "khronos_errors": deep["khronos_errors"], "khronos_warnings": deep["khronos_warnings"],
            "normal_max_len_err": deep["normal_max_len_err"]}


def export_all(out, sources):
    records = []
    top_z = {pid: spec.get("top_z", 0) for spec in PROPS.values() for pid in spec["ids"]}
    for piece in build_prop_pieces(sources):
        records.append(_export(out, piece.id, piece.voxels, top_z[piece.id], piece.label))
    terrain = build_terrain()
    for c0, c1, r0, r1 in terrain_chunks():
        sub = terrain[c0 * 8:c1 * 8, (ROWS - r1) * 8:(ROWS - r0) * 8]
        records.append(_export(out, _chunk_name(c0, r0), sub, ZQ, f"地形チャンク 列{c0}-{c1 - 1} 行{r0}-{r1 - 1}"))
    return records


def write_layout(out, parts):
    chunks, props = build_layout()
    placements = chunks + props
    paths = {p["id"]: p["glb"] for p in parts}
    layout = {
        "width": COLS, "depth": ROWS, "tile_size_m": 1.0, "tile_vox": TILE_VOX, "up_axis": "+Y",
        "levels_y_m": LEVEL_Y, "water_surface_y_m": WATER_Y,
        "reference_image": "reference/harbor_town_voxel_art_gpt.png",
        "placements": [asdict(p) for p in placements], "assets": parts,
    }
    (out / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# GLB x y z rotY scale outline clip anim_frac"]
    for item in placements:
        lines.append(f"{_rel(out / paths[item.asset])} {item.x:.4f} {item.y:.4f} {item.z:.4f} {item.yaw} 1 0 0 0")
    scene = out / "harbor_town.scene"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scene


def write_preview_sheets(sources):
    from PIL import Image
    for spec_id, spec in PROPS.items():
        pid = spec["ids"][0]
        tiles = [Image.open(sources / f"{pid}_{n}.png").convert("RGBA")
                 for n in ("front", "side", "top") if (sources / f"{pid}_{n}.png").is_file()]
        height = max(t.height for t in tiles)
        sheet = Image.new("RGBA", (sum(t.width + 2 for t in tiles), height), (207, 216, 253, 255))
        x = 0
        for t in tiles:
            sheet.alpha_composite(t, (x, height - t.height))
            x += t.width + 2
        scale = max(2, 320 // max(sheet.size))
        sheet.resize((sheet.width * scale, sheet.height * scale), Image.NEAREST).save(sources / f"{pid}_sheet.png")


def capture(out, scene):
    r = out / "renders"
    run_scene_capture(scene, r / "01_harbor_overview.png", "Harbor Town", "23 x 18 | hand-drawn 4-view voxels",
                      28, 38, 24.0, (11.0, 0.8, 8.0))
    run_scene_capture(scene, r / "02_quay_and_boats.png", "Harbor Town", "Quay, piers & boats",
                      28, 38, 8.0, (10.0, -0.1, 12.0))
    run_scene_capture(scene, r / "03_plaza_and_town.png", "Harbor Town", "Plaza, guildhall & tavern",
                      28, 38, 8.5, (11.0, 0.6, 4.5))
    run_scene_capture(scene, r / "04_overview_west.png", "Harbor Town", "Seen from the west",
                      -35, 38, 24.0, (11.0, 0.8, 8.0))


def package(out, parts):
    with ZipFile(out / "harbor_town.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(out / "layout.json", "layout.json")
        for part in parts:
            for key in ("glb", "vox"):
                archive.write(out / part[key], part[key])
        for path in sorted((out / "sources").glob("*.png")):
            archive.write(path, f"sources/{path.name}")
        art = PROJECT_ROOT / "configs" / "harbor_town_pixel_art"
        for path in sorted(art.glob("*.txt")):
            archive.write(path, f"sources/{path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_harbor_town")
    parser.add_argument("--no-preview", action="store_true", help="実機ビューワーでの撮影を省く")
    args = parser.parse_args()
    out = args.out.resolve()
    sources = out / "sources"
    parts = export_all(out, sources)
    write_preview_sheets(sources)
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
    package(out, parts)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings): {out}")


if __name__ == "__main__":
    main()
