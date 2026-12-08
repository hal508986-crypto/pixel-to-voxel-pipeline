r"""既存リグ付き GLB のクリップを、誤差上限付きで疎キー（anim-edit-v1）へ間引く。

LLM へ既存クリップを REFINE / few-shot 文脈として渡すとき、24fps の密キーをそのまま渡すと長すぎるため、
「再構成誤差が上限以内」を保証したまま主要キーだけを残す。

- 再構成は消費側（patch_glb_animations._sample_bone_keys, ease=linear）と同一の補間で評価する。
- キーフレーム集合はボーン単位で共通。各キーには元トラックが持つ全パス（t/q/s）の値を入れる
  （パスごとに間引くと欠けたパスがレストへ巻き戻るため）。
- 端点・攻撃ピーク（クリップ全体で局所角速度和が最大のフレームとその直前）・各成分の極値は必ず保持する。
- 回転の許容誤差はレバー長で重み付けする（深さ/子孫の大きいボーンほど厳しい）:
    tol_deg(bone) = min(max_deg, degrees(max_m / lever_m(bone)))
  lever_m は、ボーン原点から自身と子孫ボーンが支配する頂点までのレスト時最大距離。
  → 「そのボーン 1 本の回転誤差でジオメトリが動く距離 ≲ max_m」を保証する。

使い方（CLI は patch_glb_animations.py --extract ... --simplify から呼ぶ）:
  .\.venv\Scripts\python.exe scripts\patch_glb_animations.py --extract outputs\akane\glb\akane_swordswoman.glb ^
      --simplify --simplify-deg 2.5 --simplify-m 0.008 --clips Slash_Combo --out sparse.json
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gltf_rig_eval import (  # noqa: E402
    joint_parent,
    load_rig,
    pose_world,
    q_angle_deg,
    q_conj,
    q_log_vec,
    q_mul,
    q_normalize,
    sample_channel,
)

EXTREMUM_MIN_PROMINENCE = {"rotation": math.radians(0.05), "translation": 1e-5, "scale": 1e-5}


def lever_arms(rig) -> dict[int, float]:
    """ジョイントノード → レバー長（m）: 原点から自身＋子孫が支配する頂点までのレスト時最大距離。"""
    W = pose_world(rig, None, 0.0)
    dj = rig.dominant_joint()
    children: dict[int, list[int]] = {n: [] for n in rig.joints}
    for n in rig.joints:
        p = joint_parent(rig, n)
        if p >= 0:
            children[p].append(n)
    verts_of = {rig.joints[j]: rig.positions[dj == j] for j in range(len(rig.joints))}
    out: dict[int, float] = {}
    for n in rig.joints:
        stack, pts = [n], []
        while stack:
            u = stack.pop()
            if len(verts_of.get(u, ())):
                pts.append(verts_of[u])
            stack.extend(children[u])
        if pts:
            out[n] = float(np.linalg.norm(np.concatenate(pts) - W[n, :3, 3], axis=1).max())
        else:
            out[n] = 0.0
    return out


def _extrema(series: np.ndarray, prominence: float) -> set[int]:
    """各成分の局所極値フレーム（端点を除く）。プラトー上の微小ゆらぎは prominence 未満として無視。"""
    out: set[int] = set()
    x = np.asarray(series, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    for c in range(x.shape[1]):
        v = x[:, c]
        for i in range(1, len(v) - 1):
            a, b = v[i] - v[i - 1], v[i + 1] - v[i]
            if a * b < 0 and (abs(a) + abs(b)) > prominence:
                out.add(i)
    return out


def _key_dict(f: int, dense: dict[str, np.ndarray]) -> dict:
    k = {"frame": int(f), "ease": "linear"}
    for path, field in (("translation", "t"), ("rotation", "q"), ("scale", "s")):
        if path in dense:
            k[field] = [float(v) for v in dense[path][f]]
    return k


def _errors(keys: list[dict], frames: int, rest, dense: dict[str, np.ndarray]):
    from patch_glb_animations import _sample_bone_keys

    T, Q, S = _sample_bone_keys(keys, frames, *rest)
    err_deg = np.zeros(frames + 1)
    err_m = np.zeros(frames + 1)
    err_s = np.zeros(frames + 1)
    if "rotation" in dense:
        err_deg = np.array([q_angle_deg(a, b) for a, b in zip(dense["rotation"], Q)])
    if "translation" in dense:
        err_m = np.linalg.norm(dense["translation"] - T.astype(np.float64), axis=1)
    if "scale" in dense:
        err_s = np.abs(dense["scale"] - S.astype(np.float64)).max(axis=1)
    return err_deg, err_m, err_s


def simplify_clip(rig, clip, *, fps: float = 24.0, max_deg: float = 2.5, max_m: float = 0.008,
                  max_scale: float = 1e-3, levers: dict[int, float] | None = None) -> dict:
    """1 クリップを anim-edit-v1 のクリップ dict（tracks は疎キー）＋ simplify レポートへ変換する。"""
    levers = levers if levers is not None else lever_arms(rig)
    frames = max(1, int(round(clip.duration * fps)))
    times = [min(f / fps, clip.duration) for f in range(frames + 1)]
    by_node: dict[int, dict[str, np.ndarray]] = {}
    for ch in clip.channels:
        if ch.path not in ("translation", "rotation", "scale"):
            continue
        vals = np.stack([sample_channel(ch, t) for t in times]).astype(np.float64)
        if ch.path == "rotation":
            for f in range(1, len(vals)):  # 符号連続（極値検出の安定化。姿勢は同一）
                if float(np.dot(vals[f - 1], vals[f])) < 0.0:
                    vals[f] = -vals[f]
        by_node.setdefault(ch.node, {})[ch.path] = vals

    # 攻撃ピーク: クリップ全体で局所角速度の和が最大になるフレーム（とその直前）
    speed = np.zeros(frames + 1)
    for dense in by_node.values():
        if "rotation" in dense:
            q = dense["rotation"]
            speed[1:] += np.array([q_angle_deg(q[f - 1], q[f]) for f in range(1, frames + 1)])
    peak = int(np.argmax(speed)) if frames >= 1 else 0
    clip_forced = {0, frames, peak, max(0, peak - 1)}

    tracks: dict[str, list[dict]] = {}
    report: dict[str, dict] = {}
    for node, dense in by_node.items():
        name = rig.names[node] or f"Node_{node}"
        lever = levers.get(node, 0.0)
        tol_deg = min(max_deg, math.degrees(max_m / lever)) if lever > 1e-9 else max_deg
        forced = set(clip_forced)
        if "rotation" in dense:
            rel = np.array([q_log_vec(q_mul(q_conj(rig.rest_q[node]), q)) for q in dense["rotation"]])
            forced |= _extrema(rel, EXTREMUM_MIN_PROMINENCE["rotation"])
        if "translation" in dense:
            forced |= _extrema(dense["translation"], EXTREMUM_MIN_PROMINENCE["translation"])
        if "scale" in dense:
            forced |= _extrema(dense["scale"], EXTREMUM_MIN_PROMINENCE["scale"])
        rest = (rig.rest_t[node], q_normalize(rig.rest_q[node]), rig.rest_s[node])
        key_frames = sorted(forced)
        while True:
            keys = [_key_dict(f, dense) for f in key_frames]
            e_deg, e_m, e_s = _errors(keys, frames, rest, dense)
            ratio = np.maximum.reduce([e_deg / tol_deg, e_m / max_m, e_s / max_scale])
            worst = int(np.argmax(ratio))
            if ratio[worst] <= 1.0 or worst in key_frames:
                break
            key_frames = sorted(set(key_frames) | {worst})
        tracks[name] = keys
        report[name] = {
            "lever_m": round(lever, 5), "tol_deg": round(tol_deg, 5), "tol_m": max_m,
            "dense_keys": frames + 1, "sparse_keys": len(key_frames), "forced_keys": len(forced),
            "max_err_deg": round(float(e_deg.max()), 5), "max_err_m": round(float(e_m.max()), 7),
            "max_err_scale": round(float(e_s.max()), 7),
        }
    return {
        "name": clip.name, "frames": frames, "loop": bool(clip.loop) if clip.loop is not None else False,
        "tracks": tracks,
        "simplify": {"peak_frame": peak, "forced_clip_frames": sorted(clip_forced), "bones": report,
                     "dense_keys_total": sum(r["dense_keys"] for r in report.values()),
                     "sparse_keys_total": sum(r["sparse_keys"] for r in report.values())},
    }


def simplify_glb_animations(glb: Path | str, *, fps: float = 24.0, max_deg: float = 2.5, max_m: float = 0.008,
                            max_scale: float = 1e-3, clips: list[str] | None = None) -> dict:
    """GLB の全（または指定）クリップを誤差上限付き疎キーの anim-edit-v1 文書にする。"""
    rig = load_rig(Path(glb))
    missing = [c for c in (clips or []) if rig.clip_by_name(c) is None]
    if missing:
        raise ValueError(f"未知のクリップ名: {missing}（利用可能: {[c.name for c in rig.clips]}）")
    levers = lever_arms(rig)
    out = [simplify_clip(rig, c, fps=fps, max_deg=max_deg, max_m=max_m, max_scale=max_scale, levers=levers)
           for c in rig.clips if not clips or c.name in clips]
    return {
        "schema": "pixel-to-voxel-pipeline/anim-edit-v1", "fps": fps, "clips": out,
        "source_glb": str(glb), "source_sha256": rig.sha256,
        "simplify_params": {"max_deg": max_deg, "max_m": max_m, "max_scale": max_scale, "weighting": "lever_arm",
                            "interpolation": "linear (patch_glb_animations._sample_bone_keys と同一)",
                            "always_kept": ["endpoints", "attack_peak(+prev)", "per-component extrema"]},
    }
