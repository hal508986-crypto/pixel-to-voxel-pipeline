"""決定論蒸留器（LLM 不使用）：Run Ledger の全評価（失敗含む）から失敗率マップ `priors.json` と新規 gotcha 候補を生成する。"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .ledger import iter_committed_runs


def distill_priors(
    ledger_root: str | Path,
    *,
    mode: str,
    clips: Sequence[str] | None = None,
    bins: int = 6,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """確定済み Run Ledger からパラメータ次元ごとの失敗率マップ `priors.json` を決定論的に蒸留する。

    - 蒸留された `gotcha_candidates` は参考候補のみであり、gotchas.jsonl への自動昇格は一切行わない。
    """
    clip_set = set(clips) if clips else None
    runs = [r for r in iter_committed_runs(ledger_root, mode=mode) if (clip_set is None or r["request"]["clip"] in clip_set)]
    if not runs:
        raise ValueError(f"mode={mode!r} に該当する確定済み run が見つかりません: {ledger_root}")

    param_names = runs[0]["result"]["param_names"]
    bounds = np.asarray(runs[0]["result"]["param_bounds"], dtype=np.float64)
    n_dim = len(param_names)

    vecs: list[list[float]] = []
    passed_flags: list[bool] = []
    fail_reasons: Counter[str] = Counter()
    source_run_ids: list[str] = []

    for r in runs:
        source_run_ids.append(r["meta"]["run_id"])
        for ev in r["evals"]:
            v = ev.get("vec")
            if not v or len(v) != n_dim:
                continue
            vecs.append([float(x) for x in v])
            ok = bool(ev.get("passed", False))
            passed_flags.append(ok)
            if not ok:
                for f in ev.get("failures", []):
                    fail_reasons[str(f).split("=", 1)[0]] += 1

    V = np.asarray(vecs, dtype=np.float64)
    P = np.asarray(passed_flags, dtype=bool)
    total_evals = len(P)
    overall_valid = float(P.mean()) if total_evals else 0.0

    dimensions: list[dict[str, Any]] = []
    gotcha_candidates: list[dict[str, Any]] = []

    for d in range(n_dim):
        lo, hi = float(bounds[d, 0]), float(bounds[d, 1])
        edges = np.linspace(lo, hi, bins + 1)
        totals, fails, rates = [], [], []
        for b in range(bins):
            if b == bins - 1:
                mask = (V[:, d] >= edges[b]) & (V[:, d] <= edges[b + 1])
            else:
                mask = (V[:, d] >= edges[b]) & (V[:, d] < edges[b + 1])
            cnt = int(mask.sum())
            fcnt = int((~P[mask]).sum()) if cnt else 0
            # Laplace 平滑（サンプル不足ビンの極端な 0/1 振れを防止）
            rate = (fcnt + 0.5) / (cnt + 1.0)
            totals.append(cnt)
            fails.append(fcnt)
            rates.append(round(float(rate), 4))

        safe_bins = [b for b, r in enumerate(rates) if r <= 0.4]
        safe_range = [round(float(edges[safe_bins[0]]), 3), round(float(edges[safe_bins[-1] + 1]), 3)] if safe_bins else [lo, hi]
        dimensions.append({
            "name": param_names[d],
            "bounds": [lo, hi],
            "bin_edges": [round(float(x), 4) for x in edges],
            "bin_totals": totals,
            "bin_failures": fails,
            "bin_fail_rates": rates,
            "recommended_safe_range": safe_range,
        })

        # 高失敗率ビン（サンプル >= 5 かつ失敗率 >= 0.75）を人間／別モデルレビュー用候補として提案
        for b in range(bins):
            if totals[b] >= 5 and (fails[b] / totals[b]) >= 0.75:
                gotcha_candidates.append({
                    "status": "candidate_proposal_only",
                    "mode": mode,
                    "parameter": param_names[d],
                    "danger_range": [round(float(edges[b]), 3), round(float(edges[b + 1]), 3)],
                    "observed_fail_rate": round(fails[b] / totals[b], 3),
                    "sample_count": totals[b],
                    "source_runs": source_run_ids,
                })

    doc = {
        "schema_version": "motion-priors-v1",
        "mode": mode,
        "source_runs": source_run_ids,
        "total_evals": total_evals,
        "overall_valid_rate": round(overall_valid, 4),
        "failure_summary": dict(fail_reasons.most_common()),
        "dimensions": dimensions,
        "gotcha_candidates": gotcha_candidates,
    }
    if out_path:
        op = Path(out_path)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return doc
