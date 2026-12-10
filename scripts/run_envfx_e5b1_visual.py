"""E5b-1 の見た目一致の確認。W1（E5a の頂点ごと）と W4（インスタンス属性）の連番を撮り、差分と並べ GIF を出す。

使い方（プロジェクトルートで）: python scripts/run_envfx_e5b1_visual.py
出力: outputs/envfx/e5b1/visual/（W1/W4 の PNG 連番、並べた GIF、visual.json）
"""

import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

from envfx_schema import ROOT
from run_envfx_e0_e1_bench import VIEWERS, run_viewer

OUT = ROOT / "outputs/envfx/e5b1/visual"
# (名前, シーン, ortho, 注視点, yaw, pitch, 品質)
CASES = (
    ("close_medium", "foliage_close_e5a.scene", 4.4, "0.8,0.85,0.95", 35, 30, "medium"),
    ("close_low", "foliage_close_e5a.scene", 4.4, "0.8,0.85,0.95", 35, 30, "low"),
    ("field30_o16", "field_30x30_envfx_e5a.scene", 16, "14.5,0.7,14.5", 45, 35, "medium"),
)


def capture(case, impl, frames):
    name, scene, ortho, target, yaw, pitch, quality = case
    folder = OUT / name / impl
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.png"):
        old.unlink()
    run_viewer(VIEWERS["dgpu"], ROOT / "outputs/envfx/scenes" / scene, True, "--wind-speed", 8, "--ortho", ortho,
               "--cam-target", target, "--cam-yaw", yaw, "--cam-pitch", pitch, "--shadow", "--scene-outline",
               "--outline-mode", "legacy", "--envfx-quality", quality, "--wind-impl", "w" + impl,
               "--capture-seq", frames, "--capture-fps", 6, "--out-dir", folder, time=-1)
    return sorted(folder.glob("frame_*.png"))


def main():
    frames = 24
    report = {}
    for case in CASES:
        w1, w4 = capture(case, "1", frames), capture(case, "4", frames)
        assert len(w1) == len(w4) == frames, (case[0], len(w1), len(w4))
        worst, total, differing = 0, 0, 0
        pairs = []
        for a, b in zip(w1, w4):
            left = np.asarray(Image.open(a).convert("RGB")).astype(int)
            right = np.asarray(Image.open(b).convert("RGB")).astype(int)
            diff = np.abs(left - right).max(axis=2)
            worst = max(worst, int(diff.max()))
            differing += int((diff > 0).sum())
            total += diff.size
            pairs.append((left, right))
        report[case[0]] = dict(frames=frames, max_channel_diff=worst, differing_pixels=differing, total_pixels=total,
                               max_diff_pixels_per_frame=max(int((np.abs(l - r).max(axis=2) > 0).sum()) for l, r in pairs))
        side = [Image.fromarray(np.concatenate([l, r], axis=1).astype("uint8")) for l, r in pairs]
        side[0].save(OUT / f"{case[0]}_w1_left_w4_right.gif", save_all=True, append_images=side[1:], duration=170, loop=0)
        side[len(side) // 2].save(OUT / f"{case[0]}_w1_left_w4_right_mid.png")
        print(case[0], report[case[0]], flush=True)
    (OUT / "visual.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
