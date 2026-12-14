# Third-Party Licenses & Attribution

This repository itself (`scripts/`, `configs/`, `viewer/src/`, `viewer/shaders/`, `workflows/`, `docs/`) is licensed under the **MIT License** (see [LICENSE](LICENSE)).

External tools, libraries, and optional AI models are **not bundled** in this repository; they are fetched locally via `setup.ps1` or referenced as optional external tools. Each component retains its own license:

---

## 1. Core Pipeline & Verification Stack (Permissive OSS — Commercial Friendly)

| Component | Source / Version | License | Role in Pipeline | Notes |
|---|---|---|---|---|
| **Froxel** | [theromis/Froxel](https://github.com/theromis/Froxel) `v0.4.0` | **MIT License** | Voxel editing, MCP automation, skeletal rigging, greedy/ColorAtlas glTF 2.0 export | Copyright (c) 2026 Roman Vasilyev. Output `.vox`/`.glb` assets carry no license propagation. |
| **raylib** | [raysan5/raylib](https://github.com/raysan5/raylib) `5.5` | **zlib/libpng License** | C++17 OpenGL 3.3 quarter-view viewer, GPU skinning & instancing benchmarks | Permissive license suitable for commercial games. |
| **Khronos glTF-Validator** | [KhronosGroup/glTF-Validator](https://github.com/KhronosGroup/glTF-Validator) `2.0.0-dev.3.10` | **Apache-2.0 License** | Automated glTF 2.0 specification compliance verification (`0 errors / 0 warnings`) | Used as an offline QA gate. |
| **NumPy** | [numpy/numpy](https://github.com/numpy/numpy) | **BSD-3-Clause** | 3D voxel grid manipulation & metrics | Development / pipeline script dependency only. |
| **SciPy** | [scipy/scipy](https://github.com/scipy/scipy) | **BSD-3-Clause** | `research/r11_qd` 特徴量抽出（`scipy.ndimage` の連結成分・形態演算） | Development / pipeline script dependency only（R11、探索コア以外では未使用）。 |
| **Pillow (PIL)** | [python-pillow/Pillow](https://github.com/python-pillow/Pillow) | **MIT-CMU License** | Sprite extraction, outline peeling, preview sheet composition | Development / pipeline script dependency only. |
| **trimesh** | [mikedh/trimesh](https://github.com/mikedh/trimesh) | **MIT License** | Geometry verification | Development / pipeline script dependency only. |
| **pygltflib** | [luke-a/pygltflib](https://github.com/luke-a/pygltflib) | **MIT License** | glTF binary inspection, coordinate normalization, NEAREST sampler baking | Development / pipeline script dependency only. |
| **psutil** | [giampaolo/psutil](https://github.com/giampaolo/psutil) | **BSD-3-Clause** | Process memory/CPU instrumentation | Development / benchmark script dependency only. |
| **ARCANA 四境魔術録** | External VFX study (`arcana.hpp`, `handoff.hpp`) | **MIT License** | Stateless 16-byte Box16 voxel spell VFX choreography (`Phoenix`, `Glacier`, `Thunder`, `Eclipse`) integrated in `research/combat_vfx/native/` and `viewer/studio/` | Copyright (c) 2026 ARCANA contributors. |

---

## 2. Optional Local Integrations (Not Required for 4-View Pixel-Art Input)

If you supply your own 4-view pixel-art sprites, none of the components below are required. If you choose to connect optional local AI generation or preprocessing tools, please review their respective licenses:

| Component | License | Commercial Use | Important Conditions |
|---|---|---|---|
| **pixel-Asset-converter** (optional pixelizer) | **MIT License** | Allowed | Optional external repo configured via `PAC_ROOT`. |
| **Depth Anything V2 Small** (`depth-anything/Depth-Anything-V2-Small-hf`) | **Apache-2.0** | Allowed | Use **Small** only. Base/Large weights are **CC-BY-NC-4.0** (non-commercial) and must NOT be used for commercial pipelines. |
| **ComfyUI** (optional local API) | **GPL-3.0** | Tool usage allowed | Invoked out-of-process over HTTP API only; do not bundle/redistribute modified ComfyUI inside proprietary binaries. |
| **BEN3** (optional background cutout) | Node code: **MIT** / Weights: **DINOv3 License** | Conditional | Local preprocessing only. Do **not** bundle model weights into distributed games; follow DINOv3 License terms (attribution, export/military restrictions). |
| **RD Flow 64** (Phase 2 comparison only) | **RD Flow 64 Model License v1.0** | Weights: **Non-Commercial** / Generated images: Commercial allowed | Do **not** redistribute or embed weights in commercial products. Not used in the default production pipeline. |
| **SDXL / Illustrious / LoRA checkpoints** | Model-specific (Fair AI Public License / Open RAIL++-M, etc.) | Check per checkpoint | Verify the exact license of any checkpoint/LoRA you load into ComfyUI before commercial production. |

---

## 3. Explicitly Excluded Prior Art

The following projects were surveyed during Phase 0 research only and are **not** included, imported, or derived from in this repository:
- **Voxify3D** (`yichuanH/Voxify3D_official`): Non-commercial scientific research license — excluded.
- **Pixel Ortho** (`IvRogoz/pixel-ortho`): No license declared (All Rights Reserved) — excluded.
