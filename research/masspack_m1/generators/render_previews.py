#!/usr/bin/env python3
"""P2 プレビュー・比較画像・64/96/128px縮小比較・サムネイル生成スクリプト。

外部 GPU / Blender なしで、GLB を FK スキニング＆正射影ソフトウェアラスタライズし、
統一カメラ・ライティング・背景で比較画像とビューア用サムネイルを生成する。
"""
from __future__ import annotations

import argparse
import io
import math
import sys
from pathlib import Path
from typing import List, Tuple

import numpy as np
from PIL import Image, ImageDraw
from pygltflib import GLTF2

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def _read_accessor(gltf: GLTF2, blob: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf.accessors[acc_idx]
    bv = gltf.bufferViews[acc.bufferView]
    dtype_map = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
    comp_cnt = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[acc.type]
    dt = dtype_map[acc.componentType]
    off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    arr = np.frombuffer(blob, dtype=dt, count=acc.count * comp_cnt, offset=off)
    if comp_cnt > 1:
        arr = arr.reshape(acc.count, comp_cnt)
    return arr.copy()


def _quat_to_mat4(q: np.ndarray) -> np.ndarray:
    x, y, z, w = q
    m = np.eye(4, dtype=np.float64)
    m[0, 0] = 1 - 2 * (y * y + z * z)
    m[0, 1] = 2 * (x * y - z * w)
    m[0, 2] = 2 * (x * z + y * w)
    m[1, 0] = 2 * (x * y + z * w)
    m[1, 1] = 1 - 2 * (x * x + z * z)
    m[1, 2] = 2 * (y * z - x * w)
    m[2, 0] = 2 * (x * z - y * w)
    m[2, 1] = 2 * (y * z + x * w)
    m[2, 2] = 1 - 2 * (x * x + y * y)
    return m


def _eval_glb_pose(gltf: GLTF2, blob: bytes, clip_name: str | None = None, frame_idx: int = 0) -> List[np.ndarray]:
    skin = gltf.skins[0]
    joints = skin.joints
    ibms = _read_accessor(gltf, blob, skin.inverseBindMatrices).reshape(-1, 4, 4)
    ibms = np.transpose(ibms, (0, 2, 1)).astype(np.float64)

    n_nodes = len(gltf.nodes)
    local_t = [np.array(n.translation or [0.0, 0.0, 0.0], dtype=np.float64) for n in gltf.nodes]
    local_r = [np.array(n.rotation or [0.0, 0.0, 0.0, 1.0], dtype=np.float64) for n in gltf.nodes]

    if clip_name is not None:
        anim = next((a for a in gltf.animations if a.name == clip_name), None)
        if anim is not None:
            for ch in anim.channels:
                node_idx = ch.target.node
                path = ch.target.path
                smp = anim.samplers[ch.sampler]
                out = _read_accessor(gltf, blob, smp.output)
                fi = min(frame_idx, len(out) - 1)
                if path == "rotation":
                    local_r[node_idx] = out[fi].astype(np.float64)
                elif path == "translation":
                    local_t[node_idx] = out[fi].astype(np.float64)

    parent = [-1] * n_nodes
    for i, n in enumerate(gltf.nodes):
        for c in (n.children or []):
            parent[c] = i

    world = [None] * n_nodes

    def get_world(idx: int) -> np.ndarray:
        if world[idx] is not None:
            return world[idx]
        m = _quat_to_mat4(local_r[idx])
        m[:3, 3] = local_t[idx]
        if parent[idx] >= 0:
            m = get_world(parent[idx]) @ m
        world[idx] = m
        return m

    return [get_world(node_idx) @ ibms[j_order] for j_order, node_idx in enumerate(joints)]


def _load_glb_tris(glb_path: Path, clip_name: str | None = None, frame_idx: int = 0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    gltf = GLTF2().load(str(glb_path))
    blob = gltf.binary_blob()
    bv_img = gltf.bufferViews[gltf.images[0].bufferView]
    pal_img = np.array(
        Image.open(io.BytesIO(blob[bv_img.byteOffset:bv_img.byteOffset + bv_img.byteLength])).convert("RGB"),
        dtype=np.float32,
    )[0]

    joint_mats = _eval_glb_pose(gltf, blob, clip_name=clip_name, frame_idx=frame_idx)

    all_tris, all_nrms, all_cols = [], [], []
    for prim in gltf.meshes[0].primitives:
        pos = _read_accessor(gltf, blob, prim.attributes.POSITION).astype(np.float64)
        nrm = _read_accessor(gltf, blob, prim.attributes.NORMAL).astype(np.float64)
        uv = _read_accessor(gltf, blob, prim.attributes.TEXCOORD_0).astype(np.float64)
        jnt = _read_accessor(gltf, blob, prim.attributes.JOINTS_0)
        idx = _read_accessor(gltf, blob, prim.indices).astype(np.int32).reshape(-1, 3)

        j_id = int(jnt[0, 0])
        jm = joint_mats[j_id]
        pos_w = (pos @ jm[:3, :3].T) + jm[:3, 3]
        nrm_w = nrm @ jm[:3, :3].T
        nrm_w /= np.maximum(np.linalg.norm(nrm_w, axis=1, keepdims=True), 1e-8)

        pal_idx = np.clip((uv[:, 0] * 256.0).astype(np.int32), 0, 255)
        vcols = pal_img[pal_idx]

        all_tris.append(pos_w[idx])
        all_nrms.append(nrm_w[idx[:, 0]])
        all_cols.append(vcols[idx[:, 0]])

    return np.concatenate(all_tris, axis=0), np.concatenate(all_nrms, axis=0), np.concatenate(all_cols, axis=0)


def render_glb_view(
    glb_path: Path,
    yaw_deg: float = 0.0,
    pitch_deg: float = 12.0,
    size: Tuple[int, int] = (320, 420),
    clip_name: str | None = None,
    frame_idx: int = 0,
    bg_rgb: Tuple[int, int, int] = (238, 241, 246),
    cam_scale: float = 185.0,
    center_y: float = 0.82,
    draw_shadow: bool = True,
) -> Image.Image:
    tris, nrms, cols = _load_glb_tris(glb_path, clip_name=clip_name, frame_idx=frame_idx)
    w, h = size

    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    ry = np.array([[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]], dtype=np.float64)
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], dtype=np.float64)
    rot = rx @ ry

    center = np.array([0.0, center_y, 0.0], dtype=np.float64)
    t_cam = (tris - center) @ rot.T
    n_cam = nrms @ rot.T

    vis = n_cam[:, 2] > -0.02
    t_cam, n_cam, cols = t_cam[vis], n_cam[vis], cols[vis]

    ld = np.array([0.32, 0.58, 0.75], dtype=np.float64)
    ld /= np.linalg.norm(ld)
    ndotl = np.clip(n_cam @ ld, 0.0, 1.0)
    lit = 0.72 + 0.28 * ndotl
    shaded = np.clip(cols * lit[:, None], 0, 255).astype(np.uint8)

    sx = t_cam[:, :, 0] * cam_scale + (w * 0.5)
    sy_arr = -t_cam[:, :, 1] * cam_scale + (h * 0.52)
    sz = t_cam[:, :, 2]

    order = np.argsort(sz.mean(axis=1))

    img = Image.new("RGB", (w, h), bg_rgb)
    draw = ImageDraw.Draw(img)

    if draw_shadow:
        ground_y = int(round(-(-center_y) * cp * cam_scale + h * 0.52))
        if 0 < ground_y < h:
            rx_s = max(14, int(58 * (cam_scale / 185.0)))
            ry_s = max(4, int(12 * (cam_scale / 185.0)))
            draw.ellipse([w * 0.5 - rx_s, ground_y - ry_s, w * 0.5 + rx_s, ground_y + ry_s], fill=(214, 219, 228))

    for i in order:
        pts = [
            (float(sx[i, 0]), float(sy_arr[i, 0])),
            (float(sx[i, 1]), float(sy_arr[i, 1])),
            (float(sx[i, 2]), float(sy_arr[i, 2])),
        ]
        c = (int(shaded[i, 0]), int(shaded[i, 1]), int(shaded[i, 2]))
        draw.polygon(pts, fill=c)

    return img


