"""草原タイル v2 のビルド（GLB・EnvFX sidecar・初期版との比較画像）。

    .\\.venv\\Scripts\\python.exe scripts\\build_srpg_grass_v2.py                 # GLB + 比較画像（Windows・Froxel）
    python scripts/build_srpg_grass_v2.py --preview-only                       # 比較画像だけ（Froxel・pygltflib 不要）

- 生成: scripts/procedural_grass_tiles.py（24 vox/tile, 土台 12 vox, 歩行面 Y=0）
- GLB: srpg_terrain_builder.export_static_voxel_glb（Froxel ColorAtlas → グリッド正規化 → Khronos 検証）
- sidecar: configs/envfx/<asset_id>.envfx.json（grass。暗→明の 5 階調）。`--write-sidecars` で再生成
- 比較画像: scripts/voxel_iso_preview.py の簡易クォータービュー（実機の代用。最終確認は quarter_viewer.exe）
"""
from __future__ import annotations

import argparse
import json
import sys
import types
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
from procedural_grass_tiles import (
    S, T, TILE_BUILDERS, envfx_grass_palette, estimate_greedy_triangles, luminance, make_palette,
)
from voxel_iso_preview import hstack, label, render_iso, tile_grid, vstack

OLD_FOR_NEW = {
    "tile_grass_plain_v2": "tile_grass_plain",
    "tile_grass_flowers_v2": "tile_grass_flowers",
    "tile_meadow_h1_v2": "tile_meadow_h1",
}
GAMEPLAY = {"walkable": True, "move_cost": 1, "cover": "none", "blocks_los": False}


def sidecar(asset_id: str) -> dict:
    return {
        "schema_version": 1, "asset_id": asset_id, "material_class": "grass", "voxel_density": 24,
        "parameters": {"grass": {"palette": envfx_grass_palette(asset_id)}},
        "surface_bindings": [{"mesh": 0, "primitive": 0, "semantic": "grass"}],
        "anchors": [], "events": [],
    }


def write_sidecars() -> None:
    from envfx_schema import validate_envfx_sidecar
    for aid in TILE_BUILDERS:
        data = sidecar(aid)
        validate_envfx_sidecar(data)
        path = PROJECT_ROOT / "configs" / "envfx" / f"{aid}.envfx.json"
        path.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
        print("sidecar:", path.relative_to(PROJECT_ROOT))


def old_tiles():
    """初期版の配列（srpg_terrain_builder の生成関数）。Froxel・pygltflib が無い環境でも読めるようにする。"""
    try:
        import srpg_terrain_builder as tb
    except ImportError:
        sys.modules.setdefault("pygltflib", types.ModuleType("pygltflib"))
        stub = types.ModuleType("run_phase6_mesh_opt")
        stub.inspect_glb_deep = stub.run_froxel = None
        sys.modules.setdefault("run_phase6_mesh_opt", stub)
        import srpg_terrain_builder as tb
    pal = {i + 1: c for i, c in enumerate(tb.make_srpg_palette())}
    grids = {
        "tile_grass_plain": tb.build_grass_plain(T, S),
        "tile_grass_flowers": tb.build_grass_flowers(T, S),
        "tile_meadow_h1": tb.build_meadow_h1(T, S),
    }
    return grids, pal


def mean_run_length(top: np.ndarray) -> float:
    runs = []
    for row in top:
        n = 1
        for a, b in zip(row[:-1], row[1:]):
            if a == b:
                n += 1
            else:
                runs.append(n)
                n = 1
        runs.append(n)
    return float(np.mean(runs))


def metrics(g: np.ndarray, pal: dict, ground_names=None) -> dict:
    top = g[:, :, S - 1]
    ring = np.zeros((T, T), bool)
    ring[[0, -1], :] = ring[:, [0, -1]] = True
    lum = np.vectorize(lambda v: luminance(pal[int(v)]))(top)
    return {
        "top_colors": int(len(np.unique(top))),
        "top_mean_run_vox": round(mean_run_length(top), 2),
        "edge_ring_luminance_diff_pct": round(100 * (lum[ring].mean() - lum[~ring].mean()) / lum[~ring].mean(), 1),
        "voxels_above_walk_surface": int((g[:, :, S:] > 0).sum()),
        "tris_est_color_greedy": estimate_greedy_triangles(g, by_color=True),
        "tris_est_geometry_greedy": estimate_greedy_triangles(g, by_color=False),
    }


