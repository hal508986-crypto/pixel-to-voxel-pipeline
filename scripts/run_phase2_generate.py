"""Phase 2 Multi-View Generation via Existing Local ComfyUI API (Methods A, B, C, D1, E1, E2).

Does NOT modify any existing ComfyUI workflows, models, or settings.
Saves clean, reproducible ComfyUI API workflow JSONs into pixel-to-voxel-pipeline/workflows/
and saves all generated raw PNGs + metadata into pixel-to-voxel-pipeline/assets/generated/.
"""

from __future__ import annotations

import io
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageFilter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
COMFY_URL = "http://127.0.0.1:8188"
SEED = 20260401

CKPT_SDXL = "waiIllustriousSDXL_v170.safetensors"
VAE_SDXL = "sdxl_vae_fp16_fix.safetensors"
VAE_PIXEL = "pixelateX8VAEForSDXL_v10.safetensors"
LORA_FLAT_COLOR = "FlatColorILf.safetensors"
LORA_FLAT_SHADE = "flat_shading.safetensors"
LORA_PIXEL = "8.0-sprite pixel art style by skormino.safetensors"
CN_CANNY = "control-lora-canny-rank128.safetensors"

# Shared character DNA for deformed medieval fantasy female swordsman (2.5-3 heads tall, A-pose, no weapon)
CHAR_DNA = (
    "chibi, 2.5 heads tall, 3 heads tall, deformed anime game character, solo, 1girl, "
    "medieval fantasy female knight swordsman, chestnut brown hair, front bangs, high ponytail with red ribbon, "
    "clear dark blue anime eyes, light silver steel breastplate and shoulder pauldrons, "
    "navy blue tunic and pleated mini skirt, gold waist belt, red neck scarf, dark navy leather boots, "
    "standing upright in clean A-pose, arms angled slightly away from body, empty open hands, no weapon, no sword, "
    "orthographic technical reference, flat colors, cel shading, minimal shading, even unlit lighting, "
    "simple clean shapes, isolated on solid pure white background, no shadow on ground, full body"
)

NEG_PROMPT = (
    "weapon, sword, blade, shield, holding object, text, watermark, signature, logo, label, border, frame, "
    "grid lines, background objects, scenery, floor shadow, drop shadow, cast shadow, dramatic lighting, "
    "rim light, gradient shading, photorealistic, 3d render, perspective distortion, dynamic pose, "
    "arms crossed, arms behind back, cropped, cut off, extra limbs, multiple girls, blurry, low quality, worst quality"
)

VIEW_PROMPTS: Dict[str, str] = {
    "front":  "straight front view, facing directly forward, symmetrical standing pose, looking straight ahead",
    "back":   "straight back view, seen directly from behind, facing directly away, back of ponytail and armor visible, no face",
    "left":   "strict left side profile view, facing directly to the left, orthographic side silhouette, one eye in profile, ponytail behind head",
    "right":  "strict right side profile view, facing directly to the right, orthographic side silhouette, one eye in profile, ponytail behind head",
    "top":    "strict top-down orthographic view from directly above head, looking straight down at crown of brown hair, ponytail extending up, shoulders and arms spread slightly in A-pose",
    "bottom": "strict bottom-up orthographic view from directly below boots, soles of two dark navy boots and underside of navy skirt and spread hands visible",
}


