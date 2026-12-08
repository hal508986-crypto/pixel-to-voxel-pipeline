"""V2 ベンチマーク・ハーネスの純関数テスト（GLB を使う統合確認は `eval_v2_harness.py smoke`）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import eval_v2_harness as h  # noqa: E402


def test_blind_assignment_is_seeded_per_task_and_a_permutation():
    a = h.blind_assignment(["A", "B", "C"], 20261207, "task1")
    assert sorted(a) == ["A", "B", "C"]
    assert a == h.blind_assignment(["A", "B", "C"], 20261207, "task1")
    orders = {tuple(h.blind_assignment(["A", "B", "C"], 20261207, f"task{i}")) for i in range(12)}
    assert len(orders) > 1  # 課題ごとに独立


def test_parse_run_name():
    assert h.parse_run_name("B_trial2") == ("B", 2)
    assert h.parse_run_name("D_trial1") is None and h.parse_run_name("B_trialx") is None and h.parse_run_name("tmp") is None


def test_read_meta_missing_and_broken(tmp_path: Path):
    meta, probs = h.read_meta(tmp_path)
    assert all(v is None for v in meta.values()) and "meta.json がありません" in probs
    (tmp_path / "meta.json").write_text("{bad", encoding="utf-8")
    _, probs = h.read_meta(tmp_path)
    assert any("解析できません" in p for p in probs)
    (tmp_path / "meta.json").write_text(json.dumps({"condition": "A", "elapsed_s": 3.5}), encoding="utf-8")
    meta, probs = h.read_meta(tmp_path)
    assert meta["elapsed_s"] == 3.5 and meta["tokens_in"] is None and "tokens_in" in probs


def test_forbidden_hits_path_normalization_and_condition_rules():
    task = {"forbidden_paths": ["outputs/bosses"], "forbidden_by_condition": {"A": ["scripts/audit_animation.py"], "C": []}}
    meta = {"commands": [r".\.venv\Scripts\python.exe scripts\audit_animation.py --glb x.glb"], "read_paths": [r"Outputs\Bosses\magma_tiger\x.json"]}
    assert h.forbidden_hits(meta, "", h.forbidden_for(task, "A")) == ["outputs/bosses", "scripts/audit_animation.py"]
    assert h.forbidden_hits(meta, "", h.forbidden_for(task, "C")) == ["outputs/bosses"]
    assert h.forbidden_hits({"commands": None, "read_paths": None}, "", h.forbidden_for(task, "C")) == []


def test_metric_regressions_error_vs_any():
    base = {"by_metric": {"rotation_spike": {"error": 1, "warning": 0}}}
    cand = {"by_metric": {"rotation_spike": {"error": 0, "warning": 2}, "self_collision": {"error": 0, "warning": 1}}}
    assert h.metric_regressions(cand, base, "error") == []
    assert h.metric_regressions(cand, base, "any") == ["rotation_spike", "self_collision"]
    worse = {"by_metric": {"ground_penetration": {"error": 1, "warning": 0}}}
    assert h.metric_regressions(worse, base, "error") == ["ground_penetration"]


def test_tasks_json_is_consistent():
    tasks = h.load_tasks()
    assert set(tasks) == {"task1_akane_slash", "task2_magma_quadruped", "task3_icewolf_clawslash"}
    for t in tasks.values():
        assert set(t["blind_frames"]) == set(t["target_clips"])
        assert (ROOT / t["baseline_glb"]).exists() and h.sha256_file(ROOT / t["baseline_glb"]) == t["source_sha256"]
        assert any("v1_anim_patch_poc" in p for p in t["forbidden_paths"]) and "outputs/bosses" in t["forbidden_paths"]
        for c in "ABC":
            assert (ROOT / "outputs/_experimental/v2_benchmark/prompts" / f"{t['id']}_{c}.md").exists()
