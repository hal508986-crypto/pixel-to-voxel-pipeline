"""E5b-S（影の最適化）の計測ランナー。E5b-O のランナーに、ユニットを含むゲートシーン（D1）を足したもの。

使い方（プロジェクトルートで）:
  python scripts/run_envfx_e5bs_bench.py scenes                       # ユニットシーンを outputs/envfx/scenes に作る
  python scripts/run_envfx_e5bs_bench.py gates --dir gates_base      # 10 シーン × 3 ゲート（輪郭 targets）
  python scripts/run_envfx_e5bs_bench.py gates --exe <exe> --dir gates_head   # 変更前の exe（基準）で測る
  python scripts/run_envfx_e5bs_bench.py abba --case units --ortho 7 --pair base,cull       # 影オプションのプロセス内 ABBA
  python scripts/run_envfx_e5bs_bench.py unitcost                    # ユニット 1 体あたりの影・主描画・輪郭の費用（級ごと）
  python scripts/run_envfx_e5bs_bench.py resolution --size 1024      # 影の解像度（画質を変える案）の比較
  python scripts/run_envfx_e5bs_bench.py passes --tag base           # パス別の GPU 時間（影・主描画・ユニット・輪郭）を各シーンで

計測条件: iGPU（quarter_viewer.exe）、1280×720、VSync OFF、dGPU 推論なし。結果は outputs/envfx/e5bs/ に保存する。
"""

import argparse
import json
import sys
import time

import envfx_bench_stats as stats
import envfx_display_state as display
import envfx_e5bs_scenes as units
import run_envfx_e5b0_bench as b0
import run_envfx_e5bo_bench as bo
import run_envfx_e5bp_bench as bp
from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5bs"
UNIT_TARGET = (units.CENTER[0], 0.7, units.CENTER[1])
UNIT_ORTHOS = (16, 23)
# ユニット費用の測定用シーン（ゲートには入れない）
COST_CASES = {"units_hero": "units_hero12_e5bs", "units_mass": "units_mass12_e5bs", "units_chest": "units_chest12_e5bs"}


def register_units_case():
    """計測基盤（E5b-0 / E5b-P）にユニットシーン `units` を足す。注視点は ortho によらず固定。"""
    b0.SCENE_FILES["units"] = units.UNITS_SCENE_NAME
    b0.BOUNDS["units"] = (0, 59, 0, 59)
    for case, name in COST_CASES.items():
        b0.SCENE_FILES[case] = name
        b0.BOUNDS[case] = (0, 59, 0, 59)
    original = b0.camera_target
    if getattr(original, "_e5bs", False):
        return

    def camera_target(case, ortho):
        if case == "units" or case in COST_CASES:
            return UNIT_TARGET, f"fixed: unit cluster center {units.CENTER}"
        return original(case, ortho)

    camera_target._e5bs = True
    b0.camera_target = camera_target
    for ortho in UNIT_ORTHOS:
        if ("units", ortho) not in bp.GATE_SCENES:
            bp.GATE_SCENES.append(("units", ortho))


def batch_id(*parts):
    """バッチの識別子（サイズの組などの印 + 開始時刻）。ラベルに必ず入れて、バッチをまたいだ上書きを防ぐ。"""
    stamp = time.strftime("%m%d_%H%M%S")
    return "_".join([str(p) for p in parts] + [stamp])


def abba_tag(case, ortho, pair, tag, batch):
    """ABBA の出力ラベル。case とバッチの識別子を必ず含める（--tag を共有しても衝突しない）。"""
    return f"{case}_{tag + '_' if tag else ''}o{ortho}_{pair.replace(',', '_')}_{batch}"


def resolution_label(case, ortho, size, index, batch):
    return f"{case}_o{ortho}_s{size}_{index}_b{batch}"


def point_outputs(directory):
    bo.OUT = OUT
    bo.SCENES = OUT / "scenes"
    b0.FIX = OUT / "meta"
    bp.OUT = OUT / directory


def scenes(args):
    print(units.write_unit_scene(b0.SCENE_DIR))
    for name, (unit_list, chest_list) in units.COST_SCENES.items():
        print(units.write_unit_scene(b0.SCENE_DIR, name, unit_list, chest_list))


def gates(args):
    register_units_case()
    scenes(args)
    point_outputs(args.dir)
    bo.OUT = OUT
    bo.gates(args)


