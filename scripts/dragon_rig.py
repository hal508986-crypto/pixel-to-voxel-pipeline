"""竜の威嚇ポーズを剛体パーツに分け、ボクセル座標でモーションを定義する。"""

import json
from itertools import product
from pathlib import Path

import numpy as np

if __package__:
    from . import procedural_dragon as dragon
    from .procedural_statues import _largest_component
    from .srpg_demon_castle_assets import COLORS
else:
    import procedural_dragon as dragon
    from procedural_statues import _largest_component
    from srpg_demon_castle_assets import COLORS


CONFIG = Path(__file__).resolve().parents[1] / "configs"
PALETTE = COLORS | dragon.DRAGON_COLORS
INDEX = {name: slot for slot, name in enumerate(PALETTE, 1)}


def load_skeleton():
    return json.loads((CONFIG / "dragon_skeleton.json").read_text(encoding="utf-8"))["bones"]


def _source_layers():
    """造形順と色を維持し、各ボクセルを最後に置いた工程を記録する。"""
    shape, layer = dragon._Sculpture(), dragon._Sculpture()
    stages = np.zeros_like(shape.material)
    for kind, sculpt in enumerate((dragon._wings, dragon._body, dragon._legs, dragon._armor, dragon._head), 1):
        layer.material.fill(0)
        layer.relief.fill(0)
        sculpt(layer)
        mask = layer.material != 0
        shape.material[mask] = layer.material[mask]
        shape.relief[mask] = layer.relief[mask]
        stages[mask] = kind
    grid = dragon._paint(shape, INDEX)
    stages = stages[:, :, :grid.shape[2]].copy()
    for axis, edges in enumerate(shape.edges):
        width = np.diff(edges)[:grid.shape[axis]]
        grid = grid.repeat(width, axis=axis)
        stages = stages.repeat(width, axis=axis)
    return grid, stages


