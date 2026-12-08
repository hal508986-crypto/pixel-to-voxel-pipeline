"""参考画像準拠・3頭身東洋女剣士のリグ・24fpsモーション（共通 humanoid_rig3h ベース）。"""

import json
from pathlib import Path

if __package__:
    from .humanoid_rig3h import build_clips_from_config, write_froxel_rig as _write_froxel_rig
    from .procedural_swordswoman import INDEX, PALETTE, build_swordswoman_parts
else:
    from humanoid_rig3h import build_clips_from_config, write_froxel_rig as _write_froxel_rig
    from procedural_swordswoman import INDEX, PALETTE, build_swordswoman_parts


CONFIG = Path(__file__).resolve().parents[1] / "configs"


def _read_config(name):
    return json.loads((CONFIG / f"swordswoman_{name}.json").read_text(encoding="utf-8"))


def load_skeleton():
    return _read_config("skeleton")["bones"]


def build_parts(bones):
    parts = build_swordswoman_parts(INDEX)
    return {bone["name"]: parts[bone["name"]] for bone in bones[1:]}


def build_clips():
    return build_clips_from_config(_read_config("animations"))


def iai_vfx():
    return {
        "clip": "FlameSlash",
        "floor_y": 0.0,
        **_read_config("skeleton")["iai_vfx_origin"],
        **_read_config("animations")["clips"]["FlameSlash"]["vfx"],
    }


def write_froxel_rig(path, parts, bones, clips):
    _write_froxel_rig(path, parts, PALETTE, INDEX, bones, clips)
