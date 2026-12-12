"""草原 v2 の遮蔽物（木・林・背の高い草・茂み・岩）と橋・浅瀬のビルド・見本マップ・素体での見え方チェック。

    .\\.venv\\Scripts\\python.exe scripts\\build_srpg_cover_v2.py           # 上物 GLB + sidecar + 画像と指標（Windows・Froxel）
    python scripts/build_srpg_cover_v2.py --preview-only                 # 画像と指標だけ（Froxel・pygltflib 不要）

- 上物の生成: scripts/procedural_cover_props.py（橋・浅瀬は川のタイルなので procedural_water_tiles と
  build_srpg_water_v2.py の GLB 書き出しに入っている）
- 見え方チェック: 正式素体 voxel_base3h_ref の静止 A ポーズを 24 vox/m にして（scripts/base3h_unit_voxels.py）
  マスの真ん中に立たせ、簡易クォータービュー（南西の上から）で
  - 見えている割合: 素体だけを目印の色（マゼンタ）にして描き、何もない草原に立ったときのピクセル数との比
  - 色の離れ: 見えている素体の平均色と、そのまわり（輪郭の外 6 px）の平均色の ΔE（CIE76）と明度比
  を測る。素体はグレーのクレイなので、緑の服を着せた最悪の場合（草とほぼ同じ緑）も測る。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
import procedural_cover_props as P
import procedural_water_tiles as W
from base3h_unit_voxels import unit_voxels
from build_srpg_water_v2 import NEW_PAL, _lab, _new_tile, assemble, levels_layout, seam_all, walk_summary
from procedural_grass_tiles import luminance
from voxel_iso_preview import hstack, label, render_iso, vstack
from water_autotile import check, entry, resolve, walk_regions

T, S = W.T, W.S
UNIT_BASE = 200          # 素体の色番号（地形の番号と重ならない所）
FLAG = (255, 0, 255)
GREEN_OUTFIT = [(52, 86, 58), (66, 104, 66), (80, 120, 74), (94, 136, 82), (108, 150, 90), (122, 164, 98),
                (138, 178, 108), (44, 72, 50)]   # 草原 v2 とほぼ同じ緑（最悪の場合）


# ---------------------------------------------------------------------------
# 素体を置く
# ---------------------------------------------------------------------------
def unit_grid() -> Tuple[np.ndarray, Dict[int, Tuple[int, int, int]]]:
    g, pal = unit_voxels()
    out = np.where(g > 0, g.astype(np.int32) + UNIT_BASE, 0).astype(np.uint8)
    return out, {UNIT_BASE + i: c for i, c in pal.items()}


def put_unit(field: np.ndarray, tx: int, ty: int, z: int, unit: np.ndarray) -> np.ndarray:
    """マス (tx, ty) の真ん中、高さ z（足の裏）に素体を立たせる（顔は南）。"""
    ux, uy, uz = unit.shape
    x0, y0 = tx * T + (T - ux) // 2, ty * T + (T - uy) // 2
    need = z + uz
    out = field
    if need > field.shape[2]:
        out = np.zeros(field.shape[:2] + (need,), field.dtype)
        out[:, :, :field.shape[2]] = field
    else:
        out = field.copy()
    sl = (slice(x0, x0 + ux), slice(y0, y0 + uy), slice(z, z + uz))
    out[sl] = np.where(unit > 0, unit, out[sl])
    return out


def _flag_mask(img: Image.Image) -> np.ndarray:
    a = np.asarray(img).astype(int)
    return (a[..., 1] < 40) & (a[..., 0] > 100) & (a[..., 2] > 100)


def _ring(mask: np.ndarray, width: int = 6) -> np.ndarray:
    grow = mask.copy()
    for _ in range(width):
        g2 = grow.copy()
        g2[1:] |= grow[:-1]
        g2[:-1] |= grow[1:]
        g2[:, 1:] |= grow[:, :-1]
        g2[:, :-1] |= grow[:, 1:]
        grow = g2
    return grow & ~mask


def measure(field: np.ndarray, pal: Dict[int, Tuple[int, int, int]], unit_ids, scale: float = 6.0,
            outfit: List[Tuple[int, int, int]] | None = None) -> dict:
    """見えている割合の計算用に、目印の色で描いたマスクと、普通に描いた画像の色の離れを返す。"""
    flag_pal = dict(pal)
    for i in unit_ids:
        flag_pal[i] = FLAG
    mask = _flag_mask(render_iso(field, flag_pal, scale, outline=False))
    pal2 = dict(pal)
    if outfit:
        for j, i in enumerate(sorted(unit_ids)):
            pal2[i] = outfit[j % len(outfit)]
    img = render_iso(field, pal2, scale, outline=False)
    arr = np.asarray(img).astype(float)
    out = {"pixels": int(mask.sum())}
    if mask.sum():
        ring = _ring(mask) & ~_flag_mask(img)
        u, r = arr[mask].mean(axis=0), arr[ring].mean(axis=0)
        out["delta_e"] = round(float(np.linalg.norm(_lab(u) - _lab(r))), 1)
        lu, lr = luminance(u), luminance(r)
        out["lum_ratio"] = round(float((max(lu, lr) + 12) / (min(lu, lr) + 12)), 2)
    return out


SCENES = [
    # (名前, 3x3 のまわりの上物 {(dx, dy): id}, 真ん中のマスの種類)
    ("plain grass", {}, "grass"),
    ("tall grass", {(1, 1): "prop_tallgrass_v2"}, "grass"),
    ("tall grass all around", {(dx, dy): "prop_tallgrass_v2b" if (dx + dy) % 2 else "prop_tallgrass_v2"
                               for dx in range(3) for dy in range(3)}, "grass"),
    ("forest", {(1, 1): "prop_forest_v2"}, "grass"),
    ("forest all around", {(dx, dy): "prop_forest_v2b" if (dx + dy) % 2 else "prop_forest_v2"
                           for dx in range(3) for dy in range(3)}, "grass"),
    ("bush", {(1, 1): "prop_bush_v2"}, "grass"),
    ("small rocks", {(1, 1): "prop_rocks_small_v2"}, "grass"),
    ("tree in front (south)", {(1, 0): "prop_tree_broad_v2"}, "grass"),
    ("tree in front (south-west)", {(0, 0): "prop_tree_broad_v2"}, "grass"),
    ("pine in front (south)", {(1, 0): "prop_tree_pine_v2"}, "grass"),
    ("large rock in front (south)", {(1, 0): "prop_rock_large_v2"}, "grass"),
    ("tree behind (north)", {(1, 2): "prop_tree_broad_v2"}, "grass"),
    ("on a bridge", {}, "bridge"),
    ("in a ford", {}, "ford"),
]


def scene(props: Dict[Tuple[int, int], str], middle: str):
    """3x3 マスの草原（真ん中が川なら南北の川）と、素体を立たせる高さ。"""
    if middle == "grass":
        layout = [[("grass:" + "abc"[(x + 2 * y) % 3], 0) for x in range(3)] for y in range(3)]
        z = S
    else:
        land = np.ones((4, 4), int)
        rivers = {(1, ty): {"N", "S"} for ty in range(3)}
        layout = resolve(land, rivers, crossings={(1, 1): middle})
        z = S if middle == "bridge" else W.RIVER_Z + 2
    field = assemble(layout, _new_tile, fill=False)
    field = P.place_on(field, layout, props)
    return field, layout, z


def visibility(out_dir: Path) -> dict:
    unit, upal = unit_grid()
    pal = {**NEW_PAL, **upal}
    ids = list(upal)
    base_field, _, z = scene({}, "grass")
    alone = put_unit(np.zeros_like(base_field), 1, 1, z, unit)
    ref = measure(alone, pal, ids)["pixels"]
    rows, imgs, imgs_green = {}, [], []
    for name, props, middle in SCENES:
        f, _, z = scene(props, middle)
        f = put_unit(f, 1, 1, z, unit)
        m = measure(f, pal, ids)
        mg = measure(f, pal, ids, outfit=GREEN_OUTFIT)
        rows[name] = {"visible": round(m["pixels"] / ref, 3), "delta_e_clay": m.get("delta_e"),
                      "lum_ratio_clay": m.get("lum_ratio"), "delta_e_green_outfit": mg.get("delta_e"),
                      "lum_ratio_green_outfit": mg.get("lum_ratio")}
        r = rows[name]
        imgs.append(label(render_iso(f, pal, 4.2), f"{name}: {r['visible'] * 100:.0f}% visible, dE {r['delta_e_clay']}"))
        gpal = dict(pal)
        for j, i in enumerate(sorted(ids)):
            gpal[i] = GREEN_OUTFIT[j % len(GREEN_OUTFIT)]
        imgs_green.append(label(render_iso(f, gpal, 4.2), f"{name} (green outfit): dE {r['delta_e_green_outfit']}"))
    grid = lambda ims: vstack([hstack(ims[i:i + 5]) for i in range(0, len(ims), 5)])
    grid(imgs).save(out_dir / "cover_visibility.png")
    grid(imgs_green).save(out_dir / "cover_visibility_green_outfit.png")
    # 近景（素体と主な遮蔽物を 1 枚に）
    close = []
    for name in ("plain grass", "tall grass", "forest", "tree in front (south)", "on a bridge"):
        props, middle = next((p, m) for n, p, m in SCENES if n == name)
        f, _, z = scene(props, middle)
        close.append(label(render_iso(put_unit(f, 1, 1, z, unit), pal, 7), name))
    hstack(close).save(out_dir / "cover_visibility_closeup.png")
    return {"reference_pixels": ref, "scenes": rows}


# ---------------------------------------------------------------------------
# 見本マップ・一覧
# ---------------------------------------------------------------------------
def grassland_layout():
    """10x7 マスの草原に南北の川。橋と浅瀬で東西がつながる（遮蔽物を置く見本）。"""
    land = np.ones((11, 8), int)
    rivers = {(5, ty): {"N", "S"} for ty in range(7)}      # 地図の端で開いた辺は外へ流れ出る
    layout = resolve(land, rivers, seed=5, crossings={(5, 2): "ford", (5, 5): "bridge"})
    return layout


def tiles_sheet(out_dir: Path) -> None:
    ims = []
    base = _new_tile("grass:a", 0)
    for pid, fn in P.PROP_BUILDERS.items():
        p = fn()
        f = np.zeros((T, T, S + p.shape[2]), np.uint8)
        f[:, :, :base.shape[2]] = base
        f[:, :, S:] = np.where(p > 0, p, f[:, :, S:])
        ims.append(label(render_iso(f, NEW_PAL, 6), pid))
    b = W.tile_builders()
    for aid in ("river_bridge_v2_r0", "river_bridge_v2_r90", "river_ford_v2_r0", "river_h1_bridge_v2_r0",
                "river_h1_ford_v2_r90"):
        ims.append(label(render_iso(b[aid](), NEW_PAL, 6), aid))
    vstack([hstack(ims[i:i + 5]) for i in range(0, len(ims), 5)]).save(out_dir / "cover_tiles.png")


def maps(out_dir: Path) -> dict:
    out = {}
    lay = grassland_layout()
    assert not check(lay)
    props = P.place_cover(lay, seed=4)
    field = P.place_on(assemble(lay, _new_tile), lay, props)
    out["grassland"] = {"props": len(props), "seam_all": round(seam_all(assemble(lay, _new_tile), NEW_PAL), 3),
                        "walk_regions_terrain": len(set(walk_regions(lay).values())),
                        "walk_regions_with_props": len(set(P.walk_regions_props(lay, props).values())),
                        "kinds": sorted({v for v in props.values()})}
    render_iso(field, NEW_PAL, 3.2).save(out_dir / "cover_grassland_map.png")
    lay = levels_layout()
    props = P.place_cover(lay, seed=2, forest=0.15, trees=0.08, tall=0.15, bush=0.06, rocks=0.06)
    field = P.place_on(assemble(lay, _new_tile), lay, props)
    out["levels"] = {"props": len(props), "walk": walk_summary(lay),
                     "walk_regions_with_props": len(set(P.walk_regions_props(lay, props).values()))}
    render_iso(field, NEW_PAL, 2.8).save(out_dir / "cover_levels_map.png")
    return out


def prop_metrics() -> dict:
    from procedural_grass_tiles import estimate_greedy_triangles
    out = {}
    for pid, fn in P.PROP_BUILDERS.items():
        g = fn()
        occ = np.argwhere(g > 0)
        out[pid] = {"voxels": int(len(occ)), "height_m": round((occ[:, 2].max() + 1) / T, 2),
                    "footprint_vox": [int(occ[:, 0].min()), int(occ[:, 0].max()), int(occ[:, 1].min()),
                                      int(occ[:, 1].max())],
                    "triangles_est": int(estimate_greedy_triangles(g)), **P.PROP_GAMEPLAY[pid]}
    return out


# ---------------------------------------------------------------------------
# GLB（Windows・Froxel）・sidecar
# ---------------------------------------------------------------------------
def grass_sidecar(asset_id: str) -> dict:
    return {"schema_version": 1, "asset_id": asset_id, "material_class": "grass", "voxel_density": 24,
            "parameters": {"grass": {"palette": [list(W.WATER_V2_COLORS[n]) for n in P.GRASS]}},
            "surface_bindings": [{"mesh": 0, "primitive": 0, "semantic": "grass"}], "anchors": [], "events": []}


def write_sidecars() -> None:
    for aid in P.GRASS_ENVFX_PROPS:
        data = grass_sidecar(aid)
        try:
            from envfx_schema import validate_envfx_sidecar
            validate_envfx_sidecar(data)
        except ImportError:
            pass
        path = PROJECT_ROOT / "configs" / "envfx" / f"{aid}.envfx.json"
        path.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")


def build_glbs(out_dir: Path) -> list:
    from srpg_terrain_builder import export_static_voxel_glb
    pal = list(W.PALETTE) + [(0, 0, 0)] * (255 - len(W.PALETTE))
    items = []
    for aid, fn in P.PROP_BUILDERS.items():
        g = fn()
        deep = export_static_voxel_glb(g, pal, out_dir / "vox" / f"{aid}.vox", out_dir / "glb" / f"{aid}.glb",
                                       tile_vox=T, top_z_vox=0.0, center_vox_xy=(T / 2, T / 2), ao_strength=0.24)
        item = {"id": aid, "category": "cover_prop", "glb": f"glb/{aid}.glb", "yaw_deg": 0,
                "place_on": "flat walk cell (grass / plateau), origin on the walk surface", **P.PROP_GAMEPLAY[aid],
                **{k: deep[k] for k in ("triangles", "vertices", "glb_bytes", "khronos_errors", "khronos_warnings")}}
        if aid in P.GRASS_ENVFX_PROPS:
            item["envfx_sidecar"] = f"configs/envfx/{aid}.envfx.json"
        items.append(item)
        print(f"  {aid:28s} tris={deep['triangles']:5d} Khronos={deep['khronos_errors']}e/{deep['khronos_warnings']}w")
    (out_dir / "cover_v2_manifest.json").write_text(json.dumps({"tile_vox": T, "assets": items}, indent=2),
                                                    encoding="utf-8")
    return items


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_cover_v2")
    ap.add_argument("--preview-only", action="store_true", help="GLB を作らず画像と指標だけ出す")
    args = ap.parse_args()
    prev = args.out / "previews"
    prev.mkdir(parents=True, exist_ok=True)
    if not args.preview_only:
        write_sidecars()
        build_glbs(args.out)
    report = {"props": prop_metrics(), "maps": maps(prev), "visibility": visibility(prev)}
    tiles_sheet(prev)
    (prev / "cover_metrics.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for name, r in report["visibility"]["scenes"].items():
        print(f"{name:30s} {r}")
    print(json.dumps(report["maps"], ensure_ascii=False))


if __name__ == "__main__":
    main()