def abba(args):
    """影オプションの ABBA（A = pair の前、B = 後）。輪郭は両条件とも targets（実プレイ相当）。GPU p95 / 平均と、影パスの内訳の差。"""
    register_units_case()
    scenes(args)
    point_outputs("abba")
    case, ortho = args.case, args.ortho
    scene = b0.SCENE_DIR / f"{b0.SCENE_FILES[case]}.scene"
    target, rule = b0.camera_target(case, ortho)
    tag = abba_tag(case, ortho, args.pair, args.tag, batch_id())
    display_state_before = display.capture()
    if args.kind == "shadow":   # 影オプションの A/B。輪郭は両条件とも targets
        ab = ("--bench-shadow-ab", args.pair, "--bench-outline")
    else:                       # 輪郭モードの A/B（影は既定のまま）
        ab = ("--bench-outline-ab", args.pair)
    result, rows = b0.run_viewer(scene, ortho, target, tag, OUT / "abba", envfx=False, inflight=3, warmup=args.warmup, frames=1,
                                 segment=args.segment, extra=("--bench-abba", args.blocks, "--bench-discard", args.discard, *ab))
    entry = dict(case=case, ortho=ortho, pair=args.pair, blocks=args.blocks, segment_frames=args.segment, target=target,
                 draw_calls=result["draw_calls"], shadow_opt=result.get("shadow_opt"),
                 measured_frames=sum(1 for r in rows if r["block"] >= 0),
                 duration_s=sum(float(r["frame_ms"]) for r in rows if r["block"] >= 0) / 1000.0,
                 abba_order=result["bench_config"]["abba_order"])
    for metric in ("gpu_ms", "frame_ms"):
        for stat in ("p95", "mean"):
            diffs = stats.block_pair_diffs(rows, metric, stat)
            entry[f"{metric}_{stat}"] = dict(t_ci=stats.t_ci(diffs), ci=stats.bootstrap_ci(diffs, seed=11), diffs=diffs)
    for col in ("pass_shadow_ms", "pass_terrain_ms", "pass_vegetation_ms", "pass_units_ms", "pass_post_ms", "pass_outline_mask_ms",
                "cpu_shadow", "cpu_main", "cpu_collect"):
        per = {}
        for r in rows:
            if int(r["keep"]) and float(r[col]) >= 0:
                per.setdefault(r["cond"], []).append(float(r[col]))
        entry[col] = {c: (sum(v) / len(v) if v else None) for c, v in per.items()}
    for cond in ("A", "B"):
        values = [float(r["gpu_ms"]) for r in rows if int(r["keep"]) and r["cond"] == cond and float(r["gpu_ms"]) >= 0]
        entry[f"gpu_p95_{cond}"] = stats.frame_stats(values)["p95"]
        entry[f"gpu_mean_{cond}"] = sum(values) / len(values)
    b0.save_metadata(result)
    entry["display_state"] = display_state_before
    bo.write_json(OUT / "abba" / f"{tag}.json", entry)
    t = entry["gpu_ms_p95"]["t_ci"]; tm = entry["gpu_ms_mean"]["t_ci"]
    print(tag, "gpu p95 A/B", round(entry["gpu_p95_A"], 2), round(entry["gpu_p95_B"], 2), "diff p95 t", [round(t["low"], 3), round(t["high"], 3)],
          "mean t", [round(tm["low"], 3), round(tm["high"], 3)], "shadow", entry["pass_shadow_ms"], flush=True)
    return entry


def unitcost(args):
    """ユニット 1 体あたりの費用（影・主描画・輪郭）。同じ級を 12 体（宝箱は 12 個）並べたシーンで、プロセス内の ABBA の差を 12 で割る。
    影 = base と diag_no_shadow_rigs、主描画 = base と diag_no_main_rigs、輪郭 = off と targets。ゲートのシーン（混在 12 体 + 宝箱 3 個）も同じ測り方。"""
    results = []
    cases = [("units_hero", 12), ("units_mass", 12), ("units_chest", 12), ("units", 15)]
    for ortho in args.orthos:
        for case, count in cases:
            for kind, pair in (("shadow", "base,diag_no_shadow_rigs"), ("shadow", "base,diag_no_main_rigs"), ("outline", "off,targets")):
                ns = argparse.Namespace(case=case, ortho=ortho, tag=f"cost_{case}", pair=pair, kind=kind, blocks=args.blocks,
                                        segment=args.segment, discard=60, warmup=120)
                entry = abba(ns)
                entry["count"] = count
                results.append(entry)
                bo.write_json(OUT / "unitcost.json", results)


