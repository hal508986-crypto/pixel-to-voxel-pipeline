r"""02_HILDE | FORMER HERO / SWORDSMAN (v3-A)（元勇者・女剣士ヒルデ, 3頭身）を GLB 出力・Khronos 検証し、
4面図・Low Guard & Blade Cleave ストリップ・01_IBUKI＆02_HILDE 主人公デュオ撮影・蒼銀一閃VFXビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_hilde.py
"""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

if __package__:
    from .export_scene_viewer import build_viewer_html
    from .humanoid_base3h import TILE_VOX
    from .humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from .procedural_hilde import INDEX, PALETTE, build_hilde_parts
else:
    from export_scene_viewer import build_viewer_html
    from humanoid_base3h import TILE_VOX
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from procedural_hilde import INDEX, PALETTE, build_hilde_parts


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs"
OUTPUTS = ROOT / "outputs"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"


def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, title: str, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title,
        "--subtitle", f"02_HILDE Former Hero (3-Head) | Broadsword & Cloak | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)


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


def build_hilde_scene(scene_dir: Path, anim_cfg: dict):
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
            for gz in range(-2, 4):
                placements.append({
                    "asset": "floor_a" if (gx + gz) % 2 == 0 else "floor_b",
                    "x": gx, "y": 0.0, "z": gz, "yaw": ((gx * 3 + gz) % 4) * 90,
                })

    vfx_cfg = dict(anim_cfg["clips"]["BladeCleave"]["vfx"])
    vfx_cfg["clip"] = "BladeCleave"
    units = [
        {
            "id": "hilde",
            "glb": "../glb/hilde.glb",
            "x": 0.0, "y": 0.0, "z": -1.1, "yaw": 0.0, "scale": 1.0,
            "clips": ["BladeCleave", "Idle", "Walk", "LowGuard"],
            "vfx": vfx_cfg,
        },
    ]

    title = "02_HILDE 元勇者ヒルデ (3頭身) & ブロードソード (蒼銀一閃・蒼十字閃)"
    layout = {
        "title": title,
        "width": 5,
        "depth": 6,
        "assets": assets,
        "placements": placements,
        "units": units,
        "viewer": {
            "bg": 0x131a29,
            "hemi_sky": 0xeaf6ff,
            "hemi_ground": 0x424d66,
            "hemi_intensity": 1.06,
            "sun_intensity": 1.32,
            "rim_intensity": 0.44,
            "tx": 0.0, "ty": 0.92, "tz": 0.20,
            "yaw": 48, "pitch": 22,
            "frustum": 3.05, "zoom": 1.0, "warmup": 1.12,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, title, stage_height=490)
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    skel_cfg = json.loads((CONFIG / "hilde_skeleton.json").read_text(encoding="utf-8"))
    anim_cfg = json.loads((CONFIG / "hilde_animations.json").read_text(encoding="utf-8"))
    bones = skel_cfg["bones"]
    clips = build_clips_from_config(anim_cfg)
    vpm = float(skel_cfg.get("vox_per_meter", 70.0))

    parts = build_hilde_parts(INDEX)
    out_dir = OUTPUTS / "hilde"
    glb = out_dir / "glb" / "hilde.glb"
    metrics = export_rigged_humanoid_glb(
        glb, parts, PALETTE, INDEX, bones, clips,
        vox_per_meter=vpm, tile_vox=TILE_VOX,
    )
    print(json.dumps({"hilde": metrics}, indent=2), flush=True)

    build_hilde_scene(out_dir / "scene", anim_cfg)

    if not args.no_renders:
        renders = out_dir / "renders"
        renders.mkdir(parents=True, exist_ok=True)
        idx = {name: i for i, name in enumerate(clips)}
        ty, o = 0.86, 2.22
        for name, clip, frac, yaw, pitch, ortho in (
            ("front", "Idle", 0.0, 0, 5, o),
            ("left", "Idle", 0.0, 90, 5, o),
            ("back", "Idle", 0.0, 180, 5, o),
            ("right", "Idle", 0.0, -90, 5, o),
            ("quarter", "Idle", 0.0, 28, 20, o + 0.14),
        ):
            _capture(renders, name, [glb], idx[clip], frac, yaw, pitch, f"0,{ty},0", ortho, f"02_HILDE | {name}")
        _compose_strip(renders, [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")

        combat_shots = (
            ("low_guard", "LowGuard", 22 / 48.0, "1. Low Guard (A)"),
            ("cleave_coil", "BladeCleave", 18 / 68.0, "2. Cleave Windup"),
            ("blade_cleave", "BladeCleave", 25 / 68.0, "3. Blade Cleave (B)"),
        )
        panels = []
        for key, clip_name, frac, label in combat_shots:
            _capture(renders, key, [glb], idx[clip_name], frac, 34, 18, f"0,{ty - 0.02},0.10", o + 0.45, f"02_HILDE | {label}")
            panels.append((key, label))
        _compose_strip(renders, panels, "combat_strip.png", crop=(300, 65, 980, 690))

        # 01_IBUKI & 02_HILDE デュオ撮影！
        ibuki_glb = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"
        if ibuki_glb.exists():
            _capture(
                renders, "hero_duo_ibuki_hilde", [ibuki_glb, glb], 0, 0.0, 22, 16, "0,0.88,0", 2.95,
                "01_IBUKI (Demon Princess) & 02_HILDE (Former Hero) | 3-Head Unified Scale",
                ("--spacing", "1.28"),
            )


if __name__ == "__main__":
    main()
