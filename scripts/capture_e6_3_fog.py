"""E6-3 の霧・地表靄比較、遷移、雨雪との併用を新しい出力先へ撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-3"
SOURCE = ROOT / "outputs/srpg_mountain_30x30/srpg_mountain_30x30_2chars.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
FRAMES = 80
FPS = 10
CAM_START = "13,0.8,14"
CAM_END = "21,0.8,20"
FOG_LAYER = {
    "reference_visibility_m": 42.0,
    "height_min_m": 0.15,
    "height_max_m": 2.4,
    "base_height_m": 0.0,
    "color": [0.60, 0.70, 0.76],
}

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
OUT.mkdir(parents=True, exist_ok=True)


def capture(name, initial, transitions=None, fog_layer=True, weather_off=False, sequence=True):
    scene = OUT / f"{name}.scene"
    scene.write_bytes(SOURCE.read_bytes())
    config = {"schema_version": 1, "environment": "outdoor", "initial": initial}
    if fog_layer:
        config["fog_layer"] = FOG_LAYER
    if transitions:
        config["transitions"] = transitions
    Path(f"{scene}.weather.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    command = [str(VIEWER), "--scene", str(scene), "--envfx", "1", "--no-hud",
               "--ortho", "12", "--dof", "0", "--haze", "--cam-target", CAM_START,
               "--out", str(OUT / f"{name}.png")]
    if sequence:
        command += ["--capture-pan-end", CAM_END, "--capture-ortho-end", "7.5",
                    "--capture-seq", str(FRAMES), "--capture-fps", str(FPS),
                    "--out-dir", str(OUT / name)]
    if weather_off:
        command.append("--weather-off")
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    if sequence:
        shutil.copy2(OUT / name / "frame_000000.png", OUT / f"{name}_first.png")


SCENARIOS = {
    "off": {"fog": 0.0},
    "weak": {"fog": 0.25},
    "medium": {"fog": 0.55},
    "strong": {"fog": 0.9},
}
for name, initial in SCENARIOS.items():
    capture(name, initial, weather_off=name == "off")

capture("transition", {"fog": 0.0}, [
    {"time": 0.5, "duration": 1.2, "target": {"fog": 0.35}},
    {"time": 2.2, "duration": 1.5, "target": {"fog": 0.82}},
    {"time": 5.0, "duration": 1.5, "target": {"fog": 0.0}},
])
capture("rain_fog", {"rain": 0.6, "fog": 0.45}, sequence=False)
capture("blizzard_fog", {"snow": 0.75, "wind_speed": 8, "wind_yaw": 25, "fog": 0.65}, sequence=False)
capture("low_fog_layer", {"fog": 0.55}, fog_layer=True, sequence=False)

comparison = []
for frame_index in range(0, FRAMES, 2):
    canvas = Image.new("RGB", (1280, 720), "#111820")
    draw = ImageDraw.Draw(canvas)
    for slot, name in enumerate(SCENARIOS):
        image = Image.open(OUT / name / f"frame_{frame_index:06}.png").convert("RGB")
        image = image.resize((640, 360), Image.Resampling.LANCZOS)
        x, y = (slot % 2) * 640, (slot // 2) * 360
        canvas.paste(image, (x, y))
        draw.rectangle((x, y, x + 115, y + 24), fill=(12, 18, 25))
        draw.text((x + 8, y + 6), name.upper(), fill="white")
    comparison.append(canvas.resize((640, 360), Image.Resampling.LANCZOS).quantize(colors=96))
comparison[0].save(OUT / "fog_strength_comparison.gif", save_all=True,
                    append_images=comparison[1:], duration=200, loop=0, optimize=True)

transition = [Image.open(OUT / "transition" / f"frame_{index:06}.png").convert("RGB")
              .resize((640, 360), Image.Resampling.LANCZOS).quantize(colors=96)
              for index in range(0, FRAMES, 2)]
transition[0].save(OUT / "fog_on_off_transition.gif", save_all=True,
                   append_images=transition[1:], duration=200, loop=0, optimize=True)

(OUT / "README.md").write_text(
    r"""# E6-3 霧・靄キャプチャ

- `fog_strength_comparison.gif`: 同じ山岳森林シーンと同じパン＋ズームで OFF / 弱 / 中 / 強を比べる8秒・5fpsのGIF（640×360px、10MiB以下）。
- `fog_on_off_transition.gif`: 靄の発生・濃化・消散を示す8秒・5fpsのGIF（640×360px、10MiB以下）。
- `off_first.png` / `weak_first.png` / `medium_first.png` / `strong_first.png` と各フレームPNGは1280×720の生キャプチャ。
- `rain_fog.png` と `blizzard_fog.png` は降雨／吹雪との併用、`low_fog_layer.png` は基準高さを使った低い霧層の確認用。
- 元シーンは `outputs/srpg_mountain_30x30/srpg_mountain_30x30_2chars.scene`。出力先は既存成果を含まない空ディレクトリにする。

再生成（空の出力先を使う）:

```powershell
.\viewer\build.ps1
.\.venv\Scripts\python.exe scripts\capture_e6_3_fog.py outputs\envfx\e6\e6-3-next
```

キャプチャは既存 `--capture-seq` の固定時刻・連番経路、12m正投影から7.5mへのズーム、`13,0.8,14` から `21,0.8,20` へのパンを使用。OFF画像も天候 sidecar と `--weather-off` を使い、Haze の既定表示はON。
""", encoding="utf-8")
