"""3頭身面取りブロック人物（humanoid_base3h 系）共通のリグ・緩急イージング・FK/接触検証・GLB 出力ライブラリ。"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pygltflib import GLTF2

if __package__:
    from .dragon_rig96 import check_primitives, split_rigid_glb
    from .procedural_statues import _largest_component
    from .rig_builder import FROXEL_EXE, FroxelMcpClient, normalize_rigged_glb
    from .run_phase5_rig_anim import euler_xyz_to_quat
    from .run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator
else:
    from dragon_rig96 import check_primitives, split_rigid_glb
    from procedural_statues import _largest_component
    from rig_builder import FROXEL_EXE, FroxelMcpClient, normalize_rigged_glb
    from run_phase5_rig_anim import euler_xyz_to_quat
    from run_phase6_mesh_opt import inspect_glb_deep, run_froxel, run_khronos_validator


def ease_t(u: np.ndarray, mode: str) -> np.ndarray:
    """0..1 の補間係数に緩急（smooth / ease_in / ease_out / snap / step / linear）を適用する。"""
    if mode == "linear":
        return u
    if mode == "smooth":
        return u * u * (3.0 - 2.0 * u)
    if mode == "ease_in":
        return u * u * u
    if mode == "ease_out":
        inv = 1.0 - u
        return 1.0 - inv * inv * inv
    if mode == "snap":
        inv = 1.0 - u
        return 1.0 - inv * inv * inv * inv
    if mode == "step":
        return (u >= 1.0).astype(float)
    raise ValueError(f"Unknown easing mode: {mode}")


def sample_track(keys: list[dict], frames: int, fps: int) -> list[dict]:
    """キーフレーム列を 24fps 等の全フレームへ展開（セグメント別 ease＋抜刀 step 自動切替対応）。"""
    track = [{"time": frame / fps} for frame in range(frames + 1)]
    for channel, default in (("euler", (0, 0, 0)), ("offset", (0, 0, 0)), ("scale", (1, 1, 1))):
        default_ease = "linear" if channel == "scale" else "smooth"
        sampled = np.zeros((frames + 1, 3), dtype=float)
        first_f = int(keys[0]["frame"])
        last_f = int(keys[-1]["frame"])
        sampled[:first_f + 1] = keys[0].get(channel, default)
        sampled[last_f:] = keys[-1].get(channel, default)
        for k0, k1 in zip(keys, keys[1:]):
            f0, f1 = int(k0["frame"]), int(k1["frame"])
            v0 = np.asarray(k0.get(channel, default), dtype=float)
            v1 = np.asarray(k1.get(channel, default), dtype=float)
            if f1 <= f0:
                sampled[f1] = v1
                continue
            mode = k1.get(f"{channel}_ease", k1.get("ease", default_ease))
            if channel == "scale" and "scale_ease" not in k1 and "ease" not in k1:
                mode = "step" if np.max(np.abs(v1 - v0)) > 0.5 else "linear"
            idx = np.arange(f0, f1 + 1)
            u = (idx - f0) / float(f1 - f0)
            w = ease_t(u, mode)[:, None]
            sampled[f0:f1 + 1] = v0 + (v1 - v0) * w
        for sample, value in zip(track, sampled.tolist()):
            sample[channel] = value
    return track


def build_clips_from_config(config: dict) -> dict:
    """アニメーション JSON 辞書から全クリップを展開する。"""
    fps = config["fps"]
    clips = {}
    for name, clip in config["clips"].items():
        frames = clip["frames"]
        clips[name] = {
            "duration": frames / fps,
            "loop": clip["loop"],
            "peak": clip["peak"] / frames,
            "bones": {bone: sample_track(keys, frames, fps) for bone, keys in clip["bones"].items()},
        }
    return clips


def merge_base_and_job_clips(base_config: dict, job_config: dict) -> dict:
    """汎用素体の基本クリップに、ジョブ固有のクリップ・ボーン上書きを合成する。"""
    merged = {
        "schema_version": job_config.get("schema_version", base_config.get("schema_version", "1.0")),
        "fps": job_config.get("fps", base_config["fps"]),
        "clips": {},
    }
    for name, clip in base_config["clips"].items():
        merged["clips"][name] = json.loads(json.dumps(clip))
    for name, clip in job_config.get("clips", {}).items():
        merged["clips"][name] = json.loads(json.dumps(clip))
    return merged


def quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ], dtype=float)


def quat_rotate(q: np.ndarray, v: np.ndarray) -> np.ndarray:
    qv = np.array([v[0], v[1], v[2], 0.0], dtype=float)
    qi = np.array([-q[0], -q[1], -q[2], q[3]], dtype=float)
    return quat_mul(quat_mul(q, qv), qi)[:3]


def evaluate_fk(bones: list[dict], clip: dict, frame: int):
    """指定フレームのワールドボーン位置と回転クォータニオン（ボクセル空間）を計算する。"""
    piv = {b["name"]: np.array(b["pivot"], dtype=float) for b in bones}
    par = {b["name"]: b["parent"] for b in bones}
    c = clip["bones"]
    wpos, wrot = {}, {}
    for b in bones:
        n, p = b["name"], par[b["name"]]
        k = c[n][frame] if n in c else {"euler": (0, 0, 0), "offset": (0, 0, 0)}
        q = np.array(euler_xyz_to_quat(*k["euler"]), dtype=float)
        off = np.array(k.get("offset", (0, 0, 0)), dtype=float)
        if p is None:
            wpos[n] = piv[n] + off
            wrot[n] = q
        else:
            wpos[n] = wpos[p] + quat_rotate(wrot[p], (piv[n] - piv[p]) + off)
            wrot[n] = quat_mul(wrot[p], q)
    return wpos, wrot


def verify_rig_parts(parts: dict[str, np.ndarray], bones: list[dict], min_contacts: int = 5):
    """全パーツの非重複・単一連結・親ボーンとの面接触を検証し、不備があれば ValueError を送出する。"""
    expected = {b["name"] for b in bones if b["parent"] is not None}
    if set(parts) != expected:
        raise ValueError(f"パーツ集合が骨格と一致しません: diff={set(parts) ^ expected}")
    union = np.zeros_like(next(iter(parts.values())), dtype=bool)
    for bone in bones:
        if bone["parent"] is None:
            continue
        name, parent = bone["name"], bone["parent"]
        mask = parts[name] > 0
        if mask.sum() <= 20:
            raise ValueError(f"パーツ {name} のボクセル数が不足しています: {int(mask.sum())}")
        if (mask & union).any():
            raise ValueError(f"パーツ {name} が他パーツと重複しています")
        if _largest_component(mask).sum() != mask.sum():
            raise ValueError(f"パーツ {name} が複数成分に分断されています")
        union |= mask
        if parent in parts:
            pmask = parts[parent] > 0
            contacts = 0
            for axis in range(3):
                a = np.moveaxis(mask, axis, 0)
                b = np.moveaxis(pmask, axis, 0)
                contacts += int(np.count_nonzero(a[1:] & b[:-1]) + np.count_nonzero(a[:-1] & b[1:]))
            if contacts < min_contacts:
                raise ValueError(f"{name} が親 {parent} と十分に面接触していません (contacts={contacts})")


def write_froxel_rig(path: Path, parts: dict[str, np.ndarray], palette: dict, palette_index: dict, bones: list[dict], clips: dict):
    """Froxel MCP 経由でパレット・パーツ・ボーン・全クリップを .vox へ書き出す。"""
    pivots = {bone["name"]: np.array(bone["pivot"], dtype=float) for bone in bones}
    parents = {bone["name"]: bone["parent"] for bone in bones}
    client = FroxelMcpClient()
    try:
        entries = [
            {"index": palette_index[name], "color": "#{:02x}{:02x}{:02x}".format(*rgb)}
            for name, rgb in palette.items()
        ]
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
                if bone_name not in parents:
                    continue
                parent = parents[bone_name]
                rest = pivots[bone_name] - pivots[parent] if parent is not None else pivots[bone_name]
                payload = []
                for key in keys:
                    frame = {
                        "time": key["time"],
                        "rotation": euler_xyz_to_quat(*key["euler"]),
                        "scale": key["scale"],
                    }
                    if any(abs(v) > 1e-8 for v in key["offset"]):
                        frame["translation"] = (rest + np.array(key["offset"])).tolist()
                    payload.append(frame)
                client.call("set_clip_keys", {"name": clip_name, "bone": bone_name, "keys": payload})
        client.call("save_file", {"path": str(path)})
    finally:
        client.close()


def validate_rigged_glb(path: Path, clips: dict) -> dict:
    """loop extras 焼き込み＋Khronos 0/0＋法線＋剛体バインド一括品質ゲート。"""
    gltf = GLTF2().load(str(path))
    largest_primitive = check_primitives(gltf)
    for anim in gltf.animations:
        anim.extras = {"loop": clips[anim.name]["loop"]}
    gltf.save(str(path))
    metrics = inspect_glb_deep(path.resolve())
    if metrics["khronos_errors"]:
        metrics["khronos_sample_errors"] = run_khronos_validator(path.resolve())["sampleErrors"]
    if (
        metrics["khronos_errors"]
        or metrics["khronos_warnings"]
        or not metrics["normals_valid"]
        or not metrics["rig_compatible"]
        or metrics["cross_bone_merged_triangles"]
        or metrics["non_rigid_vertices"]
        or metrics["animations"] != list(clips)
    ):
        raise RuntimeError(f"リグ付き GLB が品質基準を満たしていません: {metrics}")
    return {"max_primitive_vertices": largest_primitive, **metrics}


def export_rigged_humanoid_glb(
    path: Path,
    parts: dict[str, np.ndarray],
    palette: dict,
    palette_index: dict,
    bones: list[dict],
    clips: dict,
    vox_per_meter: float = 70.0,
    tile_vox: int = 64,
) -> dict:
    """Froxel 出力 → 座標正規化（vox_per_meter 固定実寸）→ ボーン別 primitive 分割 → Khronos 検証。"""
    verify_rig_parts(parts, bones)
    occupied_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    target_height = occupied_z / float(vox_per_meter)
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="froxel_", dir=path.parent.parent) as work:
        source = Path(work) / "model.vox"
        raw = Path(work) / "raw.glb"
        candidate = Path(work) / path.name
        write_froxel_rig(source, parts, palette, palette_index, bones, clips)
        rc, out, err, _ = run_froxel([
            str(FROXEL_EXE), "run", "export_mesh", "--input", str(source), "--path", str(raw),
            "--merge", "true", "--split-objects", "false",
        ])
        if rc:
            raise RuntimeError(f"Froxel 出力に失敗しました: {err or out}")
        bounds = normalize_rigged_glb(raw, target_height=target_height)
        split_rigid_glb(raw, candidate)
        metrics = validate_rigged_glb(candidate, clips)
        candidate.replace(path)
    return {"tile_vox": tile_vox, "vox_per_meter": vox_per_meter, **bounds, **metrics}
