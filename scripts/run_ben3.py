"""Standalone CLI wrapper for local ComfyUI-BEN3 (ben3_fp16.safetensors).

Must be invoked with ComfyUI's embedded Python:
  <COMFYUI_ROOT>\python_embeded\python.exe scripts\run_ben3.py --inputs a.png b.png --out-dir out/
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import get_comfyui_root

_COMFY = get_comfyui_root()
BEN3_NODE_DIR = _COMFY / "ComfyUI" / "custom_nodes" / "ComfyUI-BEN3"
BEN3_WEIGHTS = _COMFY / "ComfyUI" / "models" / "background_removal" / "ben3_fp16.safetensors"

sys.path.insert(0, str(BEN3_NODE_DIR))
from ben3_runtime import BEN3Runner  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", nargs="+", required=True, help="Input image paths")
    ap.add_argument("--outputs", nargs="+", required=True, help="Matching output RGBA PNG paths")
    ap.add_argument("--image-size", type=int, default=1024)
    ap.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    ap.add_argument("--alpha-threshold", type=int, default=0, help="If >0, binarize alpha at threshold")
    args = ap.parse_args()

    if len(args.inputs) != len(args.outputs):
        raise SystemExit("--inputs and --outputs must have the same length")

    t0 = time.perf_counter()
    if args.device == "cpu":
        dev = torch.device("cpu")
        prec = "fp32"
    elif args.device == "cuda":
        dev = torch.device("cuda")
        prec = "fp16"
    else:
        # Use CUDA if enough free VRAM (>= 1.2GB), else fallback cleanly to CPU
        if torch.cuda.is_available():
            free_b, _ = torch.cuda.mem_get_info()
            if free_b >= 1_200_000_000:
                dev = torch.device("cuda")
                prec = "fp16"
            else:
                dev = torch.device("cpu")
                prec = "fp32"
        else:
            dev = torch.device("cpu")
            prec = "fp32"

    runner = BEN3Runner(
        checkpoint_path=BEN3_WEIGHTS,
        precision=prec,
        image_size=args.image_size,
        device=dev,
    )
    load_s = round(time.perf_counter() - t0, 2)

    results = []
    for in_p_str, out_p_str in zip(args.inputs, args.outputs):
        in_p = Path(in_p_str)
        out_p = Path(out_p_str)
        out_p.parent.mkdir(parents=True, exist_ok=True)

        ts = time.perf_counter()
        im = Image.open(in_p).convert("RGB")
        arr = np.asarray(im, dtype=np.float32) / 255.0
        tensor = torch.from_numpy(arr).unsqueeze(0)  # [1, H, W, 3]
        rgba_t, mask_t = runner.remove_background(tensor, batch_size=1, background="transparent")
        rgba_np = (rgba_t[0].numpy() * 255.0).round().clip(0, 255).astype(np.uint8)
        if args.alpha_threshold > 0:
            a = np.where(rgba_np[:, :, 3] >= args.alpha_threshold, 255, 0).astype(np.uint8)
            rgba_np[:, :, 3] = a
            rgba_np[a == 0, :3] = 0
        Image.fromarray(rgba_np, mode="RGBA").save(out_p)
        fg_ratio = float((rgba_np[:, :, 3] >= 128).mean())
        results.append({
            "input": str(in_p),
            "output": str(out_p),
            "size": [im.width, im.height],
            "fg_ratio": round(fg_ratio, 4),
            "ms": round((time.perf_counter() - ts) * 1000.0, 1),
        })

    if dev.type == "cuda":
        del runner
        torch.cuda.empty_cache()

    print(json.dumps({
        "device": str(dev),
        "precision": prec,
        "weights": str(BEN3_WEIGHTS),
        "load_s": load_s,
        "items": results,
    }, indent=2))


if __name__ == "__main__":
    main()
