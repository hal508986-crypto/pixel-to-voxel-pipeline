"""対話プレビュー用の scene preset（diorama / field 30x30 / cave 60x60）を outputs/sprites/p4_review/presets/ に書く。

  .venv/Scripts/python.exe scripts/make_hd2d_presets.py

swordswoman / spearman / slime の 10 体（3 体種が必ず揃う）を Idle で配置し、点光源と VFX リングを付ける。
"""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_p4_benchmarks_and_visuals as p4  # noqa: E402

PRESETS = p4.REVIEW / "presets"
BODIES = 10


def normalize_actors(spec):
    """全員 Idle・animate で開始し、方向をばらけさせる（C キーで全員同じスロットへ切り替わる）。"""
    for i, actor in enumerate(spec["actors"]):
        actor["clip"] = "Idle"
        actor["animate"] = True
        actor["time_sec"] = 0
        actor["yaw"] = 45 * ((i * 3) % 8)
        actor.pop("velocity", None)
    return spec


def field_preset():
    path = p4.write_scene_spec(PRESETS / "_tmp", "field", BODIES)
    spec = normalize_actors(p4.read_json(path))
    fx, fy, fz = spec["target"]
    spec["points"] = [  # 暖色トーチ＋シアン魔法光（L キーの周回光とは別に常時点灯）
        dict(pos=[fx - 2.2, fy + 0.4, fz + 1.5], color=[1.0, 0.56, 0.22], radius=3.4, power=0.8, flicker=True, phase=0.0),
        dict(pos=[fx + 2.2, fy + 0.4, fz - 1.5], color=[0.25, 0.85, 1.0], radius=3.4, power=0.7, phase=0.4),
    ]
    return spec


def cave_preset():
    path = p4.write_scene_spec(PRESETS / "_tmp", "cave", BODIES)
    return normalize_actors(p4.read_json(path))  # 松明・ブレイジャー由来の点光源 4 つと VFX 付き


def diorama_preset():
    base = p4.read_json(p4.diorama_specs() / "overlap.json")
    names = list(p4.ATLASES)
    cells = [(-2, -1), (0, -1), (2, -1), (-3, 1), (-1, 1), (1, 1), (3, 1), (-2, 3), (0, 3), (2, 3)]
    actors = []
    for i, (x, z) in enumerate(cells):
        name = names[i % 3]
        actors.append(dict(manifest=f"outputs/sprites_relight/{name}/manifest.json", pos=[float(x), 0.0, float(z)],
                           id=i + 1, yaw=0, clip="Idle", time_sec=0, phase=round((i * 0.173) % 1.5, 3), animate=True,
                           ground_y=0.0, contact_radius=0.50 if name == "slime" else 0.40))
    base["actors"] = normalize_actors(dict(actors=actors))["actors"]
    base["points"] = [
        dict(pos=[-1.5, 1.1, 0.5], color=[1.0, 0.56, 0.22], radius=3.2, power=0.8, flicker=True),
        dict(pos=[1.8, 1.1, 2.0], color=[0.25, 0.85, 1.0], radius=3.2, power=0.7, phase=0.4),
    ]
    base["rings"] = [dict(pos=[x, 0.3, z], radius=0.42, color=p4.VFX_COLORS[i % 3], alpha=0.78, animate=True,
                          phase=round(i * 0.17 % 1, 3)) for i, (x, z) in enumerate([(-3, 3), (3, 3), (-3, -1), (3, -1)])]
    base.update(width=640, height=360, dof_focus_band_m=2.5, dof_coc_px_per_m=1.5, dof_max_coc_px=4.0)
    return base


def main():
    PRESETS.mkdir(parents=True, exist_ok=True)
    for name, build in (("diorama", diorama_preset), ("field", field_preset), ("cave", cave_preset)):
        spec = build()
        p4.write_json(PRESETS / f"{name}.json", spec)
        print(f"{name}: {len(spec['instances'])} tiles, {len(spec['actors'])} actors, "
              f"{len(spec.get('points', []))} lights, {len(spec.get('rings', []))} vfx -> {PRESETS / (name + '.json')}")
    tmp = PRESETS / "_tmp"
    for item in tmp.glob("*.json"):
        item.unlink()
    tmp.rmdir()


if __name__ == "__main__":
    main()
