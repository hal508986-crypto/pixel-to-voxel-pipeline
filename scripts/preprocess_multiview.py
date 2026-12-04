"""Phase 2.3 Automated Multi-View Preprocessing Pipeline.

Stages:
  1. BEN3 foreground cutout (ben3_fp16.safetensors via run_ben3.py)
  2. Turnaround sheet splitting (Method A) + stray speck filtering
  3. Pseudo-pixel grid pitch detection (autocorrelation on color steps)
  4. Shared-scale, shared ground-plane (z=0), horizontally centered alignment
  5. Core pixelization & shared palette unification via pixel-Asset-converter ($PAC_ROOT)
  6. Silhouette extraction, isolated pixel counting, and multi-view inconsistency detection
  7. Downscaling comparison (nearest vs bicubic+quant vs pixel-Asset-converter core vs Froxel pixelate_views)
"""

from __future__ import annotations

import json
import os
import subprocess
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT, get_comfyui_root, get_pac_root

COMFY_PY = get_comfyui_root() / "python_embeded" / "python.exe"
PAC_PY = get_pac_root() / ".venv" / "Scripts" / "python.exe"
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"

VIEWS_6 = ["front", "back", "left", "right", "top", "bottom"]


def connected_components_2d(mask: np.ndarray) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
    """8-connected component labeling on a 2D bool array (pure NumPy/Python fast BFS on coarse or full mask)."""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    comps: List[Dict[str, Any]] = []
    cid = 0
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return labels, comps

    # Fast iterative BFS using flat indices
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if labels[sy, sx] != 0:
            continue
        cid += 1
        q = deque([(sy, sx)])
        labels[sy, sx] = cid
        min_x = max_x = sx
        min_y = max_y = sy
        area = 0
        while q:
            cy, cx = q.popleft()
            area += 1
            if cx < min_x: min_x = cx
            if cx > max_x: max_x = cx
            if cy < min_y: min_y = cy
            if cy > max_y: max_y = cy
            for ny in (cy - 1, cy, cy + 1):
                if 0 <= ny < h:
                    for nx in (cx - 1, cx, cx + 1):
                        if 0 <= nx < w and mask[ny, nx] and labels[ny, nx] == 0:
                            labels[ny, nx] = cid
                            q.append((ny, nx))
        comps.append({
            "id": cid,
            "area": area,
            "bbox": [min_x, min_y, max_x + 1, max_y + 1],
        })
    comps.sort(key=lambda c: c["area"], reverse=True)
    return labels, comps


