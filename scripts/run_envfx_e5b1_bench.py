"""E5b-1（風のインスタンス属性化）の計測ランナー。E5b-S のランナーに、風の方式（W0〜W4）の ABBA を足したもの。

方式: off=W0（FX OFF 相当）/ w1=E5a（頂点ごと）/ w2=変位なし（固定費）/ w3=インスタンス定数の近似 / w4=今回の実装。
使い方（プロジェクトルートで）:
  python scripts/run_envfx_e5b1_bench.py abba --case field60 --ortho 23 --pair off,w4     # 方式のプロセス内 ABBA
  python scripts/run_envfx_e5b1_bench.py matrix --case field60 --ortho 23                  # W0-W1 / W0-W2 / W0-W3 / W0-W4 / W1-W4
  python scripts/run_envfx_e5b1_bench.py gates --dir gates_e5b1                           # 9 シーン × 3 ゲート（E5b-S と同条件）
  python scripts/run_envfx_e5b1_bench.py cpu                                              # 風計算 + VBO 更新の CPU 時間（純 CPU / 製品設定）

計測条件: iGPU（quarter_viewer.exe）、1280×720、VSync OFF、dGPU 推論なし。結果は outputs/envfx/e5b1/ に保存する。
"""

import argparse
import sys
import time

import envfx_bench_stats as stats
import envfx_display_state as display
import envfx_pacing_stats as pace
import run_envfx_e5b0_bench as b0
import run_envfx_e5bo_bench as bo
import run_envfx_e5bp_bench as bp
import run_envfx_e5bs_bench as bs
from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5b1"
bs.OUT = OUT   # E5b-S のランナーの出力先を E5b-1 に付け替える（gates / cpu をそのまま使う）
PAIRS = ("off,w1", "off,w2", "off,w3", "off,w4", "w1,w4")
CPU_COLUMNS = ("cpu_windcalc", "cpu_windupload", "cpu_shadow", "cpu_main", "cpu_collect")
PASS_COLUMNS = ("pass_vegetation_ms", "pass_shadow_ms", "pass_terrain_ms", "pass_units_ms", "pass_post_ms")


def unique_batch():
    return f"{bs.batch_id()}_{time.time_ns()}"


def valid_gate1(budget, validity):
    return pace.gate1(**budget) if validity["valid"] else None


def register_stress_case():
    """木 900 本の近接シーン（ストレス試験。合否に使わない）を計測基盤に足す。"""
    b0.SCENE_FILES["trees900"] = "foliage_900"
    b0.BOUNDS["trees900"] = (0, 31, 0, 31)
    original = b0.camera_target
    if getattr(original, "_e5b1", False):
        return

    def camera_target(case, ortho):
        if case == "trees900":
            return (15.95, 0.7, 15.95), "fixed: centre of the 900-tree grid"
        return original(case, ortho)

    camera_target._e5b1 = True
    b0.camera_target = camera_target


def gate1_check(args):
    """FX ON のゲート 1 の確認（in-flight 3・上限なし・輪郭 targets）。方式ごとに交互に 2 回ずつ。"""
    bs.register_units_case()
    bs.scenes(args)
    out = []
    batch = unique_batch()
    for repeat in range(args.repeat):
        for impl in ("w1", "w4"):
            label = f"{args.case}_o{args.ortho}_fxon_{impl}_r{repeat}_{batch}"
            one = b0.one_run(label, args.case, args.ortho, OUT / "gate1_fxon", inflight=3, fps=0, frames=args.frames, envfx=True,
                             outline=True, extra=("--wind-impl", impl))
            rows = stats.load_trace(OUT / "gate1_fxon" / f"{label}.csv")
            validity = pace.run_validity(rows, 0, one.get("vsync"))
            budget = one["gate"]["gpu_budget"]
            values = {key: budget[key] for key in ("gpu_p95", "gpu_p99", "period_p95", "period_p99")}
            out.append(dict(impl=impl, repeat=repeat, label=label, **values, frames=args.frames,
                            validity=validity, gate1=valid_gate1(values, validity)))
            print(label, "gpu p95/p99", round(one["gpu"]["p95"], 3), round(one["gpu"]["p99"], 3), flush=True)
            bo.write_json(OUT / "gate1_fxon" / f"summary_{batch}.json", out)


