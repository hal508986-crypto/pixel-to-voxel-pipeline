r"""シスター（回復・神聖魔法職, 3頭身）を GLB 出力・Khronos 検証し、
4面図・祈り/詠唱ストリップ・全8ジョブ勢揃いラインナップ・回復/加護/聖光VFX付きブラウザビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_sister.py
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
    from .procedural_sister import INDEX, PALETTE, build_sister_parts
else:
    from export_scene_viewer import build_viewer_html
    from humanoid_base3h import TILE_VOX
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb
    from procedural_sister import INDEX, PALETTE, build_sister_parts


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
        "--subtitle", f"3-Head Universal Base | Cleric & Holy VFX | pose {frac:.0%}",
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


def build_sister_scene(scene_dir: Path, anim_cfg: dict):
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

    vfx_cfg = dict(anim_cfg["clips"]["HealCast"]["vfx"])
    vfx_cfg["clip"] = "HealCast"
    units = [
        {
            "id": "sister",
            "glb": "../glb/sister.glb",
            "x": 0.0, "y": 0.0, "z": -1.0, "yaw": 0.0, "scale": 1.0,
            "clips": ["HealCast", "Idle", "Walk", "Pray"],
            "vfx": vfx_cfg,
        },
    ]
    ally_glb = OUTPUTS / "heavy_knight" / "glb" / "heavy_knight.glb"
    if ally_glb.exists():
        units.append({
            "id": "ally_knight",
            "glb": "../../heavy_knight/glb/heavy_knight.glb",
            "x": 0.0, "y": 0.0, "z": 1.2, "yaw": -32.0, "scale": 1.0,
            "clips": ["Idle"],
        })

    title = "シスター (3頭身) & 神聖回復VFX (ヒール・聖なる加護・聖光)"
    layout = {
        "title": title,
        "width": 5,
        "depth": 6,
        "assets": assets,
        "placements": placements,
        "units": units,
        "viewer": {
            "bg": 0x161b2a,
            "hemi_sky": 0xf2f7ff,
            "hemi_ground": 0x4b4760,
            "hemi_intensity": 1.04,
            "sun_intensity": 1.28,
            "rim_intensity": 0.38,
            "tx": 0.0, "ty": 1.05, "tz": 0.15,
            "yaw": 52, "pitch": 22,
            "frustum": 2.95, "zoom": 1.0, "warmup": 1.38,
        },
    }
    (scene_dir / "layout.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    html = build_viewer_html(scene_dir, title, stage_height=490)
    (scene_dir / "viewer.html").write_text(html, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-renders", action="store_true")
    args = parser.parse_args()

    skel_cfg = json.loads((CONFIG / "sister_skeleton.json").read_text(encoding="utf-8"))
    anim_cfg = json.loads((CONFIG / "sister_animations.json").read_text(encoding="utf-8"))
    bones = skel_cfg["bones"]
    clips = build_clips_from_config(anim_cfg)
    vpm = float(skel_cfg.get("vox_per_meter", 70.0))

    parts = build_sister_parts(INDEX)
    out_dir = OUTPUTS / "sister"
    glb = out_dir / "glb" / "sister.glb"
    metrics = export_rigged_humanoid_glb(
        glb, parts, PALETTE, INDEX, bones, clips,
        vox_per_meter=vpm, tile_vox=TILE_VOX,
    )
    print(json.dumps({"sister": metrics}, indent=2), flush=True)

    build_sister_scene(out_dir / "scene", anim_cfg)

    if not args.no_renders:
        renders = out_dir / "renders"
        renders.mkdir(parents=True, exist_ok=True)
        idx = {name: i for i, name in enumerate(clips)}
        ty, o = 0.86, 2.15
        for name, clip, frac, yaw, pitch, ortho in (
            ("front", "Idle", 0.0, 0, 5, o),
            ("left", "Idle", 0.0, 90, 5, o),
            ("back", "Idle", 0.0, 180, 5, o),
            ("right", "Idle", 0.0, -90, 5, o),
            ("quarter", "Idle", 0.0, 28, 20, o + 0.14),
        ):
            _capture(renders, name, [glb], idx[clip], frac, yaw, pitch, f"0,{ty},0", ortho, f"Sister | {name}")
        _compose_strip(renders, [("front", "Front"), ("left", "Left"), ("back", "Back"), ("right", "Right")], "four_view_sheet.png")

        combat_shots = (
            ("pray", "Pray", 24 / 48.0, "1. Pray"),
            ("heal_charge", "HealCast", 18 / 72.0, "2. Invoke Prayer"),
            ("heal_release", "HealCast", 26 / 72.0, "3. Raise Holy Staff"),
        )
        panels = []
        for key, clip_name, frac, label in combat_shots:
            _capture(renders, key, [glb], idx[clip_name], frac, 32, 18, f"0,{ty + 0.06},0.06", o + 0.45, f"Sister | {label}")
            panels.append((key, label))
        _compose_strip(renders, panels, "combat_strip.png", crop=(300, 65, 980, 690))

        all8 = [
            OUTPUTS / "swordswoman" / "glb" / "swordswoman.glb",
            OUTPUTS / "archer" / "glb" / "archer.glb",
            OUTPUTS / "mage" / "glb" / "mage.glb",
            OUTPUTS / "heavy_knight" / "glb" / "heavy_knight.glb",
            OUTPUTS / "spearman" / "glb" / "spearman.glb",
            OUTPUTS / "axe_warrior" / "glb" / "axe_warrior.glb",
            OUTPUTS / "thief" / "glb" / "thief.glb",
            glb,
        ]
        if all(p.exists() for p in all8):
            _capture(
                renders, "all8_roster_lineup", all8, 0, 0.0, 16, 15, "0,0.88,0", 6.50,
                "3-Head Universal Base All-Stars (8 Jobs): Sword | Archer | Mage | Knight | Spear | Axe | Thief | Sister",
                ("--spacing", "1.14"),
            )


if __name__ == "__main__":
    main()
