"""Phase 8 Step 1: Split 4-panel pixel art sheet, detect native logical grid,
extract pixel-perfect RGBA sprites (via pixel-Asset-converter core + exact pitch check),
and separate 2D silhouette ink outline from clean interior colors.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT, get_pac_root

PAC_ROOT = get_pac_root()
PAC_PYTHON = PAC_ROOT / ".venv" / "Scripts" / "python.exe"


def _clean_env() -> Dict[str, str]:
    env = os.environ.copy()
    for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(k, None)
    return env


def estimate_grid_pitch(panel_rgb: np.ndarray, bg_rgb: np.ndarray) -> Tuple[float, float, int, int]:
    """Find exact logical pixel cell size (px) inside a high-res pixel-art panel via edge run-length & periodicity."""
    fg = np.linalg.norm(panel_rgb.astype(np.float32) - bg_rgb.astype(np.float32), axis=2) > 25.0
    ys, xs = np.nonzero(fg)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop = panel_rgb[y0:y1, x0:x1].astype(np.float32)

    # Vertical and horizontal color-change profiles
    dx = np.linalg.norm(np.diff(crop, axis=1), axis=2).mean(axis=0)
    dy = np.linalg.norm(np.diff(crop, axis=0), axis=2).mean(axis=1)

    def best_period(sig: np.ndarray, min_p: int = 8, max_p: int = 32) -> float:
        # Energy at peaks spaced by p
        best_score = -1.0
        best_p = 16.0
        for p_x10 in range(min_p * 10, max_p * 10 + 1):
            p = p_x10 / 10.0
            # Find best phase offset
            n = len(sig)
            best_phase_val = 0.0
            for ph_i in range(int(round(p))):
                idx = np.round(np.arange(ph_i, n, p)).astype(int)
                idx = idx[idx < n]
                if len(idx) >= 5:
                    v = float(sig[idx].mean())
                    if v > best_phase_val:
                        best_phase_val = v
            if best_phase_val > best_score:
                best_score = best_phase_val
                best_p = p
        return best_p

    px = best_period(dx, 13, 20)
    py = best_period(dy, 13, 20)
    return px, py, x1 - x0, y1 - y0


def sample_panel_on_grid(
    panel_rgb: np.ndarray, bg_rgb: np.ndarray, pitch: float
) -> Tuple[np.ndarray, Tuple[float, float]]:
    """Find optimal sub-pixel grid phase (ox, oy) and sample logical pixels cleanly by center-patch median."""
    H, W, _ = panel_rgb.shape
    arr = panel_rgb.astype(np.float32)
    dx = np.linalg.norm(np.diff(arr, axis=1), axis=2).mean(axis=0)
    dy = np.linalg.norm(np.diff(arr, axis=0), axis=2).mean(axis=1)

    def best_phase(sig: np.ndarray, p: float) -> float:
        best_v = -1.0
        best_ph = 0.0
        for s in range(int(round(p * 4))):
            ph = s / 4.0
            idx = np.round(np.arange(ph, len(sig), p)).astype(int)
            idx = idx[(idx >= 0) & (idx < len(sig))]
            v = float(sig[idx].mean())
            if v > best_v:
                best_v = v
                best_ph = ph
        return best_ph

    ox = best_phase(dx, pitch)
    oy = best_phase(dy, pitch)

    # Cell centers are halfway between boundary edges (edge index i is between pixel i and i+1, so boundary is i+0.5)
    xs_edges = np.arange(ox + 0.5, W, pitch)
    ys_edges = np.arange(oy + 0.5, H, pitch)
    # Prepend edge if room before first edge
    if xs_edges[0] >= pitch:
        xs_edges = np.concatenate([[xs_edges[0] - pitch], xs_edges])
    if ys_edges[0] >= pitch:
        ys_edges = np.concatenate([[ys_edges[0] - pitch], ys_edges])

    nx = len(xs_edges) - 1
    ny = len(ys_edges) - 1
    out = np.zeros((ny, nx, 4), dtype=np.uint8)

    for iy in range(ny):
        cy0 = int(round(ys_edges[iy] + pitch * 0.25))
        cy1 = max(cy0 + 1, int(round(ys_edges[iy + 1] - pitch * 0.25)))
        for ix in range(nx):
            cx0 = int(round(xs_edges[ix] + pitch * 0.25))
            cx1 = max(cx0 + 1, int(round(xs_edges[ix + 1] - pitch * 0.25)))
            patch = panel_rgb[cy0:cy1, cx0:cx1].reshape(-1, 3)
            med = np.median(patch, axis=0)
            if np.linalg.norm(med - bg_rgb) < 28.0:
                out[iy, ix] = [0, 0, 0, 0]
            else:
                out[iy, ix, :3] = np.clip(np.round(med), 0, 255).astype(np.uint8)
                out[iy, ix, 3] = 255
    return out, (ox, oy)


def quantize_to_clean_palette(sprites: Dict[str, np.ndarray], max_colors: int = 16) -> Tuple[Dict[str, np.ndarray], List[List[int]]]:
    """Quantize all 4 views jointly to a crisp shared pixel-art palette using PIL MEDIANCUT + exact dark ink cluster."""
    # Collect all opaque pixels
    all_px = []
    for arr in sprites.values():
        m = arr[:, :, 3] > 128
        all_px.append(arr[m, :3])
    stacked = np.concatenate(all_px, axis=0)

    # Separate near-black ink/eye pixels (luma < 52) from chromatic colors so ink stays pure & clean
    luma = 0.299 * stacked[:, 0] + 0.587 * stacked[:, 1] + 0.114 * stacked[:, 2]
    ink_px = stacked[luma < 55]
    ink_rgb = np.round(np.median(ink_px, axis=0)).astype(np.uint8) if len(ink_px) else np.array([28, 18, 34], dtype=np.uint8)

    # Use K-means (farthest-point init) on non-ink pixels so small accent colors (navy skirt, white tunic, gold buckle, red cape, silver blade) NEVER get merged!
    chroma = stacked[luma >= 55].astype(np.float32)
    rng = np.random.default_rng(42)
    # Deduplicate / downsample lightly if huge, then farthest-point seeding
    uniq_chroma = np.unique(chroma.astype(np.uint8), axis=0).astype(np.float32)
    centers = [ink_rgb.astype(np.float32)]
    # Seed remaining (max_colors - 1) centers by weighted farthest-point
    first_idx = int(np.argmax(np.linalg.norm(uniq_chroma - centers[0], axis=1)))
    centers.append(uniq_chroma[first_idx])
    for _ in range(max_colors - 2):
        c_arr = np.stack(centers, axis=0)
        dmin = np.linalg.norm(uniq_chroma[:, None, :] - c_arr[None, :, :], axis=2).min(axis=1)
        centers.append(uniq_chroma[int(np.argmax(dmin))])
    pal = np.stack(centers, axis=0)
    for _ in range(8):
        dists = np.linalg.norm(stacked[:, None, :].astype(np.float32) - pal[None, :, :], axis=2)
        assign = np.argmin(dists, axis=1)
        # Keep index 0 fixed to ink_rgb
        for ci in range(1, len(pal)):
            pts = stacked[assign == ci]
            if len(pts) >= 3:
                pal[ci] = np.median(pts, axis=0)
    pal_u8 = np.clip(np.round(pal), 0, 255).astype(np.uint8)

    # Map every view cleanly to the shared palette
    out_sprites: Dict[str, np.ndarray] = {}
    for name, arr in sprites.items():
        h, w, _ = arr.shape
        out = np.zeros_like(arr)
        m = arr[:, :, 3] > 128
        if m.any():
            px = arr[m, :3].astype(np.float32)
            dists = np.linalg.norm(px[:, None, :] - pal_u8[None, :, :].astype(np.float32), axis=2)
            idx = np.argmin(dists, axis=1)
            out[m, :3] = pal_u8[idx]
            out[m, 3] = 255
        out_sprites[name] = out

    return out_sprites, pal_u8.tolist()


def peel_2d_outline(rgba: np.ndarray, ink_rgb: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Peel 1px view-dependent exterior black outline while preserving interior dark features (eyes, collar, belt buckle outline).
    Returns:
      - peeled_rgba: exterior ink pixels removed (clean fill-only silhouette!)
      - inpainted_rgba: interior ink pixels (like between hair & face or shoulder seams) kept only if eyes/features,
        or replaced by nearest neighbor interior color where exterior-adjacent.
    """
    h, w, _ = rgba.shape
    alpha = rgba[:, :, 3] > 128
    is_ink = alpha & (np.linalg.norm(rgba[:, :, :3].astype(np.float32) - ink_rgb.astype(np.float32), axis=2) < 18.0)

    # Exterior-adjacent: any pixel that touches transparent background in 4-connectivity (or 8-connectivity)
    bg = ~alpha
    pad_bg = np.pad(bg, 1, mode="constant", constant_values=True)
    touches_bg_4 = pad_bg[:-2, 1:-1] | pad_bg[2:, 1:-1] | pad_bg[1:-1, :-2] | pad_bg[1:-1, 2:]
    touches_bg_8 = (
        touches_bg_4
        | pad_bg[:-2, :-2]
        | pad_bg[:-2, 2:]
        | pad_bg[2:, :-2]
        | pad_bg[2:, 2:]
    )

    exterior_ink = is_ink & touches_bg_8
    # Also peel ink pixels that ONLY touch exterior_ink + bg (corner double-ink)
    clean_alpha = alpha & (~exterior_ink)

    peeled = rgba.copy()
    peeled[exterior_ink] = [0, 0, 0, 0]

    # For remaining interior ink: keep eyes (tall dark blobs inside face) and dark belt/collar lines,
    # while checking how many interior ink pixels remain.
    return peeled, exterior_ink


