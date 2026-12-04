"""Phase 2 Froxel 3D Voxel Reconstruction & Evaluation from Preprocessed AI Multi-Views.

Takes preprocessed 64x64px views (BEN3 + shared alignment + pixel-Asset-converter core) for
all Methods (A_sheet, B_ref, C_illust, D1_sdxl_pixel, D2_rdflow64, E1_controlnet_t2i, E2_controlnet_anchored),
reconstructs 3D voxel models via Froxel v0.4.0, exports Greedy-merged GLBs, validates all GLBs,
and produces side-by-side comparison contact sheets.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pygltflib
import trimesh
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vox_io import VIEW_AXES, read_vox, render_orthographic_view, write_empty_palette_vox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"


def run_froxel(cmd: List[str]) -> Tuple[int, str, str, float]:
    t0 = time.perf_counter()
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as fout, tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as ferr:
        proc = subprocess.Popen(cmd, stdout=fout, stderr=ferr, text=True)
        proc.wait()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        fout.seek(0)
        ferr.seek(0)
        return proc.returncode, fout.read(), ferr.read(), ms


def validate_glb(glb_path: Path) -> Dict[str, Any]:
    gltf = pygltflib.GLTF2().load(str(glb_path))
    scene = trimesh.load(str(glb_path), force="scene")
    verts = sum(len(g.vertices) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
    faces = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
    has_nan = any(np.isnan(g.vertices).any() for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
    return {
        "valid": (gltf.asset.version == "2.0") and (faces > 0) and (not has_nan),
        "glb_bytes": glb_path.stat().st_size,
        "vertices": int(verts),
        "triangles": int(faces),
    }


def eval_reprojection_vs_inputs(
    vox_path: Path,
    input_views: Dict[str, Path],
    expected_res: int = 64,
) -> Dict[str, Any]:
    """Compare reconstructed model's orthographic projections against its own input views."""
    insp = json.loads(
        subprocess.check_output([str(FROXEL_EXE), "run", "inspect_document", "--input", str(vox_path)], text=True)
    )
    rec_local, rec_pal, _ = read_vox(vox_path)
    rec_grid = np.zeros((expected_res, expected_res, expected_res), dtype=np.uint8)
    if insp["objects"]:
        ox, oy, oz = insp["objects"][0]["position"]
        sx, sy, sz = rec_local.shape
        x1 = min(expected_res, ox + sx)
        y1 = min(expected_res, oy + sy)
        z1 = min(expected_res, oz + sz)
        rec_grid[max(0, ox):x1, max(0, oy):y1, max(0, oz):z1] = rec_local[: x1 - max(0, ox), : y1 - max(0, oy), : z1 - max(0, oz)]

    per_view_iou: Dict[str, float] = {}
    per_view_col_mae: Dict[str, float] = {}
    for v, p in input_views.items():
        if v not in VIEW_AXES:
            continue
        in_a = np.asarray(Image.open(p).convert("RGBA"))
        rec_img, _ = render_orthographic_view(rec_grid, rec_pal, v)
        rec_a = np.asarray(rec_img)
        im_m = in_a[:, :, 3] >= 128
        rm_m = rec_a[:, :, 3] >= 128
        inter = int((im_m & rm_m).sum())
        union = int((im_m | rm_m).sum())
        per_view_iou[v] = round(inter / union, 4) if union > 0 else 0.0
        if inter > 0:
            ov = im_m & rm_m
            cd = np.abs(in_a[ov, :3].astype(np.float32) - rec_a[ov, :3].astype(np.float32)).mean()
            per_view_col_mae[v] = round(float(cd), 2)

    return {
        "rec_grid": rec_grid,
        "voxels": int((rec_grid > 0).sum()),
        "reproj_iou_per_view": per_view_iou,
        "reproj_iou_mean": round(float(np.mean(list(per_view_iou.values()))), 4) if per_view_iou else 0.0,
        "reproj_color_mae_mean": round(float(np.mean(list(per_view_col_mae.values()))), 2) if per_view_col_mae else None,
    }


