"""E5b-0 の計測用変更が描画結果（画素）を変えていないことを、旧 exe（E5a 時点）との比較で確かめる。

旧 exe は viewer/build/quarter_viewer_e5a_prev.exe（E5b-0 の変更前にコピーしておいたもの）。
同じシーン・同じ画角・同じオプションでキャプチャし、RGB が完全に一致するかを数える。
"""

import json

import numpy as np
from PIL import Image

from envfx_schema import ROOT
from run_envfx_e0_e1_bench import run_viewer

OLD = ROOT / "viewer/build/quarter_viewer_e5a_prev.exe"
NEW = ROOT / "viewer/build/quarter_viewer.exe"
OUT = ROOT / "outputs/envfx/e5b0/pixels"
SCENES = ROOT / "outputs/envfx/scenes"
CASES = {
    "field30": ("field_30x30_envfx_e5a", {7: "4,0.7,24", 16: "10,0.7,19", 23: "14.5,0.7,14.5"}, False),
    "combo": ("combo_envfx_e5b0", {7: "4,0.7,24", 16: "30,0.7,13", 23: "20,0.7,17"}, False),
    "cave60": ("cave_60x60_envfx", {7: "30,2,12", 16: "30,2,12", 23: "30,2,30"}, True),
}


# 4 条件の簡易比較（in-flight 既定変更後の回帰確認用）。--out のキャプチャ経路だけが対象で、ベンチループの描画は比べない。
QUICK = (("field30", 16, False, False), ("combo", 16, True, False), ("field60", 23, False, False),
         ("field30_outline", 23, True, True))
EXTRA_CASES = {
    "field60": ("field_60x60_envfx_e5b0", {23: "29.5,0.7,29.5"}, False),
    "field30_outline": ("field_30x30_envfx_e5a_outline", {23: "14.5,0.7,14.5"}, False),
}


def capture(viewer, scene, enabled, ortho, target, cave, out, outline=False):
    args = ["--ortho", ortho, "--cam-target", target, "--shadow", "--dof", 2, "--haze", "--out", out]
    if outline:
        args[0:0] = ["--scene-outline", "--outline-mode", "legacy"]
    run_viewer(viewer, scene, enabled, *args, time=0.91, cave=cave)
    with Image.open(out) as image:
        return np.array(image.convert("RGB"))


def quick(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, ortho, enabled, outline in QUICK:
        scene, views, cave = {**CASES, **EXTRA_CASES}[name]
        key = f"{name}_o{ortho}_{'on' if enabled else 'off'}"
        old = capture(OLD, SCENES / f"{scene}.scene", enabled, ortho, views[ortho], cave, out_dir / f"{key}_old.png", outline)
        new = capture(NEW, SCENES / f"{scene}.scene", enabled, ortho, views[ortho], cave, out_dir / f"{key}_new.png", outline)
        diff = int(np.count_nonzero(np.any(old != new, axis=-1)))
        report[key] = dict(pixels=int(old.shape[0] * old.shape[1]), different_pixels=diff)
        print(key, "different pixels:", diff, flush=True)
    (out_dir / "pixel_diff.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if any(v["different_pixels"] for v in report.values()):
        raise SystemExit(f"pixel differences found: {report}")


def main():
    import sys
    if "--quick" in sys.argv:
        return quick(ROOT / "outputs/envfx/e5b0_fix/pixels")
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, (scene, views, cave) in CASES.items():
        for ortho, target in views.items():
            for enabled in (False, True):
                key = f"{name}_o{ortho}_{'on' if enabled else 'off'}"
                old = capture(OLD, SCENES / f"{scene}.scene", enabled, ortho, target, cave, OUT / f"{key}_old.png")
                new = capture(NEW, SCENES / f"{scene}.scene", enabled, ortho, target, cave, OUT / f"{key}_new.png")
                diff = int(np.count_nonzero(np.any(old != new, axis=-1)))
                report[key] = dict(pixels=int(old.shape[0] * old.shape[1]), different_pixels=diff)
                print(key, "different pixels:", diff, flush=True)
    (OUT / "pixel_diff.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    bad = {k: v for k, v in report.items() if v["different_pixels"]}
    if bad:
        raise SystemExit(f"pixel differences found: {bad}")


if __name__ == "__main__":
    main()
