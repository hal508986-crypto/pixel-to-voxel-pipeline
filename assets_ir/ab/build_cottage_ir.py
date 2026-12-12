"""cottage_s（港町 v3 の小屋）の IR を生成する。座標: IR X=幅（中心0）、Y=高さ、Z=奥行き（手前が +Z）。

寸法はすべて params 経由。窓・扉のような繰り返し部品は IR にマクロが無いため、このスクリプトで展開する。
実行: python assets_ir/ab/build_cottage_ir.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from voxel_ir.dsl import box, document, prism  # noqa: E402

P = {  # 既定値は scripts/build_srpg_harbor_town_v3.py の cottage_s と同じ
    "width": (48, 24, 96), "depth": (48, 24, 96), "wall_h": (24, 12, 48), "pitch": (0.9, 0.4, 1.4),
    "roof_t": (3, 2, 5), "overhang": (3, 1, 5), "plinth_h": (4, 2, 8),
}
params = {k: {"type": "number", "default": d, "min": lo, "max": hi, "explorable": True} for k, (d, lo, hi) in P.items()}
params["door_w"] = {"type": "number", "default": 8, "min": 4, "max": 14}
params["door_h"] = {"type": "number", "default": 15, "min": 8, "max": 24}

palette = {  # build_srpg_harbor_town_v3 の cottage 配色（港町パレットの RGB と同値。比較時に値で照合）
    "plaster": "#EBDDBB", "plaster_d": "#C9B992", "timber": "#6B4A2E", "door": "#8A5A32", "glass": "#7FA8C8",
    "lit": "#FFD870", "stone": "#8D8F94", "stone_l": "#B0B2B6", "stone_d": "#686A70", "roof": "#B5472F",
    "roof_l": "#D3694B", "iron": "#3A3C42",
}
try:  # 港町パレットから実 RGB を取得して一致させる（無ければ上記の近似値）
    sys.path.insert(0, str(ROOT / "scripts"))
    from srpg_harbor_town_art import COLORS
    m = {"plaster": "cream", "plaster_d": "cream_d", "timber": "timber", "door": "door", "glass": "glass", "lit": "lit",
         "stone": "stone", "stone_l": "stone_l", "stone_d": "stone_d", "roof": "roof_red", "roof_l": "roof_red_l",
         "iron": "iron"}
    palette = {k: "#%02X%02X%02X" % tuple(COLORS[v]) for k, v in m.items()}
except Exception:  # noqa: BLE001
    pass

HW = "(depth / 2)"                       # 屋根の半奥行き
U = lambda z: f"(wall_h + 1 + pitch * ({HW} - abs({z})))"   # 屋根上面の高さ（z は奥行き座標）
nodes = []
# 壁（切妻の妻壁まで含む五角形断面を棟方向 x に押し出し）
wz = f"({HW} - overhang)"
nodes.append(prism("walls", "plaster", "x", "width - 2 * overhang", [
    ["0", wz], ["0", f"-{wz}"], [f"max(wall_h, {U('-' + wz)} - roof_t)", f"-{wz}"],
    [f"max(wall_h, {U('0')} - roof_t)", "0"], [f"max(wall_h, {U(wz)} - roof_t)", wz]], order=0))
# 屋根（厚み roof_t の山形の板）
nodes.append(prism("roof", "roof", "x", "width", [
    ["wall_h + 1", HW], [U("0"), "0"], ["wall_h + 1", f"-{HW}"],
    ["wall_h + 1 - roof_t", f"-{HW}"], [f"{U('0')} - roof_t", "0"], ["wall_h + 1 - roof_t", HW]], order=1))
# 石の基礎（外面の色）
nodes.append(box("plinth", "stone", ["width - 2 * overhang", "plinth_h", "depth - 2 * overhang"],
                 [0, "plinth_h / 2", 0], order=2, paint_only=True))
# 煙突
cz, cx = 0.5, "width * 0.68 - width / 2 + 0.5"   # 元コード: chim_x = int(width * 0.68)
top = "(wall_h + pitch * (depth / 2 - 0.5) + 7)"     # 元コード: chim_top = wall_h + ridge_rise + 7
nodes += [
    box("chimney", "stone", [7, f"{top} - wall_h", 7], [cx, f"(wall_h + {top}) / 2", cz], order=3),
    box("chimney_shade", "stone_d", [3, f"{top} - wall_h", 7], [f"{cx} + 2", f"(wall_h + {top}) / 2", cz], order=4, paint_only=True),
    box("chimney_cap", "stone_l", [9, 1, 9], [cx, f"{top} + 0.5", cz], order=5),
    box("chimney_iron", "iron", [3, 1, 3], [cx, f"{top} + 0.5", cz], order=6),
]
Zf = "depth / 2 - overhang - 0.5"   # 正面の壁面セルの中心 z
# 扉（前面）: 板目は 3 枚ごとの縦帯
nodes += [
    box("door", "door", ["door_w", "door_h", 1], [0, "door_h / 2", Zf], order=10, paint_only=True),
    box("door_plank", "timber", [1, "door_h", 1], ["-door_w / 2 + 0.5", "door_h / 2", Zf], order=11, paint_only=True,
        modifiers=[{"type": "array", "mode": "linear", "count": 3, "step": [3, 0, 0]}]),
    box("door_post", "timber", [2, "door_h + 2", 1], ["-door_w / 2 - 1", "(door_h + 2) / 2", f"{Zf} + 1"], order=12,
        modifiers=[{"type": "mirror", "axes": ["x"]}]),
    box("door_head", "timber", ["door_w + 4", 2, 1], [0, "door_h + 1", f"{Zf} + 1"], order=13),
    box("step_lo", "stone", ["door_w + 6", 1, 2], [0, 0.5, f"{Zf} + 1.5"], order=14),
    box("step_hi", "stone_l", ["door_w + 6", 1, 2], [0, 1.5, f"{Zf} + 1.5"], order=15),
]


def window(i, face, uc, zc, lit):
    """窓: 面 face(front/left)、面に沿った中心位置 uc（セル座標、幅中心 24）、中心高さ zc。"""
    w, h = 8, 10
    mat = "lit" if lit else "glass"
    if face == "front":
        pos = lambda u, y, d: [u - 24, y, f"{Zf} + {d}"]
        sx, sz = (lambda a, b: [a, b, 1]), None
    else:  # left: 面は x = -(width/2 - overhang) 側
        Xl = "-(width / 2 - overhang) + 0.5"
        pos = lambda u, y, d: [f"{Xl} - {d}", y, 24 - u]
        sx = lambda a, b: [1, b, a]
    o = 30 + i * 10
    n = []
    n.append(box(f"w{i}_pane", mat, sx(w, h), pos(uc, zc, 0), order=o, paint_only=True))
    n.append(box(f"w{i}_mull_v", "timber", sx(1, h), pos(uc + 0.5, zc, 0), order=o + 1, paint_only=True))
    n.append(box(f"w{i}_mull_h", "timber", sx(w, 1), pos(uc, zc + 0.5, 0), order=o + 2, paint_only=True))
    n.append(box(f"w{i}_frame_t", "timber", sx(w, 1), pos(uc, zc + h / 2 - 0.5, 1), order=o + 3))
    n.append(box(f"w{i}_frame_b", "timber", sx(w, 1), pos(uc, zc - h / 2 + 0.5, 1), order=o + 4))
    n.append(box(f"w{i}_frame_l", "timber", sx(1, h), pos(uc - w / 2 + 0.5, zc, 1), order=o + 5))
    n.append(box(f"w{i}_frame_r", "timber", sx(1, h), pos(uc + w / 2 - 0.5, zc, 1), order=o + 6))
    n.append(box(f"w{i}_sill", "stone_l", sx(w + 2, 1), pos(uc, zc - h / 2 - 0.5, 1), order=o + 7))
    return n


for i, (face, uc, zc, lit) in enumerate([("front", 11, 15, True), ("front", 37, 15, False), ("left", 24, 15, False)]):
    nodes += window(i, face, uc, zc, lit)

doc = document("cottage_s", nodes, palette, [80, 72, 80], params=params, density_tier=24,
               description="A/B 対象: 港町 v3 cottage_s の躯体（壁・屋根・扉・窓・煙突）。壁の石積み・木組み・漆喰むらの"
                           "ボクセル単位テクスチャは IR では再現しない。")
out = Path(__file__).with_name("cottage_s.ir.json")
out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", out, len(nodes), "nodes")
