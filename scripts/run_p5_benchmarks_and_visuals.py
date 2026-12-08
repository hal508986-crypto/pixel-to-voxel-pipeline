"""P5 の 2 GPU × 2 体数 × 4 方式の実機計測とレビュー画像を生成する。"""

import argparse
import datetime
import hashlib
import json
import math
import platform
import statistics
import subprocess
from pathlib import Path

from run_p4_benchmarks_and_visuals import field_instances, ground_map, labeled_grid, load, read_json
from run_phase6_mesh_opt import run_khronos_validator


ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "outputs/sprites/p5_review"
MODES = ("3d_only", "2d_only", "hybrid", "3d_lowres")
GPUS = {
    "rtx": ("hd2d_hybrid_viewer_dgpu.exe", "RTX 3070"),
    "intel": ("hd2d_hybrid_viewer.exe", "UHD Graphics 630"),
}
ASSETS = ("swordswoman", "spearman", "slime")
VIEWS = ROOT / "viewer/build"
WARMUP, FRAMES = 24, 180
PROTECTED = {
    "viewer/build/quarter_viewer.exe":
        "76342fc60eec9b8e29e1ac035a3a3b946dad521b73b004324700d6d73ac70d0a",
    "outputs/swordswoman/glb/swordswoman.glb":
        "b023409361990563ad6443c4a71ad796e58528245a67f9ad889865a41f7c0559",
    "outputs/spearman/glb/spearman.glb":
        "c143935742d249ab0acfda34675c48d09c4170379d920aca3119c1d458b2f390",
    "outputs/slime/glb/slime.glb":
        "71646baa4121f416c30eff79939e3fa2e76bcd3668af9dcdaabc03f16fde4867",
    "outputs/knight96/glb/knight96.glb":
        "9fa292e023002b04e73f4f889e730fe94083ccf0e4252018fcadeec51f89f81c",
    "outputs/akane/vfx/vfx_crimson_crescent.glb":
        "e04495726eca2f42c817ff4950ea6061319aacee9164a0828b49bc5491441691",
}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def static_integrity():
    results = {}
    for name, expected in PROTECTED.items():
        path = ROOT / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected:
            raise ValueError(f"SHA-256 changed for {name}: {digest}")
        results[name] = {"sha256": digest}
        if path.suffix == ".glb":
            results[name].update(run_khronos_validator(path))
    return results


def driver_versions():
    output = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion | ConvertTo-Json -Compress"],
        cwd=ROOT, text=True,
    )
    adapters = json.loads(output)
    if isinstance(adapters, dict):
        adapters = [adapters]
    return {
        gpu: next(adapter["DriverVersion"] for adapter in adapters if name in adapter["Name"])
        for gpu, (_, name) in GPUS.items()
    }


def roster(count, directory):
    instances = [item for item in field_instances() if "/ibuki_v2/" not in item["model"]]
    tops, walkable = ground_map(instances)
    center = (14, 15)
    cells = sorted(walkable, key=lambda c: (
        (c[0] - center[0]) ** 2 + 0.55 * (c[1] - center[1]) ** 2, c,
    ))
    if count == 10:
        cells = [cell for cell in cells if all((a - b) % 2 == 0 for a, b in zip(cell, center))]
    rows = [
        dict(asset_id=ASSETS[i % len(ASSETS)], world_pos=[x, tops[x, z], z], facing_yaw_deg=45)
        for i, (x, z) in enumerate(cells[:count])
    ]
    if len(rows) != count:
        raise ValueError(f"Only {len(rows)} walkable positions for {count} units")
    destination = directory / f"roster_{count}.json"
    write_json(destination, {"units": rows})
    return destination


def run_viewer(gpu, *arguments):
    result = subprocess.run(
        [str(VIEWS / GPUS[gpu][0]), *map(str, arguments)], cwd=ROOT, capture_output=True, timeout=240,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))


def percentile(values, fraction):
    return sorted(values)[math.ceil(len(values) * fraction) - 1]


