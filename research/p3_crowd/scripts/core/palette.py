"""256x1 共通モジュラーパレット規格・ランプ生成・3D局所AO量子化モジュール。

造形やボーン情報を再生成せずに 256x1 パレットテクスチャのみ差し替えることで、
影色・中間色・ハイライトの関係を維持したままリアルタイム配色変更を実現する。
"""
from __future__ import annotations

import colorsys
import io
import json
from pathlib import Path
from typing import Dict, Mapping, Tuple

import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PALETTE_CONFIG_PATH = PROJECT_ROOT / "configs" / "palette.json"

# マテリアルカテゴリID（NPZの mat_id と1:1対応）
MAT_EMPTY = 0
MAT_SKIN = 1
MAT_HAIR = 2
MAT_EYE = 3
MAT_EYE_WHITE = 4
MAT_PRIMARY_CLOTH = 5
MAT_SECONDARY_CLOTH = 6
MAT_ACCENT = 7
MAT_LEATHER = 8
MAT_METAL = 9
MAT_FIXED = 10

MAT_ID_TO_CATEGORY = {
    MAT_SKIN: "Skin",
    MAT_HAIR: "Hair",
    MAT_EYE: "Eye",
    MAT_EYE_WHITE: "EyeWhite",
    MAT_PRIMARY_CLOTH: "PrimaryCloth",
    MAT_SECONDARY_CLOTH: "SecondaryCloth",
    MAT_ACCENT: "Accent",
    MAT_LEATHER: "Leather",
    MAT_METAL: "Metal",
    MAT_FIXED: "FixedColor",
}

# 固定色・直接パレット番号参照用の定数
PAL_EYE_DARK = 24
PAL_EYE_IRIS_D = 25
PAL_EYE_IRIS = 26
PAL_EYE_BRIGHT = 27
PAL_EYE_WHITE_S = 28
PAL_EYE_WHITE = 29
PAL_EYE_WHITE_HI = 30

PAL_MOUTH_D = 52
PAL_MOUTH_M = 53
PAL_BROW_D = 54
PAL_BLUSH = 55
PAL_SEAM_DARK = 56
PAL_GEM_RED = 57
PAL_GEM_CYAN = 58
PAL_GEM_GOLD = 59


def load_palette_spec(path: Path = PALETTE_CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"不正なHEXカラー: {hex_color}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def generate_color_ramp(hex_color: str, profile: str = "cloth") -> list[Tuple[int, int, int]]:
    """単一のベースカラーから [shadow, dark, mid, light] の4階調RGBを生成する。

    影側はわずかに寒色・高彩度寄り、ハイライト側はわずかに暖色・低彩度寄りへ
    シフトさせることで、ボクセルアートで濁らない立体的な階調関係を維持する。
    """
    r, g, b = hex_to_rgb(hex_color)
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)

    if profile == "skin":
        # 肌は影で赤み・彩度を少し増やし、くすみを防ぐ
        specs = [
            (-0.025, +0.16, 0.72),
            (-0.012, +0.08, 0.86),
            (0.000,  0.00,  1.00),
            (+0.010, -0.09, 1.07),
        ]
    elif profile == "hair":
        specs = [
            (-0.030, +0.12, 0.56),
            (-0.015, +0.06, 0.78),
            (0.000,  0.00,  1.00),
            (+0.018, -0.10, 1.24),
        ]
    elif profile == "eye":
        # [eye_dark(まつげ/瞳孔), eye_iris_d, eye_iris(主色), eye_bright(ハイライト)]
        specs = [
            (-0.020, +0.05, 0.24),
            (-0.015, +0.10, 0.68),
            (0.000,  0.00,  1.00),
            (+0.025, -0.25, 1.38),
        ]
    elif profile == "metal":
        specs = [
            (-0.020, +0.08, 0.50),
            (-0.010, +0.04, 0.76),
            (0.000,  0.00,  1.00),
            (+0.010, -0.18, 1.32),
        ]
    elif profile == "leather":
        specs = [
            (-0.020, +0.10, 0.58),
            (-0.010, +0.05, 0.80),
            (0.000,  0.00,  1.00),
            (+0.015, -0.08, 1.22),
        ]
    elif profile == "accent":
        specs = [
            (-0.020, +0.10, 0.62),
            (-0.010, +0.05, 0.82),
            (0.000,  0.00,  1.00),
            (+0.015, -0.15, 1.25),
        ]
    elif profile == "neutral":
        specs = [
            (0.0, 0.0, 0.84),
            (0.0, 0.0, 0.98),
            (0.0, 0.0, 1.00),
            (0.0, 0.0, 0.92),
        ]
    else:  # cloth
        specs = [
            (-0.025, +0.10, 0.58),
            (-0.012, +0.05, 0.79),
            (0.000,  0.00,  1.00),
            (+0.015, -0.10, 1.22),
        ]

    ramp: list[Tuple[int, int, int]] = []
    for dh, ds, vm in specs:
        nh = (h + dh) % 1.0
        ns = _clamp01(s + ds) if s > 0.03 else s
        nv = _clamp01(v * vm)
        rr, gg, bb = colorsys.hsv_to_rgb(nh, ns, nv)
        ramp.append((int(round(rr * 255)), int(round(gg * 255)), int(round(bb * 255))))
    return ramp


