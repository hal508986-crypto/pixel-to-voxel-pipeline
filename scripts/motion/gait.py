"""二足歩行のプロシージャル歩容: 接地ロック（足を床へ固定）＋解析 2 ボーン IK＋腕の逆位相振り。

その場歩き（イン・プレース）で生成する。接地中の足は「床固定 = ボディに対し一定速度で後ろへ流れる」
ターゲットを与え、IK で脚を解く。ヒップ高さ・ストライド・周期・持ち上げ量はパラメータ。
関節回転符号: 膝屈曲 = +X、腿の振り上げ = -X、肘屈曲 = -X。
"""

from __future__ import annotations

import math

import numpy as np

from . import ik, qmath
from .baker import DenseClip
from .contract import SkeletonContract


def _smooth(u: float) -> float:
    return u * u * (3.0 - 2.0 * u)


def _foot_offset(phase: float, duty: float, stride: float, lift: float) -> tuple[float, float, bool]:
    """phase ∈ [0,1) → (前後オフセット z, 高さ y, 接地中か)。"""
    if phase < duty:
        s = phase / duty
        return stride / 2.0 - stride * s, 0.0, True
    u = (phase - duty) / (1.0 - duty)
    return -stride / 2.0 + stride * _smooth(u), lift * math.sin(math.pi * u), False


def generate_biped_walk(contract: SkeletonContract, *, name: str = "Walk_Proc", stride: float = 0.20,
                        period: float = 0.9, duty: float = 0.6, lift: float = 0.05, crouch: float = 0.028,
                        bob: float = 0.008, arm_swing_deg: float = 18.0, elbow_deg: float = 12.0,
                        hz: float = 60.0) -> tuple[DenseClip, dict]:
    n = int(round(period * hz)) + 1
    names = contract.names
    rot = {b: np.tile(qmath.IDENTITY, (n, 1)) for b in ("Pelvis", "Thigh_L", "Shin_L", "Foot_L", "Thigh_R", "Shin_R",
                                                         "Foot_R", "UpperArm_L", "UpperArm_R", "Forearm_L", "Forearm_R")}
    pelvis_t = np.tile(contract.rest_local_t["Pelvis"], (n, 1))
    rest = {s: {k: contract.rest_world(f"{k}_{s}") for k in ("Thigh", "Shin", "Foot")} for s in ("L", "R")}
    speed = stride / (duty * period)
    min_flex = 1e9
    thigh_x = []
    foot_tracks = {"L": [], "R": []}
    stance_flags = {"L": [], "R": []}
    elbow_q = qmath.from_axis_angle([1, 0, 0], -math.radians(elbow_deg))
    for i in range(n):
        t = i / hz
        pel_dy = -crouch + bob * math.cos(4.0 * math.pi * (t / period - duty / 2.0))
        pelvis_t[i] = contract.rest_local_t["Pelvis"] + np.array([0.0, pel_dy, 0.0])
        pos0, _ = contract.fk({}, {"Pelvis": pelvis_t[i]})
        for s, off in (("L", 0.0), ("R", 0.5)):
            phase = (t / period + off) % 1.0
            z, y, planted = _foot_offset(phase, duty, stride, lift)
            target = rest[s]["Foot"] + np.array([0.0, y, z])
            hip = pos0[f"Thigh_{s}"]
            sol = ik.solve_two_bone(hip, rest[s]["Shin"] + (hip - rest[s]["Thigh"]), rest[s]["Foot"] + (hip - rest[s]["Thigh"]),
                                    target, pole=rest[s]["Shin"] + (hip - rest[s]["Thigh"]) + np.array([0.0, 0.0, 1.0]))
            q_up, q_lo = ik.two_bone_local_rotations(sol, rest[s]["Thigh"], rest[s]["Shin"], rest[s]["Foot"],
                                                     parent_world_q=qmath.IDENTITY)
            rot[f"Thigh_{s}"][i], rot[f"Shin_{s}"][i] = q_up, q_lo
            rot[f"Foot_{s}"][i] = qmath.conj(qmath.qnorm(qmath.mul(q_up, q_lo)))  # 足は水平維持
            min_flex = min(min_flex, float(qmath.to_euler_xyz_deg(q_lo)[0]))
            thigh_x.append(float(qmath.to_euler_xyz_deg(q_up)[0]))
            a = math.radians(arm_swing_deg) * (z / (stride / 2.0))
            rot[f"UpperArm_{s}"][i] = qmath.from_axis_angle([1, 0, 0], a)
            rot[f"Forearm_{s}"][i] = elbow_q
            foot_tracks[s].append(target)
            stance_flags[s].append(planted)
    rot["Pelvis"][:] = qmath.IDENTITY
    for s in ("L", "R"):
        rot[f"Thigh_{s}"][-1] = rot[f"Thigh_{s}"][0]
        rot[f"Shin_{s}"][-1] = rot[f"Shin_{s}"][0]
        rot[f"Foot_{s}"][-1] = rot[f"Foot_{s}"][0]
    pelvis_t[-1] = pelvis_t[0]
    for b in list(rot):
        rot[b], _ = qmath.sign_continuity(rot[b])
    # 出力された回転を FK し直して達成された足位置で評価する（コマンド値ではなく実測）
    slide, max_err = 0.0, 0.0
    achieved = {"L": [], "R": []}
    for i in range(n):
        pos, _ = contract.fk({b: rot[b][i] for b in rot}, {"Pelvis": pelvis_t[i]})
        for s in ("L", "R"):
            achieved[s].append(pos[f"Foot_{s}"])
    for s in ("L", "R"):
        ach, cmd, st = np.array(achieved[s]), np.array(foot_tracks[s]), np.array(stance_flags[s])
        max_err = max(max_err, float(np.abs(ach[:-1] - cmd[:-1]).max()))
        start = None  # 接地区間ごとの累積ずれ: 区間開始位置から「床固定 = 一定速度で後退」を引いた残差の最大値
        for i in range(n - 1):
            if st[i]:
                start = i if start is None or not st[i - 1] else start
                expected = ach[start] + np.array([0.0, 0.0, -speed * (i - start) / hz])
                slide = max(slide, float(np.linalg.norm(ach[i] - expected)))
            else:
                start = None
    rep = {
        "max_target_error_m": max_err, "min_knee_flex_deg": min_flex,
        "thigh_range_deg": max(thigh_x) - min(thigh_x), "thigh_x_min_deg": min(thigh_x), "thigh_x_max_deg": max(thigh_x),
        "stance_slide_m": slide, "stride_m": stride, "period_s": period, "duty": duty,
    }
    return DenseClip(name=name, hz=hz, loop=True, rotations=rot, translations={"Pelvis": pelvis_t}), rep
