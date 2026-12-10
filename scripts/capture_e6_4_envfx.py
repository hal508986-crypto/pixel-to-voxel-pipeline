"""E6-4 の代表シーンと複合天候遷移を新しい出力先へ撮影する。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "outputs/envfx/e6/e6-4"
VIEWER = ROOT / "viewer/build/quarter_viewer.exe"
FRAMES = 80
FPS = 10

SCENES = {
    "close_combo": ROOT / "outputs/envfx/scenes/combo_close_envfx_e5b0.scene",
    "field30": ROOT / "outputs/envfx/scenes/field_30x30_envfx.scene",
    "field30_dry": ROOT / "outputs/envfx/scenes/field_30x30_envfx.scene",
    "field60": ROOT / "outputs/envfx/scenes/field_60x60_envfx_e5b0.scene",
    "cave60": ROOT / "outputs/envfx/scenes/cave_60x60_envfx.scene",
}

if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit(f"出力先に既存ファイルがあります: {OUT}")
if not VIEWER.exists():
    raise SystemExit(f"ビューワーがありません: {VIEWER}。viewer/build.ps1 でビルドしてください")
OUT.mkdir(parents=True, exist_ok=True)


def copy_scene(key, name=None):
    target = OUT / "scenes" / f"{name or key}.scene"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SCENES[key], target)
    return target


def capture(key, initial, transitions=None, sequence=False, weather_off=False,
            cam_target="15,0.8,15", ortho=24, scene_name=None, fixed_time=None):
    scene = copy_scene(key, scene_name)
    config = {"schema_version": 1, "environment": "cave" if key == "cave60" else "outdoor",
              "initial": initial}
    if transitions:
        config["transitions"] = transitions
    Path(f"{scene}.weather.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tag = f"{key}_{'off' if weather_off else 'on'}"
    command = [str(VIEWER), "--scene", str(scene), "--envfx", "1", "--haze",
               "--dof", "0", "--ortho", str(ortho),
               "--cam-target", cam_target, "--out", str(OUT / f"{tag}.png")]
    if fixed_time is not None and not sequence:
        command += ["--envfx-time", str(fixed_time)]
    if weather_off:
        command.append("--weather-off")
    if sequence:
        command += ["--capture-pan-end", "16,0.8,15", "--capture-ortho-end", "24",
                    "--capture-seq", str(FRAMES), "--capture-fps", str(FPS),
                    "--out-dir", str(OUT / "composite_transition")]
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    if not sequence:
        return
    shutil.copy2(OUT / "composite_transition" / "frame_000000.png",
                 OUT / "composite_transition_first.png")
    # 既存連番に yaw 操作はない。回転GIFは既存洞窟検品画像を同梱して補う。


clear_to_rain = [
    {"time": 0.6, "duration": 1.0, "target": {"rain": 0.72, "fog": 0.25, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 1.7, "duration": 0.8, "target": {"rain": 0.72, "fog": 0.55, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 2.8, "duration": 0.9, "target": {"rain": 0.0, "fog": 0.0, "snow": 0.0, "wind_speed": 0, "wind_yaw": 0}},
    {"time": 3.5, "duration": 0.9, "target": {"snow": 0.58, "wind_speed": 4, "wind_yaw": 25}},
    {"time": 4.7, "duration": 1.0, "target": {"snow": 1.0, "wind_speed": 8, "wind_yaw": 25}},
    {"time": 5.8, "duration": 0.8, "target": {"snow": 1.0, "fog": 0.55, "wind_speed": 8, "wind_yaw": 25}},
    {"time": 6.8, "duration": 0.8, "target": {"snow": 0.0, "fog": 0.0, "wind_speed": 0, "wind_yaw": 0}},
]
capture("field30", {"rain": 0.0, "snow": 0.0, "fog": 0.0, "wind_speed": 0, "wind_yaw": 0},
        clear_to_rain, sequence=True, cam_target="15,0.8,15", ortho=32,
        scene_name="field30_transition")

# 各天候の代表時刻は固定カメラ・固定時刻で個別保存し、遷移GIFとは独立して判定する。
for label, time_value in (("clear_start", 0.0), ("rain_fog", 2.0),
                          ("rain_clearing", 3.1), ("snow", 4.2),
                          ("blizzard_fog", 6.2), ("clear_end", 7.8)):
    scene = copy_scene("field30", f"field30_ref_{label}")
    cfg = {"schema_version": 1, "environment": "outdoor",
           "initial": {"rain": 0.0, "snow": 0.0, "fog": 0.0,
                       "wind_speed": 0, "wind_yaw": 0}, "transitions": clear_to_rain}
    Path(f"{scene}.weather.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    subprocess.run([str(VIEWER), "--scene", str(scene), "--envfx", "1", "--haze",
                    "--dof", "0", "--envfx-time", str(time_value), "--ortho", "32",
                    "--cam-target", "15,0.8,15", "--out", str(OUT / f"ref_{label}.png")],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

# 実マップ、近景、洞窟は同じ代表時刻・カメラ条件で OFF/複合 ON の静止画を記録。
for key, target, ortho, state in (
    ("field30", "15,0.8,15", 25, {"rain": 0.55, "fog": 0.25, "wind_speed": 4, "wind_yaw": 25}),
    ("field60", "30,0.8,30", 38, {"snow": 0.75, "fog": 0.45, "wind_speed": 8, "wind_yaw": 25}),
    ("cave60", "30,0.8,30", 22, {"fog": 0.55, "wind_speed": 0, "wind_yaw": 0}),
):
    capture(key, state, weather_off=False, cam_target=target, ortho=ortho,
            scene_name=f"{key}_still_on", fixed_time=0.91)
    capture(key, state, weather_off=True, cam_target=target, ortho=ortho,
            scene_name=f"{key}_still_off", fixed_time=0.91)

# 同一乾燥時刻の真の全FX OFF対照と天候のみOFFの2経路を保存する。
dry_scene = copy_scene("field30_dry")
Path(f"{dry_scene}.weather.json").write_text(json.dumps({
    "schema_version": 1, "environment": "outdoor",
    "initial": {"rain": 0, "snow": 0, "fog": 0, "wind_speed": 0, "wind_yaw": 0},
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
for tag, flags in (("weather_only_off", ("--envfx", "1", "--weather-off")),
                   ("all_fx_off", ("--envfx", "0")),
                   ("all_fx_off_weather_off", ("--envfx", "0", "--weather-off"))):
    command = [str(VIEWER), "--scene", str(dry_scene), "--dof", "0", "--outline-mode", "off",
               "--envfx-time", "0.91", "--ortho", "25", "--cam-target", "14.5,0.8,14.5",
               "--out", str(OUT / f"dry_{tag}.png"), *flags]
    subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

# 強い天候設定が残っていても --envfx 0 で全FXが止まることを同一条件で比較。
wet_scene = copy_scene("field30", "field30_alloff_wet")
Path(f"{wet_scene}.weather.json").write_text(json.dumps({
    "schema_version": 1, "environment": "outdoor",
    "initial": {"rain": 1.0, "snow": 0.0, "fog": 0.8,
                "wind_speed": 10, "wind_yaw": 25},
}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
bare_scene = OUT / "scenes" / "field30_alloff_no_sidecar.scene"
shutil.copy2(SCENES["field30"], bare_scene)
for tag, scene_arg in (("wet_all_fx_off", wet_scene),
                       ("no_sidecar_all_fx_off", bare_scene)):
    subprocess.run([str(VIEWER), "--scene", str(scene_arg), "--envfx", "0",
                    "--dof", "0", "--outline-mode", "off", "--envfx-time", "0.91",
                    "--ortho", "25", "--cam-target", "14.5,0.8,14.5",
                    "--out", str(OUT / f"{tag}.png")], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL)

frames = [Image.open(OUT / "composite_transition" / f"frame_{i:06}.png").convert("RGB")
          .resize((640, 360), Image.Resampling.LANCZOS).quantize(colors=128)
          for i in range(FRAMES)]
frames[0].save(OUT / "composite_transition_8s.gif", save_all=True,
               append_images=frames[1:], duration=100, loop=0, optimize=True)

# 既存の E6-3 洞窟回転GIFを複製し、カメラ回転の既検品を参照できるようにする。
source_rotation = ROOT / "outputs/envfx/e6/e6-3/review-final/cave_fog_camera_rotation.gif"
if source_rotation.exists():
    shutil.copy2(source_rotation, OUT / "cave_camera_rotation.gif")

(OUT / "README.md").write_text(
    """# E6-4 複合天候シーン

