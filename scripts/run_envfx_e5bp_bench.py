"""E5b-P の計測ランナー。製品の対話ループ（--pace-report）と、E5b-0 のベンチ（ゲート 1・2）を使う。

使い方（プロジェクトルートで。--exe で検証用のビルドを指定できる）:
  python scripts/run_envfx_e5bp_bench.py n3 [--repeat 2]       # 木 900 本で fence の位置・待ち方を変えて 46 ms の群れを比べる
  python scripts/run_envfx_e5bp_bench.py gates [--repeat 1]    # 3 本のゲート（全シーン）
  python scripts/run_envfx_e5bp_bench.py stress                # ストレス試験（木 900 本・水面 900 枚。製品設定）
  python scripts/run_envfx_e5bp_bench.py cpu                   # N5: 複合 ortho 16 の CPU 費用の切り分け
  python scripts/run_envfx_e5bp_bench.py latency               # cap 2 と cap 3 の表示遅延の目安
  python scripts/run_envfx_e5bp_bench.py gametime              # FPS 上限を変えてもゲーム時間が遅れないこと（legacy の行を含む）
  python scripts/run_envfx_e5bp_bench.py warmup                # C3: ウォームアップのフレーム数 K を振って frame 0〜 の跳びを見る
  python scripts/run_envfx_e5bp_bench.py capwait               # C5: FPS 上限の待ちの最後の N ms をスピンにする実験（ブロック / 1 / 2 / 3 ms）

計測条件: iGPU（quarter_viewer.exe）、1280×720、VSync OFF、dGPU 推論なし。結果は outputs/envfx/e5bp/ に保存する。
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import envfx_bench_stats as stats
import envfx_pacing_stats as pace
import run_envfx_e5b0_bench as b0
from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5bp_fix"  # E5b-P 修正の計測（旧実装の生データ outputs/envfx/e5bp は上書きしない）
SCENE_DIR = b0.SCENE_DIR
TREES = ("foliage_900", 16, (15.95, 0.7, 15.95))
WATER = ("water_900", 16, (-0.5, 0.7, -0.5))
EXE = {"path": b0.VIEWER}
b0.FIX = OUT / "meta"  # E5b-0 の metadata.json（e5b0_fix）を上書きしない

# ゲートの対象シーン（計画 §3-8 と本タスクの指定）: 実マップ 30×30 / 60×60 の ortho 7・16・23、複合 ortho 16・23、combo_close ortho 7。
GATE_SCENES = [("field30", 7), ("field30", 16), ("field30", 23), ("field60", 7), ("field60", 16), ("field60", 23),
               ("combo", 16), ("combo", 23), ("combo_close", 7)]


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def run_product(tag, scene_name, ortho, target, directory, *, inflight=2, fps=60, frames=1800, envfx=0, fence_pos="before",
                fence_wait="block", extra=(), timeout=1800, warmup=None, fps_spin=None):
    """製品の対話ループを frames フレーム描画して、トレース（E5b-0 と同じ列）と要約 JSON を得る。"""
    directory.mkdir(parents=True, exist_ok=True)
    csv_path = directory / f"{tag}.csv"
    cmd = [str(EXE["path"]), "--root", str(ROOT), "--scene", str(SCENE_DIR / f"{scene_name}.scene"), "--no-hud",
           "--envfx", str(int(envfx)), "--ortho", str(ortho), "--cam-target", ",".join(f"{v:g}" for v in target),
           "--wind-speed", b0.WINDSPEED, "--max-inflight", str(inflight), "--fps-cap", str(fps),
           "--fence-pos", fence_pos, "--fence-wait", fence_wait, "--pace-frames", str(frames),
           "--pace-report", str(csv_path), *map(str, extra)]
    if warmup is not None:
        cmd += ["--warmup-frames", str(warmup)]
    if fps_spin is not None:
        cmd += ["--fps-spin-ms", str(fps_spin)]
    subprocess.run(cmd, cwd=ROOT, capture_output=True, check=True, timeout=timeout)
    info = json.loads(csv_path.with_suffix(".json").read_text(encoding="utf-8"))
    return info, stats.load_trace(csv_path)


def run_valid(tag, scene_name, ortho, target, directory, *, fps=60, retries=1, **kwargs):
    """run_product に、C4 の無効判定と自動の再測定（最大 retries 回。既定 1 回）を付ける。

    戻り値: (info, rows, validity)。validity = {"valid": 最終的に有効か, "attempts": [各回の判定], "retried": 再測定したか}。
    無効判定になった回の生データは `<tag>__invalid<N>.csv/.json` として残す（集計には入れない）。
    2 回目も無効なら valid=False のまま返す（呼び出し側は集計から外し、結果に「無効」と書く）。
    """
    attempts = []
    for attempt in range(retries + 1):
        info, rows = run_product(tag, scene_name, ortho, target, directory, fps=fps, **kwargs)
        kept = [r for r in rows if int(r["keep"])]
        verdict = pace.run_validity(kept, fps, info["pace_config"].get("swap_interval"))
        attempts.append(dict(attempt=attempt + 1, **verdict))
        if verdict["valid"]:
            return info, rows, dict(valid=True, attempts=attempts, retried=attempt > 0)
        csv_path = directory / f"{tag}.csv"
        for suffix in (".csv", ".json"):  # 無効な回の生データを残す（次の回が同じ名前で上書きする）
            (directory / f"{tag}{suffix}").replace(directory / f"{tag}__invalid{attempt + 1}{suffix}")
        print(f"  [無効] {tag}: {'; '.join(verdict['reasons'])}", flush=True)
    return info, rows, dict(valid=False, attempts=attempts, retried=retries > 0)


def summarize_product(label, info, rows, fps, validity=None, **meta):
    """ゲート 3 は描画ループ開始後の全フレーム（frame 0 を含む）で出す。ウォームアップは描画ループの前にあり、統計には入らない。"""
    summary = pace.run_summary(rows, fps)
    summary.update(label=label, config=info["pace_config"], wall_s=info["wall_s"], sim_time_s=info["sim_time_s"],
                   sim_to_wall=info["sim_to_wall_ratio"], dropped_s=info["dropped_s"], process_cpu_s=info["process_cpu_s"],
                   cpu_utilization=info["process_cpu_utilization"], max_steps_in_frame=info["max_steps_in_frame"],
                   warmup=dict(frames=info["warmup_frames"], total_ms=info["warmup_total_ms"], frame_ms=info["warmup_frame_ms"]),
                   first_frames=dict(frame_ms=[float(r["frame_ms"]) for r in rows[:6]], steps=[int(r["steps"]) for r in rows[:6]]),
                   outline_calls={k: info.get(k) for k in ("outline_mode", "outline_targets_exist", "outline_mask_calls_post_warmup",
                                                         "outline_filter_calls_post_warmup", "outline_mask_calls_last", "outline_filter_calls_last")},
                   validity=validity, **meta)
    return summary


def line(summary):
    g3, st = summary["gate3"], summary["stress"]
    v = summary.get("validity")
    flag = "" if not v or v["valid"] else "  **無効**"
    retried = "  (再測定)" if v and v["valid"] and v["retried"] else ""
    return (f'{summary["label"]}: frames {summary["frames"]} ({summary["duration_s"]:.1f}s) frame p50/p99/max '
            f'{g3["frame_p50"]:.2f}/{g3["frame_p99"]:.2f}/{g3["frame_max"]:.1f}  >33.33: {g3["over_33ms"]}  stops: {st["stops"]}  '
            f'cluster(>=1.8x): {st["cluster"]["count"]}  gpu p50 {st["gpu_p50"]:.2f}  cpu_active p50/p99 '
            f'{summary["cpu_active"]["p50"]:.2f}/{summary["cpu_active"]["p99"]:.2f}  cpu util {summary["cpu_utilization"]:.2f}'
            f'{retried}{flag}')


def n3(args):
    """fence の位置と待ち方を変えて、木 900 本の 46 ms の群れ（GPU 時間のほぼ 2 倍のフレーム）を比べる。"""
    scene, ortho, target = TREES
    configs = [("base_after_block_cap2", 2, "after", "block"), ("before_block_cap2", 2, "before", "block"),
               ("after_spin_cap2", 2, "after", "spin"), ("after_poll_cap2", 2, "after", "poll"),
               ("before_spin_cap2", 2, "before", "spin"), ("before_poll_cap2", 2, "before", "poll"),
               ("after_block_cap3", 3, "after", "block"), ("before_block_cap3", 3, "before", "block")]
    if args.only:
        configs = [c for c in configs if c[0] in args.only]
    rows_out = []
    for repeat in range(1, args.repeat + 1):
        for name, inflight, pos, wait in configs:
            label = f"trees900_{name}_r{repeat}"
            info, rows, validity = run_valid(label, scene, ortho, target, OUT / "n3", inflight=inflight, fps=60, frames=args.frames,
                                             envfx=args.envfx, fence_pos=pos, fence_wait=wait)
            summary = summarize_product(label, info, rows, 60, validity, config_name=name, repeat=repeat)
            rows_out.append(summary)
            print(line(summary), flush=True)
            write_json(OUT / "n3" / "summary.json", rows_out)


def run_scene(case, ortho, tag, directory, **kwargs):
    target, rule = b0.camera_target(case, ortho)
    info, rows = run_product(tag, b0.SCENE_FILES[case], ortho, target, directory, **kwargs)
    return info, rows, target


def run_scene_valid(case, ortho, tag, directory, **kwargs):
    target, rule = b0.camera_target(case, ortho)
    info, rows, validity = run_valid(tag, b0.SCENE_FILES[case], ortho, target, directory, **kwargs)
    return info, rows, target, validity


def gates(args):
    """3 本のゲートを全シーンで算出する。ゲート 1・2 は E5b-0 のベンチ（in-flight 3・上限なし）、ゲート 3 は製品の対話ループ。

    ゲート 3 は描画ループ開始後の全フレーム（frame 0 を含む）。ウォームアップは描画ループの前にある。
    無効判定（C4）になった実行は 1 回だけ自動で再測定し、それでも無効なら集計から外す（entry の invalid に記録）。
    """
    results = []
    for repeat in range(1, args.repeat + 1):
        for case, ortho in GATE_SCENES:
            entry = dict(case=case, ortho=ortho, repeat=repeat)
            if not args.skip_bench:
                label = f"{case}_o{ortho}_g12_r{repeat}"
                attempts = []
                for attempt in range(2):
                    one = b0.one_run(label, case, ortho, OUT / "gates_bench", inflight=3, fps=0, frames=args.frames,
                                     extra=("--fence-pos", args.bench_fence_pos))
                    rows = stats.load_trace(OUT / "gates_bench" / f"{label}.csv")
                    kept = [r for r in rows if int(r["keep"])]
                    verdict = pace.run_validity(kept, 0, one.get("vsync"))
                    attempts.append(dict(attempt=attempt + 1, **verdict))
                    if verdict["valid"]:
                        break
                    print(f"  [無効] {label}: {'; '.join(verdict['reasons'])}", flush=True)
                    for suffix in (".csv", ".json"):  # 無効な回の生データを残す（再測定が同じ名前で上書きする）
                        (OUT / "gates_bench" / f"{label}{suffix}").replace(OUT / "gates_bench" / f"{label}__invalid{attempt + 1}{suffix}")
                entry["bench_validity"] = dict(valid=attempts[-1]["valid"], attempts=attempts, retried=len(attempts) > 1)
                if attempts[-1]["valid"]:
                    frames = [float(r["frame_ms"]) for r in kept]
                    entry["gate1"] = pace.gate1(one["gate"]["gpu_budget"]["gpu_p95"], one["gate"]["gpu_budget"]["gpu_p99"],
                                                one["gate"]["gpu_budget"]["period_p95"], one["gate"]["gpu_budget"]["period_p99"])
                    entry["gate2"] = pace.gate2(frames)
                    entry["bench"] = dict(frames=one["frames"], duration_s=one["duration_s"], inflight_max=one["inflight_max"],
                                          fence_pos=args.bench_fence_pos)
                else:
                    entry["invalid"] = "bench"
            if not args.skip_product:
                label = f"{case}_o{ortho}_product_r{repeat}"
                info, rows, target, validity = run_scene_valid(case, ortho, label, OUT / "gates_product", inflight=2, fps=60,
                                                               frames=args.frames)
                summary = summarize_product(label, info, rows, 60, validity, case=case, ortho=ortho)
                entry["product_validity"] = validity
                if validity["valid"]:
                    entry["gate3"] = summary["gate3"]
                    entry["product"] = dict(frames=summary["frames"], duration_s=summary["duration_s"], cluster=summary["stress"]["cluster"]["count"],
                                            stops=summary["stress"]["stops"], gpu_p50=summary["stress"]["gpu_p50"],
                                            first_frames=summary["first_frames"], warmup=summary["warmup"],
                                            max_steps_in_frame=summary["max_steps_in_frame"])
                else:
                    entry["invalid"] = "product"
                print(line(summary), flush=True)
            results.append(entry)
            write_json(OUT / "gates.json", results)


def stress(args):
    """ストレス試験（木 900 本・水面 900 枚）を製品設定で。停止判定と 46 ms の群れの回数を別々に記録する。"""
    out = []
    for repeat in range(1, args.repeat + 1):
        for name, (scene, ortho, target), envfx in (("trees900_fxoff", TREES, 0), ("trees900_fxon", TREES, 1),
                                                     ("water900_fxon", WATER, 1)):
            label = f"{name}_product_r{repeat}"
            info, rows, validity = run_valid(label, scene, ortho, target, OUT / "stress", inflight=2, fps=60, frames=args.frames, envfx=envfx)
            summary = summarize_product(label, info, rows, 60, validity, case=name, repeat=repeat)
            out.append(summary)
            print(line(summary), flush=True)
            write_json(OUT / "stress" / "summary.json", out)


def cpu(args):
    """N5 / C1: 複合 ortho 16 の cpu_active を、純粋な費用（FPS 上限 0 ＋ スピン待ち。スリープがどこにも無い条件）と、
    スリープのある条件（上限 0 ＋ ブロック待ち / 製品設定 60fps ＋ ブロック待ち）に分ける。"""
    out = []
    configs = [("pure_uncapped_spin", 2, 0, "spin"), ("uncapped_block", 2, 0, "block"), ("product_cap2_fps60", 2, 60, "block")]
    for repeat in range(1, args.repeat + 1):
        for name, inflight, fps, wait in configs:
            label = f"combo_o16_{name}_r{repeat}"
            info, rows, target, validity = run_scene_valid("combo", 16, label, OUT / "cpu", inflight=inflight, fps=fps,
                                                           frames=args.frames, fence_wait=wait)
            summary = summarize_product(label, info, rows, fps, validity, config_name=name, repeat=repeat)
            summary["cpu_sections"] = {k: stats.frame_stats([float(r[f"cpu_{k}"]) for r in rows]) for k in stats.CPU_SECTIONS}
            out.append(summary)
            print(line(summary), flush=True)
            write_json(OUT / "cpu" / "summary.json", out)


def latency(args):
    """表示遅延の目安（キューの深さ × フレーム時間）と GPU 同期の待ち。cap 2 と cap 3。"""
    out = []
    for case, ortho in (("field60", 23), ("combo", 16)):
        for inflight in (2, 3):
            label = f"{case}_o{ortho}_cap{inflight}_latency"
            info, rows, target, validity = run_scene_valid(case, ortho, label, OUT / "latency", inflight=inflight, fps=60, frames=args.frames)
            summary = summarize_product(label, info, rows, 60, validity, case=case, ortho=ortho, inflight=inflight)
            out.append(summary)
            print(line(summary), "latency est", round(summary["latency_estimate_ms"], 1), "sync mean", round(summary["cpu_sync"]["avg"], 2), flush=True)
            write_json(OUT / "latency" / "summary.json", out)


def gametime(args):
    """描画 FPS を変えてもゲーム時間（固定刻みのシミュレーション時間）が遅れないこと。legacy（旧既定: 60fps・fence なし・可変 dt）の行を含む。"""
    out = []
    case, ortho = "field30", 23
    cases = [(f"fps{fps}", fps, 2 if fps else 0, ()) for fps in (144, 60, 30, 20, 10, 0)]
    cases.append(("legacy_60fps_variable_dt", 60, 0, ("--pacing", "legacy")))
    for name, fps, inflight, extra in cases:
        seconds = 10
        frames = max(60, seconds * fps) if fps else 1500
        label = f"gametime_{name}"
        info, rows, target, validity = run_scene_valid(case, ortho, label, OUT / "gametime", inflight=inflight, fps=fps, frames=frames, extra=extra)
        out.append(dict(name=name, fps_cap=fps, frames=frames, wall_s=info["wall_s"], sim_time_s=info["sim_time_s"],
                        sim_to_wall=info["sim_to_wall_ratio"], dropped_s=info["dropped_s"],
                        max_steps_in_frame=info["max_steps_in_frame"], frame_p50=info["frame_ms"]["p50"],
                        frame_p99=info["frame_ms"]["p99"], frame_max=info["frame_ms"]["max"], preset=info["pace_config"]["preset"],
                        variable_dt=info["pace_config"]["variable_dt"], valid=validity["valid"], validity=validity))
        print(label, out[-1], flush=True)
        write_json(OUT / "gametime" / "summary.json", out)


WARMUP_SCENES = (("trees900_fxoff", TREES, 0), ("trees900_fxon", TREES, 1))


def warmup(args):
    """C3: ウォームアップのフレーム数 K を振る。frame 0〜（描画ループ開始後）の長さ・ステップ・停止を記録する。"""
    out = []
    ks = args.ks or [0, 1, 2, 3, 5, 10, 12]
    for repeat in range(1, args.repeat + 1):
        for k in ks:
            cases = [(name, spec, fx) for name, spec, fx in WARMUP_SCENES] + [("combo_o16", None, 0), ("field60_o23", None, 0)]
            for name, spec, fx in cases:
                label = f"warmup_k{k}_{name}_r{repeat}"
                if spec:
                    scene, ortho, target = spec
                    info, rows, validity = run_valid(label, scene, ortho, target, OUT / "warmup", inflight=2, fps=60,
                                                     frames=args.frames, envfx=fx, warmup=k)
                else:
                    case, ortho = name.split("_o")[0], int(name.split("_o")[1])
                    info, rows, target, validity = run_scene_valid(case, ortho, label, OUT / "warmup", inflight=2, fps=60,
                                                                   frames=args.frames, warmup=k)
                summary = summarize_product(label, info, rows, 60, validity, k=k, case=name, repeat=repeat)
                frames = [float(r["frame_ms"]) for r in rows]
                gpu = [float(r["gpu_ms"]) for r in rows]
                summary["head"] = dict(frame_ms=frames[:14], steps=[int(r["steps"]) for r in rows[:14]], frame_max_first10=max(frames[:10]),
                                       over_33_first10=sum(v > 33.33 for v in frames[:10]), over_20_first10=sum(v > 20.0 for v in frames[:10]))
                out.append(summary)
                print(line(summary), "head", [round(v, 1) for v in frames[:6]], "steps", summary["head"]["steps"][:6], flush=True)
                write_json(OUT / "warmup" / "summary.json", out)


CAPWAIT_SCENES = (("combo", 16), ("field60", 23))
# (名前, --fps-spin-ms。None は raylib の SetTargetFPS = 既定)
CAPWAIT_MODES = (("raylib_default", None), ("own_block_0ms", 0), ("spin_1ms", 1), ("spin_2ms", 2), ("spin_3ms", 3))


def capwait(args):
    """C5: 製品設定（cap 2・60fps・fence 前・ブロック）で、FPS 上限の待ちの最後の N ms をスピンにした効果を比べる。

    既定（raylib の待ち）と、自前の待ち 0 ms（全部スリープ。自前実装自体の差を見るための基準）を含めて 5 条件。
    モードは毎回交互に回す（時間変動の影響を各条件に均す）。"""
    out = []
    modes = [m for m in CAPWAIT_MODES if not args.only or m[0] in args.only]
    for repeat in range(1, args.repeat + 1):
        for case, ortho in CAPWAIT_SCENES:
            for name, spin in modes:
                label = f"{case}_o{ortho}_{name}_r{repeat}"
                info, rows, target, validity = run_scene_valid(case, ortho, label, OUT / "capwait", inflight=2, fps=60,
                                                               frames=args.frames, fps_spin=spin)
                summary = summarize_product(label, info, rows, 60, validity, mode=name, spin_ms=spin, case=case, ortho=ortho, repeat=repeat)
                out.append(summary)
                print(line(summary), flush=True)
                write_json(OUT / "capwait" / "summary.json", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, func in (("n3", n3), ("gates", gates), ("stress", stress), ("cpu", cpu), ("latency", latency), ("gametime", gametime),
                       ("warmup", warmup), ("capwait", capwait)):
        p = sub.add_parser(name)
        p.add_argument("--repeat", type=int, default=1)
        p.add_argument("--frames", type=int, default=3000 if name == "gates" else (600 if name == "warmup" else 1800))
        p.add_argument("--only", nargs="*", default=None)
        p.add_argument("--envfx", type=int, default=1)
        p.add_argument("--skip-bench", action="store_true")
        p.add_argument("--skip-product", action="store_true")
        p.add_argument("--bench-fence-pos", choices=("before", "after"), default="before",
                       help="ゲート 1・2 のベンチの fence 位置（既定は前。旧来の E5b-0 の位置は after）")
        p.add_argument("--ks", type=int, nargs="*", default=None, help="warmup: 試すウォームアップのフレーム数")
        p.set_defaults(func=func)
    args = parser.parse_args()
    if args.exe:
        EXE["path"] = args.exe
        b0.VIEWER = args.exe
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
