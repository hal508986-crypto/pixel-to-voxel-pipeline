"""R11 Quality-Diversity (MAP-Elites) モーション探索連携。

`research.r11_qd.qd.archive.GridArchive` を直接再利用し、貫通ゼロ・IK 到達・肘連続性などの
ハード制約を満たしたまま、「安全だが地味」な局所最適を突破する多様なモーション候補を探索する。

対応モード:
- `archer_draw`: 弓射撃クリップの半身ひねり角 × 前後引き絞り幅の 2D MAP-Elites 探索
  （矢先を弓レストへ自動追従・保護区間は厳密不変保持）
- `melee_windup`: 両手近接強攻撃クリップのスイング弧角 × 解放ピーク角速度の 2D MAP-Elites 探索
- `melee_1h`: 片手武器（片手斧・片手剣等）の強攻撃探索（左手は武器に拘束せず自由なカウンターバランス腕として開く）
"""
from __future__ import annotations

import html
import json
import math
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from research.r11_qd.qd.archive import GridArchive

from .glb_rig import ARM_BONES, SIDES, BodyVolume, RigGLB, write_updated_tracks
from .ik import mat3_to_quat, rot_between, solve_arm_two_bone
from .windup import HeavyWindupConfig, _envelope, _rx, _ry

ROOT = Path(__file__).resolve().parents[2]
VIEWER_EXE = ROOT / "viewer" / "build" / "quarter_viewer.exe"


@dataclass(frozen=True)
class ArcherDrawParams:
    torso_yaw_deg: float = 34.0     # 左肩(+X)を前方(+Z)へ向ける半身ひねり角 [deg]
    torso_lean_deg: float = 6.0     # 引き絞り時の上体反らし角 [deg]
    bow_push_vox: float = 4.0       # 左手（弓）の前方押し出し [vox]
    draw_pull_vox: float = 8.0      # 右手（引き手）の後方引き増し [vox]
    draw_out_vox: float = 4.0       # 右手の外側逃がし（胸・顔回避） [vox]
    elbow_lift: float = -0.35       # 右腕 IK の downward 係数（負で肘を高く張る）


_ARCHER_BOUNDS = np.array([
    [0.0, 58.0],      # torso_yaw_deg
    [-10.0, 20.0],    # torso_lean_deg
    [0.0, 11.0],      # bow_push_vox
    [0.0, 15.0],      # draw_pull_vox
    [0.0, 10.0],      # draw_out_vox
    [-0.55, 0.10],    # elbow_lift
], dtype=np.float64)

_MELEE_BOUNDS = np.array([
    [15.0, 85.0],     # cock_deg
    [5.0, 45.0],      # lift_deg
    [0.0, 22.0],      # lean_deg
    [0.0, 35.0],      # twist_deg
    [0.0, 8.0],       # side_vox
    [-15.0, 20.0],    # blade_yaw_deg
], dtype=np.float64)

_MELEE_1H_BOUNDS = np.array([
    [10.0, 80.0],     # cock_deg (右手首・武器の振りかぶり後方倒し)
    [5.0, 45.0],      # lift_deg (右肩からの振り上げ角)
    [0.0, 22.0],      # lean_deg (上体反らし)
    [-15.0, 35.0],    # twist_deg (上体ひねり)
    [0.0, 10.0],      # side_vox (右手外側逃がし＝頭部回避)
    [0.0, 45.0],      # offhand_open_deg (左手カウンターバランス開き角)
], dtype=np.float64)

PARAM_NAMES_BY_MODE: dict[str, tuple[str, ...]] = {
    "archer_draw": ("torso_yaw_deg", "torso_lean_deg", "bow_push_vox", "draw_pull_vox", "draw_out_vox", "elbow_lift"),
    "melee_windup": ("cock_deg", "lift_deg", "lean_deg", "twist_deg", "side_vox", "blade_yaw_deg"),
    "melee_1h": ("cock_deg", "lift_deg", "lean_deg", "twist_deg", "side_vox", "offhand_open_deg"),
}


def _rz(deg: float) -> np.ndarray:
    a = np.radians(deg)
    c, s = float(np.cos(a)), float(np.sin(a))
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def _sample_from_prior(bounds: np.ndarray, prior_doc: dict[str, Any], rng: np.random.Generator) -> np.ndarray:
    """PoC-1: priors.json の各次元ビン別失敗率から低失敗率区間へ重み付きサンプリングする。"""
    dims_info = prior_doc.get("dimensions", [])
    span = bounds[:, 1] - bounds[:, 0]
    vec = np.empty(len(bounds), dtype=np.float64)
    for d in range(len(bounds)):
        lo, hi = float(bounds[d, 0]), float(bounds[d, 1])
        info = dims_info[d] if d < len(dims_info) else None
        rates = info.get("bin_fail_rates") if isinstance(info, dict) else None
        edges = info.get("bin_edges") if isinstance(info, dict) else None
        if rates and edges and len(edges) == len(rates) + 1:
            # 失敗率が低いビンほど高重み（完全排除せず 0.05 の下限を残して探索多様性を維持）
            weights = np.array([max(0.05, 1.0 - float(r)) ** 2 for r in rates], dtype=np.float64)
            weights /= weights.sum()
            b_idx = int(rng.choice(len(rates), p=weights))
            blo = max(lo, float(edges[b_idx]))
            bhi = min(hi, float(edges[b_idx + 1]))
            vec[d] = blo + float(rng.random()) * max(bhi - blo, 1e-6)
        else:
            vec[d] = lo + float(rng.random()) * float(span[d])
    return np.clip(vec, bounds[:, 0], bounds[:, 1])


