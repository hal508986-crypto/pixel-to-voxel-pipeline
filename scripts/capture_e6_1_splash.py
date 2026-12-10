"""港町の固定近景で地面飛沫の有無を比較する。出力先は新規ディレクトリ。"""
import json
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageChops

root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=False)
scene_text = "".join(
    f"outputs/srpg_harbor_town_v3/glb/terrain_c{x}_r{z}.glb {x+1} 0 {z+1} 0 1 0 0 0\n"
    for x in (3, 6, 9) for z in (6, 9, 12)
)
for name in ("without_ground", "with_ground"):
    scene = out / f"{name}.scene"
    scene.write_text(scene_text, encoding="utf-8")
    config = {"schema_version": 1, "environment": "outdoor", "initial": {"rain": 1}}
    if name == "with_ground":
        config["grounds"] = [{"min_x": 2.5, "max_x": 11.5, "min_z": 8, "max_z": 12, "y": 0}]
    Path(str(scene) + ".weather.json").write_text(json.dumps(config), encoding="utf-8")
    subprocess.run([str(root / "viewer/build/quarter_viewer.exe"), "--scene", str(scene),
                    "--envfx", "1", "--no-hud", "--ortho", "7", "--cam-target", "7,0.7,10.5",
                    "--capture-seq", "60", "--capture-fps", "10", "--out-dir", str(out / name),
                    "--out", str(out / f"{name}.png")], cwd=root, check=True)

frames = []
for i in range(60):
    name = "with_ground" if (i // 10) % 2 else "without_ground"
    with Image.open(out / name / f"frame_{i:06}.png") as image:
        frame = image.convert("RGB")
    ImageDraw.Draw(frame).text((15, 15), name.upper(), fill="white", stroke_width=1, stroke_fill="black")
    frames.append(frame.quantize(colors=96))
frames[0].save(out / "splash_comparison_720p.gif", save_all=True, append_images=frames[1:],
               duration=100, loop=0, optimize=True)
for i in range(60):
    with Image.open(out / "without_ground" / f"frame_{i:06}.png") as a, Image.open(out / "with_ground" / f"frame_{i:06}.png") as b:
        diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
        if diff.getbbox():
            b.save(out / "splash_sample.png")
            diff.save(out / "splash_difference.png")
            b.crop((610, 370, 750, 480)).resize((1120, 880), Image.Resampling.NEAREST).save(out / "splash_crop.png")
            break
