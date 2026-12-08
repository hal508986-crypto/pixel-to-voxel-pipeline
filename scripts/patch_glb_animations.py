"""既存リグ付き GLB のアニメーションだけを無劣化で差し替えるツール＆ローカルエディタサーバー。

メッシュ・パレット・uint16 プリミティブ分割・NEAREST サンプラー・inverseBindMatrices を
一切改変せず、`gltf.animations` だけを anim_editor.html 出力 JSON（anim-edit-v1）で
置き換え、Khronos glTF-Validator（0 errors / 0 warnings）まで自動検証する。

CLI 実行例:
  # JSON を既存 GLB へ無劣化適用して Khronos 検証
  .\\.venv\\Scripts\\python.exe scripts\\patch_glb_animations.py ^
      --in outputs\\bosses\\blackflame_dragon\\blackflame_dragon.glb ^
      --anim edited_anims.json ^
      --out outputs\\bosses\\blackflame_dragon\\blackflame_dragon_edited.glb

  # 既存 GLB から anim-edit-v1 JSON を抽出（確認・テスト用）
  .\\.venv\\Scripts\\python.exe scripts\\patch_glb_animations.py --extract model.glb --out anims.json

  # 疎パッチ（anim-patch-v1）: 指定 (clip, bone) だけ差し替え。対象外チャンネルは生バイトのまま完全不変
  .\\.venv\\Scripts\\python.exe scripts\\patch_glb_animations.py --patch patch.json ^
      --in outputs\\akane\\glb\\akane_swordswoman.glb --out outputs\\_experimental\\v1_anim_patch_poc\\patched.glb [--dry-run]

  パッチ JSON 例（キー回転は glTF ローカル軸。euler_deg はレスト相対 q = rest_q ⊗ q(XYZ度)、
  euler_deg_add は元アニメの同フレーム姿勢に対する相対、anchor:"original" は元値で固定）:
    {"schema": "pixel-to-voxel-pipeline/anim-patch-v1", "base_sha256": "<任意: 入力GLBのsha256>", "fps": 24,
     "patches": [{"clip": "Slash_Combo", "bone": "UpperArm_R", "mode": "merge_keys",
                  "keys": [{"frame": 2, "anchor": "original"},
                           {"frame": 6, "euler_deg_add": [-20, 0, 0], "ease": "ease_out"},
                           {"frame": 10, "anchor": "original"}]}]}
    mode=merge_keys: 最初〜最後のキー区間だけ再生成し区間外は元キーを保持 / mode=replace: 全区間を置換
    L/R ミラー: エントリに "mirror_to": "<対称ボーン>" または "mirror": true（mirror_name で自動解決）を付けると、
      X=0 面鏡映（anim_editor.html の mirrorQuatX と同一規約）で対称ボーンへ同じ調整を自動展開する。
      euler_deg / euler_deg_add → [x, -y, -z]、t / t_add → [-x, y, z]、q → 対側レスト ⊗ mirror(自レスト⁻¹ ⊗ q)。
      対称ボーンのレスト（親チェーン含む）が鏡像でなければ AnimPatchError（誤回転を黙って出さない）。

  # 誤差上限付きの疎キー抽出（LLM への REFINE / few-shot 文脈用。端点・極値・攻撃ピークは必ず保持）
  .\\.venv\\Scripts\\python.exe scripts\\patch_glb_animations.py --extract model.glb --simplify ^
      --simplify-deg 2.5 --simplify-m 0.008 [--clips Slash_Combo] --out sparse.json
    ※ vox 空間（Z-up）→ glTF（Y-up）は X 軸の符号が保存される（膝曲げ=+X・肘曲げ=-X はそのまま）。Y/Z は入れ替わる。

  # ローカルサーバー起動（ブラウザからリポジトリ内モデル読込＆ワンクリック Khronos 検証保存）
  .\\.venv\\Scripts\\python.exe scripts\\patch_glb_animations.py --serve --port 8765
"""

from __future__ import annotations

