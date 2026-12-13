"""R06-S02: 非補償型レポートの合否規則。"""
import pytest

from research.r06_qa.schema import Finding, LayerResult, build_report

PROF = {"name": "p", "profile_version": "1", "required_layers": ["L0"]}


def _layer(name, *findings, skipped=None):
    if skipped:
        return LayerResult.skipped(name, skipped)
    return LayerResult(layer=name, findings=list(findings))


def test_hard_failure_cannot_be_offset_by_other_layers():
    r = build_report("a", PROF, [_layer("L0", Finding("X", "L0", "hard", "m")), _layer("L1")], evaluator_version="v")
    assert r["overall_pass"] is False and len(r["hard_failures"]) == 1


def test_shadow_finding_does_not_fail():
    r = build_report("a", PROF, [_layer("L0"), _layer("L3", Finding("S", "L3", "shadow", "m"))], evaluator_version="v")
    assert r["overall_pass"] is True and len(r["shadow_findings"]) == 1 and r["hard_failures"] == []


def test_skipped_required_layer_is_unknown_not_pass():
    r = build_report("a", PROF, [_layer("L0", skipped="validator missing")], evaluator_version="v")
    assert r["overall_pass"] is None and r["missing_required_layers"] == ["L0"]


def test_skipped_optional_layer_still_passes_but_is_listed():
    r = build_report("a", PROF, [_layer("L0"), _layer("L2", skipped="not implemented")], evaluator_version="v")
    assert r["overall_pass"] is True and r["skipped"][0]["layer"] == "L2"


def test_promoted_shadow_code_becomes_hard():
    r = build_report("a", PROF, [_layer("L0"), _layer("L3", Finding("S", "L3", "shadow", "m"))],
                     evaluator_version="v", promoted_codes=frozenset({"S"}))
    assert r["overall_pass"] is False and r["hard_failures"][0]["code"] == "S"


def test_unknown_tier_rejected():
    with pytest.raises(ValueError):
        Finding("c", "L0", "bogus", "m")
