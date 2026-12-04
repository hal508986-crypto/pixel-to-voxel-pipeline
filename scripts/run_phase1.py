"""Phase 1 Reconstruction & Evaluation Benchmark Suite (Froxel v0.4.0).

Runs:
  1. Unsupported config probes (Config A front-only without depth, Config F diagonal view)
  2. 64px baseline view comparison across all 6 assets x {A_depth, B, C, D, E, G_hull, G_exact}
  3. Resolution scaling across all 6 assets x {16, 32, 64, 128} x {C, E, G_hull}
  4. Color refinement & optimize_to_views check
  5. GLB export (--merge true & --merge false), trimesh/pygltflib validation, and multi-view renders

Outputs:
  - outputs/vox/<asset>_<res>px_<cfg>.vox
  - outputs/glb/<asset>_<res>px_<cfg>.glb
  - outputs/renders/<asset>/<res>px/<cfg>_{front,right,back,top,diag45}.png
  - outputs/renders/phase1_*.png (contact sheets & GLB previews)
  - reports/phase1_results.json & reports/<asset>_eval.json
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import psutil
import pygltflib
import trimesh

from vox_io import VIEW_AXES, read_vox, render_orthographic_view, write_empty_palette_vox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"

ASSETS = ["chest", "mushroom", "sword", "chair", "female_swordsman", "dragon"]
RESOLUTIONS = [16, 32, 64, 128]

VIEW_CONFIGS: Dict[str, Dict[str, Any]] = {
    "A_depth": {"views": ["front"], "depth": "exact", "label": "A (Front + Depth)"},
    "B":       {"views": ["front", "right"], "depth": None, "label": "B (Front + Right)"},
    "C":       {"views": ["front", "right", "top"], "depth": None, "label": "C (Front + Right + Top)"},
    "D":       {"views": ["front", "back", "left", "right"], "depth": None, "label": "D (4 Horizontal Views)"},
    "E":       {"views": ["front", "back", "left", "right", "top", "bottom"], "depth": None, "label": "E (6 Axis Views)"},
    "G_hull":  {"views": ["front", "back", "left", "right", "top", "bottom"], "depth": "hull", "label": "G (6 Views + Depth auto-hull)"},
    "G_exact": {"views": ["front", "back", "left", "right", "top", "bottom"], "depth": "exact", "label": "G_exact (6 Views + Depth near/far)"},
}


def query_vram_mb() -> Optional[int]:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        return int(out.splitlines()[0].strip())
    except Exception:
        return None


def run_monitored(cmd: List[str]) -> Tuple[int, str, str, Dict[str, float]]:
    """Run subprocess while measuring wall time, CPU time, and peak RSS on Windows.

    Uses temporary files for stdout/stderr so large JSON outputs never deadlock on OS pipe buffers.
    """
    t0 = time.perf_counter()
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as fout, tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as ferr:
        proc = subprocess.Popen(cmd, stdout=fout, stderr=ferr, text=True)
        ps = psutil.Process(proc.pid)
        peak_rss = 0
        cpu_user = 0.0
        cpu_sys = 0.0

        while proc.poll() is None:
            try:
                mi = ps.memory_info()
                rss = getattr(mi, "peak_wset", mi.rss)
                if rss > peak_rss:
                    peak_rss = rss
                ct = ps.cpu_times()
                cpu_user = ct.user
                cpu_sys = ct.system
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break
            time.sleep(0.005)

        proc.wait()
        t1 = time.perf_counter()
        fout.seek(0)
        ferr.seek(0)
        stdout = fout.read()
        stderr = ferr.read()

    wall_ms = (t1 - t0) * 1000.0
    cpu_ms = (cpu_user + cpu_sys) * 1000.0
    cpu_pct = (cpu_ms / wall_ms * 100.0) if wall_ms > 0 else 0.0
    return (
        proc.returncode,
        stdout,
        stderr,
        {
            "wall_ms": round(wall_ms, 2),
            "cpu_ms": round(cpu_ms, 2),
            "cpu_percent": round(cpu_pct, 1),
            "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
        },
    )


def surface_mask(occ: np.ndarray) -> np.ndarray:
    """Return boolean mask of solid voxels having at least one empty 6-neighbor (or grid border)."""
    padded = np.pad(occ, 1, mode="constant", constant_values=False)
    exposed = (
        (~padded[:-2, 1:-1, 1:-1])
        | (~padded[2:, 1:-1, 1:-1])
        | (~padded[1:-1, :-2, 1:-1])
        | (~padded[1:-1, 2:, 1:-1])
        | (~padded[1:-1, 1:-1, :-2])
        | (~padded[1:-1, 1:-1, 2:])
    )
    return occ & exposed


def compute_metrics(
    gt_grid: np.ndarray,
    rec_grid: np.ndarray,
    gt_pal: Sequence[Tuple[int, int, int]],
    rec_pal: Sequence[Tuple[int, int, int]],
) -> Dict[str, Any]:
    gt_occ = gt_grid > 0
    rec_occ = rec_grid > 0
    inter = gt_occ & rec_occ
    union = gt_occ | rec_occ

    gt_count = int(gt_occ.sum())
    rec_count = int(rec_occ.sum())
    inter_count = int(inter.sum())
    union_count = int(union.sum())
    fp_count = int((rec_occ & ~gt_occ).sum())
    fn_count = int((gt_occ & ~rec_occ).sum())
    voxel_iou = float(inter_count / union_count) if union_count > 0 else 0.0

    # Palette LUTs (slot 0 -> [0,0,0])
    gt_lut = np.zeros((256, 3), dtype=np.float32)
    rec_lut = np.zeros((256, 3), dtype=np.float32)
    for i, rgb in enumerate(gt_pal[:255]):
        gt_lut[i + 1] = rgb
    for i, rgb in enumerate(rec_pal[:255]):
        rec_lut[i + 1] = rgb

    # Surface color error on overlapping GT surface voxels
    gt_surf = surface_mask(gt_occ)
    overlap_surf = gt_surf & rec_occ
    if overlap_surf.any():
        gt_rgb = gt_lut[gt_grid[overlap_surf]]
        rec_rgb = rec_lut[rec_grid[overlap_surf]]
        diff = np.abs(gt_rgb - rec_rgb)
        surf_mae = float(diff.mean())
        surf_rmse = float(np.sqrt(((gt_rgb - rec_rgb) ** 2).mean()))
        surf_exact = float((diff.max(axis=1) == 0).mean())
    else:
        surf_mae = float("nan")
        surf_rmse = float("nan")
        surf_exact = 0.0

    # Per-view orthographic silhouette IoU & visible pixel color error across all 6 axis views
    sil_per_view: Dict[str, float] = {}
    view_color_maes: List[float] = []
    view_color_exacts: List[float] = []
    for v in VIEW_AXES:
        gt_img, _ = render_orthographic_view(gt_grid, gt_pal, v)
        rec_img, _ = render_orthographic_view(rec_grid, rec_pal, v)
        gt_a = np.array(gt_img)
        rec_a = np.array(rec_img)
        gm = gt_a[:, :, 3] > 0
        rm = rec_a[:, :, 3] > 0
        v_inter = int((gm & rm).sum())
        v_union = int((gm | rm).sum())
        sil_per_view[v] = round(float(v_inter / v_union) if v_union > 0 else 0.0, 5)
        if v_inter > 0:
            ov = gm & rm
            cdiff = np.abs(gt_a[ov, :3].astype(np.float32) - rec_a[ov, :3].astype(np.float32))
            view_color_maes.append(float(cdiff.mean()))
            view_color_exacts.append(float((cdiff.max(axis=1) == 0).mean()))

    return {
        "gt_voxels": gt_count,
        "rec_voxels": rec_count,
        "voxel_iou": round(voxel_iou, 5),
        "false_positive_voxels": fp_count,
        "false_negative_voxels": fn_count,
        "silhouette_iou_6views": sil_per_view,
        "silhouette_iou_mean": round(float(np.mean(list(sil_per_view.values()))), 5),
        "surface_color_mae_rgb": round(surf_mae, 3) if not np.isnan(surf_mae) else None,
        "surface_color_rmse_rgb": round(surf_rmse, 3) if not np.isnan(surf_rmse) else None,
        "surface_color_exact_rate": round(surf_exact, 5),
        "view_color_mae_rgb": round(float(np.mean(view_color_maes)), 3) if view_color_maes else None,
        "view_color_exact_rate": round(float(np.mean(view_color_exacts)), 5) if view_color_exacts else None,
    }


def validate_glb(glb_path: Path) -> Dict[str, Any]:
    """Validate GLB structure via pygltflib and mesh loadability via trimesh."""
    size_bytes = glb_path.stat().st_size
    gltf = pygltflib.GLTF2().load(str(glb_path))
    scene = trimesh.load(str(glb_path), force="scene")
    total_verts = 0
    total_faces = 0
    has_nan = False
    for geom in scene.geometry.values():
        if isinstance(geom, trimesh.Trimesh):
            total_verts += int(len(geom.vertices))
            total_faces += int(len(geom.faces))
            if np.isnan(geom.vertices).any():
                has_nan = True

    return {
        "valid": (gltf.asset.version == "2.0") and (total_faces > 0) and (not has_nan),
        "gltf_version": gltf.asset.version,
        "glb_bytes": size_bytes,
        "meshes": len(gltf.meshes),
        "materials": len(gltf.materials),
        "textures": len(gltf.textures),
        "trimesh_vertices": total_verts,
        "trimesh_triangles": total_faces,
        "has_nan": has_nan,
    }


def probe_unsupported_configs() -> Dict[str, Any]:
    """Explicitly test Config A (front-only without depth) and Config F (diagonal view) on Froxel v0.4.0."""
    gt_dir = PROJECT_ROOT / "assets" / "ground_truth" / "chest" / "64px"
    exp_dir = PROJECT_ROOT / "experiments"

    # Probe A: single view without depth
    args_a = {
        "views": [{"view": "front", "path": str(gt_dir / "views" / "front.png"), "background": "alpha"}],
        "size": [64, 64, 64],
        "origin": [0, 0, 0],
    }
    p_a = exp_dir / "probe_config_A_front_only.json"
    p_a.write_text(json.dumps(args_a, indent=2), encoding="utf-8")
    rc_a, out_a, err_a, _ = run_monitored([str(FROXEL_EXE), "run", "carve_from_views", "--args", str(p_a)])

    # Probe F: diagonal view name in carve_from_views
    args_f = {
        "views": [
            {"view": "front", "path": str(gt_dir / "views" / "front.png"), "background": "alpha"},
            {"view": "right", "path": str(gt_dir / "views" / "right.png"), "background": "alpha"},
            {"view": "diag45", "path": str(gt_dir / "views" / "front.png"), "background": "alpha"},
        ],
        "size": [64, 64, 64],
        "origin": [0, 0, 0],
    }
    p_f = exp_dir / "probe_config_F_diagonal.json"
    p_f.write_text(json.dumps(args_f, indent=2), encoding="utf-8")
    rc_f, out_f, err_f, _ = run_monitored([str(FROXEL_EXE), "run", "carve_from_views", "--args", str(p_f)])

    return {
        "A_front_only_no_depth": {
            "supported": rc_a == 0,
            "exit_code": rc_a,
            "message": (err_a or out_a).strip(),
            "note": "Froxel carve_from_views requires 2..6 views without depth, or 1 view with depth (tested separately as A_depth).",
        },
        "F_diagonal_views": {
            "supported": rc_f == 0,
            "exit_code": rc_f,
            "message": (err_f or out_f).strip(),
            "note": "Froxel carve_from_views only accepts 6 axis-aligned views (front/back/left/right/top/bottom). Arbitrary yaw/pitch is supported in project_paint and compare_silhouette.",
        },
    }


def render_diag45_gt(asset: str, res: int) -> Path:
    """Render GT 45-degree orthographic preview PNG once per (asset, res) for unseen-view evaluation."""
    out_dir = PROJECT_ROOT / "outputs" / "renders" / asset / f"{res}px"
    out_dir.mkdir(parents=True, exist_ok=True)
    gt_vox = PROJECT_ROOT / "assets" / "ground_truth" / asset / f"{res}px" / "gt.vox"
    diag_png = out_dir / "gt_diag45_key.png"
    if not diag_png.exists():
        subprocess.run(
            [
                str(FROXEL_EXE), "run", "preview",
                "--input", str(gt_vox),
                "--path", str(diag_png),
                "--yaw", "-45", "--pitch", "28",
                "--orthographic", "true",
                "--width", "512", "--height", "512",
                "--background", "#ff00ff",
                "--antialias", "false",
            ],
            capture_output=True, text=True, check=True,
        )
    return diag_png


def render_multiview_set(vox_path: Path, out_prefix: Path) -> Dict[str, str]:
    """Render front, right, back, top, and diag45 PNGs for a model."""
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    paths: Dict[str, str] = {}
    view_specs = [
        ("front",  ["--view", "front"]),
        ("right",  ["--view", "right"]),
        ("back",   ["--view", "back"]),
        ("top",    ["--view", "top"]),
        ("diag45", ["--yaw", "-45", "--pitch", "28"]),
    ]
    for name, cam_flags in view_specs:
        png_path = Path(f"{out_prefix}_{name}.png")
        subprocess.run(
            [
                str(FROXEL_EXE), "run", "preview",
                "--input", str(vox_path),
                "--path", str(png_path),
                "--orthographic", "true",
                "--width", "384", "--height", "384",
                *cam_flags,
            ],
            capture_output=True, text=True, check=True,
        )
        paths[name] = str(png_path)
    return paths


def run_single_experiment(
    asset: str,
    res: int,
    cfg_key: str,
    render_views: bool = False,
    eval_diag45: bool = True,
) -> Dict[str, Any]:
    cfg = VIEW_CONFIGS[cfg_key]
    gt_dir = PROJECT_ROOT / "assets" / "ground_truth" / asset / f"{res}px"
    gt_npz = np.load(gt_dir / "gt.npz")
    gt_grid = gt_npz["grid"]
    gt_pal = [tuple(int(c) for c in row) for row in gt_npz["palette"]]

    exp_dir = PROJECT_ROOT / "experiments" / asset / f"{res}px"
    exp_dir.mkdir(parents=True, exist_ok=True)
    vox_out = PROJECT_ROOT / "outputs" / "vox" / f"{asset}_{res}px_{cfg_key}.vox"
    glb_out = PROJECT_ROOT / "outputs" / "glb" / f"{asset}_{res}px_{cfg_key}.glb"
    glb_unmerged_out = exp_dir / f"{cfg_key}_unmerged.glb"
    vox_out.parent.mkdir(parents=True, exist_ok=True)
    glb_out.parent.mkdir(parents=True, exist_ok=True)

    # Empty palette template so Froxel uses exact palette colors without default-palette quantization error
    tpl_vox = exp_dir / "palette_template.vox"
    if not tpl_vox.exists():
        write_empty_palette_vox(tpl_vox, gt_pal)

    views_arg = []
    for v in cfg["views"]:
        item: Dict[str, Any] = {
            "view": v,
            "path": str(gt_dir / "views" / f"{v}.png"),
            "background": "alpha",
        }
        if cfg["depth"] == "hull":
            item["depth"] = {
                "path": str(gt_dir / "depth" / f"{v}.png"),
                "background": "alpha",
                "calibrate": "hull",
            }
        elif cfg["depth"] == "exact":
            item["depth"] = {
                "path": str(gt_dir / "depth" / f"{v}.png"),
                "background": "alpha",
                "near": 0.0,
                "far": float(res),
            }
        views_arg.append(item)

    carve_args = {
        "views": views_arg,
        "size": [res, res, res],
        "origin": [0, 0, 0],
        "slots": list(range(1, len(gt_pal) + 1)),
        "coverage": 0.5,
    }
    args_json_path = exp_dir / f"carve_{cfg_key}.json"
    args_json_path.write_text(json.dumps(carve_args, indent=2), encoding="utf-8")

    # 1. Reconstruct via Froxel CLI (monitored)
    vram_before = query_vram_mb()
    rc, out, err, recon_perf = run_monitored([
        str(FROXEL_EXE), "run", "carve_from_views",
        "--input", str(tpl_vox),
        "--args", str(args_json_path),
        "--out", str(vox_out),
    ])
    vram_after = query_vram_mb()
    if rc != 0:
        raise RuntimeError(f"carve_from_views failed for {asset}/{res}/{cfg_key}: {err or out}")
    carve_reply = json.loads(out)

    # 2. Export GLB (merged = Greedy Meshing, and unmerged for triangle comparison)
    rc_m, out_m, err_m, export_perf = run_monitored([
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(vox_out),
        "--path", str(glb_out),
        "--merge", "true",
    ])
    if rc_m != 0:
        raise RuntimeError(f"export_mesh (merged) failed for {asset}/{res}/{cfg_key}: {err_m or out_m}")
    export_merged = json.loads(out_m)

    rc_u, out_u, err_u, _ = run_monitored([
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(vox_out),
        "--path", str(glb_unmerged_out),
        "--merge", "false",
    ])
    if rc_u != 0:
        raise RuntimeError(f"export_mesh (unmerged) failed: {err_u or out_u}")
    export_unmerged = json.loads(out_u)
    unmerged_bytes = glb_unmerged_out.stat().st_size
    glb_unmerged_out.unlink(missing_ok=True)

    # 3. Validate GLB file loadability & geometry integrity
    glb_check = validate_glb(glb_out)

    # 4. Read back reconstructed voxel grid in shared world coordinates [0, res)^3
    insp = json.loads(
        subprocess.check_output(
            [str(FROXEL_EXE), "run", "inspect_document", "--input", str(vox_out)],
            text=True,
        )
    )
    rec_local, rec_pal, _ = read_vox(vox_out)
    rec_grid = np.zeros_like(gt_grid)
    if insp["objects"]:
        ox, oy, oz = insp["objects"][0]["position"]
        sx, sy, sz = rec_local.shape
        rec_grid[ox : ox + sx, oy : oy + sy, oz : oz + sz] = rec_local

    metrics = compute_metrics(gt_grid, rec_grid, gt_pal, rec_pal)

    # 5. Unseen 45-degree diagonal silhouette comparison via Froxel compare_silhouette
    diag45_iou = None
    diag45_overlay = None
    if eval_diag45:
        gt_diag_png = render_diag45_gt(asset, res)
        overlay_path = exp_dir / f"compare_diag45_{cfg_key}.png"
        cmp_res = subprocess.run(
            [
                str(FROXEL_EXE), "run", "compare_silhouette",
                "--input", str(vox_out),
                "--concept", str(gt_diag_png),
                "--path", str(overlay_path),
                "--yaw", "-45", "--pitch", "28",
                "--orthographic", "true",
                "--width", "512", "--height", "512",
                "--background", "#ff00ff",
                "--tolerance", "10",
                "--align", "fit",
            ],
            capture_output=True, text=True, check=True,
        )
        cmp_json = json.loads(cmp_res.stdout)
        diag45_iou = round(float(cmp_json["iou"]), 5)
        diag45_overlay = str(overlay_path)

    # 6. Multi-view renders if requested
    rendered_paths = {}
    if render_views:
        r_prefix = PROJECT_ROOT / "outputs" / "renders" / asset / f"{res}px" / cfg_key
        rendered_paths = render_multiview_set(vox_out, r_prefix)

    tri_u = int(export_unmerged["triangles"])
    tri_m = int(export_merged["triangles"])
    tri_red = round((1.0 - tri_m / tri_u) * 100.0, 2) if tri_u > 0 else 0.0

    record = {
        "asset": asset,
        "resolution": res,
        "config": cfg_key,
        "config_label": cfg["label"],
        "views": cfg["views"],
        "depth_mode": cfg["depth"],
        "recon_perf": recon_perf,
        "export_perf": export_perf,
        "vram_mb": {
            "before": vram_before,
            "after": vram_after,
            "delta": (vram_after - vram_before) if (vram_before is not None and vram_after is not None) else None,
        },
        "metrics": {
            **metrics,
            "diag45_silhouette_iou": diag45_iou,
        },
        "mesh": {
            "quads_unmerged": int(export_unmerged["quads"]),
            "triangles_unmerged": tri_u,
            "glb_bytes_unmerged": unmerged_bytes,
            "quads_merged": int(export_merged["quads"]),
            "triangles_merged": tri_m,
            "triangle_reduction_pct": tri_red,
            **glb_check,
        },
        "depth_calibration": [
            {"view": vr["view"], "depth": vr.get("depth")}
            for vr in carve_reply.get("views", [])
            if vr.get("depth") is not None
        ],
        "paths": {
            "vox": str(vox_out),
            "glb": str(glb_out),
            "carve_args": str(args_json_path),
            "diag45_overlay": diag45_overlay,
            "renders": rendered_paths,
        },
    }
    print(
        f"[{asset:16s} {res:3d}px {cfg_key:7s}] "
        f"IoU={metrics['voxel_iou']:.4f} FP={metrics['false_positive_voxels']:5d} FN={metrics['false_negative_voxels']:4d} "
        f"Sil6={metrics['silhouette_iou_mean']:.4f} Diag45={diag45_iou if diag45_iou is not None else -1:.4f} "
        f"ColMAE={metrics['surface_color_mae_rgb']:5.2f} "
        f"Tris={tri_u}->{tri_m} (-{tri_red:.1f}%) GLB={glb_check['glb_bytes']//1024:3d}KB "
        f"t={recon_perf['wall_ms']:6.1f}ms RSS={recon_perf['peak_rss_mb']:.1f}MB"
    )
    return record


def run_color_and_optimize_checks() -> Dict[str, Any]:
    """Verify paint_from_views and optimize_to_views on 32px/64px models."""
    results: Dict[str, Any] = {}
    exp_dir = PROJECT_ROOT / "experiments" / "opt_checks"
    exp_dir.mkdir(parents=True, exist_ok=True)

    # 1. paint_from_views after carve_from_views on 64px female_swordsman (E) & dragon (G_hull)
    for asset, cfg in [("female_swordsman", "E"), ("dragon", "G_hull")]:
        gt_dir = PROJECT_ROOT / "assets" / "ground_truth" / asset / "64px"
        gt_npz = np.load(gt_dir / "gt.npz")
        gt_grid = gt_npz["grid"]
        gt_pal = [tuple(int(c) for c in row) for row in gt_npz["palette"]]
        in_vox = PROJECT_ROOT / "outputs" / "vox" / f"{asset}_64px_{cfg}.vox"
        out_vox = exp_dir / f"{asset}_64px_{cfg}_painted.vox"

        paint_args = {
            "views": [
                {"view": v, "path": str(gt_dir / "views" / f"{v}.png"), "background": "alpha"}
                for v in ["front", "back", "left", "right", "top", "bottom"]
            ],
            "fit": "crop",
            "inset": 0,
            "slots": list(range(1, len(gt_pal) + 1)),
        }
        p_json = exp_dir / f"paint_{asset}_{cfg}.json"
        p_json.write_text(json.dumps(paint_args, indent=2), encoding="utf-8")
        rc, out, err, perf = run_monitored([
            str(FROXEL_EXE), "run", "paint_from_views",
            "--input", str(in_vox),
            "--args", str(p_json),
            "--out", str(out_vox),
        ])
        if rc != 0:
            results[f"paint_{asset}_{cfg}"] = {"ok": False, "error": err or out}
            continue
        reply = json.loads(out)
        insp = json.loads(subprocess.check_output([str(FROXEL_EXE), "run", "inspect_document", "--input", str(out_vox)], text=True))
        rec_local, rec_pal, _ = read_vox(out_vox)
        rec_grid = np.zeros_like(gt_grid)
        ox, oy, oz = insp["objects"][0]["position"]
        sx, sy, sz = rec_local.shape
        rec_grid[ox : ox + sx, oy : oy + sy, oz : oz + sz] = rec_local
        m = compute_metrics(gt_grid, rec_grid, gt_pal, rec_pal)
        results[f"paint_{asset}_{cfg}"] = {
            "ok": True,
            "perf": perf,
            "painted_cells": reply.get("painted"),
            "surface_color_mae_rgb": m["surface_color_mae_rgb"],
            "surface_color_exact_rate": m["surface_color_exact_rate"],
            "view_color_mae_rgb": m["view_color_mae_rgb"],
        }
        print(f"[PAINT] {asset} 64px {cfg}: surfMAE={m['surface_color_mae_rgb']}, exact={m['surface_color_exact_rate']}, t={perf['wall_ms']}ms")

    # 2. optimize_to_views on 32px female_swordsman (E -> optimize_to_views)
    asset = "female_swordsman"
    gt_dir = PROJECT_ROOT / "assets" / "ground_truth" / asset / "32px"
    gt_npz = np.load(gt_dir / "gt.npz")
    gt_grid = gt_npz["grid"]
    gt_pal = [tuple(int(c) for c in row) for row in gt_npz["palette"]]
    in_vox = PROJECT_ROOT / "outputs" / "vox" / f"{asset}_32px_E.vox"
    out_vox = exp_dir / f"{asset}_32px_E_optimized.vox"

    opt_args = {
        "views": [
            {"view": v, "path": str(gt_dir / "views" / f"{v}.png"), "background": "alpha"}
            for v in ["front", "back", "left", "right", "top", "bottom"]
        ],
        "slots": list(range(1, len(gt_pal) + 1)),
        "iterations": 8,
        "downscale": False,
    }
    o_json = exp_dir / "optimize_female_swordsman_32px.json"
    o_json.write_text(json.dumps(opt_args, indent=2), encoding="utf-8")
    rc, out, err, perf = run_monitored([
        str(FROXEL_EXE), "run", "optimize_to_views",
        "--input", str(in_vox),
        "--args", str(o_json),
        "--out", str(out_vox),
    ])
    if rc == 0:
        reply = json.loads(out)
        results["optimize_female_swordsman_32px"] = {
            "ok": True,
            "perf": perf,
            "agreement": reply.get("agreement"),
            "added": reply.get("added"),
            "removed": reply.get("removed"),
            "colorCarved": reply.get("colorCarved"),
            "recolored": reply.get("recolored"),
            "iterations": reply.get("iterations"),
        }
        print(f"[OPTIMIZE] female_swordsman 32px E: agreement={reply.get('agreement')}, colorCarved={reply.get('colorCarved')}, t={perf['wall_ms']}ms")
    else:
        results["optimize_female_swordsman_32px"] = {"ok": False, "error": err or out}
        print(f"[OPTIMIZE] failed: {err or out}")

    return results


def build_contact_sheets() -> Dict[str, str]:
    """Generate visual comparison contact sheets and GLB direct previews."""
    sheets: Dict[str, str] = {}
    exp_dir = PROJECT_ROOT / "experiments"

    # Sheet 1: 64px View Config Comparison (GT, B, C, E, G_hull) across all 6 assets (6 rows x 5 cols)
    tiles = []
    for asset in ASSETS:
        tiles.append({"path": str(PROJECT_ROOT / "assets/ground_truth" / asset / "64px/gt.vox"), "label": f"{asset} GT"})
        for cfg in ["B", "C", "E", "G_hull"]:
            tiles.append({"path": str(PROJECT_ROOT / "outputs/vox" / f"{asset}_64px_{cfg}.vox"), "label": f"{asset} {cfg}"})
    s1_path = PROJECT_ROOT / "outputs/renders/phase1_64px_comparison_sheet.png"
    s1_json = exp_dir / "sheet_64px_comparison.json"
    s1_json.write_text(json.dumps({
        "path": str(s1_path),
        "inputs": tiles,
        "columns": 5,
        "yaw": -45, "pitch": 28,
        "orthographic": True,
        "width": 256, "height": 256,
    }, indent=2), encoding="utf-8")
    subprocess.run([str(FROXEL_EXE), "run", "preview", "--args", str(s1_json)], capture_output=True, text=True, check=True)
    sheets["comparison_64px"] = str(s1_path)

    # Sheet 2: Resolution Scaling (16, 32, 64, 128px with G_hull) across all 6 assets (6 rows x 4 cols)
    res_tiles = []
    for asset in ASSETS:
        for res in RESOLUTIONS:
            res_tiles.append({"path": str(PROJECT_ROOT / "outputs/vox" / f"{asset}_{res}px_G_hull.vox"), "label": f"{asset} {res}px"})
    s2_path = PROJECT_ROOT / "outputs/renders/phase1_resolution_sheet.png"
    s2_json = exp_dir / "sheet_resolution.json"
    s2_json.write_text(json.dumps({
        "path": str(s2_path),
        "inputs": res_tiles,
        "columns": 4,
        "yaw": -45, "pitch": 28,
        "orthographic": True,
        "width": 256, "height": 256,
    }, indent=2), encoding="utf-8")
    subprocess.run([str(FROXEL_EXE), "run", "preview", "--args", str(s2_json)], capture_output=True, text=True, check=True)
    sheets["resolution_scaling"] = str(s2_path)

    # Sheet 3: Direct GLB preview rendering of all 6 exported 64px G_hull GLB files
    from PIL import Image
    glb_imgs = []
    for asset in ASSETS:
        glb_path = PROJECT_ROOT / "outputs/glb" / f"{asset}_64px_G_hull.glb"
        tmp_png = PROJECT_ROOT / "outputs/renders" / asset / "64px" / "G_hull_glb_preview.png"
        subprocess.run([
            str(FROXEL_EXE), "run", "preview",
            "--glb", str(glb_path),
            "--path", str(tmp_png),
            "--yaw", "-45", "--pitch", "28",
            "--orthographic", "true",
            "--width", "384", "--height", "384",
        ], capture_output=True, text=True, check=True)
        glb_imgs.append(Image.open(tmp_png))

    sheet3 = Image.new("RGBA", (384 * 3, 384 * 2), (24, 24, 28, 255))
    for i, im in enumerate(glb_imgs):
        sheet3.paste(im, ((i % 3) * 384, (i // 3) * 384))
    s3_path = PROJECT_ROOT / "outputs/renders/phase1_glb_preview_sheet.png"
    sheet3.save(s3_path)
    sheets["glb_preview_64px"] = str(s3_path)

    return sheets


def main() -> None:
    t_start = time.perf_counter()
    print("=== 1. Probing unsupported configs (A no-depth, F diagonal) ===")
    probes = probe_unsupported_configs()
    print(json.dumps(probes, indent=2))

    all_records: List[Dict[str, Any]] = []
    done_keys = set()

    print("\n=== 2. Running 64px Baseline View Config Comparison (6 assets x 7 configs) ===")
    for asset in ASSETS:
        # Render GT multi-view set at 64px
        gt_vox = PROJECT_ROOT / "assets/ground_truth" / asset / "64px/gt.vox"
        render_multiview_set(gt_vox, PROJECT_ROOT / "outputs/renders" / asset / "64px" / "gt")

        for cfg_key in ["A_depth", "B", "C", "D", "E", "G_hull", "G_exact"]:
            rec = run_single_experiment(
                asset=asset,
                res=64,
                cfg_key=cfg_key,
                render_views=(cfg_key in {"C", "E", "G_hull"}),
                eval_diag45=True,
            )
            all_records.append(rec)
            done_keys.add((asset, 64, cfg_key))

    print("\n=== 3. Running Resolution Scaling (16/32/64/128px x 6 assets x {C, E, G_hull}) ===")
    for asset in ASSETS:
        for res in [16, 32, 128]:
            for cfg_key in ["C", "E", "G_hull"]:
                if (asset, res, cfg_key) in done_keys:
                    continue
                rec = run_single_experiment(
                    asset=asset,
                    res=res,
                    cfg_key=cfg_key,
                    render_views=False,
                    eval_diag45=True,
                )
                all_records.append(rec)
                done_keys.add((asset, res, cfg_key))

    print("\n=== 4. Running paint_from_views & optimize_to_views checks ===")
    opt_checks = run_color_and_optimize_checks()

    print("\n=== 5. Generating comparison contact sheets & direct GLB previews ===")
    sheets = build_contact_sheets()

    total_sec = round(time.perf_counter() - t_start, 2)
    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    full_report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "froxel_version": "0.4.0",
        "total_benchmark_seconds": total_sec,
        "unsupported_probes": probes,
        "records": all_records,
        "opt_checks": opt_checks,
        "contact_sheets": sheets,
    }
    (reports_dir / "phase1_results.json").write_text(json.dumps(full_report, indent=2), encoding="utf-8")

    # Also write per-asset evaluation JSONs as specified in 1.4
    for asset in ASSETS:
        asset_recs = [r for r in all_records if r["asset"] == asset]
        (reports_dir / f"{asset}_eval.json").write_text(
            json.dumps({"asset": asset, "records": asset_recs}, indent=2),
            encoding="utf-8",
        )

    print(f"\n=== Phase 1 Benchmark Complete: {len(all_records)} runs in {total_sec}s ===")


if __name__ == "__main__":
    main()
