"""探索アルゴリズム（Random / Quality-Max / MAP-Elites）と、公平比較のための共通 Runner。

公平性の規則:
- 全方式が同一の GridArchive 実装・挿入規則・特徴量・評価器・floor に登録する。
- 評価回数は予算と完全一致（超過しない）。生成失敗も1評価として数える。
- 個体seed・量子化済み遺伝子型を評価と保存の両方に使う。
外部依存なし（numpy のみ）。pyribs 等の CMA 系は、本実装の比較で必要性が示された場合のみ追加する。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .archive import GridArchive
from .features import mean_pairwise_silhouette_distance, silhouette_signature
from .interfaces import FeatureExtractor, GenerationError, GeneratorAdapter, QualityEvaluator

ALGORITHMS = ("random", "quality_max", "map_elites")


@dataclass
class SearchConfig:
    budget: int = 300
    grid_dims: Tuple[int, ...] = (10, 10)
    seed: int = 42
    batch_size: int = 15
    fitness_floor: float = 0.20      # Archive へ登録する最低 Fitness（ハードゲート合格が前提）


@dataclass
class SearchResult:
    algorithm: str
    category: str
    config: SearchConfig
    archive: GridArchive
    metrics: Dict[str, float]
    eval_log: List[Dict[str, Any]]
    history: List[Dict[str, float]] = field(default_factory=list)


class _Runner:
    def __init__(self, algorithm: str, gen: GeneratorAdapter, ext: FeatureExtractor, ev: QualityEvaluator,
                 cfg: SearchConfig):
        self.algorithm, self.gen, self.ext, self.ev, self.cfg = algorithm, gen, ext, ev, cfg
        self.space = gen.param_space()
        self.archive = GridArchive(cfg.grid_dims, ext.bd_bounds())
        self.log: List[Dict[str, Any]] = []
        self.history: List[Dict[str, float]] = []
        self.n = 0
        self.valid = 0
        self.failed = 0
        self.seen_geom: Dict[str, int] = {}
        self.dup_geom = 0
        self.t0 = time.perf_counter()
        self.sigs: Dict[Tuple[int, ...], np.ndarray] = {}

    @property
    def exhausted(self) -> bool:
        return self.n >= self.cfg.budget

    def evaluate(self, vec: np.ndarray) -> Optional[float]:
        """1評価を実行して Archive へ登録。戻り値は Fitness（失敗は None）。"""
        idx = self.n
        self.n += 1
        q = self.space.quantize(vec)
        cand_seed = int(self.cfg.seed) * 100003 + idx
        asset_id = f"{self.gen.category}_{self.algorithm}_s{self.cfg.seed}_e{idx:04d}"
        rec: Dict[str, Any] = {"eval": idx, "seed": cand_seed, "genotype": q.tolist()}
        try:
            asset = self.gen.generate(q, cand_seed, asset_id=asset_id)
        except GenerationError as exc:
            self.failed += 1
            rec.update(status="generation_error", error=str(exc)[:120])
            self.log.append(rec)
            return None
        bd, feats = self.ext.extract(asset)
        rep = self.ev.evaluate(asset, feats)
        ghash, chash = asset.geometry_hash(), asset.content_hash()
        if ghash in self.seen_geom:
            self.dup_geom += 1
        self.seen_geom[ghash] = self.seen_geom.get(ghash, 0) + 1
        rec.update(status="ok", passed=bool(rep.passed_hard_gates), fitness=round(rep.fitness, 6),
                   bd=[round(float(x), 6) for x in bd], geometry_hash=ghash, content_hash=chash,
                   failures=rep.failure_reasons[:3])
        if rep.passed_hard_gates:
            self.valid += 1
            if rep.fitness >= self.cfg.fitness_floor:
                payload = {"asset_id": asset_id, "recipe": self.gen.recipe(q, cand_seed), "geometry_hash": ghash,
                           "content_hash": chash, "quality": rep.to_dict(),
                           "features": {k: round(float(v), 6) for k, v in feats.items()}}
                status = self.archive.add(payload, rep.fitness, bd)
                rec["archive"] = status
                if status in ("new", "improved"):
                    self.sigs[self.archive.cell_of(bd)] = silhouette_signature(asset, 24)
        self.log.append(rec)
        if self.n % self.cfg.batch_size == 0 or self.exhausted:
            self.history.append({"evals": self.n, **{k: round(v, 5) for k, v in self.archive.metrics().items()}})
        return float(rep.fitness)

    def finish(self) -> SearchResult:
        elapsed = time.perf_counter() - self.t0
        sil = mean_pairwise_silhouette_distance(
            [self.sigs[c] for c in self.archive.elites() if c in self.sigs])
        n = max(1, self.n)
        m = dict(self.archive.metrics())
        m.update({
            "evals": float(self.n), "valid_rate": self.valid / n, "generation_failure_rate": self.failed / n,
            "duplicate_geometry_rate": self.dup_geom / n,
            "out_of_range": float(self.archive.counters["out_of_range"]),
            "elite_mean_silhouette_distance": sil["mean_sil_dist"],
            "elite_near_duplicate_rate": sil["near_duplicate_rate"],
            "elapsed_sec": elapsed, "ms_per_eval": 1000.0 * elapsed / n,
        })
        return SearchResult(self.algorithm, self.gen.category, self.cfg, self.archive, m, self.log, self.history)


def _random(r: _Runner, rng: np.random.Generator) -> None:
    while not r.exhausted:
        r.evaluate(rng.random(r.space.dim))


def _quality_max(r: _Runner, rng: np.random.Generator) -> None:
    """Fitness のみを最大化する (mu,lambda)-ES 風。多様性は無視する比較対照。"""
    dim, b = r.space.dim, r.cfg.batch_size
    mean, sigma = rng.uniform(0.25, 0.75, dim), 0.22
    best_vec, best_fit = mean.copy(), -1.0
    first = True
    while not r.exhausted:
        k = min(b, r.cfg.budget - r.n)
        sols = rng.random((k, dim)) if first else np.clip(mean + rng.normal(0, sigma, (k, dim)), 0, 1)
        first = False
        fits = []
        for s in sols:
            f = r.evaluate(s)
            f = -1.0 if f is None else f
            fits.append(f)
            if f > best_fit:
                best_fit, best_vec = f, s.copy()
        top = np.argsort(fits)[::-1][:max(1, min(3, len(fits)))]
        mean = 0.5 * best_vec + 0.5 * sols[top].mean(axis=0)
        sigma = max(0.04, sigma * 0.94)


def _map_elites(r: _Runner, rng: np.random.Generator) -> None:
    """一様な親選択＋iso-line 変異（Vassiliades & Mouret 2018）。親は共通 Archive の Elite。"""
    dim, b = r.space.dim, r.cfg.batch_size
    init = min(2 * b, r.cfg.budget)
    for s in rng.random((init, dim)):
        r.evaluate(s)
    iso, line = 0.10, 0.22
    while not r.exhausted:
        elites = list(r.archive.elites().values())
        k = min(b, r.cfg.budget - r.n)
        for _ in range(k):
            if not elites:
                r.evaluate(rng.random(dim))
                continue
            p1 = np.asarray(elites[int(rng.integers(len(elites)))].payload["recipe"]["genotype"])
            p2 = np.asarray(elites[int(rng.integers(len(elites)))].payload["recipe"]["genotype"])
            child = p1 + iso * rng.normal(size=dim) + line * rng.normal() * (p2 - p1)
            r.evaluate(np.clip(child, 0.0, 1.0))


_IMPL: Dict[str, Callable[[_Runner, np.random.Generator], None]] = {
    "random": _random, "quality_max": _quality_max, "map_elites": _map_elites,
}


def run_search(algorithm: str, gen: GeneratorAdapter, ext: FeatureExtractor, ev: QualityEvaluator,
               cfg: SearchConfig) -> SearchResult:
    if algorithm not in _IMPL:
        raise ValueError(f"unknown algorithm '{algorithm}' (choose from {ALGORITHMS})")
    runner = _Runner(algorithm, gen, ext, ev, cfg)
    rng = np.random.default_rng(cfg.seed)
    _IMPL[algorithm](runner, rng)
    return runner.finish()
