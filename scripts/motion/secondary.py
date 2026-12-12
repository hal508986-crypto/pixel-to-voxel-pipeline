"""二次動作ソルバー（髪・マント・尾などの鎖）: Second-Order Dynamics / XPBD（距離+曲げ制約）/ カプセル・球コライダー。

純 numpy・固定ステップ・決定論。シミュレーション Hz は結果に影響するため呼び出し側で固定して記録する。
ボクセル剛体スキニング向けに、出力は常に「ボーン長不変（厳密）」の回転列。

- method="xpbd"        : 復元ばね + 重力 + 減衰 + XPBD 距離/曲げ制約 + 衝突
- method="second_order": 各粒子が目標を SOD で追従（予備動作・オーバーシュートの誇張向け）
- method="hybrid"      : 目標を SOD で平滑化してから XPBD
- ループ: 2 周ウォームアップ + 終端 12% を Smoothstep で先頭姿勢へ収束（非ループには適用しない）
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import qmath

EPS = 1e-9


# ---------------------------------------------------------------- Second-Order Dynamics
class SecondOrderDynamics:
    """t3ssel8r 型 2 次系 (f: 固有振動数 Hz, zeta: 減衰比, r: 初期応答)。臨界ステップで自動サブステップ。"""

    def __init__(self, f: float, zeta: float, r: float, x0):
        f = max(0.05, float(f))
        self.k1 = zeta / (math.pi * f)
        self.k2 = 1.0 / (2.0 * math.pi * f) ** 2
        self.k3 = r * zeta / (2.0 * math.pi * f)
        self.t_crit = 0.8 * (math.sqrt(4.0 * self.k2 + self.k1 * self.k1) - self.k1)
        self.xp = np.array(x0, dtype=np.float64)
        self.y = np.array(x0, dtype=np.float64)
        self.yd = np.zeros_like(self.y)

    def update(self, dt: float, x) -> np.ndarray:
        x = np.asarray(x, dtype=np.float64)
        if dt <= 0.0:
            return self.y.copy()
        xd = (x - self.xp) / dt
        self.xp = x.copy()
        steps = max(1, int(math.ceil(dt / max(self.t_crit, 1e-5))))
        h = dt / steps
        for _ in range(steps):
            self.y = self.y + h * self.yd
            ydd = (x + self.k3 * xd - self.y - self.k1 * self.yd) / self.k2
            self.yd = self.yd + h * ydd
        return self.y.copy()


# ---------------------------------------------------------------- 仕様
@dataclass
class SecondaryParams:
    method: str = "xpbd"
    stiffness: float = 40.0  # 復元加速度 [1/s²]（目標位置へ戻す強さ）
    compliance: float = 0.0005  # XPBD 距離制約の柔らかさ（0 = 剛）
    bend_compliance: float = 0.02
    damping: float = 3.0  # 指数減衰 [1/s]
    gravity: float = 9.81
    wind: tuple = (0.0, 0.0, 0.0)
    substeps: int = 4
    iterations: int = 2
    max_angle_deg: float = 55.0  # 1 節あたりの恒等からの最大回転
    hit_radius: float = 0.0
    enable_collision: bool = True
    freq_hz: float = 2.4  # second_order / hybrid の SOD
    zeta: float = 0.45
    response_r: float = 0.5
    loop_warmup_cycles: int = 2
    loop_blend_fraction: float = 0.12


@dataclass
class ChainSpec:
    anchor: str  # 鎖の根が付くボーン
    bones: list  # 根→先端の順（各ボーンの pivot が粒子、最後は tip_offset の先が先端粒子）
    tip_offset: tuple = (0.0, -0.1, 0.0)
    collider_names: list = field(default_factory=list)


@dataclass
class ColliderSpec:
    name: str
    bone: str
    shape: str  # "sphere" | "capsule"
    p0: tuple  # ボーンローカル（レスト座標系の軸向き）
    p1: tuple = (0.0, 0.0, 0.0)
    radius: float = 0.1


@dataclass
class ResolvedCollider:
    shape: str
    p0: np.ndarray
    p1: np.ndarray
    radius: float


@dataclass
class ChainResult:
    particles: np.ndarray  # (N, k+1, 3)
    local_rotations: list  # bone ごとの (N, 4)
    max_length_error_m: float


# ---------------------------------------------------------------- 衝突
def _closest_on_collider(c: ResolvedCollider, p: np.ndarray) -> np.ndarray:
    if c.shape == "sphere":
        return c.p0
    ab = c.p1 - c.p0
    den = float(np.dot(ab, ab))
    t = 0.0 if den < EPS else max(0.0, min(1.0, float(np.dot(p - c.p0, ab)) / den))
    return c.p0 + t * ab


def _push_out(p: np.ndarray, cols, hit: float) -> np.ndarray:
    for c in cols:
        q = _closest_on_collider(c, p)
        d = p - q
        dist = float(np.linalg.norm(d))
        lim = c.radius + hit
        if dist < lim:
            n = d / dist if dist > EPS else np.array([0.0, 0.0, -1.0])
            p = q + n * lim
    return p


def max_penetration(particles: np.ndarray, colliders, skip_root: bool = True, hit_radius: float = 0.0) -> float:
    """コライダー表面からの最大めり込み量 [m]（外側なら 0）。"""
    worst = 0.0
    for f in range(len(particles)):
        for i in range(1 if skip_root else 0, particles.shape[1]):
            for c in colliders[f]:
                depth = c.radius + hit_radius - float(np.linalg.norm(particles[f, i] - _closest_on_collider(c, particles[f, i])))
                worst = max(worst, depth)
    return worst


# ---------------------------------------------------------------- シミュレーション
def _ftl(pts, lengths, root):
    pts[0] = root
    for i in range(len(lengths)):
        d = pts[i + 1] - pts[i]
        n = float(np.linalg.norm(d))
        pts[i + 1] = pts[i] + (d / n if n > EPS else np.array([0.0, -1.0, 0.0])) * lengths[i]


def simulate_chain(rest_points, anchor_rest, anchor_pos, anchor_rot, params: SecondaryParams, dt: float,
                   loop: bool = False, colliders=None) -> ChainResult:
    """アンカー軌跡（ワールド位置・回転、N フレーム）から鎖の粒子軌跡とボーンのローカル回転列を求める。

    rest_points: レスト時の粒子ワールド位置（根→先端, k+1 個）。anchor_rest: アンカーボーンのレストワールド位置。
    loop=True ではフレーム N-1 が先頭フレームと同一の周期クリップを想定する。
    """
    rest = [np.asarray(p, dtype=np.float64) for p in rest_points]
    k = len(rest) - 1
    n = len(anchor_pos)
    offs = [p - np.asarray(anchor_rest, dtype=np.float64) for p in rest]
    lengths = [float(np.linalg.norm(rest[i + 1] - rest[i])) for i in range(k)]
    rest_dirs = [qmath.normalize(rest[i + 1] - rest[i]) for i in range(k)]
    d2 = [float(np.linalg.norm(rest[i + 2] - rest[i])) for i in range(k - 1)]

    def targets(f):
        return [anchor_pos[f] + qmath.rotate(anchor_rot[f], o) for o in offs]

    pts = [t.copy() for t in targets(0)]
    vel = [np.zeros(3) for _ in pts]
    sods = [SecondOrderDynamics(max(0.4, params.freq_hz * (1 - 0.1 * i)), params.zeta, params.response_r, pts[i])
            for i in range(k + 1)]
    grav = np.array([0.0, -params.gravity, 0.0])
    wind = np.array(params.wind, dtype=np.float64)
    S = max(1, params.substeps)
    h = dt / S
    decay = math.exp(-params.damping * h)
    a_d, a_b = params.compliance / (h * h), params.bend_compliance / (h * h)

    cycle = max(1, n - 1)
    warm = params.loop_warmup_cycles if loop else 0
    sequence = [f for _ in range(warm) for f in range(1, cycle + 1)] + list(range(1, n))
    start_record = warm * cycle

    rec = [[p.copy() for p in pts]]
    prev_f = 0
    max_len_err = 0.0
    for si, f in enumerate(sequence):
        t_prev, t_cur = targets(prev_f if si else 0), targets(f)
        if si and f == 1 and prev_f == cycle:  # 周期の継ぎ目: 先頭 = 末尾なので連続
            t_prev = targets(0)
        cols = colliders[f] if (colliders is not None and params.enable_collision) else []
        for s in range(1, S + 1):
            w = s / S
            tgt = [a + (b - a) * w for a, b in zip(t_prev, t_cur)]
            if params.method in ("second_order", "hybrid"):
                tgt = [sods[i].update(h, tgt[i]) if i else tgt[i] for i in range(k + 1)]
            old = [p.copy() for p in pts]
            pts[0] = tgt[0].copy()
            if params.method == "second_order":
                for i in range(1, k + 1):
                    pts[i] = tgt[i].copy()
            else:
                for i in range(1, k + 1):
                    acc = params.stiffness * (tgt[i] - pts[i]) + grav * 0.35 + wind
                    vel[i] = (vel[i] + acc * h) * decay
                    pts[i] = pts[i] + vel[i] * h
                for _ in range(params.iterations):
                    for i in range(k):
                        diff = pts[i + 1] - pts[i]
                        dist = max(float(np.linalg.norm(diff)), EPS)
                        w0 = 0.0 if i == 0 else 1.0
                        lam = -(dist - lengths[i]) / (w0 + 1.0 + a_d)
                        nrm = diff / dist
                        if w0:
                            pts[i] = pts[i] - w0 * lam * nrm
                        pts[i + 1] = pts[i + 1] + lam * nrm
                    for i in range(k - 1):
                        diff = pts[i + 2] - pts[i]
                        dist = max(float(np.linalg.norm(diff)), EPS)
                        pts[i + 2] = pts[i + 2] - (dist - d2[i]) / (1.0 + a_b) * diff / dist
            for _ in range(3):  # 衝突 → 長さ厳密化 を交互に収束させ、最後は長さ厳密
                for i in range(1, k + 1):
                    pts[i] = _push_out(pts[i], cols, params.hit_radius)
                _ftl(pts, lengths, tgt[0].copy())
            if params.method != "second_order":
                for i in range(1, k + 1):
                    vel[i] = (pts[i] - old[i]) / h
        prev_f = f
        if si + 1 > start_record - 0 and si >= start_record:
            rec.append([p.copy() for p in pts])
            max_len_err = max(max_len_err, max(abs(float(np.linalg.norm(pts[i + 1] - pts[i])) - lengths[i]) for i in range(k)))
    rec = rec[:n] if len(rec) >= n else rec + [rec[-1]] * (n - len(rec))
    P = np.array(rec)  # (N, k+1, 3)
    P[0] = np.array(targets(0)) if warm == 0 else P[0]

    # 粒子軌跡 → ローカル回転（親フレームはアンカー回転から連鎖、レスト回転は恒等前提）
    rots = [np.zeros((n, 4)) for _ in range(k)]
    for f in range(n):
        parent = anchor_rot[f]
        for i in range(k):
            d_local = qmath.rotate(qmath.conj(parent), P[f, i + 1] - P[f, i])
            q = qmath.clamp_angle(qmath.from_to(rest_dirs[i], d_local), params.max_angle_deg)
            rots[i][f] = q
            parent = qmath.qnorm(qmath.mul(parent, q))
    if loop and n >= 6 and params.loop_blend_fraction > 0.0:
        blend = max(2, int(round(n * params.loop_blend_fraction)))
        for r in rots:
            q0 = r[0].copy()
            for j in range(blend):
                idx = n - blend + j
                r[idx] = qmath.slerp(r[idx], q0, qmath.smoothstep((j + 1) / blend))
            r[-1] = q0
    return ChainResult(P, rots, max_len_err)
