"""E3（マグマ）の固定シーン生成・比較画像撮影・実機ベンチ。

生成物はすべて outputs/envfx/ 配下（.gitignore 対象）に出力する。元の洞窟シーンや GLB は変更しない。
  --visuals : outputs/envfx/e3_visuals/ に OFF/ON・品質比較・シーム・洞窟橋・輪郭・5 秒連番
  --bench   : outputs/envfx/e3_bench/summary.{json,md}
"""

import argparse
import json
from statistics import median
import time as clock

import run_envfx_e0_e1_bench as e1
from build_envfx_fixtures import FIXTURE_DIR, build_fixtures
from envfx_schema import ROOT

OUTPUT = ROOT / "outputs/envfx"
SCENE_DIR = OUTPUT / "scenes"
VISUAL_DIR = OUTPUT / "e3_visuals"
BENCH_DIR = OUTPUT / "e3_bench"
VIEWERS = e1.VIEWERS
CAVE = e1.CAVE
MAGMA = FIXTURE_DIR / "envfx_magma_tile.glb"
LAVA_ASSET = "cave_lava_chasm.glb"
BRIDGE_ASSET = "cave_bridge_stone.glb"
COUNTS = (1, 100, 900, 3600)
ORTHO = {1: 3, 100: 13, 900: 36, 3600: 72}
SEAM_TARGET = "-0.5,-0.125,-0.5"  # 負座標 (-0.5,-0.5) を跨ぐ 2×2 の中心
BRIDGE_TARGET = "42,1,30"  # 溶岩帯を渡る石橋（x41-43, z29-31）
QUALITIES = ("low", "medium", "high")


def _asset():
    if not MAGMA.is_file():
        build_fixtures()
    return MAGMA.relative_to(ROOT).as_posix()


def _write(name, text):
    SCENE_DIR.mkdir(parents=True, exist_ok=True)
    path = SCENE_DIR / name
    path.write_text(text, encoding="utf-8")
    return path


def _field(asset, width):
    """width×width を原点中心に敷き詰め、90° 回転を混在させる（同一資産 1 つを共有）。"""
    origin = width // 2
    rows = []
    for z in range(width):
        for x in range(width):
            yaw = 90 * ((x * 7 + z * 3) % 4)
            rows.append(f"{asset} {x - origin} 0 {z - origin} {yaw} 1 0\n")
    return "".join(rows)


def build_scenes():
    asset = _asset()
    scenes = {}
    # 2×2 を (-0.5,-0.5) 中心に置き、4 タイルへ 0/90/180/270° を 1 つずつ割り当てる。
    cells = ((-1, -1, 0), (0, -1, 90), (-1, 0, 180), (0, 0, 270))
    scenes["magma_seam_2x2"] = _write("magma_seam_2x2.scene", "".join(
        f"{asset} {x} 0 {z} {yaw} 1 0\n" for x, z, yaw in cells))
    for count in COUNTS:
        width = round(count ** 0.5)
        scenes[f"magma_{count}"] = _write(f"magma_{count}.scene", _field(asset, width))
    if CAVE.is_file():
        rows, replaced = [], 0
        for line in CAVE.read_text(encoding="utf-8").splitlines(keepends=True):
            parts = line.split(maxsplit=1)
            if parts and not line.startswith("#") and parts[0].endswith("/" + LAVA_ASSET):
                line = asset + " " + parts[1]
                replaced += 1
            elif parts and parts[0].endswith("/" + BRIDGE_ASSET):
                # --scene-outline は選択済みのインスタンスだけを輪郭マスクに描く。
                columns = line.split()
                columns[6] = "1"
                line = " ".join(columns) + "\n"
            rows.append(line)
        if replaced != 78:
            raise RuntimeError(f"expected 78 {LAVA_ASSET} rows, replaced {replaced}")
        scenes["cave_60x60_magma"] = _write("cave_60x60_magma.scene", "".join(rows))
    return scenes


# ---------------------------------------------------------------- visuals

def _shot(viewer, scene, name, *, enabled=True, ortho, target=None, outline=False, quality=None,
          cave=False, pitch=None, yaw=None, time=e1.FIXED_TIME):
    args = ["--ortho", ortho]
    if target:
        args += ["--cam-target", target]
    if pitch is not None:
        args += ["--cam-pitch", pitch]
    if yaw is not None:
        args += ["--cam-yaw", yaw]
    if quality:
        args += ["--envfx-quality", quality]
    if outline:
        args.extend(("--scene-outline", "--outline-mode", "legacy"))
    dst = VISUAL_DIR / f"{name}.png"
    e1.run_viewer(viewer, scene, enabled, *args, "--out", dst, time=time, cave=cave)
    if not dst.is_file():
        raise RuntimeError(f"viewer did not write {dst}")