def build_palette_rgba(
    color_overrides: Mapping[str, str] | None = None,
    spec: dict | None = None,
) -> np.ndarray:
    """256x1 RGBA (uint8) 配列を構築する。"""
    if spec is None:
        spec = load_palette_spec()
    arr = np.zeros((1, 256, 4), dtype=np.uint8)
    arr[0, :, 3] = 255

    # 1..8: 既存クレイパレット互換領域
    for idx_str, rgb in spec.get("clay_compat", {}).items():
        idx = int(idx_str)
        arr[0, idx, :3] = rgb

    colors = dict(spec.get("default_colors", {}))
    if color_overrides:
        for k, v in color_overrides.items():
            if v:
                colors[k] = v

    for cat_name, cat_def in spec["categories"].items():
        indices = cat_def["indices"]
        if cat_name == "FixedColor":
            fixed_map = spec.get("fixed_colors", {})
            for idx, cname in zip(indices, cat_def["names"]):
                if cname in fixed_map:
                    arr[0, idx, :3] = hex_to_rgb(fixed_map[cname])
        else:
            base_hex = colors.get(cat_name, "#CCCCCC")
            ramp = generate_color_ramp(base_hex, cat_def.get("ramp_profile", "cloth"))
            if cat_def.get("shade_mode") == "flat":
                # 旧GLBの肌ランプも同じ基準色へ揃え、ノイズ状の色差を防ぐ。
                ramp = [ramp[2]] * len(indices)
            for idx, rgb in zip(indices, ramp):
                arr[0, idx, :3] = rgb

    return arr


def build_palette_png_bytes(
    color_overrides: Mapping[str, str] | None = None,
    spec: dict | None = None,
) -> bytes:
    """256x1 RGBA PNG バイト列を返す。"""
    arr = build_palette_rgba(color_overrides=color_overrides, spec=spec)
    img = Image.fromarray(arr, mode="RGBA")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _box_blur_3d(arr: np.ndarray, passes: int = 1) -> np.ndarray:
    out = arr
    for _ in range(passes):
        p = np.pad(out, 1, mode="constant")
        out = (p[:-2, 1:-1, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[2:, 1:-1, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, :-2, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 2:, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, 1:-1, :-2] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 1:-1, 2:]) * 0.25
    return out


def compute_modular_palette_grid(
    mat_grid: np.ndarray,
    bias_grid: np.ndarray,
    fixed_pal_grid: np.ndarray,
    spec: dict | None = None,
) -> np.ndarray:
    """占有グリッド全体から3D局所AO＋均質トップライトを算出し、素材別の256x1パレット番号へ量子化する。

    fixed_pal_grid > 0 のボクセルはAOによる濁りを避けるため指定パレット番号をそのまま使用する。
    """
    if spec is None:
        spec = load_palette_spec()
    occ = (mat_grid > 0) | (fixed_pal_grid > 0)
    out = np.zeros(mat_grid.shape, dtype=np.uint8)
    if not np.any(occ):
        return out

    f = occ.astype(np.float32)
    s1 = _box_blur_3d(f, passes=1)
    s3 = _box_blur_3d(s1, passes=2)
    gx, gy, gz = np.gradient(s1)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nx /= norm
    ny /= norm
    nz /= norm

    # 既存 voxel_base3h_ref と同じトップライト主体 (+わずかな正面 -Y バイアス)
    ld = np.array([0.0, -0.14, 0.990], dtype=np.float32)
    ndotl = nx * ld[0] + ny * ld[1] + nz * ld[2]
    ao = np.clip((s3 - 0.36) * 1.20, 0.0, 0.60)
    shade = 0.55 * ndotl - ao + 0.16 + bias_grid

    for mat_id, cat_name in MAT_ID_TO_CATEGORY.items():
        if mat_id == MAT_FIXED:
            continue
        m = (mat_grid == mat_id) & (fixed_pal_grid == 0)
        if not np.any(m):
            continue
        cat_def = spec["categories"][cat_name]
        if cat_def.get("shade_mode") == "flat":
            # 局所AO・法線シェード・素材biasを肌色へ反映しない。
            out[m] = np.uint8(cat_def["flat_palette_index"])
            continue
        indices = cat_def["indices"]
        thresholds = cat_def["ramp_thresholds"]
        vals = shade[m]
        res = np.full(vals.shape, indices[0], dtype=np.uint8)
        for thr, pal_idx in zip(thresholds, indices[1:]):
            res[vals >= thr] = pal_idx
        out[m] = res

    # 固定パレット指定（瞳・白目・眉・口・宝石・シームなど）を最優先で焼き込む
    fm = fixed_pal_grid > 0
    if np.any(fm):
        out[fm] = fixed_pal_grid[fm]
    return out
