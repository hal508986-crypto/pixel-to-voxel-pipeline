"""E6-2 雪・吹雪の比較とカメラ移動連番を新規出力先へ生成する。"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-2-review"
SOURCE = ROOT / "outputs/srpg_mountain_30x30/srpg_mountain_30x30_2chars.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
FRAMES = 80
FPS = 10
CAM_START = "13,0.8,14"
CAM_END = "21,0.8,20"

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
OUT.mkdir(parents=True, exist_ok=True)

SCENARIOS = {
    "off": {"snow": 0.0},
    "light": {"snow": 0.25},
    "medium": {"snow": 0.58},
    "blizzard": {"snow": 1.0, "wind_speed": 8, "wind_yaw": 25},
}

def capture(name, initial, transitions=None, weather_off=False):
    scene = OUT / f"{name}.scene"
    scene.write_bytes(SOURCE.read_bytes())
    config = {"schema_version": 1, "environment": "outdoor", "initial": initial}
    if transitions:
        config["transitions"] = transitions
    Path(f"{scene}.weather.json").write_text(json.dumps(config), encoding="utf-8")
    command = [str(VIEWER), "--scene", str(scene), "--envfx", "1", "--no-hud",
               "--ortho", "12", "--dof", "0", "--haze", "--cam-target", CAM_START,
               "--capture-pan-end", CAM_END, "--capture-ortho-end", "7.5",
               "--capture-seq", str(FRAMES), "--capture-fps", str(FPS),
               "--out-dir", str(OUT / name), "--out", str(OUT / f"{name}.png")]
    if weather_off:
        command.append("--weather-off")
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

for name, initial in SCENARIOS.items():
    capture(name, initial, weather_off=name == "off")

transition = [
    {"time": 0.5, "duration": 1.0, "target": {"snow": 0.55, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 2.0, "duration": 1.5, "target": {"snow": 1.0, "wind_speed": 8, "wind_yaw": 25}},
    {"time": 5.2, "duration": 1.4, "target": {"snow": 0.0, "wind_speed": 4, "wind_yaw": 25}},
]
capture("transition", {"snow": 0.0, "wind_speed": 4, "wind_yaw": 25}, transition)

labels = (("OFF", "WEAK"), ("MEDIUM", "BLIZZARD"))
comparison = []
for index in range(FRAMES):
    canvas = Image.new("RGB", (1920, 1120), "#111820")
    draw = ImageDraw.Draw(canvas)
    for slot, (name, label) in enumerate(zip(("off", "light", "medium", "blizzard"), sum((list(row) for row in labels), []))):
        image = Image.open(OUT / name / f"frame_{index:06}.png").convert("RGB")
        image = image.resize((960, 540), Image.Resampling.LANCZOS)
        x, y = (slot % 2) * 960, (slot // 2) * 560
        canvas.paste(image, (x, y + 25))
        draw.text((x + 12, y + 7), label, fill="white")
    comparison.append(canvas.quantize(colors=192))
comparison[0].save(OUT / "snow_strength_comparison.gif", save_all=True,
                    append_images=comparison[1:], duration=100, loop=0, optimize=True)

transition_frames = [Image.open(OUT / "transition" / f"frame_{i:06}.png").convert("RGB").quantize(colors=192)
                     for i in range(FRAMES)]
transition_frames[0].save(OUT / "snow_blizzard_clear_transition.gif", save_all=True,
                          append_images=transition_frames[1:], duration=100, loop=0, optimize=True)

(OUT / "README.md").write_text(
    """# E6-2 雪・吹雪の総合検品キャプチャ

- `snow_strength_comparison.gif`: OFF / 弱 / 中 / 強を4分割で比較する8秒・10fpsの映像。全条件で山岳の同じカメラ移動とズームを使う。
- `snow_blizzard_clear_transition.gif`: OFFから雪、中盤の吹雪、晴天への終端までを示す8秒・10fpsの映像。
- 各フレームPNG、scene、weather JSONを同じディレクトリに保存する。
- 元シーンは既存の `srpg_mountain_30x30_2chars.scene`。再生成先は空の新規ディレクトリを指定する。

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e6_2_snow.py outputs\\envfx\\e6\\e6-2-review-next
```

雪片はシーン深度で遮蔽する。降雪とHazeは屋外天候設定で評価し、OFFのみ `--weather-off` を使う。
""", encoding="utf-8")
