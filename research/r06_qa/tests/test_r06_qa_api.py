"""R06-S05: R01（修正フィードバック）/ R11（軽量 feasibility）向けの境界 API。両研究の完成を前提としない。"""
from research.r06_qa import api
from research.r06_qa.profiles import load_profile
from research.r06_qa.voxel_mesh import voxels_to_mesh

PROF = load_profile("humanoid_3h")


def _box(n=(4, 8, 3), at=(0, 0, 0)):
    return {(at[0] + i, at[1] + j, at[2] + k) for i in range(n[0]) for j in range(n[1]) for k in range(n[2])}


def test_feasibility_clean_mesh_is_feasible_and_cheap():
    v, t = voxels_to_mesh(_box(), 70.0)
    r = api.quick_feasibility(v, t, PROF)
    assert r["feasible"] is True and r["reasons"] == [] and r["cost_ms"] < 1000
    assert r["scope"] == "L1_only"      # フル評価ではないことを明示


def test_feasibility_flags_detached_and_empty():
    v, t = voxels_to_mesh(_box() | {(20, 20, 20)}, 70.0)
    r = api.quick_feasibility(v, t, PROF)
    assert r["feasible"] is False and "L1_FLOATING_COMPONENTS" in r["reasons"]
    import numpy as np
    assert api.quick_feasibility(np.zeros((0, 3)), np.zeros((0, 3), dtype=int), PROF)["feasible"] is None


def test_feedback_maps_findings_to_structured_hints_and_keeps_unknown_codes():
    report = {"asset_id": "a", "profile": "humanoid_3h", "overall_pass": False,
              "hard_failures": [{"code": "L0_KHRONOS", "layer": "L0", "tier": "hard", "message": "m"}],
              "warnings": [], "advisory": [],
              "shadow_findings": [{"code": "L1_MIXEL", "layer": "L1", "tier": "shadow", "message": "m2", "value": 0.4, "threshold": 0.05},
                                  {"code": "L9_NEW", "layer": "L9", "tier": "shadow", "message": "m3"}],
              "skipped": [{"layer": "L2", "reason": "未実装"}]}
    fb = api.to_feedback(report)
    assert fb["blocking"] is True and fb["asset_id"] == "a"
    by = {i["code"]: i for i in fb["issues"]}
    assert by["L1_MIXEL"]["action"] and by["L1_MIXEL"]["enforced"] is False
    assert by["L0_KHRONOS"]["enforced"] is True
    assert by["L9_NEW"]["action"] is None                      # 未知コードは握りつぶさず通す
    assert fb["not_evaluated"] == [{"layer": "L2", "reason": "未実装"}]
