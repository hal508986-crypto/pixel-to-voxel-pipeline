"""既存の EnvFX 計測基盤で30×30/60×60の雨ON/OFF短時間ペアを測る。"""
import json
import sys
from pathlib import Path

import envfx_bench_stats as stats
import envfx_e5b0_scenes as scenes
import run_envfx_e5b0_bench as bench

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-1/bench-short"
SCENE_DIR = OUT / "scenes"
RAIN = {"schema_version": 1, "environment": "outdoor", "initial": {"rain": 0.72}}

def write_scene(name, source):
    target = SCENE_DIR / f"{name}.scene"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    Path(str(target) + ".weather.json").write_text(json.dumps(RAIN), encoding="utf-8")
    return target

def main():
    if OUT.exists() and any(OUT.iterdir()):
        raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    field30 = write_scene("field30_rain", scenes.FIELD_30)
    field60 = write_scene("field60_rain", scenes.FIELD_60)
    cases = [("30x30", field30, "field30", 14.5, 14.5), ("60x60", field60, "field60", 29.5, 29.5)]
    results = []
    for size, scene, case, cx, cz in cases:
        for view, ortho in (("near", 7), ("standard", 16), ("far", 23)):
            target = (cx, 0.7, cz)
            for weather, extra in (("on", ()), ("off", ("--weather-off",))):
                tag = f"{size}_{view}_{weather}"
                path = OUT / tag
                result, rows = bench.run_viewer(
                    scene, ortho, target, tag, OUT, envfx=1, passes=1,
                    inflight=3, frames=300, warmup=60, timeout=180,
                    extra=extra, mode=("--bench-mode", "full_fx"), segment=300, fps=0)
                bench.save_metadata(result)
                passes = {key: value.get("p95") for key, value in result.items()
                          if key.startswith("pass_") and key.endswith("_ms") and isinstance(value, dict)}
                entry = {
                    "case": size, "view": view, "ortho": ortho, "target": target,
                    "weather": weather, "frames": result.get("bench_config", {}).get("frames"),
                    "draw_calls": result.get("draw_calls"),
                    "gpu_ms_p95": result.get("gpu_ms", {}).get("p95"),
                    "frame_ms_p95": result.get("frame_ms", {}).get("p95"),
                    "cpu_submit_ms_p95": result.get("cpu_submit_ms", {}).get("p95"),
                    "cpu_main_ms_p95": result.get("cpu_main_ms", {}).get("p95"),
                    "cpu_collect_ms_p95": result.get("cpu_collect_ms", {}).get("p95"),
                    "active_particles": result.get("active_particles"),
                    "active_spray_particles": result.get("active_spray_particles"),
                    "draw_call_total": result.get("draw_calls", {}).get("total"),
                    "draw_call_weather_particles": result.get("draw_calls", {}).get("envfx_particles"),
                    "pass_ms_p95": passes,
                    "json": f"{tag}.json", "csv": f"{tag}.csv",
                }
                # トレースから利用可能な実列のp95も明記し、旧JSONの列名差を補う。
                entry["trace_columns"] = list(rows[0].keys()) if rows else []
                entry["weather_off_arg"] = weather == "off"
                results.append(entry)
                (OUT / "summary.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                print(tag, "GPU p95", entry["gpu_ms_p95"], "frame p95", entry["frame_ms_p95"], flush=True)

if __name__ == "__main__":
    sys.exit(main())
