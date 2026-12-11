"""濡れ opt-in の雨中・雨後比較素材を新規ディレクトリへ撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageChops

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SCENE = ROOT / "outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene"
SOURCE_WEATHER = Path(f"{SOURCE_SCENE}.weather.json")
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e7/e7-opt-in"
FRAMES = 64
FPS = 8
WIDTH, HEIGHT = 1280, 720
CAMERA = ["--cam-target", "5.5,0.4,6.5", "--cam-yaw", "45", "--cam-pitch", "35.264", "--ortho", "12"]

if OUT.exists():
    raise SystemExit(f"出力先が既にあります。保護のため停止します: {OUT}")
if not SOURCE_SCENE.exists() or not SOURCE_WEATHER.exists() or not VIEWER.exists():
    raise SystemExit("E6 港町シーン、weather sidecar、または viewer/build/quarter_viewer.exe がありません")

OUT.mkdir(parents=True)
scene_dir = OUT / "scenes"
scene_dir.mkdir()
source_weather = json.loads(SOURCE_WEATHER.read_text(encoding="utf-8"))
source_weather["ground_wetness"] = False
source_weather["initial"] = {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}
source_weather["transitions"] = [
    {"time": 0.5, "duration": 0.4, "target": {"rain": 0.9, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
    {"time": 3.5, "duration": 0.4, "target": {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0.0, "wind_yaw": 0.0}},
]
scenes = {}
for enabled in (False, True):
    label = "on" if enabled else "off"
    scene = scene_dir / f"harbor_town_ground_wetness_{label}.scene"
    shutil.copy2(SOURCE_SCENE, scene)
    weather = dict(source_weather)
    if enabled:
        weather["ground_wetness"] = True
    else:
        weather.pop("ground_wetness", None)  # 既存E6 sidecarと同じ契約
    Path(f"{scene}.weather.json").write_text(json.dumps(weather, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    scenes[label] = scene


def capture_sequence(label: str, scene: Path) -> Path:
    frames = OUT / f"frames_{label}"
    log_path = OUT / f"capture_{label}.log"
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
               *CAMERA, "--capture-seq", str(FRAMES), "--capture-fps", str(FPS),
               "--out-dir", str(frames), "--out", str(OUT / f"final_{label}.png")]
    with log_path.open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)
    return frames


frame_sets = {label: capture_sequence(label, scene) for label, scene in scenes.items()}
shutil.copy2(frame_sets["off"] / "frame_000016.png", OUT / "ref_e6_rain_without_opt_in.png")
gif_frames = []
for index in range(FRAMES):
    panels = []
    for label in ("off", "on"):
        image = Image.open(frame_sets[label] / f"frame_{index:06}.png").convert("RGB")
        image.thumbnail((320, 180), Image.Resampling.LANCZOS)
        panel = Image.new("RGB", (320, 200), "#202735")
        panel.paste(image, ((320 - image.width) // 2, 20))
        ImageDraw.Draw(panel).text((8, 4), f"ground_wetness {label.upper()}", fill="white")
        panels.append(panel)
    gif_frames.append(Image.new("RGB", (640, 200)))
    gif_frames[-1].paste(panels[0], (0, 0))
    gif_frames[-1].paste(panels[1], (320, 0))
gif_path = OUT / "ground_wetness_opt_in_rain_8s.gif"
gif_frames[0].save(gif_path, save_all=True, append_images=gif_frames[1:], duration=1000 // FPS,
                    loop=0, optimize=True)
if gif_path.stat().st_size > 10 * 1024 * 1024:
    raise SystemExit(f"GIFが10MiBを超えました: {gif_path.stat().st_size} bytes")


def capture_still(name: str, scene: Path, time_value: float) -> Path:
    image = OUT / f"{name}.png"
    command = [str(VIEWER), "--root", str(ROOT), "--scene", str(scene), "--envfx", "1", "--no-hud",
               *CAMERA, "--envfx-time", str(time_value), "--out", str(image)]
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=120)
    return image


after_off = capture_still("after_rain_off", scenes["off"], 8.5)
after_on = capture_still("after_rain_on", scenes["on"], 8.5)
shutil.copy2(after_off, OUT / "ref_e6_after_rain_without_opt_in.png")
with Image.open(after_off).convert("RGB") as off, Image.open(after_on).convert("RGB") as on:
    delta = ImageChops.difference(off, on)
    changed = sum(pixel != (0, 0, 0) for pixel in delta.get_flattened_data())
    max_diff = max(delta.getextrema()[channel][1] for channel in range(3))
    bbox = delta.getbbox()
    if changed == 0 or max_diff == 0:
        raise SystemExit("雨後の濡れ opt-in 画像に差がありません")
    report = {
        "time_sec": 8.5,
        "same_scene_camera_weather_seed_and_rain_timeline": True,
        "only_sidecar_difference": "ground_wetness absent vs true",
        "rain_stopped_at_sec": 3.9,
        "changed_pixels_full_frame": changed,
        "max_rgb_diff": max_diff,
        "bbox": bbox,
        "gif_size_bytes": gif_path.stat().st_size,
    }
    roi_results = {}
    for name, world_xz, center, expected in (
        ("sheltered_stone", [5.5, 5.5], [598, 365], "unchanged"),
        ("exposed_stone", [8.5, 2.5], [343, 365], "changed"),
    ):
        x, y = center
        roi = ImageChops.difference(off.crop((x - 8, y - 8, x + 8, y + 8)),
                                    on.crop((x - 8, y - 8, x + 8, y + 8)))
        roi_changed = sum(pixel != (0, 0, 0) for pixel in roi.get_flattened_data())
        if (expected == "unchanged" and roi_changed != 0) or (expected == "changed" and roi_changed == 0):
            raise SystemExit(f"{name} の16×16 ROIが期待と異なります: changed_pixels={roi_changed}")
        roi_results[name] = {
            "world_xz": world_xz,
            "reference_pixel_center": center,
            "roi_size": [16, 16],
            "changed_pixels": roi_changed,
            "expected": expected,
        }
    report["reference_rois"] = roi_results
(OUT / "after_rain_rgb_diff.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

readme = f"""# E7 地表濡れ opt-in 比較

