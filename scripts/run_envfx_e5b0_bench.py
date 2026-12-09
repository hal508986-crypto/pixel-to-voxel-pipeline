"""E5b-0 の計測ランナー。実プレイ相当（影・DoF 中・Haze）の OFF 基準値、ABBA 交互計測、ストレス試験、停止原因の診断。

使い方（プロジェクトルートで）:
  python scripts/run_envfx_e5b0_bench.py scenes                # 60×60 と複合シーンの生成
  python scripts/run_envfx_e5b0_bench.py diagnose              # in-flight 無制限 / 2 / 1 / glFinish の比較
  python scripts/run_envfx_e5b0_bench.py baseline --repeat 2   # OFF の絶対値（シーン × ortho）
  python scripts/run_envfx_e5b0_bench.py abba --blocks 10      # E5a 植生 FX の OFF/ON（A/A と本番）
  python scripts/run_envfx_e5b0_bench.py stress                # 木 900 本・水面 900 枚（合否に使わない）
  python scripts/run_envfx_e5b0_bench.py overhead              # パス別タイマーの計測負荷

  python scripts/run_envfx_e5b0_bench.py fix all               # 修正後の基準値一式（in-flight 3 既定・2 本立てゲート・製品設定・輪郭線）

計測条件: iGPU（quarter_viewer.exe）、1280×720、VSync OFF、dGPU 推論なし。
ベンチの既定は fence による in-flight 3（--bench-max-inflight 3）、FPS 上限なし（--bench-target-fps 0）。
ゲートの値は 2 本立てで記録する: GPU 予算（gpu / gpu_period の p95・p99）とペーシング（壁時計 frame_ms の p95・p99・max、33.33 ms 超の回数）。
"""

import argparse
import json
import subprocess
from pathlib import Path

import envfx_bench_stats as stats
import envfx_e5b0_scenes as scenes
from envfx_schema import ROOT

VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = ROOT / "outputs/envfx/e5b0"
FIX = ROOT / "outputs/envfx/e5b0_fix"  # in-flight 3 で取り直した値
SCENE_DIR = ROOT / "outputs/envfx/scenes"
BENCH_TIME = "0.91"
WINDSPEED = "8"
ORTHOS = (7, 16, 23)

# 実プレイ相当 = 対話ビューの既定（影 ON・DoF 中=2・Haze ON・インスタンス描画・面/視錐台カリング）= --bench-mode full_fx。
PLAY = ("--bench-mode", "full_fx")

# 注視点の既定（ortho 23 は全景）。ortho 7 / 16 は densest_window で選び、metadata に残す。
FULL_VIEW = {"field30": (14.5, 14.5), "field60": (29.5, 29.5), "combo": (20.0, 17.0)}
SCENE_FILES = {"field30": "field_30x30_envfx_e5a", "field60": "field_60x60_envfx_e5b0", "combo": "combo_envfx_e5b0",
               "combo_close": "combo_close_envfx_e5b0"}
BOUNDS = {"field30": (0, 29, 0, 29), "field60": (0, 59, 0, 59), "combo": (0, 41, 0, 35), "combo_close": (20, 38, 10, 22)}


def scene_lines(case):
    return (SCENE_DIR / f"{SCENE_FILES[case]}.scene").read_text(encoding="utf-8").splitlines(keepends=True)


def camera_target(case, ortho):
    if case == "combo_close":  # 5 種（木・川の水・マグマ・鉱石・宝箱）が ortho 7 に入るよう固定した注視点
        return scenes.CLOSE_VIEW, "fixed: all five FX classes in view (envfx_e5b0_scenes.CLOSE_VIEW)"
    if ortho >= 23:
        x, z = FULL_VIEW[case]
        rule = "full view"
    else:
        x, z = scenes.densest_window(scene_lines(case), ortho, BOUNDS[case])
        rule = "densest load window (weights in envfx_e5b0_scenes.LOAD_WEIGHTS)"
    return (x, 0.7, z), rule