def summarize(path, gpu, mode, driver):
    raw = read_json(path)
    samples = raw.pop("samples")
    if GPUS[gpu][1] not in raw["gpu_renderer"]:
        raise ValueError(f"{GPUS[gpu][0]} selected {raw['gpu_renderer']} instead of {GPUS[gpu][1]}")
    if len(samples) != FRAMES or raw["vsync"] != 0 or raw["warmup"] < 20:
        raise ValueError(f"Invalid benchmark configuration: {path}")
    ms = [sample["ms"] for sample in samples]
    gpu_ms = [sample["gpu_ms"] for sample in samples]
    steady = [sample["ms"] for sample in samples if not sample["switch"]]
    spikes = [sample for sample in samples if sample["switch"]]
    peak = [sample["ms"] for sample in spikes]
    if (mode == "hybrid" and len(spikes) < 2) or (mode != "hybrid" and spikes):
        raise ValueError(f"Unexpected switch count in {path}")
    if not all(sample["sprite_units"] + sample["model_units"] == raw["units"] == sample["shadow_draws"]
               for sample in samples):
        raise ValueError(f"Missing draw or contact shadow in {path}")
    if mode == "2d_only" and any(sample["model_units"] for sample in samples):
        raise ValueError(f"Unexpected 3D fallback in {path}")
    row = dict(
        **raw, gpu=gpu, mode=mode, driver_version=driver, os=platform.platform(),
        avg_ms=statistics.mean(ms), p95_ms=percentile(ms, .95), p99_ms=percentile(ms, .99),
        fps_1pct_low=1000 / statistics.mean(sorted(ms)[-math.ceil(len(ms) / 100):]),
        gpu_time_avg_ms=statistics.mean(gpu_ms), gpu_time_p95_ms=percentile(gpu_ms, .95),
        cpu_submit_avg_ms=statistics.mean(sample["submit_ms"] for sample in samples),
        draw_calls=statistics.mean(sample["draw_calls"] for sample in samples),
        metadata_path=str(path.relative_to(REVIEW).as_posix()),
        missing_units=sum(sample["missing_units"] for sample in samples),
        duplicate_draws=sum(sample["duplicate_draws"] for sample in samples),
        steady_frames=len(steady), steady_avg_ms=statistics.mean(steady),
        steady_p95_ms=percentile(steady, .95), steady_p99_ms=percentile(steady, .99),
        switch_spike_frames=len(peak), switch_spike_avg_ms=statistics.mean(peak) if peak else None,
        switch_spike_p95_ms=percentile(peak, .95) if peak else None,
        switch_spike_max_ms=max(peak) if peak else None, switch_samples=spikes,
    )
    if row["missing_units"] or row["duplicate_draws"] or row["gpu_time_avg_ms"] <= 0:
        raise ValueError(f"Invalid draw/timer results in {path}")
    return row


