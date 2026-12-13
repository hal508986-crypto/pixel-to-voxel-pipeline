"""評価結果のスキーマ。未実施を PASS と混同しないことと、新規指標の段階導入を型で表す。

tier（重大度の扱い）:
  hard      既存の必須ゲート、またはプロファイルで昇格済みの検証済み指標。overall_pass を落とす。
  warn      確認が望ましいが合否に影響しない。
  shadow    未検証の新規指標。報告のみで overall_pass には影響しない（Shadow Mode）。
  advisory  参考スコア・審美寄りの情報。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TIERS = ("hard", "warn", "shadow", "advisory")
STATUS_EVALUATED = "evaluated"
STATUS_SKIPPED = "skipped"


@dataclass
class Finding:
    code: str
    layer: str
    tier: str
    message: str
    value: float | None = None
    threshold: float | None = None

    def __post_init__(self):
        if self.tier not in TIERS:
            raise ValueError(f"unknown tier: {self.tier}")

    def to_dict(self) -> dict[str, Any]:
        d = {"code": self.code, "layer": self.layer, "tier": self.tier, "message": self.message}
        if self.value is not None:
            d["value"] = round(float(self.value), 6)
        if self.threshold is not None:
            d["threshold"] = round(float(self.threshold), 6)
        return d


@dataclass
class LayerResult:
    layer: str
    status: str = STATUS_EVALUATED
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    skipped_reason: str | None = None
    elapsed_ms: float = 0.0

    @staticmethod
    def skipped(layer: str, reason: str) -> "LayerResult":
        return LayerResult(layer=layer, status=STATUS_SKIPPED, skipped_reason=reason)

    def to_dict(self) -> dict[str, Any]:
        return {
            "layer": self.layer, "status": self.status, "skipped_reason": self.skipped_reason,
            "metrics": self.metrics, "findings": [f.to_dict() for f in self.findings],
            "elapsed_ms": round(self.elapsed_ms, 2),
        }


def build_report(asset_id: str, profile: dict, layers: list[LayerResult], *, evaluator_version: str,
                 promoted_codes: frozenset[str] = frozenset(), total_ms: float = 0.0) -> dict[str, Any]:
    """層の結果から非補償型のレポートを組み立てる。

    - hard の finding が 1 件でもあれば overall_pass=False（他層の高得点で相殺しない）。
    - profile.required_layers が skipped なら overall_pass=None（不明。PASS とは扱わない）。
    - promoted_codes に含まれる shadow finding は hard として扱う（検証後の昇格）。
    """
    findings: list[Finding] = []
    for lr in layers:
        for f in lr.findings:
            tier = "hard" if (f.tier == "shadow" and f.code in promoted_codes) else f.tier
            findings.append(Finding(f.code, f.layer, tier, f.message, f.value, f.threshold))
    by = lambda t: [f.to_dict() for f in findings if f.tier == t]  # noqa: E731
    skipped = [{"layer": lr.layer, "reason": lr.skipped_reason} for lr in layers if lr.status == STATUS_SKIPPED]
    required = set(profile.get("required_layers", []))
    missing_required = [s["layer"] for s in skipped if s["layer"] in required]
    hard = by("hard")
    if hard:
        overall = False
    elif missing_required:
        overall = None
    else:
        overall = True
    return {
        "asset_id": asset_id,
        "profile": profile.get("name"),
        "profile_version": profile.get("profile_version"),
        "evaluator_version": evaluator_version,
        "overall_pass": overall,
        "hard_failures": hard,
        "warnings": by("warn"),
        "shadow_findings": by("shadow"),
        "advisory": by("advisory"),
        "skipped": skipped,
        "missing_required_layers": missing_required,
        "layers": {lr.layer: lr.to_dict() for lr in layers},
        "total_elapsed_ms": round(total_ms, 2),
    }