def run_viewer(scene, ortho, target, tag, directory, *, envfx=0, passes=1, inflight=3, frames=3000, warmup=120,
               extra=(), mode=PLAY, segment=600, timeout=3600, fps=0):
    directory.mkdir(parents=True, exist_ok=True)
    base = directory / tag
    cmd = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--no-hud", "--envfx", str(int(envfx)),
           "--envfx-time", BENCH_TIME, "--ortho", str(ortho), "--cam-target", ",".join(f"{v:g}" for v in target),
           "--envfx-bench", *mode, "--wind-speed", WINDSPEED, "--bench-warmup", str(warmup),
           "--bench-frames", str(frames), "--bench-segment-frames", str(segment), "--bench-passes", str(int(passes)),
           "--bench-max-inflight", str(inflight), "--bench-target-fps", str(fps), "--bench-json", str(base.with_suffix(".json")),
           "--bench-trace", str(base.with_suffix(".csv")), *map(str, extra)]
    subprocess.run(cmd, cwd=ROOT, capture_output=True, check=True, timeout=timeout)
    return json.loads(base.with_suffix(".json").read_text(encoding="utf-8")), stats.load_trace(base.with_suffix(".csv"))


def gl_metadata(result):
    gl = dict(gl_vendor=result["gpu_vendor"], gl_renderer=result["gpu_renderer"], gl_version=result["gl_version"],
              glsl_version=result["gl_info"]["glsl_version"], timestamp_bits=result["gl_info"]["timestamp_bits"],
              refresh_hz=result["gl_info"]["refresh_hz"],
              resolution=f'{result["resolution"]["width"]}x{result["resolution"]["height"]}',
              vsync=result["vsync"]["swap_interval"], fps_limit=result["bench_config"]["target_fps"],
              max_inflight=result["bench_config"]["max_inflight"])
    return stats.validate_metadata(stats.collect_metadata(gl))