def write_markdown(report):
    rows = report["cases"]
    lines = [
        "# P5 30×30 Field ベンチマーク", "",
        "全方式で 1280×720 出力、VSync 0、24 フレーム予熱、180 フレーム計測。"
        "固定 60Hz シミュレーション、同じ配置・カメラ・接地影・斬撃 VFX を使用。"
        "低解像度 3D は 640×360 から最近傍で 2 倍。", "",
        "フレーム時間はオフスクリーンの CPU 更新開始から glFinish まで。GPU は GL_TIME_ELAPSED。"
        "切替フレームは実際に先頭キャラの描画所有権が移ったフレーム。"
        "定常値からそのフレームだけを除外する。VRAM は描画資源の推定、atlas は RGBA8 未圧縮実容量。", "",
        "## 環境", "",
    ]
    for gpu in GPUS:
        row = next(r for r in rows if r["gpu"] == gpu)
        lines.append(f"- `{row['gpu_renderer']}` / GL `{row['gl_version']}` / "
                     f"Windows driver `{row['driver_version']}` / `{row['os']}`")
    lines.extend(("", "| GPU | 体数 | 方式 | 平均 / p95 / p99 ms | 1% low FPS | GPU 平均 ms | "
                  "CPU 発行平均 ms | 平均 draw | VRAM / atlas MiB | 定常 平均 / p95 ms | 切替 平均 / p95 / 最大 ms |",
                  "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"))
    for row in rows:
        spike = "—" if row["switch_spike_avg_ms"] is None else (
            f"{row['switch_spike_avg_ms']:.2f} / {row['switch_spike_p95_ms']:.2f} / {row['switch_spike_max_ms']:.2f}"
            f" ({row['switch_spike_frames']}F)"
        )
        lines.append(
            f"| {GPUS[row['gpu']][1]} | {row['units']} | `{row['mode']}` | "
            f"{row['avg_ms']:.2f} / {row['p95_ms']:.2f} / {row['p99_ms']:.2f} | {row['fps_1pct_low']:.1f} | "
            f"{row['gpu_time_avg_ms']:.2f} | {row['cpu_submit_avg_ms']:.2f} | {row['draw_calls']:.1f} | "
            f"{row['vram_mib']:.1f} / {row['atlas_mib']:.1f} | "
            f"{row['steady_avg_ms']:.2f} / {row['steady_p95_ms']:.2f} | {spike} |"
        )
    (REVIEW / "p5_benchmark.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def visuals():
    captures = REVIEW / "p5_four_mode_frames"
    labeled_grid([
        (label, load(captures / f"{mode}.png"))
        for mode, label in zip(MODES, ("3D only", "2D only + contact", "Hybrid: 3D hero + 2D allies",
                                       "Low-res real-time 3D: 640 x 360 at 2x"))
    ], 2, REVIEW / "p5_four_mode_ab.png", "P5 | 30 x 30 Field | RTX 3070 | 10 units | fixed frame 128")
    scenarios = REVIEW / "p5_scenarios"
    run_viewer("rtx", "--hybrid-mode", "hybrid", "--verify-lod", scenarios, "--vram-budget-mib", 120)
    labeled_grid([
        (label, load(scenarios / filename))
        for label, filename in (
            ("Unknown crimson_alt (center) + unbaked knight96 (left) / slime 2D", "unknown_variant.png"),
            ("120 MiB budget: 2D swordswoman / spearman and slime in 3D", "budget_120_mib.png"),
            ("Far: hero Sprite2D / fovy 9.75", "lod_far.png"),
            ("Near: hero Model3D / fovy 6.30", "lod_near.png"),
        )
    ], 2, REVIEW / "p5_fallback_and_lod_sheet.png", "P5 | 240 jitter ticks / zero switches inside deadbands")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visuals-only", action="store_true", help="既存の4方式キャプチャを再利用する")
    args = parser.parse_args()
    if args.visuals_only:
        visuals()
        return
    raw = REVIEW / "p5_benchmark_frames"
    raw.mkdir(parents=True, exist_ok=True)
    captures = REVIEW / "p5_four_mode_frames"
    captures.mkdir(parents=True, exist_ok=True)
    integrity = static_integrity()
    drivers = driver_versions()
    cases = []
    for count in (10, 100):
        spec = roster(count, raw)
        for gpu in GPUS:
            for mode in MODES:
                log = raw / f"{gpu}_{count}_{mode}.json"
                screenshot = ["--out", captures / f"{mode}.png"] if gpu == "rtx" and count == 10 else []
                run_viewer(gpu, "--hybrid-mode", mode, "--roster", spec, "--benchmark", log,
                           "--warmup", WARMUP, "--frames", FRAMES, *screenshot)
                row = summarize(log, gpu, mode, drivers[gpu])
                cases.append(row)
                print(f"{gpu:5} {count:3} {mode:9} avg={row['avg_ms']:.2f} p95={row['p95_ms']:.2f} "
                      f"GPU={row['gpu_time_avg_ms']:.2f}", flush=True)
    if static_integrity() != integrity:
        raise ValueError("Source asset or quarter viewer integrity changed during benchmark")
    report = dict(generated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  git_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  scene="30x30 Field", integrity=integrity, cases=cases)
    write_json(REVIEW / "p5_benchmark.json", report)
    write_markdown(report)
    visuals()
    failures = [name for name, result in integrity.items() if result.get("numErrors") or result.get("numWarnings")]
    if failures:
        raise RuntimeError(f"Khronos did not pass for: {', '.join(failures)}")


if __name__ == "__main__":
    main()