def render_four_view_sheet(glb_path: Path, out_path: Path, title: str, focus_head: bool = False) -> None:
    views = [
        ("Front (0°)", 0.0, 10.0),
        ("Quarter (35°)", 35.0, 18.0),
        ("Left (90°)", 90.0, 10.0),
        ("Back (180°)", 180.0, 10.0),
    ]
    pw, ph = 300, 380
    header = 40
    canvas = Image.new("RGB", (pw * 4, ph + header), (24, 28, 36))
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 12), title, fill=(240, 244, 250))

    cam_scale = 340.0 if focus_head else 185.0
    center_y = 1.28 if focus_head else 0.82
    for i, (label, yaw, pitch) in enumerate(views):
        im = render_glb_view(
            glb_path, yaw_deg=yaw, pitch_deg=pitch, size=(pw, ph),
            cam_scale=cam_scale, center_y=center_y, draw_shadow=not focus_head,
        )
        canvas.paste(im, (i * pw, header))
        draw.rectangle([i * pw, header, i * pw + 115, header + 22], fill=(32, 38, 48))
        draw.text((i * pw + 8, header + 5), label, fill=(235, 240, 248))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def render_ab_comparison_sheet(
    items: List[Tuple[str, Path]],
    out_path: Path,
    title: str,
    focus_head: bool = False,
) -> None:
    """複数候補を正面・クォータービュー・背面の3段で同一条件比較するシート。"""
    pw, ph = 240, 280
    header = 44
    n = len(items)
    rows = [("Front 0°", 0.0, 8.0), ("Quarter 35°", 35.0, 18.0), ("Back 180°", 180.0, 8.0)]
    if focus_head:
        rows = [("Front 0° (Head)", 0.0, 6.0), ("Quarter 35° (Head)", 35.0, 14.0), ("Back 180° (Head)", 180.0, 6.0)]
    cam_scale = 270.0 if focus_head else 142.0
    center_y = 1.28 if focus_head else 0.82

    canvas = Image.new("RGB", (pw * n, ph * len(rows) + header), (24, 28, 36))
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 14), title, fill=(240, 244, 250))

    for col, (label, glb_path) in enumerate(items):
        for r_idx, (r_label, yaw, pitch) in enumerate(rows):
            im = render_glb_view(
                glb_path, yaw_deg=yaw, pitch_deg=pitch, size=(pw, ph),
                cam_scale=cam_scale, center_y=center_y, draw_shadow=not focus_head,
            )
            x0, y0 = col * pw, header + r_idx * ph
            canvas.paste(im, (x0, y0))
            if r_idx == 0:
                draw.rectangle([x0, y0, x0 + pw, y0 + 24], fill=(32, 38, 48))
                draw.text((x0 + 8, y0 + 6), label, fill=(242, 246, 252))
            draw.rectangle([x0, y0 + ph - 20, x0 + 120, y0 + ph], fill=(32, 38, 48))
            draw.text((x0 + 6, y0 + ph - 16), r_label, fill=(200, 210, 224))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def render_game_scale_comparison(
    items: List[Tuple[str, Path]],
    out_path: Path,
    title: str,
) -> None:
    """キャラクター全高 64px / 96px / 128px 相当のクォータービュー縮小比較シート。"""
    scales = [64, 96, 128]
    col_w = 180
    header = 44
    row_h = 164
    n = len(items)
    canvas = Image.new("RGB", (col_w * n, row_h * len(scales) + header), (24, 28, 36))
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 14), title + " (Quarter View: 64px / 96px / 128px char height)", fill=(240, 244, 250))

    # 全高1.60m -> height_px になるよう cam_scale = height_px / 1.60
    for col, (label, glb_path) in enumerate(items):
        # まず高解像度(256x320)でレンダリングし、指定全高へ縮小して実際のゲーム画面視認性を再現
        base_img = render_glb_view(
            glb_path, yaw_deg=35.0, pitch_deg=24.0, size=(256, 320),
            cam_scale=160.0, center_y=0.82, bg_rgb=(228, 232, 238),
        )
        # base_img 上でのキャラ全高は約 1.60 * 160 = 256 px
        for r_idx, target_h in enumerate(scales):
            ratio = target_h / 256.0
            nw = max(16, int(round(256 * ratio)))
            nh = max(16, int(round(320 * ratio)))
            small = base_img.resize((nw, nh), Image.Resampling.LANCZOS)

            x0 = col * col_w
            y0 = header + r_idx * row_h
            draw.rectangle([x0 + 4, y0 + 4, x0 + col_w - 4, y0 + row_h - 4], fill=(228, 232, 238))
            px = x0 + (col_w - nw) // 2
            py = y0 + (row_h - nh) // 2 + 8
            canvas.paste(small, (px, py))

            draw.rectangle([x0 + 4, y0 + 4, x0 + col_w - 4, y0 + 24], fill=(32, 38, 48))
            tag = f"{label}" if r_idx == 0 else f"{target_h}px"
            draw.text((x0 + 10, y0 + 8), f"{tag} [{target_h}px]" if r_idx == 0 else f"{target_h}px height", fill=(235, 240, 248))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def render_lineup(items: List[Tuple[str, Path]], out_path: Path, title: str, cols_per_row: int | None = None) -> None:
    pw, ph = 260, 360
    header = 44
    n = len(items)
    cpr = cols_per_row or n
    rows = (n + cpr - 1) // cpr
    canvas = Image.new("RGB", (pw * cpr, ph * rows + header), (24, 28, 36))
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 14), title, fill=(240, 244, 250))

    for i, (label, glb_path) in enumerate(items):
        r, c = divmod(i, cpr)
        im = render_glb_view(glb_path, yaw_deg=30.0, pitch_deg=16.0, size=(pw, ph), cam_scale=165.0)
        x0, y0 = c * pw, header + r * ph
        canvas.paste(im, (x0, y0))
        draw.rectangle([x0, y0 + ph - 28, x0 + pw, y0 + ph], fill=(30, 35, 44))
        draw.text((x0 + 10, y0 + ph - 20), label, fill=(235, 240, 248))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def render_asset_thumbnail(glb_path: Path, out_path: Path, slot: str) -> None:
    """ビューア UI 用の 128x128 アセットサムネイルを生成する。"""
    focus = {
        "face": (0.0, 4.0, 210.0, 1.25),
        "hair": (28.0, 12.0, 165.0, 1.28),
        "headwear": (28.0, 16.0, 165.0, 1.32),
        "upper": (26.0, 12.0, 145.0, 0.88),
        "lower": (28.0, 12.0, 145.0, 0.45),
        "feet": (34.0, 18.0, 185.0, 0.20),
        "back": (150.0, 14.0, 155.0, 0.88),
    }.get(slot, (28.0, 14.0, 95.0, 0.82))
    yaw, pitch, scale, cy = focus
    im = render_glb_view(
        glb_path, yaw_deg=yaw, pitch_deg=pitch, size=(128, 128),
        cam_scale=scale, center_y=cy, bg_rgb=(28, 34, 46), draw_shadow=False,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path)


