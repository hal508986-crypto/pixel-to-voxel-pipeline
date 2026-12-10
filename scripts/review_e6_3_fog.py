"""E6-3 の洞窟靄、固定地表、無効条件の RGB 差分を撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-3/review"
SOURCE = ROOT / "outputs/drpg_cave_60x60/drpg_cave_60x60.scene"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
TARGET = "9,0.8,15"
ORTHO = "12"
PITCH = "38"
TIME = "0.91"
FOG = {"reference_visibility_m": 45.0, "height_min_m": 0.1, "height_max_m": 1.8,
       "base_height_m": 0.0, "color": [0.22, 0.28, 0.40]}

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
if not VIEWER.is_file() or not SOURCE.is_file():
    raise SystemExit("ビューワーまたは洞窟シーンが見つかりません")
OUT.mkdir(parents=True, exist_ok=True)


def make_scene(name: str, density: float) -> Path:
    scene = OUT / f"{name}.scene"
    shutil.copy2(SOURCE, scene)
    config = {"schema_version": 1, "environment": "cave", "initial": {"fog": density}, "fog_layer": FOG}
    Path(f"{scene}.weather.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return scene


def capture(name: str, scene: Path, *, yaw: float = 35, haze: bool = True,
            target: str = TARGET, ortho: str = ORTHO, extra=()) -> Path:
    frame_dir = OUT / f"frames_{name}"
    command = [str(VIEWER), "--scene", str(scene), "--envfx", "1", "--envfx-time", TIME,
               "--wind-speed", "0", "--wind-yaw", "0", "--ortho", ortho,
               "--cam-target", target, "--cam-yaw", str(yaw), "--cam-pitch", PITCH,
               "--dof", "0", "--capture-seq", "1", "--capture-fps", "1",
               "--out-dir", str(frame_dir), *extra]
    if haze:
        command.append("--haze")
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    source = frame_dir / "frame_000000.png"
    result = OUT / f"{name}.png"
    shutil.copy2(source, result)
    return result


enabled_scene = make_scene("cave_fog_on", 0.65)
disabled_scene = make_scene("cave_fog_zero", 0.0)
fog_on = capture("cave_fog_on", enabled_scene)
baseline = capture("cave_fog_weather_off", enabled_scene, extra=("--weather-off",))
zero = capture("cave_fog_density_zero", disabled_scene)
haze_off = capture("cave_fog_haze_off", enabled_scene, haze=False)
haze_off_zero = capture("cave_fog_haze_off_zero", disabled_scene, haze=False)
envfx_off = capture("cave_fog_envfx_off", enabled_scene, extra=("--envfx", "0"))
envfx_off_zero = capture("cave_fog_envfx_off_zero", disabled_scene, extra=("--envfx", "0"))
near_party = capture("cave_fog_near_party", enabled_scene, target="12,1,48", ortho="9")


def rgb_delta(path: Path, reference: Path) -> dict:
    a = Image.open(path).convert("RGB")
    b = Image.open(reference).convert("RGB")
    diff = ImageChops.difference(a, b)
    extrema = diff.getextrema()
    return {"size": list(a.size), "changed_pixels": sum(1 for p in diff.getdata() if p != (0, 0, 0)),
            "max_channel_delta": max(pair[1] for pair in extrema)}


rgb = {"fog_enabled": rgb_delta(fog_on, baseline),
       "density_zero": rgb_delta(zero, baseline),
       "weather_off": rgb_delta(baseline, zero),
       "haze_off": rgb_delta(haze_off, haze_off_zero),
       "envfx_off": rgb_delta(envfx_off, envfx_off_zero)}
(OUT / "rgb_comparison.json").write_text(json.dumps(rgb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

# 同じワールド靄を固定したままカメラ方位だけを回し、地表追従の有無を動画化する。
rotation = []
for index in range(12):
    yaw = 35 + index * 6
    frame = capture(f"rotation_{index:02d}", enabled_scene, yaw=yaw)
    image = Image.open(frame).convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (640, 384), "#111820")
    canvas.paste(image, (0, 24))
    ImageDraw.Draw(canvas).text((12, 6), f"CAMERA YAW {yaw:.0f}deg  |  WORLD-SPACE FOG", fill="white")
    rotation.append(canvas.quantize(colors=128))
rotation[0].save(OUT / "cave_fog_camera_rotation.gif", save_all=True,
                 append_images=rotation[1:], duration=500, loop=0, optimize=True)

comparison = []
for index in range(10):
    source = baseline if index % 2 == 0 else fog_on
    image = Image.open(source).convert("RGB").resize((640, 360), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (640, 384), "#111820")
    canvas.paste(image, (0, 24))
    label = "FOG OFF" if index % 2 == 0 else "FOG ON"
    ImageDraw.Draw(canvas).text((12, 6), f"{label}  |  SAME CAVE / CAMERA / TIME", fill="white")
    comparison.append(canvas.quantize(colors=128))
comparison[0].save(OUT / "cave_fog_on_off.gif", save_all=True,
                   append_images=comparison[1:], duration=600, loop=0, optimize=True)

(OUT / "README.md").write_text(
    "# E6-3 洞窟の霧レビュー\n\n"
    "- `cave_fog_camera_rotation.gif`: 60x60 洞窟マップでカメラ方位を回る6秒・2fpsの動画。水場と発光鉱石を含む。\n"
    "- `cave_fog_on_off.gif`: 同じ洞窟・時刻・カメラの霧OFF/ONを交互に見せる6秒・10コマの比較。\n"
    "- `cave_fog_on.png`: 水場と発光鉱石を含む低い霧層の画像。`cave_fog_near_party.png` は近景キャラ・輪郭・HUDの確認用。\n"
    "- `rgb_comparison.json`: 密度0・weather-off・Haze OFF・EnvFX OFF の同時刻ON/OFF RGB画素差を記録。\n"
    "- すべて `--envfx-time 0.91 --wind-speed 0 --wind-yaw 0`、同じカメラ・同じシーンで撮影。\n"
    "- 各視点の原寸PNGと sidecar は `frames_*`、`cave_fog_*.scene` に保存。\n\n"
    "再生成は空の出力先に対して行う。`python scripts/review_e6_3_fog.py <空の出力先>`\n",
    encoding="utf-8")
