"""雨・雪の霧減衰シェーダーを実画面でロードして確認する。"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-3/precipitation-review"
SOURCE = ROOT / "outputs/srpg_mountain_30x30/srpg_mountain_30x30_2chars.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
OUT.mkdir(parents=True, exist_ok=True)


def capture(weather: str, density: float):
    name = f"{weather}_fog_{'on' if density else 'zero'}"
    scene = OUT / f"{name}.scene"
    scene.write_bytes(SOURCE.read_bytes())
    initial = {weather: 0.72 if weather == "rain" else 0.7, "wind_speed": 8, "wind_yaw": 25, "fog": density}
    config = {"schema_version": 1, "environment": "outdoor", "initial": initial,
              "fog_layer": {"reference_visibility_m": 42, "height_min_m": 0.15, "height_max_m": 2.4,
                            "base_height_m": 0, "color": [0.60, 0.70, 0.76]}}
    Path(f"{scene}.weather.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    frame_dir = OUT / f"frames_{name}"
    command = [str(VIEWER), "--scene", str(scene), "--envfx", "1", "--envfx-time", "0.91",
               "--wind-speed", "8", "--wind-yaw", "25", "--ortho", "12", "--cam-target", "13,0.8,14",
               "--cam-yaw", "35", "--cam-pitch", "35", "--dof", "0", "--haze",
               "--capture-seq", "1", "--capture-fps", "1", "--out-dir", str(frame_dir)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
    log = result.stdout + result.stderr
    (OUT / f"{name}.log.txt").write_text(log, encoding="utf-8")
    if "precipitation shader unavailable" in log:
        raise RuntimeError(f"{name}: 降水シェーダーがロードされませんでした")
    image = OUT / f"{name}.png"
    image.write_bytes((frame_dir / "frame_000000.png").read_bytes())
    return image


for kind in ("rain", "snow"):
    on = capture(kind, 0.55)
    zero = capture(kind, 0.0)
    a, b = Image.open(on).convert("RGB"), Image.open(zero).convert("RGB")
    diff = ImageChops.difference(a, b)
    (OUT / f"{kind}_fog_rgb_delta.json").write_text(json.dumps({
        "size": list(a.size), "changed_pixels": sum(p != (0, 0, 0) for p in diff.getdata()),
        "max_channel_delta": max(pair[1] for pair in diff.getextrema()),
        "same_weather_time_camera_and_wind": True,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

panels = []
for name in ("rain_fog_zero", "rain_fog_on", "snow_fog_zero", "snow_fog_on"):
    image = Image.open(OUT / f"{name}.png").convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (640, 384), "#111820")
    canvas.paste(image, (0, 24))
    label = name.replace("_", " ").upper()
    ImageDraw.Draw(canvas).text((10, 6), label, fill="white")
    panels.append(canvas.quantize(colors=128))
panels[0].save(OUT / "precipitation_fog_comparison.gif", save_all=True,
               append_images=panels[1:] * 4, duration=500, loop=0, optimize=True)
