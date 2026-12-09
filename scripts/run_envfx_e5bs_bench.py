"""E5b-S（影の最適化）の計測ランナー。E5b-O のランナーに、ユニットを含むゲートシーン（D1）を足したもの。

使い方（プロジェクトルートで）:
  python scripts/run_envfx_e5bs_bench.py scenes                       # ユニットシーンを outputs/envfx/scenes に作る
  python scripts/run_envfx_e5bs_bench.py gates --dir gates_base      # 10 シーン × 3 ゲート（輪郭 targets）
  python scripts/run_envfx_e5bs_bench.py gates --exe <exe> --dir gates_head   # 変更前の exe（基準）で測る

計測条件: iGPU（quarter_viewer.exe）、1280×720、VSync OFF、dGPU 推論なし。結果は outputs/envfx/e5bs/ に保存する。
"""

import argparse
import json
import sys

import envfx_bench_stats as stats
import envfx_e5bs_scenes as units
import run_envfx_e5b0_bench as b0
import run_envfx_e5bo_bench as bo
import run_envfx_e5bp_bench as bp
from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5bs"
UNIT_TARGET = (units.CENTER[0], 0.7, units.CENTER[1])
UNIT_ORTHOS = (16, 23)


def register_units_case():
    """計測基盤（E5b-0 / E5b-P）にユニットシーン `units` を足す。注視点は ortho によらず固定。"""
    b0.SCENE_FILES["units"] = units.UNITS_SCENE_NAME
    b0.BOUNDS["units"] = (0, 59, 0, 59)
    original = b0.camera_target
    if getattr(original, "_e5bs", False):
        return

    def camera_target(case, ortho):
        if case == "units":
            return UNIT_TARGET, f"fixed: unit cluster center {units.CENTER}"
        return original(case, ortho)

    camera_target._e5bs = True
    b0.camera_target = camera_target
    for ortho in UNIT_ORTHOS:
        if ("units", ortho) not in bp.GATE_SCENES:
            bp.GATE_SCENES.append(("units", ortho))


def point_outputs(directory):
    bo.OUT = OUT
    bo.SCENES = OUT / "scenes"
    b0.FIX = OUT / "meta"
    bp.OUT = OUT / directory


def scenes(args):
    print(units.write_unit_scene(b0.SCENE_DIR))


def gates(args):
    register_units_case()
    scenes(args)
    point_outputs(args.dir)
    bo.OUT = OUT
    bo.gates(args)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", help="検証用の quarter_viewer.exe")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scenes"); p.set_defaults(func=scenes)
    p = sub.add_parser("gates"); p.set_defaults(func=gates)
    p.add_argument("--repeat", type=int, default=1); p.add_argument("--frames", type=int, default=3000)
    p.add_argument("--only", nargs="*"); p.add_argument("--skip-product", action="store_true")
    p.add_argument("--cooldown", type=float, default=0.0)
    p.add_argument("--dir", default="gates")
    args = parser.parse_args()
    if args.exe:
        b0.VIEWER = args.exe
        bp.EXE["path"] = args.exe
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
