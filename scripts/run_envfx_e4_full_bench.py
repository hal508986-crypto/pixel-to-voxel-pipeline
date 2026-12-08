"""E4（水面）のフルベンチ。湖・河川の人工負荷と実マップを near/far・品質別に iGPU/dGPU で計測する。

  --bench    : outputs/envfx/e4_bench/full/summary.{json,md}（warmup 120 / 600 フレーム × 3 回の中央値、VSync 0）
  --regress  : 既存描画 OFF の回帰（E3 時点のビルド vs 現ビルド）。outputs/envfx/e4_bench/full/regression.{json,md}

生データ（フレームごとの CSV と実行ごとの JSON）は outputs/envfx/e4_bench/full/ に残す。
"""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from statistics import median
import subprocess

from build_envfx_water_fixtures import REVERSIBLE, build_water_fixtures
from envfx_schema import ROOT
import run_envfx_e0_e1_bench as e1
import run_envfx_e4_bench as e4

OUTPUT = ROOT / "outputs/envfx"
BENCH_DIR = OUTPUT / "e4_bench/full"
MODES = ("off", "low", "medium", "high")
NEAR = ("--ortho", 3)  # 実プレイ寄り。全面を水面が占有する近景
FAR_ORTHO = {100: 36, 900: 36, 3600: 72}
FIELD_OVERVIEW = ("--ortho", 25)  # 既存の全景。水平面は近景シェーダー側の上限付近
FIELD_FAR = ("--ortho", 36)  # 水平面が遠景シェーダーへ切り替わる全景
FIELD_NEAR = ("--ortho", 7, "--cam-target", "24,0.2,14")  # 滝・合流点・飛沫を含む実プレイ寄り
RIVER_PATTERN = ("river_straight",) * 4 + ("river_corner", "river_corner", "river_t_junction", "river_cross")


@dataclass(frozen=True)
class Condition:
    name: str
    scene: str
    family: str  # lake / river / field_base / field_envfx
    camera: str  # near / fit / overview / far
    args: tuple
    count: int | None = None
    vsync: int = 0
    modes: tuple = MODES


# ---------------------------------------------------------------- シーン

def river_rows(count):
    """直線・曲がり・T・十字を混在させ、正流と逆流を市松に割り当てた count 個の河川配置。"""
    width = round(count ** 0.5)
    rows = []
    for z in range(width):
        for x in range(width):
            shape = RIVER_PATTERN[(3 * x + 7 * z) % len(RIVER_PATTERN)]
            assert shape in REVERSIBLE
            rows.append(e4._placement(shape, x - width // 2, z - width // 2, turns=(x + 2 * z) % 4,
                                      reverse=(x + z) % 2 == 1))
    return rows


def build_scenes():
    build_water_fixtures()
    scenes = e4.build_scenes()
    for count in (100, 900, 3600):
        path = OUTPUT / "scenes" / f"river_{count}.scene"
        path.write_text("".join(river_rows(count)), encoding="utf-8")
        scenes[f"river_{count}"] = path
    scenes["field_30x30_envfx"] = e4.build_field_scene(OUTPUT / "scenes")
    scenes["field_30x30"] = e1.FIELD
    scenes["cave_60x60"] = e1.CAVE
    return scenes


def conditions():
    rows = []
    for family, prefix in (("lake", "water"), ("river", "river")):
        for count in (1, 100, 900, 3600):
            if family == "river" and count == 1:
                continue
            scene = f"{prefix}_{count}"
            rows.append(Condition(f"{family}_{count}_near", scene, family, "near", NEAR, count))
            if count == 1:
                continue
            if count != 900 and count != 3600:
                rows.append(Condition(f"{family}_{count}_fit", scene, family, "fit", ("--ortho", e4.ORTHO[count]), count))
            rows.append(Condition(f"{family}_{count}_far", scene, family, "far", ("--ortho", FAR_ORTHO[count]), count))
    rows += [
        Condition("field_base_overview", "field_30x30", "field_base", "overview", FIELD_OVERVIEW, modes=("off", "medium")),
        Condition("field_base_far", "field_30x30", "field_base", "far", FIELD_FAR, modes=("off", "medium")),
        Condition("field_base_near", "field_30x30", "field_base", "near", FIELD_NEAR, modes=("off", "medium")),
        Condition("field_envfx_overview", "field_30x30_envfx", "field_envfx", "overview", FIELD_OVERVIEW),
        Condition("field_envfx_far", "field_30x30_envfx", "field_envfx", "far", FIELD_FAR),
        Condition("field_envfx_near", "field_30x30_envfx", "field_envfx", "near", FIELD_NEAR),
        Condition("field_envfx_overview_vsync1", "field_30x30_envfx", "field_envfx", "overview", FIELD_OVERVIEW,
                  vsync=1, modes=("off", "medium")),
        Condition("field_envfx_near_vsync1", "field_30x30_envfx", "field_envfx", "near", FIELD_NEAR,
                  vsync=1, modes=("off", "medium")),
    ]
    return rows


