"""E7 積雪地表の足跡を固定時刻の接地列で撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCENE = ROOT / "outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e7/e7-footprints-close"
WIDTH, HEIGHT = 1280, 720
FRAMES = 32
CAPTURE_FPS = 0.8  # 1.25秒ごとの状態を約7秒のGIFにまとめる。
GIF_FPS = 1000 / 220
GIF_FRAME_DURATION_MS = 220
START_TIME = 7.0
CAMERA = ["--cam-target", "11.4,0.35,9.8", "--cam-yaw", "45", "--cam-pitch", "35.264", "--ortho", "6.5"]
FOOTSTEP_LIMIT = 32


if OUT.exists():
    raise SystemExit(f"出力先が既にあります。既存素材を保護するため停止します: {OUT}")
if not SOURCE_SCENE.exists() or not VIEWER.exists():
    raise SystemExit("E6 港町シーンまたはviewer/build/quarter_viewer.exeがありません")

OUT.mkdir(parents=True)
scene_dir = OUT / "scenes"
scene_dir.mkdir()
scene = scene_dir / "harbor_town_v3_ground_footprints.scene"
shutil.copy2(SOURCE_SCENE, scene)

# 右向きに進む交互左右の接地列。撮影中のユニット移動と同じ直線経路から生成する。
footsteps = []
for index in range(16):
    footsteps.append({
        "time": round(8.0 + index * 0.72, 2),
        "x": round(8.9 + index * 0.22, 3),
        "y": 0.0,
        "z": 9.75 if index % 2 == 0 else 9.99,
        "yaw": 90.0,
    })
assert len(footsteps) <= FOOTSTEP_LIMIT

weather = {
    "schema_version": 1,
    "environment": "outdoor",
    "initial": {"rain": 0.0, "snow": 1.0, "fog": 0.0, "wind_speed": 0.0,
                "wind_yaw": 0.0, "temperature_c": -4.0},
    "transitions": [
        {"time": 25.0, "duration": 0.0,
         "target": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0,
                    "wind_yaw": 0.0, "temperature_c": 2.0}},
    ],
    "ground_wetness": True,
    "ground_snow": True,
    "ground_footprints": True,
    "footsteps": footsteps,
    # 既存E6/E7の露天地表・屋根・水面マスクを撮影用sidecarへ引き継ぐ。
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

off_scene = scene_dir / "harbor_town_v3_ground_footprints_off.scene"
shutil.copy2(scene, off_scene)
off_weather = dict(weather)
off_weather.pop("ground_footprints")
off_weather.pop("footsteps")
Path(f"{off_scene}.weather.json").write_text(json.dumps(off_weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def run_capture(source: Path, time_value: float, output: Path, envfx_enabled: bool = True,
                weather_off: bool = False) -> None:
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(source), "--envfx",
               "1" if envfx_enabled else "0", "--no-hud", *CAMERA, "--envfx-time", str(time_value)]
    if weather_off:
        command.append("--weather-off")
    command.extend(["--out", str(output)])
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.STDOUT, timeout=120)
    with Image.open(output) as image:
        if image.size != (WIDTH, HEIGHT):
            raise SystemExit(f"{output.name} の撮影解像度が異なります: {image.size}")


frames_dir = OUT / "frames"
frames_dir.mkdir()
# scene行の位置・clip・anim_fracを各フレーム時刻から決める。
scene_lines = scene.read_text(encoding="utf-8").splitlines()
unit_line_index = next((i for i, line in enumerate(scene_lines)
                        if "unit_sword.glb" in line.replace("\\", "/")), None)
if unit_line_index is None:
    raise SystemExit("撮影用シーンにunit_sword.glbがありません")
with (OUT / "capture.log").open("w", encoding="utf-8") as log:
    for frame_index in range(FRAMES):
        env_time = START_TIME + frame_index / CAPTURE_FPS
        # 接地列と同じ0.72秒ごとの歩行速度・方向で進み、Walkクリップを同時刻位相にする。
        travel = max(0.0, min(15.0, (env_time - 8.0) / 0.72))
        x = 8.9 + travel * 0.22
        z = 9.87
        walk_fraction = ((env_time - 8.0) / 0.72) % 1.0
        parts = scene_lines[unit_line_index].split()
        parts[1:9] = [f"{x:.4f}", "0.0000", f"{z:.4f}", "90.0", "0.75", "0", "1", f"{walk_fraction:.4f}"]
        scene_lines[unit_line_index] = " ".join(parts)
        scene.write_text("\n".join(scene_lines) + "\n", encoding="utf-8")
        frame_path = frames_dir / f"frame_{frame_index:06}.png"
        command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
                   *CAMERA, "--envfx-time", f"{env_time:.4f}", "--out", str(frame_path)]
        subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=120)

# 静止状態PNGとON/OFF比較でもキャラクター姿勢・配置を揃える。
off_lines = (scene_dir / "harbor_town_v3_ground_footprints_off.scene").read_text(encoding="utf-8").splitlines()
off_unit_index = next((i for i, line in enumerate(off_lines)
                       if "unit_sword.glb" in line.replace("\\", "/")), None)
if off_unit_index is None:
    raise SystemExit("OFF比較シーンにunit_sword.glbがありません")
off_lines[off_unit_index] = scene_lines[unit_line_index]
(scene_dir / "harbor_town_v3_ground_footprints_off.scene").write_text(
    "\n".join(off_lines) + "\n", encoding="utf-8")

stills = (("footprints_fresh.png", 20.0), ("footprints_fading.png", 34.0), ("footprints_gone.png", 43.0))
for name, time_value in stills:
    run_capture(scene, time_value, OUT / name)
run_capture(off_scene, 20.0, OUT / "footprints_disabled_comparison.png")
run_capture(scene, 20.0, OUT / "weather_off_footprints_on.png", weather_off=True)
run_capture(off_scene, 20.0, OUT / "weather_off_footprints_disabled.png", weather_off=True)
run_capture(scene, 20.0, OUT / "envfx_off_footprints_on.png", envfx_enabled=False)
run_capture(off_scene, 20.0, OUT / "envfx_off_footprints_disabled.png", envfx_enabled=False)
with Image.open(OUT / "footprints_fresh.png").convert("RGB") as with_steps, \
        Image.open(OUT / "footprints_disabled_comparison.png").convert("RGB") as without_steps:
    delta = ImageChops.difference(with_steps, without_steps)
    changed = sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())
    max_diff = max(delta.getextrema()[channel][1] for channel in range(3))
if changed == 0:
    raise SystemExit("足跡ON/OFF比較で差がありません")
footprint_diff = {"time_seconds": 20.0, "changed_pixels": changed, "max_rgb_diff": max_diff,
                  "enabled": str(OUT / "footprints_fresh.png"),
                  "disabled": str(OUT / "footprints_disabled_comparison.png")}
(OUT / "footprints_rgb_diff.json").write_text(
    json.dumps(footprint_diff, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

compatibility = {}
for label in ("weather_off", "envfx_off"):
    enabled_path = OUT / f"{label}_footprints_on.png"
    disabled_path = OUT / f"{label}_footprints_disabled.png"
    with Image.open(enabled_path).convert("RGB") as with_steps, Image.open(disabled_path).convert("RGB") as without_steps:
        delta = ImageChops.difference(with_steps, without_steps)
        changed = sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())
        max_diff = max(delta.getextrema()[channel][1] for channel in range(3))
    if changed != 0 or max_diff != 0:
        raise SystemExit(f"{label}で足跡ON/OFF画素差が出ました: {changed} pixels / {max_diff}")
    compatibility[label] = {"changed_pixels": changed, "max_rgb_diff": max_diff,
                            "enabled": str(enabled_path), "disabled": str(disabled_path)}
(OUT / "footprints_compatibility_rgb_diff.json").write_text(
    json.dumps(compatibility, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

gif_frames = []
for index in range(FRAMES):
    frame_path = frames_dir / f"frame_{index:06}.png"
    with Image.open(frame_path) as frame:
        if frame.size != (WIDTH, HEIGHT):
            raise SystemExit(f"連番PNGの撮影解像度が異なります: {frame_path.name} {frame.size}")
        gif_frames.append(frame.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT))
gif_path = OUT / "ground_footprints_accumulation_fade_7s.gif"
gif_frames[0].save(gif_path, save_all=True, append_images=gif_frames[1:],
                   duration=GIF_FRAME_DURATION_MS, loop=0, optimize=True, disposal=2)

def run_benchmark(label: str, source: Path) -> dict:
    json_path, log_path = OUT / f"bench_{label}.json", OUT / f"bench_{label}.log"
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(source), "--envfx", "1", "--no-hud",
               *CAMERA, "--envfx-time", "20", "--envfx-bench", "--bench-vsync", "0",
               "--bench-warmup", "30", "--bench-frames", "120", "--bench-finish",
               "--bench-mode", "persistent", "--bench-json", str(json_path)]
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=180)
    return json.loads(json_path.read_text(encoding="utf-8"))


bench = {"footprints_off": run_benchmark("footprints_off", off_scene),
         "footprints_on": run_benchmark("footprints_on", scene)}
benchmark_report = {
    "conditions": {"resolution": [WIDTH, HEIGHT], "warmup_frames": 30, "measured_frames": 120,
                   "vsync": False, "finish": True, "time_seconds": 20.0},
    "on": {"gpu": bench["footprints_on"].get("gpu_renderer"),
           "gpu_avg_ms": bench["footprints_on"]["gpu_ms"]["avg"],
           "gpu_p95_ms": bench["footprints_on"]["gpu_ms"]["p95"],
           "frame_p95_ms": bench["footprints_on"]["frame_ms"]["p95"]},
    "off": {"gpu": bench["footprints_off"].get("gpu_renderer"),
            "gpu_avg_ms": bench["footprints_off"]["gpu_ms"]["avg"],
            "gpu_p95_ms": bench["footprints_off"]["gpu_ms"]["p95"],
            "frame_p95_ms": bench["footprints_off"]["frame_ms"]["p95"]},
    "limitation": "短い単発比較。統計的有意性や長時間性能は主張しない。",
}
(OUT / "capture_report.json").write_text(json.dumps({
    "scene": str(scene), "resolution": [WIDTH, HEIGHT],
    "gif": {"path": str(gif_path), "resolution": [WIDTH, HEIGHT], "frames": FRAMES,
            "duration_seconds": FRAMES * GIF_FRAME_DURATION_MS / 1000,
            "size_bytes": gif_path.stat().st_size},
    "conditions": {"weather": "snow=1 from t=0 through 25s, then melts; ground_snow=true",
                   "footprint_event_sequence": footsteps, "footprint_hold_seconds": 4.0,
                   "footprint_lifetime_seconds": 18.0, "capture_start_seconds": START_TIME,
                   "capture_interval_seconds": 1 / CAPTURE_FPS,
                   "camera_target": [11.4, 0.35, 9.8], "camera_yaw": 45,
                   "camera_pitch": 35.264, "orthographic_span": 6.5,
                   "unit": "既存港町シーンのunit_sword。撮影時刻から位置・Walkクリップ位相を更新し、同じ直線経路・歩行周期で接地イベントを配置。"},
    "stills": {name: {"path": str(OUT / name), "time_seconds": at, "resolution": [WIDTH, HEIGHT]}
               for name, at in stills},
    "comparison": footprint_diff,
    "compatibility": compatibility,
    "short_benchmark": benchmark_report,
    "limitations": ["固定時刻の明示接地イベント列を使う撮影経路。ゲームの SceneWalkGrid::TryMove、hero/ally の Attack/Walk/Idle 状態機械とは未接続。",
                    "撮影シーンのユニット位置と既存Walkクリップ位相、足跡列は同じ時刻入力から決定する。停止・旋回・空振りのゲームイベント抑止は未接続。",
                    "短時間単発ベンチのため長時間性能や統計的有意性は示さない。",
                    "凍結足跡、泥、通行・衝突、永続保存は実装しない。"],
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

readme = f"""# E7 積雪地表の足跡

- `{gif_path.name}`: 原寸{WIDTH}×{HEIGHT}、{FRAMES}フレーム、約7秒。GIF内では天候時刻7〜45.75秒を早送りする。
- `footprints_fresh.png` / `footprints_fading.png` / `footprints_gone.png`: 20 / 34 / 43秒の原寸状態。
- `footprints_disabled_comparison.png` と `footprints_rgb_diff.json`: 同時刻・同カメラの足跡opt-in有無比較。
- `footprints_compatibility_rgb_diff.json`: `--weather-off` / `--envfx 0` の画素互換確認。
- `capture_report.json`: 時刻列、カメラ、Walkクリップ同期、再生成・性能比較条件、ゲーム接続上の限界。
- `bench_footprints_on/off.json`: 30 warmup + 120計測フレーム、VSync OFF の単発比較。
- `scenes/` / `frames/` / `capture.log`: シーン・天候sidecar、原寸連番、撮影ログ。

再生成:

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_footprints.py outputs\\envfx\\e7\\e7-footprints-next
```
"""
(OUT / "README.md").write_text(readme, encoding="utf-8")
print(f"GIF: {gif_path} ({WIDTH}x{HEIGHT}, {FRAMES} frames, {gif_path.stat().st_size:,} bytes)")
