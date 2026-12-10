"""E6-4の風・雨が見える実マップ近景を追加撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"

if OUT is None or not OUT.is_dir():
    raise SystemExit("先に capture_e6_4_envfx.py を実行し、その出力先を指定してください")
if not VIEWER.exists():
    raise SystemExit(f"ビューワーがありません: {VIEWER}")

scene = OUT / "scenes/e5b2_wheat_banner_rain.scene"
sidecar = Path(f"{scene}.weather.json")
for path in (scene, sidecar, OUT / "near_rain_fog_roof_river.png",
             OUT / "near_blizzard_fog_unit_chest.png", OUT / "e5b2_wind_rain_2.4s.gif"):
    if path.exists():
        raise SystemExit(f"出力が既にあります: {path}")

scene.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(ROOT / "outputs/envfx/e5b2/wheat/field_30.scene", scene)
with scene.open("a", encoding="utf-8", newline="\n") as stream:
    stream.write(
        "outputs/envfx/e5b2/banner/envfx_banner.glb "
        "15.000 0.000 14.000 0.0 1.000 1 0 0.000 envfx=envfx_banner\n"
    )

transitions = [
    {"time": 0.6, "duration": 1.0, "target": {"rain": 0.72, "fog": 0.25, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 1.7, "duration": 0.8, "target": {"rain": 0.72, "fog": 0.55, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 2.8, "duration": 0.9, "target": {"rain": 0, "fog": 0, "snow": 0, "wind_speed": 0, "wind_yaw": 0}},
    {"time": 3.5, "duration": 0.9, "target": {"snow": 0.58, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 4.7, "duration": 1.0, "target": {"snow": 1, "wind_speed": 8, "wind_yaw": 25}},
    {"time": 5.8, "duration": 0.8, "target": {"snow": 1, "fog": 0.55, "wind_speed": 8, "wind_yaw": 25}},
    {"time": 6.8, "duration": 0.8, "target": {"snow": 0, "fog": 0, "wind_speed": 0, "wind_yaw": 0}},
]
config = {
    "schema_version": 1,
    "environment": "outdoor",
    "initial": {"rain": 0, "snow": 0, "fog": 0, "wind_speed": 0, "wind_yaw": 0},
    "transitions": transitions,
}
sidecar.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def capture(name, time_value):
    subprocess.run([
        str(VIEWER), "--scene", str(scene), "--envfx", "1", "--haze", "--dof", "0",
        "--envfx-time", str(time_value), "--ortho", "14", "--cam-target", "15,0.8,15",
        "--out", str(OUT / name),
    ], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


capture("near_rain_fog_roof_river.png", 2.0)
capture("near_blizzard_fog_unit_chest.png", 6.2)

frames = OUT / "e5b2_wind_rain_frames"
frames.mkdir()
subprocess.run([
    str(VIEWER), "--scene", str(scene), "--envfx", "1", "--haze", "--dof", "0",
    "--ortho", "18", "--cam-target", "15,0.8,15", "--capture-seq", "24",
    "--capture-fps", "10", "--out-dir", str(frames),
], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
images = [
    Image.open(frames / f"frame_{index:06}.png").convert("RGB")
    .resize((640, 360), Image.Resampling.LANCZOS).quantize(colors=128)
    for index in range(24)
]
images[0].save(OUT / "e5b2_wind_rain_2.4s.gif", save_all=True,
               append_images=images[1:], duration=100, loop=0, optimize=True)
