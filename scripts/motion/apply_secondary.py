"""既存クリップの体の動きを入力に二次動作（髪・マント等）を計算し、新クリップとして GLB へ追加する。

- 元クリップは変更しない。新クリップ = 元クリップの全チャンネル（誤差上限付きで再エンコード）+ 鎖ボーンの回転。
- 鎖ボーンが GLB に存在しない場合は黙って何もせず SecondaryError（正式素体にそのボーンが入った時点で有効になる）。
- コライダーはボーンに付けたローカル球／カプセル。体幹の貫通は動的に評価してレポートする。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

import gltf_rig_eval as gre

from . import baker, qmath, secondary
from .contract import SkeletonContract


class SecondaryError(ValueError):
    """鎖・コライダー・元クリップの指定が素体と合わない。"""


def _sample_clip_dense(rig: gre.Rig, clip: gre.Clip, hz: float):
    n = int(round(clip.duration * hz)) + 1
    times = np.minimum(np.arange(n) / hz, clip.duration)
    rot, tr = {}, {}
    for ch in clip.channels:
        if ch.path == "scale":
            raise SecondaryError(f"元クリップ {clip.name} にスケールチャンネルがあり未対応")
        if ch.path not in ("rotation", "translation"):
            continue
        vals = np.stack([gre.sample_channel(ch, t) for t in times])
        (rot if ch.path == "rotation" else tr)[rig.names[ch.node]] = vals
    return n, times, rot, tr


def bake_secondary_clip(in_glb, out_glb, *, source_clip: str, new_name: str, chains, colliders=(),
                        params: secondary.SecondaryParams | None = None, sim_hz: float = 120.0,
                        out_fps: float = 60.0, max_deg: float = 0.5, max_m: float = 0.002) -> dict:
    params = params or secondary.SecondaryParams()
    in_glb, out_glb = Path(in_glb), Path(out_glb)
    rig = gre.load_rig(in_glb)
    clip = rig.clip_by_name(source_clip)
    if clip is None:
        raise SecondaryError(f"元クリップ {source_clip} がありません（利用可能: {[c.name for c in rig.clips]}）")
    missing = [b for ch in chains for b in [ch.anchor, *ch.bones] if rig.node_index(b) is None]
    missing += [c.bone for c in colliders if rig.node_index(c.bone) is None]
    if missing:
        raise SecondaryError(f"素体に存在しないボーン: {sorted(set(missing))}")
    by_name = {c.name: c for c in colliders}
    for ch in chains:
        for cn in ch.collider_names:
            if cn not in by_name:
                raise SecondaryError(f"未定義のコライダー: {cn}")

    contract = SkeletonContract.from_rig(rig)
    n, times, rot, tr = _sample_clip_dense(rig, clip, sim_hz)
    worlds = [gre.pose_world(rig, clip, float(t)) for t in times]

    def bone_pose(f: int, name: str):
        node = rig.node_index(name)
        return worlds[f][node][:3, 3].copy(), gre.world_rotation_q(worlds[f], node)

    chain_rot: dict[str, np.ndarray] = {}
    max_angle, worst_pen = 0.0, 0.0
    for ch in chains:
        anchor_rest = contract.rest_world(ch.anchor)
        rest_pts = [contract.rest_world(b) for b in ch.bones]
        rest_pts.append(rest_pts[-1] + np.asarray(ch.tip_offset, dtype=np.float64))
        a_pos = np.array([bone_pose(f, ch.anchor)[0] for f in range(n)])
        a_rot = np.array([bone_pose(f, ch.anchor)[1] for f in range(n)])
        specs = [by_name[cn] for cn in ch.collider_names]
        resolved = []
        for f in range(n):
            row = []
            for sp in specs:
                bp, bq = bone_pose(f, sp.bone)
                row.append(secondary.ResolvedCollider(
                    sp.shape, bp + qmath.rotate(bq, sp.p0), bp + qmath.rotate(bq, sp.p1), sp.radius))
            resolved.append(row)
        res = secondary.simulate_chain(rest_pts, anchor_rest, a_pos, a_rot, params, 1.0 / sim_hz,
                                       loop=bool(clip.loop), colliders=resolved if specs else None)
        for b, q in zip(ch.bones, res.local_rotations):
            chain_rot[b] = q
            max_angle = max(max_angle, max(qmath.angle_deg(x, qmath.IDENTITY) for x in q))
        if specs:
            worst_pen = max(worst_pen, secondary.max_penetration(res.particles, resolved, hit_radius=params.hit_radius))

    dense = baker.DenseClip(name=new_name, hz=sim_hz, loop=bool(clip.loop), rotations={**rot, **chain_rot},
                            translations=tr)
    doc, srep = baker.bake_clip(dense, rig, out_fps=out_fps, max_deg=max_deg, max_m=max_m)
    metrics = baker.append_clips(in_glb, [doc], out_glb, fps=out_fps)
    body = [v["max_err_deg"] for k, v in srep["bones"].items() if k in rot]
    report = {
        "source_clip": source_clip, "sim_hz": sim_hz, "out_fps": out_fps, "method": params.method,
        "max_chain_angle_deg": max_angle, "max_collider_penetration_m": worst_pen,
        "body_max_err_deg": max(body) if body else 0.0,
        "dense_keys": srep["dense_keys_total"], "sparse_keys": srep["sparse_keys_total"],
    }
    return {"metrics": metrics, "report": report}
