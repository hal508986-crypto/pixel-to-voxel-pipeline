"""固定シーンから E0/E1 の比較画像と実機ベンチを生成する。"""

import argparse
from dataclasses import dataclass
import json
from math import ceil, isqrt, sqrt
from pathlib import Path
from random import Random
from statistics import median
import subprocess

from build_envfx_fixtures import ASSET_IDS, FIXTURE_DIR, build_fixtures
from envfx_schema import ROOT


OUTPUT = ROOT / "outputs/envfx"
SCENE_DIR = OUTPUT / "scenes"
FIELD = ROOT / "outputs/srpg_field_30x30/srpg_field_30x30.scene"
CAVE = ROOT / "outputs/drpg_cave_60x60/drpg_cave_60x60.scene"
VIEWERS = {key: ROOT / "viewer/build" / file for key, file in
           (("igpu", "quarter_viewer.exe"), ("dgpu", "quarter_viewer_dgpu.exe"))}
COUNTS = (1, 100, 900, 3600)
FIXED_TIME = 0.75


@dataclass(frozen=True)
class Capture:
    name: str
    scene: str
    ortho: float
    target: str | None = None
    outline: bool = False


def fixture_asset(variant):
    return FIXTURE_DIR / f"{ASSET_IDS[variant]}.glb"


def _instance(asset, x=0, y=0, z=0, yaw=0, outline=False):
    return f"{asset.relative_to(ROOT).as_posix()} {x:g} {y:g} {z:g} {yaw:g} 1 {int(outline)} 0 0\n"


def _ore_field(count):
    scattered = count in (100, 900)
    width = ceil(sqrt(count / 0.82)) if scattered else isqrt(count)
    origin = width // 2
    cells = [(x - origin, z - origin) for z in range(width) for x in range(width)]
    rng = Random(24 + count)
    if scattered:
        cells = sorted(rng.sample(cells, count), key=lambda cell: (cell[1], cell[0]))
    for x, z in cells:
        # タイル境界までの余白を維持して、回転と位置にばらつきをつける。
        dx, dz = (rng.uniform(-0.075, 0.075) for _ in range(2)) if scattered else (0, 0)
        slot = rng.randrange(4) if scattered else (x + 2 * z) % 4
        yield _instance(fixture_asset("cobalt"), x + dx, 0, z + dz, 90 * slot, outline=count == 1)


def _write_scene(name, lines):
    scene = SCENE_DIR / f"{name}.scene"
    scene.write_text("".join(lines), encoding="utf-8")
    return scene


def _cave_placements(source):
    floors, occupied = {}, set()
    for line in source.splitlines():
        row = line.split("#", 1)[0].split()
        if not row:
            continue
        asset, x, y, z = row[:4]
        cell = (float(x), float(z))
        name = Path(asset).stem
        if name.startswith("cave_floor_"):
            floors[cell] = float(y)
        elif name != "cave_cliff_skirt":
            occupied.add(cell)
    # 最初の三か所は同じ高さで、近接カメラに並ぶ床を選ぶ。
    preferred = ((28, 12), (31, 12), (30, 10), (9, 10), (19, 12), (37, 11), (44, 13),
                 (29, 29), (40, 30), (51, 30), (10, 47), (28, 49), (49, 49))
    for index, (x, z) in enumerate(preferred):
        nearby = ((x, z), (x + 1, z), (x - 1, z), (x, z + 1), (x, z - 1))
        cell = next((cell for cell in nearby if cell in floors and cell not in occupied), None)
        if cell is not None:
            occupied.add(cell)
            variant = ("cobalt", "amber", "cyan")[index % 3]
            yield _instance(fixture_asset(variant), cell[0], floors[cell], cell[1], 90 * (index % 4),
                            outline=True)


def build_scenes():
    if not all(fixture_asset(variant).is_file() for variant in ASSET_IDS):
        build_fixtures()
    SCENE_DIR.mkdir(parents=True, exist_ok=True)
    scenes = {}
    for count in COUNTS:
        name = f"ore_cobalt_{count}"
        scenes[name] = _write_scene(name, _ore_field(count))
    scenes["ore_amber_1"] = _write_scene("ore_amber_1", [_instance(fixture_asset("amber"), outline=True)])
    scenes["crystal_1"] = _write_scene("crystal_1", [_instance(fixture_asset("cyan"), outline=True)])
    scenes["showcase_close"] = _write_scene("showcase_close", (
        _instance(fixture_asset(variant), x, yaw=yaw, outline=True)
        for variant, x, yaw in (("cobalt", -1.35, 0), ("amber", 0, 90), ("cyan", 1.35, 0))
    ))
    if FIELD.is_file():
        scenes["field_30x30"] = FIELD
    if CAVE.is_file():
        scenes["cave_60x60"] = CAVE
        source = CAVE.read_text(encoding="utf-8")
        scenes["cave_60x60_envfx"] = _write_scene("cave_60x60_envfx", (
            source.rstrip("\n") + "\n", *_cave_placements(source),
        ))
    return scenes


