"""E7-2の地表薄氷を既存港町シーンで原寸撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCENE = ROOT / "outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e7/e7-ground-ice"
WIDTH, HEIGHT = 1280, 720
FRAMES = 32
CAPTURE_FPS = 0.4
GIF_FPS = 1000 / 310
CAMERA = ["--cam-target", "11,0.35,9", "--cam-yaw", "45", "--cam-pitch", "35.264", "--ortho", "12"]

if OUT.exists():
    raise SystemExit(f"出力先が既にあります。既存素材を保護するため停止します: {OUT}")
if not SOURCE_SCENE.exists() or not VIEWER.exists():
    raise SystemExit("E6 港町シーンまたはviewer/build/quarter_viewer.exeがありません")

OUT.mkdir(parents=True)
scene_dir = OUT / "scenes"
scene_dir.mkdir()
scene = scene_dir / "harbor_town_v3_ground_ice.scene"
shutil.copy2(SOURCE_SCENE, scene)
weather = {
    "schema_version": 1,
    "environment": "outdoor",
    "initial": {"rain": 1.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0,
                "temperature_c": 4.0},
    "transitions": [
        {"time": 3.0, "duration": 3.0,
         "target": {"rain": 1.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0,
                    "temperature_c": -8.0}},
        {"time": 28.0, "duration": 0.0,
         "target": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0,
                    "temperature_c": -8.0}},
        {"time": 40.0, "duration": 12.0,
         "target": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0,
                    "temperature_c": 4.0}},
    ],
    "ground_wetness": True,
    "ground_snow": True,
    "ground_ice": True,
    "shelters": [
        {"min": [2.2, 0.7, 3.4], "max": [5.8, 3.9, 6.6]},
        {"min": [6.4, 0.7, 4.5], "max": [8.7, 3.3, 6.6]},
        {"min": [16.2, 0.7, 3.4], "max": [19.8, 3.9, 6.6]},
        {"min": [5.4, 0.0, 9.1], "max": [8.6, 2.5, 11.9]},
        {"min": [1.2, 0.0, 11.3], "max": [7.8, 2.4, 13.7]},
    ],
    "grounds": [{"min_x": 0.0, "max_x": 22.5, "min_z": 0.0, "max_z": 13.5, "y": 0.0}],
    "waters": [{"min_x": 0.0, "max_x": 22.5, "min_z": 13.0, "max_z": 18.0, "y": -0.3}],
}
Path(f"{scene}.weather.json").write_text(json.dumps(weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

ice_off_scene = scene_dir / "harbor_town_v3_ground_ice_off.scene"
shutil.copy2(scene, ice_off_scene)
ice_off_weather = dict(weather)
ice_off_weather.pop("ground_ice")
Path(f"{ice_off_scene}.weather.json").write_text(
    json.dumps(ice_off_weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def capture(path: Path, source: Path = scene, time_value: float = 0.0,
            envfx_enabled: bool = True, weather_off: bool = False) -> None:
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(source), "--envfx",
               "1" if envfx_enabled else "0", "--no-hud", *CAMERA, "--envfx-time", str(time_value),
               "--out", str(path)]
    if weather_off:
        command.insert(-2, "--weather-off")
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.STDOUT, timeout=120)
    with Image.open(path) as image:
        if image.size != (WIDTH, HEIGHT):
            raise SystemExit(f"{path.name} の撮影解像度が異なります: {image.size}")


stills = (("wet_stone_before_freezing.png", 4.0), ("ice_spreading.png", 22.0),
          ("ice_residual_after_rain.png", 38.0), ("ice_melting.png", 70.0))
for name, time_value in stills:
    capture(OUT / name, time_value=time_value)

capture(OUT / "ice_disabled_comparison.png", ice_off_scene, 22.0)
capture(OUT / "weather_off_ice_on.png", scene, 22.0, weather_off=True)
capture(OUT / "weather_off_ice_disabled.png", ice_off_scene, 22.0, weather_off=True)
capture(OUT / "envfx_off_ice_on.png", scene, 22.0, envfx_enabled=False)
capture(OUT / "envfx_off_ice_disabled.png", ice_off_scene, 22.0, envfx_enabled=False)


def compare(label: str, first: Path, second: Path, expect_difference: bool) -> dict:
    with Image.open(first).convert("RGB") as image_a, Image.open(second).convert("RGB") as image_b:
        delta = ImageChops.difference(image_a, image_b)
        changed = sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())
        max_diff = max(delta.getextrema()[channel][1] for channel in range(3))
    if (changed > 0) != expect_difference:
        raise SystemExit(f"{label} の画像比較が期待と異なります: {changed} changed pixels")
    return {"changed_pixels": changed, "max_rgb_diff": max_diff,
            "first": str(first), "second": str(second)}


comparison = {
    "ice_opt_in": compare("ice_opt_in", OUT / "ice_spreading.png", OUT / "ice_disabled_comparison.png", True),
    "weather_off": compare("weather_off", OUT / "weather_off_ice_on.png",
                            OUT / "weather_off_ice_disabled.png", False),
    "envfx_off": compare("envfx_off", OUT / "envfx_off_ice_on.png",
                          OUT / "envfx_off_ice_disabled.png", False),
}
with Image.open(OUT / "ice_spreading.png").convert("RGB") as ice_image, \
        Image.open(OUT / "ice_disabled_comparison.png").convert("RGB") as no_ice_image:
    spatial_regions = {}
    for label, box in (
        ("water_interior", (0, 520, 430, 720)),
        ("roof", (990, 260, 1170, 400)),
        ("open_road", (430, 480, 720, 630)),
    ):
        delta = ImageChops.difference(ice_image.crop(box), no_ice_image.crop(box))
        changed = sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())
        max_diff = max(delta.getextrema()[channel][1] for channel in range(3))
        spatial_regions[label] = {"box_xyxy": list(box), "changed_pixels": changed, "max_rgb_diff": max_diff}
if spatial_regions["water_interior"]["changed_pixels"] != 0 or spatial_regions["roof"]["changed_pixels"] != 0:
    raise SystemExit("水面内側または屋根で薄氷ON/OFF差が発生しました")
if spatial_regions["open_road"]["changed_pixels"] == 0:
    raise SystemExit("露天道路ROIで薄氷差がありません")
comparison["spatial_regions"] = spatial_regions
(OUT / "ground_ice_rgb_diff.json").write_text(
    json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

frames_dir = OUT / "frames"
frames_dir.mkdir()
capture_command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
                   *CAMERA, "--capture-seq", str(FRAMES), "--capture-fps", str(CAPTURE_FPS),
                   "--capture-start", "0", "--out-dir", str(frames_dir), "--out", str(OUT / "sequence.png")]
with (OUT / "capture.log").open("w", encoding="utf-8") as log:
    subprocess.run(capture_command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=600)

gif_frames = []
for index in range(FRAMES):
    frame_path = frames_dir / f"frame_{index:06}.png"
    with Image.open(frame_path) as frame:
        if frame.size != (WIDTH, HEIGHT):
            raise SystemExit(f"連番PNGの撮影解像度が異なります: {frame_path.name} {frame.size}")
        gif_frames.append(frame.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT))
gif_path = OUT / "ground_ice_freezing_residual_melting_10s.gif"
duration_ms = round(1000 / GIF_FPS)
gif_frames[0].save(gif_path, save_all=True, append_images=gif_frames[1:], duration=duration_ms,
                   loop=0, optimize=True, disposal=2)


def run_short_benchmark(label: str, source: Path) -> dict:
    json_path = OUT / f"bench_{label}.json"
    log_path = OUT / f"bench_{label}.log"
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(source), "--envfx", "1", "--no-hud",
               "--envfx-time", "22", "--envfx-bench", "--bench-vsync", "0", "--bench-warmup", "30",
               "--bench-frames", "120", "--bench-finish", "--bench-mode", "persistent", "--bench-json", str(json_path)]
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    return json.loads(json_path.read_text(encoding="utf-8"))


benchmarks = {
    "ice_on": run_short_benchmark("ice_on", scene),
    "ice_off": run_short_benchmark("ice_off", ice_off_scene),
}
benchmark_report = {
    "conditions": {"gpu": benchmarks["ice_on"].get("gpu_renderer"), "resolution": [WIDTH, HEIGHT],
                   "quality": "medium", "vsync": False, "warmup_frames": 30,
                   "measured_frames": 120, "finish": True, "time_seconds": 22, "seed": 1337},
    "ice_on": {"gpu_avg_ms": benchmarks["ice_on"]["gpu_ms"]["avg"],
               "gpu_p95_ms": benchmarks["ice_on"]["gpu_ms"]["p95"],
               "frame_p95_ms": benchmarks["ice_on"]["frame_ms"]["p95"]},
    "ice_off": {"gpu_avg_ms": benchmarks["ice_off"]["gpu_ms"]["avg"],
                "gpu_p95_ms": benchmarks["ice_off"]["gpu_ms"]["p95"],
                "frame_p95_ms": benchmarks["ice_off"]["frame_ms"]["p95"]},
    "limitation": "短い単発比較。統計的有意性や長時間性能は主張しない。",
    "files": ["bench_ice_on.json", "bench_ice_off.json", "bench_ice_on.log", "bench_ice_off.log"],
}

report = {
    "scene": str(scene), "resolution": [WIDTH, HEIGHT],
    "gif": {"path": str(gif_path), "resolution": [WIDTH, HEIGHT], "frames": FRAMES,
            "fps": GIF_FPS, "duration_seconds": FRAMES / GIF_FPS, "size_bytes": gif_path.stat().st_size},
    "conditions": {"scene_source": str(SOURCE_SCENE), "camera_target": [11, 0.35, 9],
                   "camera_yaw": 45, "camera_pitch": 35.264, "orthographic_span": 12,
                   "scene_seed": 1337, "ground_wetness": True, "ground_snow": True,
                   "ground_ice": True, "initial_temperature_c": 4,
                   "temperature_c": "-8 C at 3s, returns gradually to +4 C from 40s to 52s",
                   "rain": "1.0 through 28s, then 0", "freeze_response_seconds": 18,
                   "melt_response_seconds": 12, "freeze_model": "wetness multiplied by clamp(-temperature_c / 8, 0, 1)"},
    "capture_timeline": {"frames": FRAMES, "sample_interval_seconds": 1 / CAPTURE_FPS,
                         "simulated_end_seconds": (FRAMES - 1) / CAPTURE_FPS,
                         "gif_duration_seconds": FRAMES / GIF_FPS,
                         "stills": {name: time_value for name, time_value in stills}},
    "comparisons": comparison,
    "spatial_regions": spatial_regions,
    "short_benchmark": benchmark_report,
    "limitations": ["水面は意図的に凍らせない。watersの明示マスクも今回の氷対象には使わない。",
                    "衝突・通行、氷の破壊、局所状態、足跡、GLB再生成は対象外。",
                    "固定カメラの代表比較であり、長時間性能の主張ではない。"],
}
(OUT / "capture_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
readme = f"""# E7-2 地表薄氷

