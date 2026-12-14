"""research/combat_vfx 回帰テスト（PoC-0 スイープ + PoC-1 仕様/フォールバック/V0-V5 ゲート/台帳蒸留）。"""
from __future__ import annotations

import copy
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.combat_motion_core.glb_rig import RigGLB
from research.combat_vfx.__main__ import main as cli_main
from research.combat_vfx.extract_sweep import extract_sweep, extract_weapon_endpoints, list_clips
from research.combat_vfx.spec import UNKNOWN_SCHEMA_WARNING, load_vfx_spec, validate_vfx_spec
from research.combat_vfx.vfx_gate import (
    check_v0_structure,
    check_v1_geometry,
    check_v3_temporal,
    check_v5_runtime,
    evaluate_vfx_gate,
)
from research.combat_vfx.vfx_ledger import distill_vfx_priors, iter_vfx_runs, record_vfx_run

INPUT_DIR = REPO_ROOT / "outputs" / "combat_vfx_poc0" / "inputs"
SPECS_DIR = REPO_ROOT / "research" / "combat_vfx" / "specs"

CASES = [
    ("voxel_base3h_swordsman_v2.glb", "Sword_Slash_01", "Sword_Guard"),
    ("voxel_base3h_axe_1h_v2.glb", "Axe_Heavy", "Axe_Guard"),
    ("voxel_base3h_mage_v2.glb", "Mage_WideSweep", "Mage_Guard"),
]

