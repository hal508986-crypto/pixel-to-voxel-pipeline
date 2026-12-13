"""research/motion_ledger (PoC-1) の単体・統合テスト。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from research.motion_ledger import (
    distill_priors,
    iter_committed_runs,
    record_qd_run,
    verify_gotcha_grounding,
)

ROOT = Path(__file__).resolve().parents[3]


def _make_fake_qd_dir(dst: Path, *, mode: str = "archer_draw", clip: str = "Archer_Shot", seed: int = 42) -> Path:
    dst.mkdir(parents=True, exist_ok=True)
    evals = []
    # 次元0が高いほど失敗する人工分布（蒸留の決定論検証用）
    for i in range(20):
        x0 = 5.0 + i * 2.5
        passed = x0 < 30.0
        rec = {
            "eval": i, "passed": passed, "fitness": 0.8 if passed else 0.1,
            "bd": [x0, 25.0], "bd_norm_sum": 1.0, "reach_max": 0.85 if passed else 1.1,
            "min_elbow_dot": 0.9,
            "pen": {"arm_spine": 0 if passed else 400, "arm_head": 0, "wpn_spine": 0, "wpn_head": 0, "bow_spine": 0, "bow_head": 0},
            "params": {"torso_yaw_deg": x0, "torso_lean_deg": 0.0, "bow_push_vox": 2.0, "draw_pull_vox": 6.0, "draw_out_vox": 4.0, "elbow_lift": -0.2},
            "vec": [x0, 0.0, 2.0, 6.0, 4.0, -0.2],
            "failures": [] if passed else ["reach_fail=1", "arm_spine=400"],
        }
        evals.append(rec)
    (dst / "eval_log.jsonl").write_text("\n".join(json.dumps(r) for r in evals) + "\n", encoding="utf-8")
    summary = {
        "mode": mode, "clip": clip, "keys_24fps": [2.0, 8.0, 14.0, 20.0],
        "peak_frame_24fps": 11, "grid_dims": [8, 8],
        "bd_labels": ["yaw", "dz"], "bd_bounds": [[0, 78], [4, 42]],
        "param_names": ["torso_yaw_deg", "torso_lean_deg", "bow_push_vox", "draw_pull_vox", "draw_out_vox", "elbow_lift"],
        "param_bounds": [[0, 58], [-10, 20], [0, 11], [0, 15], [0, 10], [-0.55, 0.10]],
        "seed": seed, "used_prior": False,
        "metrics": {"elites": 4.0, "valid_rate": 0.5, "max_fitness": 0.8},
        "baseline": {k: v for k, v in evals[0].items() if k != "vec"},
        "representatives": {"balanced": {k: v for k, v in evals[5].items() if k != "vec"}},
        "elites": [],
    }
    (dst / "qd_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return dst


def test_ledger_monotonic_attempt_ids_and_no_abs_path_leak(tmp_path):
    qd1 = _make_fake_qd_dir(tmp_path / "qd1", seed=42)
    qd2 = _make_fake_qd_dir(tmp_path / "qd2", seed=43)
    fake_glb = tmp_path / "dummy_archer.glb"
    fake_glb.write_bytes(b"glTFdummy")

    lroot = tmp_path / "ledger"
    r1 = record_qd_run(lroot, "archer_shot", qd1, input_glb=fake_glb, git_sha="deadbeef")
    r2 = record_qd_run(lroot, "archer_shot", qd2, input_glb=fake_glb, git_sha="deadbeef")
    assert r1["run_id"] == "archer_shot/attempt_0001"
    assert r2["run_id"] == "archer_shot/attempt_0002"
    assert len(list(iter_committed_runs(lroot, mode="archer_draw"))) == 2

    # 公開境界: request.json にローカル絶対パスが保存されていないこと
    req_txt = (Path(r1["dir"]) / "request.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in req_txt
    assert "dummy_archer.glb" in req_txt


def test_distill_priors_captures_high_fail_bins_and_proposes_candidates(tmp_path):
    lroot = tmp_path / "ledger"
    record_qd_run(lroot, "archer_shot", _make_fake_qd_dir(tmp_path / "qd1", seed=42), git_sha="abc")
    record_qd_run(lroot, "archer_shot", _make_fake_qd_dir(tmp_path / "qd2", seed=43), git_sha="abc")

    out_p = tmp_path / "priors.json"
    priors = distill_priors(lroot, mode="archer_draw", bins=6, out_path=out_p)
    assert out_p.exists()
    assert priors["total_evals"] == 40
    assert priors["failure_summary"]["reach_fail"] == 20
    # 次元0の後半ビン（x0 >= 30）は失敗率が前半ビンより高いこと
    rates0 = priors["dimensions"][0]["bin_fail_rates"]
    assert rates0[-1] > rates0[0] + 0.5
    # 高失敗率ビンから candidate_proposal_only が提案されること
    assert any(c["status"] == "candidate_proposal_only" and c["parameter"] == "torso_yaw_deg" for c in priors["gotcha_candidates"])


def test_grounding_derives_status_from_ledger_and_rejects_fabricated_claims(tmp_path):
    lroot = tmp_path / "ledger"
    r1 = record_qd_run(lroot, "archer_shot", _make_fake_qd_dir(tmp_path / "qd1", seed=42), git_sha="abc")
    r2 = record_qd_run(lroot, "archer_shot", _make_fake_qd_dir(tmp_path / "qd2", seed=43), git_sha="abc")

    # 2 run 実測一致 -> verified
    good = {
        "failure_id": "FAIL-TEST-1",
        "evidence": {
            "runs": [
                {"run_id": r1["run_id"], "metric": "arm_spine", "before": 0, "after": 0},
                {"run_id": r2["run_id"], "metric": "max_fitness", "before": 0.8, "after": 0.8},
            ]
        },
    }
    res_good = verify_gotcha_grounding(good, lroot)
    assert res_good["derived_status"] == "verified"
    assert res_good["mismatches"] == []

    # 嘘の数値主張 -> unverified（自己申告は点にならない）
    fake = {
        "failure_id": "FAIL-TEST-FAKE",
        "evidence": {"runs": [{"run_id": r1["run_id"], "metric": "max_fitness", "before": 0.1, "after": 0.99}]},
    }
    res_fake = verify_gotcha_grounding(fake, lroot)
    assert res_fake["derived_status"] == "unverified"
    assert len(res_fake["mismatches"]) >= 1