def _resample(grid, stages, step):
    """各セルで中心に近い占有点を採用し、薄い翼膜や牙を残す。"""
    padding = [(0, -n % step) for n in grid.shape]
    grid, stages = (np.pad(v, padding) for v in (grid, stages))
    coarse = np.zeros(tuple(n // step for n in grid.shape), dtype=np.uint8)
    sources = np.zeros_like(coarse)
    offsets = sorted(product(range(step), repeat=3), key=lambda p: sum((a + 0.5 - step / 2) ** 2 for a in p))
    for offset in offsets:
        ix = tuple(slice(o, None, step) for o in offset)
        mask = (coarse == 0) & (grid[ix] != 0)
        coarse[mask], sources[mask] = grid[ix][mask], stages[ix][mask]
    return coarse, sources


def _segment_distance(points, a, b):
    axis = b - a
    t = np.clip((points - a) @ axis / (axis @ axis), 0, 1)
    return np.linalg.norm(points - a - t[:, None] * axis, axis=1)


def _partition(points, stages, bones, colors, step):
    piv = {bone["name"]: np.array(bone["pivot"], float) for bone in bones}
    tips = {bone["name"]: np.array(bone["tip"], float) for bone in bones if "tip" in bone}
    index = {bone["name"]: i for i, bone in enumerate(bones)}
    x, y, z = points.T
    labels = np.where(y > 110, index["Pelvis"], index["Spine"])

    neck = (y < 87) & (z > 77 + 0.25 * (y - 78)) & (np.abs(x - 94) < 25)
    labels[neck] = index["Neck_1"]
    labels[neck & (z > 97 - 0.38 * (y - 71))] = index["Neck_2"]
    labels[neck & (y < 64) & (z > 103 - 0.50 * (y - 62))] = index["Neck_3"]
    labels[(stages == 5) | ((y < 53) & neck)] = index["Head"]
    ivory = np.isin(colors, [INDEX["bone_d"], INDEX["bone"], INDEX["bone_l"]])
    jaw_edge = 81 + (y - 19) * 0.57 - 2.4 * (ivory & (y > 22) & (y < 36))
    jaw = (stages == 5) & (y < 52) & (z < jaw_edge) & (z > 62)
    tongue = np.isin(colors, (INDEX["tongue_d"], INDEX["tongue_l"]))
    labels[jaw | tongue] = index["Jaw"]

    for side, sign in (("L", 1), ("R", -1)):
        for upper, lower, paw in (("UpperArm", "Forearm", "Hand"), ("Thigh", "Shin", "Foot")):
            upper, lower, paw = (f"{name}_{side}" for name in (upper, lower, paw))
            a, b, c = (piv[name] for name in (upper, lower, paw))
            region = ((stages == 3) & ((x >= 96) == (side == "L"))
                      & ((y < 97) == paw.startswith("Hand")))
            # 肩・股関節の付け根は胴に残し、下腕・すねは関節面で切る。
            limb = region & ((z < a[2] + 1) | (sign * (x - a[0]) > 4))
            labels[limb] = index[upper]
            labels[limb & (z < b[2] + np.clip(sign * (x - b[0]) * 0.25, -3, 3))] = index[lower]
            labels[limb & (z < c[2] + np.clip((c[1] - y) * 0.20, -4, 5))] = index[paw]

        arm, fore, fingers = (f"Wing{name}_{side}" for name in ("Arm", "Forearm", "Fingers"))
        elbow, wrist = piv[fore], piv[fingers]
        wing = (stages == 1) & ((x > 96) == (side == "L"))
        distal = sign * (x - wrist[0]) + 0.83 * (y - wrist[1]) + 0.38 * (z - wrist[2])
        forearm = 0.58 * sign * (x - elbow[0]) + 0.51 * (z - elbow[2]) + 0.56 * (elbow[1] - y)
        labels[wing] = index[arm]
        labels[wing & (forearm > 0)] = index[fore]
        labels[wing & (distal > 0)] = index[fingers]

    tail_names = ["Tail_1", "Tail_2", "Tail_3", "Tail_4"]
    path = [piv[name] for name in tail_names] + [tips["Tail_4"]]
    distances = np.stack([_segment_distance(points, a, b) for a, b in zip(path, path[1:])])
    tail_index = distances.argmin(axis=0)
    tail = ((y > 150) | ((x > 145) & (y > 95))) & (z < 68) & (stages != 1)
    tail &= distances.min(axis=0) < np.array([17, 13, 10, 12])[tail_index]
    labels[tail] = np.array([index[n] for n in tail_names])[tail_index[tail]]
    _round_joints(labels, points, bones, piv, index, step)
    return labels


def _round_joints(labels, points, bones, pivots, indices, step):
    """関節の芯だけ子へ譲り、周囲を親に残して差し込みを作る。"""
    for bone in bones[2:]:
        name, parent = bone["name"], bone["parent"]
        axis = pivots[name] - pivots[parent]
        axis /= np.linalg.norm(axis)
        local = points - pivots[name]
        depth = local @ axis
        radial_sq = np.sum(local * local, axis=1) - depth * depth
        radius = step * (1.05 if name.startswith(("Tail", "Wing")) else 1.35)
        core = ((labels == indices[parent]) & (depth > -1.8 * step) & (depth < step)
                & (radial_sq < radius * radius))
        labels[core] = indices[name]


def _connect_labels(labels, filled, count):
    """各パーツの本体を起点に、分離した微小片を隣接する本体側へ割り当てる。"""
    joined = np.zeros_like(labels)
    for i in range(1, count):
        mask = labels == i
        if mask.any():
            joined[_largest_component(mask)] = i
    while (free := filled & (joined == 0)).any():
        expanded = joined.copy()
        for axis in range(3):
            a, b, gap = (np.moveaxis(grid, axis, 0) for grid in (joined, expanded, free))
            np.copyto(b[1:], a[:-1], where=gap[1:] & (a[:-1] != 0))
            np.copyto(b[:-1], a[1:], where=gap[:-1] & (a[1:] != 0))
        if np.array_equal(expanded, joined):
            raise ValueError("どのパーツにもつながらないボクセルがあります")
        joined = expanded
    return joined


def build_parts(bones, step=3):
    """ボーン名ごとの排他的なボクセル配列と、1 マスの解像度を返す。"""
    if dragon.TILE_VOX % step:
        raise ValueError("造形の刻みは96の約数にしてください")
    grid, stages = _resample(*_source_layers(), step)
    filled = _largest_component(grid != 0)
    coords = np.nonzero(filled)
    points = (np.column_stack(coords) + 0.5) * step
    labels = np.zeros_like(grid)
    labels[coords] = _partition(points, stages[coords], bones, grid[coords], step)
    labels = _connect_labels(labels, filled, len(bones))
    parts = {bone["name"]: np.where(labels == i, grid, 0) for i, bone in enumerate(bones) if i}
    return parts, dragon.TILE_VOX // step


def _resample_track(keys, frames, fps):
    times = np.arange(frames + 1) / fps
    source = np.array([key["frame"] for key in keys]) / fps
    eulers = np.array([key["euler"] for key in keys], float)
    offsets = np.array([key.get("offset", [0, 0, 0]) for key in keys], float)
    angles = np.column_stack([np.interp(times, source, a) for a in eulers.T])
    moves = np.column_stack([np.interp(times, source, a) for a in offsets.T])
    return [{"time": t, "euler": e.tolist(), **({"offset": m.tolist()} if offsets.any() else {})}
            for t, e, m in zip(times, angles, moves)]


def _leg_angles(a, b, c, target):
    """YZ平面の二節IKで足首を目標に運び、掌の角度を戻す。"""
    first, second = b - a, c - b
    dest = target - a
    angle = lambda v: np.arctan2(v[1], v[0])
    r0, r1 = np.linalg.norm(first), np.linalg.norm(second)
    # 伸び切った姿勢では足を浮かせず、歩幅を届く範囲まで詰める。
    reach = np.sqrt(max(0, (r0 + r1 - 0.01) ** 2 - dest[1] ** 2))
    dest[0] = np.clip(dest[0], -reach, reach)
    dist = np.clip(np.linalg.norm(dest), abs(r0 - r1) + 0.001, r0 + r1 - 0.001)
    bend = np.sign(first[0] * second[1] - first[1] * second[0])
    elbow = bend * np.arccos(np.clip((dist**2 - r0**2 - r1**2) / (2 * r0 * r1), -1, 1))
    shoulder = angle(dest) - np.arctan2(r1 * np.sin(elbow), r0 + r1 * np.cos(elbow))
    delta = (np.array([shoulder - angle(first), shoulder + elbow - angle(second)]) + np.pi) % (2*np.pi) - np.pi
    return np.degrees([delta[0], delta[1] - delta[0], -delta[1]])


def _leg_tracks(bones, pelvis_keys, gait=None):
    pivots = {bone["name"]: np.asarray(bone["pivot"], dtype=float)[1:] for bone in bones}
    tracks = {}
    last = len(pelvis_keys) - 1
    for side in ("L", "R"):
        for front, chain in ((True, ("UpperArm", "Forearm", "Hand")), (False, ("Thigh", "Shin", "Foot"))):
            names = [f"{name}_{side}" for name in chain]
            a, b, c = (pivots[name] for name in names)
            tracks.update({name: [] for name in names})
            phase = 0 if front == (side == "L") else 0.5
            for i, pelvis in enumerate(pelvis_keys):
                body_height = pelvis["offset"][2]
                if gait:
                    t = (i / last + phase) % 1
                    swing = t < 0.5
                    progress = t * 2 if swing else (t - 0.5) * 2
                    travel = np.cos(np.pi * progress) if swing else 2 * progress - 1
                    lift = gait["lift"] * np.sin(np.pi * progress) if swing else 0
                    target = c + [gait["stride"] * travel, lift - body_height]
                else:
                    target = c + [0, -min(body_height, 0)]
                for name, pitch in zip(names, _leg_angles(a, b, c, target)):
                    tracks[name].append({"time": pelvis["time"], "euler": [pitch, 0, 0]})
    return tracks


def build_clips(bones):
    config = json.loads((CONFIG / "dragon_animations.json").read_text(encoding="utf-8"))
    fps = config["fps"]
    clips = {}
    for name, clip in config["clips"].items():
        frames = round(clip["duration"] * fps)
        tracks = {bone: _resample_track(keys, frames, fps) for bone, keys in clip["bones"].items()}
        if "gait" in clip:
            tracks.update(_leg_tracks(bones, tracks["Pelvis"], clip["gait"]))
        if name == "WingFlap":
            tracks.update(_leg_tracks(bones, tracks["Pelvis"]))
        clips[name] = {"duration": frames / fps, "loop": clip["loop"], "bones": tracks}
    return clips
