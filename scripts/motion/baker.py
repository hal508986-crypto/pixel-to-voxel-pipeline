"""AnimationBaker: 固定ステップの密クリップ → 出力 fps へ再サンプル → 誤差上限付き疎キー → 既存 GLB へ追加。

- 再サンプル: 回転は SLERP（符号連続化後）、移動は線形。シミュレーション Hz と出力 fps は独立。
- 疎キー化は既存の anim_simplify.simplify_clip（レバー長重み付き、端点・攻撃ピーク・極値保持）を再利用し、
  独自の間引きアルゴリズムは持たない。
- GLB への書き込みは「新クリップの追加のみ」。既存クリップ・メッシュ・スキン・IBM のバイト列は不変。
  （既存クリップの差し替えは patch_glb_animations.apply_anim_patch の領分）
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from pygltflib import GLTF2, Animation, AnimationChannel, AnimationChannelTarget, AnimationSampler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import patch_glb_animations as pga  # noqa: E402
from anim_simplify import simplify_clip  # noqa: E402
from gltf_rig_eval import Channel, Clip, Rig  # noqa: E402
from run_phase6_mesh_opt import inspect_glb_deep, run_khronos_validator  # noqa: E402

from . import qmath  # noqa: E402


@dataclass
class DenseClip:
    """固定ステップ（hz）で並んだ密クリップ。translations はローカル移動の絶対値（レスト込み）。"""

    name: str
    hz: float
    loop: bool
    rotations: dict[str, np.ndarray] = field(default_factory=dict)  # bone -> (N, 4)
    translations: dict[str, np.ndarray] = field(default_factory=dict)  # bone -> (N, 3)

    @property
    def n(self) -> int:
        arrs = list(self.rotations.values()) + list(self.translations.values())
        if not arrs:
            raise ValueError("空のクリップです")
        n = {len(a) for a in arrs}
        if len(n) != 1:
            raise ValueError("ボーン間でサンプル数が一致しません")
        return n.pop()

    @property
    def duration(self) -> float:
        return (self.n - 1) / self.hz


def _resample(dense: DenseClip, out_fps: float):
    frames = max(1, int(round(dense.duration * out_fps)))
    src_t = np.arange(dense.n) / dense.hz
    out_t = np.minimum(np.arange(frames + 1) / out_fps, src_t[-1])
    rot: dict[str, np.ndarray] = {}
    for b, q in dense.rotations.items():
        q, _ = qmath.sign_continuity(q)
        res = np.empty((frames + 1, 4))
        for f, t in enumerate(out_t):
            i = min(int(np.searchsorted(src_t, t, side="right") - 1), dense.n - 2)
            u = (t - src_t[i]) / (src_t[i + 1] - src_t[i])
            res[f] = qmath.slerp(q[i], q[i + 1], float(u))
        rot[b], _ = qmath.sign_continuity(res)
    tr: dict[str, np.ndarray] = {}
    for b, v in dense.translations.items():
        tr[b] = np.stack([np.interp(out_t, src_t, v[:, k]) for k in range(3)], axis=1)
    return frames, out_t, rot, tr


def bake_clip(dense: DenseClip, rig: Rig, out_fps: float = 60.0, *, max_deg: float = 0.5, max_m: float = 0.002):
    """密クリップを anim-edit-v1 のクリップ dict（疎キー）へ。返り値 (clip_doc, simplify レポート)。"""
    frames, times, rot, tr = _resample(dense, out_fps)
    channels: list[Channel] = []
    for path, store in (("rotation", rot), ("translation", tr)):
        for b, vals in store.items():
            node = rig.node_index(b)
            if node is None:
                raise ValueError(f"素体に存在しないボーン: {b}")
            channels.append(Channel(node=node, path=path, times=times.copy(), values=vals.astype(np.float64),
                                    interpolation="LINEAR", sampler_index=len(channels)))
    clip = Clip(index=0, name=dense.name, duration=float(times[-1]), loop=dense.loop, channels=channels)
    doc = simplify_clip(rig, clip, fps=out_fps, max_deg=max_deg, max_m=max_m)
    doc["loop"] = bool(dense.loop)
    return doc, doc["simplify"]


def append_clips(in_glb: Path, clip_docs: list[dict[str, Any]], out_glb: Path, *, fps: float,
                 validate: bool = True) -> dict[str, Any]:
    """anim-edit-v1 のクリップ dict を新クリップとして追加する。既存のバイト列・クリップは変更しない。"""
    in_glb, out_glb = Path(in_glb), Path(out_glb)
    if in_glb.resolve() == out_glb.resolve():
        raise ValueError("出力先が入力 GLB と同一です（入力は上書きしません）")
    gltf = GLTF2().load(str(in_glb))
    existing = {a.name for a in (gltf.animations or [])}
    for d in clip_docs:
        if d["name"] in existing:
            raise ValueError(f"クリップ名が既存と重複: {d['name']}（既存クリップは変更しない）")
        existing.add(d["name"])
    blob = bytearray(gltf.binary_blob())
    name_to_node = {gltf.nodes[n].name: n for n in (gltf.skins[0].joints if gltf.skins else range(len(gltf.nodes)))}

    for d in clip_docs:
        frames = int(d["frames"])
        times = (np.arange(frames + 1, dtype=np.float32) / np.float32(fps)).astype("<f4")
        t_acc = pga._add_accessor(gltf, pga._pack_view(gltf, blob, times.tobytes()), times, 5126, "SCALAR",
                                  include_bounds=True)
        samplers: list[AnimationSampler] = []
        channels: list[AnimationChannel] = []
        for bone, keys in d["tracks"].items():
            if bone not in name_to_node:
                raise ValueError(f"素体に存在しないボーン: {bone}")
            ni = name_to_node[bone]
            node = gltf.nodes[ni]
            rest_t = np.asarray(node.translation or [0.0, 0.0, 0.0], dtype=np.float64)
            rest_q = pga.quat_normalize(np.asarray(node.rotation or [0.0, 0.0, 0.0, 1.0], dtype=np.float64))
            rest_s = np.asarray(node.scale or [1.0, 1.0, 1.0], dtype=np.float64)
            arr_t, arr_q, _ = pga._sample_bone_keys(keys, frames, rest_t, rest_q, rest_s)
            for path, arr, typ in (("rotation", arr_q, "VEC4"), ("translation", arr_t, "VEC3")):
                if path == "rotation" and not any("q" in k for k in keys):
                    continue
                if path == "translation" and not any("t" in k for k in keys):
                    continue
                a = arr.astype("<f4")
                acc = pga._add_accessor(gltf, pga._pack_view(gltf, blob, a.tobytes()), a, 5126, typ)
                samplers.append(AnimationSampler(input=t_acc, output=acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=len(samplers) - 1,
                                                 target=AnimationChannelTarget(node=ni, path=path)))
        if not channels:
            raise ValueError(f"クリップ {d['name']} に出力チャンネルがありません")
        gltf.animations.append(Animation(name=d["name"], samplers=samplers, channels=channels,
                                         extras={"loop": bool(d.get("loop", True))}))
    pad = (-len(blob)) % 4
    if pad:
        blob.extend(b"\x00" * pad)
    gltf.buffers[0].byteLength = len(blob)
    gltf.set_binary_blob(bytes(blob))
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    gltf.save(str(out_glb))
    metrics = inspect_glb_deep(out_glb.resolve()) if validate else {}
    if validate and (metrics.get("khronos_errors") or metrics.get("khronos_warnings")):
        kv = run_khronos_validator(out_glb.resolve())
        metrics["khronos_sample_errors"] = kv.get("sampleErrors", [])[:5]
    return metrics
