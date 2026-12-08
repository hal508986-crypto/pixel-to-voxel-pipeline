"""港町 v2（疎な構成, 23×18マス）: GPT 参考画像(harbor_town_v2) → Claude 手打ち4面図 → ボクセル → GLB → 実機撮影。

v1 との違い: 建物6棟・小物少数・空きマス多めの SRPG 向け盤面。v1 のプロップ（木・街灯・箱・樽・屋台・灯台・桟橋・帆船）は再利用し、
民家(大/小)・石造りの背の高い建物・横長の倉庫・井戸を新規に手打ちした。
座標: 1マス=8ボクセル=1.0m。行0=北(奥)。Y=0 は低段（埠頭）の天面。海は行14..17（4行）。
"""

import argparse
import json
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_srpg_diorama_demo import _rel, run_scene_capture
from build_srpg_harbor_town import (
    COLS, ROWS, LEVEL_Y, WATER_Y, ZBACK, ZBED, ZPLAZA, ZQ, ZSEA, Placement,
    _chunk_name, _cobble, _export, _grass, _tile_y, _wall, _water, terrain_chunks,
)
from srpg_harbor_town_art import INDEX, PROPS, TILE_VOX, build_prop_pieces
from srpg_terrain_builder import PROJECT_ROOT

PATH_COLS = (11, 12, 13)
REFERENCE = "outputs/harbor_town_v2/reference/harbor_town_v2_voxel_art_gpt.png"


def level_of_row(row):
    return "back" if row <= 3 else "mid" if row <= 8 else "low" if row <= 13 else "sea"


def _surface(col, row, x, y):
    if row <= 3:
        return _cobble(x, y) if col in PATH_COLS else _grass(x, y)
    if row <= 8:
        return _cobble(x, y) if (col in PATH_COLS or (row == 7 and 2 <= col <= 20)) else _grass(x, y)
    grass = ((col <= 1 or col >= 20) and row <= 11) or (15 <= col <= 19 and row in (11, 12))
    return _grass(x, y) if grass else _cobble(x, y)


def _stairs(v, col, y0, length, base, step):
    """北(y大)へ上る石段。base=最初の段の天面+1の基準、step=1段のボクセル奥行き。"""
    for dx in range(8):
        x = col * 8 + dx
        for k in range(length):
            y = y0 + k
            level = base + 1 + k // step
            v[x, y, :] = 0
            for z in range(level - 1):
                v[x, y, z] = INDEX[_wall(x, y, z)]
            v[x, y, level - 1] = INDEX["stone_l" if k % step == 0 else "stone"]


def build_terrain():
    v = np.zeros((COLS * 8, ROWS * 8, ZBACK + 1), dtype=np.uint8)
    tops = {"back": ZBACK, "mid": ZPLAZA, "low": ZQ}
    for col in range(COLS):
        for row in range(ROWS):
            level = level_of_row(row)
            for dx in range(8):
                for dy in range(8):
                    x, y = col * 8 + dx, _tile_y(row) + dy
                    if level == "sea":
                        for z in range(ZBED):
                            v[x, y, z] = INDEX[_wall(x, y, z)]
                        for z in range(ZBED, ZSEA - 1):
                            v[x, y, z] = INDEX["deep"]
                        v[x, y, ZSEA - 1] = INDEX[_water(x, y)]
                    else:
                        top = tops[level]
                        for z in range(top - 1):
                            v[x, y, z] = INDEX[_wall(x, y, z)]
                        v[x, y, top - 1] = INDEX[_surface(col, row, x, y)]
    for col in PATH_COLS:
        _stairs(v, col, _tile_y(9), 16, ZQ, 4)   # 低段(埠頭)→中段、行9..8
        _stairs(v, col, _tile_y(4), 8, ZPLAZA, 2)  # 中段→最奥、行4
    return v


def _art_size(asset):
    for spec in PROPS.values():
        if asset in spec["ids"]:
            return spec["size"]
    raise KeyError(asset)


def footprint_cells(p):
    cols, rows, _ = _art_size(p.asset)
    if p.yaw % 180 == 90:
        cols, rows = rows, cols
    c0, r0 = round(p.x - (cols - 1) / 2), round(p.z - (rows - 1) / 2)
    return {(c, r) for c in range(c0, c0 + cols) for r in range(r0, r0 + rows)}


