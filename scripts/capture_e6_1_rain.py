"""E6-1 の雨比較を新しい出力先へ生成する。"""
import json
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-1"
OUT.mkdir(parents=True, exist_ok=False)
source = ROOT / "outputs/envfx/e6/e6-0/test.scene"
scenarios = {
    "off": {"rain": 0}, "light": {"rain": 0.25},
    "rain": {"rain": 0.6}, "heavy": {"rain": 1},
    "transition": {"rain": 0},
}
for name, initial in scenarios.items():
    scene = OUT / f"{name}.scene"
    scene.write_bytes(source.read_bytes())
    config = {"schema_version": 1, "environment": "outdoor", "initial": initial}
    if name == "transition":
        config["transitions"] = [
            {"time": 0.4, "duration": 1.5, "target": {"rain": 1}},
            {"time": 3.0, "duration": 1.5, "target": {"rain": 0}},
        ]
    Path(str(scene) + ".weather.json").write_text(json.dumps(config), encoding="utf-8")
    cmd = [str(ROOT / "viewer/build/quarter_viewer.exe"), "--scene", str(scene),
           "--envfx", "1", "--no-hud", "--ortho", "20", "--capture-seq", "50",
           "--capture-fps", "10", "--out-dir", str(OUT / name), "--out", str(OUT / f"{name}.png")]
    subprocess.run(cmd, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

frames = []
for i in range(50):
    canvas = Image.new("RGB", (1280, 750), "#111820")
    draw = ImageDraw.Draw(canvas)
    for n, name in enumerate(scenarios):
        image = Image.open(OUT / name / f"frame_{i:06}.png").convert("RGB").resize((426, 240))
        x, y = (n % 3) * 426, (n // 3) * 375
        canvas.paste(image, (x, y + 25))
        draw.text((x + 8, y + 6), name.upper(), fill="white")
    frames.append(canvas.quantize(colors=128))
frames[0].save(OUT / "rain_comparison.gif", save_all=True, append_images=frames[1:],
               duration=100, loop=0, optimize=True)

transition = [Image.open(OUT / "transition" / f"frame_{i:06}.png").convert("RGB").quantize(colors=128)
              for i in range(50)]
transition[0].save(OUT / "transition_720p.gif", save_all=True, append_images=transition[1:],
                   duration=100, loop=0, optimize=True)