def comfy_request(method: str, path: str, payload: Optional[bytes] = None, content_type: str = "application/json") -> Any:
    req = urllib.request.Request(
        f"{COMFY_URL}{path}",
        data=payload,
        method=method,
        headers={"Content-Type": content_type} if payload is not None else {},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_image_to_comfy(local_path: Path, remote_name: str) -> str:
    boundary = "----P2VBoundary7MA4YWxkTrZu0gW"
    data = local_path.read_bytes()
    parts = [
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="image"; filename="{remote_name}"\r\n'.encode(),
        b"Content-Type: image/png\r\n\r\n",
        data,
        b"\r\n",
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="type"\r\n\r\ninput\r\n',
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n',
        f"--{boundary}--\r\n".encode(),
    ]
    body = b"".join(parts)
    res = comfy_request("POST", "/upload/image", body, content_type=f"multipart/form-data; boundary={boundary}")
    return str(res["name"])


def queue_and_wait(workflow: Dict[str, Any], out_path: Path, timeout_s: int = 240) -> Dict[str, Any]:
    t0 = time.perf_counter()
    res = comfy_request("POST", "/prompt", json.dumps({"prompt": workflow}).encode("utf-8"))
    pid = res["prompt_id"]
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        hist = comfy_request("GET", f"/history/{pid}")
        if pid in hist:
            entry = hist[pid]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI error for {pid}: {json.dumps(status)}")
            outputs = entry.get("outputs", {})
            for node_out in outputs.values():
                if "images" in node_out and node_out["images"]:
                    img_info = node_out["images"][0]
                    qs = urllib.parse.urlencode({
                        "filename": img_info["filename"],
                        "subfolder": img_info.get("subfolder", ""),
                        "type": img_info.get("type", "output"),
                    })
                    with urllib.request.urlopen(f"{COMFY_URL}/view?{qs}", timeout=30) as r:
                        raw = r.read()
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(raw)
                    return {
                        "prompt_id": pid,
                        "output": str(out_path),
                        "seconds": round(time.perf_counter() - t0, 2),
                    }
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for ComfyUI prompt {pid}")


def free_comfy_memory() -> None:
    try:
        comfy_request("POST", "/free", json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8"))
    except Exception:
        pass


def build_sdxl_workflow(
    positive: str,
    negative: str,
    width: int = 768,
    height: int = 768,
    seed: int = SEED,
    steps: int = 24,
    cfg: float = 6.5,
    vae_name: str = VAE_SDXL,
    loras: Optional[List[Tuple[str, float, float]]] = None,
    init_image: Optional[str] = None,
    denoise: float = 1.0,
    canny_image: Optional[str] = None,
    cn_strength: float = 0.85,
    cn_end: float = 0.90,
    filename_prefix: str = "p2v_phase2",
) -> Dict[str, Any]:
    wf: Dict[str, Any] = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": CKPT_SDXL}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": vae_name}},
    }
    model_ref: List[Any] = ["1", 0]
    clip_ref: List[Any] = ["1", 1]
    next_id = 3

    for lora_name, sm, sc in (loras or []):
        nid = str(next_id)
        next_id += 1
        wf[nid] = {
            "class_type": "LoraLoader",
            "inputs": {
                "model": model_ref,
                "clip": clip_ref,
                "lora_name": lora_name,
                "strength_model": sm,
                "strength_clip": sc,
            },
        }
        model_ref = [nid, 0]
        clip_ref = [nid, 1]

    pos_id = str(next_id); next_id += 1
    neg_id = str(next_id); next_id += 1
    wf[pos_id] = {"class_type": "CLIPTextEncode", "inputs": {"text": positive, "clip": clip_ref}}
    wf[neg_id] = {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": clip_ref}}
    pos_ref: List[Any] = [pos_id, 0]
    neg_ref: List[Any] = [neg_id, 0]

    if canny_image is not None:
        cn_load = str(next_id); next_id += 1
        cn_img = str(next_id); next_id += 1
        cn_edge = str(next_id); next_id += 1
        cn_apply = str(next_id); next_id += 1
        wf[cn_load] = {"class_type": "ControlNetLoader", "inputs": {"control_net_name": CN_CANNY}}
        wf[cn_img] = {"class_type": "LoadImage", "inputs": {"image": canny_image}}
        wf[cn_edge] = {"class_type": "Canny", "inputs": {"image": [cn_img, 0], "low_threshold": 0.18, "high_threshold": 0.45}}
        wf[cn_apply] = {
            "class_type": "ControlNetApplyAdvanced",
            "inputs": {
                "positive": pos_ref,
                "negative": neg_ref,
                "control_net": [cn_load, 0],
                "image": [cn_edge, 0],
                "strength": cn_strength,
                "start_percent": 0.0,
                "end_percent": cn_end,
            },
        }
        pos_ref = [cn_apply, 0]
        neg_ref = [cn_apply, 1]

    if init_image is not None:
        img_load = str(next_id); next_id += 1
        vae_enc = str(next_id); next_id += 1
        wf[img_load] = {"class_type": "LoadImage", "inputs": {"image": init_image}}
        wf[vae_enc] = {"class_type": "VAEEncode", "inputs": {"pixels": [img_load, 0], "vae": ["2", 0]}}
        latent_ref = [vae_enc, 0]
    else:
        lat_id = str(next_id); next_id += 1
        wf[lat_id] = {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}}
        latent_ref = [lat_id, 0]

    ks_id = str(next_id); next_id += 1
    dec_id = str(next_id); next_id += 1
    sav_id = str(next_id); next_id += 1

    wf[ks_id] = {
        "class_type": "KSampler",
        "inputs": {
            "model": model_ref,
            "seed": seed,
            "steps": steps,
            "cfg": cfg,
            "sampler_name": "euler_ancestral",
            "scheduler": "normal",
            "positive": pos_ref,
            "negative": neg_ref,
            "latent_image": latent_ref,
            "denoise": denoise,
        },
    }
    wf[dec_id] = {"class_type": "VAEDecode", "inputs": {"samples": [ks_id, 0], "vae": ["2", 0]}}
    wf[sav_id] = {"class_type": "SaveImage", "inputs": {"images": [dec_id, 0], "filename_prefix": filename_prefix}}
    return wf


