"""複数seed・複数方式の比較実行と集計（平均・標準偏差・失敗率）、CSV/JSON/評価ログの保存。"""
from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence

from .algorithms import ALGORITHMS, SearchConfig, SearchResult, run_search
from .interfaces import FeatureExtractor, GeneratorAdapter, QualityEvaluator

METRIC_KEYS = ("coverage", "qd_score", "mean_elite_fitness", "max_fitness", "valid_rate", "generation_failure_rate",
               "duplicate_geometry_rate", "elite_mean_silhouette_distance", "elite_near_duplicate_rate",
               "out_of_range", "ms_per_eval", "elapsed_sec")


def run_comparison(make_generator: Callable[[], GeneratorAdapter], make_extractor: Callable[[], FeatureExtractor],
                   make_evaluator: Callable[[], QualityEvaluator], algorithms: Sequence[str] = ALGORITHMS,
                   seeds: Sequence[int] = (42, 137, 2026, 7, 99), budget: int = 300,
                   grid_dims=(10, 10), batch_size: int = 15, fitness_floor: float = 0.20) -> List[SearchResult]:
    results = []
    for algo in algorithms:
        for seed in seeds:
            cfg = SearchConfig(budget=budget, grid_dims=tuple(grid_dims), seed=int(seed), batch_size=batch_size,
                               fitness_floor=fitness_floor)
            results.append(run_search(algo, make_generator(), make_extractor(), make_evaluator(), cfg))
    return results


def summarize(results: Sequence[SearchResult]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for algo in dict.fromkeys(r.algorithm for r in results):
        rs = [r for r in results if r.algorithm == algo]
        row: Dict[str, Any] = {"runs": len(rs), "seeds": [r.config.seed for r in rs]}
        for k in METRIC_KEYS:
            vals = [r.metrics[k] for r in rs]
            row[k] = {"mean": statistics.fmean(vals), "std": statistics.pstdev(vals) if len(vals) > 1 else 0.0,
                      "min": min(vals), "max": max(vals)}
        out[algo] = row
    return out


def per_run_rows(results: Sequence[SearchResult]) -> List[Dict[str, Any]]:
    return [{"algorithm": r.algorithm, "seed": r.config.seed, "budget": r.config.budget,
             "grid_dims": "x".join(map(str, r.config.grid_dims)),
             **{k: round(r.metrics[k], 6) for k in METRIC_KEYS}} for r in results]


def save_comparison(results: Sequence[SearchResult], out_dir: Path, meta: Dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = per_run_rows(results)
    with open(out_dir / "runs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (out_dir / "summary.json").write_text(
        json.dumps({"meta": meta, "summary": summarize(results)}, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in results:
        tag = f"{r.algorithm}_s{r.config.seed}"
        save_archive(r, out_dir / f"archive_{tag}.json")
        with open(out_dir / f"evals_{tag}.jsonl", "w", encoding="utf-8") as f:
            for rec in r.eval_log:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def save_archive(r: SearchResult, path: Path) -> None:
    elites = [{"cell": list(c), "fitness": e.fitness, "bd": e.bd, **e.payload} for c, e in sorted(r.archive.elites().items())]
    path.write_text(json.dumps({
        "algorithm": r.algorithm, "category": r.category, "seed": r.config.seed, "budget": r.config.budget,
        "grid_dims": list(r.config.grid_dims), "archive_counters": r.archive.counters,
        "metrics": r.metrics, "history": r.history, "elites": elites}, ensure_ascii=False, indent=1), encoding="utf-8")
