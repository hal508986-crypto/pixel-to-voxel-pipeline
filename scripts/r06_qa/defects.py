"""決定論的な欠陥注入（rigid-bone 分割 GLB 用）。評価器の閾値とは独立に、ファイル構造だけを編集する。

各関数は (src_glb, dst_glb, **params) を取り、dst を書いて何を変えたかの dict を返す。
"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image
from pygltflib import GLTF2

from .glb_io import read_accessor

_DT = {5126: np.float32, 5123: np.uint16}


def _load(src):
    g = GLTF2().load(str(src))
    return g, bytearray(g.binary_blob())


def _write_acc(g, blob, idx, arr):
    acc = g.accessors[idx]
    bv = g.bufferViews[acc.bufferView]
    off = (bv.byteOffset or 0) + (acc.byteOffset or 0)
    raw = np.ascontiguousarray(arr.astype(_DT[acc.componentType])).tobytes()
    blob[off:off + len(raw)] = raw
    if acc.min is not None and arr.ndim == 2:
        acc.min = [float(x) for x in arr.min(axis=0)]
        acc.max = [float(x) for x in arr.max(axis=0)]


def _save(g, blob, dst):
    g.set_binary_blob(bytes(blob))
    g.buffers[0].byteLength = len(blob)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    g.save_binary(str(dst))


def prim_bone_names(g, blob) -> list[str]:
    """各プリミティブの支配ボーン名（rigid binding 前提で先頭頂点から取る）。"""
    names = []
    joints = g.skins[0].joints
    for m in g.meshes:
        for p in m.primitives:
            j = int(read_accessor(g, bytes(blob), p.attributes.JOINTS_0)[0, 0])
            names.append(g.nodes[joints[j]].name)
    return names


def _prims(g):
    return [p for m in g.meshes for p in m.primitives]


def scale_part(src, dst, bone: str, factor: float = 1.37):
    """ミクセル混入: 1 部位を重心まわりに非整数倍。"""
    g, blob = _load(src)
    done = False
    for p, name in zip(_prims(g), prim_bone_names(g, blob)):
        if name == bone:
            v = read_accessor(g, bytes(blob), p.attributes.POSITION).astype(np.float64)
            c = v.mean(axis=0)
            _write_acc(g, blob, p.attributes.POSITION, (v - c) * factor + c)
            done = True
    if not done:
        raise ValueError(f"bone not found: {bone}")
    _save(g, blob, dst)
    return {"defect": "mixel", "bone": bone, "factor": factor}


def detach_part(src, dst, bone: str, dy: float = 0.15):
    """浮遊: 1 部位を持ち上げて隣接部位との格子点共有を断つ。"""
    g, blob = _load(src)
    for p, name in zip(_prims(g), prim_bone_names(g, blob)):
        if name == bone:
            v = read_accessor(g, bytes(blob), p.attributes.POSITION).astype(np.float64)
            v[:, 1] += dy
            _write_acc(g, blob, p.attributes.POSITION, v)
    _save(g, blob, dst)
    return {"defect": "floating", "bone": bone, "dy": dy}


def sink_model(src, dst, dy: float = 0.1):
    """接地破綻: 全体を下へ。"""
    g, blob = _load(src)
    for p in _prims(g):
        v = read_accessor(g, bytes(blob), p.attributes.POSITION).astype(np.float64)
        v[:, 1] -= dy
        _write_acc(g, blob, p.attributes.POSITION, v)
    _save(g, blob, dst)
    return {"defect": "ground_penetration", "dy": dy}


def damp_clip(src, dst, clip: str, amplitude: float):
    """静止バイアス: 指定クリップの回転・並進を第 1 キー姿勢へ寄せ、振幅を amplitude 倍にする。"""
    g, blob = _load(src)
    anim = next(a for a in g.animations if a.name == clip)
    for ch in anim.channels:
        out = anim.samplers[ch.sampler].output
        arr = read_accessor(g, bytes(blob), out).astype(np.float64)
        base = arr[0]
        if ch.target.path == "rotation":
            sign = np.where((arr @ base)[:, None] < 0, -1.0, 1.0)
            a2 = arr * sign
            new = base + (a2 - base) * amplitude
            new /= np.linalg.norm(new, axis=1, keepdims=True)
        elif ch.target.path == "translation":
            new = base + (arr - base) * amplitude
        else:
            continue
        _write_acc(g, blob, out, new)
    _save(g, blob, dst)
    return {"defect": "static_bias", "clip": clip, "amplitude": amplitude}


def desaturate_palette(src, dst, mix: float = 1.0):
    """色彩破綻: パレットテクスチャを無彩色側へ寄せる。"""
    g, blob = _load(src)
    bv = g.bufferViews[g.images[0].bufferView]
    off, n = (bv.byteOffset or 0), bv.byteLength
    im = Image.open(io.BytesIO(bytes(blob[off:off + n]))).convert("RGBA")
    a = np.asarray(im).astype(np.float64)
    gray = a[..., :3].mean(axis=2, keepdims=True)
    a[..., :3] = a[..., :3] * (1 - mix) + gray * mix
    buf = io.BytesIO()
    Image.fromarray(a.astype(np.uint8), "RGBA").save(buf, format="PNG", optimize=False)
    raw = buf.getvalue()
    if len(raw) > n:
        raise ValueError("palette png grew; cannot patch in place")
    blob[off:off + len(raw)] = raw
    blob[off + len(raw):off + n] = b"\x00" * (n - len(raw))
    bv.byteLength = n  # 余りは 0 埋め（PNG IEND 以降は無視される）
    _save(g, blob, dst)
    return {"defect": "color_desaturation", "mix": mix}
