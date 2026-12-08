"""96 vox/tile 3.0頭身ヒロイン聖騎士のリグ・24fpsモーション・Froxel 剛体バインド。"""

import json
from pathlib import Path

import numpy as np

if __package__:
    from .procedural_knight96 import INDEX, PALETTE, build_knight96_parts
    from .rig_builder import FroxelMcpClient
    from .run_phase5_rig_anim import euler_xyz_to_quat
else:
    from procedural_knight96 import INDEX, PALETTE, build_knight96_parts
    from rig_builder import FroxelMcpClient
    from run_phase5_rig_anim import euler_xyz_to_quat


CONFIG = Path(__file__).resolve().parents[1] / "configs"


def _read_config(name):
    return json.loads((CONFIG / f"knight96_{name}.json").read_text(encoding="utf-8"))


def load_skeleton():
    return _read_config("skeleton")["bones"]


def build_parts(bones):
    parts = build_knight96_parts(INDEX)
    return {bone["name"]: parts[bone["name"]] for bone in bones[1:]}


def _sample_track(keys, frames, fps):
    source = [key["frame"] for key in keys]
    samples = np.arange(frames + 1)
    track = [{"time": frame / fps} for frame in samples]
    for channel, default in (("euler", (0, 0, 0)), ("offset", (0, 0, 0))):
        axes = np.array([key.get(channel, default) for key in keys], dtype=float).T
        values = np.column_stack([np.interp(samples, source, axis) for axis in axes])
        for sample, value in zip(track, values.tolist()):
            sample[channel] = value
    return track


def build_clips():
    config = _read_config("animations")
    fps = config["fps"]
    clips = {}
    for name, clip in config["clips"].items():
        frames = clip["frames"]
        clips[name] = {
            "duration": frames / fps,
            "loop": clip["loop"],
            "peak": clip["peak"] / frames,
            "bones": {bone: _sample_track(keys, frames, fps) for bone, keys in clip["bones"].items()},
        }
    return clips


def holy_vfx():
    return {
        "clip": "HolySlash",
        "floor_y": 0.0,
        **_read_config("skeleton")["holy_vfx_origin"],
        **_read_config("animations")["clips"]["HolySlash"]["vfx"],
    }


def write_froxel_rig(path, parts, bones, clips):
    pivots = {bone["name"]: np.array(bone["pivot"], dtype=float) for bone in bones}
    parents = {bone["name"]: bone["parent"] for bone in bones}
    client = FroxelMcpClient()
    try:
        entries = [{"index": INDEX[name], "color": "#{:02x}{:02x}{:02x}".format(*rgb)}
                   for name, rgb in PALETTE.items()]
        client.call("set_palette", {"entries": entries})
        for i, (name, grid) in enumerate(parts.items()):
            if i == 0:
                client.call("set_object", {"index": 0, "name": name})
            else:
                client.call("add_object", {"name": name, "position": [0, 0, 0], "makeActive": True})
            voxels = np.column_stack((*np.nonzero(grid), grid[grid != 0])).tolist()
            for start in range(0, len(voxels), 5000):
                client.call("set_voxels", {"cells": voxels[start:start + 5000], "space": "world"})
        for bone in bones:
            payload = {"name": bone["name"], "pivot": bone["pivot"]}
            if bone["parent"] is not None:
                payload["parent"] = bone["parent"]
            client.call("add_bone", payload)
        for i, name in enumerate(parts):
            client.call("bind_object", {"index": i, "bone": name})
        for clip_name, clip in clips.items():
            client.call("add_clip", {"name": clip_name})
            for bone_name, keys in clip["bones"].items():
                parent = parents[bone_name]
                rest = pivots[bone_name] - pivots[parent] if parent is not None else pivots[bone_name]
                payload = []
                for key in keys:
                    frame = {"time": key["time"], "rotation": euler_xyz_to_quat(*key["euler"])}
                    if any(abs(v) > 1e-8 for v in key["offset"]):
                        frame["translation"] = (rest + np.array(key["offset"])).tolist()
                    payload.append(frame)
                client.call("set_clip_keys", {"name": clip_name, "bone": bone_name, "keys": payload})
        client.call("save_file", {"path": str(path)})
    finally:
        client.close()
