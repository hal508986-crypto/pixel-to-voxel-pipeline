#!/usr/bin/env python3
"""v2 Dash研究用 レンダリングツール。

- 主要ポーズ Blocking コンタクトシート（位相ラベル付き）
- Dash 5視点コンタクトシート / ボーンオーバーレイ / オニオンスキン+軌跡 / テレメトリグラフ
- 実移動モード GIF（地面グリッドが -Z にスクロールし、前進感を視覚検証）
- 4体以上同時並び比較 GIF（Baseline 0, Baseline 1, Cand A/B/C/Best）
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import imageio.v2 as imageio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw

V2_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = V2_ROOT.parent
sys.path.insert(0, str(WORKSPACE_ROOT / "exp" / "scripts"))

import exp_render as v1_render  # noqa: E402
from exp_render import FastGLBRenderer, VIEWS, FPS, VPM  # noqa: E402


def render_keypose_sheet(
    renderer: FastGLBRenderer,
    clip_name: str,
    keyposes: List[Tuple[int, str]],
    out_path: Path,
    views: List[str] | None = None,
    cell_size: int = 192,
    show_bones: bool = True,
    title: str = "",
) -> None:
    """主要ポーズ（Contact / Down / Passing / Push-off / Flight 等）のコンタクトシートを出力する。"""
    if views is None:
        views = ["side", "quarter", "front"]
    header_h = 26 if title else 0
    W = len(keyposes) * cell_size
    H = header_h + len(views) * cell_size
    sheet = Image.new("RGB", (W, H), (24, 30, 38))
    draw = ImageDraw.Draw(sheet)
    if title:
        draw.text((8, 6), title, fill=(240, 245, 250))

    for col_idx, (frame_idx, phase_lbl) in enumerate(keyposes):
        V, jpos = renderer.pose_mesh(clip_name, frame_idx)
        for row_idx, v in enumerate(views):
            lbl = f"{phase_lbl} | f{frame_idx} ({VIEWS[v][2]})"
            tile = renderer.render_frame(V, jpos, v, size=cell_size, show_bones=show_bones, label=lbl)
            sheet.paste(tile, (col_idx * cell_size, header_h + row_idx * cell_size))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def render_world_move_frame(
    renderer: FastGLBRenderer,
    V: np.ndarray,
    jpos: np.ndarray,
    view: str,
    world_z_offset: float,
    size: int = 224,
    label: str | None = None,
) -> Image.Image:
    """地面グリッドが world_z_offset 分だけ -Z 方向にスクロールする実移動フレームを描画する。"""
    az, el, _ = VIEWS[view]
    right, up, cam_dir = renderer._camera_basis(az, el)

    img = Image.new("RGB", (size, size), (242, 245, 249))
    draw = ImageDraw.Draw(img)

    # Scrolling ground grid at Y=0: lines move backward (-Z) as character moves forward (+Z)
    grid_step = 0.25  # 0.25m (~17.5 vox)
    z_shift = world_z_offset % grid_step
    for gx_val in np.linspace(-1.0, 1.0, 9):
        seg = np.array([[gx_val, 0.0, -1.0], [gx_val, 0.0, 1.0]])
        px, py, _ = renderer.project(seg, view, size)
        col = (195, 204, 216) if abs(gx_val) > 1e-4 else (160, 174, 192)
        draw.line([(float(px[0]), float(py[0])), (float(px[1]), float(py[1]))], fill=col, width=1)

    for k in range(-5, 6):
        gz = k * grid_step - z_shift
        if -1.05 <= gz <= 1.05:
            seg = np.array([[-1.0, 0.0, gz], [1.0, 0.0, gz]])
            px, py, _ = renderer.project(seg, view, size)
            # Highlight every 1.0m marker
            world_line_idx = round((world_z_offset + gz) / grid_step)
            is_major = (world_line_idx % 4 == 0)
            col = (110, 145, 190) if is_major else (195, 204, 216)
            w = 2 if is_major else 1
            draw.line([(float(px[0]), float(py[0])), (float(px[1]), float(py[1]))], fill=col, width=w)

    # Contact shadow
    pel = jpos[renderer.name_to_j["Pelvis"]]
    sh_ang = np.linspace(0, 2 * math.pi, 24)
    sh_r = 0.24 * max(0.55, 1.0 - max(0.0, pel[1] - 0.57) * 0.6)
    sh_pts = np.stack([pel[0] + sh_r * np.cos(sh_ang), np.zeros_like(sh_ang), pel[2] + sh_r * np.sin(sh_ang)], axis=1)
    sx, sy, _ = renderer.project(sh_pts, view, size)
    draw.polygon([(float(sx[i]), float(sy[i])) for i in range(len(sh_ang))], fill=(212, 218, 226))

    # Mesh triangles
    v0 = V[renderer.tris[:, 0]]
    v1 = V[renderer.tris[:, 1]]
    v2 = V[renderer.tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    fn = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-9)
    vis = (fn @ cam_dir) > 0.0
    if np.any(vis):
        tv0, tv1, tv2 = v0[vis], v1[vis], v2[vis]
        tfn = fn[vis]
        tcol = renderer.tri_colors[vis]
        order = np.argsort(((tv0 + tv1 + tv2) / 3.0) @ cam_dir)
        l_key = np.array([0.35, 0.80, 0.48]); l_key /= np.linalg.norm(l_key)
        l_fill = np.array([-0.5, 0.3, -0.4]); l_fill /= np.linalg.norm(l_fill)
        diff = np.clip(tfn @ l_key, 0.0, 1.0) * 0.48 + np.clip(tfn @ l_fill, 0.0, 1.0) * 0.14 + 0.52
        shaded = np.clip(tcol * diff[:, None] * 255.0, 0, 255).astype(np.uint8)
        all_v = np.concatenate([tv0, tv1, tv2], axis=0)
        px, py, _ = renderer.project(all_v, view, size)
        n_vis = len(tv0)
        px0, px1, px2 = px[:n_vis], px[n_vis:2 * n_vis], px[2 * n_vis:]
        py0, py1, py2 = py[:n_vis], py[n_vis:2 * n_vis], py[2 * n_vis:]
        for idx in order:
            c = (int(shaded[idx, 0]), int(shaded[idx, 1]), int(shaded[idx, 2]))
            draw.polygon([(float(px0[idx]), float(py0[idx])), (float(px1[idx]), float(py1[idx])), (float(px2[idx]), float(py2[idx]))], fill=c)

    if label:
        draw.rectangle([0, 0, size, 18], fill=(30, 38, 48))
        draw.text((6, 3), label, fill=(240, 245, 250))
    return img


def render_world_move_gif(
    renderer: FastGLBRenderer,
    clip_name: str,
    world_speed_m_s: float,
    out_path: Path,
    views: List[str] | None = None,
    cell_size: int = 200,
    tag: str = "",
    n_cycles: int = 2,
) -> None:
    """実移動（地面スクロール）GIF を生成する。"""
    if views is None:
        views = ["side", "quarter"]
    clip = renderer.rig.clip_by_name(clip_name)
    n_frames = int(round(clip.duration * FPS))
    frames_imgs = []
    total_f = n_frames * n_cycles
    for step in range(total_f):
        f = step % n_frames
        t = step / FPS
        wz = world_speed_m_s * t
        V, jpos = renderer.pose_mesh(clip_name, f)
        strip = Image.new("RGB", (len(views) * cell_size, cell_size), (242, 245, 249))
        for i, v in enumerate(views):
            lbl = f"{tag} {world_speed_m_s:.2f}m/s ({VIEWS[v][2]})"
            tile = render_world_move_frame(renderer, V, jpos, v, wz, size=cell_size, label=lbl)
            strip.paste(tile, (i * cell_size, 0))
        frames_imgs.append(np.array(strip))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimsave(out_path, frames_imgs, duration=1000.0 / FPS, loop=0)


def render_lineup_gif(
    models: List[Tuple[str, Path, float]],  # (label, glb_path, world_speed_m_s)
    out_path: Path,
    view: str = "quarter",
    cell_size: int = 192,
    duration_s: float = 2.4,
    phase_sync: bool = False,
) -> None:
    """4体以上のモデルを同時再生・並列比較する GIF を生成する（実移動対応）。"""
    renderers = [(lbl, FastGLBRenderer(p), spd) for lbl, p, spd in models]
    n_out = int(round(duration_s * FPS))
    frames_imgs = []
    for step in range(n_out):
        t = step / FPS
        strip = Image.new("RGB", (len(renderers) * cell_size, cell_size), (242, 245, 249))
        for idx, (lbl, r, spd) in enumerate(renderers):
            clip = r.rig.clip_by_name("Dash")
            n_f = int(round(clip.duration * FPS))
            if phase_sync:
                phase = (step / n_out) * 3.0  # 3 cycles over duration
                f_float = (phase % 1.0) * n_f
            else:
                f_float = (t % clip.duration) * FPS
            V, jpos = r.pose_mesh("Dash", f_float)
            wz = spd * t
            tile = render_world_move_frame(r, V, jpos, view, wz, size=cell_size, label=f"{lbl} ({spd:.2f}m/s)")
            strip.paste(tile, (idx * cell_size, 0))
        frames_imgs.append(np.array(strip))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimsave(out_path, frames_imgs, duration=1000.0 / FPS, loop=0)


def render_v2_dash_bundle(glb_path: Path, audit_dir: Path, out_dir: Path, tag: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    renderer = FastGLBRenderer(glb_path)
    telemetry = json.loads((audit_dir / "telemetry.json").read_text(encoding="utf-8"))
    audit_full = json.loads((audit_dir / "audit_full.json").read_text(encoding="utf-8"))

    v1_render.render_contact_sheet(
        renderer, "Dash", ["front", "side", "back", "front34", "quarter"],
        out_dir / "contact_Dash.png", n_cols=8, cell_size=160, show_bones=False,
        title=f"{tag} | Dash - 5-View Contact Sheet"
    )
    v1_render.render_contact_sheet(
        renderer, "Dash", ["side", "quarter"],
        out_dir / "bones_Dash.png", n_cols=8, cell_size=160, show_bones=True,
        title=f"{tag} | Dash - Bone Overlay"
    )
    v1_render.render_multiview_gif(
        renderer, "Dash", ["front", "side", "quarter"],
        out_dir / "anim_Dash.gif", cell_size=192, show_bones=False,
    )
    v1_render.render_onion_and_trajectories(
        renderer, telemetry, "Dash", out_dir / "onion_Dash.png", cell_size=260,
    )
    v1_render.render_telemetry_graphs(
        telemetry, "Dash", out_dir / "graphs_Dash.png", title_prefix=tag,
    )
    rec_speed = float(audit_full["world_speed_analysis"]["recommended_speed_m_s"])
    render_world_move_gif(
        renderer, "Dash", rec_speed, out_dir / "world_move_Dash.gif",
        views=["side", "quarter"], cell_size=192, tag=tag, n_cycles=2,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--audit-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tag", type=str, default="Candidate")
    args = parser.parse_args()
    render_v2_dash_bundle(args.glb, args.audit_dir, args.out_dir, args.tag)
    print(f"Rendered v2 Dash bundle for {args.tag} -> {args.out_dir}")


if __name__ == "__main__":
    main()