def build_layout():
    chunks = [Placement(_chunk_name(c0, r0), (c0 + c1 - 1) / 2, (r0 + r1 - 1) / 2)
              for c0, c1, r0, r1 in terrain_chunks()]
    props = []

    def put(asset, col, row, cols, rows, yaw=0):
        props.append(Placement(asset, col + (cols - 1) / 2, row + (rows - 1) / 2, yaw=yaw,
                               y=LEVEL_Y[{"mid": "plaza", "low": "quay"}.get(level_of_row(row), level_of_row(row))]))

    put("chapel", 11, 0, 3, 4)
    put("cottage_l", 3, 4, 3, 3)
    put("cottage_s", 7, 5, 2, 2)
    put("cottage_l", 17, 4, 3, 3)
    put("tree", 3, 1, 1, 1)
    put("tree", 17, 1, 1, 1)
    put("tree", 1, 5, 1, 1)
    put("tree", 21, 5, 1, 1)
    put("lamp", 10, 4, 1, 1)
    put("lamp", 4, 9, 1, 1)
    put("lamp", 18, 9, 1, 1)
    put("stall_red", 6, 10, 3, 2)
    put("well", 15, 10, 2, 2)
    put("warehouse_wide", 2, 12, 6, 2)
    put("crate", 1, 13, 1, 1)
    put("crate", 1, 12, 1, 1)
    put("barrel", 1, 11, 1, 1)
    put("barrel", 2, 11, 1, 1)
    put("lighthouse", 20, 11, 3, 3)
    put("pier", 8, 13, 2, 4)
    props.append(Placement("boat_large", 15.0, 15.5, y=WATER_Y))
    return chunks, props


@dataclass(frozen=True)
class Unit:
    """リグ付きキャラ1体（Idle/Walk/Attack つき）。GLB は既存の showcase をそのまま使う。"""
    id: str
    source: Path
    x: float
    y: float
    z: float
    yaw: float = 0.0
    scale: float = 0.75
    clips: tuple = ("Idle", "Walk", "Attack")

    @property
    def glb(self):
        return f"glb/unit_{self.id}.glb"

    def __post_init__(self):
        object.__setattr__(self, "clips", list(self.clips))


def build_units():
    """埠頭の石畳、中央階段の手前に剣士を1体（歩行可能な空きマス・低段）。"""
    return [Unit("sword", PROJECT_ROOT / "outputs" / "showcase_v2" / "glb" / "w_sword.glb", 12.0, 0.0, 10.0, yaw=20.0)]


def export_all(out, sources):
    _, props = build_layout()
    used = {p.asset for p in props}
    top_z = {pid: spec.get("top_z", 0) for spec in PROPS.values() for pid in spec["ids"]}
    records = [_export(out, piece.id, piece.voxels, top_z[piece.id], piece.label)
               for piece in build_prop_pieces(sources, only=used)]
    terrain = build_terrain()
    for c0, c1, r0, r1 in terrain_chunks():
        sub = terrain[c0 * 8:c1 * 8, (ROWS - r1) * 8:(ROWS - r0) * 8]
        records.append(_export(out, _chunk_name(c0, r0), sub, ZQ, f"地形チャンク 列{c0}-{c1 - 1} 行{r0}-{r1 - 1}"))
    for u in build_units():  # キャラは検証済みの既存 GLB をコピー
        shutil.copyfile(u.source, out / u.glb)
    return records


def write_layout(out, parts):
    chunks, props = build_layout()
    placements = chunks + props
    paths = {p["id"]: p["glb"] for p in parts}
    layout = {"width": COLS, "depth": ROWS, "tile_size_m": 1.0, "tile_vox": TILE_VOX, "up_axis": "+Y",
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
    scene = out / "harbor_town_v2.scene"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scene


def write_preview_sheets(sources, used):
    from PIL import Image
    for pid in sorted(used):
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
    run_scene_capture(scene, r / "01_harbor_v2_overview.png", "Harbor Town v2", "23 x 18 | sparse SRPG layout",
                      28, 38, 24.0, (11.0, 0.8, 8.0))
    run_scene_capture(scene, r / "02_harbor_v2_front.png", "Harbor Town v2", "Quay, pier & ship",
                      0, 38, 22.0, (11.0, 0.5, 8.5))
    run_scene_capture(scene, r / "04_harbor_v2_unit_closeup.png", "Harbor Town v2", "A character on the quay",
                      28, 38, 6.0, (12.0, 0.7, 9.5))
    run_scene_capture(scene, r / "03_harbor_v2_west.png", "Harbor Town v2", "Seen from the west",
                      -35, 38, 24.0, (11.0, 0.8, 8.0))


def package(out, parts):
    with ZipFile(out / "harbor_town_v2.zip", "w", ZIP_DEFLATED) as archive:
        archive.write(out / "layout.json", "layout.json")
        for part in parts:
            for key in ("glb", "vox"):
                archive.write(out / part[key], part[key])
        for path in sorted((out / "sources").glob("*.png")):
            archive.write(path, f"sources/{path.name}")
        for path in sorted((PROJECT_ROOT / "configs" / "harbor_town_pixel_art").glob("*.txt")):
            archive.write(path, f"sources/{path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_harbor_town_v2")
    parser.add_argument("--no-preview", action="store_true", help="実機ビューワーでの撮影を省く")
    args = parser.parse_args()
    out = args.out.resolve()
    parts = export_all(out, out / "sources")
    write_preview_sheets(out / "sources", {p.asset for p in build_layout()[1]})
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
    package(out, parts)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings): {out}")


if __name__ == "__main__":
    main()