- `composite_transition_8s.gif`: 30×30マップで晴れ→雨＋霧→雨の収束→通常雪→吹雪＋霧→晴れ。8秒、10fps、640×360。連番時刻は0秒から進み、カメラは中央の主役を保って緩くズームする。
- `ref_*.png`: 固定視点の晴れ・雨＋霧・雨収束・雪・吹雪＋霧・晴れの参照画像。各PNGはsidecar遷移の指定時刻を固定して撮る。
- `field30_on.png` / `field60_on.png`: 30×30雨＋霧、60×60吹雪＋霧。`*_off.png` は同じ天候sidecarの `--weather-off` 対照。
- `cave60_on.png` / `cave60_off.png`: 洞窟の低い靄と真の天候OFF。
- `wet_all_fx_off.png` と `no_sidecar_all_fx_off.png`: 強い雨・霧・風 sidecar あり／なしを同時刻・同画角の `--envfx 0` で比較。
- `near_*.png` と `e5b2_wind_rain_2.4s.gif`: 実マップ近景と、E5b-2風対応の麦・旗・樹木を含む雨＋霧＋風の固定カメラ確認。
- 元シーンは `outputs/envfx/scenes/` の E5b-0 複合、30×30、60×60、洞窟シーン。既存 E5b-2 草・麦・旗の個別検証は E6-4 レポートで参照する。
- 連番は1280×720、80枚。カメラは全景から中央へ寄る。回転GIFは既存 E6-3 洞窟カメラ回転成果を参照。

再生成は空の出力先を指定:

```powershell
.\\viewer\\build.ps1
.\\.venv\\Scripts\\python.exe scripts\\capture_e6_4_envfx.py outputs\\envfx\\e6\\e6-4-next
.\\.venv\\Scripts\\python.exe scripts\\capture_e6_4_closeups.py outputs\\envfx\\e6\\e6-4-next
```
""", encoding="utf-8")
