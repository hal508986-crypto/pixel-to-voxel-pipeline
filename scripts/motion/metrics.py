"""動作生成に特有の評価指標（読み取り専用・独立）。

R06（共通品質ゲート / Reflexion）とは責務を分ける: ここは「動作生成の失敗を測る計測関数」だけを提供し、
合否の最終判断・既定ゲートへの組込み・失敗メモリ形式は R06 側が任意に呼ぶ。`audit_animation.py` は変更しない。

研究報告の盲点への対策:
- 貫通は「バインド姿勢の初期重なり」と「動的な増分」を分離（初期アンカー重なりだけで全クリップが落ちる誤判定）
- 接地は平面 y=0 ではなく地形高さ関数で評価（不整地への正当な接地を貫通と誤判定）
- 静止バイアスは意図別（移動系は回転強度で判定し微小並進で救済しない）
- 隣接剛体のギャップ（ボーン長不変・貫通 0 でも関節が口を開ける）
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gltf_rig_eval as gre  # noqa: E402
import patch_glb_animations as pga  # noqa: E402

from . import baker, qmath  # noqa: E402


# ---------------------------------------------------------------- 貫通
def penetration_report(series, bind_value: float = 0.0) -> dict:
    s = np.asarray(series, dtype=np.float64)
    return {"absolute_max_m": float(s.max()), "bind_m": float(bind_value),
            "dynamic_max_m": float(max(0.0, (s - bind_value).max()))}


def penetration_pass(rep: dict, abs_limit: float, dynamic_limit: float) -> bool:
    """動的増分で判定する。バインド姿勢の重なりが abs_limit 以内のときだけ絶対値も上限を課す。"""
    if rep["dynamic_max_m"] > dynamic_limit:
        return False
    return rep["absolute_max_m"] <= abs_limit if rep["bind_m"] <= abs_limit else True


# ---------------------------------------------------------------- 地形基準の接地
def terrain_contact_report(feet_y, feet_x, feet_z, stance, height_fn) -> dict:
    pen = hover = 0.0
    for y, x, z, st in zip(feet_y, feet_x, feet_z, stance):
        if not st:
            continue
        h = float(height_fn(float(x), float(z)))
        pen = max(pen, h - float(y))
        hover = max(hover, float(y) - h)
    return {"max_penetration_m": max(0.0, pen), "max_hover_m": max(0.0, hover)}


# ---------------------------------------------------------------- 動作強度と静止バイアス
_FLOORS = {  # intent -> (回転下限[deg], 並進下限[m], 条件)
    "locomotion": (8.0, None, "rot"),
    "attack": (10.0, None, "rot"),
    "idle": (0.3, 0.002, "or"),
    "floating": (2.0, 0.01, "or"),
}


def _channel(clip, node: int, path: str):
    return next((c for c in clip.channels if c.node == node and c.path == path), None)


def motion_intensity(rig, clip, sample_hz: float = 24.0) -> dict:
    """各ボーンの「先頭フレームからの最大回転角 / 最大並進」の全ボーン最大値。"""
    times = np.arange(0.0, clip.duration + 1e-9, 1.0 / sample_hz)
    rot_max = trans_max = 0.0
    for ch in clip.channels:
        vals = np.stack([gre.sample_channel(ch, float(t)) for t in times])
        if ch.path == "rotation":
            rot_max = max(rot_max, max(qmath.angle_deg(vals[0], q) for q in vals))
        elif ch.path == "translation":
            trans_max = max(trans_max, float(np.linalg.norm(vals - vals[0], axis=1).max()))
    return {"rot_max_deg": rot_max, "trans_max_m": trans_max}


def static_bias_flag(intensity: dict, intent: str) -> dict:
    if intent not in _FLOORS:
        raise ValueError(f"未知の intent: {intent}（{sorted(_FLOORS)}）")
    rot_floor, tr_floor, cond = _FLOORS[intent]
    rot_ok = intensity["rot_max_deg"] >= rot_floor
    tr_ok = tr_floor is not None and intensity["trans_max_m"] >= tr_floor
    moving = rot_ok or tr_ok if cond == "or" else rot_ok
    return {"flagged": not moving, "intent": intent, "rot_floor_deg": rot_floor, "trans_floor_m": tr_floor,
            "rule": cond}


# ---------------------------------------------------------------- 足滑り（接地区間の線形残差）
def stance_slide(rig, clip, feet, sample_hz: float = 60.0, height_tol: float = 0.006, min_run: int = 3) -> dict:
    """接地区間（足首高さが最低点+tol 以内）ごとに位置を時間の一次式で近似し、その残差の最大値を返す。

    床固定の足は一定速度（トレッドミル/ルートモーション）で動くため、一次式からのずれ = 足滑り。
    """
    times = np.arange(0.0, clip.duration + 1e-9, 1.0 / sample_hz)
    worlds = [gre.pose_world(rig, clip, float(t)) for t in times]
    worst, frames, runs_out = 0.0, 0, {}
    for foot in feet:
        node = rig.node_index(foot)
        P = np.array([w[node][:3, 3] for w in worlds])
        contact = P[:, 1] <= P[:, 1].min() + height_tol
        i, runs = 0, []
        while i < len(contact):
            if contact[i]:
                j = i
                while j + 1 < len(contact) and contact[j + 1]:
                    j += 1
                if j - i + 1 >= min_run:
                    runs.append((i, j))
                i = j + 1
            else:
                i += 1
        res = 0.0
        for a, b in runs:
            t = times[a:b + 1]
            seg = P[a:b + 1]
            A = np.stack([np.ones_like(t), t], axis=1)
            coef, *_ = np.linalg.lstsq(A, seg, rcond=None)
            res = max(res, float(np.linalg.norm(seg - A @ coef, axis=1).max()))
            frames += b - a + 1
        runs_out[foot] = {"runs": len(runs), "max_residual_m": res}
        worst = max(worst, res)
    return {"max_residual_m": worst, "contact_frames": frames, "feet": runs_out}


# ---------------------------------------------------------------- 隣接剛体のギャップ（関節の口開き）
def _bone_vertex_idx(rig, bone: str, cap: int = 1200) -> np.ndarray:
    j = rig.joint_of_node[rig.node_index(bone)]
    idx = np.nonzero(rig.dominant_joint() == j)[0]
    return idx[:: int(np.ceil(len(idx) / cap))] if len(idx) > cap else idx


def _nearest(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """a の各点から b の最近傍点までの距離。"""
    if not len(b):
        return np.full(len(a), np.inf)
    out = np.empty(len(a))
    for i in range(0, len(a), 300):
        out[i:i + 300] = np.linalg.norm(a[i:i + 300, None, :] - b[None, :, :], axis=2).min(axis=1)
    return out


def adjacent_gap(rig, clip, t: float, pairs, contact_tol: float = 1e-3) -> dict:
    """隣接ボーン対の「関節の口開き」[m]: バインド姿勢で接していた頂点（相手の最近傍が contact_tol 以内）が、
    時刻 t（clip=None ならバインド）で相手メッシュからどれだけ離れたかの最大値。

    ボーン長不変・貫通 0 でも、屈曲で外側の面が楔状に開くとここに現れる。意図的な開口（翼膜等）は pairs に含めない。
    """
    V0 = gre.skin_vertices(rig, gre.skin_matrices(rig, gre.pose_world(rig, None, 0.0)))
    Vt = V0 if clip is None else gre.skin_vertices(rig, gre.skin_matrices(rig, gre.pose_world(rig, clip, t)))
    out = {}
    for a, b in pairs:
        ia, ib = _bone_vertex_idx(rig, a), _bone_vertex_idx(rig, b)
        worst = 0.0
        for src, dst in ((ia, ib), (ib, ia)):
            touching = src[_nearest(V0[src], V0[dst]) <= contact_tol]
            if len(touching):
                worst = max(worst, float(_nearest(Vt[touching], Vt[dst]).max()))
        out[f"{a}-{b}"] = worst
    return out


def gap_increase(series, bind: float) -> float:
    return float(max(0.0, max(series) - bind))


def clip_gap_report(rig, clip, pairs, samples: int = 8) -> dict:
    bind = adjacent_gap(rig, None, 0.0, pairs)
    times = np.linspace(0.0, clip.duration, samples)
    per = {k: [] for k in bind}
    for t in times:
        for k, v in adjacent_gap(rig, clip, float(t), pairs).items():
            per[k].append(v)
    return {"samples": samples, "pairs": {
        k: {"bind_m": bind[k], "max_m": float(max(v)), "max_increase_m": gap_increase(v, bind[k]),
            "worst_t": float(times[int(np.argmax(v))])} for k, v in per.items()}}


# ---------------------------------------------------------------- ベイク忠実度
def bake_fidelity(dense: baker.DenseClip, clip_doc: dict, out_fps: float) -> dict:
    """疎キーの再構成（patch_glb_animations と同一の補間）と、出力 fps へ再サンプルした密クリップの差。"""
    frames, _, rot, tr = baker._resample(dense, out_fps)
    per, rmax, tmax = {}, 0.0, 0.0
    ident = np.array([0.0, 0.0, 0.0, 1.0])
    for bone, keys in clip_doc["tracks"].items():
        t_rec, q_rec, _ = pga._sample_bone_keys(keys, frames, np.zeros(3), ident, np.ones(3))
        r = t = 0.0
        if bone in rot:
            r = max(qmath.angle_deg(a, b) for a, b in zip(rot[bone], q_rec))
        if bone in tr:
            t = float(np.linalg.norm(tr[bone] - t_rec, axis=1).max())
        per[bone] = {"rot_err_deg": r, "trans_err_m": t, "keys": len(keys)}
        rmax, tmax = max(rmax, r), max(tmax, t)
    kept = sum(v["keys"] for v in per.values())
    return {"max_rot_err_deg": rmax, "max_trans_err_m": tmax, "bones": per,
            "kept_ratio": kept / max(1, len(per) * (frames + 1))}


# ---------------------------------------------------------------- 関節可動域
def rotation_limit_violations(rig, clip, limits_deg: dict, sample_hz: float = 24.0) -> dict:
    times = np.arange(0.0, clip.duration + 1e-9, 1.0 / sample_hz)
    viol, excess = 0, 0.0
    for bone, lim in limits_deg.items():
        node = rig.node_index(bone)
        ch = _channel(clip, node, "rotation")
        if ch is None:
            continue
        for t in times:
            a = qmath.angle_deg(rig.rest_q[node], gre.sample_channel(ch, float(t)))
            if a > lim:
                viol += 1
                excess = max(excess, a - lim)
    return {"violations": viol, "max_excess_deg": excess}
