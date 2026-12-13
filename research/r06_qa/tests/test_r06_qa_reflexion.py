"""R06-S04: Reflexion 失敗経験メモリ（決定論部分のみ。LLM の成功率はここでは測らない）。"""
import json
from pathlib import Path

import pytest

from research.r06_qa import reflexion as rf

ROOT = Path(__file__).resolve().parents[3]
JSONL = Path(__file__).resolve().parents[1] / "reflexion_memory" / "gotchas.jsonl"


def _rec(fid, **kw):
    base = {"failure_id": fid, "taxonomy": "T", "severity": "HIGH", "asset_types": ["all"], "tags": [], "symptom": "s", "root_cause": "r",
            "detection_method": {"type": "t", "command_or_rule": "c"}, "fix_pattern": {"summary": "f"}, "related_files": [],
            "apply_when": ["a"], "do_not_apply_when": [], "evidence": {"source": "x", "spec_commit_sha": "abc"},
            "verification": {"status": "candidate"}, "lifecycle": {"created_at": "2026-12-13", "ttl_days": 180}}
    base.update(kw)
    return base


def test_validate_flags_missing_fields():
    bad = {"failure_id": "X"}
    errs = rf.validate_record(bad)
    assert any("symptom" in e for e in errs) and any("verification" in e for e in errs)
    assert rf.validate_record(_rec("OK")) == []


def test_validate_rejects_unknown_status_and_duplicate_ids():
    assert rf.validate_record(_rec("A", verification={"status": "bogus"}))
    assert rf.find_duplicate_ids([_rec("A"), _rec("A")]) == ["A"]


def test_hard_negative_guard_blocks_by_exact_flag_and_asset_type():
    r = _rec("G", asset_types=["character_3h"], do_not_apply_when=["floating_fk"])
    s = rf.MemoryStore([r])
    assert s.eligible({"asset_type": "character_3h", "context_flags": []}) == [r]
    assert s.eligible({"asset_type": "character_3h", "context_flags": ["floating_fk"]}) == []
    assert s.eligible({"asset_type": "monster", "context_flags": []}) == []
    # 部分一致では除外しない（"floating" は "floating_fk" ではない）
    assert s.eligible({"asset_type": "character_3h", "context_flags": ["floating"]}) == [r]


def test_status_filtering():
    s = rf.MemoryStore([_rec("a", verification={"status": "candidate"}), _rec("b", verification={"status": "needs_review"}),
                        _rec("c", verification={"status": "fixed_by_test"}), _rec("d", verification={"status": "deprecated"})])
    ctx = {"asset_type": "all", "context_flags": []}
    assert {r["failure_id"] for r in s.eligible(ctx)} == {"a"}
    assert {r["failure_id"] for r in s.eligible(ctx, include_unreviewed=True)} == {"a", "b"}


def test_retrieve_ranks_relevant_first_and_returns_empty_when_nothing_matches():
    a = _rec("A", symptom="Three.js SkinnedMesh bind が崩れる inverseBindMatrices", tags=["threejs", "skin"])
    b = _rec("B", symptom="Froxel colorAtlas がエラー終了", tags=["froxel"])
    s = rf.MemoryStore([a, b])
    out = s.retrieve("Three.js SkinnedMesh の inverseBindMatrices", {"asset_type": "all", "context_flags": []}, top_k=2)
    assert out and out[0]["failure_id"] == "A"
    assert s.retrieve("zzzz qqqq", {"asset_type": "all", "context_flags": []}) == []


def test_injection_text_includes_do_not_apply_and_token_estimate_is_labeled():
    s = rf.MemoryStore([_rec("A", do_not_apply_when=["prop_static"])])
    text, tok = s.format_injection(s.records)
    assert "prop_static" in text and tok > 0


def test_staleness_detects_missing_and_changed_files(tmp_path):
    import subprocess
    import os
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # 他テストが設定した GIT_* に影響されない
    run = lambda *a: subprocess.run(["git", "-c", "commit.gpgsign=false", *a], cwd=tmp_path, check=True, capture_output=True, env=env)  # noqa: E731
    run("init", "-q"); run("config", "user.email", "t@t"); run("config", "user.name", "t")
    (tmp_path / "a.txt").write_text("1"); (tmp_path / "b.txt").write_text("1")
    run("add", "."); run("commit", "-qm", "c1")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, env=env).stdout.strip()
    (tmp_path / "a.txt").write_text("2"); run("commit", "-qam", "c2")
    r = _rec("S", related_files=["a.txt", "b.txt", "gone.txt"], evidence={"source": "x", "spec_commit_sha": sha})
    st = rf.check_staleness(r, tmp_path)
    assert st["missing_files"] == ["gone.txt"] and st["changed_files"] == ["a.txt"]


@pytest.mark.skipif(not JSONL.exists(), reason="gotchas.jsonl 未配置")
def test_shipped_memory_is_valid_and_has_no_unsubstantiated_stats():
    recs = rf.load_records(JSONL)
    assert len(recs) >= 18
    for r in recs:
        assert rf.validate_record(r) == [], r["failure_id"]
        assert "upvotes" not in json.dumps(r) and "recurrence_count" not in json.dumps(r)
    assert rf.find_duplicate_ids(recs) == []


@pytest.mark.skipif(not JSONL.exists(), reason="gotchas.jsonl 未配置")
def test_retrieval_eval_guard_blocks_all_traps_and_selective_is_cheaper():
    from research.r06_qa import reflexion_eval as ev
    base = JSONL.parent
    r = ev.evaluate(JSONL, base / "eval_queries.jsonl")
    assert r["negative_transfer_leaks_with_guard"] == 0
    assert r["negative_transfer_leaks_without_guard"] > 0          # ガードに実効性がある（トラップが自明でない）
    assert r["tokens_estimate"]["selective_mean"] < r["tokens_estimate"]["all_records"] / 3
    assert "LLM 生成成功率は未測定" in r["caveats"]


@pytest.mark.skipif(not JSONL.exists(), reason="gotchas.jsonl 未配置")
def test_poc0_all_l3_penetration_codes_have_direct_gotcha_edges():
    """PoC-0 網羅ゲート: l3_penetration が発行する全コードが gotchas.jsonl の trigger_codes で 100% 網羅されること。"""
    from research.r06_qa.l3_penetration import ALL_L3_PENETRATION_CODES
    recs = rf.load_records(JSONL)
    code_map = rf.build_code_to_gotcha_map(recs)
    missing = [c for c in ALL_L3_PENETRATION_CODES if not code_map.get(c)]
    assert missing == [], f"trigger_codes 未登録の L3 コード: {missing}"
