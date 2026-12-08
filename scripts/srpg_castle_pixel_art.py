"""手打ちドット絵（configs/castle_pixel_art/*.txt）から城内パーツを作る。

流れ: テキストの元絵 -> 1px PNG（正面/側面/上面）-> PNGを読み直して Visual Hull 化 -> Piece
"""

from pathlib import Path
from typing import List, Optional

try:
    from pixel_prop_voxelizer import (
        parse_prop_text, read_png_indices, rows_to_indices, voxelize_views, write_png_indices,
    )
    from srpg_castle_interior_assets import COLORS, INDEX, PALETTE, Piece
except ImportError:  # unittest が scripts.* パッケージとして読み込む場合
    from scripts.pixel_prop_voxelizer import (
        parse_prop_text, read_png_indices, rows_to_indices, voxelize_views, write_png_indices,
    )
    from scripts.srpg_castle_interior_assets import COLORS, INDEX, PALETTE, Piece

ART_DIR = Path(__file__).resolve().parent.parent / "configs" / "castle_pixel_art"

# 元絵の1文字 = パレット色。"." は透明。
LEGEND_NAMES = {
    "b": "base", "j": "joint", "s": "slab", "S": "slab_light", "d": "slab_dark",
    "l": "limestone", "c": "cut", "i": "ivory", "I": "ivory_light",
    "u": "blue", "U": "blue_light", "t": "timber", "o": "oak", "O": "oak_light",
    "r": "red", "R": "red_light", "D": "red_dark", "g": "gold", "G": "gold_light",
    "n": "linen", "k": "ink", "e": "iron", "v": "green", "f": "flame", "m": "ember",
}
assert set(LEGEND_NAMES.values()) == set(COLORS), "凡例がパレット全色と対応していません"
LEGEND = {char: INDEX[name] for char, name in LEGEND_NAMES.items()}

PIECES = {
    "throne": ("玉座", False),
    "standard": ("王家の旗", False),
    "brazier": ("かがり火台", False),
    "barrel": ("木樽", False),
    "bookshelf": ("書庫の本棚", False),
    "stone_floor": ("石敷き", True),
    "marble_floor": ("明色の大理石", True),
    "slate_floor": ("暗色の石板", True),
    "wood_floor": ("板張り", True),
}
ART_IDS = tuple(PIECES)
VIEW_NAMES = ("front", "side", "top")


def load_art(art_id: str) -> dict:
    return parse_prop_text((ART_DIR / f"{art_id}.txt").read_text(encoding="utf-8"))


def build_pixel_piece(art_id: str, png_dir: Optional[Path] = None) -> Piece:
    art = load_art(art_id)
    views = {name: rows_to_indices(art[name], LEGEND) for name in VIEW_NAMES if name in art}
    if png_dir is not None:  # PNGを元絵の正本として書き出し、読み直して使う
        for name, indices in views.items():
            path = Path(png_dir) / f"{art_id}_{name}.png"
            write_png_indices(indices, PALETTE, path)
            views[name] = read_png_indices(path, PALETTE)
    depth = {LEGEND[char]: span for char, span in art.get("depth", {}).items()}
    try:
        voxels = voxelize_views(views["front"], views["side"], views.get("top"), depth)
    except ValueError as exc:
        raise ValueError(f"{art_id}: {exc}") from exc
    label, is_floor = PIECES[art_id]
    return Piece(art_id, label, voxels, floor=is_floor)


def build_pixel_pieces(png_dir: Optional[Path] = None) -> List[Piece]:
    return [build_pixel_piece(art_id, png_dir) for art_id in ART_IDS]
