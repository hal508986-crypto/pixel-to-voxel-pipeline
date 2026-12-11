#!/usr/bin/env python3
"""Stage 2: 演技方針3候補（Candidate A / B / C）の Blocking 主要ポーズ生成およびコンタクトシート出力。

主要モーション（Sword_Idle, Sword_Slash_01, Sword_Combo）について、補間前の主要ポーズ設計を比較する:
  - Candidate A (Grounded / 堅実実戦型): 安定した中段構え、自然な捻り、コンパクトな動作
  - Candidate B (Agile / 速度機動力型): 低い前傾構え、短い溜め、鋭い踏み込みと高速連撃
  - Candidate C (Stylized RPG / シルエット誇張型): 3頭身大頭短腕を克服する大振りアーク・深い捻り・明確な溜めと残心
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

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
from swordsman_render import SwordsmanRenderer, render_clip_contact_sheet
from swordsman_rig import build_swordsman_meshes_vox, export_swordsman_glb, get_swordsman_bones, load_base_ref
from weapon_sword_1h import STANDARD_SWORD_1H


def _pose(frame: int, base_bones: dict, override: dict, offset, foot_l, foot_r, ease="smooth", phase="") -> dict:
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


def build_candidate_specs() -> Dict[str, dict]:
    """3つの異なる演技方針（A/B/C）の主要ポーズ定義を返す。"""
    specs = {}

    # ------------------------------------------------------------------
    # Candidate A: Grounded Swordsman（堅実・実戦型）
    # ------------------------------------------------------------------
    a_ready = {
        "Pelvis":     [4.0,  0.0, -14.0],
        "Spine":      [6.0,  0.0,  16.0],
        "Head":       [-6.0, 0.0,  -4.0],
        "UpperArm_R": [-36.0, -10.0, 18.0],
        "Forearm_R":  [-42.0, 0.0,   4.0],
        "Hand_R":     [12.0,  -8.0, -10.0],
        "UpperArm_L": [-24.0, 18.0, -12.0],
        "Forearm_L":  [-42.0, 0.0,   0.0],
        "Hand_L":     [0.0,   0.0,   0.0],
    }
    a_fl = {"y": 43.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}
    a_fr = {"y": 53.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -14.0}
    a_off = [0.0, 0.0, -1.8]

    a_slash1_kp = [
        _pose(0,  a_ready, {}, a_off, a_fl, a_fr, "smooth", "Ready"),
        _pose(7,  a_ready, {
            "Pelvis": [4.0, 0.0, -26.0], "Spine": [2.0, -4.0, -28.0], "Head": [-4.0, 0.0, 36.0],
            "UpperArm_R": [-106.0, 18.0, -22.0], "Forearm_R": [-34.0, 0.0, 0.0], "Hand_R": [-20.0, -6.0, -12.0],
            "UpperArm_L": [-32.0, 14.0, 16.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [0.0, 1.5, -2.0], a_fl, a_fr, "ease_out", "Anticipation"),
        _pose(10, a_ready, {
            "Pelvis": [8.0, 0.0, 6.0], "Spine": [12.0, 2.0, 10.0], "Head": [-10.0, 0.0, -12.0],
            "UpperArm_R": [-68.0, -8.0, 14.0], "Forearm_R": [-16.0, 0.0, 4.0], "Hand_R": [18.0, 6.0, 8.0],
            "UpperArm_L": [8.0, 16.0, -10.0], "Forearm_L": [-32.0, 0.0, 0.0],
        }, [0.0, -2.5, -2.6], {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, a_fr, "snap_fast", "Attack-Mid"),
        _pose(13, a_ready, {
            "Pelvis": [10.0, 0.0, 28.0], "Spine": [14.0, 4.0, 32.0], "Head": [-12.0, 0.0, -42.0],
            "UpperArm_R": [-28.0, -20.0, 34.0], "Forearm_R": [-16.0, 0.0, 8.0], "Hand_R": [28.0, 14.0, 16.0],
            "UpperArm_L": [30.0, 18.0, -20.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -4.0, -2.8], {"y": 39.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, a_fr, "ease_out", "Follow-through"),
        _pose(17, a_ready, {
            "Pelvis": [8.0, 0.0, 24.0], "Spine": [12.0, 3.0, 26.0], "Head": [-10.0, 0.0, -34.0],
            "UpperArm_R": [-26.0, -18.0, 30.0], "Forearm_R": [-20.0, 0.0, 6.0], "Hand_R": [24.0, 10.0, 12.0],
            "UpperArm_L": [22.0, 18.0, -16.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -3.0, -2.4], {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, a_fr, "smooth", "Zanshin"),
        _pose(24, a_ready, {}, a_off, a_fl, a_fr, "smooth", "Recovery"),
    ]

    a_combo_kp = [
        _pose(0,  a_ready, {}, a_off, a_fl, a_fr, "smooth", "Ready"),
        _pose(7,  a_ready, a_slash1_kp[1]["bones"], [0.0, 1.5, -2.0], a_fl, a_fr, "ease_out", "H1-Antic"),
        _pose(12, a_ready, a_slash1_kp[3]["bones"], [0.0, -3.5, -2.6], {"y": 40.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, a_fr, "snap_fast", "H1-End"),
        _pose(16, a_ready, {
            "Pelvis": [10.0, 0.0, 32.0], "Spine": [12.0, 5.0, 34.0], "Head": [-10.0, 0.0, -44.0],
            "UpperArm_R": [-24.0, -22.0, 36.0], "Forearm_R": [-22.0, 0.0, 10.0], "Hand_R": [20.0, 18.0, 20.0],
            "UpperArm_L": [24.0, 18.0, -16.0], "Forearm_L": [-32.0, 0.0, 0.0],
        }, [0.0, -3.0, -2.8], {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, a_fr, "ease_out", "H2-Coil"),
        _pose(23, a_ready, {
            "Pelvis": [6.0, 0.0, -28.0], "Spine": [4.0, -6.0, -34.0], "Head": [-6.0, 0.0, 44.0],
            "UpperArm_R": [-98.0, 24.0, -28.0], "Forearm_R": [-14.0, 0.0, -10.0], "Hand_R": [-12.0, -16.0, -16.0],
            "UpperArm_L": [-28.0, 18.0, 18.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -3.8, -1.8], {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, a_fr, "snap_fast", "H2-End"),
        _pose(33, a_ready, {
            "Pelvis": [-4.0, 0.0, -12.0], "Spine": [-10.0, 0.0, -14.0], "Head": [8.0, 0.0, 16.0],
            "UpperArm_R": [-142.0, 6.0, -8.0], "Forearm_R": [-24.0, 0.0, 0.0], "Hand_R": [-24.0, 0.0, 0.0],
            "UpperArm_L": [-66.0, 18.0, 0.0], "Forearm_L": [-32.0, 0.0, 0.0],
        }, [0.0, -1.0, -0.6], {"y": 41.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, a_fr, "ease_out", "H3-Antic"),
        _pose(40, a_ready, {
            "Pelvis": [14.0, 0.0, 14.0], "Spine": [20.0, 2.0, 18.0], "Head": [-18.0, 0.0, -22.0],
            "UpperArm_R": [-40.0, -12.0, 16.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [18.0, 6.0, 0.0],
            "UpperArm_L": [32.0, 18.0, -16.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -5.0, -3.4], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, {"y": 53.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -12.0}, "snap_fast", "H3-Impact"),
        _pose(48, a_ready, {
            "Pelvis": [12.0, 0.0, 12.0], "Spine": [16.0, 2.0, 14.0], "Head": [-14.0, 0.0, -18.0],
            "UpperArm_R": [-42.0, -12.0, 14.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [16.0, 4.0, 0.0],
            "UpperArm_L": [26.0, 18.0, -14.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -4.0, -3.0], {"y": 40.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 6.0}, a_fr, "smooth", "H3-Zanshin"),
        _pose(58, a_ready, {}, a_off, a_fl, a_fr, "smooth", "Recovery"),
    ]

    specs["candidate_a"] = {
        "name": "Candidate A (Grounded Swordsman)",
        "ready_bones": a_ready, "ready_off": a_off, "ready_fl": a_fl, "ready_fr": a_fr,
        "slash1_kp": a_slash1_kp, "combo_kp": a_combo_kp,
    }

    # ------------------------------------------------------------------
    # Candidate B: Agile Striker（速度・機動力型）
    # ------------------------------------------------------------------
    b_ready = {
        "Pelvis":     [10.0, 0.0, -22.0],
        "Spine":      [14.0, -2.0, 24.0],
        "Head":       [-16.0, 0.0, -6.0],
        "UpperArm_R": [-18.0, 14.0, -18.0],
        "Forearm_R":  [-36.0, 0.0,  -6.0],
        "Hand_R":     [18.0, -12.0, -14.0],
        "UpperArm_L": [-42.0, 16.0, -10.0],
        "Forearm_L":  [-54.0, 0.0,   0.0],
        "Hand_L":     [0.0,   0.0,   0.0],
    }
    b_fl = {"y": 41.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}
    b_fr = {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -18.0}
    b_off = [0.0, -0.5, -3.2]

    b_slash1_kp = [
        _pose(0,  b_ready, {}, b_off, b_fl, b_fr, "smooth", "Ready"),
        _pose(5,  b_ready, {
            "Pelvis": [10.0, 0.0, -34.0], "Spine": [10.0, -6.0, -36.0], "Head": [-14.0, 0.0, 48.0],
            "UpperArm_R": [-92.0, 26.0, -32.0], "Forearm_R": [-42.0, 0.0, 0.0], "Hand_R": [-22.0, -10.0, -16.0],
            "UpperArm_L": [-48.0, 14.0, 18.0], "Forearm_L": [-48.0, 0.0, 0.0],
        }, [0.0, 1.5, -3.6], b_fl, b_fr, "ease_out", "Anticipation"),
        _pose(8,  b_ready, {
            "Pelvis": [14.0, 0.0, 14.0], "Spine": [18.0, 4.0, 18.0], "Head": [-18.0, 0.0, -24.0],
            "UpperArm_R": [-64.0, -6.0, 18.0], "Forearm_R": [-12.0, 0.0, 6.0], "Hand_R": [20.0, 8.0, 12.0],
            "UpperArm_L": [18.0, 18.0, -16.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -3.5, -3.8], {"y": 38.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, b_fr, "snap_fast", "Attack-Mid"),
        _pose(11, b_ready, {
            "Pelvis": [14.0, 0.0, 38.0], "Spine": [18.0, 6.0, 40.0], "Head": [-18.0, 0.0, -54.0],
            "UpperArm_R": [-36.0, -18.0, 38.0], "Forearm_R": [-14.0, 0.0, 10.0], "Hand_R": [26.0, 18.0, 22.0],
            "UpperArm_L": [38.0, 20.0, -24.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.0, -5.5, -4.0], {"y": 38.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, b_fr, "ease_out", "Follow-through"),
        _pose(15, b_ready, {
            "Pelvis": [12.0, 0.0, 32.0], "Spine": [16.0, 4.0, 34.0], "Head": [-16.0, 0.0, -46.0],
            "UpperArm_R": [-34.0, -16.0, 34.0], "Forearm_R": [-18.0, 0.0, 8.0], "Hand_R": [22.0, 14.0, 18.0],
            "UpperArm_L": [30.0, 18.0, -20.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.0, -4.5, -3.6], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, b_fr, "smooth", "Zanshin"),
        _pose(24, b_ready, {}, b_off, b_fl, b_fr, "smooth", "Recovery"),
    ]

    b_combo_kp = [
        _pose(0,  b_ready, {}, b_off, b_fl, b_fr, "smooth", "Ready"),
        _pose(5,  b_ready, b_slash1_kp[1]["bones"], [0.0, 1.5, -3.6], b_fl, b_fr, "ease_out", "H1-Antic"),
        _pose(10, b_ready, b_slash1_kp[3]["bones"], [0.0, -5.0, -3.8], {"y": 38.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, b_fr, "snap_fast", "H1-End"),
        _pose(14, b_ready, {
            "Pelvis": [14.0, 0.0, 42.0], "Spine": [16.0, 7.0, 44.0], "Head": [-16.0, 0.0, -58.0],
            "UpperArm_R": [-32.0, -20.0, 40.0], "Forearm_R": [-22.0, 0.0, 12.0], "Hand_R": [18.0, 22.0, 24.0],
            "UpperArm_L": [32.0, 18.0, -20.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -4.5, -4.0], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, b_fr, "ease_out", "H2-Coil"),
        _pose(20, b_ready, {
            "Pelvis": [10.0, 0.0, -38.0], "Spine": [8.0, -8.0, -44.0], "Head": [-12.0, 0.0, 56.0],
            "UpperArm_R": [-96.0, 30.0, -34.0], "Forearm_R": [-12.0, 0.0, -12.0], "Hand_R": [-14.0, -18.0, -20.0],
            "UpperArm_L": [-36.0, 18.0, 22.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [0.0, -5.5, -3.0], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, b_fr, "snap_fast", "H2-End"),
        _pose(29, b_ready, {
            "Pelvis": [-2.0, 0.0, -18.0], "Spine": [-8.0, -4.0, -20.0], "Head": [6.0, 0.0, 24.0],
            "UpperArm_R": [-148.0, 12.0, -14.0], "Forearm_R": [-22.0, 0.0, 0.0], "Hand_R": [-26.0, 0.0, 0.0],
            "UpperArm_L": [-72.0, 18.0, 4.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -2.0, -1.6], {"y": 40.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, b_fr, "ease_out", "H3-Antic"),
        _pose(36, b_ready, {
            "Pelvis": [18.0, 0.0, 20.0], "Spine": [24.0, 4.0, 24.0], "Head": [-24.0, 0.0, -30.0],
            "UpperArm_R": [-46.0, -10.0, 18.0], "Forearm_R": [-10.0, 0.0, 0.0], "Hand_R": [14.0, 8.0, 4.0],
            "UpperArm_L": [40.0, 20.0, -22.0], "Forearm_L": [-40.0, 0.0, 0.0],
        }, [0.0, -6.5, -4.4], {"y": 37.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}, "snap_fast", "H3-Impact"),
        _pose(46, b_ready, {
            "Pelvis": [16.0, 0.0, 16.0], "Spine": [20.0, 2.0, 18.0], "Head": [-20.0, 0.0, -24.0],
            "UpperArm_R": [-46.0, -12.0, 16.0], "Forearm_R": [-14.0, 0.0, 0.0], "Hand_R": [12.0, 6.0, 2.0],
            "UpperArm_L": [32.0, 18.0, -18.0], "Forearm_L": [-38.0, 0.0, 0.0],
        }, [0.0, -5.5, -4.0], {"y": 38.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, b_fr, "smooth", "H3-Zanshin"),
        _pose(58, b_ready, {}, b_off, b_fl, b_fr, "smooth", "Recovery"),
    ]

    specs["candidate_b"] = {
        "name": "Candidate B (Agile Striker)",
        "ready_bones": b_ready, "ready_off": b_off, "ready_fl": b_fl, "ready_fr": b_fr,
        "slash1_kp": b_slash1_kp, "combo_kp": b_combo_kp,
    }

    # ------------------------------------------------------------------
    # Candidate C: Stylized RPG Hero（3頭身シルエット誇張・大振りアーク型）
    # ------------------------------------------------------------------
    c_ready = {
        "Pelvis":     [6.0,  0.0, -18.0],
        "Spine":      [8.0, -2.0,  22.0],
        "Head":       [-9.0, 0.0,  -6.0],
        "UpperArm_R": [-38.0, 10.0, -12.0],
        "Forearm_R":  [-36.0, 0.0,  -6.0],
        "Hand_R":     [10.0, -14.0, -12.0],
        "UpperArm_L": [-36.0, 20.0, -14.0],
        "Forearm_L":  [-48.0, 0.0,   0.0],
        "Hand_L":     [0.0,   0.0,   0.0],
    }
    c_fl = {"y": 42.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}
    c_fr = {"y": 53.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}
    c_off = [0.0, 0.0, -2.4]

    c_slash1_kp = [
        _pose(0,  c_ready, {}, c_off, c_fl, c_fr, "smooth", "Ready"),
        _pose(8,  c_ready, {
            "Pelvis": [4.0, -3.0, -34.0], "Spine": [-2.0, -8.0, -40.0], "Head": [2.0, 4.0, 52.0],
            "UpperArm_R": [-118.0, 28.0, -26.0], "Forearm_R": [-28.0, 0.0, -6.0], "Hand_R": [-26.0, -12.0, -18.0],
            "UpperArm_L": [-44.0, 14.0, 24.0], "Forearm_L": [-42.0, 0.0, 0.0],
        }, [0.0, 2.5, -2.2], c_fl, c_fr, "ease_out", "Anticipation"),
        _pose(11, c_ready, {
            "Pelvis": [10.0, 2.0, 14.0], "Spine": [14.0, 4.0, 20.0], "Head": [-14.0, -2.0, -26.0],
            "UpperArm_R": [-72.0, 6.0, 16.0], "Forearm_R": [-8.0, 0.0, 6.0], "Hand_R": [14.0, 10.0, 10.0],
            "UpperArm_L": [16.0, 20.0, -16.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [0.0, -3.5, -3.0], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, c_fr, "snap_fast", "Attack-Mid"),
        _pose(14, c_ready, {
            "Pelvis": [12.0, 3.0, 38.0], "Spine": [16.0, 8.0, 44.0], "Head": [-16.0, -4.0, -58.0],
            "UpperArm_R": [-38.0, -10.0, 36.0], "Forearm_R": [-10.0, 0.0, 10.0], "Hand_R": [20.0, 20.0, 20.0],
            "UpperArm_L": [40.0, 24.0, -26.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -5.2, -3.4], {"y": 38.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, c_fr, "ease_out", "Follow-through"),
        _pose(18, c_ready, {
            "Pelvis": [10.0, 2.0, 34.0], "Spine": [14.0, 6.0, 38.0], "Head": [-14.0, -3.0, -50.0],
            "UpperArm_R": [-36.0, -10.0, 32.0], "Forearm_R": [-14.0, 0.0, 8.0], "Hand_R": [16.0, 16.0, 16.0],
            "UpperArm_L": [32.0, 22.0, -22.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -4.2, -3.0], {"y": 39.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 10.0}, c_fr, "smooth", "Zanshin"),
        _pose(24, c_ready, {}, c_off, c_fl, c_fr, "smooth", "Recovery"),
    ]

    c_combo_kp = [
        _pose(0,  c_ready, {}, c_off, c_fl, c_fr, "smooth", "Ready"),
        _pose(7,  c_ready, c_slash1_kp[1]["bones"], [0.0, 2.5, -2.2], c_fl, c_fr, "ease_out", "H1-Antic"),
        _pose(13, c_ready, c_slash1_kp[3]["bones"], [0.0, -4.8, -3.3], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, c_fr, "snap_fast", "H1-End"),
        _pose(17, c_ready, {
            "Pelvis": [12.0, 4.0, 42.0], "Spine": [14.0, 8.0, 48.0], "Head": [-14.0, -4.0, -64.0],
            "UpperArm_R": [-34.0, -12.0, 38.0], "Forearm_R": [-18.0, 0.0, 14.0], "Hand_R": [14.0, 24.0, 24.0],
            "UpperArm_L": [34.0, 22.0, -22.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -4.2, -3.6], {"y": 39.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 12.0}, c_fr, "ease_out", "H2-Coil"),
        _pose(24, c_ready, {
            "Pelvis": [6.0, -4.0, -38.0], "Spine": [2.0, -10.0, -46.0], "Head": [-4.0, 4.0, 60.0],
            "UpperArm_R": [-106.0, 34.0, -34.0], "Forearm_R": [-8.0, 0.0, -12.0], "Hand_R": [-16.0, -20.0, -22.0],
            "UpperArm_L": [-38.0, 20.0, 26.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -5.0, -2.2], {"y": 39.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, c_fr, "snap_fast", "H2-End"),
        _pose(34, c_ready, {
            "Pelvis": [-6.0, 0.0, -16.0], "Spine": [-14.0, -4.0, -18.0], "Head": [12.0, 0.0, 24.0],
            "UpperArm_R": [-150.0, 14.0, -12.0], "Forearm_R": [-22.0, 0.0, 0.0], "Hand_R": [-28.0, 0.0, 0.0],
            "UpperArm_L": [-78.0, 20.0, 6.0], "Forearm_L": [-30.0, 0.0, 0.0],
        }, [0.0, -1.5, -0.6], {"y": 40.5, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, c_fr, "ease_out", "H3-Antic"),
        _pose(41, c_ready, {
            "Pelvis": [16.0, 2.0, 18.0], "Spine": [22.0, 4.0, 22.0], "Head": [-20.0, -2.0, -28.0],
            "UpperArm_R": [-46.0, -6.0, 18.0], "Forearm_R": [-8.0, 0.0, 0.0], "Hand_R": [14.0, 8.0, 4.0],
            "UpperArm_L": [42.0, 22.0, -22.0], "Forearm_L": [-36.0, 0.0, 0.0],
        }, [0.0, -6.2, -3.8], {"y": 38.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, {"y": 54.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": -16.0}, "snap_fast", "H3-Impact"),
        _pose(49, c_ready, {
            "Pelvis": [14.0, 2.0, 16.0], "Spine": [18.0, 3.0, 18.0], "Head": [-16.0, -2.0, -24.0],
            "UpperArm_R": [-48.0, -8.0, 16.0], "Forearm_R": [-12.0, 0.0, 0.0], "Hand_R": [12.0, 6.0, 2.0],
            "UpperArm_L": [34.0, 20.0, -18.0], "Forearm_L": [-34.0, 0.0, 0.0],
        }, [0.0, -5.0, -3.4], {"y": 39.0, "z": ANKLE_FLAT_Z, "rx": 0.0, "yaw": 8.0}, c_fr, "smooth", "H3-Zanshin"),
        _pose(58, c_ready, {}, c_off, c_fl, c_fr, "smooth", "Recovery"),
    ]

    specs["candidate_c"] = {
        "name": "Candidate C (Stylized RPG Hero)",
        "ready_bones": c_ready, "ready_off": c_off, "ready_fl": c_fl, "ready_fr": c_fr,
        "slash1_kp": c_slash1_kp, "combo_kp": c_combo_kp,
    }
    return specs


def generate_blocking(repo_root: Path, out_root: Path, node_tools_dir: Path) -> None:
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

    specs = build_candidate_specs()
    # ブラインド評価用マッピング（Agent BにはStyle_X/Y/Zとして渡す）
    blind_map = {"candidate_a": "Style_X", "candidate_b": "Style_Y", "candidate_c": "Style_Z"}
    summary = {}

    for cid, sp in specs.items():
        cdir = out_root / cid
        cdir.mkdir(parents=True, exist_ok=True)
        idle_kp = [
            _pose(0, sp["ready_bones"], {}, sp["ready_off"], sp["ready_fl"], sp["ready_fr"], "smooth", "Neutral"),
            _pose(24, sp["ready_bones"], {
                "Spine": [sp["ready_bones"]["Spine"][0] + 2.5, sp["ready_bones"]["Spine"][1], sp["ready_bones"]["Spine"][2]],
                "UpperArm_R": [sp["ready_bones"]["UpperArm_R"][0] - 4.0, sp["ready_bones"]["UpperArm_R"][1], sp["ready_bones"]["UpperArm_R"][2]],
            }, [sp["ready_off"][0], sp["ready_off"][1], sp["ready_off"][2] - 0.8], sp["ready_fl"], sp["ready_fr"], "smooth", "Inhale"),
            _pose(48, sp["ready_bones"], {}, sp["ready_off"], sp["ready_fl"], sp["ready_fr"], "smooth", "Neutral"),
        ]
        clips = {
            "Sword_Idle": interpolate_keypose_clip(48, idle_kp, loop=True, peak=24),
            "Sword_Slash_01": interpolate_keypose_clip(24, sp["slash1_kp"], loop=False, peak=sp["slash1_kp"][2]["frame"]),
            "Sword_Combo": interpolate_keypose_clip(58, sp["combo_kp"], loop=False, peak=sp["combo_kp"][6]["frame"]),
        }
        for cdata in clips.values():
            apply_exact_ground_lock(cdata, ref, bones, foot_corners, allow_airborne=False)

        anim_cfg = load_base4_and_merge(repo_root, clips, f"Stage 2 Blocking {sp['name']}")
        (cdir / "keyposes.json").write_text(json.dumps({"name": sp["name"], "slash1": sp["slash1_kp"], "combo": sp["combo_kp"]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        glb_path = cdir / f"blocking_{cid}.glb"
        export_swordsman_glb(ref, glb_path, anim_cfg, STANDARD_SWORD_1H)
        rep, tel = audit_swordsman_glb(glb_path, repo_root, node_tools_dir, cdir / "audit.json", cdir / "telemetry.json")

        renderer = SwordsmanRenderer(glb_path, repo_root)
        b_tag = blind_map[cid]
        # Blocking 主要ポーズコンタクトシート（ブラインドタイトル版と識別版の双方）
        s1_frames = [(kp["frame"], f"{kp['phase']} f{kp['frame']}") for kp in sp["slash1_kp"]]
        cb_frames = [(kp["frame"], f"{kp['phase']} f{kp['frame']}") for kp in sp["combo_kp"]]
        render_clip_contact_sheet(
            renderer, "Sword_Slash_01", tel, cdir / "blocking_Slash01.png",
            views=["quarter", "front", "side", "top"], frames_override=s1_frames, cell_size=184,
            show_bones=False, show_trail=True, title=f"{b_tag} | Sword_Slash_01 Keyposes",
        )
        render_clip_contact_sheet(
            renderer, "Sword_Combo", tel, cdir / "blocking_Combo.png",
            views=["quarter", "front", "side", "top"], frames_override=cb_frames, cell_size=168,
            show_bones=False, show_trail=True, title=f"{b_tag} | Sword_Combo Keyposes",
        )
        render_clip_contact_sheet(
            renderer, "Sword_Idle", tel, cdir / "blocking_Idle.png",
            views=["quarter", "front", "side"], frames_override=[(0, "Ready f0"), (24, "Breath f24")], cell_size=200,
            show_bones=False, show_trail=False, title=f"{b_tag} | Sword_Idle Stance",
        )
        summary[cid] = {
            "blind_id": b_tag,
            "name": sp["name"],
            "gates": rep["gates"],
            "errors": rep["repo_audit_summary"]["errors"],
            "warnings": rep["repo_audit_summary"]["warnings"],
            "slash1_peak_speed": rep["per_clip_metrics"]["Sword_Slash_01"]["peak_blade_tip_speed_m_s"],
            "slash1_contrast": rep["per_clip_metrics"]["Sword_Slash_01"]["blade_speed_contrast_ratio"],
            "slash1_min_wpn_y": rep["per_clip_metrics"]["Sword_Slash_01"]["min_weapon_y_vox_subframe"],
            "combo_min_wpn_y": rep["per_clip_metrics"]["Sword_Combo"]["min_weapon_y_vox_subframe"],
            "combo_wpn_overlap": rep["per_clip_metrics"]["Sword_Combo"]["weapon_body_overlap_cells"],
        }
    (out_root / "blocking_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--out-root", type=Path, required=True)
    parser.add_argument("--node-tools-dir", type=Path, required=True)
    args = parser.parse_args()
    generate_blocking(args.repo_root, args.out_root, args.node_tools_dir)
