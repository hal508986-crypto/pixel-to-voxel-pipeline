"""procedural_slime.build_slime の IR 版（本体: sweep ＋ 4 つの裾ブロブ ／ 顔: 汎用 front_decal op）。

座標: IR X=幅（中心0）、Y=高さ、Z=奥行き（手前 +Z）。元コードの数値場（半径プロファイル・中心の寄り）を
sweep の経路点として宣言し、顔のドット絵は op の引数（ビットマップ）として宣言する。
出力: slime_blue_body.ir.json（純 IR: 形状のみ）、slime_blue_hybrid.ir.json（形状 + 顔デカール）
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from procedural_slime import PALETTE  # noqa: E402
from voxel_ir.dsl import document  # noqa: E402

HEIGHTS = (0, 3, 7, 12, 18, 24, 28, 31, 33, 35, 37, 39, 41.3)
RADII = (16.8, 19.6, 19.1, 18.2, 16.9, 15.0, 12.7, 9.1, 5.7, 4.4, 4.7, 3.7, 0.0)
CX = ((0, 12, 24, 33, 36, 41.3), (23.7, 23.7, 24.0, 25.0, 26.8, 31.8))
CY = ((0, 20, 32, 41.3), (24.1, 24.3, 25.7, 24.7))
SQUASH = 0.89
KNOTS = sorted(set(HEIGHTS) | set(CX[0]) | set(CY[0]))

path = []
for h in KNOTS:
    r = float(np.interp(h, HEIGHTS, RADII))
    cx = float(np.interp(h, *CX))
    cy = float(np.interp(h, *CY))
    path.append({"pos": [round(cx - 24, 3), h, round((24 - cy) / SQUASH, 3)], "radius": round(r, 3)})

body = {"id": "body", "kind": "primitive", "shape": "sweep", "path_3d": path, "material": "gel_blue",
        "transform": {"scale": [1, 1, SQUASH]}}
feet = []
for i, ((cx, cy, cz), (rx, ry, rz)) in enumerate([((10.8, 14.0, 2.8), (7.1, 5.8, 4.5)), ((35.5, 13.2, 2.2), (6.4, 6.0, 4.0)),
                                                   ((37.0, 30.4, 3.1), (6.8, 6.3, 5.2)), ((17.4, 35.5, 2.7), (7.6, 6.0, 4.2))]):
    feet.append({"id": f"blob{i}", "kind": "primitive", "shape": "ellipsoid", "radii": [rx, rz, ry], "material": "gel_blue",
                 "transform": {"translate": [round(cx - 24, 3), cz, round(24 - cy, 3)]}, "order": 1 + i})

EYE = [".WWWW.", "WWiiWW", "WiippW", "WiippW", "WWiiWW", ".WWWW."]
EYE[2] = "WiggpW"
decals = [{"id": "eye_l" if s < 0 else "eye_r", "kind": "custom_op", "op_id": "voxel_ops.surface.front_decal@1.0", "order": 10 + k,
           "args": {"rows": EYE, "legend": {"W": "eye_white", "i": "eye_iris", "p": "eye_pupil", "g": "eye_glint"},
                    "anchor": [s * 6.35, 25.4], "depth": 2}} for k, s in enumerate((-1, 1))]
decals.append({"id": "mouth", "kind": "custom_op", "op_id": "voxel_ops.surface.front_decal@1.0", "order": 20,
               "args": {"rows": ["m.......m", ".mmmmmmm.", "..mmmmm.."],
                        "legend": {"m": "mouth_inner"}, "anchor": [0, 19.6], "depth": 2}})

palette = {k: "#%02X%02X%02X" % v for k, v in PALETTE.items()}
for name, nodes in (("slime_blue_body", [body] + feet), ("slime_blue_hybrid", [body] + feet + decals)):
    doc = document(name, nodes, palette, [48, 48, 48], density_tier=48,
                   description="A/B 対象: procedural_slime.build_slime の形状（sweep+ブロブ）。hybrid は顔のドット絵を汎用 front_decal op で追加。"
                               "ゲルの陰影バンド・コア・気泡・反射は未再現。")
    out = Path(__file__).with_name(f"{name}.ir.json")
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", out.name, len(nodes), "nodes")
