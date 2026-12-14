"""research/combat_vfx 回帰テスト（決定論・NaN/Inf ゼロ・先端根元距離・速度ゲート・3職種対応）。"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.combat_motion_core.glb_rig import RigGLB
from research.combat_vfx.extract_sweep import extract_sweep, extract_weapon_endpoints, list_clips

INPUT_DIR = REPO_ROOT / "outputs" / "combat_vfx_poc0" / "inputs"

CASES = [
    ("voxel_base3h_swordsman_v2.glb", "Sword_Slash_01", "Sword_Guard"),
    ("voxel_base3h_axe_1h_v2.glb", "Axe_Heavy", "Axe_Guard"),
    ("voxel_base3h_mage_v2.glb", "Mage_WideSweep", "Mage_Guard"),
]


def _check_all_finite(obj: object) -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj)
    elif isinstance(obj, list):
        for x in obj:
            _check_all_finite(x)
    elif isinstance(obj, dict):
        for v in obj.values():
            _check_all_finite(v)


@pytest.mark.parametrize("glb_name,atk_clip,guard_clip", CASES)
def test_three_classes_sweep_and_guard(glb_name: str, atk_clip: str, guard_clip: str) -> None:
    glb = INPUT_DIR / glb_name
    if not glb.exists():
        pytest.skip(f"ローカル検証 GLB 未配置: {glb_name}")

    clips = list_clips(glb)
    names = {c["name"] for c in clips}
    assert atk_clip in names
    assert guard_clip in names

    rig = RigGLB(glb)
    ax, base_l, tip_l = extract_weapon_endpoints(rig)
    assert math.isclose(float(np.linalg.norm(ax)), 1.0, abs_tol=1e-5)
    assert float(np.linalg.norm(tip_l - base_l)) > 0.3

    sw_a = extract_sweep(glb, atk_clip, hz=96.0)
    sw_b = extract_sweep(glb, atk_clip, hz=96.0)
    assert sw_a == sw_b  # 決定論性
    _check_all_finite(sw_a)

    n = len(sw_a["times"])
    assert n >= 10
    assert len(sw_a["tip"]) == n
    assert len(sw_a["base"]) == n
    assert len(sw_a["speed_m_s"]) == n
    assert len(sw_a["angular_speed_deg_s"]) == n
    assert len(sw_a["active_gate"]) == n
    assert any(sw_a["active_gate"])  # 速度ゲート検出あり
    assert sw_a["arc_span_deg"] > 30.0
    assert sw_a["jump_ratio"] <= 4.0
    assert len(sw_a["guard_anchor"]) == 3

    sw_g = extract_sweep(glb, guard_clip, hz=96.0)
    _check_all_finite(sw_g)
    assert len(sw_g["guard_anchor"]) == 3