def comparison(out_dir: Path) -> dict:
    idx, rgb = make_palette()
    new_pal = {i + 1: c for i, c in enumerate(rgb)}
    new = {k: fn(idx) for k, fn in TILE_BUILDERS.items()}
    old, old_pal = old_tiles()
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for nk, ok in OLD_FOR_NEW.items():
        o, n = old[ok], new[nk]
        rows.append(hstack([
            label(render_iso(o, old_pal, 8), f"{ok} (initial)"),
            label(render_iso(n, new_pal, 8), f"{nk} (new)"),
            label(render_iso(tile_grid([[o] * 3] * 3), old_pal, 4), "initial 3x3"),
            label(render_iso(tile_grid([[n] * 3] * 3), new_pal, 4), "new 3x3"),
        ]))
    vstack(rows).save(out_dir / "compare_tiles.png")

    p, f = old["tile_grass_plain"], old["tile_grass_flowers"]
    a, b, c, nf = (new[k] for k in ("tile_grass_plain_v2", "tile_grass_plain_v2b", "tile_grass_plain_v2c", "tile_grass_flowers_v2"))
    old_field = tile_grid([[p, f, p, p], [p, p, f, p], [f, p, p, f], [p, p, p, p]])
    new_field = tile_grid([[a, b, c, nf], [c, a, nf, b], [b, nf, a, c], [a, c, b, a]])
    hstack([label(render_iso(old_field, old_pal, 5), "initial: plain + flowers, 4x4"),
            label(render_iso(new_field, new_pal, 5), "new: plain a/b/c + flowers, 4x4")]).save(out_dir / "compare_field_4x4.png")
    for k, g in new.items():
        render_iso(g, new_pal, 14).save(out_dir / f"{k}_closeup.png")
    # 草原の変種の一覧（1 枚ずつ）。高地の草原は別の段に置くので除く
    sheet = [label(render_iso(g, new_pal, 7), k) for k, g in new.items() if k.startswith("tile_grass_")]
    vstack([hstack(sheet[i:i + 6]) for i in range(0, len(sheet), 6)]).save(out_dir / "grass_variants.png")

    report = {"initial": {k: metrics(g, old_pal) for k, g in old.items()},
              "new": {k: metrics(g, new_pal) for k, g in new.items()}}
    (out_dir / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def build_glbs(out_dir: Path) -> list:
    from srpg_terrain_builder import export_static_voxel_glb
    idx, rgb = make_palette()
    pal = list(rgb) + [(0, 0, 0)] * (255 - len(rgb))
    items = []
    for aid, fn in TILE_BUILDERS.items():
        g = fn(idx)
        deep = export_static_voxel_glb(g, pal, out_dir / "vox" / f"{aid}.vox", out_dir / "glb" / f"{aid}.glb",
                                       tile_vox=T, top_z_vox=float(S), center_vox_xy=(T / 2, T / 2))
        items.append({"id": aid, "category": "ground", "glb": f"glb/{aid}.glb", "replaces": OLD_FOR_NEW.get(aid),
                      "envfx_sidecar": f"configs/envfx/{aid}.envfx.json", **GAMEPLAY,
                      **{k: deep[k] for k in ("triangles", "vertices", "glb_bytes", "khronos_errors", "khronos_warnings")},
                      "world_min": deep["world_min"], "world_max": deep["world_max"]})
        print(f"  {aid:24s} tris={deep['triangles']:5d} Khronos={deep['khronos_errors']}e/{deep['khronos_warnings']}w")
    (out_dir / "grass_v2_manifest.json").write_text(json.dumps({"tile_vox": T, "step_vox": S, "assets": items}, indent=2),
                                                    encoding="utf-8")
    return items


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_grass_v2")
    ap.add_argument("--preview-only", action="store_true", help="GLB を作らず比較画像と指標だけ出す")
    ap.add_argument("--write-sidecars", action="store_true", help="configs/envfx の sidecar を再生成する")
    args = ap.parse_args()
    if args.write_sidecars:
        write_sidecars()
    if not args.preview_only:
        build_glbs(args.out)
    report = comparison(args.out / "previews")
    for side in ("initial", "new"):
        for k, m in report[side].items():
            print(f"{side:8s} {k:24s} {m}")


if __name__ == "__main__":
    main()
