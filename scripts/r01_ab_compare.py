r"""R01 A/B 比較ランナー: main の既存ビルダー(A)と Voxel IR(B/C)を同一指標で比較する。

使い方: .\.venv\Scripts\python.exe scripts\r01_ab_compare.py --out outputs\r01\s04
出力: <out>/ab_results.json、<out>/<asset>_ab.png（A|B[|C] の 3 面並べ）、IR から生成した GLB（品質ゲート検査つき）。
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from vox_io import render_orthographic_view  # noqa: E402
from voxel_ir import ab  # noqa: E402
from voxel_ir.api import compile_ir  # noqa: E402
from voxel_ir.export import compiled_to_vox_grid  # noqa: E402

IR_DIR = ROOT / "assets_ir" / "ab"


def _load_ir(name: str) -> dict:
    return json.loads((IR_DIR / f"{name}.ir.json").read_text(encoding="utf-8"))


def _sheet(grids, pals, out: Path, labels) -> None:
    tiles = []
    for g, pal in zip(grids, pals):
        row = []
        for view in ("front", "left", "top"):
            img, _ = render_orthographic_view(g, pal, view)
            bg = Image.new("RGBA", img.size, (44, 48, 60, 255))
            bg.alpha_composite(img.convert("RGBA"))
            row.append(bg.resize((img.width * 4, img.height * 4), Image.NEAREST))
        h = max(i.height for i in row)
        strip = Image.new("RGBA", (sum(i.width for i in row) + 8 * (len(row) - 1), h), (44, 48, 60, 255))
        x = 0
        for i in row:
            strip.alpha_composite(i, (x, 0))
            x += i.width + 8
        tiles.append(strip)
    W = max(t.width for t in tiles)
    H = sum(t.height for t in tiles) + 8 * (len(tiles) - 1)
    sheet = Image.new("RGBA", (W, H), (20, 22, 30, 255))
    y = 0
    for t in tiles:
        sheet.alpha_composite(t, (0, y))
        y += t.height + 8
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.convert("RGB").save(out)


def run_sword(out_dir: Path) -> dict:
    import generate_ground_truth as gt
    a_grid, a_pal = gt.build_sword(64)
    a_src = inspect.getsource(gt.build_sword)
    ir = _load_ir("sword_gt")
    c_b, meta = measure_ir(ir)
    b_grid, b_pal = compiled_to_vox_grid(c_b)
    (a_out, a_perf) = ab.measure(lambda: gt.build_sword(64))
    res = {"asset": "sword_gt", "baseline_src": "scripts/generate_ground_truth.py:build_sword",
           "metrics": ab.metrics(a_grid, a_pal, b_grid, b_pal),
           "code_a": ab.code_size(a_src), "code_b": ab.code_size((IR_DIR / "sword_gt.ir.json").read_text(encoding="utf-8"), ()),
           "perf_a": a_perf, "perf_b": meta["perf"], "ir_backend": meta["backend"], "params": c_b.params}
    _sheet([a_grid, b_grid], [a_pal, b_pal], out_dir / "sword_gt_ab.png", ["A", "B"])
    return res


def measure_ir(ir: dict, overrides=None, backend="numpy"):
    (c, info), perf = ab.measure(lambda: compile_ir(ir, overrides, backend=backend))
    return c, {"backend": info["backend"], "perf": perf}


def run_cottage(out_dir: Path) -> dict:
    import build_srpg_harbor_town_v3 as hv
    from procedural_building import build_gable_building
    from srpg_harbor_town_art import INDEX, PALETTE
    spec, colors = hv.BUILDINGS["cottage_s"]
    a_grid = build_gable_building(spec, colors)
    a_pal = [tuple(c) for c in PALETTE]
    a_src = inspect.getsource(build_gable_building) + inspect.getsource(sys.modules["procedural_building"]._wall_color) \
        + inspect.getsource(sys.modules["procedural_building"]._window)
    ir = _load_ir("cottage_s")
    c_b, meta = measure_ir(ir)
    b_grid, b_pal = compiled_to_vox_grid(c_b)
    (_, a_perf) = ab.measure(lambda: build_gable_building(spec, colors))
    gen_src = (IR_DIR / "build_cottage_ir.py").read_text(encoding="utf-8")
    res = {"asset": "cottage_s", "baseline_src": "scripts/procedural_building.py:build_gable_building (+_wall_color,_window)",
           "metrics": ab.metrics(a_grid, a_pal, b_grid, b_pal),
           "code_a": ab.code_size(a_src), "code_b_json": ab.code_size((IR_DIR / "cottage_s.ir.json").read_text(encoding="utf-8"), ()),
           "code_b_generator": ab.code_size(gen_src), "perf_a": a_perf, "perf_b": meta["perf"], "ir_backend": meta["backend"]}
    _sheet([a_grid, b_grid], [a_pal, b_pal], out_dir / "cottage_s_ab.png", ["A", "B"])
    return res


def run_slime(out_dir: Path) -> dict:
    import procedural_slime as ps
    a_grid = ps.build_slime(ps.INDEX)
    a_pal = [tuple(v) for v in ps.PALETTE.values()]
    a_src = inspect.getsource(ps)
    (_, a_perf) = ab.measure(lambda: ps.build_slime(ps.INDEX))
    variants, grids, pals = {}, [a_grid], [a_pal]
    for name in ("slime_blue_body", "slime_blue_hybrid"):
        ir = _load_ir(name)
        c, meta = measure_ir(ir)
        g, p = compiled_to_vox_grid(c)
        grids.append(g)
        pals.append(p)
        variants[name] = {"metrics": ab.metrics(a_grid, a_pal, g, p),
                          "code_b_json": ab.code_size((IR_DIR / f"{name}.ir.json").read_text(encoding="utf-8"), ()),
                          "perf_b": meta["perf"], "ir_backend": meta["backend"]}
    gen = (IR_DIR / "build_slime_ir.py").read_text(encoding="utf-8")
    res = {"asset": "slime_blue", "baseline_src": "scripts/procedural_slime.py (module)", "code_a": ab.code_size(a_src),
           "code_b_generator": ab.code_size(gen), "perf_a": a_perf, "variants": variants}
    _sheet(grids, pals, out_dir / "slime_blue_ab.png", ["A", "B", "C"])
    return res


def _pad_z(a: np.ndarray, b: np.ndarray):
    h = max(a.shape[2], b.shape[2])
    pa = np.zeros(a.shape[:2] + (h,), a.dtype)
    pb = np.zeros(b.shape[:2] + (h,), b.dtype)
    pa[:, :, :a.shape[2]] = a
    pb[:, :, :b.shape[2]] = b
    return pa, pb


def run_edits(out_dir: Path) -> dict:
    """パラメータ編集の耐性: 編集前後の差分のうち、意図した範囲(ROI)の外に出た割合（IR は params 上書き、
    既存ビルダーは BuildingSpec 等の引数変更で比較）。ROI は編集内容から手で定義した高さ範囲。"""
    from procedural_building import BuildingSpec, build_gable_building
    import build_srpg_harbor_town_v3 as hv
    rows = []
    ir = _load_ir("sword_gt")
    c0, _ = compile_ir(ir, backend="numpy")
    g0 = c0.pal_id * c0.occ
    for name, ov, roi_lo in (("sword: blade_len +20%", {"blade_len": 48.384}, 17), ("sword: guard_w 33→40", {"guard_w": 40.0}, 17),
                             ("sword: grip_len +4", {"grip_len": 14.24}, 7)):
        c1, _ = compile_ir(ir, ov, backend="numpy")
        g1 = c1.pal_id * c1.occ
        roi_hi = 24 if "guard_w" in name else g0.shape[1]
        d = ab.outside_roi_diff(g0, g1, (0, roi_lo, 0), (g0.shape[0], roi_hi, g0.shape[2]))
        rows.append({"edit": name, "side": "IR", "ir_changed_params": 1, **d})
    spec, colors = hv.BUILDINGS["cottage_s"]
    cir = _load_ir("cottage_s")
    cc0, _ = compile_ir(cir, backend="numpy")
    cg0 = cc0.pal_id * cc0.occ
    a0 = build_gable_building(spec, colors)
    for name, field, new, roi_lo in (("cottage: wall_h 24→30", "wall_h", 30, 21), ("cottage: pitch 0.9→1.1", "pitch", 1.1, 24)):
        cc1, _ = compile_ir(cir, {field: new}, backend="numpy")
        cg1 = cc1.pal_id * cc1.occ
        d = ab.outside_roi_diff(cg0, cg1, (0, roi_lo, 0), (cg0.shape[0], cg0.shape[1], cg0.shape[2]))
        rows.append({"edit": name, "side": "IR", "ir_changed_params": 1, **d})
        kw = dict(spec.__dict__)
        kw[field] = new
        a1 = build_gable_building(BuildingSpec(**kw), colors)
        pa, pb = _pad_z(a0, a1)
        d = ab.outside_roi_diff(pa, pb, (0, 0, roi_lo), pa.shape)
        d2 = ab.outside_roi_diff(pa, pb, (0, 0, roi_lo), pa.shape)
        rows.append({"edit": name, "side": "baseline(spec 引数)", "changed_spec_fields": 1, **d})
    return {"asset": "edits", "rows": rows}


def run_glb(out_dir: Path) -> dict:
    """A（既存ビルダー）と B（IR）を同じ出力経路（Froxel→正規化→Khronos 等の品質ゲート）で GLB 化する。"""
    import generate_ground_truth as gt
    import build_srpg_harbor_town_v3 as hv
    import procedural_slime as ps
    from procedural_building import build_gable_building
    from srpg_harbor_town_art import PALETTE as HP
    from srpg_terrain_builder import export_static_voxel_glb
    from voxel_ir.export import export_static_glb
    spec, colors = hv.BUILDINGS["cottage_s"]
    cases = [
        ("sword_gt", 48, gt.build_sword(64), "sword_gt"),
        ("cottage_s", 24, (build_gable_building(spec, colors), [tuple(c) for c in HP]), "cottage_s"),
        ("slime_blue", 48, (ps.build_slime(ps.INDEX), [tuple(v) for v in ps.PALETTE.values()]), "slime_blue_hybrid"),
    ]
    rows = []
    for name, tile, (grid, pal), ir_name in cases:
        d = out_dir / "glb"
        d.mkdir(parents=True, exist_ok=True)
        qa = export_static_voxel_glb(grid, pal, d / f"{name}_A.vox", d / f"{name}_A.glb", tile_vox=tile, top_z_vox=0.0)
        c, _ = compile_ir(_load_ir(ir_name), backend="auto")
        rb = export_static_glb(c, d / f"{name}_B")
        keys = ("khronos_errors", "khronos_warnings", "normals_valid", "cross_bone_merged_triangles", "non_rigid_vertices", "triangles")
        rows.append({"asset": name, "A": {k: qa[k] for k in keys}, "B": {k: rb["quality"][k] for k in keys},
                     "A_glb": str(d / f"{name}_A.glb"), "B_glb": rb["glb_path"]})
    return {"asset": "glb_quality_gate", "rows": rows}


RUNNERS = {"glb": run_glb, "sword": run_sword, "cottage": run_cottage, "slime": run_slime, "edits": run_edits}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs/r01/s04")
    ap.add_argument("--assets", nargs="*", default=list(RUNNERS))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results = [RUNNERS[a](out) for a in args.assets]
    (out / "ab_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