SPEC_FILES = [
    SPECS_DIR / "swordsman_v2.vfx.json",
    SPECS_DIR / "axe_1h_v2.vfx.json",
    SPECS_DIR / "mage_v2.vfx.json",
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


def _make_synthetic_sweep(clip: str = "Sword_Slash_01") -> dict:
    times = [round(i / 96.0, 6) for i in range(105)]
    base = [[0.0, 0.8, 0.2] for _ in times]
    tip = [[0.0, 0.8 + 0.8 * math.sin(i * 0.03), 0.2 + 0.8 * math.cos(i * 0.03)] for i in range(len(times))]
    gate = [30 <= i <= 52 for i in range(len(times))]
    return {
        "schema_version": "combat_vfx_sweep_v1",
        "clip": clip,
        "clip_index": 7,
        "hz": 96.0,
        "duration": round(times[-1] + 1.0 / 24.0, 6),
        "vox_per_meter": 70.0,
        "speed_threshold_m_s": 2.5,
        "times": times,
        "tip": tip,
        "base": base,
        "speed_m_s": [15.0 if g else 0.5 for g in gate],
        "angular_speed_deg_s": [400.0 if g else 10.0 for g in gate],
        "active_gate": gate,
        "jump_ratio": 1.8,
        "arc_span_deg": 90.0,
    }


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
    assert sw_a == sw_b
    _check_all_finite(sw_a)

    n = len(sw_a["times"])
    assert n >= 10
    assert len(sw_a["tip"]) == n
    assert len(sw_a["base"]) == n
    assert len(sw_a["speed_m_s"]) == n
    assert len(sw_a["angular_speed_deg_s"]) == n
    assert len(sw_a["active_gate"]) == n
    assert any(sw_a["active_gate"])
    assert sw_a["arc_span_deg"] > 30.0
    assert sw_a["jump_ratio"] <= 4.0
    assert len(sw_a["guard_anchor"]) == 3

    sw_g = extract_sweep(glb, guard_clip, hz=96.0)
    _check_all_finite(sw_g)
    assert len(sw_g["guard_anchor"]) == 3


@pytest.mark.parametrize("spec_path", SPEC_FILES)
def test_three_class_specs_valid(spec_path: Path) -> None:
    spec = load_vfx_spec(spec_path)
    assert not spec.get("fallback", False)
    val = validate_vfx_spec(spec)
    assert val["valid"], f"{spec_path.name} errors: {val['errors']}"
    assert not val["fallback"]
    v0 = check_v0_structure(spec)
    assert v0["passed"], v0["failures"]


def test_unknown_schema_and_missing_file_fallback(tmp_path: Path) -> None:
    # 1) 未知 schema_version ("99.0")
    unk_path = tmp_path / "unknown_v99.vfx.json"
    unk_path.write_text(
        json.dumps({"schema_version": "99.0", "asset_id": "test", "events": [{"id": "x"}]}),
        encoding="utf-8",
    )
    sp_unk = load_vfx_spec(unk_path)
    assert sp_unk["fallback"] is True
    assert sp_unk["warning"] == UNKNOWN_SCHEMA_WARNING
    assert sp_unk["events"] == []

    val_unk = validate_vfx_spec({"schema_version": "99.0", "asset_id": "test", "events": []})
    assert val_unk["fallback"] is True
    assert val_unk["warning"] == UNKNOWN_SCHEMA_WARNING

    # 2) ファイル欠落
    sp_missing = load_vfx_spec(tmp_path / "does_not_exist.vfx.json")
    assert sp_missing["fallback"] is True
    assert sp_missing["warning"] == UNKNOWN_SCHEMA_WARNING
    assert sp_missing["events"] == []

    # 3) CLI validate-spec でも例外落ちせず終了コード 0
    assert cli_main(["validate-spec", "--spec", str(unk_path)]) == 0


def test_v0_v1_v3_v5_gate_positive_and_negative() -> None:
    spec = load_vfx_spec(SPECS_DIR / "swordsman_v2.vfx.json")
    sw_slash1 = _make_synthetic_sweep("Sword_Slash_01")
    sw_slash1["duration"] = 1.1
    sw_slash2 = _make_synthetic_sweep("Sword_Slash_02")
    sw_slash2["duration"] = 1.0
    sw_heavy = _make_synthetic_sweep("Swordsman_Heavy")
    sw_heavy["duration"] = 1.75
    sw_heavy["times"] = [round(i / 96.0, 6) for i in range(160)]
    sw_heavy["tip"] = [[0.0, 0.8 + 0.8 * math.sin(i * 0.03), 0.3 + 0.7 * math.cos(i * 0.03)] for i in range(160)]
    sw_heavy["base"] = [[0.0, 0.8, 0.2] for _ in range(160)]
    sw_heavy["active_gate"] = [60 <= i <= 90 for i in range(160)]
    sw_guard = _make_synthetic_sweep("Sword_Guard")
    sw_guard["duration"] = 1.2

    sweeps = {
        "Sword_Slash_01": sw_slash1,
        "Sword_Slash_02": sw_slash2,
        "Swordsman_Heavy": sw_heavy,
        "Sword_Guard": sw_guard,
    }
    good_metrics = {
        "tag": "sword_ok",
        "vfx_draw_calls": 4,
        "vfx_cube_count": 1200,
        "char_occlusion_ratio": 0.08,
        "spurious_vfx_ink_px": 0,
    }
    ok_rep = evaluate_vfx_gate(
        spec=spec,
        sweeps_by_clip=sweeps,
        metrics_list=[good_metrics],
        sample_sizes_m=[1.0 / 70.0, 2.0 / 70.0, 3.0 / 70.0],
    )
    assert ok_rep["passed"], ok_rep["failures"]

    # Negative 1: 非量子化 (metric + spec int)
    neg_v0 = check_v0_structure(spec, sample_sizes_m=[0.019])
    assert not neg_v0["passed"]
    assert any("V0_NON_QUANTIZED_METRIC" in f for f in neg_v0["failures"])

    bad_spec_q = copy.deepcopy(spec)
    bad_spec_q["events"][0]["thickness_vox"] = 0
    neg_v0_b = check_v0_structure(bad_spec_q)
    assert not neg_v0_b["passed"]
    assert any("V0_NON_QUANTIZED" in f for f in neg_v0_b["failures"])

    # Negative 2: 高ジャンプ (V1)
    bad_sw = copy.deepcopy(sw_slash1)
    bad_sw["jump_ratio"] = 5.5
    neg_v1 = check_v1_geometry(bad_sw)
    assert not neg_v1["passed"]
    assert any("V1_HIGH_JUMP_RATIO" in f for f in neg_v1["failures"])

    # Negative 3: 時間窓外れ (V3)
    bad_spec_t = copy.deepcopy(spec)
    bad_spec_t["events"][0]["trigger_frame_24"] = 99.0
    bad_spec_t["events"][0]["start_frame_24"] = 90.0
    bad_spec_t["events"][0]["end_frame_24"] = 99.0
    neg_v3 = check_v3_temporal(bad_spec_t, sweeps)
    assert not neg_v3["passed"]
    assert any("V3_TRIGGER_OUT_OF_RANGE" in f for f in neg_v3["failures"])

    # Negative 3b: SweepRibbon 窓が active_gate と重ならない (V3)
    bad_sw_no_act = copy.deepcopy(sweeps)
    bad_sw_no_act["Sword_Slash_01"]["active_gate"] = [False] * len(sw_slash1["times"])
    neg_v3_b = check_v3_temporal(spec, bad_sw_no_act)
    assert not neg_v3_b["passed"]
    assert any("V3_SWEEP_NO_ACTIVE_OVERLAP" in f for f in neg_v3_b["failures"])

    # Negative 4: DC 超過 (V5)
    neg_dc = check_v5_runtime({**good_metrics, "vfx_draw_calls": 9})
    assert not neg_dc["passed"]
    assert any("V5_DRAW_CALL_EXCEEDED" in f for f in neg_dc["failures"])

    # Negative 5: セル数超過 (V5)
    neg_cubes = check_v5_runtime({**good_metrics, "vfx_cube_count": 12175})
    assert not neg_cubes["passed"]
    assert any("V5_CUBE_BUDGET_EXCEEDED" in f for f in neg_cubes["failures"])

    # Negative 6: 遮蔽率超過 (V5)
    neg_occ = check_v5_runtime({**good_metrics, "char_occlusion_ratio": 0.42})
    assert not neg_occ["passed"]
    assert any("V5_OCCLUSION_EXCEEDED" in f for f in neg_occ["failures"])

    # Negative 7: 偽インク混入 (V5)
    neg_ink = check_v5_runtime({**good_metrics, "spurious_vfx_ink_px": 3297})
    assert not neg_ink["passed"]
    assert any("V5_SPURIOUS_INK" in f for f in neg_ink["failures"])


def test_vfx_ledger_immutability_distill_and_no_abs_paths(tmp_path: Path) -> None:
    ledger_root = tmp_path / "vfx_ledger"
    spec_path = SPECS_DIR / "axe_1h_v2.vfx.json"

    eval_records = [
        {
            "tag": "axe_cleave_lod_off",
            "clip": "Axe_Cleave",
            "frame_24": 17.0,
            "passed": False,
            "failures": ["V5_CUBE_BUDGET_EXCEEDED:12175>3000"],
            "params": {"tail_lod_step_vox": 1, "thickness_vox": 5, "trail_window_s": 0.115, "quantize_step_vox": 1},
            "metrics": {"vfx_draw_calls": 4, "vfx_cube_count": 12175, "char_occlusion_ratio": 0.004, "spurious_vfx_ink_px": 0},
            "render_png": str(tmp_path / "renders" / "lod_off.png"),  # 絶対パスを渡しても自動サニタイズされる
        },
        {
            "tag": "axe_cleave_lod_off_dup",
            "clip": "Axe_Cleave",
            "frame_24": 17.0,
            "passed": False,
            "failures": ["V5_CUBE_BUDGET_EXCEEDED:12175>3000"],
            "params": {"tail_lod_step_vox": 1, "thickness_vox": 5, "trail_window_s": 0.115, "quantize_step_vox": 1},
            "metrics": {"vfx_draw_calls": 4, "vfx_cube_count": 12175, "char_occlusion_ratio": 0.004, "spurious_vfx_ink_px": 0},
            "render_png": "lod_off_2.png",
        },
        {
            "tag": "axe_cleave_lod_on",
            "clip": "Axe_Cleave",
            "frame_24": 17.0,
            "passed": True,
            "failures": [],
            "params": {"tail_lod_step_vox": 2, "thickness_vox": 5, "trail_window_s": 0.115, "quantize_step_vox": 1},
            "metrics": {"vfx_draw_calls": 4, "vfx_cube_count": 2626, "char_occlusion_ratio": 0.001, "spurious_vfx_ink_px": 0},
            "render_png": "lod_on.png",
        },
    ]

    r1 = record_vfx_run(ledger_root, "axe_1h_v2", spec_path, eval_records, cmd="poc1_test")
    assert r1["run_id"] == "vfx_axe_1h_v2/attempt_0001"
    assert r1["meta"]["committed"] is True

    r2 = record_vfx_run(ledger_root, "axe_1h_v2", spec_path, eval_records[:1], cmd="poc1_test_2")
    assert r2["run_id"] == "vfx_axe_1h_v2/attempt_0002"

    runs = list(iter_vfx_runs(ledger_root))
    assert len(runs) == 2

    # 絶対パス非混入検査
    abs_re = re.compile(r"(?:[A-Za-z]:[/\\]|/Users/|/home/)")
    for p in ledger_root.rglob("*"):
        if p.is_file():
            txt = p.read_text(encoding="utf-8")
            assert not abs_re.search(txt), f"絶対パスが混入しています: {p}"

    # 決定論蒸留検査
    priors_path = tmp_path / "vfx_priors.json"
    d1 = distill_vfx_priors(ledger_root, bins=4, out_path=priors_path)
    d2 = distill_vfx_priors(ledger_root, bins=4)
    assert d1 == d2
    assert d1["schema_version"] == "vfx-priors-v1"
    assert d1["total_evals"] == 4
    assert len(d1["gotcha_candidates"]) >= 1
    assert all(c["status"] == "candidate_proposal_only" for c in d1["gotcha_candidates"])
    assert not abs_re.search(priors_path.read_text(encoding="utf-8"))

    # CLI サブコマンド導通確認 (gate / ledger-record / ledger-distill)
    sw_file = tmp_path / "sw.json"
    sw_file.write_text(json.dumps(_make_synthetic_sweep("Axe_Cleave")), encoding="utf-8")
    m_file = tmp_path / "m.json"
    m_file.write_text(
        json.dumps({"vfx_draw_calls": 4, "vfx_cube_count": 2626, "char_occlusion_ratio": 0.01, "spurious_vfx_ink_px": 0}),
        encoding="utf-8",
    )
    ev_file = tmp_path / "evals.json"
    ev_file.write_text(json.dumps(eval_records), encoding="utf-8")
    assert cli_main(["ledger-record", "--ledger", str(ledger_root), "--job", "cli_test", "--spec", str(spec_path), "--eval-json", str(ev_file)]) == 0
    cli_priors = tmp_path / "cli_priors.json"
    assert cli_main(["ledger-distill", "--ledger", str(ledger_root), "--out", str(cli_priors)]) == 0
    assert cli_priors.exists()
    # gate は負例メトリクスに対して終了コード 2 を返す
    bad_m = tmp_path / "bad_m.json"
    bad_m.write_text(
        json.dumps({"vfx_draw_calls": 9, "vfx_cube_count": 5000, "char_occlusion_ratio": 0.5, "spurious_vfx_ink_px": 10}),
        encoding="utf-8",
    )
    assert cli_main(["gate", "--spec", str(spec_path), "--metrics", str(bad_m)]) == 2

