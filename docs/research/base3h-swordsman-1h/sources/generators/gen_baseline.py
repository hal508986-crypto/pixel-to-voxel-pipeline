#!/usr/bin/env python3
"""Stage 1: 片手剣士 Baseline（初版・全必須9クリップ）ジェネレーター。

独立評価を受ける前の初版（Baseline）を生成する。
- 基本4クリップ（Idle/Walk/Dash/Jump）は正本から完全継承
- 必須9クリップ（Sword_Idle, Sword_Walk, Sword_Dash, Sword_Slash_01/02/03, Sword_Combo, Sword_Thrust, Sword_Guard）
  を標準的な素直な設計（均一寄りイージング・控えめな体幹連動・単純連結寄りのコンボ）で初版制作する。
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np

GEN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(GEN_DIR))

from motion_ik_core import (
    ANKLE_FLAT_Z,
    apply_exact_ground_lock,
    interpolate_keypose_clip,
    load_base4_and_merge,
)
from swordsman_audit import audit_swordsman_glb
from swordsman_render import render_preview_bundle
from swordsman_rig import build_swordsman_meshes_vox, export_swordsman_glb, get_swordsman_bones, load_base_ref
from weapon_sword_1h import STANDARD_SWORD_1H


# 標準構えベースポーズ（Baseline：やや素直・保守的な右斜め構え）
BASE_READY_BONES = {
    "Pelvis":     [2.0,  0.0,  -8.0],
    "Spine":      [4.0,  0.0,  10.0],
    "Head":       [-4.0, 0.0,  -2.0],
    "UpperArm_R": [-28.0, -14.0, 12.0],
    "Forearm_R":  [-32.0, 0.0,   0.0],
    "Hand_R":     [10.0,  0.0,  -8.0],
    "UpperArm_L": [-16.0, 16.0, -8.0],
    "Forearm_L":  [-28.0, 0.0,   0.0],
    "Hand_L":     [0.0,   0.0,   0.0],
}
BASE_READY_FOOT_L = {"y": 44.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}
BASE_READY_FOOT_R = {"y": 51.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -10.0}
BASE_READY_OFFSET = [0.0, 0.0, -1.2]


def _make_pose(frame: int, bones_override: dict, offset=None, foot_l=None, foot_r=None, ease="smooth") -> dict:
    b = copy.deepcopy(BASE_READY_BONES)
    b.update(bones_override)
    return {
        "frame": frame,
        "ease": ease,
        "pelvis_offset": list(offset) if offset is not None else list(BASE_READY_OFFSET),
        "foot_l": dict(foot_l) if foot_l is not None else dict(BASE_READY_FOOT_L),
        "foot_r": dict(foot_r) if foot_r is not None else dict(BASE_READY_FOOT_R),
        "bones": b,
    }


def build_baseline_clips(repo_root: Path) -> dict:
    base_cfg = json.loads((repo_root / "configs" / "voxel_base3h_ref_animations.json").read_text(encoding="utf-8"))
    clips = {}

    # 1. Sword_Idle (48f, loop)
    clips["Sword_Idle"] = interpolate_keypose_clip(
        48,
        [
            _make_pose(0,  {}, offset=[0.0, 0.0, -1.2]),
            _make_pose(24, {
                "Spine": [5.5, 0.0, 10.0],
                "Head": [-5.0, 0.0, -2.0],
                "UpperArm_R": [-31.0, -14.0, 12.0],
                "Forearm_R": [-35.0, 0.0, 0.0],
                "UpperArm_L": [-19.0, 16.0, -8.0],
            }, offset=[0.0, 0.0, -1.9]),
            _make_pose(48, {}, offset=[0.0, 0.0, -1.2]),
        ],
        loop=True, peak=24,
    )

    # 2. Sword_Walk (24f, loop) — 正本 Walk の下半身を継承し上半身を武装化
    walk_c = copy.deepcopy(base_cfg["clips"]["Walk"])
    for f in range(25):
        ph = 2.0 * math.pi * f / 24.0
        s = math.sin(ph)
        c = math.cos(ph)
        walk_c["bones"]["Spine"][f]["euler"] = [round(6.0 + 1.5 * abs(s), 4), round(1.5 * s, 4), round(6.0 + 4.0 * c, 4)]
        walk_c["bones"]["Head"][f]["euler"] = [round(-5.0 - 1.0 * abs(s), 4), 0.0, round(-4.0 - 2.0 * c, 4)]
        walk_c["bones"]["UpperArm_R"][f]["euler"] = [round(-22.0 + 8.0 * c, 4), -16.0, 8.0]
        walk_c["bones"]["Forearm_R"][f]["euler"] = [round(-34.0 + 4.0 * c, 4), 0.0, 0.0]
        walk_c["bones"]["Hand_R"][f] = {"frame": f, "euler": [10.0, 0.0, -6.0]}
        walk_c["bones"]["UpperArm_L"][f]["euler"] = [round(-10.0 - 18.0 * c, 4), 16.0, -4.0]
        walk_c["bones"]["Forearm_L"][f]["euler"] = [round(-24.0 - 8.0 * c, 4), 0.0, 0.0]
    clips["Sword_Walk"] = walk_c

    # 3. Sword_Dash (16f, loop) — 正本 Dash の下半身を継承し上半身を武装化
    dash_c = copy.deepcopy(base_cfg["clips"]["Dash"])
    for f in range(17):
        ph = 2.0 * math.pi * f / 16.0
        c = math.cos(ph)
        dash_c["bones"]["UpperArm_R"][f]["euler"] = [round(18.0 + 6.0 * c, 4), 10.0, -18.0]
        dash_c["bones"]["Forearm_R"][f]["euler"] = [round(-22.0 + 4.0 * c, 4), 0.0, 0.0]
        dash_c["bones"]["Hand_R"][f] = {"frame": f, "euler": [28.0, 0.0, -10.0]}
        dash_c["bones"]["UpperArm_L"][f]["euler"] = [round(-24.0 - 26.0 * c, 4), 16.0, -6.0]
        dash_c["bones"]["Forearm_L"][f]["euler"] = [round(-56.0 - 10.0 * c, 4), 0.0, 0.0]
    clips["Sword_Dash"] = dash_c

    # 4. Sword_Slash_01 (24f, one-shot) — 基本袈裟斬り（Baseline: やや控えめな予備と均一補間）
    clips["Sword_Slash_01"] = interpolate_keypose_clip(
        24,
        [
            _make_pose(0,  {}),
            _make_pose(7,  {
                "Pelvis": [4.0, 0.0, -20.0],
                "Spine":  [2.0, -4.0, -24.0],
                "Head":   [-4.0, 0.0, 28.0],
                "UpperArm_R": [-96.0, 12.0, -18.0],
                "Forearm_R":  [-32.0, 0.0, 0.0],
                "Hand_R":     [-18.0, 0.0, -12.0],
                "UpperArm_L": [-28.0, 14.0, 10.0],
                "Forearm_L":  [-36.0, 0.0, 0.0],
            }, offset=[0.0, 1.5, -1.6], ease="smooth"),
            _make_pose(13, {
                "Pelvis": [8.0, 0.0, 24.0],
                "Spine":  [12.0, 4.0, 28.0],
                "Head":   [-10.0, 0.0, -34.0],
                "UpperArm_R": [-18.0, -24.0, 44.0],
                "Forearm_R":  [-14.0, 0.0, 12.0],
                "Hand_R":     [34.0, 10.0, 18.0],
                "UpperArm_L": [24.0, 16.0, -18.0],
                "Forearm_L":  [-28.0, 0.0, 0.0],
            }, offset=[0.0, -3.5, -2.5],
               foot_l={"y": 41.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0},
               foot_r={"y": 51.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -10.0}, ease="smooth"),
            _make_pose(17, {
                "Pelvis": [6.0, 0.0, 20.0],
                "Spine":  [10.0, 3.0, 22.0],
                "Head":   [-8.0, 0.0, -28.0],
                "UpperArm_R": [-14.0, -22.0, 40.0],
                "Forearm_R":  [-16.0, 0.0, 10.0],
                "Hand_R":     [30.0, 8.0, 15.0],
                "UpperArm_L": [18.0, 16.0, -14.0],
                "Forearm_L":  [-28.0, 0.0, 0.0],
            }, offset=[0.0, -2.5, -2.0],
               foot_l={"y": 42.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, ease="smooth"),
            _make_pose(24, {}, ease="smooth"),
        ],
        loop=False, peak=13,
    )

    # 5. Sword_Slash_02 (24f, one-shot) — 返し斬り（左下→右上）
    clips["Sword_Slash_02"] = interpolate_keypose_clip(
        24,
        [
            _make_pose(0,  {}),
            _make_pose(7,  {
                "Pelvis": [6.0, 0.0, 24.0],
                "Spine":  [10.0, 4.0, 28.0],
                "Head":   [-8.0, 0.0, -32.0],
                "UpperArm_R": [-14.0, -24.0, 44.0],
                "Forearm_R":  [-22.0, 0.0, 12.0],
                "Hand_R":     [26.0, 12.0, 20.0],
                "UpperArm_L": [18.0, 16.0, -16.0],
                "Forearm_L":  [-30.0, 0.0, 0.0],
            }, offset=[0.0, -1.0, -2.2], ease="smooth"),
            _make_pose(13, {
                "Pelvis": [4.0, 0.0, -24.0],
                "Spine":  [2.0, -5.0, -28.0],
                "Head":   [-4.0, 0.0, 34.0],
                "UpperArm_R": [-92.0, 18.0, -24.0],
                "Forearm_R":  [-16.0, 0.0, -10.0],
                "Hand_R":     [-14.0, -14.0, -18.0],
                "UpperArm_L": [-24.0, 16.0, 14.0],
                "Forearm_L":  [-34.0, 0.0, 0.0],
            }, offset=[0.0, -3.0, -1.5],
               foot_l={"y": 42.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, ease="smooth"),
            _make_pose(17, {
                "Pelvis": [3.0, 0.0, -20.0],
                "Spine":  [2.0, -3.0, -22.0],
                "Head":   [-4.0, 0.0, 26.0],
                "UpperArm_R": [-84.0, 14.0, -18.0],
                "Forearm_R":  [-20.0, 0.0, -8.0],
                "Hand_R":     [-10.0, -10.0, -14.0],
            }, offset=[0.0, -2.0, -1.4], ease="smooth"),
            _make_pose(24, {}, ease="smooth"),
        ],
        loop=False, peak=13,
    )

    # 6. Sword_Slash_03 (30f, one-shot) — 振り下ろし（頭上→地面寸前）
    clips["Sword_Slash_03"] = interpolate_keypose_clip(
        30,
        [
            _make_pose(0,  {}),
            _make_pose(10, {
                "Pelvis": [-4.0, 0.0, -10.0],
                "Spine":  [-10.0, 0.0, -12.0],
                "Head":   [8.0, 0.0, 12.0],
                "UpperArm_R": [-135.0, -10.0, 8.0],
                "Forearm_R":  [-26.0, 0.0, 0.0],
                "Hand_R":     [-24.0, 0.0, 0.0],
                "UpperArm_L": [-60.0, 18.0, 0.0],
                "Forearm_L":  [-30.0, 0.0, 0.0],
            }, offset=[0.0, 1.5, -0.4], ease="smooth"),
            _make_pose(17, {
                "Pelvis": [14.0, 0.0, 12.0],
                "Spine":  [20.0, 0.0, 14.0],
                "Head":   [-18.0, 0.0, -16.0],
                "UpperArm_R": [-22.0, -18.0, 14.0],
                "Forearm_R":  [-10.0, 0.0, 0.0],
                "Hand_R":     [36.0, 0.0, 0.0],
                "UpperArm_L": [26.0, 16.0, -12.0],
                "Forearm_L":  [-34.0, 0.0, 0.0],
            }, offset=[0.0, -4.5, -3.5],
               foot_l={"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0},
               foot_r={"y": 52.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -8.0}, ease="smooth"),
            _make_pose(22, {
                "Pelvis": [12.0, 0.0, 10.0],
                "Spine":  [16.0, 0.0, 12.0],
                "Head":   [-14.0, 0.0, -14.0],
                "UpperArm_R": [-24.0, -18.0, 12.0],
                "Forearm_R":  [-14.0, 0.0, 0.0],
                "Hand_R":     [30.0, 0.0, 0.0],
            }, offset=[0.0, -3.5, -3.0],
               foot_l={"y": 41.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, ease="smooth"),
            _make_pose(30, {}, ease="smooth"),
        ],
        loop=False, peak=17,
    )

    # 7. Sword_Combo (58f, one-shot) — 3連撃（Baseline: やや中間戻りが残る初版連結）
    clips["Sword_Combo"] = interpolate_keypose_clip(
        58,
        [
            _make_pose(0,  {}),
            # 1撃目: 袈裟
            _make_pose(7,  {
                "Pelvis": [4.0, 0.0, -20.0], "Spine": [2.0, -4.0, -24.0], "Head": [-4.0, 0.0, 28.0],
                "UpperArm_R": [-96.0, 12.0, -18.0], "Forearm_R": [-32.0, 0.0, 0.0], "Hand_R": [-18.0, 0.0, -12.0],
            }, offset=[0.0, 1.5, -1.6]),
            _make_pose(13, {
                "Pelvis": [8.0, 0.0, 24.0], "Spine": [12.0, 4.0, 28.0], "Head": [-10.0, 0.0, -34.0],
                "UpperArm_R": [-18.0, -24.0, 44.0], "Forearm_R": [-14.0, 0.0, 12.0], "Hand_R": [34.0, 10.0, 18.0],
                "UpperArm_L": [24.0, 16.0, -18.0],
            }, offset=[0.0, -3.0, -2.4], foot_l={"y": 41.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}),
            # 2撃目: 返し斬り
            _make_pose(20, {
                "Pelvis": [5.0, 0.0, 18.0], "Spine": [8.0, 2.0, 20.0], "Head": [-6.0, 0.0, -24.0],
                "UpperArm_R": [-16.0, -22.0, 40.0], "Forearm_R": [-22.0, 0.0, 10.0], "Hand_R": [26.0, 10.0, 18.0],
            }, offset=[0.0, -2.0, -2.0], foot_l={"y": 42.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}),
            _make_pose(27, {
                "Pelvis": [4.0, 0.0, -24.0], "Spine": [2.0, -5.0, -28.0], "Head": [-4.0, 0.0, 34.0],
                "UpperArm_R": [-92.0, 18.0, -24.0], "Forearm_R": [-16.0, 0.0, -10.0], "Hand_R": [-14.0, -14.0, -18.0],
                "UpperArm_L": [-24.0, 16.0, 14.0],
            }, offset=[0.0, -2.8, -1.5], foot_l={"y": 42.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}),
            # 3撃目: 振り下ろし
            _make_pose(36, {
                "Pelvis": [-4.0, 0.0, -10.0], "Spine": [-10.0, 0.0, -12.0], "Head": [8.0, 0.0, 12.0],
                "UpperArm_R": [-135.0, -10.0, 8.0], "Forearm_R": [-26.0, 0.0, 0.0], "Hand_R": [-24.0, 0.0, 0.0],
                "UpperArm_L": [-60.0, 18.0, 0.0],
            }, offset=[0.0, -0.5, -0.4], foot_l={"y": 42.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}),
            _make_pose(44, {
                "Pelvis": [14.0, 0.0, 12.0], "Spine": [20.0, 0.0, 14.0], "Head": [-18.0, 0.0, -16.0],
                "UpperArm_R": [-22.0, -18.0, 14.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [36.0, 0.0, 0.0],
                "UpperArm_L": [26.0, 16.0, -12.0],
            }, offset=[0.0, -4.5, -3.5], foot_l={"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}),
            _make_pose(49, {
                "Pelvis": [12.0, 0.0, 10.0], "Spine": [16.0, 0.0, 12.0], "Head": [-14.0, 0.0, -14.0],
                "UpperArm_R": [-24.0, -18.0, 12.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [30.0, 0.0, 0.0],
            }, offset=[0.0, -3.5, -3.0], foot_l={"y": 41.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}),
            _make_pose(58, {}),
        ],
        loop=False, peak=44,
    )

    # 8. Sword_Thrust (24f, one-shot) — 突き
    clips["Sword_Thrust"] = interpolate_keypose_clip(
        24,
        [
            _make_pose(0,  {}),
            _make_pose(8,  {
                "Pelvis": [4.0, 0.0, -24.0],
                "Spine":  [6.0, 0.0, -22.0],
                "Head":   [-6.0, 0.0, 32.0],
                "UpperArm_R": [28.0, -12.0, -8.0],
                "Forearm_R":  [-78.0, 0.0, 0.0],
                "Hand_R":     [48.0, 0.0, 0.0],
                "UpperArm_L": [-42.0, 16.0, 12.0],
                "Forearm_L":  [-34.0, 0.0, 0.0],
            }, offset=[0.0, 2.0, -2.0], ease="smooth"),
            _make_pose(14, {
                "Pelvis": [10.0, 0.0, 16.0],
                "Spine":  [14.0, 0.0, 20.0],
                "Head":   [-12.0, 0.0, -24.0],
                "UpperArm_R": [-82.0, -26.0, 8.0],
                "Forearm_R":  [-6.0, 0.0, 0.0],
                "Hand_R":     [72.0, 0.0, 0.0],
                "UpperArm_L": [28.0, 16.0, -14.0],
                "Forearm_L":  [-36.0, 0.0, 0.0],
            }, offset=[0.0, -5.0, -3.2],
               foot_l={"y": 40.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0},
               foot_r={"y": 52.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -12.0}, ease="smooth"),
            _make_pose(17, {
                "Pelvis": [10.0, 0.0, 14.0],
                "Spine":  [12.0, 0.0, 18.0],
                "Head":   [-10.0, 0.0, -22.0],
                "UpperArm_R": [-80.0, -26.0, 8.0],
                "Forearm_R":  [-8.0, 0.0, 0.0],
                "Hand_R":     [70.0, 0.0, 0.0],
            }, offset=[0.0, -4.5, -3.0],
               foot_l={"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, ease="smooth"),
            _make_pose(24, {}, ease="smooth"),
        ],
        loop=False, peak=14,
    )

    # 9. Sword_Guard (24f, one-shot) — 防御姿勢・動作
    clips["Sword_Guard"] = interpolate_keypose_clip(
        24,
        [
            _make_pose(0,  {}),
            _make_pose(6,  {
                "Pelvis": [8.0, 0.0, -14.0],
                "Spine":  [8.0, -2.0, -12.0],
                "Head":   [-8.0, 0.0, 20.0],
                "UpperArm_R": [-56.0, -20.0, 32.0],
                "Forearm_R":  [-58.0, 0.0, 12.0],
                "Hand_R":     [-42.0, 24.0, 16.0],
                "UpperArm_L": [-46.0, 18.0, -16.0],
                "Forearm_L":  [-52.0, 0.0, 0.0],
            }, offset=[0.0, 1.0, -2.8],
               foot_l={"y": 43.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0},
               foot_r={"y": 52.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -12.0}, ease="smooth"),
            _make_pose(16, {
                "Pelvis": [8.5, 0.0, -14.0],
                "Spine":  [8.5, -2.0, -12.0],
                "Head":   [-8.5, 0.0, 20.0],
                "UpperArm_R": [-57.0, -20.0, 32.0],
                "Forearm_R":  [-59.0, 0.0, 12.0],
                "Hand_R":     [-42.0, 24.0, 16.0],
                "UpperArm_L": [-47.0, 18.0, -16.0],
                "Forearm_L":  [-53.0, 0.0, 0.0],
            }, offset=[0.0, 1.0, -3.0],
               foot_l={"y": 43.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0},
               foot_r={"y": 52.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -12.0}, ease="smooth"),
            _make_pose(24, {}, ease="smooth"),
        ],
        loop=False, peak=11,
    )

    return clips


def generate_baseline(repo_root: Path, out_dir: Path, node_tools_dir: Path) -> dict:
    ref = load_base_ref(repo_root)
    bones = get_swordsman_bones(ref)
    part_meshes, _ = build_swordsman_meshes_vox(ref, STANDARD_SWORD_1H)

    foot_corners = {}
    for fname in ("Foot_L", "Foot_R"):
        vp = part_meshes[fname][0].astype(np.float64)
        mn, mx = vp.min(axis=0), vp.max(axis=0)
        foot_corners[fname] = np.array(
            [[x, y, z] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])],
            dtype=np.float64,
        )

    sword_clips = build_baseline_clips(repo_root)
    for cname, cdata in sword_clips.items():
        if cname not in ("Sword_Walk", "Sword_Dash"):
            apply_exact_ground_lock(cdata, ref, bones, foot_corners, allow_airborne=False)

    anim_cfg = load_base4_and_merge(repo_root, sword_clips, "Stage 1 Baseline: 3頭身ボクセル片手剣士 初版9必須モーション＋正本4クリップ継承")
    out_dir.mkdir(parents=True, exist_ok=True)
    anim_path = out_dir / "animations.json"
    anim_path.write_text(json.dumps(anim_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    glb_path = out_dir / "swordsman_baseline.glb"
    export_swordsman_glb(ref, glb_path, anim_cfg, STANDARD_SWORD_1H)

    audit_path = out_dir / "audit.json"
    tel_path = out_dir / "telemetry.json"
    rep, _ = audit_swordsman_glb(glb_path, repo_root, node_tools_dir, audit_path, tel_path)
    render_preview_bundle(glb_path, tel_path, repo_root, out_dir / "previews", tag="Baseline")
    return rep


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--node-tools-dir", type=Path, required=True)
    args = parser.parse_args()
    rep = generate_baseline(args.repo_root, args.out_dir, args.node_tools_dir)
    print(json.dumps({"gates": rep["gates"], "repo_audit": rep["repo_audit_summary"], "findings": rep["repo_audit_findings"][:10]}, ensure_ascii=False, indent=2))