- `{gif_path.name}`: 原寸{WIDTH}×{HEIGHT}、{FRAMES}フレーム、約{FRAMES / GIF_FPS:.2f}秒。GIF内では0〜77.5秒の天候時刻を早送りする。
- `wet_stone_before_freezing.png` / `ice_spreading.png` / `ice_residual_after_rain.png` / `ice_melting.png`: {WIDTH}×{HEIGHT}の状態画像。時刻は4 / 22 / 38 / 70秒。
- `ice_disabled_comparison.png` と `ground_ice_rgb_diff.json`: 同時刻・同じ雨濡れ条件で氷opt-inだけを無効化した比較。
- `capture_report.json`: 天候・温度時系列、カメラ、比較条件、制約。
- `bench_ice_on.json` / `bench_ice_off.json`: UHD 630向け30 warmup + 120計測フレームの短い比較。
- `scenes/`: E6-1港町v3の複製と薄氷opt-in有無のsidecar。
- `frames/` と `capture.log`: 原寸連番と撮影ログ。

再生成は新しい出力先を指定する。画像に加えてUHD 630の短いON/OFFベンチも実行する:

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_ice.py outputs\\envfx\\e7\\e7-ground-ice-next
```
"""
(OUT / "README.md").write_text(readme, encoding="utf-8")
print(f"GIF: {gif_path} ({WIDTH}x{HEIGHT}, {FRAMES} frames, {gif_path.stat().st_size:,} bytes)")
