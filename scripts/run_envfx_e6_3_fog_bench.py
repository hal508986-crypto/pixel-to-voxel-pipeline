"""既存 EnvFX ベンチで30x30/60x60の霧単独ON/OFFを短時間計測する。"""
import json
import sys
from pathlib import Path

import envfx_e5b0_scenes as scenes
import run_envfx_e5b0_bench as bench

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-3/bench-fog"
FOG = {"schema_version": 1, "environment": "outdoor", "initial": {"fog": 0.55, "wind_speed": 0, "wind_yaw": 0},
       "fog_layer": {"reference_visibility_m": 42, "height_min_m": 0.15, "height_max_m": 2.4,
                     "base_height_m": 0, "color": [0.60, 0.70, 0.76]}}


def copy_scene(name, source):
    target = OUT / "scenes" / f"{name}.scene"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    Path(f"{target}.weather.json").write_text(json.dumps(FOG, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def main():
    if OUT.exists() and any(OUT.iterdir()):
        raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    cases = [
        ("30x30", copy_scene("field30_fog", scenes.FIELD_30), 14.5, 14.5),
        ("60x60", copy_scene("field60_fog", scenes.FIELD_60), 29.5, 29.5),
    ]
    result_rows = []
    for size, scene, x, z in cases:
        for view, ortho in (("near", 7), ("standard", 16), ("far", 23)):
            for state, extra in (("on", ()), ("off", ("--weather-off",))):
                tag = f"{size}_{view}_{state}"
                result, rows = bench.run_viewer(
                    scene, ortho, (x, 0.7, z), tag, OUT, envfx=1,
                    frames=180, warmup=30, timeout=180, segment=180,
                    mode=(), extra=("--haze", "--dof", "0", "--wind-speed", "0", "--wind-yaw", "0", *extra))
                pass_p95 = {key: value.get("p95") for key, value in result.items()
                            if key.startswith("pass_") and key.endswith("_ms") and isinstance(value, dict)}
                record = {
                    "case": size, "view": view, "ortho": ortho, "state": state,
                    "frames": result.get("bench_config", {}).get("measured_frames"),
                    "gpu_vendor": result.get("gpu_vendor"), "gpu_renderer": result.get("gpu_renderer"),
                    "gl_version": result.get("gl_version"), "glsl_version": result.get("gl_info", {}).get("glsl_version"),
                    "refresh_hz": result.get("gl_info", {}).get("refresh_hz"),
                    "resolution": result.get("resolution"), "gpu_ms_p95": result.get("gpu_ms", {}).get("p95"),
                    "frame_ms_p95": result.get("frame_ms", {}).get("p95"),
                    "cpu_submit_ms_p95": result.get("cpu_submit_ms", {}).get("p95"),
                    "cpu_main_ms_p95": result.get("cpu_main_ms", {}).get("p95"),
                    "cpu_collect_ms_p95": result.get("cpu_collect_ms", {}).get("p95"),
                    "draw_calls": result.get("draw_calls"), "pass_ms_p95": pass_p95,
                    "weather_off_arg": state == "off", "json": f"{tag}.json", "csv": f"{tag}.csv",
                    "trace_columns": list(rows[0].keys()) if rows else [],
                }
                result_rows.append(record)
                print(tag, "GPU p95", record["gpu_ms_p95"], "post p95", pass_p95.get("pass_post_ms"),
                      "frame p95", record["frame_ms_p95"], flush=True)

    by_case = {(row["case"], row["view"], row["state"]): row for row in result_rows}
    for row in result_rows:
        counterpart = by_case.get((row["case"], row["view"], "off"))
        if row["state"] == "on" and counterpart:
            row["fog_post_p95_delta_ms"] = round(
                row["pass_ms_p95"].get("pass_post_ms", 0) - counterpart["pass_ms_p95"].get("pass_post_ms", 0), 6)
    (OUT / "summary.json").write_text(json.dumps(result_rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
