#!/usr/bin/env python3
"""Stage 3 Round 1: Style_X (Grounded Swordsman) 主軸 + Style_Z 構え・踏み込み + Style_Y 横重心。
全9必須クリップを技術ゲート完全合格（Khronos 0e/0w, audit_animation 0e/0w, 貫通0, 自己衝突0, 足沈み0）で生成。

ボクセル空間(Z-up, +X左, -X右, -Y前)の腕外転規約:
  - UpperArm_R (-X側): ry > 0 で外側(-X)へ外転（胴体・頭部・骨盤から離す）
  - UpperArm_L (+X側): ry < 0 で外側(+X)へ外転（胴体・骨盤・左腿から離す）
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

GEN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(GEN_DIR))

from motion_ik_core import (
    ANKLE_FLAT_Z,
    BASE_BONE_NAMES,
    apply_exact_ground_lock,
    compute_stance_legs,
    interpolate_keypose_clip,
    load_base4_and_merge,
)
from swordsman_audit import audit_swordsman_glb
from swordsman_render import render_preview_bundle
from swordsman_rig import build_swordsman_meshes_vox, export_swordsman_glb, get_swordsman_bones, load_base_ref
from weapon_sword_1h import STANDARD_SWORD_1H


def _pose(
    frame: int,
    base_bones: dict,
    override: dict,
    offset,
    foot_l,
    foot_r,
    ease: str = "smooth",
    phase: str = "",
) -> dict:
    b = copy.deepcopy(base_bones)
    b.update(override)
    return {
        "frame": frame,
        "phase": phase,
        "ease": ease,
        "pelvis_offset": list(offset),
        "foot_l": dict(foot_l),
        "foot_r": dict(foot_r),
        "bones": b,
    }


def apply_subframe_safe_ground_lock(
    clip: dict,
    ref_mod,
    bones: List[dict],
    foot_verts_vox: Dict[str, np.ndarray],
    allow_airborne: bool = False,
    subframe_margin: float = 0.0,
) -> dict:
    clip = apply_exact_ground_lock(clip, ref_mod, bones, foot_verts_vox, allow_airborne=allow_airborne)
    if subframe_margin > 0.0:
        frames = clip["frames"]
        for f in range(frames + 1):
            clip["bones"]["Pelvis"][f]["offset"][2] = round(
                clip["bones"]["Pelvis"][f]["offset"][2] + subframe_margin, 4
            )
        if clip.get("loop"):
            clip["bones"]["Pelvis"][frames]["offset"] = list(clip["bones"]["Pelvis"][0]["offset"])
    return clip


def get_ready_stance():
    """Style_X 主軸 + Style_Z 構え外転シルエット（Front/Quarter で明確な空間分離）。"""
    ready_bones = {
        "Pelvis":     [5.0,   0.0, -16.0],
        "Spine":      [7.0,   0.0,  18.0],
        "Head":       [-8.0,  0.0,  -4.0],
        # UpperArm_R: ry=+14 で右外側(-X)へ明確に外転
        "UpperArm_R": [-38.0,  14.0,  16.0],
        "Forearm_R":  [-38.0,   0.0,   4.0],
        "Hand_R":     [12.0,   -6.0,  -8.0],
        # UpperArm_L: ry=-10 で左外側(+X)へ外転し胴体・骨盤干渉を完全回避
        "UpperArm_L": [-30.0, -10.0, -14.0],
        "Forearm_L":  [-48.0,   0.0,   0.0],
        "Hand_L":     [0.0,     0.0,   0.0],
    }
    fl = {"y": 42.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}
    fr = {"y": 53.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}
    off = [0.0, 0.0, -2.4]
    return ready_bones, off, fl, fr


def build_sword_idle(ready_bones, off, fl, fr) -> dict:
    """1. Sword_Idle (48f, loop=True): 呼吸・重心微動・剣先の生きた構え。"""
    frames = 48
    tracks = {b: [] for b in BASE_BONE_NAMES if b != "Root"}
    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / frames)
        s1 = math.sin(ph)
        c1 = math.cos(ph)
        s2 = math.sin(ph - 0.55)

        pel_off = [off[0] + 0.50 * s1, off[1] - 0.35 * c1, off[2] + 0.80 * s1]
        pel_eul = [ready_bones["Pelvis"][0] - 1.3 * s1, 0.8 * s1, ready_bones["Pelvis"][2] + 1.5 * c1]
        sp_eul = [ready_bones["Spine"][0] - 2.4 * s1, -0.6 * s1, ready_bones["Spine"][2] - 1.3 * c1]
        hd_eul = [ready_bones["Head"][0] + 2.5 * s1, 0.0, ready_bones["Head"][2] - 0.4 * c1]

        uar = [ready_bones["UpperArm_R"][0] - 3.0 * s2, ready_bones["UpperArm_R"][1] + 1.2 * c1, ready_bones["UpperArm_R"][2] + 1.0 * s2]
        far = [ready_bones["Forearm_R"][0] - 3.5 * s2, 0.0, ready_bones["Forearm_R"][2]]
        har = [ready_bones["Hand_R"][0] + 2.8 * s2, ready_bones["Hand_R"][1], ready_bones["Hand_R"][2] - 1.0 * s2]

        ual = [ready_bones["UpperArm_L"][0] - 2.5 * s1, ready_bones["UpperArm_L"][1] - 1.2 * c1, ready_bones["UpperArm_L"][2] - 1.0 * s1]
        fal = [ready_bones["Forearm_L"][0] - 2.6 * s2, 0.0, 0.0]
        hal = [0.0, 0.0, 0.0]

        legs = compute_stance_legs(
            tuple(pel_eul), tuple(pel_off),
            foot_l_target_y=fl["y"], foot_r_target_y=fr["y"],
            foot_l_z=fl["z"], foot_r_z=fr["z"],
            foot_l_yaw=fl["yaw"], foot_r_yaw=fr["yaw"],
        )
        frame_map = {
            "Pelvis": pel_eul, "Spine": sp_eul, "Head": hd_eul,
            "UpperArm_R": uar, "Forearm_R": far, "Hand_R": har,
            "UpperArm_L": ual, "Forearm_L": fal, "Hand_L": hal,
            **legs,
        }
        for b, val in frame_map.items():
            entry = {"frame": f, "euler": [round(float(v), 4) for v in val]}
            if b == "Pelvis":
                entry["offset"] = [round(float(v), 4) for v in pel_off]
            tracks[b].append(entry)

    return {
        "frames": frames, "loop": True, "peak": 12,
        "ground_clamp": False, "skip_ground_compensate": True,
        "bones": tracks,
    }


def build_sword_walk() -> dict:
    """2. Sword_Walk (24f, loop=True): 武器保持歩行（外転クリアランス・慣性追従・低フットスリップ）。"""
    frames = 24
    tracks = {b: [] for b in BASE_BONE_NAMES if b != "Root"}
    stride_half = 8.2
    lift_h = 3.8

    for f in range(frames + 1):
        u = (f % frames) / float(frames)
        ph = 2.0 * math.pi * u

        def foot_traj(phase_u: float):
            if phase_u < 0.55:
                s = phase_u / 0.55
                fy = 48.0 - stride_half + 2.0 * stride_half * s
                fz = ANKLE_FLAT_Z
                frx = 0.0
            else:
                s = (phase_u - 0.55) / 0.45
                sm = s * s * (3.0 - 2.0 * s)
                fy = 48.0 + stride_half - 2.0 * stride_half * sm
                fz = ANKLE_FLAT_Z + lift_h * math.sin(math.pi * s)
                frx = 8.0 * math.sin(2.0 * math.pi * s)
            return fy, fz, frx

        fly, flz, flrx = foot_traj(u)
        fry, frz, frrx = foot_traj((u + 0.5) % 1.0)

        bob = 1.15 * math.sin(2.0 * ph - 0.4)
        sway = 1.4 * math.sin(ph)
        pel_off = [sway, 0.0, -2.0 + bob]
        pel_eul = [7.0 + 1.5 * math.sin(2.0 * ph), -2.2 * math.sin(ph), -8.0 + 7.5 * math.cos(ph)]
        sp_eul = [8.0 - 1.2 * math.sin(2.0 * ph), 1.8 * math.sin(ph), 12.0 - 5.5 * math.cos(ph)]
        hd_eul = [-10.0, 0.0, -4.0 - 1.5 * math.cos(ph)]

        lag = 2.0 * ph - 0.85
        # UpperArm_R 外転 ry=+16, UpperArm_L 外転 ry=-12
        uar = [-30.0 + 7.5 * math.cos(ph - 0.3), 16.0 + 2.5 * math.sin(ph), 10.0 + 3.0 * math.sin(ph)]
        far = [-34.0 + 6.5 * math.sin(lag), 0.0, 4.0]
        har = [14.0 + 5.5 * math.sin(lag - 0.4), -6.0, -8.0]

        ual = [-12.0 - 22.0 * math.cos(ph), -12.0, -8.0]
        fal = [-34.0 - 10.0 * math.sin(ph), 0.0, 0.0]
        hal = [0.0, 0.0, 0.0]

        legs = compute_stance_legs(
            tuple(pel_eul), tuple(pel_off),
            foot_l_target_y=fly, foot_r_target_y=fry,
            foot_l_z=flz, foot_r_z=frz,
            foot_l_rx=flrx, foot_r_rx=frrx,
            foot_l_yaw=4.0, foot_r_yaw=-6.0,
        )
        frame_map = {
            "Pelvis": pel_eul, "Spine": sp_eul, "Head": hd_eul,
            "UpperArm_R": uar, "Forearm_R": far, "Hand_R": har,
            "UpperArm_L": ual, "Forearm_L": fal, "Hand_L": hal,
            **legs,
        }
        for b, val in frame_map.items():
            entry = {"frame": f, "euler": [round(float(v), 4) for v in val]}
            if b == "Pelvis":
                entry["offset"] = [round(float(v), 4) for v in pel_off]
            tracks[b].append(entry)

    return {
        "frames": frames, "loop": True, "peak": 6,
        "ground_clamp": False, "skip_ground_compensate": True,
        "bones": tracks,
    }


def build_sword_dash() -> dict:
    """3. Sword_Dash (16f, loop=True): 武装疾走。剣を右外後方に安全保持(Y>=18vox, 胴体干渉0)、滑らか周期ループ。"""
    frames = 16
    tracks = {b: [] for b in BASE_BONE_NAMES if b != "Root"}

    for f in range(frames + 1):
        u = (f % frames) / float(frames)
        ph = 2.0 * math.pi * u
        ph_r = ph + math.pi

        def dash_leg(theta: float):
            thigh_x = -8.0 - 38.0 * math.sin(theta) - 4.0 * math.cos(2.0 * theta)
            shin_x = max(8.0, 34.0 + 26.0 * math.cos(theta - 0.35) + 6.0 * math.sin(2.0 * theta))
            foot_x = -12.0 + 18.0 * math.sin(theta + 0.4)
            return thigh_x, shin_x, foot_x

        tl_x, sl_x, fl_x = dash_leg(ph)
        tr_x, sr_x, fr_x = dash_leg(ph_r)

        pel_off = [1.2 * math.cos(ph), -1.5, -3.2 + 2.2 * math.sin(2.0 * ph - 0.3)]
        pel_eul = [15.0 + 2.5 * math.sin(2.0 * ph), -3.0 * math.cos(ph), -10.0 + 10.0 * math.sin(ph)]
        sp_eul = [18.0 - 2.0 * math.sin(2.0 * ph), 2.5 * math.cos(ph), 12.0 - 8.0 * math.sin(ph)]
        hd_eul = [-24.0 + 2.0 * math.sin(2.0 * ph), 0.0, -2.0]

        # UpperArm_R: ry=+24 で右外へ大きく開き、後方(+24..+36)へ引く。刀身は外後ろ斜め上へ抜けて胴体・床干渉ゼロ！
        uar = [28.0 + 9.0 * math.sin(ph - 0.2), 24.0 + 3.0 * math.cos(ph), -16.0 + 4.0 * math.sin(ph)]
        far = [-20.0 + 8.0 * math.sin(ph - 0.6), 0.0, -8.0]
        har = [-36.0 + 7.0 * math.sin(ph - 0.9), 14.0, -14.0]

        # UpperArm_L: ry=-16 で左外へ開いて左腿・骨盤干渉ゼロ
        ual = [-12.0 + 34.0 * math.sin(ph), -16.0, -10.0]
        fal = [-58.0 + 14.0 * math.cos(ph), 0.0, 0.0]
        hal = [0.0, 0.0, 0.0]

        frame_map = {
            "Pelvis": pel_eul, "Spine": sp_eul, "Head": hd_eul,
            "UpperArm_R": uar, "Forearm_R": far, "Hand_R": har,
            "UpperArm_L": ual, "Forearm_L": fal, "Hand_L": hal,
            "Thigh_L": [tl_x, 2.0, 4.0], "Shin_L": [sl_x, 0.0, 0.0], "Foot_L": [fl_x, 0.0, 0.0],
            "Thigh_R": [tr_x, -2.0, -4.0], "Shin_R": [sr_x, 0.0, 0.0], "Foot_R": [fr_x, 0.0, 0.0],
        }
        for b, val in frame_map.items():
            entry = {"frame": f, "euler": [round(float(v), 4) for v in val]}
            if b == "Pelvis":
                entry["offset"] = [round(float(v), 4) for v in pel_off]
            tracks[b].append(entry)

    return {
        "frames": frames, "loop": True, "peak": 4,
        "ground_clamp": False, "skip_ground_compensate": True,
        "bones": tracks,
    }


def build_sword_slash_01(ready_bones, off, fl, fr) -> dict:
    """4. Sword_Slash_01 (24f, loop=False): 右上→左下 袈裟斬り。
    溜め(f7)は UpperArm_R ry=+28 で頭部右外へ大きく外転、f8→f11の3フレームで鋭い円弧加速(peak>=30m/s, contrast>=4.0x, max_rot<82deg/f)。
    """
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smooth", "Ready"),
        # 予備動作(f7): 右肩を強く外転(ry=+28)＋右捻りで Quarter 視点でも頭部の外側に剣身を明瞭露出
        _pose(7, ready_bones, {
            "Pelvis": [4.0, 0.0, -28.0], "Spine": [2.0, -5.0, -30.0], "Head": [-4.0, 0.0, 40.0],
            "UpperArm_R": [-112.0, 28.0, -24.0], "Forearm_R": [-32.0, 0.0, -6.0], "Hand_R": [-18.0, -8.0, -14.0],
            "UpperArm_L": [-36.0, -14.0, 12.0], "Forearm_L": [-44.0, 0.0, 0.0],
        }, [-1.2, 1.8, -2.4], fl, fr, "ease_out", "Anticipation"),
        # 加速開始・中間ブレイクダウン1 (f9): 広い円弧で前上方から振り下ろし
        _pose(9, ready_bones, {
            "Pelvis": [9.0, 0.0, 4.0], "Spine": [12.0, 2.0, 6.0], "Head": [-10.0, 0.0, -8.0],
            "UpperArm_R": [-78.0, 12.0, 8.0], "Forearm_R": [-14.0, 0.0, 2.0], "Hand_R": [14.0, 4.0, 6.0],
            "UpperArm_L": [2.0, -14.0, -10.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.8, -3.2, -3.2], {"y": 39.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "Attack-Mid"),
        # 振り抜き・フォロースルー (f11): 鋭い加速頂点＋左外への広い振り抜き（骨盤から遠く離す）
        _pose(11, ready_bones, {
            "Pelvis": [12.0, 0.0, 32.0], "Spine": [15.0, 5.0, 34.0], "Head": [-14.0, 0.0, -46.0],
            "UpperArm_R": [-42.0, 4.0, 34.0], "Forearm_R": [-12.0, 0.0, 8.0], "Hand_R": [26.0, 14.0, 18.0],
            "UpperArm_L": [32.0, -18.0, -22.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.4, -5.6, -3.5], {"y": 37.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, fr, "linear", "Follow-through"),
        # 慣性オーバーシュート収束 (f13)
        _pose(13, ready_bones, {
            "Pelvis": [12.0, 0.0, 34.0], "Spine": [15.0, 5.0, 36.0], "Head": [-14.0, 0.0, -48.0],
            "UpperArm_R": [-38.0, 6.0, 36.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [24.0, 14.0, 18.0],
            "UpperArm_L": [34.0, -18.0, -24.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.6, -5.8, -3.5], {"y": 37.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, fr, "ease_out", "Settle"),
        # 残心ホールド (f17)
        _pose(17, ready_bones, {
            "Pelvis": [10.0, 0.0, 28.0], "Spine": [13.0, 4.0, 28.0], "Head": [-12.0, 0.0, -38.0],
            "UpperArm_R": [-36.0, 8.0, 32.0], "Forearm_R": [-18.0, 0.0, 6.0], "Hand_R": [20.0, 10.0, 14.0],
            "UpperArm_L": [24.0, -16.0, -18.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [1.8, -4.6, -3.1], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "smooth", "Zanshin"),
        _pose(24, ready_bones, {}, off, fl, fr, "smooth", "Recovery"),
    ]
    return interpolate_keypose_clip(24, kp, loop=False, peak=9, phase_lags={"Hand_R": 0.35, "Head": 0.4})


def build_sword_slash_02(ready_bones, off, fl, fr) -> dict:
    """5. Sword_Slash_02 (24f, loop=False): 左下→右上 逆袈裟斬り。
    予備動作の腕を前方外側に出して骨盤干渉0、f8→f11の鋭い切り上げ＋十分な前方CoM踏込(>=8.5vox)。
    """
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smooth", "Ready"),
        # 予備動作(f7): 左前外側へ深く溜め（UpperArm_R=-48, ry=+6, rz=+34 で骨盤前方を広くクリア）
        _pose(7, ready_bones, {
            "Pelvis": [10.0, 0.0, 30.0], "Spine": [12.0, 5.0, 34.0], "Head": [-10.0, 0.0, -44.0],
            "UpperArm_R": [-48.0, 6.0, 34.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [20.0, 16.0, 18.0],
            "UpperArm_L": [26.0, -18.0, -20.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [1.6, 1.4, -3.2], {"y": 43.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "ease_out", "Anticipation"),
        # 中間ブレイクダウン (f9): 正面下→中央を鋭く切り上げ
        _pose(9, ready_bones, {
            "Pelvis": [8.0, 0.0, 0.0], "Spine": [7.0, 0.0, -2.0], "Head": [-8.0, 0.0, 2.0],
            "UpperArm_R": [-78.0, 16.0, 6.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [6.0, 2.0, 2.0],
            "UpperArm_L": [-2.0, -16.0, -4.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [-0.2, -3.0, -3.0], {"y": 39.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "Attack-Mid"),
        # フォロースルー右上 (f11): 強い前方踏込＋右外転(ry=+28)で Quarter 頭部隠れ回避
        _pose(11, ready_bones, {
            "Pelvis": [5.0, 0.0, -30.0], "Spine": [2.0, -6.0, -34.0], "Head": [-5.0, 0.0, 44.0],
            "UpperArm_R": [-112.0, 28.0, -26.0], "Forearm_R": [-14.0, 0.0, -8.0], "Hand_R": [-16.0, -16.0, -14.0],
            "UpperArm_L": [-32.0, -16.0, 14.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [-1.8, -6.2, -2.2], {"y": 37.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "Follow-through"),
        # 慣性収束 (f13)
        _pose(13, ready_bones, {
            "Pelvis": [5.0, 0.0, -32.0], "Spine": [1.0, -6.0, -36.0], "Head": [-5.0, 0.0, 46.0],
            "UpperArm_R": [-116.0, 30.0, -28.0], "Forearm_R": [-16.0, 0.0, -8.0], "Hand_R": [-18.0, -16.0, -14.0],
            "UpperArm_L": [-34.0, -16.0, 16.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [-2.0, -6.4, -2.0], {"y": 37.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "ease_out", "Settle"),
        # 残心 (f17)
        _pose(17, ready_bones, {
            "Pelvis": [5.0, 0.0, -26.0], "Spine": [3.0, -4.0, -28.0], "Head": [-5.0, 0.0, 36.0],
            "UpperArm_R": [-106.0, 26.0, -22.0], "Forearm_R": [-20.0, 0.0, -6.0], "Hand_R": [-12.0, -12.0, -12.0],
            "UpperArm_L": [-28.0, -14.0, 12.0], "Forearm_L": [-42.0, 0.0, 0.0],
        }, [-1.2, -5.0, -2.1], {"y": 39.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smooth", "Zanshin"),
        _pose(24, ready_bones, {}, off, fl, fr, "smooth", "Recovery"),
    ]
    return interpolate_keypose_clip(24, kp, loop=False, peak=9, phase_lags={"Hand_R": 0.35, "Head": 0.4})


def build_sword_slash_03(ready_bones, off, fl, fr) -> dict:
    """6. Sword_Slash_03 (28f, loop=False): 重い縦振り下ろし（強攻撃）。
    頭上溜めを右外転(ry=+26)して Quarter 頭部隠れ回避、f11→f14の鋭い振り下ろし、床安全停止(min_weapon_y >= 16 vox)。
    """
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smooth", "Ready"),
        _pose(5, ready_bones, {
            "Pelvis": [0.0, 0.0, -18.0], "Spine": [-4.0, 0.0, -16.0], "Head": [2.0, 0.0, 22.0],
            "UpperArm_R": [-96.0, 4.0, -24.0], "Forearm_R": [-22.0, 0.0, 0.0], "Hand_R": [-8.0, -4.0, -6.0],
            "UpperArm_L": [-50.0, -14.0, 0.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [-0.6, 0.8, -1.6], fl, fr, "smooth", "Windup-Mid"),
        # 頭上最高点溜め(f10): ry=+26 で頭部右上外側に明確露出
        _pose(10, ready_bones, {
            "Pelvis": [-5.0, 0.0, -14.0], "Spine": [-12.0, -3.0, -16.0], "Head": [10.0, 0.0, 20.0],
            "UpperArm_R": [-140.0, -14.0, -18.0], "Forearm_R": [-18.0, 0.0, 0.0], "Hand_R": [-16.0, -4.0, -6.0],
            "UpperArm_L": [-72.0, -16.0, 4.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [-0.8, 2.2, -0.8], {"y": 43.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "ease_out", "Anticipation"),
        # 急加速振り下ろし中間 (f12)
        _pose(12, ready_bones, {
            "Pelvis": [6.0, 0.0, 4.0], "Spine": [8.0, 1.0, 6.0], "Head": [-8.0, 0.0, -8.0],
            "UpperArm_R": [-96.0, 16.0, 4.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [2.0, 2.0, 0.0],
            "UpperArm_L": [-6.0, -16.0, -8.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.2, -3.2, -2.8], {"y": 39.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "Attack-Mid"),
        # インパクト停止 (f14): 深い踏込＋床安全高さ (min_weapon_y >= 16 vox)
        _pose(14, ready_bones, {
            "Pelvis": [15.0, 0.0, 16.0], "Spine": [21.0, 2.0, 20.0], "Head": [-18.0, 0.0, -26.0],
            "UpperArm_R": [-46.0, 12.0, 14.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [14.0, 6.0, 2.0],
            "UpperArm_L": [34.0, -20.0, -20.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.6, -6.6, -4.0], {"y": 37.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}, "linear", "Attack-Impact"),
        # 重みオーバーシュート収束 (f16)
        _pose(16, ready_bones, {
            "Pelvis": [16.0, 0.0, 17.0], "Spine": [22.0, 2.0, 21.0], "Head": [-19.0, 0.0, -28.0],
            "UpperArm_R": [-44.0, 12.0, 15.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [15.0, 6.0, 2.0],
            "UpperArm_L": [36.0, -20.0, -22.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.7, -6.9, -4.2], {"y": 37.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}, "ease_out", "Settle"),
        # 残心 (f21)
        _pose(21, ready_bones, {
            "Pelvis": [13.0, 0.0, 14.0], "Spine": [18.0, 2.0, 16.0], "Head": [-16.0, 0.0, -22.0],
            "UpperArm_R": [-48.0, 14.0, 12.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [10.0, 4.0, 0.0],
            "UpperArm_L": [26.0, -18.0, -16.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.4, -5.6, -3.5], {"y": 38.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smooth", "Zanshin"),
        _pose(28, ready_bones, {}, off, fl, fr, "smooth", "Recovery"),
    ]
    return interpolate_keypose_clip(28, kp, loop=False, peak=12, phase_lags={"Hand_R": 0.35, "Head": 0.45})


def build_sword_combo(ready_bones, off, fl, fr) -> dict:
    """7. Sword_Combo (58f, loop=False): 3連撃コンボ（袈裟 → 逆袈裟 → 縦振り下ろし）。
    ポーズリセットなし、全関節 < 82 deg/f、Hit1 < Hit2 < Hit3 迫力上昇、自己衝突0・床貫通0。
    """
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smooth", "Ready"),
        # --- Hit 1: 右上→左下 袈裟 ---
        _pose(7, ready_bones, {
            "Pelvis": [4.0, 0.0, -26.0], "Spine": [2.0, -4.0, -28.0], "Head": [-4.0, 0.0, 38.0],
            "UpperArm_R": [-106.0, 28.0, -22.0], "Forearm_R": [-30.0, 0.0, -6.0], "Hand_R": [-14.0, -8.0, -12.0],
            "UpperArm_L": [-34.0, -14.0, 12.0], "Forearm_L": [-44.0, 0.0, 0.0],
        }, [-1.0, 1.5, -2.4], fl, fr, "ease_out", "H1-Antic"),
        _pose(9, ready_bones, {
            "Pelvis": [8.0, 0.0, 2.0], "Spine": [11.0, 1.0, 4.0], "Head": [-10.0, 0.0, -6.0],
            "UpperArm_R": [-78.0, 12.0, 6.0], "Forearm_R": [-14.0, 0.0, 2.0], "Hand_R": [10.0, 4.0, 6.0],
            "UpperArm_L": [0.0, -14.0, -8.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.6, -2.8, -3.0], {"y": 39.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "H1-Mid"),
        _pose(11, ready_bones, {
            "Pelvis": [11.0, 0.0, 28.0], "Spine": [14.0, 4.0, 30.0], "Head": [-12.0, 0.0, -40.0],
            "UpperArm_R": [-46.0, 6.0, 32.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [20.0, 12.0, 16.0],
            "UpperArm_L": [26.0, -18.0, -20.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.0, -4.6, -3.4], {"y": 38.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "H1-Impact"),
        # Hit 1 -> Hit 2 連続コイル (f14)
        _pose(14, ready_bones, {
            "Pelvis": [12.0, 0.0, 34.0], "Spine": [14.0, 5.0, 36.0], "Head": [-12.0, 0.0, -48.0],
            "UpperArm_R": [-44.0, 6.0, 36.0], "Forearm_R": [-16.0, 0.0, 10.0], "Hand_R": [20.0, 16.0, 18.0],
            "UpperArm_L": [30.0, -18.0, -22.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.2, -4.4, -3.5], {"y": 38.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "ease_out", "H2-Coil"),

        # --- Hit 2: 左下→右上 逆袈裟（勢い増大） ---
        _pose(16, ready_bones, {
            "Pelvis": [8.0, 0.0, 2.0], "Spine": [8.0, 0.0, 0.0], "Head": [-8.0, 0.0, -2.0],
            "UpperArm_R": [-78.0, 16.0, 6.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [6.0, 2.0, 2.0],
            "UpperArm_L": [-2.0, -16.0, -4.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.2, -4.8, -3.0], {"y": 38.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "H2-Mid"),
        _pose(18, ready_bones, {
            "Pelvis": [4.0, 0.0, -30.0], "Spine": [1.0, -6.0, -34.0], "Head": [-4.0, 0.0, 44.0],
            "UpperArm_R": [-114.0, 28.0, -26.0], "Forearm_R": [-14.0, 0.0, -8.0], "Hand_R": [-16.0, -16.0, -14.0],
            "UpperArm_L": [-32.0, -16.0, 14.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [-1.6, -5.6, -2.0], {"y": 38.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "H2-Impact"),
        _pose(21, ready_bones, {
            "Pelvis": [3.0, 0.0, -30.0], "Spine": [0.0, -6.0, -34.0], "Head": [-3.0, 0.0, 44.0],
            "UpperArm_R": [-118.0, 28.0, -26.0], "Forearm_R": [-16.0, 0.0, -8.0], "Hand_R": [-18.0, -14.0, -12.0],
            "UpperArm_L": [-34.0, -16.0, 16.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [-1.6, -5.4, -1.8], {"y": 38.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "ease_out", "H2-End"),

        # --- Hit 2 -> Hit 3 頭上振りかぶりへ連続上昇 ---
        _pose(26, ready_bones, {
            "Pelvis": [-2.0, 0.0, -20.0], "Spine": [-6.0, -4.0, -22.0], "Head": [4.0, 0.0, 28.0],
            "UpperArm_R": [-130.0, -10.0, -20.0], "Forearm_R": [-18.0, 0.0, -4.0], "Hand_R": [-14.0, -6.0, -6.0],
            "UpperArm_L": [-56.0, -16.0, 10.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [-1.2, -3.0, -1.2], {"y": 40.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "smooth", "H3-Lift"),
        _pose(31, ready_bones, {
            "Pelvis": [-6.0, 0.0, -14.0], "Spine": [-14.0, -3.0, -16.0], "Head": [12.0, 0.0, 20.0],
            "UpperArm_R": [-142.0, -14.0, -18.0], "Forearm_R": [-18.0, 0.0, 0.0], "Hand_R": [-18.0, -4.0, -6.0],
            "UpperArm_L": [-76.0, -16.0, 4.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [-0.8, -1.2, -0.6], {"y": 41.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "ease_out", "H3-Antic"),

        # --- Hit 3: 最速・最大迫力フィニッシャー（2フレーム分散でスパイクゼロ＋床安全） ---
        _pose(33, ready_bones, {
            "Pelvis": [6.0, 0.0, 4.0], "Spine": [8.0, 1.0, 6.0], "Head": [-8.0, 0.0, -8.0],
            "UpperArm_R": [-96.0, 16.0, 4.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [2.0, 2.0, 0.0],
            "UpperArm_L": [-6.0, -16.0, -8.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.2, -4.5, -2.8], {"y": 38.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "H3-Mid"),
        _pose(35, ready_bones, {
            "Pelvis": [16.0, 0.0, 16.0], "Spine": [22.0, 2.0, 20.0], "Head": [-18.0, 0.0, -26.0],
            "UpperArm_R": [-46.0, 12.0, 14.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [14.0, 6.0, 2.0],
            "UpperArm_L": [36.0, -20.0, -20.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.6, -7.4, -4.2], {"y": 36.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}, "linear", "H3-Impact"),
        _pose(37, ready_bones, {
            "Pelvis": [17.0, 0.0, 18.0], "Spine": [23.0, 2.0, 22.0], "Head": [-19.0, 0.0, -28.0],
            "UpperArm_R": [-44.0, 12.0, 15.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [15.0, 6.0, 2.0],
            "UpperArm_L": [38.0, -20.0, -22.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.7, -7.7, -4.3], {"y": 36.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}, "ease_out", "H3-Settle"),

        # 残心 (f46) -> Recovery (f58)
        _pose(46, ready_bones, {
            "Pelvis": [13.0, 0.0, 14.0], "Spine": [18.0, 2.0, 16.0], "Head": [-16.0, 0.0, -22.0],
            "UpperArm_R": [-48.0, 14.0, 12.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [10.0, 4.0, 0.0],
            "UpperArm_L": [26.0, -18.0, -16.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.4, -5.8, -3.5], {"y": 38.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smooth", "H3-Zanshin"),
        _pose(58, ready_bones, {}, off, fl, fr, "smooth", "Recovery"),
    ]
    return interpolate_keypose_clip(58, kp, loop=False, peak=33, phase_lags={"Hand_R": 0.35, "Head": 0.4})


def build_sword_thrust(ready_bones, off, fl, fr) -> dict:
    """8. Sword_Thrust (24f, loop=False): 直線的な踏み込み突き。
    右脇腹後方へ引き絞り(f6)、胸高水平 Z+ 一直線に鋭く突き出す(f9-f10)。腕外転で胴体干渉ゼロ。
    """
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smooth", "Ready"),
        _pose(6, ready_bones, {
            "Pelvis": [6.0, 0.0, -32.0], "Spine": [8.0, -2.0, -22.0], "Head": [-10.0, 0.0, 44.0],
            # ry=+16 外転で脇腹との干渉を完全回避
            "UpperArm_R": [34.0, 16.0, -8.0], "Forearm_R": [-108.0, 0.0, 0.0], "Hand_R": [56.0, 0.0, 0.0],
            "UpperArm_L": [-42.0, -14.0, 8.0], "Forearm_L": [-48.0, 0.0, 0.0],
        }, [-0.6, 2.5, -2.8], {"y": 43.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}, "ease_out", "Chamber"),
        _pose(8, ready_bones, {
            "Pelvis": [10.0, 0.0, -4.0], "Spine": [13.0, 0.0, 0.0], "Head": [-14.0, 0.0, 4.0],
            "UpperArm_R": [-28.0, 10.0, 2.0], "Forearm_R": [-56.0, 0.0, 0.0], "Hand_R": [66.0, 0.0, 0.0],
            "UpperArm_L": [0.0, -16.0, -8.0], "Forearm_L": [-42.0, 0.0, 0.0],
        }, [0.0, -3.5, -3.4], {"y": 39.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}, "linear", "Thrust-Mid"),
        _pose(10, ready_bones, {
            "Pelvis": [14.0, 0.0, 20.0], "Spine": [18.0, 2.0, 18.0], "Head": [-18.0, 0.0, -28.0],
            "UpperArm_R": [-82.0, 8.0, 8.0], "Forearm_R": [-8.0, 0.0, 0.0], "Hand_R": [78.0, 0.0, 0.0],
            "UpperArm_L": [38.0, -18.0, -18.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.4, -7.8, -3.8], {"y": 36.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -20.0}, "ease_out", "Thrust-Impact"),
        _pose(14, ready_bones, {
            "Pelvis": [12.0, 0.0, 18.0], "Spine": [16.0, 2.0, 16.0], "Head": [-16.0, 0.0, -24.0],
            "UpperArm_R": [-78.0, 10.0, 6.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [74.0, 0.0, 0.0],
            "UpperArm_L": [32.0, -18.0, -14.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.2, -6.8, -3.4], {"y": 37.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}, "smooth", "Thrust-Hold"),
        _pose(19, ready_bones, {
            "Pelvis": [8.0, 0.0, 0.0], "Spine": [10.0, 0.0, 8.0], "Head": [-12.0, 0.0, -8.0],
            "UpperArm_R": [-54.0, 14.0, 12.0], "Forearm_R": [-30.0, 0.0, 4.0], "Hand_R": [40.0, -4.0, -4.0],
            "UpperArm_L": [-8.0, -14.0, -10.0], "Forearm_L": [-44.0, 0.0, 0.0],
        }, [0.0, -3.0, -2.8], {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "smooth", "Retract"),
        _pose(24, ready_bones, {}, off, fl, fr, "smooth", "Recovery"),
    ]
    return interpolate_keypose_clip(24, kp, loop=False, peak=9, phase_lags={"Head": 0.35})


def build_sword_guard(ready_bones, off, fl, fr) -> dict:
    """9. Sword_Guard (24f, loop=False): 前方斜め防御構え。
    f2 で右前外方へ一度開いてから胸前斜め上へ立てることで頭部貫通を完全に防ぎつつ、
    Quarter / Front / Side-L の全視点で顔・胸の前の防御刀身を明瞭に表示。
    """
    guard_entry = {
        "Pelvis":     [8.0,   0.0, -12.0],
        "Spine":      [10.0,  0.0,  16.0],
        "Head":       [-12.0, 0.0,  -4.0],
        "UpperArm_R": [-64.0, 22.0,  16.0],
        "Forearm_R":  [-28.0,  0.0,  10.0],
        "Hand_R":     [-4.0,  10.0,  12.0],
        "UpperArm_L": [-46.0, -14.0, -16.0],
        "Forearm_L":  [-54.0,  0.0,  -4.0],
        "Hand_L":     [0.0,    0.0,   0.0],
    }
    guard_bones = {
        "Pelvis":     [10.0,  0.0, -10.0],
        "Spine":      [12.0,  0.0,  14.0],
        "Head":       [-14.0, 0.0,  -4.0],
        # 前方(-82)かつ外転(ry=+14)で頭部・胸から前方に大きく離し、刀身を左斜め上へ立てる
        "UpperArm_R": [-78.0, 16.0,  16.0],
        "Forearm_R":  [-12.0,  0.0,  10.0],
        "Hand_R":     [18.0,  18.0,  24.0],
        "UpperArm_L": [-56.0, -16.0, -18.0],
        "Forearm_L":  [-58.0,  0.0,  -8.0],
        "Hand_L":     [0.0,    0.0,   0.0],
    }
    guard_fl = {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}
    guard_fr = {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}
    guard_off = [0.0, -1.6, -4.2]

    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smooth", "Ready"),
        _pose(2, ready_bones, guard_entry, [0.0, -0.8, -3.4], {"y": 41.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 11.0}, guard_fr, "linear", "Guard-Raise"),
        _pose(5, ready_bones, guard_bones, guard_off, guard_fl, guard_fr, "ease_out", "Guard-Snap"),
        _pose(10, ready_bones, {
            **guard_bones,
            "Pelvis": [11.5, 0.0, -11.0], "Spine": [13.5, 0.0, 15.0],
            "UpperArm_R": [-76.0, 16.0, 17.0],
        }, [0.0, -1.2, -4.5], guard_fl, guard_fr, "smooth", "Guard-Brace"),
        _pose(16, ready_bones, guard_bones, guard_off, guard_fl, guard_fr, "smooth", "Guard-Hold"),
        _pose(20, ready_bones, guard_entry, [0.0, -0.8, -3.2], {"y": 41.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 11.0}, fr, "smooth", "Guard-Lower"),
        _pose(24, ready_bones, {}, off, fl, fr, "smooth", "Recovery"),
    ]
    return interpolate_keypose_clip(24, kp, loop=False, peak=5, phase_lags={"Head": 0.3})


def generate_round1(repo_root: Path, out_dir: Path, render: bool = True) -> dict:
    ref_mod = load_base_ref(repo_root)
    bones = get_swordsman_bones(ref_mod)
    meshes_vox, _ = build_swordsman_meshes_vox(ref_mod, STANDARD_SWORD_1H)
    foot_verts = {
        "Foot_L": meshes_vox["Foot_L"][0],
        "Foot_R": meshes_vox["Foot_R"][0],
    }

    ready_bones, off, fl, fr = get_ready_stance()

    sword_clips = {
        "Sword_Idle":     apply_subframe_safe_ground_lock(build_sword_idle(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.05),
        "Sword_Walk":     apply_subframe_safe_ground_lock(build_sword_walk(), ref_mod, bones, foot_verts, False, 0.05),
        "Sword_Dash":     apply_subframe_safe_ground_lock(build_sword_dash(), ref_mod, bones, foot_verts, True, 0.12),
        "Sword_Slash_01": apply_subframe_safe_ground_lock(build_sword_slash_01(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.14),
        "Sword_Slash_02": apply_subframe_safe_ground_lock(build_sword_slash_02(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.14),
        "Sword_Slash_03": apply_subframe_safe_ground_lock(build_sword_slash_03(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.14),
        "Sword_Combo":    apply_subframe_safe_ground_lock(build_sword_combo(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.14),
        "Sword_Thrust":   apply_subframe_safe_ground_lock(build_sword_thrust(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.32),
        "Sword_Guard":    apply_subframe_safe_ground_lock(build_sword_guard(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.10),
    }

    anim_cfg = load_base4_and_merge(
        repo_root,
        sword_clips,
        description="Stage 3 Round 1: Style_X base + Style_Z stance/lunge + Style_Y lateral lean, all 9 sword clips technical-clean.",
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "animations.json").write_text(json.dumps(anim_cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    glb_path = out_dir / "swordsman_round1.glb"
    export_swordsman_glb(ref_mod, glb_path, anim_cfg, STANDARD_SWORD_1H)

    node_tools = repo_root.parent / "tools_node"
    audit, _telem = audit_swordsman_glb(
        glb_path, repo_root, node_tools,
        out_audit_json=out_dir / "audit.json",
        out_telemetry_json=out_dir / "telemetry.json",
    )

    if render:
        render_preview_bundle(glb_path, out_dir / "telemetry.json", repo_root, out_dir / "previews", tag="Round 1")

    return audit


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="../repo")
    ap.add_argument("--out", default="round_01")
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()
    aud = generate_round1(Path(args.repo), Path(args.out), render=not args.no_render)
    print("GATES:", json.dumps(aud["gates"], indent=2))
    print("REPO_AUDIT:", aud["repo_audit_summary"])
    for fnd in aud["repo_audit_findings"]:
        if fnd["severity"] in ("error", "warning"):
            print(" ", fnd["severity"].upper(), fnd.get("clip"), fnd.get("metric"), fnd.get("bone_or_pair"), fnd.get("observed"))
    for cn, cm in aud["per_clip_metrics"].items():
        if cn in ("Idle", "Walk", "Dash", "Jump"): continue
        print(f"{cn:16s} peak={cm['peak_blade_tip_speed_m_s']:5.2f}m/s(@f{cm['peak_blade_tip_speed_frame']:2d}) "
              f"contrast={cm['blade_speed_contrast_ratio']:4.2f}x "
              f"min_wpn_y={cm['min_weapon_y_vox_subframe']:5.2f} low_foot={cm['lowest_foot_y_vox']:6.3f} "
              f"max_rot={cm['max_world_rot_deg_per_frame']:5.1f}({cm['fastest_bone']}) "
              f"com_z={cm['estimated_com_range_vox'][2]:5.2f}")
