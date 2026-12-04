r"""Standalone local Depth Anything V2 Small (Apache-2.0) runner.

Must be invoked with ComfyUI's embedded Python (transformers>=5 + CUDA torch):
  <COMFYUI_ROOT>\python_embeded\python.exe scripts\run_dav2_small.py ...

Caches weights strictly inside external\hf_cache (Apache-2.0 only).
Outputs white=near, black=far grayscale PNGs masked by foreground alpha.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HF_CACHE = PROJECT_ROOT / "external" / "hf_cache"
HF_CACHE.mkdir(parents=True, exist_ok=True)
os.environ["HF_HOME"] = str(HF_CACHE)
os.environ["HF_HUB_CACHE"] = str(HF_CACHE / "hub")

import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402
from transformers import AutoImageProcessor, AutoModelForDepthEstimation  # noqa: E402

MODEL_ID = "depth-anything/Depth-Anything-V2-Small-hf"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", nargs="+", required=True, help="Input RGBA PNG paths (high-res BEN3 cutouts)")
    ap.add_argument("--outputs-hi", nargs="+", required=True, help="Output high-res grayscale depth PNGs")
    ap.add_argument("--outputs-64", nargs="+", required=True, help="Output 64x64 masked depth PNGs")
    ap.add_argument("--masks-64", nargs="+", required=True, help="Matching 64x64 silhouette masks")
    args = ap.parse_args()

    t0 = time.perf_counter()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    processor = AutoImageProcessor.from_pretrained(MODEL_ID)
    model = AutoModelForDepthEstimation.from_pretrained(MODEL_ID).to(device).eval()
    load_s = round(time.perf_counter() - t0, 2)

    items = []
    for in_s, hi_s, d64_s, m64_s in zip(args.inputs, args.outputs_hi, args.outputs_64, args.masks_64):
        ts = time.perf_counter()
        im_rgba = Image.open(in_s).convert("RGBA")
        # Composite onto neutral dark gray (24,24,24) so monocular depth sees clear foreground/background separation
        bg = Image.new("RGBA", im_rgba.size, (24, 24, 24, 255))
        im_rgb = Image.alpha_composite(bg, im_rgba).convert("RGB")
        alpha_hi = np.asarray(im_rgba)[:, :, 3] >= 128

        inputs = processor(images=im_rgb, return_tensors="pt").to(device)
        with torch.inference_mode():
            outputs = model(**inputs)
            pred = outputs.predicted_depth  # [1, h, w] — higher value = closer (relative inverse depth)
            pred_up = torch.nn.functional.interpolate(
                pred.unsqueeze(1),
                size=(im_rgba.height, im_rgba.width),
                mode="bicubic",
                align_corners=False,
            )[0, 0].cpu().numpy()

        # Verify polarity & normalize strictly within foreground pixels: white (255)=near, dark (32)=far
        # (keeping far>=32 so dark foreground pixels are never confused with zero/empty background!)
        if alpha_hi.any():
            fg_vals = pred_up[alpha_hi]
            lo = float(np.percentile(fg_vals, 2))
            hi = float(np.percentile(fg_vals, 98))
            span = max(hi - lo, 1e-6)
            norm = np.clip((pred_up - lo) / span, 0.0, 1.0)
        else:
            lo, hi = 0.0, 1.0
            norm = np.zeros_like(pred_up)

        luma_hi = np.where(alpha_hi, np.round(32.0 + norm * 223.0), 0.0).astype(np.uint8)
        out_hi_rgba = np.zeros((im_rgba.height, im_rgba.width, 4), dtype=np.uint8)
        out_hi_rgba[:, :, 0] = luma_hi
        out_hi_rgba[:, :, 1] = luma_hi
        out_hi_rgba[:, :, 2] = luma_hi
        out_hi_rgba[:, :, 3] = np.where(alpha_hi, 255, 0).astype(np.uint8)
        hi_p = Path(hi_s)
        hi_p.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(out_hi_rgba, mode="RGBA").save(hi_p)

        # Downsample cleanly to 64x64 and apply exact 64x64 silhouette mask
        m64 = np.asarray(Image.open(m64_s).convert("L")) >= 128
        # Downsample continuous norm field with bilinear, then normalize & mask to m64
        norm_img = Image.fromarray((norm * 255.0).round().clip(0, 255).astype(np.uint8), mode="L")
        norm_64 = np.asarray(norm_img.resize((64, 64), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
        if m64.any():
            fg64 = norm_64[m64]
            nlo, nhi = float(fg64.min()), float(fg64.max())
            norm_64 = np.clip((norm_64 - nlo) / max(nhi - nlo, 1e-6), 0.0, 1.0)
        luma_64 = np.where(m64, np.round(24.0 + norm_64 * 231.0), 0.0).astype(np.uint8)
        out_64 = np.zeros((64, 64, 4), dtype=np.uint8)
        out_64[:, :, 0] = luma_64
        out_64[:, :, 1] = luma_64
        out_64[:, :, 2] = luma_64
        out_64[:, :, 3] = np.where(m64, 255, 0).astype(np.uint8)
        d64_p = Path(d64_s)
        d64_p.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(out_64, mode="RGBA").save(d64_p)

        items.append({
            "input": in_s,
            "output_64": d64_s,
            "raw_min_p2": round(lo, 4),
            "raw_max_p98": round(hi, 4),
            "polarity": "white_near_inverse_depth",
            "ms": round((time.perf_counter() - ts) * 1000.0, 1),
        })

    if device.type == "cuda":
        del model
        torch.cuda.empty_cache()

    print(json.dumps({
        "model_id": MODEL_ID,
        "license": "Apache-2.0",
        "device": str(device),
        "load_s": load_s,
        "items": items,
    }, indent=2))


if __name__ == "__main__":
    main()
