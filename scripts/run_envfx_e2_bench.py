"""E2（宝箱 3 ランクのイベント VFX）の固定シーン生成・比較画像撮影・実機ベンチ。

生成物はすべて outputs/envfx/ 配下（.gitignore 対象）に出力する。
  --visuals : outputs/envfx/e2_visuals/ に OFF/ON・洞窟・輪郭・static_cache vs legacy・5 秒連番
  --bench   : outputs/envfx/e2_bench/summary.{json,md}
"""

import argparse
import json
from math import ceil, sqrt
from pathlib import Path
from statistics import median
import time as clock

import run_envfx_e0_e1_bench as e1
from envfx_schema import ROOT

OUTPUT = ROOT / "outputs/envfx"
SCENE_DIR = OUTPUT / "scenes"
VISUAL_DIR = OUTPUT / "e2_visuals"
BENCH_DIR = OUTPUT / "e2_bench"
VIEWERS = e1.VIEWERS
RANKS = ("wood_iron", "royal_gold", "obsidian_arcane")
CHEST_DIR = ROOT / "outputs/srpg_chests/glb"
SPACING = 1.4
CLOSE_ORTHO = 3.4
CLOSE_TARGET = "0,0.5,0"
STEADY_TIME = 0.75  # 全箱 Closed の定常状態
PEAK, OPENED, CLOSED_T = 0.95, 2.6, 0.1
GRID_PEAK = 0.76
CYCLE = ((0.2, "open"), (2.6, "close"), (3.8, "open"), (6.2, "close"), (7.4, "open"), (9.8, "close"))
STAGGER = 0.12


def glb(rank):
    path = CHEST_DIR / f"chest_{rank}.glb"
    if not path.is_file():
        raise FileNotFoundError(f"missing chest GLB: {path}")
    return path.relative_to(ROOT).as_posix()


def _line(rank, x, z, yaw=0, outline=1):
    return f"{glb(rank)} {x:g} 0 {z:g} {yaw:g} 1 {outline}\n"


def _grid(count):
    """3 ランク混在＋90° 回転バリエーションの正方グリッド（原点中心）。"""
    width = ceil(sqrt(count))
    origin = (width - 1) / 2
    for index in range(count):
        row, col = divmod(index, width)
        yield (RANKS[(row + col) % 3], (col - origin) * SPACING, (row - origin) * SPACING,
               90 * ((col * 7 + row * 3) % 4)), (row, col)


def _write(name, text):
    SCENE_DIR.mkdir(parents=True, exist_ok=True)
    path = SCENE_DIR / name
    path.write_text(text, encoding="utf-8")
    return path


def _script(rows):
    return json.dumps(sorted(rows, key=lambda r: r["t"]), indent=1) + "\n"


def _cycle(chest, offset=0.0):
    return [dict(t=round(t + offset, 3), chest=chest, cmd=cmd) for t, cmd in CYCLE]


def _central_indices(count, width):
    """中央付近の 4 / 16 箱（クォータービュー内で視認できる位置）を等間隔で選ぶ。"""
    side = int(sqrt(count))
    mid, step = width // 2, 3
    start = mid - step * (side - 1) // 2
    return [(start + step * j) * width + (start + step * i) for j in range(side) for i in range(side)]


