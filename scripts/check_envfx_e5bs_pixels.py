"""E5b-S Step 0（D2: 輪郭の対象をアセットの役割で判定）の画素検査。--out のキャプチャ経路で、
基準 exe（E5b-S の前 = HEAD 644b906 のソースからビルドしたもの）と、新しい exe（viewer/build）を比べる。

  shadow : 影の最適化（cull = 既定）が、基準 exe と画素一致であること（--shadow 付き。ortho 7 / 16 / 23・ユニット・TPS・攻撃ピーク）
  d2 : フラグ付きの川タイル・洞窟の橋・名前に tree を含まない木で、新しい targets の輪郭が 0 画素になること。
       ヒーロー・宝箱には付くこと（基準 exe の targets と画素一致）。木の裏の遮蔽が変わらないこと。

使い方: python scripts/check_envfx_e5bs_pixels.py d2|shadow [--base-exe path]
"""

import argparse
import json
import sys

import numpy as np
from PIL import Image

from envfx_schema import ROOT
from run_envfx_e0_e1_bench import run_viewer

BASE = ROOT / "outputs/envfx/e5bs/base_head/viewer/build/quarter_viewer.exe"
NEW = ROOT / "viewer/build/quarter_viewer.exe"
OUT = ROOT / "outputs/envfx/e5bs/pixels"
SCENES = ROOT / "outputs/envfx/scenes"
INK = (0x12, 0x0A, 0x16)  # 輪郭色 #120A16
COMMON = ("--shadow", "--dof", 2, "--haze")


def capture(exe, scene, enabled, args, out):
    out.parent.mkdir(parents=True, exist_ok=True)
    run_viewer(exe, scene, enabled, *args, "--out", out, time=0.91)
    with Image.open(out) as image:
        return np.array(image.convert("RGB"))


def differing(a, b):
    return int(np.count_nonzero(np.any(a != b, axis=-1)))


def ink(a):
    return int(np.count_nonzero(np.all(a == INK, axis=-1)))


