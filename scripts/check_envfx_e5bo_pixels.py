"""E5b-O の輪郭線の画素検査。--out のキャプチャ経路で、基準 exe（HEAD = E5b-O の前のソースからビルドしたもの）と比べる。

  regression : OFF の 4 条件が基準 exe と差 0、`--scene-outline --outline-mode legacy` が基準 exe の `--scene-outline` と差 0
  visual     : legacy と targets の比較 PNG（対象に輪郭が付く・地形や木に付かない・手前の木や地形で隠れる・VFX の手前の粒子で穴が開かない）
               と、2 方式の輪郭画素の差の統計（targets が legacy と一致するか）

使い方: python scripts/check_envfx_e5bo_pixels.py regression|visual [--base-exe path]
"""

import argparse
import json
import sys

import numpy as np
from PIL import Image

from envfx_schema import ROOT
from run_envfx_e0_e1_bench import run_viewer

BASE = ROOT / "outputs/envfx/e5bo/head/viewer/build/quarter_viewer.exe"
NEW = ROOT / "viewer/build/quarter_viewer.exe"
OUT = ROOT / "outputs/envfx/e5bo/pixels"
SCENES = ROOT / "outputs/envfx/scenes"
INK = (0x12, 0x0A, 0x16)  # 輪郭色 #120A16

SCENE_FIELD30 = SCENES / "field_30x30_envfx_e5a.scene"
SCENE_OUTLINE30 = SCENES / "field_30x30_envfx_e5a_outline.scene"
SCENE_FIELD60 = SCENES / "field_60x60_envfx_e5b0.scene"
SCENE_COMBO = SCENES / "combo_envfx_e5b0.scene"

# 回帰の条件（E5b-P の画素検査と同じ 4 条件 + legacy の輪郭 2 条件）
OFF_CASES = (("field30_o16_off", SCENE_FIELD30, 0, ("--ortho", 16, "--cam-target", "10,0.7,19")),
             ("combo_o16_on", SCENE_COMBO, 1, ("--ortho", 16, "--cam-target", "30,0.7,13")),
             ("field60_o23_off", SCENE_FIELD60, 0, ("--ortho", 23, "--cam-target", "29.5,0.7,29.5")),
             ("field30_o23_outlinefile_off", SCENE_OUTLINE30, 1, ("--ortho", 23, "--cam-target", "14.5,0.7,14.5")))
LEGACY_CASES = (("field30_o23_outline_legacy", SCENE_OUTLINE30, 1, ("--ortho", 23, "--cam-target", "14.5,0.7,14.5")),
                ("field30_hero_o5_legacy", SCENE_FIELD30, 0, ("--ortho", 5, "--cam-target", "14,0.7,14")))
COMMON = ("--shadow", "--dof", 2, "--haze")


def hero_scene(name, pos=None, clip=0, frac=0.0):
    """main の e5a シーンのヒーロー（ibuki）の位置・クリップ・アニメ位相を変えた一時シーンを OUT に作る。--clip は scene の --out 経路では効かないため、シーンの列で指定する。"""
    out = []
    for line in SCENE_FIELD30.read_text(encoding="utf-8").splitlines():
        if "ibuki" in line and not line.startswith("#"):
            p = line.split()
            if pos:
                p[1], p[3] = f"{pos[0]:.3f}", f"{pos[1]:.3f}"
            p[7], p[8] = str(clip), f"{frac:.3f}"
            line = " ".join(p)
        out.append(line)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.scene"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def capture(exe, scene, enabled, args, out, time=0.91):
    out.parent.mkdir(parents=True, exist_ok=True)
    run_viewer(exe, scene, enabled, *args, "--out", out, time=time)
    with Image.open(out) as image:
        return np.array(image.convert("RGB"))


def differing(a, b):
    return int(np.count_nonzero(np.any(a != b, axis=-1)))


