"""港町の地表濡れ・雨上がりの乾燥を連番撮影して比較素材を作る。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCENE = ROOT / "outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene"
SOURCE_WEATHER = Path(f"{SOURCE_SCENE}.weather.json")
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e7"
FRAMES = 100
FPS = 10
WIDTH, HEIGHT = 640, 360

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
if not SOURCE_SCENE.exists() or not SOURCE_WEATHER.exists():
    raise SystemExit(f"港町E6シーンまたはweather sidecarがありません: {SOURCE_SCENE}")
if not VIEWER.exists():
    raise SystemExit(f"ビューワーがありません: {VIEWER}。viewer/build.ps1 でビルドしてください")
OUT.mkdir(parents=True, exist_ok=True)

scene = OUT / "scenes" / "harbor_town_v3_wet.scene"
scene.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(SOURCE_SCENE, scene)
weather = json.loads(SOURCE_WEATHER.read_text(encoding="utf-8"))
weather["initial"] = {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}
weather["transitions"] = [
    {"time": 0.5, "duration": 0.7,
     "target": {"rain": 0.9, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
    {"time": 3.5, "duration": 0.7,
     "target": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
]
weather_path = Path(f"{scene}.weather.json")
weather_path.write_text(json.dumps(weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

frames_dir = OUT / "frames"
log_path = OUT / "capture.log"
command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
           "--cam-target", "11,0.7,9", "--cam-yaw", "45", "--cam-pitch", "35.264",
           "--ortho", "24", "--capture-seq", str(FRAMES), "--capture-fps", str(FPS),
           "--out-dir", str(frames_dir), "--out", str(OUT / "final.png")]
with log_path.open("w", encoding="utf-8") as log:
    subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)

for label, frame in (("dry", 0), ("rain", 25), ("after_rain_5s", 95)):
    source = frames_dir / f"frame_{frame:06}.png"
    shutil.copy2(source, OUT / f"ref_{label}.png")

images = []
for index in range(FRAMES):
    image = Image.open(frames_dir / f"frame_{index:06}.png").convert("RGB")
    image = image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    images.append(image.quantize(colors=128))
gif = OUT / "ground_wetness_rain_drydown_10s.gif"
images[0].save(gif, save_all=True, append_images=images[1:], duration=100, loop=0, optimize=True)

# sidecarなしを対照にして、未設定・weather OFF・EnvFX master OFF・濡れ0のRGB互換を確認する。
no_weather_scene = OUT / "scenes" / "harbor_town_v3_no_weather.scene"
shutil.copy2(SOURCE_SCENE, no_weather_scene)
still_args = ["--root", str(ROOT), "--no-hud", "--dof", "0", "--outline-mode", "off",
              "--cam-target", "11,0.7,9", "--cam-yaw", "45", "--cam-pitch", "35.264", "--ortho", "24"]


def capture_still(name: str, source_scene: Path, time_value: float, flags: list[str]) -> Path:
    output = OUT / f"compat_{name}.png"
    subprocess.run([str(VIEWER), *still_args, "--scene", str(source_scene), "--envfx-time", str(time_value),
                    "--out", str(output), *flags], cwd=ROOT, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.STDOUT, timeout=120)
    return output


compatibility_pairs = [
    ("wet_zero", capture_still("wet_zero", scene, 0.0, ["--envfx", "1"]),
     capture_still("wet_zero_no_sidecar", no_weather_scene, 0.0, ["--envfx", "1"])),
    ("weather_off", capture_still("weather_off", scene, 2.5, ["--envfx", "1", "--weather-off"]),
     capture_still("weather_off_no_sidecar", no_weather_scene, 2.5, ["--envfx", "1"])),
    ("envfx_off", capture_still("envfx_off", scene, 2.5, ["--envfx", "0"]),
     capture_still("envfx_off_no_sidecar", no_weather_scene, 2.5, ["--envfx", "0"])),
]
compatibility = {}
for name, with_sidecar, without_sidecar in compatibility_pairs:
    with Image.open(with_sidecar).convert("RGB") as actual, Image.open(without_sidecar).convert("RGB") as expected:
        delta = ImageChops.difference(actual, expected)
        bbox = delta.getbbox()
        max_diff = max(delta.getextrema()[axis][1] for axis in range(3))
        changed = 0 if bbox is None else sum(1 for pixel in delta.get_flattened_data() if pixel != (0, 0, 0))
        compatibility[name] = {"changed_pixels": changed, "max_rgb_diff": max_diff}
        if changed != 0 or max_diff != 0:
            raise SystemExit(f"RGB互換NG ({name}): {compatibility[name]}")
(OUT / "compatibility_rgb_diff.json").write_text(
    json.dumps(compatibility, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

# 5秒後は雨粒が止んでいる。同時刻のweather ON/OFFで、地表材質だけの差を切り出す。
wet_surface_on = capture_still("surface_after_rain_on", scene, 9.5, ["--envfx", "1"])
wet_surface_off = capture_still("surface_after_rain_off", scene, 9.5, ["--envfx", "1", "--weather-off"])
with Image.open(wet_surface_on).convert("RGB") as actual, Image.open(wet_surface_off).convert("RGB") as expected:
    delta = ImageChops.difference(actual, expected)
    bbox = delta.getbbox()
    max_diff = max(delta.getextrema()[axis][1] for axis in range(3))
    changed = 0 if bbox is None else sum(1 for pixel in delta.getdata() if pixel != (0, 0, 0))
if changed == 0 or max_diff == 0:
    raise SystemExit("雨上がりの地表濡れが画像に反映されていません")
(OUT / "wetness_only_rgb_diff.json").write_text(json.dumps({
    "changed_pixels": changed,
    "max_rgb_diff": max_diff,
    "bbox": bbox,
    "time_sec": 9.5,
    "comparison": "same scene/time/camera; weather on vs --weather-off after rain has stopped",
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

readme = f"""# E7 地表の濡れ・乾燥

