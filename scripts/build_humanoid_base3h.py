r"""3頭身面取りブロック汎用素体（feminine / athletic）を GLB 出力し、4面図・女剣士比較・モーション検証・ビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_humanoid_base3h.py
出力:
  outputs/humanoid_base3h/glb/humanoid_base3h.glb (feminine 標準)
  outputs/humanoid_base3h/glb/humanoid_base3h_athletic.glb (athletic)
  outputs/humanoid_base3h/renders/four_view_sheet.png
  outputs/humanoid_base3h/renders/comparison_base_vs_swordswoman.png
  outputs/humanoid_base3h/renders/motion_strip.png
  outputs/humanoid_base3h/scene/viewer.html
"""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

if __package__:
    from .export_scene_viewer import build_viewer_html
    from .humanoid_base3h import BASE_INDEX, BASE_PALETTE, TILE_VOX, build_humanoid_base_parts
    from .humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
else:
    from export_scene_viewer import build_viewer_html
    from humanoid_base3h import BASE_INDEX, BASE_PALETTE, TILE_VOX, build_humanoid_base_parts
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs"
OUTPUTS = ROOT / "outputs"
OUTPUT = OUTPUTS / "humanoid_base3h"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
TITLE = "3頭身 汎用素体 (humanoid_base3h)"


def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", "Universal 3-Head Humanoid Base | " + name.replace("_", " "),
        "--subtitle", f"Chamfered 2-Vox Standard | 1 tile = 1.0 m | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    if not out.is_file() or not out.stat().st_size:
        raise RuntimeError(f"実機キャプチャに失敗しました: {out}")


def _compose_strip(renders: Path, panels, out_name: str, crop=(350, 75, 930, 685)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(renders / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(renders / out_name)


def build_scene(scene_dir: Path):
    scene_dir.mkdir(parents=True, exist_ok=True)
    floor_a = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor.glb"
    floor_b = OUTPUTS / "srpg_demon_castle_v2" / "glb" / "demon_floor_alt.glb"
    assets, placements = [], []
    if floor_a.exists() and floor_b.exists():
        assets = [
            {"id": "floor_a", "glb": "../../srpg_demon_castle_v2/glb/demon_floor.glb"},
            {"id": "floor_b", "glb": "../../srpg_demon_castle_v2/glb/demon_floor_alt.glb"},
        ]
        for gx in range(-2, 3):
            for gz in range(-1, 3):
                placements.append({
                    "asset": "floor_a" if (gx + gz) % 2 == 0 else "floor_b",
                    "x": gx, "y": 0.0, "z": gz, "yaw": ((gx * 3 + gz) % 4) * 90,
                })
    layout = {
        "title": TITLE,
        "width": 5,
        "depth": 4,
        "assets": assets,
        "placements": placements,
        "units": [
            {
                "id": "base_feminine",
                "glb": "../glb/humanoid_base3h.glb",
                "x": -0.65, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
                "clips": ["Idle", "Walk", "Run", "Jump"],
            },
            {
                "id": "base_athletic",
                "glb": "../glb/humanoid_base3h_athletic.glb",
                "x": 0.65, "y": 0.0, "z": 0.0, "yaw": 0.0, "scale": 1.0,
                "clips": ["Idle", "Walk", "Run", "Jump"],
            },
        ],
        "viewer": {
            "bg": 0x1b1e2c,
            "hemi_sky": 0xfff8f0,
            "hemi_ground": 0x5c5268,
            "hemi_intensity": 1.12,
            "sun_intensity": 1.38,
            "rim_intensity": 0.35,
            "tx": 0.0, "ty": 0.78, "tz": 0.0,
            "yaw": 24, "pitch": 18,
            "frustum": 2.05, "zoom": 1.0, "warmup": 0.0,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, TITLE, stage_height=520)
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def capture_base(fem_glb: Path, ath_glb: Path, renders: Path, clips: dict):
    renders.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    shots = (
        ("front", "Idle", 0.0, 0, 5, "0,0.78,0", 1.95),
        ("left", "Idle", 0.0, 90, 5, "0,0.78,0", 1.95),
        ("back", "Idle", 0.0, 180, 5, "0,0.78,0", 1.95),
        ("right", "Idle", 0.0, -90, 5, "0,0.78,0", 1.95),
        ("walk_pose", "Walk", 0.0, 32, 18, "0,0.78,0", 2.10),
        ("run_pose", "Run", 0.0, 34, 18, "0,0.78,0", 2.15),
        ("jump_pose", "Jump", clips["Jump"]["peak"], 32, 18, "0,0.92,0", 2.35),
    )
    for name, clip, frac, yaw, pitch, target, ortho in shots:
        _capture(renders, name, [fem_glb], idx[clip], frac, yaw, pitch, target, ortho)
    _compose_strip(renders, [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")
    _compose_strip(renders, [("front", "Idle"), ("walk_pose", "Walk"), ("run_pose", "Run"), ("jump_pose", "Jump Peak")], "motion_strip.png")

    # 汎用素体（feminine / athletic）と完成ジョブ（東洋女剣士）の実寸＆体格比較ラインナップ
    lineup = [fem_glb, ath_glb]
    sw = OUTPUTS / "swordswoman" / "glb" / "swordswoman.glb"
    if sw.exists():
        lineup.append(sw)
    _capture(
        renders, "comparison_base_vs_swordswoman", lineup, idx["Idle"], 0.0, 24, 18, "0,0.82,0", 2.95,
        ("--spacing", "1.15", "--title", "Universal 3H Base (Feminine | Athletic) vs Job (East Asian Swordswoman)"),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    skel_cfg = json.loads((CONFIG / "humanoid_base3h_skeleton.json").read_text(encoding="utf-8"))
    anim_cfg = json.loads((CONFIG / "humanoid_base3h_animations.json").read_text(encoding="utf-8"))
    bones = skel_cfg["bones"]
    clips = build_clips_from_config(anim_cfg)
    vpm = float(skel_cfg.get("vox_per_meter", 70.0))

    fem_glb = OUTPUT / "glb" / "humanoid_base3h.glb"
    ath_glb = OUTPUT / "glb" / "humanoid_base3h_athletic.glb"

    metrics = {}
    for profile, out_path in (("feminine", fem_glb), ("athletic", ath_glb)):
        parts = build_humanoid_base_parts(profile, BASE_INDEX)
        metrics[profile] = export_rigged_humanoid_glb(
            out_path, parts, BASE_PALETTE, BASE_INDEX, bones, clips,
            vox_per_meter=vpm, tile_vox=TILE_VOX,
        )
    print(json.dumps(metrics, indent=2), flush=True)
    build_scene(OUTPUT / "scene")
    if not args.no_renders:
        capture_base(fem_glb, ath_glb, OUTPUT / "renders", clips)


if __name__ == "__main__":
    main()