def resolution(args):
    """影の解像度（画質を変える案）の比較。プロセス内では切り替えられないので、起動順を 2048, N, N, 2048, ... と交互にして、ドリフトを打ち消す。
    各起動はゲート 1・2 のベンチ（輪郭 targets）。結果は outputs/envfx/e5bs/resolution/ に残す。"""
    register_units_case()
    scenes(args)
    out = OUT / "resolution"
    results = []
    order = []
    batch = batch_id(args.size)
    for rep in range(args.repeat):
        sizes = [2048, args.size, args.size, 2048] if rep % 2 == 0 else [args.size, 2048, 2048, args.size]
        order += sizes
    for case, ortho in args.scenes:
        for i, size in enumerate(order):
            label = resolution_label(case, ortho, size, i, batch)
            one = b0.one_run(label, case, ortho, out, inflight=3, fps=0, frames=args.frames, outline=True, extra=("--shadow-size", size))
            results.append(dict(case=case, ortho=ortho, size=size, index=i, label=label, gate=one["gate"]))
            bo.write_json(out / f"summary_{batch}.json", results)


def cpu(args):
    """cpu_active を 2 条件（純 CPU = FPS 上限 0 + スピン待ち、製品設定）で。輪郭は targets（既定）。"""
    register_units_case()
    scenes(args)
    out = []
    configs = (("pure", 0, "spin"), ("product", 60, "block"))
    for case, ortho in args.scenes:
        for name, fps, wait in configs:
            label = f"{case}_o{ortho}_{name}"
            info, rows, target, validity = bp.run_scene_valid(case, ortho, label, OUT / "cpu", inflight=2, fps=fps, frames=args.frames,
                                                              fence_wait=wait)
            summary = bp.summarize_product(label, info, rows, fps, validity, case=case, ortho=ortho, condition=name)
            summary["cpu_sections"] = {k: stats.frame_stats([float(r[f"cpu_{k}"]) for r in rows]) for k in stats.CPU_SECTIONS}
            out.append(summary)
            print(bp.line(summary), flush=True)
            bo.write_json(OUT / "cpu" / "summary.json", out)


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
    p = sub.add_parser("abba"); p.set_defaults(func=abba)
    p.add_argument("--case", default="field60"); p.add_argument("--ortho", type=int, default=23)
    p.add_argument("--tag"); p.add_argument("--pair", default="base,cull"); p.add_argument("--kind", choices=("shadow", "outline"), default="shadow")
    p.add_argument("--blocks", type=int, default=10); p.add_argument("--segment", type=int, default=600)
    p.add_argument("--discard", type=int, default=60); p.add_argument("--warmup", type=int, default=120)
    p = sub.add_parser("unitcost"); p.set_defaults(func=unitcost)
    p.add_argument("--orthos", nargs="*", type=int, default=[16, 23]); p.add_argument("--blocks", type=int, default=4)
    p.add_argument("--segment", type=int, default=400)
    p = sub.add_parser("resolution"); p.set_defaults(func=resolution)
    p.add_argument("--size", type=int, default=1024); p.add_argument("--repeat", type=int, default=2); p.add_argument("--frames", type=int, default=2000)
    p.add_argument("--scenes", nargs="*", type=lambda t: (t.split(":")[0], int(t.split(":")[1])),
                   default=[("units", 16), ("units", 23), ("field60", 23), ("combo", 16)])
    p = sub.add_parser("cpu"); p.set_defaults(func=cpu); p.add_argument("--frames", type=int, default=1800)
    p.add_argument("--scenes", nargs="*", type=lambda t: (t.split(":")[0], int(t.split(":")[1])),
                   default=[("units", 16), ("units", 23), ("field60", 23), ("combo", 16)])
    args = parser.parse_args()
    if args.command != "scenes":   # 表示の状態（モード・前面ウィンドウ・無入力時間）を実行ごとに残す
        bo.write_json(OUT / "meta" / f"display_{args.command}_{batch_id()}.json", display.capture())
    if args.exe:
        b0.VIEWER = args.exe
        bp.EXE["path"] = args.exe
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
