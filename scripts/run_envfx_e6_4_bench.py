"""E6-4 の複合天候を UHD 630 向け短時間ベンチで比較する。"""
import json
import sys
from pathlib import Path

import envfx_e5b0_scenes as scenes
import run_envfx_e5b0_bench as bench

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-4/bench-short"

STATES = {
    "field30_rain_fog": (scenes.FIELD_30, 14.5, 14.5,
        {"rain": 0.55, "fog": 0.25, "wind_speed": 4, "wind_yaw": 25}),
    "field60_snow_fog": (scenes.FIELD_60, 29.5, 29.5,
        {"snow": 0.75, "fog": 0.45, "wind_speed": 8, "wind_yaw": 25}),
}


def main():
    if OUT.exists() and any(OUT.iterdir()):
        raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    records = []
    for name, (source, x, z, initial) in STATES.items():
        scene = OUT / "scenes" / f"{name}.scene"
        scene.parent.mkdir(parents=True, exist_ok=True)
        scene.write_bytes(source.read_bytes())
        config = {"schema_version": 1, "environment": "outdoor", "initial": initial}
        Path(f"{scene}.weather.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for state, extra in (("on", ()), ("off", ("--weather-off",))):
            tag = f"{name}_{state}"
            result, rows = bench.run_viewer(
                scene, 23 if name.startswith("field30") else 46, (x, 0.7, z), tag, OUT,
                envfx=1, frames=180, warmup=30, timeout=180, segment=180,
                mode=bench.PLAY, extra=("--haze", "--dof", "2", *extra))
            record = {
                "case": name, "state": state, "weather_off_arg": state == "off",
                "frames": result.get("bench_config", {}).get("measured_frames"),
                "gpu_renderer": result.get("gpu_renderer"), "gpu_vendor": result.get("gpu_vendor"),
                "refresh_hz": result.get("gl_info", {}).get("refresh_hz"),
                "resolution": result.get("resolution"), "vsync": result.get("vsync"),
                "gpu_ms_p95": result.get("gpu_ms", {}).get("p95"),
                "frame_ms_p95": result.get("frame_ms", {}).get("p95"),
                "cpu_submit_ms_p95": result.get("cpu_submit_ms", {}).get("p95"),
                "pass_ms_p95": {key: value.get("p95") for key, value in result.items()
                                if key.startswith("pass_") and key.endswith("_ms")
                                and isinstance(value, dict)},
                "draw_calls": result.get("draw_calls"), "trace_columns": list(rows[0]) if rows else [],
            }
            records.append(record)
            print(tag, "GPU p95", record["gpu_ms_p95"], "frame p95", record["frame_ms_p95"], flush=True)
    pairs = {}
    for record in records:
        pairs.setdefault(record["case"], {})[record["state"]] = record
    for pair in pairs.values():
        on, off = pair.get("on"), pair.get("off")
        if on and off:
            on["gpu_ms_p95_delta_on_minus_off"] = round(on["gpu_ms_p95"] - off["gpu_ms_p95"], 6)
            on["frame_ms_p95_delta_on_minus_off"] = round(on["frame_ms_p95"] - off["frame_ms_p95"], 6)
    (OUT / "summary.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