# ---------------------------------------------------------------- 判定

def classify_path(draw_calls, mode):
    if mode == "off" or draw_calls["envfx_static"] == 0:
        return "—"
    return "far" if draw_calls["water_far_static"] > 0 else "near"


def water_draw_calls(draw_calls):
    return draw_calls["envfx_static"], draw_calls["envfx_particles"]


def regression_percent(base, current):
    return (current - base) / base * 100.0


def budget_verdicts(rows, gpu_limit_ms=0.5, count_scale=4.0):
    """GPU p95 増分と、水面 draw calls が配置数に比例しないことを判定する。"""
    by_key = {(r["viewer"], r["condition"], r["mode"]): r for r in rows}
    gpu = []
    for r in rows:
        off = by_key.get((r["viewer"], r["condition"], "off"))
        if r["mode"] == "off" or off is None:
            continue
        a, b = r["result"]["gpu_ms"]["p95"], off["result"]["gpu_ms"]["p95"]
        if a is None or b is None:
            continue
        gpu.append({"viewer": r["viewer"], "condition": r["condition"], "mode": r["mode"], "count": r.get("count"),
                    "camera": r.get("camera"), "delta_ms": a - b, "applies": r.get("count") == 900,
                    "pass": a - b <= gpu_limit_ms})
    groups = {}
    for r in rows:
        if r["mode"] != "off" and r.get("count"):
            groups.setdefault((r["viewer"], r["family"], r["camera"], r["mode"]), []).append(r)
    scaling = []
    for (viewer, family, camera, mode), members in sorted(groups.items()):
        counts = sorted({m["count"] for m in members})
        if len(counts) < 2:
            continue
        water = {m["count"]: water_draw_calls(m["result"]["draw_calls"])[0] for m in members}
        low, high = min(water.values()), max(water.values())
        ratio = high / max(low, 1)
        scaling.append(dict(viewer=viewer, family=family, camera=camera, mode=mode, water_dc=water,
                            **{"pass": ratio < (counts[-1] / counts[0]) / count_scale}))
    return {"gpu_delta": gpu, "draw_call_scaling": scaling}


# ---------------------------------------------------------------- 計測

def run(viewer, root, scene, enabled, *args, timeout=1200):
    cmd = [str(viewer), "--root", str(root), "--scene", str(scene), "--no-hud",
           "--envfx", str(int(enabled)), "--envfx-time", str(e1.FIXED_TIME), *map(str, args)]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, check=True, timeout=timeout)


def measure(viewer, root, scene, cond, mode, args, stem):
    options = ["--envfx-bench", "--bench-mode", "persistent", "--bench-warmup", args.warmup,
               "--bench-frames", args.frames, "--bench-vsync", cond.vsync,
               "--bench-json", stem.with_suffix(".json"), "--bench-csv", stem.with_suffix(".csv"), *cond.args]
    if mode != "off":
        options += ["--envfx-quality", mode]
    result = run(viewer, root, scene, mode != "off", *options, timeout=args.timeout)
    report = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    if report["frame_ms"]["samples"] != args.frames:
        raise RuntimeError(f"incomplete benchmark: {stem}")
    if result.stderr:
        stem.with_suffix(".log").write_bytes(result.stderr)
    return report


def aggregate(reports):
    agg = e1._aggregate(reports)
    agg["min_gpu_sample_ratio"] = min(r["gpu_ms"]["samples"] / r["requested_frames"] for r in reports)
    agg["gpu_p95_runs"] = [r["gpu_ms"]["p95"] for r in reports]
    agg["frame_p95_runs"] = [r["frame_ms"]["p95"] for r in reports]
    for metric in ("active_particles", "active_spray_particles", "active_lights", "particle_pool_bytes"):
        agg[metric] = max(r.get(metric, 0) for r in reports)
    agg["swap_interval"] = sorted({r["vsync"]["swap_interval"] for r in reports})
    agg["resolution"] = [reports[0]["resolution"]["width"], reports[0]["resolution"]["height"]]
    return agg