def run_viewer(viewer, scene, enabled, *args, time=FIXED_TIME, cave=False, timeout=180):
    cmd = [str(viewer), "--root", str(ROOT), "--scene", str(scene), "--no-hud",
           "--envfx", str(int(enabled)), "--envfx-time", str(time), *map(str, args)]
    if cave:
        cmd.extend(("--mood", "cave"))
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, check=True, timeout=timeout)


def _capture_pair(viewer, scenes, output, capture, time=FIXED_TIME):
    options = ["--ortho", capture.ortho]
    if capture.outline:
        options.extend(("--scene-outline", "--outline-mode", "legacy"))
    if capture.target:
        options.extend(("--cam-target", capture.target))
    for enabled in (False, True):
        state = "on" if enabled else "off"
        dst = output / f"{capture.name}_{state}.png"
        run_viewer(viewer, scenes[capture.scene], enabled, *options, "--out", dst,
                   time=time, cave=capture.scene.startswith("cave"))
        if not dst.is_file():
            raise RuntimeError(f"viewer did not write {dst}")


def capture_visuals(viewer, scenes):
    _require_scenes(scenes, ("cave_60x60_envfx",))
    output = OUTPUT / "e1_visuals"
    output.mkdir(parents=True, exist_ok=True)
    captures = [
        Capture("cobalt_close", "ore_cobalt_1", 1.65, "0,0.5,0", True),
        Capture("amber_close", "ore_amber_1", 1.65, "0,0.5,0", True),
        Capture("crystal_close", "crystal_1", 1.65, "0,0.5,0", True),
        Capture("showcase_close", "showcase_close", 2.9, "0,0.5,0"),
        Capture("showcase_outline", "showcase_close", 2.9, "0,0.5,0", True),
        Capture("ore_100_quarter", "ore_cobalt_100", 13),
        Capture("ore_900_quarter", "ore_cobalt_900", 36),
        Capture("cave_60x60_close", "cave_60x60_envfx", 5.5, "30,2,12", True),
        Capture("cave_60x60_far", "cave_60x60_envfx", 56),
    ]
    for capture in captures:
        _capture_pair(viewer, scenes, output, capture)
    # 0.25 s 刻みで 0〜3 s（約 2 周期）を撮り、脈動を滑らかに確認する。
    for step in range(13):
        time = step / 4
        _capture_pair(viewer, scenes, output, Capture(f"pulse_{time:04.2f}s", "showcase_close", 2.9,
                                                       "0,0.5,0"), time)


def _require_scenes(scenes, required):
    missing = set(required) - scenes.keys()
    if missing:
        raise FileNotFoundError(f"missing source scenes: {', '.join(sorted(missing))}")


def _measure(viewer, scene, scene_name, enabled, vsync, args, stem):
    result = run_viewer(viewer, scene, enabled, "--envfx-bench", "--bench-mode", "persistent",
                        "--bench-warmup", args.warmup, "--bench-frames", args.frames,
                        "--bench-vsync", vsync, "--bench-json", stem.with_suffix(".json"),
                        "--bench-csv", stem.with_suffix(".csv"), cave=scene_name.startswith("cave"),
                        timeout=max(180, (args.warmup + args.frames) * 0.5))
    report = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    if report["frame_ms"]["samples"] != args.frames:
        raise RuntimeError(f"incomplete benchmark: {stem}")
    if result.stderr:
        stem.with_suffix(".log").write_bytes(result.stderr)
    return report


def _aggregate(reports):
    timings = {}
    for group in ("frame_ms", "cpu_submit_ms", "gpu_ms"):
        samples = [row[group] for row in reports if row[group]["samples"] > 0]
        timings[group] = {
            key: median([sample[key] for sample in samples]) if samples else None
            for key in ("avg", "p50", "p95", "p99", "low1_fps")
        }
    return timings | {
        "gpu_sample_ratio": median([row["gpu_ms"]["samples"] / row["requested_frames"] for row in reports]),
        "draw_calls": reports[0]["draw_calls"],
        "load_time_ms": median([row["load_time_ms"] for row in reports]),
        "visible_instances": reports[0]["visible_instances"],
        "triangles": reports[0]["triangles"],
        "estimated_memory": reports[0]["estimated_memory"],
        "swap_intervals": sorted({row["vsync"]["swap_interval"] for row in reports}),
    }