def remove_small_components(rgba: np.ndarray, min_ratio: float = 0.015) -> Tuple[np.ndarray, int]:
    """Drop stray floating alpha specks smaller than min_ratio of the largest component."""
    alpha = rgba[:, :, 3] >= 128
    if not alpha.any():
        return rgba, 0
    # Downsample mask if huge for instant CC labeling, or run at <=256px and upsample
    h, w = alpha.shape
    scale = max(1, max(h, w) // 256)
    small = alpha[::scale, ::scale]
    labels, comps = connected_components_2d(small)
    if not comps:
        return rgba, 0
    max_area = comps[0]["area"]
    keep_ids = {c["id"] for c in comps if c["area"] >= max(2, int(max_area * min_ratio))}
    keep_small = np.isin(labels, list(keep_ids))
    # Map back to full res
    keep_full = np.repeat(np.repeat(keep_small, scale, axis=0), scale, axis=1)[:h, :w]
    out = rgba.copy()
    dropped_mask = alpha & (~keep_full)
    out[dropped_mask] = 0
    out[out[:, :, 3] < 128] = 0
    out[out[:, :, 3] >= 128, 3] = 255
    return out, int(dropped_mask.sum())


def split_turnaround_sheet(rgba_path: Path, out_dir: Path) -> Dict[str, Any]:
    """Split a horizontal multi-view turnaround sheet into separate views by column projection + CC."""
    out_dir.mkdir(parents=True, exist_ok=True)
    im = Image.open(rgba_path).convert("RGBA")
    arr = np.asarray(im)
    alpha = arr[:, :, 3] >= 128
    h, w = alpha.shape

    # Column occupancy profile with small gap closing (up to 10px)
    col_occ = alpha.sum(axis=0) > max(3, int(h * 0.01))
    # Find horizontal intervals
    raw_spans: List[List[int]] = []
    in_span = False
    start = 0
    for x in range(w):
        if col_occ[x] and not in_span:
            in_span = True
            start = x
        elif not col_occ[x] and in_span:
            in_span = False
            raw_spans.append([start, x])
    if in_span:
        raw_spans.append([start, w])

    # Merge spans separated by <= 14px
    merged: List[List[int]] = []
    for s, e in raw_spans:
        if merged and s - merged[-1][1] <= 14:
            merged[-1][1] = e
        else:
            merged.append([s, e])

    # Keep spans with significant pixel area (>= 15% of largest span area)
    span_areas = [int(alpha[:, s:e].sum()) for s, e in merged]
    max_a = max(span_areas) if span_areas else 0
    valid_spans = [(s, e, a) for (s, e), a in zip(merged, span_areas) if a >= max(50, int(max_a * 0.15))]

    # Map left-to-right spans to expected turnaround order
    if len(valid_spans) >= 4:
        # Take the 4 largest spans sorted left-to-right
        top4 = sorted(sorted(valid_spans, key=lambda t: t[2], reverse=True)[:4], key=lambda t: t[0])
        names = ["front", "right", "back", "left"]
        chosen = list(zip(names, top4))
    elif len(valid_spans) == 3:
        names = ["front", "right", "back"]
        chosen = list(zip(names, valid_spans))
    elif len(valid_spans) == 2:
        names = ["front", "right"]
        chosen = list(zip(names, valid_spans))
    else:
        # Fallback: split equally into 4 vertical strips
        sw = w // 4
        names = ["front", "right", "back", "left"]
        chosen = [(n, (i * sw, (i + 1) * sw, int(alpha[:, i * sw : (i + 1) * sw].sum()))) for i, n in enumerate(names)]

    crops_info: Dict[str, Any] = {}
    for name, (x0, x1, area) in chosen:
        sub = arr[:, x0:x1].copy()
        sub, _ = remove_small_components(sub, min_ratio=0.02)
        ys, xs = np.nonzero(sub[:, :, 3] >= 128)
        if len(ys) == 0:
            continue
        by0, by1 = int(ys.min()), int(ys.max()) + 1
        bx0, bx1 = int(xs.min()), int(xs.max()) + 1
        crop_img = Image.fromarray(sub[by0:by1, bx0:bx1], mode="RGBA")
        # Pad into square preserving aspect
        side = max(crop_img.width, crop_img.height)
        sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sq.paste(crop_img, ((side - crop_img.width) // 2, side - crop_img.height))
        out_p = out_dir / f"{name}.png"
        sq.save(out_p)
        crops_info[name] = {
            "path": str(out_p),
            "sheet_crop_xywh": [x0 + bx0, by0, bx1 - bx0, by1 - by0],
            "fg_pixels": int((sub[:, :, 3] >= 128).sum()),
        }

    return {
        "detected_spans": len(valid_spans),
        "assigned_views": list(crops_info.keys()),
        "crops": crops_info,
    }


def detect_pixel_grid_pitch(im: Image.Image, min_pitch: int = 2, max_pitch: int = 32) -> Dict[str, Any]:
    """Estimate native pixel-grid cell pitch of a pseudo-pixel-art image via gradient autocorrelation."""
    rgba = np.asarray(im.convert("RGBA"))
    mask = rgba[:, :, 3] >= 128
    if mask.sum() < 64:
        return {"pitch_x": 1.0, "pitch_y": 1.0, "strength_x": 0.0, "strength_y": 0.0, "is_pseudo_pixel": False}

    ys, xs = np.nonzero(mask)
    crop = rgba[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1, :3].astype(np.float32)
    if crop.shape[0] < max_pitch * 3 or crop.shape[1] < max_pitch * 3:
        return {"pitch_x": 1.0, "pitch_y": 1.0, "strength_x": 0.0, "strength_y": 0.0, "is_pseudo_pixel": False}

    # Horizontal and vertical color step profiles
    gx = np.abs(np.diff(crop, axis=1)).mean(axis=(0, 2))
    gy = np.abs(np.diff(crop, axis=0)).mean(axis=(1, 2))

    def best_period(sig: np.ndarray) -> Tuple[float, float]:
        s = sig - sig.mean()
        denom = float(np.dot(s, s))
        if denom < 1e-6:
            return 1.0, 0.0
        ac = np.correlate(s, s, mode="full")[len(s) - 1 :] / denom
        hi = min(max_pitch, len(ac) - 2)
        if hi < 3:
            return 1.0, 0.0
        # Require a true local peak (higher than both neighbors) so smooth gradients don't fake lag=2
        best_lag = 1.0
        best_val = 0.0
        for k in range(max(3, min_pitch), hi + 1):
            if ac[k] > ac[k - 1] and ac[k] >= ac[k + 1] and ac[k] > best_val:
                best_val = float(ac[k])
                best_lag = float(k)
        return best_lag, round(best_val, 4)

    px, sx = best_period(gx)
    py, sy = best_period(gy)
    is_pseudo = (sx >= 0.15 and sy >= 0.15 and px >= 3 and py >= 3)
    return {
        "pitch_x": px,
        "pitch_y": py,
        "strength_x": sx,
        "strength_y": sy,
        "is_pseudo_pixel": is_pseudo,
    }


def align_views_shared_scale(
    view_paths: Dict[str, Path],
    out_dir: Path,
    work_canvas: int = 256,
    preserve_canvas: bool = False,
) -> Tuple[Dict[str, Path], Dict[str, Any]]:
    """Align all views onto a shared-scale square canvas grounded at bottom (z=0).

    - If preserve_canvas=True (e.g., 3D ControlNet Method E), views already share the exact 3D camera frame:
      we only clean specks, binarize alpha, and resize to work_canvas while keeping exact relative position/scale!
    - Otherwise (unconstrained AI views):
      - Elevation views (front, back, left, right) share identical vertical height (target_h = 90% of canvas)
        and are grounded at z=0 (bottom_margin = 0) and centered horizontally.
      - Plan views (top, bottom) are scaled to match the normalized front width (along X) and side width (along Y),
        centered in the canvas.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned: Dict[str, np.ndarray] = {}
    bboxes: Dict[str, Tuple[int, int, int, int]] = {}
    specks_removed: Dict[str, int] = {}

    for v, p in view_paths.items():
        arr = np.asarray(Image.open(p).convert("RGBA"))
        c_arr, dropped = remove_small_components(arr, min_ratio=0.015)
        specks_removed[v] = dropped
        cleaned[v] = c_arr
        ys, xs = np.nonzero(c_arr[:, :, 3] >= 128)
        if len(ys) > 0:
            bboxes[v] = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)

    aligned_paths: Dict[str, Path] = {}
    meta: Dict[str, Any] = {"preserve_canvas": preserve_canvas, "specks_removed": specks_removed, "bboxes_raw": {}}

    if preserve_canvas:
        # Compute global vertical shift so front's bottom lands exactly at ground (z=0)
        ref_v = "front" if "front" in bboxes else next(iter(bboxes))
        src_h, src_w = cleaned[ref_v].shape[:2]
        # Keep exact canvas coordinates so front/back/left/right/top/bottom stay 3D-locked!
        for v, arr in cleaned.items():
            im = Image.fromarray(arr, mode="RGBA")
            if im.size != (work_canvas, work_canvas):
                im = im.resize((work_canvas, work_canvas), Image.Resampling.BILINEAR)
                a = np.asarray(im).copy()
                a[a[:, :, 3] < 128] = 0
                a[a[:, :, 3] >= 128, 3] = 255
                im = Image.fromarray(a, mode="RGBA")
            out_p = out_dir / f"{v}.png"
            im.save(out_p)
            aligned_paths[v] = out_p
            if v in bboxes:
                meta["bboxes_raw"][v] = list(bboxes[v])
        return aligned_paths, meta

    # Unconstrained AI views: normalize elevation views to a common height grounded at bottom
    elev_views = [v for v in ["front", "back", "left", "right"] if v in bboxes]
    target_h = int(round(work_canvas * 0.90))
    front_norm_w = int(round(work_canvas * 0.60))
    side_norm_w = int(round(work_canvas * 0.45))

    for v in elev_views:
        x0, y0, x1, y1 = bboxes[v]
        bw, bh = x1 - x0, y1 - y0
        meta["bboxes_raw"][v] = [x0, y0, x1, y1]
        scale = min(target_h / max(bh, 1), (work_canvas * 0.90) / max(bw, 1))
        # Use target_h scale for height lock across all elevation views, clamping width only if exceeding canvas
        scale_h = target_h / max(bh, 1)
        nw = min(work_canvas - 4, max(1, int(round(bw * scale_h))))
        nh = min(work_canvas - 2, max(1, int(round(bh * scale_h))))
        crop = Image.fromarray(cleaned[v][y0:y1, x0:x1], mode="RGBA")
        resample = Image.Resampling.NEAREST if max(bw, bh) <= 64 else Image.Resampling.BILINEAR
        resized = crop.resize((nw, nh), resample)
        ra = np.asarray(resized).copy()
        ra[ra[:, :, 3] < 128] = 0
        ra[ra[:, :, 3] >= 128, 3] = 255
        resized = Image.fromarray(ra, mode="RGBA")

        canvas = Image.new("RGBA", (work_canvas, work_canvas), (0, 0, 0, 0))
        left_x = (work_canvas - nw) // 2
        top_y = work_canvas - nh  # Grounded at z=0!
        canvas.alpha_composite(resized, (left_x, top_y))
        out_p = out_dir / f"{v}.png"
        canvas.save(out_p)
        aligned_paths[v] = out_p
        if v == "front":
            front_norm_w = nw
        elif v in ("left", "right"):
            side_norm_w = nw

    # Plan views (top, bottom): fit into (front_norm_w, side_norm_w) centered
    for v in [vv for vv in ["top", "bottom"] if vv in bboxes]:
        x0, y0, x1, y1 = bboxes[v]
        bw, bh = x1 - x0, y1 - y0
        meta["bboxes_raw"][v] = [x0, y0, x1, y1]
        scale = min(front_norm_w / max(bw, 1), side_norm_w / max(bh, 1))
        nw = min(work_canvas - 4, max(1, int(round(bw * scale))))
        nh = min(work_canvas - 4, max(1, int(round(bh * scale))))
        crop = Image.fromarray(cleaned[v][y0:y1, x0:x1], mode="RGBA")
        resample = Image.Resampling.NEAREST if max(bw, bh) <= 64 else Image.Resampling.BILINEAR
        resized = crop.resize((nw, nh), resample)
        ra = np.asarray(resized).copy()
        ra[ra[:, :, 3] < 128] = 0
        ra[ra[:, :, 3] >= 128, 3] = 255
        resized = Image.fromarray(ra, mode="RGBA")

        canvas = Image.new("RGBA", (work_canvas, work_canvas), (0, 0, 0, 0))
        canvas.alpha_composite(resized, ((work_canvas - nw) // 2, (work_canvas - nh) // 2))
        out_p = out_dir / f"{v}.png"
        canvas.save(out_p)
        aligned_paths[v] = out_p

    return aligned_paths, meta


def count_isolated_pixels(mask: np.ndarray) -> int:
    """Count opaque pixels with zero 4-connected opaque neighbors."""
    padded = np.pad(mask, 1, mode="constant", constant_values=False)
    neigh = (
        padded[:-2, 1:-1].astype(np.int32)
        + padded[2:, 1:-1].astype(np.int32)
        + padded[1:-1, :-2].astype(np.int32)
        + padded[1:-1, 2:].astype(np.int32)
    )
    return int((mask & (neigh == 0)).sum())


def analyze_multiview_consistency(views_64: Dict[str, Path], sil_dir: Path) -> Dict[str, Any]:
    """Compute cross-view dimensional & flipped-silhouette consistency metrics and save binary silhouettes."""
    sil_dir.mkdir(parents=True, exist_ok=True)
    masks: Dict[str, np.ndarray] = {}
    dims: Dict[str, Dict[str, Any]] = {}
    palette_set = set()

    for v, p in views_64.items():
        arr = np.asarray(Image.open(p).convert("RGBA"))
        m = arr[:, :, 3] >= 128
        masks[v] = m
        # Save binary silhouette PNG
        sil_img = Image.fromarray((m.astype(np.uint8) * 255), mode="L")
        sil_img.save(sil_dir / f"{v}.png")

        ys, xs = np.nonzero(m)
        if len(ys) > 0:
            bw = int(xs.max() - xs.min() + 1)
            bh = int(ys.max() - ys.min() + 1)
            ground_gap = int((arr.shape[0] - 1) - ys.max())
            for rgb in np.unique(arr[m, :3], axis=0):
                palette_set.add(tuple(int(c) for c in rgb))
        else:
            bw = bh = 0
            ground_gap = arr.shape[0]
        dims[v] = {
            "width": bw,
            "height": bh,
            "pixels": int(m.sum()),
            "ground_gap_px": ground_gap,
            "isolated_pixels": count_isolated_pixels(m),
        }

    def pct_diff(a: int, b: int) -> float:
        mx = max(a, b, 1)
        return round(abs(a - b) / mx * 100.0, 2)

    def flipped_iou(m1: np.ndarray, m2: np.ndarray) -> float:
        m2f = m2[:, ::-1]
        inter = int((m1 & m2f).sum())
        union = int((m1 | m2f).sum())
        return round(inter / union, 4) if union > 0 else 0.0

    checks: Dict[str, Any] = {}
    warnings: List[str] = []

    if "front" in masks and "back" in masks:
        fb_iou = flipped_iou(masks["front"], masks["back"])
        fb_h = pct_diff(dims["front"]["height"], dims["back"]["height"])
        fb_w = pct_diff(dims["front"]["width"], dims["back"]["width"])
        checks["front_vs_back"] = {"flipped_silhouette_iou": fb_iou, "height_diff_pct": fb_h, "width_diff_pct": fb_w}
        if fb_iou < 0.75:
            warnings.append(f"front-back flipped silhouette IoU low ({fb_iou:.3f})")

    if "left" in masks and "right" in masks:
        lr_iou = flipped_iou(masks["left"], masks["right"])
        lr_h = pct_diff(dims["left"]["height"], dims["right"]["height"])
        lr_w = pct_diff(dims["left"]["width"], dims["right"]["width"])
        checks["left_vs_right"] = {"flipped_silhouette_iou": lr_iou, "height_diff_pct": lr_h, "width_diff_pct": lr_w}
        if lr_iou < 0.75:
            warnings.append(f"left-right flipped silhouette IoU low ({lr_iou:.3f})")

    if "front" in dims and "right" in dims:
        fs_h = pct_diff(dims["front"]["height"], dims["right"]["height"])
        checks["front_vs_right_height_diff_pct"] = fs_h
        if fs_h > 5.0:
            warnings.append(f"front-right height mismatch ({fs_h}%)")

    if "front" in dims and "top" in dims:
        ft_w = pct_diff(dims["front"]["width"], dims["top"]["width"])
        checks["front_vs_top_width_diff_pct"] = ft_w
        if ft_w > 10.0:
            warnings.append(f"front-top width mismatch ({ft_w}%)")

    if "right" in dims and "top" in dims:
        st_l = pct_diff(dims["right"]["width"], dims["top"]["height"])
        checks["side_width_vs_top_height_diff_pct"] = st_l
        if st_l > 15.0:
            warnings.append(f"side-top depth mismatch ({st_l}%)")

    # Composite consistency score in [0, 1]
    score_terms = []
    if "front_vs_back" in checks:
        score_terms.append(checks["front_vs_back"]["flipped_silhouette_iou"])
    if "left_vs_right" in checks:
        score_terms.append(checks["left_vs_right"]["flipped_silhouette_iou"])
    if "front_vs_right_height_diff_pct" in checks:
        score_terms.append(max(0.0, 1.0 - checks["front_vs_right_height_diff_pct"] / 100.0))
    if "front_vs_top_width_diff_pct" in checks:
        score_terms.append(max(0.0, 1.0 - checks["front_vs_top_width_diff_pct"] / 100.0))

    return {
        "view_count": len(views_64),
        "unified_palette_colors": len(palette_set),
        "palette_rgb": [list(c) for c in sorted(palette_set)],
        "per_view": dims,
        "checks": checks,
        "consistency_score": round(float(np.mean(score_terms)), 4) if score_terms else 0.0,
        "warnings": warnings,
    }


def _clean_sub_env() -> Dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() not in {"PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"}}


def run_ben3_batch(in_paths: List[Path], out_paths: List[Path]) -> Dict[str, Any]:
    cmd = [
        str(COMFY_PY),
        str(PROJECT_ROOT / "scripts" / "run_ben3.py"),
        "--inputs", *[str(p) for p in in_paths],
        "--outputs", *[str(p) for p in out_paths],
        "--alpha-threshold", "128",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=_clean_sub_env())
    if res.returncode != 0:
        raise RuntimeError(f"run_ben3 failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout)


def run_pac_batch(
    in_paths: List[Path],
    out_paths: List[Path],
    work_dir: Path,
    pixelization: str = "region",
    palette: int = 16,
) -> Dict[str, Any]:
    cmd = [
        str(PAC_PY),
        str(PROJECT_ROOT / "scripts" / "run_pac_core.py"),
        "--inputs", *[str(p) for p in in_paths],
        "--outputs", *[str(p) for p in out_paths],
        "--work-dir", str(work_dir),
        "--canvas", "64",
        "--palette", str(palette),
        "--pixelization", pixelization,
        "--input-mode", "pre_aligned",
        "--detail-level", "detailed",
        "--shared-palette",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=_clean_sub_env())
    if res.returncode != 0:
        raise RuntimeError(f"run_pac_core failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout)


def run_downscale_comparison(samples: List[Tuple[str, Path, Path]]) -> Dict[str, Any]:
    """Compare nearest, bicubic+quant, pixel-Asset-converter core, and Froxel pixelate_views on generated art."""
    cmp_dir = PROJECT_ROOT / "experiments" / "phase2_downscale_cmp"
    cmp_dir.mkdir(parents=True, exist_ok=True)
    report: Dict[str, Any] = {}
    tiles_rows = []

    for label, aligned_png, pac_png in samples:
        im_src = Image.open(aligned_png).convert("RGBA")
        # 1. Simple nearest
        im_near = im_src.resize((64, 64), Image.Resampling.NEAREST)
        a_n = np.asarray(im_near).copy()
        a_n[a_n[:, :, 3] < 128] = 0
        a_n[a_n[:, :, 3] >= 128, 3] = 255
        im_near = Image.fromarray(a_n, mode="RGBA")
        p_near = cmp_dir / f"{label}_nearest.png"
        im_near.save(p_near)

        # 2. Bicubic + MedianCut 16
        im_bic = im_src.resize((64, 64), Image.Resampling.BICUBIC)
        ab = np.asarray(im_bic).copy()
        bm = ab[:, :, 3] >= 128
        ab[~bm] = 0
        ab[bm, 3] = 255
        if bm.any():
            q = Image.fromarray(ab[:, :, :3][bm].reshape(1, -1, 3), mode="RGB").quantize(
                colors=16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
            ).convert("RGB")
            ab[:, :, :3][bm] = np.asarray(q).reshape(-1, 3)
        im_bic_q = Image.fromarray(ab, mode="RGBA")
        p_bic = cmp_dir / f"{label}_bicubic_q16.png"
        im_bic_q.save(p_bic)

        # 3. pixel-Asset-converter core (already compiled)
        im_pac = Image.open(pac_png).convert("RGBA")

        # 4. Froxel pixelate_views (single front view)
        p_frox_png = cmp_dir / f"{label}_froxel_pix.png"
        frox_args = {
            "views": [{"view": "front", "path": str(aligned_png), "background": "alpha"}],
            "size": [64, 64, 64],
            "colors": 16,
            "png": str(p_frox_png),
            "pngScale": 1,
        }
        frox_json = cmp_dir / f"{label}_froxel_pix.json"
        frox_json.write_text(json.dumps(frox_args), encoding="utf-8")
        fr = subprocess.run(
            [str(FROXEL_EXE), "run", "pixelate_views", "--args", str(frox_json)],
            capture_output=True, text=True, check=True,
        )
        fr_rep = json.loads(fr.stdout)
        # Reconstruct 64x64 RGBA from Froxel rows/legend for exact metrics
        v0 = fr_rep["views"][0]
        rows = v0["rows"]
        leg = v0["legend"]
        rh, rw = len(rows), len(rows[0]) if rows else 0
        f_arr = np.zeros((64, 64, 4), dtype=np.uint8)
        ox = max(0, (64 - rw) // 2)
        oy = max(0, 64 - rh)
        for ry, row in enumerate(rows):
            for rx, ch in enumerate(row):
                if ch in leg and 0 <= oy + ry < 64 and 0 <= ox + rx < 64:
                    hx = leg[ch].lstrip("#")
                    f_arr[oy + ry, ox + rx] = [int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), 255]
        im_frox = Image.fromarray(f_arr, mode="RGBA")
        im_frox.save(cmp_dir / f"{label}_froxel_64.png")

        def stats(im: Image.Image) -> Dict[str, Any]:
            arr = np.asarray(im.convert("RGBA"))
            m = arr[:, :, 3] >= 128
            cols = len(np.unique(arr[m, :3], axis=0)) if m.any() else 0
            return {
                "fg_pixels": int(m.sum()),
                "colors": cols,
                "isolated_pixels": count_isolated_pixels(m),
            }

        report[label] = {
            "nearest": stats(im_near),
            "bicubic_quant16": stats(im_bic_q),
            "pixel_asset_converter": stats(im_pac),
            "froxel_pixelate_views": stats(im_frox),
        }
        tiles_rows.append((label, [
            ("Source", im_src.resize((256, 256), Image.Resampling.BILINEAR)),
            ("Nearest 64px", im_near.resize((256, 256), Image.Resampling.NEAREST)),
            ("Bicubic+Q16", im_bic_q.resize((256, 256), Image.Resampling.NEAREST)),
            ("PAC Core (region)", im_pac.resize((256, 256), Image.Resampling.NEAREST)),
            ("Froxel pixelate", im_frox.resize((256, 256), Image.Resampling.NEAREST)),
        ]))

    # Render visual comparison sheet
    cols_n = 5
    cell = 256
    pad = 12
    lbl_h = 26
    sheet_w = cols_n * (cell + pad) + pad
    sheet_h = len(tiles_rows) * (cell + lbl_h + pad) + pad
    sheet = Image.new("RGBA", (sheet_w, sheet_h), (28, 30, 36, 255))
    draw = ImageDraw.Draw(sheet)
    for r_idx, (row_lbl, imgs) in enumerate(tiles_rows):
        for c_idx, (col_lbl, im) in enumerate(imgs):
            x = pad + c_idx * (cell + pad)
            y = pad + r_idx * (cell + lbl_h + pad)
            # Checkerboard backdrop for transparency visibility
            bg = Image.new("RGBA", (cell, cell), (42, 44, 52, 255))
            sheet.paste(bg, (x, y))
            sheet.alpha_composite(im.convert("RGBA"), (x, y))
            draw.text((x + 4, y + cell + 4), f"{row_lbl}: {col_lbl}", fill=(235, 235, 240, 255))

    sheet_out = PROJECT_ROOT / "outputs" / "renders" / "phase2_downscale_comparison.png"
    sheet_out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_out)
    report["comparison_sheet"] = str(sheet_out)
    return report


def main() -> None:
    gen_root = PROJECT_ROOT / "assets" / "generated"
    all_metrics: Dict[str, Any] = {"methods": {}}

    method_specs = [
        ("A_sheet",               "method_a_sheet",               True,  True,  False, "region"),
        ("B_ref",                 "method_b_ref",                 True,  False, False, "region"),
        ("C_illust",              "method_c_illust",              True,  False, False, "region"),
        ("D1_sdxl_pixel",         "method_d1_sdxl_pixel",         True,  False, False, "region"),
        ("D2_rdflow64",           "method_d2_rdflow64",           False, False, False, "nearest"),
        ("E1_controlnet_t2i",     "method_e1_controlnet",         True,  False, True,  "region"),
        ("E2_controlnet_anchored","method_e2_controlnet_anchored",True,  False, True,  "region"),
    ]

    downscale_samples: List[Tuple[str, Path, Path]] = []

    for m_key, folder, need_ben3, is_sheet, preserve_canvas, pac_mode in method_specs:
        m_dir = gen_root / folder
        raw_dir = m_dir / "raw"
        if not raw_dir.exists():
            print(f"[SKIP] {m_key}: {raw_dir} not found")
            continue
        print(f"\n=== Preprocessing {m_key} ===")
        cut_dir = m_dir / "ben3_rgba"
        split_dir = m_dir / "split_views"
        aligned_dir = m_dir / "aligned_256"
        pac_dir = m_dir / "pac_64px"
        sil_dir = m_dir / "silhouettes_64px"
        pac_work = PROJECT_ROOT / "experiments" / "pac_work" / m_key

        entry: Dict[str, Any] = {"folder": str(m_dir), "used_ben3": need_ben3, "pac_mode": pac_mode}

        # 1. BEN3 foreground cutout
        if is_sheet:
            raw_sheet = raw_dir / "sheet.png"
            cut_sheet = cut_dir / "sheet.png"
            entry["ben3"] = run_ben3_batch([raw_sheet], [cut_sheet])
            # 2. Split sheet into views
            split_info = split_turnaround_sheet(cut_sheet, split_dir)
            entry["sheet_split"] = split_info
            view_src_map = {v: Path(info["path"]) for v, info in split_info["crops"].items()}
        else:
            avail_views = [v for v in VIEWS_6 if (raw_dir / f"{v}.png").exists()]
            if need_ben3:
                ins = [raw_dir / f"{v}.png" for v in avail_views]
                outs = [cut_dir / f"{v}.png" for v in avail_views]
                entry["ben3"] = run_ben3_batch(ins, outs)
                view_src_map = {v: cut_dir / f"{v}.png" for v in avail_views}
            else:
                view_src_map = {v: raw_dir / f"{v}.png" for v in avail_views}

        # 3. Pseudo-pixel grid pitch detection (on front view)
        if "front" in view_src_map:
            entry["grid_detection_front"] = detect_pixel_grid_pitch(Image.open(view_src_map["front"]))
            print(f"  Grid detection (front): {entry['grid_detection_front']}")

        # 4. Shared-scale & ground-plane alignment
        work_sz = 64 if pac_mode == "nearest" else 256
        aligned_map, align_meta = align_views_shared_scale(
            view_src_map, aligned_dir, work_canvas=work_sz, preserve_canvas=preserve_canvas
        )
        entry["alignment"] = align_meta

        # 5. Core pixel-Asset-converter compilation with unified shared palette
        v_order = list(aligned_map.keys())
        pac_in = [aligned_map[v] for v in v_order]
        pac_out = [pac_dir / f"{v}.png" for v in v_order]
        pac_res = run_pac_batch(pac_in, pac_out, work_dir=pac_work, pixelization=pac_mode, palette=16)
        entry["pac"] = pac_res
        views_64 = {v: pac_dir / f"{v}.png" for v in v_order}

        # 6. Multi-view consistency & silhouette analysis
        cons = analyze_multiview_consistency(views_64, sil_dir)
        entry["consistency"] = cons
        print(
            f"  Views={v_order} | SharedPalette={cons['unified_palette_colors']} | "
            f"Consistency={cons['consistency_score']:.4f} | Warnings={cons['warnings']}"
        )

        # Collect downscale comparison samples (C, D1, E2 front views)
        if m_key in ("C_illust", "D1_sdxl_pixel", "E2_controlnet_anchored") and "front" in aligned_map:
            downscale_samples.append((m_key, aligned_map["front"], views_64["front"]))

        all_metrics["methods"][m_key] = entry

    # 7. Head-to-head downscale comparison
    if downscale_samples:
        print("\n=== Running Downscale Method Comparison (Nearest vs Bicubic+Q16 vs PAC Core vs Froxel) ===")
        all_metrics["downscale_comparison"] = run_downscale_comparison(downscale_samples)

    out_json = PROJECT_ROOT / "reports" / "phase2_preprocess_metrics.json"
    out_json.write_text(json.dumps(all_metrics, indent=2), encoding="utf-8")
    print(f"\n=== Preprocessing Complete -> {out_json} ===")


if __name__ == "__main__":
    main()
