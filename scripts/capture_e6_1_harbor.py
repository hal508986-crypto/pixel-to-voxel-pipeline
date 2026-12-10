"""港町v3の雨シーンと全景ズームGIFを既存ビューアーで再生成する。"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "outputs/srpg_harbor_town_v3/harbor_town_v3.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-1/harbor-town"
if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
OUT.mkdir(parents=True, exist_ok=True)

scene = OUT / "harbor_town_v3_rain.scene"
scene.write_bytes(SOURCE.read_bytes())
weather = {
    "schema_version": 1,
    "environment": "outdoor",
    "initial": {"rain": 0.72},
    "shelters": [
        {"min": [2.2, 0.7, 3.4], "max": [5.8, 3.9, 6.6]},
        {"min": [6.4, 0.7, 4.5], "max": [8.7, 3.3, 6.6]},
        {"min": [16.2, 0.7, 3.4], "max": [19.8, 3.9, 6.6]},
        {"min": [5.4, 0.0, 9.1], "max": [8.6, 2.5, 11.9]},
        {"min": [1.2, 0.0, 11.3], "max": [7.8, 2.4, 13.7]},
    ],
    "grounds": [
        {"min_x": 0.0, "max_x": 22.5, "min_z": 0.0, "max_z": 13.5, "y": 0.0},
    ],
    "waters": [
        {"min_x": 0.0, "max_x": 22.5, "min_z": 13.0, "max_z": 18.0, "y": -0.3},
    ],
}
Path(str(scene) + ".weather.json").write_text(json.dumps(weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

frames_dir = OUT / "frames"
cmd = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
       "--cam-target", "11,0.7,9", "--cam-yaw", "45", "--cam-pitch", "35.264",
       "--ortho", "30", "--capture-ortho-end", "22", "--capture-seq", "60",
       "--capture-fps", "10", "--out-dir", str(frames_dir), "--out", str(OUT / "harbor_rain_zoom.png")]
with (OUT / "capture.log").open("w", encoding="utf-8") as log:
    subprocess.run(cmd, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)

images = []
for index in range(60):
    frame = Image.open(frames_dir / f"frame_{index:06}.png").convert("RGB")
    images.append(frame.quantize(colors=128))
gif = OUT / "harbor_town_rain_camera_move_6s.gif"
images[0].save(gif, save_all=True, append_images=images[1:], duration=100, loop=0, optimize=True)
print(f"GIF: {gif} ({gif.stat().st_size} bytes, 6.0 s)")