- `ground_wetness_opt_in_rain_8s.gif`: 近景の同一カメラで既存E6（設定なし）/opt-in ONを左右比較。640×200、8fps、8秒、{gif_path.stat().st_size} bytes。
- `after_rain_off.png` / `after_rain_on.png`: 雨が3.9秒に止んだ後、8.5秒時点の同一シーン・同一時刻・同一カメラ比較。
- `ref_e6_rain_without_opt_in.png` / `ref_e6_after_rain_without_opt_in.png`: `ground_wetness` 未設定のE6互換 sidecarで、雨中の粒子と雨後の地表を確認する参照画像。
- `after_rain_rgb_diff.json`: 雨後の全画面RGB差と、雨除け内/露天の16×16基準ROI差。
- `frames_off/`, `frames_on/`: 1280×720、同じ固定seed・時刻・雨タイムラインの撮影元。
- `scenes/`: E6-1シーンを複製し、`grounds` / `waters` / `shelters` を維持した sidecar。OFF側は `ground_wetness` 未設定、ON側は `true`。
- `after_rain_rgb_diff.json`: 対応する地表ROIも確認する。屋根下の石畳（world XZ `(5.5, 5.5)`、16×16画素）の差分0、露天石畳（world XZ `(8.5, 2.5)`）は差分ありを期待値として検査。
- 雨粒子を含む比較は8秒、雨後の濡れ確認は雨停止4.6秒後。乾燥応答は実運用値8秒で、短縮していない。完全乾燥は待っていない。

再生成（既存ファイルを保護するため、出力先は新規パスを指定）:

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_wetness_optin.py outputs\\envfx\\e7\\e7-opt-in-next
```

撮影条件: 港町v3 E6-1、同一の降雨遷移（0.5秒開始・3.5秒停止）、固定seed 1337、1280×720・8fps、target `(5.5, 0.4, 6.5)` / yaw `45°` / pitch `35.264°` / ortho `12`、EnvFX ON、HUD OFF。
"""
(OUT / "README.md").write_text(readme, encoding="utf-8")
print(f"GIF: {gif_path} ({gif_path.stat().st_size} bytes)")