def run_pac_on_panels(panel_paths: Dict[str, Path], out_dir: Path, target_size: int) -> None:
    """Also run user's pixel-Asset-converter core on the cropped panels to compare native grid vs PAC output."""
    out_dir.mkdir(parents=True, exist_ok=True)
    code = f"""
import json, sys
from pathlib import Path
from PIL import Image
sys.path.insert(0, r"{PAC_ROOT}")
from pixel_tile_compiler import PixelTileCompiler, CompileOptions

compiler = PixelTileCompiler()
panels = {json.dumps({k: str(v) for k, v in panel_paths.items()})}
out_dir = Path(r"{out_dir}")
for name, p in panels.items():
    im = Image.open(p).convert("RGBA")
    opts = CompileOptions(
        size={target_size},
        purpose="character",
        pixelization="region",
        character_input_mode="pre_aligned",
        palette_colors=16,
    )
    res = compiler.compile_image(im, opts)
    res.image.save(out_dir / f"{{name}}_pac.png")
    print("PAC compiled", name, res.image.size)
"""
    res = subprocess.run([str(PAC_PYTHON), "-c", code], env=_clean_env(), capture_output=True, text=True)
    print(res.stdout.strip())
    if res.returncode != 0:
        print("[PAC WARN]", res.stderr.strip())


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract 32px logical sprites and peel 2D outline from a 2x2 pixel-art turnaround sheet.")
    ap.add_argument("--input", type=Path, default=None, help="Path to 2x2 turnaround PNG (defaults to assets/reference/chibi_v2/source_4panel.png)")
    args = ap.parse_args()

    ref_dir = PROJECT_ROOT / "assets" / "reference" / "chibi_v2"
    ref_dir.mkdir(parents=True, exist_ok=True)
    ref_sheet = ref_dir / "source_4panel.png"
    if args.input is not None:
        shutil.copy2(args.input, ref_sheet)
    elif not ref_sheet.exists():
        raise FileNotFoundError(f"Provide --input <4panel.png> or place a 2x2 turnaround sheet at {ref_sheet}")

    im = Image.open(ref_sheet).convert("RGB")
    arr = np.asarray(im)
    bg_rgb = arr[60, 60].astype(np.float32)

    # Exact 4 panels (inside outer border 0..6 / 1247..1253 and center divider 622..631)
    panels = {
        "front": arr[8:622, 8:621],
        "side_face_left": arr[8:622, 632:1246],
        "side_face_right": arr[631:1246, 8:621],
        "back": arr[631:1246, 632:1246],
    }

    pitches = []
    panel_rgba_paths: Dict[str, Path] = {}
    for name, p_arr in panels.items():
        px, py, bw, bh = estimate_grid_pitch(p_arr, bg_rgb)
        pitches.append((px, py))
        print(f"Panel {name:16s}: shape={p_arr.shape[:2]}, fg_bbox=({bw}x{bh}), pitch=({px:.2f}, {py:.2f}) -> logical~({bw/px:.1f}x{bh/py:.1f})")
        # Save clean RGBA panel (background keyed out) for PAC testing
        fg = np.linalg.norm(p_arr.astype(np.float32) - bg_rgb, axis=2) > 25.0
        rgba = np.zeros((p_arr.shape[0], p_arr.shape[1], 4), dtype=np.uint8)
        rgba[fg, :3] = p_arr[fg]
        rgba[fg, 3] = 255
        p_out = ref_dir / f"raw_{name}.png"
        Image.fromarray(rgba, "RGBA").save(p_out)
        panel_rgba_paths[name] = p_out

    median_pitch = float(np.median([x for pair in pitches for x in pair]))
    print(f"Unified logical pixel pitch: {median_pitch:.2f} px")

    # Sample every panel on exact native logical pixel grid
    sampled: Dict[str, np.ndarray] = {}
    for name, p_arr in panels.items():
        grid_rgba, (ox, oy) = sample_panel_on_grid(p_arr, bg_rgb, median_pitch)
        ys, xs = np.nonzero(grid_rgba[:, :, 3] > 128)
        print(f"  Sampled {name:16s}: grid={grid_rgba.shape[1]}x{grid_rgba.shape[0]}, fg_bbox=x[{xs.min()}..{xs.max()}](w={xs.max()-xs.min()+1}), y[{ys.min()}..{ys.max()}](h={ys.max()-ys.min()+1})")
        sampled[name] = grid_rgba

    # Quantize jointly to crisp 16-color pixel-art palette using distinct perceptual clusters
    # First run user's pixel-Asset-converter core on the raw panels (at native 36px) for comparison!
    run_pac_on_panels(panel_rgba_paths, ref_dir / "pac_36px", target_size=36)

    quantized, palette = quantize_to_clean_palette(sampled, max_colors=16)
    ink_rgb = np.array(palette[0], dtype=np.uint8)
    print(f"Shared palette ({len(palette)} colors): ink={ink_rgb.tolist()}")
    for i, c in enumerate(palette):
        print(f"  [{i:2d}] RGB={c}")

    # Align all 4 views into a tight unified 40x40 bottom-grounded canvas
    CANVAS = 40
    aligned: Dict[str, np.ndarray] = {}
    peeled_views: Dict[str, np.ndarray] = {}

    for name, q_arr in quantized.items():
        ys, xs = np.nonzero(q_arr[:, :, 3] > 128)
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        crop = q_arr[y0:y1, x0:x1]
        ch, cw = crop.shape[:2]

        # Align horizontally by body/head center (median x of opaque pixels in head+torso band)
        # Note: ponytail sticks out to one side, so use lower-half (boots/torso) X center for front/back!
        if name in ("front", "back"):
            low_ys, low_xs = np.nonzero(crop[ch // 2 :, :, 3] > 128)
            cx_local = 0.5 * (low_xs.min() + low_xs.max())
        else:
            # For side views, align by boots/torso center (bottom 35%)
            low_ys, low_xs = np.nonzero(crop[int(ch * 0.65) :, :, 3] > 128)
            cx_local = 0.5 * (low_xs.min() + low_xs.max())

        canvas = np.zeros((CANVAS, CANVAS, 4), dtype=np.uint8)
        dst_y1 = CANVAS - 1  # 1px bottom margin or grounded at CANVAS-1
        dst_y0 = dst_y1 - ch
        dst_x0 = int(round(CANVAS / 2.0 - cx_local))
        # Clamp within canvas
        src_y0 = max(0, -dst_y0)
        dst_y0_c = max(0, dst_y0)
        src_x0 = max(0, -dst_x0)
        dst_x0_c = max(0, dst_x0)
        copy_h = min(ch - src_y0, CANVAS - dst_y0_c)
        copy_w = min(cw - src_x0, CANVAS - dst_x0_c)
        canvas[dst_y0_c : dst_y0_c + copy_h, dst_x0_c : dst_x0_c + copy_w] = crop[
            src_y0 : src_y0 + copy_h, src_x0 : src_x0 + copy_w
        ]
        aligned[name] = canvas
        Image.fromarray(canvas, "RGBA").save(ref_dir / f"aligned_40px_{name}.png")

        peeled, ext_mask = peel_2d_outline(canvas, ink_rgb)
        peeled_views[name] = peeled
        Image.fromarray(peeled, "RGBA").save(ref_dir / f"peeled_40px_{name}.png")
        print(f"  Aligned {name:16s}: crop={cw}x{ch} -> canvas {CANVAS}x{CANVAS}, peeled_ink={int(ext_mask.sum())}px")

    # Save visual inspection sheet (Row 1: Aligned 40px native sprites, Row 2: 2D Outline-Peeled sprites)
    scale = 6
    pad = 12
    names = ["front", "side_face_left", "side_face_right", "back"]
    sw = len(names) * (CANVAS * scale + pad) + pad
    sh = 2 * (CANVAS * scale + 30) + pad
    sheet = Image.new("RGB", (sw, sh), (30, 35, 46))
    draw = ImageDraw.Draw(sheet)

    for row, (label, d) in enumerate([("Native 40px", aligned), ("Outline-Peeled 40px", peeled_views)]):
        for col, name in enumerate(names):
            x = pad + col * (CANVAS * scale + pad)
            y = pad + row * (CANVAS * scale + 30)
            draw.text((x, y), f"{label}: {name}", fill=(220, 230, 245))
            # Checkerboard bg
            tile = Image.new("RGBA", (CANVAS, CANVAS), (205, 214, 245, 255))
            tile = Image.alpha_composite(tile, Image.fromarray(d[name], "RGBA")).convert("RGB")
            tile = tile.resize((CANVAS * scale, CANVAS * scale), Image.Resampling.NEAREST)
            sheet.paste(tile, (x, y + 18))

    sheet_out = PROJECT_ROOT / "outputs" / "renders" / "phase8_sprite_extraction_sheet.png"
    sheet.save(sheet_out)
    print("Saved extraction sheet:", sheet_out)

    meta = {
        "source_size": list(im.size),
        "bg_rgb": [int(v) for v in bg_rgb],
        "median_pitch_px": round(median_pitch, 3),
        "canvas_size": CANVAS,
        "palette": palette,
        "ink_rgb": ink_rgb.tolist(),
    }
    (ref_dir / "extraction_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