def abba(args):
    """風の方式のプロセス内 ABBA（A = pair の前、B = 後）。影・輪郭・DoF は実プレイ相当（full_fx、輪郭 targets）。"""
    bs.register_units_case()
    register_stress_case()
    bs.scenes(args)
    bs.point_outputs("abba")
    case, ortho = args.case, args.ortho
    scene = b0.SCENE_DIR / f"{b0.SCENE_FILES[case]}.scene"
    target, rule = b0.camera_target(case, ortho)
    tag = bs.abba_tag(case, ortho, args.pair, args.tag, unique_batch())
    display_before = display.capture()
    result, rows = b0.run_viewer(scene, ortho, target, tag, OUT / "abba", envfx=True, inflight=args.inflight, warmup=args.warmup, frames=1,
                                 segment=args.segment,
                                 extra=("--bench-abba", args.blocks, "--bench-discard", args.discard, "--bench-wind-impl-ab", args.pair,
                                        "--bench-outline"))
    kept = [r for r in rows if r["block"] >= 0]
    entry = dict(case=case, ortho=ortho, pair=args.pair, blocks=args.blocks, segment_frames=args.segment, target=target,
                 camera_rule=rule, draw_calls=result["draw_calls"], triangles=result["triangles"],
                 shadow_triangles=result["shadow_triangles"], measured_frames=len(kept),
                 duration_s=sum(float(r["frame_ms"]) for r in kept) / 1000.0, abba_order=result["bench_config"]["abba_order"],
                 wind_impl_a=result["bench_config"]["wind_impl_a"], wind_impl_b=result["bench_config"]["wind_impl_b"],
                 wind_attribute_supported=result["bench_config"]["wind_attribute_supported"])
    entry["validity"] = pace.run_validity(kept, 0, result.get("vsync", {}).get("swap_interval"))
    entry["display_state"] = display_before
    if not entry["validity"]["valid"]:
        b0.save_metadata(result)
        bo.write_json(OUT / "abba" / f"{tag}_summary.json", entry)
        print(tag, "無効:", "; ".join(entry["validity"]["reasons"]), flush=True)
        return entry
    for metric in ("gpu_ms", "frame_ms", *PASS_COLUMNS):
        for stat in ("p95", "mean"):
            diffs = stats.block_pair_diffs(rows, metric, stat)
            entry[f"{metric}_{stat}"] = dict(t_ci=stats.t_ci(diffs), ci=stats.bootstrap_ci(diffs, seed=11), diffs=diffs)
    for col in (*PASS_COLUMNS, *CPU_COLUMNS):
        per = {}
        for r in rows:
            if int(r["keep"]) and float(r[col]) >= 0:
                per.setdefault(r["cond"], []).append(float(r[col]))
        entry[col] = {c: (sum(v) / len(v) if v else None) for c, v in per.items()}
        entry[f"{col}_cond_p95"] = {c: (stats.frame_stats(v)["p95"] if v else None) for c, v in per.items()}
    for cond in ("A", "B"):
        values = [float(r["gpu_ms"]) for r in rows if int(r["keep"]) and r["cond"] == cond and float(r["gpu_ms"]) >= 0]
        entry[f"gpu_p95_{cond}"] = stats.frame_stats(values)["p95"]
        entry[f"gpu_mean_{cond}"] = sum(values) / len(values)
    b0.save_metadata(result)
    entry["display_state"] = display_before
    bo.write_json(OUT / "abba" / f"{tag}_summary.json", entry)
    veg = entry["pass_vegetation_ms_p95"]["t_ci"]; gpu = entry["gpu_ms_p95"]["t_ci"]
    print(tag, "gpu p95 A/B", round(entry["gpu_p95_A"], 2), round(entry["gpu_p95_B"], 2), "| gpu diff t", [round(gpu["low"], 3), round(gpu["high"], 3)],
          "| veg diff t", [round(veg["low"], 3), round(veg["high"], 3)], flush=True)
    return entry


