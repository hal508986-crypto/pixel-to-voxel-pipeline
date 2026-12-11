"""E7の積雪・残留・融解を既存港町シーンで原寸撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image
from PIL import ImageChops

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCENE = ROOT / "outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e7/e7-snow"
WIDTH, HEIGHT = 1280, 720
FRAMES = 32
CAPTURE_FPS = 0.4  # 2.5秒ごとの状態を撮り、GIFを約10秒にまとめる。
GIF_FPS = 1000 / 310
CAMERA = ["--cam-target", "11,0.7,9", "--cam-yaw", "45", "--cam-pitch", "35.264", "--ortho", "24"]


if OUT.exists():
    raise SystemExit(f"出力先が既にあります。既存素材を保護するため停止します: {OUT}")
if not SOURCE_SCENE.exists() or not VIEWER.exists():
    raise SystemExit("E6 港町シーンまたはviewer/build/quarter_viewer.exeがありません")

OUT.mkdir(parents=True)
scene_dir = OUT / "scenes"
scene_dir.mkdir()
scene = scene_dir / "harbor_town_v3_ground_snow.scene"
shutil.copy2(SOURCE_SCENE, scene)
weather = {
    "schema_version": 1,
    "environment": "outdoor",
    "initial": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0},
    "transitions": [
        {"time": 2.0, "duration": 1.0,
         "target": {"rain": 0.7, "snow": 1.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
        {"time": 3.0, "duration": 0.0,
         "target": {"rain": 0.0, "snow": 1.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
        {"time": 26.0, "duration": 1.0,
         "target": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
    ],
    "ground_wetness": True,
    "ground_snow": True,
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

snow_off_scene = scene_dir / "harbor_town_v3_ground_snow_off.scene"
shutil.copy2(scene, snow_off_scene)
snow_off_weather = dict(weather)
snow_off_weather.pop("ground_snow")
Path(f"{snow_off_scene}.weather.json").write_text(
    json.dumps(snow_off_weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

frames_dir = OUT / "frames"
log_path = OUT / "capture.log"
command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
           *CAMERA, "--capture-seq", str(FRAMES), "--capture-fps", str(CAPTURE_FPS),
           "--capture-start", "0", "--out-dir", str(frames_dir), "--out", str(OUT / "final.png")]
with log_path.open("w", encoding="utf-8") as log:
    subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=600)

stills = (("dry_ground.png", 0), ("snow_accumulated.png", 22),
          ("snow_after_stop.png", 36), ("snow_melting.png", 72))
for name, time_value in stills:
    image_path = OUT / name
    still_command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
                     *CAMERA, "--envfx-time", str(time_value), "--out", str(image_path)]
    subprocess.run(still_command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.STDOUT, timeout=120)
    with Image.open(image_path) as image:
        if image.size != (WIDTH, HEIGHT):
            raise SystemExit(f"{name} の撮影解像度が異なります: {image.size}")

def capture_still(path: Path, source_scene: Path, time_value: float,
                  envfx_enabled: bool = True, weather_off: bool = False) -> None:
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(source_scene), "--envfx",
               "1" if envfx_enabled else "0", "--no-hud", *CAMERA, "--envfx-time", str(time_value)]
    if weather_off:
        command.append("--weather-off")
    command.extend(["--out", str(path)])
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.STDOUT, timeout=120)


compat_off_at_start = OUT / "ground_snow_disabled_at_start.png"
compat_off_after_accumulation = OUT / "ground_snow_disabled_after_accumulation.png"
capture_still(compat_off_at_start, snow_off_scene, 0)
capture_still(compat_off_after_accumulation, snow_off_scene, 22)
compat_weather_off_on = OUT / "weather_off_snow_on.png"
compat_weather_off_disabled = OUT / "weather_off_snow_disabled.png"
capture_still(compat_weather_off_on, scene, 22, weather_off=True)
capture_still(compat_weather_off_disabled, snow_off_scene, 22, weather_off=True)
compat_envfx_off_on = OUT / "envfx_off_snow_on.png"
compat_envfx_off_disabled = OUT / "envfx_off_snow_disabled.png"
capture_still(compat_envfx_off_on, scene, 22, envfx_enabled=False)
capture_still(compat_envfx_off_disabled, snow_off_scene, 22, envfx_enabled=False)
compatibility = {}
for label, enabled_path, disabled_path, expected_changed in (
    ("accumulation_zero", OUT / "dry_ground.png", compat_off_at_start, 0),
    ("snow_opt_in", OUT / "snow_accumulated.png", compat_off_after_accumulation, None),
    ("weather_off", compat_weather_off_on, compat_weather_off_disabled, 0),
    ("envfx_off", compat_envfx_off_on, compat_envfx_off_disabled, 0),
):
    with Image.open(enabled_path).convert("RGB") as enabled_image, Image.open(disabled_path).convert("RGB") as disabled_image:
        delta = ImageChops.difference(enabled_image, disabled_image)
        changed = sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())
        max_diff = max(delta.getextrema()[channel][1] for channel in range(3))
    if expected_changed == 0 and changed != 0:
        raise SystemExit(f"積雪0で画像互換差が出ました: {changed} pixels")
    if expected_changed is None and changed == 0:
        raise SystemExit("積雪有効時の地表画像差がありません")
    if expected_changed is not None and changed != expected_changed:
        raise SystemExit(f"{label} の画素互換差が出ました: {changed} pixels")
    compatibility[label] = {"changed_pixels": changed, "max_rgb_diff": max_diff,
                            "enabled": str(enabled_path), "disabled": str(disabled_path)}
(OUT / "ground_snow_rgb_diff.json").write_text(
    json.dumps(compatibility, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_short_benchmark(label: str, source_scene: Path) -> dict:
    json_path = OUT / f"bench_{label}.json"
    log_path = OUT / f"bench_{label}.log"
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(source_scene), "--envfx", "1", "--no-hud",
               "--envfx-time", "22", "--envfx-bench", "--bench-vsync", "0", "--bench-warmup", "30",
               "--bench-frames", "120", "--bench-finish", "--bench-mode", "persistent",
               "--bench-json", str(json_path)]
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    return json.loads(json_path.read_text(encoding="utf-8"))


benchmarks = {
    "snow_on": run_short_benchmark("snow_on", scene),
    "snow_off": run_short_benchmark("snow_off", snow_off_scene),
}

gif_frames = []
for index in range(FRAMES):
    path = frames_dir / f"frame_{index:06}.png"
    with Image.open(path) as source:
        if source.size != (WIDTH, HEIGHT):
            raise SystemExit(f"連番PNGの撮影解像度が異なります: {path.name} {source.size}")
        gif_frames.append(source.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT))
gif_path = OUT / "ground_snow_accumulation_residual_melt_10s.gif"
duration_ms = round(1000 / GIF_FPS)
gif_frames[0].save(gif_path, save_all=True, append_images=gif_frames[1:], duration=duration_ms,
                   loop=0, optimize=True, disposal=2)

report = {
    "scene": str(scene),
    "resolution": [WIDTH, HEIGHT],
    "gif": {"path": str(gif_path), "resolution": [WIDTH, HEIGHT], "frames": FRAMES,
            "fps": GIF_FPS, "duration_seconds": FRAMES / GIF_FPS, "size_bytes": gif_path.stat().st_size},
    "capture_timeline": {"frames": FRAMES, "sample_interval_seconds": 1 / CAPTURE_FPS,
                         "simulated_end_seconds": (FRAMES - 1) / CAPTURE_FPS,
                         "snow_accumulation_seconds": 12.0, "melt_seconds": 45.0,
                         "snowfall_stops_seconds": 27.0, "rain_stops_seconds": 3.0},
    "still_images": {name: {"path": str(OUT / name), "time_seconds": time_value,
                            "width": WIDTH, "height": HEIGHT}
                     for name, time_value in stills},
    "compatibility": compatibility,
    "short_benchmark": {
        "conditions": {"resolution": [1280, 720], "warmup_frames": 30, "measured_frames": 120,
                       "vsync": False, "finish": True, "quality": "medium", "camera": "scene default",
                       "refresh_hz": benchmarks["snow_on"].get("gl_info", {}).get("refresh_hz")},
        "snow_on": {"gpu": benchmarks["snow_on"].get("gpu_renderer"),
                    "gpu_avg_ms": benchmarks["snow_on"]["gpu_ms"]["avg"],
                    "gpu_p95_ms": benchmarks["snow_on"]["gpu_ms"]["p95"],
                    "frame_p95_ms": benchmarks["snow_on"]["frame_ms"]["p95"]},
        "snow_off": {"gpu": benchmarks["snow_off"].get("gpu_renderer"),
                     "gpu_avg_ms": benchmarks["snow_off"]["gpu_ms"]["avg"],
                     "gpu_p95_ms": benchmarks["snow_off"]["gpu_ms"]["p95"],
                     "frame_p95_ms": benchmarks["snow_off"]["frame_ms"]["p95"]},
        "limitation": "短い単発比較。差の統計的有意性や長時間性能は主張しない。",
    },
    "conditions": {"scene_source": "outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene",
                   "ground_wetness": True, "ground_snow": True, "camera_target": [11, 0.7, 9],
                   "camera_yaw": 45, "camera_pitch": 35.264, "orthographic_span": 24,
                   "scene_seed": 1337, "weather": "rain stops at 3s; snowfall ramps in and ends at 27s"},
}
(OUT / "capture_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
readme = f"""# E7 地表積雪・残留・融解