def regression(base_exe):
    report = {}
    for name, scene, enabled, args in OFF_CASES:
        old = capture(base_exe, scene, enabled, (*args, *COMMON), OUT / "regression" / f"{name}_base.png")
        new = capture(NEW, scene, enabled, (*args, *COMMON), OUT / "regression" / f"{name}_new.png")
        report[name] = dict(pixels=int(old.shape[0] * old.shape[1]), different_pixels=differing(old, new))
        print(name, report[name], flush=True)
    for name, scene, enabled, args in LEGACY_CASES:
        old = capture(base_exe, scene, enabled, ("--scene-outline", *args, *COMMON), OUT / "regression" / f"{name}_base.png")
        new = capture(NEW, scene, enabled, ("--scene-outline", "--outline-mode", "legacy", *args, *COMMON), OUT / "regression" / f"{name}_new.png")
        report[name] = dict(pixels=int(old.shape[0] * old.shape[1]), different_pixels=differing(old, new),
                            ink_pixels=int(np.count_nonzero(np.all(new == INK, axis=-1))))
        print(name, report[name], flush=True)
    # 輪郭が off のとき（--outline-mode off --scene-outline）は輪郭なしの画と一致する
    name, scene, enabled, args = OFF_CASES[0]
    plain = capture(NEW, scene, enabled, (*args, *COMMON), OUT / "regression" / "plain_new.png")
    off = capture(NEW, scene, enabled, ("--scene-outline", "--outline-mode", "off", *args, *COMMON), OUT / "regression" / "mode_off_new.png")
    report["mode_off_equals_no_outline"] = dict(different_pixels=differing(plain, off))
    print("mode_off_equals_no_outline", report["mode_off_equals_no_outline"], flush=True)
    (OUT / "regression.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


# 目視ケース: (名前, シーン, envfx, 引数, 備考)
VISUAL_CASES = (
    ("hero_o5_idle", SCENE_FIELD30, 0, ("--ortho", 5, "--cam-target", "14,0.7,14"), "対象（ヒーロー）に輪郭が付く"),
    ("hero_o5_attack_peak", hero_scene("hero_attack", clip=2, frac=0.5), 0, ("--ortho", 5, "--cam-target", "14,0.7,14"), "攻撃のピークの姿勢（武器が矩形の端で切れない）"),
    ("hero_o5_vfx", SCENE_FIELD30, 0, ("--ortho", 5, "--cam-target", "14,0.7,14", "--vfx", "fire", "--vfx-frac", 0.5), "VFX（手前の粒子）で穴が開いて黒いドットにならない"),
    ("field30_o23_all", SCENE_FIELD30, 1, ("--ortho", 23, "--cam-target", "14.5,0.7,14.5"), "全景。地形・木に輪郭が付かない"),
    ("field30_o16_envfx", SCENE_FIELD30, 1, ("--ortho", 16, "--cam-target", "14,0.7,14"), "E5a 植生 FX ON（風で揺れる木）"),
    ("combo_o16", SCENE_COMBO, 1, ("--ortho", 16, "--cam-target", "30,0.7,13"), "複合シーン"),
    ("hero_tps", SCENE_FIELD30, 0, ("--cam-mode", "tps"), "透視投影（TPS）"),
    ("hero_tps_attack", hero_scene("hero_attack", clip=2, frac=0.5), 0, ("--cam-mode", "tps"), "透視投影 + 攻撃ピーク"),
)

# 追加の目視ケース（hero_behind_tree*.scene は main の e5a シーンのヒーローを手前の木の裏へ動かした一時シーン。occlusion の確認）
EXTRA_CASES = (
    ("hero_behind_tree_o5", hero_scene("hero_behind_tree", (16.3, 14.3)), 1, ("--ortho", 5, "--cam-target", "16.6,0.7,14.6"), "手前の木の裏にヒーロー: 隠れた部分に輪郭が出ない"),
    ("hero_behind_tree2_o5", hero_scene("hero_behind_tree2", (16.0, 14.6)), 1, ("--ortho", 5, "--cam-target", "16.4,0.7,14.8"), "同上（位置違い）"),
    ("flagged_trees_o16_fx0", SCENE_OUTLINE30, 0, ("--ortho", 16, "--cam-target", "14,0.7,14"), "同じシーンを EnvFX OFF で: 木は揺れの面が無いが、アセット名で木と判定して輪郭を付けない"),
    ("foliage_close_legacy_o5", ROOT / "outputs/envfx/scenes/foliage_close_legacy.scene", 0, ("--ortho", 5), "旧来の静的な木のシーン: 木に輪郭が付かない"),
    ("flagged_trees_o16", SCENE_OUTLINE30, 1, ("--ortho", 16, "--cam-target", "14,0.7,14"), "木 93 本にも outline フラグが付いたシーン: targets は木に輪郭を付けない（legacy は付ける）"),
)


def visual():
    report = {}
    for name, scene, enabled, args, note in (*VISUAL_CASES, *EXTRA_CASES):
        shots = {}
        for mode in ("legacy", "targets", "off"):
            extra = ("--scene-outline", "--outline-mode", mode) if mode != "off" else ()
            shots[mode] = capture(NEW, scene, enabled, (*extra, *args, *COMMON), OUT / "visual" / f"{name}_{mode}.png")
        ink = {m: int(np.count_nonzero(np.all(s == INK, axis=-1))) for m, s in shots.items()}
        legacy_vs_targets = differing(shots["legacy"], shots["targets"])
        ring_off = differing(shots["off"], shots["targets"])
        report[name] = dict(note=note, ink_pixels=ink, legacy_vs_targets_different=legacy_vs_targets, targets_vs_off_different=ring_off)
        print(name, report[name], flush=True)
        # 左 legacy・中 targets・右 targets と legacy の差分（赤）の比較画像
        diff = np.zeros_like(shots["targets"])
        diff[np.any(shots["legacy"] != shots["targets"], axis=-1)] = (255, 0, 0)
        strip = np.concatenate([shots["legacy"], shots["targets"], diff], axis=1)
        Image.fromarray(strip).save(OUT / "visual" / f"{name}_compare.png")
    (OUT / "visual.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("regression", "visual"))
    parser.add_argument("--base-exe", default=str(BASE))
    args = parser.parse_args()
    if args.command == "regression":
        report = regression(ROOT / args.base_exe if not args.base_exe.startswith(("/", "C:", "E:")) else args.base_exe)
        bad = {k: v for k, v in report.items() if v.get("different_pixels")}
        if bad:
            raise SystemExit(f"pixel differences found: {bad}")
    else:
        visual()


if __name__ == "__main__":
    sys.exit(main())