def render_motion_strip_grid(items: List[Tuple[str, Path]], out_path: Path, title: str) -> None:
    clips = [("Idle", 12), ("Walk", 6), ("Dash", 4), ("Jump", 10)]
    pw, ph = 220, 280
    header = 44
    canvas = Image.new("RGB", (pw * len(clips), ph * len(items) + header), (24, 28, 36))
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 14), title, fill=(240, 244, 250))

    for r, (label, glb_path) in enumerate(items):
        for c, (clip_name, fidx) in enumerate(clips):
            im = render_glb_view(
                glb_path, yaw_deg=34.0, pitch_deg=16.0, size=(pw, ph),
                clip_name=clip_name, frame_idx=fidx, cam_scale=138.0,
            )
            x0, y0 = c * pw, header + r * ph
            canvas.paste(im, (x0, y0))
            draw.rectangle([x0, y0, x0 + pw, y0 + 22], fill=(32, 38, 48))
            draw.text((x0 + 8, y0 + 5), f"{label} / {clip_name} f{fidx}", fill=(235, 240, 248))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def main() -> None:
    parser = argparse.ArgumentParser(description="P2 プレビュー画像生成")
    parser.add_argument("--glb-dir", type=Path, default=PROJECT_ROOT / "outputs" / "glb")
    parser.add_argument("--out-dir", type=Path, default=PROJECT_ROOT / "previews")
    args = parser.parse_args()

    presets = [
        ("Adventurer (P2)", args.glb_dir / "preset_adventurer.glb"),
        ("Knight (P2)", args.glb_dir / "preset_knight.glb"),
        ("Scout (P2)", args.glb_dir / "preset_scout.glb"),
        ("Villager (New)", args.glb_dir / "preset_villager.glb"),
        ("Merchant (New)", args.glb_dir / "preset_merchant.glb"),
        ("Artisan (New)", args.glb_dir / "preset_artisan.glb"),
    ]
    existing = [(lbl, p) for lbl, p in presets if p.exists()]
    if existing:
        render_lineup(existing, args.out_dir / "presets_p2_lineup.png", "P2 Character Presets Lineup (6 Jobs)", cols_per_row=3)
        render_game_scale_comparison(existing, args.out_dir / "presets_p2_scales_64_96_128.png", "P2 Presets Game-Scale Visibility")
        render_motion_strip_grid(existing[:4], args.out_dir / "motion_strip_p2.png", "P2 4-Clip Animation Verification")
    for lbl, p in existing:
        render_four_view_sheet(p, args.out_dir / f"{p.stem}_4view.png", f"{lbl} — 4-View Sheet")
    print(f"Rendered {len(existing)} preset sheets to {args.out_dir}")


if __name__ == "__main__":
    main()