def prepare_3d_guide_images() -> Dict[str, str]:
    """Prepare 768x768 smooth white-background orthographic guide images from Phase 1 3D female_swordsman."""
    gt_views = PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / "128px" / "views"
    guide_dir = PROJECT_ROOT / "assets" / "generated" / "method_e_guides"
    guide_dir.mkdir(parents=True, exist_ok=True)
    uploaded: Dict[str, str] = {}

    for view in ["front", "back", "left", "right", "top", "bottom"]:
        src = Image.open(gt_views / f"{view}.png").convert("RGBA")
        # Composite onto pure white, upscale cleanly to 768x768 with mild smoothing so Canny sees smooth anatomy contours
        bg = Image.new("RGBA", src.size, (255, 255, 255, 255))
        comp = Image.alpha_composite(bg, src).convert("RGB")
        up = comp.resize((768, 768), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=1.5))
        local_p = guide_dir / f"guide_{view}.png"
        up.save(local_p)
        uploaded[view] = upload_image_to_comfy(local_p, f"p2v_guide_{view}.png")
    return uploaded


def save_workflow(name: str, wf: Dict[str, Any]) -> None:
    wf_dir = PROJECT_ROOT / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    (wf_dir / f"{name}.json").write_text(json.dumps(wf, indent=2), encoding="utf-8")


