"""カテゴリ名 → (生成器, 特徴量抽出器, 評価器) の組み立て。CLI とテストが共有する。"""
from __future__ import annotations

from typing import Callable, Dict, Tuple

from .features import GeometryFeatureExtractor
from .interfaces import FeatureExtractor, GeneratorAdapter, QualityEvaluator
from .quality import LightweightQualityEvaluator

Factory = Tuple[Callable[[], GeneratorAdapter], Callable[[], FeatureExtractor], Callable[[], QualityEvaluator]]


def _sword1h() -> Factory:
    from .adapters import sword1h as m
    names, bounds = m.default_bd()
    return (m.Sword1HGenerator, lambda: GeometryFeatureExtractor(names, bounds),
            lambda: LightweightQualityEvaluator(m.default_profile()))


def _env(gen_name: str, prof: str, bd: str) -> Callable[[], Factory]:
    def make() -> Factory:
        from .adapters import env_props as m
        names, bounds = getattr(m, bd)()
        return (getattr(m, gen_name), lambda: GeometryFeatureExtractor(names, bounds),
                lambda: LightweightQualityEvaluator(getattr(m, prof)()))
    return make


CATEGORIES: Dict[str, Callable[[], Factory]] = {
    "sword1h": _sword1h,
    "env_tree": _env("BroadleafTreeGenerator", "tree_profile", "tree_bd"),
    "env_barrel": _env("BarrelGenerator", "barrel_profile", "barrel_bd"),
    "env_well": _env("WellGenerator", "well_profile", "well_bd"),
    "monster_slime_proxy": _env("SlimeGenerator", "slime_profile", "slime_bd"),
}


def build(category: str) -> Factory:
    if category not in CATEGORIES:
        raise KeyError(f"unknown category '{category}'. available: {sorted(CATEGORIES)}")
    return CATEGORIES[category]()
