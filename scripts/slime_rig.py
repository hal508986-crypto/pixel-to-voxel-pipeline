"""スライムの層分け、24 fps のモーション、Froxel への剛体バインド。"""

import json
from pathlib import Path

import numpy as np

if __package__:
    from .procedural_slime import INDEX, PALETTE, build_slime, voxel_centers
    from .rig_builder import FroxelMcpClient
    from .run_phase5_rig_anim import euler_xyz_to_quat
else:
    from procedural_slime import INDEX, PALETTE, build_slime, voxel_centers
    from rig_builder import FroxelMcpClient
    from run_phase5_rig_anim import euler_xyz_to_quat


CONFIG = Path(__file__).resolve().parents[1] / "configs"


def _read_config(name):
    return json.loads((CONFIG / f"slime_{name}.json").read_text(encoding="utf-8"))


def load_skeleton():
    return _read_config("skeleton")["bones"]


def build_parts(bones):
    """関節を杯形に切り、上層が下層へ差し込まれるようにする。"""
    grid = build_slime(INDEX)
    x, y, z = voxel_centers()
    z = z[:, :, :grid.shape[2]]
    radius2 = (x - 24) ** 2 + ((y - 24) / 0.89) ** 2
    front = (y < 15) & (abs(x - 24) < 8)
    mid = z >= 5.3 + 0.013 * radius2
    head = z >= 15.4 + 0.018 * radius2 - 4.8 * front
    drop = z >= 30.3 + 0.115 * ((x - 25.4) ** 2 + (y - 25.5) ** 2)
    layers = {
        "Base": ~mid,
        "MidBody": mid & ~head,
        "Head": head & ~drop,
        "TopDrop": drop,
    }
    return {bone["name"]: np.where(layers[bone["name"]], grid, 0) for bone in bones[1:]}


def _sample_track(keys, frames, fps):
    source = [key["frame"] for key in keys]
    samples = np.arange(frames + 1)
    track = [{"time": frame / fps} for frame in samples]
    for channel, default in (("euler", (0, 0, 0)), ("offset", (0, 0, 0)), ("scale", (1, 1, 1))):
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
        if "landing" in clip:
            clips[name]["landing"] = clip["landing"] / frames
    return clips


def spit_vfx():
    return {
        "clip": "Spit",
        "floor_y": 0.0,
        **_read_config("skeleton")["muzzle"],
        **_read_config("animations")["clips"]["Spit"]["vfx"],
    }


def _write_parts(client, parts, bones):
    entries = [{"index": INDEX[name], "color": "#{:02x}{:02x}{:02x}".format(*rgb)}
               for name, rgb in PALETTE.items()]
    client.call("set_palette", {"entries": entries})
    for bone in bones:
        payload = {"name": bone["name"], "pivot": bone["pivot"]}
        if bone["parent"] is not None:
            payload["parent"] = bone["parent"]
        client.call("add_bone", payload)
    for i, (name, grid) in enumerate(parts.items()):
        if i == 0:
            client.call("set_object", {"index": 0, "name": name})
        else:
            client.call("add_object", {"name": name, "position": [0, 0, 0], "makeActive": True})
        voxels = np.column_stack((*np.nonzero(grid), grid[grid != 0])).tolist()
        for start in range(0, len(voxels), 5000):
            client.call("set_voxels", {"cells": voxels[start:start + 5000], "space": "world"})
        client.call("bind_object", {"index": i, "bone": name})


def _write_clips(client, bones, clips):
    pivots = {bone["name"]: np.array(bone["pivot"]) for bone in bones}
    parents = {bone["name"]: bone["parent"] for bone in bones}
    for name, clip in clips.items():
        client.call("add_clip", {"name": name})
        for bone, keys in clip["bones"].items():
            parent = parents[bone]
            rest = pivots[bone] - pivots[parent] if parent is not None else pivots[bone]
            payload = [
                {"time": key["time"], "rotation": euler_xyz_to_quat(*key["euler"]),
                 "translation": (rest + key["offset"]).tolist(), "scale": key["scale"]}
                for key in keys
            ]
            client.call("set_clip_keys", {"name": name, "bone": bone, "keys": payload})


def write_froxel_rig(path, parts, bones, clips):
    client = FroxelMcpClient()
    try:
        _write_parts(client, parts, bones)
        _write_clips(client, bones, clips)
        client.call("save_file", {"path": str(path)})
    finally:
        client.close()