def main() -> None:
    gen_root = PROJECT_ROOT / "assets" / "generated"
    log: Dict[str, Any] = {"seed": SEED, "methods": {}}

    flat_loras = [(LORA_FLAT_COLOR, 0.65, 0.65), (LORA_FLAT_SHADE, 0.45, 0.45)]
    pixel_loras = [(LORA_PIXEL, 0.85, 0.85), (LORA_FLAT_COLOR, 0.40, 0.40)]

    # --- Method A: Single-image multi-view turnaround sheet (1344x768) ---
    print("=== Method A: Single-Image Multi-View Turnaround Sheet ===")
    pos_a = (
        "character turnaround sheet, 4 views side by side in one horizontal row, "
        "front view, right side view, back view, left side view, same character, same height, aligned feet, "
        + CHAR_DNA
    )
    wf_a = build_sdxl_workflow(
        positive=pos_a,
        negative=NEG_PROMPT + ", overlapping characters, different heights, text labels, arrows",
        width=1344, height=768,
        seed=SEED, steps=26, cfg=6.5,
        loras=flat_loras,
        filename_prefix="p2v_method_a",
    )
    save_workflow("phase2_method_a_sheet", wf_a)
    res_a = queue_and_wait(wf_a, gen_root / "method_a_sheet" / "raw" / "sheet.png")
    log["methods"]["A_sheet"] = {"raw": [res_a]}
    print(f"  [A] sheet.png ({res_a['seconds']}s)")

    # --- Method C: High-res flat illustrations per view (6 views) ---
    # Note: Method C front also serves as the base front image for Method B!
    print("=== Method C: High-Res Flat Illustrations (6 views) ===")
    log["methods"]["C_illust"] = {"raw": {}}
    for idx, view in enumerate(["front", "back", "left", "right", "top", "bottom"]):
        wf_c = build_sdxl_workflow(
            positive=f"{VIEW_PROMPTS[view]}, {CHAR_DNA}",
            negative=NEG_PROMPT + ", multiple views, turnaround sheet, split screen",
            width=768, height=768,
            seed=SEED, steps=24, cfg=6.5,
            loras=flat_loras,
            filename_prefix=f"p2v_method_c_{view}",
        )
        if idx == 0:
            save_workflow("phase2_method_c_illust", wf_c)
        r = queue_and_wait(wf_c, gen_root / "method_c_illust" / "raw" / f"{view}.png")
        log["methods"]["C_illust"]["raw"][view] = r
        print(f"  [C] {view:6s} ({r['seconds']}s)")

    # --- Method B: Front-first + reference img2img for other views ---
    print("=== Method B: Front-First Reference Img2Img (6 views) ===")
    b_raw_dir = gen_root / "method_b_ref" / "raw"
    b_raw_dir.mkdir(parents=True, exist_ok=True)
    # Reuse the exact generated front view so B vs C comparison is controlled!
    front_src = gen_root / "method_c_illust" / "raw" / "front.png"
    (b_raw_dir / "front.png").write_bytes(front_src.read_bytes())
    front_remote = upload_image_to_comfy(front_src, "p2v_method_b_front.png")
    log["methods"]["B_ref"] = {"raw": {"front": {"output": str(b_raw_dir / "front.png"), "reused_from": "C_illust/front"}}}
    for idx, view in enumerate(["back", "left", "right", "top", "bottom"]):
        den = 0.72 if view in {"back", "left", "right"} else 0.80
        wf_b = build_sdxl_workflow(
            positive=f"{VIEW_PROMPTS[view]}, {CHAR_DNA}",
            negative=NEG_PROMPT + ", multiple views, turnaround sheet, split screen",
            width=768, height=768,
            seed=SEED + 10 + idx, steps=24, cfg=6.5,
            loras=flat_loras,
            init_image=front_remote,
            denoise=den,
            filename_prefix=f"p2v_method_b_{view}",
        )
        if idx == 0:
            save_workflow("phase2_method_b_ref", wf_b)
        r = queue_and_wait(wf_b, b_raw_dir / f"{view}.png")
        log["methods"]["B_ref"]["raw"][view] = r
        print(f"  [B] {view:6s} denoise={den} ({r['seconds']}s)")

    # --- Method D1: Direct Pseudo-Pixel Art (SDXL Pixel LoRA + Pixelate VAE) ---
    print("=== Method D1: Direct Pseudo-Pixel Art (SDXL Pixel LoRA + PixelateX8 VAE) ===")
    log["methods"]["D1_sdxl_pixel"] = {"raw": {}}
    for idx, view in enumerate(["front", "back", "left", "right", "top", "bottom"]):
        wf_d1 = build_sdxl_workflow(
            positive=f"pixel art, 16-bit rpg sprite, sharp pixels, crisp silhouette, {VIEW_PROMPTS[view]}, {CHAR_DNA}",
            negative=NEG_PROMPT + ", smooth gradient, anti-aliasing, multiple views, turnaround sheet",
            width=768, height=768,
            seed=SEED, steps=24, cfg=6.5,
            vae_name=VAE_PIXEL,
            loras=pixel_loras,
            filename_prefix=f"p2v_method_d1_{view}",
        )
        if idx == 0:
            save_workflow("phase2_method_d1_pixel", wf_d1)
        r = queue_and_wait(wf_d1, gen_root / "method_d1_sdxl_pixel" / "raw" / f"{view}.png")
        log["methods"]["D1_sdxl_pixel"]["raw"][view] = r
        print(f"  [D1] {view:6s} ({r['seconds']}s)")

    # --- Method E1 & E2: 3D Orthographic Guide + SDXL Canny ControlNet ---
    print("=== Method E1 & E2: 3D Base Model Orthographic Canny ControlNet (6 views each) ===")
    guides = prepare_3d_guide_images()
    log["methods"]["E1_controlnet_t2i"] = {"raw": {}}
    log["methods"]["E2_controlnet_anchored"] = {"raw": {}}

    for idx, view in enumerate(["front", "back", "left", "right", "top", "bottom"]):
        # E1: Pure T2I constrained by 3D orthographic Canny
        wf_e1 = build_sdxl_workflow(
            positive=f"{VIEW_PROMPTS[view]}, {CHAR_DNA}",
            negative=NEG_PROMPT + ", multiple views, turnaround sheet",
            width=768, height=768,
            seed=SEED, steps=24, cfg=6.5,
            loras=flat_loras,
            canny_image=guides[view],
            cn_strength=0.88,
            cn_end=0.92,
            filename_prefix=f"p2v_method_e1_{view}",
        )
        if idx == 0:
            save_workflow("phase2_method_e1_controlnet", wf_e1)
        r1 = queue_and_wait(wf_e1, gen_root / "method_e1_controlnet" / "raw" / f"{view}.png")
        log["methods"]["E1_controlnet_t2i"]["raw"][view] = r1
        print(f"  [E1] {view:6s} ({r1['seconds']}s)")

        # E2: Color-anchored img2img (denoise=0.76) + 3D orthographic Canny (ensures color + geometry coherence on ALL 6 views incl. top/bottom!)
        wf_e2 = build_sdxl_workflow(
            positive=f"{VIEW_PROMPTS[view]}, {CHAR_DNA}",
            negative=NEG_PROMPT + ", multiple views, turnaround sheet",
            width=768, height=768,
            seed=SEED, steps=24, cfg=6.5,
            loras=flat_loras,
            init_image=guides[view],
            denoise=0.76,
            canny_image=guides[view],
            cn_strength=0.88,
            cn_end=0.92,
            filename_prefix=f"p2v_method_e2_{view}",
        )
        if idx == 0:
            save_workflow("phase2_method_e2_controlnet_anchored", wf_e2)
        r2 = queue_and_wait(wf_e2, gen_root / "method_e2_controlnet_anchored" / "raw" / f"{view}.png")
        log["methods"]["E2_controlnet_anchored"]["raw"][view] = r2
        print(f"  [E2] {view:6s} ({r2['seconds']}s)")

    # Release VRAM cleanly for subsequent BEN3 & RD Flow 64 steps
    free_comfy_memory()

    rep_path = PROJECT_ROOT / "reports" / "phase2_generation_log.json"
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps(log, indent=2), encoding="utf-8")
    print("=== ComfyUI Generation (Methods A, B, C, D1, E1, E2) Complete ===")


if __name__ == "__main__":
    main()
