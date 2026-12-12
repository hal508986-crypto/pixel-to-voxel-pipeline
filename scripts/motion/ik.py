"""IK ソルバー: 解析 2 ボーン（脚・腕の標準）、CCD、FABRIK（多節鎖の比較・補助）。

座標は glTF（Y-up, +Z 前）。ボクセル剛体のためボーン長は常に不変。
曲げ軸の符号規約（AGENTS.md）: 膝屈曲 = +X、肘屈曲 = -X。曲げ面の法線は cross(pole_dir, chord_dir)。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import qmath

EPS = 1e-9


@dataclass
class TwoBoneSolution:
    root: np.ndarray
    mid: np.ndarray
    tip: np.ndarray
    normal: np.ndarray  # 曲げ面の法線（屈曲軸の向き）
    error: float  # |target - tip|
    reached: bool


def solve_two_bone(root, mid, tip, target, pole, soften: float = 0.98, prev_normal=None,
                   reach_tol: float = 1e-3) -> TwoBoneSolution:
    """解析 2 ボーン IK（余弦定理＋ポールベクトル＋完全伸展付近のソフト化）。

    mid / tip は現在またはレストのワールド位置で、ボーン長の算出にだけ使う（姿勢に依存しない）。
    到達不能は最大リーチ直前まで目標方向へ伸ばし、reached=False と誤差を返す。
    """
    root, mid, tip = (np.asarray(x, dtype=np.float64) for x in (root, mid, tip))
    target, pole = np.asarray(target, dtype=np.float64), np.asarray(pole, dtype=np.float64)
    l1, l2 = float(np.linalg.norm(mid - root)), float(np.linalg.norm(tip - mid))
    to_t = target - root
    dist = float(np.linalg.norm(to_t))
    max_reach, min_reach = l1 + l2 - 1e-6, abs(l1 - l2) + 1e-6
    d_soft = max(min_reach, soften * (l1 + l2))
    if dist > d_soft and max_reach > d_soft:
        eff = d_soft + (max_reach - d_soft) * (1.0 - math.exp(-(dist - d_soft) / max(l1 + l2 - d_soft, EPS)))
    else:
        eff = dist
    d = min(max_reach, max(min_reach, eff))

    u = qmath.normalize(to_t) if dist > EPS else qmath.normalize(tip - root)
    perp = (pole - root) - u * float(np.dot(pole - root, u))
    if np.linalg.norm(perp) < 1e-6:
        if prev_normal is not None and np.linalg.norm(prev_normal) > 1e-6:
            perp = np.cross(u, qmath.normalize(prev_normal))
        else:
            ortho = np.array([1.0, 0.0, 0.0]) if abs(u[0]) < 0.9 else np.array([0.0, 0.0, 1.0])
            perp = np.cross(u, ortho)
    pole_dir = qmath.normalize(perp)
    normal = qmath.normalize(np.cross(pole_dir, u))

    cos_a = max(-1.0, min(1.0, (l1 * l1 + d * d - l2 * l2) / (2.0 * l1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    new_mid = root + l1 * (cos_a * u + sin_a * pole_dir)
    new_tip = root + d * u
    err = float(np.linalg.norm(target - new_tip))
    return TwoBoneSolution(root.copy(), new_mid, new_tip, normal, err, err <= reach_tol)


def _align_frame(a_rest, n_rest, a_solved, n_solved) -> np.ndarray:
    """方向 a と面法線 n の組を (rest → solved) へ写す最小ねじれ回転。"""
    q1 = qmath.from_to(a_rest, a_solved)
    n1 = qmath.rotate(q1, n_rest)
    q2 = qmath.from_axis_angle(a_solved, qmath.signed_angle(n1, n_solved, a_solved))
    return qmath.qnorm(qmath.mul(q2, q1))


def two_bone_local_rotations(sol: TwoBoneSolution, rest_root, rest_mid, rest_tip, parent_world_q,
                             flex_axis=(1.0, 0.0, 0.0), straight_deg: float = 15.0):
    """解の位置から (上腕/腿, 前腕/脛) のローカル四元数を返す。レスト回転は恒等前提。

    rest_* はバインド（レスト）のワールド位置、parent_world_q は上位ボーンの現在のワールド回転。
    レストでほぼ直線の肢は flex_axis を曲げ面の基準にして上腕へねじれを入れない。
    """
    rest_root, rest_mid, rest_tip = (np.asarray(x, dtype=np.float64) for x in (rest_root, rest_mid, rest_tip))
    u_r, l_r = rest_mid - rest_root, rest_tip - rest_mid
    u_s, l_s = sol.mid - sol.root, sol.tip - sol.mid
    n_r_raw = np.cross(u_r, l_r)
    sin_bend = np.linalg.norm(n_r_raw) / max(np.linalg.norm(u_r) * np.linalg.norm(l_r), EPS)
    if sin_bend > math.sin(math.radians(straight_deg)):
        n_r = qmath.normalize(n_r_raw)
    else:
        fa = np.asarray(flex_axis, dtype=np.float64)
        n_r = qmath.normalize(fa - qmath.normalize(u_r) * float(np.dot(fa, qmath.normalize(u_r))))
    n_s_raw = np.cross(u_s, l_s)
    n_s = qmath.normalize(n_s_raw) if np.linalg.norm(n_s_raw) > 1e-6 * np.linalg.norm(u_s) * np.linalg.norm(l_s) \
        else sol.normal
    r_up = _align_frame(u_r, n_r, u_s, n_s)
    r_lo = _align_frame(l_r, n_r, l_s, n_s)
    q_up = qmath.qnorm(qmath.mul(qmath.conj(parent_world_q), r_up))
    q_lo = qmath.qnorm(qmath.mul(qmath.conj(r_up), r_lo))
    return q_up, q_lo


def _lengths(pts):
    return [float(np.linalg.norm(pts[i + 1] - pts[i])) for i in range(len(pts) - 1)]


def solve_ccd(rest_points, target, max_iters: int = 40, tol: float = 1e-4):
    """Cyclic Coordinate Descent。返り値 (点列, 誤差, 反復数)。"""
    pts = [np.asarray(p, dtype=np.float64).copy() for p in rest_points]
    lengths = _lengths(pts)
    target = np.asarray(target, dtype=np.float64)
    it = 0
    for it in range(1, max_iters + 1):
        if np.linalg.norm(pts[-1] - target) < tol:
            break
        for i in range(len(pts) - 2, -1, -1):
            q = qmath.from_to(pts[-1] - pts[i], target - pts[i])
            for k in range(i + 1, len(pts)):
                pts[k] = pts[i] + qmath.rotate(q, pts[k] - pts[i])
    for i in range(len(pts) - 1):  # 長さを厳密化
        pts[i + 1] = pts[i] + qmath.normalize(pts[i + 1] - pts[i]) * lengths[i]
    return pts, float(np.linalg.norm(pts[-1] - target)), it


def solve_fabrik(rest_points, target, max_iters: int = 40, tol: float = 1e-4):
    """FABRIK（関節制約なし。制約付き比較は S03 の評価で扱う）。返り値 (点列, 誤差, 反復数)。"""
    pts = [np.asarray(p, dtype=np.float64).copy() for p in rest_points]
    lengths = _lengths(pts)
    target = np.asarray(target, dtype=np.float64)
    root = pts[0].copy()
    if np.linalg.norm(target - root) >= sum(lengths):
        d = qmath.normalize(target - root)
        for i in range(len(pts) - 1):
            pts[i + 1] = pts[i] + d * lengths[i]
        return pts, float(np.linalg.norm(pts[-1] - target)), 1
    it = 0
    for it in range(1, max_iters + 1):
        if np.linalg.norm(pts[-1] - target) < tol:
            break
        pts[-1] = target.copy()
        for i in range(len(pts) - 2, -1, -1):
            pts[i] = pts[i + 1] + qmath.normalize(pts[i] - pts[i + 1]) * lengths[i]
        pts[0] = root.copy()
        for i in range(len(pts) - 1):
            pts[i + 1] = pts[i] + qmath.normalize(pts[i + 1] - pts[i]) * lengths[i]
    return pts, float(np.linalg.norm(pts[-1] - target)), it
