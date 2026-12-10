"""UHD 630で雪OFF/ONを短時間比較する。"""
import json
import sys
from pathlib import Path

import envfx_e5b0_scenes as scenes
import run_envfx_e5b0_bench as bench

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-2/bench-short"
SCENE_DIR = OUT / "scenes"
SNOW = {"schema_version": 1, "environment": "outdoor", "initial": {"snow": 0.65, "wind_speed": 4, "wind_yaw": 25}}

def write_scene(name, source):
    target = SCENE_DIR / f"{name}.scene"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    Path(str(target) + ".weather.json").write_text(json.dumps(SNOW), encoding="utf-8")
    return target

def main():
    if OUT.exists() and any(OUT.iterdir()):
        raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    field30 = write_scene("field30_snow", scenes.FIELD_30)
    field60 = write_scene("field60_snow", scenes.FIELD_60)
    cases = [("30x30", field30, 14.5, 14.5), ("60x60", field60, 29.5, 29.5)]
    results = []
    for size, scene, cx, cz in cases:
        for view, ortho in (("near", 7), ("standard", 16), ("far", 23)):
            target = (cx, 0.7, cz)
            for weather, extra in (("on", ()), ("off", ("--weather-off",))):
                tag = f"{size}_{view}_{weather}"
                result, rows = bench.run_viewer(
                    scene, ortho, target, tag, OUT, envfx=1, passes=1,
                    inflight=3, frames=180, warmup=30, timeout=180,
                    extra=extra, mode=("--bench-mode", "full_fx"), segment=180, fps=0)
                bench.save_metadata(result)
                pass_stats = {key: value.get("p95") for key, value in result.items()
                              if key.startswith("pass_") and key.endswith("_ms") and isinstance(value, dict)}
                results.append({
                    "case": size, "view": view, "ortho": ortho,
                    "weather": weather, "frames": result.get("bench_config", {}).get("frames"),
                    "gpu": result.get("gpu_renderer"),
                    "draw_calls": result.get("draw_calls"),
                    "gpu_ms_p95": result.get("gpu_ms", {}).get("p95"),
                    "frame_ms_p95": result.get("frame_ms", {}).get("p95"),
                    "cpu_submit_ms_p95": result.get("cpu_submit_ms", {}).get("p95"),
                    "cpu_main_ms_p95": result.get("cpu_main_ms", {}).get("p95"),
                    "cpu_collect_ms_p95": result.get("cpu_collect_ms", {}).get("p95"),
                    "particle_counter": result.get("active_particles"),
                    "particle_draw_calls": result.get("draw_calls", {}).get("envfx_particles"),
                    "pass_ms_p95": pass_stats,
                    "trace_columns": list(rows[0].keys()) if rows else [],
                    "weather_off_arg": weather == "off",
                    "json": f"{tag}.json", "csv": f"{tag}.csv",
                })
                (OUT / "summary.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                entry = results[-1]
                print(tag, "GPU p95", entry["gpu_ms_p95"], "frame p95", entry["frame_ms_p95"], flush=True)

if __name__ == "__main__":
    sys.exit(main())