def build_scenes():
    scenes = {}
    scenes["chest_3ranks_close"] = _write("chest_3ranks_close.scene", "".join(
        _line(rank, (i - 1) * 1.5, 0) for i, rank in enumerate(RANKS)))
    for count in (1, 100, 900):
        lines = [_line(RANKS[0], 0, 0)] if count == 1 else [
            _line(rank, x, z, yaw, outline=0) for (rank, x, z, yaw), _ in _grid(count)]
        scenes[f"chest_{count}"] = _write(f"chest_{count}.scene", "".join(lines))
    scripts = {}
    seq = []
    for i in range(3):
        seq += [dict(t=round(t + i * STAGGER, 3), chest=i, cmd=cmd)
                for t, cmd in ((0.2, "open"), (2.9, "close"), (3.8, "open"))]
    scripts["chest_open_close_seq"] = _write("chest_open_close_seq.json", _script(seq))
    spam = [dict(t=0.2, chest=0, cmd="open"), dict(t=0.5, chest=0, cmd="close"),
            dict(t=0.62, chest=0, cmd="open"), dict(t=0.75, chest=0, cmd="close"),
            dict(t=0.85, chest=0, cmd="open"), dict(t=0.9, chest=0, cmd="open"),
            dict(t=1.4, chest=0, cmd="seek", seek_t=0.3)]
    spam += [dict(t=round(0.2 + 0.05 * k, 3), chest=1, cmd="toggle") for k in range(8)]
    spam += [dict(t=1.2, chest=1, cmd="seek", seek_t=0.0)]
    spam += [dict(t=0.2, chest=2, cmd="open"), dict(t=0.4, chest=2, cmd="close"),
             dict(t=0.45, chest=2, cmd="open"), dict(t=0.9, chest=2, cmd="seek", seek_t=0.1)]
    scripts["chest_interrupt_spam"] = _write("chest_interrupt_spam.json", _script(spam))
    for active in (4, 16):
        rows = []
        indices = _central_indices(active, ceil(sqrt(900)))
        if active == 4:
            # 格子の模様に合わせて 2 箱だけ隣へずらし、木鉄 1・黄金 2・黒曜 1 にする。
            indices[0] -= 1
            indices[1] += 1
        for n, index in enumerate(indices):
            rows += _cycle(index, offset=0.03 * n)
        scripts[f"chest_900_active{active}"] = _write(f"chest_900_active{active}.json", _script(rows))
    return scenes, scripts


# ---------------------------------------------------------------- visuals

def _shot(viewer, scene, dst, *, enabled, script=None, t, ortho=CLOSE_ORTHO, target=CLOSE_TARGET,
          outline=False, cave=False, path=None):
    args = ["--ortho", ortho]
    if target:
        args += ["--cam-target", target]
    if outline:
        args.extend(("--scene-outline", "--outline-mode", "legacy"))
    if script:
        args += ["--chest-script", script]
    if path:
        args += ["--chest-path", path]
    e1.run_viewer(viewer, scene, enabled, *args, "--out", dst, time=t, cave=cave)
    if not dst.is_file():
        raise RuntimeError(f"viewer did not write {dst}")


def _pair(viewer, scene, name, **kw):
    for enabled in (False, True):
        _shot(viewer, scene, VISUAL_DIR / f"{name}_{'on' if enabled else 'off'}.png",
              enabled=enabled, **kw)


def _differs(a, b):
    try:
        from PIL import Image, ImageChops
        diff = ImageChops.difference(Image.open(a).convert("RGB"), Image.open(b).convert("RGB"))
        return diff.getbbox() is not None
    except ImportError:
        return a.read_bytes() != b.read_bytes()


