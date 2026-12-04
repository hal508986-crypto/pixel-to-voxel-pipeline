"""Core wrapper calling pixel-Asset-converter (pixel_tile_compiler) read-only via PAC_ROOT.

Invoked via pixel-Asset-converter's own .venv Python so we reuse its exact deterministic
region-aware pixelizer, character detail simplifier, cluster/diagonal cleanup, and palette
quantizer without duplicating or modifying the upstream repository.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Tuple

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import get_pac_root

PAC_SRC = get_pac_root() / "src"
sys.path.insert(0, str(PAC_SRC))

from pixel_tile_compiler.config import CanvasSpec, compiler_config_for_purpose  # noqa: E402
from pixel_tile_compiler.pipeline.compiler import PixelTileCompiler  # noqa: E402
from pixel_tile_compiler.pixelizer.palette import extract_palette, quantize_palette  # noqa: E402


def compute_shared_palette(images: List[Image.Image], budget: int) -> Tuple[Tuple[int, int, int], ...]:
    """Extract a single deterministic shared palette across all visible pixels of all views."""
    visible_chunks = []
    for im in images:
        rgba = np.asarray(im.convert("RGBA"))
        mask = rgba[:, :, 3] >= 128
        if mask.any():
            visible_chunks.append(rgba[:, :, :3][mask])
    if not visible_chunks:
        return ((128, 128, 128),)
    all_rgb = np.concatenate(visible_chunks, axis=0)
    # Build a synthetic 1-row RGBA image of all visible pixels to reuse PAC's exact deterministic MedianCut extractor
    synth = np.zeros((1, len(all_rgb), 4), dtype=np.uint8)
    synth[0, :, :3] = all_rgb
    synth[0, :, 3] = 255
    return extract_palette(Image.fromarray(synth, mode="RGBA"), budget=budget)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", nargs="+", required=True, help="Pre-aligned RGBA input PNG paths")
    ap.add_argument("--outputs", nargs="+", required=True, help="Output compiled PNG paths")
    ap.add_argument("--work-dir", required=True, help="Working directory for PAC intermediate artifacts")
    ap.add_argument("--canvas", type=int, default=64)
    ap.add_argument("--palette", type=int, default=16)
    ap.add_argument("--detail-level", default="detailed", choices=["sparse", "balanced", "detailed"])
    ap.add_argument("--pixelization", default="region", choices=["region", "nearest"])
    ap.add_argument("--input-mode", default="pre_aligned", choices=["pre_aligned", "single_frame"])
    ap.add_argument("--shared-palette", action="store_true", help="Unify palette across all input views")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    if len(args.inputs) != len(args.outputs):
        raise SystemExit("--inputs and --outputs must match in length")

    work_root = Path(args.work_dir)
    work_root.mkdir(parents=True, exist_ok=True)
    compiler = PixelTileCompiler()

    # Pass 1: if shared-palette is requested, run region pixelization first without palette lock,
    # then extract one unified deterministic palette across all views and compile with palette_colors locked!
    pil_inputs = [Image.open(p).convert("RGBA") for p in args.inputs]
    shared_pal: Tuple[Tuple[int, int, int], ...] | None = None

    if args.shared_palette:
        pre_imgs: List[Image.Image] = []
        for idx, (in_p, im) in enumerate(zip(args.inputs, pil_inputs)):
            pass1_dir = work_root / f"pass1_{idx:02d}"
            cfg1 = compiler_config_for_purpose(
                "character",
                output_root=pass1_dir,
                canvas=CanvasSpec(args.canvas, args.canvas),
                palette_budget=args.palette,
                seed=args.seed,
                background_mode="alpha",
                outline_color="off",
                pixelization_mode=args.pixelization,
                character_input_mode=args.input_mode,
                character_detail_level=args.detail_level,
                quantize_enabled=False,
                debug_enabled=False,
            )
            res1 = compiler.compile_image(im, cfg1, source_name=Path(in_p))
            pre_imgs.append(Image.open(res1.final_path).convert("RGBA"))
        shared_pal = compute_shared_palette(pre_imgs, budget=args.palette)

    items_out = []
    for idx, (in_p, out_p, im) in enumerate(zip(args.inputs, args.outputs, pil_inputs)):
        item_dir = work_root / f"view_{idx:02d}"
        cfg = compiler_config_for_purpose(
            "character",
            output_root=item_dir,
            canvas=CanvasSpec(args.canvas, args.canvas),
            palette_budget=args.palette,
            palette_colors=shared_pal,
            seed=args.seed,
            background_mode="alpha",
            outline_color="off",
            pixelization_mode=args.pixelization,
            character_input_mode=args.input_mode,
            character_detail_level=args.detail_level,
            quantize_enabled=True,
            debug_enabled=False,
        )
        res = compiler.compile_image(im, cfg, source_name=Path(in_p))
        final_img = Image.open(res.final_path).convert("RGBA")
        # Guarantee exact palette conformance after cluster/diagonal cleanup
        if shared_pal is not None:
            final_img = quantize_palette(final_img, budget=args.palette, palette_colors=shared_pal)
        out_path = Path(out_p)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        final_img.save(out_path)

        items_out.append({
            "input": str(in_p),
            "output": str(out_path),
            "baseline_nearest": str(item_dir / "baseline_nearest.png"),
            "baseline_bicubic_quantized": str(item_dir / "baseline_bicubic_quantized.png"),
            "actual_palette_count": res.metrics.actual_palette_count,
            "isolated_pixel_count": res.metrics.isolated_pixel_count,
            "micro_cluster_count": res.metrics.micro_cluster_count,
        })

    print(json.dumps({
        "canvas": args.canvas,
        "palette_budget": args.palette,
        "pixelization": args.pixelization,
        "detail_level": args.detail_level,
        "shared_palette": [list(c) for c in shared_pal] if shared_pal else None,
        "items": items_out,
    }, indent=2))


if __name__ == "__main__":
    main()
