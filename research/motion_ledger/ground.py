"""計測値の機械接地検証（imozuru `verify_quote` の実測値版）。

gotchas.jsonl の `evidence.runs` に書かれた before/after 実測値を、不変 Run Ledger の実データと照合し、
自己申告ではなく台帳実測との一致数から接地状態（unverified / candidate / verified）を導出する。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from research.r06_qa import reflexion as rf

from .ledger import load_run


def _lookup_metric(run_doc: dict[str, Any], metric: str) -> tuple[float | None, float | None]:
    """Run Ledger の result から (baseline_val, best_val) を取り出す。"""
    res = run_doc["result"]
    base = res.get("baseline") or {}
    reps = res.get("representatives") or {}
    bal = reps.get("balanced") or reps.get("cleanest") or {}

    if metric == "valid_rate":
        return None, res.get("metrics", {}).get("valid_rate")
    if metric == "max_fitness":
        return base.get("fitness"), res.get("metrics", {}).get("max_fitness")
    if metric in ("arm_spine", "wpn_spine", "bow_spine", "arm_head", "wpn_head", "bow_head"):
        return (base.get("pen") or {}).get(metric), (bal.get("pen") or {}).get(metric)
    if metric == "bd0":
        return (base.get("bd") or [None])[0], (bal.get("bd") or [None])[0]
    if metric == "bd1":
        b_bd = base.get("bd") or [None, None]
        a_bd = bal.get("bd") or [None, None]
        return (b_bd[1] if len(b_bd) > 1 else None), (a_bd[1] if len(a_bd) > 1 else None)
    return None, None


def verify_gotcha_grounding(
    gotcha_rec: dict[str, Any],
    ledger_root: str | Path,
    *,
    tol: float = 1e-2,
) -> dict[str, Any]:
    """単一 gotcha レコードの `evidence.runs` を Run Ledger と照合し、導出ステータスを返す。"""
    ev = gotcha_rec.get("evidence") or {}
    cited_runs = ev.get("runs") or []
    lroot = Path(ledger_root)
    matched: list[str] = []
    mismatches: list[str] = []

    for ref in cited_runs:
        rid = ref.get("run_id")
        metric = ref.get("metric")
        rdir = lroot / "runs" / str(rid)
        if not rid or not (rdir / "meta.json").exists():
            mismatches.append(f"missing_run:{rid}")
            continue
        run_doc = load_run(rdir)
        obs_before, obs_after = _lookup_metric(run_doc, str(metric))
        ok = True
        if ref.get("before") is not None:
            if obs_before is None or abs(float(obs_before) - float(ref["before"])) > tol:
                ok = False
                mismatches.append(f"{rid}:{metric}:before(claimed={ref['before']},obs={obs_before})")
        if ref.get("after") is not None:
            if obs_after is None or abs(float(obs_after) - float(ref["after"])) > tol:
                ok = False
                mismatches.append(f"{rid}:{metric}:after(claimed={ref['after']},obs={obs_after})")
        if ok:
            matched.append(str(rid))

    # 導出ステータス: 2 run 以上一致=verified、1 run 一致=candidate、0 件=unverified
    if len(set(matched)) >= 2:
        derived = "verified"
    elif len(set(matched)) == 1:
        derived = "candidate"
    else:
        derived = "unverified"

    return {
        "failure_id": gotcha_rec.get("failure_id"),
        "cited_runs": len(cited_runs),
        "grounded_runs": sorted(set(matched)),
        "mismatches": mismatches,
        "derived_status": derived,
    }


def audit_memory_grounding(gotchas_jsonl: str | Path, ledger_root: str | Path) -> dict[str, Any]:
    """gotchas.jsonl 全レコードの機械接地状況を集計する。"""
    recs = rf.load_records(Path(gotchas_jsonl))
    rows = [verify_gotcha_grounding(r, ledger_root) for r in recs]
    counts = {"verified": 0, "candidate": 0, "unverified": 0}
    for row in rows:
        counts[row["derived_status"]] += 1
    return {"total": len(rows), "counts": counts, "records": rows}