def _p95_delta(off, on):
    return {group: (on[group]["p95"] - off[group]["p95"]
                    if off[group]["p95"] is not None and on[group]["p95"] is not None else None)
            for group in ("frame_ms", "cpu_submit_ms", "gpu_ms")}


def _write_summary(output, args, comparisons):
    summary = dict(warmup=args.warmup, frames=args.frames, runs=args.runs, comparisons=comparisons)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# E0/E1 実機ベンチ", "",
        f"ウォームアップ {args.warmup}、計測 {args.frames} フレーム × {args.runs} 回。各条件の中央値。", "",
        "| GPU | シーン | VSync | Frame p95 OFF → ON (ms) | CPU p95 Δ (ms) | GPU p95 Δ (ms) | GPU 回収率 OFF → ON | FX draw calls |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in comparisons:
        off, on, delta = row["off"], row["on"], row["p95_delta_ms"]
        frame = f"{off['frame_ms']['p95']:.2f} → {on['frame_ms']['p95']:.2f}"
        gpu_delta = f"{delta['gpu_ms']:+.2f}" if delta["gpu_ms"] is not None else "—"
        ratio = f"{off['gpu_sample_ratio']:.0%} → {on['gpu_sample_ratio']:.0%}"
        lines.append(f"| {row['gpu_renderer']} | {row['scene']} | {row['vsync']} | {frame} | "
                     f"{delta['cpu_submit_ms']:+.2f} | {gpu_delta} | {ratio} | {on['draw_calls']['envfx_static']} |")
    (output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def benchmark(viewer_keys, scenes, args):
    cases = [f"ore_cobalt_{count}" for count in COUNTS] + ["field_30x30", "cave_60x60", "cave_60x60_envfx"]
    _require_scenes(scenes, cases)
    conditions = [(name, args.vsync) for name in cases]
    if args.vsync == 0:
        conditions += [("ore_cobalt_900", 1), ("cave_60x60_envfx", 1)]
    output = OUTPUT / "e1_bench"
    output.mkdir(parents=True, exist_ok=True)
    comparisons = []
    for key in viewer_keys:
        for scene_name, vsync in conditions:
            reports = [[], []]
            # 連続した OFF/ON を使用し、温度やバックグラウンド負荷の偏りを抑える。
            for run in range(1, args.runs + 1):
                for enabled in (False, True):
                    state = "on" if enabled else "off"
                    stem = output / f"{key}_{scene_name}_vsync{vsync}_{state}_{run}"
                    reports[enabled].append(_measure(VIEWERS[key], scenes[scene_name], scene_name,
                                                     enabled, vsync, args, stem))
            off, on = map(_aggregate, reports)
            comparisons.append(dict(viewer=key, gpu_renderer=reports[0][0]["gpu_renderer"],
                                    scene=scene_name, vsync=vsync, off=off, on=on,
                                    p95_delta_ms=_p95_delta(off, on)))
            print(f"{key} {scene_name} VSync={vsync}: OFF/ON complete", flush=True)
    _write_summary(output, args, comparisons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visuals", action="store_true")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--viewer", choices=("igpu", "dgpu", "both"), default="igpu")
    parser.add_argument("--warmup", type=int)
    parser.add_argument("--frames", type=int)
    parser.add_argument("--runs", type=int)
    parser.add_argument("--vsync", type=int, choices=(0, 1), default=0)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if not (args.visuals or args.bench):
        parser.error("specify --visuals or --bench")
    for field, default, quick in (("warmup", 120, 20), ("frames", 600, 60), ("runs", 3, 1)):
        if getattr(args, field) is None:
            setattr(args, field, quick if args.quick else default)
    if args.warmup < 0 or min(args.frames, args.runs) < 1:
        parser.error("warmup must be non-negative and frames/runs must be positive")
    keys = tuple(VIEWERS) if args.viewer == "both" else (args.viewer,)
    for key in keys:
        if not VIEWERS[key].is_file():
            parser.error(f"viewer not built: {VIEWERS[key]}")
    scenes = build_scenes()
    if args.visuals:
        capture_visuals(VIEWERS[keys[0]], scenes)
    if args.bench:
        benchmark(keys, scenes, args)


if __name__ == "__main__":
    main()