def write_scene(name, lines):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.scene"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def body(path):
    return [l for l in path.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#")]


def with_flag(lines, pred, flag):
    out = []
    for l in lines:
        p = l.split()
        if pred(p[0]):
            p[6] = str(flag)
        out.append(" ".join(p))
    return out


def d2():
    report = {}
    targets = ("--scene-outline", "--outline-mode", "targets")
    off = ("--scene-outline", "--outline-mode", "off")

    def record(name, **values):
        report[name] = values
        print(name, values, flush=True)

    # 1) フラグ付き川タイル: 基準 exe の targets は輪郭を付ける。新しい targets は off と画素一致（輪郭 0）。
    scene = SCENES / "water_connections_outline.scene"
    args = ("--ortho", 23, "--cam-target", "-0.2,0.7,1.3", *COMMON)
    base = capture(BASE, scene, 1, (*targets, *args), OUT / "river_base.png")
    new = capture(NEW, scene, 1, (*targets, *args), OUT / "river_new.png")
    new_off = capture(NEW, scene, 1, (*off, *args), OUT / "river_off.png")
    record("river_tiles_flagged", base_ink=ink(base), new_ink=ink(new), new_vs_off=differing(new, new_off))

    # 2) 洞窟の橋（静的・フラグ付き）と、同じシーンのヒーロー（骨付き・フラグ付き）。橋の画: 新 targets は off と一致。ヒーローの画: 基準 targets と一致。
    scene = SCENES / "cave_60x60_magma.scene"
    bridge_args = ("--ortho", 8, "--cam-target", "9.5,0.7,16.5", *COMMON)
    base = capture(BASE, scene, 1, (*targets, *bridge_args), OUT / "bridge_base.png")
    new = capture(NEW, scene, 1, (*targets, *bridge_args), OUT / "bridge_new.png")
    new_off = capture(NEW, scene, 1, (*off, *bridge_args), OUT / "bridge_off.png")
    record("cave_bridge_flagged", base_ink=ink(base), new_ink=ink(new), new_vs_off=differing(new, new_off))
    hero_args = ("--ortho", 5, "--cam-target", "12,0.7,48", *COMMON)
    base = capture(BASE, scene, 1, (*targets, *hero_args), OUT / "cave_hero_base.png")
    new = capture(NEW, scene, 1, (*targets, *hero_args), OUT / "cave_hero_new.png")
    new_off = capture(NEW, scene, 1, (*off, *hero_args), OUT / "cave_hero_off.png")
    record("cave_heroes_still_outlined", new_vs_base=differing(new, base), new_ink=ink(new), off_ink=ink(new_off), new_vs_off=differing(new, new_off))

    # 3) 宝箱（骨付き・EnvFX の宝箱 sidecar）: フラグを付けたシーンで、新旧の targets が画素一致し、輪郭が付いていること。
    combo = body(SCENES / "combo_envfx_e5b0.scene")
    chest_scene = write_scene("combo_chests_flagged", with_flag(combo, lambda p: "chest_" in p, 1))
    chest_args = ("--ortho", 16, "--cam-target", "30,0.7,13", *COMMON)
    base = capture(BASE, chest_scene, 1, (*targets, *chest_args), OUT / "chest_base.png")
    new = capture(NEW, chest_scene, 1, (*targets, *chest_args), OUT / "chest_new.png")
    new_off = capture(NEW, chest_scene, 1, (*off, *chest_args), OUT / "chest_off.png")
    record("chests_still_outlined", new_vs_base=differing(new, base), new_ink=ink(new), off_ink=ink(new_off), new_vs_off=differing(new, new_off))

    # 4) ヒーロー（e5a のシーン）: 通常・攻撃ピークと、手前の木の裏（遮蔽）で、基準 targets と画素一致。
    field = SCENES / "field_30x30_envfx_e5a.scene"
    for name, scene_file, a in (("hero_idle_o5", field, ("--ortho", 5, "--cam-target", "14,0.7,14")),
                                ("field30_o23", SCENES / "field_30x30_envfx_e5a_outline.scene", ("--ortho", 23, "--cam-target", "14.5,0.7,14.5")),
                                ("flagged_trees_o16_fxon", SCENES / "field_30x30_envfx_e5a_outline.scene", ("--ortho", 16, "--cam-target", "14,0.7,14"))):
        for envfx in (0, 1):
            base = capture(BASE, scene_file, envfx, (*targets, *a, *COMMON), OUT / f"{name}_fx{envfx}_base.png")
            new = capture(NEW, scene_file, envfx, (*targets, *a, *COMMON), OUT / f"{name}_fx{envfx}_new.png")
            record(f"{name}_envfx{envfx}", new_vs_base=differing(new, base), new_ink=ink(new), base_ink=ink(base))
    for name, pos, tgt in (("hero_behind_tree", (16.3, 14.3), "16.6,0.7,14.6"), ("hero_behind_tree2", (16.0, 14.6), "16.4,0.7,14.8")):
        lines = []
        for l in field.read_text(encoding="utf-8").splitlines():
            if "ibuki" in l and not l.startswith("#"):
                p = l.split()
                p[1], p[3] = f"{pos[0]:.3f}", f"{pos[1]:.3f}"
                l = " ".join(p)
            lines.append(l)
        sc = write_scene(name, lines)
        a = ("--ortho", 5, "--cam-target", tgt)
        base = capture(BASE, sc, 1, (*targets, *a, *COMMON), OUT / f"{name}_base.png")
        new = capture(NEW, sc, 1, (*targets, *a, *COMMON), OUT / f"{name}_new.png")
        record(name, new_vs_base=differing(new, base), new_ink=ink(new))

    # 5) 名前に tree を含まない木（pine_T*・mtn_pine_snow・opus_sakura_w0）にフラグ: EnvFX OFF / ON の両方で、フラグなしの画と画素一致（輪郭 0）。
    #    基準 exe では名前判定の漏れで輪郭が付く（EnvFX OFF）。
    trees = ["outputs/tree_ab/res_test/pine_T12.glb", "outputs/srpg_mountain_30x30/glb/mtn_pine_snow.glb",
             "outputs/envfx/e5a_opus_review/variants/opus_sakura_w0.glb"]
    base_lines = [l for l in body(field) if "ibuki" not in l]
    hero = [l for l in body(field) if "ibuki" in l]
    extra = []
    for i, t in enumerate(trees):
        extra.append(f"{t} {12.0 + 1.5 * i:.3f} 0.000 {14.0:.3f} 0 1.0 1 0 0.000")
    flagged = write_scene("nonname_trees_flagged", [*base_lines, *hero, *extra])
    unflagged = write_scene("nonname_trees_unflagged", [*base_lines, *hero, *[e.replace(" 1 0 0.000", " 0 0 0.000") for e in extra]])
    a = ("--ortho", 6, "--cam-target", "13.5,0.7,14.0")
    for envfx in (0, 1):
        base = capture(BASE, flagged, envfx, (*targets, *a, *COMMON), OUT / f"nonname_base_fx{envfx}.png")
        new = capture(NEW, flagged, envfx, (*targets, *a, *COMMON), OUT / f"nonname_new_fx{envfx}.png")
        plain = capture(NEW, unflagged, envfx, (*targets, *a, *COMMON), OUT / f"nonname_unflagged_fx{envfx}.png")
        record(f"nonname_trees_envfx{envfx}", base_ink=ink(base), new_ink=ink(new), new_vs_unflagged=differing(new, plain))

    (OUT / "d2.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def shadow_cases():
    units = SCENES / "units_60x60_e5bs.scene"
    field60 = SCENES / "field_60x60_envfx_e5b0.scene"
    combo = SCENES / "combo_envfx_e5b0.scene"
    field30 = SCENES / "field_30x30_envfx_e5a.scene"
    hero_attack = OUT / "shadow_hero_attack.scene"
    lines = []
    for line in field30.read_text(encoding="utf-8").splitlines():
        if "ibuki" in line and not line.startswith("#"):
            p = line.split()
            p[7], p[8] = "2", "0.500"
            line = " ".join(p)
        lines.append(line)
    OUT.mkdir(parents=True, exist_ok=True)
    hero_attack.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cases = []
    for ortho in (7, 16, 23):
        cases.append((f"units_o{ortho}", units, 0, ("--ortho", ortho, "--cam-target", "22,0.7,26")))
    cases += [("units_o7_offset", units, 0, ("--ortho", 7, "--cam-target", "19,0.7,24")),
              ("units_o7_edge", units, 0, ("--ortho", 7, "--cam-target", "26,0.7,29")),
              ("field60_o7", field60, 0, ("--ortho", 7, "--cam-target", "29.5,0.7,29.5")),
              ("field60_o16", field60, 0, ("--ortho", 16, "--cam-target", "29.5,0.7,29.5")),
              ("field60_o23", field60, 0, ("--ortho", 23, "--cam-target", "29.5,0.7,29.5")),
              ("field60_o7_corner", field60, 0, ("--ortho", 7, "--cam-target", "6,0.7,6")),
              ("combo_o16_envfx", combo, 1, ("--ortho", 16, "--cam-target", "30,0.7,13")),
              ("combo_o7_envfx", combo, 1, ("--ortho", 7, "--cam-target", "30,0.7,13")),
              ("hero_attack_o5", hero_attack, 0, ("--ortho", 5, "--cam-target", "14,0.7,14")),
              ("units_tps", units, 0, ("--cam-mode", "tps")),
              ("field30_tps", field30, 0, ("--cam-mode", "tps")),
              ("field30_fps", field30, 0, ("--cam-mode", "fps"))]
    return cases


def shadow():
    report = {}
    for name, scene, envfx, a in shadow_cases():
        base = capture(BASE, scene, envfx, (*a, *COMMON), OUT / "shadow" / f"{name}_base.png")
        new = capture(NEW, scene, envfx, (*a, *COMMON), OUT / "shadow" / f"{name}_new.png")
        off = capture(NEW, scene, envfx, ("--shadow-opt", "none", *a, *COMMON), OUT / "shadow" / f"{name}_noopt.png")
        report[name] = dict(pixels=int(base.shape[0] * base.shape[1]), new_vs_base=differing(new, base), noopt_vs_base=differing(off, base))
        print(name, report[name], flush=True)
        if report[name]["new_vs_base"]:
            diff = np.zeros_like(new)
            diff[np.any(new != base, axis=-1)] = (255, 0, 0)
            Image.fromarray(np.concatenate([base, new, diff], axis=1)).save(OUT / "shadow" / f"{name}_DIFF.png")
    (OUT / "shadow.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    global BASE
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("d2", "shadow"))
    parser.add_argument("--base-exe", default=str(BASE))
    args = parser.parse_args()
    BASE = args.base_exe
    d2() if args.command == "d2" else shadow()


if __name__ == "__main__":
    sys.exit(main())
