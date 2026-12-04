"""Phase 3.1: Depth Map Generation (4 Sources) & Calibration Benchmark.

Compares 4 depth map acquisition methods on Phase 2 best AI character (E2_controlnet_anchored, 64x64px):
  1. dav2_small   : Local Depth Anything V2 Small (Apache-2.0) monocular inverse depth
  2. ai_depth     : ComfyUI SDXL + Canny ControlNet generated grayscale depth pass
  3. gt_base_depth: Exact orthographic depth rendered from known Phase 1 3D base model
  4. manual_depth : Pure CPU deterministic anatomical/distance-transform relief depth

Evaluates Froxel calibration modes (box vs hull + gamma=auto + regions + depthTolerance + hybrid detail)
against no-depth baseline on Voxel IoU, 6-view reprojection IoU, 45-deg silhouette IoU, and depth residual.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib
import trimesh
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vox_io import VIEW_AXES, read_vox, render_orthographic_view, write_empty_palette_vox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import get_comfyui_root

COMFY_PY = get_comfyui_root() / "python_embeded" / "python.exe"
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"
COMFY_URL = "http://127.0.0.1:8188"
SEED = 20260401
VIEWS_6 = ["front", "back", "left", "right", "top", "bottom"]


def _clean_sub_env() -> Dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() not in {"PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"}}


def run_froxel(cmd: List[str]) -> Tuple[int, str, str, float]:
    t0 = time.perf_counter()
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as fout, tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as ferr:
        proc = subprocess.Popen(cmd, stdout=fout, stderr=ferr, text=True)
        proc.wait()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        fout.seek(0)
        ferr.seek(0)
        return proc.returncode, fout.read(), ferr.read(), ms


def comfy_request(method: str, path: str, payload: Optional[bytes] = None) -> Any:
    req = urllib.request.Request(
        f"{COMFY_URL}{path}",
        data=payload,
        method=method,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def queue_and_wait_comfy(wf: Dict[str, Any], out_path: Path, timeout_s: int = 240) -> float:
    t0 = time.perf_counter()
    pid = comfy_request("POST", "/prompt", json.dumps({"prompt": wf}).encode("utf-8"))["prompt_id"]
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        hist = comfy_request("GET", f"/history/{pid}")
        if pid in hist:
            entry = hist[pid]
            if entry.get("status", {}).get("status_str") == "error":
                raise RuntimeError(f"ComfyUI error: {entry.get('status')}")
            for node_out in entry.get("outputs", {}).values():
                if node_out.get("images"):
                    info = node_out["images"][0]
                    qs = urllib.parse.urlencode({
                        "filename": info["filename"],
                        "subfolder": info.get("subfolder", ""),
                        "type": info.get("type", "output"),
                    })
                    with urllib.request.urlopen(f"{COMFY_URL}/view?{qs}", timeout=30) as r:
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_bytes(r.read())
                    return round(time.perf_counter() - t0, 2)
        time.sleep(0.5)
    raise TimeoutError(f"ComfyUI timeout for {pid}")


def generate_ai_depth_maps(depth_root: Path, sil_dir: Path) -> Dict[str, Any]:
    """Depth Source 2: ComfyUI SDXL + Canny ControlNet grayscale depth pass."""
    raw_dir = depth_root / "ai_depth" / "raw_768"
    d64_dir = depth_root / "ai_depth" / "64px"
    raw_dir.mkdir(parents=True, exist_ok=True)
    d64_dir.mkdir(parents=True, exist_ok=True)

    view_desc = {
        "front": "straight front orthographic elevation of chibi knight figure, face and chest closest bright white, arms mid gray, back hair dark gray",
        "back": "straight back orthographic elevation of chibi knight figure, ponytail closest bright white, back armor mid gray, arms darker gray",
        "left": "strict left side profile orthographic elevation of chibi knight figure, nearest shoulder and arm bright white, head and torso smooth rounded gradient, far side dark gray",
        "right": "strict right side profile orthographic elevation of chibi knight figure, nearest shoulder and arm bright white, head and torso smooth rounded gradient, far side dark gray",
        "top": "strict top-down orthographic view of chibi knight figure, top of round head pure bright white, shoulders and arms medium gray, lower skirt and feet dark gray",
        "bottom": "strict bottom-up orthographic view of chibi knight figure, flat soles of boots pure bright white, underside of skirt medium gray, hands and head dark gray",
    }

    timings = {}
    for idx, v in enumerate(VIEWS_6):
        wf = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "waiIllustriousSDXL_v170.safetensors"}},
            "2": {"class_type": "VAELoader", "inputs": {"vae_name": "sdxl_vae_fp16_fix.safetensors"}},
            "3": {"class_type": "ControlNetLoader", "inputs": {"control_net_name": "control-lora-canny-rank128.safetensors"}},
            "4": {"class_type": "LoadImage", "inputs": {"image": f"p2v_guide_{v}.png"}},
            "5": {"class_type": "Canny", "inputs": {"image": ["4", 0], "low_threshold": 0.18, "high_threshold": 0.45}},
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": (
                        f"3d z-buffer depth map, monochrome grayscale depth pass, {view_desc[v]}, "
                        "pure white nearest to camera, dark gray farthest from camera, smooth rounded volumetric height gradient, "
                        "solid pure black background, no color, no lineart, no outlines, no eyes, no facial features, no texture, no cast shadow"
                    ),
                    "clip": ["1", 1],
                },
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {
                    "text": "color, rgb, anime face, eyes, lineart, black outline, ink lines, texture, patterns, specular highlight, white background, text, watermark",
                    "clip": ["1", 1],
                },
            },
            "8": {
                "class_type": "ControlNetApplyAdvanced",
                "inputs": {
                    "positive": ["6", 0],
                    "negative": ["7", 0],
                    "control_net": ["3", 0],
                    "image": ["5", 0],
                    "strength": 0.90,
                    "start_percent": 0.0,
                    "end_percent": 0.92,
                },
            },
            "9": {"class_type": "EmptyLatentImage", "inputs": {"width": 768, "height": 768, "batch_size": 1}},
            "10": {
                "class_type": "KSampler",
                "inputs": {
                    "model": ["1", 0],
                    "seed": SEED + 100 + idx,
                    "steps": 22,
                    "cfg": 6.5,
                    "sampler_name": "euler_ancestral",
                    "scheduler": "normal",
                    "positive": ["8", 0],
                    "negative": ["8", 1],
                    "latent_image": ["9", 0],
                    "denoise": 1.0,
                },
            },
            "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["2", 0]}},
            "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": f"p2v_ph3_aidepth_{v}"}},
        }
        if idx == 0:
            (PROJECT_ROOT / "workflows" / "phase3_ai_depth_canny.json").write_text(json.dumps(wf, indent=2), encoding="utf-8")
        raw_p = raw_dir / f"{v}.png"
        sec = queue_and_wait_comfy(wf, raw_p)
        timings[v] = sec

        # Convert to strict grayscale, normalize inside E2 silhouette mask, save 64x64 RGBA
        im_gray = Image.open(raw_p).convert("L").filter(ImageFilter.GaussianBlur(radius=2.0))
        g64 = np.asarray(im_gray.resize((64, 64), Image.Resampling.BILINEAR), dtype=np.float32)
        m64 = np.asarray(Image.open(sil_dir / f"{v}.png").convert("L")) >= 128
        if m64.any():
            fg = g64[m64]
            lo, hi = float(np.percentile(fg, 2)), float(np.percentile(fg, 98))
            norm = np.clip((g64 - lo) / max(hi - lo, 1e-6), 0.0, 1.0)
        else:
            norm = np.zeros_like(g64)
        luma = np.where(m64, np.round(24.0 + norm * 231.0), 0.0).astype(np.uint8)
        rgba = np.zeros((64, 64, 4), dtype=np.uint8)
        rgba[:, :, 0] = luma
        rgba[:, :, 1] = luma
        rgba[:, :, 2] = luma
        rgba[:, :, 3] = np.where(m64, 255, 0).astype(np.uint8)
        Image.fromarray(rgba, mode="RGBA").save(d64_dir / f"{v}.png")
        print(f"  [AI Depth] {v:6s} ({sec}s)")

    # Free ComfyUI VRAM before Depth Anything V2 CUDA inference
    try:
        comfy_request("POST", "/free", json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8"))
    except Exception:
        pass
    return {"timings_s": timings}


def generate_dav2_depth_maps(depth_root: Path, ben3_dir: Path, sil_dir: Path) -> Dict[str, Any]:
    """Depth Source 1: Local Depth Anything V2 Small (Apache-2.0)."""
    hi_dir = depth_root / "dav2_small" / "hi_768"
    d64_dir = depth_root / "dav2_small" / "64px"
    cmd = [
        str(COMFY_PY),
        str(PROJECT_ROOT / "scripts" / "run_dav2_small.py"),
        "--inputs", *[str(ben3_dir / f"{v}.png") for v in VIEWS_6],
        "--outputs-hi", *[str(hi_dir / f"{v}.png") for v in VIEWS_6],
        "--outputs-64", *[str(d64_dir / f"{v}.png") for v in VIEWS_6],
        "--masks-64", *[str(sil_dir / f"{v}.png") for v in VIEWS_6],
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=_clean_sub_env())
    if res.returncode != 0:
        raise RuntimeError(f"run_dav2_small failed:\n{res.stdout}\n{res.stderr}")
    return json.loads(res.stdout)


def generate_gt_base_depth_maps(depth_root: Path, sil_dir: Path) -> Dict[str, Any]:
    """Depth Source 3: Known 3D base model orthographic depth masked/expanded cleanly to E2 silhouette."""
    src_dir = PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / "64px" / "depth"
    out_dir = depth_root / "gt_base_depth" / "64px"
    out_dir.mkdir(parents=True, exist_ok=True)

    for v in VIEWS_6:
        gt_d = np.asarray(Image.open(src_dir / f"{v}.png").convert("RGBA"))
        m64 = np.asarray(Image.open(sil_dir / f"{v}.png").convert("L")) >= 128
        gt_occ = gt_d[:, :, 3] >= 128
        luma = gt_d[:, :, 0].copy()

        # For boundary pixels where AI E2 silhouette extends 1-2px outside GT base, nearest-fill depth from GT
        extra = m64 & (~gt_occ)
        if extra.any() and gt_occ.any():
            gy, gx = np.nonzero(gt_occ)
            ey, ex = np.nonzero(extra)
            for y, x in zip(ey.tolist(), ex.tolist()):
                dist2 = (gy - y) ** 2 + (gx - x) ** 2
                ni = int(np.argmin(dist2))
                luma[y, x] = gt_d[gy[ni], gx[ni], 0]

        rgba = np.zeros((64, 64, 4), dtype=np.uint8)
        rgba[:, :, 0] = np.where(m64, luma, 0)
        rgba[:, :, 1] = rgba[:, :, 0]
        rgba[:, :, 2] = rgba[:, :, 0]
        rgba[:, :, 3] = np.where(m64, 255, 0).astype(np.uint8)
        Image.fromarray(rgba, mode="RGBA").save(out_dir / f"{v}.png")
    return {"source": str(src_dir), "note": "Exact orthographic depth from Phase 1 3D base model with 1-2px silhouette boundary fill"}


def generate_manual_depth_maps(depth_root: Path, sil_dir: Path) -> Dict[str, Any]:
    """Depth Source 4: Pure CPU analytical/manual distance-transform spherical relief depth (zero neural net)."""
    out_dir = depth_root / "manual_depth" / "64px"
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    for v in VIEWS_6:
        m64 = np.asarray(Image.open(sil_dir / f"{v}.png").convert("L")) >= 128
        ys, xs = np.nonzero(m64)
        bg_ys, bg_xs = np.nonzero(~m64)
        dist = np.zeros((64, 64), dtype=np.float32)
        if len(ys) > 0 and len(bg_ys) > 0:
            # Exact Euclidean distance to nearest background pixel for every foreground pixel
            for y, x in zip(ys.tolist(), xs.tolist()):
                d2 = (bg_ys - y) ** 2 + (bg_xs - x) ** 2
                dist[y, x] = float(np.sqrt(d2.min()))
            # Convert distance-from-edge to spherical dome height: z = sqrt(1 - (1 - d/R)^2)
            # Clamp R per-row/globally at 95th percentile so thin limbs also get gentle curvature
            r_ref = max(float(np.percentile(dist[m64], 95)), 2.0)
            dn = np.clip(dist / r_ref, 0.0, 1.0)
            dome = np.sqrt(np.clip(1.0 - (1.0 - dn) ** 2, 0.0, 1.0))

            # Mild anatomical depth prior per view:
            # On top view, head center is highest (brighter), lower limbs farther;
            # On front/back/sides, spherical dome relief curves edges inward naturally!
            if v == "top":
                yy, xx = np.mgrid[0:64, 0:64]
                r_head = np.sqrt(((xx - 32.0) / 14.0) ** 2 + ((yy - 32.0) / 14.0) ** 2)
                head_boost = np.clip(1.0 - r_head, 0.0, 1.0)
                dome = np.clip(0.45 * dome + 0.55 * head_boost, 0.0, 1.0)
            elif v == "bottom":
                yy, xx = np.mgrid[0:64, 0:64]
                # Boots are closest (near center), arms/shoulders further up
                r_boots = np.sqrt(((xx - 32.0) / 12.0) ** 2 + ((yy - 32.0) / 10.0) ** 2)
                boot_boost = np.clip(1.0 - r_boots, 0.0, 1.0)
                dome = np.clip(0.45 * dome + 0.55 * boot_boost, 0.0, 1.0)
        else:
            dome = np.zeros((64, 64), dtype=np.float32)

        # Map dome [0, 1] -> [128, 255] (rim at middle plane ~0.5 depth, peak at front 0.0!)
        luma = np.where(m64, np.round(118.0 + dome * 137.0), 0.0).astype(np.uint8)
        rgba = np.zeros((64, 64, 4), dtype=np.uint8)
        rgba[:, :, 0] = luma
        rgba[:, :, 1] = luma
        rgba[:, :, 2] = luma
        rgba[:, :, 3] = np.where(m64, 255, 0).astype(np.uint8)
        Image.fromarray(rgba, mode="RGBA").save(out_dir / f"{v}.png")

    return {"ms": round((time.perf_counter() - t0) * 1000.0, 2), "method": "EDT spherical dome + top/bottom height prior"}


def evaluate_vox_against_base(vox_path: Path, color_dir: Path, gt_occ: np.ndarray) -> Dict[str, Any]:
    insp = json.loads(subprocess.check_output([str(FROXEL_EXE), "run", "inspect_document", "--input", str(vox_path)], text=True))
    rec_local, rec_pal, _ = read_vox(vox_path)
    rec_grid = np.zeros((64, 64, 64), dtype=np.uint8)
    if insp["objects"]:
        ox, oy, oz = insp["objects"][0]["position"]
        sx, sy, sz = rec_local.shape
        x1, y1, z1 = min(64, ox + sx), min(64, oy + sy), min(64, oz + sz)
        rec_grid[max(0, ox):x1, max(0, oy):y1, max(0, oz):z1] = rec_local[: x1 - max(0, ox), : y1 - max(0, oy), : z1 - max(0, oz)]

    rec_occ = rec_grid > 0
    inter = int((gt_occ & rec_occ).sum())
    union = int((gt_occ | rec_occ).sum())
    fp = int((rec_occ & ~gt_occ).sum())
    fn = int((gt_occ & ~rec_occ).sum())
    base_iou = round(inter / union, 4) if union > 0 else 0.0

    # 6-view reprojection IoU vs E2 AI inputs
    sil_ious = []
    for v in VIEWS_6:
        in_a = np.asarray(Image.open(color_dir / f"{v}.png").convert("RGBA"))
        rec_img, _ = render_orthographic_view(rec_grid, rec_pal, v)
        rec_a = np.asarray(rec_img)
        im_m = in_a[:, :, 3] >= 128
        rm_m = rec_a[:, :, 3] >= 128
        vi = int((im_m & rm_m).sum())
        vu = int((im_m | rm_m).sum())
        sil_ious.append(vi / vu if vu > 0 else 0.0)

    return {
        "voxels": int(rec_occ.sum()),
        "base_3d_iou": base_iou,
        "fp_vs_base": fp,
        "fn_vs_base": fn,
        "reproj_6view_iou": round(float(np.mean(sil_ious)), 4),
    }


def main() -> None:
    e2_dir = PROJECT_ROOT / "assets" / "generated" / "method_e2_controlnet_anchored"
    ben3_dir = e2_dir / "ben3_rgba"
    color_dir = e2_dir / "pac_64px"
    sil_dir = e2_dir / "silhouettes_64px"
    depth_root = PROJECT_ROOT / "assets" / "generated" / "phase3_depths"
    depth_root.mkdir(parents=True, exist_ok=True)

    print("=== 1. Generating AI Depth Maps (ComfyUI SDXL + Canny) ===")
    ai_meta = generate_ai_depth_maps(depth_root, sil_dir)

    print("\n=== 2. Generating Depth Anything V2 Small (Apache-2.0) Depth Maps ===")
    dav2_meta = generate_dav2_depth_maps(depth_root, ben3_dir, sil_dir)
    print(f"  DAV2 Small loaded in {dav2_meta['load_s']}s on {dav2_meta['device']}")

    print("\n=== 3. Preparing Ground-Truth 3D Base Depth Maps ===")
    gt_meta = generate_gt_base_depth_maps(depth_root, sil_dir)

    print("\n=== 4. Generating Manual / Analytical EDT Relief Depth Maps ===")
    man_meta = generate_manual_depth_maps(depth_root, sil_dir)
    print(f"  Manual EDT depth generated in {man_meta['ms']}ms")

    # Build Depth Maps Visual Comparison Sheet (4 rows x 6 views)
    sources = [
        ("DAV2 Small (Apache-2.0)", depth_root / "dav2_small" / "64px"),
        ("AI Depth (SDXL+Canny)",   depth_root / "ai_depth" / "64px"),
        ("GT 3D Base Depth",        depth_root / "gt_base_depth" / "64px"),
        ("Manual EDT Relief",       depth_root / "manual_depth" / "64px"),
    ]
    cell, pad, lbl_w, hdr_h = 160, 10, 200, 28
    dsheet = Image.new("RGBA", (lbl_w + 6 * (cell + pad) + pad, hdr_h + 4 * (cell + pad) + pad), (24, 26, 32, 255))
    ddraw = ImageDraw.Draw(dsheet)
    for ci, v in enumerate(VIEWS_6):
        ddraw.text((lbl_w + ci * (cell + pad) + 52, 6), v.upper(), fill=(225, 230, 240, 255))
    for ri, (name, ddir) in enumerate(sources):
        y = hdr_h + ri * (cell + pad)
        ddraw.text((10, y + cell // 2 - 8), name, fill=(235, 235, 240, 255))
        for ci, v in enumerate(VIEWS_6):
            x = lbl_w + ci * (cell + pad)
            bg = Image.new("RGBA", (cell, cell), (16, 18, 22, 255))
            dsheet.paste(bg, (x, y))
            im = Image.open(ddir / f"{v}.png").convert("RGBA").resize((cell, cell), Image.Resampling.NEAREST)
            dsheet.alpha_composite(im, (x, y))
    depth_sheet_path = PROJECT_ROOT / "outputs" / "renders" / "phase3_depth_maps_sheet.png"
    dsheet.save(depth_sheet_path)

    # --- 5. Benchmark Froxel Reconstruction across all Depth Configurations ---
    print("\n=== 5. Running Froxel Depth Calibration Benchmark (9 Configs) ===")
    prep = json.loads((PROJECT_ROOT / "reports" / "phase2_preprocess_metrics.json").read_text(encoding="utf-8"))
    pal_rgb = [tuple(c) for c in prep["methods"]["E2_controlnet_anchored"]["consistency"]["palette_rgb"]]
    gt_occ = np.load(PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / "64px" / "gt.npz")["grid"] > 0

    exp_dir = PROJECT_ROOT / "experiments" / "phase3_depth"
    exp_dir.mkdir(parents=True, exist_ok=True)
    tpl_vox = exp_dir / "palette_tpl.vox"
    write_empty_palette_vox(tpl_vox, pal_rgb)

    gt_diag_key = PROJECT_ROOT / "outputs" / "renders" / "female_swordsman" / "64px" / "gt_diag45_key.png"

    configs: List[Tuple[str, str, Optional[str], Dict[str, Any], float]] = [
        ("D0_no_depth",            "No Depth (Phase 2 E2)",      None,            {}, 0.0),
        ("D1a_dav2_box",           "DAV2 naive (box, tol=0)",    "dav2_small",    {"calibrate": "box"}, 0.0),
        ("D1b_dav2_hull_gamma",    "DAV2 (hull+gamma, tol=1)",   "dav2_small",    {"calibrate": "hull", "gamma": "auto"}, 1.0),
        ("D1c_dav2_hull_regions",  "DAV2 (hull+regions, tol=1)", "dav2_small",    {"calibrate": "hull", "gamma": "auto", "regions": True}, 1.0),
        ("D2a_ai_depth_hull",      "AI Depth (hull+reg, tol=1)", "ai_depth",      {"calibrate": "hull", "regions": True}, 1.0),
        ("D2b_hybrid_dav2_ai",     "Hybrid (DAV2+AI detail)",    "dav2_small",    {"calibrate": "hull", "gamma": "auto", "detail_dir": "ai_depth"}, 1.0),
        ("D3a_gt_base_t0",         "GT Base Depth (hull, t=0)",  "gt_base_depth", {"calibrate": "hull"}, 0.0),
        ("D3b_gt_base_t1",         "GT Base Depth (hull, t=1)",  "gt_base_depth", {"calibrate": "hull"}, 1.0),
        ("D4_manual_edt_hull",     "Manual EDT (hull, t=1)",     "manual_depth",  {"calibrate": "hull"}, 1.0),
    ]

    bench_results = []
    preview_tiles = []

    for cid, label, dsrc, dopt, dtol in configs:
        views_arg = []
        for v in VIEWS_6:
            item: Dict[str, Any] = {"view": v, "path": str(color_dir / f"{v}.png"), "background": "alpha"}
            if dsrc is not None:
                d_cfg: Dict[str, Any] = {
                    "path": str(depth_root / dsrc / "64px" / f"{v}.png"),
                    "background": "alpha",
                }
                for k, val in dopt.items():
                    if k == "detail_dir":
                        d_cfg["detail"] = str(depth_root / val / "64px" / f"{v}.png")
                    else:
                        d_cfg[k] = val
                item["depth"] = d_cfg
            views_arg.append(item)

        carve_args: Dict[str, Any] = {
            "views": views_arg,
            "size": [64, 64, 64],
            "origin": [0, 0, 0],
            "slots": list(range(1, len(pal_rgb) + 1)),
            "coverage": 0.5,
            "depthTolerance": dtol,
        }
        a_path = exp_dir / f"{cid}.json"
        vox_out = PROJECT_ROOT / "outputs" / "vox" / f"phase3_{cid}.vox"
        glb_out = PROJECT_ROOT / "outputs" / "glb" / f"phase3_{cid}.glb"
        a_path.write_text(json.dumps(carve_args, indent=2), encoding="utf-8")

        rc, out, err, recon_ms = run_froxel([
            str(FROXEL_EXE), "run", "carve_from_views",
            "--input", str(tpl_vox),
            "--args", str(a_path),
            "--out", str(vox_out),
        ])
        if rc != 0:
            raise RuntimeError(f"Froxel failed on {cid}: {err or out}")
        carve_rep = json.loads(out)

        # Export GLB
        rc_e, out_e, err_e, _ = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh",
            "--input", str(vox_out),
            "--path", str(glb_out),
            "--merge", "true",
        ])
        if rc_e != 0:
            raise RuntimeError(f"export_mesh failed on {cid}: {err_e or out_e}")
        exp_rep = json.loads(out_e)

        # Validate GLB
        gltf = pygltflib.GLTF2().load(str(glb_out))
        scene = trimesh.load(str(glb_out), force="scene")
        tris = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))

        # Evaluate 3D vs base + 6-view reprojection
        ev = evaluate_vox_against_base(vox_out, color_dir, gt_occ)

        # Evaluate 45-degree diagonal silhouette vs GT base
        ov_png = exp_dir / f"diag45_{cid}.png"
        rc_c, out_c, _, _ = run_froxel([
            str(FROXEL_EXE), "run", "compare_silhouette",
            "--input", str(vox_out),
            "--concept", str(gt_diag_key),
            "--path", str(ov_png),
            "--yaw", "-45", "--pitch", "28",
            "--orthographic", "true",
            "--width", "512", "--height", "512",
            "--background", "#ff00ff", "--tolerance", "10", "--align", "fit",
        ])
        diag45_iou = round(float(json.loads(out_c)["iou"]), 4) if rc_c == 0 else None

        # Gather depth calibration diagnostics from Froxel reply
        depth_cal = []
        residuals = []
        carved_total = 0
        for vr in carve_rep.get("views", []):
            dinfo = vr.get("depth")
            if dinfo:
                depth_cal.append({"view": vr["view"], **dinfo})
                if dinfo.get("residual") is not None:
                    residuals.append(float(dinfo["residual"]))
                carved_total += int(dinfo.get("carved", 0))

        mean_res = round(float(np.mean(residuals)), 3) if residuals else None
        row = {
            "id": cid,
            "label": label,
            "depth_source": dsrc,
            "depth_tolerance": dtol,
            "recon_ms": recon_ms,
            **ev,
            "diag45_iou_vs_base": diag45_iou,
            "depth_carved_voxels": carved_total,
            "depth_mean_residual_cells": mean_res,
            "triangles_merged": int(exp_rep["triangles"]),
            "glb_bytes": glb_out.stat().st_size,
            "glb_valid": (gltf.asset.version == "2.0" and tris > 0),
            "depth_calibration": depth_cal,
            "vox_path": str(vox_out),
            "glb_path": str(glb_out),
        }
        bench_results.append(row)
        preview_tiles.append({"path": str(vox_out), "label": f"{cid} (IoU={ev['base_3d_iou']:.3f})"})
        print(
            f"[{cid:22s}] vox={ev['voxels']:5d} base3DIoU={ev['base_3d_iou']:.4f} "
            f"(FP={ev['fp_vs_base']:4d} FN={ev['fn_vs_base']:4d}) "
            f"reproj6={ev['reproj_6view_iou']:.4f} diag45={diag45_iou:.4f} "
            f"carved={carved_total:4d} res={str(mean_res):>5s} tris={exp_rep['triangles']:5d} t={recon_ms:.0f}ms"
        )

    # Render 3x3 45-degree comparison sheet of all 9 depth configs
    s_path = PROJECT_ROOT / "outputs" / "renders" / "phase3_depth_recon_sheet.png"
    s_json = exp_dir / "depth_recon_sheet.json"
    s_json.write_text(json.dumps({
        "path": str(s_path),
        "inputs": preview_tiles,
        "columns": 3,
        "yaw": -45, "pitch": 28,
        "orthographic": True,
        "width": 320, "height": 320,
    }, indent=2), encoding="utf-8")
    run_froxel([str(FROXEL_EXE), "run", "preview", "--args", str(s_json)])

    rep = {
        "ai_depth_meta": ai_meta,
        "dav2_meta": dav2_meta,
        "gt_base_meta": gt_meta,
        "manual_edt_meta": man_meta,
        "depth_maps_sheet": str(depth_sheet_path),
        "depth_recon_sheet": str(s_path),
        "benchmarks": bench_results,
    }
    out_rep = PROJECT_ROOT / "reports" / "phase3_depth_results.json"
    out_rep.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(f"\n=== Phase 3.1 Depth Benchmark Complete -> {out_rep} ===")


if __name__ == "__main__":
    main()