def benchmark(keys, scenes, args):
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    summary = BENCH_DIR / "summary.json"
    results = json.loads(summary.read_text(encoding="utf-8"))["results"] if args.resume and summary.is_file() else []
    done = {(r["viewer"], r["condition"], r["mode"]) for r in results}
    for key in keys:
        for cond in conditions():
            if args.only and not any(token in cond.name for token in args.only):
                continue
            modes = [m for m in cond.modes if (key, cond.name, m) not in done]
            if not modes:
                continue
            if args.reverse_modes:
                modes = modes[::-1]
            reports = {mode: [] for mode in modes}
            for run_index in range(1, args.runs + 1):  # モードを交互に実行して温度の偏りを抑える
                for mode in modes:
                    stem = BENCH_DIR / f"{key}_{cond.name}_{mode}_{run_index}"
                    reports[mode].append(measure(e1.VIEWERS[key], ROOT, scenes[cond.scene], cond, mode, args, stem))
            for mode in modes:
                runs = reports[mode]
                if cond.count is not None and cond.camera in ("fit", "far") and any(
                        r["visible_instances"] != cond.count for r in runs):
                    raise RuntimeError(f"{cond.name}: not every tile was drawn ({runs[0]['visible_instances']})")
                results.append(dict(viewer=key, gpu_renderer=runs[0]["gpu_renderer"], condition=cond.name,
                                    family=cond.family, camera=cond.camera, count=cond.count, vsync=cond.vsync,
                                    mode=mode, result=aggregate(runs)))
            write_summary(args, results)
            print(f"{key} {cond.name}: done", flush=True)


def _f(value, spec=".2f"):
    return "—" if value is None else format(value, spec)