def dgpu_snapshot():
    """計測中に dGPU で推論などが動いていないことの確認用スナップショット（取れなければ "unavailable"）。"""
    try:
        usage = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader"],
                               capture_output=True, text=True, timeout=15).stdout.strip()
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,name", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=15).stdout.strip()
        return f"utilization/memory: {usage}; compute apps: {apps or 'none'}"
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def save_metadata(result):
    FIX.mkdir(parents=True, exist_ok=True)
    meta = gl_metadata(result)
    meta["dgpu_snapshot"] = dgpu_snapshot()
    (FIX / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- 各モード

def diagnose(args):
    """フレーム時間の異常の切り分け。同じ条件で in-flight の制限だけを変える。"""
    scene = SCENE_DIR / "field_30x30_envfx_e5a.scene"
    target, _ = camera_target("field30", 23)
    out = {}
    for name, flags, inflight in (("unbounded", (), 0), ("inflight2", (), 2), ("inflight1", (), 1),
                                  ("glfinish", ("--bench-finish",), 0)):
        result, rows = run_viewer(scene, 23, target, f"field30_o23_{name}", OUT / "diagnose", inflight=inflight,
                                  frames=1800, segment=300, extra=flags)
        summary = stats.summarize_rows(rows)
        stalls = [r for r in rows if r["keep"] and r["frame_ms"] > 20]
        summary["stall_frames"] = dict(
            count=len(stalls), frames=[r["frame"] for r in stalls][:20],
            mean_ms=stats.mean([r["frame_ms"] for r in stalls]) if stalls else 0.0,
            mean_swap_ms=stats.mean([r["cpu_swap"] for r in stalls]) if stalls else 0.0,
            mean_sync_ms=stats.mean([r["cpu_sync"] for r in stalls]) if stalls else 0.0,
            mean_cpu_work_ms=stats.mean([stats.cpu_active_ms(r) for r in stalls]) if stalls else 0.0,
            gap_between=[b["frame"] - a["frame"] for a, b in zip(stalls, stalls[1:])][:10])
        out[name] = summary
        save_metadata(result)
        print(name, "frame p50/p95/p99", *(round(summary["frame"][k], 2) for k in ("p50", "p95", "p99")),
              "gpu p50", round(summary["gpu"]["p50"], 2), "stalls", len(stalls), flush=True)
    write_json(OUT / "diagnose" / "summary.json", out)


def baseline(args):
    rows_out = []
    for repeat in range(1, args.repeat + 1):
        for case in args.cases:
            for ortho in ((7,) if case == "combo_close" else ORTHOS):
                target, rule = camera_target(case, ortho)
                tag = f"{case}_o{ortho}_off_r{repeat}"
                result, rows = run_viewer(SCENE_DIR / f"{SCENE_FILES[case]}.scene", ortho, target, tag,
                                          OUT / "baseline", frames=args.frames)
                summary = stats.summarize_rows(rows)
                summary.update(case=case, ortho=ortho, repeat=repeat, target=target, target_rule=rule,
                               triangles=result["triangles"], shadow_triangles=result["shadow_triangles"],
                               draw_calls=result["draw_calls"]["total"], instances=result["instances"],
                               visible_instances=result["visible_instances"])
                rows_out.append(summary)
                print(tag, "gpu p95", round(summary["gpu"]["p95"], 2), "cost p95", round(summary["cost"]["p95"], 2),
                      "win10 p95", round(summary["window10"]["p95"], 2), flush=True)
                save_metadata(result)
    # 一部のケースだけ測り直したときは、既存の結果に同じ (case, ortho, repeat) を置き換えて足す。
    path = OUT / "baseline" / "summary.json"
    keys = {(r["case"], r["ortho"], r["repeat"]) for r in rows_out}
    old_rows = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    merged = [r for r in old_rows if (r["case"], r["ortho"], r["repeat"]) not in keys] + rows_out
    write_json(path, merged)


def abba(args):
    """E5a 植生 FX の OFF（風なし=A）/ ON（風あり=B）の差。A/A テストも同じ形式で測る。"""
    scene = SCENE_DIR / f"{SCENE_FILES[args.case]}.scene"
    target, rule = camera_target(args.case, args.ortho)
    out = {}
    for label, flags in (("aa", ("--bench-aa",)), ("ab", ())):
        if label == "aa" and args.skip_aa:
            continue
        tag = f"{args.case}_o{args.ortho}_{label}_{args.quality}"
        result, rows = run_viewer(
            scene, args.ortho, target, tag, args.out / "abba", envfx=True, inflight=3, warmup=args.warmup,
            frames=1, segment=args.segment,
            extra=("--bench-abba", args.blocks, "--bench-discard", args.discard, "--envfx-quality", args.quality, *flags))
        entry = dict(case=args.case, ortho=args.ortho, quality=args.quality, target=target, target_rule=rule,
                     segment_frames=args.segment, discard_frames=args.discard, blocks=args.blocks)
        for metric in ("gpu_ms", "frame_ms"):
            for stat in ("p95", "p50", "mean"):
                diffs = stats.block_pair_diffs(rows, metric, stat)
                # t 区間を正とし、ブートストラップは参考として併記する（ブロック数が少ないとき後者は楽観的）。
                entry[f"{metric}_{stat}"] = dict(ci=stats.bootstrap_ci(diffs, seed=11), t_ci=stats.t_ci(diffs), diffs=diffs,
                                                 required_blocks_half_width_0_1ms=stats.required_blocks(diffs, 0.1))
        save_metadata(result)
        entry.update(measured_frames=sum(1 for r in rows if r["block"] >= 0),
                     duration_s=sum(r["frame_ms"] for r in rows if r["block"] >= 0) / 1000.0,
                     max_inflight=result["bench_config"]["max_inflight"], abba_order=result["bench_config"]["abba_order"])
        out[label] = entry
        ci, tci = entry["gpu_ms_p95"]["ci"], entry["gpu_ms_p95"]["t_ci"]
        print(tag, "gpu p95 diff", round(ci["mean"], 4), "boot [", round(ci["low"], 4), round(ci["high"], 4), "] t [",
              round(tci["low"], 4), round(tci["high"], 4), "]", flush=True)
    suffix = "_ab_only" if args.skip_aa else ""
    write_json(args.out / "abba" / f"{args.case}_o{args.ortho}_{args.quality}{suffix}.json", out)


def stress(args):
    out = []
    # 注視点は各シーンの中心（木 900 本は 0〜31.9 の格子、水面 900 枚は −15〜14）。E5a のベンチの既定画角と同じ。
    centers = {"foliage_900": (15.95, 0.7, 15.95), "water_900": (-0.5, 0.7, -0.5)}
    for name, scene, ortho, envfx in (("trees900_near", "foliage_900", 16, True), ("trees900_far", "foliage_900", 40, True),
                                      ("water900", "water_900", 16, True), ("water900_far", "water_900", 36, True)):
        for fx in (False, True):
            tag = f"{name}_{'on' if fx else 'off'}"
            result, rows = run_viewer(SCENE_DIR / f"{scene}.scene", ortho, centers[scene], tag, OUT / "stress",
                                      envfx=fx, frames=1800, segment=600)
            summary = stats.summarize_rows(rows)
            summary.update(case=name, ortho=ortho, envfx=fx, triangles=result["triangles"],
                           shadow_triangles=result["shadow_triangles"])
            out.append(summary)
            print(tag, "gpu p95", round(summary["gpu"]["p95"], 2), flush=True)
    write_json(OUT / "stress" / "summary.json", out)


def overhead(args):
    """パス別タイマー（タイムスタンプ）の ON/OFF で、全体の GPU 時間がどれだけ変わるか。"""
    scene = SCENE_DIR / "field_30x30_envfx_e5a.scene"
    target, _ = camera_target("field30", 23)
    out = {}
    for repeat in range(1, 4):
        for passes in (0, 1):
            _, rows = run_viewer(scene, 23, target, f"passes{passes}_r{repeat}", OUT / "overhead", passes=passes,
                                 frames=1800, segment=600)
            out[f"passes{passes}_r{repeat}"] = stats.summarize_rows(rows)["gpu"]
            print(passes, repeat, round(out[f"passes{passes}_r{repeat}"]["p50"], 3), flush=True)
    write_json(OUT / "overhead" / "summary.json", out)


def vfx(args):
    """VFX パス（宝箱の粒子・飛沫）が動く状態で、パス別の合計と全体の整合を確かめる。宝箱の開閉スクリプトを時間進行付きで流す。"""
    scene = SCENE_DIR / f"{SCENE_FILES['combo_close']}.scene"
    target, _ = camera_target("combo_close", 7)
    result, rows = run_viewer(
        scene, 7, target, "combo_close_o7_vfx", OUT / "vfx", envfx=True, frames=900, segment=300,
        extra=("--envfx-time", "-1", "--chest-script", SCENE_DIR / "chest_open_close_seq.json", "--envfx-quality", "medium"))
    summary = stats.summarize_rows(rows)
    summary["active_particles"] = result["active_particles"]
    summary["active_spray_particles"] = result["active_spray_particles"]
    summary["envfx_particle_draw_calls"] = result["draw_calls"]["envfx_particles"]
    write_json(OUT / "vfx" / "summary.json", summary)
    print("vfx mean ms", summary["passes"]["vfx"], "pass ratio", summary["pass_check"], "particles", summary["active_particles"], flush=True)


# ---------------------------------------------------------------- 修正後の基準値一式（in-flight 3 既定）

def one_run(label, case, ortho, directory, *, inflight=3, fps=0, frames=3000, segment=600, envfx=False, outline=False,
            scene_name=None, target=None, extra=()):
    """1 回の計測を実行して、2 本立てのゲート・測定時間・総フレーム数を含む要約を返す。"""
    scene = SCENE_DIR / f"{scene_name or SCENE_FILES[case]}.scene"
    if target is None:
        target, _ = camera_target(case, ortho)
    tag = f"{label}"
    flags = (*extra, *(("--bench-outline",) if outline else ()))
    result, rows = run_viewer(scene, ortho, target, tag, directory, inflight=inflight, fps=fps, frames=frames,
                              segment=segment, envfx=envfx, extra=flags)
    summary = stats.summarize_rows(rows)
    summary.update(label=label, case=case, ortho=ortho, inflight=inflight, fps=fps, envfx=envfx, outline=outline,
                   target=target, triangles=result["triangles"], shadow_triangles=result["shadow_triangles"],
                   draw_calls=result["draw_calls"]["total"], vsync=result["vsync"]["swap_interval"])
    save_metadata(result)
    g = summary["gate"]
    print(label, "gpu p95/p99", round(g["gpu_budget"]["gpu_p95"], 2), round(g["gpu_budget"]["gpu_p99"], 2),
          "frame p95/p99/max", round(g["pacing"]["frame_p95"], 2), round(g["pacing"]["frame_p99"], 2),
          round(g["pacing"]["frame_max"], 1), ">33.33", g["pacing"]["over_33ms"], flush=True)
    return summary


STRESS_CASES = (("trees900_near", "foliage_900", 16, (15.95, 0.7, 15.95)), ("trees900_far", "foliage_900", 40, (15.95, 0.7, 15.95)),
                ("water900", "water_900", 16, (-0.5, 0.7, -0.5)), ("water900_far", "water_900", 36, (-0.5, 0.7, -0.5)))


def merge_save(path, rows):
    """同じ label の行は新しい方で置き換えて保存する（一部だけの測り直し用）。"""
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    labels = {r["label"] for r in rows}
    write_json(path, [r for r in old if r["label"] not in labels] + rows)


def fix(args):
    groups = {"baseline", "unbounded", "product", "stress", "outline", "abba"} if "all" in args.groups else set(args.groups)
    if "baseline" in groups:  # VSync OFF・FPS 上限なし・in-flight 3。各 3,000 フレーム。
        rows = []
        for repeat in range(1, args.repeat + 1):
            for case in ("field30", "field60", "combo", "combo_close"):
                for ortho in ((7,) if case == "combo_close" else ORTHOS):
                    rows.append(one_run(f"{case}_o{ortho}_inf3_r{repeat}", case, ortho, FIX / "baseline"))
        merge_save(FIX / "baseline" / "summary.json", rows)
    if "unbounded" in groups:  # in-flight 無制限（参考）と 3 を 0, 3, 0, 3 の順に交互に測る。
        rows = []
        for case, ortho in (("field60", 23), ("combo", 16)):
            for inflight in (0, 3, 0, 3):
                n = sum(1 for r in rows if r["case"] == case and r["inflight"] == inflight) + 1
                rows.append(one_run(f"{case}_o{ortho}_inf{inflight}_alt{n}", case, ortho, FIX / "unbounded", inflight=inflight))
        merge_save(FIX / "unbounded" / "summary.json", rows)
    if "product" in groups:  # 製品設定の参考値: 60 fps 上限 + in-flight 2（3 と 0 も並べる）。待機時間を含むので 15 ms の条件は当てはめない。
        rows = []
        for case, ortho in (("field60", 23), ("combo", 16)):
            for inflight in (2, 3, 0):
                rows.append(one_run(f"{case}_o{ortho}_fps60_inf{inflight}", case, ortho, FIX / "product", inflight=inflight, fps=60))
        merge_save(FIX / "product" / "summary.json", rows)
    if "stress" in groups:  # 木 900 本・水面 900 枚。(a) in-flight 3・上限なし、(b) 製品設定（60 fps + in-flight 2）。
        rows = []
        for name, scene, ortho, center in STRESS_CASES:
            for envfx in (False, True):
                for inflight, fps, tag in ((3, 0, "inf3"), (2, 60, "fps60_inf2")):
                    rows.append(one_run(f"{name}_{'on' if envfx else 'off'}_{tag}", name, ortho, FIX / "stress", inflight=inflight,
                                        fps=fps, frames=1800, envfx=envfx, scene_name=scene, target=center))
        for inflight in (0, 2, 3):  # F4: 60 fps 上限と in-flight の組み合わせ（木 900 本・近景・FX OFF）
            rows.append(one_run(f"trees900_near_off_fps60_inf{inflight}_f4", "trees900_near", 16, FIX / "stress", inflight=inflight,
                                fps=60, frames=1800, scene_name="foliage_900", target=(15.95, 0.7, 15.95)))
        merge_save(FIX / "stress" / "summary.json", rows)
    if "outline" in groups:  # 輪郭線（現行の --out 経路の実装）の参考値。仕様は未決。
        rows = []
        for case, ortho in (("field60", 23), ("combo", 16)):
            for outline in (False, True):
                rows.append(one_run(f"{case}_o{ortho}_inf3_outline{int(outline)}", case, ortho, FIX / "outline", frames=1800,
                                    outline=outline))
        merge_save(FIX / "outline" / "summary.json", rows)
    if "abba" in groups:  # 植生 FX の OFF/ON（12 条件。A/A は field30 ortho 23 のみ）
        for case, ortho, quality in (("field30", 23, "medium"), ("field30", 7, "medium"), ("field30", 16, "medium"),
                                     ("field30", 23, "low"), ("field60", 7, "medium"), ("field60", 16, "medium"),
                                     ("field60", 23, "medium"), ("combo", 7, "medium"), ("combo_close", 7, "medium"),
                                     ("combo", 16, "medium"), ("combo", 23, "medium")):
            skip = not (case == "field30" and ortho == 23 and quality == "medium")
            abba(argparse.Namespace(case=case, ortho=ortho, quality=quality, blocks=10, segment=600, discard=60,
                                    warmup=240, skip_aa=skip, out=FIX))


def build(args):
    for path in scenes.build_scenes():
        print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scenes").set_defaults(func=build)
    sub.add_parser("diagnose").set_defaults(func=diagnose)
    sub.add_parser("overhead").set_defaults(func=overhead)
    sub.add_parser("stress").set_defaults(func=stress)
    sub.add_parser("vfx").set_defaults(func=vfx)
    p = sub.add_parser("baseline")
    p.add_argument("--repeat", type=int, default=2)
    p.add_argument("--frames", type=int, default=3000)
    p.add_argument("--cases", nargs="+", default=["field30", "field60", "combo"], choices=sorted(SCENE_FILES))
    p.set_defaults(func=baseline)
    p = sub.add_parser("abba")
    p.add_argument("--case", default="field30", choices=sorted(SCENE_FILES))
    p.add_argument("--ortho", type=int, default=23)
    p.add_argument("--quality", default="medium", choices=("low", "medium", "high"))
    p.add_argument("--blocks", type=int, default=10)
    p.add_argument("--segment", type=int, default=600)
    p.add_argument("--discard", type=int, default=60)
    p.add_argument("--warmup", type=int, default=240)
    p.add_argument("--skip-aa", action="store_true", help="A/A テストを省く（ハーネスの妥当性は別シーンで確認済みのとき）")
    p.add_argument("--out", type=Path, default=FIX)
    p.set_defaults(func=abba)
    p = sub.add_parser("fix")
    p.add_argument("groups", nargs="+", choices=("all", "baseline", "unbounded", "product", "stress", "outline", "abba"))
    p.add_argument("--repeat", type=int, default=2)
    p.set_defaults(func=fix)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
