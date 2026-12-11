#!/usr/bin/env python3
"""2候補の並列比較シート・並列GIF・ブラインド評価用シートを生成するスクリプト。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

import imageio.v2 as imageio
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exp_render import FPS, VIEWS, FastGLBRenderer  # noqa: E402


def render_side_by_side_sheet(
    glb_a: Path,
    glb_b: Path,
    label_a: str,
    label_b: str,
    clip_name: str,
    out_path: Path,
    views: List[str] = ("side", "quarter"),
    n_cols: int = 8,
    cell_size: int = 160,
) -> None:
    ra = FastGLBRenderer(glb_a)
    rb = FastGLBRenderer(glb_b)
    ca = ra.rig.clip_by_name(clip_name)
    cb = rb.rig.clip_by_name(clip_name)
    fa_max = int(round(ca.duration * FPS))
    fb_max = int(round(cb.duration * FPS))

    header_h = 26
    row_gap = 6
    W = n_cols * cell_size
    H = header_h + len(views) * (2 * cell_size + row_gap)
    sheet = Image.new("RGB", (W, H), (22, 28, 36))
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 6), f"{clip_name} Comparison: Top={label_a} vs Bottom={label_b}", fill=(240, 245, 250))

    y_cursor = header_h
    for v in views:
        for col in range(n_cols):
            frac = col / float(n_cols - 1)
            fa = int(round(frac * fa_max))
            fb = int(round(frac * fb_max))
            Va, ja = ra.pose_mesh(clip_name, fa)
            Vb, jb = rb.pose_mesh(clip_name, fb)
            ta = ra.render_frame(Va, ja, v, size=cell_size, label=f"{label_a} {VIEWS[v][2]} f{fa}")
            tb = rb.render_frame(Vb, jb, v, size=cell_size, label=f"{label_b} {VIEWS[v][2]} f{fb}")
            sheet.paste(ta, (col * cell_size, y_cursor))
            sheet.paste(tb, (col * cell_size, y_cursor + cell_size))
        y_cursor += 2 * cell_size + row_gap

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def render_side_by_side_gif(
    glb_a: Path,
    glb_b: Path,
    label_a: str,
    label_b: str,
    clip_name: str,
    out_path: Path,
    views: List[str] = ("side", "quarter"),
    cell_size: int = 192,
) -> None:
    ra = FastGLBRenderer(glb_a)
    rb = FastGLBRenderer(glb_b)
    ca = ra.rig.clip_by_name(clip_name)
    cb = rb.rig.clip_by_name(clip_name)
    fa_max = int(round(ca.duration * FPS))
    fb_max = int(round(cb.duration * FPS))
    n_steps = fa_max if ca.loop else fa_max + 1

    frames = []
    W = len(views) * 2 * cell_size
    H = cell_size
    for step in range(n_steps):
        frac = step / float(max(fa_max, 1))
        fa = min(step, fa_max)
        fb = min(int(round(frac * fb_max)), fb_max)
        Va, ja = ra.pose_mesh(clip_name, fa)
        Vb, jb = rb.pose_mesh(clip_name, fb)
        canvas = Image.new("RGB", (W, H), (242, 245, 249))
        x = 0
        for v in views:
            ta = ra.render_frame(Va, ja, v, size=cell_size, label=f"{label_a} {VIEWS[v][2]} f{fa:02d}")
            tb = rb.render_frame(Vb, jb, v, size=cell_size, label=f"{label_b} {VIEWS[v][2]} f{fb:02d}")
            canvas.paste(ta, (x, 0))
            canvas.paste(tb, (x + cell_size, 0))
            x += 2 * cell_size
        frames.append(np.array(canvas))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimsave(out_path, frames, duration=1000.0 / FPS, loop=0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb-a", type=Path, required=True)
    parser.add_argument("--glb-b", type=Path, required=True)
    parser.add_argument("--label-a", type=str, default="Baseline")
    parser.add_argument("--label-b", type=str, default="Candidate")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--clips", type=str, default="Idle,Walk,Dash,Jump")
    parser.add_argument("--no-gif", action="store_true")
    args = parser.parse_args()

    for cname in [c.strip() for c in args.clips.split(",") if c.strip()]:
        render_side_by_side_sheet(
            args.glb_a, args.glb_b, args.label_a, args.label_b,
            cname, args.out_dir / f"compare_{cname}.png"
        )
        if not args.no_gif:
            render_side_by_side_gif(
                args.glb_a, args.glb_b, args.label_a, args.label_b,
                cname, args.out_dir / f"compare_{cname}.gif"
            )
    print(f"Comparison assets written to {args.out_dir}")


if __name__ == "__main__":
    main()