def build_input_views_sheet(method_views: Dict[str, Dict[str, Path]], out_path: Path) -> None:
    """Build visual summary sheet of all preprocessed 64x64px views across all methods."""
    cols = ["front", "right", "back", "left", "top", "bottom"]
    cell = 160
    pad = 10
    lbl_w = 180
    hdr_h = 28
    methods = list(method_views.keys())
    w = lbl_w + len(cols) * (cell + pad) + pad
    h = hdr_h + len(methods) * (cell + pad) + pad
    sheet = Image.new("RGBA", (w, h), (26, 28, 34, 255))
    draw = ImageDraw.Draw(sheet)

    for ci, c in enumerate(cols):
        draw.text((lbl_w + ci * (cell + pad) + 50, 6), c.upper(), fill=(220, 224, 235, 255))

    for ri, mk in enumerate(methods):
        y = hdr_h + ri * (cell + pad)
        draw.text((10, y + cell // 2 - 8), mk, fill=(235, 235, 240, 255))
        for ci, c in enumerate(cols):
            x = lbl_w + ci * (cell + pad)
            bg = Image.new("RGBA", (cell, cell), (40, 42, 50, 255))
            sheet.paste(bg, (x, y))
            if c in method_views[mk]:
                im = Image.open(method_views[mk][c]).convert("RGBA").resize((cell, cell), Image.Resampling.NEAREST)
                sheet.alpha_composite(im, (x, y))
            else:
                draw.text((x + 56, y + cell // 2 - 6), "(N/A)", fill=(130, 134, 145, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def main() -> None:
    prep = json.loads((PROJECT_ROOT / "reports" / "phase2_preprocess_metrics.json").read_text(encoding="utf-8"))
    gt_npz = np.load(PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / "64px" / "gt.npz")
    gt_occ = gt_npz["grid"] > 0

    results: Dict[str, Any] = {"methods": {}}
    method_views_all: Dict[str, Dict[str, Path]] = {}
    preview_tiles: List[Dict[str, Any]] = []
    glb_tiles: List[Tuple[str, Path]] = []

    for m_key, m_info in prep["methods"].items():
        m_dir = Path(m_info["folder"])
        pac_dir = m_dir / "pac_64px"
        avail = {v: pac_dir / f"{v}.png" for v in ["front", "back", "left", "right", "top", "bottom"] if (pac_dir / f"{v}.png").exists()}
        if len(avail) < 2:
            print(f"[SKIP] {m_key}: fewer than 2 views")
            continue
        method_views_all[m_key] = avail

        # Shared palette from preprocessing
        pal_rgb = [tuple(c) for c in m_info["consistency"]["palette_rgb"]]
        if not pal_rgb:
            pal_rgb = [(128, 128, 128)]
        exp_dir = PROJECT_ROOT / "experiments" / "phase2_recon" / m_key
        exp_dir.mkdir(parents=True, exist_ok=True)
        tpl_vox = exp_dir / "palette_tpl.vox"
        write_empty_palette_vox(tpl_vox, pal_rgb)

        # Choose view subsets to test:
        # 1. 'horiz' (front+right for 2-view, or front+back+left+right if >=4)
        # 2. 'full6' (all 6 views if top+bottom available)
        # 3. 'front_right_top' (3 views if available, often more resilient to front/back AI drift!)
        subsets: List[Tuple[str, List[str]]] = []
        if {"front", "right"}.issubset(avail):
            subsets.append(("2v_FR", ["front", "right"]))
        if {"front", "right", "top"}.issubset(avail):
            subsets.append(("3v_FRT", ["front", "right", "top"]))
        if {"front", "back", "left", "right"}.issubset(avail):
            subsets.append(("4v_FBLR", ["front", "back", "left", "right"]))
        if len(avail) == 6:
            subsets.append(("6v_ALL", ["front", "back", "left", "right", "top", "bottom"]))

        results["methods"][m_key] = {"subsets": {}}
        best_vox_for_sheet: Path | None = None
        best_glb_for_sheet: Path | None = None
        best_label = ""

        for sub_name, vlist in subsets:
            vox_out = PROJECT_ROOT / "outputs" / "vox" / f"phase2_{m_key}_{sub_name}.vox"
            glb_out = PROJECT_ROOT / "outputs" / "glb" / f"phase2_{m_key}_{sub_name}.glb"
            args_path = exp_dir / f"carve_{sub_name}.json"

            carve_args = {
                "views": [{"view": v, "path": str(avail[v]), "background": "alpha"} for v in vlist],
                "size": [64, 64, 64],
                "origin": [0, 0, 0],
                "slots": list(range(1, len(pal_rgb) + 1)),
                "coverage": 0.5,
            }
            args_path.write_text(json.dumps(carve_args, indent=2), encoding="utf-8")

            rc, out, err, recon_ms = run_froxel([
                str(FROXEL_EXE), "run", "carve_from_views",
                "--input", str(tpl_vox),
                "--args", str(args_path),
                "--out", str(vox_out),
            ])
            if rc != 0:
                results["methods"][m_key]["subsets"][sub_name] = {"ok": False, "error": (err or out).strip()}
                print(f"[{m_key:22s} {sub_name:7s}] FAILED: {(err or out).strip()}")
                continue

            carve_rep = json.loads(out)
            voxels = int(carve_rep.get("cells", 0))
            if voxels == 0:
                results["methods"][m_key]["subsets"][sub_name] = {
                    "ok": False,
                    "voxels": 0,
                    "note": "Empty intersection (0 voxels) caused by severe cross-view misalignment.",
                }
                print(f"[{m_key:22s} {sub_name:7s}] EMPTY HULL (0 voxels - severe misalignment!)")
                continue

            # Export Greedy-merged GLB
            rc_e, out_e, err_e, exp_ms = run_froxel([
                str(FROXEL_EXE), "run", "export_mesh",
                "--input", str(vox_out),
                "--path", str(glb_out),
                "--merge", "true",
            ])
            if rc_e != 0:
                raise RuntimeError(f"export_mesh failed for {m_key}/{sub_name}: {err_e or out_e}")
            exp_rep = json.loads(out_e)
            glb_val = validate_glb(glb_out)

            # Evaluate reprojection consistency against input views
            ev = eval_reprojection_vs_inputs(vox_out, {v: avail[v] for v in vlist})

            # Optional 3D Voxel IoU vs Phase 1 GT base (meaningful for ControlNet E1/E2 which share exact 3D frame)
            gt_iou = None
            if m_key.startswith("E"):
                ro = ev["rec_grid"] > 0
                inter = int((gt_occ & ro).sum())
                union = int((gt_occ | ro).sum())
                gt_iou = round(inter / union, 4) if union > 0 else 0.0

            rec_entry = {
                "ok": True,
                "views": vlist,
                "voxels": voxels,
                "recon_ms": recon_ms,
                "export_ms": exp_ms,
                "triangles_merged": int(exp_rep["triangles"]),
                "quads_merged": int(exp_rep["quads"]),
                "glb_valid": glb_val["valid"],
                "glb_bytes": glb_val["glb_bytes"],
                "reproj_iou_mean": ev["reproj_iou_mean"],
                "reproj_iou_per_view": ev["reproj_iou_per_view"],
                "reproj_color_mae_mean": ev["reproj_color_mae_mean"],
                "gt_3d_base_iou": gt_iou,
                "vox_path": str(vox_out),
                "glb_path": str(glb_out),
            }
            results["methods"][m_key]["subsets"][sub_name] = rec_entry
            print(
                f"[{m_key:22s} {sub_name:7s}] voxels={voxels:5d} reprojIoU={ev['reproj_iou_mean']:.4f} "
                f"colMAE={ev['reproj_color_mae_mean']:5.2f} tris={exp_rep['triangles']:5d} "
                f"GLB={glb_val['glb_bytes']//1024:3d}KB t={recon_ms:.0f}ms"
                + (f" base3DIoU={gt_iou:.4f}" if gt_iou is not None else "")
            )

            # Prefer 6v_ALL for E methods, and 4v_FBLR / 2v_FR for methods where top/bottom may be noisy
            if sub_name == "6v_ALL" and m_key.startswith("E"):
                best_vox_for_sheet = vox_out
                best_glb_for_sheet = glb_out
                best_label = f"{m_key} (6v)"
            elif best_vox_for_sheet is None or (not m_key.startswith("E") and sub_name == "4v_FBLR"):
                best_vox_for_sheet = vox_out
                best_glb_for_sheet = glb_out
                best_label = f"{m_key} ({sub_name})"

        if best_vox_for_sheet is not None:
            # Render multi-view + 45deg + game quarter-view for the representative model of each method
            r_dir = PROJECT_ROOT / "outputs" / "renders" / "phase2" / m_key
            r_dir.mkdir(parents=True, exist_ok=True)
            for cname, flags in [
                ("front", ["--view", "front"]),
                ("right", ["--view", "right"]),
                ("back",  ["--view", "back"]),
                ("diag45", ["--yaw", "-45", "--pitch", "28"]),
                ("game",   ["--preset", "game"]),
            ]:
                run_froxel([
                    str(FROXEL_EXE), "run", "preview",
                    "--input", str(best_vox_for_sheet),
                    "--path", str(r_dir / f"{cname}.png"),
                    "--orthographic", "true",
                    "--width", "384", "--height", "384",
                    *flags,
                ])
            preview_tiles.append({"path": str(best_vox_for_sheet), "label": best_label})
            if best_glb_for_sheet is not None:
                glb_tiles.append((best_label, best_glb_for_sheet))

    # Build Sheet 1: All preprocessed 64x64 input views across Methods A-E
    in_sheet_path = PROJECT_ROOT / "outputs" / "renders" / "phase2_input_views_sheet.png"
    build_input_views_sheet(method_views_all, in_sheet_path)

    # Build Sheet 2: Reconstructed 3D Voxel Models across Methods A-E (45-deg orthographic)
    if preview_tiles:
        s2_path = PROJECT_ROOT / "outputs" / "renders" / "phase2_reconstructed_3d_sheet.png"
        s2_json = PROJECT_ROOT / "experiments" / "phase2_recon" / "sheet_3d.json"
        s2_json.write_text(json.dumps({
            "path": str(s2_path),
            "inputs": preview_tiles,
            "columns": 4,
            "yaw": -45, "pitch": 28,
            "orthographic": True,
            "width": 320, "height": 320,
        }, indent=2), encoding="utf-8")
        run_froxel([str(FROXEL_EXE), "run", "preview", "--args", str(s2_json)])
        results["reconstructed_3d_sheet"] = str(s2_path)

    # Build Sheet 3: Turntable of the best candidate (E2_controlnet_anchored 6v_ALL) from 4 angles + game quarter-view
    e2_vox = PROJECT_ROOT / "outputs" / "vox" / "phase2_E2_controlnet_anchored_6v_ALL.vox"
    e2_glb = PROJECT_ROOT / "outputs" / "glb" / "phase2_E2_controlnet_anchored_6v_ALL.glb"
    if e2_vox.exists() and e2_glb.exists():
        turn_dir = PROJECT_ROOT / "outputs" / "renders" / "phase2" / "E2_turntable"
        turn_dir.mkdir(parents=True, exist_ok=True)
        angles = [
            ("Front", ["-90", "0"]),
            ("Front-45", ["-45", "25"]),
            ("Right", ["180", "0"]),
            ("Back-45", ["45", "25"]),
            ("Back", ["90", "0"]),
            ("Quarter-Game", ["-135", "32"]),
        ]
        t_imgs = []
        for lbl, (yw, pt) in angles:
            out_p = turn_dir / f"{lbl}.png"
            run_froxel([
                str(FROXEL_EXE), "run", "preview",
                "--glb", str(e2_glb),
                "--path", str(out_p),
                "--yaw", yw, "--pitch", pt,
                "--orthographic", "true",
                "--width", "320", "--height", "320",
            ])
            t_imgs.append((lbl, Image.open(out_p).convert("RGBA")))
        tsheet = Image.new("RGBA", (320 * 3, 350 * 2), (24, 26, 32, 255))
        tdraw = ImageDraw.Draw(tsheet)
        for i, (lbl, im) in enumerate(t_imgs):
            cx, cy = (i % 3) * 320, (i // 3) * 350
            tsheet.paste(im, (cx, cy))
            tdraw.text((cx + 12, cy + 326), f"E2 GLB: {lbl}", fill=(235, 235, 240, 255))
        t_out = PROJECT_ROOT / "outputs" / "renders" / "phase2_e2_glb_turntable.png"
        tsheet.save(t_out)
        results["e2_glb_turntable"] = str(t_out)

    results["input_views_sheet"] = str(in_sheet_path)
    out_rep = PROJECT_ROOT / "reports" / "phase2_reconstruct_results.json"
    out_rep.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n=== Phase 2 Reconstruction Complete -> {out_rep} ===")


if __name__ == "__main__":
    main()
