"""屋根と露天地面の雨を同条件で連番撮影する。"""
import json
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1]
build = root / "outputs/envfx/e6/e6-1/shelter-check"
out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else build / "capture"
out.mkdir(parents=True, exist_ok=False)
exe = build / "quarter_viewer.exe"
scene_text = "".join(
    f"outputs/srpg_harbor_town_v3/glb/terrain_c{x}_r{z}.glb {x+1} 0 {z+1} 0 1 0 0 0\n"
    for x in (3, 6, 9) for z in (6, 9, 12)
)
scene_text += "outputs/srpg_harbor_town_v3/glb/stall_red.glb 7 0 10.5 0 1 0 0 0\n"
for name, sheltered in (("unprotected", False), ("sheltered", True)):
    scene = out / f"{name}.scene"
    if scene.exists():
        raise FileExistsError(scene)
    scene.write_text(scene_text, encoding="utf-8")
    config = {"schema_version": 1, "environment": "outdoor", "initial": {"rain": 1},
              "grounds": [{"min_x": 2.5, "max_x": 11.5, "min_z": 8, "max_z": 12, "y": 0}]}
    if sheltered:
        config["shelters"] = [{"min": [5.5, -0.1, 9.65], "max": [8.5, 2.25, 11.42]}]
    Path(str(scene) + ".weather.json").write_text(json.dumps(config), encoding="utf-8")
    subprocess.run([str(exe), "--scene", str(scene), "--envfx", "1", "--no-hud", "--ortho", "7",
                    "--cam-target", "7,0.7,10.5", "--capture-seq", "60", "--capture-fps", "10",
                    "--out-dir", str(out / name), "--out", str(out / f"{name}.png")], cwd=root, check=True)

frames = []
for i in range(60):
    canvas = Image.new("RGB", (1280, 380), "#15202a")
    draw = ImageDraw.Draw(canvas)
    for n, name in enumerate(("unprotected", "sheltered")):
        with Image.open(out / name / f"frame_{i:06}.png") as im:
            canvas.paste(im.convert("RGB").resize((640, 360)), (n * 640, 20))
        draw.text((n * 640 + 8, 4), name.upper(), fill="white")
    frames.append(canvas.quantize(colors=128))
frames[0].save(out / "shelter_comparison.gif", save_all=True, append_images=frames[1:], duration=100, loop=0, optimize=True)
