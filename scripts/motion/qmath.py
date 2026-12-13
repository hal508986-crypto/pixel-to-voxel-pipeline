"""四元数ユーティリティ（glTF 規約 [x, y, z, w]、float64）。

gltf_rig_eval の q_mul / q_conj / q_slerp / q_angle_deg を正本として再利用し、
IK・二次動作に必要な最小限（軸角・from_to・回転適用・符号連続）だけを足す。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gltf_rig_eval import q_angle_deg as angle_deg  # noqa: E402,F401
from gltf_rig_eval import q_conj as conj  # noqa: E402,F401
from gltf_rig_eval import q_mul as mul  # noqa: E402,F401
from gltf_rig_eval import q_normalize as qnorm  # noqa: E402,F401
from gltf_rig_eval import q_slerp as slerp  # noqa: E402,F401

IDENTITY = np.array([0.0, 0.0, 0.0, 1.0])
EPS = 1e-9


def normalize(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(v))
    return v / n if n > EPS else np.zeros_like(v)


def rotate(q, v) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    t = 2.0 * np.cross(q[:3], v)
    return v + q[3] * t + np.cross(q[:3], t)


def from_axis_angle(axis, angle_rad: float) -> np.ndarray:
    a = normalize(axis)
    if not a.any() or abs(angle_rad) < EPS:
        return IDENTITY.copy()
    s = math.sin(0.5 * angle_rad)
    return np.array([a[0] * s, a[1] * s, a[2] * s, math.cos(0.5 * angle_rad)])


def from_to(a, b) -> np.ndarray:
    """単位化した a を b へ回す最短弧。逆向きは a に直交する軸で 180 度。"""
    va, vb = normalize(a), normalize(b)
    if not va.any() or not vb.any():
        return IDENTITY.copy()
    d = float(np.clip(np.dot(va, vb), -1.0, 1.0))
    if d > 1.0 - 1e-12:
        return IDENTITY.copy()
    if d < -1.0 + 1e-12:
        ortho = np.array([1.0, 0.0, 0.0]) if abs(va[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        return from_axis_angle(np.cross(va, ortho), math.pi)
    c = np.cross(va, vb)
    return qnorm(np.array([c[0], c[1], c[2], 1.0 + d]))


def signed_angle(a, b, axis) -> float:
    """axis まわりに a→b へ回す符号付き角（rad）。a, b は axis に射影して評価する。"""
    ax = normalize(axis)
    pa = np.asarray(a, dtype=np.float64) - ax * float(np.dot(a, ax))
    pb = np.asarray(b, dtype=np.float64) - ax * float(np.dot(b, ax))
    if np.linalg.norm(pa) < EPS or np.linalg.norm(pb) < EPS:
        return 0.0
    return math.atan2(float(np.dot(np.cross(pa, pb), ax)), float(np.dot(pa, pb)))


def sign_continuity(q: np.ndarray) -> tuple[np.ndarray, int]:
    """隣接キーの内積が負なら符号反転（姿勢は不変）。返り値は (補正後, 反転回数)。"""
    out = np.array(q, dtype=np.float64, copy=True)
    flips = 0
    for i in range(1, len(out)):
        if float(np.dot(out[i - 1], out[i])) < 0.0:
            out[i] = -out[i]
            flips += 1
    return out, flips


def to_euler_xyz_deg(q) -> np.ndarray:
    """q = qz*qy*qx 規約（gltf_rig_eval.euler_xyz_deg_to_q の逆）の Euler（度）。"""
    x, y, z, w = qnorm(q)
    rx = math.atan2(2.0 * (w * x + y * z), 1.0 - 2.0 * (x * x + y * y))
    ry = math.asin(max(-1.0, min(1.0, 2.0 * (w * y - z * x))))
    rz = math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))
    return np.degrees([rx, ry, rz])


def clamp_angle(q, max_deg: float) -> np.ndarray:
    """恒等からの回転角を max_deg 以内へ（軸は保持）。"""
    q = qnorm(q)
    if q[3] < 0.0:
        q = -q
    ang = angle_deg(q, IDENTITY)
    if ang <= max_deg or ang < 1e-9:
        return q
    return slerp(IDENTITY, q, max_deg / ang)


def smoothstep(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3.0 - 2.0 * u)