- `ground_wetness_rain_drydown_10s.gif`: 乾燥開始→降雨中→雨上がりの10秒比較。{WIDTH}×{HEIGHT}px、{FPS}fps。
- `frames/`: 1280×720の撮影元PNG連番。`ref_dry.png` / `ref_rain.png` / `ref_after_rain_5s.png` は同じ連番から切り出した参照。
- `scenes/harbor_town_v3_wet.scene.weather.json`: 港町v3の既存 `grounds` / `waters` / `shelters` を保ち、降雨を0.5秒に開始、3.5秒に停止する。濡れの実運用値は蓄積応答1.5秒・乾燥応答8秒。試験用短縮はしていない。
- `capture.log`: 実行コマンドの標準出力・エラー。
- `compatibility_rgb_diff.json`: 濡れ0、天候OFF、EnvFX OFFをsidecarなし対照と比べたRGB差。すべて0であることを確認する。
- `wetness_only_rgb_diff.json`: 雨停止後5秒の同時刻weather ON/OFF差。降水粒子がない時刻で地表濡れの描画差を確認する。
- `compat_surface_after_rain_on.png` / `compat_surface_after_rain_off.png`: 雨上がり5秒、同じscene・時刻・カメラで濡れ有効／天候OFFを比較する元画像。

再生成（出力先は空のディレクトリを指定）:

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_wetness.py outputs\\envfx\\e7-next
```

固定条件: seed 1337（ビューワー既定値）、時刻は0秒開始・10fps、港町v3 E6-1シーン、カメラtarget `(11, 0.7, 9)` / yaw `45°` / pitch `35.264°` / ortho `24`、1280×720撮影、EnvFX ON、HUD OFF。
"""
(OUT / "README.md").write_text(readme, encoding="utf-8")
print(f"GIF: {gif} ({gif.stat().st_size} bytes, 10.0 s)")