def matrix(args):
    for pair in args.pairs:
        ns = argparse.Namespace(case=args.case, ortho=args.ortho, tag=args.tag, pair=pair, blocks=args.blocks, segment=args.segment,
                                discard=args.discard, warmup=args.warmup, inflight=args.inflight)
        abba(ns)


def cpu(args):
    """風の CPU 時間（cpu_windcalc + cpu_windupload）を 2 条件（純 CPU = FPS 上限 0 + スピン待ち、製品設定）で。FX ON（--envfx 1）、方式は --impl。"""
    bs.register_units_case()
    bs.scenes(args)
    out = []
    batch = unique_batch()
    for impl in args.impls:
        for case, ortho in args.scenes:
            for name, fps, wait in (("pure", 0, "spin"), ("product", 60, "block")):
                label = f"{case}_o{ortho}_{name}_{impl}_{batch}"
                info, rows, target, validity = bp.run_scene_valid(case, ortho, label, OUT / "cpu_fx", inflight=2, fps=fps,
                                                                  frames=args.frames, fence_wait=wait, envfx=1,
                                                                  extra=("--wind-impl", impl))
                summary = bp.summarize_product(label, info, rows, fps, validity, case=case, ortho=ortho, condition=name)
                summary["impl"] = impl
                summary["cpu_sections"] = {k: stats.frame_stats([float(r.get(f"cpu_{k}", 0.0)) for r in rows])
                                           for k in stats.CPU_SECTIONS}
                out.append(summary)
                cs = summary["cpu_sections"]
                print(label, "windcalc p50/p95", round(cs["windcalc"]["p50"], 3), round(cs["windcalc"]["p95"], 3), "upload p50/p95",
                      round(cs["windupload"]["p50"], 3), round(cs["windupload"]["p95"], 3), "valid", validity["valid"], flush=True)
                bo.write_json(OUT / "cpu_fx" / f"summary_{batch}.json", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", help="検証用の quarter_viewer.exe")
    sub = parser.add_subparsers(dest="command", required=True)
    def common(p):
        p.add_argument("--case", default="field60"); p.add_argument("--ortho", type=int, default=23); p.add_argument("--tag")
        p.add_argument("--blocks", type=int, default=10); p.add_argument("--segment", type=int, default=600)
        p.add_argument("--discard", type=int, default=60); p.add_argument("--warmup", type=int, default=120)
        p.add_argument("--inflight", type=int, default=3)
    p = sub.add_parser("abba"); p.set_defaults(func=abba); common(p); p.add_argument("--pair", default="off,w4")
    p = sub.add_parser("matrix"); p.set_defaults(func=matrix); common(p); p.add_argument("--pairs", nargs="*", default=list(PAIRS))
    p = sub.add_parser("gate1"); p.set_defaults(func=gate1_check); p.add_argument("--case", default="field60")
    p.add_argument("--ortho", type=int, default=23); p.add_argument("--repeat", type=int, default=2); p.add_argument("--frames", type=int, default=3000)
    p = sub.add_parser("gates"); p.set_defaults(func=bs.gates)
    p.add_argument("--repeat", type=int, default=1); p.add_argument("--frames", type=int, default=3000)
    p.add_argument("--only", nargs="*"); p.add_argument("--skip-product", action="store_true")
    p.add_argument("--cooldown", type=float, default=0.0); p.add_argument("--dir", default="gates")
    p = sub.add_parser("cpu"); p.set_defaults(func=cpu); p.add_argument("--frames", type=int, default=1800)
    p.add_argument("--impls", nargs="*", default=["w4", "w1"])
    p.add_argument("--scenes", nargs="*", type=lambda t: (t.split(":")[0], int(t.split(":")[1])),
                   default=[("field60", 23), ("combo", 16), ("field30", 16)])
    args = parser.parse_args()
    bo.write_json(OUT / "meta" / f"display_{args.command}_{bs.batch_id()}.json", display.capture())
    if args.exe:
        b0.VIEWER = args.exe
        bp.EXE["path"] = args.exe
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