- `ground_snow_accumulation_residual_melt_10s.gif`: 原寸{WIDTH}×{HEIGHT}、{FRAMES}フレーム、{GIF_FPS:g}fps、10秒、{gif_path.stat().st_size:,} bytes。時刻を2.5秒刻みで早送りし、雪の蓄積から停止後の残留・融解までを表示する。
- `dry_ground.png` / `snow_accumulated.png` / `snow_after_stop.png` / `snow_melting.png`: 原寸{WIDTH}×{HEIGHT}の状態別画像。撮影時刻は0 / 22 / 36 / 72秒。
- `ground_snow_rgb_diff.json`: 積雪0、weather OFF、EnvFX OFFでの画素互換と、同時刻・同じ濡れ設定の積雪ON/OFF差を記録する。
- `bench_snow_on.json` / `bench_snow_off.json`: UHD 630向け既存ベンチ入口で測った短い比較。30warmup + 120計測フレーム、VSync OFF、GPU finish。単発比較であることを併記する。
- `capture_report.json`: GIF実寸、フレーム数・容量、状態時刻と撮影条件。
- `scenes/`: 港町v3 E6-1シーンの複製と、地表マスクを維持した積雪・濡れ opt-in sidecar。
- `capture.log` / `frames/`: 再現可能な撮影コマンド出力と原寸連番。

比較条件: seed 1337、港町v3、target `(11,0.7,9)` / yaw 45° / pitch 35.264° / ortho 24、EnvFX ON、HUD OFF。雨は3秒で停止、雪は2秒から立ち上がって27秒で停止。積雪の応答は12秒、融解の初期仮定は45秒。温度入力は未導入。GIFは再生内でシミュレーション時刻を圧縮している。個別PNGの時刻は圧縮していない。

再生成時は新しい出力先を指定する:

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_snow.py outputs\\envfx\\e7\\e7-snow-next
```
"""
(OUT / "README.md").write_text(readme, encoding="utf-8")
print(f"GIF: {gif_path} ({WIDTH}x{HEIGHT}, {FRAMES} frames, {gif_path.stat().st_size:,} bytes)")
