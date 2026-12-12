"""疎結合な最小契約。探索器・Archive は生成器の中身を知らず、VoxelAsset だけを受け渡す。

座標系は scripts/vox_io.py と同一: grid[x, y, z]（uint8, 0=空, k=パレット k 番目・1始まり）、+Z が上。
"""
from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

QUANT_DIGITS = 6


class GenerationError(RuntimeError):
    """生成器が有効なアセットを作れなかった（探索側で失敗として記録し、Archive には入れない）。"""


@dataclass(frozen=True)
class ParamSpec:
    name: str
    kind: str  # "continuous" | "discrete" | "categorical"
    low: float = 0.0
    high: float = 1.0
    choices: Optional[Tuple[Any, ...]] = None

    def decode(self, u: float) -> Any:
        u = float(np.clip(u, 0.0, 1.0))
        if self.kind == "continuous":
            return self.low + u * (self.high - self.low)
        if self.kind == "discrete":
            n = int(round(self.high - self.low)) + 1
            return int(self.low) + min(n - 1, int(u * n))
        if self.kind == "categorical":
            if not self.choices:
                raise ValueError(f"categorical '{self.name}' needs choices")
            return self.choices[min(len(self.choices) - 1, int(u * len(self.choices)))]
        raise ValueError(f"unknown ParamSpec kind: {self.kind}")


@dataclass(frozen=True)
class ParamSpace:
    """正規化 [0,1]^D の遺伝子型空間。評価と保存で同じ量子化済みベクトルを使う（再生成のずれ防止）。"""
    specs: Tuple[ParamSpec, ...]

    @property
    def dim(self) -> int:
        return len(self.specs)

    def quantize(self, vector: Sequence[float]) -> np.ndarray:
        return np.round(np.clip(np.asarray(vector, dtype=np.float64), 0.0, 1.0), QUANT_DIGITS)

    def decode(self, vector: Sequence[float]) -> Dict[str, Any]:
        arr = np.asarray(vector, dtype=np.float64)
        if arr.shape != (self.dim,):
            raise ValueError(f"expected shape ({self.dim},), got {arr.shape}")
        return {s.name: s.decode(float(arr[i])) for i, s in enumerate(self.specs)}


def _crop_occupancy(grid: np.ndarray) -> np.ndarray:
    occ = grid > 0
    if not occ.any():
        return occ
    xs, ys, zs = np.nonzero(occ)
    return occ[xs.min():xs.max() + 1, ys.min():ys.max() + 1, zs.min():zs.max() + 1]


@dataclass
class VoxelAsset:
    asset_id: str
    category: str
    grid: np.ndarray                     # (X, Y, Z) uint8
    palette: List[Tuple[int, int, int]]  # palette[k-1] が index k の色
    vox_per_meter: float
    seed: int
    genotype: List[float]
    decoded_params: Dict[str, Any]
    generator_id: str
    generator_version: str
    sockets: Dict[str, Tuple[float, float, float]] = field(default_factory=dict)  # グリッド座標（vox）
    metadata: Dict[str, Any] = field(default_factory=dict)

    def geometry_hash(self) -> str:
        """占有のみのハッシュ（平行移動・色に不変）。色違いの水増しを重複として検出するために使う。"""
        sub = _crop_occupancy(self.grid)
        h = hashlib.sha256()
        h.update(str(sub.shape).encode())
        h.update(np.packbits(sub).tobytes())
        return h.hexdigest()[:16]

    def content_hash(self) -> str:
        """占有・色・パレットを含む完全ハッシュ（再生成の一致確認用）。"""
        h = hashlib.sha256()
        h.update(str(self.grid.shape).encode())
        h.update(np.ascontiguousarray(self.grid).tobytes())
        h.update(json.dumps([list(map(int, c)) for c in self.palette]).encode())
        return h.hexdigest()[:16]


@dataclass
class QualityReport:
    passed_hard_gates: bool
    fitness: float
    gate_results: Dict[str, bool]
    subscores: Dict[str, float]
    failure_reasons: List[str] = field(default_factory=list)
    evaluator_id: str = "r11_lightweight"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed_hard_gates": bool(self.passed_hard_gates),
            "fitness": round(float(self.fitness), 6),
            "gate_results": {k: bool(v) for k, v in self.gate_results.items()},
            "subscores": {k: round(float(v), 6) for k, v in self.subscores.items()},
            "failure_reasons": list(self.failure_reasons),
            "evaluator_id": self.evaluator_id,
        }


class GeneratorAdapter(ABC):
    """生成器境界。R01 の Voxel IR 生成器も、この契約を満たす薄いアダプタを書くだけで差し替えられる。"""
    generator_id: str = "base"
    generator_version: str = "1"
    category: str = "generic"

    @abstractmethod
    def param_space(self) -> ParamSpace: ...

    @abstractmethod
    def generate(self, vector: Sequence[float], seed: int, asset_id: str = "") -> VoxelAsset: ...

    def recipe(self, vector: Sequence[float], seed: int) -> Dict[str, Any]:
        """宣言的レシピ（再生成・R01 IR への橋渡しに使う）。"""
        q = self.param_space().quantize(vector)
        return {"generator_id": self.generator_id, "generator_version": self.generator_version,
                "category": self.category, "seed": int(seed), "genotype": q.tolist(),
                "params": self.param_space().decode(q)}


class FeatureExtractor(ABC):
    @abstractmethod
    def bd_names(self) -> Tuple[str, ...]: ...

    @abstractmethod
    def bd_bounds(self) -> List[Tuple[float, float]]: ...

    @abstractmethod
    def features(self, asset: VoxelAsset) -> Dict[str, float]: ...

    def extract(self, asset: VoxelAsset) -> Tuple[np.ndarray, Dict[str, float]]:
        f = self.features(asset)
        return np.array([f[n] for n in self.bd_names()], dtype=np.float64), f


class QualityEvaluator(ABC):
    """R06 の精密ゲートへ差し替え可能な境界。探索中は安価な feasibility 判定を想定。"""

    @abstractmethod
    def evaluate(self, asset: VoxelAsset, features: Dict[str, float]) -> QualityReport: ...
