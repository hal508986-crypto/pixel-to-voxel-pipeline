r"""魔王城の玉座の間（v2）に 96vox リグ付きボスドラゴン（7クリップ＋案B炎ブレスVFX）を統合したシーンとビューワーを生成する。

使い方:
  .\.venv\Scripts\python.exe scripts\build_demon_castle_boss_scene.py
出力:
  outputs/dragon_boss_arena/layout.json
  outputs/dragon_boss_arena/viewer.html
"""

import json
import shutil
from pathlib import Path

if __package__:
    from .export_scene_viewer import build_viewer_html
else:
    from export_scene_viewer import build_viewer_html

ROOT = Path(__file__).resolve().parents[1]
CASTLE_DIR = ROOT / "outputs" / "srpg_demon_castle_v2"
DRAGON_GLB = ROOT / "outputs" / "dragon_rigged96" / "glb" / "dragon_rigged96.glb"
OUT_DIR = ROOT / "outputs" / "dragon_boss_arena"


def build_boss_arena_scene(out_dir: Path = OUT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    glb_dir = out_dir / "glb"
    glb_dir.mkdir(parents=True, exist_ok=True)

    castle_layout = json.loads((CASTLE_DIR / "layout.json").read_text(encoding="utf-8"))
    for asset in castle_layout["assets"]:
        src = CASTLE_DIR / asset["glb"]
        dst = out_dir / asset["glb"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    dragon_dst = glb_dir / "dragon_rigged96.glb"
    shutil.copy2(DRAGON_GLB, dragon_dst)

    # ボス配置スペース（z=4.4）と前方薙ぎ払い軌道（z=5）を広く開けるため、z=5 の燭台を左右後方へ寄せる
    placements = []
    for p in castle_layout["placements"]:
        np = dict(p)
        if np["asset"] == "brazier_pedestal" and np["z"] == 5:
            np["z"] = 4.0
            if np["x"] == 2:
                np["x"] = 1.0
            elif np["x"] == 4:
                np["x"] = 5.0
        placements.append(np)

    layout = {
        **castle_layout,
        "placements": placements,
        "units": [
            {
                "id": "boss_dragon",
                "glb": "glb/dragon_rigged96.glb",
                "x": 3.0,
                "y": 0.0,
                "z": 4.4,
                "yaw": 0.0,
                "scale": 1.0,
                "clips": ["Breath", "Idle", "Walk", "Bite", "WingFlap", "TailSwing", "Roar"],
                "vfx": {
                    "type": "fire_breath",
                    "preset": "fire",
                    "clip": "Breath",
                    "bone": "Head",
                    "origin": [-0.01, -0.22, 0.28],
                    "aim": [-0.01, -0.44, 1.06],
                    "floor_y": 0.0,
                    "charge_end": 0.85,
                    "spray_end": 2.75,
                    "seed": 202604,
                },
            }
        ],
        "viewer": {
            "bg": 0x121420,
            "hemi_sky": 0xd4dcff,
            "hemi_ground": 0x352a45,
            "hemi_intensity": 0.86,
            "sun_intensity": 1.08,
            "rim_intensity": 0.35,
            "tx": 3.0,
            "ty": 0.9,
            "tz": 5.1,
            "yaw": 30,
            "pitch": 34,
            "frustum": 4.6,
            "zoom": 1.0,
            "warmup": 1.65,
        },
    }

    (out_dir / "layout.json").write_text(
        json.dumps(layout, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    viewer_path = out_dir / "viewer.html"
    html = build_viewer_html(out_dir, "Demon Castle Throne Room — Boss Dragon (96vox + Option B VFX)", stage_height=520)
    viewer_path.write_text(html, encoding="utf-8")
    print(f"wrote {viewer_path} ({viewer_path.stat().st_size / 1024:.0f} KB)")
    return viewer_path


if __name__ == "__main__":
    build_boss_arena_scene()