def _pair(viewer, scene, name, **kw):
    for enabled in (False, True):
        _shot(viewer, scene, f"{name}_{'on' if enabled else 'off'}", enabled=enabled, **kw)


def _sequence(viewer, scene, name, **opts):
    directory = VISUAL_DIR / name
    directory.mkdir(parents=True, exist_ok=True)
    args = ["--ortho", opts["ortho"], "--cam-target", opts["target"],
            "--capture-seq", 40, "--capture-fps", 8, "--capture-start", 0.0, "--out-dir", directory]
    if opts.get("outline"):
        args.extend(("--scene-outline", "--outline-mode", "legacy"))
    e1.run_viewer(viewer, scene, True, *args, time=-1, cave=opts.get("cave", False), timeout=300)
    count = len(list(directory.glob("*.png")))
    if count != 40:
        raise RuntimeError(f"{name}: expected 40 frames, got {count}")


def capture_visuals(viewer, scenes):
    VISUAL_DIR.mkdir(parents=True, exist_ok=True)
    seam = scenes["magma_seam_2x2"]
    _pair(viewer, seam, "magma_seam_2x2_top", ortho=2.5, target=SEAM_TARGET, pitch=90, yaw=0)
    _pair(viewer, seam, "magma_seam_2x2_quarter", ortho=2.5, target=SEAM_TARGET)
    _shot(viewer, scenes["magma_100"], "magma_palette_top", ortho=8.5, target=SEAM_TARGET,
          pitch=90, yaw=0, cave=True)
    for quality in QUALITIES:
        _shot(viewer, seam, f"magma_quality_{quality}", ortho=2.5, target=SEAM_TARGET, quality=quality)
    for count in (100, 900):
        _pair(viewer, scenes[f"magma_{count}"], f"magma_{count}_quarter", ortho=ORTHO[count])
    if "cave_60x60_magma" in scenes:
        cave = scenes["cave_60x60_magma"]
        _pair(viewer, cave, "cave_magma_bridge_close", ortho=6, target=BRIDGE_TARGET, cave=True)
        _pair(viewer, cave, "cave_magma_bridge_far", ortho=20, target=BRIDGE_TARGET, cave=True)
        _pair(viewer, cave, "cave_magma_bridge_outline", ortho=6, target=BRIDGE_TARGET, cave=True,
              outline=True)
        _sequence(viewer, cave, "seq_5s_cave", ortho=6, target=BRIDGE_TARGET, cave=True)
    _sequence(viewer, seam, "seq_5s", ortho=2.5, target=SEAM_TARGET)
    print(f"visuals: {len(list(VISUAL_DIR.rglob('*.png')))} PNG in {VISUAL_DIR}")


# ---------------------------------------------------------------- bench

OFF = ("off", False, None)
ON = {q: (f"on_{q}", True, q) for q in QUALITIES}


ALL_MODES = (OFF, *ON.values())
# 条件名 → (シーン名, 追加 CLI 引数, 洞窟ムード)。near/far は実測の draw_calls から判定する
# （envfx_static > 0 かつ magma_far_static == 0 → near、magma_far_static > 0 → far）。
CONDITION_SPECS = {
    "magma_1": ("magma_1", ("--ortho", ORTHO[1]), False),
    "magma_100": ("magma_100", ("--ortho", ORTHO[100]), False),
    # near 経路の最悪ケース: 10×10 を寄って全画面を溶岩で埋める（100% 画面占有）。
    "magma_100_full": ("magma_100", ("--ortho", 3), False),
    "magma_900": ("magma_900", ("--ortho", ORTHO[900]), False),
    "magma_3600": ("magma_3600", ("--ortho", ORTHO[3600]), False),
    # 既定カメラの洞窟遠景（far 経路）。
    "cave_60x60_magma": ("cave_60x60_magma", (), True),
    # 実プレイ寄りカメラ bridge_close（near 経路）。
    "cave_60x60_magma_close": ("cave_60x60_magma", ("--ortho", 6, "--cam-target", BRIDGE_TARGET), True),
}


def conditions(scenes):
    rows = [("magma_1", (OFF, ON["medium"])), ("magma_100", ALL_MODES), ("magma_100_full", ALL_MODES),
            ("magma_900", ALL_MODES), ("magma_3600", (OFF, ON["medium"]))]
    if "cave_60x60_magma" in scenes:
        rows += [("cave_60x60_magma", ALL_MODES), ("cave_60x60_magma_close", ALL_MODES)]
    return rows


def _path(draw_calls, mode):
    if mode == "off":
        return "—"
    if draw_calls["magma_far_static"] > 0:
        return "far"
    return "near" if draw_calls["envfx_static"] > 0 else "—"


