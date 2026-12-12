"""EnvFX の水面（E4 の近景: 二相の移流）の数値参照と、水辺タイル v2 の動きプレビュー GIF。

    python scripts/water_motion_preview.py                 # outputs/srpg_water_v2/previews/motion/ に GIF と静止画
    python scripts/water_motion_preview.py --out DIR --frames 48 --fps 8

- 参照元: viewer/shaders/voxel_lit.fs の waterDetail() / riverField() / lakeBank() / waterBlend() / waterWarp()、
  viewer/src/main.cpp の SetWaterSurface()（位相 = 経過時間を 0.5/流速 秒で折り返し、1/8192 に丸める）、
  共有ノイズは envfx_schema._magma_texture()（256²、POINT・REPEAT で読む）。
- 近景（footprint <= 0.85）の色だけを再現する。ライト・影・遠景への溶け込み・雨の波紋は省略。
  シェーダーは画素ごとだが、水面の模様は 1/24 m のセルで量子化されているので、面の中心 1 点で判定する。
- 世界座標は タイル (tx, ty) の中心を (tx, -ty) m に置き、vox の北（+y）を世界 -Z とみなす。
  タイルを yaw k×90° で置いたときのローカル座標は、その逆回転で求める（waterLocal 相当）。
- 湖岸の outer / saddle はシェーダーに形状が無いので焼き込み色のまま（実機でも静的）。
- 最終確認は Windows の quarter_viewer.exe。この GIF は実機の代用。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
import procedural_water_tiles as W
from voxel_iso_preview import hstack, label, render_iso, vstack
from water_autotile import entry

T = W.T
SHAPE_INDEX = {"river_straight": 0, "river_corner": 1, "river_t_junction": 2, "river_cross": 3, "river_end": 4,
               "river_waterfall": 5, "lake_water_deep": 6, "lake_water_shore_straight": 7, "lake_water_shore_inner": 8}
FLOW_SPEED = {"lake": 0.04, "river": 0.15}   # build_envfx_water_fixtures._write_sidecar の既定
FOAM_WIDTH = 0.08
RIVER_EDGES = ((0.0, -1.0), (1.0, 0.0), (0.0, 1.0), (-1.0, 0.0))   # N, E, S, W（p.y は南が正）
RIVER_MASKS = (5, 3, 11, 15, 4, 5)
RIVER_INFLOWS = (1, 1, 1, 9, 0, 1)
TURN = np.array([[0.857, -0.515], [0.515, 0.857]])   # mat2(0.857, 0.515, -0.515, 0.857)（列優先）


@lru_cache(maxsize=1)
def noise_texture() -> np.ndarray:
    from envfx_schema import _magma_texture
    pixels, _ = _magma_texture()
    return np.frombuffer(bytes(pixels), dtype=np.uint8).reshape(256, 256, 4).astype(np.float64) / 255.0


def sample(uv: np.ndarray) -> np.ndarray:
    """POINT・REPEAT の texture()。uv[..., 2] → RGBA[..., 4]。"""
    tex = noise_texture()
    ix = np.floor(uv[..., 0] * 256).astype(np.int64) % 256
    iy = np.floor(uv[..., 1] * 256).astype(np.int64) % 256
    return tex[iy, ix]


def water_blend(a: np.ndarray, b: np.ndarray, w: float) -> np.ndarray:
    mu = 0.5351
    blended = (a[..., 1] + (b[..., 1] - a[..., 1]) * w - mu) / math.sqrt(w * w + (1 - w) * (1 - w)) + mu
    return np.stack([a[..., 0] + (b[..., 0] - a[..., 0]) * w, np.clip(blended, 0, 1)], axis=-1)


def water_warp(q: np.ndarray) -> np.ndarray:
    tau = 2 * math.pi
    return 0.125 * np.stack([np.sin(tau * (q[..., 0] / 3.1 + q[..., 1] / 4.7) + 0.7),
                             np.sin(tau * (q[..., 0] / 5.3 - q[..., 1] / 3.7) + 2.1)], axis=-1)


def _smoothstep(a, b, x):
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def river_field(shape: int, p: Tuple[float, float]) -> Tuple[Tuple[float, float], float]:
    """riverField() の移植。(ローカルの流向, bank)。"""
    px, py = p
    merge_east = shape == 9
    if merge_east:
        shape = 2
    if shape in (0, 5):
        return (0.0, 1.0), 0.25 - abs(px)
    mask, inflow = RIVER_MASKS[shape], 9 if merge_east else RIVER_INFLOWS[shape]
    nearest, edge_along, edge_side = 2.0, -1.0, 0.0
    blended, edge_flow, wsum = [0.0, 0.0], (0.0, 0.0), 0.0
    for i, (ex, ey) in enumerate(RIVER_EDGES):
        bit = 1 << i
        if not mask & bit:
            continue
        along = px * ex + py * ey
        across = abs(px * -ey + py * ex)
        nearest = min(nearest, math.hypot(across, min(0.0, along)))
        flow = (-ex, -ey) if inflow & bit else (ex, ey)
        tx, ty = px - 0.5 * ex, py - 0.5 * ey
        w = 1.0 / (0.015625 + tx * tx + ty * ty)
        blended[0] += w * flow[0]
        blended[1] += w * flow[1]
        wsum += w
        if along > edge_along:
            edge_along, edge_flow, edge_side = along, flow, across
    if edge_along >= 0.375:
        return edge_flow, 0.25 - edge_side
    flow = (0.0, 1.0)
    if shape == 1:
        ax, ay = px - 0.5, py + 0.5
        nearest = abs(math.hypot(ax, ay) - 0.5)
        n = math.hypot(ay, -ax)
        flow = (ay / n, -ax / n)
    elif shape in (2, 3):
        s = _smoothstep(0.04, 0.27, math.hypot(px, py))
        flow = (blended[0] / wsum * s, blended[1] / wsum * s)
    elif shape == 4:
        L = max(math.hypot(px, py), 1e-5)
        s = _smoothstep(0.015, 0.12, math.hypot(px, py))
        flow = (px / L * s, py / L * s)
    eb = _smoothstep(0.26, 0.375, edge_along)
    bank = 0.25 - nearest if shape == 1 else (0.25 - nearest) * (1 - eb) + (0.25 - edge_side) * eb
    return (flow[0] * (1 - eb) + edge_flow[0] * eb, flow[1] * (1 - eb) + edge_flow[1] * eb), bank


def lake_bank(shape: int, p: np.ndarray) -> np.ndarray:
    """lakeBank() の移植（p[..., 2]）。"""
    if shape == 6:
        return np.ones(p.shape[:-1])
    cx = (p[..., 0] + 0.5) * 24 - 0.5
    cy = (0.5 - p[..., 1]) * 24 - 0.5
    edge = np.minimum(np.minimum(cx, cy), 23 - np.maximum(cx, cy))
    wiggle = np.clip(edge / 4, 0, 1) * (0.95 * np.sin(cx * 0.42 + cy * 0.29) + 0.65 * np.cos(cy * 0.37 - cx * 0.21))
    if shape == 7:
        dist = p[..., 1].copy()
    else:
        dist = 0.5 - np.hypot(p[..., 0] - 0.5, p[..., 1] - 0.5)
        sx = np.clip((p[..., 0] - 0.375) / 0.1, 0, 1)
        sx = sx * sx * (3 - 2 * sx)
        dist = np.where(p[..., 0] >= 0.375, dist + (p[..., 1] - dist) * sx, dist)
        sy = np.clip((p[..., 1] - 0.375) / 0.1, 0, 1)
        sy = sy * sy * (3 - 2 * sy)
        dist = np.where(p[..., 1] >= 0.375, dist + (p[..., 0] - dist) * sy, dist)
    return dist - wiggle / 24.0


def phase(elapsed: float, lake: bool) -> float:
    period = 0.5 / FLOW_SPEED["lake" if lake else "river"]
    return round(math.fmod(elapsed, period) / period * 8192.0) / 8192.0


LAKE_RAMP = ("water_deep", "water_mid", "water_teal", "water_glint")
RIVER_RAMP = ("wat_deep", "wat_mid", "wat_light", "wat_foam")


def water_detail(lake: bool, world: np.ndarray, bank: np.ndarray, flow: np.ndarray, a: float) -> np.ndarray:
    """waterDetail() の近景（footprint <= 0.85）。戻り値は W.C のパレット番号。"""
    q = np.floor(world * 24.0 + 1e-4) / 24.0
    freq = np.array([1.55, 6.2]) / 16.0 if lake else np.array([28.8, 28.8]) / 16.0
    turn = np.eye(2) if lake else TURN
    base = q * freq + (0.0 if lake else water_warp(q))
    uv = base @ turn.T
    travel = (flow * freq * 0.5) @ turn.T
    b = (a + 0.5) % 1.0
    noise = water_blend(sample(uv - a * travel)[..., [0, 2]], sample(uv - b * travel)[..., [0, 2]], abs(2 * a - 1))
    ramp = [W.C[n] for n in (LAKE_RAMP if lake else RIVER_RAMP)]
    dark, bright = (0.55, 0.60) if lake else (0.38, 0.85)
    foam = (bank < FOAM_WIDTH) & (noise[..., 0] < 0.12) if lake else np.zeros(len(bank), bool)
    out = np.where(noise[..., 1] < dark, ramp[0], np.where(noise[..., 1] < bright, ramp[1], ramp[2]))
    out = np.where(foam | (noise[..., 0] > (0.62 if lake else 0.90)), ramp[3], out)
    line = W.C["water_foam"] if lake else W.C["wat_foam"]
    return np.where(bank < 1.0 / 24.0, line, out)


# ---------------------------------------------------------------------------
# タイル配置 → 面ごとの水面パラメータ
# ---------------------------------------------------------------------------
def _rot_local(v: np.ndarray, k: int) -> np.ndarray:
    """ワールド XZ → ローカル XZ（R^-k。R(x, z) = (z, -x) が yaw +90）。"""
    out = v.copy()
    for _ in range(k % 4):
        out = np.stack([-out[..., 1], out[..., 0]], axis=-1)
    return out


def _axis_x(k: int) -> np.ndarray:
    v = np.array([1.0, 0.0])
    for _ in range(k % 4):
        v = np.array([v[1], -v[0]])
    return v


def shape_of(key: str) -> str | None:
    kind, _, sub = key.partition(":")
    if kind in ("deep", "lily", "reeds"):
        return "lake_water_deep"
    if kind == "shore":
        return W.SHORE_ENVFX.get(sub)
    if kind in ("river", "riverh"):
        return f"river_{sub}"
    if kind == "waterfall":
        return "river_waterfall"
    if kind == "mouth":
        return "lake_water_shore_straight"    # 湖の面だけ（川の短い区間は焼き込み色）
    return None


def waterfall_fall(elapsed: float) -> float:
    """main.cpp: 1/24 m ずつ 8 Hz で下降し、ノイズの縦周期（16/5.5）で折り返す。"""
    return math.fmod(math.floor(elapsed * 8.0) / 24.0, 16.0 / 5.5)


def waterfall_color(along: np.ndarray, y_m: np.ndarray, fall: float) -> np.ndarray:
    """waterfallColor() の移植。along = 幅方向の世界座標（m）、y_m = タイル原点からの高さ（m）。
    白 (238, 250, 255) はパレットに無いので wat_foam で代用する。"""
    q = np.floor(np.stack([along, y_m], axis=-1) * 24.0 + 1e-4) / 24.0
    n = sample((q + np.array([0.0, fall])) * np.array([14.0, 5.5]) / 16.0)[..., 0]
    white = (y_m >= 0.375 - 1 / 24) | (y_m <= -0.125 + 1 / 24) | (n >= 0.28)
    return np.where(white | (n >= 0.12), W.C["wat_foam"], W.C["wat_light"])


def make_recolor(layout: Sequence[Sequence[Tuple[str, int]]], elapsed: float, envfx: bool = True):
    """render_iso の recolor。layout[ty][tx] = (キー, 回転 k) か (キー, 回転 k, 段 base)。"""
    lake_slots = set(W.water_slots("water_"))
    river_slots = set(W.water_slots("wat_"))

    def recolor(centers: np.ndarray, cols: np.ndarray) -> np.ndarray:
        out = cols.copy()
        if not envfx:
            return out
        top = np.isclose(centers[:, 2] % 1.0, 0.0) & np.isclose(centers[:, 0] % 1.0, 0.5)
        tx = np.floor(centers[:, 0] / T).astype(int)
        ty = np.floor(centers[:, 1] / T).astype(int)
        world = np.stack([centers[:, 0] / T - 0.5, -(centers[:, 1] / T - 0.5)], axis=1)
        for (x, y) in {(a, b) for a, b in zip(tx[top], ty[top])}:
            key, k, _ = entry(layout[y][x])
            shape = shape_of(key)
            if shape is None:
                continue
            lake = shape.startswith("lake_")
            m = top & (tx == x) & (ty == y) & np.isin(cols, list(lake_slots if lake else river_slots))
            if not m.any():
                continue
            local = _rot_local(world[m] - np.array([x, -y]), k)
            sid = SHAPE_INDEX[shape]
            if lake:
                bank = lake_bank(sid, local)
                flow = np.tile(np.array([0.8, 0.6]), (len(local), 1))
            else:
                res = [river_field(sid, tuple(p)) for p in local]
                bank = np.array([r[1] for r in res])
                lf = np.array([r[0] for r in res])
                ax = _axis_x(k)
                flow = lf[:, :1] * ax + lf[:, 1:] * np.array([-ax[1], ax[0]])
            out[m] = water_detail(lake, world[m], bank, flow, phase(elapsed, lake))
        # 滝の幕（上を向いていない水の面）
        side = ~top & np.isin(cols, list(river_slots)) & (centers[:, 2] > W.RIVER_Z + 1)
        for (x, y) in {(a, b) for a, b in zip(tx[side], ty[side])}:
            key, k, base = entry(layout[y][x])
            if key != "waterfall":
                continue
            m = side & (tx == x) & (ty == y)
            ax = _axis_x(k)
            along = world[m] @ ax
            out[m] = waterfall_color(along, (centers[m, 2] - W.S - base * W.S) / T, waterfall_fall(elapsed))
        return out

    return recolor


def frames(field: np.ndarray, layout, n: int, fps: float, scale: float) -> List:
    pal = {i + 1: c for i, c in enumerate(W.PALETTE)}
    return [render_iso(field, pal, scale, recolor=make_recolor(layout, f / fps)) for f in range(n)]


def save_gif(images, path: Path, fps: float) -> None:
    images[0].save(path, save_all=True, append_images=images[1:], duration=int(1000 / fps), loop=0, optimize=True)


def motion_stats(field: np.ndarray, layout, n: int = 24, fps: float = 8.0) -> dict:
    """水面の面のうち、1 フレームで色が変わる割合（湖・川）。"""
    from voxel_iso_preview import _faces
    corners, cols, _, _ = _faces(field)
    centers = corners.mean(axis=1)
    seq = [make_recolor(layout, f / fps)(centers, cols) for f in range(n)]
    changed = np.mean([np.mean(a != b) for a, b in zip(seq[:-1], seq[1:])])
    water = np.isin(cols, W.water_slots("water_") + W.water_slots("wat_"))
    top = np.isclose(centers[:, 2] % 1.0, 0.0)
    m = water & top
    per = [np.mean(a[m] != b[m]) for a, b in zip(seq[:-1], seq[1:])]
    return {"water_top_faces": int(m.sum()), "changed_per_frame_pct": round(100 * float(np.mean(per)), 1),
            "all_faces_changed_pct": round(100 * float(changed), 2)}


def preview(out_dir: Path, n: int = 48, fps: float = 8.0) -> dict:
    import build_srpg_water_v2 as B
    out_dir.mkdir(parents=True, exist_ok=True)
    layout = B.map_layout()
    field = B.assemble(layout, B._new_tile)
    pal = {i + 1: c for i, c in enumerate(W.PALETTE)}
    imgs = frames(field, layout, n, fps, 3.2)
    save_gif(imgs, out_dir / "water_motion_map_v2.gif", fps)
    off = render_iso(field, pal, 3.2)
    hstack([label(off, "EnvFX OFF (baked colors)"), label(imgs[0], "EnvFX ON (shader reference, t=0)")]).save(
        out_dir / "water_off_vs_on_map.png")

    # 近景: 湖岸＋深水＋睡蓮、川（直線・曲がり）。rows[ty][tx]、ty = 0 が南
    lake_rows = [[("shore:straight", 2), ("shore:straight", 2)], [("deep", 0), ("lily", 0)]]
    river_rows = [[("river:straight", 0), ("grass:b", 0)], [("river:corner", 3), ("river:straight", 1)]]
    out = {}
    for name, rows in (("lake", lake_rows), ("river", river_rows)):
        g = B.assemble_rows(rows)
        imgs = frames(g, rows, n, fps, 7.0)
        save_gif(imgs, out_dir / f"water_motion_{name}_closeup.gif", fps)
        out[name] = motion_stats(g, rows, 16, fps)
    out["map"] = motion_stats(field, layout, 16, fps)
    (out_dir / "water_motion_stats.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def preview_highland(out_dir: Path, n: int = 48, fps: float = 8.0) -> dict:
    """高台の源流 → 滝 → 川 → 河口 → 湖 の見本マップと、滝・河口の近景の GIF。"""
    import build_srpg_water_v2 as B
    out_dir.mkdir(parents=True, exist_ok=True)
    layout = B.highland_layout()
    field = B.assemble(layout, B._new_tile)
    imgs = frames(field, layout, n, fps, 2.8)
    save_gif(imgs, out_dir / "water_motion_highland_map.gif", fps)
    falls = [[("plateau:a", 0), ("riverh:end", 0), ("plateau:b", 0)],
             [("cliff:straight", 0), ("waterfall", 0), ("cliff:straight", 0)],
             [("grass:a", 0), ("river:straight", 0), ("grass:b", 0)]][::-1]
    mouth = [[("shore:straight", 0), ("mouth", 0), ("shore:straight", 0)],
             [("grass:c", 0), ("river:straight", 0), ("grass:a", 0)]]
    out = {"map": motion_stats(field, layout, 16, fps)}
    for name, rows in (("waterfall", falls), ("mouth", mouth)):
        g = B.assemble_rows(rows)
        imgs = frames(g, rows, n, fps, 5.5)
        save_gif(imgs, out_dir / f"water_motion_{name}_closeup.gif", fps)
        out[name] = motion_stats(g, rows, 16, fps)
    (out_dir / "water_motion_highland_stats.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def preview_levels(out_dir: Path, n: int = 48, fps: float = 8.0) -> dict:
    """段 0〜3 の見本マップ（坂・段ごとの滝）の GIF。"""
    import build_srpg_water_v2 as B
    out_dir.mkdir(parents=True, exist_ok=True)
    layout = B.levels_layout()
    field = B.assemble(layout, B._new_tile)
    save_gif(frames(field, layout, n, fps, 2.6), out_dir / "water_motion_levels_map.gif", fps)
    out = {"map": motion_stats(field, layout, 16, fps)}
    (out_dir / "water_motion_levels_stats.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_water_v2" / "previews" / "motion")
    ap.add_argument("--frames", type=int, default=48)
    ap.add_argument("--fps", type=float, default=8.0)
    args = ap.parse_args()
    print(json.dumps(preview(args.out, args.frames, args.fps), indent=2))
    print(json.dumps(preview_highland(args.out, args.frames, args.fps), indent=2))
    print(json.dumps(preview_levels(args.out, args.frames, args.fps), indent=2))


if __name__ == "__main__":
    main()
