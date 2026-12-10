"""E6-1短時間ベンチのJSONを、同じ画角の雨ON/OFF差に集計する。"""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "outputs/envfx/e6/e6-1/bench-short"
results = []
for size in ("30x30", "60x60"):
    for view in ("near", "standard", "far"):
        pair = {}
        for weather in ("on", "off"):
            tag = f"{size}_{view}_{weather}"
            raw = json.loads((root / f"{tag}.json").read_text(encoding="utf-8"))
            pair[weather] = {
                "gpu_p95_ms": raw["gpu_ms"]["p95"],
                "frame_p95_ms": raw["frame_ms"]["p95"],
                "cpu_submit_p95_ms": raw["cpu_submit_ms"]["p95"],
                "cpu_main_p95_ms": raw["cpu_main_ms"]["p95"],
                "cpu_collect_p95_ms": raw["cpu_collect_ms"]["p95"],
                "draw_calls": raw["draw_calls"]["total"],
                "weather_particle_draw_calls": raw["draw_calls"]["envfx_particles"],
                "active_particles": raw["active_particles"],
                "active_spray_particles": raw["active_spray_particles"],
                "pass_p95_ms": {key.removeprefix("pass_").removesuffix("_ms"): val["p95"]
                                for key, val in raw.items() if key.startswith("pass_") and key.endswith("_ms") and isinstance(val, dict)},
                "refresh_hz": raw["gl_info"]["refresh_hz"],
                "gpu_renderer": raw["gpu_renderer"],
                "measured_frames": raw["bench_config"]["measured_frames"],
            }
        results.append({"size": size, "view": view, "on": pair["on"], "off": pair["off"],
                        "delta_on_minus_off": {key: pair["on"][key] - pair["off"][key]
                            for key in ("gpu_p95_ms", "frame_p95_ms", "cpu_submit_p95_ms", "cpu_main_p95_ms", "cpu_collect_p95_ms")}})
(root / "summary_pairs.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
for row in results:
    delta = row["delta_on_minus_off"]
    print(row["size"], row["view"], "GPU p95 Δ", round(delta["gpu_p95_ms"], 3),
          "frame p95 Δ", round(delta["frame_p95_ms"], 3), "active spray",
          row["on"]["active_spray_particles"], "/", row["off"]["active_spray_particles"])
