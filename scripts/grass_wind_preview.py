"""EnvFX の草の風（E5b-2: 既存パレット内で明暗帯を動かす）の数値参照と簡易プレビュー。

    python scripts/grass_wind_preview.py            # outputs/srpg_grass_v2/previews/wind/ に GIF と指標
    python scripts/grass_wind_preview.py --out DIR

- 参照元: viewer/shaders/voxel_lit.fs の grassColor() と viewer/src/envfx_wind.h の WindFrame::Set()。
  シェーダーは画素ごとに位相を計算するが、ここでは面の中心 1 点で判定する（簡易）。
  fwidth による遠景の打ち切り（detail）は近景として 1 に固定する。
- 世界座標は タイル配置 + (vox - 12) / 24 m。vox の北（+y）を世界 -Z とみなす（向きは見た目の比較にだけ使う）。
- 最終確認は Windows の quarter_viewer.exe（scripts/capture_grass_v2_wind.py）。この GIF は実機の代用。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
from procedural_grass_tiles import T, TILE_BUILDERS, envfx_grass_palette, luminance, make_palette
from voxel_iso_preview import hstack, label, render_iso, tile_grid

WIND_THRESHOLD = 0.25  # voxel_lit.fs: wave > 0.25 → +1, wave < -0.25 → -1
WIND_PERIOD_S = 3.8


def wind_motion(time: float, speed: float = 8.0, yaw_deg: float = 0.0) -> np.ndarray:
    """envfx_wind.h WindFrame::Set の motion（x, z, 強さ, 位相）。speed は 0..8。"""
    angle = math.radians(yaw_deg)
    wind_time = time * (0.8 + 0.4 * (speed / 8.0))
    return np.array([math.cos(angle), math.sin(angle), speed / 8.0,
                     math.fmod(wind_time, WIND_PERIOD_S) * (2.0 * math.pi / WIND_PERIOD_S)])


def grass_wind_shift(x, z, motion: Sequence[float]) -> np.ndarray:
    """grassColor() の段差（-1, 0, +1）。x, z は世界座標 m。"""
    phase = (np.asarray(x) * motion[0] + np.asarray(z) * motion[1]) * 2.4 - motion[3]
    wave = np.sin(phase) * min(motion[2], 1.0)
    return np.where(wave > WIND_THRESHOLD, 1, np.where(wave < -WIND_THRESHOLD, -1, 0))


def grass_order(palette: Dict[int, Tuple[int, int, int]], grass_rgb: Sequence[Sequence[int]]) -> np.ndarray:
    """パレット番号 → sidecar palette 内の位置（草でない色は -1）。"""
    order = np.full(256, -1, dtype=int)
    for idx, rgb in palette.items():
        for k, g in enumerate(grass_rgb):
            if tuple(rgb) == tuple(g):
                order[idx] = k
    return order


def apply_wind(cols: np.ndarray, world_xz: np.ndarray, motion, palette, grass_rgb) -> np.ndarray:
    """面ごとの色番号に風の段差を当てる（シェーダーと同じく端はクランプ）。"""
    order = grass_order(palette, grass_rgb)
    back = {k: idx for idx, k in ((i, order[i]) for i in palette) if k >= 0}
    k = order[cols]
    shift = grass_wind_shift(world_xz[:, 0], world_xz[:, 1], motion)
    moved = np.clip(k + shift, 0, len(grass_rgb) - 1)
    out = cols.copy()
    hit = k >= 0
    out[hit] = np.array([back[int(m)] for m in moved[hit]], dtype=cols.dtype)
    return out


def _world_xz(centers: np.ndarray) -> np.ndarray:
    return np.stack([(centers[:, 0] - T / 2) / T, -(centers[:, 1] - T / 2) / T], axis=1)


def wind_stats(g: np.ndarray, palette, grass_rgb, frames: int = 36, fps: float = 6.0) -> dict:
    """天面のうち風で色が変わる割合と、変わったときの輝度差の平均（1 タイル、原点配置）。"""
    zs = (g > 0).shape[2] - 1 - np.argmax((g > 0)[:, :, ::-1], axis=2)
    xs, ys = np.indices(zs.shape)
    cols = g[xs, ys, zs].ravel()
    centers = np.stack([xs.ravel() + 0.5, ys.ravel() + 0.5, zs.ravel() + 1.0], axis=1)
    order = grass_order(palette, grass_rgb)
    lum = {i: luminance(palette[i]) for i in palette}
    changed, deltas = [], []
    for f in range(frames):
        moved = apply_wind(cols, _world_xz(centers), wind_motion(f / fps), palette, grass_rgb)
        diff = moved != cols
        changed.append(diff.mean())
        deltas += [abs(lum[int(a)] - lum[int(b)]) for a, b in zip(cols[diff], moved[diff])]
    return {"grass_top_share": float((order[cols] >= 0).mean()),
            "changed_top_share_mean": float(np.mean(changed)),
            "mean_luminance_step": float(np.mean(deltas)) if deltas else 0.0}


def _field_frames(field: np.ndarray, palette, sidecar_of, frames: int, fps: float, scale: float):
    """field は tile_grid の結果。sidecar_of(tx, ty) でタイルごとの草パレットを返す。"""
    images = []
    for f in range(frames):
        motion = wind_motion(f / fps)

        def recolor(centers, cols):
            out = cols.copy()
            tx = np.floor(centers[:, 0] / T).astype(int)
            ty = np.floor(centers[:, 1] / T).astype(int)
            local = centers.copy()
            local[:, 0] -= tx * T
            local[:, 1] -= ty * T
            xz = _world_xz(local) + np.stack([tx, -ty], axis=1)
            for key in {(a, b) for a, b in zip(tx, ty)}:
                m = (tx == key[0]) & (ty == key[1])
                out[m] = apply_wind(cols[m], xz[m], motion, palette, sidecar_of(*key))
            return out

        images.append(render_iso(field, palette, scale, recolor=recolor))
    return images


def preview(out_dir: Path, frames: int = 36, fps: float = 6.0) -> dict:
    from build_srpg_grass_v2 import old_tiles

    out_dir.mkdir(parents=True, exist_ok=True)
    idx, rgb = make_palette()
    new_pal = {i + 1: c for i, c in enumerate(rgb)}
    new = {k: fn(idx) for k, fn in TILE_BUILDERS.items()}
    old, old_pal = old_tiles()
    old_side = {k: json.loads((PROJECT_ROOT / "configs/envfx" / f"{k}.envfx.json").read_text(encoding="utf-8"))
                ["parameters"]["grass"]["palette"] for k in old}

    p, f = old["tile_grass_plain"], old["tile_grass_flowers"]
    old_layout = [["p", "f", "p", "p"], ["p", "p", "f", "p"], ["f", "p", "p", "f"], ["p", "p", "p", "p"]]
    new_layout = [["a", "b", "c", "f"], ["c", "a", "f", "b"], ["b", "f", "a", "c"], ["a", "c", "b", "a"]]
    old_map = {"p": "tile_grass_plain", "f": "tile_grass_flowers"}
    new_map = {"a": "tile_grass_plain_v2", "b": "tile_grass_plain_v2b", "c": "tile_grass_plain_v2c",
               "f": "tile_grass_flowers_v2"}
    old_field = tile_grid([[old[old_map[k]] for k in row] for row in old_layout])
    new_field = tile_grid([[new[new_map[k]] for k in row] for row in new_layout])
    old_frames = _field_frames(old_field, old_pal, lambda c, r: old_side[old_map[old_layout[r][c]]], frames, fps, 5)
    new_frames = _field_frames(new_field, new_pal, lambda c, r: envfx_grass_palette(new_map[new_layout[r][c]]),
                               frames, fps, 5)
    still_new = render_iso(new_field, new_pal, 5)
    images = [hstack([label(o, "initial + wind (speed 8)"), label(n, "new v2 + wind (speed 8)")])
              for o, n in zip(old_frames, new_frames)]
    images[0].save(out_dir / "wind_initial_left_v2_right.gif", save_all=True, append_images=images[1:],
                   duration=int(1000 / fps), loop=0)
    still = [hstack([label(still_new, "v2 still"), label(n, "v2 + wind")]) for n in new_frames]
    still[0].save(out_dir / "wind_v2_still_left_wind_right.gif", save_all=True, append_images=still[1:],
                  duration=int(1000 / fps), loop=0)
    meadow = [render_iso(tile_grid([[new["tile_meadow_h1_v2"]] * 3] * 3), new_pal, 5, recolor=lambda c, k, m=wind_motion(i / fps):
              apply_wind(k, _world_xz(c), m, new_pal, envfx_grass_palette("tile_meadow_h1_v2"))) for i in range(frames)]
    meadow[0].save(out_dir / "wind_meadow_v2_3x3.gif", save_all=True, append_images=meadow[1:],
                   duration=int(1000 / fps), loop=0)

    report = {"note": "面の中心1点で grassColor() を再現した簡易プレビュー。実機の quarter_viewer では未確認。",
              "initial": {k: wind_stats(g, old_pal, old_side[k], frames, fps) for k, g in old.items()},
              "new": {k: wind_stats(g, new_pal, envfx_grass_palette(k), frames, fps) for k, g in new.items()},
              "flower_faces_changed": 0}
    flower_ids = [new_pal_id for name, new_pal_id in idx.items() if name.startswith(("flower", "straw", "dirt", "stone"))]
    for i in range(frames):
        moved = apply_wind(np.array(flower_ids), np.zeros((len(flower_ids), 2)), wind_motion(i / fps), new_pal,
                           envfx_grass_palette("tile_grass_flowers_v2"))
        report["flower_faces_changed"] += int((moved != np.array(flower_ids)).sum())
    (out_dir / "wind_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_grass_v2" / "previews" / "wind")
    ap.add_argument("--frames", type=int, default=36)
    args = ap.parse_args()
    print(json.dumps(preview(args.out, args.frames), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
