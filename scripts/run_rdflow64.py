"""Method D2: Native 64x64 transparent pixel art generation via locally cached RD Flow 64.

Must be invoked with ComfyUI's embedded Python:
  <COMFYUI_ROOT>\python_embeded\python.exe scripts\run_rdflow64.py

Follows rd-flow-64-comfy SKILL.md caption guidelines:
  - 120-160 word natural present-tense English descriptions
  - Includes 'The background is transparent.'
  - Omits forbidden tokens ('pixel art', '64x64', 'sprite')
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import get_comfyui_root

RDFLOW_DIR = get_comfyui_root() / "ComfyUI" / "custom_nodes" / "rd-flow-64"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEED = 20260401

sys.path.insert(0, str(RDFLOW_DIR))
from rdflow import Pipeline  # noqa: E402

BASE_CHAR = (
    "A compact chibi medieval fantasy female knight about three heads tall with a large round head and small body. "
    "She has warm chestnut brown hair with neat straight bangs framing her forehead and a thick ponytail tied at the back with a small crimson ribbon. "
    "She wears a pale silver steel breastplate and small rounded silver shoulder guards over a dark navy blue tunic and short pleated navy skirt. "
    "A thin bright gold belt sits around her waist, a small red scarf wraps her neck, and she wears dark navy leather boots. "
    "She stands upright in a symmetrical neutral A-pose with both arms angled slightly away from her sides, empty open pale hands with no weapon, and both boots planted flat and slightly apart on level ground. "
    "The lighting is completely flat and even with minimal shading, crisp dark outlines, and a clean limited color palette. "
    "The full figure is centered horizontally with her boots near the bottom edge and small clean margins around the frame. "
    "The background is transparent."
)

VIEW_PREFIXES = {
    "front": (
        "Strict orthographic front elevation facing straight toward the viewer with no perspective distortion. "
        "Her fair face shows two clear dark navy eyes with small white highlights and a calm neutral expression. "
    ),
    "back": (
        "Strict orthographic rear elevation seen directly from behind with no perspective distortion and no face visible. "
        "The back of her chestnut brown hair, the red hair tie, and her thick ponytail hanging down the center of her back over the silver armor and navy tunic are clearly visible. "
    ),
    "left": (
        "Strict orthographic left side profile facing directly toward the left edge of the frame with no perspective distortion. "
        "One dark navy eye is visible in side profile under her brown bangs, her chestnut ponytail trails behind her head to the right, and her arm hangs straight down along the side of her silver chestplate and navy skirt. "
    ),
    "right": (
        "Strict orthographic right side profile facing directly toward the right edge of the frame with no perspective distortion. "
        "One dark navy eye is visible in side profile under her brown bangs, her chestnut ponytail trails behind her head to the left, and her arm hangs straight down along the side of her silver chestplate and navy skirt. "
    ),
    "top": (
        "Strict orthographic top-down plan view looking straight down from directly above the top of her head with no perspective distortion. "
        "The round crown of her chestnut brown hair fills the center with the red ribbon and ponytail extending upward toward the top edge, her silver shoulder guards sit to the left and right, and her hands extend slightly outward in an A-pose. "
    ),
    "bottom": (
        "Strict orthographic bottom-up view looking straight up from directly beneath her feet with no perspective distortion. "
        "The flat soles of her two dark navy boots sit side by side in the center with the circular underside of her navy skirt around them and her two small open hands extending slightly to the left and right. "
    ),
}


def main() -> None:
    out_dir = PROJECT_ROOT / "assets" / "generated" / "method_d2_rdflow64" / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    # Keep text encoder on CPU so VRAM usage stays tiny (<1GB) alongside RTX 3070 8GB
    pipe = Pipeline.load(text_device="cpu", model_device="cuda", precision="auto")
    load_s = round(time.perf_counter() - t0, 2)
    print(f"[RD Flow 64] Loaded in {load_s}s ({pipe.placement})")

    log = {"seed": SEED, "load_s": load_s, "placement": str(pipe.placement), "views": {}}
    for view, prefix in VIEW_PREFIXES.items():
        caption = prefix + BASE_CHAR
        ts = time.perf_counter()
        imgs = pipe(caption, n=1, seed=SEED, transparent=True, steps=16, guidance=4.0)
        im = imgs[0].convert("RGBA")
        out_p = out_dir / f"{view}.png"
        im.save(out_p)
        sec = round(time.perf_counter() - ts, 2)
        log["views"][view] = {"output": str(out_p), "size": [im.width, im.height], "seconds": sec}
        print(f"  [D2 RD Flow 64] {view:6s} -> {im.width}x{im.height} ({sec}s)")

    rep = PROJECT_ROOT / "reports" / "phase2_d2_rdflow64_log.json"
    rep.write_text(json.dumps(log, indent=2), encoding="utf-8")
    print("=== Method D2 (RD Flow 64) Complete ===")


if __name__ == "__main__":
    main()