def write_summary(args, results):
    meta = dict(warmup=args.warmup, frames=args.frames, runs=args.runs)
    verdicts = budget_verdicts(results)
    (BENCH_DIR / "summary.json").write_text(
        json.dumps(dict(meta, results=results, budget=verdicts), indent=2) + "\n", encoding="utf-8")
    lines = ["# E4 水面 フルベンチ（自動生成）", "",
             f"ウォームアップ {args.warmup}、計測 {args.frames} フレーム × {args.runs} 回の中央値、1280×720、"
             "VSync は条件列のとおり。GPU p95 Δ は同一条件の OFF との差。", ""]
    for viewer in dict.fromkeys(r["viewer"] for r in results):
        rows = [r for r in results if r["viewer"] == viewer]
        delta = {(g["condition"], g["mode"]): g["delta_ms"] for g in verdicts["gpu_delta"] if g["viewer"] == viewer}
        lines += [f"## {viewer}: {rows[0]['gpu_renderer']}", "",
                  "| 条件 | VSync | モード | 経路 | Frame p50/p95/p99 | CPU p50/p95/p99 | GPU p50/p95/p99 | GPU p95 Δ | "
                  "GPU 回収 | 水面 DC | 飛沫 DC | 総 DC | 可視 | 粒子ピーク | GPU MiB |",
                  "|---|:-:|---|:-:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in rows:
            a = r["result"]
            mem = a["estimated_memory"]
            mib = (mem["gpu_mesh_bytes"] + mem["gpu_texture_bytes"] + mem["gpu_instance_bytes"]
                   + a["particle_pool_bytes"]) / 2**20
            triple = lambda g: "/".join(_f(a[g][k]) for k in ("p50", "p95", "p99"))  # noqa: E731
            water, spray = water_draw_calls(a["draw_calls"])
            d = delta.get((r["condition"], r["mode"]))
            lines.append(
                f"| {r['condition']} | {r['vsync']} | {r['mode']} | {classify_path(a['draw_calls'], r['mode'])} | "
                f"{triple('frame_ms')} | {triple('cpu_submit_ms')} | {triple('gpu_ms')} | "
                f"{'—' if d is None else format(d, '+.2f')} | {a['min_gpu_sample_ratio']:.0%} | {water} | {spray} | "
                f"{a['draw_calls']['total']} | {a['visible_instances']} | {a['active_particles']} | {mib:.1f} |")
        lines.append("")
    (BENCH_DIR / "summary.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- OFF 回帰

REGRESSION = (
    ("field_30x30_overview", "field_30x30", FIELD_OVERVIEW, False),
    ("field_30x30_far", "field_30x30", FIELD_FAR, False),
    ("field_30x30_near", "field_30x30", FIELD_NEAR, False),
    ("cave_60x60", "cave_60x60", (), True),
    ("water_900_far", "water_900", ("--ortho", 36), False),
    ("water_3600_far", "water_3600", ("--ortho", 72), False),
)


def regress(keys, scenes, args):
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    base_root = Path(args.baseline_root)
    rows = []
    for key in keys:
        base_exe = base_root / "build" / e1.VIEWERS[key].name
        for name, scene, cam, cave in REGRESSION:
            extra = (*cam, "--mood", "cave") if cave else cam
            cond = Condition(name, scene, "regression", "far", extra)
            reports = {"baseline": [], "current": []}
            for run_index in range(1, args.runs + 1):
                for label, exe, root in (("baseline", base_exe, base_root), ("current", e1.VIEWERS[key], ROOT)):
                    stem = BENCH_DIR / f"regress_{key}_{name}_{label}_{run_index}"
                    reports[label].append(measure(exe, root, scenes[scene], cond, "off", args, stem))
            agg = {label: aggregate(runs) for label, runs in reports.items()}
            row = dict(viewer=key, condition=name, baseline=agg["baseline"], current=agg["current"])
            row["percent"] = {group: {k: regression_percent(agg["baseline"][group][k], agg["current"][group][k])
                                      for k in ("avg", "p50", "p95")}
                              for group in ("frame_ms", "gpu_ms")}
            rows.append(row)
            print(f"{key} {name}: regression done", flush=True)
            (BENCH_DIR / "regression.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    lines = ["# OFF 回帰（E3 時点ビルド → 現ビルド、自動生成）", "",
             "| viewer | 条件 | Frame avg 旧→新 (ms) | Δ% | Frame p95 旧→新 (ms) | Δ% | GPU p95 旧→新 (ms) | Δ% |",
             "|---|---|---|---:|---|---:|---|---:|"]
    for r in rows:
        b, c, p = r["baseline"], r["current"], r["percent"]
        lines.append(f"| {r['viewer']} | {r['condition']} | {_f(b['frame_ms']['avg'])}→{_f(c['frame_ms']['avg'])} | "
                     f"{p['frame_ms']['avg']:+.1f} | {_f(b['frame_ms']['p95'])}→{_f(c['frame_ms']['p95'])} | "
                     f"{p['frame_ms']['p95']:+.1f} | {_f(b['gpu_ms']['p95'])}→{_f(c['gpu_ms']['p95'])} | "
                     f"{p['gpu_ms']['p95']:+.1f} |")
    (BENCH_DIR / "regression.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    global BENCH_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--regress", action="store_true")
    parser.add_argument("--viewer", choices=("igpu", "dgpu", "both"), default="both")
    parser.add_argument("--warmup", type=int, default=120)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--only", nargs="+", help="条件名の部分一致で絞り込む")
    parser.add_argument("--out-dir", type=Path, default=BENCH_DIR,
                        help="生データと summary の出力先（既定: outputs/envfx/e4_bench/full）")
    parser.add_argument("--reverse-modes", action="store_true",
                        help="モードの実行順を反転する（high → medium → low → OFF。実行順の偏りの確認用）")
    parser.add_argument("--resume", action="store_true", help="summary.json に記録済みの条件を飛ばす")
    parser.add_argument("--baseline-root", help="E3 時点の viewer を build/ に持つルート（--regress 用）")
    args = parser.parse_args()
    BENCH_DIR = args.out_dir
    if not (args.bench or args.regress):
        parser.error("specify --bench or --regress")
    if args.regress and not args.baseline_root:
        parser.error("--regress requires --baseline-root")
    if args.warmup < 0 or min(args.frames, args.runs, args.timeout) <= 0:
        parser.error("frames, runs and timeout must be positive; warmup must be nonnegative")
    keys = tuple(e1.VIEWERS) if args.viewer == "both" else (args.viewer,)
    scenes = build_scenes()
    if args.bench:
        benchmark(keys, scenes, args)
    if args.regress:
        regress(keys, scenes, args)


if __name__ == "__main__":
    main()
