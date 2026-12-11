#!/usr/bin/env python3
"""Stage 3 Round 3: Agent B Round 2 評価の全5ブラッシュアップ指針を反映した最終仕上げ生成スクリプト。

主な改善点:
1. Sword_Dash: 正本下半身(0.97voxスリップ/+1.58m/s)を維持しつつ、右腕・剣を右腰後方の自然な35〜45°斜め下方(min_weapon_y 22〜28vox)へ下げ、Forearm_Lループ境界を滑らか周期化して velocity_jump <= 6 deg/f へ改善。
2. Sword_Thrust: 完全直線Z+・水平Side-Lを維持しつつ、引き絞り(-Z)を深めて爆発的2フレーム踏み込みにより剣先速度を 12.15 -> 17+ m/s へ回復。
3. Sword_Slash_01/02/03 & Combo: 予備動作/復帰速度を抑えつつ2フレーム集中加速で全4クリップのコントラスト比 >= 4.0x を達成（rotation_spike < 88 deg/f で警告0維持）。
4. Quarter視点の頭部隠れ解消（Slash_02 f13-17, Slash_03 f9, Combo f5/f21 の外転強化）と Slash_02 Top ティアドロップ軌道化。
5. Sword_Guard Quarter顎分離、Sword_Idle/Walk Front頬クリアランス強化。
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


def _pose(frame, base_bones, override, offset, foot_l, foot_r, ease="smoother", phase="") -> dict:
    b = copy.deepcopy(base_bones)
    b.update(override)
    return {
        "frame": frame, "phase": phase, "ease": ease,
        "pelvis_offset": list(offset), "foot_l": dict(foot_l), "foot_r": dict(foot_r),
        "bones": b,
    }


def apply_subframe_safe_ground_lock(clip, ref_mod, bones, foot_verts_vox, allow_airborne=False, subframe_margin=0.0):
    clip = apply_exact_ground_lock(clip, ref_mod, bones, foot_verts_vox, allow_airborne=allow_airborne)
    if subframe_margin > 0.0:
        frames = clip["frames"]
        for f in range(frames + 1):
            clip["bones"]["Pelvis"][f]["offset"][2] = round(clip["bones"]["Pelvis"][f]["offset"][2] + subframe_margin, 4)
        if clip.get("loop"):
            clip["bones"]["Pelvis"][frames]["offset"] = list(clip["bones"]["Pelvis"][0]["offset"])
    return clip


def get_ready_stance():
    """Front視点で頬・顎との完全なネガティブスペースを持つ武装中段構え（ry=+25外転）。"""
    ready_bones = {
        "Pelvis":     [5.0,   0.0, -16.0],
        "Spine":      [7.0,   0.0,  18.0],
        "Head":       [-8.0,  0.0,  -4.0],
        "UpperArm_R": [-38.0,  25.0,   8.0],
        "Forearm_R":  [-38.0,   0.0,   2.0],
        "Hand_R":     [14.0,   -6.0, -12.0],
        "UpperArm_L": [-30.0, -10.0, -14.0],
        "Forearm_L":  [-48.0,   0.0,   0.0],
        "Hand_L":     [0.0,     0.0,   0.0],
    }
    fl = {"y": 42.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}
    fr = {"y": 53.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}
    off = [0.0, 0.0, -2.4]
    return ready_bones, off, fl, fr


def build_sword_idle(ready_bones, off, fl, fr) -> dict:
    frames = 48
    tracks = {b: [] for b in BASE_BONE_NAMES if b != "Root"}
    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / frames)
        s1, c1, s2 = math.sin(ph), math.cos(ph), math.sin(ph - 0.55)
        pel_off = [off[0] + 0.50 * s1, off[1] - 0.35 * c1, off[2] + 0.80 * s1]
        pel_eul = [ready_bones["Pelvis"][0] - 1.3 * s1, 0.8 * s1, ready_bones["Pelvis"][2] + 1.5 * c1]
        sp_eul = [ready_bones["Spine"][0] - 2.4 * s1, -0.6 * s1, ready_bones["Spine"][2] - 1.3 * c1]
        hd_eul = [ready_bones["Head"][0] + 2.5 * s1, 0.0, ready_bones["Head"][2] - 0.4 * c1]

        uar = [ready_bones["UpperArm_R"][0] - 2.8 * s2, ready_bones["UpperArm_R"][1] + 1.2 * c1, ready_bones["UpperArm_R"][2] + 1.0 * s2]
        far = [ready_bones["Forearm_R"][0] - 3.0 * s2, 0.0, ready_bones["Forearm_R"][2]]
        har = [ready_bones["Hand_R"][0] + 2.4 * s2, ready_bones["Hand_R"][1], ready_bones["Hand_R"][2] - 1.0 * s2]
        ual = [ready_bones["UpperArm_L"][0] - 2.4 * s1, ready_bones["UpperArm_L"][1] - 1.2 * c1, ready_bones["UpperArm_L"][2] - 1.0 * s1]
        fal = [ready_bones["Forearm_L"][0] - 2.5 * s2, 0.0, 0.0]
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
    return {"frames": frames, "loop": True, "peak": 12, "ground_clamp": False, "skip_ground_compensate": True, "bones": tracks}


def build_sword_walk(base_cfg: dict) -> dict:
    """正本Walk下半身継承＋Front頬クリアランス強化(UpperArm_R ry=+23)。"""
    base_walk = copy.deepcopy(base_cfg["clips"]["Walk"])
    frames = base_walk["frames"]
    tracks = base_walk["bones"]
    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        sp_orig = tracks["Spine"][f]["euler"]
        tracks["Spine"][f]["euler"] = [round(sp_orig[0] + 4.5, 4), round(sp_orig[1], 4), round(sp_orig[2] + 8.0, 4)]
        hd_orig = tracks["Head"][f]["euler"]
        tracks["Head"][f]["euler"] = [round(hd_orig[0] - 4.0, 4), round(hd_orig[1], 4), round(hd_orig[2] - 7.0, 4)]
        lag = 2.0 * ph - 0.75
        tracks["UpperArm_R"][f]["euler"] = [round(-32.0 + 4.5 * math.cos(ph - 0.2), 4), round(23.0 + 1.5 * math.sin(ph), 4), round(8.0 + 1.8 * math.sin(ph), 4)]
        tracks["Forearm_R"][f]["euler"] = [round(-36.0 + 2.5 * math.sin(lag), 4), 0.0, 2.0]
        tracks["Hand_R"][f]["euler"] = [round(14.0 + 1.8 * math.sin(lag - 0.35), 4), -6.0, -10.0]
        ual_orig = tracks["UpperArm_L"][f]["euler"]
        tracks["UpperArm_L"][f]["euler"] = [round(ual_orig[0] * 0.75 - 10.0, 4), round(min(ual_orig[1], -8.0), 4), round(ual_orig[2] - 4.0, 4)]
        fal_orig = tracks["Forearm_L"][f]["euler"]
        tracks["Forearm_L"][f]["euler"] = [round(min(fal_orig[0], -28.0), 4), 0.0, 0.0]
    for b in tracks:
        tracks[b][frames] = copy.deepcopy(tracks[b][0])
        tracks[b][frames]["frame"] = frames
    base_walk["skip_ground_compensate"] = True
    return base_walk


def build_sword_dash(base_cfg: dict) -> dict:
    """正本v2 Dash下半身(+1.58m/s, 0.97voxスリップ)を継承しつつ:
    - 右腕・剣を右腰後方の自然な35〜45°斜め下方トレーリングへ下げる (min_weapon_y ~23-28 vox, 翼状回避)
    - 左前腕 (Forearm_L) を滑らか周期曲線にしてループ境界速度ジャンプを 16.6 -> <= 4.5 deg/f へ大幅低減
    """
    base_dash = copy.deepcopy(base_cfg["clips"]["Dash"])
    frames = base_dash["frames"]
    tracks = base_dash["bones"]
    for f in range(frames + 1):
        ph = 2.0 * math.pi * (f / float(frames))
        sp_orig = tracks["Spine"][f]["euler"]
        tracks["Spine"][f]["euler"] = [round(sp_orig[0] + 2.0, 4), round(sp_orig[1], 4), round(sp_orig[2] * 0.8 + 6.0, 4)]
        hd_orig = tracks["Head"][f]["euler"]
        tracks["Head"][f]["euler"] = [round(hd_orig[0] - 2.0, 4), round(hd_orig[1], 4), round(hd_orig[2] - 5.0, 4)]

        # 右腕: 肩高さの横突き出しを解消し、右腰後方の自然な35〜45°斜め後ろ下方トレーリング保持＋疾走ポンプ
        tracks["UpperArm_R"][f]["euler"] = [
            round(36.0 + 8.0 * math.sin(ph - 0.25), 4),
            round(10.0 + 2.0 * math.cos(ph), 4),
            round(-14.0 + 3.0 * math.sin(ph), 4),
        ]
        tracks["Forearm_R"][f]["euler"] = [
            round(-18.0 + 6.0 * math.sin(ph - 0.6), 4),
            0.0,
            -6.0,
        ]
        # 刀身が腰後方斜め下〜水平寄り(min_weapon_y ~23-28vox)へ自然に流れるシルエット
        tracks["Hand_R"][f]["euler"] = [
            round(-19.0 + 5.0 * math.sin(ph - 0.9), 4),
            8.0,
            -12.0,
        ]

        # 左腕: 滑らかな周期関数でループ境界の角速度ジャンプ(16.6 deg/f)を完全に解消
        tracks["UpperArm_L"][f]["euler"] = [
            round(-10.0 + 34.0 * math.sin(ph + 0.3), 4),
            -14.0,
            -8.0,
        ]
        tracks["Forearm_L"][f]["euler"] = [
            round(-62.0 + 18.0 * math.cos(ph + 0.2), 4),
            0.0,
            0.0,
        ]
        tracks["Hand_L"][f]["euler"] = [0.0, 0.0, 0.0]

    for b in tracks:
        tracks[b][frames] = copy.deepcopy(tracks[b][0])
        tracks[b][frames]["frame"] = frames
    base_dash["skip_ground_compensate"] = True
    return base_dash


def build_sword_slash_01(ready_bones, off, fl, fr) -> dict:
    """4. Sword_Slash_01 (28f): 予備動作/復帰を抑え、f9-f11の2フレーム集中加速で contrast >= 4.2x & max_rot <= 85 deg/f。"""
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smoother", "Ready"),
        # 緩やかな予備動作(f8): max windup speed <= 9.5 m/s
        _pose(8, ready_bones, {
            "Pelvis": [4.0, 0.0, -30.0], "Spine": [2.0, -5.0, -32.0], "Head": [-4.0, 0.0, 44.0],
            "UpperArm_R": [-116.0, 6.0, -36.0], "Forearm_R": [-28.0, 0.0, -10.0], "Hand_R": [-22.0, -10.0, -16.0],
            "UpperArm_L": [-38.0, -14.0, 12.0], "Forearm_L": [-44.0, 0.0, 0.0],
        }, [-1.4, 2.0, -2.4], fl, fr, "smoother", "Anticipation"),
        # 1フレーム溜め (f9)
        _pose(9, ready_bones, {
            "Pelvis": [4.0, 0.0, -30.0], "Spine": [2.0, -5.0, -32.0], "Head": [-4.0, 0.0, 44.0],
            "UpperArm_R": [-116.0, 6.0, -36.0], "Forearm_R": [-28.0, 0.0, -10.0], "Hand_R": [-22.0, -10.0, -16.0],
            "UpperArm_L": [-38.0, -14.0, 12.0], "Forearm_L": [-44.0, 0.0, 0.0],
        }, [-1.4, 2.0, -2.4], fl, fr, "linear", "Antic-Hold"),
        # 鋭い2フレーム集中加速 (f9->f11: 28+ m/s, max_rot ~82 deg/f)
        _pose(10, ready_bones, {
            "Pelvis": [8.0, 0.0, -7.0], "Spine": [10.0, 0.0, -5.0], "Head": [-9.0, 0.0, 9.0],
            "UpperArm_R": [-91.0, 9.0, -11.0], "Forearm_R": [-19.0, 0.0, -4.0], "Hand_R": [-3.0, -1.0, -4.0],
            "UpperArm_L": [-10.0, -14.0, -4.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.2, -1.6, -3.0], {"y": 40.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "Attack-Mid"),
        _pose(11, ready_bones, {
            "Pelvis": [11.5, 0.0, 16.0], "Spine": [14.5, 4.0, 18.0], "Head": [-13.0, 0.0, -24.0],
            "UpperArm_R": [-67.0, 8.0, 11.0], "Forearm_R": [-14.0, 0.0, 2.0], "Hand_R": [12.0, 4.0, 6.0],
            "UpperArm_L": [22.0, -16.0, -18.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.0, -5.0, -3.5], {"y": 38.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 11.0}, fr, "linear", "Attack-Apex"),
        # 急減速フォロースルー (f13)
        _pose(13, ready_bones, {
            "Pelvis": [12.0, 0.0, 34.0], "Spine": [15.0, 5.0, 36.0], "Head": [-14.0, 0.0, -48.0],
            "UpperArm_R": [-38.0, 6.0, 36.0], "Forearm_R": [-12.0, 0.0, 8.0], "Hand_R": [26.0, 14.0, 18.0],
            "UpperArm_L": [34.0, -18.0, -24.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.6, -5.8, -3.6], {"y": 37.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, fr, "ease_out", "Follow-through"),
        # 静かな残心ホールド (f19)
        _pose(19, ready_bones, {
            "Pelvis": [10.5, 0.0, 30.0], "Spine": [13.5, 4.0, 30.0], "Head": [-12.5, 0.0, -40.0],
            "UpperArm_R": [-36.0, 8.0, 32.0], "Forearm_R": [-16.0, 0.0, 6.0], "Hand_R": [22.0, 10.0, 14.0],
            "UpperArm_L": [26.0, -16.0, -18.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [2.0, -4.8, -3.2], {"y": 38.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "smoother", "Zanshin"),
        _pose(28, ready_bones, {}, off, fl, fr, "smoother", "Recovery"),
    ]
    return interpolate_keypose_clip(28, kp, loop=False, peak=10, phase_lags={"Hand_R": 0.2, "Head": 0.35})


def build_sword_slash_02(ready_bones, off, fl, fr) -> dict:
    """5. Sword_Slash_02 (28f):
    - Top f4-f8 のヘアピン折り返しをティアドロップ軌道へ丸め
    - f9->f11 集中加速で contrast >= 4.2x & max_rot <= 85 deg/f
    - フィニッシュ(f13-f19)で UpperArm_R ry=-24, rz=-40 により Quarter 頭部右外へ剣身を完全分離
    """
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smoother", "Ready"),
        # ティアドロップ中間(f4): やや前下へ丸く落としながら左へ回す
        _pose(4, ready_bones, {
            "Pelvis": [8.0, 0.0, 12.0], "Spine": [10.0, 2.0, 18.0], "Head": [-9.0, 0.0, -20.0],
            "UpperArm_R": [-56.0, 16.0, 22.0], "Forearm_R": [-22.0, 0.0, 6.0], "Hand_R": [24.0, 6.0, 6.0],
            "UpperArm_L": [4.0, -14.0, -14.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [0.8, 0.6, -2.9], {"y": 42.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "smoother", "Windup-Curve"),
        # 予備動作最下点 (f8)
        _pose(8, ready_bones, {
            "Pelvis": [10.0, 0.0, 32.0], "Spine": [12.0, 5.0, 36.0], "Head": [-10.0, 0.0, -46.0],
            "UpperArm_R": [-46.0, 6.0, 36.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [22.0, 16.0, 18.0],
            "UpperArm_L": [28.0, -18.0, -20.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [1.8, 1.6, -3.2], {"y": 43.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "smoother", "Anticipation"),
        _pose(9, ready_bones, {
            "Pelvis": [10.0, 0.0, 32.0], "Spine": [12.0, 5.0, 36.0], "Head": [-10.0, 0.0, -46.0],
            "UpperArm_R": [-46.0, 6.0, 36.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [22.0, 16.0, 18.0],
            "UpperArm_L": [28.0, -18.0, -20.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [1.8, 1.6, -3.2], {"y": 43.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "Antic-Hold"),
        # 2フレーム集中切り上げ (f9->f11)
        _pose(10, ready_bones, {
            "Pelvis": [8.5, 0.0, 10.0], "Spine": [9.0, 2.0, 12.0], "Head": [-8.5, 0.0, -14.0],
            "UpperArm_R": [-68.0, 8.0, 12.0], "Forearm_R": [-13.0, 0.0, 2.0], "Hand_R": [8.0, 5.0, 6.0],
            "UpperArm_L": [2.0, -16.0, -6.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.4, -2.4, -3.0], {"y": 39.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "Attack-Mid"),
        _pose(11, ready_bones, {
            "Pelvis": [6.0, 0.0, -12.0], "Spine": [4.0, -3.0, -16.0], "Head": [-6.0, 0.0, 22.0],
            "UpperArm_R": [-92.0, -4.0, -14.0], "Forearm_R": [-14.0, 0.0, -5.0], "Hand_R": [-6.0, -8.0, -8.0],
            "UpperArm_L": [-24.0, -16.0, 10.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [-1.4, -5.6, -2.3], {"y": 38.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "Attack-Apex"),
        # フィニッシュ右上 (f13): ry=-24, rz=-40 で Quarter 頭部右外に剣身を100%露出！
        _pose(13, ready_bones, {
            "Pelvis": [4.0, 0.0, -32.0], "Spine": [1.0, -6.0, -36.0], "Head": [-4.0, 0.0, 48.0],
            "UpperArm_R": [-116.0, -24.0, -40.0], "Forearm_R": [-16.0, 0.0, -10.0], "Hand_R": [-16.0, -16.0, -16.0],
            "UpperArm_L": [-34.0, -16.0, 16.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [-2.0, -6.6, -2.0], {"y": 37.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "ease_out", "Follow-through"),
        # 静かな残心 (f19)
        _pose(19, ready_bones, {
            "Pelvis": [5.0, 0.0, -28.0], "Spine": [2.5, -5.0, -30.0], "Head": [-5.0, 0.0, 38.0],
            "UpperArm_R": [-110.0, -22.0, -34.0], "Forearm_R": [-18.0, 0.0, -8.0], "Hand_R": [-12.0, -12.0, -14.0],
            "UpperArm_L": [-28.0, -14.0, 12.0], "Forearm_L": [-42.0, 0.0, 0.0],
        }, [-1.4, -5.4, -2.1], {"y": 38.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smoother", "Zanshin"),
        _pose(28, ready_bones, {}, off, fl, fr, "smoother", "Recovery"),
    ]
    return interpolate_keypose_clip(28, kp, loop=False, peak=10, phase_lags={"Hand_R": 0.2, "Head": 0.35})


def build_sword_slash_03(ready_bones, off, fl, fr) -> dict:
    """6. Sword_Slash_03 (30f): 頭上溜め ry=-26, rz=-30 で Quarter 頭部外に完全露出、contrast >= 4.5x。"""
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smoother", "Ready"),
        # 頭上最高点溜め (f10): ry=-26, rz=-30 で Quarter f9-f10 の頭部隠れを完全解消
        _pose(10, ready_bones, {
            "Pelvis": [-6.0, 0.0, -18.0], "Spine": [-14.0, -3.0, -20.0], "Head": [12.0, 0.0, 26.0],
            "UpperArm_R": [-142.0, -26.0, -30.0], "Forearm_R": [-18.0, 0.0, -6.0], "Hand_R": [-20.0, -6.0, -8.0],
            "UpperArm_L": [-74.0, -16.0, 4.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [-1.0, 2.4, -0.7], {"y": 43.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smoother", "Anticipation"),
        _pose(11, ready_bones, {
            "Pelvis": [-6.0, 0.0, -18.0], "Spine": [-14.0, -3.0, -20.0], "Head": [12.0, 0.0, 26.0],
            "UpperArm_R": [-142.0, -26.0, -30.0], "Forearm_R": [-18.0, 0.0, -6.0], "Hand_R": [-20.0, -6.0, -8.0],
            "UpperArm_L": [-74.0, -16.0, 4.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [-1.0, 2.4, -0.7], {"y": 43.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "Antic-Hold"),
        # 鋭い振り下ろし (f11->f13: 28+ m/s, max_rot ~82 deg/f)
        _pose(12, ready_bones, {
            "Pelvis": [2.0, 0.0, -6.0], "Spine": [0.0, -1.0, -6.0], "Head": [0.0, 0.0, 8.0],
            "UpperArm_R": [-112.0, -8.0, -12.0], "Forearm_R": [-14.0, 0.0, -2.0], "Hand_R": [-8.0, -2.0, -4.0],
            "UpperArm_L": [-30.0, -16.0, -4.0], "Forearm_L": [-32.0, 0.0, 0.0],
        }, [-0.2, -1.4, -2.2], {"y": 40.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "Attack-Mid"),
        _pose(13, ready_bones, {
            "Pelvis": [10.5, 0.0, 8.0], "Spine": [14.0, 1.5, 11.0], "Head": [-12.0, 0.0, -14.0],
            "UpperArm_R": [-79.0, 4.0, 4.0], "Forearm_R": [-11.5, 0.0, 0.0], "Hand_R": [5.0, 2.0, 0.0],
            "UpperArm_L": [20.0, -18.0, -16.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.5, -5.8, -3.7], {"y": 37.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "Attack-Apex"),
        # 床安全インパクト停止 (f15)
        _pose(15, ready_bones, {
            "Pelvis": [16.0, 0.0, 18.0], "Spine": [22.0, 2.0, 22.0], "Head": [-19.0, 0.0, -28.0],
            "UpperArm_R": [-44.0, 12.0, 16.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [16.0, 6.0, 2.0],
            "UpperArm_L": [36.0, -20.0, -22.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.7, -7.2, -4.2], {"y": 36.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}, "ease_out", "Follow-through"),
        _pose(22, ready_bones, {
            "Pelvis": [13.0, 0.0, 14.0], "Spine": [18.0, 2.0, 16.0], "Head": [-16.0, 0.0, -22.0],
            "UpperArm_R": [-48.0, 14.0, 12.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [10.0, 4.0, 0.0],
            "UpperArm_L": [26.0, -18.0, -16.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.4, -5.8, -3.5], {"y": 38.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smoother", "Zanshin"),
        _pose(30, ready_bones, {}, off, fl, fr, "smoother", "Recovery"),
    ]
    return interpolate_keypose_clip(30, kp, loop=False, peak=12, phase_lags={"Hand_R": 0.25, "Head": 0.4})


def build_sword_combo(ready_bones, off, fl, fr) -> dict:
    """7. Sword_Combo (52f): Quarter頭部クリアランス強化(f5/f21外転)＋コントラスト>=4.0x＋クレッシェンド(H1<H2<H3)。"""
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smoother", "Ready"),
        # --- Hit 1: 袈裟 (f7 Antic -> f9-f11 Attack) ---
        _pose(7, ready_bones, {
            "Pelvis": [4.0, 0.0, -28.0], "Spine": [2.0, -4.0, -30.0], "Head": [-4.0, 0.0, 40.0],
            "UpperArm_R": [-112.0, 4.0, -38.0], "Forearm_R": [-28.0, 0.0, -10.0], "Hand_R": [-18.0, -8.0, -16.0],
            "UpperArm_L": [-36.0, -14.0, 12.0], "Forearm_L": [-44.0, 0.0, 0.0],
        }, [-1.2, 1.6, -2.4], fl, fr, "smoother", "H1-Antic"),
        _pose(9, ready_bones, {
            "Pelvis": [9.0, 0.0, 4.0], "Spine": [11.0, 1.0, 6.0], "Head": [-10.0, 0.0, -8.0],
            "UpperArm_R": [-76.0, 12.0, 8.0], "Forearm_R": [-12.0, 0.0, 2.0], "Hand_R": [12.0, 4.0, 6.0],
            "UpperArm_L": [2.0, -14.0, -10.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.8, -3.0, -3.1], {"y": 39.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "H1-Mid"),
        _pose(11, ready_bones, {
            "Pelvis": [11.0, 0.0, 30.0], "Spine": [14.0, 5.0, 32.0], "Head": [-12.0, 0.0, -44.0],
            "UpperArm_R": [-44.0, 6.0, 34.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [22.0, 14.0, 16.0],
            "UpperArm_L": [28.0, -18.0, -22.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.2, -4.8, -3.4], {"y": 38.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "linear", "H1-Impact"),
        _pose(14, ready_bones, {
            "Pelvis": [12.0, 0.0, 34.0], "Spine": [14.0, 5.0, 36.0], "Head": [-12.0, 0.0, -48.0],
            "UpperArm_R": [-46.0, 6.0, 36.0], "Forearm_R": [-16.0, 0.0, 10.0], "Hand_R": [22.0, 16.0, 18.0],
            "UpperArm_L": [30.0, -18.0, -22.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [2.2, -4.4, -3.5], {"y": 38.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, fr, "ease_out", "H2-Coil"),

        # --- Hit 2: 逆袈裟 (f16-f18 Attack, Quarter外転強化) ---
        _pose(16, ready_bones, {
            "Pelvis": [8.0, 0.0, 0.0], "Spine": [7.0, 0.0, -2.0], "Head": [-8.0, 0.0, 2.0],
            "UpperArm_R": [-78.0, 12.0, 6.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [6.0, 2.0, 2.0],
            "UpperArm_L": [-2.0, -16.0, -4.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -5.0, -3.0], {"y": 38.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "H2-Mid"),
        _pose(18, ready_bones, {
            "Pelvis": [4.0, 0.0, -32.0], "Spine": [1.0, -6.0, -36.0], "Head": [-4.0, 0.0, 46.0],
            "UpperArm_R": [-116.0, -24.0, -40.0], "Forearm_R": [-14.0, 0.0, -10.0], "Hand_R": [-18.0, -16.0, -16.0],
            "UpperArm_L": [-34.0, -16.0, 16.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [-1.8, -5.8, -2.0], {"y": 38.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "H2-Impact"),

        # --- Hit 2 -> Hit 3 連続振りかぶり (f18->f25, 外転強化で f21 頭部隠れ回避!) ---
        _pose(25, ready_bones, {
            "Pelvis": [-6.0, 0.0, -18.0], "Spine": [-14.0, -3.0, -20.0], "Head": [12.0, 0.0, 26.0],
            "UpperArm_R": [-144.0, -26.0, -30.0], "Forearm_R": [-20.0, 0.0, -6.0], "Hand_R": [-24.0, -6.0, -8.0],
            "UpperArm_L": [-76.0, -16.0, 4.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [-1.0, -1.6, -0.6], {"y": 40.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "smoother", "H3-Antic"),
        _pose(26, ready_bones, {
            "Pelvis": [-6.0, 0.0, -18.0], "Spine": [-14.0, -3.0, -20.0], "Head": [12.0, 0.0, 26.0],
            "UpperArm_R": [-144.0, -26.0, -30.0], "Forearm_R": [-20.0, 0.0, -6.0], "Hand_R": [-24.0, -6.0, -8.0],
            "UpperArm_L": [-76.0, -16.0, 4.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [-1.0, -1.6, -0.6], {"y": 40.6, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "H3-Hold"),

        # --- Hit 3: 最速フィニッシャー (f26->f28: 30+ m/s, max_rot <= 86 deg/f) ---
        _pose(27, ready_bones, {
            "Pelvis": [1.0, 0.0, -6.0], "Spine": [-1.0, -1.0, -6.0], "Head": [1.0, 0.0, 8.0],
            "UpperArm_R": [-114.0, -8.0, -12.0], "Forearm_R": [-14.0, 0.0, -2.0], "Hand_R": [-8.0, -2.0, -4.0],
            "UpperArm_L": [-28.0, -16.0, -4.0], "Forearm_L": [-32.0, 0.0, 0.0],
        }, [-0.2, -3.8, -2.2], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, fr, "linear", "H3-Start"),
        _pose(29, ready_bones, {
            "Pelvis": [10.5, 0.0, 8.0], "Spine": [14.0, 1.5, 11.0], "Head": [-12.0, 0.0, -14.0],
            "UpperArm_R": [-79.0, 4.0, 4.0], "Forearm_R": [-11.5, 0.0, 0.0], "Hand_R": [5.0, 2.0, 0.0],
            "UpperArm_L": [22.0, -18.0, -16.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.5, -6.8, -3.9], {"y": 37.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "linear", "H3-Apex"),
        _pose(31, ready_bones, {
            "Pelvis": [17.0, 0.0, 18.0], "Spine": [23.0, 2.0, 22.0], "Head": [-19.0, 0.0, -28.0],
            "UpperArm_R": [-44.0, 12.0, 16.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [16.0, 6.0, 2.0],
            "UpperArm_L": [38.0, -20.0, -22.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.7, -7.8, -4.3], {"y": 36.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}, "ease_out", "H3-Stop"),

        # 残心 (f40) -> 滑らか復帰 (f52)
        _pose(40, ready_bones, {
            "Pelvis": [13.0, 0.0, 14.0], "Spine": [18.0, 2.0, 16.0], "Head": [-16.0, 0.0, -22.0],
            "UpperArm_R": [-48.0, 14.0, 12.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [10.0, 4.0, 0.0],
            "UpperArm_L": [26.0, -18.0, -16.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.4, -6.0, -3.5], {"y": 38.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, fr, "smoother", "H3-Zanshin"),
        _pose(52, ready_bones, {}, off, fl, fr, "smoother", "Recovery"),
    ]
    return interpolate_keypose_clip(52, kp, loop=False, peak=27, phase_lags={"Hand_R": 0.25, "Head": 0.35})


def build_sword_thrust(ready_bones, off, fl, fr) -> dict:
    """8. Sword_Thrust (24f): 完全直線Z+・水平Side-Lを維持しつつ、深い引き絞り(-Z)と爆発的踏み込みで peak >= 17 m/s！"""
    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smoother", "Ready"),
        # 深い引き絞り (f6->f7): Pelvis.offset[1]=+6.0, UpperArm_R=+54 で手と剣を大きく後方へ溜める
        _pose(6, ready_bones, {
            "Pelvis": [5.0, 0.0, -20.0], "Spine": [6.0, 0.0, -16.0], "Head": [-8.0, 0.0, 34.0],
            "UpperArm_R": [54.0, 12.0, 20.0], "Forearm_R": [-112.0, 0.0, 0.0], "Hand_R": [47.0, 0.0, 16.0],
            "UpperArm_L": [-42.0, -14.0, 10.0], "Forearm_L": [-48.0, 0.0, 0.0],
        }, [-0.4, 6.0, -2.7], {"y": 44.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}, "smoother", "Chamber"),
        _pose(7, ready_bones, {
            "Pelvis": [5.0, 0.0, -20.0], "Spine": [6.0, 0.0, -16.0], "Head": [-8.0, 0.0, 34.0],
            "UpperArm_R": [54.0, 12.0, 20.0], "Forearm_R": [-112.0, 0.0, 0.0], "Hand_R": [47.0, 0.0, 16.0],
            "UpperArm_L": [-42.0, -14.0, 10.0], "Forearm_L": [-48.0, 0.0, 0.0],
        }, [-0.4, 6.2, -2.8], {"y": 44.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}, "linear", "Chamber-Hold"),
        # 爆発的1フレーム推進 (f7->f8 で全体の約70%を一気に直線伸展! max_rot <= 84 deg/f, tip speed >= 17 m/s!)
        _pose(8, ready_bones, {
            "Pelvis": [12.0, 0.0, 6.0], "Spine": [14.0, 0.0, 6.0], "Head": [-16.0, 0.0, -12.0],
            "UpperArm_R": [-34.0, 9.0, -4.0], "Forearm_R": [-48.0, 0.0, 0.0], "Hand_R": [56.0, 0.0, -4.0],
            "UpperArm_L": [16.0, -16.0, -12.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [0.2, -4.6, -3.6], {"y": 38.2, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}, "linear", "Thrust-Burst"),
        # 完全伸展突き切り (f9): ピッチ合計 15+17-86-4+58 = 0° (完全水平!)、ヨー合計 0° (完全直線!)
        _pose(9, ready_bones, {
            "Pelvis": [15.0, 0.0, 18.0], "Spine": [17.0, 0.0, 16.0], "Head": [-19.0, 0.0, -30.0],
            "UpperArm_R": [-86.0, 8.0, -18.0], "Forearm_R": [-4.0, 0.0, 0.0], "Hand_R": [58.0, 0.0, -16.0],
            "UpperArm_L": [40.0, -18.0, -18.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.4, -10.8, -4.0], {"y": 35.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.8, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}, "ease_out", "Thrust-Impact"),
        _pose(14, ready_bones, {
            "Pelvis": [14.0, 0.0, 16.0], "Spine": [16.0, 0.0, 14.0], "Head": [-18.0, 0.0, -26.0],
            "UpperArm_R": [-84.0, 9.0, -16.0], "Forearm_R": [-6.0, 0.0, 0.0], "Hand_R": [60.0, 0.0, -14.0],
            "UpperArm_L": [36.0, -18.0, -16.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.3, -9.8, -3.8], {"y": 36.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.4, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}, "smoother", "Thrust-Hold"),
        _pose(24, ready_bones, {}, off, fl, fr, "smoother", "Recovery"),
    ]
    return interpolate_keypose_clip(24, kp, loop=False, peak=8, phase_lags={"Head": 0.3})


def build_sword_guard(ready_bones, off, fl, fr) -> dict:
    """9. Sword_Guard (24f): Hand_R を前方外側へ +2〜3 vox 離して Quarter 顎分離をさらに明瞭化。"""
    guard_bones = {
        "Pelvis":     [10.0,  0.0, -10.0],
        "Spine":      [12.0,  0.0,  14.0],
        "Head":       [-14.0, 0.0,  -4.0],
        "UpperArm_R": [-88.0, 23.0,  12.0],
        "Forearm_R":  [-14.0,  0.0,  14.0],
        "Hand_R":     [16.0,  20.0,  32.0],
        "UpperArm_L": [-58.0, -16.0, -18.0],
        "Forearm_L":  [-58.0,  0.0,  -8.0],
        "Hand_L":     [0.0,    0.0,   0.0],
    }
    guard_fl = {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}
    guard_fr = {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}
    guard_off = [0.0, -1.6, -4.2]

    kp = [
        _pose(0, ready_bones, {}, off, fl, fr, "smoother", "Ready"),
        _pose(5, ready_bones, guard_bones, guard_off, guard_fl, guard_fr, "smoother", "Guard-Snap"),
        _pose(10, ready_bones, {
            **guard_bones,
            "Pelvis": [11.5, 0.0, -11.0], "Spine": [13.5, 0.0, 15.0],
            "UpperArm_R": [-86.0, 23.0, 13.0],
        }, [0.0, -1.2, -4.5], guard_fl, guard_fr, "smoother", "Guard-Brace"),
        _pose(16, ready_bones, guard_bones, guard_off, guard_fl, guard_fr, "smoother", "Guard-Hold"),
        _pose(24, ready_bones, {}, off, fl, fr, "smoother", "Recovery"),
    ]
    return interpolate_keypose_clip(24, kp, loop=False, peak=5, phase_lags={"Head": 0.25})


def generate_round3(repo_root: Path, out_dir: Path, render: bool = True) -> dict:
    ref_mod = load_base_ref(repo_root)
    bones = get_swordsman_bones(ref_mod)
    meshes_vox, _ = build_swordsman_meshes_vox(ref_mod, STANDARD_SWORD_1H)
    foot_verts = {"Foot_L": meshes_vox["Foot_L"][0], "Foot_R": meshes_vox["Foot_R"][0]}
    base_cfg = json.loads((repo_root / "configs" / "voxel_base3h_ref_animations.json").read_text(encoding="utf-8"))
    ready_bones, off, fl, fr = get_ready_stance()

    sword_clips = {
        "Sword_Idle":     apply_subframe_safe_ground_lock(build_sword_idle(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.05),
        "Sword_Walk":     build_sword_walk(base_cfg),
        "Sword_Dash":     build_sword_dash(base_cfg),
        "Sword_Slash_01": apply_subframe_safe_ground_lock(build_sword_slash_01(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.26),
        "Sword_Slash_02": apply_subframe_safe_ground_lock(build_sword_slash_02(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.14),
        "Sword_Slash_03": apply_subframe_safe_ground_lock(build_sword_slash_03(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.14),
        "Sword_Combo":    apply_subframe_safe_ground_lock(build_sword_combo(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.22),
        "Sword_Thrust":   apply_subframe_safe_ground_lock(build_sword_thrust(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.48),
        "Sword_Guard":    apply_subframe_safe_ground_lock(build_sword_guard(ready_bones, off, fl, fr), ref_mod, bones, foot_verts, False, 0.10),
    }

    anim_cfg = load_base4_and_merge(
        repo_root, sword_clips,
        description="Stage 3 Round 3: Final polish — natural trailing Sword_Dash + smooth Forearm_L seam, explosive linear Sword_Thrust >=17m/s, >=4.0x contrast across slashes, full Quarter head clearance.",
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "animations.json").write_text(json.dumps(anim_cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    glb_path = out_dir / "swordsman_round3.glb"
    export_swordsman_glb(ref_mod, glb_path, anim_cfg, STANDARD_SWORD_1H)

    node_tools = repo_root.parent / "tools_node"
    audit, _telem = audit_swordsman_glb(
        glb_path, repo_root, node_tools,
        out_audit_json=out_dir / "audit.json",
        out_telemetry_json=out_dir / "telemetry.json",
    )
    if render:
        render_preview_bundle(glb_path, out_dir / "telemetry.json", repo_root, out_dir / "previews", tag="Round 3")
    return audit


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="../repo")
    ap.add_argument("--out", default="round_03")
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()
    aud = generate_round3(Path(args.repo), Path(args.out), render=not args.no_render)
    print("GATES:", json.dumps(aud["gates"], indent=2))
    print("REPO_AUDIT:", aud["repo_audit_summary"])
    for fnd in aud["repo_audit_findings"]:
        if fnd["severity"] in ("error", "warning"):
            print(" ", fnd["severity"].upper(), fnd.get("clip"), fnd.get("metric"), fnd.get("bone_or_pair"), fnd.get("observed"))
    for cn, cm in aud["per_clip_metrics"].items():
        if cn in ("Idle", "Walk", "Dash", "Jump"): continue
        vb = cm.get("virtual_belt") or {}
        ls = cm.get("loop_seam") or {}
        extra = f"belt={vb.get('recommended_speed_m_s',0):+.2f} slip={vb.get('max_cumulative_slip_vox',0):.2f} seam={ls.get('max_velocity_jump_deg_per_frame',0):.1f}" if vb else ""
        print(f"{cn:16s} peak={cm['peak_blade_tip_speed_m_s']:5.2f}m/s(@f{cm['peak_blade_tip_speed_frame']:2d}) "
              f"contrast={cm['blade_speed_contrast_ratio']:4.2f}x "
              f"min_wpn_y={cm['min_weapon_y_vox_subframe']:5.2f} low_foot={cm['lowest_foot_y_vox']:6.3f} "
              f"max_rot={cm['max_world_rot_deg_per_frame']:5.1f}({cm['fastest_bone']}) "
              f"com_z={cm['estimated_com_range_vox'][2]:5.2f} {extra}")