def capture_visuals(viewer, scenes, scripts):
    VISUAL_DIR.mkdir(parents=True, exist_ok=True)
    close, seq = scenes["chest_3ranks_close"], scripts["chest_open_close_seq"]
    for name, t in (("closed", CLOSED_T), ("opening_peak", PEAK), ("opened", OPENED)):
        _pair(viewer, close, f"chest_3ranks_{name}", script=seq, t=t)
    for name, t in (("opening", PEAK), ("opened", OPENED)):
        _pair(viewer, close, f"chest_3ranks_cave_{name}", script=seq, t=t, cave=True)
    _pair(viewer, close, "chest_3ranks_outline_opening", script=seq, t=PEAK, outline=True)
    for path in ("static_cache", "legacy"):
        _shot(viewer, close, VISUAL_DIR / f"chest_3ranks_opened_{path}.png", enabled=True,
              script=seq, t=OPENED, path=path)
    chest_900, active4 = scenes["chest_900"], scripts["chest_900_active4"]
    _pair(viewer, chest_900, "chest_900_active4", script=active4, t=GRID_PEAK, ortho=40, target=None)
    _pair(viewer, chest_900, "chest_900_active4_zoom", script=active4, t=GRID_PEAK, ortho=9, target="0,0.5,0")
    interrupt = scripts["chest_interrupt_spam"]
    for name, t in (("t0.55", 0.55), ("t1.00", 1.0), ("t1.50", 1.5)):
        _shot(viewer, close, VISUAL_DIR / f"chest_3ranks_interrupt_{name}.png", enabled=True,
              script=interrupt, t=t)
    for name, cave in (("seq_5s", False), ("seq_5s_cave", True)):
        directory = VISUAL_DIR / name
        directory.mkdir(parents=True, exist_ok=True)
        args = ["--ortho", CLOSE_ORTHO, "--cam-target", CLOSE_TARGET, "--chest-script", seq,
                "--capture-seq", 60, "--capture-fps", 12, "--capture-start", 0.0, "--out-dir", directory]
        e1.run_viewer(viewer, close, True, *args, time=-1, cave=cave, timeout=300)
        count = len(list(directory.glob("*.png")))
        if count != 60:
            raise RuntimeError(f"{name}: expected 60 frames, got {count}")
    same = not _differs(VISUAL_DIR / "chest_3ranks_opened_static_cache.png",
                        VISUAL_DIR / "chest_3ranks_opened_legacy.png")
    print(f"static_cache vs legacy (opened): {'identical' if same else 'DIFFERENT'}")
    print(f"visuals: {len(list(VISUAL_DIR.rglob('*.png')))} PNG in {VISUAL_DIR}")


# ---------------------------------------------------------------- bench

# (名前, シーン, スクリプト, モード, 時間掃引)  モード=(label, envfx, chest_path)
OFF, STATIC, LEGACY = ("off", False, None), ("static_cache", True, "static_cache"), ("legacy", True, "legacy")


def conditions(scenes, scripts):
    rows = [(f"chest_{n}_active0", scenes[f"chest_{n}"], None, (OFF, STATIC, LEGACY), False)
            for n in (1, 100, 900)]
    rows += [(f"chest_900_active{n}", scenes["chest_900"], scripts[f"chest_900_active{n}"],
              (STATIC, LEGACY), True) for n in (4, 16)]
    return rows


def _measure(viewer, scene, script, mode, sweep, args, stem):
    _, enabled, path = mode
    options = ["--envfx-bench", "--bench-mode", "persistent", "--bench-warmup", args.warmup,
               "--bench-frames", args.frames, "--bench-vsync", 0, "--bench-json", stem.with_suffix(".json"),
               "--bench-csv", stem.with_suffix(".csv"), "--ortho", 40]
    if path:
        options += ["--chest-path", path]
    if script:
        options += ["--chest-script", script, "--capture-fps", 60, "--capture-start", 0.0]
    started = clock.monotonic()
    result = e1.run_viewer(viewer, scene, enabled, *options, time=-1 if sweep else STEADY_TIME,
                           timeout=args.timeout)
    elapsed = clock.monotonic() - started
    report = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    if report["frame_ms"]["samples"] != args.frames:
        raise RuntimeError(f"incomplete benchmark: {stem}")
    if result.stderr:
        stem.with_suffix(".log").write_bytes(result.stderr)
    report["wall_s"] = elapsed
    return report


EXTRA = ("active_rigs", "active_particles", "active_lights", "duplicate_draws", "pose_cache_bytes",
         "particle_pool_bytes", "chest_static", "chest_dynamic")


def _aggregate(reports):
    agg = e1._aggregate(reports)
    agg.update({key: median(r[key] for r in reports) for key in EXTRA})
    agg["wall_s"] = median(r["wall_s"] for r in reports)
    return agg


def _fmt(value, spec=".2f"):
    return "—" if value is None else format(value, spec)


