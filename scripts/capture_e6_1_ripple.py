"""既存 E4 湖面タイルで、雨と受け面 waters の有無だけを比較する。"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-1/ripple-water"
OUT.mkdir(parents=True, exist_ok=False)
FIXTURES = ROOT / "outputs/envfx/fixtures"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
FRAMES = 60
FPS = 10

# 水面は 3x3 の湖と既存の岸タイル。岸タイルの上に波紋が広がらないことも見る。
scene_rows = ["# GLB x y z rotY scale outline clip anim_frac"]
for z in (-1, 0, 1):
    for x in (-1, 0, 1):
        scene_rows.append(f"{FIXTURES.as_posix()}/envfx_lake_water_deep.glb {x} 0 {z} 0 1 0 0 0")
for x in (-2, 2):
    for z in (-1, 0, 1):
        rotation = 0 if x < 0 else 180
        scene_rows.append(f"{FIXTURES.as_posix()}/envfx_lake_water_shore_straight.glb {x} 0 {z} {rotation} 1 0 0 0")
for z in (-2, 2):
    for x in (-1, 0, 1):
        rotation = 90 if z < 0 else 270
        scene_rows.append(f"{FIXTURES.as_posix()}/envfx_lake_water_shore_straight.glb {x} 0 {z} {rotation} 1 0 0 0")

config_base = {"schema_version": 1, "environment": "outdoor", "initial": {"rain": 0.72}}
waters = [{"min_x": -2.5, "max_x": 2.5, "min_z": -2.5, "max_z": 2.5, "y": -1.0 / 6.0}]
for name, with_water in (("without_waters", False), ("with_waters", True)):
    scene = OUT / f"{name}.scene"
    scene.write_text("\n".join(scene_rows) + "\n", encoding="utf-8")
    config = dict(config_base)
    if with_water:
        config["waters"] = waters
    Path(str(scene) + ".weather.json").write_text(json.dumps(config), encoding="utf-8")
    cmd = [str(VIEWER), "--scene", str(scene), "--envfx", "1", "--no-hud",
           "--ortho", "4.5", "--cam-target", "0,-0.05,0", "--capture-seq", str(FRAMES),
           "--capture-fps", str(FPS), "--out-dir", str(OUT / name), "--out", str(OUT / f"{name}.png")]
    with (OUT / f"{name}.log").open("w", encoding="utf-8") as log:
        subprocess.run(cmd, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT)

has_ripple_difference = False
for i in range(FRAMES):
    with Image.open(OUT / "without_waters" / f"frame_{i:06}.png") as without, \
         Image.open(OUT / "with_waters" / f"frame_{i:06}.png") as with_water:
        has_ripple_difference |= ImageChops.difference(without.convert("RGB"), with_water.convert("RGB")).getbbox() is not None
if not has_ripple_difference:
    raise RuntimeError("waters の有無による画素差がありません")

frames = []
for i in range(FRAMES):
    canvas = Image.new("RGB", (1280, 720), "#111820")
    draw = ImageDraw.Draw(canvas)
    for x, name, label in ((0, "without_waters", "雨・watersなし"), (640, "with_waters", "雨・watersあり")):
        with Image.open(OUT / name / f"frame_{i:06}.png") as source:
            frame = source.convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
        canvas.paste(frame, (x, 24))
        draw.text((x + 10, 7), label, fill="white")
    frames.append(canvas.quantize(colors=96))

gif_path = OUT / "water_ripple_comparison_720p.gif"
frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=100,
               loop=0, optimize=True)
if gif_path.stat().st_size > 10 * 1024 * 1024:
    frames = [frame.quantize(colors=48) for frame in frames]
    frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=100,
                   loop=0, optimize=True)
if gif_path.stat().st_size > 10 * 1024 * 1024:
    raise RuntimeError("比較 GIF が10 MiBを超えました")

# 少数フレームで屋根遮蔽、滝カーテン、EnvFX OFF の経路も確認できるよう残す。
checks = {
    "roof_blocked": (scene_rows, {**config_base, "waters": waters,
        "shelters": [{"min": [-4, 0, -4], "max": [4, 3, 4]}]}, 1, 4.5),
    "waterfall": (["# GLB x y z rotY scale outline clip anim_frac",
        f"{FIXTURES.as_posix()}/envfx_river_waterfall.glb 0 0 0 0 1 0 0 0"],
        {**config_base, "waters": [{"min_x": -1, "max_x": 1, "min_z": -1, "max_z": 1, "y": 0.0}]}, 1, 4.5),
    "fx_off": (scene_rows, {**config_base, "waters": waters}, 0, 4.5),
    "far_variant": (scene_rows, {**config_base, "waters": waters}, 1, 52.0),
}
for name, (rows, config, envfx_enabled, ortho) in checks.items():
    scene = OUT / f"{name}.scene"
    scene.write_text("\n".join(rows) + "\n", encoding="utf-8")
    Path(str(scene) + ".weather.json").write_text(json.dumps(config), encoding="utf-8")
    cmd = [str(VIEWER), "--scene", str(scene), "--envfx", str(envfx_enabled), "--no-hud",
           "--ortho", str(ortho), "--cam-target", "0,-0.05,0", "--capture-seq", "1",
           "--capture-fps", str(FPS), "--out-dir", str(OUT / name), "--out", str(OUT / f"{name}.png")]
    with (OUT / f"{name}.log").open("w", encoding="utf-8") as log:
        subprocess.run(cmd, cwd=ROOT, check=True, stdout=log, stderr=subprocess.STDOUT)
readme = """# E6-1 水面波紋キャプチャ

- `water_ripple_comparison_720p.gif`: 6秒、10 fps、1280×720。左は雨・watersなし、右は同じ雨・watersあり。
- `without_waters/` と `with_waters/`: 比較元の60枚ずつの生PNG。
- `roof_blocked/`, `waterfall/`, `far_variant/`, `fx_off/`: 遮蔽・滝・遠景シェーダー・EnvFX OFF の単一フレーム確認。
- 各条件の `.scene`、`.weather.json` と `.log` を同じ階層に保存。

再生成は `scripts/capture_e6_1_ripple.py` を未使用の出力先へ実行する。
"""
(OUT / "README.md").write_text(readme, encoding="utf-8")
print(f"GIF: {gif_path} ({gif_path.stat().st_size} bytes, {FRAMES / FPS:.1f} s)")