import argparse
import http.server
import json
import math
import mimetypes
import struct
import sys
import urllib.parse
import webbrowser
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from pygltflib import (
    Accessor,
    Animation,
    AnimationChannel,
    AnimationChannelTarget,
    AnimationSampler,
    BufferView,
    GLTF2,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from run_phase6_mesh_opt import _read_accessor_np, inspect_glb_deep, run_khronos_validator


def ease_scalar(u: float, mode: str) -> float:
    u = max(0.0, min(1.0, float(u)))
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
        return 1.0 if u >= 1.0 else 0.0
    return u * u * (3.0 - 2.0 * u)


def quat_normalize(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    n = float(np.linalg.norm(q))
    if n < 1e-9:
        return np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    return q / n


def quat_slerp(q0: np.ndarray, q1: np.ndarray, w: float) -> np.ndarray:
    a = quat_normalize(q0)
    b = quat_normalize(q1)
    dot = float(np.dot(a, b))
    if dot < 0.0:
        b = -b
        dot = -dot
    if dot > 0.9995:
        return quat_normalize(a + w * (b - a))
    theta0 = math.acos(max(-1.0, min(1.0, dot)))
    sin0 = math.sin(theta0)
    theta = theta0 * w
    s0 = math.cos(theta) - dot * math.sin(theta) / sin0
    s1 = math.sin(theta) / sin0
    return quat_normalize(s0 * a + s1 * b)


def _pack_view(gltf: GLTF2, blob: bytearray, data: bytes, target: int | None = None, stride: int | None = None) -> int:
    pad = (-len(blob)) % 4
    if pad:
        blob.extend(b"\x00" * pad)
    bv = BufferView(buffer=0, byteOffset=len(blob), byteLength=len(data), target=target, byteStride=stride)
    blob.extend(data)
    gltf.bufferViews.append(bv)
    return len(gltf.bufferViews) - 1


def _add_accessor(gltf: GLTF2, view: int, arr: np.ndarray, comp_type: int, acc_type: str, include_bounds: bool = False) -> int:
    kwargs: dict[str, Any] = {}
    if include_bounds:
        if arr.ndim == 1:
            kwargs["min"] = [float(arr.min())]
            kwargs["max"] = [float(arr.max())]
        else:
            kwargs["min"] = [float(v) for v in arr.min(axis=0)]
            kwargs["max"] = [float(v) for v in arr.max(axis=0)]
    gltf.accessors.append(
        Accessor(bufferView=view, componentType=comp_type, count=int(arr.shape[0]), type=acc_type, **kwargs)
    )
    return len(gltf.accessors) - 1


def _strip_existing_animations_and_compact(gltf: GLTF2, old_blob: bytes) -> bytearray:
    """メッシュ・スキン・画像・マテリアルを完全保持し、旧アニメーション専用バッファだけ掃除する。"""
    used_accessors: set[int] = set()
    for mesh in (gltf.meshes or []):
        for prim in (mesh.primitives or []):
            if prim.indices is not None:
                used_accessors.add(prim.indices)
            attrs = prim.attributes.__dict__
            for val in attrs.values():
                if isinstance(val, int):
                    used_accessors.add(val)
            for morph in (prim.targets or []):
                for val in morph.__dict__.values():
                    if isinstance(val, int):
                        used_accessors.add(val)
    for skin in (gltf.skins or []):
        if skin.inverseBindMatrices is not None:
            used_accessors.add(skin.inverseBindMatrices)

    used_views: set[int] = set()
    for ai in used_accessors:
        bv = gltf.accessors[ai].bufferView
        if bv is not None:
            used_views.add(bv)
        sp = gltf.accessors[ai].sparse
        if sp is not None:
            used_views.add(sp.indices.bufferView)
            used_views.add(sp.values.bufferView)
    for img in (gltf.images or []):
        if img.bufferView is not None:
            used_views.add(img.bufferView)

    old_views = gltf.bufferViews or []
    old_accs = gltf.accessors or []
    gltf.bufferViews = []
    gltf.accessors = []
    new_blob = bytearray()

    bv_map: dict[int, int] = {}
    for old_vi in sorted(used_views):
        v = old_views[old_vi]
        off = v.byteOffset or 0
        raw = old_blob[off : off + v.byteLength]
        bv_map[old_vi] = _pack_view(gltf, new_blob, raw, target=v.target, stride=v.byteStride)

    acc_map: dict[int, int] = {}
    for old_ai in sorted(used_accessors):
        a = old_accs[old_ai]
        new_a = replace(a, bufferView=bv_map[a.bufferView] if a.bufferView is not None else None)
        if new_a.sparse is not None:
            new_a.sparse = replace(
                new_a.sparse,
                indices=replace(new_a.sparse.indices, bufferView=bv_map[new_a.sparse.indices.bufferView]),
                values=replace(new_a.sparse.values, bufferView=bv_map[new_a.sparse.values.bufferView]),
            )
        acc_map[old_ai] = len(gltf.accessors)
        gltf.accessors.append(new_a)

    for mesh in (gltf.meshes or []):
        for prim in (mesh.primitives or []):
            if prim.indices is not None:
                prim.indices = acc_map[prim.indices]
            for k, val in list(prim.attributes.__dict__.items()):
                if isinstance(val, int):
                    setattr(prim.attributes, k, acc_map[val])
            for morph in (prim.targets or []):
                for k, val in list(morph.__dict__.items()):
                    if isinstance(val, int):
                        setattr(morph, k, acc_map[val])
    for skin in (gltf.skins or []):
        if skin.inverseBindMatrices is not None:
            skin.inverseBindMatrices = acc_map[skin.inverseBindMatrices]
    for img in (gltf.images or []):
        if img.bufferView is not None:
            img.bufferView = bv_map[img.bufferView]

    gltf.animations = []
    return new_blob


def _sample_bone_keys(
    keys: list[dict[str, Any]],
    frames: int,
    rest_t: np.ndarray,
    rest_q: np.ndarray,
    rest_s: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """スパースなキー配列を 0..frames の全フレームへ緩急補間（SLERP＋最短符号連続）で展開する。"""
    sorted_keys = sorted(keys, key=lambda k: int(k["frame"]))
    out_t = np.zeros((frames + 1, 3), dtype=np.float64)
    out_q = np.zeros((frames + 1, 4), dtype=np.float64)
    out_s = np.ones((frames + 1, 3), dtype=np.float64)

    def get_tqs(k: dict[str, Any]):
        t = np.asarray(k.get("t", rest_t), dtype=np.float64)
        q = quat_normalize(np.asarray(k.get("q", rest_q), dtype=np.float64))
        s = np.asarray(k.get("s", rest_s), dtype=np.float64)
        return t, q, s

    f_first = max(0, min(frames, int(sorted_keys[0]["frame"])))
    t0, q0, s0 = get_tqs(sorted_keys[0])
    out_t[: f_first + 1] = t0
    out_q[: f_first + 1] = q0
    out_s[: f_first + 1] = s0

    f_last = max(0, min(frames, int(sorted_keys[-1]["frame"])))
    tl, ql, sl = get_tqs(sorted_keys[-1])
    out_t[f_last:] = tl
    out_q[f_last:] = ql
    out_s[f_last:] = sl

    for k0, k1 in zip(sorted_keys, sorted_keys[1:]):
        f0 = max(0, min(frames, int(k0["frame"])))
        f1 = max(0, min(frames, int(k1["frame"])))
        ta, qa, sa = get_tqs(k0)
        tb, qb, sb = get_tqs(k1)
        if f1 <= f0:
            out_t[f1], out_q[f1], out_s[f1] = tb, qb, sb
            continue
        ease = str(k1.get("ease", "smooth"))
        # スケールの既定 easing は anim_editor.html / humanoid_rig3h.sample_track と同一:
        # scale_ease → ease → （未指定なら）0.5 超のジャンプは step、それ以外は linear
        if "scale_ease" in k1:
            scale_ease = str(k1["scale_ease"])
        elif "ease" in k1:
            scale_ease = ease
        else:
            scale_ease = "step" if float(np.max(np.abs(sb - sa))) > 0.5 else "linear"
        span = float(f1 - f0)
        for f in range(f0, f1 + 1):
            u = (f - f0) / span
            w = ease_scalar(u, ease)
            ws = ease_scalar(u, scale_ease)
            out_t[f] = ta + (tb - ta) * w
            out_q[f] = quat_slerp(qa, qb, w)
            out_s[f] = sa + (sb - sa) * ws

    # 隣接フレーム間のクォータニオン符号連続性を保証（SLERP 180度フリップ防止）
    for f in range(1, frames + 1):
        if float(np.dot(out_q[f - 1], out_q[f])) < 0.0:
            out_q[f] = -out_q[f]

    return out_t.astype(np.float32), out_q.astype(np.float32), out_s.astype(np.float32)


def patch_glb_animations(in_glb: Path, anim_doc: dict[str, Any], out_glb: Path) -> dict[str, Any]:
    """元 GLB のメッシュ・スキン・テクスチャを一切触らず animations のみ無劣化差し替えし Khronos 検証する。"""
    gltf = GLTF2().load(str(in_glb))
    old_blob = gltf.binary_blob()
    new_blob = _strip_existing_animations_and_compact(gltf, old_blob)

    fps = max(1.0, float(anim_doc.get("fps", 24)))
    joint_indices = list(gltf.skins[0].joints) if gltf.skins else list(range(len(gltf.nodes)))
    name_to_node: dict[str, int] = {}
    for ni in joint_indices:
        nm = gltf.nodes[ni].name
        if nm and nm not in name_to_node:
            name_to_node[nm] = ni
    for ni, node in enumerate(gltf.nodes):
        if node.name and node.name not in name_to_node:
            name_to_node[node.name] = ni

    time_acc_cache: dict[int, int] = {}

    def get_time_accessor(frames: int) -> int:
        if frames not in time_acc_cache:
            times = (np.arange(frames + 1, dtype=np.float32) / np.float32(fps)).astype("<f4")
            bv = _pack_view(gltf, new_blob, times.tobytes())
            time_acc_cache[frames] = _add_accessor(gltf, bv, times, 5126, "SCALAR", include_bounds=True)
        return time_acc_cache[frames]

    clips = anim_doc.get("clips", [])
    for clip in clips:
        cname = str(clip.get("name", "Clip"))
        frames = max(1, int(clip.get("frames", 24)))
        loop = bool(clip.get("loop", True))
        tracks: dict[str, list[dict[str, Any]]] = clip.get("tracks", {})

        time_acc = get_time_accessor(frames)
        samplers: list[AnimationSampler] = []
        channels: list[AnimationChannel] = []

        for bone_name, keys in tracks.items():
            if not keys or bone_name not in name_to_node:
                continue
            ni = name_to_node[bone_name]
            node = gltf.nodes[ni]
            rest_t = np.asarray(node.translation if node.translation is not None else [0.0, 0.0, 0.0], dtype=np.float64)
            rest_q = quat_normalize(np.asarray(node.rotation if node.rotation is not None else [0.0, 0.0, 0.0, 1.0], dtype=np.float64))
            rest_s = np.asarray(node.scale if node.scale is not None else [1.0, 1.0, 1.0], dtype=np.float64)

            arr_t, arr_q, arr_s = _sample_bone_keys(keys, frames, rest_t, rest_q, rest_s)

            # 変化があるチャンネルのみ出力（回転はキーがあれば必ず出力）
            has_rot = any("q" in k for k in keys) or float(np.max(np.abs(arr_q - rest_q))) > 1e-5
            # レストとの差が 1e-6 を超えれば出力する（旧 1e-5 は微小オフセットを捨て往復誤差 1.4e-6 を生んだ。
            # 完全一致比較にするとエディタの 1e-6 丸めノイズで全ボーンに移動チャンネルが増えるため 1e-6 とする）
            has_tr = any("t" in k for k in keys) and float(np.max(np.abs(arr_t - rest_t))) > 1e-6
            has_sc = any("s" in k for k in keys) and float(np.max(np.abs(arr_s - rest_s))) > 1e-6

            if has_tr:
                bv = _pack_view(gltf, new_blob, arr_t.astype("<f4").tobytes())
                out_acc = _add_accessor(gltf, bv, arr_t.astype("<f4"), 5126, "VEC3", include_bounds=False)
                si = len(samplers)
                samplers.append(AnimationSampler(input=time_acc, output=out_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=si, target=AnimationChannelTarget(node=ni, path="translation")))
            if has_rot:
                bv = _pack_view(gltf, new_blob, arr_q.astype("<f4").tobytes())
                out_acc = _add_accessor(gltf, bv, arr_q.astype("<f4"), 5126, "VEC4", include_bounds=False)
                si = len(samplers)
                samplers.append(AnimationSampler(input=time_acc, output=out_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=si, target=AnimationChannelTarget(node=ni, path="rotation")))
            if has_sc:
                bv = _pack_view(gltf, new_blob, arr_s.astype("<f4").tobytes())
                out_acc = _add_accessor(gltf, bv, arr_s.astype("<f4"), 5126, "VEC3", include_bounds=False)
                si = len(samplers)
                samplers.append(AnimationSampler(input=time_acc, output=out_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=si, target=AnimationChannelTarget(node=ni, path="scale")))

        # 空クリップは Khronos 警告を避けるためルート回転のダミー 1 チャンネルを置く
        if not channels and joint_indices:
            ni = joint_indices[0]
            node = gltf.nodes[ni]
            rest_q = quat_normalize(np.asarray(node.rotation if node.rotation is not None else [0.0, 0.0, 0.0, 1.0], dtype=np.float64))
            arr_q = np.tile(rest_q.astype("<f4"), (frames + 1, 1))
            bv = _pack_view(gltf, new_blob, arr_q.tobytes())
            out_acc = _add_accessor(gltf, bv, arr_q, 5126, "VEC4", include_bounds=False)
            samplers.append(AnimationSampler(input=time_acc, output=out_acc, interpolation="LINEAR"))
            channels.append(AnimationChannel(sampler=0, target=AnimationChannelTarget(node=ni, path="rotation")))

        gltf.animations.append(Animation(name=cname, samplers=samplers, channels=channels, extras={"loop": loop}))

    # サンプラー NEAREST + CLAMP_TO_EDGE を念のため維持
    for smp in (gltf.samplers or []):
        smp.magFilter = 9728
        smp.minFilter = 9728
        smp.wrapS = 33071
        smp.wrapT = 33071

    pad = (-len(new_blob)) % 4
    if pad:
        new_blob.extend(b"\x00" * pad)
    gltf.buffers[0].byteLength = len(new_blob)
    gltf.set_binary_blob(bytes(new_blob))
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    gltf.save(str(out_glb))

    metrics = inspect_glb_deep(out_glb.resolve())
    if metrics.get("khronos_errors") or metrics.get("khronos_warnings"):
        kv = run_khronos_validator(out_glb.resolve())
        metrics["khronos_sample_errors"] = kv.get("sampleErrors", [])[:5]
        metrics["khronos_sample_warnings"] = kv.get("sampleWarnings", [])[:5]
    return metrics


def extract_glb_animations(in_glb: Path, fps: int = 24) -> dict[str, Any]:
    """既存 GLB から anim-edit-v1 形式の JSON を抽出する。"""
    gltf = GLTF2().load(str(in_glb))
    blob = gltf.binary_blob()
    clips_out = []
    for anim in (gltf.animations or []):
        max_t = 0.0
        for ch in anim.channels:
            times = _read_accessor_np(gltf, blob, anim.samplers[ch.sampler].input)
            if len(times):
                max_t = max(max_t, float(times[-1]))
        frames = max(1, int(round(max_t * fps)))
        loop = bool((anim.extras or {}).get("loop", anim.name in ("Idle", "Walk", "Fly", "Loop")))

        per_bone_frames: dict[str, dict[int, dict[str, Any]]] = {}
        for ch in anim.channels:
            ni = ch.target.node
            if ni is None:
                continue
            bname = gltf.nodes[ni].name or f"Node_{ni}"
            samp = anim.samplers[ch.sampler]
            times = _read_accessor_np(gltf, blob, samp.input)
            vals = _read_accessor_np(gltf, blob, samp.output)
            bm = per_bone_frames.setdefault(bname, {})
            for t_sec, val in zip(times, vals):
                fr = int(round(float(t_sec) * fps))
                entry = bm.setdefault(fr, {"frame": fr, "ease": "linear"})
                # 丸めずに float32 の厳密値を保持する（往復で誤差を積まない）
                if ch.target.path == "translation":
                    entry["t"] = [float(x) for x in val]
                elif ch.target.path == "rotation":
                    entry["q"] = [float(x) for x in quat_normalize(val)]
                elif ch.target.path == "scale":
                    entry["s"] = [float(x) for x in val]

        tracks = {bn: [bm[f] for f in sorted(bm)] for bn, bm in per_bone_frames.items()}
        clips_out.append({"name": anim.name or "Clip", "frames": frames, "loop": loop, "tracks": tracks})

    return {"schema": "pixel-to-voxel-pipeline/anim-edit-v1", "fps": fps, "clips": clips_out}


# ---------------------------------------------------------------------------
# 疎パッチ（anim-patch-v1）: 対象 (clip, bone, path) だけを差し替え、他チャンネルは生バイトのまま保持する
# ---------------------------------------------------------------------------
PATCH_SCHEMA = "pixel-to-voxel-pipeline/anim-patch-v1"
_DOC_FIELDS = {"schema", "base_sha256", "fps", "patches", "note", "description", "target_glb"}
_ENTRY_FIELDS = {"clip", "bone", "mode", "keys", "note", "mirror", "mirror_to"}
_KEY_FIELDS = {"frame", "ease", "scale_ease", "anchor", "q", "euler_deg", "euler_deg_add", "t", "t_add", "s", "note"}
_ROT_FIELDS = ("q", "euler_deg", "euler_deg_add")
_TR_FIELDS = ("t", "t_add")
_EASES = {"linear", "smooth", "ease_in", "ease_out", "snap", "step"}
_COMP_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
_TYPE_N = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


class AnimPatchError(ValueError):
    """パッチ文書の不備（未知のクリップ/ボーン・範囲外フレーム・sha 不一致など）。黙殺せず必ず送出する。"""


# ---------------------------------------------------------------------------
# L/R ミラー（X=0 面鏡映）
# ---------------------------------------------------------------------------
MIRROR_REST_TOL_DEG = 0.5
MIRROR_REST_TOL_M = 1e-4


def mirror_quat_x(q) -> np.ndarray:
    """X=0 面に対する鏡映（anim_editor.html mirrorQuatX と同一: [qx, -qy, -qz, qw]）。"""
    q = np.asarray(q, dtype=np.float64)
    return np.array([q[0], -q[1], -q[2], q[3]], dtype=np.float64)


def check_mirror_rest(rig, src_node: int, dst_node: int) -> None:
    """src/dst（とその親チェーン）のレストが X 鏡像であることを検証する。共通祖先まで遡る。"""
    from gltf_rig_eval import joint_parent, q_angle_deg

    a, b = src_node, dst_node
    while a != b:
        if a < 0 or b < 0:
            raise AnimPatchError(f"mirror: '{rig.names[src_node]}' と '{rig.names[dst_node]}' の親チェーンが鏡像対応していません")
        ta, tb = np.asarray(rig.rest_t[a]), np.asarray(rig.rest_t[b])
        dq = q_angle_deg(mirror_quat_x(rig.rest_q[a]), rig.rest_q[b])
        dt = float(np.abs(np.array([-ta[0], ta[1], ta[2]]) - tb).max())
        ds = float(np.abs(np.asarray(rig.rest_s[a]) - np.asarray(rig.rest_s[b])).max())
        if dq > MIRROR_REST_TOL_DEG or dt > MIRROR_REST_TOL_M or ds > 1e-6:
            raise AnimPatchError(
                f"mirror: '{rig.names[a]}' と '{rig.names[b]}' のレストが鏡像ではありません"
                f"（回転差 {dq:.3f}°, 位置差 {dt:.6f} m, スケール差 {ds:.6f}）。鏡像展開すると誤回転になるため拒否します")
        a, b = joint_parent(rig, a), joint_parent(rig, b)


def mirror_key(k: dict[str, Any], rest_src, rest_dst) -> dict[str, Any]:
    """1 キーを X 鏡映して対称ボーン用のキーにする（ease / anchor / s はそのまま）。"""
    from gltf_rig_eval import q_conj, q_mul, q_normalize

    m = dict(k)
    for f in ("euler_deg", "euler_deg_add"):
        if f in k:
            x, y, z = (float(v) for v in k[f])
            m[f] = [x, -y, -z]
    for f in ("t", "t_add"):
        if f in k:
            x, y, z = (float(v) for v in k[f])
            m[f] = [-x, y, z]
    if "q" in k:
        delta = q_mul(q_conj(rest_src), q_normalize(k["q"]))  # レスト相対の差分に直してから鏡映
        m["q"] = [float(v) for v in q_normalize(q_mul(rest_dst, mirror_quat_x(delta)))]
    return m


def _accessor_raw_bytes(acc: Accessor, views: list, blob: bytes) -> bytes:
    """accessor の生バイトを詰めて取り出す（byteStride を解除、値は 1 bit も変えない）。"""
    if acc.sparse is not None:
        raise AnimPatchError("sparse accessor を含むアニメーションは未対応です")
    elem = _COMP_SIZE[acc.componentType] * _TYPE_N[acc.type]
    if acc.bufferView is None:
        return bytes(elem * acc.count)
    v = views[acc.bufferView]
    stride = v.byteStride or elem
    start = (v.byteOffset or 0) + (acc.byteOffset or 0)
    if stride == elem:
        return bytes(blob[start : start + elem * acc.count])
    return b"".join(blob[start + i * stride : start + i * stride + elem] for i in range(acc.count))


def _copy_accessor(gltf: GLTF2, new_blob: bytearray, acc: Accessor, views: list, old_blob: bytes) -> int:
    raw = _accessor_raw_bytes(acc, views, old_blob)
    bv = _pack_view(gltf, new_blob, raw)
    gltf.accessors.append(Accessor(
        bufferView=bv, componentType=acc.componentType, count=acc.count, type=acc.type,
        normalized=acc.normalized, min=list(acc.min) if acc.min is not None else None,
        max=list(acc.max) if acc.max is not None else None,
    ))
    return len(gltf.accessors) - 1


def _ease_for(key: dict[str, Any], path: str, a: np.ndarray, b: np.ndarray) -> str:
    if path == "scale":
        if "scale_ease" in key:
            return str(key["scale_ease"])
        if "ease" in key:
            return str(key["ease"])
        return "step" if float(np.max(np.abs(b - a))) > 0.5 else "linear"
    return str(key.get("ease", "smooth"))


def _validate_patch_doc(doc: dict[str, Any], rig, src_sha: str) -> tuple[float, list[dict[str, Any]]]:
    if not isinstance(doc, dict):
        raise AnimPatchError("パッチ文書は JSON オブジェクトである必要があります")
    unknown = set(doc) - _DOC_FIELDS
    if unknown:
        raise AnimPatchError(f"パッチ文書に未知のフィールドがあります: {sorted(unknown)}")
    if "schema" in doc and doc["schema"] != PATCH_SCHEMA:
        raise AnimPatchError(f"schema が {PATCH_SCHEMA} ではありません: {doc['schema']}")
    base = doc.get("base_sha256")
    if base is not None and str(base).lower() != src_sha:
        raise AnimPatchError(f"base_sha256 が入力 GLB と一致しません（期待 {base} / 実際 {src_sha}）")
    fps = float(doc.get("fps", 24))
    if not (fps > 0):
        raise AnimPatchError(f"fps が不正です: {fps}")
    entries = doc.get("patches")
    if not isinstance(entries, list) or not entries:
        raise AnimPatchError("patches が空、または配列ではありません")
    clip_names = [c.name for c in rig.clips]
    bone_names = sorted({rig.names[n] for n in rig.joints} or set(rig.names))
    seen: set[tuple[str, str]] = set()
    out = []
    for ei, e in enumerate(entries):
        where = f"patches[{ei}]"
        if not isinstance(e, dict):
            raise AnimPatchError(f"{where} はオブジェクトである必要があります")
        unk = set(e) - _ENTRY_FIELDS
        if unk:
            raise AnimPatchError(f"{where} に未知のフィールドがあります: {sorted(unk)}")
        cname, bname, mode = e.get("clip"), e.get("bone"), e.get("mode", "merge_keys")
        if cname not in clip_names:
            raise AnimPatchError(f"{where}: 未知のクリップ名 '{cname}'（利用可能: {clip_names}）")
        if rig.node_index(str(bname)) is None or bname not in set(rig.names):
            raise AnimPatchError(f"{where}: 未知のボーン名 '{bname}'（利用可能: {bone_names}）")
        if mode not in ("replace", "merge_keys"):
            raise AnimPatchError(f"{where}: mode は replace / merge_keys のいずれかです: {mode}")
        if (cname, bname) in seen:
            raise AnimPatchError(f"{where}: ({cname}, {bname}) が重複しています（1 エントリにまとめてください）")
        seen.add((cname, bname))
        clip = rig.clip_by_name(cname)
        max_frame = max(1, int(round(clip.duration * fps)))
        keys = e.get("keys")
        if not isinstance(keys, list) or not keys:
            raise AnimPatchError(f"{where}: keys が空です")
        frames_seen: set[int] = set()
        for ki, k in enumerate(keys):
            kw = f"{where}.keys[{ki}]"
            if not isinstance(k, dict):
                raise AnimPatchError(f"{kw} はオブジェクトである必要があります")
            unk = set(k) - _KEY_FIELDS
            if unk:
                raise AnimPatchError(f"{kw} に未知のフィールドがあります: {sorted(unk)}")
            f = k.get("frame")
            if not isinstance(f, int) or isinstance(f, bool):
                raise AnimPatchError(f"{kw}: frame は整数で指定してください: {f!r}")
            if f < 0 or f > max_frame:
                raise AnimPatchError(f"{kw}: frame {f} がクリップ '{cname}' の範囲 0..{max_frame} 外です")
            if f in frames_seen:
                raise AnimPatchError(f"{kw}: frame {f} が重複しています")
            frames_seen.add(f)
            rots = [r for r in _ROT_FIELDS if r in k]
            trs = [r for r in _TR_FIELDS if r in k]
            if len(rots) > 1 or len(trs) > 1:
                raise AnimPatchError(f"{kw}: 回転（{rots}）または移動（{trs}）が複数指定されています")
            if "anchor" in k:
                if k["anchor"] != "original":
                    raise AnimPatchError(f"{kw}: anchor は 'original' のみ指定できます")
                if rots or trs or "s" in k:
                    raise AnimPatchError(f"{kw}: anchor と値の同時指定はできません")
            for ef in ("ease", "scale_ease"):
                if ef in k and k[ef] not in _EASES:
                    raise AnimPatchError(f"{kw}: {ef} が不正です: {k[ef]}（{sorted(_EASES)}）")
            for vf, n in (("q", 4), ("euler_deg", 3), ("euler_deg_add", 3), ("t", 3), ("t_add", 3), ("s", 3)):
                if vf in k:
                    v = k[vf]
                    if not isinstance(v, list) or len(v) != n or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in v):
                        raise AnimPatchError(f"{kw}: {vf} は有限数 {n} 要素の配列で指定してください")
        paths = []
        if any(any(r in k for r in _ROT_FIELDS) for k in keys):
            paths.append("rotation")
        if any(any(r in k for r in _TR_FIELDS) for k in keys):
            paths.append("translation")
        if any("s" in k for k in keys):
            paths.append("scale")
        if not paths:
            raise AnimPatchError(f"{where}: 値を持つキーがありません（anchor だけでは変更できません）")
        sorted_keys = sorted(keys, key=lambda k: int(k["frame"]))
        out.append({"clip": cname, "bone": bname, "mode": mode, "paths": paths, "keys": sorted_keys})
        target = _resolve_mirror_target(e, bname, where, rig, bone_names)
        if target is not None:
            if (cname, target) in seen:
                raise AnimPatchError(f"{where}: ミラー展開先 ({cname}, {target}) が重複しています（1 エントリにまとめてください）")
            seen.add((cname, target))
            src_n, dst_n = rig.node_index(bname), rig.node_index(target)
            check_mirror_rest(rig, src_n, dst_n)
            out.append({"clip": cname, "bone": target, "mode": mode, "paths": paths, "mirrored_from": bname,
                        "keys": [mirror_key(k, rig.rest_q[src_n], rig.rest_q[dst_n]) for k in sorted_keys]})
    return fps, out


def _resolve_mirror_target(e: dict[str, Any], bname: str, where: str, rig, bone_names) -> str | None:
    """mirror_to / mirror:true から鏡像展開先のボーン名を解決する（指定なしは None）。"""
    from gltf_rig_eval import mirror_name

    if "mirror_to" in e:
        target = e["mirror_to"]
    elif e.get("mirror") is True:
        target = mirror_name(str(bname))
        if target is None:
            raise AnimPatchError(f"{where}: mirror: '{bname}' の対称ボーン名を解決できません（mirror_to で明示してください）")
    elif e.get("mirror") not in (None, False):
        raise AnimPatchError(f"{where}: mirror は true / false で指定してください: {e.get('mirror')!r}")
    else:
        return None
    if not isinstance(target, str) or rig.node_index(target) is None or target not in set(rig.names):
        raise AnimPatchError(f"{where}: mirror 先の未知のボーン名 '{target}'（利用可能: {bone_names}）")
    if target == bname:
        raise AnimPatchError(f"{where}: mirror 先が自分自身です: {target}")
    return target


def _plan_channel(rig, clip, node: int, path: str, mode: str, keys: list[dict[str, Any]], fps: float):
    """1 チャンネル分の新しい出力値（元の入力時刻上）と差分統計を計算する。"""
    from gltf_rig_eval import euler_xyz_deg_to_q, q_angle_deg, q_mul, q_normalize, q_slerp, sample_channel

    ch = next((c for c in clip.channels if c.node == node and c.path == path), None)
    rest = {"translation": rig.rest_t[node], "rotation": rig.rest_q[node], "scale": rig.rest_s[node]}[path]
    if ch is not None:
        times = ch.times
        if ch.interpolation == "CUBICSPLINE":
            orig_vals = np.stack([sample_channel(ch, float(t)) for t in times])
        else:
            orig_vals = ch.values.copy()
    else:
        times = clip.key_times()
        orig_vals = np.tile(np.asarray(rest, dtype=np.float64), (len(times), 1))

    def orig_at(f: int) -> np.ndarray:
        if ch is None:
            return np.asarray(rest, dtype=np.float64)
        # フレームが元キー時刻と一致するなら補間せず元キー値をそのまま使う（float32 時刻の丸め誤差対策）
        hit = np.flatnonzero(np.abs(times * fps - f) < 1e-4)
        if len(hit):
            return orig_vals[int(hit[0])].copy()
        return sample_channel(ch, f / fps)

    def key_value(k: dict[str, Any]) -> np.ndarray:
        f = int(k["frame"])
        fallback = orig_at(f) if mode == "merge_keys" else np.asarray(rest, dtype=np.float64)
        if k.get("anchor") == "original":
            return orig_at(f)
        if path == "rotation":
            if "q" in k:
                return q_normalize(k["q"])
            if "euler_deg" in k:
                return q_mul(rest, euler_xyz_deg_to_q(*k["euler_deg"]))  # レスト相対: q = rest_q ⊗ q_delta
            if "euler_deg_add" in k:
                return q_mul(orig_at(f), euler_xyz_deg_to_q(*k["euler_deg_add"]))  # 元姿勢相対
            return fallback
        if path == "translation":
            if "t" in k:
                return np.asarray(k["t"], dtype=np.float64)
            if "t_add" in k:
                return orig_at(f) + np.asarray(k["t_add"], dtype=np.float64)
            return fallback
        return np.asarray(k["s"], dtype=np.float64) if "s" in k else fallback

    kf = [int(k["frame"]) for k in keys]
    kv = [key_value(k) for k in keys]
    new_vals = orig_vals.copy()
    u_all = times * fps
    eps = 1e-4
    if mode == "replace":
        mask = np.ones(len(times), dtype=bool)
    else:
        mask = (u_all >= kf[0] - eps) & (u_all <= kf[-1] + eps)
    for i in np.flatnonzero(mask):
        u = float(u_all[i])
        if u <= kf[0] + eps:
            v = kv[0]
        elif u >= kf[-1] - eps:
            v = kv[-1]
        else:
            s = int(np.searchsorted(kf, u, side="right") - 1)
            a, b = kv[s], kv[s + 1]
            alpha = (u - kf[s]) / float(kf[s + 1] - kf[s])
            w = ease_scalar(alpha, _ease_for(keys[s + 1], path, a, b))
            v = q_slerp(a, b, w) if path == "rotation" else a + (b - a) * w
        new_vals[i] = v
    notes = []
    if path == "rotation":
        # 隣接サンプルの符号連続性（パッチ区間内のみ調整し、区間外の元値は 1 bit も変えない）
        for i in np.flatnonzero(mask):
            prev = new_vals[i - 1] if i > 0 else None
            if prev is not None and float(np.dot(prev, new_vals[i])) < 0.0:
                new_vals[i] = -new_vals[i]
        idx = np.flatnonzero(mask)
        if len(idx) and idx[-1] + 1 < len(new_vals) and float(np.dot(new_vals[idx[-1]], new_vals[idx[-1] + 1])) < 0.0:
            notes.append("パッチ区間末尾と後続の元キーで符号が反転（最短経路補間では無害）")
    out32 = new_vals.astype("<f4")
    orig32 = orig_vals.astype("<f4")
    if ch is not None and ch.interpolation != "CUBICSPLINE":
        orig32 = ch.values.astype("<f4")
    changed = np.any(out32 != orig32, axis=1)
    frames_changed = np.round(u_all[changed]).astype(int)
    stat: dict[str, Any] = {
        "clip": clip.name, "bone": rig.names[node], "path": path, "mode": mode,
        "created_channel": ch is None,
        "interpolation_before": ch.interpolation if ch is not None else None,
        "interpolation_after": "LINEAR",
        "samples": int(len(times)),
        "changed_samples": int(changed.sum()),
        "changed_frame_range": [int(frames_changed.min()), int(frames_changed.max())] if changed.any() else None,
        "max_abs_component_delta": float(np.abs(out32.astype(np.float64) - orig32.astype(np.float64)).max()) if len(times) else 0.0,
        "key_frames": kf,
    }
    if path == "rotation":
        stat["max_angle_delta_deg"] = round(max((q_angle_deg(a, b) for a, b in zip(orig_vals, new_vals)), default=0.0), 4)
    if notes:
        stat["notes"] = notes
    return out32, stat, ch


def apply_anim_patch(
    in_glb: Path,
    patch_doc: dict[str, Any],
    out_glb: Path,
    *,
    dry_run: bool = False,
    validate: bool = True,
) -> dict[str, Any]:
    """疎パッチを適用する。対象外のクリップ・チャンネルは accessor の生バイトをそのまま複製して完全不変を保証する。

    返り値: {"dry_run", "summary": [(clip, bone, path) ごとの差分], "metrics": inspect_glb_deep（validate 時）}
    """
    from gltf_rig_eval import file_sha256, load_rig

    in_glb, out_glb = Path(in_glb), Path(out_glb)
    if in_glb.resolve() == out_glb.resolve():
        raise AnimPatchError("出力先が入力 GLB と同一です（入力は上書きしません）")
    src_sha = file_sha256(in_glb)
    rig = load_rig(in_glb)
    fps, entries = _validate_patch_doc(patch_doc, rig, src_sha)

    replacements: dict[tuple[int, int, str], np.ndarray] = {}
    created: dict[int, list[tuple[int, str, np.ndarray]]] = {}
    summary = []
    for e in entries:
        clip = rig.clip_by_name(e["clip"])
        node = rig.node_index(e["bone"])
        for path in e["paths"]:
            vals, stat, ch = _plan_channel(rig, clip, node, path, e["mode"], e["keys"], fps)
            if e.get("mirrored_from"):
                stat["mirrored_from"] = e["mirrored_from"]
            summary.append(stat)
            if ch is None:
                created.setdefault(clip.index, []).append((node, path, vals))
            else:
                replacements[(clip.index, node, path)] = vals

    result: dict[str, Any] = {"dry_run": dry_run, "input": str(in_glb), "input_sha256": src_sha,
                              "output": str(out_glb), "fps": fps, "summary": summary}
    if dry_run:
        return result

    gltf = GLTF2().load(str(in_glb))
    old_blob = gltf.binary_blob()
    old_views = list(gltf.bufferViews or [])
    old_accs = list(gltf.accessors or [])
    old_anims = list(gltf.animations or [])
    new_blob = _strip_existing_animations_and_compact(gltf, old_blob)

    input_map: dict[int, int] = {}

    def map_input(old_ai: int) -> int:
        if old_ai not in input_map:
            input_map[old_ai] = _copy_accessor(gltf, new_blob, old_accs[old_ai], old_views, old_blob)
        return input_map[old_ai]

    for ai, anim in enumerate(old_anims):
        samplers: list[AnimationSampler] = []
        channels: list[AnimationChannel] = []
        sampler_map: dict[int, int] = {}
        longest_input = None
        for ch in anim.channels:
            s = anim.samplers[ch.sampler]
            if longest_input is None or old_accs[s.input].count > old_accs[longest_input].count:
                longest_input = s.input
            key = (ai, ch.target.node, ch.target.path)
            if key in replacements:
                vals = replacements[key]
                bv = _pack_view(gltf, new_blob, vals.tobytes())
                out_acc = _add_accessor(gltf, bv, vals, 5126, "VEC4" if vals.shape[1] == 4 else "VEC3")
                samplers.append(AnimationSampler(input=map_input(s.input), output=out_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=len(samplers) - 1,
                                                 target=AnimationChannelTarget(node=ch.target.node, path=ch.target.path)))
                continue
            if ch.sampler not in sampler_map:
                out_acc = _copy_accessor(gltf, new_blob, old_accs[s.output], old_views, old_blob)
                samplers.append(AnimationSampler(input=map_input(s.input), output=out_acc, interpolation=s.interpolation))
                sampler_map[ch.sampler] = len(samplers) - 1
            channels.append(AnimationChannel(sampler=sampler_map[ch.sampler],
                                             target=AnimationChannelTarget(node=ch.target.node, path=ch.target.path)))
        for node, path, vals in created.get(ai, []):
            if longest_input is None:
                raise AnimPatchError(f"クリップ '{anim.name}' に既存チャンネルが無く入力時刻を決められません")
            bv = _pack_view(gltf, new_blob, vals.tobytes())
            out_acc = _add_accessor(gltf, bv, vals, 5126, "VEC4" if vals.shape[1] == 4 else "VEC3")
            samplers.append(AnimationSampler(input=map_input(longest_input), output=out_acc, interpolation="LINEAR"))
            channels.append(AnimationChannel(sampler=len(samplers) - 1, target=AnimationChannelTarget(node=node, path=path)))
        gltf.animations.append(Animation(name=anim.name, samplers=samplers, channels=channels,
                                         extras=anim.extras, extensions=anim.extensions))

    pad = (-len(new_blob)) % 4
    if pad:
        new_blob.extend(b"\x00" * pad)
    gltf.buffers[0].byteLength = len(new_blob)
    gltf.set_binary_blob(bytes(new_blob))
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    gltf.save(str(out_glb))
    result["output_sha256"] = file_sha256(out_glb)
    if validate:
        metrics = inspect_glb_deep(out_glb.resolve())
        if metrics.get("khronos_errors") or metrics.get("khronos_warnings"):
            kv = run_khronos_validator(out_glb.resolve())
            metrics["khronos_sample_errors"] = kv.get("sampleErrors", [])[:5]
            metrics["khronos_sample_warnings"] = kv.get("sampleWarnings", [])[:5]
        result["metrics"] = metrics
    return result


def patch_gate_failed(metrics: dict[str, Any]) -> bool:
    """出荷前ゲート（Khronos 0/0・ボーン境界整合）の不合格判定。"""
    return bool(
        metrics.get("khronos_errors") or metrics.get("khronos_warnings")
        or metrics.get("cross_bone_merged_triangles") or metrics.get("non_rigid_vertices")
    )


# ---------------------------------------------------------------------------
# ローカルサーバーの入出力パス・Origin 検証（純関数として切り出し単体テスト可能にする）
# ---------------------------------------------------------------------------
OUTPUTS_DIR = ROOT / "outputs"
_ALLOWED_ORIGIN_HOSTS = {"127.0.0.1", "localhost"}


def resolve_repo_file(rel: str) -> Path | None:
    """リポジトリ内に実在するファイルだけを解決する（パストラバーサル・絶対パスは None）。"""
    if not rel:
        return None
    try:
        p = (ROOT / rel).resolve()
    except (OSError, ValueError):
        return None
    if not p.is_relative_to(ROOT.resolve()) or not p.is_file():
        return None
    return p


def resolve_output_glb(rel: str) -> Path | None:
    """出力先をリポジトリ内 `outputs/**/*.glb` に限定して解決する（範囲外は None）。"""
    if not rel:
        return None
    try:
        p = (ROOT / rel).resolve()
    except (OSError, ValueError):
        return None
    out_root = OUTPUTS_DIR.resolve()
    if not p.is_relative_to(out_root) or p == out_root or p.suffix.lower() != ".glb":
        return None
    return p


def is_allowed_origin(origin: str | None) -> bool:
    """POST の Origin ヘッダーが http://localhost / http://127.0.0.1（任意ポート）か判定する。欠落は拒否。"""
    if not origin:
        return False
    try:
        u = urllib.parse.urlsplit(origin)
        _ = u.port  # 不正なポートは ValueError
    except ValueError:
        return False
    return u.scheme == "http" and (u.hostname or "") in _ALLOWED_ORIGIN_HOSTS and u.path in ("", "/")


def discover_rigged_models() -> list[dict[str, str]]:
    """リポジトリ内の主要なリグ付き GLB を自動検出してプリセット一覧を返す。"""
    candidates = [
        ("大正退魔師 (70vox)", "outputs/taisho_exorcist/glb/taisho_exorcist.glb"),
        ("アカネ (紅剣士 70vox)", "outputs/akane/glb/akane_swordswoman.glb"),
        ("タリオン (猫槍兵 70vox)", "outputs/talion/glb/talion_cat_lancer.glb"),
        ("氷狼の守護者 (Khronos 0/0)", "outputs/bosses/ice_wolf_guardian/ice_wolf_guardian.glb"),
        ("マグマタイガー (70vox・V1補修済)", "outputs/bosses/magma_tiger/magma_tiger.glb"),
        ("黒炎竜 (96vox)", "outputs/bosses/blackflame_dragon/blackflame_dragon.glb"),
        ("鬼姫イブキ v2 (7クリップ)", "outputs/ibuki_v2/glb/ibuki_v2.glb"),
        ("スライム v2", "outputs/enemies/slime_v2/glb/slime_v2.glb"),
        ("スケルトン槍兵", "outputs/enemies/skeleton_spear/glb/skeleton_spear.glb"),
        ("ゾンビ", "outputs/enemies/zombie/glb/zombie.glb"),
        ("古代ストーンゴーレム", "outputs/enemies/golem/glb/golem.glb"),
        ("浮遊ワイバーン", "outputs/enemies/wyvern/glb/wyvern.glb"),
        ("女剣士ヒルデ", "outputs/swordswoman/glb/swordswoman.glb"),
        ("3頭身汎用素体", "outputs/humanoid_base3h/glb/humanoid_base3h.glb"),
        ("モジュラー騎士素体", "outputs/char_creator/glb/body_knight_plate.glb"),
    ]
    found = []
    for label, rel in candidates:
        if (ROOT / rel).exists():
            found.append({"label": label, "path": rel})
    return found


def run_editor_server(port: int, open_browser: bool = True):
    """ローカル編集サーバーを起動し、ワンクリック読込＆無劣化 Khronos 0/0 保存を提供する。"""

    class Handler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, code: int, obj: Any):
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html", "/anim_editor.html"):
                html_path = ROOT / "tools" / "anim_editor.html"
                raw = html_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/models":
                self._send_json(200, {"models": discover_rigged_models()})
                return
            if path == "/api/file":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = (qs.get("path") or [""])[0]
                target = resolve_repo_file(rel)
                if target is None:
                    self._send_json(404, {"error": f"File not found: {rel}"})
                    return
                raw = target.read_bytes()
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/api/patch_glb":
                self._send_json(404, {"error": "Not found"})
                return
            # CSRF 対策: ローカルホスト以外の Origin（および Origin 欠落）からの書き込みを拒否
            if not is_allowed_origin(self.headers.get("Origin")):
                self._send_json(403, {"error": "許可されていない Origin からのリクエストです"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "JSON ボディが不正です"})
                return
            in_rel = body.get("source_path", "")
            out_rel = body.get("output_path", "")
            anim_doc = body.get("anim_doc")
            if not in_rel or not out_rel or not anim_doc:
                self._send_json(400, {"error": "source_path, output_path, anim_doc が必要です"})
                return
            in_p = resolve_repo_file(in_rel)
            if in_p is None:
                self._send_json(404, {"error": f"元 GLB が見つかりません: {in_rel}"})
                return
            out_p = resolve_output_glb(out_rel)
            if out_p is None:
                self._send_json(403, {"error": "出力先はリポジトリ内 outputs/**/*.glb に限られます"})
                return
            if out_p == in_p:
                self._send_json(403, {"error": "元 GLB への上書きは許可されていません"})
                return
            try:
                metrics = patch_glb_animations(in_p, anim_doc, out_p)
                self._send_json(200, {"ok": True, "output_path": out_rel, "metrics": metrics})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})

        def log_message(self, fmt, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"ボクセルリグ・アニメーションエディタ起動中: {url}")
    print("終了するには Ctrl+C を押してください。")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nサーバーを終了しました。")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--in", dest="in_glb", help="元のリグ付き GLB パス")
    ap.add_argument("--anim", help="anim-edit-v1 JSON パス")
    ap.add_argument("--out", help="出力先パス")
    ap.add_argument("--extract", help="既存 GLB から anim-edit-v1 JSON を抽出する入力 GLB")
    ap.add_argument("--patch", help="anim-patch-v1 疎パッチ JSON（--in / --out と併用。対象外チャンネルは完全不変）")
    ap.add_argument("--dry-run", action="store_true", help="--patch 時にファイルを書かず差分サマリーだけ出力")
    ap.add_argument("--summary-out", help="--patch の差分サマリー/検証結果 JSON の保存先（任意）")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--simplify", action="store_true", help="--extract 時に誤差上限付きで疎キーへ間引く（anim_simplify.py）")
    ap.add_argument("--simplify-deg", type=float, default=2.5, help="回転の最大再現誤差（度。レバー長でさらに厳しくなる）")
    ap.add_argument("--simplify-m", type=float, default=0.008, help="位置/レバー端の最大再現誤差（m）")
    ap.add_argument("--clips", default=None, help="--extract --simplify の対象クリップ（カンマ区切り）")
    ap.add_argument("--serve", action="store_true", help="ローカル Web エディタサーバーを起動")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    if args.serve:
        run_editor_server(args.port, open_browser=not args.no_browser)
        return

    if args.extract:
        if args.simplify:
            from anim_simplify import simplify_glb_animations

            doc = simplify_glb_animations(Path(args.extract), fps=args.fps, max_deg=args.simplify_deg, max_m=args.simplify_m,
                                          clips=[c for c in args.clips.split(",") if c] if args.clips else None)
        else:
            doc = extract_glb_animations(Path(args.extract), fps=args.fps)
        out_p = Path(args.out) if args.out else Path(args.extract).with_suffix(".anim.json")
        out_p.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"抽出完了: {out_p} ({len(doc['clips'])} clips)")
        return

    if args.patch:
        if not args.in_glb or not args.out:
            ap.error("--patch には --in と --out が必要です")
        patch_doc = json.loads(Path(args.patch).read_text(encoding="utf-8"))
        try:
            res = apply_anim_patch(Path(args.in_glb), patch_doc, Path(args.out), dry_run=args.dry_run)
        except AnimPatchError as exc:
            print(f"[patch error] {exc}", file=sys.stderr)
            sys.exit(2)
        text = json.dumps(res, indent=2, ensure_ascii=False, default=str)
        print(text)
        if args.summary_out:
            Path(args.summary_out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.summary_out).write_text(text + "\n", encoding="utf-8")
        if not args.dry_run and patch_gate_failed(res.get("metrics", {})):
            sys.exit(1)
        return

    if not args.in_glb or not args.anim or not args.out:
        ap.error("--in / --anim / --out を指定するか、--serve / --extract / --patch を指定してください")

    anim_doc = json.loads(Path(args.anim).read_text(encoding="utf-8"))
    metrics = patch_glb_animations(Path(args.in_glb), anim_doc, Path(args.out))
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    if metrics.get("khronos_errors") or metrics.get("khronos_warnings"):
        sys.exit(1)


if __name__ == "__main__":
    main()
