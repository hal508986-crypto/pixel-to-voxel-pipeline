"""L5: 実行時予算（三角形数）。新規指標なので超過は warn（hard にしない）。"""
from __future__ import annotations

from .schema import Finding, LayerResult

L = "L5"


def evaluate(tri_count: int, profile: dict) -> LayerResult:
    budget = int(profile.get("max_triangles", 30000))
    fs = []
    if tri_count > budget:
        fs.append(Finding("L5_TRIANGLE_BUDGET", L, "warn", f"三角形 {tri_count} > 予算 {budget}", tri_count, budget))
    return LayerResult(L, findings=fs, metrics={"triangles": tri_count, "budget": budget, "ratio": round(tri_count / max(budget, 1), 3)})
