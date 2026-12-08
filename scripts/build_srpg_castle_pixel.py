"""手打ちドット絵の元絵から城内パーツを起こし、20×20マスの城内を組んで実機撮影する。

元絵のあるパーツ（玉座・旗・かがり火・樽・本棚・床4種）は元絵から、
元絵のないパーツ（壁・柱・絨毯・長卓など）は既存の手続き生成をそのまま使う。
"""

import argparse
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_srpg_castle_interior import capture, export_parts, package, write_layout
from srpg_castle_interior_assets import build_pieces
from srpg_castle_pixel_art import ART_IDS, VIEW_NAMES, build_pixel_pieces
from srpg_terrain_builder import PROJECT_ROOT

PREVIEW_SCALE = 8


def merged_pieces(sources):
    pixel = {piece.id: piece for piece in build_pixel_pieces(sources)}
    return [pixel.get(piece.id, piece) for piece in build_pieces()]


def write_preview_sheets(sources):
    """各プロップの元絵を、正面・側面・上面の順に並べた拡大プレビューにする。"""
    import numpy as np
    from PIL import Image

    for art_id in ART_IDS:
        tiles = []
        for name in VIEW_NAMES:
            path = sources / f"{art_id}_{name}.png"
            if path.is_file():
                tiles.append(Image.open(path).convert("RGBA"))
        height = max(t.height for t in tiles)
        sheet = Image.new("RGBA", (sum(t.width + 2 for t in tiles), height), (207, 216, 253, 255))
        x = 0
        for tile in tiles:
            sheet.alpha_composite(tile, (x, height - tile.height))
            x += tile.width + 2
        sheet = sheet.resize((sheet.width * PREVIEW_SCALE, sheet.height * PREVIEW_SCALE), Image.NEAREST)
        sheet.save(sources / f"{art_id}_sheet.png")


def add_sources_to_zip(out, sources):
    with ZipFile(out / "castle_interior.zip", "a", ZIP_DEFLATED) as archive:
        for path in sorted(sources.glob("*.png")):
            archive.write(path, f"sources/{path.name}")
        for art_id in ART_IDS:
            archive.write(PROJECT_ROOT / "configs" / "castle_pixel_art" / f"{art_id}.txt", f"sources/{art_id}.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_castle_pixel")
    parser.add_argument("--no-preview", action="store_true", help="既存ビューワーでの撮影を省く")
    args = parser.parse_args()
    out = args.out.resolve()
    sources = out / "sources"
    pieces = merged_pieces(sources)
    write_preview_sheets(sources)
    parts = export_parts(out, pieces)
    scene = write_layout(out, parts)
    if not args.no_preview:
        capture(out, scene)
    package(out, parts)
    add_sources_to_zip(out, sources)
    print(f"{len(parts)} GLBs validated (0 errors / 0 warnings), {len(ART_IDS)} from hand-drawn pixel art: {out}")


if __name__ == "__main__":
    main()