def _auto_detect_draw_keys(rig: RigGLB, clip_name: str) -> tuple[float, float, float, float]:
    """矢をつがえた射撃準備区間で前後引き絞り幅 dz=(Hand_L.z - Hand_R.z) が最大になる区間を検出し、(rise, peak, hold_end, zero) を返す。"""
    dur = rig.clips[clip_name][0]
    n = max(6, int(round(dur * 24.0)))
    hl, hr = rig.ix["Hand_L"], rig.ix["Hand_R"]
    wpn_j = rig.ix.get("Weapon_R")

    best_f = max(2, n // 2)
    best_sc = -1e9
    scores = []
    for f in range(n + 1):
        t = dur * f / n
        W, _ = rig.pose(clip_name, t)
        _, _, S = rig.local_trs(clip_name, t)
        dz = float(W[hl][2, 3] - W[hr][2, 3]) * rig.vpm
        hly = float(W[hl][1, 3]) * rig.vpm
        arrow_visible = True if wpn_j is None else (float(np.mean(S[wpn_j])) > 0.25)
        sc = dz + 0.15 * hly if (2 <= f <= n - 3 and arrow_visible) else -1e9
        scores.append((f, dz, arrow_visible, sc))
        if sc > best_sc:
            best_sc = sc
            best_f = f

    if best_sc < -1e8:
        # 矢非表示または短いクリップ用フォールバック
        best_f = max(2, min(n - 2, n // 2))
        rise_f = max(1.0, float(best_f) * 0.35)
        hold_end = min(float(n - 2), float(best_f) + 2.0)
        zero_f = min(float(n - 1), hold_end + 3.0)
        return (round(rise_f, 1), float(best_f), round(hold_end, 1), round(zero_f, 1))

    # best_f 周辺で dz がピークの 92% 以上を保つホールド区間を抽出
    peak_dz = scores[best_f][1]
    hold_start = best_f
    while hold_start > 2 and scores[hold_start - 1][2] and scores[hold_start - 1][1] >= peak_dz * 0.92:
        hold_start -= 1
    hold_end = best_f
    while hold_end < n - 3 and scores[hold_end + 1][2] and scores[hold_end + 1][1] >= peak_dz * 0.92:
        hold_end += 1

    rise_f = max(1.0, float(hold_start) - max(4.0, 0.18 * n))
    zero_f = min(float(n - 1), float(hold_end) + max(3.0, 0.12 * n))
    return (round(rise_f, 1), float(hold_start), float(hold_end), round(zero_f, 1))


def _weapon_axis_in_hand_r(rig: RigGLB, body: BodyVolume) -> np.ndarray | None:
    """バインド空間の Weapon_R（矢）の主軸を Hand_R ローカル空間の単位ベクトルとして返す。"""
    if "Weapon_R" not in rig.ix or "Hand_R" not in rig.ix:
        return None
    pts = body.occ.get("Weapon_R")
    if pts is None or len(pts) < 3:
        return None
    j_hr = rig.ix["Hand_R"]
    ibm_hr = rig.ibm[j_hr]
    loc = (ibm_hr[:3, :3] @ pts.T).T + ibm_hr[:3, 3]
    centered = loc - loc.mean(axis=0)
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    ax = vh[0].copy()
    # 前方 (+Z) 寄りを矢先向きとする
    if float(ax[2]) < 0.0:
        ax = -ax
    n = float(np.linalg.norm(ax))
    return ax / n if n > 1e-9 else None


def _weapon_principal_axis_local(rig: RigGLB, body: BodyVolume) -> np.ndarray | None:
    if "Weapon_R" not in rig.ix:
        return None
    pts = body.occ.get("Weapon_R")
    if pts is None or len(pts) < 3:
        return None
    j = rig.ix["Weapon_R"]
    ibm = rig.ibm[j]
    loc = (ibm[:3, :3] @ pts.T).T + ibm[:3, 3]
    centered = loc - loc.mean(axis=0)
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    ax = vh[0].copy()
    if float(np.dot(loc.mean(axis=0), ax)) < 0.0:
        ax = -ax
    n = float(np.linalg.norm(ax))
    return ax / n if n > 1e-9 else None


def _apply_archer_draw_to_times(
    rig: RigGLB,
    clip_name: str,
    times: np.ndarray,
    p: ArcherDrawParams,
    keys: tuple[float, float, float, float],
    arrow_axis_hr: np.ndarray | None,
) -> tuple[np.ndarray, int, float, float, float, float]:
    """指定時刻列に弓引き変調＋両腕 2-bone IK を適用し、(Rs, reach_fails, reach_max, min_elbow_dot, yaw_max, draw_max) を返す。"""
    js = rig.ix["Spine"]
    jh = rig.ix["Head"]
    jp = rig.parent[js]
    j_root = rig.ix.get("Root", rig.ix.get("Pelvis", 0))
    j_hl, j_hr = rig.ix["Hand_L"], rig.ix["Hand_R"]

    Rs = []
    reach_fails = 0
    reach_max = 0.0
    min_elbow_dot = 1.0
    yaw_max = 0.0
    draw_max = 0.0
    prev_normals: dict[str, np.ndarray | None] = {"L": None, "R": None}

    for t in times:
        fr = float(t) * 24.0
        w = _envelope(fr, keys)
        T, R, S = rig.local_trs(clip_name, float(t))
        W0 = rig.world(T, R, S)

        if w <= 0.0:
            Rs.append(R.copy())
            prev_normals = {"L": None, "R": None}
            sp_fwd = W0[js][:3, 2]
            yaw_max = max(yaw_max, abs(float(math.degrees(math.atan2(float(sp_fwd[0]), float(sp_fwd[2]))))))
            draw_max = max(draw_max, abs(float(W0[j_hl][2, 3] - W0[j_hr][2, 3])) * rig.vpm)
            continue

        R = R.copy()
        Wsp = W0[js][:3, :3]
        Wpar = W0[jp][:3, :3] if jp >= 0 else np.eye(3, dtype=np.float64)
        # 右手系 Y-up, +X=左, +Z=前: ry(-yaw) で左肩(+X)を前方(+Z)へ押し出し右肩(-X)を後方(-Z)へ引く半身になる
        Rt = _ry(-p.torso_yaw_deg * w)
        Rl = _rx(-p.torso_lean_deg * w)
        newsp = Rt @ Rl @ Wsp
        R[js] = mat3_to_quat(Wpar.T @ newsp)

        # 頭部は的側(+Z)を注視（半身ひねりの 85% を戻し、反らしは半分打ち消し）
        newhead = _ry(0.85 * p.torso_yaw_deg * w) @ _rx(0.5 * p.torso_lean_deg * w) @ W0[jh][:3, :3]
        R[jh] = mat3_to_quat(newsp.T @ newhead)

        W1 = rig.world(T, R, S)
        # 基準前方・右軸（Root 水平）
        fwd = W0[j_root][:3, 2] * np.array([1.0, 0.0, 1.0])
        fn = float(np.linalg.norm(fwd))
        fwd = fwd / fn if fn > 1e-6 else np.array([0.0, 0.0, 1.0])
        left_ax = W0[j_root][:3, 0] * np.array([1.0, 0.0, 1.0])
        ln = float(np.linalg.norm(left_ax))
        left_ax = left_ax / ln if ln > 1e-6 else np.array([1.0, 0.0, 0.0])

        # 左手（弓）目標: 元の位置から前方へ押し出し
        hl_t = W0[j_hl][:3, 3] + fwd * (p.bow_push_vox * w / rig.vpm)
        hl_rot = W0[j_hl][:3, :3]

        # 右手（引き手）目標: 後方へ深く引きつつ、外側(-X)へ逃がして胸・顔めり込みを回避
        hr_t = W0[j_hr][:3, 3] - fwd * (p.draw_pull_vox * w / rig.vpm) - left_ax * (p.draw_out_vox * w / rig.vpm)
        hr_rot = W0[j_hr][:3, :3]
        if arrow_axis_hr is not None:
            cur_dir = hr_rot @ arrow_axis_hr
            aim_vec = (hl_t + np.array([0.0, 0.02, 0.0])) - hr_t
            if float(np.linalg.norm(aim_vec)) > 1e-4:
                hr_rot = rot_between(cur_dir, aim_vec) @ hr_rot

        ok_both = True
        for side, Ht, Rht, down_c in (("L", hl_t, hl_rot, 0.10), ("R", hr_t, hr_rot, p.elbow_lift)):
            res = solve_arm_two_bone(
                rig, T, R, W1, side, Ht, Rht,
                outward=0.55, downward=down_c, prev_bend_normal=prev_normals[side],
            )
            ok_both &= res.reached
            reach_max = max(reach_max, res.reach_ratio)
            if prev_normals[side] is not None:
                min_elbow_dot = min(min_elbow_dot, float(np.dot(prev_normals[side], res.bend_normal)))
            prev_normals[side] = res.bend_normal
            W1 = rig.world(T, R, S)

        if not ok_both:
            reach_fails += 1
        sp_fwd = W1[js][:3, 2]
        yaw_max = max(yaw_max, abs(float(math.degrees(math.atan2(float(sp_fwd[0]), float(sp_fwd[2]))))))
        draw_max = max(draw_max, abs(float(W1[j_hl][2, 3] - W1[j_hr][2, 3])) * rig.vpm)
        Rs.append(R)

    return np.asarray(Rs, dtype=np.float64), reach_fails, reach_max, min_elbow_dot, yaw_max, draw_max


def _apply_melee_windup_to_times(
    rig: RigGLB,
    clip_name: str,
    times: np.ndarray,
    cfg: HeavyWindupConfig,
    wpn_axis_local: np.ndarray | None,
) -> tuple[np.ndarray, int, float, float, float, float]:
    """近接強攻撃の prepare_only 変調を適用し、(Rs, reach_fails, reach_max, min_elbow_dot, arc_span, peak_omega) を返す。"""
    js, jh = rig.ix["Spine"], rig.ix["Head"]
    jp = rig.parent[js]
    wpn_j = rig.ix.get("Weapon_R")
    Rs = []
    reach_fails = 0
    reach_max = 0.0
    min_elbow_dot = 1.0
    prev_normals: dict[str, np.ndarray | None] = {"L": None, "R": None}
    dirs: list[np.ndarray] = []

    for t in times:
        fr = float(t) * 24.0
        w = _envelope(fr, cfg.keys_24fps)
        T, R, S = rig.local_trs(clip_name, float(t))
        W0 = rig.world(T, R, S)
        if w <= 0.0:
            Rs.append(R.copy())
            prev_normals = {"L": None, "R": None}
            W1 = W0
        else:
            R = R.copy()
            Wsp = W0[js][:3, :3]
            Wpar = W0[jp][:3, :3] if jp >= 0 else np.eye(3, dtype=np.float64)
            Rt = _ry(-cfg.twist_deg * w)
            newsp = Rt @ _rx(-cfg.lean_deg * w) @ Wsp
            R[js] = mat3_to_quat(Wpar.T @ newsp)
            newhead = _rx(0.5 * cfg.lean_deg * w) @ W0[jh][:3, :3]
            R[jh] = mat3_to_quat(newsp.T @ newhead)
            W1 = rig.world(T, R, S)
            spo = W0[js][:3, 3]
            hr, hlft = W0[rig.ix["Hand_R"]], W0[rig.ix["Hand_L"]]
            gc = 0.5 * (hr[:3, 3] + hlft[:3, 3])
            sc = 0.5 * (W1[rig.ix["UpperArm_L"]][:3, 3] + W1[rig.ix["UpperArm_R"]][:3, 3])
            Rc = _ry(cfg.blade_yaw_deg * w) @ _rx(-cfg.cock_deg * w)
            Rl = _rx(-cfg.lift_deg * w)

            def _mv(M: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
                pt = Rc @ (M[:3, 3] - gc) + gc
                pt = Rl @ (pt - sc) + sc + np.array([-cfg.side_vox * w / rig.vpm, 0.0, 0.0])
                c1 = Rl @ (gc - sc) + sc + np.array([-cfg.side_vox * w / rig.vpm, 0.0, 0.0])
                pt = pt + (Rt @ (c1 - spo) + spo - c1)
                return pt, Rl @ Rc @ M[:3, :3]

            ok_all = True
            for s in ("R", "L"):
                Ht, Rht = _mv(W0[rig.ix[SIDES[s][2]]])
                res = solve_arm_two_bone(rig, T, R, W1, s, Ht, Rht, outward=cfg.outward, prev_bend_normal=prev_normals[s])
                ok_all &= res.reached
                reach_max = max(reach_max, res.reach_ratio)
                if prev_normals[s] is not None:
                    min_elbow_dot = min(min_elbow_dot, float(np.dot(prev_normals[s], res.bend_normal)))
                prev_normals[s] = res.bend_normal
                W1 = rig.world(T, R, S)
            if not ok_all:
                reach_fails += 1
            Rs.append(R)

        if wpn_j is not None and wpn_axis_local is not None:
            v = W1[wpn_j][:3, :3] @ wpn_axis_local
            nv = float(np.linalg.norm(v))
            if nv > 1e-6:
                dirs.append(v / nv)

    span_deg, peak_omega = 0.0, 0.0
    if len(dirs) >= 2 and len(times) >= 2:
        D = np.asarray(dirs, dtype=np.float64)
        span_deg = float(math.degrees(math.acos(float(np.clip((D @ D.T).min(), -1.0, 1.0)))))
        dts = np.maximum(np.diff(times), 1e-4)
        step_deg = np.degrees(np.arccos(np.clip(np.sum(D[:-1] * D[1:], axis=1), -1.0, 1.0)))
        peak_omega = float((step_deg / dts).max())
    return np.asarray(Rs, dtype=np.float64), reach_fails, reach_max, min_elbow_dot, span_deg, peak_omega


def _apply_melee_1h_to_times(
    rig: RigGLB,
    clip_name: str,
    times: np.ndarray,
    params: dict[str, float],
    keys: tuple[float, float, float, float],
    wpn_axis_local: np.ndarray | None,
) -> tuple[np.ndarray, int, float, float, float, float]:
    """片手武器（片手斧・片手剣）向けの prepare_only 変調。右手のみ 2-bone IK で解き、左手はカウンターバランスとして自然に開く。"""
    js, jh = rig.ix["Spine"], rig.ix["Head"]
    jp = rig.parent[js]
    jul = rig.ix["UpperArm_L"]
    jhr = rig.ix["Hand_R"]
    jur = rig.ix["UpperArm_R"]
    wpn_j = rig.ix.get("Weapon_R")

    cock = float(params["cock_deg"])
    lift = float(params["lift_deg"])
    lean = float(params["lean_deg"])
    twist = float(params["twist_deg"])
    side_v = float(params["side_vox"])
    off_open = float(params["offhand_open_deg"])

    Rs = []
    reach_fails = 0
    reach_max = 0.0
    min_elbow_dot = 1.0
    prev_n_r: np.ndarray | None = None
    dirs: list[np.ndarray] = []

    for t in times:
        fr = float(t) * 24.0
        w = _envelope(fr, keys)
        T, R, S = rig.local_trs(clip_name, float(t))
        W0 = rig.world(T, R, S)
        if w <= 0.0:
            Rs.append(R.copy())
            prev_n_r = None
            W1 = W0
        else:
            R = R.copy()
            Wsp = W0[js][:3, :3]
            Wpar = W0[jp][:3, :3] if jp >= 0 else np.eye(3, dtype=np.float64)
            Rt = _ry(-twist * w)
            newsp = Rt @ _rx(-lean * w) @ Wsp
            R[js] = mat3_to_quat(Wpar.T @ newsp)
            newhead = _rx(0.5 * lean * w) @ W0[jh][:3, :3]
            R[jh] = mat3_to_quat(newsp.T @ newhead)
            # 左手は武器に拘束せず、Z軸外転でカウンターバランスとして自然に開く
            R_ul0 = W0[jul][:3, :3]
            R_ul_new = newsp @ _rz(off_open * w) @ (Wsp.T @ R_ul0)
            R[jul] = mat3_to_quat(newsp.T @ R_ul_new)

            W1 = rig.world(T, R, S)
            spo = W0[js][:3, 3]
            sr = W1[jur][:3, 3]
            hr_m = W0[jhr]
            Rc = _rx(-cock * w)
            Rl = _rx(-lift * w)
            p_base = Rl @ (hr_m[:3, 3] - sr) + sr + np.array([-side_v * w / rig.vpm, 0.0, 0.0])
            Ht = p_base + (Rt @ (p_base - spo) + spo - p_base)
            Rht = Rt @ Rl @ Rc @ hr_m[:3, :3]

            res = solve_arm_two_bone(rig, T, R, W1, "R", Ht, Rht, outward=0.55, prev_bend_normal=prev_n_r)
            if not res.reached:
                reach_fails += 1
            reach_max = max(reach_max, res.reach_ratio)
            if prev_n_r is not None:
                min_elbow_dot = min(min_elbow_dot, float(np.dot(prev_n_r, res.bend_normal)))
            prev_n_r = res.bend_normal
            W1 = rig.world(T, R, S)
            Rs.append(R)

        if wpn_j is not None and wpn_axis_local is not None:
            v = W1[wpn_j][:3, :3] @ wpn_axis_local
            nv = float(np.linalg.norm(v))
            if nv > 1e-6:
                dirs.append(v / nv)

    span_deg, peak_omega = 0.0, 0.0
    if len(dirs) >= 2 and len(times) >= 2:
        D = np.asarray(dirs, dtype=np.float64)
        span_deg = float(math.degrees(math.acos(float(np.clip((D @ D.T).min(), -1.0, 1.0)))))
        dts = np.maximum(np.diff(times), 1e-4)
        step_deg = np.degrees(np.arccos(np.clip(np.sum(D[:-1] * D[1:], axis=1), -1.0, 1.0)))
        peak_omega = float((step_deg / dts).max())
    return np.asarray(Rs, dtype=np.float64), reach_fails, reach_max, min_elbow_dot, span_deg, peak_omega


def _measure_penetrations(rig: RigGLB, body: BodyVolume, clip_name: str,
                          times: np.ndarray, Rs: np.ndarray) -> dict[str, int]:
    bow_bone = next((b for b in ("Bow_L", "Weapon_L", "Bow_R") if b in rig.ix and len(body.occ.get(b, [])) > 0), None)
    has_wpn = "Weapon_R" in rig.ix and len(body.occ.get("Weapon_R", [])) > 0
    arm_sp, arm_hd, wpn_sp, wpn_hd, bow_sp, bow_hd = 0, 0, 0, 0, 0, 0
    for k, t in enumerate(times):
        T, _, S = rig.local_trs(clip_name, float(t))
        skin = rig.world(T, Rs[k], S) @ rig.ibm
        arm_sp = max(arm_sp, sum(body.intrude(skin, a, "Spine", 2)[0] for a in ARM_BONES if a in rig.ix))
        arm_hd = max(arm_hd, sum(body.intrude(skin, a, "Head", 2)[0] for a in ARM_BONES if a in rig.ix))
        if has_wpn:
            # scale が格納レベル（<0.1）のフレームは矢が拳内に格納されているため貫通から除外
            if float(np.mean(S[rig.ix["Weapon_R"]])) > 0.15:
                wpn_sp = max(wpn_sp, body.intrude(skin, "Weapon_R", "Spine", 2)[0])
                wpn_hd = max(wpn_hd, body.intrude(skin, "Weapon_R", "Head", 2)[0])
        if bow_bone is not None:
            bow_sp = max(bow_sp, body.intrude(skin, bow_bone, "Spine", 2)[0])
            bow_hd = max(bow_hd, body.intrude(skin, bow_bone, "Head", 2)[0])
    return {
        "arm_spine": int(arm_sp), "arm_head": int(arm_hd),
        "wpn_spine": int(wpn_sp), "wpn_head": int(wpn_hd),
        "bow_spine": int(bow_sp), "bow_head": int(bow_hd),
    }


def _select_representatives(elites: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Archive の Elite 群から 'cleanest'・'balanced'・'dynamic' の代表 3 案を選定する。"""
    if not elites:
        return {}
    cleanest = min(elites, key=lambda e: (e["pen"]["arm_spine"] + e["pen"]["wpn_spine"] + e["pen"]["bow_spine"], -e["fitness"]))
    balanced = max(elites, key=lambda e: e["fitness"])
    dynamic = max(elites, key=lambda e: (e["bd_norm_sum"], e["fitness"]))
    return {"cleanest": cleanest, "balanced": balanced, "dynamic": dynamic}


def _render_qd_html(summary: dict[str, Any], out_html: Path) -> Path:
    """R11 流儀のオフライン単一 HTML 比較カタログを書き出す。"""
    data_json = json.dumps(summary, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(f"Combat Motion QD Catalog — {summary['mode']} ({summary['clip']})")
    page = _QD_HTML_TEMPLATE.replace("__TITLE__", title).replace("__DATA__", data_json)
    out_html.write_text(page, encoding="utf-8")
    return out_html


def _capture_representatives_lineup(
    in_glb: Path,
    rep_glbs: dict[str, Path],
    clip_idx: int,
    peak_frame_24: int,
    out_png: Path,
) -> bool:
    if not VIEWER_EXE.exists() or not rep_glbs:
        return False
    paths = [str(in_glb.resolve())] + [str(rep_glbs[k].resolve()) for k in ("cleanest", "balanced", "dynamic") if k in rep_glbs]
    cmd = [
        str(VIEWER_EXE),
        "--lineup", ",".join(paths),
        "--clip", str(clip_idx),
        "--anim-frame", str(peak_frame_24),
        "--anim-fps", "24",
        "--cam-yaw", "-45",
        "--cam-pitch", "20",
        "--preserve-scale",
        "--out", str(out_png.resolve()),
    ]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=45)
    return p.returncode == 0 and out_png.exists()


def run_qd_motion_explore(
    in_glb: str | Path,
    out_dir: str | Path,
    *,
    mode: str = "archer_draw",
    clip_name: str,
    budget: int = 80,
    grid_dims: tuple[int, int] = (8, 8),
    seed: int = 42,
    keys_24fps: tuple[float, float, float, float] | None = None,
    max_arm_spine_vox: int = 220,
    max_wpn_spine_vox: int = 80,
    max_bow_spine_vox: int = 40,
    init_prior: dict[str, Any] | str | Path | None = None,
    export_elites: bool = True,
    capture_lineup: bool = False,
    vox_per_meter: float = 70.0,
) -> dict[str, Any]:
    """R11 GridArchive (MAP-Elites) を用いてモーション調整パラメータの多様性探索を実行する。

    - 全評価（失敗含む）を `eval_log.jsonl` へ保存し、Run Ledger・失敗領域蒸留（PoC-1）へ接続可能にする。
    - `init_prior` 指定時は初期サンプリングを低失敗率領域へ重み付け（warm start）する。
    """
    if mode not in ("archer_draw", "melee_windup", "melee_1h"):
        raise ValueError(f"未対応 mode です: {mode!r}（'archer_draw', 'melee_windup', 'melee_1h'）")

    t0 = time.perf_counter()
    in_path = Path(in_glb)
    odir = Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)

    prior_doc: dict[str, Any] | None = None
    if isinstance(init_prior, (str, Path)):
        prior_doc = json.loads(Path(init_prior).read_text(encoding="utf-8"))
    elif isinstance(init_prior, dict):
        prior_doc = init_prior

    rig = RigGLB(in_path, vox_per_meter=vox_per_meter)
    if clip_name not in rig.clips:
        raise KeyError(f"クリップが見つかりません: {clip_name}（候補: {sorted(rig.clips)}）")
    body = BodyVolume(rig)
    dur = rig.clips[clip_name][0]
    anim_names = [a["name"] for a in rig.gltf.get("animations", [])]
    clip_idx = anim_names.index(clip_name)

    keys = keys_24fps or (_auto_detect_draw_keys(rig, clip_name) if mode == "archer_draw" else (1.0, 12.0, 18.0, 23.0))
    peak_frame_24 = int(round(0.5 * (keys[1] + keys[2])))

    # 探索時は 12fps＋ピーク集中サンプルで高速評価
    n_eval = max(8, int(round(dur * 12.0)))
    eval_times = np.unique(np.round(np.concatenate([
        np.linspace(0.0, dur, n_eval + 1),
        np.clip(np.array([keys[0], keys[1], 0.5 * (keys[1] + keys[2]), keys[2], keys[3]]) / 24.0, 0.0, dur),
    ]), 6))

    arrow_axis_hr = _weapon_axis_in_hand_r(rig, body) if mode == "archer_draw" else None
    wpn_axis_local = _weapon_principal_axis_local(rig, body) if mode in ("melee_windup", "melee_1h") else None

    if mode == "archer_draw":
        bounds = _ARCHER_BOUNDS
        bd_bounds = ((0.0, 78.0), (4.0, 42.0))
        bd_labels = ("実効半身ひねり角 [deg]", "前後引き絞り幅 dz [vox]")
    elif mode == "melee_1h":
        bounds = _MELEE_1H_BOUNDS
        bd_bounds = ((70.0, 185.0), (400.0, 2400.0))
        bd_labels = ("スイング弧角 [deg]", "解放ピーク角速度 [deg/s]")
    else:
        bounds = _MELEE_BOUNDS
        bd_bounds = ((70.0, 185.0), (400.0, 1400.0))
        bd_labels = ("スイング弧角 [deg]", "解放ピーク角速度 [deg/s]")

    archive = GridArchive(grid_dims, bd_bounds)
    rng = np.random.default_rng(seed)
    init_n = max(12, budget // 3)
    valid_count = 0
    eval_records: list[dict[str, Any]] = []

    def _evaluate_vec(vec: np.ndarray, idx: int) -> tuple[bool, float]:
        nonlocal valid_count
        vec = np.clip(vec, bounds[:, 0], bounds[:, 1])
        if mode == "archer_draw":
            params = ArcherDrawParams(*(round(float(x), 3) for x in vec))
            Rs, rfail, rmax, min_dot, bd0, bd1 = _apply_archer_draw_to_times(rig, clip_name, eval_times, params, keys, arrow_axis_hr)
            param_dict = asdict(params)
        elif mode == "melee_1h":
            param_dict = {
                "cock_deg": round(float(vec[0]), 2), "lift_deg": round(float(vec[1]), 2),
                "lean_deg": round(float(vec[2]), 2), "twist_deg": round(float(vec[3]), 2),
                "side_vox": round(float(vec[4]), 2), "offhand_open_deg": round(float(vec[5]), 2),
            }
            Rs, rfail, rmax, min_dot, bd0, bd1 = _apply_melee_1h_to_times(rig, clip_name, eval_times, param_dict, keys, wpn_axis_local)
        else:
            cfg = HeavyWindupConfig(
                mode="prepare_only",
                cock_deg=round(float(vec[0]), 2),
                lift_deg=round(float(vec[1]), 2),
                lean_deg=round(float(vec[2]), 2),
                hit_lean_deg=0.0,
                twist_deg=round(float(vec[3]), 2),
                side_vox=round(float(vec[4]), 2),
                blade_yaw_deg=round(float(vec[5]), 2),
                keys_24fps=keys,
            )
            Rs, rfail, rmax, min_dot, bd0, bd1 = _apply_melee_windup_to_times(rig, clip_name, eval_times, cfg, wpn_axis_local)
            param_dict = {
                "cock_deg": cfg.cock_deg, "lift_deg": cfg.lift_deg, "lean_deg": cfg.lean_deg,
                "twist_deg": cfg.twist_deg, "side_vox": cfg.side_vox, "blade_yaw_deg": cfg.blade_yaw_deg,
            }

        pen = _measure_penetrations(rig, body, clip_name, eval_times, Rs)
        failures: list[str] = []
        if rfail > 0:
            failures.append(f"reach_fail={rfail}")
        if min_dot < 0.2:
            failures.append(f"elbow_flip={min_dot:.2f}")
        if pen["arm_head"] > 0 or pen["wpn_head"] > 0 or pen["bow_head"] > 0:
            failures.append("head_penetration")
        if mode == "archer_draw" and bd0 > 78.0:
            failures.append(f"over_twist={bd0:.1f}deg")
        if pen["arm_spine"] > max_arm_spine_vox:
            failures.append(f"arm_spine={pen['arm_spine']}")
        if pen["wpn_spine"] > max_wpn_spine_vox:
            failures.append(f"wpn_spine={pen['wpn_spine']}")
        if pen["bow_spine"] > max_bow_spine_vox:
            failures.append(f"bow_spine={pen['bow_spine']}")

        passed = len(failures) == 0
        # 品質スコア (0..1): 貫通ゼロ余裕 + IK 余裕 + 肘連続性 + ダイナミズム
        pen_term = (
            0.40 * max(0.0, 1.0 - pen["arm_spine"] / max(max_arm_spine_vox, 1))
            + 0.20 * max(0.0, 1.0 - (pen["wpn_spine"] + pen["bow_spine"]) / max(max_wpn_spine_vox + max_bow_spine_vox, 1))
        )
        reach_term = 0.20 * (1.0 - max(0.0, (rmax - 0.92) / 0.08))
        b0_n = float(np.clip((bd0 - bd_bounds[0][0]) / max(bd_bounds[0][1] - bd_bounds[0][0], 1e-6), 0.0, 1.0))
        b1_n = float(np.clip((bd1 - bd_bounds[1][0]) / max(bd_bounds[1][1] - bd_bounds[1][0], 1e-6), 0.0, 1.0))
        dyn_term = 0.20 * (0.5 * b0_n + 0.5 * b1_n)
        fitness = round(float(np.clip(pen_term + reach_term + dyn_term, 0.0, 1.0)), 5)

        rec = {
            "eval": idx, "passed": passed, "fitness": fitness,
            "bd": [round(bd0, 2), round(bd1, 2)],
            "bd_norm_sum": round(b0_n + b1_n, 4),
            "reach_max": round(rmax, 3), "min_elbow_dot": round(min_dot, 3),
            "pen": pen, "params": param_dict, "vec": vec.tolist(), "failures": failures,
        }
        eval_records.append(rec)
        if passed:
            valid_count += 1
            archive.add(rec, fitness, (bd0, bd1))
        return passed, fitness

    # ベースライン（ゼロ変調）を評価 0 として必ず計測
    _evaluate_vec(np.zeros(len(bounds), dtype=np.float64), 0)

    # MAP-Elites ループ（初期サンプリング: prior があれば低失敗率領域へ warm start → Elite 突然変異）
    span = bounds[:, 1] - bounds[:, 0]
    for idx in range(1, budget):
        elites_map = archive.elites()
        if idx < init_n or not elites_map:
            if prior_doc is not None:
                vec = _sample_from_prior(bounds, prior_doc, rng)
            else:
                vec = bounds[:, 0] + rng.random(len(bounds)) * span
        else:
            keys_list = list(elites_map.keys())
            parent = elites_map[keys_list[int(rng.integers(len(keys_list)))]].payload
            pvec = np.asarray(parent["vec"], dtype=np.float64)
            vec = pvec + rng.normal(0.0, 0.14 * span)
        _evaluate_vec(vec, idx)

    elites_out = []
    for cell, el in sorted(archive.elites().items()):
        pl = dict(el.payload)
        pl.pop("vec", None)
        pl["cell"] = list(cell)
        elites_out.append(pl)

    reps = _select_representatives(elites_out)
    rep_glbs: dict[str, Path] = {}
    if export_elites and reps:
        elites_dir = odir / "elites"
        elites_dir.mkdir(parents=True, exist_ok=True)
        out_joint_names = ("Spine", "Head", *ARM_BONES)
        full_times = rig.clip_sample_times(clip_name, fallback_fps=24.0, joints=list(out_joint_names))
        out_joints = [rig.ix[n] for n in out_joint_names]
        loop = rig.is_loop(clip_name)

        for tag, item in reps.items():
            out_glb = elites_dir / f"{clip_name}_{tag}.glb"
            if mode == "archer_draw":
                p = ArcherDrawParams(**item["params"])
                Rs_full, _, _, _, _, _ = _apply_archer_draw_to_times(rig, clip_name, full_times, p, keys, arrow_axis_hr)
            elif mode == "melee_1h":
                Rs_full, _, _, _, _, _ = _apply_melee_1h_to_times(rig, clip_name, full_times, item["params"], keys, wpn_axis_local)
            else:
                cfg = HeavyWindupConfig(mode="prepare_only", hit_lean_deg=0.0, keys_24fps=keys, **item["params"])
                Rs_full, _, _, _, _, _ = _apply_melee_windup_to_times(rig, clip_name, full_times, cfg, wpn_axis_local)
            if loop and len(Rs_full) >= 2:
                for j in out_joints:
                    Rs_full[-1, j] = Rs_full[0, j]
            write_updated_tracks(rig, out_glb, {
                clip_name: {"times": full_times, "rotations": {j: Rs_full[:, j] for j in out_joints}},
            })
            rep_glbs[tag] = out_glb

    lineup_png = None
    if capture_lineup and rep_glbs:
        out_png = odir / f"lineup_{clip_name}_qd.png"
        if _capture_representatives_lineup(in_path, rep_glbs, clip_idx, peak_frame_24, out_png):
            lineup_png = out_png.name

    elapsed = time.perf_counter() - t0
    metrics = archive.metrics()
    metrics.update({
        "evals": float(budget),
        "valid_rate": round(valid_count / max(budget, 1), 4),
        "elapsed_sec": round(elapsed, 2),
        "ms_per_eval": round(1000.0 * elapsed / max(budget, 1), 1),
    })

    # G2 解消: 全評価（合格・不合格とも）を eval_log.jsonl へ保存して Run Ledger / 蒸留へ繋ぐ
    eval_log_path = odir / "eval_log.jsonl"
    eval_log_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in eval_records) + "\n",
        encoding="utf-8",
    )

    summary = {
        "mode": mode,
        "clip": clip_name,
        "keys_24fps": list(keys),
        "peak_frame_24fps": peak_frame_24,
        "grid_dims": list(grid_dims),
        "bd_labels": list(bd_labels),
        "bd_bounds": [list(b) for b in bd_bounds],
        "param_names": list(PARAM_NAMES_BY_MODE[mode]),
        "param_bounds": bounds.tolist(),
        "seed": seed,
        "used_prior": prior_doc is not None,
        "metrics": metrics,
        "eval_log_file": eval_log_path.name,
        "baseline": {k: v for k, v in eval_records[0].items() if k != "vec"},
        "representatives": reps,
        "exported_glbs": {k: str(v.name) for k, v in rep_glbs.items()},
        "lineup_png": lineup_png,
        "elites": elites_out,
    }
    (odir / "qd_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    _render_qd_html(summary, odir / "qd_catalog.html")
    return summary


_QD_HTML_TEMPLATE = r"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#0f1220;--panel:#181c30;--ink:#e6e9f5;--mut:#98a0bd;--acc:#7cc4ff;--ok:#6fd58a;--warn:#f5c26b}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,"Yu Gothic UI",sans-serif}
main{max-width:1180px;margin:0 auto;padding:16px}
h1{font-size:20px;margin:0 0 8px}h2{font-size:16px;margin:20px 0 8px;color:var(--acc)}
.note{color:var(--mut);font-size:12px}
.row{display:grid;grid-template-columns:320px 1fr;gap:16px;align-items:start}
.card{background:var(--panel);padding:12px;border-radius:8px}
.heat{display:grid;gap:2px;margin:8px 0}.heat div{aspect-ratio:1;border-radius:3px;cursor:pointer;display:flex;align-items:center;justify-content:center;font-size:10px;color:#000a;font-weight:700}
table{border-collapse:collapse;width:100%;background:var(--panel);font-size:13px}
td,th{border-bottom:1px solid #8884;padding:6px 8px;text-align:right;font-variant-numeric:tabular-nums}th:first-child,td:first-child{text-align:left}
.reps{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
pre{background:#090b14;padding:8px;border-radius:6px;overflow:auto;font-size:11px;margin:6px 0 0}
img.lineup{width:100%;border-radius:8px;border:1px solid #8884;margin-top:8px}
</style></head><body><main>
<h1>__TITLE__</h1>
<div id="meta" class="note"></div>
<div id="img"></div>
<h2>代表 3 候補（Cleanest / Balanced / Dynamic）</h2>
<div id="reps" class="reps"></div>
<h2>2D MAP-Elites Archive（クリックでパラメータ表示）</h2>
<div class="row">
  <div class="card"><div id="heat" class="heat"></div><div id="axes" class="note"></div></div>
  <div class="card"><div id="sel" class="note">セルをクリックしてください</div><pre id="seljson"></pre></div>
</div>
<h2>全 Elite 一覧</h2>
<div id="tbl"></div>
</main><script>
const D=__DATA__;
document.getElementById('meta').textContent=`mode=${D.mode} | clip=${D.clip} | keys=${D.keys_24fps.join(',')} | evals=${D.metrics.evals} | elites=${D.metrics.elites}/${D.metrics.total_cells} | coverage=${(D.metrics.coverage*100).toFixed(1)}% | valid=${(D.metrics.valid_rate*100).toFixed(1)}% | ${D.metrics.ms_per_eval} ms/eval`;
if(D.lineup_png){document.getElementById('img').innerHTML=`<h2>実機横並びプレビュー（左から: 元モデル / Cleanest / Balanced / Dynamic @f${D.peak_frame_24fps}）</h2><img class="lineup" src="${D.lineup_png}">`;}
const reps=document.getElementById('reps');
for(const tag of ['cleanest','balanced','dynamic']){const r=D.representatives[tag];if(!r)continue;
reps.innerHTML+=`<div class="card"><b>${tag.toUpperCase()}</b> <span class="note">fit=${r.fitness} | BD=[${r.bd.join(', ')}]</span><div class="note">arm>Sp=${r.pen.arm_spine} wpn>Sp=${r.pen.wpn_spine} bow>Sp=${r.pen.bow_spine} | reach=${r.reach_max}</div><pre>${JSON.stringify(r.params,null,2)}</pre></div>`;}
const [gx,gy]=D.grid_dims;const cmap={};D.elites.forEach(e=>cmap[e.cell.join(',')]=e);
const heat=document.getElementById('heat');heat.style.gridTemplateColumns=`repeat(${gy},1fr)`;
for(let i=0;i<gx;i++)for(let j=0;j<gy;j++){const e=cmap[i+','+j];const d=document.createElement('div');
d.style.background=e?`hsl(${210-Math.round(e.fitness*130)} 75% ${38+Math.round(e.fitness*22)}%)`:'#8882';
d.textContent=e?Math.round(e.fitness*100):'';
if(e)d.onclick=()=>{document.getElementById('sel').textContent=`Cell [${i},${j}] fit=${e.fitness} BD=[${e.bd.join(', ')}] arm>Sp=${e.pen.arm_spine} wpn>Sp=${e.pen.wpn_spine} bow>Sp=${e.pen.bow_spine}`;document.getElementById('seljson').textContent=JSON.stringify(e.params,null,2);};
heat.appendChild(d);}
document.getElementById('axes').textContent=`縦軸: ${D.bd_labels[0]} (${D.bd_bounds[0].join('..')}) / 横軸: ${D.bd_labels[1]} (${D.bd_bounds[1].join('..')})`;
let h=`<table><tr><th>Cell</th><th>Fitness</th><th>${D.bd_labels[0]}</th><th>${D.bd_labels[1]}</th><th>arm>Sp</th><th>wpn>Sp</th><th>bow>Sp</th><th>reach</th></tr>`;
D.elites.slice().sort((a,b)=>b.fitness-a.fitness).forEach(e=>{h+=`<tr><td>[${e.cell.join(',')}]</td><td>${e.fitness}</td><td>${e.bd[0]}</td><td>${e.bd[1]}</td><td>${e.pen.arm_spine}</td><td>${e.pen.wpn_spine}</td><td>${e.pen.bow_spine}</td><td>${e.reach_max}</td></tr>`;});
document.getElementById('tbl').innerHTML=h+"</table>";
</script></body></html>"""