def _measure(viewer, scene, name, mode, args, stem):
    _, enabled, quality = mode
    options = ["--envfx-bench", "--bench-mode", "persistent", "--bench-warmup", args.warmup,
               "--bench-frames", args.frames, "--bench-vsync", 0, "--bench-json", stem.with_suffix(".json"),
               "--bench-csv", stem.with_suffix(".csv")]
    options += list(CONDITION_SPECS[name][1])
    if quality:
        options += ["--envfx-quality", quality]
    started = clock.monotonic()
    result = e1.run_viewer(viewer, scene, enabled, *options, cave=CONDITION_SPECS[name][2],
                           timeout=args.timeout)
    report = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    if report["frame_ms"]["samples"] != args.frames:
        raise RuntimeError(f"incomplete benchmark: {stem}")
    if result.stderr:
        stem.with_suffix(".log").write_bytes(result.stderr)
    report["wall_s"] = clock.monotonic() - started
    return report


def _fmt(value, spec=".2f"):
    return "—" if value is None else format(value, spec)


def _vram(memory):
    return (memory["gpu_mesh_bytes"] + memory["gpu_texture_bytes"] + memory["gpu_instance_bytes"]) / 2**20


def _write_summary(args, results):
    summary = dict(warmup=args.warmup, frames=args.frames, runs=args.runs, results=results)
    (BENCH_DIR / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = ["# E3 マグマ 実機ベンチ", "",
             f"ウォームアップ {args.warmup}、計測 {args.frames} フレーム × {args.runs} 回（VSync 0、各値は中央値）。",
             "GPU p95 Δ は同一条件の `off` との差。GPU 回収率は GPU タイマ回収サンプル比（OFF → ON）。"
             "共有 VRAM はメッシュ＋テクスチャ＋インスタンス推定（MiB、1 資産共有）。"
             "経路は実測 draw_calls から判定（near=`envfx_static>0` かつ `magma_far_static==0`、far=`magma_far_static>0`）。"
             "iGPU は GPU 律速でドライバのフレームキューが滞留し Frame p95 が跳ねることがあるため "
             "Frame avg と GPU p95 を併記する。", ""]
    for viewer in dict.fromkeys(r["viewer"] for r in results):
        rows = [r for r in results if r["viewer"] == viewer]
        lines += [f"## {viewer}: {rows[0]['gpu_renderer']}", "",
                  "| 条件 | モード | 経路 | Frame avg (ms) | Frame p95 (ms) | CPU submit p95 (ms) | GPU p95 (ms) | "
                  "GPU p95 Δ (ms) | GPU 回収率 | FX draw calls | draw calls 計 | 共有 VRAM (MiB) |",
                  "|---|---|:-:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in rows:
            a = r["result"]
            off = next(x for x in rows if x["condition"] == r["condition"] and x["mode"] == "off")["result"]
            gpu, gpu_off = a["gpu_ms"]["p95"], off["gpu_ms"]["p95"]
            delta = "—" if r["mode"] == "off" or gpu is None or gpu_off is None else f"{gpu - gpu_off:+.2f}"
            lines.append(
                f"| {r['condition']} | {r['mode']} | {_path(a['draw_calls'], r['mode'])} | {_fmt(a['frame_ms']['avg'])} | {_fmt(a['frame_ms']['p95'])} | "
                f"{_fmt(a['cpu_submit_ms']['p95'])} | {_fmt(gpu)} | {delta} | "
                f"{off['gpu_sample_ratio']:.0%} → {a['gpu_sample_ratio']:.0%} | "
                f"{a['draw_calls']['envfx_static']} | {a['draw_calls']['total']} | "
                f"{_fmt(_vram(a['estimated_memory']), '.1f')} |")
        lines.append("")
    (BENCH_DIR / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def benchmark(keys, scenes, args):
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for key in keys:
        for name, modes in conditions(scenes):
            reports = {mode[0]: [] for mode in modes}
            # モードを交互に実行して温度・バックグラウンド負荷の偏りを抑える。
            for run in range(1, args.runs + 1):
                for mode in modes:
                    stem = BENCH_DIR / f"{key}_{name}_{mode[0]}_{run}"
                    scene = scenes[CONDITION_SPECS[name][0]]
                    reports[mode[0]].append(_measure(VIEWERS[key], scene, name, mode, args, stem))
            for mode in modes:
                runs = reports[mode[0]]
                agg = e1._aggregate(runs)
                agg["wall_s"] = median(r["wall_s"] for r in runs)
                results.append(dict(viewer=key, gpu_renderer=runs[0]["gpu_renderer"], condition=name,
                                    mode=mode[0], result=agg))
            print(f"{key} {name}: done", flush=True)
            _write_summary(args, results)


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
    scenes = build_scenes()
    if args.visuals:
        capture_visuals(VIEWERS[keys[0]], scenes)
    if args.bench:
        benchmark(keys, scenes, args)


if __name__ == "__main__":
    main()
