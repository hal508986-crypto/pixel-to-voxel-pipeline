"""解析 2-bone IK ソルバ（到達上下限・特異点連続法線継承・手首ワールド回転保持・FK 実測残差）。

単一ベクトル align() による 180° 肘反転（FAIL-ANIM-021）と、特異点横断時の極反転を構造的に排除する。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .glb_rig import SIDES, RigGLB, quat_to_mat3

EPS = 1e-9


def mat3_to_quat(M: np.ndarray) -> np.ndarray:
    t = float(np.trace(M))
    if t > 0.0:
        s = float(np.sqrt(t + 1.0)) * 2.0
        q = [(M[2, 1] - M[1, 2]) / s, (M[0, 2] - M[2, 0]) / s, (M[1, 0] - M[0, 1]) / s, 0.25 * s]
    elif M[0, 0] > M[1, 1] and M[0, 0] > M[2, 2]:
        s = float(np.sqrt(1.0 + M[0, 0] - M[1, 1] - M[2, 2])) * 2.0
        q = [0.25 * s, (M[0, 1] + M[1, 0]) / s, (M[0, 2] + M[2, 0]) / s, (M[2, 1] - M[1, 2]) / s]
    elif M[1, 1] > M[2, 2]:
        s = float(np.sqrt(1.0 + M[1, 1] - M[0, 0] - M[2, 2])) * 2.0
        q = [(M[0, 1] + M[1, 0]) / s, 0.25 * s, (M[1, 2] + M[2, 1]) / s, (M[0, 2] - M[2, 0]) / s]
    else:
        s = float(np.sqrt(1.0 + M[2, 2] - M[0, 0] - M[1, 1])) * 2.0
        q = [(M[0, 2] + M[2, 0]) / s, (M[1, 2] + M[2, 1]) / s, 0.25 * s, (M[1, 0] - M[0, 1]) / s]
    arr = np.asarray(q, dtype=np.float64)
    n = float(np.linalg.norm(arr))
    return arr / n if n > EPS else np.array([0.0, 0.0, 0.0, 1.0])


def rot_between(a: np.ndarray, b: np.ndarray, fallback_axis: np.ndarray | None = None) -> np.ndarray:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < EPS or nb < EPS:
        return np.eye(3, dtype=np.float64)
    a = a / na
    b = b / nb
    v = np.cross(a, b)
    c = float(np.clip(np.dot(a, b), -1.0, 1.0))
    if c < -0.999999:
        ax = None
        if fallback_axis is not None:
            cand = fallback_axis - float(np.dot(fallback_axis, a)) * a
            if float(np.linalg.norm(cand)) > 1e-6:
                ax = cand / np.linalg.norm(cand)
        if ax is None:
            ax = np.cross(a, np.array([1.0, 0.0, 0.0]))
            if float(np.linalg.norm(ax)) < 1e-6:
                ax = np.cross(a, np.array([0.0, 1.0, 0.0]))
            ax = ax / np.linalg.norm(ax)
        return 2.0 * np.outer(ax, ax) - np.eye(3, dtype=np.float64)
    K = np.array([
        [0.0, -v[2], v[1]],
        [v[2], 0.0, -v[0]],
        [-v[1], v[0], 0.0],
    ], dtype=np.float64)
    return np.eye(3, dtype=np.float64) + K + (K @ K) / (1.0 + c)


@dataclass
class TwoBoneResult:
    reached: bool
    reach_ratio: float
    pos_error_m: float
    elbow_world: np.ndarray
    bend_normal: np.ndarray


def solve_arm_two_bone(
    rig: RigGLB,
    T: np.ndarray,
    R: np.ndarray,
    W_ref: np.ndarray,
    side: str,
    hand_target_world: np.ndarray,
    hand_rot_world: np.ndarray,
    *,
    outward: float = 0.5,
    downward: float = 0.15,
    prev_bend_normal: np.ndarray | None = None,
    singularity_sin: float = 0.25,
) -> TwoBoneResult:
    """片腕（side='L' or 'R'）を解析 2-bone IK で解き、R[UpperArm/Forearm/Hand] をインプレース更新する。

    - 到達判定は上下限（min_r <= c <= max_r）の両方を厳密に検査する。
    - 特異点近傍および特異点横断時は前フレーム曲げ面法線を目標弦に直交射影して滑らかに維持し、
      離散フレーム間の 180° 肘反転を防止する。
    """
    u, f, h = SIDES[side]
    ju, jf, jh = rig.ix[u], rig.ix[f], rig.ix[h]
    sp_idx = rig.parent[ju]
    sp = W_ref[sp_idx]

    S = W_ref[ju][:3, 3]
    a = float(np.linalg.norm(T[jf]))
    b = float(np.linalg.norm(T[jh]))
    ht = np.asarray(hand_target_world, dtype=np.float64)
    d = ht - S
    c = float(np.linalg.norm(d))
    reach_ratio = c / max(a + b, EPS)

    max_r = a + b - 1e-4
    min_r = abs(a - b) + 1e-4
    reached = (min_r <= c <= max_r)
    c2 = min(max(c, min_r), max_r)
    uu = d / c if c > EPS else np.array([0.0, -1.0, 0.0], dtype=np.float64)

    side_axis = sp[:3, 0]
    up_axis = sp[:3, 1]
    sign = 1.0 if side == "L" else -1.0
    E0 = W_ref[jf][:3, 3]
    pole_vec = (E0 + (sign * side_axis * outward - up_axis * downward) * a) - S
    pv_norm = float(np.linalg.norm(pole_vec))
    perp = pole_vec - float(np.dot(pole_vec, uu)) * uu
    perp_norm = float(np.linalg.norm(perp))
    sin_pole = perp_norm / max(pv_norm, EPS)

    v_pole = perp / perp_norm if perp_norm > 1e-6 else None

    # 前フレーム法線から目標弦に直交する肘方向を復元（cross(prev_n, uu) の向きに揃える）
    v_prev = None
    if prev_bend_normal is not None and float(np.linalg.norm(prev_bend_normal)) > 1e-6:
        pn = prev_bend_normal / np.linalg.norm(prev_bend_normal)
        cand = np.cross(uu, pn)
        cn = float(np.linalg.norm(cand))
        if cn > 1e-6:
            v_prev = cand / cn

    if v_prev is not None:
        if v_pole is None:
            v = v_prev
        else:
            # 特異点横断による 180° 符号反転を検出したら前フレーム側を保持
            if float(np.dot(v_pole, v_prev)) < 0.0:
                if sin_pole < singularity_sin:
                    v = v_prev
                else:
                    # 大きく外れても急反転しないよう前法線側を優先
                    v = v_prev
            elif sin_pole < singularity_sin:
                alpha = float(np.clip(sin_pole / max(singularity_sin, EPS), 0.0, 1.0))
                blended = alpha * v_pole + (1.0 - alpha) * v_prev
                bn = float(np.linalg.norm(blended))
                v = blended / bn if bn > 1e-6 else v_prev
            else:
                v = v_pole
    elif v_pole is not None:
        v = v_pole
    else:
        fb = sign * side_axis - float(np.dot(sign * side_axis, uu)) * uu
        fbn = float(np.linalg.norm(fb))
        if fbn > 1e-6:
            v = fb / fbn
        else:
            ortho = np.array([1.0, 0.0, 0.0]) if abs(uu[0]) < 0.9 else np.array([0.0, 0.0, 1.0])
            v = np.cross(uu, ortho)
            v = v / np.linalg.norm(v)

    bend_normal = np.cross(v, uu)
    bn = float(np.linalg.norm(bend_normal))
    if bn > EPS:
        bend_normal = bend_normal / bn

    cosA = float(np.clip((a * a + c2 * c2 - b * b) / max(2.0 * a * c2, EPS), -1.0, 1.0))
    sinA = float(np.sqrt(max(0.0, 1.0 - cosA * cosA)))
    E = S + a * (cosA * uu + sinA * v)

    Ru0 = W_ref[ju][:3, :3]
    Rf0 = W_ref[jf][:3, :3]
    ur = T[jf] / max(a, EPS)
    Ru = rot_between(Ru0 @ ur, E - S, fallback_axis=bend_normal) @ Ru0
    fr = T[jh] / max(b, EPS)
    Hc = S + uu * c2
    Rf = rot_between(Rf0 @ fr, Hc - E, fallback_axis=bend_normal) @ Rf0

    Rp = sp[:3, :3]
    R[ju] = mat3_to_quat(Rp.T @ Ru)
    R[jf] = mat3_to_quat(Ru.T @ Rf)
    R[jh] = mat3_to_quat(Rf.T @ hand_rot_world)

    # 最終 FK 実測残差
    H_actual = S + (Ru @ T[jf]) + (Rf @ T[jh])
    pos_error_m = float(np.linalg.norm(H_actual - ht))
    return TwoBoneResult(
        reached=reached,
        reach_ratio=reach_ratio,
        pos_error_m=pos_error_m,
        elbow_world=E,
        bend_normal=bend_normal,
    )