def _write_summary(args, results):
    summary = dict(warmup=args.warmup, frames=args.frames, runs=args.runs, results=results)
    (BENCH_DIR / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = ["# E2 宝箱 VFX 実機ベンチ", "",
             f"ウォームアップ {args.warmup}、計測 {args.frames} フレーム × {args.runs} 回（VSync 0、各値は中央値）。",
             "`active0` は全箱 Closed の定常状態（固定時刻）。`active4/16` は 60 fps 換算で 10 秒分の"
             "開閉サイクルを掃引（中央付近の 4 / 16 箱のみ動作）。",
             "iGPU は GPU 律速でドライバのフレームキューが滞留し Frame p95 が数百 ms に跳ねることがある"
             "ため、Frame avg と GPU p95 も併記する。`active_*` と `pose_cache_bytes` は計測区間のピーク値、"
             "draw calls は最終計測フレームの値。",
             "`off` = EnvFX 無効、`legacy` = 全箱を毎フレーム骨格描画、`static_cache` = 静止箱をキャッシュ。", ""]
    for viewer in dict.fromkeys(r["viewer"] for r in results):
        rows = [r for r in results if r["viewer"] == viewer]
        lines += [f"## {viewer}: {rows[0]['gpu_renderer']}", "",
                  "| 条件 | モード | Frame avg (ms) | Frame p95 (ms) | CPU submit p95 (ms) | GPU p95 (ms) | draw calls | "
                  "active_rigs | active_particles | active_lights | duplicate_draws | "
                  "pose_cache_bytes | particle_pool_bytes | gpu_instance_bytes |",
                  "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in rows:
            a = r["result"]
            draw = a["draw_calls"]["total"]
            lines.append(
                f"| {r['condition']} | {r['mode']} | {_fmt(a['frame_ms']['avg'])} | {_fmt(a['frame_ms']['p95'])} | "
                f"{_fmt(a['cpu_submit_ms']['p95'])} | {_fmt(a['gpu_ms']['p95'])} | {draw} | "
                f"{a['active_rigs']:g} | {a['active_particles']:g} | {a['active_lights']:g} | "
                f"{a['duplicate_draws']:g} | {a['pose_cache_bytes']:g} | {a['particle_pool_bytes']:g} | "
                f"{a['estimated_memory']['gpu_instance_bytes']} |")
        lines.append("")
    (BENCH_DIR / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def benchmark(keys, scenes, scripts, args):
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for key in keys:
        for name, scene, script, modes, sweep in conditions(scenes, scripts):
            reports = {mode[0]: [] for mode in modes}
            # モードを交互に実行して温度・バックグラウンド負荷の偏りを抑える。
            for run in range(1, args.runs + 1):
                for mode in modes:
                    stem = BENCH_DIR / f"{key}_{name}_{mode[0]}_{run}"
                    reports[mode[0]].append(_measure(VIEWERS[key], scene, script, mode, sweep, args, stem))
            for mode in modes:
                runs = reports[mode[0]]
                results.append(dict(viewer=key, gpu_renderer=runs[0]["gpu_renderer"], condition=name,
                                    mode=mode[0], result=_aggregate(runs)))
            wall = ", ".join(f"{m[0]}={results[-len(modes) + i]['result']['wall_s']:.0f}s"
                             for i, m in enumerate(modes))
            print(f"{key} {name}: done (wall/run: {wall})", flush=True)
            _write_summary(args, results)  # 途中経過も保存しておく


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visuals", action="store_true")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--viewer", choices=("igpu", "dgpu", "both"), default="igpu")
    parser.add_argument("--warmup", type=int, default=120)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1200, help="1 回の計測の上限秒数")
    args = parser.parse_args()
    if not (args.visuals or args.bench):
        parser.error("specify --visuals or --bench")
    keys = tuple(VIEWERS) if args.viewer == "both" else (args.viewer,)
    for key in keys:
        if not VIEWERS[key].is_file():
            parser.error(f"viewer not built: {VIEWERS[key]}")
    scenes, scripts = build_scenes()
    if args.visuals:
        capture_visuals(VIEWERS[keys[0]], scenes, scripts)
    if args.bench:
        benchmark(keys, scenes, scripts, args)


if __name__ == "__main__":
    main()
