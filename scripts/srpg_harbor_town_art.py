"""港町: GPT 生成の参考画像（outputs/harbor_town/reference）から Claude が手打ちした 4面図 → ボクセル。

流れ: configs/harbor_town_pixel_art/*.txt（正面・側面・上面の手打ちドット絵）
      -> 1px PNG（正本）-> 読み直して Visual Hull 化 -> Piece。1マス = 8ボクセル。
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

try:
    from pixel_prop_voxelizer import (
        parse_prop_text, read_png_indices, rows_to_indices, voxelize_views, write_png_indices,
    )
except ImportError:  # unittest が scripts.* パッケージとして読み込む場合
    from scripts.pixel_prop_voxelizer import (
        parse_prop_text, read_png_indices, rows_to_indices, voxelize_views, write_png_indices,
    )

TILE_VOX = 8
ART_DIR = Path(__file__).resolve().parent.parent / "configs" / "harbor_town_pixel_art"

# 凡例の1文字 = パレット色。"." は透明。
COLORS = {
    "cream": (233, 214, 176), "cream_d": (206, 184, 144),
    "timber": (112, 70, 48), "door": (82, 52, 38), "glass": (62, 56, 72), "lit": (255, 214, 100),
    "roof_red": (170, 66, 52), "roof_red_l": (200, 94, 62),
    "roof_teal": (46, 128, 138), "roof_teal_l": (72, 160, 162),
    "stone": (150, 152, 158), "stone_l": (184, 184, 186), "stone_d": (112, 114, 122),
    "wood": (160, 108, 64), "wood_l": (192, 142, 88),
    "foam": (240, 246, 250), "water": (52, 150, 190), "water_l": (92, 192, 216), "deep": (34, 108, 156),
    "water_fx": (150, 215, 235),
    "grass": (112, 172, 60), "grass_d": (76, 132, 50), "leaf": (92, 158, 52), "trunk": (100, 66, 44),
    "sail": (238, 226, 196), "sail_w": (250, 248, 240),
    "blue": (60, 100, 190), "blue_l": (110, 150, 220),
    "awn_red": (200, 60, 56), "awn_white": (244, 240, 232),
    "orange": (240, 150, 50), "green_p": (110, 180, 70),
    "iron": (50, 46, 58), "gold": (255, 208, 120),
    "slate": (88, 96, 116), "slate_l": (118, 126, 144),
    # --- 木の品質基準用: 葉4階調・幹3階調
    "leaf_d": (52, 104, 52), "leaf_lt": (128, 188, 70), "leaf_h": (180, 220, 104),
    "trunk_d": (66, 42, 34), "trunk_lt": (132, 90, 60),
}
PALETTE = list(COLORS.values())
INDEX = {name: i for i, name in enumerate(COLORS, 1)}
LEGEND_NAMES = {
    "c": "cream", "C": "cream_d", "t": "timber", "T": "door", "w": "glass", "y": "lit",
    "r": "roof_red", "R": "roof_red_l", "a": "roof_teal", "A": "roof_teal_l",
    "s": "stone", "S": "stone_l", "d": "stone_d", "o": "wood", "O": "wood_l",
    "f": "foam", "q": "water", "Q": "water_l", "z": "deep", "j": "water_fx",
    "g": "grass", "G": "grass_d", "l": "leaf", "k": "trunk",
    "n": "sail", "N": "sail_w", "u": "blue", "U": "blue_l", "e": "awn_red", "E": "awn_white",
    "p": "orange", "P": "green_p", "i": "iron", "h": "gold",
    "x": "slate", "X": "slate_l",
    "m": "leaf_d", "M": "leaf_lt", "H": "leaf_h", "b": "trunk_d", "B": "trunk_lt",
}
assert set(LEGEND_NAMES.values()) == set(COLORS), "凡例がパレット全色と対応していません"
LEGEND = {ch: INDEX[name] for ch, name in LEGEND_NAMES.items()}

ROOF_TEAL = {"r": "a", "R": "A"}
# art_id -> size=(cols, rows, height_vox), ids=書き出すパーツ（variants は文字置換）, label,
# top_z=Y=0 に合わせるボクセル高さ（省略時 0=底面。桟橋は甲板の天面）
PROPS: Dict[str, dict] = {
    "house": {"label": "木組みの民家", "size": (4, 3, 31), "ids": ["house_red", "house_teal"],
              "variants": {"house_teal": ROOF_TEAL}},
    "house_tall": {"label": "背の高い3階建て", "size": (4, 3, 45), "ids": ["house_tall_red", "house_tall_teal"],
                   "variants": {"house_tall_teal": ROOF_TEAL}},
    "tavern": {"label": "酒場", "size": (5, 3, 31), "ids": ["tavern"]},
    "guildhall": {"label": "商館", "size": (5, 4, 35), "ids": ["guildhall"]},
    "warehouse": {"label": "倉庫", "size": (4, 3, 26), "ids": ["warehouse"]},
    "lighthouse": {"label": "灯台", "size": (3, 3, 56), "ids": ["lighthouse"]},
    "stall": {"label": "市場の屋台", "size": (3, 2, 18), "ids": ["stall_red", "stall_blue"],
              "variants": {"stall_blue": {"e": "u"}}},
    "crane": {"label": "木製クレーン", "size": (3, 2, 32), "ids": ["crane"]},
    "boat_large": {"label": "小型帆船", "size": (3, 4, 36), "ids": ["boat_large"]},
    "boat_small": {"label": "漁船", "size": (3, 3, 26), "ids": ["boat_small"]},
    "pier": {"label": "木の桟橋", "size": (2, 4, 8), "ids": ["pier"], "top_z": 8},
    "fountain": {"label": "噴水", "size": (3, 3, 12), "ids": ["fountain"]},
    "tree": {"label": "街路樹", "size": (1, 1, 16), "ids": ["tree"]},
    "lamp": {"label": "街灯", "size": (1, 1, 14), "ids": ["lamp"]},
    "crate": {"label": "木箱", "size": (1, 1, 5), "ids": ["crate"]},
    "barrel": {"label": "樽", "size": (1, 1, 6), "ids": ["barrel"]},
    "flag": {"label": "青い旗", "size": (1, 1, 18), "ids": ["flag"]},
    # --- 港町 v2（疎な構成）で追加
    "cottage_l": {"label": "赤茶屋根の民家（大）", "size": (3, 3, 27), "ids": ["cottage_l"]},
    "cottage_s": {"label": "赤茶屋根の民家（小）", "size": (2, 2, 18), "ids": ["cottage_s"]},
    "chapel": {"label": "石造りの背の高い建物", "size": (3, 4, 30), "ids": ["chapel"]},
    "warehouse_wide": {"label": "横長の倉庫", "size": (6, 2, 20), "ids": ["warehouse_wide"]},
    "well": {"label": "石の井戸", "size": (2, 2, 14), "ids": ["well"]},
}
VIEW_NAMES = ("front", "side", "top")


@dataclass
class Piece:
    id: str
    label: str
    voxels: np.ndarray


def load_art(art_id: str) -> dict:
    return parse_prop_text((ART_DIR / f"{art_id}.txt").read_text(encoding="utf-8"))


def _swap(rows: List[str], mapping: Dict[str, str]) -> List[str]:
    return ["".join(mapping.get(ch, ch) for ch in row) for row in rows]


def build_prop_pieces(png_dir: Optional[Path] = None, only: Optional[set] = None) -> List[Piece]:
    """only を渡すと、そのパーツ id だけを作る（シーンで使うものだけ書き出したいとき）。"""
    pieces = []
    for art_id, spec in PROPS.items():
        if only is not None and not (set(spec["ids"]) & only):
            continue
        art = load_art(art_id)
        for piece_id in spec["ids"]:
            if only is not None and piece_id not in only:
                continue
            mapping = spec.get("variants", {}).get(piece_id, {})
            views = {}
            for name in VIEW_NAMES:
                if name in art:
                    views[name] = rows_to_indices(_swap(art[name], mapping), LEGEND)
            if png_dir is not None:  # PNG を元絵の正本として書き出し、読み直して使う
                for name, indices in views.items():
                    path = Path(png_dir) / f"{piece_id}_{name}.png"
                    write_png_indices(indices, PALETTE, path)
                    views[name] = read_png_indices(path, PALETTE)
            depth = {LEGEND[c]: span for c, span in art.get("depth", {}).items()}
            try:
                voxels = voxelize_views(views["front"], views["side"], views.get("top"), depth)
            except ValueError as exc:
                raise ValueError(f"{piece_id}: {exc}") from exc
            pieces.append(Piece(piece_id, spec["label"], voxels))
    return pieces
